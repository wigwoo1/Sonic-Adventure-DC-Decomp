"""Original actor lifecycle and real owned Sonic action integration checks."""
import ctypes as C,hashlib,json,math,struct,time
from pathlib import Path
from verify_native_audio import bind
I=C.c_int32;U=C.c_uint32;F=C.c_float;P=C.c_void_p;S=C.c_size_t;Q=C.c_uint64

def verify_in_game(f,d,check):
    probe=bind(f,'jp_test_event_actor',I);count=bind(f,'jp_test_event_actor_checks',I)
    stats=bind(f,'jp_heap_statistics',None,P,P)
    def heap():
        total=I();largest=I();stats(C.byref(total),C.byref(largest));return total.value,largest.value
    before=heap();counts=[]
    for repeat in range(3):
        code=probe();counts.append(count())
        check(code==0,'Original actor lifecycle fixture '+str(repeat)+' result '+str(code))
        check(counts[-1]==25,'Original actor mouth/path/ground/slope/motion/collision cases complete '+str(repeat))
        check(heap()==before,'Original actor destruction restores full heap and largest block '+str(repeat))
    (d/'event_actor.json').write_text(json.dumps({'status':0,'checks_per_probe':counts,'heap_baseline':before,'genuine_character_draw':False},indent=2)+'\n')

def verify_scene(b,f,present,window,d,track,check,trace_path=None,automatic=False,capture_guard=False,script_assets=False,event_capture=False,camera_view=False,act_lighting=False):
    from verify_native_motion_store import View,Info as MotionInfo
    from verify_native_motion_data import Entry
    from verify_native_easy_object import Object
    from verify_native_model_preflight import Model,Span,Bound
    from verify_native_action_poses import Action,Motion
    from native_texture_test_support import List,Record
    from native_packet_test_support import Decoder,Plan,Failure as PacketFailure
    from native_gpu_test_support import Failure
    from native_present_test_support import Info
    from verify_native_read_queue import Disc
    from verify_native_gpu import png
    class Observation(C.Structure):_fields_=[('position',F*3),('angles',I*3),('floor',F),('motion_frame',F),('checks',I)]
    class Shading(C.Structure):_fields_=[('vectors',F*6),('palette',P)]
    class GuardInfo(C.Structure):_fields_=[(n,Q) for n in ('calls','raw_calls','skipped','rejected','catalog_rebuilds')]+[(n,U) for n in ('status','regions','scopes','reserved')]
    motions=C.CDLL(b['motion_DLL']);gpu=C.CDLL(b['GPU_DLL']);reset=bind(present,'kmResetPointer',None)
    acquire=bind(motions,'jp_motions_acquire',I,U,C.c_char_p,P);release=bind(motions,'jp_motions_release',I,Q)
    action_view=View();model_view=View();character_lease=False;regular=False;images=[];pose_hashes=[];errors=[];source_retirements=[]
    check(bind(f,'get_character',I)()==0,'Actor scene uses current genuine Sonic owner')
    check(bind(f,'jp_character_textures_acquire',I,U)(0)==0,'Actor scene retains genuine Sonic textures');character_lease=True
    check(acquire(0,b'sonic_updraft_action',C.byref(action_view))==0 and acquire(7,b'sonic_object',C.byref(model_view))==0,'Actor scene retains real motion and canonical model leases')
    action=Action.from_address(action_view.data);motion=Motion.from_address(action.motion)
    check(action.object==model_view.data and motion.frames==33,'Actor action is original 33-frame motion on canonical Sonic tree')
    listing=P();check(bind(f,'jp_character_textures_list',I,U,U,P)(0,0,C.byref(listing))==0,'Actor scene borrows retained Sonic texture list')
    texlist=P.in_dll(f,'_nj_current_texlist');saved_texlist=texlist.value
    check(bind(f,'njSetTexture',I,P)(listing)==1,'Actor selects genuine character list before textured model preflight')
    entries=[];entry=bind(motions,'jp_motion_models_entry',I,U,P)
    for i in range(bind(motions,'jp_motion_models_count',U)()):
        item=Entry();assert entry(i,C.byref(item))==0;entries.append(item)
    def extent(pointer,size):
        choices=[e for e in entries if pointer and e.data<=pointer<e.data+e.host_bytes and (pointer-e.data)%size==0 and (e.host_element==size or e.kind==0 and e.host_element==1)]
        assert len(choices)==1,(pointer,size);return (choices[0].data+choices[0].host_bytes-pointer)//size
    def canonical_hash():
        h=hashlib.sha256()
        for e in entries:h.update(C.string_at(e.data,e.host_bytes))
        return h.hexdigest()
    canonical_before=canonical_hash();nodes=set();models=[];max_depth=0
    def visit(pointer,depth=0):
        nonlocal max_depth
        check(pointer not in nodes and extent(pointer,C.sizeof(Object))>=1,'Actor canonical tree pointer is bounded');nodes.add(pointer);max_depth=max(max_depth,depth)
        node=Object.from_address(pointer)
        if node.model:
            check(extent(node.model,C.sizeof(Model))>=1,'Actor canonical model descriptor bounded');model=Model.from_address(node.model);spans=(Span*model.mesh_count)()
            for i,mesh in enumerate(model.meshes[:model.mesh_count]):spans[i]=Span(extent(C.cast(mesh.indices,P).value,2) if mesh.indices else 0,extent(mesh.uvs,4) if mesh.uvs else 0)
            models.append((node.model,model,spans))
        if node.child:visit(node.child,depth+1)
        if node.sibling:visit(node.sibling,depth)
    visit(model_view.data);check(len(nodes)==73 and len(models)==28,'Actor genuine Sonic tree contains all original nodes/models')
    bound=Bound();preflight=bind(f,'jp_model_preflight',I,P,S,S,S,S,P,P)
    for address,model,spans in models:
        item=Bound();check(preflight(address,extent(C.cast(model.points,P).value,12),extent(C.cast(model.normals,P).value,12),extent(C.cast(model.meshes,P).value,C.sizeof(model.meshes[0])),extent(C.cast(model.materials,P).value,20),spans,C.byref(item))==0,'Actor full body model preflight uses actual array extents')
        bound.opaque+=item.opaque;bound.translucent+=item.translucent;bound.vertices=max(bound.vertices,item.vertices);bound.meshes+=item.meshes
    names=C.cast(listing,C.POINTER(List)).contents;words=(U*names.nbTexture)();lookup=bind(f,'jp_renderer_texture_lookup',P,P,U)
    for i in range(names.nbTexture):words[i]=Record.from_address(lookup(listing,i)).texparambuffer&0x1fffff
    matrix=bind(f,'njGetMatrix',None,P);setmatrix=bind(f,'njSetMatrix',None,P,P);saved_matrix=(F*16)();matrix(saved_matrix)
    screen=(F*5).in_dll(f,'_nj_screen_');saved_screen=list(screen)
    camera_saved=None;raw_sources=None
    if camera_view:
        light_state=(C.c_ubyte*bind(f,'jp_test_camera_light_bytes',U)())();bind(f,'jp_test_camera_light_save',None,P)(light_state)
        owners={n:P.in_dll(f,n) for n in ('_nj_view_','_nj_base_matrix_ptr_','_nj_current_matrix_ptr_','camera_action')}
        camera_saved=dict(light=light_state,pointers={n:v.value for n,v in owners.items()},depth=I.in_dll(f,'_stack_size_').value,maximum=I.in_dll(f,'_max_stack_size_').value,
            arena=C.string_at(owners['_nj_base_matrix_ptr_'].value,I.in_dll(f,'_max_stack_size_').value*64),
            records={n:bytes((C.c_ubyte*size).in_dll(f,n)) for n,size in [('view',120),('_nj_view_matrix_',64),('_nj_camera_matrix_',64),('camera_control_record',bind(f,'jp_test_camera_record_bytes',U,U)(0))]},
            action_state=I.in_dll(f,'camera_action_state').value,action_frame=F.in_dll(f,'camera_action_frame').value)
        if act_lighting:
            camera_saved['light_control']=bytes((C.c_ubyte*264).in_dll(f,'_nj_light_control_'));camera_saved['editor']=I.in_dll(f,'light_editor_mode').value
    floats={n:F.in_dll(f,n) for n in ('_nj_scr_aspect_x_','_nj_scr_aspect_y_','port_draw_aspect','port_view_aspect','_nj_near_clip_','_nj_far_clip_')};saved_floats={n:v.value for n,v in floats.items()}
    step=I.in_dll(f,'frame_step');later=I.in_dll(f,'frame_later_draws');saved_phase=step.value,later.value
    callback=P.in_dll(f,'_nj_motion_callback_');saved_callback=callback.value;current_ctx=P.in_dll(f,'_nj_current_ctx_');saved_context=current_ctx.value
    contexts=[(U*4)(),(U*4)()]
    for lane in (0,1):check(bind(f,'jp_queue_get_context',I,U,P)(lane,contexts[lane])==0,'Actor saves context lane '+str(lane))
    palette=bind(f,'jp_model_probe_palettes',P)();saved_palette=C.string_at(palette,24576)
    shading=Shading();bind(f,'draw_get_shading',None,P)(C.byref(shading))
    light_work=None
    from verify_native_easy_projection import Work
    light_work=Work();bind(f,'jp_easy_light_snapshot',None,P)(C.byref(light_work))
    stats=bind(f,'jp_heap_statistics',None,P,P)
    def heap():
        a=I();z=I();stats(C.byref(a),C.byref(z));return a.value,z.value
    before_heap=heap();body_world=[];poses=[];observe=C.CFUNCTYPE(None,P)
    @observe
    def observer(pointer):
        try:
            node=Object.from_address(pointer)
            if node.model and not node.flags&8:
                m=(F*16)();matrix(m);poses.append(bytes(m));model=Model.from_address(node.model)
                for v in model.points[:model.point_count]:body_world.append(tuple(v.x*m[j]+v.y*m[4+j]+v.z*m[8+j]+m[12+j] for j in range(3)))
        except BaseException as error:errors.append(str(error))
    scene=bind(f,'jp_test_event_script_scene' if script_assets else 'jp_test_event_actor_scene',I,P,P,F,I,P);samples=[(0.,0),(8.5,0),(16.,1)]
    guard_snapshot=bind(f,'jp_actor_render_snapshot',I,P) if automatic else None
    def guard_info():
        value=GuardInfo();assert guard_snapshot(C.byref(value))==0;return value
    trace=None
    if trace_path is not None:
        trace=C.CDLL(str(trace_path));check(bind(trace,'jp_fault_trace_begin',I,C.c_wchar_p)(str(d/'actor_native_fault.txt'))==0,'Actor native fault observer installed')
    try:
        reset()
        check(bind(f,'jp_queue_reserve',I,U,U)(1,64)==0 and bind(f,'jp_queue_reserve',I,U,U)(1,9)==0,'Actor queue accepts whole-frame then smaller producer reservation')
        bind(f,'njGetkmPointer',None)();start=bind(f,'njStartVertexNonTexTrans',P)()
        check(bool(start) and bind(f,'jp_queue_active_capacity_blocks',S)()>=63,'Smaller producer preserves earlier full-frame write envelope')
        bind(f,'njEndVertex',None,P)(start);bind(f,'njSetkmPointer',None)();reset()
        check(bind(f,'jp_regular_load',I,I)(0)==0,'Actor scene loads original regular shadow texture owner');regular=True
        disc=Disc(track);fad,count,isdir=disc.files()['PL_10B.BIN'];assert not isdir and count<=24576
        raw_palette=disc.sectors(fad,(count+2047)//2048)
        if camera_view:
            fad,count,isdir=disc.files()['SL_10B.BIN'];check(not isdir and 0x5c0<=count<=0x1650,'Camera scene reads original local stage lighting file within shared owner')
            raw_sources=disc.sectors(fad,(count+2047)//2048);check(len(raw_sources)<=0x1650,'Sector-rounded lighting file fits original grouped source record')
            grouped=(C.c_ubyte*0x1650).in_dll(f,'sources_file')
            if act_lighting:
                stage=C.c_int16.in_dll(f,'stage_current');act=C.c_int16.in_dll(f,'act_current');disabled=I.in_dll(f,'save_disabled');saved_act=(stage.value,act.value,disabled.value)
                control=(C.c_ubyte*264).in_dll(f,'_nj_light_control_');count=I.from_buffer(control,256).value
                try:
                    stage.value=1;act.value=0;disabled.value=1;bind(f,'light_load_act',None)()
                    check(bytes(grouped)[:len(raw_sources)]==raw_sources and C.string_at(palette,len(raw_palette))==raw_palette,'Original act loader supplies scene source lighting and palette through actual GDFS')
                    check(I.from_buffer(control,256).value==count+1 and (P*32).from_buffer(control)[count]==bind(f,'jp_test_act_light_main',P)(),'Original act loader creates/registers actual scene main light')
                finally:stage.value,act.value,disabled.value=saved_act
            else:
                C.memmove(grouped,raw_sources,len(raw_sources));ry,rz=struct.unpack_from('<ii',raw_sources,0x5a0);r,g,blue,specular,diffuse,ambient=struct.unpack_from('<6f',raw_sources,0x5a8)
                bind(f,'jp_test_camera_light_seed',None,I,I,P)(ry,rz,(F*6)(specular,diffuse,ambient,r,g,blue))
        disc.f.close()
        if not act_lighting:C.memmove(palette,raw_palette,len(raw_palette))
        screen[:]=[500,640,480,320,240]
        for n in floats:floats[n].value=1 if 'aspect' in n else 1 if 'near' in n else 10000
        bind(f,'draw_model_init',None)();bind(f,'draw_set_light',None,F,F,F)(.866025,-.6,0)
        bind(f,'njSetEasyLight',None,F,F,F)(0,0,-1);bind(f,'njSetEasyLightIntensity',None,F,F)(1,0);bind(f,'njSetEasyLightColor',None,F,F,F)(1,1,1)
        check(I.in_dll(f,'_max_stack_size_').value-I.in_dll(f,'_stack_size_').value>=2*max_depth+3,'Actor matrix stack covers full genuine motion tree plus actor transform')
        # Use the real non-rasterizing phase only to fit one fixed test camera.
        identity=(F*16)(1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1);callback.value=C.cast(observer,P).value;step.value=1;later.value=0
        for frame,sloped in samples:
            setmatrix(None,identity);poses.clear();observation=Observation();code=scene(action_view.data,listing,frame,sloped,C.byref(observation))
            check(code==0 and not errors and len(poses)==28,'Original actor step measures complete genuine pose '+str((frame,sloped))+' result '+str(code))
            check(heap()==before_heap,'Actor camera measurement destroys task/event/collision queues');pose_hashes.append(hashlib.sha256(b''.join(poses)).hexdigest())
        # Match njClearMatrix's normal Ninja basis: both X and Y are negated.
        # Negating only Y reflects winding and hides the upward-facing shadow.
        body_world.extend([(-12,0,-12),(12,0,12)])
        if camera_view:
            bind(f,'njInitView',None,P)((C.c_ubyte*120).in_dll(f,'view'));I.in_dll(f,'camera_action_state').value=0
            apply_work=bind(f,'jp_test_camera_view_work',None,P,P,P);camera_angles=(I*3)(-0x1000,-0x3000,0);zero=(F*3)(0,0,0)
            apply_work(zero,camera_angles,zero)
        else:
            setmatrix(None,(F*16)(-1,0,0,0,0,-1,0,0,0,0,1,0,0,0,0,1))
            bind(f,'njRotateX',None,P,I)(None,-0x1000);bind(f,'njRotateY',None,P,I)(None,-0x3000)
        rotation=(F*16)();matrix(rotation)
        rotated=[tuple(x*rotation[j]+y*rotation[4+j]+z*rotation[8+j] for j in range(3)) for x,y,z in body_world]
        lo=[min(p[i] for p in rotated) for i in range(3)];hi=[max(p[i] for p in rotated) for i in range(3)]
        camera=(F*16)(*rotation);camera[12]=-(lo[0]+hi[0])/2;camera[13]=-(lo[1]+hi[1])/2;camera[14]=-lo[2]+max(hi[0]-lo[0],hi[1]-lo[1])*1.8
        if camera_view:
            camera_position=(F*3)(*[-sum(camera[12+j]*rotation[4*i+j] for j in range(3)) for i in range(3)])
        def apply_camera():
            if camera_view:
                apply_work(camera_position,camera_angles,zero);matrix(camera)
            else:setmatrix(None,camera)
        step.value=0;callback.value=saved_callback
        if automatic:
            scope_begin=bind(f,'jp_actor_render_scope_begin',I);scope_end=bind(f,'jp_actor_render_scope_end',I);guard_clear=bind(f,'jp_actor_render_clear_error',None)
            guarded_draw=bind(f,'draw_model_nested',None,P);queue_used=bind(f,'jp_queue_committed_bytes',S,U)
            def rejects(label,pointer,expected):
                before=(queue_used(0),queue_used(1));check(scope_begin()==0,'Actor guard negative scope '+label);guarded_draw(pointer)
                check(guard_info().status==expected and (queue_used(0),queue_used(1))==before,'Actor guard rejects before raw access/writes '+label)
                check(scope_end()==expected and guard_info().scopes==0,'Actor guard failed scope retires '+label);guard_clear()
            rejects('unknown model',1,103)
            address,model,_=models[0];saved=C.string_at(address,C.sizeof(Model))
            try:
                model.points=C.cast(P(1),type(model.points));rejects('unknown point span',address,103);C.memmove(address,saved,len(saved))
                model.mesh_count=65535;rejects('mesh extent overflow',address,103)
            finally:C.memmove(address,saved,len(saved))
            step.value=1;check(scope_begin()==0,'Actor guard original skip scope');guarded_draw(1)
            check(scope_end()==0 and guard_info().scopes==0,'Actor guard original non-rasterizing phase skips unknown pointer');step.value=0
            check(canonical_hash()==canonical_before,'Actor guard invalid-span probes restore every original model byte')
        bind(f,'njFogDisable',None)();bind(f,'njSetBackColor',None,U,U,U)(0xff183048,0xff183048,0xff183048)
        # The native backend clears reciprocal depth to zero. GREATER keeps
        # body/limb/shadow occlusion; ALWAYS is unsuitable for this 3D scene.
        context=(U*4)(0x8000000a,0x80800000,0x20800000,0)
        for lane in (0,1):check(bind(f,'jp_queue_set_context',I,U,P)(lane,context)==0,'Actor GREATER reciprocal-depth context '+str(lane))
        check(bind(f,'jp_queue_select_context',I,U)(0)==0,'Actor selects the configured reciprocal-depth context')
        capture_rejections=[]
        if capture_guard:
            before=bind(f,'jp_actor_capture_rejections',Q)();check(scope_begin()==0,'Actor opens deliberately unfinished capture scope')
            sentinel=Q(0x12345678);code=bind(f,'jp_frames_submit',I,P)(C.byref(sentinel))
            check(code!=0 and sentinel.value==0x12345678,'Frame capture refuses a still-running actor scope without changing output')
            check(scope_end()==0,'Unfinished capture test retires actor scope');reset();bind(f,'jp_frames_clear_error',None)()
            check(bind(f,'jp_actor_capture_rejections',Q)()==before+1,'Native frame capture observed the active actor scope')
        shadow_model=Model.in_dll(f,'shadow_model');shadow_bound=1+4*shadow_model.meshes[0].count
        for sample_index,(frame,sloped) in enumerate(samples):
            reset()
            incoming_context=(U*4)();check(bind(f,'jp_queue_get_context',I,U,P)(0,incoming_context)==0,'Actor saves caller frame-start context')
            if automatic:
                before_guard=guard_info();check(before_guard.status==0 and before_guard.scopes==0 and bind(f,'jp_frames_pinned_bytes',S)()==0,'Actor starts without caller reservations or texture preparation')
            else:
                check(bind(f,'jp_model_reserve',I,P)(C.byref(bound))==0 and bind(f,'jp_queue_reserve',I,U,U)(1,bound.translucent+shadow_bound)==0,'Actor reserves full original body plus bounded shadow before raw writers')
                check(bind(f,'jp_frames_prepare_textures',I,P,U)(words,len(words))==0,'Actor frame retains every genuine body texture before drawing')
            apply_camera();observation=Observation();code=scene(action_view.data,listing,frame,sloped,C.byref(observation))
            check(code==0 and observation.checks==(10 if script_assets else 8),'Original actor step renders genuine body and shadow '+str((frame,sloped))+' result '+str(code))
            if automatic:
                after_guard=guard_info();check(after_guard.status==0 and after_guard.scopes==0 and after_guard.raw_calls-before_guard.raw_calls==28,'Normal actor callback automatically validates/reserves all 28 body models')
                check(bind(f,'jp_frames_pinned_bytes',S)()>688,'Normal actor callback automatically pins body and shadow texture payloads')
            if capture_guard and not images:
                # A late invalid producer follows a complete genuine actor.
                # Its earlier packets must never become a partial GPU frame.
                queued_before=[bind(f,'jp_queue_committed_bytes',S,U)(lane) for lane in (0,1)]
                before_packets=[C.string_at(bind(f,'jp_queue_data',P,U)(lane),queued_before[lane]) for lane in (0,1)]
                check(sum(queued_before)>0 and scope_begin()==0,'Actor late-failure probe starts after genuine geometry')
                guarded_draw(1);check(scope_end()==103,'Actor late invalid model latches producer failure')
                sentinel=Q(0x87654321);code=bind(f,'jp_frames_submit',I,P)(C.byref(sentinel))
                check(code!=0 and sentinel.value==0x87654321,'Actual frame capture rejects prior valid packets after later actor failure')
                check([bind(f,'jp_queue_committed_bytes',S,U)(lane) for lane in (0,1)]==queued_before,'Failed capture preserves recording for explicit caller retirement')
                reset();bind(f,'jp_frames_clear_error',None)();guard_clear()
                check(bind(f,'jp_frames_pinned_bytes',S)()==0 and bind(f,'jp_frames_orphaned_bytes',S)()==0,'Actor failed recording retirement releases every retained texture')
                # The original GCC model drawer preserves MODULATE_ALPHA in
                # the caller's context. Restore the complete frame-start words
                # when retrying the same frame, rather than inheriting a later
                # draw's state and changing the Easy shadow's shading mode.
                check(bind(f,'jp_queue_set_context',I,U,P)(0,incoming_context)==0 and bind(f,'jp_queue_select_context',I,U)(0)==0,'Actor recovery restores caller frame-start context')
                apply_camera();code=scene(action_view.data,listing,frame,sloped,C.byref(observation))
                for lane in (0,1):
                    after_packets=C.string_at(bind(f,'jp_queue_data',P,U)(lane),bind(f,'jp_queue_committed_bytes',S,U)(lane))
                    (d/('actor-before-rejection-'+str(lane)+'.bin')).write_bytes(before_packets[lane]);(d/('actor-after-recovery-'+str(lane)+'.bin')).write_bytes(after_packets)
                check(code==0 and guard_info().status==0 and guard_info().scopes==0,'Actor redraw recovers after explicit failed-recording retirement')
                check(heap()==before_heap,'Actor failed-recording recovery preserves complete task heap');capture_rejections.append({'kind':'late invalid model','queued_bytes':queued_before,'output_preserved':True,'textures_retired':True})
            check(heap()==before_heap,'Actor GPU recording survives destruction with full heap restored')
            check(bind(f,'jp_queue_status',I)()==0 and bind(f,'jp_render_state_check_guards',I)()==0,'Actor real body and shadow preserve queue/scratch guards')
            if event_capture:
                from verify_native_event_capture import verify_recording
                def redraw():
                    check(bind(f,'jp_queue_set_context',I,U,P)(0,incoming_context)==0 and bind(f,'jp_queue_select_context',I,U)(0)==0,'Event recovery restores complete frame-start context')
                    apply_camera();code=scene(action_view.data,listing,frame,sloped,C.byref(observation))
                    check(code==0 and observation.checks==(10 if script_assets else 8) and heap()==before_heap,'Original actor redraw after event recording retirement result '+str(code))
                verify_recording(f,d,check,sample_index,action_view.data,listing,redraw)
            if script_assets:
                from verify_native_event_assets import Info as AssetInfo
                from verify_native_character_textures import Info as CharacterInfo
                state=AssetInfo();check(bind(f,'jp_event_assets_snapshot',I,P)(C.byref(state))==0 and not any((state.status,state.actors,state.banks,state.textures,state.orphans)),
                    'Original script actor destruction retires every automatic source lease before GPU submission')
                check(release(action_view.token)==0 and release(model_view.token)==0,'Caller retires its action/model inspection leases before GPU submission');action_view.token=model_view.token=0
                check(bind(f,'jp_character_textures_release',I,U)(0)==0,'Caller retires the last Sonic texture user before GPU submission');character_lease=False
                character_state=CharacterInfo();check(bind(f,'jp_character_textures_snapshot',I,P)(C.byref(character_state))==0 and not character_state.users[0] and bind(f,'jp_pvm_loaded_count',U,P)(listing)==0,
                    'Original Sonic texture list has zero users and zero loaded bindings before GPU submission')
                motion_state=MotionInfo();check(bind(motions,'jp_motions_snapshot',I,P)(C.byref(motion_state))==0 and not motion_state.live_leases,
                    'GPU recording no longer borrows any motion/model owner leases')
                check(bind(motions,'jp_motions_select',I,I)(0)==0,'Original source bank reload succeeds after recorded actor destruction')
                check(bind(f,'jp_frames_pinned_bytes',S)()>688,'Recorded frame retains body/shadow payloads after original texture bindings release')
                source_retirements.append({'motion_frame':frame,'automatic_sources_retired':True,'inspection_sources_retired':True,'last_character_user_released':True,'source_bank_reloaded':True,'recorded_texture_bytes':bind(f,'jp_frames_pinned_bytes',S)()})
            check(bind(present,'kmRender',U)()==0,'Actor genuine action submitted to native GPU');deadline=time.perf_counter()+10
            while True:
                rc=bind(present,'jp_present_poll',I)()
                if rc==0:break
                assert rc==12 and time.perf_counter()<deadline;time.sleep(.001)
            info=Info();check(bind(present,'jp_present_snapshot',I,P)(C.byref(info))==0 and info.ready,'Actor GPU frame ready')
            # kmRender captures and empties the recording. Inspect its retained
            # frame directly; a second submit would capture an empty recording.
            decoder=Decoder(b['GPU_DLL']);plan=P();failure=PacketFailure()
            check(decoder.frame(info.frame,64<<20,C.byref(plan),C.byref(failure))==0,'Actor presented body/shadow packets decode');decoded=C.cast(plan,C.POINTER(Plan)).contents;counts={'triangles':decoded.triangle_count,'vertices':decoded.vertex_count,'batches':decoded.batch_count};depth_modes=sorted({(batch.header[1]>>29)&7 for batch in decoded.batches[:decoded.batch_count]});decoder.destroy(plan)
            check(depth_modes==[4],'Actor presented body and shadow really use GREATER depth')
            check(counts['triangles']>100,'Actor presented frame contains substantial original character geometry')
            error=Failure();pixels=C.create_string_buffer(640*480*4)
            check(bind(gpu,'jp_window_copy_job',I,P,Q,P)(window,info.job,C.byref(error))==0 and bind(gpu,'jp_window_readback',I,P,P,S,P)(window,pixels,len(pixels),C.byref(error))==0,'Actor actual pre-flip framebuffer captured')
            raw=pixels.raw;path=d/('sonic-event-actor-'+str(frame).replace('.','_')+'.png');png(path,640,480,raw)
            colors=len(set(raw[i:i+3] for i in range(0,len(raw),4)));foreground=sum(raw[i:i+3]!=b'\x18\x30\x48' for i in range(0,len(raw),4))
            check(colors>32 and foreground>1000,'Actor genuine Sonic image has varied visible character pixels')
            images.append({'motion_frame':frame,'sloped_ground':bool(sloped),'position':list(observation.position),'angles':list(observation.angles),'next_motion_frame':observation.motion_frame,'counts':counts,'pixel_sha256':hashlib.sha256(raw).hexdigest(),'image_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'colors':colors,'foreground':foreground})
            check(bind(present,'kmFlipFrameBuffer',U)()==0,'Actor native frame presented');reset()
            if script_assets:
                check(acquire(0,b'sonic_updraft_action',C.byref(action_view))==0 and acquire(7,b'sonic_object',C.byref(model_view))==0,'Reacquire source inspection leases after GPU retirement')
                check(bind(f,'jp_character_textures_acquire',I,U)(0)==0,'Reload original Sonic texture bindings for the next actor recording');character_lease=True
                for i in range(names.nbTexture):words[i]=Record.from_address(lookup(listing,i)).texparambuffer&0x1fffff
        check(len(set(pose_hashes))==3 and len({v['pixel_sha256'] for v in images})==3,'Actor genuine keyed motion and sloped-ground samples produce distinct poses and GPU images')
        check(canonical_hash()==canonical_before,'Actor drawing preserves every original canonical model record')
        if automatic and not camera_view:
            reference=json.loads((Path(__file__).parents[1]/'analysis/jp_native_event_actor_verification.json').read_bytes())['GPU']['images']
            check([v['pixel_sha256'] for v in images]==[v['pixel_sha256'] for v in reference],'Automatic native model guards preserve every reference GPU pixel in all three samples')
        (d/'event_actor_gpu.json').write_text(json.dumps({'status':0,'images':images,'pose_sha256':pose_hashes,'canonical_model_sha256':canonical_before,'palette_sha256':hashlib.sha256(raw_palette).hexdigest(),'camera':list(camera),'depth_test':'GREATER reciprocal depth against zero clear','explicit_full_model_reservation':not automatic,'automatic_actor_model_guard':automatic,'actor_frame_capture_guard':capture_guard,'automatic_script_asset_ownership':script_assets,'source_retirements_before_GPU':source_retirements,'capture_rejection_tests':capture_rejections,'guard':{n:getattr(guard_info(),n) for n,_ in GuardInfo._fields_} if automatic else None,'actual_event_actor_step':True,'original_character_and_motion':True,'world_geometry':'synthetic flat/sloped floor; no stage module','playable':False},indent=2)+'\n')
        if camera_view:
            report=json.loads((d/'event_actor_gpu.json').read_bytes());report.update(camera_pipeline='original_camera_apply_view_and_light_apply',source_lighting_sha256=hashlib.sha256(raw_sources).hexdigest(),camera_position=list(camera_position),camera_angles=list(camera_angles),full_light_initialization_or_point_light_rendering_verified=False,original_light_load_act_and_real_GDFS_and_main_creation=act_lighting)
            (d/'event_actor_gpu.json').write_text(json.dumps(report,indent=2)+'\n')
    finally:
        if trace is not None:bind(trace,'jp_fault_trace_end',None)()
        callback.value=saved_callback;reset()
        if regular:bind(f,'jp_regular_release',I)()
        if action_view.token:release(action_view.token)
        if model_view.token:release(model_view.token)
        if character_lease:bind(f,'jp_character_textures_release',I,U)(0)
        if camera_saved:
            if act_lighting:
                C.memmove((C.c_ubyte*264).in_dll(f,'_nj_light_control_'),camera_saved['light_control'],264);I.in_dll(f,'light_editor_mode').value=camera_saved['editor']
            bind(f,'jp_test_camera_light_restore',None,P)(camera_saved['light'])
            C.memmove(camera_saved['pointers']['_nj_base_matrix_ptr_'],camera_saved['arena'],len(camera_saved['arena']))
            for n,value in camera_saved['pointers'].items():P.in_dll(f,n).value=value
            I.in_dll(f,'_stack_size_').value=camera_saved['depth'];I.in_dll(f,'_max_stack_size_').value=camera_saved['maximum']
            I.in_dll(f,'camera_action_state').value=camera_saved['action_state'];F.in_dll(f,'camera_action_frame').value=camera_saved['action_frame']
            for n,raw in camera_saved['records'].items():C.memmove((C.c_ubyte*len(raw)).in_dll(f,n),raw,len(raw))
        screen[:]=saved_screen
        for n,value in saved_floats.items():floats[n].value=value
        step.value,later.value=saved_phase;setmatrix(None,saved_matrix);C.memmove(palette,saved_palette,len(saved_palette));bind(f,'draw_model_init',None)();bind(f,'draw_put_shading',None,P)(C.byref(shading));bind(f,'jp_easy_light_restore',None,P)(C.byref(light_work))
        for lane in (0,1):bind(f,'jp_queue_set_context',I,U,P)(lane,contexts[lane])
        current_ctx.value=saved_context;texlist.value=saved_texlist;bind(f,'njGetkmPointer',None)();bind(f,'njFogEnable',None)();bind(f,'njSetBackColor',None,U,U,U)(0,0,0)
    if camera_saved:
        restored=(C.c_ubyte*len(camera_saved['light']))();bind(f,'jp_test_camera_light_save',None,P)(restored)
        check(bytes(restored)==bytes(camera_saved['light']) and all(bytes((C.c_ubyte*len(raw)).in_dll(f,n))==raw for n,raw in camera_saved['records'].items()),'Camera renderer fixture restores whole lighting/file/view/control records')
        if act_lighting:check(bytes((C.c_ubyte*264).in_dll(f,'_nj_light_control_'))==camera_saved['light_control'] and I.in_dll(f,'light_editor_mode').value==camera_saved['editor'],'Act-lit renderer restores actual Ninja light ownership and editor state')
        check(all(P.in_dll(f,n).value==value for n,value in camera_saved['pointers'].items()) and C.string_at(camera_saved['pointers']['_nj_base_matrix_ptr_'],len(camera_saved['arena']))==camera_saved['arena'] and I.in_dll(f,'_stack_size_').value==camera_saved['depth'] and I.in_dll(f,'_max_stack_size_').value==camera_saved['maximum'] and I.in_dll(f,'camera_action_state').value==camera_saved['action_state'] and F.in_dll(f,'camera_action_frame').value==camera_saved['action_frame'],'Camera renderer fixture restores actual stack arena, owner pointers and action state')
        report=json.loads((d/'event_actor_gpu.json').read_bytes());report['camera_and_light_state_restored']=True
        (d/'event_actor_gpu.json').write_text(json.dumps(report,indent=2)+'\n')
