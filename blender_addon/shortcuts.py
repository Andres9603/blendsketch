import bpy

from .hierarchy import (
    KERNEL, ensure_sketch_context, save_edit_history, is_sketch_group_locked,
    can_explode_sketch_group,
    get_context_breadcrumb, get_current_view3d_tool_id,
    get_editing_context_object,
    is_sketch_group,
    link_group_data,
    section_conflict_source,
    is_sketch_section_plane,
    list_scene_component_definitions,
    set_view3d_tool_safe,
)

# Etiquetas exactas (`bl_label`) de nuestras herramientas `WorkSpaceTool` visibles en la barra de herramientas
SKETCH_WORKSPACE_TOOL_LABELS = (
    "Select",
    "Eraser",
    "Paint Bucket",
    "Freehand",
    "Rotated Rectangle",
    "2-Point Circle",
    "Arc Center",
    "Arc 3 Points",
    "Line",
    "Rectangle",
    "Circle",
    "Arc",
    "Push/Pull",
    "Push/Pull Normales",
    "Push/Pull Individual",
    "Push/Pull Vectorial",
    "Follow Me (Sígueme)",
    "Offset",
    "Bevel",
    "Move / Array",
    "Rotate",
    "Scale",
    "Flip 3D",
    "Tape / Guías",
    "Protractor / Ángulos",
    "Axes (Ejes 3 Clics)",
    "Dimensions (Cotas 3D)",
    "Section Plane",
)

def tool_keymap_name(label):
    # Keep the pre-L1 keymap names. Blender also has Select, Rotate and Scale.
    return f"3D View Tool: Object, Sketch {label}"


# Especificación ordenada de todos los atajos configurables (Solo activos dentro de un SketchGroup):
# `(slot_id, label_es, section, kind ("TOOL"|"OP"), target_id, default_key, default_ctrl, default_shift, default_alt, icon)`
SHORTCUT_SPECS = (
    # 1. Transformaciones inmediatas estilo Blender (mueven/rotan/escalan al instante siguiendo el mouse)
    ("grab_blender", "Mover Rápido (estilo Blender)", "BLENDER", "OP", "sketch_mode.move_array", "G", False, False, False, "CON_TRANSLIKE"),
    ("rotate_blender", "Rotar Rápido (estilo Blender)", "BLENDER", "OP", "sketch_mode.rotate_array", "R", False, False, False, "CON_ROTLIKE"),
    ("scale_blender", "Escalar Rápido (estilo Blender)", "BLENDER", "OP", "sketch_mode.scale_selection", "S", False, False, False, "CON_SIZELIKE"),
    # 2. Herramientas CAD estilo SketchUp (activan la herramienta en la barra T)
    ("select", "Seleccionar (Herramienta)", "SKETCHUP", "TOOL", "sketch_mode.select_tool", "SPACE", False, False, False, "RESTRICT_SELECT_OFF"),
    ("eraser", "Borrador (Eraser)", "SKETCHUP", "TOOL", "sketch_mode.eraser_tool", "X", False, False, True, "BRUSH_DATA"),
    ("paint_tool", "Bote de Pintura (Paint Bucket)", "SKETCHUP", "TOOL", "sketch_mode.paint_tool", "K", False, False, False, "MATERIAL"),
    ("move", "Mover 2 Puntos (SketchUp)", "SKETCHUP", "TOOL", "sketch_mode.move_array_tool", "M", False, False, False, "OBJECT_ORIGIN"),
    ("rotate", "Transportador Rotar (SketchUp)", "SKETCHUP", "TOOL", "sketch_mode.rotate_tool", "R", False, True, False, "DRIVER_ROTATIONAL_DIFFERENCE"),
    ("scale_tool", "Herramienta Escalar", "SKETCHUP", "TOOL", "sketch_mode.scale_tool", "S", False, True, False, "FULLSCREEN_ENTER"),
    ("line", "Línea (Lápiz)", "SKETCHUP", "TOOL", "sketch_mode.line_tool", "L", False, False, False, "GREASEPENCIL"),
    ("rectangle", "Rectángulo / Caja", "SKETCHUP", "TOOL", "sketch_mode.rectangle_tool", "B", False, False, False, "MESH_PLANE"),
    ("circle", "Círculo / Polígono", "SKETCHUP", "TOOL", "sketch_mode.circle_tool", "C", False, False, False, "MESH_CIRCLE"),
    ("arc", "Arco 2 Puntos", "SKETCHUP", "TOOL", "sketch_mode.arc_tool", "A", False, False, False, "SPHERECURVE"),
    ("push_pull", "Empujar / Tirar (Push/Pull Clásico)", "SKETCHUP", "TOOL", "sketch_mode.push_pull_tool", "E", False, False, False, "MOD_SOLIDIFY"),
    ("push_pull_normals", "Menú Push/Pull (4 modos)", "SKETCHUP", "MENU", "VIEW3D_MT_sketch_push_pull_pie", "E", False, False, True, "ORIENTATION_NORMAL"),
    ("follow_me", "Sígueme (Follow Me)", "SKETCHUP", "TOOL", "sketch_mode.follow_me_tool", "S", False, False, True, "MOD_ARRAY"),
    ("flip_planes", "Simetría / Mirror Flip 3D (Planos R/G/B)", "SKETCHUP", "TOOL", "sketch_mode.flip_tool", "M", False, True, False, "MOD_MIRROR"),
    ("offset", "Equidistancia (Offset)", "SKETCHUP", "TOOL", "sketch_mode.offset_tool", "F", False, False, False, "MOD_SKIN"),
    ("tape", "Cinta Métrica / Guías", "SKETCHUP", "TOOL", "sketch_mode.tape_tool", "T", False, True, False, "DRIVER_DISTANCE"),
    ("protractor_tool", "Transportador de Guías (Protractor)", "SKETCHUP", "TOOL", "sketch_mode.protractor_tool", "Q", False, False, True, "DRIVER_ROTATIONAL_DIFFERENCE"),
    ("axes_tool", "Ejes Locales 3 Clics (Axes)", "SKETCHUP", "TOOL", "sketch_mode.axes_tool", "X", False, True, True, "EMPTY_AXIS"),
    ("dimension_tool", "Cotas Arquitectónicas 3D (Dimensions)", "SKETCHUP", "TOOL", "sketch_mode.dimension_tool", "D", False, True, True, "DRIVER_DISTANCE"),
    ("section_tool", "Plano de Corte (Section Plane)", "SKETCHUP", "TOOL", "sketch_mode.section_tool", "S", False, True, True, "MOD_BOOLEAN"),
    # 3. Edición, Selección Avanzada y Jerarquía de Grupos
    ("add_menu", "Añadir geometría", "GROUP", "ADD_MENU", "VIEW3D_MT_sketch_add", "A", False, True, False, "ADD"),
    ("edit_menu", "Edición rápida", "GROUP", "MENU", "VIEW3D_MT_sketch_edit_pie", "TAB", False, False, False, "MENU_PANEL"),
    ("work_plane", "Plano de trabajo", "GROUP", "OP", "sketch_mode.work_plane", "W", False, True, False, "ORIENTATION_LOCAL"),
    ("clean_up", "Limpiar geometría · Clean Up", "GROUP", "OP", "sketch_mode.clean_up", "C", False, False, True, "BRUSH_DATA"),
    ("make_faces", "Crear caras · Make Face", "GROUP", "OP", "sketch_mode.make_faces", "F", False, False, True, "FACESEL"),
    ("recalculate_normals", "Recalcular normales", "GROUP", "OP", "sketch_mode.recalculate_normals", "N", False, True, False, "NORMALS_FACE"),
    ("linked_move", "Duplicar con vínculo (Move)", "GROUP", "OP", "sketch_mode.move_array", "D", False, False, True, "LINKED"),
    ("link_data", "Vincular datos del objeto", "GROUP", "OP", "sketch_mode.link_data", "L", True, False, False, "LINKED"),
    ("delete", "Eliminar Selección", "GROUP", "OP", "sketch_mode.delete_selected", "X", False, False, False, "TRASH"),
    ("vertex_menu", "Selección de vértices", "GROUP", "OP", "sketch_mode.vertex_selection:MENU", "V", False, False, False, "VERTEXSEL"),
    ("vertex_grow", "Ampliar vértices", "GROUP", "OP", "sketch_mode.vertex_selection:GROW", "NUMPAD_PLUS", True, False, False, "ADD"),
    ("vertex_shrink", "Reducir vértices", "GROUP", "OP", "sketch_mode.vertex_selection:SHRINK", "NUMPAD_MINUS", True, False, False, "REMOVE"),
    ("select_all", "Seleccionar Todo (Grupo)", "GROUP", "OP", "sketch_mode.select_action:ALL", "A", True, False, False, "SELECT_EXTEND"),
    ("deselect_all", "Deseleccionar Todo", "GROUP", "OP", "sketch_mode.select_action:NONE", "T", True, False, False, "SELECT_SUBTRACT"),
    ("invert_sel", "Invertir Selección", "GROUP", "OP", "sketch_mode.select_action:INVERT", "I", True, True, False, "ARROW_LEFTRIGHT"),
    ("copy_clip", "Copiar Selección", "GROUP", "OP", "sketch_mode.clipboard_action:COPY", "C", True, False, False, "COPYDOWN"),
    ("cut_clip", "Cortar Selección", "GROUP", "OP", "sketch_mode.clipboard_action:CUT", "X", True, False, False, "PASTEDOWN"),
    ("paste_in_place", "Pegar en su Sitio (Paste in Place)", "GROUP", "OP", "sketch_mode.clipboard_action:PASTE_IN_PLACE", "V", True, True, False, "PASTEDOWN"),
    ("toggle_hide_rest", "Aislar Grupo (Hide Rest of Model)", "GROUP", "OP", "sketch_mode.visibility_action:TOGGLE_HIDE_REST", "H", False, False, True, "RESTRICT_VIEW_ON"),
    ("divide_edge", "Dividir Arista (Divide)", "GROUP", "OP", "sketch_mode.divide_edge", "D", False, True, False, "MOD_MULTIRES"),
    ("context_menu", "Menú Contextual Sketch", "GROUP", "OP", "sketch_mode.context_menu", "W", False, False, False, "MENU_PANEL"),
    ("make_group", "Crear Subgrupo", "GROUP", "OP", "sketch_mode.make_group", "G", True, False, False, "OUTLINER_OB_GROUP_INSTANCE"),
    ("make_component", "Crear Componente Sketch", "GROUP", "OP", "sketch_mode.make_component", "G", False, False, True, "LINKED"),
    ("exit_group", "Salir del Grupo", "GROUP", "OP", "sketch_mode.exit_context", "ESC", False, False, False, "LOOP_BACK"),
)

SHORTCUT_SPEC_MAP = {spec[0]: spec for spec in SHORTCUT_SPECS}

_FALLBACK_SHORTCUT_CONFIG: dict[str, dict] = {
    slot: {
        "key": def_key,
        "ctrl": def_ctrl,
        "shift": def_shift,
        "alt": def_alt,
        "enabled": True,
    }
    for (slot, _lbl, _sec, _kind, _target, def_key, def_ctrl, def_shift, def_alt, _ic) in SHORTCUT_SPECS
}

_DYNAMIC_SHORTCUT_KEYMAPS: list[tuple] = []
_CAPTURING_SLOT: str | None = None

_IGNORED_MODIFIER_KEYS = {
    "LEFT_SHIFT",
    "RIGHT_SHIFT",
    "LEFT_CTRL",
    "RIGHT_CTRL",
    "LEFT_ALT",
    "RIGHT_ALT",
    "OSKEY",
    "MOUSEMOVE",
    "INBETWEEN_MOUSEMOVE",
    "TIMER",
    "NONE",
}

_FRIENDLY_KEY_NAMES = {
    "SPACE": "Espacio",
    "ESC": "Esc",
    "DEL": "Supr",
    "BACK_SPACE": "Backspace",
    "RET": "Enter",
    "TAB": "Tab",
    "LEFT_ARROW": "Flecha Izq",
    "RIGHT_ARROW": "Flecha Der",
    "UP_ARROW": "Flecha Arriba",
    "DOWN_ARROW": "Flecha Abajo",
}


def get_addon_preferences(context=None):
    ctx = context if context is not None else bpy.context
    prefs = getattr(ctx, "preferences", None)
    if prefs is None:
        return None
    addon_entry = prefs.addons.get(__package__)
    return addon_entry.preferences if addon_entry is not None else None


def get_shortcut_binding(slot_id, context=None):
    binding = _raw_binding(slot_id, context)
    if slot_id in {"eraser", "push_pull", "push_pull_normals", "offset", "flip_planes", "rotate",
                   "follow_me", "section_tool", "axes_tool", "linked_move", "link_data", "dimension_tool", "recalculate_normals", "edit_menu", "add_menu", "make_faces", "clean_up", "work_plane", "vertex_menu", "vertex_grow", "vertex_shrink"} and binding[4]:
        prefs = get_addon_preferences(context)

        def custom(slot):
            if prefs is None:
                return _raw_binding(slot, context)[:4] != SHORTCUT_SPEC_MAP[slot][5:9]
            return any(prefs.is_property_set(f"{key}_{slot}") for key in ("key", "ctrl", "shift", "alt"))

        # A saved binding from the previous release wins over a new default.
        if not custom(slot_id):
            for other in SHORTCUT_SPEC_MAP:
                if other != slot_id and custom(other) and _raw_binding(other, context) == binding:
                    return (*binding[:4], False)
    return binding


def _raw_binding(slot_id: str, context=None) -> tuple[str, bool, bool, bool, bool]:
    addon_prefs = get_addon_preferences(context)
    if addon_prefs is not None:
        key = str(getattr(addon_prefs, f"key_{slot_id}", "")).strip().upper()
        ctrl = bool(getattr(addon_prefs, f"ctrl_{slot_id}", False))
        shift = bool(getattr(addon_prefs, f"shift_{slot_id}", False))
        alt = bool(getattr(addon_prefs, f"alt_{slot_id}", False))
        enabled = bool(getattr(addon_prefs, f"enabled_{slot_id}", True))
        return key, ctrl, shift, alt, enabled

    fb = _FALLBACK_SHORTCUT_CONFIG.get(slot_id)
    if fb is None:
        spec = SHORTCUT_SPEC_MAP[slot_id]
        return spec[5], spec[6], spec[7], spec[8], True
    return fb["key"], fb["ctrl"], fb["shift"], fb["alt"], fb["enabled"]


def set_shortcut_binding(
    slot_id: str,
    key: str,
    ctrl: bool = False,
    shift: bool = False,
    alt: bool = False,
    enabled: bool = True,
    context=None,
):
    key_up = key.strip().upper()
    _FALLBACK_SHORTCUT_CONFIG[slot_id] = {
        "key": key_up,
        "ctrl": bool(ctrl),
        "shift": bool(shift),
        "alt": bool(alt),
        "enabled": bool(enabled),
    }
    addon_prefs = get_addon_preferences(context)
    if addon_prefs is not None:
        setattr(addon_prefs, f"key_{slot_id}", key_up)
        setattr(addon_prefs, f"ctrl_{slot_id}", bool(ctrl))
        setattr(addon_prefs, f"shift_{slot_id}", bool(shift))
        setattr(addon_prefs, f"alt_{slot_id}", bool(alt))
        setattr(addon_prefs, f"enabled_{slot_id}", bool(enabled))
    rebuild_sketch_shortcut_keymaps()


def format_shortcut_badge(slot_id: str, context=None) -> str:
    if _CAPTURING_SLOT == slot_id:
        return "Presiona tecla..."
    key, ctrl, shift, alt, enabled = get_shortcut_binding(slot_id, context)
    if not enabled or not key or key == "NONE":
        return "Sin asignar"
    parts = []
    if ctrl:
        parts.append("Ctrl")
    if shift:
        parts.append("Shift")
    if alt:
        parts.append("Alt")
    parts.append(_FRIENDLY_KEY_NAMES.get(key, key))
    return " + ".join(parts)


def match_modal_tool_shortcut(context, event, only_select: bool = False) -> str | None:
    """Permite cambiar de herramienta con `Espacio` (o con otros atajos de herramienta al encadenar líneas)
    sin interferir nunca con `X`, `Y`, `Z` de bloqueo de ejes.
    """
    if get_editing_context_object(context) is None:
        return None
    if event.value != 'PRESS' or (event.type in {'X', 'Y', 'Z'} and not event.alt):
        return None

    ev_ctrl = bool(event.ctrl)
    ev_shift = bool(event.shift)
    ev_alt = bool(event.alt)

    for slot_id, _lbl, _sec, kind, target_tool, *_rest in SHORTCUT_SPECS:
        if kind != "TOOL":
            continue
        if only_select and slot_id != "select":
            continue
        key, ctrl, shift, alt, enabled = get_shortcut_binding(slot_id, context)
        if not enabled or not key:
            continue
        if event.type == key and ev_ctrl == ctrl and ev_shift == shift and ev_alt == alt:
            return target_tool
    return None


def _on_shortcut_pref_updated(_self, _context):
    rebuild_sketch_shortcut_keymaps()


def _build_pref_annotations() -> dict:
    ann = {}
    for slot_id, label_es, _sec, _kind, _target, def_key, def_ctrl, def_shift, def_alt, _icon in SHORTCUT_SPECS:
        ann[f"enabled_{slot_id}"] = bpy.props.BoolProperty(
            name=label_es,
            description=f"Activar atajo de teclado para '{label_es}' dentro de Grupos Sketch",
            default=True,
            update=_on_shortcut_pref_updated,
        )
        ann[f"key_{slot_id}"] = bpy.props.StringProperty(
            name=f"Tecla ({label_es})",
            default=def_key,
            update=_on_shortcut_pref_updated,
        )
        ann[f"ctrl_{slot_id}"] = bpy.props.BoolProperty(
            name="Ctrl",
            default=def_ctrl,
            update=_on_shortcut_pref_updated,
        )
        ann[f"shift_{slot_id}"] = bpy.props.BoolProperty(
            name="Shift",
            default=def_shift,
            update=_on_shortcut_pref_updated,
        )
        ann[f"alt_{slot_id}"] = bpy.props.BoolProperty(
            name="Alt",
            default=def_alt,
            update=_on_shortcut_pref_updated,
        )
    return ann


def draw_shortcuts_customization_ui(layout, context):
    addon_prefs = get_addon_preferences(context)

    top_row = layout.row(align=True)
    top_row.label(text="Activos solo dentro de un Grupo (Enter o doble clic)", icon='KEYINGSET')
    top_row.operator("sketch_mode.reset_shortcuts", text="Restablecer", icon='LOOP_BACK')

    sections = (
        ("BLENDER", "Transformación Rápida (estilo Blender)", 'ORIENTATION_GLOBAL'),
        ("SKETCHUP", "Herramientas CAD (estilo SketchUp)", 'TOOL_SETTINGS'),
        ("GROUP", "Edición y Grupos", 'OUTLINER_OB_GROUP_INSTANCE'),
    )

    for sec_code, sec_title, sec_icon in sections:
        box = layout.box()
        box.label(text=sec_title, icon=sec_icon)
        col = box.column(align=True)
        for slot_id, label_es, sec, _kind, _target, _dk, _dc, _ds, _da, icon_name in SHORTCUT_SPECS:
            if sec != sec_code:
                continue
            row = col.row(align=True)
            if addon_prefs is not None:
                row.prop(addon_prefs, f"enabled_{slot_id}", text="")
            row.label(text=label_es, icon=icon_name)
            cap_op = row.operator(
                "sketch_mode.capture_shortcut",
                text=format_shortcut_badge(slot_id, context),
                depress=(_CAPTURING_SLOT == slot_id),
            )
            cap_op.slot_id = slot_id


class SketchAddonPreferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    __annotations__ = _build_pref_annotations()

    def draw(self, context):
        layout = self.layout
        info = layout.box()
        info.label(
            text="Estos atajos solo funcionan al entrar con Enter o doble clic a un SketchGroup.",
            icon='INFO',
        )
        info.label(text="También puedes abrir esta ventana desde el botón 'Atajos' arriba en el Viewport 3D o con la tecla N -> BlendSketch.")
        draw_shortcuts_customization_ui(layout, context)


class SKETCH_OT_open_shortcuts_popup(bpy.types.Operator):
    """Abre una ventana emergente directa para ver y personalizar todos los atajos de teclado de BlendSketch"""

    bl_idname = "sketch_mode.open_shortcuts_popup"
    bl_label = "Atajos de Teclado BlendSketch"

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=440)

    def draw(self, context):
        draw_shortcuts_customization_ui(self.layout, context)

    def execute(self, context):
        rebuild_sketch_shortcut_keymaps()
        return {'FINISHED'}


# Only switch tools here. The next viewport click supplies the first point.
_DRAW_SECTIONS = (
    ("Dibujo", (
        ("line", "Línea · Line", "IPO_LINEAR"),
        ("rectangle", "Plano / Rectángulo · Plane / Rectangle", "MESH_PLANE"),
        ("rotated_rectangle", "Rectángulo rotado · Rotated Rectangle", "MESH_GRID"),
        ("freehand", "Mano alzada · Freehand", "GREASEPENCIL"),
    )),
    ("Curvas", (
        ("circle", "Círculo · Circle", "MESH_CIRCLE"),
        ("circle_2pt", "Círculo de 2 puntos · 2 Point Circle", "MESH_CIRCLE"),
        ("arc", "Arco · Arc (2 puntos)", "SPHERECURVE"),
        ("arc_3pt", "Arco de 3 puntos · 3 Point Arc", "CURVE_PATH"),
        ("arc_center", "Arco por centro · Center Arc", "SURFACE_NCURVE"),
    )),
    ("Construcción", (
        ("tape", "Guía / Cinta métrica · Tape", "DRIVER_DISTANCE"),
        ("protractor", "Transportador · Protractor", "DRIVER_ROTATIONAL_DIFFERENCE"),
        ("dimension", "Cota · Dimension", "DRIVER_DISTANCE"),
        ("section", "Corte de sección · Section", "MOD_BOOLEAN"),
    )),
)
_DRAW_ENTRIES = {item[0]: item for _, entries in _DRAW_SECTIONS for item in entries}
_RECENT_DRAWINGS = []


def can_draw_in_group(context):
    from .viewport_overlay import OVERLAY_STATE
    if (not context.area or context.area.type != 'VIEW_3D' or context.mode != 'OBJECT'
            or OVERLAY_STATE.modal_active):
        return False
    group = get_editing_context_object(context)
    return group is not None and not is_sketch_group_locked(group)


class SKETCH_OT_choose_drawing(bpy.types.Operator):
    """Activa la herramienta y espera el primer punto en la vista 3D"""
    bl_idname = "sketch_mode.choose_drawing"
    bl_label = "Elegir herramienta de dibujo"
    bl_options = {'INTERNAL'}

    shape: bpy.props.EnumProperty(items=[(key, label, "") for key, label, _ in _DRAW_ENTRIES.values()],
                                  options={'SKIP_SAVE'})
    interactive: bpy.props.BoolProperty(default=False, options={'SKIP_SAVE', 'HIDDEN'})

    @classmethod
    def poll(cls, context):
        return can_draw_in_group(context)

    def _activate_shape(self, context, shape_key: str):
        if not set_view3d_tool_safe(context, "sketch_mode." + shape_key + "_tool"):
            self.report({'WARNING'}, "No se pudo activar la herramienta de dibujo")
            return {'CANCELLED'}
        if shape_key in _RECENT_DRAWINGS:
            _RECENT_DRAWINGS.remove(shape_key)
        _RECENT_DRAWINGS.insert(0, shape_key)
        del _RECENT_DRAWINGS[3:]
        return {'FINISHED'}

    def invoke(self, context, event):
        if not self.interactive:
            return self.execute(context)
        from .add_menu import invoke_add_menu_modal
        return invoke_add_menu_modal(
            self,
            context,
            event,
            _DRAW_SECTIONS,
            _RECENT_DRAWINGS,
            get_current_view3d_tool_id,
        )

    def modal(self, context, event):
        from .add_menu import modal_add_menu
        return modal_add_menu(
            self,
            context,
            event,
            can_draw_in_group,
            self._activate_shape,
        )

    def cancel(self, context):
        from .add_menu import cancel_add_menu
        cancel_add_menu(self)

    def execute(self, context):
        return self._activate_shape(context, self.shape)


class VIEW3D_MT_sketch_add(bpy.types.Menu):
    bl_idname = "VIEW3D_MT_sketch_add"
    bl_label = "Añadir geometría · BlendSketch"
    bl_options = {'SEARCH_ON_KEY_PRESS'}

    @classmethod
    def poll(cls, context):
        return can_draw_in_group(context)

    def draw(self, context):
        layout = self.layout
        layout.operator_context = 'INVOKE_REGION_WIN'
        if hasattr(bpy.ops.wm, "search_single_menu"):
            layout.operator("wm.search_single_menu", text="Buscar geometría…", icon='VIEWZOOM').menu_idname = self.bl_idname

        active = get_current_view3d_tool_id(context)

        def item(target, key, label, icon):
            op = target.operator("sketch_mode.choose_drawing", text=label, icon=icon,
                                 depress=active == f"sketch_mode.{key}_tool")
            op.shape = key
            op.interactive = False

        # En UI real de Blender usar 2 columnas equilibradas para evitar desbordamiento
        # vertical en ventanas compactas (ej. 1160 × 610 a escala 1.5). En mocks ligeros
        # sin `.row()` conservar el recorrido lineal compatible con pruebas unitarias.
        if hasattr(layout, "row"):
            layout.separator()
            split_row = layout.row()
            left_col = split_row.column()
            right_col = split_row.column()
            sec_by_name = {heading: entries for heading, entries in _DRAW_SECTIONS}

            for i, heading in enumerate(("Dibujo", "Construcción")):
                if i > 0:
                    left_col.separator()
                left_col.label(text=heading)
                for entry in sec_by_name.get(heading, ()):
                    item(left_col, *entry)

            if _RECENT_DRAWINGS:
                right_col.label(text="Recientes", icon='TIME')
                for key in _RECENT_DRAWINGS:
                    _, label, icon = _DRAW_ENTRIES[key]
                    item(right_col, key, label.split(" · ")[0], icon)
                right_col.separator()
            right_col.label(text="Curvas")
            for entry in sec_by_name.get("Curvas", ()):
                item(right_col, *entry)
            return

        if _RECENT_DRAWINGS:
            layout.separator()
            layout.label(text="Recientes", icon='TIME')
            for key in _RECENT_DRAWINGS:
                _, label, icon = _DRAW_ENTRIES[key]
                item(layout, key, label.split(" · ")[0], icon)
        for heading, entries in _DRAW_SECTIONS:
            layout.separator()
            layout.label(text=heading)
            for entry in entries:
                item(layout, *entry)


def draw_sketch_add(menu, context):
    if can_draw_in_group(context):
        menu.layout.menu("VIEW3D_MT_sketch_add", icon='MESH_PLANE')
        menu.layout.separator()


class SKETCH_OT_edit_display(bpy.types.Operator):
    """Cambiar los elementos editables del grupo abierto"""
    bl_idname = "sketch_mode.edit_display"
    bl_label = "Edición de geometría"
    bl_options = {'UNDO'}

    mode: bpy.props.EnumProperty(items=[
        ('VERTICES', "Vértices", "Editar puntos de control"),
        ('HIDDEN', "Geometría oculta", "Editar aristas ocultas y suavizadas"),
        ('BEVEL', "Bisel", "Activar la herramienta de bisel"),
    ])

    @classmethod
    def poll(cls, context):
        obj = get_editing_context_object(context)
        return obj is not None and not is_sketch_group_locked(obj)

    def execute(self, context):
        obj = get_editing_context_object(context)
        cid = ensure_sketch_context(obj)
        settings = context.scene.sketch_snaps
        if self.mode == 'HIDDEN':
            settings.edit_hidden = not settings.edit_hidden
        if self.mode == 'VERTICES' and not settings.edit_vertices:
            settings.edit_vertices = True
            KERNEL.clear_selection(cid)
            for other in list(context.selected_objects):
                if other != obj:
                    other.select_set(False)
            obj.select_set(True)
            context.view_layer.objects.active = obj
        elif self.mode != 'HIDDEN' or settings.edit_hidden:
            # Al pedir aristas se vuelve a la selección normal. Los puntos
            # pueden activarse de nuevo con la geometría oculta visible.
            settings.edit_vertices = False
            faces, edges = KERNEL.get_selection_snapshot(cid)
            KERNEL.restore_selection_snapshot(cid, faces, edges, [])
        tool = "bevel_tool" if self.mode == 'BEVEL' else "select_tool"
        set_view3d_tool_safe(context, "sketch_mode." + tool)
        save_edit_history(context)
        if context.area is not None:
            context.area.tag_redraw()
        return {'FINISHED'}


def _edit_switches(layout, settings):
    for mode, active, label, icon in (
        ('VERTICES', settings.edit_vertices, "Vértices", 'VERTEXSEL'),
        ('HIDDEN', settings.edit_hidden, "Geometría oculta", 'HIDE_OFF'),
    ):
        text = ("Desactivar " if active else "Activar ") + label.lower()
        layout.operator("sketch_mode.edit_display", text=text, icon=icon, depress=active).mode = mode


class VIEW3D_MT_sketch_edit_pie(bpy.types.Menu):
    bl_idname = "VIEW3D_MT_sketch_edit_pie"
    bl_label = "Edición rápida"

    @classmethod
    def poll(cls, context):
        return get_editing_context_object(context) is not None

    def draw(self, context):
        pie = self.layout.menu_pie()
        pie.operator_context = 'INVOKE_REGION_WIN'
        _edit_switches(pie, context.scene.sketch_snaps)
        pie.operator("sketch_mode.recalculate_normals", text="Recalcular normales", icon='NORMALS_FACE')
        pie.operator("sketch_mode.edit_display", text="Bisel / Bevel", icon='MOD_BEVEL',
                     depress=get_current_view3d_tool_id(context) == "sketch_mode.bevel_tool").mode = 'BEVEL'
        pie.operator("sketch_mode.make_faces", icon='FACESEL')
        pie.operator("sketch_mode.clean_up", text="Clean Up", icon='BRUSH_DATA')
        pie.operator("sketch_mode.work_plane", icon='ORIENTATION_LOCAL')
        if context.scene.sketch_snaps.edit_vertices:
            pie.menu("VIEW3D_MT_sketch_vertices", text="Selección de vértices", icon='VERTEXSEL')


class VIEW3D_MT_sketch_push_pull_pie(bpy.types.Menu):
    bl_idname = "VIEW3D_MT_sketch_push_pull_pie"
    bl_label = "Push/Pull"

    @classmethod
    def poll(cls, context):
        return get_editing_context_object(context) is not None

    def draw(self, context):
        pie = self.layout.menu_pie()
        active = get_current_view3d_tool_id(context)
        for tool, label, icon in (
            ("push_pull_tool", "Clásico", 'MOD_SOLIDIFY'),
            ("push_pull_individual_tool", "Individual", 'FACESEL'),
            ("push_pull_vector_tool", "Vectorial", 'ORIENTATION_GLOBAL'),
            ("push_pull_normals_tool", "Por Normales", 'ORIENTATION_NORMAL'),
        ):
            op = pie.operator("wm.tool_set_by_id", text=label, icon=icon, depress=active == "sketch_mode." + tool)
            op.name = "sketch_mode." + tool


class SKETCH_OT_link_data(bpy.types.Operator):
    """Sustituye las mallas de destino por la del grupo activo y conserva los hijos"""
    bl_idname = "sketch_mode.link_data"
    bl_label = "Vincular datos del objeto"
    bl_options = {'UNDO'}

    @classmethod
    def poll(cls, context):
        return (context.mode == 'OBJECT' and (not context.area or context.area.type == 'VIEW_3D')
                and get_editing_context_object(context) is not None
                and any(is_sketch_group(obj) for obj in context.selected_objects))

    def invoke(self, context, event):
        def draw(menu, ctx):
            menu.layout.operator_context = 'EXEC_DEFAULT'
            menu.layout.operator("sketch_mode.link_data", text="Link Object Data · Vincular datos", icon='LINKED')
            menu.layout.label(text="Reemplaza las mallas con la del activo. Conserva los hijos.")
        context.window_manager.popup_menu(draw, title="Vincular", icon='LINKED')
        return {'FINISHED'}

    def execute(self, context):
        try:
            n = link_group_data(context)
        except (ValueError, RuntimeError, TypeError) as err:
            self.report({'WARNING'}, str(err))
            return {'CANCELLED'}
        if not n:
            self.report({'INFO'}, "Los grupos ya comparten malla")
            return {'CANCELLED'}
        self.report({'INFO'}, f"Grupos vinculados a {context.active_object.name}: {n}")
        return {'FINISHED'}


class SKETCH_OT_shortcut_action(bpy.types.Operator):
    """Ejecuta un atajo de teclado de BlendSketch únicamente cuando se está editando dentro de un SketchGroup"""

    bl_idname = "sketch_mode.shortcut_action"
    bl_label = "Acción de Atajo BlendSketch"

    slot_id: bpy.props.StringProperty(default="select")

    @classmethod
    def poll(cls, context):
        return (
            context is not None
            and getattr(context, "area", None) is not None
            and context.area.type == 'VIEW_3D'
            and context.mode == 'OBJECT'
            and get_editing_context_object(context) is not None
        )

    def _dispatch_op(self, target_id: str, use_invoke: bool):
        if ":" in target_id:
            op_full, act_arg = target_id.split(":", 1)
            op_sub = op_full.split(".", 1)[1]
            op_fn = getattr(bpy.ops.sketch_mode, op_sub, None)
            if op_fn is not None:
                return op_fn(action=act_arg)
            return {'CANCELLED'}

        op_sub = target_id.split(".", 1)[1]
        op_fn = getattr(bpy.ops.sketch_mode, op_sub, None)
        if op_fn is None:
            return {'CANCELLED'}
        if use_invoke and op_sub in {
            "move_array",
            "rotate_array",
            "scale_selection",
            "make_group",
            "divide_edge",
            "context_menu",
        }:
            result = op_fn('INVOKE_DEFAULT')
            # Solo el operador hijo registra un modal_handler. El atajo termina aquí
            # para que Blender libere su wmOperator incluso si el hijo se cancela.
            return {'FINISHED'} if 'RUNNING_MODAL' in result else result
        return op_fn()

    def invoke(self, context, event):
        spec = SHORTCUT_SPEC_MAP.get(self.slot_id)
        if spec is None:
            return {'CANCELLED'}

        _slot, _lbl, _sec, kind, target_id, *_rest = spec
        if kind == "ADD_MENU":
            if not VIEW3D_MT_sketch_add.poll(context):
                return {'PASS_THROUGH'}
            result = bpy.ops.sketch_mode.choose_drawing('INVOKE_DEFAULT', interactive=True)
            return {'FINISHED'} if 'RUNNING_MODAL' in result else result
        if kind == "MENU":
            if not can_draw_in_group(context):
                return {'PASS_THROUGH'}
            return bpy.ops.wm.call_menu_pie(name=target_id)
        if kind == "TOOL":
            return {'FINISHED'} if set_view3d_tool_safe(context, target_id) else {'CANCELLED'}
        if self.slot_id == "linked_move":
            if not any(is_sketch_group(obj) for obj in context.selected_objects):
                return {'PASS_THROUGH'}
            result = bpy.ops.sketch_mode.move_array('INVOKE_DEFAULT', linked=True)
            return {'FINISHED'} if 'RUNNING_MODAL' in result else result
        return self._dispatch_op(target_id, use_invoke=True)

    def execute(self, context):
        spec = SHORTCUT_SPEC_MAP.get(self.slot_id)
        if spec is None:
            return {'CANCELLED'}
        _slot, _lbl, _sec, kind, target_id, *_rest = spec
        if kind == "ADD_MENU":
            if not VIEW3D_MT_sketch_add.poll(context):
                return {'PASS_THROUGH'}
            return bpy.ops.wm.call_menu(name=target_id)
        if kind == "MENU":
            if not can_draw_in_group(context):
                return {'PASS_THROUGH'}
            return bpy.ops.wm.call_menu_pie(name=target_id)
        if kind == "TOOL":
            return {'FINISHED'} if set_view3d_tool_safe(context, target_id) else {'CANCELLED'}
        return self._dispatch_op(target_id, use_invoke=False)


class SKETCH_OT_capture_shortcut(bpy.types.Operator):
    """Haz clic y presiona cualquier tecla (con o sin Ctrl/Shift/Alt) para reasignar este atajo"""

    bl_idname = "sketch_mode.capture_shortcut"
    bl_label = "Asignar Tecla de Atajo"

    slot_id: bpy.props.StringProperty()

    def invoke(self, context, event):
        global _CAPTURING_SLOT
        if self.slot_id not in SHORTCUT_SPEC_MAP:
            return {'CANCELLED'}
        _CAPTURING_SLOT = self.slot_id
        context.window_manager.modal_handler_add(self)
        if context.area is not None:
            lbl = SHORTCUT_SPEC_MAP[self.slot_id][1]
            context.area.header_text_set(
                f"Asignar atajo para '{lbl}': presiona una tecla (Clic Derecho cancela | Backspace desactiva)"
            )
            context.area.tag_redraw()
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        global _CAPTURING_SLOT
        if event.type in _IGNORED_MODIFIER_KEYS:
            return {'RUNNING_MODAL'}

        if event.type in {'LEFTMOUSE', 'RIGHTMOUSE', 'MIDDLEMOUSE'}:
            if event.value == 'PRESS':
                _CAPTURING_SLOT = None
                if context.area is not None:
                    context.area.header_text_set(None)
                    context.area.tag_redraw()
                return {'CANCELLED'}
            return {'RUNNING_MODAL'}

        if event.value != 'PRESS':
            return {'RUNNING_MODAL'}

        if event.type == 'ESC' and self.slot_id != "exit_group":
            _CAPTURING_SLOT = None
            if context.area is not None:
                context.area.header_text_set(None)
                context.area.tag_redraw()
            return {'CANCELLED'}

        if event.type == 'BACK_SPACE':
            key, ctrl, shift, alt, _en = get_shortcut_binding(self.slot_id, context)
            set_shortcut_binding(self.slot_id, key, ctrl, shift, alt, enabled=False, context=context)
        else:
            set_shortcut_binding(
                self.slot_id,
                event.type,
                ctrl=bool(event.ctrl),
                shift=bool(event.shift),
                alt=bool(event.alt),
                enabled=True,
                context=context,
            )

        _CAPTURING_SLOT = None
        if context.area is not None:
            context.area.header_text_set(None)
            context.area.tag_redraw()
        return {'FINISHED'}


class SKETCH_OT_reset_shortcuts(bpy.types.Operator):
    """Restaura todos los atajos de teclado de BlendSketch a sus valores recomendados"""

    bl_idname = "sketch_mode.reset_shortcuts"
    bl_label = "Restablecer Atajos por Defecto"

    def execute(self, context):
        for slot_id, _lbl, _sec, _kind, _target, def_key, def_ctrl, def_shift, def_alt, _ic in SHORTCUT_SPECS:
            set_shortcut_binding(
                slot_id,
                def_key,
                ctrl=def_ctrl,
                shift=def_shift,
                alt=def_alt,
                enabled=True,
                context=context,
            )
        self.report({'INFO'}, "Atajos de BlendSketch restaurados por defecto")
        return {'FINISHED'}


class VIEW3D_PT_blendsketch_panel(bpy.types.Panel):
    """Panel lateral (tecla N -> pestaña BlendSketch) para gestionar Grupos y personalizar Atajos"""

    bl_label = "BlendSketch CAD"
    bl_idname = "VIEW3D_PT_blendsketch_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "BlendSketch"

    def draw(self, context):
        layout = self.layout
        edit_grp = get_editing_context_object(context)
        act_obj = context.active_object

        from .pages import draw_pages
        from .annotations import draw_annotations
        from .exchange import draw_exchange
        settings = context.scene.sketch_snaps
        from .conversion import conversion_buttons
        conversion_buttons(layout, context)
        draw_pages(layout, context)
        style_row = layout.row(align=True)
        style_row.prop(settings, "show_cad_edges", text="", icon='MOD_WIREFRAME')
        style_row.prop(settings, "cad_style", expand=True)
        if edit_grp is not None:
            delivery = layout.box()
            draw_annotations(delivery, context, edit_grp)
            draw_exchange(delivery)
        focus = act_obj if is_sketch_group(act_obj) else edit_grp
        source = section_conflict_source(focus) or section_conflict_source(edit_grp)
        if source:
            warning = layout.box()
            warning.label(text="Cortes distintos en una malla vinculada", icon='INFO')
            warning.label(text=f"Corte compartido de {source}")
            warning.label(text="Entra en otra instancia para ver su corte.")
            warning.label(text="Hacer único separa la geometría.")
        status_box = layout.box()
        if edit_grp is not None:
            status_box.label(text="Modo: BlendSketch Activo", icon='CHECKMARK')
            status_box.label(text=get_context_breadcrumb(), icon='OUTLINER_OB_GROUP_INSTANCE')

            from .entity_info import draw_entity_info
            edit_summary = draw_entity_info(status_box, context, edit_grp)
            col = status_box.column(align=True)
            col.operator("sketch_mode.make_group", text="Agrupar Selección (Subgrupo)", icon='OUTLINER_OB_GROUP_INSTANCE')
            if is_sketch_group(act_obj) and act_obj != edit_grp:
                row = col.row(align=True)
                row.operator("sketch_mode.enter_selected_group", text=f"Entrar a '{act_obj.name}' (Enter)", icon='EDITMODE_HLT')
                exp_sub = row.row(align=True)
                exp_sub.enabled = can_explode_sketch_group(act_obj)
                exp_sub.operator("sketch_mode.explode_group", text="Explotar", icon='MOD_EXPLODE')

            col.separator()
            col.menu("VIEW3D_MT_sketch_add", text="Añadir geometría", icon='ADD')
            from .workplane import current
            plane = current(edit_grp)
            plane_row = col.row(align=True)
            plane_row.operator_context = 'INVOKE_REGION_WIN'
            plane_row.operator("sketch_mode.work_plane", text="Plano de trabajo", icon='ORIENTATION_LOCAL', depress=bool(plane))
            if plane:
                plane_row.operator("sketch_mode.work_plane", text="Liberar", icon='X').clear_plane = True
            _edit_switches(col, settings)
            if settings.edit_vertices:
                col.menu("VIEW3D_MT_sketch_vertices", text="Selección de vértices", icon='VERTEXSEL')
            face_row = col.row()
            face_row.operator_context = 'INVOKE_REGION_WIN'
            face_row.operator("sketch_mode.make_faces", icon='FACESEL')
            face_row.operator("sketch_mode.clean_up", text="Clean Up", icon='BRUSH_DATA')
            cad_row1 = col.row(align=True)
            cad_row1.operator("sketch_mode.divide_edge", text="Dividir Arista", icon='MOD_MULTIRES')
            cad_row1.operator("sketch_mode.context_menu", text="Menú Acciones", icon='MENU_PANEL')
            cad_row2 = col.row(align=True)
            cad_row2.operator("sketch_mode.reverse_faces", text="Invertir Cara", icon='NORMALS_FACE')
            cad_row2.operator("sketch_mode.orient_faces", text="Orientar Caras", icon='ORIENTATION_NORMAL')
            col.operator("sketch_mode.recalculate_normals", icon='NORMALS_FACE')
            flip_row = col.row(align=True)
            flip_row.operator("sketch_mode.flip_planes", text="Flip 3D", icon='MOD_MIRROR')
            fx = flip_row.operator("sketch_mode.flip_along", text="X")
            fx.axis = 'X'
            fy = flip_row.operator("sketch_mode.flip_along", text="Y")
            fy.axis = 'Y'
            fz = flip_row.operator("sketch_mode.flip_along", text="Z")
            fz.axis = 'Z'

            ix_row = col.row(align=True)
            ix_row.label(text="Intersecar:")
            ix_m = ix_row.operator("sketch_mode.intersect_faces", text="Modelo")
            ix_m.scope = 'MODEL'
            ix_c = ix_row.operator("sketch_mode.intersect_faces", text="Contexto")
            ix_c.scope = 'CONTEXT'
            ix_s = ix_row.operator("sketch_mode.intersect_faces", text="Selección")
            ix_s.scope = 'SELECTION'

            ax_row = col.row(align=True)
            ax_row.operator("sketch_mode.set_axes", text="Ejes (3 Clics)", icon='EMPTY_AXIS')
            if bool(edit_grp.get("sketch_axes_custom", False)):
                ax_row.operator("sketch_mode.reset_axes", text="Reset Ejes", icon='LOOP_BACK')
            ax_row.operator("sketch_mode.protractor_guide", text="Protractor", icon='DRIVER_ROTATIONAL_DIFFERENCE')
            col.operator("sketch_mode.resize_group_by_tape", text="Reescalar Grupo con Medida Real...", icon='DRIVER_DISTANCE')

            col.separator()
            col.operator("sketch_mode.exit_context", text=f"Salir de '{edit_grp.name}' (Esc)", icon='LOOP_BACK')
        else:
            status_box.label(text="Modo: Blender Normal", icon='OBJECT_DATAMODE')
            status_box.label(text="Enter o doble clic para editar un grupo", icon='HAND')

            col = status_box.column(align=True)
            col.operator("sketch_mode.new_empty_group", text="Nuevo Grupo Sketch", icon='ADD')
            if is_sketch_group(act_obj):
                col.operator(
                    "sketch_mode.enter_selected_group",
                    text=f"Editar '{act_obj.name}' (Enter o doble clic)",
                    icon='EDITMODE_HLT',
                )
                op_fl = col.operator(
                    "wm.tool_set_by_id",
                    text="Herramienta Mirror / Flip 3D (Planos R/G/B)",
                    icon='MOD_MIRROR',
                )
                op_fl.name = "sketch_mode.flip_tool"
                col.operator(
                    "sketch_mode.resize_group_by_tape",
                    text="Reescalar Grupo con Medida Real...",
                    icon='DRIVER_DISTANCE',
                )
                exp_root = col.row(align=True)
                exp_root.enabled = can_explode_sketch_group(act_obj)
                exp_root.operator(
                    "sketch_mode.explode_group",
                    text="Explotar (Bloqueado en Grupo Raíz)",
                    icon='MOD_EXPLODE',
                )

        # Bandeja de Aislamiento (`Hide Rest of Model`) y Oscurecimiento al Editar Grupos
        snaps = getattr(context.scene, "sketch_snaps", None)
        if snaps is not None:
            vis_box = layout.box()
            vis_box.label(text="Visibilidad al Editar Grupo", icon='RESTRICT_VIEW_OFF')
            vcol = vis_box.column(align=True)
            hr_active = bool(snaps.hide_rest_of_model)
            vcol.prop(
                snaps,
                "hide_rest_of_model",
                text="Mostrar Resto del Modelo (Alt+H)" if hr_active else "Ocultar Todo el Resto (Aislar - Alt+H)",
                toggle=True,
                icon='RESTRICT_VIEW_OFF' if hr_active else 'RESTRICT_VIEW_ON',
            )
            fade_row = vcol.row(align=True)
            fade_row.enabled = not hr_active
            fade_row.prop(snaps, "fade_rest_of_model", text="Oscurecer Resto")
            if snaps.fade_rest_of_model:
                fade_row.prop(snaps, "fade_rest_strength", text="Oscuridad", slider=True)
            vcol.prop(snaps, "measure_display")
            vcol.prop(snaps, "show_tool_cursor_icon", text="Icono de Herramienta en Cursor", icon='CURSOR')

        # Bandeja Solid Tools + Inspector de Sólido Cerrado y Volumen (m³)
        from .modal_tools import get_group_solid_summary, get_selected_level_groups

        target_b, cutters_a, sel_lvl_groups = get_selected_level_groups(context)
        inspect_grp = act_obj if (is_sketch_group(act_obj) and act_obj != edit_grp) else edit_grp
        if inspect_grp is not None or len(sel_lvl_groups) >= 2:
            solid_box = layout.box()
            solid_box.label(text="Solid Tools & Volumen", icon='MESH_CUBE')
            if inspect_grp is not None and len(sel_lvl_groups) < 2:
                is_sol, vol_m3, nm_cnt = edit_summary if inspect_grp == edit_grp else get_group_solid_summary(inspect_grp)
                if is_sol:
                    solid_box.label(
                        text=f"'{inspect_grp.name}': Sólido Cerrado — {vol_m3:.4f} m³",
                        icon='CHECKMARK',
                    )
                else:
                    solid_box.label(
                        text=f"'{inspect_grp.name}': Abierto / No-Manifold ({nm_cnt} aristas)",
                        icon='ERROR',
                    )
            if len(sel_lvl_groups) >= 2 and target_b is not None and cutters_a:
                solid_box.label(
                    text=f"Cortador: {cutters_a[0].name} -> Objetivo: {target_b.name}",
                    icon='FORWARD',
                )
                r1 = solid_box.row(align=True)
                b_os = r1.operator("sketch_mode.solid_boolean", text="Outer Shell")
                b_os.operation = 'OUTER_SHELL'
                b_un = r1.operator("sketch_mode.solid_boolean", text="Unión")
                b_un.operation = 'UNION'
                r2 = solid_box.row(align=True)
                b_su = r2.operator("sketch_mode.solid_boolean", text="Sustraer")
                b_su.operation = 'SUBTRACT'
                b_tr = r2.operator("sketch_mode.solid_boolean", text="Trim")
                b_tr.operation = 'TRIM'
                r3 = solid_box.row(align=True)
                b_in = r3.operator("sketch_mode.solid_boolean", text="Intersecar")
                b_in.operation = 'INTERSECT'
                b_sp = r3.operator("sketch_mode.solid_boolean", text="Split")
                b_sp.operation = 'SPLIT'
            elif len(sel_lvl_groups) < 2:
                solid_box.label(text="Selecciona 2 Grupos Sólidos para operar", icon='INFO')

        # Bandeja Suavizar / Alisar Aristas (Soften / Smooth Edges 0° – 180°)
        snaps = getattr(context.scene, "sketch_snaps", None)
        if snaps is not None and (edit_grp is not None or is_sketch_group(act_obj)):
            soft_box = layout.box()
            soft_box.label(text="Suavizar Aristas (Soften / Smooth)", icon='MOD_SMOOTH')
            soft_col = soft_box.column(align=True)
            soft_col.prop(snaps, "soften_angle_deg", slider=True)
            soft_col.prop(snaps, "soften_coplanar")

        # Bandeja E2: Planos de Corte Arquitectónicos (Section Plane) y Cotas 3D
        if snaps is not None:
            sec_box = layout.box()
            sec_box.label(text="Section Planes & Cotas 3D", icon='MOD_BOOLEAN')
            scol = sec_box.column(align=True)
            t_row = scol.row(align=True)
            t_row.prop(snaps, "enable_section_cuts", toggle=True, text="Cortes Activos")
            t_row.prop(snaps, "show_section_planes", toggle=True, text="Ver Planos")
            t_row.prop(snaps, "show_dimensions", toggle=True, text="Ver Cotas")

            tool_r = scol.row(align=True)
            op_st = tool_r.operator("wm.tool_set_by_id", text="Herramienta Corte (Shift+Alt+S)", icon='MOD_BOOLEAN')
            op_st.name = "sketch_mode.section_tool"
            op_dt = tool_r.operator("wm.tool_set_by_id", text="Acotar 3D (Alt+Shift+D)", icon='DRIVER_DISTANCE')
            op_dt.name = "sketch_mode.dimension_tool"

            sec_objs = [o for o in bpy.data.objects if is_sketch_section_plane(o)]
            if sec_objs:
                scol.separator()
                for s_obj in sec_objs[:6]:
                    is_on = bool(s_obj.get("section_active", True))
                    s_row = scol.row(align=True)
                    op_tg = s_row.operator(
                        "sketch_mode.section_action",
                        text=s_obj.name,
                        depress=is_on,
                        icon='CHECKBOX_HLT' if is_on else 'CHECKBOX_DEHLT',
                    )
                    op_tg.action = 'TOGGLE_ACTIVE'
                    op_tg.target_name = s_obj.name
                    op_rv = s_row.operator("sketch_mode.section_action", text="", icon='ARROW_LEFTRIGHT')
                    op_rv.action = 'REVERSE'
                    op_rv.target_name = s_obj.name
                    op_nb = s_row.operator("sketch_mode.section_action", text="-", icon='NONE')
                    op_nb.action = 'NUDGE_BACK'
                    op_nb.target_name = s_obj.name
                    op_nf = s_row.operator("sketch_mode.section_action", text="+", icon='NONE')
                    op_nf.action = 'NUDGE_FWD'
                    op_nf.target_name = s_obj.name
                    op_dl = s_row.operator("sketch_mode.section_action", text="", icon='TRASH')
                    op_dl.action = 'DELETE'
                    op_dl.target_name = s_obj.name
                scol.operator("sketch_mode.create_group_from_slice", text="Crear Grupo desde Corte (Planta 2D)", icon='MESH_PLANE')

        # Bandeja E3: Componentes Sketch Instanciados (`Alt + G`)
        comp_box = layout.box()
        comp_box.label(text="Componentes Sketch (Alt+G)", icon='LINKED')
        ccol = comp_box.column(align=True)
        ccol.operator("sketch_mode.make_component", text="Convertir Selección en Componente...", icon='ADD')
        comp_defs = list_scene_component_definitions()
        for def_name, rep_obj, inst_cnt in comp_defs[:10]:
            crow = ccol.row(align=True)
            crow.label(text=f"{def_name} ({inst_cnt} inst.)", icon='OUTLINER_OB_GROUP_INSTANCE')
            op_ins = crow.operator("sketch_mode.place_component_instance", text="Insertar", icon='DUPLICATE')
            op_ins.source_name = rep_obj.name

        layout.separator()
        draw_shortcuts_customization_ui(layout, context)


def unregister_sketch_shortcut_keymaps():
    for km, kmi in _DYNAMIC_SHORTCUT_KEYMAPS:
        try:
            km.keymap_items.remove(kmi)
        except Exception:
            pass
    _DYNAMIC_SHORTCUT_KEYMAPS.clear()


def _bind_all_slots_into_keymap(km):
    for slot_id, *_rest in SHORTCUT_SPECS:
        key, ctrl, shift, alt, enabled = get_shortcut_binding(slot_id)
        if not enabled or not key or key == "NONE":
            continue
        if km.name == tool_keymap_name("Flip 3D") and key == "L" and not (ctrl or shift or alt):
            continue
        if km.name in {tool_keymap_name("Section Plane"), tool_keymap_name("Rotate")} and not (ctrl or shift or alt) and key in {
            "X", "Y", "Z", "RIGHT_ARROW", "LEFT_ARROW", "UP_ARROW"
        }:
            continue
        # An immediate selection action must run as a top-level Blender operator.
        # Calling it inside the generic dispatcher suppresses its native Undo push.
        spec = SHORTCUT_SPEC_MAP[slot_id]
        direct = spec[4].startswith(("sketch_mode.select_action:", "sketch_mode.vertex_selection:")) or slot_id in {"exit_group", "delete", "link_data", "recalculate_normals", "make_faces", "clean_up", "work_plane"}
        operator_id = spec[4].split(":", 1)[0] if direct else SKETCH_OT_shortcut_action.bl_idname
        kwargs = dict(type=key, value='PRESS', ctrl=ctrl, shift=shift, alt=alt)
        try:
            kmi = km.keymap_items.new(operator_id, head=True, **kwargs)
        except TypeError:
            kmi = km.keymap_items.new(operator_id, **kwargs)
        if direct:
            if ":" in spec[4]:
                kmi.properties.action = spec[4].split(":", 1)[1]
        else:
            kmi.properties.slot_id = slot_id
        _DYNAMIC_SHORTCUT_KEYMAPS.append((km, kmi))

    # Respaldo adicional: `DEL` (Supr) también elimina selección dentro de un Grupo
    del_key, del_c, del_s, del_a, del_en = get_shortcut_binding("delete")
    if del_en and not (del_key == "DEL" and not del_c and not del_s and not del_a):
        try:
            kmi_del = km.keymap_items.new(
                "sketch_mode.delete_selected",
                type='DEL',
                value='PRESS',
                head=True,
            )
        except TypeError:
            kmi_del = km.keymap_items.new(
                "sketch_mode.delete_selected",
                type='DEL',
                value='PRESS',
            )
        _DYNAMIC_SHORTCUT_KEYMAPS.append((km, kmi_del))

    # Respaldo adicional estilo Blender: `Alt + A` también deselecciona todo sin salir del Grupo (además de `Ctrl + T`)
    des_key, des_c, des_s, des_a, des_en = get_shortcut_binding("deselect_all")
    if des_en and not (des_key == "A" and not des_c and not des_s and des_a):
        try:
            kmi_des = km.keymap_items.new(
                "sketch_mode.select_action",
                type='A',
                value='PRESS',
                alt=True,
                head=True,
            )
        except TypeError:
            kmi_des = km.keymap_items.new(
                "sketch_mode.select_action",
                type='A',
                value='PRESS',
                alt=True,
            )
        kmi_des.properties.action = "NONE"
        _DYNAMIC_SHORTCUT_KEYMAPS.append((km, kmi_des))


def rebuild_sketch_shortcut_keymaps():
    """Registra los atajos dinámicos con prioridad máxima (`head=True`) en:
    1) Cada herramienta `3D View Tool: Object, <Sketch Tool>` (prioridad #1 absoluta en Blender),
    2) `Object Mode` (supera `M` Colecciones, `G/R/S` Objeto, `X` Borrar Objeto, `O` Proporcional),
    3) `3D View` y `Frames` (supera `Espacio` Animación y `C` Selección Círculo).
    `SKETCH_OT_shortcut_action.poll()` devuelve `False` fuera de un SketchGroup, dejando Blender 100% intacto.
    """
    unregister_sketch_shortcut_keymaps()

    wm = getattr(bpy.context, "window_manager", None)
    kc = wm.keyconfigs.addon if wm is not None else None
    if kc is None:
        return

    target_keymaps = [
        kc.keymaps.new(name='Object Mode', space_type='EMPTY'),
        kc.keymaps.new(name='3D View', space_type='VIEW_3D'),
        kc.keymaps.new(name='Frames', space_type='EMPTY'),
    ]

    # También inyectar en las herramientas WorkSpaceTool de BlendSketch ya registradas (prioridad #1!)
    for lbl in SKETCH_WORKSPACE_TOOL_LABELS:
        km_tool = kc.keymaps.get(tool_keymap_name(lbl))
        if km_tool is not None:
            target_keymaps.append(km_tool)

    for km in target_keymaps:
        _bind_all_slots_into_keymap(km)


def ensure_sketch_shortcut_keymaps_registered():
    if not _DYNAMIC_SHORTCUT_KEYMAPS:
        rebuild_sketch_shortcut_keymaps()
