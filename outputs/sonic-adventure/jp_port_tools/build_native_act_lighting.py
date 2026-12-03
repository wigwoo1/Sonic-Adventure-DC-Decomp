"""Recover original act/card/disc light loading in existing shared owners."""
import argparse,copy,ctypes as C,hashlib,json,re,shutil,struct,subprocess
from pathlib import Path
from build_native_renderer_object_v3 import coff_symbols
from build_native_texture_runtime import function
from build_native_sdk_motion import convert_casts
from rewrite_sprite_float_operations import rewrite
from native_movie_plan import PIN
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,base,d=(getattr(a,n).resolve() for n in ('workspace','baseline','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'build_verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    link=b['light_create_build']['command'][:];all_objects={p:sha(p) for p in link if p.endswith('.obj')}
    old_light=next(Path(p) for p in all_objects if Path(p).name=='camera_lighting.obj');old_card=next(Path(p) for p in all_objects if Path(p).name=='card_lifecycle.obj')
    old_light_source=old_light.parent/'camera_lighting_external.c';old_card_source=old_card.parent/'external_card_with_reader.c'
    assert sha(old_light_source)==b['camera_lighting_build']['units']['camera_lighting']['generated_source_sha256'][old_light_source.name]
    cb=json.loads((old_card.parent/'build_verification.json').read_bytes());assert sha(old_card_source)==cb['generated_source_sha256'] and sha(old_card)==cb['new_card_object_sha256']
    kept={p:h for p,h in all_objects.items() if Path(p) not in (old_light,old_card)}
    providers={s['name'] for p in all_objects for s in coff_symbols(Path(p)) if s['section']>0}
    public=['light_load_act','light_read_disc','light_read_disc_sources','light_read_disc_palettes','light_editor_init']
    assert not (set(public)|{'light_editor_mode'})&providers
    assert {'draw_colors','sources_file','njCreateLight','save_drive','save_disabled'}<=providers
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review';original={}
    for n in ('src/save/card.c','src/debug/editor.h','src/draw/model.h','src/stage/stage.h','src/system/loader.h'):
        raw=(u/n).read_bytes();assert raw==subprocess.check_output(['git','-C',str(u),'show',PIN+':'+n]);original[n]=raw
    raw=original['src/save/card.c'];bodies={n:function(raw,n) for n in public+['light_read_card_sources','light_read_card_palettes']}
    binary=Path(b['shadow_build']['original_binary']);assert sha(binary)==b['shadow_build']['original_binary_sha256'];image=binary.read_bytes();pool={}
    for at in range(0x8c012400,0x8c012740,2):
        op=struct.unpack_from('<H',image,at-0x8c010000)[0]
        if op&0xff00==0xc700:
            address=((at+4)&~3)+4*(op&255);pool[address]=struct.unpack_from('<I',image,address-0x8c010000)[0]
    literals={};load=bodies['light_load_act']
    for text,word in [(b'0.1F',0x3dcccccc),(b'1.44F',0x3fb851eb),(b'0.8F',0x3f4ccccc)]:
        assert load.count(text)==1 and word in pool.values(),(text,hex(word),pool)
        exact=struct.unpack('<f',struct.pack('<I',word))[0].hex()+'F';load=load.replace(text,exact.encode());literals[text.decode()]=dict(word=hex(word),native_literal=exact,pool_addresses=[hex(k) for k,v in pool.items() if v==word])
    light_source=b'#include <shinobi.h>\n'+old_light_source.read_bytes();assert light_source.count(b'#include "draw/model.h"')==1
    light_source=light_source.replace(b'#include "draw/model.h"',b'#define GCC 1\n#include "draw/model.h"')
    prefix=b'''#include <shinobi.h>
#include "debug/editor.h"
#include "stage/stage.h"
#include "save/card.h"
#include "system/loader.h"
#define DRIVE_BUSY ((Sint32)BUD_STAT_BUSY)
#define EDIT_PALETTES 6
int jp_light_read_card_sources(int,int);
int jp_light_read_card_palettes(int,int);
#define light_read_card_sources jp_light_read_card_sources
#define light_read_card_palettes jp_light_read_card_palettes
enum light_editor_mode light_editor_mode;
'''
    light_source+=prefix+load+b'\n'+b'\n'.join(bodies[n] for n in public if n!='light_load_act')
    card_source=old_card_source.read_bytes()+b'''\n#define GCC 1
#include "draw/model.h"
extern struct sources_file sources_file;
#define SOURCES_DATA 0x600
#define PALETTES_DATA 0x3000
#define SOURCES_BLOCKS 5
#define PALETTES_BLOCKS 18
'''+bodies['light_read_card_sources']+bodies['light_read_card_palettes']+b'''
__declspec(dllexport) int jp_light_read_card_sources(int stage,int act){return light_read_card_sources(stage,act);}
__declspec(dllexport) int jp_light_read_card_palettes(int stage,int act){return light_read_card_palettes(stage,act);}
__declspec(dllexport) void jp_test_lighting_card_buffer(void *out,int restore){if(restore)memcpy(card_buffer,out,sizeof card_buffer);else memcpy(out,card_buffer,sizeof card_buffer);}
'''
    d.mkdir();bundle=d/'runtime-bundle';shutil.copytree(Path(b['frames_DLL']).parent,bundle);commands=[];objects=[]
    sdk=b['event_queues_build']['compile_commands'][0];sdk=sdk[:sdk.index('-c')]
    def run(cmd,label):
        x=subprocess.run(cmd,capture_output=True);(d/(label+'.log')).write_bytes(x.stderr);commands.append(cmd)
        assert x.returncode==0 and not x.stderr,(label,x.stderr.decode(errors='replace'));return x.stdout
    source=d/'external_act_lighting.c';source.write_bytes(light_source)
    flat=d/'act_lighting_flat.c';flat.write_bytes(run(sdk+['-Wno-unused-variable','-E','-P',str(source)],'preprocess'))
    names=['light_apply','camera_apply_view']+public
    tree=json.loads(run(sdk+['-Wno-unused-variable','-Xclang','-ast-dump=json','-fsyntax-only',str(flat)],'ast'))
    adapted,arithmetic=rewrite(flat.read_bytes(),tree,names);rz=d/'act_lighting_rz.c';rz.write_bytes(adapted)
    tree=json.loads(run(sdk+['-Wno-unused-variable','-Xclang','-ast-dump=json','-fsyntax-only',str(rz)],'cast_ast'))
    adapted,casts=convert_casts(adapted,tree,names)
    final=d/'act_lighting_native.c';final.write_bytes(adapted+b'''
#include "test_native_camera_lighting.h"
__declspec(dllexport) void *jp_test_act_light_main(void){return &light_main;}
''')
    obj=d/'camera_lighting.obj';run(sdk+['-Wno-unused-variable','-Wno-missing-braces','-c',str(final),'-o',str(obj)],'light_compile');objects.append(obj)
    ir=d/'act_lighting.ll';run(sdk+['-Wno-unused-variable','-Wno-missing-braces','-S','-emit-llvm',str(final),'-o',str(ir)],'light_llvm')
    assert not re.findall(r'\b(?:fadd|fsub|fmul|fdiv|frem|fcmp|fptosi|fptoui|sitofp|uitofp|fptrunc|fpext)\b',ir.read_text())
    card=d/'external_card_with_lighting.c';card.write_bytes(card_source);obj=d/'card_lifecycle.obj'
    cmd=cb['compile_command'][:];cmd[cmd.index('-c')+1]=str(card);cmd[cmd.index('-o')+1]=str(obj);run(cmd,'card_compile');objects.append(obj)
    for old,new in zip((old_light,old_card),objects):link[link.index(str(old))]=str(new)
    # Use the existing qualified GDFS binary, creating only an import library.
    # Required exports resolve in the actual hash-checked library; no parser
    # dependency or replacement filesystem implementation is introduced.
    gdfs=Path(b['GDFS_DLL']);assert sha(gdfs)==b['GDFS_DLL_sha256'];gdfs_module=C.CDLL(str(gdfs))
    needed=['gdFsOpen','gdFsClose','gdFsRead','gdFsGetFileSize'];assert all(getattr(gdfs_module,n) for n in needed)
    definition=d/'gdfs_imports.def';definition.write_text('LIBRARY '+gdfs.name+'\nEXPORTS\n'+'\n'.join(needed)+'\n')
    library=d/'gdfs_imports.lib';lld=Path(sdk[0]).parent/'lld-link.exe';run([str(lld),'/lib','/machine:x64','/def:'+str(definition),'/out:'+str(library)],'gdfs_imports')
    link.insert(link.index('-o'),str(library));link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    for n in public:link+=['-Xlinker','/export:'+n]
    link+=['-Xlinker','/export:light_editor_mode,DATA']
    rsp=d/'link.rsp';rsp.write_text('\n'.join(json.dumps(v) for v in link[1:]));run([link[0],'@'+str(rsp)],'link')
    for p,h in all_objects.items():assert sha(p)==h
    out=copy.deepcopy(b)
    for k,v in b.items():
        if isinstance(v,str) and v.endswith('.dll') and (bundle/Path(v).name).exists():out[k]=str(bundle/Path(v).name);out[k+'_sha256']=sha(out[k])
    authored=[Path(__file__).resolve()]+[r/'outputs/sonic-adventure/jp_port_tools'/n for n in ('verify_native_act_lighting.py','verify_native_menu_entry.py','verify_native_event_actor.py')]
    out['authored_source_sha256'].update({p.relative_to(r).as_posix():sha(p) for p in authored})
    out['act_lighting_build']=dict(command=link,commands=commands,upstream_commit=PIN,private_only=True,runtime_verified=False,
        baseline_sha256=sha(base/'build_verification.json'),original_source_sha256={n:hashlib.sha256(v).hexdigest() for n,v in original.items()},original_bodies_sha256={n:hashlib.sha256(v).hexdigest() for n,v in bodies.items()},
        kept_objects_sha256=kept,replaced_objects_sha256={str(p):all_objects[str(p)] for p in (old_light,old_card)},
        new_objects_sha256={str(p):sha(p) for p in objects},previous_card_translation_unit_sha256=sha(old_card_source),
        public_functions=public,arithmetic_rewrite=arithmetic,cast_rewrite=casts,shipped_scalar_literals=literals,
        original_palette_partial_card_read_preserved=True,existing_safe_card_find_file_reused=True,GDFS_DLL_sha256=sha(gdfs),
        LLVM_sha256=sha(ir),generated_source_sha256={p.name:sha(p) for p in (source,flat,rz,final,card)})
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n');print('Original act/disc/card lighting linked using real shared palette, source, card-buffer and light owners.',flush=True)
if __name__=='__main__':main()
