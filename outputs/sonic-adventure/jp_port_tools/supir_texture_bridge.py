"""Export a local texture, run pinned SUPIR, and import the reviewed PNG."""

import argparse
import ctypes as C
from dataclasses import asdict
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import tempfile

from PIL import Image

from hd_texture_catalog import SURFACE_MASK, TextureCatalog, TextureIdentity, rgba_size
from native_packet_test_support import bind
from verify_native_texels import Level


SUPIR_REVISION = 'bda91af2000042f8bedfec8897d92917e67c1d88'
SUPIR_ENTRY_SHA256 = 'e98976376d3dca2664bb23b5f9688857aadeeaba81a47dc06e10b20f670715d9'
DEFAULT_MIN_SIZE = 1024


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
    export_identified_texture(reader, frame, tsp, tcw, identity, directory, scale, palette, stride)
    return identity


def export_identified_texture(reader, frame, tsp, tcw, identity, directory, scale, palette, stride):
    source_size = C.c_size_t()
    address = reader.surface(frame, tcw & SURFACE_MASK, C.byref(source_size))
    export_surface(reader, tsp, tcw, address, source_size.value, identity, directory, scale, palette, stride)


def export_surface(reader, tsp, tcw, address, source_size, identity, directory, scale, palette, stride):
    dimensions(identity, scale)
    decode = bind(reader.decoder.dll, 'jp_texel_decode', C.c_int,
                  C.c_uint32, C.c_uint32, C.c_uint, C.c_uint, C.c_void_p, C.c_size_t,
                  C.POINTER(C.c_uint32), C.c_size_t, C.c_void_p, C.c_size_t, C.POINTER(Level))
    palette_words = (C.c_uint32 * len(palette))(*palette) if len(palette) else None
    pixels = C.create_string_buffer(rgba_size(identity.width, identity.height))
    level = Level()
    status = decode(tsp, tcw, 0, stride, address, source_size, palette_words, len(palette),
                    pixels, len(pixels), C.byref(level))
    if status != 0 or (level.width, level.height) != (identity.width, identity.height):
        raise ValueError(f'The native decoder could not export this surface ({status})')
    source = Image.frombytes('RGBA', (identity.width, identity.height), pixels.raw)
    prepare_job(identity, source, scale, directory)


def ensure_surface_job(reader, tsp, tcw, address, source_size, identity, jobs, scale, palette, stride):
    destination = jobs / identity.sha256
    expected_size = dimensions(identity, scale)
    if destination.exists():
        existing_identity, existing_size, _ = read_job(destination)
        if existing_identity != identity or existing_size != expected_size:
            raise ValueError('Existing texture job has a different identity or upscale factor')
        return 'reused'
    with tempfile.TemporaryDirectory(prefix='.capture-', dir=jobs) as folder:
        stage = Path(folder) / 'job'
        export_surface(reader, tsp, tcw, address, source_size, identity, stage, scale, palette, stride)
        stage.rename(destination)
    return 'exported'


def export_frame_jobs(reader, frame, budget, jobs, scale=2, palette=(), stride=0):
    references = reader.references(frame, budget)
    jobs.mkdir(parents=True, exist_ok=True)
    records = []
    seen = {}
    for tsp, tcw in references:
        binding = dict(tsp=tsp, tcw=tcw)
        identity = reader.identify(frame, tsp, tcw, palette, stride)
        if identity is None:
            records.append(dict(status='unidentified', bindings=[binding]))
            continue
        if identity in seen:
            seen[identity]['bindings'].append(binding)
            continue

        destination = jobs / identity.sha256
        record = dict(identity=identity.sha256, job=str(destination), bindings=[binding])
        seen[identity] = record
        records.append(record)
        try:
            size = C.c_size_t()
            address = reader.surface(frame, tcw & SURFACE_MASK, C.byref(size))
            record['status'] = ensure_surface_job(reader, tsp, tcw, address, size.value,
                                                  identity, jobs, scale, palette, stride)
        except (OSError, ValueError) as error:
            record.update(status='failed', error=str(error))
    return records


def read_job(directory, approved_sha256=None):
    manifest = (directory / 'job.json').read_bytes()
    if approved_sha256 is not None and hashlib.sha256(manifest).hexdigest() != approved_sha256:
        raise ValueError('The source job changed during import')
    job = json.loads(manifest)
    if job['version'] != 1:
        raise ValueError('Unknown texture job version')
    identity = TextureIdentity(**job['identity'])
    TextureCatalog(directory).path(identity)
    size = dimensions(identity, job['scale'])
    source = (directory / 'source.png').read_bytes()
    if hashlib.sha256(source).hexdigest() != job['source_sha256']:
        raise ValueError('The source texture has changed since export')
    with Image.open(BytesIO(source), formats=['PNG']) as original:
        if original.mode != 'RGBA' or original.size != (identity.width, identity.height):
            raise ValueError('Unexpected source PNG dimensions or mode')
        return identity, size, original.copy()


def validate_inference_options(variant, steps, min_size):
    if variant not in ('F', 'Q') or not 1 <= steps <= 1000:
        raise ValueError('Choose SUPIR model F or Q and between 1 and 1000 steps')
    if type(min_size) is not int or min_size < 64:
        raise ValueError('SUPIR minimum working size must be an integer of at least 64 pixels')


def supir_command(directory, checkout, python, result, variant, steps, seed, min_size=DEFAULT_MIN_SIZE):
    entry = checkout / 'test.py'
    if sha(entry) != SUPIR_ENTRY_SHA256:
        raise ValueError(f'SUPIR test.py differs from the supported upstream revision {SUPIR_REVISION}')
    validate_inference_options(variant, steps, min_size)
    identity, size, original = read_job(directory)
    result.mkdir()
    inputs = result / 'input'
    inputs.mkdir()
    original.convert('RGB').save(inputs / 'texture.png')
    return [str(python), str(entry), '--img_dir', str(inputs), '--save_dir', str(result / 'output'),
            '--upscale', str(size[0] // identity.width), '--SUPIR_sign', variant, '--seed', str(seed),
            '--edm_steps', str(steps), '--min_size', str(min_size), '--num_samples', '1',
            '--no_llava', '--loading_half_params',
            '--use_tile_vae', '--a_prompt', 'Preserve the source colors, composition and edges.',
            '--n_prompt', '']


def run_supir(directory, checkout, python, result, variant='F', steps=30, seed=1234, min_size=DEFAULT_MIN_SIZE):
    command = supir_command(directory, checkout, python, result, variant, steps, seed, min_size)
    with (result / 'supir.log').open('wb') as log:
        subprocess.run(command, check=True, cwd=checkout, stdout=log, stderr=subprocess.STDOUT)
    _, size, _ = read_job(directory)
    rendered = result / 'output' / 'texture_0.png'
    output_sha256 = verify_rendered(rendered, size)
    run = run_inputs(directory, variant, steps, seed, min_size) | {'output_sha256': output_sha256}
    (result / 'run.json').write_text(json.dumps(run, indent=2) + '\n', encoding='utf-8')
    return rendered


def verify_rendered(rendered, size):
    with Image.open(rendered, formats=['PNG']) as image:
        if image.size != size:
            raise ValueError(f'SUPIR returned {image.size}, expected {size}')
        image.verify()
    return sha(rendered)


def job_provenance(directory):
    return dict(revision=SUPIR_REVISION, test_py_sha256=SUPIR_ENTRY_SHA256,
                job_sha256=sha(directory / 'job.json'))


def inference_settings(variant, steps, seed, min_size):
    return dict(variant=variant, steps=steps, seed=seed, min_size=min_size)


def run_inputs(directory, variant, steps, seed, min_size=DEFAULT_MIN_SIZE):
    return job_provenance(directory) | inference_settings(variant, steps, seed, min_size)


def batch_jobs(jobs):
    selected = {}
    for manifest in sorted(jobs.glob('*/job.json')):
        directory = manifest.parent
        identity, size, _ = read_job(directory)
        provenance = job_provenance(directory)
        prior = selected.get(identity.sha256)
        if prior is not None and prior[2] != provenance:
            raise ValueError(f'Conflicting jobs for texture {identity.sha256}: {prior[0]} and {directory}')
        selected.setdefault(identity.sha256, (directory, size, provenance))
    if not selected:
        raise ValueError(f'No texture jobs found under {jobs}')
    return selected


def validate_batch_result(directory, size, settings, *, run=None):
    if run is None:
        run = json.loads((directory / 'run.json').read_bytes())
    if not isinstance(run, dict):
        raise ValueError('Invalid SUPIR run receipt')
    actual = {'min_size': DEFAULT_MIN_SIZE} | run
    if any(actual.get(key) != value for key, value in settings.items()):
        raise ValueError('The existing result belongs to a different job or inference settings')
    rendered = directory / 'output' / 'texture_0.png'
    if verify_rendered(rendered, size) != run.get('output_sha256'):
        raise ValueError('The existing result image does not match its recorded checksum')
    return rendered, run['output_sha256']


def validate_review_result(directory, size, job):
    raw = (directory / 'run.json').read_bytes()
    run = json.loads(raw)
    settings = job_provenance(job)
    if isinstance(run, dict) and run.get('engine') == 'comfyui-supir':
        settings = dict(engine='comfyui-supir', receipt_version=1, job_sha256=settings['job_sha256'])
    png, checksum = validate_batch_result(directory, size, settings, run=run)
    return png, checksum, hashlib.sha256(raw).hexdigest()


def run_batch(jobs, checkout, python, result, variant='F', steps=30, seed=1234, min_size=DEFAULT_MIN_SIZE):
    if sha(checkout / 'test.py') != SUPIR_ENTRY_SHA256:
        raise ValueError(f'SUPIR test.py differs from the supported upstream revision {SUPIR_REVISION}')
    validate_inference_options(variant, steps, min_size)
    selected = batch_jobs(jobs)
    result.mkdir(parents=True, exist_ok=True)
    records = []
    for identity, (directory, size, provenance) in selected.items():
        settings = provenance | inference_settings(variant, steps, seed, min_size)
        destination = result / identity
        attempt = None
        record = dict(identity=identity, job=str(directory))
        try:
            if destination.exists():
                rendered, _ = validate_batch_result(destination, size, settings)
                record.update(status='reused', output=str(rendered))
            else:
                attempt = Path(tempfile.mkdtemp(prefix='.supir-attempt-', dir=result))
                stage = attempt / 'result'
                run_supir(directory, checkout, python, stage, variant, steps, seed, min_size)
                rendered, _ = validate_batch_result(stage, size, settings)
                stage.rename(destination)
                attempt.rmdir()
                record.update(status='generated', output=str(destination / rendered.relative_to(stage)))
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            record.update(status='failed', error=str(error))
            if attempt and attempt.exists():
                record['attempt'] = str(attempt)
        records.append(record)
    return records


def review_candidates(jobs, result):
    entries = []
    for identity, (directory, size, provenance) in batch_jobs(jobs).items():
        source = result / identity
        entry = dict(identity=identity, decision='pending', job=str(directory), size=list(size),
                     job_sha256=provenance['job_sha256'])
        if not source.exists():
            entry['status'] = 'missing'
        else:
            try:
                image, digest, receipt = validate_review_result(source, size, directory)
                entry.update(status='available', png=str(image), png_sha256=digest,
                             run_sha256=receipt)
            except (OSError, ValueError) as error:
                entry.update(status='invalid', error=str(error))
        entries.append(entry)
    return dict(version=1, entries=entries)


def read_review(review):
    manifest = json.loads(review.read_bytes())
    if not isinstance(manifest, dict) or manifest.get('version') != 1 or not isinstance(manifest.get('entries'), list):
        raise ValueError('Unknown batch review format')
    decisions = {}
    for entry in manifest['entries']:
        if not isinstance(entry, dict):
            raise ValueError('Invalid batch review entry')
        identity = entry.get('identity')
        if not isinstance(identity, str) or identity in decisions:
            raise ValueError('Missing or repeated texture identity in the review')
        if entry.get('decision') not in ('pending', 'approved', 'rejected'):
            raise ValueError(f'Unknown review decision for {identity}')
        decisions[identity] = entry
    return manifest


def approved_entries(review):
    return [entry for entry in read_review(review)['entries'] if entry['decision'] == 'approved']


def install_reviewed_batch(jobs, result, review, catalog):
    approved = approved_entries(review)
    if not approved:
        return []
    current = {entry['identity']: entry for entry in review_candidates(jobs, result)['entries']}
    for entry in approved:
        observed = current.get(entry['identity'])
        if not observed or observed['status'] != 'available' or any(
                entry.get(field) != observed[field] for field in ('job_sha256', 'png_sha256', 'run_sha256')):
            raise ValueError(f'The approved result is unavailable or changed: {entry["identity"]}')

    # Validate the whole selection before updating any live catalog entry.
    # Staging sits beside the catalog so each final move can replace atomically.
    catalog.directory.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.hd-review-', dir=catalog.directory.parent) as folder:
        staging = TextureCatalog(folder)
        pending = []
        for entry in approved:
            observed = current[entry['identity']]
            path = import_replacement(Path(observed['job']), Path(observed['png']), staging,
                                      approved_sha256=entry['png_sha256'],
                                      approved_job_sha256=entry['job_sha256'])
            pending.append(path)
        catalog.directory.mkdir(parents=True, exist_ok=True)
        records = []
        for path in pending:
            destination = catalog.directory / path.name
            unchanged = destination.exists() and sha(path) == sha(destination)
            if not unchanged:
                os.replace(path, destination)
            records.append(dict(identity=path.stem, status='reused' if unchanged else 'installed',
                                catalog_file=str(destination)))
    return records


def import_replacement(directory, rendered, catalog, approved_sha256=None, approved_job_sha256=None):
    identity, requested_size, original = read_job(directory, approved_job_sha256)
    replacement = replacement_image(original, requested_size, rendered, approved_sha256)
    catalog.install(identity, *requested_size, replacement.tobytes())
    return catalog.path(identity)


def replacement_image(original, requested_size, rendered, approved_sha256=None):
    image_input = rendered
    if approved_sha256 is not None:
        png = rendered.read_bytes()
        if hashlib.sha256(png).hexdigest() != approved_sha256:
            raise ValueError('The replacement PNG changed during import')
        image_input = BytesIO(png)
    with Image.open(image_input, formats=['PNG']) as output:
        if output.size != requested_size:
            raise ValueError(f'The replacement must have dimensions {requested_size}')
        replacement = output.convert('RGB')
    # Official SUPIR only conditions on RGB. Preserve the original opacity and
    # scale it separately so transparent texels never become opaque by inference.
    alpha = original.getchannel('A').resize(requested_size, Image.Resampling.NEAREST)
    replacement.putalpha(alpha)
    return replacement


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subcommands = parser.add_subparsers(dest='action', required=True)
    run = subcommands.add_parser('run', help='Run the upstream CLI in a configured SUPIR environment')
    batch = subcommands.add_parser('batch-run', help='Run or resume a directory of texture jobs')
    for runner, input_name in ((run, 'job'), (batch, 'jobs')):
        for option in (input_name, 'checkout', 'python', 'result'):
            runner.add_argument('--' + option, required=True, type=Path)
        runner.add_argument('--variant', choices=['F', 'Q'], default='F')
        runner.add_argument('--steps', type=int, default=30)
        runner.add_argument('--seed', type=int, default=1234)
        runner.add_argument('--min-size', type=int, default=DEFAULT_MIN_SIZE,
                            help='Minimum internal image side in pixels, default 1024')
    install = subcommands.add_parser('import', help='Import a reviewed PNG into the local catalog')
    for option in ('job', 'png', 'catalog'):
        install.add_argument('--' + option, required=True, type=Path)
    review = subcommands.add_parser('batch-review', help='Create a review file for the current batch')
    approved = subcommands.add_parser('batch-import', help='Install only approved results into the local catalog')
    for reviewer in (review, approved):
        for option in ('jobs', 'result', 'review'):
            reviewer.add_argument('--' + option, required=True, type=Path)
    approved.add_argument('--catalog', required=True, type=Path)
    args = parser.parse_args()
    if args.action == 'run':
        print(run_supir(args.job.resolve(), args.checkout.resolve(), args.python.resolve(),
                        args.result.resolve(), args.variant, args.steps, args.seed, args.min_size))
    elif args.action == 'batch-run':
        records = run_batch(args.jobs.resolve(), args.checkout.resolve(), args.python.resolve(),
                            args.result.resolve(), args.variant, args.steps, args.seed, args.min_size)
        print(json.dumps(records, indent=2))
        if any(record['status'] == 'failed' for record in records):
            raise SystemExit(1)
    elif args.action == 'batch-review':
        candidates = review_candidates(args.jobs.resolve(), args.result.resolve())
        with args.review.open('x', encoding='utf-8') as file:
            json.dump(candidates, file, indent=2)
            file.write('\n')
        print(args.review.resolve())
    elif args.action == 'batch-import':
        records = install_reviewed_batch(args.jobs.resolve(), args.result.resolve(), args.review.resolve(),
                                         TextureCatalog(args.catalog.resolve()))
        print(json.dumps(records, indent=2))
    else:
        print(import_replacement(args.job.resolve(), args.png.resolve(), TextureCatalog(args.catalog.resolve())))


if __name__ == '__main__':
    main()
