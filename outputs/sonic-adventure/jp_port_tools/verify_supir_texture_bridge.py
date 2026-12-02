"""Verify native texture export and reviewed PNG import with synthetic art."""

import argparse
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import shutil
import subprocess
import sys
from unittest.mock import patch

from PIL import Image

from hd_texture_catalog import FrameTextures, TextureCatalog, TextureIdentity
import supir_texture_bridge as bridge
import verify_hd_texture_catalog as fixture


def verify_review(jobs, results, output, first, second, third):
    review = output / 'batch-review.json'
    catalog = TextureCatalog(output / 'batch-catalog')

    def cli(action, *extra):
        arguments = [bridge.__file__, action, '--jobs', str(jobs), '--result', str(results),
                     '--review', str(review), *map(str, extra)]
        stdout = StringIO()
        with patch.object(sys, 'argv', arguments), redirect_stdout(stdout):
            bridge.main()
        return stdout.getvalue()

    cli('batch-review')
    manifest = json.loads(review.read_bytes())
    assert len(manifest['entries']) == 3
    assert all(entry['status'] == 'available' and entry['decision'] == 'pending'
               for entry in manifest['entries'])
    assert json.loads(cli('batch-import', '--catalog', catalog.directory)) == []
    assert not catalog.directory.exists()
    for entry in manifest['entries']:
        entry['decision'] = 'rejected' if entry['identity'] == third.sha256 else 'approved'
    review.write_text(json.dumps(manifest), encoding='utf-8')
    approved_hash = bridge.sha(review)
    try:
        cli('batch-review')
    except FileExistsError:
        assert bridge.sha(review) == approved_hash
    else:
        raise AssertionError('A new review overwrote previous approvals')

    # Simulate a regenerated yet valid output. A matching run receipt alone
    # cannot replace the image that was actually checked during review.
    source = results / second.sha256
    rendered = source / 'output/texture_0.png'
    run = source / 'run.json'
    original_png, original_run = rendered.read_bytes(), run.read_bytes()
    Image.new('RGB', (4, 4), (1, 2, 3)).save(rendered)
    updated = json.loads(original_run) | {'output_sha256': bridge.sha(rendered)}
    run.write_text(json.dumps(updated), encoding='utf-8')
    catalog.install(first, 4, 4, bytes(64))
    existing = bridge.sha(catalog.path(first))
    try:
        cli('batch-import', '--catalog', catalog.directory)
    except ValueError as error:
        assert 'approved result is unavailable or changed' in str(error)
        assert bridge.sha(catalog.path(first)) == existing and not catalog.path(second).exists()
    else:
        raise AssertionError('A regenerated image bypassed its prior approval')
    rendered.write_bytes(original_png)
    run.write_bytes(original_run)

    installed = json.loads(cli('batch-import', '--catalog', catalog.directory))
    assert [entry['status'] for entry in installed] == ['installed', 'installed']
    assert catalog.load(first) == (4, 4, bytes((128, 0, 0, 100)) * 16)
    assert catalog.load(second) == (4, 4, bytes((0, 128, 0, 210)) * 16)
    assert catalog.load(third) is None and bridge.sha(review) == approved_hash
    prior_mtimes = [catalog.path(identity).stat().st_mtime_ns for identity in (first, second)]
    reused = json.loads(cli('batch-import', '--catalog', catalog.directory))
    assert [entry['status'] for entry in reused] == ['reused', 'reused']
    assert [catalog.path(identity).stat().st_mtime_ns for identity in (first, second)] == prior_mtimes
    return dict(pending_entries_excluded=True, rejected_entries_excluded=True,
                prior_review_preserved=True, stale_approval_stopped_all_updates=True,
                approved_alpha_preserved=True, identical_catalog_entries_reused=True)


def verify_panel(jobs, results, output):
    import ctypes as C
    import tkinter as tk
    from host_supir_review_panel import ReviewPanel
    from verify_host_display_panel import capture

    C.WinDLL('user32').SetProcessDPIAware()
    source = output / 'panel-input.json'
    source.write_text(json.dumps(bridge.review_candidates(jobs, results)), encoding='utf-8')
    source_hash = bridge.sha(source)
    saved = output / 'panel-review.json'
    window = tk.Tk()
    window.geometry('+24+24')
    try:
        panel = ReviewPanel(window, bridge.read_review(source), jobs, results, saved)
        window.update()
        assert panel.status.get().startswith('2 × 2 → 4 × 4')
        approved = panel.current['identity']
        panel.decisions['approved'].invoke()
        image = output / 'review-panel.png'
        capture(window, image)
        assert image.is_file()
        panel.next.invoke()
        panel.decisions['rejected'].invoke()
        panel.save_button.invoke()
        assert panel.save_button.instate(['disabled'])
        assert bridge.sha(source) == source_hash
        review = bridge.read_review(saved)
        assert [entry['decision'] for entry in review['entries']] == ['approved', 'rejected', 'pending']
    finally:
        window.destroy()
    installed = bridge.install_reviewed_batch(jobs, results, saved, TextureCatalog(output / 'panel-catalog'))
    assert len(installed) == 1 and installed[0]['identity'] == approved
    return dict(only_approved_installed=True, input_review_preserved=True,
                panel_sha256=bridge.sha(Path(__file__).with_name('host_supir_review_panel.py')),
                screenshot_sha256=bridge.sha(image))


def verify_batch(output, review_panel=False):
    jobs, checkout, results = (output / name for name in ('batch-jobs', 'fixture-checkout', 'batch-results'))
    jobs.mkdir()
    checkout.mkdir()
    # Run the bridge through a separate process with a controlled failure.
    # This replacement entry point exercises the command contract without a model.
    entry = checkout / 'test.py'
    entry.write_text(
        'import sys\n'
        'from pathlib import Path\n'
        'from PIL import Image\n'
        'args = sys.argv\n'
        'input_dir = Path(args[args.index("--img_dir") + 1])\n'
        'save_dir = Path(args[args.index("--save_dir") + 1])\n'
        'factor = int(args[args.index("--upscale") + 1])\n'
        'min_size = int(args[args.index("--min_size") + 1])\n'
        'assert min_size in (256, 1024)\n'
        'with Image.open(input_dir / "texture.png") as image:\n'
        '    assert image.mode == "RGB"\n'
        '    if image.getpixel((0, 0))[1] and not Path("allow-green").exists():\n'
        '        raise SystemExit("deliberate fixture failure")\n'
        '    save_dir.mkdir()\n'
        '    image.resize((image.width * factor, image.height * factor)).save(save_dir / "texture_0.png")\n',
        encoding='utf-8')
    first, second, third = (TextureIdentity(str(i) * 64, 2, 2) for i in (2, 3, 4))
    for name, identity, color in (
        ('a-red', first, (128, 0, 0, 100)),
        ('b-green', second, (0, 128, 0, 210)),
        ('c-blue', third, (0, 0, 128, 255)),
    ):
        bridge.prepare_job(identity, Image.new('RGBA', (2, 2), color), 2, jobs / name)
    shutil.copytree(jobs / 'a-red', jobs / 'd-duplicate')
    original_jobs = {f: bridge.sha(f) for f in jobs.glob('*/*')}
    python = Path(sys.executable)

    with patch.object(bridge, 'SUPIR_ENTRY_SHA256', bridge.sha(entry)):
        first_run = bridge.run_batch(jobs, checkout, python, results)
        assert [r['status'] for r in first_run] == ['generated', 'failed', 'generated']
        attempt_log = Path(first_run[1]['attempt']) / 'result' / 'supir.log'
        assert 'deliberate fixture failure' in attempt_log.read_text(encoding='utf-8')
        assert not (results / second.sha256).exists()
        assert [entry['status'] for entry in bridge.review_candidates(jobs, results)['entries']] == [
            'available', 'missing', 'available']
        prior_paths = [Path(r['output']) for r in (first_run[0], first_run[2])]
        prior_files = {f: (bridge.sha(f), f.stat().st_mtime_ns) for f in prior_paths}

        (checkout / 'allow-green').touch()
        retry = bridge.run_batch(jobs, checkout, python, results)
        assert [r['status'] for r in retry] == ['reused', 'generated', 'reused']
        assert all((bridge.sha(f), f.stat().st_mtime_ns) == proof for f, proof in prior_files.items())
        assert attempt_log.is_file()
        assert all(r['status'] == 'reused' for r in bridge.run_batch(jobs, checkout, python, results))
        assert all(r['status'] == 'failed' for r in bridge.run_batch(jobs, checkout, python, results, steps=31))
        legacy = results / first.sha256 / 'run.json'
        receipt = json.loads(legacy.read_bytes())
        assert receipt.pop('min_size') == 1024
        legacy.write_text(json.dumps(receipt), encoding='utf-8')
        assert all(r['status'] == 'reused' for r in bridge.run_batch(jobs, checkout, python, results))
        assert all(r['status'] == 'failed' for r in bridge.run_batch(jobs, checkout, python, results, min_size=256))
        small_results = output / 'smaller-working-size'
        small = bridge.run_batch(jobs, checkout, python, small_results, min_size=256)
        assert all(r['status'] == 'generated' for r in small)
        assert all(json.loads((small_results / r['identity'] / 'run.json').read_bytes())['min_size'] == 256
                   for r in small)
        assert all(r['status'] == 'reused'
                   for r in bridge.run_batch(jobs, checkout, python, small_results, min_size=256))
        assert all(r['status'] == 'failed' for r in bridge.run_batch(jobs, checkout, python, small_results))
        review_proof = verify_review(jobs, results, output, first, second, third)
        if review_panel:
            review_proof['panel'] = verify_panel(jobs, results, output)

        damaged = Path(retry[1]['output'])
        Image.new('RGB', (4, 4), (1, 2, 3)).save(damaged)
        damaged_hash = bridge.sha(damaged)
        next_run = bridge.run_batch(jobs, checkout, python, results)
        assert [r['status'] for r in next_run] == ['reused', 'failed', 'reused']
        assert bridge.sha(damaged) == damaged_hash and 'checksum' in next_run[1]['error']
        assert all(bridge.sha(f) == checksum for f, checksum in original_jobs.items())

        conflict = jobs / 'conflicting-red'
        bridge.prepare_job(first, Image.new('RGBA', (2, 2), (0, 0, 0, 0)), 2, conflict)
        try:
            bridge.run_batch(jobs, checkout, python, output / 'conflicting-results')
        except ValueError as error:
            assert 'Conflicting jobs for texture' in str(error)
            assert not (output / 'conflicting-results').exists()
        else:
            raise AssertionError('A conflicting texture identity was accepted')

    return dict(unique_jobs=3, exact_duplicate_reused_once=True,
                failure_did_not_stop_other_jobs=True, partial_result_retried=True,
                completed_output_preserved=True, settings_mismatch_rejected=True,
                damaged_output_rejected=True, conflicting_source_rejected=True,
                original_jobs_sha256_unchanged=True, genuine_supir_inference=False,
                smaller_working_size_is_forwarded_and_recorded=True,
                previous_default_receipts_reuse_verified=True,
                working_size_change_prevents_reuse=True,
                catalog_review=review_proof)


def verify(workspace, build, supir_reference, output, review_panel=False):
    output.mkdir()
    native_jobs = output / 'native-texture-jobs'
    native_jobs.mkdir()
    native_job = native_jobs / 'native-texture-job'
    native_results = output / 'native-texture-results'
    exporting = False

    class ExportReader(FrameTextures):
        def identify(self, frame, tsp, tcw, palette=(), stride=0):
            nonlocal exporting
            identity = super().identify(frame, tsp, tcw, palette, stride)
            if identity and not exporting and not native_job.exists():
                exporting = True
                try:
                    assert bridge.export_frame_texture(self, frame, tsp, tcw, native_job,
                                                       scale=2, palette=palette, stride=stride) == identity
                finally:
                    exporting = False
            return identity

    class ImportedCatalog(TextureCatalog):
        def install(self, identity, width, height, rgba):
            assert bridge.read_job(native_job)[0] == identity
            candidate = native_results / identity.sha256
            sample = candidate / 'output/texture_0.png'
            sample.parent.mkdir(parents=True, exist_ok=True)
            Image.frombytes('RGBA', (width, height), rgba).convert('RGB').save(sample)
            run = bridge.run_inputs(native_job, 'F', 30, 1234) | {'output_sha256': bridge.sha(sample)}
            (candidate / 'run.json').write_text(json.dumps(run), encoding='utf-8')
            review = bridge.review_candidates(native_jobs, native_results)
            review['entries'][0]['decision'] = 'approved'
            receipt = output / 'native-texture-review.json'
            receipt.write_text(json.dumps(review), encoding='utf-8')
            installed = bridge.install_reviewed_batch(native_jobs, native_results, receipt,
                                                      TextureCatalog(self.directory))
            assert installed[0]['identity'] == identity.sha256

    with patch.object(fixture, 'FrameTextures', ExportReader), patch.object(fixture, 'TextureCatalog', ImportedCatalog):
        fixture.verify(workspace, build, output / 'native-render-proof')
    identity, scaled, original = bridge.read_job(native_job)
    assert original.getpixel((0, 0)) == (255, 0, 0, 255)
    assert original.getpixel((1, 0)) == (0, 0, 255, 255)
    assert scaled == (16, 16)

    run_dir = output / 'cli-contract'
    command = bridge.supir_command(native_job, supir_reference, Path(sys.executable), run_dir, 'F', 30, 1234)
    assert command[1] == str(supir_reference / 'test.py') and '--no_llava' in command
    assert command[command.index('--upscale') + 1] == '2' and command[command.index('--num_samples') + 1] == '1'
    with Image.open(run_dir / 'input/texture.png') as rgb:
        assert rgb.mode == 'RGB' and rgb.size == (identity.width, identity.height)

    # The official program receives RGB only. Check that import restores exact
    # opacity at every output pixel from the independently enlarged alpha mask.
    alpha_job = output / 'alpha-job'
    source = Image.new('RGBA', (2, 2))
    source.putdata([(10, 40, 70, alpha) for alpha in (0, 64, 128, 255)])
    alpha_identity = TextureIdentity('1' * 64, 2, 2)
    bridge.prepare_job(alpha_identity, source, 2, alpha_job)
    reviewed = output / 'reviewed-alpha-test.png'
    Image.new('RGB', (4, 4), (80, 100, 120)).save(reviewed)
    catalog = TextureCatalog(output / 'alpha-catalog')
    result_path = subprocess.check_output([sys.executable, '-B', bridge.__file__, 'import',
                                           '--job', str(alpha_job), '--png', str(reviewed),
                                           '--catalog', str(catalog.directory)], text=True, timeout=30).strip()
    assert Path(result_path) == catalog.path(alpha_identity)
    width, height, rgba = catalog.load(alpha_identity)
    assert (width, height) == (4, 4)
    alpha = [0, 0, 64, 64] * 2 + [128, 128, 255, 255] * 2
    assert rgba == b''.join(bytes((80, 100, 120, value)) for value in alpha)

    before = bridge.sha(Path(result_path))
    Image.new('RGB', (3, 4), (60, 100, 140)).save(reviewed)
    try:
        bridge.import_replacement(alpha_job, reviewed, catalog)
    except ValueError:
        assert bridge.sha(Path(result_path)) == before
    else:
        raise AssertionError('A result with the wrong size was imported')

    result = dict(upstream_revision=bridge.SUPIR_REVISION, upstream_entry_sha256=bridge.sha(supir_reference / 'test.py'),
                  native_export_sha256=bridge.sha(native_job / 'source.png'),
                  job_sha256=bridge.sha(native_job / 'job.json'), alpha_preserved=True,
                  wrong_dimensions_preserved_catalog=True, genuine_supir_inference=False,
                  reviewed_png_kind='synthetic fixture',
                  reviewed_batch_import_reached_gpu=True,
                  gpu_catalog_report_sha256=bridge.sha(output / 'native-render-proof/verification.json'),
                  bridge_sha256=bridge.sha(Path(bridge.__file__)),
                  verifier_sha256=bridge.sha(Path(__file__).resolve()),
                  resumable_batch=verify_batch(output, review_panel))
    evidence = json.dumps(result, indent=2)
    (output / 'verification.json').write_text(evidence + '\n', encoding='utf-8')
    print(evidence)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'build', 'supir_reference', 'output'):
        parser.add_argument('--' + name.replace('_', '-'), type=Path, required=True)
    parser.add_argument('--review-panel', action='store_true')
    args = parser.parse_args()
    verify(args.workspace.resolve(), args.build.resolve(), args.supir_reference.resolve(), args.output.resolve(),
           args.review_panel)
