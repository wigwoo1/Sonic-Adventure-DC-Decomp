"""Verify original Simple action traverses the SDK draw entry with explicit model spans."""
import argparse
import ctypes as c
import json
import struct
from pathlib import Path

from build_native_simple_material import digest
from native_packet_test_support import bind
from verify_native_model_preflight import Material, Mesh, Model, Vec
from verify_native_ninja_global import Control
from verify_native_character_tree import Node
from verify_native_action_poses import Action, Motion
from verify_native_motion_data import Entry

I,U,S,P,F=c.c_int32,c.c_uint32,c.c_size_t,c.c_void_p,c.c_float


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--build',type=Path,required=True)
    ap.add_argument('--output',type=Path,required=True)
    ap.add_argument('--catalog',action='store_true',help='resolve model bounds from an asset catalog')
    ap.add_argument('--owner-records',action='store_true',help='also validate the local model-owner ABI')
    ap.add_argument('--capture-renderer',type=Path,help='exercise scoped capture and present the retained frame')
    ap.add_argument('--capture-output',type=Path,help='new directory for the scoped capture screenshot')
    ap.add_argument('--capture-settings-dll',type=Path,help='also verify fixed-step catalog presentation')
    track=ap.add_mutually_exclusive_group()
    track.add_argument('--capture-keyframes',action='store_true',help='sample a native position track in the pacing check')
    track.add_argument('--capture-hierarchy',action='store_true',help='sample parent and child translation and rotation')
    a=ap.parse_args()
    if a.owner_records and not a.catalog:
        ap.error('--owner-records requires --catalog')
    if bool(a.capture_renderer)!=bool(a.capture_output) or (a.capture_renderer and not a.catalog):
        ap.error('--capture-renderer and --capture-output must be used together with --catalog')
    if a.capture_settings_dll and not a.capture_renderer:
        ap.error('--capture-settings-dll requires the capture renderer and output')
    if (a.capture_keyframes or a.capture_hierarchy) and not a.capture_settings_dll:
        ap.error('The native motion options require --capture-settings-dll')
    b=json.loads((a.build/'build_verification.json').read_bytes())
    assert digest(b['frames_DLL'])==b['frames_DLL_sha256']
    f=c.CDLL(b['frames_DLL'])
    def api(n,result,*args):
        return bind(f,n,result,*args)
    draw=api('njSimpleDrawModel',None,P)
    action=api('njSimpleAction',None,P,F)
    begin=api('jp_simple_model_scope_begin',I,P,S)
    end=api('jp_simple_model_scope_end',I)
    assert api('jp_queue_initialize',I,S)(1<<20)==0
    assert api('jp_frames_initialize',I,U,U,S)(4,16,1<<20)==0
    assert api('jp_queue_set_context',I,U,P)(0,(U*4)(0x8000000a,0x20800000,0x20800000,0))==0
    assert api('jp_simple_calc_initialize',I,U,S)(8,320)==0
    stack=c.create_string_buffer(32+8*64)
    api('njInitMatrix',None,P,I,I)((c.addressof(stack)+31)&~31,8,0)
    matrix=(F*16)(1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1)
    api('njSetMatrix',None,P,P)(None,matrix)
    (F*5).in_dll(f,'_nj_screen_')[:]=[256,640,480,320,240]
    (F*4).in_dll(f,'_nj_2d_clip_')[:]=[0,0,640,480]
    F.in_dll(f,'_nj_near_clip_').value=1
    F.in_dll(f,'_nj_far_clip_').value=1000
    F.in_dll(f,'port_draw_aspect').value=1
    F.in_dll(f,'_nj_scr_aspect_y_').value=-1
    U.in_dll(f,'_nj_control_3d_flag_').value=0x110
    (F*4).in_dll(f,'_nj_constant_material_')[:]=[.5,.75,.25,1]
    calc=I.in_dll(f,'_nj_calc_polygon_')
    drawn=I.in_dll(f,'_nj_draw_polygon_')
    scratch=c.create_string_buffer(b'\x75'*64,64)
    vertex=P.in_dll(f,'_nj_vertex_buf_')
    count=I.in_dll(f,'_nj_vertex_num_')
    vertex.value,count.value=c.addressof(scratch),4
    index_storage=(c.c_int16*4)(-1,0,1,2)
    index_offset=c.sizeof(c.c_int16)
    indices=c.cast(c.byref(index_storage,index_offset),c.POINTER(c.c_int16))
    mesh=Mesh(0,1,indices)
    class Span(c.Structure):
        _fields_=[('indices',S),('uvs',S)]
    class ModelSpan(c.Structure):
        _fields_=[('model',P),('points',S),('normals',S),('materials',S),('spans',P),('meshsets',S)]
    span=Span(3,0)
    mat=Material(0xffffffff,0,1,0,0x02000000)
    point_storage=(Vec*4)(Vec(0,0,0),Vec(-.5,0,2),Vec(.5,0,2),Vec(0,.5,2))
    points=c.cast(c.byref(point_storage,c.sizeof(Vec)),c.POINTER(Vec))
    model=Model(points,None,3,c.pointer(mesh),c.pointer(mat),1,1,Vec(0,0,2),2)
    entry=ModelSpan(c.addressof(model),3,0,1,c.addressof(span),1)
    node=Node(0,c.addressof(model),(F*3)(.25,0,0),(I*3)(0,0,0),(F*3)(1,1,1),None,None)
    motion=Motion(None,4,0,0)
    act=Action(c.addressof(node),None)
    class Attr(c.Structure):
        _fields_=[('source',I),('ambient',F),('diffuse',F),('specular',F),
                  ('near',F),('far',F),('callback',P),('inner',I),('outer',I),('argb',F*4)]
    class Light(c.Structure):
        _fields_=[('matrix',F*16),('position',Vec),('direction',Vec),
                  ('stat',I),('reserved',I),('calculated',F*50),('attr',Attr)]
    assert Light.attr.offset==296
    light=Light()
    light.matrix[:]=[1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1]
    light.direction=Vec(1,0,0)
    light.attr.ambient=.5
    light.attr.diffuse=.5
    (F*16).in_dll(f,'_nj_view_matrix_')[:]=[0,1,0,0,-1,0,0,0,0,0,1,0,0,0,0,1]
    owner=Control.in_dll(f,'_nj_light_control_')
    owner.lights[0]=c.addressof(light)
    direction,scale,ambient=Vec(),F(),F()
    prepare=api('jp_simple_prepare_base_light',I,P,P,P)
    assert prepare(c.byref(direction),c.byref(scale),c.byref(ambient))==0
    observed=(direction.x,direction.y,direction.z,scale.value,ambient.value)
    assert observed==(0,1,0,.5,.5),observed
    reset=api('jp_queue_reset_frame',I)
    used=api('jp_queue_committed_bytes',S,U)
    data=api('jp_queue_data',P,U)
    cases={}
    fixtures=[
        ('direct',0,True),('action',0,True),('hidden',0,False),
        ('outside_motion',0,False),('unregistered',104,False),('bad_span',100,False)
    ]
    if a.catalog:
        class Region(c.Structure):
            _fields_=[('base',P),('bytes',S),('element',S),('kind',I)]

        DATA, MODEL, MESHSET=0,1,2
        begin_catalog=api('jp_simple_model_scope_begin_catalog',I,P,S,P,S)
        owner_reader=c.CFUNCTYPE(I,U,c.POINTER(Entry))
        read_catalog=api('jp_simple_model_catalog_read',I,owner_reader,U,P,S,c.POINTER(S))
        status=api('jp_simple_model_scope_status',I)
        catalog_scratch=(Span*1)()
        regions={
            'model':(c.addressof(model),c.sizeof(Model),c.sizeof(Model),MODEL),
            'meshes':(c.addressof(mesh),c.sizeof(Mesh),c.sizeof(Mesh),MESHSET),
            'materials':(c.addressof(mat),c.sizeof(Material),1,DATA),
            'points':(c.addressof(point_storage),c.sizeof(point_storage),1,DATA),
            'indices':(c.addressof(index_storage),c.sizeof(index_storage),1,DATA),
        }
        catalog_rows=sorted(regions.values())
        owner_rows=[Entry(None,base,size,0,0,(0,2,3)[kind],0,element)
                    for base,size,element,kind in reversed(catalog_rows)]
        owner_rows.append(owner_rows[0])
        owner_rows.append(Entry(None,1,16,0,0,1,0,16))

        def read_fixture(rows,expected=0,*,capacity=None,fail_at=None):
            @owner_reader
            def read(index, output):
                if index==fail_at:
                    return 1
                output[0]=rows[index]
                return 0

            storage=(Region*len(rows))()
            count=S(1234)
            result=read_catalog(read,len(rows),storage,len(rows) if capacity is None else capacity,c.byref(count))
            assert result==expected,(result,expected)
            if expected:
                assert count.value==1234
            return storage,count.value

        owner_catalog,owner_count=read_fixture(owner_rows)
        assert [(r.base,r.bytes,r.element,r.kind) for r in owner_catalog[:owner_count]]==catalog_rows
        invalid_owner_cases=(
            (owner_rows,100,{'capacity':1}),
            (owner_rows,104,{'fail_at':len(owner_rows)-1}),
            ([owner_rows[-1]],104,{}),
            ([owner_rows[0],Entry(None,owner_rows[0].data,1,0,0,0,0,1)],100,{}),
            ([Entry(None,owner_rows[0].data,2,0,0,2,0,1)],100,{}),
            ([Entry(None,(1<<(8*c.sizeof(P)))-1,4,0,0,0,0,1)],100,{}),
        )
        for rows,error,options in invalid_owner_cases:
            read_fixture(rows,error,**options)
        malformed=(list(reversed(catalog_rows)),[catalog_rows[0],*catalog_rows],
                   [((1<<(8*c.sizeof(P)))-4,8,1,DATA)],[(catalog_rows[0][0],3,2,DATA)],
                   [(c.addressof(model),c.sizeof(Model),c.sizeof(Model),99)],
                   [(c.addressof(model),c.sizeof(Model),1,MODEL)])
        for bad_rows in malformed:
            invalid=(Region*len(bad_rows))(*bad_rows)
            assert begin_catalog(invalid,len(invalid),catalog_scratch,1)==100
            assert end()==103
        fixtures += [(name,104,False) for name in (
            'raw_model','raw_meshsets','short_points','missing_materials',
            'misaligned_indices','unregistered_uv','unregistered_attrs','undersized_scratch')]
        fixtures += [('owner_direct',0,True),('owner_action',0,True)]
    for name,expected_error,emits in fixtures:
        assert reset()==0
        calc.value=drawn.value=0
        node.flags=8 if name=='hidden' else 0
        act.motion=c.addressof(motion) if name=='outside_motion' else None
        span.indices=2 if name=='bad_span' else 3
        if a.catalog:
            selected=regions.copy()
            if name=='raw_model':
                selected['model']=(c.addressof(model),c.sizeof(Model),c.sizeof(Model),DATA)
            if name=='raw_meshsets':
                selected['meshes']=(c.addressof(mesh),c.sizeof(Mesh),c.sizeof(Mesh),DATA)
            if name=='short_points':
                selected['points']=(c.addressof(point_storage),3*c.sizeof(Vec),1,DATA)
            if name=='bad_span':
                selected['indices']=(c.addressof(index_storage),3*index_offset,1,DATA)
            if name=='missing_materials':
                del selected['materials']
            if name=='misaligned_indices':
                mesh.indices=c.cast(c.byref(index_storage,1),c.POINTER(c.c_int16))
            if name=='unregistered_uv':
                mesh.uvs=4
            if name=='unregistered_attrs':
                mesh.attrs=4
            if name=='undersized_scratch':
                both=(Mesh*2)(mesh,mesh)
                selected['meshes']=(c.addressof(both),c.sizeof(both),c.sizeof(Mesh),MESHSET)
                model.meshes=both
                model.mesh_count=2
            if name.startswith('owner_'):
                catalog,catalog_count=owner_catalog,owner_count
            else:
                catalog=(Region*len(selected))(*sorted(selected.values()))
                catalog_count=len(catalog)
            assert begin_catalog(catalog,catalog_count,catalog_scratch,1)==0
            assert begin_catalog(catalog,catalog_count,catalog_scratch,1)==103
        else:
            assert begin(c.byref(entry),1)==0
        assert begin(c.byref(entry),1)==103
        try:
            if name in ('direct','owner_direct'):
                draw(c.byref(model))
            elif name=='unregistered':
                draw(1)
                draw(c.byref(model))
            else:
                action(c.byref(act),4 if name=='outside_motion' else 0)
            if a.catalog:
                assert status()==expected_error,name
                if emits:
                    assert catalog_scratch[0].indices==3 and catalog_scratch[0].uvs==0
        finally:
            assert end()==expected_error,name
            mesh.indices=indices
            mesh.uvs=mesh.attrs=None
            model.meshes=c.pointer(mesh)
            model.mesh_count=1
        assert end()==103
        current=(F*16)()
        api('njGetMatrix',None,P)(current)
        assert bytes(current)==bytes(matrix) and I.in_dll(f,'_stack_size_').value==1,name
        assert (calc.value,drawn.value)==((3,3) if emits else (0,0)),name
        assert vertex.value==c.addressof(scratch) and count.value==4 and bytes(scratch)==b'\x75'*64
        raw=c.string_at(data(0),used(0)) if used(0) else b''
        assert used(1)==0
        header=struct.pack('<8I',0x80000010,0x20800000,0x20880000,0,0,0,0,0)
        shift=32 if name in ('action','owner_action') else 0
        packet=header+b''.join(struct.pack('<I7f',0xf0000000 if j==2 else 0xe0000000,
                              x+shift,y,.5,.5,.75,.25,1) for j,(x,y) in enumerate([(256,240),(384,240),(320,176)]))
        assert raw==(packet if emits else b''),(name,raw.hex(),packet.hex())
        cases[name]=dict(status=expected_error,packet_hex=raw.hex())
    if a.catalog:
        optional_cases={}
        for name,kind,words,faces,corners in (
            ('triangles',0,[0,1,2,2,1,3],2,6),
            ('quad',0x4000,[0,1,2,3],1,4),
            ('ngon',0x8000,[4,0,1,2,3],1,4),
            ('strip',0xc000,[4,0,1,2,3],1,4),
            ('flipped_strip',0xc000,[-32764,0,2,1,3],1,4),
        ):
            vertices=(Vec*4)(Vec(-.5,0,2),Vec(.5,0,2),Vec(-.5,.5,2),Vec(.5,.5,2))
            index_array=(c.c_int16*len(words))(*words)
            mesh_with_arrays=Mesh(kind,faces,index_array)
            subject=Model(vertices,None,4,c.pointer(mesh_with_arrays),c.pointer(mat),1,1,Vec(0,0,2),2)
            attrs=(U*faces)(*([1]*faces))
            face_normals=(Vec*faces)(*[Vec(0,0,1) for _ in range(faces)])
            colors=(U*corners)(*([0xffa04020]*corners))
            uvs=(U*corners)()
            core={
                'model':(c.addressof(subject),c.sizeof(subject),c.sizeof(Model),MODEL),
                'mesh':(c.addressof(mesh_with_arrays),c.sizeof(mesh_with_arrays),c.sizeof(Mesh),MESHSET),
                'indices':(c.addressof(index_array),c.sizeof(index_array),index_offset,DATA),
                'points':(c.addressof(vertices),c.sizeof(vertices),c.sizeof(Vec),DATA),
                'materials':(c.addressof(mat),c.sizeof(mat),c.sizeof(Material),DATA),
            }
            extras={k:(c.addressof(v),c.sizeof(v),c.sizeof(v._type_),DATA) for k,v in
                    (('attrs',attrs),('face_normals',face_normals),('colors',colors),('uvs',uvs))}
            reference=None
            optional_cases[name]={}
            for case,want in [('without_arrays',0),('complete_arrays',0),('short_attrs',104),
                              ('short_face_normals',104),('short_colors',104),('short_uvs',104),
                              ('short_indices',100)]:
                selected=core.copy()
                if case!='without_arrays':
                    mesh_with_arrays.attrs=c.addressof(attrs)
                    mesh_with_arrays.normals=c.addressof(face_normals)
                    mesh_with_arrays.colors=c.addressof(colors)
                    mesh_with_arrays.uvs=c.addressof(uvs)
                    selected.update(extras)
                if case.startswith('short_'):
                    field=case.removeprefix('short_')
                    base,bytes_,element,kind_=selected.pop(field)
                    if bytes_>element:
                        selected[field]=(base,bytes_-element,element,kind_)
                catalog=(Region*len(selected))(*sorted(selected.values()))
                assert reset()==0
                calc.value=drawn.value=0
                assert begin_catalog(catalog,len(catalog),catalog_scratch,1)==0
                try:
                    draw(c.byref(subject))
                    assert status()==want,(name,case,status(),want)
                finally:
                    got=end()
                assert got==want,(name,case,got,want)
                raw=c.string_at(data(0),used(0)) if used(0) else b''
                assert used(1)==0
                if case=='without_arrays':
                    assert raw and calc.value>0 and drawn.value>0,(name,case,len(raw),calc.value,drawn.value)
                    reference=raw
                elif case=='complete_arrays':
                    assert raw==reference and catalog_scratch[0].uvs==corners,(name,case)
                else:
                    assert not raw and calc.value==drawn.value==0,(name,case)
                optional_cases[name][case]=dict(status=got,packet_bytes=len(raw))
    with a.output.open('x') as out:
        report=dict(cases=cases,dll_sha256=b['frames_DLL_sha256'],original_SH4_execution_compared=False,
                    actual_GPU_present=False)
        if a.catalog:
            report.update(asset_catalog=True,invalid_catalog_tables_rejected=len(malformed),
                          interior_array_pointers=True,wrong_region_kind_rejected=True,
                          optional_mesh_arrays=optional_cases,normalized_synthetic_owner_regions=owner_count,
                          rejected_owner_catalog_cases=len(invalid_owner_cases))
        if a.owner_records:
            owner_file=Path(b['motion_DLL'])
            assert digest(owner_file)==b['motion_DLL_sha256']
            owner=c.CDLL(str(owner_file))
            owner_table_size=bind(owner,'jp_motion_models_count',U)()
            native_reader=c.cast(owner.jp_motion_models_entry,owner_reader)
            owner_workspace=(Region*owner_table_size)()
            written=S()
            result=read_catalog(native_reader,owner_table_size,owner_workspace,owner_table_size,c.byref(written))
            assert result==0,(result,owner_table_size)
            normalized=[]
            owner_kinds={0:DATA,2:MODEL,3:MESHSET}
            for n in range(owner_table_size):
                item=Entry()
                assert native_reader(n,c.byref(item))==0
                if item.kind in owner_kinds:
                    normalized.append((item.data,item.host_bytes,item.host_element,owner_kinds[item.kind]))
            actual=[(r.base,r.bytes,r.element,r.kind) for r in owner_workspace[:written.value]]
            assert actual==sorted(set(normalized))
            assert begin_catalog(owner_workspace,written.value,catalog_scratch,1)==0
            assert end()==0
            report.update(native_owner_records_read=owner_table_size,native_owner_regions=written.value,
                          native_owner_dll_sha256=b['motion_DLL_sha256'])
        if a.capture_renderer:
            from verify_native_simple_catalog_capture import verify_capture
            act.motion=None
            node.flags=0
            report['scoped_capture']=verify_capture(f,owner_catalog,owner_count,catalog_scratch,act,model,
                                                    a.capture_renderer.resolve(),a.capture_output.resolve())
        if a.capture_settings_dll:
            from verify_native_simple_catalog_pacing import verify_pacing
            report['fixed_step_capture']=verify_pacing(f,owner_catalog,owner_count,catalog_scratch,act,
                                                       a.capture_renderer.resolve(),a.capture_settings_dll.resolve(),
                                                       a.capture_output.resolve()/'pacing',keyed=a.capture_keyframes,
                                                       hierarchy=a.capture_hierarchy)
        json.dump(report,out,indent=2)
        out.write('\n')
    print(len(cases),'Simple SDK scope and action packet cases passed',flush=True)


if __name__=='__main__':
    main()
