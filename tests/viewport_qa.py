"""Prueba de integración con el bucle de eventos de Blender. Usar solo en el perfil temporal de QA."""
import os
from pathlib import Path
from types import SimpleNamespace
import traceback

import bpy

from bl_ext.user_default.sketch_mode_core import hierarchy as h, viewport_overlay as overlay

PROFILE = Path(os.environ["BLENDER_USER_RESOURCES"]).resolve()
assert (PROFILE / ".blendsketch-qa").is_file()
assert Path(h.__file__).resolve().is_relative_to(PROFILE)
assert not bpy.app.background and not bpy.data.filepath
ctx = bpy.context
kernel = h.KERNEL
window = ctx.window_manager.windows[0]
area = next(a for a in window.screen.areas if a.type == 'VIEW_3D')
region = next(r for r in area.regions if r.type == 'WINDOW')


def event(kind, value, **mods):
    return window.event_simulate(type=kind, value=value, x=region.x + region.width // 2,
                                 y=region.y + region.height // 2, **mods)


def key(name, **mods):
    event(name, "PRESS", **mods)
    event(name, "RELEASE", **mods)


def exercise_gpu_cursors():
    # Llamadas reales con contexto GPU en la región de dibujo del Viewport.
    rendered = set()

    def draw():
        if ctx.area != area or rendered:
            return
        for i, name in enumerate(overlay.TOOL_ID_TO_CURSOR_KEY):
            xy = (40 + i % 6 * 48, 40 + i // 6 * 48)
            overlay.draw_sketch_workspace_tool_cursor(ctx, SimpleNamespace(idname=name), xy)
            rendered.add(name)

    handle = bpy.types.SpaceView3D.draw_handler_add(draw, (), "WINDOW", "POST_PIXEL")
    try:
        for _ in range(10):
            area.tag_redraw()
            yield
            if rendered:
                break
        assert len(rendered) == 28, rendered
        print("GPU icons", len(rendered), flush=True)
    finally:
        bpy.types.SpaceView3D.draw_handler_remove(handle, "WINDOW")


def run():
    bpy.data.objects['Cube'].hide_set(True)
    obj, cid = h.get_or_create_sketch_object(ctx)
    kernel.add_polyline(cid, [[-2,-2,0],[2,-2,0],[2,2,0],[-2,2,0]], True)
    h.sync_rust_to_blender_mesh(obj, cid)
    event("MOUSEMOVE", "NOTHING")
    yield
    yield from exercise_gpu_cursors()
    assert "Sketch_Ladrillo" not in bpy.data.materials
    for name, mods, tool in (
        ("S", {"alt": True}, "follow_me"),
        ("M", {"shift": True}, "flip"),
        ("K", {}, "paint"),
        ("M", {"shift": True}, "flip"),
        ("S", {"alt": True, "shift": True}, "section"),
        ("D", {"alt": True, "shift": True}, "dimension"),
        ("E", {"alt": True}, "push_pull_normals"),
        ("M", {"shift": True}, "flip"),
        ("S", {"alt": True}, "follow_me"),
        ("SPACE", {}, "select"),
    ):
        key(name, **mods)
        yield
        if name == "E" and mods.get("alt"):
            # Select the top pie sector (Por Normales) using Blender's menu navigation.
            key("EIGHT")
            yield
        current = h.get_current_view3d_tool_id(ctx)
        print("KEY", name, mods, "=>", current, flush=True)
        assert current == f"sketch_mode.{tool}_tool", (name, mods, current)
        assert h.get_editing_context_object(ctx) == obj
        if tool == "flip":
            key("LEFT_CTRL")
            yield
            assert overlay.OVERLAY_STATE.cursor_badge == "+", overlay.OVERLAY_STATE.cursor_badge
            key("LEFT_CTRL")
            yield
            assert overlay.OVERLAY_STATE.cursor_badge != "+"
        if tool == "paint":
            assert "Sketch_Ladrillo" not in bpy.data.materials
            key("LEFTMOUSE")
            yield
            assert kernel.get_face_material(cid, 1) == 1
            assert obj.data.materials[1].name == "Sketch_Ladrillo"
            key("LEFTMOUSE", alt=True)
            yield
            assert ctx.scene.sketch_snaps.active_paint_material == obj.data.materials[1]
            print("PAINT + SAMPLE OK", flush=True)
        if tool == "push_pull_normals":
            key("LEFTMOUSE")
            yield
            for mode in ("INDIVIDUAL", "VECTOR", "NORMALS"):
                key("TAB")
                yield
                assert overlay.OVERLAY_STATE.modal_active
                assert overlay.OVERLAY_STATE.cursor_tool_key == "PUSH_PULL_" + mode
            key("ESC")
            yield
            assert not overlay.OVERLAY_STATE.modal_active
            assert kernel.context_stats(cid) == (4, 4, 1)
            print("PUSH/PULL TAB + ESC OK", flush=True)
    kernel.select_at_click(cid, "EDGE", 1, 1, False)
    assert kernel.selection_counts(cid) == (0, 1)
    for _ in range(3):
        key("D", shift=True)
        yield
        assert overlay.OVERLAY_STATE.modal_active
        key("ESC")
        yield
        assert not overlay.OVERLAY_STATE.modal_active
        assert kernel.context_stats(cid) == (4, 4, 1)
    key("D", shift=True)
    yield
    assert overlay.OVERLAY_STATE.modal_active
    key("THREE")
    yield
    key("RET")
    yield
    print("DIVIDE", kernel.context_stats(cid), flush=True)
    assert kernel.context_stats(cid) == (6, 6, 1)
    assert not overlay.OVERLAY_STATE.modal_active
    kernel.select_at_click(cid, "FACE", 1, 1, False)
    assert kernel.selection_counts(cid)[0] == 1
    key("G", alt=True)
    yield
    components = h.list_scene_component_definitions()
    print("COMPONENT", components, flush=True)
    assert len(components) == 1 and components[0][1].parent == obj
    assert h.get_editing_context_object(ctx) == obj
    key("ESC")
    yield
    assert h.get_editing_context_object(ctx) is None
    assert not bpy.ops.sketch_mode.shortcut_action.poll()
    assert not h.get_current_view3d_tool_id(ctx).startswith("sketch_mode.")
    before = len(bpy.data.objects)
    key("D", alt=True)
    yield
    duplicate = ctx.active_object
    assert len(bpy.data.objects) == before + 1 and duplicate != obj and duplicate.data == obj.data
    print("NATIVE Alt+D OK", flush=True)
    key("RET")
    yield
    obj, cid = h.get_or_create_sketch_object(ctx)
    kernel.add_polyline(cid, [[0,0,0],[2,0,0],[2,2,0],[0,2,0]], True)
    kernel.push_pull(cid, 1, 2.)
    kernel.add_dimension(cid, [0,0,0], [2,0,0], [0,-.5,0])
    h.sync_rust_to_blender_mesh(obj, cid)
    ctx.scene.sketch_snaps.inspect_normals = True
    bpy.ops.sketch_mode.edit_dimension(action="EDIT", index=0, text="Ancho <>", unit="cm", decimals=0, offset=(0,-.5,0))
    kernel.restore_selection_snapshot(cid, list(set(kernel.export_mesh(cid)[5])), [])
    area.spaces.active.show_region_ui = True
    yield
    sidebar = next(r for r in area.regions if r.type == 'UI')
    sidebar.active_panel_category = "BlendSketch"
    area.tag_redraw()
    yield
    yield
    assert sidebar.active_panel_category == "BlendSketch"
    assert any(label[1] == "Ancho 200 cm" for label in overlay._FRAME_DIMENSION_LABELS)
    kernel.restore_selection_snapshot(cid, [], [1])
    area.tag_redraw()
    yield
    before = bytes(kernel.serialize_context(cid))
    for confirm in (False, True):
        assert bpy.ops.sketch_mode.bevel_edges("INVOKE_DEFAULT") == {"RUNNING_MODAL"}
        yield
        for name in ("FOUR", "S", "ONE", "ZERO", "C", "M"):
            key(name)
            yield
        assert len(overlay.OVERLAY_STATE.extra_3d_batches[0][0]) == 26
        key("RET" if confirm else "ESC")
        yield
        assert not overlay.OVERLAY_STATE.modal_active
        if not confirm:
            assert bytes(kernel.serialize_context(cid)) == before
    solid, vol, _ = kernel.solid_info(cid)
    assert solid and 7.99 < vol < 8 and kernel.context_stats(cid)[2] == 10, vol
    print("ENTITY INFO + NORMALS + DIM + VCB 4s 10cm ESC/ENTER OK", flush=True)


    ctx.scene.sketch_snaps.inspect_normals = False
    assert bpy.ops.sketch_mode.text_3d(text="B8", origin=(0,0,2.1)) == {"FINISHED"}
    assert bpy.ops.sketch_mode.leader("INVOKE_DEFAULT", text="Referencia") == {"RUNNING_MODAL"}
    key("ESC")
    yield
    assert not overlay.OVERLAY_STATE.modal_active and not obj.data.get("sketch_leaders")
    assert bpy.ops.sketch_mode.leader("INVOKE_DEFAULT", text="Referencia") == {"RUNNING_MODAL"}
    key("LEFTMOUSE")
    yield
    for kind, value in [("MOUSEMOVE", "NOTHING"), ("LEFTMOUSE", "PRESS"), ("LEFTMOUSE", "RELEASE")]:
        window.event_simulate(type=kind, value=value, x=region.x + region.width//2 - 120, y=region.y + region.height//2 + 100)
    yield
    area.tag_redraw()
    yield
    assert not overlay.OVERLAY_STATE.modal_active
    assert any(label[1] == "Referencia" for label in overlay._FRAME_DIMENSION_LABELS)
    rv = area.spaces.active.region_3d
    start = rv.view_distance
    ctx.scene.sketch_snaps.cad_style = 'PROFILE'
    assert bpy.ops.sketch_mode.page(title="Presentación") == {"FINISHED"}
    area.tag_redraw()
    yield
    rv.view_distance = start * 1.25
    ctx.scene.sketch_snaps.cad_style = 'XRAY'
    area.tag_redraw()
    yield
    assert bpy.ops.sketch_mode.page(action='SHOW', index=0) == {"FINISHED"}
    yield
    assert abs(rv.view_distance - start) < 1e-4 and ctx.scene.sketch_snaps.cad_style == 'PROFILE'
    print("3D TEXT + LEADER ESC/CLICKS + GPU PROFILE/XRAY + PAGE OK", flush=True)


    # Real drag-and-release on a selected sub-group. Ctrl is toggled before the click.
    from bl_ext.user_default.sketch_mode_core.operators import flip
    from bpy_extras import view3d_utils
    from mathutils import Vector
    area.spaces.active.show_region_ui = False
    parent = h.get_editing_context_object(ctx)
    child_cid = kernel.create_context()
    kernel.add_polyline(child_cid, [[0,0,0],[1,0,0],[1,1,0],[0,1,0]], True)
    kernel.push_pull(child_cid, 1, 1.)
    child = h.create_sketch_group_object(ctx,"FlipGesture",child_cid,parent_obj=parent,local_offset=Vector((0,0,0)))
    kernel.clear_all_selections()
    for selection in list(ctx.selected_objects):
        selection.select_set(False)
    child.select_set(True)
    ctx.view_layer.objects.active = child
    area.tag_redraw()
    yield
    key("M", shift=True)
    yield
    mode, groups, _, _, _, frame, lo, hi, _ = flip.resolve_flip_assembly(ctx)
    assert mode == "GROUPS" and groups == [child]
    center = (lo + hi) * .5
    half = flip._compute_flip_half_extents(lo, hi)
    offsets = [0.,0.,0.]
    rv = area.spaces.active.region_3d
    # Keep the handle away from navigation widgets even on a short viewport.
    rv.view_location = frame @ center
    rv.view_distance = 7.
    area.tag_redraw()
    yield
    project = lambda p: view3d_utils.location_3d_to_region_2d(region, rv, frame @ p)
    c2 = project(center)
    chosen = None
    for ax in (0,1,2):
        axis = Vector(tuple(1. if j == ax else 0. for j in range(3)))
        d = project(center + axis*1.5) - c2
        if d.length < 20:
            continue
        for u,v in ((.45,.45),(-.45,.45),(.45,-.45),(-.45,-.45),(.25,0.),(0.,.25)):
            q = center.copy()
            others = [j for j in range(3) if j != ax]
            q[others[0]] += u*half[others[0]]
            q[others[1]] += v*half[others[1]]
            # Use the actual event pixel when two projected planes overlap.
            start = Vector(tuple(round(c) for c in project(q)))
            end = start + d
            if all(30 < pt.x < region.width-30 and 30 < pt.y < region.height-30 for pt in (start,end)):
                if flip._pick_flip_plane_in_frame(ctx, start.x, start.y, frame, center, half, offsets) == ax:
                    chosen = (ax,start,end)
                    break
        if chosen:
            break
    assert chosen is not None
    ax,start,end = chosen
    def gesture(kind,value,pt):
        window.event_simulate(type=kind,value=value,x=region.x+round(pt.x),y=region.y+round(pt.y))
    gesture("MOUSEMOVE","NOTHING",start)
    yield
    gesture("LEFT_CTRL","PRESS",start)
    gesture("LEFT_CTRL","RELEASE",start)
    yield
    assert overlay.OVERLAY_STATE.cursor_badge == "+"
    old_children = set(parent.children)
    old_blob = bytes(kernel.serialize_context(child_cid))
    gesture("LEFTMOUSE","PRESS",start)
    yield
    assert overlay.OVERLAY_STATE.modal_active
    gesture("MOUSEMOVE","NOTHING",end)
    yield
    assert abs(flip._FLIP_TOOL_STATE["custom_offsets"][ax]) > 1e-4, (ax, start, end, flip._FLIP_TOOL_STATE)
    gesture("LEFTMOUSE","RELEASE",end)
    yield
    assert not overlay.OVERLAY_STATE.modal_active
    assert len(set(parent.children)-old_children) == 1
    assert bytes(kernel.serialize_context(child_cid)) == old_blob
    print("FLIP CTRL + DRAG RELEASE COPY OK",flush=True)


    # I5: actual keyboard selection history, without explicit Python undo pushes between actions.
    h.exit_all_sketch_contexts(ctx)
    for o in list(ctx.view_layer.objects):
        if h.is_sketch_group(o):
            o.hide_set(True)
    redo_cid = kernel.create_context()
    kernel.add_polyline(redo_cid, [[-2,-2,0],[2,-2,0],[2,2,0],[-2,2,0]], True)
    redo_obj = h.create_sketch_group_object(ctx,"RedoViewport",redo_cid)
    h.enter_sketch_context(ctx,redo_obj)
    bpy.ops.view3d.view_axis(type='TOP')
    rv = area.spaces.active.region_3d
    rv.view_location = (0,0,0)
    rv.view_distance = 9.
    bpy.ops.ed.undo_push(message="Base Undo CAD")
    yield
    key("A",ctrl=True)
    yield
    assert kernel.selection_counts(redo_cid)[0] == 1
    key("T",ctrl=True)
    yield
    assert kernel.selection_counts(redo_cid) == (0,0)
    key("Z",ctrl=True)
    yield
    # Undo invalidates RNA data-block references; re-resolve by name.
    redo_obj = bpy.data.objects["RedoViewport"]
    redo_cid = h.ensure_sketch_context(redo_obj)
    assert h.get_editing_context_object(ctx) == redo_obj
    assert kernel.selection_counts(redo_cid)[0] == 1
    key("Z",ctrl=True,shift=True)
    yield
    redo_obj = bpy.data.objects["RedoViewport"]
    redo_cid = h.ensure_sketch_context(redo_obj)
    assert kernel.selection_counts(redo_cid) == (0,0)
    print("CAD CTRL+A/T UNDO REDO OK",flush=True)

    other_area = next(a for a in window.screen.areas if a.type == 'OUTLINER')
    with ctx.temp_override(area=other_area, region=next(r for r in other_area.regions if r.type == 'WINDOW')):
        assert not bpy.ops.sketch_mode.exit_context.poll()
        assert not bpy.ops.sketch_mode.select_action.poll()
    key("SPACE")
    yield
    key("LEFTMOUSE")
    yield
    assert kernel.selection_counts(redo_cid)[0] == 1
    key("ESC")
    yield
    assert h.get_editing_context_object(ctx) is None
    assert not bpy.ops.sketch_mode.select_action.poll()
    key("Z", ctrl=True)
    yield
    redo_obj = bpy.data.objects["RedoViewport"]
    assert h.get_editing_context_object(ctx) == redo_obj
    assert kernel.selection_counts(h.ensure_sketch_context(redo_obj))[0] == 1
    key("Z", ctrl=True)
    yield
    redo_obj = bpy.data.objects["RedoViewport"]
    assert kernel.selection_counts(h.ensure_sketch_context(redo_obj)) == (0, 0)
    print("CLICK + ESC + TWO UNDO OK", flush=True)

    # I6: operation from a picked face with no preselection, adjust native operator properties.
    key("E",alt=True)
    yield
    key("EIGHT")
    yield
    assert h.get_current_view3d_tool_id(ctx) == "sketch_mode.push_pull_normals_tool"
    key("LEFTMOUSE")
    yield
    assert overlay.OVERLAY_STATE.modal_active
    key("ONE")
    yield
    key("RET")
    yield
    assert not overlay.OVERLAY_STATE.modal_active
    redo_obj = bpy.data.objects["RedoViewport"]
    redo_cid = h.ensure_sketch_context(redo_obj)
    first = kernel.graph_bounds(redo_cid)
    assert abs(first[1][2]-first[0][2]-1.) < 1e-5, first
    op = ctx.window_manager.operators[-1]
    print("LAST OP",op.bl_idname,op.properties.distance,flush=True)
    assert op.bl_idname == "SKETCH_MODE_OT_multi_push_pull"
    # Open and close the genuine F9 popup before adjusting its operator properties.
    key("F9")
    yield
    key("ESC")
    yield
    op = ctx.window_manager.operators[-1]
    assert op.bl_idname == "SKETCH_MODE_OT_multi_push_pull"
    op.properties.distance = 2.
    op.properties.offset_even = False
    # Python normally suppresses undo pushes for nested calls. Request the same
    # undo recording that Blender enables for changes from its redo panel.
    assert bpy.ops.ed.undo_redo("EXEC_DEFAULT", True) == {'FINISHED'}
    yield
    redo_obj = bpy.data.objects["RedoViewport"]
    redo_cid = h.ensure_sketch_context(redo_obj)
    after = kernel.graph_bounds(redo_cid)
    assert abs(after[1][2]-after[0][2]-2.) < 1e-5, after
    assert ctx.window_manager.operators[-1].properties.offset_even == False
    # A second adjustment has the same Rust revision but must replace the result, not accumulate.
    op = ctx.window_manager.operators[-1]
    op.properties.distance = 3.
    op.properties.mode = "VECTOR"
    assert bpy.ops.ed.undo_redo("EXEC_DEFAULT", True) == {'FINISHED'}
    yield
    redo_obj = bpy.data.objects["RedoViewport"]
    redo_cid = h.ensure_sketch_context(redo_obj)
    final = kernel.graph_bounds(redo_cid)
    assert abs(final[1][2]-final[0][2]-3.) < 1e-5, final
    key("Z", ctrl=True)
    yield
    base = kernel.graph_bounds(h.ensure_sketch_context(bpy.data.objects["RedoViewport"]))
    assert abs(base[1][2]-base[0][2]) < 1e-5, base
    key("Z", ctrl=True, shift=True)
    yield
    redone = kernel.graph_bounds(h.ensure_sketch_context(bpy.data.objects["RedoViewport"]))
    assert redone == final, redone
    print("F9 REPEAT PICKED FACE + OFFSET EVEN + VECTOR + UNDO/REDO OK",flush=True)


    # I6b. Real modal entry, then Blender's own redo stack for each adjustment.
    key("SPACE")
    yield
    key("A", ctrl=True)
    yield

    def current_bounds():
        return kernel.graph_bounds(h.ensure_sketch_context(bpy.data.objects["RedoViewport"]))

    def adjust(name, **values):
        op = ctx.window_manager.operators[-1]
        assert op.bl_idname == "SKETCH_MODE_OT_" + name, op.bl_idname
        assert op.properties.operation_source
        for prop, value in values.items():
            setattr(op.properties, prop, value)
        assert bpy.ops.ed.undo_redo("EXEC_DEFAULT", True) == {'FINISHED'}

    key("G")
    yield
    assert overlay.OVERLAY_STATE.modal_active
    key("X")
    yield
    window.event_simulate(type="MOUSEMOVE", value="NOTHING",
                          x=region.x + region.width//2 + 120, y=region.y + region.height//2)
    yield
    key("ONE")
    key("RET")
    yield
    assert not overlay.OVERLAY_STATE.modal_active
    key("F9")
    yield
    key("ESC")
    yield
    for delta in (2., 3.):
        adjust("move_array", displacement=(delta,0,0))
        yield
        assert abs(current_bounds()[0][0]-final[0][0]-delta) < 1e-5, current_bounds()
    for mode, count, end in [('MUL', 2, 24.), ('DIV', 3, 12.)]:
        adjust("move_array", displacement=(12,0,0), copy_mode=True, array_count=count, array_mode=mode)
        yield
        actual = current_bounds()
        assert abs(actual[1][0]-final[1][0]-end) < 1e-5 and abs(actual[0][0]-final[0][0]) < 1e-5, actual
    key("Z",ctrl=True)
    yield
    assert current_bounds() == final, current_bounds()
    print("F9 MOVE + MULTIPLY + DIVIDE + UNDO OK", flush=True)
    key("R")
    yield
    key("Z")
    key("NINE")
    key("ZERO")
    key("RET")
    yield
    adjust("rotate_array", pivot=(5,0,0), rotation_axis=(0,0,1), angle=3.14159265)
    yield
    assert abs(current_bounds()[0][0]-8.) < 1e-5, current_bounds()
    key("Z",ctrl=True)
    yield
    assert current_bounds() == final
    key("S")
    yield
    key("X")
    key("TWO")
    key("RET")
    yield
    assert abs(current_bounds()[1][0]-4.) < 1e-5, current_bounds()
    adjust("scale_selection", factor=3.)
    yield
    assert abs(current_bounds()[1][0]-6.) < 1e-5, current_bounds()
    key("Z",ctrl=True)
    yield
    assert current_bounds() == final
    key("Z",ctrl=True,shift=True)
    yield
    assert abs(current_bounds()[1][0]-6.) < 1e-5, current_bounds()
    print("F9 ROTATE PIVOT + SCALE X + UNDO/REDO OK", flush=True)


    # A closed child may never have been opened. Its mesh and parent must survive redo.
    parent = bpy.data.objects["RedoViewport"]
    kernel.clear_all_selections()
    child_cid = kernel.create_context()
    kernel.add_polyline(child_cid, [[0,0,0],[1,0,0],[1,1,0],[0,1,0]], True)
    child = h.create_sketch_group_object(ctx, "F9Child", child_cid, parent_obj=parent)
    for item in list(ctx.selected_objects):
        item.select_set(False)
    child.select_set(True)
    ctx.view_layer.objects.active = child
    h.save_edit_history(ctx)
    bpy.ops.ed.undo_push(message="Subgrupo para serie")
    yield
    key("G")
    yield
    key("C")
    key("X")
    yield
    window.event_simulate(type="MOUSEMOVE", value="NOTHING",
                          x=region.x + region.width//2 + 220, y=region.y + region.height//2)
    yield
    key("TWO")
    key("RET")
    yield
    key("RET")
    yield
    assert not overlay.OVERLAY_STATE.modal_active
    assert len(bpy.data.objects["RedoViewport"].children) == 2
    for mode, count, step in [("MUL", 3, 6.), ("DIV", 2, 3.)]:
        adjust("move_array", displacement=(6,0,0), array_count=count, array_mode=mode)
        yield
        original = bpy.data.objects["F9Child"]
        copies = sorted(original.parent.children, key=lambda o:o.matrix_world.translation.x)
        assert len(copies) == count+1, len(copies)
        for i, item in enumerate(copies):
            assert (item.data == original.data) == (i == 0)
            assert abs(item.matrix_world.translation.x - original.matrix_world.translation.x - i*step) < 1e-5
    key("Z", ctrl=True)
    yield
    assert len(bpy.data.objects["RedoViewport"].children) == 1
    print("F9 INDEPENDENT CHILD ARRAY + UNDO OK", flush=True)


    # I6c. Create a circle with the toolbar, adjust twice, then undo and redo once.
    h.exit_all_sketch_contexts(ctx)
    for item in list(ctx.view_layer.objects):
        if h.is_sketch_group(item):
            item.hide_set(True)
    group = h.create_sketch_group_object(ctx, "CurveViewport", kernel.create_context())
    h.enter_sketch_context(ctx, group)
    ctx.scene.sketch_snaps.circle_segments = 12
    bpy.ops.ed.undo_push(message="Grupo de curvas")
    event("MOUSEMOVE", "NOTHING")
    yield
    key("C")
    yield
    assert h.get_current_view3d_tool_id(ctx) == "sketch_mode.circle_tool"
    key("LEFTMOUSE")
    yield
    assert overlay.OVERLAY_STATE.modal_active
    key("ONE")
    key("RET")
    yield
    assert not overlay.OVERLAY_STATE.modal_active
    assert len(group.data.vertices) == 12
    key("F9")
    yield
    key("ESC")
    yield
    for radius, segments in ((2.,24),(3.,16)):
        adjust("draw_circle", radius=radius, segments=segments)
        yield
        group = bpy.data.objects["CurveViewport"]
        assert len(group.data.vertices) == segments
        lo, hi = kernel.graph_bounds(h.ensure_sketch_context(group))
        assert abs(hi[0]-lo[0]-2*radius)<1e-4, (lo,hi)
    key("Z", ctrl=True)
    yield
    assert not bpy.data.objects["CurveViewport"].data.vertices
    key("Z", ctrl=True, shift=True)
    yield
    assert len(bpy.data.objects["CurveViewport"].data.vertices)==16
    print("F9 CIRCLE 1/2/3 m + 12/24/16 + UNDO/REDO OK", flush=True)


steps = run()


def tick():
    try:
        with ctx.temp_override(window=window, area=area, region=region):
            next(steps)
        return 0.25
    except StopIteration:
        print("BLENDSKETCH VIEWPORT PASS", flush=True)
    except Exception:
        traceback.print_exc()
        print("BLENDSKETCH VIEWPORT FAIL", flush=True)
    bpy.ops.wm.quit_blender()
    return None


bpy.app.timers.register(tick, first_interval=1.0)
