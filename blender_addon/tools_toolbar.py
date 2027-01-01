import bpy

from bpy_extras import view3d_utils
from mathutils import Vector

from . import materials as _materials_mod
from .hierarchy import (
    KERNEL,
    can_explode_sketch_group,
    ensure_sketch_context,
    get_editing_context_object,
    get_working_axes_world,
    is_sketch_group,
    is_sketch_object,
    peek_sketch_object,
    refresh_all_section_clipped_meshes,
    refresh_scene_attenuation,
)
from .modal_tools import (
    apply_live_soften_from_settings,
    build_eraser_hover_preview,
    build_face_highlight_batches,
    build_flip_planes_hover_overlay,
    build_follow_me_hover_batches,
    build_multi_push_pull_hover_batches,
    build_paint_hover_batches,
    build_scale_cage_hover_overlay,
    build_section_hover_batches,
    find_active_selection_offset_target,
    pick_viewport_face,
    solve_viewport_snap,
    update_overlay_from_snap,
)
from .viewport_overlay import (
    FACE_PICK_TOOL_IDS,
    OVERLAY_STATE,
    build_protractor_3d_batches,
    draw_sketch_workspace_tool_cursor,
    get_active_sketch_tool_id,
    set_overlay_cursor,
    sync_overlay_tool,
)


def _on_fade_setting_updated(self, context):
    refresh_scene_attenuation(context)


def _on_soften_setting_updated(self, context):
    apply_live_soften_from_settings(context)


def _on_section_setting_updated(self, context):
    refresh_all_section_clipped_meshes()
    if context is not None and getattr(context, "area", None) is not None:
        context.area.tag_redraw()


class SketchSnapSettings(bpy.types.PropertyGroup):
    selection_shape: bpy.props.EnumProperty(
        name="Selección", default='BOX', options={'SKIP_SAVE'},
        items=[('BOX', "Caja", "Clic o arrastre de ventana y cruce"),
               ('CIRCLE', "Circle / Spray", "Pinta la selección. Rueda ajusta el radio"),
               ('LASSO', "Lazo", "Traza un contorno libre")],
    )
    spray_radius: bpy.props.IntProperty(name="Radio (px)", min=4, max=300, default=32)
    leader_text: bpy.props.StringProperty(name="Etiqueta", default="Acceso", maxlen=160)
    show_leaders: bpy.props.BoolProperty(name="Mostrar etiquetas", default=True)
    cad_style: bpy.props.EnumProperty(
        name="Estilo CAD", default='EDGES',
        items=[('EDGES', "Aristas", "Aristas CAD visibles"),
               ('PROFILE', "Perfiles", "Resaltar las siluetas y los bordes abiertos"),
               ('XRAY', "Rayos X", "Mostrar las aristas a través de las caras")],
    )
    edit_vertices: bpy.props.BoolProperty(
        name="Vértices", description="Seleccionar y transformar puntos del grupo abierto, incluso a través de las caras",
        default=False, options={'SKIP_SAVE'},
    )
    edit_hidden: bpy.props.BoolProperty(
        name="Geometría oculta", description="Mostrar y editar aristas ocultas y suavizadas sin cambiar sus marcas",
        default=False, options={'SKIP_SAVE'},
    )
    inspect_normals: bpy.props.BoolProperty(
        name="Normales · Frente azul / dorso gris",
        description="Inspeccionar la orientación de las caras del grupo abierto",
        default=False,
    )
    snap_endpoint: bpy.props.BoolProperty(
        name="Endpoint",
        description="Ajustar a vértices existentes y al origen (Verde)",
        default=True,
    )
    snap_midpoint: bpy.props.BoolProperty(
        name="Midpoint",
        description="Ajustar a puntos medios de aristas (Cian)",
        default=True,
    )
    snap_on_edge: bpy.props.BoolProperty(
        name="On Edge",
        description="Deslizar cursor sobre aristas existentes (Rojo)",
        default=True,
    )
    snap_on_face: bpy.props.BoolProperty(
        name="On Face",
        description="Proyectar sobre caras 3D existentes (Azul-Violeta)",
        default=True,
    )
    snap_perpendicular: bpy.props.BoolProperty(
        name="Perpendicular",
        description="Inferir pie perpendicular a 90° sobre aristas (Magenta)",
        default=True,
    )
    snap_axis: bpy.props.BoolProperty(
        name="Ejes XYZ",
        description="Imantar automáticamente a direcciones X (Rojo), Y (Verde) y Z (Azul)",
        default=True,
    )
    snap_radius_px: bpy.props.IntProperty(
        name="Radio (px)",
        description="Sensibilidad del imán en píxeles de pantalla",
        default=14,
        min=5,
        max=40,
    )
    rectangle_snap_px: bpy.props.IntProperty(
        name="Rectángulo (px)",
        description="Radio para esquinas en el plano de dibujo. 0 desactiva los imanes y el cuadrado automático. Shift fuerza cuadrado",
        default=6, min=0, max=20,
    )
    arc_segments: bpy.props.IntProperty(
        name="Segs Arco",
        description="Cantidad de segmentos al trazar arcos",
        default=12,
        min=3,
        max=128,
    )
    polygon_sides: bpy.props.IntProperty(
        name="Lados", description="Lados del polígono regular", default=6, min=3, max=256,
    )
    circle_segments: bpy.props.IntProperty(
        name="Segs Círculo",
        description="Cantidad de lados por defecto al trazar Círculos",
        default=24,
        min=3,
        max=256,
    )
    show_guides: bpy.props.BoolProperty(
        name="Guías",
        description="Mostrar e imantar Líneas Guía y Puntos Guía constructivos",
        default=True,
        update=lambda self, ctx: ctx.area.tag_redraw() if (ctx and ctx.area) else None,
    )
    fade_rest_of_model: bpy.props.BoolProperty(
        name="Atenuar Escena",
        description="Oscurecer visualmente el resto del modelo al entrar a editar un Grupo o Componente",
        default=True,
        update=_on_fade_setting_updated,
    )
    fade_rest_strength: bpy.props.FloatProperty(
        name="Oscuridad Resto",
        description="Intensidad del oscurecimiento sobre el resto de la escena al editar un Grupo (velo GPU + propiedad blendsketch_fade_strength)",
        default=0.52,
        min=0.05,
        max=0.92,
        step=5,
        precision=2,
        update=_on_fade_setting_updated,
    )
    hide_rest_of_model: bpy.props.BoolProperty(
        name="Aislar Grupo",
        description="Ocultar por completo el resto del modelo mientras editas dentro de un Grupo (Hide Rest of Model, respeta luces y cámaras)",
        default=False,
        update=_on_fade_setting_updated,
    )
    show_cad_edges: bpy.props.BoolProperty(
        name="Bordes CAD",
        description="Mostrar en el Viewport todas tus líneas dibujadas y ocultar las diagonales de triangulación",
        default=True,
        update=lambda self, ctx: ctx.area.tag_redraw() if (ctx and ctx.area) else None,
    )
    soften_angle_deg: bpy.props.FloatProperty(
        name="Ángulo (°)",
        description="Umbral de ángulo entre caras (0° – 180°) para suavizar aristas en vivo (Soften / Smooth Edges)",
        default=20.0,
        min=0.0,
        max=180.0,
        step=100,
        precision=1,
        update=_on_soften_setting_updated,
    )
    soften_coplanar: bpy.props.BoolProperty(
        name="Suavizar Coplanares",
        description="Suavizar y ocultar también las aristas internas entre caras coplanares (0°)",
        default=False,
        update=_on_soften_setting_updated,
    )
    measure_display: bpy.props.EnumProperty(
        name="Medidas",
        items=[
            ('LIVE', "Junto al cursor", "Medida en vivo y entrada de teclado junto al ratón"),
            ('TYPED', "Al escribir", "Mostrar el indicador solo al introducir valores"),
            ('CLASSIC', "Clásico", "Entrada junto al punto de ajuste o en la esquina de la vista"),
        ],
        default='LIVE',
    )
    show_tool_cursor_icon: bpy.props.BoolProperty(
        name="Icono en Cursor",
        description="Mostrar un icono vectorial distintivo junto al cursor del ratón para cada herramienta BlendSketch",
        default=True,
        update=lambda self, ctx: ctx.area.tag_redraw() if (ctx and ctx.area) else None,
    )
    active_paint_material: bpy.props.PointerProperty(
        type=bpy.types.Material,
        name="Material Activo",
        description="Material activo para la herramienta Bote de Pintura (Paint Bucket)",
    )
    material_browser_tab: bpy.props.EnumProperty(
        name="Vista Materiales",
        items=[
            ('MODEL', "En el modelo", "Materiales presentes en la escena (BlendSketch y nativos)"),
            ('LIBRARY', "Biblioteca", "Presets arquitectónicos y creación rápida de materiales"),
        ],
        default='MODEL',
    )
    mat_page: bpy.props.IntProperty(name="Página", min=1, default=1, options={'SKIP_SAVE'})
    mat_search: bpy.props.StringProperty(
        name="Buscar material", options={'TEXTEDIT_UPDATE', 'SKIP_SAVE'},
        update=lambda self, context: setattr(self, "mat_page", 1),
    )
    mat_show_all_library: bpy.props.BoolProperty(
        update=lambda self, context: setattr(self, "mat_page", 1),
        name="Mostrar sin usar",
        description="Incluir materiales del archivo que aún no estén asignados a objetos de la escena",
        default=False,
    )
    mat_show_pbr_details: bpy.props.BoolProperty(
        name="Ajustes PBR",
        description="Mostrar controles de Roughness, Metallic, Transmission y Normal/Bump para Cycles/EEVEE",
        default=False,
    )
    mat_edit_lock_aspect: bpy.props.BoolProperty(
        name="Bloquear proporción",
        description="Mantener la proporción entre Ancho (m) y Alto (m) al escalar la textura",
        default=True,
    )
    mat_edit_color: bpy.props.FloatVectorProperty(
        name="Color / Tinte",
        subtype='COLOR',
        size=3,
        min=0.0,
        max=1.0,
        get=lambda self: _materials_mod.get_mat_edit_color(self),
        set=lambda self, v: _materials_mod.set_mat_edit_color(self, v),
    )
    mat_edit_opacity: bpy.props.FloatProperty(
        name="Opacidad",
        subtype='FACTOR',
        min=0.0,
        max=1.0,
        get=lambda self: _materials_mod.get_mat_edit_opacity(self),
        set=lambda self, v: _materials_mod.set_mat_edit_opacity(self, v),
    )
    mat_edit_width_m: bpy.props.FloatProperty(
        name="Ancho (m)",
        min=0.01,
        max=100.0,
        precision=2,
        get=lambda self: _materials_mod.get_mat_edit_width_m(self),
        set=lambda self, v: _materials_mod.set_mat_edit_width_m(self, v),
    )
    mat_edit_height_m: bpy.props.FloatProperty(
        name="Alto (m)",
        min=0.01,
        max=100.0,
        precision=2,
        get=lambda self: _materials_mod.get_mat_edit_height_m(self),
        set=lambda self, v: _materials_mod.set_mat_edit_height_m(self, v),
    )
    enable_section_cuts: bpy.props.BoolProperty(
        name="Cortes Activos",
        description="Activar o pausar globalmente el recorte en vivo de los Section Planes en el Viewport y motores de render",
        default=True,
        update=_on_section_setting_updated,
    )
    show_section_planes: bpy.props.BoolProperty(
        name="Planos de Corte",
        description="Mostrar los marcos y flechas de los Section Planes en el Viewport 3D",
        default=True,
        update=lambda self, ctx: ctx.area.tag_redraw() if (ctx and ctx.area) else None,
    )
    show_dimensions: bpy.props.BoolProperty(
        name="Cotas 3D",
        description="Mostrar las Cotas Arquitectónicas 3D (Dimensions) en el Viewport",
        default=True,
        update=lambda self, ctx: ctx.area.tag_redraw() if (ctx and ctx.area) else None,
    )


def draw_shared_sketch_header(
    context,
    layout,
    show_arc_segments=False,
    show_circle_segments=False,
    show_push_pull_modes=False,
    show_paint_controls=False,
):
    snaps = context.scene.sketch_snaps

    if show_paint_controls:
        p_row = layout.row(align=True)
        p_row.prop(snaps, "active_paint_material", text="Material")
        p_row.operator("sketch_mode.create_paint_material", text="", icon='ADD')
        p_row.operator("sketch_mode.create_textured_material", text="", icon='IMAGE_DATA')
        layout.separator()

    if show_push_pull_modes:
        cur_tid = get_active_sketch_tool_id(context)
        pp_row = layout.row(align=True)
        pp_row.label(text="Modo:")
        for t_id, t_lbl in (
            ("sketch_mode.push_pull_tool", "Clásico"),
            ("sketch_mode.push_pull_normals_tool", "Normales"),
            ("sketch_mode.push_pull_individual_tool", "Individual"),
            ("sketch_mode.push_pull_vector_tool", "Vectorial"),
        ):
            op_sw = pp_row.operator("wm.tool_set_by_id", text=t_lbl, depress=(cur_tid == t_id))
            op_sw.name = t_id
        layout.separator()

    row = layout.row(align=True)
    row.label(text="Imán:")
    row.prop(snaps, "snap_endpoint", toggle=True)
    row.prop(snaps, "snap_midpoint", toggle=True)
    row.prop(snaps, "snap_on_edge", toggle=True)
    row.prop(snaps, "snap_on_face", toggle=True)
    row.prop(snaps, "snap_perpendicular", toggle=True)
    row.prop(snaps, "snap_axis", toggle=True)
    if get_active_sketch_tool_id(context) == "sketch_mode.rectangle_tool":
        layout.prop(snaps, "rectangle_snap_px", slider=True)
    else:
        layout.prop(snaps, "snap_radius_px", slider=True)

    if show_arc_segments:
        layout.separator()
        layout.prop(snaps, "arc_segments")
    if show_circle_segments:
        layout.separator()
        layout.prop(snaps, "circle_segments")

    layout.separator()
    grp_row = layout.row(align=True)
    grp_row.operator("sketch_mode.open_shortcuts_popup", text="Atajos", icon='KEYINGSET')
    grp_row.prop(snaps, "show_cad_edges", toggle=True, icon='MOD_WIREFRAME')
    grp_row.prop(snaps, "show_guides", toggle=True, icon='SNAP_MIDPOINT')
    if KERNEL.total_guide_count() > 0:
        grp_row.operator("sketch_mode.clear_guides", text="Borrar Guías", icon='X')
    if KERNEL.total_dimension_count() > 0:
        grp_row.prop(snaps, "show_dimensions", toggle=True, icon='DRIVER_DISTANCE')
        grp_row.operator("sketch_mode.clear_dimensions", text="Borrar Cotas", icon='X')

    # Contar si hay caras, aristas o subgrupos seleccionados en el nivel actual
    sel_f, sel_e = 0, 0
    curr_target = peek_sketch_object(context)
    if curr_target is not None:
        sel_f, sel_e = KERNEL.selection_counts(ensure_sketch_context(curr_target))

    active_obj = context.active_object
    edit_ctx = get_editing_context_object(context)
    if edit_ctx and snaps.edit_vertices:
        count = len(KERNEL.get_selected_vertices(ensure_sketch_context(edit_ctx)))
        grp_row.menu("VIEW3D_MT_sketch_vertices", text=f"Vértices seleccionados · {count}", icon='VERTEXSEL')
    if edit_ctx and snaps.edit_hidden:
        grp_row.label(text="Geometría oculta", icon='HIDE_OFF')
    sel_level_groups = [
        o for o in context.selected_objects
        if is_sketch_group(o) and o != edit_ctx and o.parent == edit_ctx
    ]

    if sel_f > 0 or sel_e > 0:
        if sel_e == 1 and sel_f == 0:
            grp_row.operator("sketch_mode.divide_edge", text="Dividir", icon='MOD_MULTIRES')
        grp_row.operator(
            "sketch_mode.make_group",
            text=f"Agrupar Selección ({sel_f}F/{sel_e}E)",
            icon='OUTLINER_OB_GROUP_INSTANCE',
        )
        grp_row.operator("sketch_mode.delete_selected", text="Borrar", icon='TRASH')
    elif len(sel_level_groups) >= 2:
        grp_row.operator(
            "sketch_mode.make_group",
            text=f"Agrupar {len(sel_level_groups)} Grupos",
            icon='OUTLINER_OB_GROUP_INSTANCE',
        )
        grp_row.operator("sketch_mode.delete_selected", text="Borrar", icon='TRASH')
    elif len(sel_level_groups) == 1:
        grp_row.operator("sketch_mode.make_group", text="Agrupar (Ctrl+G)", icon='OUTLINER_OB_GROUP_INSTANCE')
        grp_row.operator("sketch_mode.delete_selected", text="Borrar", icon='TRASH')
    else:
        grp_row.operator("sketch_mode.make_group", text="Agrupar (Ctrl+G)", icon='OUTLINER_OB_GROUP_INSTANCE')

    if is_sketch_group(active_obj) and active_obj != edit_ctx:
        grp_row.operator(
            "sketch_mode.enter_selected_group",
            text=f"Editar '{active_obj.name}'",
            icon='EDITMODE_HLT',
        )
        if can_explode_sketch_group(active_obj):
            grp_row.operator("sketch_mode.explode_group", text="Explotar", icon='MOD_EXPLODE')

    if is_sketch_object(active_obj) and active_obj.data is not None and active_obj.data.users > 1:
        grp_row.operator("sketch_mode.make_unique", text=f"Único ({active_obj.data.users})", icon='DUPLICATE')

    if edit_ctx is not None:
        grp_row.operator("sketch_mode.context_menu", text="Acciones", icon='MENU_PANEL')
        grp_row.prop(snaps, "fade_rest_of_model", toggle=True)
        grp_row.prop(snaps, "hide_rest_of_model", toggle=True, icon='RESTRICT_VIEW_ON')
        grp_row.operator("sketch_mode.exit_context", text=f"Salir ({edit_ctx.name})", icon='LOOP_BACK')
    else:
        grp_row.operator("sketch_mode.new_empty_group", text="Nuevo Grupo", icon='ADD')


# Todos los atajos de teclado se gestionan dinámicamente desde `shortcuts.py` (activos SOLO dentro de un SketchGroup)
COMMON_SHORTCUT_KEYMAP = ()


class SKETCH_GT_snap_probe(bpy.types.Gizmo):
    bl_idname = "VIEW3D_GT_sketch_snap_probe"

    def draw(self, context):
        pass

    def test_select(self, context, location):
        tool_id = sync_overlay_tool(context)
        if OVERLAY_STATE.modal_active:
            return -1
        if tool_id is None:
            return -1

        mx, my = float(location[0]), float(location[1])
        set_overlay_cursor(context, mx, my, badge="")

        if tool_id == "sketch_mode.flip_tool":
            OVERLAY_STATE.extra_2d_markers = []
            OVERLAY_STATE.extra_screen_markers = []
            OVERLAY_STATE.show_hidden_geometry = False
            build_flip_planes_hover_overlay(context, mx, my)
            if context.area is not None:
                context.area.tag_redraw()
            return -1

        OVERLAY_STATE.extra_3d_tris = []

        # En Sketch Select no mostramos el puntito de imán de dibujo
        if tool_id == "sketch_mode.select_tool":
            OVERLAY_STATE.hover_visible = False
            OVERLAY_STATE.show_hidden_geometry = False
            OVERLAY_STATE.extra_3d_batches = []
            OVERLAY_STATE.extra_2d_markers = []
            settings = context.scene.sketch_snaps
            OVERLAY_STATE.extra_screen_markers = (
                [(mx, my, "CIRCLE", (.2, .65, 1., .13), settings.spray_radius)]
                if settings.selection_shape == 'CIRCLE' else [])
            if settings.selection_shape == 'CIRCLE':
                context.area.tag_redraw()
            return -1

        if tool_id == "sketch_mode.bevel_tool":
            from .entity_info import bevel_pick
            OVERLAY_STATE.hover_visible = False
            OVERLAY_STATE.extra_3d_batches = []
            picked = bevel_pick(context, mx, my)
            if picked:
                _, points = picked
                OVERLAY_STATE.extra_3d_batches = [(points, (0.04, 0.68, 1., 1.), 3.5)]
            context.area.tag_redraw()
            return -1

        if tool_id == "sketch_mode.eraser_tool":
            build_eraser_hover_preview(context, mx, my)
            if context.area is not None:
                context.area.tag_redraw()
            return -1

        if tool_id == "sketch_mode.scale_tool":
            OVERLAY_STATE.extra_screen_markers = []
            OVERLAY_STATE.show_hidden_geometry = False
            build_scale_cage_hover_overlay(context, mx, my)
            if context.area is not None:
                context.area.tag_redraw()
            return -1

        OVERLAY_STATE.extra_2d_markers = []
        OVERLAY_STATE.extra_screen_markers = []
        OVERLAY_STATE.show_hidden_geometry = False

        if tool_id in FACE_PICK_TOOL_IDS:
            if tool_id == "sketch_mode.paint_tool":
                OVERLAY_STATE.hover_visible = False
                OVERLAY_STATE.start_pt = None
                OVERLAY_STATE.current_pt = None
                OVERLAY_STATE.extra_3d_batches = build_paint_hover_batches(context, mx, my)
                if context.area is not None:
                    context.area.tag_redraw()
                return -1

            if tool_id == "sketch_mode.section_tool":
                OVERLAY_STATE.hover_visible = False
                OVERLAY_STATE.start_pt = None
                OVERLAY_STATE.current_pt = None
                OVERLAY_STATE.extra_3d_batches = build_section_hover_batches(context, mx, my)
                if context.area is not None:
                    context.area.tag_redraw()
                return -1

            if tool_id in (
                "sketch_mode.push_pull_normals_tool",
                "sketch_mode.push_pull_individual_tool",
                "sketch_mode.push_pull_vector_tool",
            ):
                pp_mode = {
                    "sketch_mode.push_pull_normals_tool": "NORMALS",
                    "sketch_mode.push_pull_individual_tool": "INDIVIDUAL",
                    "sketch_mode.push_pull_vector_tool": "VECTOR",
                }[tool_id]
                OVERLAY_STATE.hover_visible = False
                OVERLAY_STATE.start_pt = None
                OVERLAY_STATE.current_pt = None
                OVERLAY_STATE.extra_3d_batches = build_multi_push_pull_hover_batches(context, mx, my, mode=pp_mode)
                if context.area is not None:
                    context.area.tag_redraw()
                return -1

            if tool_id == "sketch_mode.follow_me_tool":
                OVERLAY_STATE.hover_visible = False
                OVERLAY_STATE.start_pt = None
                OVERLAY_STATE.current_pt = None
                OVERLAY_STATE.extra_3d_batches = build_follow_me_hover_batches(context, mx, my)
                if context.area is not None:
                    context.area.tag_redraw()
                return -1

            # Si estamos en Sketch Offset y ya hay aristas/caras seleccionadas, no resaltar caras ajenas bajo el cursor
            if tool_id == "sketch_mode.offset_tool":
                _, _, sel_frame = find_active_selection_offset_target(context)
                if sel_frame is not None:
                    OVERLAY_STATE.hover_visible = False
                    OVERLAY_STATE.start_pt = None
                    OVERLAY_STATE.current_pt = None
                    OVERLAY_STATE.extra_3d_batches = []
                    if context.area is not None:
                        context.area.tag_redraw()
                    return -1

            picked, _, _ = pick_viewport_face(context, mx, my)
            if picked is not None:
                OVERLAY_STATE.hover_visible = False
                OVERLAY_STATE.start_pt = None
                OVERLAY_STATE.current_pt = None
                OVERLAY_STATE.extra_3d_batches = build_face_highlight_batches(picked)
            else:
                OVERLAY_STATE.extra_3d_batches = []
                OVERLAY_STATE.hover_visible = False
        else:
            OVERLAY_STATE.extra_3d_batches = []
            from .workplane import DRAW_TOOLS
            res = solve_viewport_snap(context, mx, my, drawing=tool_id in DRAW_TOOLS,
                                      rectangle=tool_id == "sketch_mode.rectangle_tool")
            if res is not None and res.valid:
                if tool_id in ("sketch_mode.rotate_tool", "sketch_mode.protractor_tool"):
                    update_overlay_from_snap(res, start_pt=None, axis_locked=False, typed_buffer="")
                    c_pt = Vector(res.world_pos)
                    picked_f, _, _ = pick_viewport_face(context, mx, my, allow_closed_reference=True)
                    if tool_id == "sketch_mode.rotate_tool":
                        from .operators.quick import point
                        depth = context.region_data.view_location
                        c_pt = point(context, (mx,my), depth, face=picked_f, snap=res)
                        OVERLAY_STATE.current_pt = c_pt
                    _ow, _xw, _yw, zw, _ = get_working_axes_world(context)
                    p_norm = Vector(picked_f.normal_world).normalized() if picked_f is not None else zw
                    p_code = 0 if picked_f is not None else 3
                    rad_w = 0.85
                    if context.region is not None and context.region_data is not None:
                        p2d = view3d_utils.location_3d_to_region_2d(context.region, context.region_data, c_pt)
                        if p2d is not None:
                            poff = view3d_utils.region_2d_to_location_3d(
                                context.region, context.region_data, (p2d.x + 60.0, p2d.y), c_pt
                            )
                            rad_w = max(0.15, min(25.0, (poff - c_pt).length))
                    OVERLAY_STATE.extra_3d_batches = build_protractor_3d_batches(
                        c_pt, p_norm, radius=rad_w, plane_code=p_code
                    )
                elif tool_id == "sketch_mode.axes_tool":
                    update_overlay_from_snap(res, start_pt=None, axis_locked=False, typed_buffer="")
                    c_pt = Vector(res.world_pos)
                    _ow, xw, yw, zw, _ = get_working_axes_world(context)
                    OVERLAY_STATE.extra_3d_batches = [
                        ([c_pt, c_pt + xw * 1.8], (0.96, 0.22, 0.22, 0.95), 2.8),
                        ([c_pt, c_pt + yw * 1.8], (0.20, 0.88, 0.25, 0.95), 2.8),
                        ([c_pt, c_pt + zw * 1.8], (0.25, 0.58, 1.00, 0.95), 2.8),
                    ]
                elif res.snap_kind != "NONE" or res.has_guide_pt:
                    update_overlay_from_snap(res, start_pt=None, axis_locked=False, typed_buffer="")
                else:
                    OVERLAY_STATE.hover_visible = False
                    OVERLAY_STATE.current_pt = None
            else:
                OVERLAY_STATE.hover_visible = False
                OVERLAY_STATE.current_pt = None

        if context.area is not None:
            context.area.tag_redraw()
        return -1


class SKETCH_GGT_snap_hover(bpy.types.GizmoGroup):
    bl_idname = "VIEW3D_GGT_sketch_snap_hover"
    bl_label = "Sketch Snap Hover"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'WINDOW'
    bl_options = {'3D', 'PERSISTENT'}

    def setup(self, context):
        gz = self.gizmos.new(SKETCH_GT_snap_probe.bl_idname)
        gz.use_draw_modal = False


class SKETCH_TOOL_select(bpy.types.WorkSpaceTool):
    bl_space_type = 'VIEW_3D'
    bl_context_mode = 'OBJECT'
    bl_idname = "sketch_mode.select_tool"
    bl_label = "Select"
    bl_description = (
        "Selecciona con Caja, Circle / Spray o Lazo en la cabecera. Shift suma y Ctrl resta en Spray y Lazo. "
        "Clic Derecho para Menú Contextual Sketch, agrupa (Ctrl+G), borra (X) y entra/sale con Doble Clic"
    )
    bl_icon = "ops.generic.select"
    bl_cursor = 'DEFAULT'
    bl_widget = "VIEW3D_GGT_sketch_snap_hover"
    draw_cursor = draw_sketch_workspace_tool_cursor
    bl_keymap = (
        *COMMON_SHORTCUT_KEYMAP,
        ("sketch_mode.select", {"type": 'LEFTMOUSE', "value": 'PRESS'}, None),
        ("sketch_mode.select", {"type": 'LEFTMOUSE', "value": 'PRESS', "shift": True}, None),
        ("sketch_mode.select", {"type": 'LEFTMOUSE', "value": 'PRESS', "ctrl": True}, None),
        ("sketch_mode.select", {"type": 'LEFTMOUSE', "value": 'PRESS', "ctrl": True, "shift": True}, None),
        ("sketch_mode.context_menu", {"type": 'RIGHTMOUSE', "value": 'PRESS'}, None),
    )

    def draw_settings(context, layout, tool):
        settings = context.scene.sketch_snaps
        layout.prop(settings, "selection_shape", text="")
        if settings.selection_shape == 'CIRCLE':
            layout.prop(settings, "spray_radius")
        draw_shared_sketch_header(context, layout)



class SKETCH_TOOL_eraser(bpy.types.WorkSpaceTool):
    bl_space_type = 'VIEW_3D'
    bl_context_mode = 'OBJECT'
    bl_idname = "sketch_mode.eraser_tool"
    bl_label = "Eraser"
    bl_description = (
        "Borrador estilo SketchUp (atajo Alt+X): arrastra para borrar aristas y guías; "
        "Ctrl suaviza (Soften), Shift oculta (Hide) y Ctrl+Shift muestra/endurece"
    )
    bl_icon = "ops.gpencil.draw.eraser"
    bl_cursor = 'ERASER'
    bl_widget = "VIEW3D_GGT_sketch_snap_hover"
    draw_cursor = draw_sketch_workspace_tool_cursor
    bl_keymap = (
        *COMMON_SHORTCUT_KEYMAP,
        ("sketch_mode.eraser", {"type": 'LEFTMOUSE', "value": 'PRESS'}, None),
        ("sketch_mode.eraser", {"type": 'LEFTMOUSE', "value": 'PRESS', "ctrl": True}, None),
        ("sketch_mode.eraser", {"type": 'LEFTMOUSE', "value": 'PRESS', "shift": True}, None),
        ("sketch_mode.eraser", {"type": 'LEFTMOUSE', "value": 'PRESS', "ctrl": True, "shift": True}, None),
    )

    def draw_settings(context, layout, tool):
        draw_shared_sketch_header(context, layout)



class SKETCH_TOOL_line(bpy.types.WorkSpaceTool):
    bl_space_type = 'VIEW_3D'
    bl_context_mode = 'OBJECT'
    bl_idname = "sketch_mode.line_tool"
    bl_label = "Line"
    bl_description = "Dibuja líneas con imán CAD, ejes X/Y/Z, bloqueo planar Shift+X/Y/Z y Mano Alzada (Alt+Arrastrar)"
    bl_icon = "ops.gpencil.draw.line"
    bl_cursor = 'CROSSHAIR'
    bl_widget = "VIEW3D_GGT_sketch_snap_hover"
    draw_cursor = draw_sketch_workspace_tool_cursor
    bl_keymap = (
        *COMMON_SHORTCUT_KEYMAP,
        ("sketch_mode.draw_line", {"type": 'LEFTMOUSE', "value": 'PRESS'}, None),
        ("sketch_mode.draw_freehand", {"type": 'LEFTMOUSE', "value": 'PRESS', "alt": True}, None),
    )

    def draw_settings(context, layout, tool):
        draw_shared_sketch_header(context, layout)



class SKETCH_TOOL_rectangle(bpy.types.WorkSpaceTool):
    bl_space_type = 'VIEW_3D'
    bl_context_mode = 'OBJECT'
    bl_idname = "sketch_mode.rectangle_tool"
    bl_label = "Rectangle"
    bl_description = "Rectángulo sobre cara o plano. Ctrl dibuja desde el centro, Shift fuerza cuadrado. Alt libera imanes tras el primer clic. Alt+Clic inicia Rectángulo Rotado"
    bl_icon = "ops.gpencil.primitive_box"
    bl_cursor = 'CROSSHAIR'
    bl_widget = "VIEW3D_GGT_sketch_snap_hover"
    draw_cursor = draw_sketch_workspace_tool_cursor
    bl_keymap = (
        *COMMON_SHORTCUT_KEYMAP,
        *(("sketch_mode.draw_rectangle", {"type": 'LEFTMOUSE', "value": 'PRESS', **mods}, None)
          for mods in ({}, {"ctrl": True}, {"shift": True}, {"ctrl": True, "shift": True})),
        ("sketch_mode.draw_rotated_rectangle", {"type": 'LEFTMOUSE', "value": 'PRESS', "alt": True}, None),
    )

    def draw_settings(context, layout, tool):
        draw_shared_sketch_header(context, layout)



class SKETCH_TOOL_arc(bpy.types.WorkSpaceTool):
    bl_space_type = 'VIEW_3D'
    bl_context_mode = 'OBJECT'
    bl_idname = "sketch_mode.arc_tool"
    bl_label = "Arc"
    bl_description = (
        "Dibuja Arcos de 2 Puntos (Clic), Arco por Centro / Sector Pie (Alt+Clic, tecla P) "
        "y Arco exacto por 3 Puntos (Shift+Alt+Clic)"
    )
    bl_icon = "ops.gpencil.primitive_arc"
    bl_cursor = 'CROSSHAIR'
    bl_widget = "VIEW3D_GGT_sketch_snap_hover"
    draw_cursor = draw_sketch_workspace_tool_cursor
    bl_keymap = (
        *COMMON_SHORTCUT_KEYMAP,
        ("sketch_mode.draw_arc", {"type": 'LEFTMOUSE', "value": 'PRESS'}, None),
        ("sketch_mode.draw_arc_center", {"type": 'LEFTMOUSE', "value": 'PRESS', "alt": True}, None),
        ("sketch_mode.draw_arc_3pt", {"type": 'LEFTMOUSE', "value": 'PRESS', "alt": True, "shift": True}, None),
    )

    def draw_settings(context, layout, tool):
        draw_shared_sketch_header(context, layout, show_arc_segments=True)


class SKETCH_TOOL_circle(bpy.types.WorkSpaceTool):
    bl_space_type = 'VIEW_3D'
    bl_context_mode = 'OBJECT'
    bl_idname = "sketch_mode.circle_tool"
    bl_label = "Circle"
    bl_description = (
        "Dibuja Círculos (cilindros suaves al extruir) o Polígonos regulares (tecla P o 6p), "
        "con bloqueo X/Y/Z e imán automático al Centro (atajo C)"
    )
    bl_icon = "ops.gpencil.primitive_circle"
    bl_cursor = 'CROSSHAIR'
    bl_widget = "VIEW3D_GGT_sketch_snap_hover"
    draw_cursor = draw_sketch_workspace_tool_cursor
    bl_keymap = (
        *COMMON_SHORTCUT_KEYMAP,
        ("sketch_mode.draw_circle", {"type": 'LEFTMOUSE', "value": 'PRESS'}, None),
    )

    def draw_settings(context, layout, tool):
        draw_shared_sketch_header(context, layout, show_circle_segments=True)


class SKETCH_TOOL_freehand(bpy.types.WorkSpaceTool):
    bl_space_type = 'VIEW_3D'
    bl_context_mode = 'OBJECT'
    bl_idname = "sketch_mode.freehand_tool"
    bl_label = "Freehand"
    bl_description = "Mano alzada · Arrastra para dibujar"
    bl_icon = SKETCH_TOOL_line.bl_icon
    bl_cursor = 'CROSSHAIR'
    bl_widget = "VIEW3D_GGT_sketch_snap_hover"
    draw_cursor = draw_sketch_workspace_tool_cursor
    bl_keymap = (
        ("sketch_mode.draw_freehand", {"type": 'LEFTMOUSE', "value": 'PRESS'}, None),
    )
    draw_settings = staticmethod(SKETCH_TOOL_line.draw_settings)


class SKETCH_TOOL_rotated_rectangle(bpy.types.WorkSpaceTool):
    bl_space_type = 'VIEW_3D'
    bl_context_mode = 'OBJECT'
    bl_idname = "sketch_mode.rotated_rectangle_tool"
    bl_label = "Rotated Rectangle"
    bl_description = "Rectángulo rotado · Marca tres puntos"
    bl_icon = SKETCH_TOOL_rectangle.bl_icon
    bl_cursor = 'CROSSHAIR'
    bl_widget = "VIEW3D_GGT_sketch_snap_hover"
    draw_cursor = draw_sketch_workspace_tool_cursor
    bl_keymap = (
        ("sketch_mode.draw_rotated_rectangle", {"type": 'LEFTMOUSE', "value": 'PRESS'}, None),
    )
    draw_settings = staticmethod(SKETCH_TOOL_rectangle.draw_settings)


class SKETCH_TOOL_circle_2pt(bpy.types.WorkSpaceTool):
    bl_space_type = 'VIEW_3D'
    bl_context_mode = 'OBJECT'
    bl_idname = "sketch_mode.circle_2pt_tool"
    bl_label = "2-Point Circle"
    bl_description = "Círculo por diámetro · Marca dos extremos o escribe la longitud. Ns cambia los lados"
    bl_icon = "ops.generic.select_circle"
    bl_cursor = 'CROSSHAIR'
    bl_widget = "VIEW3D_GGT_sketch_snap_hover"
    draw_cursor = draw_sketch_workspace_tool_cursor
    bl_keymap = (
        ("sketch_mode.draw_circle", {"type": 'LEFTMOUSE', "value": 'PRESS'}, {"properties": [("two_point", True)]}),
    )
    def draw_settings(context, layout, tool):
        draw_shared_sketch_header(context, layout, show_circle_segments=True)


class SKETCH_TOOL_arc_center(bpy.types.WorkSpaceTool):
    bl_space_type = 'VIEW_3D'
    bl_context_mode = 'OBJECT'
    bl_idname = "sketch_mode.arc_center_tool"
    bl_label = "Arc Center"
    bl_description = "Arco por centro · P alterna el sector"
    bl_icon = SKETCH_TOOL_arc.bl_icon
    bl_cursor = 'CROSSHAIR'
    bl_widget = "VIEW3D_GGT_sketch_snap_hover"
    draw_cursor = draw_sketch_workspace_tool_cursor
    bl_keymap = (
        ("sketch_mode.draw_arc_center", {"type": 'LEFTMOUSE', "value": 'PRESS'}, None),
    )
    draw_settings = staticmethod(SKETCH_TOOL_arc.draw_settings)


class SKETCH_TOOL_arc_3pt(bpy.types.WorkSpaceTool):
    bl_space_type = 'VIEW_3D'
    bl_context_mode = 'OBJECT'
    bl_idname = "sketch_mode.arc_3pt_tool"
    bl_label = "Arc 3 Points"
    bl_description = "Arco por tres puntos"
    bl_icon = SKETCH_TOOL_arc.bl_icon
    bl_cursor = 'CROSSHAIR'
    bl_widget = "VIEW3D_GGT_sketch_snap_hover"
    draw_cursor = draw_sketch_workspace_tool_cursor
    bl_keymap = (
        ("sketch_mode.draw_arc_3pt", {"type": 'LEFTMOUSE', "value": 'PRESS'}, None),
    )
    draw_settings = staticmethod(SKETCH_TOOL_arc.draw_settings)


class SKETCH_TOOL_push_pull(bpy.types.WorkSpaceTool):
    bl_space_type = 'VIEW_3D'
    bl_context_mode = 'OBJECT'
    bl_idname = "sketch_mode.push_pull_tool"
    bl_label = "Push/Pull"
    bl_description = (
        "Push/Pull Clásico (E, Alt+E para modos): extruye caras planas, perfora vanos pasantes, "
        "repite medida con Doble Clic y crea nueva cara con Ctrl (mantén clic en el icono para ver más modos Push/Pull)"
    )
    bl_icon = "ops.mesh.extrude_manifold"
    bl_cursor = 'CROSSHAIR'
    bl_widget = "VIEW3D_GGT_sketch_snap_hover"
    draw_cursor = draw_sketch_workspace_tool_cursor
    bl_keymap = (
        *COMMON_SHORTCUT_KEYMAP,
        ("sketch_mode.push_pull", {"type": 'LEFTMOUSE', "value": 'PRESS'}, None),
        ("sketch_mode.push_pull", {"type": 'LEFTMOUSE', "value": 'PRESS', "ctrl": True}, None),
    )

    def draw_settings(context, layout, tool):
        draw_shared_sketch_header(context, layout, show_push_pull_modes=True)


class SKETCH_TOOL_push_pull_normals(bpy.types.WorkSpaceTool):
    bl_space_type = 'VIEW_3D'
    bl_context_mode = 'OBJECT'
    bl_idname = "sketch_mode.push_pull_normals_tool"
    bl_label = "Push/Pull Normales"
    bl_description = (
        "Push/Pull por Normales / Curvas (inspirado en Extrude Along Normals): extruye varias caras o superficies curvas "
        "con Espesor Uniforme (Alt alterna Offset Even, Ctrl conserva base / crea espesor, Tab cambia modo)"
    )
    bl_icon = "ops.mesh.extrude_region_shrink_fatten"
    bl_cursor = 'CROSSHAIR'
    bl_widget = "VIEW3D_GGT_sketch_snap_hover"
    draw_cursor = draw_sketch_workspace_tool_cursor
    bl_keymap = (
        *COMMON_SHORTCUT_KEYMAP,
        ("sketch_mode.multi_push_pull", {"type": 'LEFTMOUSE', "value": 'PRESS'}, None),
        ("sketch_mode.multi_push_pull", {"type": 'LEFTMOUSE', "value": 'PRESS', "ctrl": True}, None),
    )

    def draw_settings(context, layout, tool):
        draw_shared_sketch_header(context, layout, show_push_pull_modes=True)


class SKETCH_TOOL_push_pull_individual(bpy.types.WorkSpaceTool):
    bl_space_type = 'VIEW_3D'
    bl_context_mode = 'OBJECT'
    bl_idname = "sketch_mode.push_pull_individual_tool"
    bl_label = "Push/Pull Individual"
    bl_description = (
        "Push/Pull Individual (inspirado en Extrude Individual Faces): extruye cada cara seleccionada "
        "de forma independiente según su propia normal creando pilares o paneles separados (Ctrl conserva base)"
    )
    bl_icon = "ops.mesh.extrude_faces_move"
    bl_cursor = 'CROSSHAIR'
    bl_widget = "VIEW3D_GGT_sketch_snap_hover"
    draw_cursor = draw_sketch_workspace_tool_cursor
    bl_keymap = (
        *COMMON_SHORTCUT_KEYMAP,
        ("sketch_mode.multi_push_pull", {"type": 'LEFTMOUSE', "value": 'PRESS'}, None),
        ("sketch_mode.multi_push_pull", {"type": 'LEFTMOUSE', "value": 'PRESS', "ctrl": True}, None),
    )

    def draw_settings(context, layout, tool):
        draw_shared_sketch_header(context, layout, show_push_pull_modes=True)


class SKETCH_TOOL_push_pull_vector(bpy.types.WorkSpaceTool):
    bl_space_type = 'VIEW_3D'
    bl_context_mode = 'OBJECT'
    bl_idname = "sketch_mode.push_pull_vector_tool"
    bl_label = "Push/Pull Vectorial"
    bl_description = (
        "Push/Pull Vectorial / Eje Libre: extruye una o varias caras (planas o curvas) en una dirección libre "
        "con bloqueo X/Y/Z, dirección de arista (↓) o imán hacia un vértice 3D (Ctrl conserva base)"
    )
    bl_icon = "ops.mesh.extrude_region_move"
    bl_cursor = 'CROSSHAIR'
    bl_widget = "VIEW3D_GGT_sketch_snap_hover"
    draw_cursor = draw_sketch_workspace_tool_cursor
    bl_keymap = (
        *COMMON_SHORTCUT_KEYMAP,
        ("sketch_mode.multi_push_pull", {"type": 'LEFTMOUSE', "value": 'PRESS'}, None),
        ("sketch_mode.multi_push_pull", {"type": 'LEFTMOUSE', "value": 'PRESS', "ctrl": True}, None),
    )

    def draw_settings(context, layout, tool):
        draw_shared_sketch_header(context, layout, show_push_pull_modes=True)


class SKETCH_TOOL_follow_me(bpy.types.WorkSpaceTool):
    bl_space_type = 'VIEW_3D'
    bl_context_mode = 'OBJECT'
    bl_idname = "sketch_mode.follow_me_tool"
    bl_label = "Follow Me (Sígueme)"
    bl_description = (
        "Barre un perfil 2D a lo largo de aristas o caras (selecciona antes el recorrido + Clic en el perfil, "
        "o arrastra en vivo por las aristas; Alt recorre todo el borde de una cara, atajo Alt+S)"
    )
    bl_icon = "ops.mesh.dupli_extrude_cursor"
    bl_cursor = 'CROSSHAIR'
    bl_widget = "VIEW3D_GGT_sketch_snap_hover"
    draw_cursor = draw_sketch_workspace_tool_cursor
    bl_keymap = (
        *COMMON_SHORTCUT_KEYMAP,
        ("sketch_mode.follow_me", {"type": 'LEFTMOUSE', "value": 'PRESS'}, None),
        ("sketch_mode.follow_me", {"type": 'LEFTMOUSE', "value": 'PRESS', "alt": True}, None),
    )

    def draw_settings(context, layout, tool):
        draw_shared_sketch_header(context, layout)



class SKETCH_TOOL_offset(bpy.types.WorkSpaceTool):
    bl_space_type = 'VIEW_3D'
    bl_context_mode = 'OBJECT'
    bl_idname = "sketch_mode.offset_tool"
    bl_label = "Offset"
    bl_description = "Offset (F) · Desfasa contornos de caras para crear espesores de muros y marcos"
    bl_icon = "ops.mesh.inset"
    bl_cursor = 'CROSSHAIR'
    bl_widget = "VIEW3D_GGT_sketch_snap_hover"
    draw_cursor = draw_sketch_workspace_tool_cursor
    bl_keymap = (
        *COMMON_SHORTCUT_KEYMAP,
        ("sketch_mode.offset_face", {"type": 'LEFTMOUSE', "value": 'PRESS'}, None),
    )

    def draw_settings(context, layout, tool):
        draw_shared_sketch_header(context, layout)



class SKETCH_TOOL_bevel(bpy.types.WorkSpaceTool):
    bl_space_type = 'VIEW_3D'
    bl_context_mode = 'OBJECT'
    bl_idname = "sketch_mode.bevel_tool"
    bl_label = "Bevel"
    bl_description = "Clic en una arista · Mueve horizontalmente para ajustar el ancho · Tab o rueda para segmentos · Shift+Tab para ancho · Clic o Enter para aplicar"
    bl_icon = "ops.mesh.bevel"
    bl_cursor = 'CROSSHAIR'
    bl_widget = "VIEW3D_GGT_sketch_snap_hover"
    draw_cursor = draw_sketch_workspace_tool_cursor
    bl_keymap = (
        *COMMON_SHORTCUT_KEYMAP,
        ("sketch_mode.bevel_edges", {"type": 'LEFTMOUSE', "value": 'PRESS'}, None),
    )

    def draw_settings(context, layout, tool):
        draw_shared_sketch_header(context, layout)


class SKETCH_TOOL_move_array(bpy.types.WorkSpaceTool):
    bl_space_type = 'VIEW_3D'
    bl_context_mode = 'OBJECT'
    bl_idname = "sketch_mode.move_array_tool"
    bl_label = "Move / Array"
    bl_description = "Mueve o copia Aristas, Caras y Grupos (M / G rápido, bloqueo X/Y/Z, Ctrl para copiar, Alt para vincular grupos y *N o /N para series)"
    bl_icon = "ops.transform.translate"
    bl_cursor = 'SCROLL_XY'
    bl_widget = "VIEW3D_GGT_sketch_snap_hover"
    draw_cursor = draw_sketch_workspace_tool_cursor
    bl_keymap = (
        *COMMON_SHORTCUT_KEYMAP,
        ("sketch_mode.move_array", {"type": 'LEFTMOUSE', "value": 'PRESS'}, None),
        ("sketch_mode.move_array", {"type": 'LEFTMOUSE', "value": 'PRESS', "ctrl": True}, None),
    )

    def draw_settings(context, layout, tool):
        draw_shared_sketch_header(context, layout)



class SKETCH_TOOL_rotate(bpy.types.WorkSpaceTool):
    bl_space_type = 'VIEW_3D'
    bl_context_mode = 'OBJECT'
    bl_idname = "sketch_mode.rotate_tool"
    bl_label = "Rotate"
    bl_description = (
        "Transportador CAD 3D para rotar o crear Matrices Radiales (*N / /N) de Aristas, Caras y Grupos "
        "(Shift+R / R rápido, bloqueo X/Y/Z y Ctrl para copiar)"
    )
    bl_icon = "ops.transform.rotate"
    bl_cursor = 'CROSSHAIR'
    bl_widget = "VIEW3D_GGT_sketch_snap_hover"
    draw_cursor = draw_sketch_workspace_tool_cursor
    bl_keymap = (
        *COMMON_SHORTCUT_KEYMAP,
        *(("sketch_mode.rotate_array", {"type": key, "value": 'PRESS'},
           {"properties": [("from_protractor", True)]})
          for key in ('LEFTMOUSE', 'X', 'Y', 'Z', 'RIGHT_ARROW', 'LEFT_ARROW', 'UP_ARROW')),
        ("sketch_mode.rotate_array", {"type": 'LEFTMOUSE', "value": 'PRESS', "ctrl": True},
         {"properties": [("from_protractor", True)]}),
    )

    def draw_settings(context, layout, tool):
        draw_shared_sketch_header(context, layout)



class SKETCH_TOOL_scale(bpy.types.WorkSpaceTool):
    bl_space_type = 'VIEW_3D'
    bl_context_mode = 'OBJECT'
    bl_idname = "sketch_mode.scale_tool"
    bl_label = "Scale"
    bl_description = (
        "Jaula de Escala 3D con 27 Grips estilo SketchUp (Shift+S): esquinas uniformes, caras axiales, "
        "Ctrl desde centro, -1 espejo exacto y medidas con unidad (2.5m, 150cm, 800mm). Usa S para escala rápida Blender"
    )
    bl_icon = "ops.transform.resize.cage"
    bl_cursor = 'DEFAULT'
    bl_widget = "VIEW3D_GGT_sketch_snap_hover"
    draw_cursor = draw_sketch_workspace_tool_cursor
    bl_keymap = (
        *COMMON_SHORTCUT_KEYMAP,
        ("sketch_mode.scale_cage", {"type": 'LEFTMOUSE', "value": 'PRESS'}, None),
        ("sketch_mode.scale_cage", {"type": 'LEFTMOUSE', "value": 'PRESS', "ctrl": True}, None),
        ("sketch_mode.scale_cage", {"type": 'LEFTMOUSE', "value": 'PRESS', "shift": True}, None),
        ("sketch_mode.scale_cage", {"type": 'LEFTMOUSE', "value": 'PRESS', "ctrl": True, "shift": True}, None),
    )

    def draw_settings(context, layout, tool):
        draw_shared_sketch_header(context, layout)



class SKETCH_TOOL_flip(bpy.types.WorkSpaceTool):
    bl_space_type = 'VIEW_3D'
    bl_context_mode = 'OBJECT'
    bl_idname = "sketch_mode.flip_tool"
    bl_label = "Flip 3D"
    bl_description = (
        "Simetría / Mirror moderno estilo SketchUp (Shift+M): muestra los 3 Planos de color Rojo (X), Verde (Y) y Azul (Z); "
        "Clic voltea, Arrastrar y soltar refleja con imán CAD, Ctrl activa Copia Simétrica (+), Alt crea instancia vinculada de grupos y L alterna ejes locales/globales"
    )
    bl_icon = "ops.gpencil.edit_mirror"
    bl_cursor = 'DEFAULT'
    bl_widget = "VIEW3D_GGT_sketch_snap_hover"
    draw_cursor = draw_sketch_workspace_tool_cursor
    bl_keymap = (
        *COMMON_SHORTCUT_KEYMAP,
        ("sketch_mode.flip_modifier", {"type": 'L', "value": 'PRESS'}, None),
        ("sketch_mode.flip_modifier", {"type": 'LEFT_CTRL', "value": 'PRESS', "any": True}, None),
        ("sketch_mode.flip_modifier", {"type": 'RIGHT_CTRL', "value": 'PRESS', "any": True}, None),
        ("sketch_mode.flip_modifier", {"type": 'LEFT_ALT', "value": 'PRESS', "any": True}, None),
        ("sketch_mode.flip_modifier", {"type": 'RIGHT_ALT', "value": 'PRESS', "any": True}, None),
        ("sketch_mode.flip_planes", {"type": 'LEFTMOUSE', "value": 'PRESS'}, None),
        ("sketch_mode.flip_planes", {"type": 'LEFTMOUSE', "value": 'PRESS', "ctrl": True}, None),
        ("sketch_mode.flip_planes", {"type": 'LEFTMOUSE', "value": 'PRESS', "alt": True}, None),
        ("sketch_mode.flip_planes", {"type": 'LEFTMOUSE', "value": 'PRESS', "ctrl": True, "alt": True}, None),
    )

    def draw_settings(context, layout, tool):
        draw_shared_sketch_header(context, layout)



class SKETCH_TOOL_tape(bpy.types.WorkSpaceTool):
    bl_space_type = 'VIEW_3D'
    bl_context_mode = 'OBJECT'
    bl_idname = "sketch_mode.tape_tool"
    bl_label = "Tape / Guías"
    bl_description = (
        "Cinta Métrica y Guías constructivas: arrastra desde una arista para Línea Guía paralela, "
        "o mide entre 2 puntos y escribe la medida real + Enter para Redimensionar el Grupo (Shift+T)"
    )
    bl_icon = "ops.view3d.ruler"
    bl_cursor = 'CROSSHAIR'
    bl_widget = "VIEW3D_GGT_sketch_snap_hover"
    draw_cursor = draw_sketch_workspace_tool_cursor
    bl_keymap = (
        *COMMON_SHORTCUT_KEYMAP,
        ("sketch_mode.tape_measure", {"type": 'LEFTMOUSE', "value": 'PRESS'}, None),
    )

    def draw_settings(context, layout, tool):
        draw_shared_sketch_header(context, layout)



class SKETCH_TOOL_protractor(bpy.types.WorkSpaceTool):
    bl_space_type = 'VIEW_3D'
    bl_context_mode = 'OBJECT'
    bl_idname = "sketch_mode.protractor_tool"
    bl_label = "Protractor / Ángulos"
    bl_description = (
        "Transportador constructivo estilo SketchUp (Alt+Q): 3 clics (Centro -> Brazo 0° -> Ángulo o Pendiente 30, 1:12, 25%) "
        "para crear Líneas Guía infinitas"
    )
    bl_icon = "ops.transform.rotate"
    bl_cursor = 'CROSSHAIR'
    bl_widget = "VIEW3D_GGT_sketch_snap_hover"
    draw_cursor = draw_sketch_workspace_tool_cursor
    bl_keymap = (
        *COMMON_SHORTCUT_KEYMAP,
        ("sketch_mode.protractor_guide", {"type": 'LEFTMOUSE', "value": 'PRESS'}, None),
    )

    def draw_settings(context, layout, tool):
        draw_shared_sketch_header(context, layout)



class SKETCH_TOOL_axes(bpy.types.WorkSpaceTool):
    bl_space_type = 'VIEW_3D'
    bl_context_mode = 'OBJECT'
    bl_idname = "sketch_mode.axes_tool"
    bl_label = "Axes (Ejes 3 Clics)"
    bl_description = (
        "Orienta los Ejes Locales Rojo/Verde/Azul del Grupo con 3 clics (Origen -> Dirección Roja +X -> Dirección Verde +Y) "
        "para modelar alas rotadas con bloqueo X/Y/Z (atajo Shift+Alt+X)"
    )
    bl_icon = "ops.transform.translate"
    bl_cursor = 'CROSSHAIR'
    bl_widget = "VIEW3D_GGT_sketch_snap_hover"
    draw_cursor = draw_sketch_workspace_tool_cursor
    bl_keymap = (
        *COMMON_SHORTCUT_KEYMAP,
        ("sketch_mode.set_axes", {"type": 'LEFTMOUSE', "value": 'PRESS'}, None),
    )

    def draw_settings(context, layout, tool):
        draw_shared_sketch_header(context, layout)


class SKETCH_TOOL_paint(bpy.types.WorkSpaceTool):
    bl_space_type = 'VIEW_3D'
    bl_context_mode = 'OBJECT'
    bl_idname = "sketch_mode.paint_tool"
    bl_label = "Paint Bucket"
    bl_description = (
        "Bote de Pintura estilo SketchUp (atajo K): Clic pinta cara o superficie curva (y UVs 1m x 1m), "
        "Alt muestrea material (Cuentagotas), Ctrl pinta caras conectadas y Shift reemplaza material similar"
    )
    bl_icon = "ops.paint.vertex_color_fill"
    bl_cursor = 'PAINT_CROSS'
    bl_widget = "VIEW3D_GGT_sketch_snap_hover"
    draw_cursor = draw_sketch_workspace_tool_cursor
    bl_keymap = (
        *COMMON_SHORTCUT_KEYMAP,
        ("sketch_mode.paint_bucket", {"type": 'LEFTMOUSE', "value": 'PRESS'}, None),
        ("sketch_mode.paint_bucket", {"type": 'LEFTMOUSE', "value": 'PRESS', "alt": True}, None),
        ("sketch_mode.paint_bucket", {"type": 'LEFTMOUSE', "value": 'PRESS', "ctrl": True}, None),
        ("sketch_mode.paint_bucket", {"type": 'LEFTMOUSE', "value": 'PRESS', "shift": True}, None),
    )

    def draw_settings(context, layout, tool):
        draw_shared_sketch_header(context, layout, show_paint_controls=True)


class SKETCH_TOOL_dimension(bpy.types.WorkSpaceTool):
    bl_space_type = 'VIEW_3D'
    bl_context_mode = 'OBJECT'
    bl_idname = "sketch_mode.dimension_tool"
    bl_label = "Dimensions (Cotas 3D)"
    bl_description = (
        "Cotas Arquitectónicas 3D (Alt+Shift+D): 3 clics (Punto 1 -> Punto 2 -> Separación perpendicular o medida VCB + Enter)"
    )
    bl_icon = "ops.view3d.ruler"
    bl_cursor = 'CROSSHAIR'
    bl_widget = "VIEW3D_GGT_sketch_snap_hover"
    draw_cursor = draw_sketch_workspace_tool_cursor
    bl_keymap = (
        *COMMON_SHORTCUT_KEYMAP,
        ("sketch_mode.add_dimension", {"type": 'LEFTMOUSE', "value": 'PRESS'}, None),
    )

    def draw_settings(context, layout, tool):
        draw_shared_sketch_header(context, layout)


class SKETCH_TOOL_section(bpy.types.WorkSpaceTool):
    bl_space_type = 'VIEW_3D'
    bl_context_mode = 'OBJECT'
    bl_idname = "sketch_mode.section_tool"
    bl_label = "Section Plane"
    bl_description = (
        "Planos de Corte Arquitectónicos en vivo (Shift+Alt+S): apunta a cualquier fachada/piso o usa X/Y/Z para cortar "
        "de forma no destructiva y extraer plantas 2D con 'Crear Grupo desde Corte'"
    )
    bl_icon = "ops.mesh.bisect"
    bl_cursor = 'CROSSHAIR'
    bl_widget = "VIEW3D_GGT_sketch_snap_hover"
    draw_cursor = draw_sketch_workspace_tool_cursor
    bl_keymap = (
        *COMMON_SHORTCUT_KEYMAP,
        ("sketch_mode.place_section_plane", {"type": 'LEFTMOUSE', "value": 'PRESS'}, None),
        *(( "sketch_mode.place_section_plane", {"type": key, "value": 'PRESS'}, None)
          for key in ('X', 'Y', 'Z', 'RIGHT_ARROW', 'LEFT_ARROW', 'UP_ARROW')),
    )

    def draw_settings(context, layout, tool):
        draw_shared_sketch_header(context, layout)
