"""Compile pinned path movement and identify native providers without execution."""
import argparse, hashlib, json, re, subprocess
from pathlib import Path
from build_native_texture_runtime import function
from build_native_renderer_object_v3 import coff_symbols
from native_movie_plan import PIN

def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def main():
    ap = argparse.ArgumentParser()
    for name in ('workspace', 'baseline', 'output'):
        ap.add_argument('--' + name, type=Path, required=True)
    a = ap.parse_args()
    r, base, d = (getattr(a, n).resolve() for n in ('workspace', 'baseline', 'output'))
    assert not d.exists() and d.is_relative_to(r / 'work/sonic-adventure')
    b = json.loads((base / 'build_verification.json').read_bytes())
    assert sha(b['frames_DLL']) == b['frames_DLL_sha256']
    u = r / 'work/sonic-adventure/reshaped-sonic-adventure-review'
    raw = subprocess.check_output(['git', '-C', str(u), 'show', PIN + ':src/event/event.c'])
    assert raw == (u / 'src/event/event.c').read_bytes()
    bodies = {n: function(raw, n) for n in ('angles_to_zxy', 'event_paths_step')}
    prefix = raw[:raw.index(b"/* each actor's collision sphere")]
    d.mkdir()
    src, obj = d / 'external_event_paths.c', d / 'event_paths.obj'
    src.write_bytes(prefix + b'\n'.join(bodies.values()))
    cmd = b['event_queues_build']['compile_commands'][0][:]
    cmd[cmd.index('-c') + 1] = str(src)
    cmd[cmd.index('-o') + 1] = str(obj)
    run = subprocess.run(cmd, capture_output=True)
    (d / 'compile.log').write_bytes(run.stdout + run.stderr)
    assert run.returncode == 0, (run.stdout + run.stderr).decode()
    refs = sorted({s['name'] for s in coff_symbols(obj) if s['section'] == 0 and s['name']})
    ground_raw = subprocess.check_output(['git', '-C', str(u), 'show', PIN + ':src/collision/ground.c'])
    assert ground_raw == (u / 'src/collision/ground.c').read_bytes()
    ground_body = function(ground_raw, 'ground_below')
    ground_src, ground_obj = d / 'external_ground_below.c', d / 'ground_below.obj'
    ground_src.write_bytes(ground_raw[:ground_raw.index(b'Float ground_below(')] + b'#define GCC 1\n' + ground_body)
    ground_cmd = cmd[:]
    ground_cmd[ground_cmd.index('-c') + 1] = str(ground_src)
    ground_cmd[ground_cmd.index('-o') + 1] = str(ground_obj)
    ground_run = subprocess.run(ground_cmd, capture_output=True)
    (d / 'ground_compile.log').write_bytes(ground_run.stdout + ground_run.stderr)
    assert ground_run.returncode == 0, (ground_run.stdout + ground_run.stderr).decode()
    ground_refs = sorted({s['name'] for s in coff_symbols(ground_obj) if s['section'] == 0 and s['name']})
    tool = Path(cmd[0]).with_name('llvm-readobj.exe')
    providers, hashes = {}, {}
    for dll in Path(b['frames_DLL']).parent.glob('*.dll'):
        hashes[dll.name] = sha(dll)
        exports = subprocess.check_output([str(tool), '--coff-exports', str(dll)], text=True)
        for n in re.findall(r'^  Name: (.+)$', exports, re.M):
            providers.setdefault(n, []).append(dll.name)
    linked_providers = {}
    for arg in b['event_queues_build']['command']:
        p = Path(arg)
        if p.suffix == '.obj' and p.exists():
            for s in coff_symbols(p):
                if s['name'] in refs and s['section'] > 0:
                    linked_providers.setdefault(s['name'], []).append(dict(path=str(p), sha256=sha(p)))
    report = dict(status='original_event_paths_compiled_inventory_only', upstream_commit=PIN,
        original_source_sha256=hashlib.sha256(raw).hexdigest(),
        original_bodies_sha256={n: hashlib.sha256(v).hexdigest() for n, v in bodies.items()},
        object_sha256=sha(obj), compile_command=cmd, undefined_symbols=refs,
        exported_providers={n: providers[n] for n in refs if n in providers},
        not_exported=[n for n in refs if n not in providers], provider_sha256=hashes,
        linked_object_providers=linked_providers,
        ground_below=dict(original_sha256=hashlib.sha256(ground_body).hexdigest(),
            source_sha256=sha(ground_src), object_sha256=sha(ground_obj),
            compile_command=ground_cmd, gcc_no_floor_initialization=True,
            undefined_symbols=ground_refs),
        linked=False, executed=False, overall_completion_percent=10,
        limitations=['Export lookup alone does not prove ABI compatibility or missing definitions.',
            'Ground and player state dependencies must be integrated before full path execution.',
            'Original path completion reads flags after heap_free; verify allocator semantics before running.'])
    (d / 'inventory.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(dict(status=report['status'], references=refs, not_exported=report['not_exported'])))

if __name__ == '__main__':
    main()
