import sys, types, bpy
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
m=types.ModuleType('blender_addon.sketch_core')
m.SketchKernel=lambda:object()
sys.modules[m.__name__]=m
import blender_addon
from blender_addon import construction as c, hierarchy as h
from mathutils import Matrix, Vector
assert len(blender_addon.TOOLS)==28
assert len(blender_addon.CLASSES)==100
root=bpy.data.objects.new('root', bpy.data.meshes.new('root'))
bpy.context.collection.objects.link(root)
root['is_sketch_group']=True
root.scale=(2.,3.,.5)
dims=[((0.,0.,0.),(2.,0.,0.),(0.,1.,0.))]
c.sync_measures(root,dims)
assert len(root.children)==1 and c.is_measure(root.children[0])
assert root.children[0].location == Vector((1,1,0))
first=root.children[0]
c.sync_measures(root,dims*2)
assert first in root.children[:] and len(root.children)==2
c.sync_measures(root,[])
assert not root.children
h.get_editing_context_object=lambda ctx=None:root
cuts=[]
for n in (0,1):
    cut=bpy.data.objects.new('cut',None); bpy.context.collection.objects.link(cut)
    cut['is_sketch_section_plane']=True
    if n==0:cut.parent=root
    cuts.append(cut)
assert c.editable_section(bpy.context,cuts[0])
assert not c.editable_section(bpy.context,cuts[1])
corners, lines=c.section_lines(cuts[0])
assert len(corners)==4 and len(lines)==16
g=([((0,0,0),(1,0,0))],[( (1,0,0), None)])
c.select_guide(bpy.context,root,g,0,0,'REPLACE')
assert c.selected_guides(bpy.context,root,g)=={(0,0)}
c.select_guide(bpy.context,root,g,1,0,'ADD')
assert c.selected_guides(bpy.context,root,g)=={(0,0),(1,0)}
c.select_guide(bpy.context,root,g,0,0,'TOGGLE')
assert c.selected_guides(bpy.context,root,g)=={(1,0)}
assert not c.selected_guides(bpy.context,root,(g[0], [((2,0,0),None)]))
c.clear_selection(bpy.context)
assert not c.selected_guides(bpy.context,root,g)
print('PASS imports and construction helpers with actual Blender RNA (mock kernel)')
