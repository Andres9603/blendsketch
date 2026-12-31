"""Blender --factory-startup --python tests/phase3_integration.py -- directory_with_extracted_packages"""
from pathlib import Path
import sys
import traceback
import tempfile
import bpy
import numpy as np
from mathutils import Euler, Quaternion

root = Path(sys.argv[sys.argv.index('--')+1]).resolve()
assert '--factory-startup' in sys.argv and not bpy.data.filepath and not bpy.data.is_dirty
sys.path.insert(0,str(root))
import sketch_mode_core as cad
import sketch_engine as engine
cad.register()
engine.register()
ctx = bpy.context
area = next(a for a in ctx.screen.areas if a.type=='VIEW_3D')
region = next(r for r in area.regions if r.type=='WINDOW')
space = area.spaces.active
rv = space.region_3d
h = cad.hierarchy
k = h.KERNEL

def run():
    bpy.ops.object.select_all(action='SELECT')
    bpy.ops.object.delete()
    st = ctx.scene.sketch_engine_style
    color = ctx.scene.view_settings.view_transform
    print("VERSIONS",cad.__file__,engine.__file__,flush=True)
    space.shading.type = 'SOLID'
    space.shading.sketch_engine_mode = 'WORKBENCH'
    assert not cad.viewport_overlay._is_sketch_engine_viewport(ctx)
    space.shading.sketch_engine_mode = 'SKETCH_ENGINE'
    assert cad.viewport_overlay._is_sketch_engine_viewport(ctx)
    rv.view_perspective='ORTHO'
    rv.view_rotation=Euler((1.05,0,.55)).to_quaternion()
    rv.view_location=(0,0,0)
    rv.view_distance=6
    rv.update()
    def render():
        ctx.view_layer.update()
        return engine.viewport.render_camera_or_viewport_rgba8(ctx.evaluated_depsgraph_get(),640,480,rv,space).reshape(480,640,4)[:,:,:3].copy()
    def shape(mode):
        cid=k.create_context()
        if mode=='round':
            pts=k.preview_circle([0,0,-1],[1,0,-1],[0,0,1],48)[0]
            k.add_curve_polyline(cid,pts,True,[0,0,-1],True)
        else:
            k.add_polyline(cid,[(-1,-1,-1),(1,-1,-1),(1,1,-1),(-1,1,-1)],True)
        if mode=='split':
            k.add_segment(cid,[0,-1,-1],[0,1,-1])
        else:
            k.push_pull(cid,1,2.)
        obj=h.create_sketch_group_object(ctx,mode,cid)
        h.sync_rust_to_blender_mesh(obj,cid)
        obj.select_set(False)
        return obj
    box=shape('box')
    def preset(name):
        assert bpy.ops.sketch_engine.apply_preset(preset=name)=={'FINISHED'}
    preset('ARCH_DESIGN')
    st.face_style='MONOCHROME'
    assert not st.show_transparency
    st.show_transparency=True
    assert st.show_transparency
    st.face_style='SHADED'
    assert st.show_transparency
    st.show_transparency=False
    st.face_style='MONOCHROME'
    st.show_transparency=True
    st.face_style='SHADED_TEXTURES'
    assert not st.show_transparency
    preset('DEFAULT_CLEAN')
    assert not any([st.show_transparency,st.cast_shadows,st.show_ground,st.show_sky,st.show_intersections])
    def lines(edge,profile):
        st.show_edges,st.show_profiles=edge,profile
        return render()
    def dark(a):
        return int((a.max(2)<150).sum())
    def diff(a,b):
        return int((np.abs(a.astype(float)-b).max(2)>8).sum())
    all_lines,edges,profiles,off=[lines(x,y) for x,y in [(True,True),(True,False),(False,True),(False,False)]]
    print('BOX',list(map(dark,[all_lines,edges,profiles,off])),off[0,0],flush=True)
    assert dark(off)==0 and min(dark(edges),dark(profiles))>100 and diff(all_lines,profiles)>10
    assert (off[0,0]==255).all()
    st.edge_width=4.
    assert diff(lines(True,False),edges)>50
    st.edge_color=(1,0,0,1)
    assert diff(render(),edges)>100
    st.edge_color=(0,0,0,1)
    st.profile_width=5.
    assert diff(lines(False,True),profiles)>50
    front=lines(True,True)
    st.show_back_edges=True
    assert diff(render(),front)>10
    st.show_back_edges=False
    space.shading.type='WIREFRAME'
    st.wire_color_mode='CUSTOM'
    st.wire_show_profiles=True
    st.wire_use_profile_color=True
    st.wire_profile_color=(0,1,0,1)
    a=render()
    green=int(((a[:,:,1]>180)&(a[:,:,0]<100)&(a[:,:,2]<100)).sum())
    print('WIRE',green,flush=True)
    assert green>50 and cad.viewport_overlay._is_sketch_engine_viewport(ctx)
    space.shading.type='SOLID'
    box.hide_set(True)
    cyl=shape('round')
    mesh=cyl.data
    hard,soft,loose,explicit=engine.sync._mesh_edge_pairs(mesh,len(mesh.loops))
    flags=mesh.attributes['sketch_edge_flags']
    hidden={tuple(sorted(e.vertices)) for e in mesh.edges if flags.data[e.index].value & 10}
    assert explicit and len(soft)>0 and hidden
    for pairs in (hard,soft,loose):
        assert not hidden.intersection(tuple(sorted(pair)) for pair in pairs.reshape(-1,2))
    print('FLAGS',len(soft)//2,len(hidden),flush=True)
    a=lines(False,True)
    b=lines(True,True)
    print('CYLINDER',dark(a),dark(b),flush=True)
    assert dark(a)>100 and dark(b)<dark(a)*3
    cyl.hide_set(True)
    plane=shape('split')
    rv.view_rotation=Quaternion((1,0,0,0))
    rv.update()
    a=lines(False,True)
    b=lines(True,True)
    print('SPLIT',diff(a,b),flush=True)
    assert diff(a,b)>50
    st.show_edges=st.show_profiles=False
    with tempfile.TemporaryDirectory() as temp:
        for name in ('Color','Normal','Roughness'):
            img=bpy.data.images.new(name,width=64,height=64)
            arr=np.ones((64,64,4),np.float32)
            arr[:,:,:3]=.04
            arr[:,::8,:3]=1.
            arr[:,1::8,:3]=1.
            arr[:,2::8,:3]=1.
            img.pixels.foreach_set(arr.ravel())
            img.filepath_raw=str(Path(temp)/('Test_'+name+'.png'))
            img.file_format='PNG'
            img.save()
            bpy.data.images.remove(img)
        bpy.ops.sketch_mode.create_textured_material(filepath=str(Path(temp)/'Test_Color.png'),mat_name='Test',width_m=1.,height_m=1.,auto_detect_pbr=True)
        mat=ctx.scene.sketch_snaps.active_paint_material
        plane.data.materials.clear()
        plane.data.materials.append(mat)
        nt=mat.node_tree
        bsdf=next(n for n in nt.nodes if n.type=='BSDF_PRINCIPLED')
        bsdf.inputs['Transmission Weight'].default_value=.35
        bsdf.inputs['Alpha'].default_value=.7
        links=lambda: sorted((l.from_node.name,l.to_node.name,l.to_socket.name) for l in nt.links)
        saved=links()
        assert {'Albedo','Roughness','Normal'} <= set(cad.materials.inspect_material_pbr_summary(mat)['maps'])
        calls=[0,0]
        def hook(fn,i):
            def count(*args,**kwargs):
                calls[i]+=1
                return fn(*args,**kwargs)
            return count
        sync=engine.sync
        sync._get_or_upload_blender_image=hook(sync._get_or_upload_blender_image,0)
        sync._find_active_surface_node=hook(sync._find_active_surface_node,1)
        st.background_color=(.1,.15,.2,1.)
        white=render()
        print('CLEAN',calls,flush=True)
        assert calls==[0,0]
        st.show_transparency=True
        glass=render()
        print('GLASS',calls,diff(white,glass),flush=True)
        assert calls[0]==0 and calls[1]>0 and diff(white,glass)>100
        preset('ARCH_DESIGN')
        assert st.show_transparency and st.face_style=='SHADED_TEXTURES'
        st.show_edges=st.show_profiles=st.show_sky=st.show_ground=st.cast_shadows=st.show_transparency=False
        tex=render()
        st.face_style='SHADED'
        flat=render()
        print('TEXTURE',calls,diff(tex,flat),flush=True)
        assert calls[0]>0 and diff(tex,flat)>100
        assert saved==links() and abs(bsdf.inputs['Alpha'].default_value-.7)<1e-5
        assert abs(bsdf.inputs['Transmission Weight'].default_value-.35)<1e-5
        assert ctx.scene.view_settings.view_transform==color
        print('PHASE 3 PASS',color,flush=True)

def tick():
    try:
        with ctx.temp_override(area=area,region=region):
            run()
    except Exception:
        traceback.print_exc()
    bpy.ops.wm.quit_blender()

bpy.app.timers.register(tick,first_interval=1.)
