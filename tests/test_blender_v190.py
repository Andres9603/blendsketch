"""I5/I6: Undo de selecciones y fuente original de Ajustar última operación."""
from pathlib import Path
import sys
import bpy
from mathutils import Matrix

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import blender_addon as addon
from blender_addon import hierarchy as h
from blender_addon.edit_history import capture_source
ctx = bpy.context
k = h.KERNEL


def group(name, parent=None):
    cid = k.create_context()
    k.add_polyline(cid, [[0,0,0],[2,0,0],[2,2,0],[0,2,0]], True)
    obj = h.create_sketch_group_object(ctx, name, cid, parent_obj=parent)
    h.enter_sketch_context(ctx,obj)
    return obj,cid


def history():
    obj,cid=group("History")
    child_cid=k.create_context()
    h.create_sketch_group_object(ctx,"HistorySelectionChild",child_cid,parent_obj=obj)
    assert bpy.ops.sketch_mode.select_action(action="NONE") == {'FINISHED'}
    bpy.ops.ed.undo_push(message="Sin selección")
    assert bpy.ops.sketch_mode.select_action(action="ALL") == {'FINISHED'}
    selected=k.get_selection_snapshot(cid)
    assert selected == ([1],[0,1,2,3]),selected
    bpy.ops.ed.undo_push(message="Todo seleccionado")
    assert bpy.ops.sketch_mode.select_action(action="NONE") == {'FINISHED'}
    bpy.ops.ed.undo_push(message="Deseleccionar")
    assert bpy.ops.ed.undo() == {'FINISHED'}
    obj=bpy.data.objects["History"]
    cid=h.ensure_sketch_context(obj)
    assert h.get_editing_context_object(ctx)==obj
    assert k.get_selection_snapshot(cid)==selected,k.get_selection_snapshot(cid)
    assert bpy.data.objects["HistorySelectionChild"].select_get()
    assert bpy.ops.ed.redo() == {'FINISHED'}
    obj=bpy.data.objects["History"]
    cid=h.ensure_sketch_context(obj)
    assert k.get_selection_snapshot(cid)==([],[])
    assert not bpy.data.objects["HistorySelectionChild"].select_get()
    # Vertex selections survive without narrowing to 32-bit Blender properties.
    k.restore_selection_snapshot(cid, [], [], [1,2])
    h.save_edit_history(ctx)
    bpy.ops.ed.undo_push(message="Vértices")
    child,_=group("HistoryChild",obj)
    bpy.ops.ed.undo_push(message="Entrar al subgrupo")
    assert bpy.ops.ed.undo() == {'FINISHED'}
    obj=bpy.data.objects["History"]
    cid=h.ensure_sketch_context(obj)
    assert h.get_editing_context_object(ctx)==obj
    assert k.get_selected_vertices(cid)==[1,2]
    assert bpy.ops.ed.redo() == {'FINISHED'}
    assert h.get_editing_context_object(ctx).name=="HistoryChild"
    h.exit_all_sketch_contexts(ctx)
    print("Selecciones de caras/aristas/vértices y contexto Undo/Redo OK")


def replay():
    for mode in ("CLASSIC","NORMALS","INDIVIDUAL","VECTOR"):
        obj,cid=group("Redo"+mode)
        # Seed-picked operation with no explicit selection, including vector direction.
        token=capture_source(obj,cid,**(
            {"face":1,"sign":1.0,"direction":[0.,0.,1.]} if mode=="CLASSIC" else
            {"seed":1,"sign":1.0,"smooth":True,"direction":[0.,0.,1.]}
        ))
        before=bytes(k.serialize_context(cid))
        bpy.ops.ed.undo_push(message="Antes de la operación")
        def run(dist):
            if mode=="CLASSIC":
                return bpy.ops.sketch_mode.push_pull(distance=dist,operation_source=token)
            return bpy.ops.sketch_mode.multi_push_pull(mode=mode,distance=dist,offset_even=False,operation_source=token)
        assert run(1.)=={'FINISHED'},mode
        assert k.graph_bounds(cid)[1][2]==1.,(mode,k.graph_bounds(cid))
        bpy.ops.ed.undo_push(message="Extrusión 1m")
        assert bpy.ops.ed.undo()=={'FINISHED'}
        obj=bpy.data.objects["Redo"+mode]
        cid=h.ensure_sketch_context(obj)
        assert bytes(k.serialize_context(cid))==before
        assert run(2.)=={'FINISHED'}
        assert abs(k.graph_bounds(cid)[1][2]-2.)<1e-6
        # Same revision + distinct graph must never be mistaken for same geometry.
        rev=k.context_revision(cid)
        raw2=bytes(k.serialize_context(cid))
        k.restore_context(cid,before,rev-1)
        k.push_pull(cid,1,3.,False)
        assert k.context_revision(cid)==rev
        # Commit another graph with the same revision, then emulate Blender restoring metadata.
        old_meta = obj.data["sketch_blob"]
        assert bytes(k.serialize_context(cid))!=raw2
        h.sync_rust_to_blender_mesh(obj,cid)
        obj.data["sketch_blob"] = old_meta
        assert h.ensure_sketch_context(obj,verify_blob=True)==cid
        assert bytes(k.serialize_context(cid))==raw2
        assert run(3.)=={'CANCELLED'}  # token cannot replay on already extruded geometry
        assert bytes(k.serialize_context(cid))==raw2
        h.exit_all_sketch_contexts(ctx)
    print("Repetición clásica/normales/individual/vectorial, sin reseleccionar, OK")


def corner_replay():
    obj, cid = group("Corner")
    k.push_pull(cid, 1, 2., False)
    h.sync_rust_to_blender_mesh(obj, cid)
    linked = obj.copy()
    linked.name = "LinkedCorner"
    ctx.collection.objects.link(linked)
    identity = addon.modal_tools._mat4_to_cols_array(Matrix.Identity(4))
    top = k.pick_face(cid, [1, 1, 5], [0, 0, -1], identity).face_id
    front = k.pick_face(cid, [1, -5, 1], [0, 1, 0], identity).face_id
    k.restore_selection_snapshot(cid, [top, front], [], [])
    h.save_edit_history(ctx)
    token = capture_source(obj, cid, seed=top, sign=1., smooth=True, direction=[0., 0., 1.])
    bpy.ops.ed.undo_push(message="Dos caras perpendiculares")
    def adjust(even):
        assert bpy.ops.sketch_mode.multi_push_pull(
            mode="NORMALS", distance=.5, offset_even=even, operation_source=token
        ) == {'FINISHED'}
        mesh = bpy.data.objects["Corner"].data
        assert mesh == bpy.data.objects["LinkedCorner"].data
        assert not mesh.validate()
        return sorted(tuple(round(x, 6) for x in v.co) for v in mesh.vertices)
    first = adjust(True)
    assert (0., -.5, 2.5) in first, first
    bpy.ops.ed.undo_push(message="Espesor uniforme")
    assert bpy.ops.ed.undo() == {'FINISHED'}
    obj = bpy.data.objects["Corner"]
    cid = h.ensure_sketch_context(obj)
    assert set(k.get_selection_snapshot(cid)[0]) == {top, front}
    k.clear_all_selections()
    second = adjust(False)
    assert first != second and (0., -.5, 2.5) not in second, second
    assert h.ensure_sketch_context(bpy.data.objects["LinkedCorner"]) == cid
    h.exit_all_sketch_contexts(ctx)
    print("Offset Even sobre esquina e instancia vinculada OK")


def offset_replay():
    for selected in (False, True):
        obj,cid=group("Offset"+str(selected))
        if selected:
            k.select_all(cid,True)
            h.save_edit_history(ctx)
        token=capture_source(obj,cid,selection_mode=selected,face=1,cursor=[1.,1.,0.] if selected else None)
        before=bytes(k.serialize_context(cid))
        bpy.ops.ed.undo_push(message="Base Offset")
        assert bpy.ops.sketch_mode.offset_face(distance=-.2 if not selected else .2,operation_source=token)=={'FINISHED'}
        first=bytes(k.serialize_context(cid))
        assert first!=before
        bpy.ops.ed.undo_push(message="Offset 20cm")
        assert bpy.ops.ed.undo()=={'FINISHED'}
        obj=bpy.data.objects["Offset"+str(selected)]
        cid=h.ensure_sketch_context(obj)
        assert bytes(k.serialize_context(cid))==before
        assert bpy.ops.sketch_mode.offset_face(distance=-.4 if not selected else .4,operation_source=token)=={'FINISHED'}
        assert bytes(k.serialize_context(cid)) not in (before,first)
        h.exit_all_sketch_contexts(ctx)
    print("Reajuste Offset de cara y selección OK")


addon.register()
try:
    history()
    replay()
    corner_replay()
    offset_replay()
finally:
    addon.unregister()
print("V1.9.0 PASSED")
