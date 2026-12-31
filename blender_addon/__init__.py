import bpy

from .hierarchy import register_handlers, unregister_handlers
from .modal_tools import (
    SKETCH_OT_add_dimension,
    SKETCH_OT_clear_dimensions,
    SKETCH_OT_clear_guides,
    SKETCH_OT_clipboard_action,
    SKETCH_OT_context_dblclick,
    SKETCH_OT_context_menu,
    SKETCH_OT_create_group_from_slice,
    SKETCH_OT_create_paint_material,
    SKETCH_OT_curve_action,
    SKETCH_OT_delete_roots,
    SKETCH_OT_delete_selected,
    SKETCH_OT_divide_edge,
    SKETCH_OT_draw_arc,
    SKETCH_OT_draw_arc_3pt,
    SKETCH_OT_draw_arc_center,
    SKETCH_OT_draw_circle,
    SKETCH_OT_draw_freehand,
    SKETCH_OT_draw_line,
    SKETCH_OT_draw_rectangle,
    SKETCH_OT_draw_rotated_rectangle,
    SKETCH_OT_enter_selected_group,
    SKETCH_OT_eraser,
    SKETCH_OT_exit_context,
    SKETCH_OT_explode_group,
    SKETCH_OT_flip_along,
    SKETCH_OT_flip_planes,
    SKETCH_OT_flip_modifier,
    SKETCH_OT_follow_me,
    SKETCH_OT_intersect_faces,
    SKETCH_OT_make_component,
    SKETCH_OT_make_group,
    SKETCH_OT_make_unique,
    SKETCH_OT_move_array,
    SKETCH_OT_multi_push_pull,
    SKETCH_OT_new_empty_group,
    SKETCH_OT_offset_face,
    SKETCH_OT_orient_faces,
    SKETCH_OT_paint_bucket,
    SKETCH_OT_place_component_instance,
    SKETCH_OT_place_section_plane,
    SKETCH_OT_protractor_guide,
    SKETCH_OT_push_pull,
    SKETCH_OT_reset_axes,
    SKETCH_OT_resize_group_by_tape,
    SKETCH_OT_reverse_faces,
    SKETCH_OT_rotate_array,
    SKETCH_OT_scale_cage,
    SKETCH_OT_scale_selection,
    SKETCH_OT_section_action,
    SKETCH_OT_select,
    SKETCH_OT_select_action,
    SKETCH_OT_select_paint_preset,
    SKETCH_OT_set_axes,
    SKETCH_OT_soften_by_angle,
    SKETCH_OT_soften_edges,
    SKETCH_OT_solid_boolean,
    SKETCH_OT_tape_measure,
    SKETCH_OT_toggle_lock_group,
    SKETCH_OT_visibility_action,
    VIEW3D_MT_blendsketch_context,
)
from .entity_info import ENTITY_CLASSES
from .materials import MATERIAL_CLASSES
from .workplane import SKETCH_OT_work_plane
from .vertex_selection import SKETCH_OT_vertex_selection, VIEW3D_MT_sketch_vertices
from .annotations import ANNOTATION_CLASSES
from .pages import PAGE_CLASSES, SketchPage
from .exchange import EXCHANGE_CLASSES
from . import conversion
from .shortcuts import (
    draw_sketch_add,
    SKETCH_OT_capture_shortcut,
    SKETCH_OT_open_shortcuts_popup,
    SKETCH_OT_reset_shortcuts,
    SKETCH_OT_shortcut_action,
    SKETCH_OT_link_data,
    SKETCH_OT_choose_drawing,
    VIEW3D_MT_sketch_add,
    SKETCH_OT_edit_display,
    VIEW3D_MT_sketch_edit_pie,
    VIEW3D_MT_sketch_push_pull_pie,
    SketchAddonPreferences,
    VIEW3D_PT_blendsketch_panel,
    rebuild_sketch_shortcut_keymaps,
    unregister_sketch_shortcut_keymaps,
)
from .tools_toolbar import (
    SKETCH_GGT_snap_hover,
    SKETCH_GT_snap_probe,
    SKETCH_TOOL_freehand,
    SKETCH_TOOL_rotated_rectangle,
    SKETCH_TOOL_circle_2pt,
    SKETCH_TOOL_arc_center,
    SKETCH_TOOL_arc_3pt,
    SKETCH_TOOL_arc,
    SKETCH_TOOL_axes,
    SKETCH_TOOL_circle,
    SKETCH_TOOL_dimension,
    SKETCH_TOOL_eraser,
    SKETCH_TOOL_flip,
    SKETCH_TOOL_follow_me,
    SKETCH_TOOL_line,
    SKETCH_TOOL_move_array,
    SKETCH_TOOL_offset,
    SKETCH_TOOL_bevel,
    SKETCH_TOOL_paint,
    SKETCH_TOOL_protractor,
    SKETCH_TOOL_push_pull,
    SKETCH_TOOL_push_pull_individual,
    SKETCH_TOOL_push_pull_normals,
    SKETCH_TOOL_push_pull_vector,
    SKETCH_TOOL_rectangle,
    SKETCH_TOOL_rotate,
    SKETCH_TOOL_scale,
    SKETCH_TOOL_section,
    SKETCH_TOOL_select,
    SKETCH_TOOL_tape,
    SketchSnapSettings,
)
from .add_menu import cleanup_add_menu_handlers
from .viewport_overlay import cleanup_all_draw_handlers, register_overlay_handlers

CLASSES = (
    SKETCH_OT_delete_roots,
    SketchSnapSettings,
    SketchAddonPreferences,
    SKETCH_OT_shortcut_action,
    SKETCH_OT_link_data,
    SKETCH_OT_choose_drawing,
    VIEW3D_MT_sketch_add,
    SKETCH_OT_edit_display,
    VIEW3D_MT_sketch_edit_pie,
    VIEW3D_MT_sketch_push_pull_pie,
    SKETCH_OT_open_shortcuts_popup,
    SKETCH_OT_capture_shortcut,
    SKETCH_OT_reset_shortcuts,
    VIEW3D_PT_blendsketch_panel,
    VIEW3D_MT_blendsketch_context,
    SKETCH_GT_snap_probe,
    SKETCH_GGT_snap_hover,
    SKETCH_OT_select,
    SKETCH_OT_select_action,
    SKETCH_OT_curve_action,
    SKETCH_OT_clipboard_action,
    SKETCH_OT_toggle_lock_group,
    SKETCH_OT_visibility_action,
    SKETCH_OT_eraser,
    SKETCH_OT_delete_selected,
    SKETCH_OT_clear_guides,
    SKETCH_OT_context_dblclick,
    SKETCH_OT_context_menu,
    SKETCH_OT_divide_edge,
    SKETCH_OT_reverse_faces,
    SKETCH_OT_orient_faces,
    SKETCH_OT_soften_edges,
    SKETCH_OT_soften_by_angle,
    SKETCH_OT_intersect_faces,
    SKETCH_OT_solid_boolean,
    SKETCH_OT_flip_along,
    SKETCH_OT_flip_planes,
    SKETCH_OT_flip_modifier,
    SKETCH_OT_enter_selected_group,
    SKETCH_OT_exit_context,
    SKETCH_OT_explode_group,
    SKETCH_OT_new_empty_group,
    SKETCH_OT_make_group,
    SKETCH_OT_make_unique,
    SKETCH_OT_draw_line,
    SKETCH_OT_draw_freehand,
    SKETCH_OT_draw_rectangle,
    SKETCH_OT_draw_rotated_rectangle,
    SKETCH_OT_draw_circle,
    SKETCH_OT_draw_arc,
    SKETCH_OT_draw_arc_center,
    SKETCH_OT_draw_arc_3pt,
    SKETCH_OT_push_pull,
    SKETCH_OT_multi_push_pull,
    SKETCH_OT_follow_me,
    SKETCH_OT_offset_face,
    SKETCH_OT_move_array,
    SKETCH_OT_rotate_array,
    SKETCH_OT_scale_selection,
    SKETCH_OT_scale_cage,
    SKETCH_OT_tape_measure,
    SKETCH_OT_resize_group_by_tape,
    SKETCH_OT_protractor_guide,
    SKETCH_OT_set_axes,
    SKETCH_OT_reset_axes,
    SKETCH_OT_select_paint_preset,
    SKETCH_OT_create_paint_material,
    SKETCH_OT_paint_bucket,
    SKETCH_OT_place_section_plane,
    SKETCH_OT_section_action,
    SKETCH_OT_create_group_from_slice,
    SKETCH_OT_make_component,
    SKETCH_OT_place_component_instance,
    SKETCH_OT_add_dimension,
    SKETCH_OT_clear_dimensions,
    *ENTITY_CLASSES,
    *MATERIAL_CLASSES,
    SKETCH_OT_work_plane,
    SKETCH_OT_vertex_selection,
    VIEW3D_MT_sketch_vertices,
    *ANNOTATION_CLASSES,
    *PAGE_CLASSES,
    *EXCHANGE_CLASSES,
    *conversion.CONVERSION_CLASSES,
)

TOOLS = (
    (SKETCH_TOOL_select, {"after": {"builtin.measure"}, "separator": True, "group": False}),
    (SKETCH_TOOL_eraser, {"after": {"sketch_mode.select_tool"}, "separator": False, "group": False}),
    (SKETCH_TOOL_follow_me, {"after": {"sketch_mode.eraser_tool"}, "separator": False, "group": False}),
    (SKETCH_TOOL_offset, {"after": {"sketch_mode.follow_me_tool"}, "separator": False, "group": False}),
    (SKETCH_TOOL_bevel, {"after": {"sketch_mode.offset_tool"}, "separator": False, "group": False}),
    (SKETCH_TOOL_move_array, {"after": {"sketch_mode.bevel_tool"}, "separator": False, "group": False}),
    (SKETCH_TOOL_rotate, {"after": {"sketch_mode.move_array_tool"}, "separator": False, "group": False}),
    (SKETCH_TOOL_scale, {"after": {"sketch_mode.rotate_tool"}, "separator": False, "group": False}),
    (SKETCH_TOOL_flip, {"after": {"sketch_mode.scale_tool"}, "separator": False, "group": False}),
    (SKETCH_TOOL_tape, {"after": {"sketch_mode.flip_tool"}, "separator": False, "group": False}),
    (SKETCH_TOOL_protractor, {"after": {"sketch_mode.tape_tool"}, "separator": False, "group": False}),
    (SKETCH_TOOL_dimension, {"after": {"sketch_mode.protractor_tool"}, "separator": False, "group": False}),
    (SKETCH_TOOL_section, {"after": {"sketch_mode.dimension_tool"}, "separator": False, "group": False}),
    (SKETCH_TOOL_axes, {"after": {"sketch_mode.section_tool"}, "separator": False, "group": False}),
    (SKETCH_TOOL_paint, {"after": {"sketch_mode.axes_tool"}, "separator": False, "group": False}),
    # Insertar los desplegables en orden inverso después del borrador.
    # Usar una herramienta de nivel superior para no anidar el grupo siguiente.
    (SKETCH_TOOL_push_pull, {"after": {"sketch_mode.eraser_tool"}, "separator": False, "group": True}),
    (SKETCH_TOOL_push_pull_normals, {"after": {"sketch_mode.push_pull_tool"}, "separator": False, "group": False}),
    (SKETCH_TOOL_push_pull_individual, {"after": {"sketch_mode.push_pull_tool"}, "separator": False, "group": False}),
    (SKETCH_TOOL_push_pull_vector, {"after": {"sketch_mode.push_pull_tool"}, "separator": False, "group": False}),
    (SKETCH_TOOL_arc, {"after": {"sketch_mode.eraser_tool"}, "separator": False, "group": True}),
    (SKETCH_TOOL_arc_center, {"after": {"sketch_mode.arc_tool"}, "separator": False, "group": False}),
    (SKETCH_TOOL_arc_3pt, {"after": {"sketch_mode.arc_tool"}, "separator": False, "group": False}),
    (SKETCH_TOOL_circle, {"after": {"sketch_mode.eraser_tool"}, "separator": False, "group": True}),
    (SKETCH_TOOL_circle_2pt, {"after": {"sketch_mode.circle_tool"}, "separator": False, "group": False}),
    (SKETCH_TOOL_rectangle, {"after": {"sketch_mode.eraser_tool"}, "separator": False, "group": True}),
    (SKETCH_TOOL_rotated_rectangle, {"after": {"sketch_mode.rectangle_tool"}, "separator": False, "group": False}),
    (SKETCH_TOOL_line, {"after": {"sketch_mode.eraser_tool"}, "separator": False, "group": True}),
    (SKETCH_TOOL_freehand, {"after": {"sketch_mode.line_tool"}, "separator": False, "group": False}),
)

_ADDON_KEYMAPS = []


def _deferred_keymap_sync():
    try:
        rebuild_sketch_shortcut_keymaps()
    except Exception:
        pass
    return None


def _register_global_keymaps():
    wm = bpy.context.window_manager
    kc = wm.keyconfigs.addon if wm is not None else None
    if kc is None:
        return
    # Doble Clic sobre cualquier SketchGroup en `3D View` y `Object Mode` para entrar/salir con prioridad limpia
    for km_name, sp_type in (('3D View', 'VIEW_3D'), ('Object Mode', 'EMPTY')):
        km = kc.keymaps.new(name=km_name, space_type=sp_type)
        try:
            kmi_dbl = km.keymap_items.new("sketch_mode.context_dblclick", 'LEFTMOUSE', 'DOUBLE_CLICK', head=True)
        except TypeError:
            kmi_dbl = km.keymap_items.new("sketch_mode.context_dblclick", 'LEFTMOUSE', 'DOUBLE_CLICK')
        _ADDON_KEYMAPS.append((km, kmi_dbl))
        if km_name == 'Object Mode':
            for key in ('RET', 'NUMPAD_ENTER'):
                item = km.keymap_items.new("sketch_mode.enter_selected_group", key, 'PRESS', head=True)
                _ADDON_KEYMAPS.append((km, item))
            for key in ('DEL', 'X'):
                item = km.keymap_items.new("sketch_mode.delete_roots", key, 'PRESS', head=True)
                _ADDON_KEYMAPS.append((km, item))
    rebuild_sketch_shortcut_keymaps()
    try:
        bpy.app.timers.register(_deferred_keymap_sync, first_interval=0.15)
    except Exception:
        pass


def _unregister_global_keymaps():
    if bpy.app.timers.is_registered(_deferred_keymap_sync):
        bpy.app.timers.unregister(_deferred_keymap_sync)
    unregister_sketch_shortcut_keymaps()
    for km, kmi in _ADDON_KEYMAPS:
        try:
            km.keymap_items.remove(kmi)
        except Exception:
            pass
    _ADDON_KEYMAPS.clear()


def _register_cad_tool(tool_cls, kwargs):
    # Blender derives keymap names from labels and deletes them on unregister.
    # Keep our private names even when a native tool has the same label.
    from bl_keymap_utils.io import keymap_init_from_data
    from .shortcuts import tool_keymap_name

    items = tool_cls.bl_keymap
    name = tool_keymap_name(tool_cls.bl_label)
    configs = bpy.context.window_manager.keyconfigs
    if configs.addon is not None:
        options = dict(name=name, space_type='VIEW_3D', region_type='WINDOW', tool=True)
        keymap_init_from_data(configs.addon.keymaps.new(**options), items)
        configs.default.keymaps.new(**options)
    try:
        tool_cls.bl_keymap = name
        bpy.utils.register_tool(tool_cls, **kwargs)
    finally:
        tool_cls.bl_keymap = items


_NATIVE_ADD_TOOLS = frozenset({
    "builtin.primitive_cube_add", "builtin.primitive_cone_add",
    "builtin.primitive_cylinder_add", "builtin.primitive_uv_sphere_add",
    "builtin.primitive_ico_sphere_add",
})
_toolbar_hook = None


def _install_toolbar_filter():
    from bl_ui.space_toolsystem_toolbar import VIEW3D_PT_tools_active as panel
    from .hierarchy import get_editing_context_object
    global _toolbar_hook
    if _toolbar_hook is not None:
        return
    original = vars(panel)["tools_from_context"]

    @classmethod
    def filtered(cls, context, mode=None):
        tools = original.__get__(None, cls)(context, mode)
        # Leave the shared tool registry untouched for other modes and windows.
        if (_toolbar_hook is None or _toolbar_hook[2] is not filtered
                or mode not in (None, 'OBJECT') or getattr(context, "mode", None) != 'OBJECT'):
            yield from tools
            return
        current = get_editing_context_object()
        if current is None or current.name not in context.view_layer.objects:
            yield from tools
            return
        for item in tools:
            if type(item) is tuple:  # ToolDef is itself a named tuple.
                group = tuple(t for t in item if getattr(t, "idname", None) not in _NATIVE_ADD_TOOLS)
                if group:
                    yield group
            elif getattr(item, "idname", None) not in _NATIVE_ADD_TOOLS:
                yield item

    _toolbar_hook = (panel, original, filtered)
    panel.tools_from_context = filtered


def _remove_toolbar_filter():
    global _toolbar_hook
    if _toolbar_hook is not None:
        panel, original, filtered = _toolbar_hook
        if vars(panel).get("tools_from_context") is filtered:
            panel.tools_from_context = original
        _toolbar_hook = None


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.sketch_pages = bpy.props.CollectionProperty(type=SketchPage)
    bpy.types.Scene.sketch_snaps = bpy.props.PointerProperty(type=SketchSnapSettings)
    for tool_cls, kwargs in TOOLS:
        _register_cad_tool(tool_cls, kwargs)
    _install_toolbar_filter()
    bpy.types.VIEW3D_MT_add.prepend(draw_sketch_add)
    bpy.types.VIEW3D_MT_object_context_menu.append(conversion.draw_conversion)
    _register_global_keymaps()
    register_handlers()
    register_overlay_handlers()


def unregister():
    disabling = conversion.explicit_disable()
    bpy.types.VIEW3D_MT_object_context_menu.remove(conversion.draw_conversion)
    _remove_toolbar_filter()
    bpy.types.VIEW3D_MT_add.remove(draw_sketch_add)
    _unregister_global_keymaps()
    cleanup_add_menu_handlers()
    cleanup_all_draw_handlers()
    unregister_handlers()
    failures = []
    if disabling:
        try:
            failures = conversion.disable_scene()
        except Exception as exc:
            failures = [str(exc)]
    for tool_cls, _ in reversed(TOOLS):
        bpy.utils.unregister_tool(tool_cls)
    if hasattr(bpy.types.Scene, "sketch_pages"):
        del bpy.types.Scene.sketch_pages
    if hasattr(bpy.types.Scene, "sketch_snaps"):
        del bpy.types.Scene.sketch_snaps
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
    if failures:
        raise RuntimeError("Se conservaron los datos CAD por seguridad. " + ", ".join(failures))
