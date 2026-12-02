"""Wire VMU data and executable write commands to staged card operations."""

import argparse
import json
from pathlib import Path
import subprocess

from build_native_aspect_window import sha


def build(workspace, upstream, baseline, operations, output):
    work = workspace / 'work/sonic-adventure'
    assert output.is_relative_to(work) and not output.is_relative_to(work / 'build')
    baseline_manifest = baseline / 'build_verification.json'
    operation_manifest = operations / 'build_verification.json'
    proof = json.loads(baseline_manifest.read_bytes())
    transaction = json.loads(operation_manifest.read_bytes())
    assert 'vmu_checkpoint_baseline_sha256' in transaction
    assert sha(Path(proof['DLL'])) == proof['DLL_sha256']
    assert sha(Path(transaction['DLL'])) == transaction['DLL_sha256']
    operation_obj = operations / 'vmu_store.obj'
    assert sha(operation_obj) == transaction['object_sha256']
    hashes = {**proof['authored_source_sha256'], **transaction['authored_source_sha256']}
    for name, checksum in hashes.items():
        assert sha(workspace / name) == checksum, name
    for name, checksum in proof['original_source_sha256'].items():
        assert sha(upstream / name) == checksum, name

    native = workspace / 'outputs/sonic-adventure/native'
    adapter = native / 'jp_native_vmu_save_operation.c'
    output.mkdir()
    generated = {}
    for name, checksum in proof['generated_source_sha256'].items():
        original = baseline / name
        assert sha(original) == checksum, name
        private_source = output / name
        private_source.parent.mkdir(parents=True, exist_ok=True)
        raw = original.read_bytes()
        if original.name == 'external_vmscmd.c':
            prefix = (b'#include <sg_xpt.h>\n#include <shinobi.h>\n'
                      b'Sint32 jp_vmu_save_file_operation(Sint32, const char *, const void *,'
                      b' Uint32, BUS_TIME *, Sint32);\n'
                      b'Sint32 jp_vmu_save_exec_operation(Sint32, const char *, const void *,'
                      b' Uint32, BUS_TIME *, Sint32);\n'
                      b'Sint32 jp_vmu_load_file_operation(Sint32, const char *, void *, Uint32);\n'
                      b'Sint32 jp_vmu_rewrite_exec_operation(Sint32, const char *, const void *, Uint32, Uint32);\n')
            for sdk, adapter_call in ((b'vmsfs_load_file', b'jp_vmu_load_file_operation'),
                                      (b'vmsfs_save_file', b'jp_vmu_save_file_operation'),
                                      (b'vmsfs_save_exec_file', b'jp_vmu_save_exec_operation'),
                                      (b'vmsfs_rewrite_exec_file', b'jp_vmu_rewrite_exec_operation')):
                call = b'err = ' + sdk + b'('
                assert raw.count(call) == 1, call
                raw = raw.replace(call, b'err = ' + adapter_call + b'(', 1)
            raw = prefix + raw
        private_source.write_bytes(raw)
        generated[name] = sha(private_source)

    commands = []
    for entry in proof['commands'][:-1]:
        original = entry['command']
        commands.append([arg.replace(str(baseline), str(output)) for arg in original])
    command_recipe = next(cmd for cmd in commands if str(output / 'external_vmscmd.c') in cmd)
    adapter_obj = output / 'jp_native_vmu_save_operation.obj'
    commands.append(command_recipe[:command_recipe.index('-c')] + ['-c', str(adapter), '-o', str(adapter_obj)])
    host_recipe = next(cmd for cmd in commands if str(native / 'jp_native_fibers.c') in cmd)
    handoff = native / 'jp_native_vmu_handoff.c'
    handoff_obj = output / 'jp_native_vmu_handoff.obj'
    commands.append(host_recipe[:host_recipe.index('-c')] + ['-c', str(handoff), '-o', str(handoff_obj)])
    link = [arg.replace(str(baseline), str(output)) for arg in proof['commands'][-1]['command']]
    store = [i for i, arg in enumerate(link) if Path(arg).name == 'vmu_store.obj']
    assert len(store) == 1
    assert sha(workspace / link[store[0]]) == proof['store_object_sha256']
    link[store[0]:store[0]+1] = [str(operation_obj), str(adapter_obj), str(handoff_obj)]
    link.append('-luser32')
    commands.append(link)

    for index, command in enumerate(commands):
        assert sha(Path(command[0])) == transaction['compiler_sha256']
        result = subprocess.run(command, cwd=workspace, capture_output=True)
        log = result.stdout + result.stderr
        (output / f'build_{index}.txt').write_bytes(log)
        assert result.returncode == 0 and not log, log.decode(errors='replace')
    for name, checksum in proof['original_source_sha256'].items():
        assert sha(upstream / name) == checksum, name
    for path in (adapter, native / 'jp_native_vmu_transfer.h', handoff,
                 native / 'jp_native_vmu_handoff.h', native / 'jp_native_vmu_handoff_internal.h',
                 Path(__file__).resolve()):
        hashes[path.relative_to(workspace).as_posix()] = sha(path)
    dll = output / 'jp_native_vmu_fs.dll'
    result = dict(proof, commands=commands, DLL=str(dll), DLL_sha256=sha(dll),
                  generated_source_sha256=generated, authored_source_sha256=hashes,
                  store_object_sha256=sha(operation_obj), sdk_baseline_sha256=sha(baseline_manifest),
                  vmu_operation_manifest_sha256=sha(operation_manifest), artifact_publishable=False)
    (output / 'build_verification.json').write_text(json.dumps(result, indent=2) + '\n')
    print('VMU filesystem linked with staged data saves and executable writes')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'upstream', 'baseline', 'operations', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    build(*(getattr(args, name).resolve() for name in ('workspace', 'upstream', 'baseline', 'operations', 'output')))
