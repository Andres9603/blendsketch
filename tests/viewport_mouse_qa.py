"""Exercise native F9 widgets and cage handles via window-local Blender events."""
import os
from pathlib import Path
import traceback

import bpy
from bpy_extras.view3d_utils import location_3d_to_region_2d
from mathutils import Vector
from bl_ext.user_default.sketch_mode_core import hierarchy as h, viewport_overlay as overlay
from bl_ext.user_default.sketch_mode_core.operators import scale

profile = Path(os.environ["BLENDER_USER_RESOURCES"]).resolve()
assert (profile / ".blendsketch-qa").is_file()
assert Path(h.__file__).resolve().is_relative_to(profile)
assert not bpy.app.background and not bpy.data.filepath
ctx = bpy.context
kernel = h.KERNEL
window = ctx.window_manager.windows[0]
area = next(a for a in window.screen.areas if a.type == 'VIEW_3D')
region = next(r for r in area.regions if r.type == 'WINDOW')


def event(kind, value, xy, **mods):
    window.event_simulate(type=kind, value=value, x=round(xy[0]), y=round(xy[1]), **mods)


def key(kind, xy, **mods):
    event(kind, "PRESS", xy, **mods)
    mods.pop("unicode", None)
    event(kind, "RELEASE", xy, **mods)


def move(xy):
    event("MOUSEMOVE", "NOTHING", xy)


def run():
    bpy.data.objects["Cube"].hide_set(True)
    group = h.create_sketch_group_object(ctx, "MouseCircle", kernel.create_context())
    h.enter_sketch_context(ctx, group)
    ctx.scene.sketch_snaps.circle_segments = 12
    ctx.preferences.view.smooth_view = 0
    bpy.ops.view3d.view_axis(type='TOP')
    rv = area.spaces.active.region_3d
    rv.view_location = (0,0,0)
    rv.view_distance = 10.
    area.tag_redraw()
    yield
    yield
    center = (region.x + region.width//2, region.y + region.height//2)
    bpy.ops.ed.undo_push(message="Mouse base")
    move(center)
    yield
    key("C", center)
    yield
    key("LEFTMOUSE", center)
    yield
    assert overlay.OVERLAY_STATE.modal_active
    key("ONE", center)
    key("RET", center)
    yield
    assert len(group.data.vertices) == 12
    key("F9", center)
    yield
    ui = ctx.preferences.system.ui_scale
    def edit(row, digits):
        # Popup starts at the last event position. Offsets use Blender UI units.
        pt = (center[0] + 205*ui, center[1] - (46 + row*21.5)*ui)
        move(pt)
        yield
        key("LEFTMOUSE", pt)
        yield
        key("A", pt, ctrl=True)
        for digit in str(digits):
            key(("ZERO","ONE","TWO","THREE","FOUR","FIVE","SIX","SEVEN","EIGHT","NINE")[int(digit)], pt, unicode=digit)
        key("RET", pt)
        yield
        yield
    for radius, sides in ((2,24), (3,16)):
        yield from edit(0, radius)
        obj = bpy.data.objects["MouseCircle"]
        print("Radius",ctx.window_manager.operators[-1].properties.radius, flush=True)
        assert abs(ctx.window_manager.operators[-1].properties.radius - radius) < 1e-5
        yield from edit(1, sides)
        obj = bpy.data.objects["MouseCircle"]
        assert len(obj.data.vertices) == sides, len(obj.data.vertices)
        origin = sum((v.co for v in obj.data.vertices), Vector()) / sides
        assert all(abs((v.co-origin).length - radius) < 1e-5 for v in obj.data.vertices)
    key("ESC", center)
    yield
    key("Z", center, ctrl=True)
    yield
    assert not bpy.data.objects["MouseCircle"].data.vertices
    key("Z", center, ctrl=True, shift=True)
    yield
    assert len(bpy.data.objects["MouseCircle"].data.vertices) == 16
    print("F9 MOUSE CIRCLE OK", flush=True)

    # A closed subgroup in a rotated parent. Drag a face grip along local X.
    h.exit_all_sketch_contexts(ctx)
    bpy.data.objects["MouseCircle"].hide_set(True)
    parent = h.create_sketch_group_object(ctx, "MouseParent", kernel.create_context())
    parent.rotation_euler.z = .38
    h.enter_sketch_context(ctx, parent)
    cid = kernel.create_context()
    kernel.add_polyline(cid, [[-1,-1,0],[1,-1,0],[1,1,0],[-1,1,0]], True)
    kernel.push_pull(cid, 1, 2.)
    child = h.create_sketch_group_object(ctx, "MouseChild", cid, parent_obj=parent)
    kernel.clear_all_selections()
    for item in list(ctx.selected_objects):
        item.select_set(False)
    child.select_set(True)
    ctx.view_layer.objects.active = child
    h.save_edit_history(ctx)
    ctx.view_layer.update()
    rv.view_rotation = (Vector((0,0,0)) - Vector((5,-6,5))).to_track_quat('-Z','Y')
    rv.view_location = child.matrix_world @ Vector((0,0,1))
    rv.view_distance = 9.
    area.tag_redraw()
    bpy.ops.ed.undo_push(message="Cage base")
    yield
    move(center)
    key("S", center, shift=True)
    yield
    assert h.get_current_view3d_tool_id(ctx) == "sketch_mode.scale_tool"
    target, _, element, _, lo, hi = scale.resolve_scale_cage_target(ctx)
    assert target == child and not element
    frame = child.matrix_world.copy()
    grip = dict(scale.enumerate_scale_cage_grips(lo, hi))[1,0,0]
    def project(point):
        p = location_3d_to_region_2d(region, rv, frame @ point)
        return region.x + p.x, region.y + p.y
    start = project(grip)
    end = project(grip + Vector((1.5,0,0)))
    for cancel in (True, False):
        move(start)
        yield
        event("LEFTMOUSE", "PRESS", start)
        yield
        assert overlay.OVERLAY_STATE.modal_active
        move(end)
        yield
        if cancel:
            key("ESC", end)
        event("LEFTMOUSE", "RELEASE", end)
        yield
        assert not overlay.OVERLAY_STATE.modal_active
        delta = frame.inverted() @ bpy.data.objects["MouseChild"].matrix_world
        if cancel:
            assert max(abs(delta[i][j]-float(i==j)) for i in range(4) for j in range(4)) < 1e-5
        else:
            assert delta[0][0] > 1.1, delta
            assert abs(delta[1][1]-1) < 1e-5 and abs(delta[2][2]-1) < 1e-5
            assert (delta @ Vector((-1,0,1)) - Vector((-1,0,1))).length < 1e-5
    print("CAGE DRAG + CANCEL + LOCAL AXIS OK", flush=True)
    move(center)
    yield
    key("F9", center)
    yield
    yield from edit(0, 2)
    delta = frame.inverted() @ bpy.data.objects["MouseChild"].matrix_world
    assert abs(delta[0][0]-2) < 1e-5, delta
    key("ESC", center)
    yield
    key("Z", center, ctrl=True)
    yield
    delta = frame.inverted() @ bpy.data.objects["MouseChild"].matrix_world
    assert abs(delta[0][0]-1) < 1e-5, delta
    key("Z", center, ctrl=True, shift=True)
    yield
    delta = frame.inverted() @ bpy.data.objects["MouseChild"].matrix_world
    assert abs(delta[0][0]-2) < 1e-5, delta
    print("F9 MOUSE CAGE + UNDO/REDO OK", flush=True)


    # Return to the original cage, then scale all axes about its center.
    key("Z", center, ctrl=True)
    yield
    child = bpy.data.objects["MouseChild"]
    assert h.get_current_view3d_tool_id(ctx) == "sketch_mode.scale_tool"
    corner = Vector((1,1,2))
    pivot = Vector((0,0,1))
    start = project(corner)
    end = project(pivot + (corner-pivot)*1.6)
    move(start)
    yield
    event("LEFTMOUSE", "PRESS", start, ctrl=True)
    yield
    assert overlay.OVERLAY_STATE.modal_active
    move(end)
    yield
    event("LEFTMOUSE", "RELEASE", end)
    yield
    assert not overlay.OVERLAY_STATE.modal_active
    delta = frame.inverted() @ bpy.data.objects["MouseChild"].matrix_world
    assert delta[0][0] > 1.1 and (delta @ pivot - pivot).length < 1e-5, delta
    assert all(abs(delta[i][i]-delta[0][0]) < 1e-5 for i in range(3)), delta
    move(center)
    yield
    key("F9", center)
    yield
    yield from edit(0, 2)
    delta = frame.inverted() @ bpy.data.objects["MouseChild"].matrix_world
    for v in bpy.data.objects["MouseChild"].data.vertices:
        assert (delta @ v.co - (pivot + (v.co-pivot)*2)).length < 1e-5, delta
    key("ESC", center)
    yield
    print("CAGE CORNER + CTRL CENTER + F9 OK", flush=True)

    # Start the remaining operations through Blender, then edit the real popup.
    from bl_ext.user_default.sketch_mode_core.curve_history import source

    def fresh(name):
        h.exit_all_sketch_contexts(ctx)
        obj = h.create_sketch_group_object(ctx, name, kernel.create_context())
        h.enter_sketch_context(ctx, obj)
        return obj, h.ensure_sketch_context(obj)

    def open_popup():
        move(center)
        yield
        key("F9", center)
        yield

    for mode in ("draw_arc", "draw_arc_3pt"):
        obj, cid = fresh(mode)
        token = source(obj, cid, kind="chord", start=[-1,0,0], end=[1,0,0],
                       via=[0,1,0], center=[0,0,0])
        bpy.ops.ed.undo_push(message=mode)
        op = getattr(bpy.ops.sketch_mode, mode)
        assert op("EXEC_DEFAULT", True, operation_source=token, radius=1, segments=8) == {'FINISHED'}
        yield
        yield from open_popup()
        yield from edit(0, 2)
        yield from edit(1, 16)
        obj = bpy.data.objects[mode]
        verts = [v.co.copy() for v in obj.data.vertices]
        assert len(verts) == 17, len(verts)
        assert Vector((-1,0,0)) in verts and Vector((1,0,0)) in verts
        assert abs(max(v.y for v in verts) - (2-3**.5)) < 1e-5
        key("ESC", center)
        yield
        print("F9 MOUSE ARC OK", mode, flush=True)

    # J4/J5. Use actual tool events before the independent F9 regression below.
    obj, cid = fresh("InteractiveBevel")
    kernel.add_polyline(cid, [[0,0,0],[2,0,0],[2,1,0],[0,1,0]], True)
    kernel.push_pull(cid, 1, 1.)
    kernel.recalculate_normals(cid)
    kernel.select_all(cid, True)
    faces, edges = kernel.get_selection_snapshot(cid)
    kernel.reverse_faces(cid, faces[:2])
    kernel.restore_selection_snapshot(cid, faces[:1], [], [])
    h.sync_rust_to_blender_mesh(obj, cid)
    bpy.ops.ed.undo_push(message="Normals base")
    move(center)
    yield
    key("N", center, shift=True)
    yield
    assert kernel.get_selection_snapshot(cid)[0] == faces[:1]
    assert kernel.recalculate_normals(cid)[0] == 0
    kernel.restore_selection_snapshot(cid, [], edges[:1], [])
    h.save_edit_history(ctx)
    bpy.ops.ed.undo_push(message="Bevel preview")
    assert h.set_view3d_tool_safe(ctx, "sketch_mode.bevel_tool")
    yield
    before = bytes(kernel.serialize_context(cid))
    key("LEFTMOUSE", center)
    yield
    state = overlay.OVERLAY_STATE
    assert state.modal_active and state.extra_3d_batches
    first = state.extra_3d_batches[0][0]
    move((center[0] + 8, center[1]))
    yield
    assert state.extra_3d_batches[0][0] != first
    key("WHEELUPMOUSE", center)
    yield
    assert len(state.extra_3d_batches[0][0]) > len(first)
    key("WHEELDOWNMOUSE", center)
    yield
    assert len(state.extra_3d_batches[0][0]) == len(first)
    key("ESC", center)
    yield
    assert not state.modal_active and bytes(kernel.serialize_context(cid)) == before
    key("LEFTMOUSE", center)
    yield
    for button in ("TWO", "C", "M", "TAB", "SIX", "FIVE", "RET"):
        key(button, center)
    yield
    assert state.modal_active and state.measure_error and not state.extra_3d_batches
    assert bytes(kernel.serialize_context(cid)) == before
    key("BACK_SPACE", center)
    yield
    assert state.measurement[0] == "Segmentos" and len(state.extra_3d_batches[0][0]) == 38
    key("WHEELUPMOUSE", center)
    yield
    assert len(state.extra_3d_batches[0][0]) == 44
    key("ESC", center)
    yield
    assert bytes(kernel.serialize_context(cid)) == before
    key("LEFTMOUSE", center)
    yield
    for button in ("TWO", "C", "M", "TAB", "SIX"):
        key(button, center)
    yield
    assert state.measurement[0] == "Segmentos" and len(state.extra_3d_batches[0][0]) == 38
    key("TAB", center, shift=True)
    yield
    assert state.measurement[0] == "Radio" and "0.02" in state.measurement[1]
    for button in ("THREE", "C", "M", "RET"):
        key(button, center)
    yield
    assert not state.modal_active and kernel.context_stats(cid)[2] == 12
    assert abs(ctx.window_manager.operators[-1].properties.size - .03) < 1e-6
    assert ctx.window_manager.operators[-1].properties.segments == 6
    print("PASS L2 2cm Tab 6 Shift+Tab 3cm Enter, wheel, errors and cancel", flush=True)
    key("Z", center, ctrl=True)
    yield
    yield
    obj = ctx.active_object
    cid = h.ensure_sketch_context(obj)
    assert bytes(kernel.serialize_context(cid)) == before
    h.set_view3d_tool_safe(ctx, "sketch_mode.bevel_tool")
    yield
    key("LEFTMOUSE", center)
    yield
    for button in ("SIX", "S", "TWO", "C", "M", "RET"):
        key(button, center)
    yield
    assert not state.modal_active and kernel.context_stats(cid)[2] == 12
    assert abs(ctx.window_manager.operators[-1].properties.size - .02) < 1e-6
    h.set_view3d_tool_safe(ctx, "sketch_mode.select_tool")
    print("PASS Shift+N, toolbar Bevel, wheel, Esc, 6s and 2cm", flush=True)

    obj, cid = fresh("MouseBevel")
    kernel.add_polyline(cid, [[0,0,0],[2,0,0],[2,1,0],[0,1,0]], True)
    kernel.push_pull(cid, 1, 1.)
    h.sync_rust_to_blender_mesh(obj, cid)
    linked = h.make_component_instance(ctx, obj).name
    kernel.restore_selection_snapshot(cid, [], [1])
    h.save_edit_history(ctx)
    bpy.ops.ed.undo_push(message="Bevel base")
    assert bpy.ops.sketch_mode.bevel_edges("EXEC_DEFAULT", True, size=.1, segments=1) == {'FINISHED'}
    yield
    assert kernel.context_stats(cid)[2] == 7
    yield from open_popup()
    yield from edit(1, 6)
    key("ESC", center)
    yield
    for action, count in (("check",12), ("undo",6), ("redo",12)):
        if action != "check":
            key("Z", center, ctrl=True, shift=action == "redo")
            yield
        obj = bpy.data.objects["MouseBevel"]
        assert obj.data == bpy.data.objects[linked].data
        assert kernel.context_stats(h.ensure_sketch_context(obj))[2] == count, count
    print("F9 MOUSE BEVEL + LINKED MESH OK", flush=True)

    # I2/I4. Switch tools via every entry in the radial menu. A previous
    # Flip badge or stale modal must not survive a tool change.
    obj, cid = fresh("MousePhaseI")
    for item in list(ctx.view_layer.objects):
        if h.is_sketch_group(item) and item != obj:
            item.hide_set(True)
    bpy.ops.view3d.view_axis(type='TOP')
    rv.view_location = (0,0,0)
    rv.view_distance = 9.
    area.tag_redraw()
    yield
    move(center)
    yield
    key("M", center, shift=True)
    yield
    assert h.get_current_view3d_tool_id(ctx) == "sketch_mode.flip_tool"
    for number, suffix in (("FOUR",""), ("SIX","_individual"), ("TWO","_vector"), ("EIGHT","_normals")):
        key("E", center, alt=True)
        yield
        key(number, center)
        yield
        active = h.get_current_view3d_tool_id(ctx)
        assert active == f"sketch_mode.push_pull{suffix}_tool", (number, active)
        assert not overlay.OVERLAY_STATE.modal_active
        assert overlay.OVERLAY_STATE.cursor_tool_key != "FLIP"
    print("ALT+E FOUR MODES + CURSOR OK", flush=True)


    # Use the real 6p entry, then resize the polygon without losing hard edges.
    key("SPACE", center)
    yield
    key("C", center)
    yield
    bpy.ops.ed.undo_push(message="Polygon base")
    key("LEFTMOUSE", center)
    yield
    for button in ("SIX","P","RET","ONE","RET"):
        key(button, center)
    yield
    assert not overlay.OVERLAY_STATE.modal_active
    assert len(obj.data.vertices) == 6
    yield from open_popup()
    yield from edit(0, 3)
    yield from edit(1, 16)
    import json
    params = json.loads(ctx.window_manager.operators[-1].properties.operation_source)["parameters"]
    assert params["polygon"]
    obj = bpy.data.objects["MousePhaseI"]
    assert len(obj.data.vertices) == 16
    origin = Vector(params["center"])
    assert all(abs((obj.matrix_world @ v.co - origin).length - 3) < 1e-5 for v in obj.data.vertices)
    key("ESC", center)
    yield
    key("Z", center, ctrl=True)
    yield
    obj = bpy.data.objects["MousePhaseI"]
    cid = h.ensure_sketch_context(obj)
    assert not obj.data.vertices
    print("POLYGON 6p + F9 RADIUS + SEGMENTS OK", flush=True)

    # I6c. Enter a radius with units in the running tool, then a signed sweep.
    key("SPACE", center)
    yield
    ctx.scene.sketch_snaps.arc_segments = 12
    bpy.ops.ed.undo_push(message="Sector base")
    assert bpy.ops.sketch_mode.draw_arc_center("INVOKE_DEFAULT", True) == {'RUNNING_MODAL'}
    yield
    endpoint = (center[0]+140, center[1])
    move(endpoint)
    yield
    for button in ("FIVE","ZERO","C","M","RET","P","MINUS","NINE","ZERO","RET"):
        key(button, endpoint)
    yield
    assert not overlay.OVERLAY_STATE.modal_active
    op = ctx.window_manager.operators[-1]
    assert op.bl_idname == "SKETCH_MODE_OT_draw_arc_center", op.bl_idname
    assert abs(op.properties.radius-.5) < 1e-5 and op.properties.pie_close
    assert abs(op.properties.sweep + 1.57079633) < 1e-5
    assert kernel.context_stats(cid) == (14,14,1), kernel.context_stats(cid)
    yield from open_popup()
    yield from edit(2, 180)
    op = ctx.window_manager.operators[-1]
    assert abs(op.properties.sweep - 3.14159265) < 1e-5, op.properties.sweep
    key("ESC", center)
    yield
    key("Z", center, ctrl=True)
    yield
    assert not bpy.data.objects["MousePhaseI"].data.vertices
    key("Z", center, ctrl=True, shift=True)
    yield
    assert len(bpy.data.objects["MousePhaseI"].data.vertices) == 14
    print("CENTER ARC 50cm -90 DEG + SECTOR F9 OK", flush=True)

    # I6a. Toggle the actual Offset Even checkbox on a linked two-face corner.
    from mathutils import Matrix
    from bl_ext.user_default.sketch_mode_core.modal_tools import _mat4_to_cols_array
    from bl_ext.user_default.sketch_mode_core.edit_history import capture_source
    obj, cid = fresh("MouseCorner")
    kernel.add_polyline(cid, [[0,0,0],[2,0,0],[2,2,0],[0,2,0]], True)
    kernel.push_pull(cid, 1, 2.)
    h.sync_rust_to_blender_mesh(obj, cid)
    linked = h.make_component_instance(ctx, obj).name
    mat = _mat4_to_cols_array(Matrix.Identity(4))
    top = kernel.pick_face(cid, [1,1,5], [0,0,-1], mat).face_id
    front = kernel.pick_face(cid, [1,-5,1], [0,1,0], mat).face_id
    kernel.restore_selection_snapshot(cid, [top,front], [], [])
    h.save_edit_history(ctx)
    token = capture_source(obj, cid, seed=top, sign=1., smooth=True, direction=[0.,0.,1.])
    bpy.ops.ed.undo_push(message="Corner base")
    assert bpy.ops.sketch_mode.multi_push_pull("EXEC_DEFAULT", True, mode="NORMALS", distance=.5,
                                              offset_even=True, operation_source=token) == {'FINISHED'}
    yield
    yield from open_popup()
    checkbox = (center[0]+128*ui, center[1]-89*ui)
    for toggles, even in enumerate((True, False, True, False)):
        corner = bpy.data.objects["MouseCorner"]
        assert corner.data == bpy.data.objects[linked].data
        assert ctx.window_manager.operators[-1].properties.offset_even == even
        assert any((v.co - Vector((0,-.5,2.5))).length < 1e-5 for v in corner.data.vertices) == even
        if toggles == 3:
            break
        move(checkbox)
        yield
        key("LEFTMOUSE", checkbox)
        yield
    key("ESC", center)
    yield
    key("Z", center, ctrl=True)
    yield
    obj = bpy.data.objects["MouseCorner"]
    assert set(kernel.get_selection_snapshot(h.ensure_sketch_context(obj))[0]) == {top, front}
    print("F9 OFFSET EVEN + LINKED MESH + SELECTION RESTORED OK", flush=True)

steps = run()


def tick():
    try:
        with ctx.temp_override(window=window, area=area, region=region):
            next(steps)
        return 0.27
    except StopIteration:
        print("BLENDSKETCH VIEWPORT PASS", flush=True)
    except Exception:
        traceback.print_exc()
        print("BLENDSKETCH VIEWPORT FAIL", flush=True)
    bpy.ops.wm.quit_blender()
    return None


bpy.app.timers.register(tick, first_interval=1.0)
