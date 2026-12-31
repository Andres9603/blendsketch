"""Panel de Materiales estilo SketchUp, packs PBR y editor en vivo para BlendSketch."""
import os
import bpy

from .hierarchy import (
    ARCHITECTURAL_MATERIAL_PRESETS,
    set_active_paint_material,
)

_IMAGE_EXTENSIONS = frozenset((".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp", ".exr"))
_ALBEDO_SUFFIXES = (
    "basecolor", "base_color", "albedo", "diffuse", "color", "diff", "col", "bc", "d",
)
_PBR_SUFFIX_MAP = (
    ("roughness", ("roughness", "rough", "rgh", "r")),
    ("metallic", ("metallic", "metalness", "metal", "met", "m")),
    ("normal", ("normalgl", "nor_gl", "normal", "norm", "nrm", "nor", "n")),
    ("bump", ("displacement", "height", "bump", "disp", "bmp")),
)
_SURFACE_NODE_TYPES = frozenset(("BSDF_PRINCIPLED", "BSDF_DIFFUSE", "BSDF_GLASS", "BSDF_TRANSPARENT"))


def _clamp(value: float, lo: float, hi: float) -> float:
    return lo if value < lo else (hi if value > hi else value)


def _tag_redraw_view3d():
    wm = getattr(bpy.context, "window_manager", None)
    if wm is None:
        return
    for window in wm.windows:
        if window.screen is None:
            continue
        for area in window.screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()


def _ensure_node_tree(mat):
    if getattr(mat, "node_tree", None) is None:
        mat.use_nodes = True
    return mat.node_tree


def _find_socket_by_id(sockets, identifier: str, fallback_index=None, fallback_name=None):
    for sock in sockets:
        if getattr(sock, "identifier", None) == identifier:
            return sock
    if fallback_index is not None and 0 <= fallback_index < len(sockets):
        return sockets[fallback_index]
    if fallback_name is not None:
        return sockets.get(fallback_name)
    return None


def _get_mix_rgba_sockets(node):
    if node.type == 'MIX':
        return (
            _find_socket_by_id(node.inputs, "Factor_Float", 0, "Factor"),
            _find_socket_by_id(node.inputs, "A_Color", 6, "A"),
            _find_socket_by_id(node.inputs, "B_Color", 7, "B"),
            _find_socket_by_id(node.outputs, "Result_Color", 2, "Result"),
        )
    if len(node.inputs) >= 3 and len(node.outputs) >= 1:
        return node.inputs[0], node.inputs[1], node.inputs[2], node.outputs[0]
    return None, None, None, None


def _find_principled_bsdf(mat):
    if mat is None or getattr(mat, "node_tree", None) is None:
        return None
    nodes = mat.node_tree.nodes
    out_node = next(
        (n for n in nodes if n.type == 'OUTPUT_MATERIAL' and getattr(n, "is_active_output", False)),
        None,
    )
    if out_node is None:
        out_node = next((n for n in nodes if n.type == 'OUTPUT_MATERIAL'), None)

    visited = set()

    def walk(sock):
        if sock is None or not sock.is_linked:
            return None
        node = sock.links[0].from_node
        ptr = node.as_pointer()
        if ptr in visited:
            return None
        visited.add(ptr)
        if node.type == 'BSDF_PRINCIPLED':
            return node
        if node.type == 'REROUTE' and node.inputs:
            return walk(node.inputs[0])
        if node.type == 'MIX_SHADER' and len(node.inputs) >= 3:
            return walk(node.inputs[1]) or walk(node.inputs[2])
        if node.type == 'ADD_SHADER' and len(node.inputs) >= 2:
            return walk(node.inputs[0]) or walk(node.inputs[1])
        return None

    if out_node is not None:
        found = walk(out_node.inputs.get("Surface"))
        if found is not None:
            return found
    if out_node is not None and out_node.inputs["Surface"].is_linked:
        return None
    return next((n for n in nodes if n.type == 'BSDF_PRINCIPLED'), None)


def _find_mapping_node(vector_socket):
    visited = set()
    sock = vector_socket
    while sock is not None and sock.is_linked:
        node = sock.links[0].from_node
        ptr = node.as_pointer()
        if ptr in visited:
            return None
        visited.add(ptr)
        if node.type == 'MAPPING':
            return node
        if node.type == 'REROUTE' and node.inputs:
            sock = node.inputs[0]
            continue
        return None
    return None


def _find_albedo_chain(mat):
    """Returns (bsdf, tint_mix_node, albedo_tex_node, mapping_node) without mutating anything."""
    bsdf = _find_principled_bsdf(mat)
    if bsdf is None:
        return None, None, None, None
    base_in = bsdf.inputs.get("Base Color")
    if base_in is None or not base_in.is_linked:
        return bsdf, None, None, None

    tint_mix = None
    albedo_tex = None
    visited = set()

    def walk(sock):
        nonlocal tint_mix, albedo_tex
        if sock is None or not sock.is_linked:
            return
        node = sock.links[0].from_node
        ptr = node.as_pointer()
        if ptr in visited:
            return
        visited.add(ptr)
        ntype = node.type
        if ntype == 'TEX_IMAGE':
            albedo_tex = node
            return
        if ntype == 'REROUTE' and node.inputs:
            walk(node.inputs[0])
            return
        if ntype in {'HUE_SAT', 'BRIGHTCONTRAST', 'GAMMA'}:
            walk(node.inputs.get("Color"))
            return
        if (ntype == 'MIX' and getattr(node, "data_type", "") == 'RGBA') or ntype == 'MIX_RGB':
            _fac, a_in, b_in, _res = _get_mix_rgba_sockets(node)
            a_linked = a_in is not None and a_in.is_linked
            b_linked = b_in is not None and b_in.is_linked
            if tint_mix is None and (node.name.startswith("Sketch_Tint") or (
                getattr(node, "blend_type", "") == 'MULTIPLY' and (a_linked != b_linked)
            )):
                tint_mix = node
            if a_linked:
                walk(a_in)
            if albedo_tex is None and b_linked:
                walk(b_in)

    walk(base_in)
    mapping = _find_mapping_node(albedo_tex.inputs.get("Vector")) if albedo_tex is not None else None
    return bsdf, tint_mix, albedo_tex, mapping


def _strip_suffix(stem_lower: str, suffixes) -> tuple[str, str]:
    for suffix in suffixes:
        for sep in ("_", "-", ".", " "):
            token = sep + suffix
            if stem_lower.endswith(token) and len(stem_lower) > len(token):
                return stem_lower[: -len(token)], suffix
    return stem_lower, ""


def discover_pbr_sibling_maps(albedo_path: str) -> dict[str, str]:
    """Encuentra mapas PBR hermanos (roughness, metallic, normal, bump) en la misma carpeta."""
    if not albedo_path:
        return {}
    abs_path = os.path.abspath(bpy.path.abspath(albedo_path))
    folder = os.path.dirname(abs_path)
    if not os.path.isdir(folder):
        return {}

    albedo_name_lower = os.path.basename(abs_path).lower()
    albedo_stem = os.path.splitext(albedo_name_lower)[0]
    base_stem, _matched = _strip_suffix(albedo_stem, _ALBEDO_SUFFIXES)
    if not base_stem:
        return {}

    found: dict[str, str] = {}
    try:
        entries = sorted(os.listdir(folder))
    except OSError:
        return {}

    for entry in entries:
        lower = entry.lower()
        if lower == albedo_name_lower:
            continue
        stem, ext = os.path.splitext(lower)
        if ext not in _IMAGE_EXTENSIONS:
            continue
        prefix_match = None
        for sep in ("_", "-", ".", " "):
            prefix = base_stem + sep
            if stem.startswith(prefix):
                prefix_match = stem[len(prefix):]
                break
        if not prefix_match:
            continue
        for map_key, tokens in _PBR_SUFFIX_MAP:
            if map_key in found:
                continue
            if prefix_match in tokens:
                found[map_key] = os.path.join(folder, entry)
                break
    return found


def _load_image(filepath: str, non_color: bool = False):
    path = os.path.realpath(bpy.path.abspath(filepath))
    if not os.path.isfile(path):
        raise ValueError(f"No se encontró la imagen {path}")
    desired = 'Non-Color' if non_color else 'sRGB'
    # Color space belongs to the image datablock, shared by all its users.
    key = os.path.normcase(path)
    for img in bpy.data.images:
        if (img.source != 'FILE' or not img.filepath or img.packed_file
                or img.colorspace_settings.name != desired):
            continue
        location = bpy.path.abspath(img.filepath, library=img.library)
        if os.path.normcase(os.path.realpath(location)) == key and min(img.size) > 0:
            return img
    img = bpy.data.images.load(path, check_existing=False)
    try:
        if min(img.size) <= 0:
            raise ValueError(f"No se pudo leer la imagen {path}")
        img.colorspace_settings.name = desired
    except Exception:
        bpy.data.images.remove(img)
        raise
    return img


def _load_pack(path, detect):
    """Validate the whole pack before creating a material or changing any socket."""
    before = {i.as_pointer() for i in bpy.data.images}
    try:
        image = _load_image(path)
        paths = discover_pbr_sibling_maps(path) if detect else {}
        if "normal" in paths:
            paths.pop("bump", None)
        return image, {role: _load_image(p, True) for role, p in paths.items()}
    except Exception:
        for img in list(bpy.data.images):
            if img.as_pointer() not in before and not img.users:
                bpy.data.images.remove(img)
        raise


def _apply_opacity(mat, bsdf, opacity: float):
    alpha = _clamp(float(opacity), 0.0, 1.0)
    col = mat.diffuse_color
    mat.diffuse_color = (float(col[0]), float(col[1]), float(col[2]), alpha)
    if bsdf is not None:
        a_in = bsdf.inputs.get("Alpha")
        if a_in is not None and not a_in.is_linked:
            a_in.default_value = alpha
    if alpha < 0.99:
        if hasattr(mat, "blend_method"):
            try:
                mat.blend_method = 'BLEND'
            except Exception:
                pass
        if hasattr(mat, "surface_render_method"):
            try:
                mat.surface_render_method = 'BLENDED'
            except Exception:
                pass
    else:
        if hasattr(mat, "blend_method"):
            try:
                mat.blend_method = 'OPAQUE'
            except Exception:
                pass
        if hasattr(mat, "surface_render_method"):
            try:
                mat.surface_render_method = 'DITHERED'
            except Exception:
                pass


def _ensure_unique_material_name(base_name: str) -> str:
    clean = (base_name or "Sketch_Material").strip()
    candidate = clean
    idx = 1
    while bpy.data.materials.get(candidate) is not None:
        candidate = f"{clean}_{idx:02d}"
        idx += 1
    return candidate


def _get_or_create_node(nt, node_type: str, name: str, location=(0, 0)):
    existing = nt.nodes.get(name)
    if existing is not None and existing.type == node_type:
        return existing
    bl_id_map = {
        'TEX_COORD': 'ShaderNodeTexCoord',
        'MAPPING': 'ShaderNodeMapping',
        'TEX_IMAGE': 'ShaderNodeTexImage',
        'MIX': 'ShaderNodeMix',
        'NORMAL_MAP': 'ShaderNodeNormalMap',
        'BUMP': 'ShaderNodeBump',
        'BSDF_PRINCIPLED': 'ShaderNodeBsdfPrincipled',
        'OUTPUT_MATERIAL': 'ShaderNodeOutputMaterial',
    }
    node = nt.nodes.new(bl_id_map[node_type])
    node.name = name
    node.location = location
    return node


def _set_mapping_size_m(mapping_node, width_m: float, height_m: float):
    w = max(float(width_m), 0.001)
    h = max(float(height_m), 0.001)
    sc_in = mapping_node.inputs.get("Scale")
    if sc_in is None:
        return
    if sc_in.is_linked:
        return
    sx, sy, sz = sc_in.default_value
    if mapping_node.vector_type != 'TEXTURE':
        w, h = 1.0 / w, 1.0 / h
    sc_in.default_value = (-w if sx < 0 else w, -h if sy < 0 else h, sz)


def _get_mapping_size_m(mapping_node) -> tuple[float, float]:
    if mapping_node is None:
        return (1.0, 1.0)
    sc_in = mapping_node.inputs.get("Scale")
    if sc_in is None:
        return (1.0, 1.0)
    sx = abs(float(sc_in.default_value[0]))
    sy = abs(float(sc_in.default_value[1]))
    if getattr(mapping_node, "vector_type", 'POINT') == 'TEXTURE':
        return (sx if sx > 1e-6 else 1.0, sy if sy > 1e-6 else 1.0)
    return ((1.0 / sx) if sx > 1e-6 else 1.0, (1.0 / sy) if sy > 1e-6 else 1.0)


def _ensure_mapping_for_tex(nt, tex_node):
    vector = tex_node.inputs["Vector"]
    mapping = _find_mapping_node(vector)
    if mapping is not None:
        return mapping
    # Insert into the existing path, including Generated, Object and custom vectors.
    source = vector.links[0].from_socket if vector.is_linked else None
    if source is None:
        source = _get_or_create_node(nt, 'TEX_COORD', "Sketch_TexCoord", (-900, 120)).outputs["UV"]
    mapping = nt.nodes.new("ShaderNodeMapping")
    mapping.name = "Sketch_Mapping"
    mapping.location = (tex_node.location.x - 220, tex_node.location.y)
    nt.links.new(source, mapping.inputs["Vector"])
    nt.links.new(mapping.outputs["Vector"], vector)
    return mapping


def _disconnect_pack(nt, bsdf):
    """Detach only our map chains, including those built by the earlier materials panel."""
    for role, target, terminal, channel in (
        ("roughness", "Roughness", "Sketch_Roughness", None),
        ("metallic", "Metallic", "Sketch_Metallic", None),
        ("normal", "Normal", "Sketch_NormalMap", "Color"),
        ("bump", "Normal", "Sketch_BumpMap", "Height"),
    ):
        dest = bsdf.inputs.get(target)
        if dest is None or not dest.is_linked:
            continue
        link = dest.links[0]
        node = link.from_node
        if node.name != terminal:
            continue
        tex = node
        if channel:
            sock = node.inputs.get(channel)
            if sock is None or not sock.is_linked:
                continue
            tex = sock.links[0].from_node
        if tex.type != 'TEX_IMAGE' or tex.name != "Sketch_" + role.title():
            continue
        nt.links.remove(link)
        for candidate in ([node, tex] if channel else [node]):
            if not any(o.is_linked for o in candidate.outputs):
                nt.nodes.remove(candidate)


def _wire_pbr_maps(nt, bsdf, mapping_node, siblings):
    # Preserve native links. A user-authored roughness or normal takes precedence.
    _disconnect_pack(nt, bsdf)
    siblings = {k: image for k, image in siblings.items()
                if not bsdf.inputs["Normal" if k == "bump" else k.title()].is_linked}
    connected = []
    if "roughness" in siblings and "Roughness" in bsdf.inputs:
        r_tex = _get_or_create_node(nt, 'TEX_IMAGE', "Sketch_Roughness", (-420, -40))
        r_tex.image = siblings["roughness"]
        nt.links.new(mapping_node.outputs["Vector"], r_tex.inputs["Vector"])
        nt.links.new(r_tex.outputs["Color"], bsdf.inputs["Roughness"])
        connected.append("Roughness")

    if "metallic" in siblings and "Metallic" in bsdf.inputs:
        m_tex = _get_or_create_node(nt, 'TEX_IMAGE', "Sketch_Metallic", (-420, -280))
        m_tex.image = siblings["metallic"]
        nt.links.new(mapping_node.outputs["Vector"], m_tex.inputs["Vector"])
        nt.links.new(m_tex.outputs["Color"], bsdf.inputs["Metallic"])
        connected.append("Metallic")

    if "normal" in siblings and "Normal" in bsdf.inputs:
        n_tex = _get_or_create_node(nt, 'TEX_IMAGE', "Sketch_Normal", (-420, -520))
        n_tex.image = siblings["normal"]
        n_map = _get_or_create_node(nt, 'NORMAL_MAP', "Sketch_NormalMap", (-140, -520))
        nt.links.new(mapping_node.outputs["Vector"], n_tex.inputs["Vector"])
        nt.links.new(n_tex.outputs["Color"], n_map.inputs["Color"])
        nt.links.new(n_map.outputs["Normal"], bsdf.inputs["Normal"])
        connected.append("Normal")
    elif "bump" in siblings and "Normal" in bsdf.inputs:
        b_tex = _get_or_create_node(nt, 'TEX_IMAGE', "Sketch_Bump", (-420, -520))
        b_tex.image = siblings["bump"]
        b_node = _get_or_create_node(nt, 'BUMP', "Sketch_BumpMap", (-140, -520))
        b_node.inputs["Strength"].default_value = 0.35
        b_node.inputs["Distance"].default_value = 0.02
        nt.links.new(mapping_node.outputs["Vector"], b_tex.inputs["Vector"])
        nt.links.new(b_tex.outputs["Color"], b_node.inputs["Height"])
        nt.links.new(b_node.outputs["Normal"], bsdf.inputs["Normal"])
        connected.append("Bump")
    return connected


def _setup_albedo_nodes(nt, bsdf, image, width_m: float, height_m: float, tint_rgb):
    tcoord = _get_or_create_node(nt, 'TEX_COORD', "Sketch_TexCoord", (-900, 200))
    mapping = _get_or_create_node(nt, 'MAPPING', "Sketch_Mapping", (-700, 200))
    albedo = _get_or_create_node(nt, 'TEX_IMAGE', "Sketch_Albedo", (-420, 240))
    tint = _get_or_create_node(nt, 'MIX', "Sketch_Tint", (-120, 240))
    tint.data_type = 'RGBA'
    tint.blend_type = 'MULTIPLY'
    fac_in, a_in, b_in, res_out = _get_mix_rgba_sockets(tint)
    if fac_in is not None:
        fac_in.default_value = 1.0
    if b_in is not None:
        b_in.default_value = (float(tint_rgb[0]), float(tint_rgb[1]), float(tint_rgb[2]), 1.0)
    albedo.image = image
    _set_mapping_size_m(mapping, width_m, height_m)
    if not mapping.inputs["Vector"].is_linked:
        nt.links.new(tcoord.outputs["UV"], mapping.inputs["Vector"])
    nt.links.new(mapping.outputs["Vector"], albedo.inputs["Vector"])
    if a_in is not None:
        nt.links.new(albedo.outputs["Color"], a_in)
    if res_out is not None and "Base Color" in bsdf.inputs:
        nt.links.new(res_out, bsdf.inputs["Base Color"])
    return mapping, albedo, tint


def create_textured_sketch_material(
    name: str,
    albedo_path: str,
    width_m: float = 1.0,
    height_m: float = 1.0,
    tint=(1.0, 1.0, 1.0),
    opacity: float = 1.0,
    roughness: float = 0.72,
    metallic: float = 0.0,
    auto_detect_pbr: bool = True,
):
    """Crea un bpy.types.Material estándar Principled BSDF con Albedo, Tinte, Mapping en metros y PBR opcional."""
    image, maps = _load_pack(albedo_path, auto_detect_pbr)
    mat = bpy.data.materials.new(name=_ensure_unique_material_name(name))
    nt = _ensure_node_tree(mat)
    bsdf = _find_principled_bsdf(mat)
    if bsdf is None:
        bsdf = _get_or_create_node(nt, 'BSDF_PRINCIPLED', "Principled BSDF", (180, 200))
    out_node = next((n for n in nt.nodes if n.type == 'OUTPUT_MATERIAL'), None)
    if out_node is None:
        out_node = _get_or_create_node(nt, 'OUTPUT_MATERIAL', "Material Output", (480, 200))
    if not out_node.inputs["Surface"].is_linked:
        nt.links.new(bsdf.outputs["BSDF"], out_node.inputs["Surface"])

    mapping, _albedo, _tint = _setup_albedo_nodes(nt, bsdf, image, width_m, height_m, tint)
    if "Roughness" in bsdf.inputs:
        bsdf.inputs["Roughness"].default_value = _clamp(float(roughness), 0.0, 1.0)
    if "Metallic" in bsdf.inputs:
        bsdf.inputs["Metallic"].default_value = _clamp(float(metallic), 0.0, 1.0)
    mat.roughness = _clamp(float(roughness), 0.0, 1.0)
    mat.metallic = _clamp(float(metallic), 0.0, 1.0)
    mat.diffuse_color = (float(tint[0]), float(tint[1]), float(tint[2]), _clamp(float(opacity), 0.0, 1.0))
    _apply_opacity(mat, bsdf, opacity)

    connected = ["Albedo"]
    connected.extend(_wire_pbr_maps(nt, bsdf, mapping, maps))
    mat.update_tag()
    return mat, connected


def assign_texture_to_material(
    mat,
    albedo_path: str,
    width_m: float = 1.0,
    height_m: float = 1.0,
    auto_detect_pbr: bool = True,
):
    """Asigna o reemplaza la textura Albedo (y mapas PBR hermanos) en un material existente."""
    if not mat.is_editable:
        raise ValueError("Duplica el material vinculado para editarlo")
    if mat.node_tree is not None and _find_principled_bsdf(mat) is None:
        if any(n.type == 'OUTPUT_MATERIAL' and n.inputs["Surface"].is_linked
               for n in mat.node_tree.nodes):
            raise ValueError("El shader activo no admite la edición rápida con Principled BSDF")
    image, maps = _load_pack(albedo_path, auto_detect_pbr)
    nt = _ensure_node_tree(mat)
    bsdf, tint_mix, _old_tex, _old_map = _find_albedo_chain(mat)
    if bsdf is None:
        bsdf = _get_or_create_node(nt, 'BSDF_PRINCIPLED', "Principled BSDF", (180, 200))
        out_node = next((n for n in nt.nodes if n.type == 'OUTPUT_MATERIAL'), None)
        if out_node is None:
            out_node = _get_or_create_node(nt, 'OUTPUT_MATERIAL', "Material Output", (480, 200))
        nt.links.new(bsdf.outputs["BSDF"], out_node.inputs["Surface"])

    # Preserve existing tint if already tinted; otherwise use neutral white so the texture isn't darkened.
    tint_rgb = (1.0, 1.0, 1.0)
    if tint_mix is not None:
        _fac, a_in, b_in, _res = _get_mix_rgba_sockets(tint_mix)
        target = b_in if (a_in is not None and a_in.is_linked) else a_in
        if target is not None and not target.is_linked:
            tint_rgb = tuple(float(c) for c in target.default_value[:3])

    mapping, _albedo, _tint = _setup_albedo_nodes(nt, bsdf, image, width_m, height_m, tint_rgb)
    connected = ["Albedo"]
    connected.extend(_wire_pbr_maps(nt, bsdf, mapping, maps))
    mat.update_tag()
    _tag_redraw_view3d()
    return connected


def clear_texture_from_material(mat):
    """Quita la textura Albedo manteniendo el color/tinte sólido del material."""
    if mat is None or getattr(mat, "node_tree", None) is None:
        return
    nt = mat.node_tree
    bsdf, tint_mix, albedo_tex, _mapping = _find_albedo_chain(mat)
    if bsdf is None:
        return
    if albedo_tex is None:
        return
    _disconnect_pack(nt, bsdf)
    rgb = _read_material_color_readonly(mat)
    base_in = bsdf.inputs.get("Base Color")
    if base_in is not None:
        for link in tuple(base_in.links):
            nt.links.remove(link)
        base_in.default_value = (rgb[0], rgb[1], rgb[2], 1.0)
    mat.diffuse_color = (rgb[0], rgb[1], rgb[2], float(mat.diffuse_color[3]))
    for node in (tint_mix, albedo_tex):
        if (node is not None and node.name in {"Sketch_Tint", "Sketch_Albedo"}
                and not any(o.is_linked for o in node.outputs)):
            nt.nodes.remove(node)
    mat.update_tag()
    _tag_redraw_view3d()


def _read_material_color_readonly(mat) -> tuple[float, float, float]:
    if mat is None:
        return (0.91, 0.91, 0.89)
    bsdf, tint_mix, _tex, _map = _find_albedo_chain(mat)
    if tint_mix is not None:
        _fac, a_in, b_in, _res = _get_mix_rgba_sockets(tint_mix)
        target = b_in if (a_in is not None and a_in.is_linked) else a_in
        if target is not None and not target.is_linked:
            return tuple(float(c) for c in target.default_value[:3])
    if bsdf is not None:
        base_in = bsdf.inputs.get("Base Color")
        if base_in is not None and not base_in.is_linked:
            return tuple(float(c) for c in base_in.default_value[:3])
    c = mat.diffuse_color
    return (float(c[0]), float(c[1]), float(c[2]))


def _read_material_opacity_readonly(mat) -> float:
    if mat is None:
        return 1.0
    bsdf = _find_principled_bsdf(mat)
    if bsdf is not None:
        a_in = bsdf.inputs.get("Alpha")
        if a_in is not None and not a_in.is_linked:
            return _clamp(float(a_in.default_value), 0.0, 1.0)
    return _clamp(float(mat.diffuse_color[3]), 0.0, 1.0)


def _find_normal_strength_socket(bsdf):
    if bsdf is None:
        return None
    n_in = bsdf.inputs.get("Normal")
    if n_in is None or not n_in.is_linked:
        return None
    node = n_in.links[0].from_node
    if node.type in {'NORMAL_MAP', 'BUMP'}:
        return node.inputs.get("Strength")
    return None


def inspect_material_pbr_summary(mat) -> dict:
    """Inspección estrictamente de solo lectura para mostrar el estado PBR en el panel."""
    bsdf, _tint, tex_node, mapping = _find_albedo_chain(mat)
    has_texture = tex_node is not None and tex_node.image is not None
    w_m, h_m = _get_mapping_size_m(mapping) if mapping is not None else (1.0, 1.0)
    maps = []
    if has_texture:
        maps.append("Albedo")
    rough_sock = bsdf.inputs.get("Roughness") if bsdf is not None else None
    metal_sock = bsdf.inputs.get("Metallic") if bsdf is not None else None
    trans_sock = (bsdf.inputs.get("Transmission Weight") or bsdf.inputs.get("Transmission")) if bsdf is not None else None
    normal_sock = bsdf.inputs.get("Normal") if bsdf is not None else None
    if rough_sock is not None and rough_sock.is_linked:
        maps.append("Roughness")
    if metal_sock is not None and metal_sock.is_linked:
        maps.append("Metallic")
    if normal_sock is not None and normal_sock.is_linked:
        src = normal_sock.links[0].from_node
        maps.append("Bump" if src.type == 'BUMP' else "Normal")
    return {
        "has_bsdf": bsdf is not None,
        "has_texture": has_texture,
        "image_name": tex_node.image.name if has_texture else "",
        "width_m": w_m,
        "height_m": h_m,
        "maps": maps,
        "bsdf": bsdf,
        "roughness_sock": rough_sock,
        "metallic_sock": metal_sock,
        "transmission_sock": trans_sock,
        "normal_strength_sock": _find_normal_strength_socket(bsdf),
    }


def list_model_materials(scene, include_unused: bool = False):
    """Lista materiales únicos usados en la escena (sin crear ni modificar datos)."""
    seen = {}
    if scene is not None:
        for obj in scene.objects:
            for slot in obj.material_slots:
                mat = slot.material
                if mat is not None and not mat.name.startswith("_"):
                    seen[mat.name] = mat
    if include_unused:
        for mat in bpy.data.materials:
            if mat is not None and not mat.name.startswith("_"):
                seen.setdefault(mat.name, mat)
    return [seen[k] for k in sorted(seen.keys())]


def _material_page(snaps, scene):
    materials = list_model_materials(scene, include_unused=snaps.mat_show_all_library)
    query = snaps.mat_search.strip().casefold()
    if query:
        materials = [m for m in materials if query in m.name.casefold()]
    size = 12
    pages = max(1, (len(materials) + size - 1) // size)
    page = min(snaps.mat_page, pages)
    return materials[(page - 1) * size:page * size], page, pages


# --- Getters de solo lectura y Setters en vivo para SketchSnapSettings ---

def get_mat_edit_color(snaps):
    return _read_material_color_readonly(getattr(snaps, "active_paint_material", None))


def set_mat_edit_color(snaps, value):
    mat = getattr(snaps, "active_paint_material", None)
    if mat is None:
        return
    r, g, b = _clamp(float(value[0]), 0.0, 1.0), _clamp(float(value[1]), 0.0, 1.0), _clamp(float(value[2]), 0.0, 1.0)
    alpha = float(mat.diffuse_color[3])
    mat.diffuse_color = (r, g, b, alpha)

    nt = getattr(mat, "node_tree", None)
    if nt is not None:
        bsdf, tint_mix, albedo_tex, _mapping = _find_albedo_chain(mat)
        if tint_mix is not None:
            _fac, a_in, b_in, _res = _get_mix_rgba_sockets(tint_mix)
            target = b_in if (a_in is not None and a_in.is_linked) else a_in
            if target is not None and not target.is_linked:
                target.default_value = (r, g, b, 1.0)
        elif bsdf is not None and albedo_tex is not None:
            # Non-destructive splice so native Blender textures keep their original links & PBR maps.
            base_in = bsdf.inputs.get("Base Color")
            if base_in is not None and base_in.is_linked:
                orig_from = base_in.links[0].from_socket
                tint = _get_or_create_node(nt, 'MIX', "Sketch_Tint", (bsdf.location[0] - 200, bsdf.location[1] + 60))
                tint.data_type = 'RGBA'
                tint.blend_type = 'MULTIPLY'
                fac_in, a_in, b_in, res_out = _get_mix_rgba_sockets(tint)
                if fac_in is not None:
                    fac_in.default_value = 1.0
                if a_in is not None:
                    nt.links.new(orig_from, a_in)
                if b_in is not None:
                    b_in.default_value = (r, g, b, 1.0)
                if res_out is not None:
                    nt.links.new(res_out, base_in)
        elif bsdf is not None:
            base_in = bsdf.inputs.get("Base Color")
            if base_in is not None and not base_in.is_linked:
                base_in.default_value = (r, g, b, 1.0)
    mat.update_tag()
    _tag_redraw_view3d()


def get_mat_edit_opacity(snaps):
    return _read_material_opacity_readonly(getattr(snaps, "active_paint_material", None))


def set_mat_edit_opacity(snaps, value):
    mat = getattr(snaps, "active_paint_material", None)
    if mat is None:
        return
    bsdf = _find_principled_bsdf(mat)
    _apply_opacity(mat, bsdf, float(value))
    mat.update_tag()
    _tag_redraw_view3d()


def get_mat_edit_width_m(snaps):
    mat = getattr(snaps, "active_paint_material", None)
    if mat is None:
        return 1.0
    _bsdf, _tint, _tex, mapping = _find_albedo_chain(mat)
    return _get_mapping_size_m(mapping)[0]


def get_mat_edit_height_m(snaps):
    mat = getattr(snaps, "active_paint_material", None)
    if mat is None:
        return 1.0
    _bsdf, _tint, _tex, mapping = _find_albedo_chain(mat)
    return _get_mapping_size_m(mapping)[1]


def _set_material_texture_size(snaps, new_w=None, new_h=None):
    mat = getattr(snaps, "active_paint_material", None)
    if mat is None:
        return
    nt = getattr(mat, "node_tree", None)
    if nt is None:
        return
    _bsdf, _tint, tex_node, mapping = _find_albedo_chain(mat)
    if tex_node is None:
        return
    if mapping is None:
        mapping = _ensure_mapping_for_tex(nt, tex_node)
    old_w, old_h = _get_mapping_size_m(mapping)
    if new_w is not None:
        w = max(float(new_w), 0.01)
        if getattr(snaps, "mat_edit_lock_aspect", True) and old_w > 1e-6:
            h = max(old_h * (w / old_w), 0.01)
        else:
            h = old_h
    else:
        h = max(float(new_h), 0.01)
        if getattr(snaps, "mat_edit_lock_aspect", True) and old_h > 1e-6:
            w = max(old_w * (h / old_h), 0.01)
        else:
            w = old_w
    _set_mapping_size_m(mapping, w, h)
    mat.update_tag()
    _tag_redraw_view3d()


def set_mat_edit_width_m(snaps, value):
    _set_material_texture_size(snaps, new_w=value)


def set_mat_edit_height_m(snaps, value):
    _set_material_texture_size(snaps, new_h=value)


# --- Operadores ---

class SKETCH_OT_select_model_material(bpy.types.Operator):
    """Activa un material existente para el Bote de Pintura y el editor rápido"""

    bl_idname = "sketch_mode.select_model_material"
    bl_label = "Seleccionar Material"
    bl_options = {'INTERNAL'}

    material_name: bpy.props.StringProperty()

    def execute(self, context):
        mat = bpy.data.materials.get(self.material_name)
        if mat is None:
            return {'CANCELLED'}
        set_active_paint_material(context, mat)
        if context.area is not None:
            context.area.tag_redraw()
        return {'FINISHED'}


class SKETCH_OT_create_textured_material(bpy.types.Operator):
    """Crea un material Principled BSDF desde una imagen (detecta mapas PBR hermanos en la misma carpeta)"""

    bl_idname = "sketch_mode.create_textured_material"
    bl_label = "Crear Material desde Imagen / PBR"
    bl_options = {'REGISTER', 'UNDO'}

    filepath: bpy.props.StringProperty(subtype='FILE_PATH')
    filter_glob: bpy.props.StringProperty(
        default="*.png;*.jpg;*.jpeg;*.tif;*.tiff;*.bmp;*.webp;*.exr",
        options={'HIDDEN'},
    )
    mat_name: bpy.props.StringProperty(name="Nombre", default="")
    width_m: bpy.props.FloatProperty(name="Ancho (m)", default=1.0, min=0.05, max=100.0, precision=2)
    height_m: bpy.props.FloatProperty(name="Alto (m)", default=1.0, min=0.05, max=100.0, precision=2)
    auto_detect_pbr: bpy.props.BoolProperty(
        name="Detectar mapas PBR",
        description="Conecta automáticamente mapas Roughness, Metallic, Normal y Bump de la misma carpeta para Cycles/EEVEE",
        default=True,
    )
    roughness: bpy.props.FloatProperty(name="Rugosidad", min=0.0, max=1.0, default=0.72)
    metallic: bpy.props.FloatProperty(name="Metálico", min=0.0, max=1.0, default=0.0)

    def invoke(self, context, _event):
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        if not self.filepath:
            self.report({'ERROR'}, "Selecciona una imagen de textura")
            return {'CANCELLED'}
        abs_path = os.path.abspath(bpy.path.abspath(self.filepath))
        if not os.path.isfile(abs_path):
            self.report({'ERROR'}, f"Archivo no encontrado: {abs_path}")
            return {'CANCELLED'}
        stem = os.path.splitext(os.path.basename(abs_path))[0]
        base_stem, _ = _strip_suffix(stem.lower(), _ALBEDO_SUFFIXES)
        name = self.mat_name.strip() or f"Sketch_{base_stem.title()}"
        try:
            mat, connected = create_textured_sketch_material(
                name=name,
                albedo_path=abs_path,
                width_m=self.width_m,
                height_m=self.height_m,
                roughness=self.roughness,
                metallic=self.metallic,
                auto_detect_pbr=self.auto_detect_pbr,
            )
        except (OSError, RuntimeError, ValueError) as error:
            self.report({'WARNING'}, str(error))
            return {'CANCELLED'}
        set_active_paint_material(context, mat)
        self.report({'INFO'}, f"Material '{mat.name}' creado ({', '.join(connected)})")
        _tag_redraw_view3d()
        return {'FINISHED'}


class SKETCH_OT_assign_material_texture(bpy.types.Operator):
    """Carga o reemplaza la textura Albedo (y mapas PBR) del material activo"""

    bl_idname = "sketch_mode.assign_material_texture"
    bl_label = "Asignar Textura a Material"
    bl_options = {'REGISTER', 'UNDO'}

    filepath: bpy.props.StringProperty(subtype='FILE_PATH')
    filter_glob: bpy.props.StringProperty(
        default="*.png;*.jpg;*.jpeg;*.tif;*.tiff;*.bmp;*.webp;*.exr",
        options={'HIDDEN'},
    )
    width_m: bpy.props.FloatProperty(name="Ancho (m)", default=1.0, min=0.05, max=100.0, precision=2)
    height_m: bpy.props.FloatProperty(name="Alto (m)", default=1.0, min=0.05, max=100.0, precision=2)
    auto_detect_pbr: bpy.props.BoolProperty(name="Detectar mapas PBR", default=True)

    def invoke(self, context, _event):
        snaps = getattr(context.scene, "sketch_snaps", None)
        if snaps is None or snaps.active_paint_material is None:
            self.report({'INFO'}, "Selecciona primero un material activo")
            return {'CANCELLED'}
        self.width_m = get_mat_edit_width_m(snaps)
        self.height_m = get_mat_edit_height_m(snaps)
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        snaps = getattr(context.scene, "sketch_snaps", None)
        mat = snaps.active_paint_material if snaps is not None else None
        if mat is None:
            return {'CANCELLED'}
        if not self.filepath:
            return {'CANCELLED'}
        abs_path = os.path.abspath(bpy.path.abspath(self.filepath))
        if not os.path.isfile(abs_path):
            self.report({'ERROR'}, f"Archivo no encontrado: {abs_path}")
            return {'CANCELLED'}
        try:
            connected = assign_texture_to_material(
                mat,
                abs_path,
                width_m=self.width_m,
                height_m=self.height_m,
                auto_detect_pbr=self.auto_detect_pbr,
            )
        except (OSError, RuntimeError, ValueError) as error:
            self.report({'WARNING'}, str(error))
            return {'CANCELLED'}
        self.report({'INFO'}, f"Textura actualizada en '{mat.name}' ({', '.join(connected)})")
        return {'FINISHED'}


class SKETCH_OT_clear_material_texture(bpy.types.Operator):
    """Quita la textura del material activo conservando su color"""

    bl_idname = "sketch_mode.clear_material_texture"
    bl_label = "Quitar Textura"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        snaps = getattr(context.scene, "sketch_snaps", None)
        mat = snaps.active_paint_material if snaps is not None else None
        if mat is None:
            return {'CANCELLED'}
        clear_texture_from_material(mat)
        return {'FINISHED'}


class SKETCH_OT_duplicate_paint_material(bpy.types.Operator):
    """Duplica el material activo y lo deja listo para editar"""

    bl_idname = "sketch_mode.duplicate_paint_material"
    bl_label = "Duplicar Material"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        snaps = getattr(context.scene, "sketch_snaps", None)
        mat = snaps.active_paint_material if snaps is not None else None
        if mat is None:
            return {'CANCELLED'}
        dup = mat.copy()
        set_active_paint_material(context, dup)
        _tag_redraw_view3d()
        return {'FINISHED'}


# --- Panel dedicado de Materiales en la barra N -> BlendSketch ---

class VIEW3D_PT_blendsketch_materials(bpy.types.Panel):
    """Panel estilo SketchUp para explorar, crear y editar materiales nativos de Blender"""

    bl_label = "Materiales (Paint Bucket)"
    bl_idname = "VIEW3D_PT_blendsketch_materials"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "BlendSketch"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        layout = self.layout
        snaps = getattr(context.scene, "sketch_snaps", None)
        if snaps is None:
            return

        # Lectura estrictamente pasiva: nunca crear materiales dentro de draw().
        active_mat = snaps.active_paint_material

        top = layout.column(align=True)
        row_sel = top.row(align=True)
        row_sel.prop(snaps, "active_paint_material", text="")
        row_sel.operator("sketch_mode.create_paint_material", text="", icon='ADD')
        row_sel.operator("sketch_mode.create_textured_material", text="", icon='IMAGE_DATA')
        dup_sub = row_sel.row(align=True)
        dup_sub.enabled = active_mat is not None
        dup_sub.operator("sketch_mode.duplicate_paint_material", text="", icon='DUPLICATE')

        op_pt = top.operator(
            "wm.tool_set_by_id",
            text="Activar Bote de Pintura (K | Alt = Gotero)",
            icon='BRUSH_DATA',
        )
        op_pt.name = "sketch_mode.paint_tool"

        layout.separator()
        tabs = layout.row(align=True)
        tabs.prop(snaps, "material_browser_tab", expand=True)

        box = layout.box()
        if snaps.material_browser_tab == 'MODEL':
            hdr = box.row(align=True)
            hdr.prop(snaps, "mat_show_all_library", text="Mostrar sin usar")
            box.prop(snaps, "mat_search", text="", icon='VIEWZOOM')
            mats, page, pages = _material_page(snaps, context.scene)
            if pages > 1:
                nav = box.row(align=True)
                for step, icon in ((-1, 'TRIA_LEFT'), (1, 'TRIA_RIGHT')):
                    if step == 1:
                        nav.label(text=f"{page} / {pages}")
                    arrow = nav.row(align=True)
                    arrow.enabled = 1 <= page + step <= pages
                    op = arrow.operator("wm.context_set_int", text="", icon=icon)
                    op.data_path = "scene.sketch_snaps.mat_page"
                    op.value = page + step
            if not mats:
                box.label(text="Sin coincidencias" if snaps.mat_search.strip() else "Sin materiales asignados aún", icon='INFO')
            else:
                col = box.column(align=True)
                for mat in mats:
                    summary = inspect_material_pbr_summary(mat)
                    if summary["has_texture"]:
                        icon = 'IMAGE_DATA'
                    elif _read_material_opacity_readonly(mat) < 0.99:
                        icon = 'MOD_OPACITY'
                    else:
                        icon = 'MATERIAL'
                    op = col.operator(
                        "sketch_mode.select_model_material",
                        text=mat.name,
                        icon=icon,
                        depress=(mat == active_mat),
                    )
                    op.material_name = mat.name
            op_def = box.operator(
                "sketch_mode.select_paint_preset",
                text="Sin Pintar / Arcilla Default",
                icon='LOOP_BACK',
            )
            op_def.preset = "DEFAULT"
        else:
            grid = box.grid_flow(row_major=True, columns=2, even_columns=True, align=True)
            for p_code, p_name, _rgba, _r, _m in ARCHITECTURAL_MATERIAL_PRESETS:
                short_lbl = p_name.replace("Sketch_", "")
                op_pr = grid.operator("sketch_mode.select_paint_preset", text=short_lbl)
                op_pr.preset = p_code
            op_def = box.operator(
                "sketch_mode.select_paint_preset",
                text="Sin Pintar / Arcilla Default",
                icon='LOOP_BACK',
            )
            op_def.preset = "DEFAULT"
            b_row = box.row(align=True)
            b_row.operator("sketch_mode.create_paint_material", text="Color...", icon='ADD')
            b_row.operator("sketch_mode.create_textured_material", text="Imagen / PBR...", icon='FILE_IMAGE')

        if active_mat is None:
            return

        if not active_mat.is_editable:
            layout.label(text="Duplica el material vinculado para editarlo", icon='INFO')
            return
        summary = inspect_material_pbr_summary(active_mat)
        ed = layout.box()
        ehdr = ed.row(align=True)
        ehdr.label(text=active_mat.name, icon='MATERIAL')
        ehdr.operator("sketch_mode.assign_material_texture", text="Textura", icon='FILE_IMAGE')
        if summary["has_texture"]:
            ehdr.operator("sketch_mode.clear_material_texture", text="", icon='X')

        ecol = ed.column(align=True)
        ecol.prop(snaps, "mat_edit_color", text="Color / Tinte")
        ecol.prop(snaps, "mat_edit_opacity", text="Opacidad", slider=True)

        if summary["has_texture"]:
            ecol.separator()
            ecol.label(text=f"Imagen: {summary['image_name']}", icon='IMAGE_DATA')
            srow = ecol.row(align=True)
            mapping = _find_albedo_chain(active_mat)[3]
            srow.enabled = mapping is None or not mapping.inputs["Scale"].is_linked
            srow.prop(snaps, "mat_edit_width_m", text="Ancho (m)")
            srow.prop(snaps, "mat_edit_height_m", text="Alto (m)")
            srow.prop(
                snaps,
                "mat_edit_lock_aspect",
                text="",
                icon='LOCKED' if snaps.mat_edit_lock_aspect else 'UNLOCKED',
                toggle=True,
            )

        if summary["has_bsdf"]:
            ed.separator()
            pbr_hdr = ed.row(align=True)
            pbr_hdr.prop(
                snaps,
                "mat_show_pbr_details",
                icon='TRIA_DOWN' if snaps.mat_show_pbr_details else 'TRIA_RIGHT',
                emboss=False,
                text="Ajustes PBR (Cycles / EEVEE)",
            )
            if snaps.mat_show_pbr_details:
                pcol = ed.column(align=True)
                if summary["maps"]:
                    pcol.label(text="Mapas: " + ", ".join(summary["maps"]), icon='NODETREE')
                rs = summary["roughness_sock"]
                if rs is not None:
                    rrow = pcol.row()
                    rrow.enabled = not rs.is_linked
                    rrow.prop(rs, "default_value", text="Roughness", slider=True)
                ms = summary["metallic_sock"]
                if ms is not None:
                    mrow = pcol.row()
                    mrow.enabled = not ms.is_linked
                    mrow.prop(ms, "default_value", text="Metallic", slider=True)
                ts = summary["transmission_sock"]
                if ts is not None:
                    trow = pcol.row()
                    trow.enabled = not ts.is_linked
                    trow.prop(ts, "default_value", text="Transmission", slider=True)
                ns = summary["normal_strength_sock"]
                if ns is not None:
                    pcol.prop(ns, "default_value", text="Fuerza Normal / Bump", slider=True)


MATERIAL_CLASSES = (
    SKETCH_OT_select_model_material,
    SKETCH_OT_create_textured_material,
    SKETCH_OT_assign_material_texture,
    SKETCH_OT_clear_material_texture,
    SKETCH_OT_duplicate_paint_material,
    VIEW3D_PT_blendsketch_materials,
)
