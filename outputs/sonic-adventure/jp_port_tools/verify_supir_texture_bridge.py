"""Verify native texture export and reviewed PNG import with synthetic art."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

from PIL import Image

from hd_texture_catalog import FrameTextures, TextureCatalog, TextureIdentity
import supir_texture_bridge as bridge
import verify_hd_texture_catalog as fixture


def verify(workspace, build, supir_reference, output):
    output.mkdir()
    native_job = output / 'native-texture-job'
    sample = output / 'reviewed-synthetic-result.png'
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
            Image.frombytes('RGBA', (width, height), rgba).convert('RGB').save(sample)
            bridge.import_replacement(native_job, sample, TextureCatalog(self.directory))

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
                  gpu_catalog_report_sha256=bridge.sha(output / 'native-render-proof/verification.json'),
                  bridge_sha256=bridge.sha(Path(bridge.__file__)),
                  verifier_sha256=bridge.sha(Path(__file__).resolve()))
    evidence = json.dumps(result, indent=2)
    (output / 'verification.json').write_text(evidence + '\n', encoding='utf-8')
    print(evidence)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'build', 'supir_reference', 'output'):
        parser.add_argument('--' + name.replace('_', '-'), type=Path, required=True)
    args = parser.parse_args()
    verify(args.workspace.resolve(), args.build.resolve(), args.supir_reference.resolve(), args.output.resolve())
