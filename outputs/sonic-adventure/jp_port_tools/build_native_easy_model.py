"""Combine original Easy model clip/material stages with bounded native producers."""
import argparse,copy,hashlib,json,re,shutil,subprocess
from pathlib import Path
from native_movie_plan import PIN
from build_native_texture_runtime import function
from rewrite_sprite_float_operations import rewrite
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,base,d=(getattr(a,n).resolve() for n in ('workspace','baseline','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'build_verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review';raw=subprocess.check_output(['git','-C',str(u),'show',PIN+':sdk/ninja/njModelE.c']);assert raw==(u/'sdk/ninja/njModelE.c').read_bytes()
    original=function(raw,'_njEasyDrawModel');clip=original[original.index(b'    if (_nj_control_3d_flag_ & NJD_CONTROL_3D_MODEL_CLIP)'):original.index(b'    meshset = model->meshsets;')].replace(b'return;',b'return 1;')
    material=original[original.index(b'        flags = material->attrflags;'):original.index(b'        prefetch(meshset->meshes);')]
    prefix=raw[:raw.index(b'/* 20 bytes of bss')]
    source_bytes=prefix+b'\nstatic NJS_ARGB light_tint={1,1,1,1};\nextern Float port_draw_aspect;\n#define GCC 1\n'+function(raw,'njSetEasyLightColor')+b'\nint jp_easy_model_clipped(NJS_MODEL *model){\nNJS_POINT3 center;Float r,projection_x,projection_y,inverse_z,bound;\n'+clip+b'\nreturn 0;\n}\nvoid *jp_easy_material_start(NJS_MATERIAL *material){\nNJS_ARGB color={1,0,0,0};Float color_scale=COLOR_SCALE;\nFloat *red_out=&color.r,*green=&color.g,*blue=&color.b,*alpha_out=&color.a;\nUint32 flags,texture,translucent;void *packet_cursor;\n'+material+b'\nreturn packet_cursor;\n}\n'
    d.mkdir();bundle=d/'runtime-bundle';shutil.copytree(Path(b['frames_DLL']).parent,bundle)
    src=d/'external_easy_material.c';src.write_bytes(b'#include "jp_native_sprite_numeric.h"\n'+source_bytes)
    template=b['event_queues_build']['compile_commands'][0];sdk=template[:template.index('-c')];commands=[]
    def run(cmd,name):
        result=subprocess.run(cmd,capture_output=True);(d/(name+'.log')).write_bytes(result.stderr);assert result.returncode==0,result.stderr.decode();commands.append(cmd);return result.stdout
    flat=d/'material_flat.c';flat.write_bytes(run(sdk+['-E','-P',str(src)],'preprocess'))
    tree=json.loads(run(sdk+['-Xclang','-ast-dump=json','-fsyntax-only',str(flat)],'ast'))
    native,stats=rewrite(flat.read_bytes(),tree,['njSetEasyLightColor','jp_easy_model_clipped','jp_easy_material_start']);rz=d/'material_rz.c';rz.write_bytes(native)
    objects=[]
    for source in (rz,r/'outputs/sonic-adventure/native/jp_native_easy_model.c'):
        obj=d/(source.stem+'.obj');run(sdk+['-c',str(source),'-o',str(obj)],source.stem);objects.append(obj)
    link=b['easy_projection_build']['command'][:]
    for obj in objects:link.insert(link.index('-o'),str(obj))
    link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    for name in ('jp_easy_draw_model_bounded','njSetEasyLightColor'):link+=['-Xlinker','/export:'+name]
    rsp=d/'link.rsp';rsp.write_text('\n'.join(json.dumps(x) for x in link[1:]));run([link[0],'@'+str(rsp)],'link')
    out=copy.deepcopy(b)
    for k,v in b.items():
        if isinstance(v,str) and v.endswith('.dll') and (bundle/Path(v).name).exists():out[k]=str(bundle/Path(v).name);out[k+'_sha256']=sha(out[k])
    out['easy_model_build']=dict(command=link,commands=commands,original_model_body_sha256=hashlib.sha256(original).hexdigest(),original_material_stage_sha256=hashlib.sha256(material).hexdigest(),float_rewrite=stats,opaque_untextured_alpha_initialized_to_one=True,authored_source_sha256={str(p.relative_to(r)):sha(p) for p in [r/'outputs/sonic-adventure/native/jp_native_easy_model.c',r/'outputs/sonic-adventure/native/jp_native_easy_model.h']},runtime_verified=False,private_only=True)
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n');print('Bounded Easy model entry linked with original clip and material stages.')
if __name__=='__main__':main()
