"""Build original SDK cache bodies privately with a checked native boundary."""
import argparse,hashlib,json,subprocess
from pathlib import Path
from native_movie_plan import PIN

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','upstream','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,u,d=(getattr(a,n).resolve() for n in ('workspace','upstream','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    relative='sdk/ninja/njInitCacheTexture.c';raw=(u/relative).read_bytes()
    assert raw==subprocess.check_output(['git','-C',str(u),'show',PIN+':'+relative])
    # Native pointers occupy 16 bytes rather than eight. Only unused padding
    # shrinks, retaining the allocator's original 32-byte header boundary.
    assert raw.count(b'Uint8 unk_10[20];')==1
    raw=raw.replace(b'Uint8 unk_10[20];',b'Uint8 native_unused[8];')
    raw=raw.replace(b'#include <ninja.h>',b'').replace(b'#include <sg_xpt.h>',b'')
    prefix=b'''#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdint.h>
#include <string.h>
typedef int16_t Sint16;typedef int32_t Int;typedef uint8_t Uint8;
typedef int8_t Sint8;typedef uint32_t Uint32;
#define njInitCacheTextureBuffer original_cache_init
#define njCacheTextureMalloc original_cache_malloc
#define njCacheTextureFree original_cache_free
'''
    extension=r/'outputs/sonic-adventure/native/jp_native_sdk_cache.inc'
    suffix=b'''\n#undef njInitCacheTextureBuffer
#undef njCacheTextureMalloc
#undef njCacheTextureFree
_Static_assert(sizeof(struct block)==32,"cache block header must remain 32 bytes");
'''+extension.read_bytes()
    d.mkdir();source=d/'sdk_cache.c';source.write_bytes(prefix+raw+suffix)
    compiler=Path('C:/Program Files (x86)/Microsoft Visual Studio/18/BuildTools/VC/Tools/Llvm/x64/bin/clang.exe')
    command=[str(compiler),'--target=x86_64-pc-windows-msvc','-std=c17','-O2','-Wall','-Wextra','-Werror','-Wno-unused-label','-shared',str(source),'-o',str(d/'jp_sdk_cache.dll')]
    run=subprocess.run(command,capture_output=True);(d/'build.log').write_bytes(run.stdout+run.stderr)
    assert run.returncode==0 and not run.stdout and not run.stderr,(run.stdout+run.stderr).decode()
    result=dict(status='native_sdk_cache_compiled_not_runtime_verified',command=command,original_sha256=sha(u/relative),
        generated_sha256=sha(source),extension_sha256=sha(extension),builder_sha256=sha(__file__),DLL=str(d/'jp_sdk_cache.dll'),DLL_sha256=sha(d/'jp_sdk_cache.dll'),
        private_only=True,original_function_bodies_unchanged=True,unused_padding_adapted=True,overall_completion_percent=10)
    (d/'build_verification.json').write_text(json.dumps(result,indent=2)+'\n');print(result['status'])

if __name__=='__main__':main()
