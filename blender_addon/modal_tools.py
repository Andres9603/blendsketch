"""API compatible con los operadores y auxiliares de las versiones anteriores.

Las implementaciones viven en operators/. Los módulos internos se importan
entre sí por nombre para que el registro no cree dependencias circulares.
"""
from .hierarchy import KERNEL
from .viewport_overlay import OVERLAY_STATE
from .operators.input import (
    NAVIGATION_EVENTS,
    DIGIT_KEY_MAP,
    SCALE_UNIT_KEY_MAP,
    _parse_simple_or_mixed_fraction,
    has_explicit_vcb_unit,
    parse_vcb_length_meters,
    signed_vcb_length,
    signed_vcb_angle_rad,
    drawing_length,
    rectangle_lengths,
    rectangle_character,
    vcb_length_char_from_event,
    parse_vcb_angle_or_slope_rad,
    parse_scale_or_length_vcb,
    _axis_code_from_key_event,
)
from .operators.snap import (
    _mat4_to_cols_array,
    build_snap_mask,
    _LAST_LMB_CLICK,
    _HOVER_REF_PINS,
    _HOVER_DWELL_STATE,
    compute_direction_lock_from_state,
    register_hover_pin,
    clear_hover_pins,
    _update_hover_pins_from_snap,
    _collect_scene_snap_instances,
    drawing_face,
    solve_drawing_snap,
    solve_viewport_snap,
    pick_viewport_face,
    check_and_consume_double_click,
    intersect_ray_plane,
    closest_param_on_line_from_mouse,
    build_face_highlight_batches,
    update_overlay_from_snap,
    _find_editable_sketch_targets,
    _pick_level_child_group,
    _remove_if_newly_created_empty,
    _raycast_scene_sketch_object,
)
from .operators.selection import (
    _SELECT_CLICK_STATE,
    _sel_mode_from_modifiers,
    SKETCH_OT_select,
    SKETCH_OT_delete_selected,
    SKETCH_OT_delete_roots,
    _deletion_tree,
    _eraser_mode_and_color,
    _pick_eraser_at_px,
    build_eraser_hover_preview,
    SKETCH_OT_eraser,
    SKETCH_OT_select_action,
)
from .operators.extrude import (
    _multi_push_pull_local_params,
    SKETCH_OT_push_pull,
    _MULTI_PP_CURSOR_KEYS,
    _MULTI_PP_COLORS,
    build_multi_push_pull_hover_batches,
    SKETCH_OT_multi_push_pull,
)
from .operators.offset import _offset_plane_scale, find_active_selection_offset_target, SKETCH_OT_offset_face
from .operators.groups import (
    _SKETCH_CLIPBOARD,
    _selected_group_members,
    SKETCH_OT_context_dblclick,
    SKETCH_OT_enter_selected_group,
    SKETCH_OT_explode_group,
    SKETCH_OT_exit_context,
    SKETCH_OT_new_empty_group,
    SKETCH_OT_make_group,
    SKETCH_OT_make_unique,
    _snapshot_group_tree_for_clipboard,
    _instantiate_clipboard_group_tree,
    SKETCH_OT_clipboard_action,
    SKETCH_OT_toggle_lock_group,
    SKETCH_OT_visibility_action,
    SKETCH_OT_make_component,
    SKETCH_OT_place_component_instance,
)
from .operators.follow import (
    find_active_follow_me_path_target,
    build_follow_me_hover_batches,
    SKETCH_OT_follow_me,
)
from .operators.drawing import (
    SKETCH_OT_draw_line,
    SKETCH_OT_draw_rectangle,
    SKETCH_OT_draw_rotated_rectangle,
    SKETCH_OT_draw_freehand,
)
from .operators.curves import (
    arc_measure, arc_input_preview, arc_segment_command,
    SKETCH_OT_draw_arc,
    SKETCH_OT_draw_circle,
    SKETCH_OT_draw_arc_center,
    SKETCH_OT_draw_arc_3pt,
)
from .operators.transform import (
    _array_char,
    is_array_input,
    parse_array_expression,
    parse_rotate_char,
    generate_array_instances,
    SKETCH_OT_move_array,
    SKETCH_OT_rotate_array,
)
from .operators.guides import (
    SKETCH_OT_clear_guides,
    SKETCH_OT_tape_measure,
    rescale_sketch_group_hierarchy,
    SKETCH_OT_resize_group_by_tape,
    SKETCH_OT_reset_axes,
    SKETCH_OT_set_axes,
    SKETCH_OT_protractor_guide,
)
from .operators.scale import (
    measure_scale_target_spans,
    matrix_has_shear,
    scale_world_matrix_3x3,
    scale_local_linear_cols,
    tag_all_view3d_redraw,
    SKETCH_OT_scale_selection,
    resolve_scale_cage_target,
    enumerate_scale_cage_grips,
    build_local_aabb_wire_pairs_world,
    pick_scale_cage_grip,
    build_scale_cage_hover_overlay,
    SKETCH_OT_scale_cage,
)
from .operators.solids import (
    get_selected_level_groups,
    get_group_solid_summary,
    apply_live_soften_from_settings,
    SKETCH_OT_soften_by_angle,
    SKETCH_OT_intersect_faces,
    SKETCH_OT_solid_boolean,
)
from .operators.paint import (
    build_paint_hover_batches,
    SKETCH_OT_select_paint_preset,
    SKETCH_OT_create_paint_material,
    SKETCH_OT_paint_bucket,
)
from .operators.sections import (
    _compute_section_preview_frame,
    build_section_hover_batches,
    create_section_plane_object,
    SKETCH_OT_place_section_plane,
    _find_target_section_plane,
    SKETCH_OT_section_action,
    SKETCH_OT_create_group_from_slice,
)
from .operators.dimensions import SKETCH_OT_clear_dimensions, SKETCH_OT_add_dimension
from .operators.flip import (
    _FLIP_TOOL_STATE,
    _build_orthonormal_flip_frame,
    resolve_flip_assembly,
    _sync_flip_state_signature,
    _compute_flip_half_extents,
    _flip_plane_quad_in_frame,
    _pick_flip_plane_in_frame,
    _build_3d_double_arrow_lines,
    _render_flip_planes_batches,
    build_flip_planes_hover_overlay,
    _apply_world_plane_reflection_to_group,
    SKETCH_OT_flip_planes,
    SKETCH_OT_flip_modifier,
)
from .operators.editing import (
    SKETCH_OT_divide_edge,
    SKETCH_OT_reverse_faces,
    SKETCH_OT_orient_faces,
    SKETCH_OT_soften_edges,
    SKETCH_OT_flip_along,
    VIEW3D_MT_blendsketch_context,
    SKETCH_OT_context_menu,
    SKETCH_OT_curve_action,
)


def __getattr__(name):
    # Los escalares reasignados deben leerse en el módulo que los actualiza.
    if name == "_LAST_PUSH_PULL_DIST":
        from .operators import extrude
        return extrude._LAST_PUSH_PULL_DIST
    if name == "_LAST_OFFSET_DIST":
        from .operators import offset
        return offset._LAST_OFFSET_DIST
    if name == "_LAST_TOUCHED_EDGE_DIR":
        from .operators import snap
        return snap._LAST_TOUCHED_EDGE_DIR
    raise AttributeError(name)
