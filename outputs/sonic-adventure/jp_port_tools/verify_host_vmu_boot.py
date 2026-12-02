"""Verify a disk-backed VMU launch using an authored executable card fixture."""

import argparse
import json
from pathlib import Path
import struct
import subprocess
import tempfile

from build_native_aspect_window import sha

BLOCK = 512
IMAGE_BYTES = 256 * BLOCK
ROOT = 255 * BLOCK
FAT = 254 * BLOCK
DIRECTORY = 241 * BLOCK
END_DIRECTORY = FAT
ENTRY_SIZE = 32
GAME = 0xcc


def verify(exe):
    checks = []

    def check(condition, name):
        if not condition:
            raise AssertionError(name)
        checks.append(name)

    def run(mode, status, name):
        output = subprocess.run([str(exe), mode, str(root)], capture_output=True,
                                text=True, timeout=15)
        if output.returncode != status or (status == 0 and mode == '--boot' and
                                          'A press and LCD release verified' not in output.stdout):
            raise AssertionError(f'{name}: status {output.returncode}\n{output.stdout}\n{output.stderr[-3000:]}')
        checks.append(name)

    def observe(image, status, name):
        card.write_bytes(image)
        run('--boot', status, name)
        check(card.read_bytes() == image, f'{name}: disk bytes preserved')

    def word(image, offset, value):
        result = bytearray(image)
        struct.pack_into('<H', result, offset, value)
        return bytes(result)

    with tempfile.TemporaryDirectory(prefix='vmu-boot-') as directory:
        root = Path(directory)
        card = root / 'VMU_A1.VMU'
        run('--seed', 0, 'new shared card formatted and populated with GAME and DATA files')
        normal = card.read_bytes()
        entries = range(DIRECTORY, END_DIRECTORY, ENTRY_SIZE)
        games = [i for i in entries if normal[i] == GAME]
        decoys = [i for i in entries if normal[i] == 0x33]
        slots = [i for i in entries if normal[i] == 0]
        check(len(normal) == IMAGE_BYTES and normal[ROOT:ROOT + 16] == b'\x55' * 16 and
              len(games) == len(decoys) == 1 and bool(slots), 'raw card contains expected root and both directory entries')
        game = games[0]
        free = slots[0]
        check(normal[game + 4:game + 13] == b'BOOT-LAMP' and
              struct.unpack_from('<HHH', normal, FAT) == (1, 2, 0xfffa),
              'the GAME file has a real contiguous FAT chain')
        run('--seed', 9, 'seed rejects an existing image')
        check(card.read_bytes() == normal, 'rejected seed preserved the original image')
        observe(normal, 0, 'disk-backed guest reached LCD via its reset vector')
        observe(bytes(IMAGE_BYTES), 20, 'blank unformatted card rejected')
        observe(word(normal, ROOT + 76, 0xffff), 20, 'out-of-range directory size rejected')
        observe(word(normal, FAT + 2 * 253, 0xfffa), 20, 'broken system directory chain rejected')
        without_game = normal[:game] + bytes(ENTRY_SIZE) + normal[game + ENTRY_SIZE:]
        observe(without_game, 21, 'DATA-only card rejected as having no executable')
        relocated = bytearray(without_game)
        relocated[free:free + ENTRY_SIZE] = normal[game:game + ENTRY_SIZE]
        observe(bytes(relocated), 0, 'relocated directory entry found and booted')
        duplicate = bytearray(normal)
        duplicate[free:free + ENTRY_SIZE] = normal[game:game + ENTRY_SIZE]
        observe(bytes(duplicate), 22, 'ambiguous duplicate executable rejected')
        observe(word(normal, game + 2, 1), 22, 'nonzero start block rejected')
        observe(word(normal, game + 24, 129), 22, 'executable larger than a CPU flash bank rejected')
        observe(word(normal, game + 26, 0), 22, 'incorrect VMS header offset rejected')
        observe(word(normal, FAT, 0), 23, 'cyclic executable FAT chain rejected')
        observe(word(normal, FAT + 4, 3), 23, 'missing executable end-of-chain marker rejected')
        observe(word(normal, BLOCK + 64, 0xffff), 24, 'invalid VMS icon count rejected')
        observe(normal[:-1], 6, 'truncated raw image rejected before boot validation')
        observe(normal, 0, 'original card reopens successfully after all rejections')
    return dict(checks=checks, probe_sha256=sha(exe), retail_inputs_used=False, playable_game=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('exe', type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.exe.resolve()), indent=2))
