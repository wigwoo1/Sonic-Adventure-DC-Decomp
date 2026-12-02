"""Build the authored render scale extension using the qualified aspect build."""

import argparse
import json
from pathlib import Path
import subprocess

from build_native_aspect_window import sha


def build(workspace, baseline, output):
    work = workspace / 'work/sonic-adventure'
    assert output.is_relative_to(work) and not output.is_relative_to(work / 'build')
    native = workspace / 'outputs/sonic-adventure/native'
    manifest = baseline / 'build_verification.json'
    proof = json.loads(manifest.read_bytes())
    assert proof['status'] == 'aspect_compositor_compiled'
    for name, checksum in proof['authored_source_sha256'].items():
        assert sha(workspace / name) == checksum, name
    for name, checksum in proof['existing_objects_sha256'].items():
        assert sha(Path(name)) == checksum, name
    commands = proof['commands']
    assert all(sha(Path(command[0])) == proof['compiler_sha256'] for command in commands)
    frames = Path(proof['frames_DLL'])
    assert sha(frames) == proof['frames_DLL_sha256']
    previous = baseline / 'authored_GPU_aspect_window.c'
    assert sha(previous) == proof['generated_authored_source_sha256']
    extension = native / 'jp_native_scaled_window_extension.c'
    raw = previous.read_text(encoding='utf-8')
    base, marker, aspect = raw.partition('/* Appended to the authored direct-window renderer. */')
    assert marker
    substitutions = {
        'const struct jp_video_snapshot *snapshot;unsigned window_refs,closing;':
            'const struct jp_video_snapshot *snapshot;unsigned window_refs,closing;\n'
            '    ID3D11VertexShader *scale_vs;ID3D11PixelShader *scale_ps;',
        'if(g->ps)ID3D11PixelShader_Release(g->ps);':
            'if(g->scale_vs)ID3D11VertexShader_Release(g->scale_vs);\n'
            '    if(g->scale_ps)ID3D11PixelShader_Release(g->scale_ps);\n'
            '    if(g->ps)ID3D11PixelShader_Release(g->ps);',
    }
    for old, new in substitutions.items():
        assert base.count(old) == 1
        base = base.replace(old, new)
    substitutions = {
        'int jp_window_render_aspect_frame(': 'int jp_window_render_scaled_frame(',
        '    struct jp_window_rect *content,': '    uint32_t scale_percent, struct jp_window_rect *content,',
        '((aspect_width == 0) != (aspect_height == 0)))':
            '((aspect_width == 0) != (aspect_height == 0)) || scale_percent < 1 || scale_percent > 100)',
        '    if (rect.width == window->width && rect.height == window->height) {':
            '    const uint32_t scaled_width = rect.width * scale_percent / 100;\n'
            '    const uint32_t scaled_height = rect.height * scale_percent / 100;\n'
            '    const uint32_t width = scaled_width ? scaled_width : 1;\n'
            '    const uint32_t height = scaled_height ? scaled_height : 1;\n'
            '    const int scaled = width != rect.width || height != rect.height;\n'
            '    if (!scaled && rect.width == window->width && rect.height == window->height) {',
        '(size_t)rect.width * rect.height * 4':
            '(size_t)width * height * 4 + (scaled ? sizeof(struct scale_parameters) : 0)',
        '.Width = rect.width, .Height = rect.height,': '.Width = width, .Height = height,',
        '.BindFlags = D3D11_BIND_RENDER_TARGET,':
            '.BindFlags = D3D11_BIND_RENDER_TARGET | (scaled ? D3D11_BIND_SHADER_RESOURCE : 0),',
        'config.width = rect.width;\n        config.height = rect.height;':
            'config.width = width;\n        config.height = height;',
        '        if (!code) {\n            const FLOAT black':
            '        if (!code && scaled) {\n'
            '            hr = composite_scale(gpu, target, back_view, &rect, width, height);\n'
            '            code = fail(failure, FAILED(hr) ? JP_GPU_API : JP_GPU_OK, 0, hr);\n'
            '        } else if (!code) {\n            const FLOAT black',
        '            if (!code) {\n                result.accounted_payload_bytes += target_bytes;\n'
        '                *report = result;\n                *content = rect;\n            }':
            '        }\n        if (!code) {\n            result.accounted_payload_bytes += target_bytes;\n'
            '            *report = result;\n            *content = rect;',
    }
    for old, new in substitutions.items():
        assert aspect.count(old) == 1, old
        aspect = aspect.replace(old, new)

    output.mkdir()
    combined = output / 'authored_GPU_scaled_window.c'
    combined.write_text(base + extension.read_text(encoding='utf-8') + '\n' + marker + aspect,
                        encoding='utf-8')
    obj = output / 'gpu_window.obj'
    dll = output / 'jp_native_window.dll'
    replacements = {str(previous): str(combined), str(baseline / obj.name): str(obj),
                    proof['DLL']: str(dll)}
    translated = [[replacements.get(arg, arg) for arg in command] for command in commands]
    assert str(combined) in translated[0] and str(obj) in translated[1] and str(dll) in translated[1]
    for index, command in enumerate(translated):
        result = subprocess.run(command, capture_output=True)
        log = result.stdout + result.stderr
        (output / f'build_{index}.txt').write_bytes(log)
        assert result.returncode == 0 and not log, log.decode(errors='replace')

    hashes = dict(proof['authored_source_sha256'])
    for path in (extension, native / 'jp_native_scaled_window.h', Path(__file__).resolve()):
        hashes[path.relative_to(workspace).as_posix()] = sha(path)
    result = dict(proof, commands=translated, DLL=str(dll), DLL_sha256=sha(dll),
                  authored_source_sha256=hashes, generated_authored_source_sha256=sha(combined),
                  production_object_sha256=sha(obj), scale_base_manifest_sha256=sha(manifest))
    (output / 'build_verification.json').write_text(json.dumps(result, indent=2) + '\n')
    print('Scaled renderer compiled')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'baseline', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    build(args.workspace.resolve(), args.baseline.resolve(), args.output.resolve())
