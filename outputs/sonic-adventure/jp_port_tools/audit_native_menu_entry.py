"""Compile the pinned original menu entry and audit current native providers."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess

from build_native_renderer_object_v3 import coff_symbols
from build_native_texture_runtime import function
from native_movie_plan import PIN


def audit(workspace, upstream, baseline, output):
    workspace, upstream, baseline, output = [p.resolve() for p in (workspace, upstream, baseline, output)]
    if output.exists() or not output.is_relative_to(workspace / 'work/sonic-adventure'):
        raise ValueError('Choose a new private work directory.')
    project = workspace / 'outputs/sonic-adventure'
    prior = json.loads((project / 'analysis/jp_native_game_mode_link_frontier.json').read_text())
    base = json.loads((baseline / 'build_verification.json').read_text())
    relative = 'src/progress/demo.c'
    raw = (upstream / relative).read_bytes()
    assert raw == subprocess.check_output(['git', '-C', str(upstream), 'show', PIN + ':' + relative])
    body = function(raw, 'menu_begin')
    includes = b'\n'.join(re.findall(rb'^#include [^\r\n]+\.(?:h)[">]', raw, re.M))
    output.mkdir(parents=True)
    source, obj = output / 'external_menu_begin.c', output / 'menu_begin.obj'
    source.write_bytes(includes + b'\n' + body)
    command = prior['compile_command'][:prior['compile_command'].index('-c')]
    command = [word for word in command if word != '-Wno-return-mismatch']
    command += ['-c', str(source), '-o', str(obj)]
    subprocess.run(command, check=True)
    imports = sorted({row['name'] for row in coff_symbols(obj)
                      if row['section'] == 0 and row['name'] != '.file'})
    reader = Path(command[0]).with_name('llvm-readobj.exe')
    providers = {}
    hashes = {}
    for path in sorted({v for v in base.values() if isinstance(v, str) and v.endswith('.dll')}):
        data = subprocess.check_output([str(reader), '--coff-exports', path])
        names = {n.decode() for n in re.findall(rb'^  Name: (\S+)$', data, re.M)}
        hashes[path] = hashlib.sha256(Path(path).read_bytes()).hexdigest()
        for name in imports:
            if name in names:
                providers.setdefault(name, []).append(path)
    report = dict(upstream_commit=PIN, original_body_unchanged=True,
                  original_body_sha256=hashlib.sha256(body).hexdigest(),
                  original_source_sha256=hashlib.sha256(raw).hexdigest(),
                  compile_command=command, private_object_sha256=hashlib.sha256(obj.read_bytes()).hexdigest(),
                  imports=imports, providers=providers,
                  missing=[name for name in imports if name not in providers],
                  provider_sha256=hashes, linked=False, runtime_verified=False,
                  playable=False, overall_completion_percent=10)
    (output / 'audit.json').write_text(json.dumps(report, indent=2) + '\n')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'upstream', 'baseline', 'output', 'report'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    result = audit(args.workspace, args.upstream, args.baseline, args.output)
    with args.report.open('x') as stream:
        json.dump(result, stream, indent=2)
        stream.write('\n')
    print(json.dumps(dict(imports=len(result['imports']), missing=result['missing'])))
