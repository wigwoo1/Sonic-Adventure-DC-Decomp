"""Verify the local retail shadow data, real textured GPU draw and retention."""
import ctypes as C,hashlib,json,math,struct,time
from pathlib import Path
from verify_native_audio import bind
from verify_native_easy_object import Object
from verify_native_easy_projection import Work
from verify_native_model_preflight import Model
from native_texture_test_support import Record
from native_gpu_test_support import Failure
from native_present_test_support import Info
from verify_native_gpu import png
I=C.c_int32;U=C.c_uint32;F=C.c_float;P=C.c_void_p;S=C.c_size_t;Q=C.c_uint64

def verify_in_game(b,f,present,window,d,root,check):
    gpu=C.CDLL(b['GPU_DLL']);load=bind(f,'jp_regular_load',I,I);release=bind(f,'jp_regular_release',I)
    select=bind(f,'texture_set_regular',I);draw=bind(f,'shadow_draw_at',None,P,P,F);status=bind(f,'jp_shadow_draw_status',I)
    reset=bind(present,'kmResetPointer',None);used=bind(f,'jp_queue_committed_bytes',S,U);data=bind(f,'jp_queue_data',P,U)
    live=bind(f,'jp_textures_live_surfaces',U);pinned=bind(f,'jp_frames_pinned_bytes',S);orphaned=bind(f,'jp_frames_orphaned_bytes',S)
    model=Model.in_dll(f,'shadow_model');obj=Object.in_dll(f,'shadow_object');mesh=model.meshes[0]
    metadata=b['shadow_build'];binary=Path(metadata['original_binary']).read_bytes();assert hashlib.sha256(binary).hexdigest()==metadata['original_binary_sha256']
    symbols={row.split()[1]:int(row.split()[0],16) for row in (root/'work/sonic-adventure/reshaped-sonic-adventure-review/config/1st_read/symbols.txt').read_text().splitlines() if len(row.split())==2}
    def original(address,size):return binary[address-0x8c010000:address-0x8c010000+size]
    disk=struct.unpack('<IIiIIHH4f',original(symbols['shadow_model'],40));indices=mesh.count*3
    check((model.point_count,model.mesh_count,model.material_count)==(disk[2],disk[5],disk[6]),'Shadow native model counts match local original image')
    check(struct.pack('<4f',model.center.x,model.center.y,model.center.z,model.radius)==original(symbols['shadow_model']+24,16),'Shadow bounds match original float bits')
    md=struct.unpack('<HHIIIII',original(disk[3],24));check((mesh.kind,mesh.count)==md[:2] and mesh.kind&0xc000==0,'Shadow original triangle mesh retained')
    pieces=[('points',C.cast(model.points,P).value,original(disk[0],model.point_count*12)),('normals',C.cast(model.normals,P).value,original(disk[1],model.point_count*12)),('materials',C.cast(model.materials,P).value,original(disk[4],model.material_count*20)),('indices',C.cast(mesh.indices,P).value,original(md[2],indices*2)),('UVs',mesh.uvs,original(md[6],indices*4))]
    asset_hashes={}
    for name,address,want in pieces:
        check(C.string_at(address,len(want))==want,'Shadow native '+name+' match original bytes');asset_hashes[name]=hashlib.sha256(want).hexdigest()
    disk_obj=original(symbols['shadow_object'],52)
    check(obj.flags==struct.unpack_from('<I',disk_obj)[0] and obj.model==C.addressof(model) and bytes(obj.pos)+bytes(obj.ang)+bytes(obj.scale)==disk_obj[8:44] and not obj.child and not obj.sibling,'Shadow leaf object flags and transform match original')
    saved_matrix=(F*16)();bind(f,'njGetMatrix',None,P)(saved_matrix)
    depth=I.in_dll(f,'_stack_size_');maximum=I.in_dll(f,'_max_stack_size_');top=P.in_dll(f,'_nj_current_matrix_ptr_');base=P.in_dll(f,'_nj_base_matrix_ptr_')
    saved_depth,saved_top,saved_max=depth.value,top.value,maximum.value;saved_arena=C.string_at(base.value,saved_max*64)
    screen=(F*5).in_dll(f,'_nj_screen_');aspect=F.in_dll(f,'port_draw_aspect');yscale=F.in_dll(f,'_nj_scr_aspect_y_');saved_screen=list(screen);saved_aspect=aspect.value,yscale.value
    light=Work();bind(f,'jp_easy_light_snapshot',None,P)(C.byref(light));frame_step=I.in_dll(f,'frame_step');saved_step=frame_step.value
    current=P.in_dll(f,'_nj_current_ctx_');saved_ctx=current.value;contexts=[(U*4)(),(U*4)()]
    texlist=P.in_dll(f,'_nj_current_texlist');saved_texlist=texlist.value;baseline=live();loaded=False;snapshots=[];observations=[]
    counters=[I.in_dll(f,n) for n in ('_nj_calc_vertex_','_nj_calc_polygon_','_nj_draw_polygon_')];saved_counters=[v.value for v in counters]
    for lane in (0,1):check(bind(f,'jp_queue_get_context',I,U,P)(lane,contexts[lane])==0,'Shadow saves owned context lane '+str(lane))
    angles=(I*3)(0,0,0);position=(F*3)(0,0,0)
    view=(F*16)(1,0,0,0,0,0,1,0,0,1,0,0,0,0,20,1)
    try:
        check(used(0)==0 and used(1)==0 and pinned()==0 and orphaned()==0,'Shadow fixture begins with retired frame textures')
        frame_step.value=1;draw(1,1,float('nan'));check(status()==0 and used(0)==used(1)==0,'Shadow frame skip never dereferences arguments')
        frame_step.value=0;check(select()==0 and texlist.value==saved_texlist,'Original regular selector preserves current list when empty')
        draw(angles,position,1);check(status()==103 and used(0)==used(1)==0,'Shadow rejects missing regular texture owner before draw')
        check(load(0)==0,'Shadow loads existing original regular texture set');loaded=True
        check(select()==1,'Original regular selector binds loaded owner')
        record_address=bind(f,'jp_renderer_texture_lookup',P,P,U)(texlist.value,model.materials[0].texture&0x3fffffff)
        check(bool(record_address),'Shadow material resolves actual regular texture')
        record=Record.from_address(record_address);word=record.texparambuffer&0x1fffff
        texture_bytes=bind(f,'jp_texture_surface_bytes',S,U)(word);texture_data=bind(f,'jp_texture_surface_data',P,U)(word)
        texture_hash=hashlib.sha256(C.string_at(texture_data,texture_bytes)).hexdigest()
        for label,a,p,s,expected in [('null angles',None,position,1,100),('null position',angles,None,1,100),('nonfinite scale',angles,position,float('nan'),100),('nonfinite position',angles,(F*3)(0,float('inf'),0),1,100)]:
            draw(a,p,s);check(status()==expected and used(0)==used(1)==0,'Shadow rejects invalid inputs '+label)
        maximum.value=depth.value;draw(angles,position,1);check(status()==106 and depth.value==saved_depth and used(0)==used(1)==0,'Shadow rejects outer matrix capacity before original push');maximum.value=saved_max
        screen[:]=[400,640,480,320,240];aspect.value=yscale.value=1
        bind(f,'njSetEasyLight',None,F,F,F)(0,0,-1);bind(f,'njSetEasyLightIntensity',None,F,F)(1,0);bind(f,'njSetEasyLightColor',None,F,F,F)(1,1,1)
        bind(f,'njFogDisable',None)();bind(f,'njSetBackColor',None,U,U,U)(0xffffffff,0xffffffff,0xffffffff)
        words=(U*4)(0x8000000a,0xe0800000,0x20800000,0)
        for lane in (0,1):check(bind(f,'jp_queue_set_context',I,U,P)(lane,words)==0,'Shadow uses native ALWAYS test context '+str(lane))
        for retirement in ('after_completion','before_submission','after_submission'):
            if not loaded:check(load(0)==0,'Shadow regular textures reload');loaded=True
            bind(f,'njSetMatrix',None,P,P)(None,view);draw(angles,position,1.5)
            check(status()==0 and used(0)==0 and used(1)==224,'Original shadow emits two textured translucent triangles')
            check(depth.value==saved_depth and top.value==saved_top,'Original shadow restores matrix depth and pointer')
            got=(F*16)();bind(f,'njGetMatrix',None,P)(got);check(bytes(got)==bytes(view),'Original shadow restores current matrix bits')
            packet=C.string_at(data(1),used(1));seen=[]
            for j in range(indices):
                pcw,x,y,q,u,v,intensity,unused=struct.unpack_from('<I6fI',packet,32+j*32);point=model.points[mesh.indices[j]]
                expected=(320+point.x*1.5*1.5*20,240+point.z*1.5*1.5*.8*20,.05)
                check(pcw==(0xf0000000 if j%3==2 else 0xe0000000) and all(abs(a-b)<.0001 for a,b in zip((x,y,q),expected)),'Original shadow projection retains double-scale transform vertex '+str(j))
                uv=struct.unpack_from('<hh',C.string_at(mesh.uvs,indices*4),j*4)
                check(abs(u-uv[0]/256)<1e-7 and abs(v-uv[1]/256)<1e-7 and math.isfinite(intensity),'Original shadow textured vertex UV and intensity '+str(j));seen.append((x,y))
            check(pinned()==texture_bytes,'Easy shadow recording pins exact actual texture payload')
            if retirement=='before_submission':check(release()==0,'Shadow manager releases before frame capture');loaded=False;check(orphaned()==texture_bytes,'Shadow recording owns released texture payload')
            check(bind(present,'kmRender',U)()==0,'Original shadow submitted to actual GPU')
            if retirement=='after_submission':check(release()==0,'Shadow manager releases after GPU submission');loaded=False
            deadline=time.perf_counter()+10
            while True:
                rc=bind(present,'jp_present_poll',I)()
                if rc==0:break
                assert rc==12 and time.perf_counter()<deadline;time.sleep(.001)
            info=Info();check(bind(present,'jp_present_snapshot',I,P)(C.byref(info))==0 and info.ready,'Shadow GPU job ready')
            failure=Failure();pixels=C.create_string_buffer(640*480*4)
            check(bind(gpu,'jp_window_copy_job',I,P,Q,P)(window,info.job,C.byref(failure))==0,'Shadow GPU copied before flip')
            check(bind(gpu,'jp_window_readback',I,P,P,S,P)(window,pixels,len(pixels),C.byref(failure))==0,'Shadow actual framebuffer readback')
            snapshots.append(pixels.raw);observations.append({'retirement':retirement,'pixel_sha256':hashlib.sha256(pixels.raw).hexdigest()})
            check(bind(present,'kmFlipFrameBuffer',U)()==0,'Shadow GPU frame presented');reset()
            if loaded:check(release()==0,'Shadow comparison textures release after completion');loaded=False
            check(live()==baseline and pinned()==0 and orphaned()==0,'Shadow frame retirement releases every texture reference')
        check(snapshots[0]==snapshots[1]==snapshots[2],'Shadow release before capture and after submission preserve every GPU pixel')
        raw=snapshots[0];colors=len(set(raw[i:i+3] for i in range(0,len(raw),4)));dark=sum(raw[i:i+3]!=b'\xff\xff\xff' for i in range(0,len(raw),4));outside=0
        for y in range(480):
            for x in range(640):
                if x<94 or x>546 or y<59 or y>421:outside+=raw[(y*640+x)*4:(y*640+x)*4+3]!=b'\xff\xff\xff'
        png(d/'original-shadow-gpu.png',640,480,raw)
        (d/'shadow_gpu.json').write_text(json.dumps({'status':0,'original_asset_component_sha256':asset_hashes,'texture_payload_sha256':texture_hash,'texture_payload_bytes':texture_bytes,'retirements':observations,'distinct_RGB_colors':colors,'nonwhite_pixels':dark,'outside_expected_rectangle_pixels':outside,'retail_shadow_model_and_texture':True,'actual_actor_step':False,'console_pixel_fidelity_measured':False},indent=2)+'\n')
        check(colors>8 and dark>2000 and outside==0,'Original shadow texture visibly shades only its projected rectangle')
    finally:
        reset()
        if loaded:release()
        screen[:]=saved_screen;aspect.value,yscale.value=saved_aspect;frame_step.value=saved_step
        bind(f,'jp_easy_light_restore',None,P)(C.byref(light));maximum.value=saved_max;depth.value=saved_depth;top.value=saved_top
        C.memmove(base.value,saved_arena,len(saved_arena));bind(f,'njSetMatrix',None,P,P)(None,saved_matrix)
        for lane in (0,1):bind(f,'jp_queue_set_context',I,U,P)(lane,contexts[lane])
        current.value=saved_ctx;texlist.value=saved_texlist
        for counter,value in zip(counters,saved_counters):counter.value=value
        bind(f,'njGetkmPointer',None)();bind(f,'njFogEnable',None)();bind(f,'njSetBackColor',None,U,U,U)(0,0,0)
