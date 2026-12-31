"""L3 regression: actual SKM8 kernel and Blender, no interactive window."""
import sys
from pathlib import Path
import bpy
from mathutils import Vector, Matrix, Euler
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import blender_addon
from blender_addon import hierarchy as h, construction as c
from blender_addon.operators.sections import create_section_plane_object

def main():
    blender_addon.register()
    ctx = bpy.context
    k = h.KERNEL
    a = h.create_sketch_group_object(ctx, "Construction parent", k.create_context())
    b = h.create_sketch_group_object(ctx, "Construction child", k.create_context(), parent_obj=a)
    ac, bc = h.ensure_sketch_context(a), h.ensure_sketch_context(b)
    k.add_guide_line(ac, [0,0,0], [1,0,0])
    k.add_guide_line(bc, [0,0,0], [0,1,0])
    k.add_guide_point(bc, [1,1,0], [0,0,0])
    k.add_dimension(bc, [0,0,0], [2,0,0], [0,1,0])
    h.sync_rust_to_blender_mesh(a, ac)
    h.sync_rust_to_blender_mesh(b, bc)
    assert h.enter_sketch_context(ctx, b)
    assert len([o for o in b.children if c.is_measure(o)]) == 1
    assert c.is_measure(b.children[0])
    guides = k.export_guides(bc)
    c.select_guide(ctx,b,guides,0,0,"REPLACE")
    assert bpy.ops.sketch_mode.delete_selected() == {'FINISHED'}
    assert k.guide_counts(bc) == (0,1)
    assert k.guide_counts(ac) == (1,0)
    assert bpy.ops.sketch_mode.clear_guides() == {'FINISHED'}
    assert k.guide_counts(bc) == (0,0)
    assert k.guide_counts(ac) == (1,0)
    # Section scope and exact orientation with nonuniform parent.
    a.scale = (2,3,.5)
    a.rotation_euler = Euler((.2,.3,.1))
    ctx.view_layer.update()
    other = create_section_plane_object(ctx, Vector((0,0,2)), Vector((0,0,1)), parent_group=a)
    normal = Vector((1,2,3)).normalized()
    sec = create_section_plane_object(ctx, Vector((1,2,3)), normal, parent_group=b)
    p,n = h.get_section_plane_world_ray(sec)
    assert (p-Vector((1,2,3))).length < 1e-5 and n.dot(normal) > .99999
    assert c.editable_section(ctx, sec) and not c.editable_section(ctx, other)
    assert bpy.ops.sketch_mode.section_action(action='DELETE', target_name=other.name) == {'CANCELLED'}
    assert c.remove_sections(ctx,[sec]) == 1
    # Cotas are generated again for linked instances; clear propagates to peers.
    instance = h.make_component_instance(ctx,b,world_matrix=h.get_effective_world_matrix(b))
    assert instance.data == b.data
    assert len([o for o in instance.children if c.is_measure(o)]) == 1
    assert bpy.ops.sketch_mode.clear_dimensions() == {'FINISHED'}
    assert not [o for o in b.children if c.is_measure(o)]
    assert not [o for o in instance.children if c.is_measure(o)]
    print("PASS L3: scoped guides, section orientation/scope, linked measures")

if __name__ == "__main__":
    main()
