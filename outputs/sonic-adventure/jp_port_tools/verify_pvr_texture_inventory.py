"""Verify archive inventory with authored PVM, PVR and palette fixtures."""

import argparse
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

from native_pvm_test_support import archive, chunk, palette, texture
import pvr_texture_inventory as inventory


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify(output):
    checks = []

    def check(condition, name):
        if not condition:
            raise AssertionError(name)
        checks.append(name)

    with tempfile.TemporaryDirectory(prefix='pvr-inventory-') as directory:
        root = Path(directory)
        assets = root / 'assets'
        assets.mkdir()
        first = texture(b'\x00\xf8' * 64)
        second = texture(bytes(32), kind=0x500)
        palette_chunk = palette(6, 2, 0, [0xffaabbcc] * 16)
        names = ['二'.encode('cp932').ljust(28, b'\0'), b'first'.ljust(28, b'\0')]
        fixture = archive([first, second], flags=15, numbers=[1, 0], gids=[20, 10], names=names,
                          palettes=chunk(b'XTRA', b'author metadata') + palette_chunk)
        cases = {
            'stage.PVM': fixture + bytes(5),
            'standalone.BIN': chunk(b'GBIX', struct.pack('<II', 30, 0)) + first,
            'separate.pvp': palette_chunk,
            'small-vq.pvr': texture(bytes(128), kind=0x1001),
            'small-vq-mipped.pvr': texture(bytes(136), kind=0x1101),
            'notes.BIN': b'unrelated',
            'truncated.PVM': fixture[:-1],
            'duplicate.pvm': archive([first, second], numbers=[0, 0]),
            'excess.PVM': archive([first]) + second,
            'too-few.pvm': archive([first, second])[:-len(second)],
            'dangling.pvr': chunk(b'GBIX', struct.pack('<I', 60)),
            'bad.pvp': chunk(b'PVPL', struct.pack('<Hhhh', 6, 0, 0, 2) + bytes(4)),
            'small.pvr': b'PVR',
        }
        for name, data in cases.items():
            (assets / name).write_bytes(data)
        before = {name: sha(assets/name) for name in cases}

        report = root / 'report.json'
        command = [sys.executable, '-B', inventory.__file__, '--root', str(assets), '--output', str(report)]
        result = subprocess.run(command, capture_output=True, text=True, timeout=15)
        check(result.returncode == 1, 'CLI reports corrupt archives and still writes the usable inventory')
        data = json.loads(report.read_bytes())
        check(data['counts'] == dict(archives=5, errors=7, texture_entries=5, palette_chunks=2, unique_encodings=4),
              'inventory counts each valid texture, unique encoding, palette and corrupt archive')
        archives = {row['path']: row for row in data['archives']}
        stage = archives['stage.PVM']
        check([row['name'] for row in stage['textures']] == ['first', '二'] and
              [row['global_index'] for row in stage['textures']] == [10, 20],
              'PVM chunk order is joined to independently numbered directory entries')
        check(stage['header_flags'] == 15 and stage['textures'][0]['category_code'] == 0x5443 and
              stage['textures'][0]['entry_info'] == 0x4e45 and stage['trailing_padding_bytes'] == 5,
              'optional metadata and trailing padding are recorded')
        check(stage['palettes'][0]['bank'] == 2 and stage['textures'][1]['indexed_bits'] == 4 and
              stage['textures'][1]['preceding_palette_chunks'] == 1,
              'indexed texture retains the archive palette context')
        check(stage['other_chunks'][0]['tag'] == 'XTRA', 'other bounded chunks remain visible in the report')
        check(archives['standalone.BIN']['textures'][0]['gbix_global_index'] == 30,
              'standalone texture is recognized by its header despite its suffix')
        small = archives['small-vq.pvr']['textures'][0]
        mipped = archives['small-vq-mipped.pvr']['textures'][0]
        check(small['compression'] == mipped['compression'] == 'small-vq' and
              not small['mipmapped'] and mipped['mipmapped'],
              'small VQ metadata distinguishes plain and mipmapped layouts')
        variants = data['duplicate_encodings']
        check(len(variants) == 1 and {entry['path'] for entry in variants[0]['entries']} ==
              {'stage.PVM', 'standalone.BIN'}, 'byte-identical encodings preserve both archive aliases')
        check({row['path'] for row in data['errors']} == {
            'truncated.PVM', 'duplicate.pvm', 'excess.PVM', 'too-few.pvm', 'dangling.pvr', 'bad.pvp', 'small.pvr'
        }, 'malformed archives are listed without hiding valid records')
        previous = sha(report)
        check(subprocess.run(command, capture_output=True, timeout=15).returncode == 1 and sha(report) == previous,
              'an existing report is preserved')
        check({name: sha(assets/name) for name in cases} == before, 'all fixture inputs are read-only')

    result = dict(checks=checks, synthetic_counts=data['counts'], retail_assets_used=False,
                  inventory_sha256=sha(Path(inventory.__file__)), verifier_sha256=sha(Path(__file__)),
                  overall_completion_percent=10)
    with output.open('x', encoding='utf-8') as file:
        json.dump(result, file, indent=2)
        file.write('\n')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    verify(parser.parse_args().output)
