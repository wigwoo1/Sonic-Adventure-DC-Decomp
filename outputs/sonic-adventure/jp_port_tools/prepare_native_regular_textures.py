"""Recover regular texture tables and local assets; generated output stays private."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess

from native_movie_plan import PIN
from verify_native_read_queue import Disc

ROOTS = ('obj_regular_texlist', 'eff_regular_texlist', 'con_regular_texlist',
         'extra_texlist', 'hint_texlist', 'eme_kiran_texlist', 'al_barria_texlist')
FILES = tuple(n + '.PRS' for n in
              ('OBJ_REGULAR', 'EFF_REGULAR', 'CON_REGULAR', 'EXTRA', 'HINT', 'EME_KIRAN')) + ('AL_BARRIA.PVR',)

def sha(data):
    return hashlib.sha256(data).hexdigest()

def prepare(workspace, upstream, binary, track, output):
    r, u, binary, track, d = (p.resolve() for p in (workspace, upstream, binary, track, output))
    if d.exists() or not d.is_relative_to(r / 'work/sonic-adventure'):
        raise ValueError('Use a new private work/sonic-adventure output directory.')
    source_hashes = {}
    for name in ('config/1st_read/symbols.txt', 'src/system/texture.c'):
        raw = (u / name).read_bytes()
        pinned = subprocess.check_output(['git', '-C', str(u), 'show', PIN + ':' + name])
        if raw != pinned:
            raise ValueError('Source differs from pinned revision: ' + name)
        source_hashes[name] = sha(raw)
    raw = binary.read_bytes()
    proof = json.loads((r / 'work/sonic-adventure/japanese_v1007_full_matching_verification.json').read_bytes())
    expected = next(x['sha256'] for x in proof['images'] if x['image'] == '1st_read')
    if sha(raw) != expected:
        raise ValueError('Japanese executable does not match the verified baseline.')
    symbols = {m[2]: int(m[1], 16) for m in re.finditer(
        r'^(0x[0-9a-fA-F]+)\s+(\w+)', (u / 'config/1st_read/symbols.txt').read_text(), re.M)}
    base = 0x8c010000
    rows = []
    for name in ROOTS:
        address = symbols[name]
        offset = address - base
        assert 0 <= offset <= len(raw) - 8
        pointer, count = struct.unpack_from('<II', raw, offset)
        assert 0 < count < 1024 and base <= pointer <= base + len(raw) - 12 * count
        names = []
        for i in range(count):
            p, flags, handle = struct.unpack_from('<III', raw, pointer - base + i * 12)
            assert base <= p < base + len(raw)
            end = raw.index(b'\0', p - base)
            assert 0 < end - (p - base) < 256 and flags == 0 and handle == 0
            names.append(dict(filename=raw[p-base:end].decode('ascii'), flags=flags,
                              initial_handle=handle, original_filename_address=p))
        rows.append(dict(name=name, address=address, array_address=pointer, count=count,
                         names=names, original_list_sha256=sha(raw[offset:offset+8]),
                         original_names_sha256=sha(raw[pointer-base:pointer-base+12*count])))
    disc = Disc(track)
    extracted = {}
    try:
        files = disc.files()
        for name in FILES:
            fad, size, directory = files[name]
            assert not directory and 0 < size < 16 << 20
            data = disc.sectors(fad, (size + 2047) // 2048)[:size]
            assert len(data) == size
            if name.endswith('.PVR'):
                at = 8 + struct.unpack_from('<I', data, 4)[0] if data[:4] == b'GBIX' else 0
                assert 0 <= at <= len(data)-16 and data[at:at+4] == b'PVRT'
                assert at + 8 + struct.unpack_from('<I', data, at+4)[0] == len(data)
            extracted[name] = (data, dict(FAD=fad, bytes=size, sha256=sha(data)))
    finally:
        disc.f.close()
    d.mkdir(parents=True)
    (d / 'assets').mkdir()
    for name, (data, _) in extracted.items():
        (d / 'assets' / name).write_bytes(data)
    result = dict(status='private_regular_texture_inputs_prepared', pin=PIN,
                  binary_sha256=sha(raw), source_sha256=source_hashes, lists=rows,
                  files={n:meta for n, (_, meta) in extracted.items()}, track=str(track),
                  retail_data_not_publishable=True, native_loading_verified=False)
    (d / 'inputs.json').write_text(json.dumps(result, indent=2) + '\n')
    return result

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'upstream', 'binary', 'track', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    a = parser.parse_args()
    result = prepare(a.workspace, a.upstream, a.binary, a.track, a.output)
    print('Prepared', len(result['lists']), 'lists,', sum(x['count'] for x in result['lists']),
          'texture entries and', len(result['files']), 'local asset files; no native loading claimed.')

if __name__ == '__main__':
    main()
