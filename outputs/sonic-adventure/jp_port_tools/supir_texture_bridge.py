"""Export a local texture, run pinned SUPIR, and import the reviewed PNG."""

import argparse
import ctypes as C
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import subprocess

from PIL import Image

from hd_texture_catalog import SURFACE_MASK, TextureCatalog, TextureIdentity, rgba_size
from native_packet_test_support import bind
from verify_native_texels import Level


SUPIR_REVISION = 'bda91af2000042f8bedfec8897d92917e67c1d88'
SUPIR_ENTRY_SHA256 = 'e98976376d3dca2664bb23b5f9688857aadeeaba81a47dc06e10b20f670715d9'


def sha(path):
    with path.open('rb') as file:
        return hashlib.file_digest(file, 'sha256').hexdigest()


def dimensions(identity, scale):
    if type(scale) is not int or scale < 2:
        raise ValueError('Choose an integer upscale factor of at least 2')
    rgba_size(identity.width, identity.height)
    width, height = identity.width * scale, identity.height * scale
    rgba_size(width, height)
    return width, height


def prepare_job(identity, source, scale, directory):
    dimensions(identity, scale)
    if source.size != (identity.width, identity.height):
        raise ValueError('The source PNG dimensions differ from the catalog identity')
    TextureCatalog(directory).path(identity)  # Validate the content ID before writing files.
    directory.mkdir()
    png = directory / 'source.png'
    source.convert('RGBA').save(png)
    manifest = dict(version=1, identity=asdict(identity), scale=scale, source_sha256=sha(png))
    (directory / 'job.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')


def export_frame_texture(reader, frame, tsp, tcw, directory, scale=2, palette=(), stride=0):
    identity = reader.identify(frame, tsp, tcw, palette, stride)
    if identity is None:
        raise ValueError('The retained texture surface or its palette cannot be identified')
    dimensions(identity, scale)
    source_size = C.c_size_t()
    address = reader.surface(frame, tcw & SURFACE_MASK, C.byref(source_size))
    decode = bind(reader.decoder.dll, 'jp_texel_decode', C.c_int,
                  C.c_uint32, C.c_uint32, C.c_uint, C.c_uint, C.c_void_p, C.c_size_t,
                  C.POINTER(C.c_uint32), C.c_size_t, C.c_void_p, C.c_size_t, C.POINTER(Level))
    palette_words = (C.c_uint32 * len(palette))(*palette) if len(palette) else None
    pixels = C.create_string_buffer(rgba_size(identity.width, identity.height))
    level = Level()
    status = decode(tsp, tcw, 0, stride, address, source_size.value, palette_words, len(palette),
                    pixels, len(pixels), C.byref(level))
    if status != 0 or (level.width, level.height) != (identity.width, identity.height):
        raise ValueError(f'The native decoder could not export this surface ({status})')
    source = Image.frombytes('RGBA', (identity.width, identity.height), pixels.raw)
    prepare_job(identity, source, scale, directory)
    return identity


def read_job(directory):
    job = json.loads((directory / 'job.json').read_bytes())
    if job['version'] != 1:
        raise ValueError('Unknown texture job version')
    identity = TextureIdentity(**job['identity'])
    size = dimensions(identity, job['scale'])
    source = directory / 'source.png'
    if sha(source) != job['source_sha256']:
        raise ValueError('The source texture has changed since export')
    with Image.open(source, formats=['PNG']) as original:
        if original.mode != 'RGBA' or original.size != (identity.width, identity.height):
            raise ValueError('Unexpected source PNG dimensions or mode')
        return identity, size, original.copy()


def supir_command(directory, checkout, python, result, variant, steps, seed):
    entry = checkout / 'test.py'
    if sha(entry) != SUPIR_ENTRY_SHA256:
        raise ValueError(f'SUPIR test.py differs from the supported upstream revision {SUPIR_REVISION}')
    if variant not in ('F', 'Q') or not 1 <= steps <= 1000:
        raise ValueError('Choose SUPIR model F or Q and between 1 and 1000 steps')
    identity, size, original = read_job(directory)
    result.mkdir()
    inputs = result / 'input'
    inputs.mkdir()
    original.convert('RGB').save(inputs / 'texture.png')
    return [str(python), str(entry), '--img_dir', str(inputs), '--save_dir', str(result / 'output'),
            '--upscale', str(size[0] // identity.width), '--SUPIR_sign', variant, '--seed', str(seed),
            '--edm_steps', str(steps), '--num_samples', '1', '--no_llava', '--loading_half_params',
            '--use_tile_vae', '--a_prompt', 'Preserve the source colors, composition and edges.',
            '--n_prompt', '']


def run_supir(directory, checkout, python, result, variant='F', steps=30, seed=1234):
    command = supir_command(directory, checkout, python, result, variant, steps, seed)
    with (result / 'supir.log').open('wb') as log:
        subprocess.run(command, check=True, cwd=checkout, stdout=log, stderr=subprocess.STDOUT)
    rendered = result / 'output' / 'texture_0.png'
    _, size, _ = read_job(directory)
    with Image.open(rendered, formats=['PNG']) as image:
        if image.size != size:
            raise ValueError(f'SUPIR returned {image.size}, expected {size}')
        image.verify()
    run = dict(revision=SUPIR_REVISION, test_py_sha256=SUPIR_ENTRY_SHA256, variant=variant,
               steps=steps, seed=seed, output_sha256=sha(rendered),
               job_sha256=sha(directory / 'job.json'))
    (result / 'run.json').write_text(json.dumps(run, indent=2) + '\n', encoding='utf-8')
    return rendered


def import_replacement(directory, rendered, catalog):
    identity, requested_size, original = read_job(directory)
    with Image.open(rendered, formats=['PNG']) as output:
        if output.size != requested_size:
            raise ValueError(f'The replacement must have dimensions {requested_size}')
        replacement = output.convert('RGB')
    # Official SUPIR only conditions on RGB. Preserve the original opacity and
    # scale it separately so transparent texels never become opaque by inference.
    alpha = original.getchannel('A').resize(requested_size, Image.Resampling.NEAREST)
    replacement.putalpha(alpha)
    catalog.install(identity, *requested_size, replacement.tobytes())
    return catalog.path(identity)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subcommands = parser.add_subparsers(dest='action', required=True)
    run = subcommands.add_parser('run', help='Run the upstream CLI in a configured SUPIR environment')
    for option in ('job', 'checkout', 'python', 'result'):
        run.add_argument('--' + option, required=True, type=Path)
    run.add_argument('--variant', choices=['F', 'Q'], default='F')
    run.add_argument('--steps', type=int, default=30)
    run.add_argument('--seed', type=int, default=1234)
    install = subcommands.add_parser('import', help='Import a reviewed PNG into the local catalog')
    for option in ('job', 'png', 'catalog'):
        install.add_argument('--' + option, required=True, type=Path)
    args = parser.parse_args()
    if args.action == 'run':
        print(run_supir(args.job.resolve(), args.checkout.resolve(), args.python.resolve(),
                        args.result.resolve(), args.variant, args.steps, args.seed))
    else:
        print(import_replacement(args.job.resolve(), args.png.resolve(), TextureCatalog(args.catalog.resolve())))


if __name__ == '__main__':
    main()
