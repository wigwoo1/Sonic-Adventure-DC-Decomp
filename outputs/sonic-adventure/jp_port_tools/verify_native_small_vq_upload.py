"""Check native small VQ normalization, mip decode, and synthetic DirectX output."""

import argparse
from contextlib import ExitStack
import ctypes as C
import json
from pathlib import Path
import struct
import subprocess
import sys

from build_native_aspect_window import sha
from native_gpu_test_support import Config, Failure, GPU, Report
from native_packet_test_support import bind
from native_pvm_test_support import PVM, archive, chunk, color16, destination, morton, palette, texture
from native_texture_test_support import Info, List, Name, Record, Runtime
from native_video_test_support import Video
from verify_native_gpu import png
from verify_native_texels import Level

I, P, Q, S, U = C.c_int, C.c_void_p, C.c_uint64, C.c_size_t, C.c_uint32


def fixture(side, fmt, mip, book_bytes):
    masks = (0x8000, 0, 0xf000)
    limits = (0x7fff, 0xffff, 0xfff)
    entries = [[((code * 313 + corner * 7919) & limits[fmt]) | masks[fmt]
                for corner in range(4)] for code in range(book_bytes // 8)]
    book = b''.join(struct.pack('<4H', *vector) for vector in entries)
    levels = [1 << i for i in range(side.bit_length())] if mip else [side]
    indices, images = [], {}
    for width in levels:
        tiles = max(1, width // 2)
        plane = bytearray(tiles * tiles)
        for y in range(tiles):
            for x in range(tiles):
                plane[morton(x, y, tiles, tiles)] = (x * 7 + y * 19 + width * 5) % len(entries)
        indices.append(plane)
        images[width] = b''.join(
            color16(entries[plane[morton(x // 2, y // 2, tiles, tiles)]]
                    [3 if width == 1 else (x & 1) * 2 + (y & 1)], fmt)
            for y in range(width) for x in range(width))
    codes = b''.join(indices)
    return book + codes, book.ljust(2048, b'\0') + codes, images


def verify_archive_export(build, output, expected, check):
    from pvr_texture_inventory import scan
    from supir_texture_bridge import read_job

    sources, jobs = output / 'offline-inputs', output / 'offline-jobs'
    sources.mkdir()
    small_vq, captured_identity, pixels = expected
    colors = [0xff0033cc] * 16
    indexed = texture(bytes(32), kind=0x500)
    blank_rgb = texture(bytes(128), kind=0x901)
    rgba = bytes((0, 51, 204, 255)) * 64
    fixtures = {
        '01-compact.pvm': archive([small_vq], gids=[4001]),
        '02-bad.pvm': archive([texture(bytes(128), kind=0x903)]),
        '03-repeat.pvm': archive([small_vq], gids=[4002]),
        '04-indexed.pvm': archive([indexed], palettes=palette(6, 0, 0, colors)),
        '05-missing-palette.pvm': archive([indexed]),
        '06-modified.pvm': archive([small_vq]),
        '07-alias.pvm': archive([small_vq, blank_rgb, small_vq], gids=[4001, 4001, 4001]),
        '08-banked-alias.pvm': archive([blank_rgb, indexed], flags=0x409,
                                     gids=[(16 << 26) | 4003] * 2, palettes=palette(6, 16, 0, colors)),
    }
    for name, data in fixtures.items():
        (sources / name).write_bytes(data)
    inventory = output / 'offline-inventory.json'
    inventory.write_text(json.dumps(scan(sources)), encoding='utf-8')
    (sources / '06-modified.pvm').write_bytes(fixtures['06-modified.pvm'] + b'\0')
    source_hashes = {path:sha(path) for path in sources.iterdir()}
    command = [sys.executable, '-B', str(Path(__file__).with_name('export_pvm_texture_jobs.py')),
               '--root', str(sources), '--inventory', str(inventory), '--build', str(build)]

    def export(report, *mode):
        run = subprocess.run(command + ['--report', str(report), *mode], capture_output=True, text=True, timeout=30)
        check(run.returncode == 1 and report.is_file(), f'{report.name} records errors and successful jobs')
        return json.loads(report.read_bytes())

    audit = export(output / 'offline-audit.json', '--audit-only')
    check(audit['counts'] == {'identified':8, 'unresolved':1} and audit['unique_native_identities'] == 3 and
          audit['expected_entries'] == 11 and audit['entries_in_failed_archives'] == 2 and
          audit['shadowed_entries'] == 2 and not jobs.exists(),
          'read-only audit accounts for the full inventory without creating jobs')
    result = export(output / 'offline-export.json', '--jobs', str(jobs))
    check(result['counts'] == {'exported':3, 'reused':5, 'unresolved':1} and result['failed_archives'] == 2,
          'offline export continues after native archive rejection and checksum mismatch')
    archives = {item['path']:item for item in result['archives']}
    small, repeat = (archives[name]['entries'][0] for name in ('01-compact.pvm', '03-repeat.pvm'))
    check(small['identity'] == repeat['identity'] == captured_identity.sha256 and repeat['status'] == 'reused',
          'offline small VQ jobs match the actual frame identity across archive aliases')
    identity, size, original = read_job(jobs / small['identity'])
    check(identity == captured_identity and size == (identity.width*2, identity.height*2) and
          original.tobytes() == pixels, 'offline small VQ source PNG matches the independent pixel oracle')
    indexed_entry = archives['04-indexed.pvm']['entries'][0]
    check(read_job(jobs / indexed_entry['identity'])[2].tobytes() == rgba and
          archives['05-missing-palette.pvm']['entries'][0]['status'] == 'unresolved',
          'native palette colors are exact and an undefined palette stays unresolved')
    first, alias, again = archives['07-alias.pvm']['entries']
    check(first['identity'] == again['identity'] == captured_identity.sha256 and
          alias['shadowed_in_archive'] and alias['identity'] != first['identity'] and alias['status'] == 'exported' and
          alias['native_owner_identity'] == first['identity'] and alias['native_owner_texture_number'] == 0,
          'the shadowed entry has its own identity and leaves the original native alias in place')
    check(read_job(jobs / alias['identity'])[2].tobytes() == bytes((0, 0, 0, 255)) * 64,
          'the shadowed entry produces its own pixels instead of the owner pixels')
    bank_owner, bank_alias = archives['08-banked-alias.pvm']['entries']
    check(bank_alias['shadowed_in_archive'] and bank_alias['native_owner_identity'] == bank_owner['identity'] and
          bank_alias['identity'] == indexed_entry['identity'],
          'a shadowed indexed texture uses its declared palette bank')
    job_files = {path:sha(path) for path in jobs.glob('*/*')}
    retry = export(output / 'offline-export-repeat.json', '--jobs', str(jobs))
    check(retry['counts'] == {'reused':8, 'unresolved':1} and
          all(sha(path) == expected_hash for path, expected_hash in job_files.items()) and
          all(sha(path) == old for path, old in source_hashes.items()),
          'repeated offline export preserves source archives and the three unique jobs')
    return dict(status_counts=result['counts'], failed_archives=result['failed_archives'],
                renderer_identity_verified=True, exact_alpha_palette_verified=True,
                report_sha256=sha(output / 'offline-export.json'), audit_only_verified=True,
                shadowed_payloads_verified=True)


def verify(build, output, offline=False):
    output.mkdir()
    manifest = build / 'build_verification.json'
    evidence = json.loads(manifest.read_bytes())
    for binary in ('frames_DLL', 'GPU_DLL'):
        assert sha(Path(evidence[binary])) == evidence[binary + '_sha256']
    checks = []
    captures = []
    mip_levels = 0
    captured = None

    def check(condition, label):
        if not condition:
            raise AssertionError(label)
        checks.append(label)

    with ExitStack() as cleanup:
        rt = Runtime(Path(evidence['frames_DLL']))
        lib = rt.dll
        pvm, video = PVM(lib), Video(lib)
        assert video.init(64, 64, 0xff000000, 1) == 0
        cleanup.callback(video.shutdown)
        assert rt.init(16, 32, 8 << 20) == 0
        cleanup.callback(rt.shutdown)
        assert bind(lib, 'jp_queue_initialize', I, S)(2 << 20) == 0
        cleanup.callback(bind(lib, 'jp_queue_shutdown', None))
        assert bind(lib, 'jp_frames_initialize', I, U, U, S)(8, 16, 8 << 20) == 0
        cleanup.callback(bind(lib, 'jp_frames_shutdown', I))
        gpu = GPU(Path(evidence['GPU_DLL']))
        cleanup.callback(gpu.close, gpu.handle)
        decode = bind(gpu.lib, 'jp_texel_decode', I, U, U, U, U, P, S, P, S, P, S, P)
        draw = bind(gpu.lib, 'jp_gpu_draw_bound_frame', I, P, Q, P, P, S, P, P)
        release = bind(lib, 'jp_frame_release', I, Q)

        cases = ((8, 1, False, 128), (16, 0, False, 128), (32, 2, False, 256),
                 (64, 1, False, 1024), (16, 2, True, 128), (32, 1, True, 512),
                 (32, 1, True, 2048), (64, 0, True, 2048))
        for index, (side, fmt, mip, book) in enumerate(cases):
            payload, normalized, images = fixture(side, fmt, mip, book)
            encoded = texture(payload + bytes(26 if mip else 16), 0x1000 + 0x100 * mip + fmt, side, side)
            data = archive([encoded], gids=[2000 + index])
            names, listing, buffers = destination(1)
            source = C.create_string_buffer(data)
            label = f'{side}x{side} format {fmt}, mip={mip}, book={book}'
            check(pvm.load(C.byref(listing), 1, 28, source, len(data)) == 1, label + ' loaded')
            record = Record.from_address(rt.lookup(C.byref(listing), 0))
            texture_word = record.texparambuffer
            texture_size = rt.surface_bytes(texture_word & 0x1fffff)
            address = rt.surface_data(texture_word & 0x1fffff)
            check(texture_size == len(normalized) and C.string_at(address, texture_size) == normalized,
                  label + ' normalized exact codebook and index bytes')
            check(texture_word >> 30 == (3 if mip else 1) and source.raw[:len(data)] == data,
                  label + ' sets VQ flags without changing source')
            for level, width in enumerate(sorted(images, reverse=True)):
                pixels = C.create_string_buffer(width * width * 4)
                info = Level()
                status = decode(record.tspparambuffer, texture_word, level, 0, address, texture_size,
                                None, 0, pixels, len(pixels), C.byref(info))
                check(status == 0 and (info.width, info.height) == (width, width) and pixels.raw == images[width],
                      label + f' mip {width} matches pixel oracle')
                mip_levels += 1

            if index in (1, 5, 6):
                assert rt.select(C.byref(listing)) == 1
                assert bind(lib, 'jp_queue_reserve', I, U, U)(0, 4) == 0
                context = (U * 4)(0x8000000a, 0xe0800000, 0x20800400 | record.tspparambuffer, texture_word)
                assert bind(lib, 'jp_queue_set_context', I, U, P)(0, context) == 0
                assert bind(lib, 'jp_frames_prepare_texture', I, U)(texture_word & 0x1fffff) == 0
                bind(lib, 'njGetkmPointer', None)()
                target = bind(lib, 'njStartVertexTexOpaque', P)()
                vertices = b''.join(struct.pack('<I5fII', flag, x, y, 1, x/64, y/64, 0xffffffff, 0)
                                     for flag, x, y in ((0xe0000000, -64, -64), (0xe0000000, 192, -64),
                                                        (0xf0000000, -64, 192)))
                C.memmove(target, vertices, len(vertices))
                bind(lib, 'njEndVertex', None, P)(target + len(vertices))
                bind(lib, 'njSetkmPointer', None)()
                frame = Q()
                assert bind(lib, 'jp_frames_submit', I, P)(C.byref(frame)) == 0
                try:
                    image = C.create_string_buffer(64 * 64 * 4)
                    cfg, report, error = Config.make(), Report(), Failure()
                    code = draw(gpu.handle, frame.value, C.byref(cfg), image, len(image),
                                C.byref(report), C.byref(error))
                    expected = bytearray()
                    for y in range(64):
                        for x in range(64):
                            at = 4 * ((y * side // 64) * side + x * side // 64)
                            expected.extend(images[side][at:at + 4])
                    check(code == 0 and image.raw == expected,
                          label + f' matches synthetic DirectX pixels (status {code}, error {error.code})')
                    capture = output / f'vq-{index}.png'
                    png(capture, 64, 64, image.raw)
                    captures.append(capture)
                    if offline and index == 5:
                        from hd_texture_catalog import FrameTextures
                        reader = FrameTextures(Path(evidence['GPU_DLL']), lib)
                        identity = reader.identify(frame.value, context[2], texture_word)
                        check(identity is not None, 'retained frame identifies the small VQ texture')
                        captured = encoded, identity, images[side]
                finally:
                    assert release(frame.value) == 0
            check(pvm.release(C.byref(listing)) == 1 and rt.live() == 0, label + ' released')

        raw_size = bind(lib, 'jp_memory_raw_size', I, U, U, U, P)
        set_info = bind(lib, 'njSetTextureInfo', None, P, P, I, I, I)
        load_list = bind(lib, 'jp_memory_load_list', I, P, P, S)
        for packed in (False, True):
            book = 2048 if packed else 512
            raw, normalized, _ = fixture(32, 1, True, book)
            index = 5180 + packed
            blob = chunk(b'GBIX', struct.pack('<I', index)) + texture(raw, 0x1101, 32, 32) if packed else raw
            intent = 'standalone PVR/GBIX' if packed else 'raw compact source'
            size = S()
            if not packed:
                check(raw_size(0x1101, 32, 32, C.byref(size)) == 0 and size.value == len(raw),
                      'raw memory size reports the compact source span')
            source, metadata = C.create_string_buffer(blob), Info()
            set_info(C.byref(metadata), source, 0 if packed else 0x1101, 32, 32)
            names = (Name * 1)()
            rt.setname(C.byref(names[0]), C.byref(metadata), index, 0x40000000 if packed else 0x40800000)
            listing = List(names, 1)
            check(load_list(C.byref(listing), source, len(blob)) == 1, intent + ' loaded')
            record = Record.from_address(rt.lookup(C.byref(listing), 0))
            word = record.texparambuffer & 0x1fffff
            check(record.globalIndex == index and C.string_at(rt.surface_data(word), len(normalized)) == normalized,
                  intent + ' retained its global index and exact normalized data')
            check(rt.release_list(C.byref(listing)) == 1 and rt.live() == 0, intent + ' released')

        good, _, _ = fixture(16, 1, False, 128)
        invalid_sources = (good[:-1], good[:128] + bytes([16]) + good[129:], good + bytes(32))
        for number, payload in enumerate(invalid_sources):
            bundle = archive([texture(good, 0x1001, 16, 16), texture(payload, 0x1001, 16, 16)])
            names, listing, filename_buffers = destination(2)
            source = C.create_string_buffer(bundle)
            before = bytes(names), bytes(listing), [buf.raw for buf in filename_buffers]
            check(pvm.load(C.byref(listing), 2, 28, source, len(bundle)) == -1 and pvm.status() != 0,
                  f'invalid compact payload {number} rejected')
            check(before == (bytes(names), bytes(listing), [buf.raw for buf in filename_buffers]) and rt.live() == 0,
                  f'invalid compact payload {number} left both archive entries unmodified')
            pvm.clear()
        check(pvm.shutdown() == 0, 'memory owner closed cleanly')

    archive_export = None
    if offline:
        assert captured is not None
        archive_export = verify_archive_export(build, output, captured, check)
    report = dict(checks=checks, textures=len(cases), mip_levels=mip_levels, synthetic_gpu_images=len(captures),
                  previews_sha256={f.name:sha(f) for f in captures}, retail_assets_used=False,
                  build_verification_sha256=sha(manifest),
                  renderer_sha256=evidence['GPU_DLL_sha256'], verifier_sha256=sha(Path(__file__)))
    if archive_export:
        report['offline_archive_export'] = archive_export
    (output / 'verification.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(f'{len(checks)} small VQ checks passed across {len(cases)} textures and {mip_levels} mip levels')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--offline', action='store_true')
    args = parser.parse_args()
    verify(args.build.resolve(), args.output.resolve(), args.offline)
