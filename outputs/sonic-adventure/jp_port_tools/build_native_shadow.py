"""Connect original shadow drawing and private generated retail model data."""
import argparse,copy,hashlib,json,re,shutil,subprocess
from pathlib import Path
from build_native_texture_runtime import function
from native_movie_plan import PIN
from rewrite_sprite_float_operations import rewrite

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','data-source','binary','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,base,data,binary,d=(getattr(a,n).resolve() for n in ('workspace','baseline','data_source','binary','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    assert sha(binary)=='e038db9029bc0ea8ffdb8ec8fc2e0690d1c324f5f7179f3dc58f56574b1aeeaf'
    assert sha(data)=='2b32672d8c3a40c7f97e00f5f55c904abe42ac2ca362ba6437f9070620e9c215'
    generated=data.read_bytes();fragment=generated[generated.index(b'NJS_MATERIAL dat_8c1c3308[]'):generated.index(b'NJS_MATERIAL dat_8c1c3414[]')]
    assert hashlib.sha256(fragment).hexdigest()=='0eac6cc6d2422152e6583b9e7aadbf802c3342b6aaaa764d393e751ce7869542'
    b=json.loads((base/'build_verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review';raw={}
    for name in ('collision/ground.c','system/texture.c'):
        raw[name]=subprocess.check_output(['git','-C',str(u),'show',PIN+':src/'+name]);assert raw[name]==(u/'src'/name).read_bytes()
    original=function(raw['collision/ground.c'],'shadow_draw_at');setter=function(raw['system/texture.c'],'texture_set_regular')
    d.mkdir();bundle=d/'runtime-bundle';shutil.copytree(Path(b['frames_DLL']).parent,bundle)
    asset=d/'private_shadow_data.c'
    asset.write_bytes(b'#include "jp_native_shadow.h"\n'+fragment+b'''
int jp_shadow_scope_begin(void){
    static const struct jp_easy_mesh_span mesh[]={
        {sizeof(dat_8c1c331c)/sizeof(dat_8c1c331c[0]),sizeof(dat_8c1c3328)/sizeof(dat_8c1c3328[0])}};
    static const struct jp_easy_model_span models[]={
        {&shadow_model,sizeof(dat_8c1c3358)/sizeof(dat_8c1c3358[0]),
         sizeof(dat_8c1c3388)/sizeof(dat_8c1c3388[0]),sizeof(dat_8c1c3308)/sizeof(dat_8c1c3308[0]),
         mesh,sizeof(dat_8c1c3340)/sizeof(dat_8c1c3340[0])}};
    static NJS_OBJECT *const objects[]={shadow_object};
    return jp_easy_object_scope_begin(objects,1,models,1,1u<<20,1);
}
''')
    external=d/'external_shadow.c';constant=re.search(rb'^#define SHADOW_LENGTH .*$',raw['collision/ground.c'],re.M).group()
    external.write_bytes(b'#include "jp_native_shadow.h"\n#include "jp_native_sprite_numeric.h"\n#include "system/frame.h"\n#include "system/texture.h"\n#include "system/util.h"\nextern NJS_OBJECT shadow_object[];\n#undef GCC\n'+constant+b'\n'+original.replace(b'void shadow_draw_at(',b'void jp_shadow_original('))
    regular_cmd=b['regular_manager_build']['commands'][0]['command'];regular_source=Path(regular_cmd[regular_cmd.index('-c')+1]);assert sha(regular_source)==b['regular_manager_build']['source_sha256']
    regular=d/'regular_manager_shadow.c';regular.write_bytes(regular_source.read_bytes()+b'\n#include <sg_xpt.h>\n'+setter+b'\nint jp_shadow_regular_ready(void){return !ready() && texlist_slots[SLOT_REGULAR]!=NULL;}\n')
    template=b['event_queues_build']['compile_commands'][0];sdk=template[:template.index('-c')];commands=[]
    def run(cmd,name):
        done=subprocess.run(cmd,capture_output=True);(d/(name+'.log')).write_bytes(done.stderr);assert done.returncode==0,done.stderr.decode();commands.append(cmd);return done.stdout
    flat=d/'shadow_flat.c';flat.write_bytes(run(sdk+['-E','-P',str(external)],'preprocess'))
    tree=json.loads(run(sdk+['-Xclang','-ast-dump=json','-fsyntax-only',str(flat)],'ast'))
    adapted,stats=rewrite(flat.read_bytes(),tree,['jp_shadow_original']);rz=d/'shadow_rz.c';rz.write_bytes(adapted)
    objects=[]
    for source in (asset,rz,r/'outputs/sonic-adventure/native/jp_native_shadow.c'):
        options=['-Wno-missing-braces'] if source==asset else []
        obj=d/(source.stem+'.obj');run(sdk+options+['-c',str(source),'-o',str(obj)],source.stem);objects.append(obj)
    regular_obj=d/'regular_manager_shadow.obj';cmd=regular_cmd[:];old_obj=cmd[cmd.index('-o')+1];cmd[cmd.index('-c')+1]=str(regular);cmd[cmd.index('-o')+1]=str(regular_obj);run(cmd,'regular_manager_shadow')
    link=b['easy_object_build']['command'][:];assert link.count(old_obj)==1;link[link.index(old_obj)]=str(regular_obj)
    for obj in objects:link.insert(link.index('-o'),str(obj))
    link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    for name in ('shadow_draw_at','jp_shadow_draw_status','texture_set_regular'):link+=['-Xlinker','/export:'+name]
    for name in ('shadow_model','shadow_object'):link+=['-Xlinker','/export:'+name+',DATA']
    rsp=d/'link.rsp';rsp.write_text('\n'.join(json.dumps(x) for x in link[1:]));run([link[0],'@'+str(rsp)],'link')
    out=copy.deepcopy(b)
    for k,value in b.items():
        if isinstance(value,str) and value.endswith('.dll') and (bundle/Path(value).name).exists():out[k]=str(bundle/Path(value).name);out[k+'_sha256']=sha(out[k])
    out['shadow_build']=dict(command=link,commands=commands,original_shadow_body_sha256=hashlib.sha256(original).hexdigest(),original_texture_setter_sha256=hashlib.sha256(setter).hexdigest(),original_binary=str(binary),original_binary_sha256=sha(binary),generated_data_sha256=sha(data),shadow_fragment_sha256=hashlib.sha256(fragment).hexdigest(),previous_regular_source_sha256=sha(regular_source),float_rewrite=stats,authored_source_sha256={str(s.relative_to(r)):sha(s) for s in [r/'outputs/sonic-adventure/native/jp_native_shadow.c',r/'outputs/sonic-adventure/native/jp_native_shadow.h']},runtime_verified=False,private_only=True)
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n');print('Original shadow model, drawing routine and shared regular texture selector linked.')
if __name__=='__main__':main()
