"""Present original Easy packet output using synthetic, untextured geometry."""
import ctypes as C,hashlib,json,math,struct,time
from verify_native_audio import bind
from verify_native_easy_emit import Point,Projection,clip
from verify_native_model_preflight import Mesh
from native_gpu_test_support import Failure
from native_present_test_support import Info
from verify_native_gpu import png
I=C.c_int32;U=C.c_uint32;P=C.c_void_p;S=C.c_size_t;F=C.c_float
def verify_in_game(b,f,present,window,d,check,use_projection=False,use_model=False,use_sdk=False,use_object=False):
    gpu=C.CDLL(b['GPU_DLL']);current=P.in_dll(f,'_nj_current_ctx_');saved=current.value
    context=(U*4)();check(bind(f,'jp_queue_get_context',I,U,P)(0,context)==0,'Easy GPU context snapshot')
    observations=[];groups=[];saved_matrix=None;invalid_model_cases=0;sdk_saved=None
    if use_sdk:
        from verify_native_easy_projection import Work
        light=Work();bind(f,'jp_easy_light_snapshot',None,P)(C.byref(light))
        screen=(F*5).in_dll(f,'_nj_screen_');aspect=F.in_dll(f,'port_draw_aspect');yscale=F.in_dll(f,'_nj_scr_aspect_y_')
        sdk_saved=(bytes(light),list(screen),aspect.value,yscale.value)
        screen[:]=[1,640,480,0,0];aspect.value=yscale.value=1
        bind(f,'njSetEasyLight',None,F,F,F)(0,0,-1);bind(f,'njSetEasyLightIntensity',None,F,F)(1,0)
        bind(f,'njSetEasyLightColor',None,F,F,F)(1,1,1)
    if use_projection:
        saved_matrix=(F*16)();bind(f,'njGetMatrix',None,P)(saved_matrix)
        bind(f,'njSetMatrix',None,P,P)(None,(F*16)(1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1))
    emit=bind(f,'jp_easy_emit_mesh',I,P,S,S,P,S,I,I,P,P,S,P)
    try:
        bind(f,'njFogDisable',None)();bind(f,'njSetBackColor',None,U,U,U)(0xff000000,0xff000000,0xff000000)
        # Synthetic disjoint geometry uses ALWAYS depth. The presentation path
        # clears reverse-depth to zero; LESS would reject every positive q.
        context_words=(U*4)(0x8000000a,0xe0800000,0x20800000,0)
        check(bind(f,'jp_queue_set_context',I,U,P)(0,context_words)==0 and bind(f,'jp_queue_select_context',I,U)(0)==0,'Easy GPU selects owned native context')
        direct=[(100,100,.5,1),(100,300,.5,1),(300,100,.5,1)]
        clipped=[(320,320,-2 if use_projection else 2,1),(320,100,.5,1),(540,320,.5,1)]
        for name,coords,near,color in [('direct',direct,0,(1,1,0,0)),('near',clipped,1,(1,0,1,0))]:
            pts=(Point*3)(*(Point(*p) for p in coords));indices=(C.c_int16*3)(0,1,2);mesh=Mesh(0,1,indices)
            packets=C.create_string_buffer(128);written=S();projection=Projection(1,1,0,0)
            if use_projection:
                from verify_native_easy_projection import Work
                camera=(F*9)(*(v for x,y,q,a in coords for v in (x/q,y/q,1/q)))
                normals=(F*9)(0,0,1,0,0,1,0,0,1)
                work=Work((F*3)(0,0,-1),-1,3,C.addressof(pts),C.addressof(camera),C.addressof(normals),0,1,1,0,0,C.addressof(pts));behind=I()
                check(bind(f,'jp_easy_project',I,P,S,S,S,P)(C.byref(work),C.sizeof(pts),3,3,C.byref(behind))==0,'Easy GPU native camera projection and lighting '+name)
                check(behind.value==(1 if near else 0),'Easy GPU original behind count selects clipping '+name)
                check(all(tuple(getattr(pt,n) for n in ('x','y','reciprocal_z','intensity'))==want for pt,want in zip(pts,coords)),'Easy GPU projected lit records match geometry '+name)
                near=int(behind.value>0)
            if use_model:
                from verify_native_model_preflight import Vec,Material,Model,Span
                material=Material(0xffff0000 if name=='direct' else 0xff00ff00,0,0,0,0x02000000)
                model=Model(C.cast(camera,C.POINTER(Vec)),C.cast(normals,C.POINTER(Vec)),3,C.pointer(mesh),C.pointer(material),1,1,Vec(0,0,2),2048)
                spans=Span(3,0);actual=I(-99)
                model_draw=bind(f,'jp_easy_draw_model_bounded',I,P,S,S,S,P,S,P,S,P)
                queue_used=bind(f,'jp_queue_committed_bytes',S,U);before_bytes=queue_used(0)
                if name=='direct':
                    for label,point_extent,normal_extent,material_extent,budget in [('points',2,3,1,1<<20),('normals',3,2,1,1<<20),('materials',3,3,0,1<<20),('budget',3,3,1,1)]:
                        rc=model_draw(C.byref(model),point_extent,normal_extent,material_extent,C.byref(spans),1,C.byref(work),budget,C.byref(actual))
                        check(rc!=0 and actual.value==-99 and queue_used(0)==before_bytes,'Easy model rejects before packet submission '+label);invalid_model_cases+=1
                if use_object:
                    from verify_native_easy_object import Object,ModelSpan
                    entry=ModelSpan(C.addressof(model),3,3,1,C.addressof(spans),1)
                    obj=Object(23,C.addressof(model),(F*3)(),(I*3)(),(F*3)(1,1,1),None,None)
                    objects=(P*1)(C.addressof(obj))
                    begin=bind(f,'jp_easy_object_scope_begin',I,P,S,P,S,S,S);end=bind(f,'jp_easy_object_scope_end',I);status=bind(f,'jp_easy_object_scope_status',I)
                    check(begin(objects,1,C.byref(entry),1,1<<20,1)==0,'Easy GPU object scope opens '+name)
                    bind(f,'njEasyDrawObject',None,P)(C.byref(obj))
                    check(status()==0,'original Easy object reaches checked model draw '+name)
                    check(end()==0,'Easy GPU object scope retires '+name)
                elif use_sdk:
                    class ModelSpan(C.Structure):_fields_=[('model',P),('points',S),('normals',S),('materials',S),('spans',P),('meshsets',S)]
                    entry=ModelSpan(C.addressof(model),3,3,1,C.addressof(spans),1)
                    begin=bind(f,'jp_easy_model_scope_begin',I,P,S,S);end=bind(f,'jp_easy_model_scope_end',I);status=bind(f,'jp_easy_model_scope_status',I);sdk_draw=bind(f,'njEasyDrawModel',None,P)
                    check(begin(C.byref(entry),1,1<<20)==0,'Easy SDK borrows registered model span '+name)
                    check(begin(C.byref(entry),1,1<<20)==104,'Easy SDK nested scope rejected '+name)
                    sdk_draw(C.byref(model));check(status()==0,'original-signature Easy model draw succeeds '+name)
                    check(end()==0 and end()==104,'Easy SDK borrowed scope retires once '+name)
                    after_valid=queue_used(0);sdk_draw(C.byref(model));check(status()==104 and queue_used(0)==after_valid,'Easy SDK draw outside scope rejected '+name)
                    check(begin(C.byref(entry),1,1<<20)==0,'Easy SDK fresh scope resets error '+name)
                    sdk_draw(1);check(status()==103 and queue_used(0)==after_valid,'Easy SDK unknown pointer rejected before dereference '+name)
                    check(end()==103,'Easy SDK preserves first error through retirement '+name)
                else:
                    check(model_draw(C.byref(model),3,3,1,C.byref(spans),1,C.byref(work),1<<20,C.byref(actual))==0,'Easy bounded full model entry '+name)
                    check(actual.value==behind.value,'Easy model uses original projection result '+name)
                written.value=queue_used(0)-before_bytes-32
                check(written.value==(96 if not near else 128),'Easy model commits actual expected packet bytes '+name)
                queue_data=bind(f,'jp_queue_data',P,U)(0)
                actual_packets=C.string_at(queue_data+queue_used(0)-written.value,written.value)
            else:
                check(emit(C.byref(mesh),3,0,pts,3,0,near,C.byref(projection),packets,128,C.byref(written))==0,'Easy original GPU packet emission '+name)
                check(bind(f,'jp_queue_reserve',I,U,U)(0,1+written.value//32)==0,'Easy GPU reserves complete packet bound '+name)
                bind(f,'njGetkmPointer',None)();bind(f,'njSetkmColorMode',None,U)(0x00080022)
                colors=(F*4)(*color);start=bind(f,'njStartVertexNonTexOpaqueIntens',P,P)(colors)
                check(bool(start),'Easy GPU opens retained intensity header '+name)
                C.memmove(start,packets,written.value);bind(f,'njEndVertex',None,P)(start+written.value);bind(f,'njSetkmPointer',None)()
            check(bind(f,'jp_queue_status',I)()==0,'Easy GPU queue healthy '+name)
            if near:
                view=[(x/r,y/r,1/r,a,0,0) for x,y,r,a in coords];expect=clip(view)
            else:expect=[(x,y,r,a,0,0) for x,y,r,a in coords]
            level=254 if use_model else 255
            groups.append((expect,(level,0,0) if not near else (0,level,0)))
            observations.append(dict(case=name,vertices=written.value//32,packet_sha256=hashlib.sha256(actual_packets if use_model else packets.raw[:written.value]).hexdigest()))
        check(bind(present,'kmRender',U)()==0,'Easy GPU synthetic frame submitted')
        deadline=time.perf_counter()+10
        while True:
            rc=bind(present,'jp_present_poll',I)()
            if rc==0:break
            assert rc==12 and time.perf_counter()<deadline;time.sleep(.001)
        info=Info();check(bind(present,'jp_present_snapshot',I,P)(C.byref(info))==0 and info.ready,'Easy GPU frame ready')
        failure=Failure();pixels=C.create_string_buffer(640*480*4)
        check(bind(gpu,'jp_window_copy_job',I,P,C.c_uint64,P)(window,info.job,C.byref(failure))==0,'Easy GPU job copied before flip')
        check(bind(gpu,'jp_window_readback',I,P,P,S,P)(window,pixels,len(pixels),C.byref(failure))==0,'Easy GPU readback')
        raw=pixels.raw;compared=lit=mismatches=0
        def triangle(vertices,x,y):
            values=[];edge=False
            for i in range(3):
                a=vertices[i];b=vertices[(i+1)%3];cross=(b[0]-a[0])*(y-a[1])-(b[1]-a[1])*(x-a[0]);values.append(cross)
                distance=abs(cross)/math.hypot(b[0]-a[0],b[1]-a[1]);edge |= distance<.75
            return all(v>=0 for v in values) or all(v<=0 for v in values),edge
        for y in range(480):
            for x in range(640):
                want=(0,0,0);edge=False
                for vertices,color in groups:
                    for j in range(len(vertices)-2):
                        inside,close=triangle(vertices[j:j+3],x+.5,y+.5);edge |= close
                        if inside:want=color
                if edge:continue
                got=raw[(y*640+x)*4:(y*640+x)*4+3];compared+=1;lit+=any(got)
                mismatches+=max(abs(a-b) for a,b in zip(got,want))>1
        png(d/('easy-object-gpu.png' if use_object else 'easy-sdk-model-gpu.png' if use_sdk else 'easy-model-gpu.png' if use_model else 'easy-projected-packet-gpu.png' if use_projection else 'easy-native-packet-gpu.png'),640,480,raw)
        (d/'easy_emit_gpu.json').write_text(json.dumps(dict(observations=observations,pixels_compared=compared,colored_pixels=lit,mismatched_pixels=mismatches,pixel_sha256=hashlib.sha256(raw).hexdigest(),synthetic_only=True,native_projection_and_lighting=use_projection,full_bounded_model_entry=use_model,original_signature_model_entry=use_sdk,original_object_entry=use_object,model_invalid_preflight_cases=invalid_model_cases,actor_shadows_verified=False),indent=2)+'\n')
        check(compared>290000 and lit>20000 and mismatches==0,'Easy GPU pixels match independent clipped geometry')
        check(bind(present,'kmFlipFrameBuffer',U)()==0,'Easy GPU frame presented');bind(present,'kmResetPointer',None)()
    finally:
        if sdk_saved is not None:
            screen[:]=sdk_saved[1];aspect.value=sdk_saved[2];yscale.value=sdk_saved[3]
            bind(f,'jp_easy_light_restore',None,P)(C.byref(Work.from_buffer_copy(sdk_saved[0])))
        if saved_matrix is not None:bind(f,'njSetMatrix',None,P,P)(None,saved_matrix)
        bind(f,'jp_queue_set_context',I,U,P)(0,context);current.value=saved
        bind(f,'njGetkmPointer',None)();bind(f,'njFogEnable',None)();bind(f,'njSetBackColor',None,U,U,U)(0,0,0)
