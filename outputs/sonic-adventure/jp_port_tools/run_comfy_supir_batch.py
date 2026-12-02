"""Run local texture jobs in one ComfyUI-SUPIR session with resumable results."""

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from PIL import Image

from probe_comfy_supir import build_prompt, digest, local_comfy, node, run_comfy_prompt
from supir_texture_bridge import batch_jobs, read_job, validate_batch_result


def checkpoints(checkout):
    directory = checkout / 'models/checkpoints'
    names = ('sd_xl_base_1.0.safetensors', 'SUPIR-v0F_fp16.safetensors')
    return {name: digest(directory / name) for name in names}


def commit(directory):
    return subprocess.check_output(['git', '-C', str(directory), 'rev-parse', 'HEAD'], text=True).strip()


def prepare_image(original, working_side, destination):
    width = max(1, round(working_side * original.width / max(original.size)))
    height = max(1, round(working_side * original.height / max(original.size)))
    offset_x, offset_y = (working_side - width) // 2, (working_side - height) // 2
    rgb = original.convert('RGB')
    canvas = Image.new('RGB', (working_side, working_side), rgb.getpixel((0, 0)))
    canvas.paste(rgb.resize((width, height), Image.Resampling.BICUBIC), (offset_x, offset_y))
    canvas.save(destination)
    return dict(width=width, height=height, x=offset_x, y=offset_y)


def generate(item, runtime, staging_root, destination, settings):
    directory, size, expected = item
    identity, _, original = read_job(directory, expected['job_sha256'])
    stage = Path(tempfile.mkdtemp(prefix='.comfy-texture-', dir=staging_root))
    filename = f'{identity.sha256}.png'
    crop = prepare_image(original, settings['side'], runtime['root'] / 'input' / filename)
    prompt = build_prompt(filename, settings['side'], settings['steps'], 'RestoreEDMSampler',
                          size, settings['restore_cfg'])
    prompt['13'] = node('ImageCrop', image=['9', 0], **crop)
    prompt['11']['inputs']['image'] = ['13', 0]
    del prompt['12']
    (stage / 'prompt.json').write_text(json.dumps(prompt, indent=2), encoding='utf-8')
    path = run_comfy_prompt(runtime['base'], runtime['process'], prompt, stage / 'history.json',
                            runtime['root'] / 'images', size)
    output = stage / 'output'
    output.mkdir()
    final = output / 'texture_0.png'
    shutil.copyfile(path, final)
    receipt = expected | settings | dict(output_sha256=digest(final), prompt_sha256=digest(stage / 'prompt.json'))
    (stage / 'run.json').write_text(json.dumps(receipt, indent=2) + '\n', encoding='utf-8')
    validate_batch_result(stage, size, receipt)
    stage.rename(destination)
    return dict(identity=identity.sha256, status='generated', output=str(destination / 'output/texture_0.png'))


def run_batch(jobs, checkout, python, result, port, side, steps, restore_cfg):
    results, pending = [], []
    node_checkout = checkout / 'custom_nodes/ComfyUI-SUPIR'
    shared = dict(engine='comfyui-supir', receipt_version=1, side=side, steps=steps, restore_cfg=restore_cfg,
                  backend_commit=commit(checkout), wrapper_commit=commit(node_checkout),
                  checkpoint_sha256=checkpoints(checkout),
                  probe_sha256=digest(Path(__file__).with_name('probe_comfy_supir.py')),
                  batch_runner_sha256=digest(Path(__file__)))
    for identity, (directory, size, provenance) in batch_jobs(jobs).items():
        destination = result / identity
        receipt_fields = dict(job_sha256=provenance['job_sha256'])
        if not destination.exists():
            pending.append((identity, directory, size, receipt_fields))
            continue
        try:
            png, _ = validate_batch_result(destination, size, shared | receipt_fields)
        except (OSError, ValueError) as error:
            results.append(dict(identity=identity, status='failed', error=str(error)))
        else:
            results.append(dict(identity=identity, status='reused', output=str(png)))
    if not pending:
        return results

    result.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix='.comfy-session-', dir=result))
    with local_comfy(checkout, root, python, port) as (base, process):
        runtime = dict(root=root, base=base, process=process)
        for identity, directory, size, fields in pending:
            try:
                row = generate((directory, size, fields), runtime, result, result / identity, shared)
            except (OSError, ValueError, RuntimeError) as error:
                row = dict(identity=identity, status='failed', error=str(error), log=str(root / 'comfy.log'))
            results.append(row)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('jobs', 'checkout', 'python', 'result'):
        parser.add_argument('--' + name, required=True, type=Path)
    parser.add_argument('--port', type=int, default=8227)
    parser.add_argument('--side', type=int, choices=(128, 256, 512), default=128)
    parser.add_argument('--steps', type=int, default=12)
    parser.add_argument('--restore-cfg', type=float, default=1.0)
    args = parser.parse_args()
    if not (1024 <= args.port <= 65535 and 3 <= args.steps <= 4096 and -1 <= args.restore_cfg <= 20):
        parser.error('Check the port, step count and restoration guidance.')
    try:
        records = run_batch(args.jobs.resolve(), args.checkout.resolve(), args.python.resolve(),
                            args.result.resolve(), args.port, args.side, args.steps, args.restore_cfg)
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
        parser.exit(1, f'Could not run the local SUPIR batch. {error}\n')
    print(json.dumps(records, indent=2))
    raise SystemExit(int(any(row['status'] == 'failed' for row in records)))


if __name__ == '__main__':
    main()
