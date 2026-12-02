"""Build owner-scoped multi-block VMU transfers on the existing card store."""

import argparse
import json
from pathlib import Path
import subprocess

from build_native_aspect_window import sha


def configure(source):
    changes = (
        ('struct jp_vmu_store_info info;',
         'unsigned char *staged[JP_VMU_DRIVES];\n'
         '    uint64_t staged_writes[JP_VMU_DRIVES];\n'
         '    struct jp_vmu_store_info info;'),
        ('int jp_vmu_store_close(uint32_t drive)',
         'static void discard_staged(uint32_t drive)\n'
         '{\n'
         '    free(media.staged[drive]);\n'
         '    media.staged[drive] = NULL;\n'
         '    media.staged_writes[drive] = 0;\n'
         '}\n'
         'int jp_vmu_store_close(uint32_t drive)'),
        ('free(media.images[drive]);media.images[drive]=NULL;',
         'discard_staged(drive);\n    free(media.images[drive]);media.images[drive]=NULL;'),
        ('memcpy(out,media.images[drive]+index*JP_VMU_BLOCK_BYTES,JP_VMU_BLOCK_BYTES);',
         '\n    const unsigned char *view = media.staged[drive] ? media.staged[drive] : media.images[drive];\n'
         '    memcpy(out,view+index*JP_VMU_BLOCK_BYTES,JP_VMU_BLOCK_BYTES);'),
        ('int e=block(drive,index,in);if(e)return e;',
         'int e=block(drive,index,in);if(e)return e;\n'
         '    if (media.staged[drive]) {\n'
         '        memcpy(media.staged[drive] + index * JP_VMU_BLOCK_BYTES, in, JP_VMU_BLOCK_BYTES);\n'
         '        ++media.staged_writes[drive];\n'
         '        return JP_VMU_OK;\n'
         '    }'),
        ('int jp_vmu_checkpoint_commit(uint32_t drive, const void *base, const void *desired, size_t bytes)',
         'static int commit_checkpoint(uint32_t drive, const void *base, const void *desired, size_t bytes)'),
    )
    for old, new in changes:
        assert source.count(old) == 1, old
        source = source.replace(old, new, 1)
    return source


def build(workspace, baseline, output):
    work = workspace / 'work/sonic-adventure'
    assert output.is_relative_to(work) and not output.is_relative_to(work / 'build')
    manifest = baseline / 'build_verification.json'
    proof = json.loads(manifest.read_bytes())
    previous = baseline / 'authored_vmu_checkpoint.c'
    assert 'vmu_store_baseline_sha256' in proof and sha(Path(proof['DLL'])) == proof['DLL_sha256']
    assert sha(previous) == proof['generated_authored_source_sha256']
    hashes = dict(proof['authored_source_sha256'])
    for name, checksum in hashes.items():
        assert sha(workspace / name) == checksum, name

    native = workspace / 'outputs/sonic-adventure/native'
    extension = native / 'jp_native_vmu_operation_extension.c'
    output.mkdir()
    source = output / 'authored_vmu_operation.c'
    source.write_text(configure(previous.read_text(encoding='utf-8')) + '\n' +
                      extension.read_text(encoding='utf-8'), encoding='utf-8', newline='\n')
    obj, dll = output / 'vmu_store.obj', output / 'jp_native_vmu_store.dll'
    mapping = {str(previous): str(source), str(baseline / obj.name): str(obj), proof['DLL']: str(dll)}
    commands = [[mapping.get(arg, arg) for arg in cmd] for cmd in proof['commands']]
    assert str(source) in commands[0] and str(obj) in commands[1] and str(dll) in commands[1]
    for index, command in enumerate(commands):
        assert sha(Path(command[0])) == proof['compiler_sha256']
        result = subprocess.run(command, cwd=workspace, capture_output=True)
        log = result.stdout + result.stderr
        (output / f'build_{index}.txt').write_bytes(log)
        assert result.returncode == 0 and not log, log.decode(errors='replace')

    for path in (extension, native / 'jp_native_vmu_operation.h', Path(__file__).resolve()):
        hashes[path.relative_to(workspace).as_posix()] = sha(path)
    result = dict(proof, commands=commands, DLL=str(dll), DLL_sha256=sha(dll), object_sha256=sha(obj),
                  authored_source_sha256=hashes, generated_authored_source_sha256=sha(source),
                  vmu_checkpoint_baseline_sha256=sha(manifest))
    (output / 'build_verification.json').write_text(json.dumps(result, indent=2) + '\n')
    print('Staged VMU block operations compiled')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'baseline', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    build(args.workspace.resolve(), args.baseline.resolve(), args.output.resolve())
