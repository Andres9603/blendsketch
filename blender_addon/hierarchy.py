import base64
import json
import hashlib
import bpy
from bpy.app.handlers import persistent
from mathutils import Matrix, Vector

from . import sketch_core

# Instancia global en memoria del motor topológico en Rust
KERNEL = sketch_core.SketchKernel()

# Mapa sesión actual: `ctx_id -> mesh.name` para distinguir copias vinculadas (Alt+D) de independientes (Shift+D)
_CTX_MESH_OWNER: dict[int, str] = {}
_CTX_BLOBS: dict[int, str] = {}

# Pila jerárquica de contextos abiertos para edición (nombres de objetos SketchGroup / Component)
_EDIT_CONTEXT_STACK: list[str] = []

# Respaldo de `shading.color_type` de las vistas 3D al activar la atenuación del resto de la escena
_SAVED_SHADING_MODES: dict[int, str] = {}

# Respaldo de la herramienta nativa de Blender activa antes de entrar al modo edición de un SketchGroup
_SAVED_BLENDER_TOOL_ID: str = "builtin.select_box"

# Objetos externos ocultados temporalmente por `Hide Rest of Model` mientras se edita un SketchGroup
_TEMP_ISOLATED_HIDDEN_OBJS: set[str] = set()

# Tipos de objetos geométricos que pueden aislarse sin apagar luces (`LIGHT`) ni cámaras (`CAMERA`)
_ISOLATABLE_OBJECT_TYPES = {
    'MESH', 'CURVE', 'SURFACE', 'META', 'FONT', 'GPENCIL', 'GREASEPENCIL', 'EMPTY'
}

# Guardia anti-reentrada al promover la selección de hijos cerrados a su SketchGroup contenedor
_NORMALIZING_SELECTION: bool = False

# Seguimiento ligero de Planos de Corte (`SketchSectionPlane`) para actualizar el recorte en vivo al moverlos
_REFRESHING_SECTIONS: bool = False
_SECTION_CLIPS_BY_MESH: dict[int, list] = {}
_SECTION_CONFLICTS: dict[int, str] = {}
_SECTIONS_NEED_RESTORE = True

# Presets arquitectónicos listos para usar con `Paint Bucket`:
# `(id_interno, nombre_visible, rgba_base, roughness, metallic)`
ARCHITECTURAL_MATERIAL_PRESETS = (
    ("CONCRETO", "Sketch_Concreto", (0.56, 0.57, 0.58, 1.0), 0.85, 0.0),
    ("LADRILLO", "Sketch_Ladrillo", (0.68, 0.27, 0.18, 1.0), 0.82, 0.0),
    ("MADERA", "Sketch_Madera", (0.58, 0.36, 0.18, 1.0), 0.60, 0.0),
    ("VIDRIO", "Sketch_Vidrio", (0.66, 0.85, 0.96, 0.36), 0.06, 0.0),
    ("METAL", "Sketch_Metal", (0.18, 0.20, 0.23, 1.0), 0.30, 0.88),
    ("ESTUCO", "Sketch_Estuco", (0.94, 0.93, 0.90, 1.0), 0.78, 0.0),
    ("CESPED", "Sketch_Cesped", (0.24, 0.52, 0.19, 1.0), 0.90, 0.0),
    ("AGUA", "Sketch_Agua", (0.16, 0.56, 0.76, 0.65), 0.08, 0.0),
)


def is_sketch_section_plane(obj) -> bool:
    return bool(obj is not None and obj.get("is_sketch_section_plane", False))


def is_sketch_component(obj) -> bool:
    if not is_sketch_object(obj):
        return False
    if obj.get("is_sketch_component", False):
        return True
    return bool(obj.data is not None and (obj.data.get("is_sketch_component", False) or obj.data.users > 1))


def mark_as_sketch_component(obj, definition_name: str, description: str = ""):
    if not is_sketch_object(obj):
        return
    clean_name = (definition_name or obj.name or "SketchComponent").strip()
    obj["is_sketch_component"] = True
    obj["sketch_component_def"] = clean_name
    if description:
        obj["sketch_component_desc"] = description
    if obj.data is not None:
        obj.data["is_sketch_component"] = True
        obj.data["sketch_component_def"] = clean_name
        if description:
            obj.data["sketch_component_desc"] = description


def list_scene_component_definitions() -> list[tuple[str, object, int]]:
    """Lista `(nombre_definicion, objeto_representante, num_instancias)` de todos los Componentes Sketch en el archivo."""
    by_mesh: dict[str, list] = {}
    for obj in bpy.data.objects:
        if is_sketch_component(obj) and obj.data is not None:
            by_mesh.setdefault(obj.data.name, []).append(obj)
    out = []
    for _mname, objs in sorted(by_mesh.items()):
        rep = objs[0]
        def_name = str(rep.data.get("sketch_component_def", rep.get("sketch_component_def", rep.name)))
        out.append((def_name, rep, len(objs)))
    return out


def create_principled_sketch_material(name: str, rgba: tuple[float, float, float, float], roughness: float = 0.78, metallic: float = 0.0):
    mat = bpy.data.materials.get(name)
    if mat is None:
        mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    mat.diffuse_color = (float(rgba[0]), float(rgba[1]), float(rgba[2]), float(rgba[3]))
    mat.roughness = float(roughness)
    mat.metallic = float(metallic)
    if rgba[3] < 0.99:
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
    if mat.node_tree is not None:
        bsdf = next((n for n in mat.node_tree.nodes if n.type == 'BSDF_PRINCIPLED'), None)
        if bsdf is not None:
            if "Base Color" in bsdf.inputs:
                bsdf.inputs["Base Color"].default_value = (float(rgba[0]), float(rgba[1]), float(rgba[2]), 1.0)
            if "Roughness" in bsdf.inputs:
                bsdf.inputs["Roughness"].default_value = float(roughness)
            if "Metallic" in bsdf.inputs:
                bsdf.inputs["Metallic"].default_value = float(metallic)
            if "Alpha" in bsdf.inputs:
                bsdf.inputs["Alpha"].default_value = float(rgba[3])
    return mat


def ensure_default_sketch_material():
    """Material arcilla arquitectónica neutra reservado para el slot `0` (caras aún no pintadas individualmente)."""
    mat = bpy.data.materials.get("Sketch_Default")
    if mat is None:
        mat = create_principled_sketch_material("Sketch_Default", (0.91, 0.91, 0.89, 1.0), roughness=0.80, metallic=0.0)
    return mat


def get_or_create_preset_material(preset_code: str):
    code = preset_code.strip().upper()
    for p_id, mat_name, rgba, rough, metal in ARCHITECTURAL_MATERIAL_PRESETS:
        if p_id == code:
            return create_principled_sketch_material(mat_name, rgba, roughness=rough, metallic=metal)
    return ensure_default_sketch_material()


_DEFAULT_PAINT = next(item for item in ARCHITECTURAL_MATERIAL_PRESETS if item[0] == "LADRILLO")


def get_active_paint_material(context=None, *, create=True):
    """El dibujo del cursor y el gizmo solo pueden consultar datos existentes."""
    ctx = context if context is not None else bpy.context
    scene = getattr(ctx, "scene", None)
    snaps = getattr(scene, "sketch_snaps", None) if scene is not None else None
    if snaps is not None:
        m = getattr(snaps, "active_paint_material", None)
        if m is not None:
            return m
    code, name, *_ = _DEFAULT_PAINT
    existing = bpy.data.materials.get(name)
    if existing is not None or not create:
        return existing
    return get_or_create_preset_material(code)


def paint_preview_rgb(context=None):
    """Color de la gota y del contorno antes del primer clic, sin crear materiales."""
    mat = get_active_paint_material(context, create=False)
    return tuple(mat.diffuse_color[:3]) if mat is not None else _DEFAULT_PAINT[2][:3]


def set_active_paint_material(context, mat):
    scene = getattr(context, "scene", None)
    snaps = getattr(scene, "sketch_snaps", None) if scene is not None else None
    if snaps is not None:
        snaps.active_paint_material = mat


def ensure_material_slot_on_object(obj, mat) -> int:
    """Garantiza que el slot `0` sea el material base/grupo y devuelve el índice `>= 1` (o `0` si `mat` es `None`/`Sketch_Default`) para caras pintadas."""
    if obj is None or obj.data is None:
        return 0
    if mat is None or mat.name == "Sketch_Default":
        return 0
    mesh = obj.data
    if len(mesh.materials) == 0:
        mesh.materials.append(ensure_default_sketch_material())
    elif mesh.materials[0] is None:
        mesh.materials[0] = ensure_default_sketch_material()

    for idx in range(1, len(mesh.materials)):
        if mesh.materials[idx] == mat:
            return idx
    mesh.materials.append(mat)
    return len(mesh.materials) - 1


def set_group_default_material(obj, mat):
    """Pinta un `SketchGroup` cerrado desde fuera asignando su slot `0` (afecta solo a caras no pintadas individualmente, igual que SketchUp)."""
    if obj is None or obj.data is None:
        return
    eff_mat = mat if mat is not None else ensure_default_sketch_material()
    mesh = obj.data
    if len(mesh.materials) == 0:
        mesh.materials.append(eff_mat)
    else:
        mesh.materials[0] = eff_mat
    # El slot 0 pertenece al Mesh, también en duplicados vinculados de Blender.
    obj["sketch_group_material"] = eff_mat.name
    if mesh.users > 1:
        for other in bpy.data.objects:
            if other != obj and other.data == mesh and is_sketch_object(other):
                other["sketch_group_material"] = eff_mat.name


def copy_material_slots(src_obj, dst_obj):
    if src_obj is None or dst_obj is None or src_obj.data is None or dst_obj.data is None:
        return
    if len(src_obj.data.materials) == 0:
        return
    dst_obj.data.materials.clear()
    for m in src_obj.data.materials:
        dst_obj.data.materials.append(m)


def get_section_plane_world_ray(sec_obj) -> tuple[Vector, Vector]:
    """Devuelve `(punto_mundo, normal_semiespacio_conservado_mundo)` de un `SketchSectionPlane`."""
    mw = get_effective_world_matrix(sec_obj)
    pw = mw.translation.copy()
    nw = (mw.to_3x3().inverted_safe().transposed() @ Vector((0.0, 0.0, 1.0))).normalized()
    if nw.length < 0.5:
        nw = Vector((0.0, 0.0, 1.0))
    if bool(sec_obj.get("section_reversed", False)):
        nw = -nw
    return pw, nw


def _active_section_planes():
    """Resolver visibilidad y transformaciones una sola vez por actualización."""
    snaps = getattr(getattr(bpy.context, "scene", None), "sketch_snaps", None)
    if not getattr(snaps, "enable_section_cuts", True):
        return []
    scene = getattr(bpy.context, "scene", None)
    if scene is None:
        return []
    return [(sec.parent if is_sketch_group(sec.parent) else None, *get_section_plane_world_ray(sec))
            for sec in scene.objects if is_sketch_section_plane(sec)
            and sec.get("section_active", True) and not sec.hide_get()]


def get_local_clip_planes_for_object(obj, planes=None) -> list[tuple[list[float], list[float]]]:
    """Planos activos en espacio local, incluidos los heredados por subgrupos."""
    if not is_sketch_object(obj):
        return []
    if planes is None:
        planes = _active_section_planes()
    applicable = [(p, n) for scope, p, n in planes if scope is None or is_descendant_of(obj, scope)]
    if not applicable:
        return []
    world = get_effective_world_matrix(obj)
    inv_m = world.inverted_safe()
    inv_3 = inv_m.to_3x3()
    m3_t = world.to_3x3().transposed()
    local_planes = []
    for pw, nw in applicable:
        pl = inv_m @ pw
        # Para preservar `(x_w - p_w) . n_w >= 0` bajo `x_w = M x_l`: `(x_l - p_l) . (M^T n_w) >= 0`
        nl = (m3_t @ nw).normalized()
        if nl.length < 0.5:
            nl = (inv_3 @ nw).normalized()
        if nl.length > 0.5:
            local_planes.append(([float(pl.x), float(pl.y), float(pl.z)], [float(nl.x), float(nl.y), float(nl.z)]))
    return local_planes


def _clip_key(clips):
    # A plane can slide along its tangent without changing the retained half-space.
    # Compare equations, not the position of the handle or the order of the planes.
    return tuple(sorted(set(
        (*normal, sum(x * n for x, n in zip(point, normal)))
        for point, normal in clips
    )))


def _choose_section_source(candidates, edit):
    """A linked Mesh has one export. Choose independently of names or scene order."""
    if len(candidates) == 1:
        obj, clips = candidates[0]
        return obj, clips, False
    ranked = []
    for obj, clips in candidates:
        key = _clip_key(clips)
        priority = (obj == edit, is_descendant_of(obj, edit), len(key), key)
        ranked.append((priority, obj, clips))
    priority, obj, clips = max(ranked, key=lambda item: item[0])
    conflict = any(item[0][-1] != priority[-1] for item in ranked)
    return obj, clips, conflict


def _resolve_section_export(candidates, edit):
    source, clips, conflict = _choose_section_source(candidates, edit)
    key = source.data.as_pointer()
    if conflict:
        _SECTION_CONFLICTS[key] = source.name
    else:
        _SECTION_CONFLICTS.pop(key, None)
    return source, clips


def section_conflict_source(obj):
    if is_sketch_object(obj) and obj.data.users > 1:
        return _SECTION_CONFLICTS.get(obj.data.as_pointer())
    return None


def displayed_clip_planes(obj):
    """Return the actual mesh export for overlays. DXF still uses object scope."""
    return _SECTION_CLIPS_BY_MESH.get(obj.data.as_pointer(), [])


def _section_clips_for_sync(obj):
    planes = _active_section_planes()
    if not planes or obj.data.users <= 1:
        _SECTION_CONFLICTS.pop(obj.data.as_pointer(), None)
        return get_local_clip_planes_for_object(obj, planes)
    candidates = [(obj, get_local_clip_planes_for_object(obj, planes))]
    candidates.extend((peer, get_local_clip_planes_for_object(peer, planes))
                      for peer in bpy.data.objects if peer != obj and peer.data == obj.data)
    return _resolve_section_export(candidates, get_editing_context_object())[1]


def is_sketch_object(obj) -> bool:
    if obj is None or obj.type != 'MESH':
        return False
    if obj.get("is_sketch_model", False) or obj.get("is_sketch_group", False):
        return True
    return bool(obj.data and (obj.data.get("is_sketch_mesh", False) or obj.data.get("is_sketch_group", False)))


def is_sketch_group(obj) -> bool:
    """Todo objeto de BlendSketch vive siempre, como mínimo, dentro de un SketchGroup."""
    return is_sketch_object(obj)


def is_sketch_group_locked(obj) -> bool:
    """Devuelve True si el SketchGroup está bloqueado contra edición/movimiento/borrado (`Lock`)."""
    return bool(obj is not None and obj.get("sketch_locked", False))


def can_explode_sketch_group(obj) -> bool:
    """Un SketchGroup solo puede explotarse si no está bloqueado y está dentro de otro SketchGroup padre.
    El último grupo raíz nunca se explota para que todo modelo exista siempre como mínimo en un Grupo.
    """
    return (
        is_sketch_group(obj)
        and not is_sketch_group_locked(obj)
        and obj.parent is not None
        and is_sketch_group(obj.parent)
    )


def is_descendant_of(obj, ancestor) -> bool:
    """Devuelve True si `obj == ancestor` o si `ancestor` es padre/abuelo jerárquico de `obj`."""
    if obj is None or ancestor is None:
        return False
    curr = obj
    visited = set()
    while curr is not None and curr.name not in visited:
        if curr == ancestor:
            return True
        visited.add(curr.name)
        curr = curr.parent
    return False


def get_group_ancestor_chain(obj) -> list:
    """Devuelve la ruta completa `[grupo_raiz, ..., subgrupo, obj]` desde el ancestro superior hasta `obj`."""
    chain = []
    curr = obj
    visited = set()
    while curr is not None and is_sketch_group(curr) and curr.name not in visited:
        chain.append(curr)
        visited.add(curr.name)
        curr = curr.parent
    chain.reverse()
    return chain


def resolve_selectable_child_group(hit_obj, edit_obj):
    """Dado un objeto golpeado `hit_obj` y el grupo actualmente abierto `edit_obj` (`None` en raíz):
    - En raíz (`edit_obj is None`): sube por `.parent` hasta devolver el `SketchGroup` contenedor raíz.
    - Dentro de `edit_obj`: devuelve el `SketchGroup` hijo directo (`child.parent == edit_obj`) que contiene a `hit_obj`.
    - Si `hit_obj` es el propio `edit_obj` o pertenece fuera de `edit_obj`, devuelve `None`.
    """
    if hit_obj is None or hit_obj == edit_obj:
        return None

    if edit_obj is None:
        curr = hit_obj
        visited = set()
        top_grp = curr if is_sketch_group(curr) else None
        while curr.parent is not None and curr.name not in visited:
            visited.add(curr.name)
            curr = curr.parent
            if is_sketch_group(curr):
                top_grp = curr
        return top_grp

    curr = hit_obj
    visited = set()
    while curr is not None and curr.name not in visited:
        if curr.parent == edit_obj:
            return curr if is_sketch_group(curr) else None
        visited.add(curr.name)
        curr = curr.parent
    return None


def iter_sketch_group_subtree(root_obj):
    """Itera en pre-orden sobre `root_obj` y todos sus objetos Sketch hijos/descendientes."""
    if root_obj is None:
        return
    stack = [root_obj]
    visited = set()
    while stack:
        node = stack.pop()
        if node is None or node.name in visited:
            continue
        visited.add(node.name)
        yield node
        for child in reversed(node.children):
            if is_sketch_object(child):
                stack.append(child)


def get_effective_world_matrix(obj) -> Matrix:
    """Calcula la matriz mundial exacta de `obj` recorriendo su jerarquía `parent`, incluso antes del depsgraph."""
    if obj is None:
        return Matrix.Identity(4)
    if obj.parent is None:
        return obj.matrix_basis.copy()
    return get_effective_world_matrix(obj.parent) @ obj.matrix_parent_inverse @ obj.matrix_basis


def set_object_world_matrix(obj, world_mat: Matrix):
    """Asigna la matriz mundial de `obj` respetando exactamente su relación `parent` local."""
    # F9 can restore the parent channels before its evaluated matrix_world.
    # Writing matrix_world also derives local channels from that cached matrix.
    # Keep the immediate world value, then make the exact local basis authoritative.
    world = world_mat.copy()
    if obj.parent is not None:
        parent_world = get_effective_world_matrix(obj.parent) @ obj.matrix_parent_inverse
        local = parent_world.inverted_safe() @ world
        obj.matrix_world = world
        obj.matrix_basis = local
    else:
        obj.matrix_world = world


def reparent_sketch_object_keep_world(obj, new_parent):
    """Cambia `obj.parent = new_parent` preservando intacta su posición, rotación y escala mundial,
    y sincronizando su colección con la del nuevo padre para mantener limpio el Outliner.
    """
    world_mat = get_effective_world_matrix(obj)
    if not is_sketch_object(obj):
        # No cambiar datos, colecciones ni canales de transformación nativos.
        obj.parent = new_parent
        obj.parent_type = 'OBJECT'
        obj.matrix_parent_inverse = (
            get_effective_world_matrix(new_parent).inverted_safe()
            @ world_mat @ obj.matrix_basis.inverted_safe()
        )
        return
    obj.parent = new_parent
    obj.matrix_parent_inverse = Matrix.Identity(4)
    set_object_world_matrix(obj, world_mat)

    if new_parent is not None and new_parent.users_collection:
        target_cols = list(new_parent.users_collection)
        for col in list(obj.users_collection):
            if col not in target_cols:
                col.objects.unlink(obj)
        for col in target_cols:
            if obj.name not in col.objects:
                col.objects.link(obj)


def compute_hierarchy_local_bounds(obj) -> tuple[Vector, Vector] | None:
    """Calcula `(min_local, max_local)` en el espacio local de `obj` abarcando tanto su propia geometría
    como todos los subgrupos anidados dentro de `obj`.
    """
    if obj is None:
        return None

    inv_root = get_effective_world_matrix(obj).inverted_safe()
    min_pt = Vector((float('inf'), float('inf'), float('inf')))
    max_pt = Vector((float('-inf'), float('-inf'), float('-inf')))
    found = False

    from .construction import is_measure
    nodes = [obj]
    while nodes:
        node = nodes.pop()
        nodes.extend(ch for ch in node.children if not is_sketch_section_plane(ch) and not is_measure(ch))
        if is_sketch_object(node):
            b = KERNEL.context_bounds(ensure_sketch_context(node))
            if b is None:
                continue
            mn, mx = Vector(b[0]), Vector(b[1])
        elif node.type in {'MESH', 'CURVE', 'SURFACE', 'FONT', 'META', 'VOLUME', 'POINTCLOUD', 'CURVES'}:
            corners = tuple(node.bound_box)
            if not corners or all(tuple(p) == (-1.0, -1.0, -1.0) for p in corners):
                continue
            mn = Vector(tuple(min(p[i] for p in corners) for i in range(3)))
            mx = Vector(tuple(max(p[i] for p in corners) for i in range(3)))
        else:
            mn = mx = Vector((0, 0, 0))
        if node == obj:
            corners = (mn, mx)
            for c in corners:
                min_pt.x = min(min_pt.x, c.x)
                min_pt.y = min(min_pt.y, c.y)
                min_pt.z = min(min_pt.z, c.z)
                max_pt.x = max(max_pt.x, c.x)
                max_pt.y = max(max_pt.y, c.y)
                max_pt.z = max(max_pt.z, c.z)
            found = True
        else:
            rel_mat = inv_root @ get_effective_world_matrix(node)
            if is_sketch_object(node):
                spans = KERNEL.measure_world_spans(
                    ensure_sketch_context(node),
                    [float(rel_mat[r][c]) for c in range(4) for r in range(4)],
                    [(1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)],
                    False,
                )
                if spans is None:
                    continue
                min_pt.x = min(min_pt.x, spans[0][0])
                min_pt.y = min(min_pt.y, spans[1][0])
                min_pt.z = min(min_pt.z, spans[2][0])
                max_pt.x = max(max_pt.x, spans[0][1])
                max_pt.y = max(max_pt.y, spans[1][1])
                max_pt.z = max(max_pt.z, spans[2][1])
                found = True
            else:
                for x in (mn.x, mx.x):
                    for y in (mn.y, mx.y):
                        for z in (mn.z, mx.z):
                            p = rel_mat @ Vector((x, y, z))
                            min_pt.x = min(min_pt.x, p.x)
                            min_pt.y = min(min_pt.y, p.y)
                            min_pt.z = min(min_pt.z, p.z)
                            max_pt.x = max(max_pt.x, p.x)
                            max_pt.y = max(max_pt.y, p.y)
                            max_pt.z = max(max_pt.z, p.z)
                found = True

    return (min_pt, max_pt) if found else None


def clone_native_subtree(source, parent, linked=False):
    """Duplicate native children without converting their data into the CAD kernel."""
    obj = source.copy()
    if not linked and source.data is not None:
        obj.data = source.data.copy()
    for col in parent.users_collection:
        col.objects.link(obj)
    obj.parent = parent
    obj.matrix_parent_inverse = source.matrix_parent_inverse.copy()
    obj.matrix_basis = source.matrix_basis.copy()
    # Relative transform matches the source under its corresponding parent.
    for child in source.children:
        clone_native_subtree(child, obj, linked=linked)
    return obj


def delete_sketch_group_hierarchy(root_grp):
    """Elimina recursivamente `root_grp` y todos sus subgrupos hijos."""
    nodes = [root_grp]
    for node in nodes:
        nodes.extend(node.children)
    for node in reversed(nodes):
        if node.name in bpy.data.objects:
            m = node.data
            bpy.data.objects.remove(node, do_unlink=True)
            if isinstance(m, bpy.types.Mesh) and m.users == 0:
                bpy.data.meshes.remove(m)


def ensure_sketch_context(obj, *, verify_blob=False) -> int:
    """Garantiza que el contexto en Rust esté sincronizado con `obj`, diferenciando Alt+D vs Shift+D."""
    mesh = obj.data
    source = mesh if (mesh is not None and mesh.get("sketch_blob") is not None) else obj

    ctx_id = int(source.get("sketch_ctx_id", obj.get("sketch_ctx_id", 0)))
    saved_uid = int(source.get("sketch_kernel_uid", 0))
    saved_rev = int(source.get("sketch_rev", 0))
    blob_b64 = source.get("sketch_blob", obj.get("sketch_blob", ""))
    current_uid = KERNEL.kernel_uid()

    # Detectar si este bloque Mesh fue duplicado con `Shift+D` (distinto bloque Mesh heredando el mismo ctx_id)
    if (
        mesh is not None
        and saved_uid == current_uid
        and ctx_id > 0
        and KERNEL.has_context(ctx_id)
    ):
        owner_name = _CTX_MESH_OWNER.get(ctx_id)
        if owner_name is not None and owner_name != mesh.name and bpy.data.meshes.get(owner_name) is not None:
            # `Shift+D` o Make Single User: bifurcar un nuevo ContextId independiente!
            if blob_b64:
                new_ctx_id = KERNEL.deserialize_context(base64.b64decode(blob_b64))
            else:
                new_ctx_id = KERNEL.clone_context(ctx_id)
            rev = KERNEL.context_revision(new_ctx_id) or 1
            _CTX_MESH_OWNER[new_ctx_id] = mesh.name
            _write_sync_metadata(obj, new_ctx_id, current_uid, rev, blob_b64)
            return new_ctx_id

    # Caso 1: Sesión distinta (archivo recién abierto o addon recargado)
    if saved_uid != current_uid or ctx_id <= 0 or not KERNEL.has_context(ctx_id):
        if blob_b64:
            raw = base64.b64decode(blob_b64)
            if saved_uid == current_uid and ctx_id > 0 and ctx_id not in _CTX_MESH_OWNER:
                KERNEL.restore_context(ctx_id, raw, max(saved_rev, 1))
            else:
                ctx_id = KERNEL.deserialize_context(raw)
        else:
            ctx_id = KERNEL.create_context()

        rev = KERNEL.context_revision(ctx_id) or 1
        if mesh is not None:
            _CTX_MESH_OWNER[ctx_id] = mesh.name
        _write_sync_metadata(obj, ctx_id, current_uid, rev, blob_b64)
        return ctx_id

    # Registrar propietario si aún no figuraba
    if mesh is not None and ctx_id not in _CTX_MESH_OWNER:
        _CTX_MESH_OWNER[ctx_id] = mesh.name

    # Caso 2: Misma sesión pero revisión distinta (Undo / Redo en Blender)
    rust_rev = KERNEL.context_revision(ctx_id)
    if blob_b64 and (rust_rev != saved_rev or (verify_blob and _CTX_BLOBS.get(ctx_id) != hashlib.sha256(blob_b64.encode("ascii")).hexdigest())):
        raw = base64.b64decode(blob_b64)
        KERNEL.restore_context(ctx_id, raw, max(saved_rev, 1))
        _CTX_BLOBS[ctx_id] = hashlib.sha256(blob_b64.encode("ascii")).hexdigest()

    return ctx_id


def _write_sync_metadata(obj, ctx_id: int, kernel_uid: int, rev: int, blob_b64: str):
    _CTX_BLOBS[ctx_id] = hashlib.sha256(blob_b64.encode("ascii")).hexdigest()
    obj["is_sketch_model"] = True
    obj["is_sketch_group"] = True
    obj["sketch_ctx_id"] = int(ctx_id)
    obj["sketch_kernel_uid"] = int(kernel_uid)
    obj["sketch_rev"] = int(rev)
    obj["sketch_blob"] = blob_b64

    if obj.data is not None:
        obj.data["is_sketch_mesh"] = True
        obj.data["is_sketch_group"] = True
        obj.data["sketch_ctx_id"] = int(ctx_id)
        obj.data["sketch_kernel_uid"] = int(kernel_uid)
        obj.data["sketch_rev"] = int(rev)
        obj.data["sketch_blob"] = blob_b64


def get_current_view3d_tool_id(context=None) -> str | None:
    ctx = context if context is not None else bpy.context
    ws = getattr(ctx, "workspace", None)
    if ws is None:
        return None
    tool = ws.tools.from_space_view3d_mode('OBJECT', create=False)
    return tool.idname if tool is not None else None


def set_view3d_tool_safe(context, tool_id: str) -> bool:
    """Cambia la herramienta activa del Viewport 3D de forma segura (en UI interactiva y en modo headless)."""
    ctx = context if context is not None else bpy.context
    wm = getattr(ctx, "window_manager", None)
    if wm is None:
        return False

    target_win = getattr(ctx, "window", None)
    target_area = getattr(ctx, "area", None)
    if target_win is None or target_area is None or target_area.type != 'VIEW_3D':
        target_win, target_area = None, None
        for win in wm.windows:
            for area in win.screen.areas:
                if area.type == 'VIEW_3D':
                    target_win, target_area = win, area
                    break
            if target_area is not None:
                break

    if target_win is None or target_area is None:
        return False

    try:
        with ctx.temp_override(window=target_win, area=target_area):
            result = bpy.ops.wm.tool_set_by_id(name=tool_id)
            if 'FINISHED' not in result:
                return False
            from .viewport_overlay import sync_overlay_tool
            sync_overlay_tool(ctx)
        target_area.tag_redraw()
        return True
    except Exception:
        return False


# =============================================================================
# GESTIÓN DE CONTEXTO ACTIVO (Entrar / Salir de Grupos y Componentes + Atenuación)
# =============================================================================
_NEXT_GROUP_UID: int = 1


def _ensure_group_uid(obj) -> int:
    global _NEXT_GROUP_UID
    uid = int(obj.get("sketch_obj_uid", 0))
    if uid > 0:
        return uid
    max_existing = max((int(o.get("sketch_obj_uid", 0)) for o in bpy.data.objects), default=0)
    _NEXT_GROUP_UID = max(_NEXT_GROUP_UID, max_existing + 1)
    uid = _NEXT_GROUP_UID
    _NEXT_GROUP_UID += 1
    obj["sketch_obj_uid"] = int(uid)
    return uid


def _resolve_stack_entry(entry):
    if isinstance(entry, tuple) and len(entry) == 2:
        uid, last_name = entry
        cand = bpy.data.objects.get(last_name)
        if cand is not None and is_sketch_group(cand) and (uid <= 0 or int(cand.get("sketch_obj_uid", 0)) == uid):
            return cand
        if uid > 0:
            for o in bpy.data.objects:
                if is_sketch_group(o) and int(o.get("sketch_obj_uid", 0)) == uid:
                    return o
        return None
    cand = bpy.data.objects.get(str(entry))
    return cand if (cand is not None and is_sketch_group(cand)) else None


def get_editing_context_object(context=None):
    """Devuelve el Grupo/Componente actualmente abierto para edición, inmune a renombrados en el Outliner."""
    while _EDIT_CONTEXT_STACK:
        obj = _resolve_stack_entry(_EDIT_CONTEXT_STACK[-1])
        if obj is not None:
            if isinstance(_EDIT_CONTEXT_STACK[-1], tuple):
                _EDIT_CONTEXT_STACK[-1] = (_EDIT_CONTEXT_STACK[-1][0], obj.name)
            if context is None or context.view_layer is None or obj.name in context.view_layer.objects:
                return obj
        _EDIT_CONTEXT_STACK.pop()
    return None


def get_context_breadcrumb() -> str:
    valid = []
    for entry in _EDIT_CONTEXT_STACK:
        obj = _resolve_stack_entry(entry)
        if obj is not None:
            valid.append(obj.name)
    if not valid:
        return "Escena Raíz"
    return "Escena > " + " > ".join(valid)


def save_edit_history(context=None):
    """Commit CAD selection and group scope to Blender's own undoable scene state.

    Called only at completed selection/context operations and geometry syncs.
    IDs are serialized as JSON to retain all 64 bits and support empty selections.
    """
    ctx = context if context is not None else bpy.context
    scene = getattr(ctx, "scene", None)
    if scene is None:
        return
    obj = get_editing_context_object(ctx)
    stack = [list(entry) for entry in _EDIT_CONTEXT_STACK] if obj is not None else []
    faces, edges, vertices = [], [], []
    if obj is not None:
        cid = ensure_sketch_context(obj)
        faces, edges = KERNEL.get_selection_snapshot(cid)
        vertices = KERNEL.get_selected_vertices(cid)
    if not stack and "sketch_edit_history" not in scene:
        return
    value = json.dumps({"stack": stack, "selection": [faces, edges, vertices]}, separators=(",", ":"))
    if scene.get("sketch_edit_history") != value:
        scene["sketch_edit_history"] = value


def restore_edit_history(context=None):
    """Restore the current edit scope and sanitized CAD selection after Undo/Redo."""
    ctx = context if context is not None else bpy.context
    scene = getattr(ctx, "scene", None)
    was_open = bool(_EDIT_CONTEXT_STACK)
    KERNEL.clear_all_selections()
    _EDIT_CONTEXT_STACK.clear()
    if scene is not None:
        try:
            state = json.loads(scene.get("sketch_edit_history", "{}"))
            previous = None
            for entry in state.get("stack", []):
                obj = _resolve_stack_entry(tuple(entry))
                if obj is None or obj.name not in ctx.view_layer.objects or obj.parent != previous:
                    break
                _EDIT_CONTEXT_STACK.append((_ensure_group_uid(obj), obj.name))
                previous = obj
            obj = get_editing_context_object(ctx)
            if obj is not None and len(_EDIT_CONTEXT_STACK) == len(state.get("stack", [])):
                selected = state.get("selection", [[], [], []])
                KERNEL.restore_selection_snapshot(ensure_sketch_context(obj), *selected)
                if len(selected) > 2 and selected[2] and hasattr(scene, 'sketch_snaps'):
                    scene.sketch_snaps.edit_vertices = True
        except (ValueError, TypeError, AttributeError, KeyError, OverflowError):
            _EDIT_CONTEXT_STACK.clear()
    obj = get_editing_context_object(ctx)
    tool = get_current_view3d_tool_id(ctx)
    if obj is not None and (tool is None or not tool.startswith("sketch_mode.")):
        set_view3d_tool_safe(ctx, "sketch_mode.select_tool")
    elif obj is None and was_open and tool and tool.startswith("sketch_mode."):
        set_view3d_tool_safe(ctx, _SAVED_BLENDER_TOOL_ID or "builtin.select_box")
    from .viewport_overlay import OVERLAY_STATE
    OVERLAY_STATE.clear()
    refresh_scene_attenuation(ctx)


def enter_sketch_context(context, obj, preserve_sketch_tool: bool = False) -> bool:
    """Entra al modo edición aislado de `obj` activando automáticamente el modo de modelado BlendSketch."""
    global _SAVED_BLENDER_TOOL_ID
    if not is_sketch_group(obj) or is_sketch_group_locked(obj):
        return False

    from .workplane import reset
    reset()
    was_outside = get_editing_context_object(context) is None
    curr_tool = get_current_view3d_tool_id(context)
    if was_outside and curr_tool is not None and not curr_tool.startswith("sketch_mode."):
        _SAVED_BLENDER_TOOL_ID = curr_tool

    KERNEL.clear_all_selections()
    from .construction import clear_selection
    clear_selection(context)
    chain = get_group_ancestor_chain(obj)
    for grp in chain:
        ensure_sketch_context(grp)
        _ensure_group_uid(grp)
    _EDIT_CONTEXT_STACK[:] = [(_ensure_group_uid(grp), grp.name) for grp in chain]

    for sel in list(context.selected_objects):
        sel.select_set(False)
    obj.select_set(True)
    context.view_layer.objects.active = obj
    refresh_scene_attenuation(context)

    # Garantizar que el mapa dinámico de atajos esté activo al entrar al Grupo
    try:
        from .shortcuts import rebuild_sketch_shortcut_keymaps
        rebuild_sketch_shortcut_keymaps()
    except Exception:
        pass

    # Cambiar automáticamente al modo de herramientas BlendSketch al entrar al Grupo
    if curr_tool is None or not curr_tool.startswith("sketch_mode."):
        set_view3d_tool_safe(context, "sketch_mode.select_tool")
    elif not preserve_sketch_tool and was_outside:
        # Si ya tenía una herramienta Sketch elegida en el panel T, se conserva
        pass
    save_edit_history(context)
    return True


def _restore_native_tool(context):
    tool = _SAVED_BLENDER_TOOL_ID
    set_view3d_tool_safe(context, tool if tool and not tool.startswith("sketch_mode.") else "builtin.select_box")


def _clear_group_overlay():
    from .viewport_overlay import OVERLAY_STATE
    OVERLAY_STATE.clear()


def exit_sketch_context(context) -> bool:
    from .workplane import reset
    reset()
    settings = getattr(context.scene, "sketch_snaps", None)
    if settings is not None:
        settings.edit_vertices = settings.edit_hidden = False
    KERNEL.clear_all_selections()
    if not _EDIT_CONTEXT_STACK:
        refresh_scene_attenuation(context)
        return False
    from .construction import clear_selection
    clear_selection(context)
    exited_entry = _EDIT_CONTEXT_STACK.pop()
    exited_obj = _resolve_stack_entry(exited_entry)
    parent_ctx = get_editing_context_object(context)
    for sel in list(context.selected_objects):
        sel.select_set(False)
    if parent_ctx is not None:
        # Al salir de un Subgrupo hacia su Grupo padre, seguimos en modo BlendSketch dentro del padre
        if exited_obj is not None and exited_obj.parent == parent_ctx:
            exited_obj.select_set(True)
            context.view_layer.objects.active = exited_obj
        else:
            parent_ctx.select_set(True)
            context.view_layer.objects.active = parent_ctx
    else:
        # Al salir del último Grupo raíz, volver al modo normal de Blender con el Grupo seleccionado como objeto
        if exited_obj is not None:
            exited_obj.select_set(True)
            context.view_layer.objects.active = exited_obj
        else:
            context.view_layer.objects.active = None
        _restore_native_tool(context)
    _clear_group_overlay()
    refresh_scene_attenuation(context)
    save_edit_history(context)
    return True


def exit_all_sketch_contexts(context=None):
    from .workplane import reset
    reset()
    had_group = bool(_EDIT_CONTEXT_STACK)
    _EDIT_CONTEXT_STACK.clear()
    if had_group:
        _clear_group_overlay()
        if context is not None and (get_current_view3d_tool_id(context) or "").startswith("sketch_mode."):
            _restore_native_tool(context)
    settings = getattr(getattr(context or bpy.context, 'scene', None), 'sketch_snaps', None)
    if settings is not None:
        settings.edit_vertices = settings.edit_hidden = False
    KERNEL.clear_all_selections()
    refresh_scene_attenuation(context)
    save_edit_history(context)


def get_working_axes_world(context=None, obj=None) -> tuple[Vector, Vector, Vector, Vector, bool]:
    """Devuelve `(origin_world, x_world, y_world, z_world, is_custom_or_rotated)` del nivel activo (`Sketch Axes`)."""
    ctx = context if context is not None else bpy.context
    target = obj if obj is not None else get_editing_context_object(ctx)

    if target is not None and is_sketch_object(target):
        m = get_effective_world_matrix(target)
        m3 = m.to_3x3()
        has_custom = bool(target.get("sketch_axes_custom", False))
        if has_custom:
            orig_l = Vector(target.get("sketch_axes_origin_local", (0.0, 0.0, 0.0)))
            xl = Vector(target.get("sketch_axes_x_local", (1.0, 0.0, 0.0)))
            yl = Vector(target.get("sketch_axes_y_local", (0.0, 1.0, 0.0)))
        else:
            orig_l = Vector((0.0, 0.0, 0.0))
            xl = Vector((1.0, 0.0, 0.0))
            yl = Vector((0.0, 1.0, 0.0))

        ow = m @ orig_l
        xw = (m3 @ xl).normalized()
        if xw.length < 0.5:
            xw = Vector((1.0, 0.0, 0.0))
        yw_raw = m3 @ yl
        yw = (yw_raw - xw * yw_raw.dot(xw)).normalized()
        if yw.length < 0.5:
            ref = Vector((0.0, 0.0, 1.0)) if abs(xw.z) < 0.9 else Vector((0.0, 1.0, 0.0))
            yw = ref.cross(xw).normalized()
        zw = xw.cross(yw).normalized()
        is_rot = (
            has_custom
            or (xw - Vector((1.0, 0.0, 0.0))).length > 1e-4
            or (yw - Vector((0.0, 1.0, 0.0))).length > 1e-4
        )
        return ow, xw, yw, zw, is_rot

    scene = getattr(ctx, "scene", None)
    if scene is not None and bool(scene.get("sketch_axes_custom", False)):
        ow = Vector(scene.get("sketch_axes_origin_world", (0.0, 0.0, 0.0)))
        xw = Vector(scene.get("sketch_axes_x_world", (1.0, 0.0, 0.0))).normalized()
        if xw.length < 0.5:
            xw = Vector((1.0, 0.0, 0.0))
        yw_raw = Vector(scene.get("sketch_axes_y_world", (0.0, 1.0, 0.0)))
        yw = (yw_raw - xw * yw_raw.dot(xw)).normalized()
        if yw.length < 0.5:
            ref = Vector((0.0, 0.0, 1.0)) if abs(xw.z) < 0.9 else Vector((0.0, 1.0, 0.0))
            yw = ref.cross(xw).normalized()
        zw = xw.cross(yw).normalized()
        return ow, xw, yw, zw, True

    return (
        Vector((0.0, 0.0, 0.0)),
        Vector((1.0, 0.0, 0.0)),
        Vector((0.0, 1.0, 0.0)),
        Vector((0.0, 0.0, 1.0)),
        False,
    )


def get_working_axes_matrix(context=None, obj=None) -> Matrix:
    """Construye la matriz ortonormal 4x4 `(X, Y, Z, Origin)` en espacio mundo para el motor de inferencias Rust."""
    ow, xw, yw, zw, _ = get_working_axes_world(context, obj)
    return Matrix((
        (xw.x, yw.x, zw.x, ow.x),
        (xw.y, yw.y, zw.y, ow.y),
        (xw.z, yw.z, zw.z, ow.z),
        (0.0, 0.0, 0.0, 1.0),
    ))


def set_working_axes_world(context, origin_w: Vector, x_dir_w: Vector, y_hint_w: Vector) -> bool:
    """Guarda los ejes locales orientables de 3 clics (`Sketch Axes`) en el Grupo abierto o en la escena."""
    xw = x_dir_w.normalized()
    if xw.length < 0.5:
        return False
    yw = (y_hint_w - xw * y_hint_w.dot(xw)).normalized()
    if yw.length < 1e-5:
        return False

    edit_obj = get_editing_context_object(context)
    if edit_obj is not None:
        inv_m = get_effective_world_matrix(edit_obj).inverted_safe()
        inv_3 = inv_m.to_3x3()
        orig_l = inv_m @ origin_w
        xl = (inv_3 @ xw).normalized()
        yl = (inv_3 @ yw).normalized()
        edit_obj["sketch_axes_custom"] = True
        edit_obj["sketch_axes_origin_local"] = [float(orig_l.x), float(orig_l.y), float(orig_l.z)]
        edit_obj["sketch_axes_x_local"] = [float(xl.x), float(xl.y), float(xl.z)]
        edit_obj["sketch_axes_y_local"] = [float(yl.x), float(yl.y), float(yl.z)]
        return True

    scene = getattr(context, "scene", None)
    if scene is not None:
        scene["sketch_axes_custom"] = True
        scene["sketch_axes_origin_world"] = [float(origin_w.x), float(origin_w.y), float(origin_w.z)]
        scene["sketch_axes_x_world"] = [float(xw.x), float(xw.y), float(xw.z)]
        scene["sketch_axes_y_world"] = [float(yw.x), float(yw.y), float(yw.z)]
        return True
    return False


def reset_working_axes(context) -> bool:
    """Restablece los ejes locales personalizados del Grupo abierto (o de la escena) a su orientación original."""
    edit_obj = get_editing_context_object(context)
    if edit_obj is not None:
        changed = bool(edit_obj.get("sketch_axes_custom", False))
        for k in ("sketch_axes_custom", "sketch_axes_origin_local", "sketch_axes_x_local", "sketch_axes_y_local"):
            if k in edit_obj:
                del edit_obj[k]
        return changed

    scene = getattr(context, "scene", None)
    if scene is not None:
        changed = bool(scene.get("sketch_axes_custom", False))
        for k in ("sketch_axes_custom", "sketch_axes_origin_world", "sketch_axes_x_world", "sketch_axes_y_world"):
            if k in scene:
                del scene[k]
        return changed
    return False


def normalize_sketch_hierarchy_selection(context=None) -> bool:
    """Garantiza que nunca se seleccione directamente un subgrupo interno cerrado saltándose su SketchGroup contenedor:
    - En la escena raíz (`edit_obj is None`), seleccionar un subgrupo hijo promueve la selección al Grupo Raíz contenedor.
    - Dentro de `edit_obj`, seleccionar un nieto promueve la selección al hijo directo de `edit_obj`.
    """
    global _NORMALIZING_SELECTION
    if _NORMALIZING_SELECTION:
        return False
    ctx = context if context is not None else bpy.context
    if ctx is None or getattr(ctx, "mode", 'OBJECT') != 'OBJECT':
        return False
    view_layer = getattr(ctx, "view_layer", None)
    if view_layer is None:
        return False

    edit_obj = get_editing_context_object(ctx)
    from .construction import editable_section
    selected_sketch = [
        o for o in view_layer.objects
        if o.select_get() and o != edit_obj and not editable_section(ctx, o) and (
            is_sketch_group(o) or resolve_selectable_child_group(o, edit_obj) is not None
        )
    ]
    if not selected_sketch:
        return False

    needs_fix = False
    for obj in selected_sketch:
        resolved = resolve_selectable_child_group(obj, edit_obj)
        if resolved != obj:
            needs_fix = True
            break
    if not needs_fix:
        return False

    _NORMALIZING_SELECTION = True
    try:
        act = view_layer.objects.active
        new_active = act
        for obj in selected_sketch:
            resolved = resolve_selectable_child_group(obj, edit_obj)
            if resolved != obj:
                obj.select_set(False)
                if resolved is not None and resolved.visible_get():
                    resolved.select_set(True)
                    if act == obj:
                        new_active = resolved
                elif act == obj:
                    new_active = edit_obj
        if new_active != act:
            view_layer.objects.active = new_active
    finally:
        _NORMALIZING_SELECTION = False
    return True


def refresh_scene_attenuation(context=None):
    """Atenúa u oculta (`Hide Rest of Model`) el resto del modelo al editar un Grupo y expone propiedades para motores de render externos."""
    ctx = context if context is not None else bpy.context
    active_group = get_editing_context_object(ctx)
    scene = getattr(ctx, "scene", None)
    snaps = getattr(scene, "sketch_snaps", None) if scene is not None else None
    fade_enabled = bool(snaps.fade_rest_of_model) if snaps is not None else True
    fade_strength = float(getattr(snaps, "fade_rest_strength", 0.52)) if snaps is not None else 0.52
    hide_rest = bool(getattr(snaps, "hide_rest_of_model", False)) if snaps is not None else False

    # 0. Exponer contrato limpio para motores de render personalizados (`RenderEngine`)
    eff_fade = bool(active_group is not None and fade_enabled and not hide_rest)
    if scene is not None:
        scene["blendsketch_edit_active"] = bool(active_group is not None)
        scene["blendsketch_edit_group"] = active_group.name if active_group is not None else ""
        scene["blendsketch_fade_enabled"] = eff_fade
        scene["blendsketch_fade_strength"] = float(fade_strength if eff_fade else 0.0)

    # 1. Gestionar `Hide Rest of Model` (aislamiento seguro: NUNCA oculta luces ni cámaras)
    for obj_name in list(_TEMP_ISOLATED_HIDDEN_OBJS):
        o_prev = bpy.data.objects.get(obj_name)
        if o_prev is None:
            _TEMP_ISOLATED_HIDDEN_OBJS.discard(obj_name)
            continue
        if active_group is None or not hide_rest or is_descendant_of(o_prev, active_group):
            if not o_prev.get("sketch_user_hidden", False):
                o_prev.hide_set(False)
            _TEMP_ISOLATED_HIDDEN_OBJS.discard(obj_name)

    if active_group is not None and hide_rest:
        for obj in bpy.data.objects:
            if obj.type not in _ISOLATABLE_OBJECT_TYPES:
                continue
            if is_descendant_of(obj, active_group) or is_descendant_of(active_group, obj):
                if obj != active_group and not is_descendant_of(obj, active_group):
                    if not obj.hide_get() and not obj.get("sketch_user_hidden", False):
                        obj.hide_set(True)
                        _TEMP_ISOLATED_HIDDEN_OBJS.add(obj.name)
                continue
            if not obj.hide_get() and not obj.get("sketch_user_hidden", False):
                obj.hide_set(True)
                _TEMP_ISOLATED_HIDDEN_OBJS.add(obj.name)

    # 2. Gestionar Atenuación Visual (`Fade Rest of Model`) + `obj["blendsketch_dimmed"]`
    if eff_fade:
        subtree_meshes = {node.data for node in iter_sketch_group_subtree(active_group) if node.data is not None}
        dim_alpha = max(0.08, 1.0 - fade_strength * 0.85)
        dim_rgb = max(0.15, 0.55 * (1.0 - fade_strength * 0.65))
        for obj in bpy.data.objects:
            if obj.type not in _ISOLATABLE_OBJECT_TYPES:
                continue
            in_active = is_descendant_of(obj, active_group)
            obj["blendsketch_dimmed"] = not in_active
            if obj.type != 'MESH':
                continue
            if "_sketch_orig_rgba" not in obj:
                obj["_sketch_orig_rgba"] = list(obj.color)
            if in_active:
                obj.color = (1.0, 1.0, 1.0, 1.0)
            elif obj.data in subtree_meshes:
                obj.color = (0.72, 0.85, 1.0, 0.50)
            else:
                obj.color = (dim_rgb, dim_rgb * 1.04, dim_rgb * 1.12, dim_alpha)

        wm = getattr(ctx, "window_manager", None)
        if wm is not None:
            for win in wm.windows:
                for area in win.screen.areas:
                    if area.type == 'VIEW_3D':
                        for space in area.spaces:
                            if space.type == 'VIEW_3D' and space.shading.type == 'SOLID':
                                ptr = space.as_pointer()
                                if ptr not in _SAVED_SHADING_MODES:
                                    _SAVED_SHADING_MODES[ptr] = space.shading.color_type
                                space.shading.color_type = 'OBJECT'
                        area.tag_redraw()
    else:
        for obj in bpy.data.objects:
            if "blendsketch_dimmed" in obj:
                del obj["blendsketch_dimmed"]
            if "_sketch_orig_rgba" in obj:
                orig = obj["_sketch_orig_rgba"]
                if len(orig) == 4:
                    obj.color = (float(orig[0]), float(orig[1]), float(orig[2]), float(orig[3]))
                del obj["_sketch_orig_rgba"]

        wm = getattr(ctx, "window_manager", None)
        if wm is not None and _SAVED_SHADING_MODES:
            for win in wm.windows:
                for area in win.screen.areas:
                    if area.type == 'VIEW_3D':
                        for space in area.spaces:
                            if space.type == 'VIEW_3D':
                                ptr = space.as_pointer()
                                if ptr in _SAVED_SHADING_MODES:
                                    space.shading.color_type = _SAVED_SHADING_MODES.pop(ptr)
                        area.tag_redraw()
        _SAVED_SHADING_MODES.clear()
    # Enter/exit and Hide Rest can change the winning section without moving a plane.
    if _SECTION_CLIPS_BY_MESH or _SECTION_CONFLICTS or _SECTIONS_NEED_RESTORE:
        refresh_all_section_clipped_meshes()


# =============================================================================
# RESOLUCIÓN DEL OBJETO DE DIBUJO ACTIVO (Siempre dentro de un SketchGroup)
# =============================================================================
def peek_sketch_object(context):
    """Devuelve únicamente el `SketchGroup` actualmente abierto para edición (`None` si estamos fuera de grupos)."""
    return get_editing_context_object(context)


def get_or_create_sketch_object(context, origin_hint: Vector | None = None):
    """Usa el `SketchGroup` actualmente abierto; si estamos fuera de grupos, crea automáticamente un nuevo
    `SketchGroup` y entra directamente a él en modo de modelado BlendSketch.
    """
    obj = get_editing_context_object(context)
    if obj is not None:
        ctx_id = ensure_sketch_context(obj)
        if context.active_object != obj:
            for sel_obj in list(context.selected_objects):
                sel_obj.select_set(False)
            obj.select_set(True)
            context.view_layer.objects.active = obj
        return obj, ctx_id

    ctx_id = KERNEL.create_context()
    grp_obj = create_sketch_group_object(
        context,
        "SketchGroup",
        ctx_id,
        world_location=origin_hint,
        parent_obj=None,
    )
    enter_sketch_context(context, grp_obj, preserve_sketch_tool=True)
    return grp_obj, ctx_id


def create_sketch_group_object(
    context,
    name: str,
    ctx_id: int,
    world_location: Vector | None = None,
    parent_obj=None,
    local_offset: Vector | None = None,
):
    """Crea un objeto `SketchGroup` / Componente aislado para `ctx_id`, enlazado en la misma colección
    y espacio local de `parent_obj` cuando es un subgrupo anidado.
    """
    mesh = bpy.data.meshes.new(f"{name}Mesh")
    grp_obj = bpy.data.objects.new(name, mesh)

    if parent_obj is not None and parent_obj.users_collection:
        for col in parent_obj.users_collection:
            col.objects.link(grp_obj)
    else:
        context.collection.objects.link(grp_obj)

    grp_obj["is_sketch_group"] = True
    mesh["is_sketch_group"] = True
    _CTX_MESH_OWNER[ctx_id] = mesh.name

    if parent_obj is not None:
        grp_obj.parent = parent_obj
        grp_obj.matrix_parent_inverse = Matrix.Identity(4)
        parent_world = get_effective_world_matrix(parent_obj)
        if local_offset is not None:
            local_mat = Matrix.Translation(Vector(local_offset))
            grp_obj.matrix_basis = local_mat
            grp_obj.matrix_world = parent_world @ local_mat
        elif world_location is not None:
            target_world = parent_world.copy()
            target_world.translation = Vector(world_location)
            set_object_world_matrix(grp_obj, target_world)
    elif world_location is not None:
        set_object_world_matrix(grp_obj, Matrix.Translation(Vector(world_location)))

    sync_rust_to_blender_mesh(grp_obj, ctx_id)
    if context.view_layer is not None:
        context.view_layer.update()
    return grp_obj


def selected_move_groups(context):
    """Validate the whole selection before moving or relinking any object."""
    edit = get_editing_context_object(context)
    active = context.active_object
    groups = list(context.selected_objects)
    if not edit or active not in groups or not groups or is_sketch_group_locked(edit):
        raise ValueError("Selecciona un grupo activo dentro del grupo abierto")
    for obj in groups:
        if not is_sketch_group(obj) or obj.parent != edit or obj.type != 'MESH':
            raise ValueError("Selecciona solo grupos CAD cerrados del nivel actual")
        if (is_sketch_group_locked(obj) or not obj.is_editable or not obj.data.is_editable
                or obj.mode != 'OBJECT' or obj.data.is_editmode or obj.data == edit.data):
            raise ValueError(f"El grupo {obj.name} está bloqueado o en edición")
    return [active] + [obj for obj in groups if obj != active]


def link_group_data(context):
    groups = selected_move_groups(context)
    source = groups[0]
    edit = get_editing_context_object(context)
    cid = ensure_sketch_context(edit)
    if len(groups) < 2 or any(KERNEL.selection_counts(cid)) or KERNEL.get_selected_vertices(cid):
        raise ValueError("Selecciona al menos dos grupos CAD sin geometría suelta")
    mesh = source.data
    cid = ensure_sketch_context(source, verify_blob=True)
    if not mesh.get("sketch_blob"):
        raise ValueError("La malla de origen no tiene datos CAD persistentes")
    targets = [obj for obj in groups[1:] if obj.data != mesh]
    if not targets:
        return 0
    keys = ("sketch_ctx_id", "sketch_kernel_uid", "sketch_rev", "sketch_blob",
            "sketch_component_def", "sketch_component_desc", "is_sketch_component")
    previous = [(obj, obj.data, {key: obj[key] for key in keys if key in obj}) for obj in targets]
    try:
        for obj in targets:
            obj.data = mesh
            for key in keys:
                if key in mesh:
                    obj[key] = mesh[key]
                elif key in obj:
                    del obj[key]
            if ensure_sketch_context(obj) != cid:
                raise RuntimeError("La malla y los datos CAD no coinciden")
            from .construction import sync_measures
            sync_measures(obj, KERNEL.export_dimensions(cid))
        context.view_layer.update()
        refresh_scene_attenuation(context)
        save_edit_history(context)
    except Exception:
        for obj, data, props in previous:
            obj.data = data
            for key in keys:
                if key in props:
                    obj[key] = props[key]
                elif key in obj:
                    del obj[key]
        raise
    return len(targets)


def copy_group_tree(context, source, world_matrix, *, linked=False):
    """Preserve the tree and local transforms, sharing data only when requested."""
    data_map = {}
    created = []

    from .construction import is_measure
    def duplicate(src, parent):
        obj = src.copy()
        created.append(obj)
        if "sketch_obj_uid" in obj:
            del obj["sketch_obj_uid"]
        for col in src.users_collection or (context.collection,):
            col.objects.link(obj)
        obj.parent = parent
        obj.matrix_parent_inverse = src.matrix_parent_inverse.copy()
        obj.matrix_basis = src.matrix_basis.copy()
        if src.data is not None and not linked:
            if src.data not in data_map:
                if is_sketch_object(src):
                    ensure_sketch_context(src)
                data = src.data.copy()
                data_map[src.data] = data
                if is_sketch_object(src):
                    # An independent SKM8 snapshot. Materialize its Rust graph
                    # on first use, avoiding discarded contexts on array edits.
                    data["sketch_ctx_id"] = data["sketch_kernel_uid"] = 0
            obj.data = data_map[src.data]
            if is_sketch_object(src):
                obj["sketch_ctx_id"] = obj["sketch_kernel_uid"] = 0
                obj["sketch_blob"] = obj.data["sketch_blob"]
                for block in (obj, obj.data):
                    for prop in ("is_sketch_component", "sketch_component_def", "sketch_component_desc"):
                        if prop in block:
                            del block[prop]
        for child in src.children:
            if not is_measure(child):
                duplicate(child, obj)
        if is_sketch_object(src):
            from .construction import sync_measures
            sync_measures(obj, KERNEL.export_dimensions(ensure_sketch_context(src)))
        return obj

    try:
        root = duplicate(source, source.parent)
        set_object_world_matrix(root, world_matrix)
        return root
    except Exception:
        for obj in reversed(created):
            bpy.data.objects.remove(obj, do_unlink=True)
        for data in data_map.values():
            if isinstance(data, bpy.types.Mesh) and not data.users:
                bpy.data.meshes.remove(data)
        raise


def make_component_instance(context, source_obj, world_matrix=None, override_parent=False, parent_obj=None):
    """Crea una instancia de Componente vinculada estilo `Alt+D` (comparte `Mesh` y `ContextId`),
    clonando también recursivamente todos sus subgrupos hijos anidados.
    """
    ensure_sketch_context(source_obj)
    inst = bpy.data.objects.new(f"{source_obj.name}_Inst", source_obj.data)
    inst["is_sketch_model"] = True
    inst["is_sketch_group"] = is_sketch_group(source_obj)
    for k in ("sketch_ctx_id", "sketch_kernel_uid", "sketch_rev", "sketch_blob"):
        if k in source_obj:
            inst[k] = source_obj[k]

    eff_parent = parent_obj if override_parent else source_obj.parent
    if eff_parent is not None and eff_parent.users_collection:
        for col in eff_parent.users_collection:
            col.objects.link(inst)
    elif source_obj.users_collection:
        for col in source_obj.users_collection:
            col.objects.link(inst)
    else:
        context.collection.objects.link(inst)

    src_world = get_effective_world_matrix(source_obj)
    target_world = world_matrix.copy() if world_matrix is not None else src_world.copy()

    if eff_parent is not None:
        inst.parent = eff_parent
        inst.matrix_parent_inverse = Matrix.Identity(4)
    set_object_world_matrix(inst, target_world)

    # Clonar recursivamente los subgrupos hijos manteniendo su transformación relativa exacta dentro del padre
    inv_src_world = src_world.inverted_safe()
    for child in source_obj.children:
        if is_sketch_object(child):
            rel_child = inv_src_world @ get_effective_world_matrix(child)
            child_target_world = target_world @ rel_child
            make_component_instance(
                context,
                child,
                world_matrix=child_target_world,
                override_parent=True,
                parent_obj=inst,
            )
        else:
            from .construction import is_measure
            if not is_measure(child):
                clone_native_subtree(child, inst, linked=True)
    from .construction import sync_measures
    sync_measures(inst, KERNEL.export_dimensions(ensure_sketch_context(source_obj)))

    if context.view_layer is not None:
        context.view_layer.update()
    return inst


def make_object_unique(obj) -> int:
    """Desvincula una instancia `Alt+D` clonando su `Mesh` y creando su propio `ContextId`."""
    if not is_sketch_object(obj) or obj.data is None:
        return 0
    old_ctx = ensure_sketch_context(obj)
    if obj.data.users <= 1:
        return old_ctx

    new_mesh = obj.data.copy()
    obj.data = new_mesh
    new_ctx = KERNEL.clone_context(old_ctx)
    _CTX_MESH_OWNER[new_ctx] = new_mesh.name
    sync_rust_to_blender_mesh(obj, new_ctx)
    return new_ctx


def write_mesh_buffers(mesh, ctx_id, local_clips=None):
    """Write to an isolated Mesh as well as the live display cache."""
    verts, edges, edge_flags, loop_verts, loop_edges, face_ids, mat_indices, loop_uvs = KERNEL.export_mesh_ex(
        ctx_id,
        local_clips if local_clips else None,
    )
    mesh.clear_geometry()

    num_verts = len(verts) // 3
    num_edges = len(edges) // 2
    num_tris = len(face_ids)

    if num_verts > 0:
        mesh.vertices.add(num_verts)
        mesh.vertices.foreach_set("co", verts)

    if num_edges > 0:
        mesh.edges.add(num_edges)
        mesh.edges.foreach_set("vertices", edges)

    if num_tris > 0:
        num_loops = num_tris * 3
        mesh.loops.add(num_loops)
        mesh.loops.foreach_set("vertex_index", loop_verts)
        mesh.loops.foreach_set("edge_index", loop_edges)

        mesh.polygons.add(num_tris)
        mesh.polygons.foreach_set("loop_start", tuple(range(0, num_loops, 3)))
        mesh.polygons.foreach_set("loop_total", [3] * num_tris)

        max_slot = max(len(mesh.materials) - 1, 0)
        if max_slot > 0 and any(m > 0 for m in mat_indices):
            safe_mats = [m if 0 <= m <= max_slot else 0 for m in mat_indices]
            mesh.polygons.foreach_set("material_index", safe_mats)

        if len(loop_uvs) == num_loops * 2:
            uv_layer = mesh.uv_layers.get("UVMap")
            if uv_layer is None:
                uv_layer = mesh.uv_layers.new(name="UVMap")
            uv_layer.data.foreach_set("uv", loop_uvs)

    if num_edges > 0:
        attr_edge = mesh.attributes.get("sketch_edge_flags")
        if attr_edge is None or attr_edge.domain != 'EDGE' or attr_edge.data_type != 'INT':
            if attr_edge is not None:
                mesh.attributes.remove(attr_edge)
            attr_edge = mesh.attributes.new(name="sketch_edge_flags", type='INT', domain='EDGE')
        attr_edge.data.foreach_set("value", edge_flags)

    if num_tris > 0:
        attr_face = mesh.attributes.get("sketch_face_id")
        if attr_face is None or attr_face.domain != 'FACE' or attr_face.data_type != 'INT':
            if attr_face is not None:
                mesh.attributes.remove(attr_face)
            attr_face = mesh.attributes.new(name="sketch_face_id", type='INT', domain='FACE')
        attr_face.data.foreach_set("value", face_ids)

    mesh.update(calc_edges=False)
    # Activar Flat Shading en caras planas y suavizado automático únicamente en superficies curvas (`SOFT`)
    if num_tris > 0:
        has_soft = any((f & 1) != 0 for f in edge_flags)
        if not has_soft:
            mesh.shade_flat()
        else:
            sharp_e_attr = mesh.attributes.get("sharp_edge")
            if sharp_e_attr is None or sharp_e_attr.domain != 'EDGE' or sharp_e_attr.data_type != 'BOOLEAN':
                if sharp_e_attr is not None:
                    mesh.attributes.remove(sharp_e_attr)
                sharp_e_attr = mesh.attributes.new(name="sharp_edge", type='BOOLEAN', domain='EDGE')
            sharp_e_attr.data.foreach_set("value", [f == 0 for f in edge_flags])

            sharp_f_attr = mesh.attributes.get("sharp_face")
            if sharp_f_attr is None or sharp_f_attr.domain != 'FACE' or sharp_f_attr.data_type != 'BOOLEAN':
                if sharp_f_attr is not None:
                    mesh.attributes.remove(sharp_f_attr)
                sharp_f_attr = mesh.attributes.new(name="sharp_face", type='BOOLEAN', domain='FACE')
            sharp_faces = [
                ((edge_flags[loop_edges[3 * t]] | edge_flags[loop_edges[3 * t + 1]] | edge_flags[loop_edges[3 * t + 2]]) & 1) == 0
                for t in range(num_tris)
            ]
            sharp_f_attr.data.foreach_set("value", sharp_faces)


def sync_rust_to_blender_mesh(obj, ctx_id: int, update_blob: bool = True, *, local_clips=None):
    """Sincroniza buffers planos (vértices, aristas, diagonales HIDDEN, caras, materiales, UVs y cortes) usando `foreach_set`."""
    if local_clips is None:
        local_clips = _section_clips_for_sync(obj)
    mesh = obj.data
    write_mesh_buffers(mesh, ctx_id, local_clips)
    # Desactivar el wireframe crudo de Blender para que nunca muestre las diagonales de triangulación `HIDDEN`
    obj.show_wire = False
    obj["blendsketch_section_clipped"] = bool(local_clips)
    # El buffer recortado pertenece al Mesh. El indicador debe coincidir en todas sus instancias.
    if mesh.users > 1:
        for other in bpy.data.objects:
            if other != obj and other.data == mesh and is_sketch_object(other):
                if other.get("blendsketch_section_clipped") != bool(local_clips):
                    other["blendsketch_section_clipped"] = bool(local_clips)
    if local_clips:
        _SECTION_CLIPS_BY_MESH[mesh.as_pointer()] = local_clips
    else:
        _SECTION_CLIPS_BY_MESH.pop(mesh.as_pointer(), None)

    if not update_blob:
        return

    from .construction import sync_measures
    dims = KERNEL.export_dimensions(ctx_id)
    sync_measures(obj, dims)
    raw_bytes = bytes(KERNEL.serialize_context(ctx_id))
    blob_b64 = base64.b64encode(raw_bytes).decode("ascii")
    rev = KERNEL.context_revision(ctx_id) or 1
    _CTX_MESH_OWNER[ctx_id] = mesh.name
    _write_sync_metadata(obj, ctx_id, KERNEL.kernel_uid(), rev, blob_b64)

    # Propagar metadatos a todas las instancias vinculadas Alt+D que comparten `mesh`
    for other_obj in list(bpy.data.objects):
        if other_obj != obj and other_obj.type == 'MESH' and other_obj.data == mesh:
            other_obj["is_sketch_model"] = True
            other_obj["sketch_ctx_id"] = int(ctx_id)
            other_obj["sketch_kernel_uid"] = int(KERNEL.kernel_uid())
            other_obj["sketch_rev"] = int(rev)
            other_obj["sketch_blob"] = blob_b64
            sync_measures(other_obj, dims)
    if get_editing_context_object(bpy.context) == obj:
        save_edit_history(bpy.context)


def refresh_all_section_clipped_meshes():
    """Comparar los planos locales con el último export, sin serializar el grafo."""
    global _REFRESHING_SECTIONS, _SECTIONS_NEED_RESTORE
    if _REFRESHING_SECTIONS:
        return
    _REFRESHING_SECTIONS = True
    try:
        planes = _active_section_planes()
        if not (planes or _SECTION_CLIPS_BY_MESH or _SECTION_CONFLICTS or _SECTIONS_NEED_RESTORE):
            return
        edit = get_editing_context_object()
        candidates = {}
        for obj in bpy.data.objects:
            if not is_sketch_object(obj) or obj.data is None:
                continue
            key = obj.data.as_pointer()
            clips = get_local_clip_planes_for_object(obj, planes)
            candidates.setdefault(key, []).append((obj, clips))
        for cache in (_SECTION_CLIPS_BY_MESH, _SECTION_CONFLICTS):
            for key in cache.keys() - candidates.keys():
                del cache[key]
        for key, peers in candidates.items():
            obj, clips = _resolve_section_export(peers, edit)
            if (_clip_key(clips) == _clip_key(_SECTION_CLIPS_BY_MESH.get(key, []))
                    and all(bool(clips) == bool(peer.get("blendsketch_section_clipped"))
                            for peer, _ in peers)):
                continue
            cid = ensure_sketch_context(obj)
            sync_rust_to_blender_mesh(obj, cid, update_blob=False, local_clips=clips)
        _SECTIONS_NEED_RESTORE = False
    finally:
        _REFRESHING_SECTIONS = False


def _reset_section_cache():
    global _SECTIONS_NEED_RESTORE
    _SECTION_CLIPS_BY_MESH.clear()
    _SECTION_CONFLICTS.clear()
    # A restored Mesh can still contain the previous cropped buffer with cuts disabled.
    _SECTIONS_NEED_RESTORE = True


@persistent
def _on_load_post(_dummy):
    from .workplane import reset
    reset()
    _reset_section_cache()
    _CTX_MESH_OWNER.clear()
    _CTX_BLOBS.clear()
    _EDIT_CONTEXT_STACK.clear()
    _SAVED_SHADING_MODES.clear()
    _TEMP_ISOLATED_HIDDEN_OBJS.clear()
    from .construction import sync_measures, clear_selection
    for obj in list(bpy.data.objects):
        if is_sketch_object(obj):
            try:
                cid = ensure_sketch_context(obj)
                sync_measures(obj, KERNEL.export_dimensions(cid))
            except Exception:
                pass
    clear_selection(bpy.context)
    KERNEL.clear_all_selections()
    save_edit_history()
    refresh_all_section_clipped_meshes()
    try:
        from .shortcuts import rebuild_sketch_shortcut_keymaps
        rebuild_sketch_shortcut_keymaps()
    except Exception:
        pass


@persistent
def _on_undo_redo_post(_dummy):
    _reset_section_cache()
    from .construction import clear_selection, sync_measures
    clear_selection(bpy.context)
    for obj in list(bpy.data.objects):
        if is_sketch_object(obj):
            try:
                cid = ensure_sketch_context(obj, verify_blob=True)
                sync_measures(obj, KERNEL.export_dimensions(cid))
            except Exception:
                pass
    restore_edit_history()


@persistent
def _on_depsgraph_update_post(_scene, _depsgraph=None):
    try:
        normalize_sketch_hierarchy_selection()
    except Exception:
        pass
    refresh_all_section_clipped_meshes()


def register_handlers():
    if _on_load_post not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_load_post)
    for handler_list in (bpy.app.handlers.undo_post, bpy.app.handlers.redo_post):
        if _on_undo_redo_post not in handler_list:
            handler_list.append(_on_undo_redo_post)
    if _on_depsgraph_update_post not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph_update_post)


def unregister_handlers():
    global _REFRESHING_SECTIONS
    from .workplane import reset
    reset()
    # Exit without replacing an in-progress native edit with a clipped buffer.
    previous = _REFRESHING_SECTIONS
    _REFRESHING_SECTIONS = True
    try:
        exit_all_sketch_contexts()
    finally:
        _REFRESHING_SECTIONS = previous
    _reset_section_cache()
    if _on_depsgraph_update_post in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_on_depsgraph_update_post)
    if _on_load_post in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load_post)
    for handler_list in (bpy.app.handlers.undo_post, bpy.app.handlers.redo_post):
        if _on_undo_redo_post in handler_list:
            handler_list.remove(_on_undo_redo_post)
