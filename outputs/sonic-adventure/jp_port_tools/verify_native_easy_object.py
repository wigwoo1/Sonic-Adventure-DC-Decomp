"""Qualify original Easy tree traversal against SDK model draws and graph hazards."""
import ctypes as C,hashlib,json
from verify_native_audio import bind
from verify_native_model_preflight import Vec,Material,Mesh,Model,Span
from verify_native_easy_projection import Work
I=C.c_int32;U=C.c_uint32;F=C.c_float;P=C.c_void_p;S=C.c_size_t
class Object(C.Structure):
    _fields_=[('flags',U),('model',P),('pos',F*3),('ang',I*3),('scale',F*3),('child',P),('sibling',P)]
class ModelSpan(C.Structure):
    _fields_=[('model',P),('points',S),('normals',S),('materials',S),('spans',P),('meshsets',S)]

def verify_in_game(f,present,d,check):
    reset=bind(present,'kmResetPointer',None);used=bind(f,'jp_queue_committed_bytes',S,U);data=bind(f,'jp_queue_data',P,U)
    begin=bind(f,'jp_easy_object_scope_begin',I,P,S,P,S,S,S);end=bind(f,'jp_easy_object_scope_end',I);status=bind(f,'jp_easy_object_scope_status',I)
    draw=bind(f,'njEasyDrawObject',None,P);model_begin=bind(f,'jp_easy_model_scope_begin',I,P,S,S);model_end=bind(f,'jp_easy_model_scope_end',I);draw_model=bind(f,'njEasyDrawModel',None,P)
    matrix=bind(f,'njGetMatrix',None,P);set_matrix=bind(f,'njSetMatrix',None,P,P);push=bind(f,'njPushMatrix',I,P);pop=bind(f,'njPopMatrix',I,U)
    translate=bind(f,'njTranslate',None,P,F,F,F);scale=bind(f,'njScale',None,P,F,F,F)
    rotations=[bind(f,n,None,P,I,I,I) for n in ('njRotateXYZ','njRotateZXY')]
    depth=I.in_dll(f,'_stack_size_');maximum=I.in_dll(f,'_max_stack_size_');top=P.in_dll(f,'_nj_current_matrix_ptr_');base=P.in_dll(f,'_nj_base_matrix_ptr_')
    saved_matrix=(F*16)();matrix(saved_matrix);saved_depth=depth.value;saved_top=top.value;saved_max=maximum.value
    saved_arena=C.string_at(base.value,saved_max*64)
    screen=(F*5).in_dll(f,'_nj_screen_');aspect=F.in_dll(f,'port_draw_aspect');yscale=F.in_dll(f,'_nj_scr_aspect_y_')
    saved_screen=list(screen);saved_aspect=aspect.value,yscale.value;light=Work();bind(f,'jp_easy_light_snapshot',None,P)(C.byref(light))
    points=(Vec*3)(Vec(1,1,20),Vec(1,3,20),Vec(3,1,20));normals=(Vec*3)(*(Vec(0,0,1) for _ in range(3)));indices=(C.c_int16*3)(0,1,2)
    mesh=Mesh(0,1,indices);material=Material(0xffff0000,0,0,0,0x02000000);model=Model(points,normals,3,C.pointer(mesh),C.pointer(material),1,1,Vec(0,0,2),2048)
    span=Span(3,0);models=ModelSpan(C.addressof(model),3,3,1,C.addressof(span),1);observations=[];invalid=[]
    def node(flags=23):return Object(flags,C.addressof(model),(F*3)(11,13,17),(I*3)(0x1234,-0x2345,0x3456),(F*3)(1.25,.75,1.5),None,None)
    def start(nodes,limit=65536):
        registry=(P*len(nodes))(*sorted(C.addressof(n) for n in nodes))
        check(begin(registry,len(nodes),C.byref(models),1,1<<20,limit)==0,'Easy object scope opens')
        return registry
    def packet():
        lanes=[]
        for lane in (0,1):
            raw=bytearray(C.string_at(data(lane),used(lane)))
            for offset in range(0,len(raw),32):
                if raw[offset+3]&0xe0==0xe0:
                    # Original PUT_SOLID deliberately leaves u, v and the
                    # unused word untouched. Compare every meaningful field
                    # and all header bytes; do not compare allocator residue.
                    raw[offset+16:offset+24]=bytes(8);raw[offset+28:offset+32]=bytes(4)
            lanes.append(bytes(raw))
        return tuple(lanes)
    def origin():set_matrix(None,(F*16)(1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1))
    def model_at(obj):
        check(push(None)==1,'Easy object reference matrix push')
        if not obj.flags&1:translate(None,*obj.pos)
        if not obj.flags&2:rotations[bool(obj.flags&32)](None,*obj.ang)
        if not obj.flags&4:scale(None,*obj.scale)
        draw_model(C.byref(model));check(pop(1)==1,'Easy object reference matrix pop')
    def reject(label,nodes,root,expected,limit=65536):
        reset();origin();registry=start(nodes,limit);draw(root)
        check(status()==expected and used(0)==0 and used(1)==0,'Easy object rejects graph before drawing '+label)
        check(depth.value==saved_depth and top.value==saved_top,'Easy object rejected graph preserves matrix '+label)
        check(end()==expected,'Easy object retains graph error '+label);invalid.append(label)
    try:
        check(used(0)==0 and used(1)==0,'Easy object fixture starts with retired frame')
        screen[:]=[1,640,480,0,0];aspect.value=yscale.value=1
        bind(f,'njSetEasyLight',None,F,F,F)(0,0,-1);bind(f,'njSetEasyLightIntensity',None,F,F)(1,0);bind(f,'njSetEasyLightColor',None,F,F,F)(1,1,1)
        # All original UNIT cases and both angle orders retain the same packets
        # as applying the SDK transforms then calling its checked model entry.
        for units in range(8):
            for zxy in (0,32):
                obj=node(units|zxy|16);reset();origin()
                check(model_begin(C.byref(models),1,1<<20)==0,'Easy object reference model scope')
                model_at(obj);check(model_end()==0,'Easy object reference model succeeds');expected=packet()
                reset();origin();registry=start([obj]);draw(C.byref(obj));actual=packet()
                if status()!=0 or actual!=expected or len(actual[0])<=32:
                    (d/'easy_object_mismatch.json').write_text(json.dumps({'units':units,'zxy':zxy,'status':status(),'expected':[x.hex() for x in expected],'actual':[x.hex() for x in actual]},indent=2)+'\n')
                check(status()==0 and actual==expected and len(actual[0])>32,'Easy original tree transform packets match SDK model '+str((units,zxy)))
                got=(F*16)();matrix(got)
                check(depth.value==saved_depth and top.value==saved_top and list(got)==[1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1],'Easy original tree restores current matrix '+str((units,zxy)))
                check(end()==0,'Easy original tree scope retires')
                observations.append({'units':units,'zxy':bool(zxy),'packet_sha256':hashlib.sha256(b''.join(actual)).hexdigest()})
        # A shared leaf is valid and is drawn once under each parent. Sibling
        # transforms must not inherit the preceding parent's transform.
        leaf=node(23);left=node(8|2|4);right=node(8|2|4);left.child=right.child=C.addressof(leaf);left.sibling=C.addressof(right);right.pos[:]=[-19,7,5]
        reset();origin();check(model_begin(C.byref(models),1,1<<20)==0,'Easy shared-child reference scope')
        for parent in (left,right):
            check(push(None)==1,'Easy shared-child reference push');translate(None,*parent.pos);draw_model(C.byref(model));check(pop(1)==1,'Easy shared-child reference pop')
        check(model_end()==0,'Easy shared-child reference succeeds');expected=packet()
        reset();origin();registry=start([left,right,leaf]);draw(C.byref(left))
        check(status()==0 and packet()==expected,'Easy original shared-child draws preserve sibling transform order')
        check(end()==0,'Easy shared-child scope retires')
        # Hidden model and BREAK child are deliberately unreadable but unused.
        hidden=node(31);hidden.model=hidden.child=1;reset();registry=start([hidden]);draw(C.byref(hidden))
        check(status()==0 and used(0)==0 and used(1)==0,'Easy hidden BREAK node ignores unused invalid pointers');check(end()==0,'Easy hidden scope retires')
        leaf=node();reject('unknown root',[leaf],1,103)
        leaf.sibling=1;reject('unknown sibling',[leaf],C.byref(leaf),103)
        leaf.sibling=None;leaf.flags=7;leaf.child=1;reject('unknown child',[leaf],C.byref(leaf),103)
        leaf.child=None;reject('missing BREAK child',[leaf],C.byref(leaf),103)
        leaf.flags=23;leaf.model=1;reject('unknown model',[leaf],C.byref(leaf),103)
        leaf=node();leaf.sibling=C.addressof(leaf);reject('sibling cycle',[leaf],C.byref(leaf),105)
        leaf.sibling=None;leaf.flags=7;leaf.child=C.addressof(leaf);reject('child cycle',[leaf],C.byref(leaf),105)
        # Keep the genuine shared leaf alive; the earlier invalid leaf is separate.
        shared=node();left.child=right.child=C.addressof(shared)
        reject('expanded shared visits',[left,right,shared],C.byref(left),106,3)
        transformed=node(16);maximum.value=depth.value
        reject('matrix capacity',[transformed],C.byref(transformed),106);maximum.value=saved_max
        chain=[node(15) for _ in range(129)];chain[-1].flags|=16
        for a,b in zip(chain,chain[1:]):a.child=C.addressof(b)
        reject('native recursion capacity',chain,C.byref(chain[0]),106)
        # Siblings use the original loop, so a long flat list consumes no
        # recursive call depth or matrix pushes when every transform is UNIT.
        flat=[node(31) for _ in range(256)]
        for a,b in zip(flat,flat[1:]):a.sibling=C.addressof(b)
        reset();maximum.value=depth.value;registry=start(flat,256);draw(C.byref(flat[0]))
        check(status()==0 and used(0)==0 and used(1)==0,'Easy long hidden sibling list requires no recursion or matrix capacity');check(end()==0,'Easy flat-list scope retires');maximum.value=saved_max
        parent=node(14);child=node(30);parent.child=C.addressof(child)
        reset();origin();maximum.value=depth.value+2;registry=start([parent,child]);draw(C.byref(parent))
        check(status()==0 and depth.value==saved_depth and top.value==saved_top,'Easy original tree accepts exact nested matrix capacity');check(end()==0,'Easy exact-capacity scope retires')
        maximum.value=depth.value+1;reject('nested matrix capacity',[parent,child],C.byref(parent),106);maximum.value=saved_max
        duplicate=(P*2)(C.addressof(child),C.addressof(child))
        check(begin(duplicate,2,C.byref(models),1,1<<20,2)==100,'Easy duplicate object registry rejected')
        unsorted=(P*2)(*sorted([C.addressof(parent),C.addressof(child)],reverse=True))
        check(begin(unsorted,2,C.byref(models),1,1<<20,2)==100,'Easy unsorted object registry rejected')
        check(begin(None,1,C.byref(models),1,1<<20,1)==100,'Easy missing object registry rejected')
        reset();leaf=node();registry=start([leaf]);check(begin(registry,1,C.byref(models),1,1<<20,1)==104,'Easy object nested scope rejected');draw(C.byref(leaf));check(status()==0,'Easy nested rejection preserves original scope');check(end()==0 and end()==104,'Easy object scope retires once')
        before=packet();draw(C.byref(leaf));check(status()==104 and packet()==before,'Easy object outside scope rejects without packets')
        (d/'easy_object.json').write_text(json.dumps({'status':0,'transformed_model_cases':observations,'packet_comparison':'All header bytes and meaningful untextured vertex fields; unused UV and spare vertex words canonicalized to zero, as PUT_SOLID does not write them.','shared_child_and_sibling_order':True,'invalid_graph_cases':invalid,'synthetic_only':True,'retail_shadow_verified':False},indent=2)+'\n')
    finally:
        # End a still-live borrowed scope on failure before restoring owners.
        end();reset();screen[:]=saved_screen;aspect.value,yscale.value=saved_aspect
        bind(f,'jp_easy_light_restore',None,P)(C.byref(light));maximum.value=saved_max;depth.value=saved_depth;top.value=saved_top
        C.memmove(base.value,saved_arena,len(saved_arena));set_matrix(None,saved_matrix)
