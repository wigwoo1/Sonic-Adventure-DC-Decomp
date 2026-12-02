"""Rebuild the PVM memory owner with small VQ normalization."""

import argparse
import json
from pathlib import Path
import shutil
import subprocess

from build_native_aspect_window import sha
from build_native_texture_runtime import function


def build(workspace, baseline, source_baseline, renderer_manifest, output):
    work = workspace / 'work/sonic-adventure'
    if not output.is_relative_to(work) or output.is_relative_to(work / 'build'):
        raise ValueError('Use a fresh private build directory')
    baseline_manifest = baseline / 'build_verification.json'
    proof = json.loads(baseline_manifest.read_bytes())
    renderer = json.loads(renderer_manifest.read_bytes())
    assert proof['exit_code'] == proof['diagnostic_bytes'] == 0
    compile_command = list(proof['commands'][0]['command'])
    assert sha(Path(compile_command[0])) == proof['compiler_sha256']
    for entry in ('frames_DLL', 'DLL', 'GPU_DLL'):
        assert sha(Path(proof[entry])) == proof[entry + '_sha256'], entry
    gpu_source = Path(renderer['GPU_DLL'])
    assert sha(gpu_source) == renderer['GPU_DLL_sha256']
    original_memory = baseline / 'memory_pvm.obj'
    assert sha(original_memory) == proof['production_objects_sha256'][original_memory.name]
    for path, digest in proof['kept_frame_owner_objects_sha256'].items():
        assert sha(Path(path)) == digest, path

    native = workspace / 'outputs/sonic-adventure/native'
    upload = native / 'jp_native_texture_upload.c'
    pvm = native / 'jp_native_pvm_extension.c'
    for path in (upload, pvm):
        relative = path.relative_to(workspace).as_posix()
        assert sha(source_baseline / path.name) == proof['authored_source_sha256'][relative], relative
    raw = upload.read_bytes()
    guard = proof['authored_shutdown_guard']
    old, new = guard['old'].encode(), guard['new'].encode()
    shutdown = function(raw, 'jp_memory_shutdown')
    assert shutdown.count(old) == 1
    output.mkdir()
    (output / 'frames').mkdir()
    authored = output / 'authored_pvm_memory.c'
    authored.write_bytes(b'__declspec(dllexport) int jp_pvm_destination_active(void);\n' +
                         raw.replace(shutdown, shutdown.replace(old, new)) + b'\n' + pvm.read_bytes())
    replacement = output / original_memory.name
    compile_command[compile_command.index('-c') + 1] = str(authored)
    compile_command[compile_command.index('-o') + 1] = str(replacement)

    link = list(proof['commands'][-1]['command'])
    assert link.count(str(original_memory)) == 1 and link[link.index('-o') + 1] == proof['frames_DLL']
    dll = output / 'frames/jp_native_frames.dll'
    link[link.index(str(original_memory))] = str(replacement)
    link[link.index('-o') + 1] = str(dll)
    commands = []
    for i, command in enumerate((compile_command, link)):
        result = subprocess.run(command, cwd=workspace, capture_output=True)
        log = result.stdout + result.stderr
        (output / f'build_{i}.txt').write_bytes(log)
        assert result.returncode == 0 and not log, log.decode(errors='replace')
        commands.append(dict(command=command, exit_code=result.returncode, diagnostic_bytes=len(log)))
    assert sha(original_memory) == proof['production_objects_sha256'][original_memory.name]

    # The frozen presenter imports the canonical window DLL name. Build the
    # private graph with that name and the qualified renderer's exact bytes.
    gpu = output / Path(proof['GPU_DLL']).name
    shutil.copyfile(gpu_source, gpu)
    assert sha(gpu) == renderer['GPU_DLL_sha256']
    result = dict(commands=commands, exit_code=0, diagnostic_bytes=0, frames_DLL=str(dll),
                  frames_DLL_sha256=sha(dll), GPU_DLL=str(gpu), GPU_DLL_sha256=renderer['GPU_DLL_sha256'],
                  DLL=proof['DLL'], DLL_sha256=proof['DLL_sha256'],
                  baseline_build_sha256=sha(baseline_manifest), memory_owner_sha256=sha(replacement),
                  renderer_manifest_sha256=sha(renderer_manifest),
                  authored_source_sha256={f.relative_to(workspace).as_posix():sha(f)
                                          for f in (upload, pvm, Path(__file__).resolve())},
                  retail_assets_embedded=False, artifact_publishable=False, playable=False)
    (output / 'build_verification.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print('Rebuilt the Windows PVM memory owner with small VQ normalization.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'baseline', 'source-baseline', 'renderer-manifest', 'output'):
        parser.add_argument('--' + name, required=True, type=Path)
    args = parser.parse_args()
    build(args.workspace.resolve(), args.baseline.resolve(), args.source_baseline.resolve(),
          args.renderer_manifest.resolve(), args.output.resolve())
