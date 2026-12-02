"""Recheck the existing Japanese matching and GCC baselines without rebuilding."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess


REVISION = '25a3d3154dbe657325e97dbe8c5291086f6af5c0'
MATCHING_RECEIPT = '3a6c7e28720e6b99c03572fae6e441e471dfe53bb8b8b8d7570a362ec1027634'


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def checked_path(root, relative):
    item = Path(relative)
    path = (root / item).resolve()
    if item.is_absolute() or not path.is_relative_to(root) or not path.is_file():
        raise ValueError(f'Missing or out-of-tree baseline file {relative}')
    return path


def verify_hashes(root, hashes):
    for name, expected in hashes.items():
        if sha(checked_path(root, name)) != expected:
            raise ValueError(f'SHA-256 mismatch in {root.name}/{name}')


def git(root, *options):
    return subprocess.check_output(['git', '--no-optional-locks', '-C', str(root), *options], text=True)


def verify_checkout(root, source):
    if git(root, 'rev-parse', 'HEAD').strip() != REVISION:
        raise ValueError(f'{root.name} is at a different upstream revision')
    if git(root, 'status', '--porcelain', '--untracked-files=no'):
        raise ValueError(f'{root.name} has tracked edits')
    tracked = set(git(root, 'ls-files', '-z').rstrip('\0').split('\0'))
    if tracked != source.keys():
        raise ValueError(f'{root.name} tracked paths differ from the preparation receipt')
    verify_hashes(root, source)


def manifest_hashes(manifest):
    hashes = {}
    images = set()
    sizes = {'tool': 3, 'spec': 3, 'input': 4, 'file': 4,
             'image': 5, 'bind': 6, 'alias': 5, 'constant': 4}
    for number, line in enumerate(manifest.splitlines(), 1):
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        fields = line.split()
        role = fields[0]
        if len(fields) != sizes.get(role):
            raise ValueError(f'Unrecognized GCC manifest record on line {number}')
        if role == 'image':
            if fields[1] in images:
                raise ValueError(f'Duplicate image record on line {number}')
            images.add(fields[1])
        elif role in ('tool', 'spec', 'input', 'file'):
            expected, name = fields[-2:]
            if not re.fullmatch('[0-9a-f]{64}', expected) or hashes.setdefault(name, expected) != expected:
                raise ValueError(f'Invalid or conflicting GCC hash on line {number}')
    return hashes, images


def audit(workspace, matching, gcc):
    private = workspace / 'work/sonic-adventure'
    published = workspace / 'outputs/sonic-adventure/analysis'
    preparation = private / 'jp_gcc_worktree_preparation.json'
    matching_receipt = private / 'japanese_v1007_full_matching_verification.json'
    gcc_receipt = published / 'jp_gcc_baseline_v2_verification.json'
    if matching == gcc:
        raise ValueError('Select the original matching checkout and separate GCC checkout')
    if sha(matching_receipt) != MATCHING_RECEIPT:
        raise ValueError('The historical Japanese matching report hash changed')
    original, qualifier = (json.loads(path.read_bytes()) for path in (matching_receipt, gcc_receipt))
    prepared = json.loads(preparation.read_bytes())
    if any(report['upstream_commit'] != REVISION for report in (original, qualifier, prepared)):
        raise ValueError('The baseline receipts specify a different source revision')
    source = prepared['source_sha256']
    if not source or len(source) != prepared['source_tracked_files']:
        raise ValueError('The preparation receipt has an incomplete source inventory')
    for checkout in (matching, gcc):
        verify_checkout(checkout, source)

    pairs = {entry['disc_path']: entry['sha256'] for entry in original['images']}
    if len(pairs) != 247:
        raise ValueError('The matching report must contain all 247 game image paths')
    for directory in ('orig', 'build'):
        verify_hashes(matching, {f'{directory}/{name}': h for name, h in pairs.items()})

    manifest = checked_path(gcc, 'build/gcc/manifest.txt')
    manifest_digest = sha(manifest)
    if manifest_digest != qualifier['manifest_sha256'] or manifest_digest != sha(published / 'jp_gcc_build_manifest.txt'):
        raise ValueError('The installed GCC manifest differs from the qualified reference')
    hashes, images = manifest_hashes(manifest.read_text(encoding='utf-8'))
    if len(hashes) != qualifier['recorded_manifest_file_hashes']:
        raise ValueError('Unexpected number of paths in the GCC manifest')
    verify_hashes(gcc, hashes)

    if len(images) != 254 or len(qualifier['images']) != 254 or images != {row['image'] for row in qualifier['images']}:
        raise ValueError('GCC image names do not match the qualified reference')
    if sha(checked_path(gcc, 'tools/sh-elf/request.txt')) != qualifier['toolchain_receipt_sha256']:
        raise ValueError('The GCC toolchain receipt changed')
    for image in qualifier['images']:
        final = image['files'][0]
        file = checked_path(gcc, final['path'])
        with file.open('rb') as stream:
            header = stream.read(52)
        if (len(header) != 52 or header[:6] != b'\x7fELF\x01\x01' or
                struct.unpack_from('<H', header, 18)[0] != 42 or final['sha256'] != hashes[final['path']]):
            raise ValueError(f'GCC ELF check failed for {image["image"]}')
    terminal = private / 'jp_gcc_baseline_build_terminal.json'
    log = private / 'jp_gcc_baseline_build.log'
    if sha(terminal) != qualifier['terminal_report_sha256'] or sha(log) != qualifier['build_log_sha256']:
        raise ValueError('GCC terminal or log evidence changed')
    return dict(checked_at_utc=datetime.now(timezone.utc).isoformat(), upstream_commit=REVISION,
                tracked_source_files_per_checkout=len(source), matching_image_pairs_verified=len(pairs),
                gcc_manifest_unique_file_hashes_verified=len(hashes), gcc_elf_headers_verified=len(images),
                gcc_manifest_sha256=manifest_digest, matching_report_sha256=sha(matching_receipt),
                gcc_report_sha256=sha(gcc_receipt), source_inventory_sha256=sha(preparation),
                auditor_sha256=sha(Path(__file__)), overall_completion_percent=10,
                rebuilt=False, native_pc_runtime_verified=False, retail_assets_in_report=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'matching', 'gcc', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    try:
        report = audit(args.workspace.resolve(), args.matching.resolve(), args.gcc.resolve())
        with args.output.open('x', encoding='utf-8') as stream:
            json.dump(report, stream, indent=2)
            stream.write('\n')
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f'Baseline audit failed. {error}\n')
    print(f'Checked {report["matching_image_pairs_verified"]} matching image pairs and '
          f'{report["gcc_elf_headers_verified"]} GCC ELF headers.')


if __name__ == '__main__':
    main()
