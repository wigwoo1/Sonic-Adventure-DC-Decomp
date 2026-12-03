"""Verify original Easy packets against independent geometry and memory guards."""
import argparse,ctypes as C,hashlib,json,math,os,struct
from pathlib import Path
from verify_native_audio import bind
from verify_native_model_preflight import Mesh
I=C.c_int32;U=C.c_uint32;S=C.c_size_t;P=C.c_void_p;F=C.c_float
class Point(C.Structure):_fields_=[(n,F) for n in ('x','y','reciprocal_z','intensity')]
class Projection(C.Structure):_fields_=[(n,F) for n in ('x','y','center_x','center_y')]
class UV(C.Structure):_fields_=[('u',C.c_int16),('v',C.c_int16)]
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def clip(corners):
    out=[]
    for i,b in enumerate(corners):
        a=corners[i-1];ia=a[2]>1;ib=b[2]>1
        if ia!=ib:
            t=(1-a[2])/(b[2]-a[2]);out.append(tuple(a[j]+(b[j]-a[j])*t for j in range(6)))
        if ib:out.append(b)
    if not out:return []
    order=[0,1,3,2] if len(out)==4 else [0,1,2]
    return [(out[i][0]/out[i][2],out[i][1]/out[i][2],1/out[i][2],out[i][3],out[i][4]/256,out[i][5]/256) for i in order]
def verify(f,d,check):
    emit=bind(f,'jp_easy_emit_mesh',I,P,S,S,P,S,I,I,P,P,S,P)
    vertex=P.in_dll(f,'_nj_vertex_buf_');calculated=I.in_dll(f,'_nj_calc_polygon_');drawn=I.in_dll(f,'_nj_draw_polygon_')
    saved=(vertex.value,calculated.value,drawn.value);sentinel=C.create_string_buffer(64);vertex.value=C.addressof(sentinel)
    observations=[];projection=Projection(1,1,0,0)
    def case(name,kind,textured,near,coords,index_values,expected_groups,change=None):
        pts=(Point*len(coords))(*(Point(*p) for p in coords));ix=(C.c_int16*len(index_values))(*index_values)
        uv=(UV*len(coords))(*(UV(i*32,i*64-64) for i in range(len(coords))))
        m=Mesh(kind,1,ix);m.uvs=C.addressof(uv)
        guarded=C.create_string_buffer(b'\xa5'*(4096+64),4096+64);out=C.addressof(guarded)+32;written=S(999)
        args=[C.byref(m),len(ix),len(uv),pts,len(pts),textured,near,C.byref(projection),out,4096,C.byref(written)]
        before_points=bytes(pts);before_ix=bytes(ix);before_uv=bytes(uv)
        calculated.value=7;drawn.value=11
        if change:change(args,m,pts)
        before=guarded.raw;rc=emit(*args)
        check(vertex.value==C.addressof(sentinel),'Easy vertex owner restored '+name)
        if expected_groups is None:
            check(rc!=0 and written.value==999 and guarded.raw==before,'Easy rejects without output writes '+name)
            check(calculated.value==7 and drawn.value==11,'Easy rejected call preserves counters '+name)
            return
        check(rc==0,'Easy packet producer succeeds '+name)
        expected=[v for group in expected_groups for v in group]
        check(written.value==len(expected)*32,'Easy packet count '+name)
        check(guarded.raw[:32]==b'\xa5'*32 and guarded.raw[32+written.value:]==b'\xa5'*(4096+32-written.value),'Easy output guards and tail '+name)
        check(bytes(pts)==before_points and bytes(ix)==before_ix and bytes(uv)==before_uv,'Easy borrowed inputs unchanged '+name)
        check(calculated.value==7+len(coords) and drawn.value==11+len(expected),'Easy original polygon counters '+name)
        raw=C.string_at(out,written.value);offset=0;error=0
        for group in expected_groups:
            for j,want in enumerate(group):
                words=struct.unpack_from('<I6fI',raw,offset);offset+=32
                check(words[0]==(0xf0000000 if j==len(group)-1 else 0xe0000000),'Easy strip marker '+name)
                values=(words[1],words[2],words[3],words[6],words[4],words[5])
                for a,b in zip(values[:6 if textured else 4],want[:6 if textured else 4]):error=max(error,abs(a-b))
                check(words[7]==0xa5a5a5a5,'Easy untouched packet word '+name)
        check(error<0.00002,'Easy packets match independent geometry '+name)
        observations.append(dict(case=name,vertices=len(expected),maximum_float_error=error,packet_sha256=hashlib.sha256(raw).hexdigest()))
    base=[(0,0,.5,.25),(0,2,.5,.5),(2,0,.5,1),(2,2,.5,.75)]
    def expected_direct(coords):return [(p[0],p[1],p[2],p[3],i*32/256,(i*64-64)/256) for i,p in enumerate(coords)]
    try:
        for kind,n in ((0,3),(0x4000,4),(0xc000,4)):
            for textured in (0,1):
                for near in (0,1):
                    coords=base[:n];ix=list(range(n));ix=([n]+ix) if kind==0xc000 else ix
                    case(f'direct_{kind}_{textured}_{near}',kind,textured,near,coords,ix,[expected_direct(coords)])
        for textured in (0,1):
            case('backface_'+str(textured),0,textured,0,[base[0],base[2],base[1]],[0,1,2],[])
            # All eight classifications, with intersections predicted in view space.
            for mask in range(8):
                view=[(0,0,2 if mask&1 else .5,.25,0,-64),(0,4,2 if mask&2 else .5,.5,32,0),(4,0,2 if mask&4 else .5,1,64,64)]
                pts=[(x/z,y/z,1/z,a) for x,y,z,a,u,v in view]
                group=clip(view);groups=[group] if group else []
                case(f'clip_triangle_{textured}_{mask}',0,textured,1,pts,[0,1,2],groups)
            for kind in (0x4000,0xc000):
                view=[(0,0,.5,.25,0,-64),(0,4,2,.5,32,0),(4,0,.5,1,64,64),(4,4,2,.75,96,128)]
                pts=[(x/z,y/z,1/z,a) for x,y,z,a,u,v in view]
                groups=[clip(view[:3]),clip(view[1:])]
                case(f'clip_quad_strip_{kind}_{textured}',kind,textured,1,pts,([4] if kind==0xc000 else [])+[0,1,2,3],groups)
        invalid=[('short_indices',lambda a,m,p:a.__setitem__(1,2)),('short_uvs',lambda a,m,p:a.__setitem__(2,2)),
            ('short_output',lambda a,m,p:a.__setitem__(9,127)),('bad_index',lambda a,m,p:m.indices.__setitem__(2,99)),
            ('negative_index',lambda a,m,p:m.indices.__setitem__(2,-1)),('empty_mesh',lambda a,m,p:setattr(m,'count',0)),
            ('unknown_kind',lambda a,m,p:setattr(m,'kind',0x8000)),('nan_point',lambda a,m,p:setattr(p[0],'x',float('nan'))),
            ('zero_reciprocal',lambda a,m,p:setattr(p[0],'reciprocal_z',0)),
            ('overlap_output',lambda a,m,p:a.__setitem__(8,C.addressof(p))),('null_output',lambda a,m,p:a.__setitem__(8,None))]
        for name,change in invalid:case(name,0,1,0,base[:3],[0,1,2],None,change)
    finally:vertex.value,calculated.value,drawn.value=saved
    result=dict(status='original_easy_packet_writers_match_geometry_and_guards',observations=observations,invalid_cases=len(invalid),GPU_rendering_verified=False,full_easy_model_renderer_verified=False)
    (d/'easy_emit.json').write_text(json.dumps(result,indent=2)+'\n');return result
def main():
    ap=argparse.ArgumentParser();ap.add_argument('--build',type=Path,required=True);ap.add_argument('--output',type=Path,required=True);a=ap.parse_args()
    b=json.loads((a.build/'build_verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256'];assert not a.output.exists();a.output.mkdir()
    checks=[]
    def check(ok,name):checks.append(name);assert ok,name
    with os.add_dll_directory(str(Path(b['frames_DLL']).parent)):
        result=verify(C.CDLL(b['frames_DLL']),a.output,check)
    (a.output/'result.json').write_text(json.dumps(dict(checks=len(checks),labels=checks,status=0),indent=2)+'\n')
    print(len(checks),'checks;',len(result['observations']),'geometry cases')
if __name__=='__main__':main()
