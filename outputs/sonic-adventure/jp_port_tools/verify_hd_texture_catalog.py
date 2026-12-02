"""Verify a local HD texture survives a changed native surface address."""

import argparse
import ctypes as C
import gc
import json
from pathlib import Path
import struct
from unittest.mock import patch

from build_native_aspect_window import sha
import hd_texture_catalog
from hd_texture_catalog import FrameTextures, SURFACE_MASK, TextureCatalog, TextureIdentity
from host_texture_pool import TexturePool
from native_texture_test_support import Info, List, Name, Record, Runtime, field
from verify_native_gpu import png
import verify_native_texture_quality as fixture


def capture_relocated_frame(runtime, encoded, tsp):
    frame, words = capture_textured_frame(runtime, (encoded,), tsp)
    return frame, words[0]


def capture_textured_frame(runtime, textures, tsp):
    bind, lib = fixture.bind, runtime.dll
    I, P, Q, U = fixture.I, fixture.P, fixture.Q, fixture.U
    vertices = b''.join(struct.pack('<I5fII', flags, x, y, 1, x / 64, y / 64, 0xff00ff00, 0)
                        for flags, x, y in ((0xe0000000, -64, -64), (0xe0000000, 192, -64),
                                            (0xf0000000, -64, 192)))
    words = []
    assert bind(lib, 'jp_queue_reserve', I, U, U)(0, 4 * len(textures)) == 0
    for index, encoded in enumerate(textures, start=1001):
        info, names = Info(), (Name * 1)()
        surface = info.texsurface
        surface.Type, surface.BitDepth, surface.PixelFormat = 0x10000, 1, 1 << 27
        surface.nWidth = surface.nHeight = 8
        surface.TextureSize, surface.fSurfaceFlags = len(encoded), 5
        assert runtime.copy(C.byref(info), C.create_string_buffer(encoded), len(encoded)) == 0
        runtime.setname(C.byref(names[0]), None, index, 0)
        runtime.entry(field(names[0]), C.byref(info), index, 2, 0xffffffff)
        address = runtime.resolve(names[0].texaddr)
        runtime.param(address)
        assert runtime.status() == 0 and address
        tcw = Record.from_address(address).texparambuffer
        words.append(tcw)
        assert runtime.select(C.byref(List(names, 1))) == 1
        assert bind(lib, 'jp_queue_set_context', I, U, P)(0, (U * 4)(0x8000000a, 0xe0800000, tsp, tcw)) == 0
        assert bind(lib, 'jp_frames_prepare_texture', I, U)(tcw & SURFACE_MASK) == 0
        bind(lib, 'njGetkmPointer', None)()
        target = bind(lib, 'njStartVertexTexOpaque', P)()
        assert target
        C.memmove(target, vertices, len(vertices))
        bind(lib, 'njEndVertex', None, P)(target + len(vertices))
        bind(lib, 'njSetkmPointer', None)()
    frame = Q()
    assert bind(lib, 'jp_queue_status', I)() == 0
    assert bind(lib, 'jp_frames_submit', I, C.POINTER(Q))(C.byref(frame)) == 0
    return frame.value, words


def verify(workspace, build, output):
    manifest = build / 'build_verification.json'
    proof = json.loads(manifest.read_bytes())
    output.mkdir()
    catalog = TextureCatalog(output / 'local-hd')
    runtime = Runtime(Path(proof['frames_DLL']))
    reader = FrameTextures(Path(proof['DLL']), runtime.dll)
    bind = fixture.bind
    I, P, Q, S, U = fixture.I, fixture.P, fixture.Q, fixture.S, fixture.U
    source_header = None
    result = {}

    def expect_value_error(callback):
        try:
            callback()
        except ValueError:
            return
        raise AssertionError('Invalid catalog data was accepted')

    def probe_bind(lib, name, *types):
        original = bind(lib, name, *types)
        if name == 'jp_queue_set_context':
            def remember(index, header):
                nonlocal source_header
                source_header = header[2], header[3]
                return original(index, header)
            return remember
        if name != 'jp_window_render_texture_quality':
            return original

        draw_hd = bind(lib, 'jp_window_render_hd_textures', I, P, Q, P, U, U, U, U, I, P, S, P, P, P, P, P)
        read = bind(lib, 'jp_window_readback', I, P, P, S, P)
        present = bind(lib, 'jp_window_present', I, P, U, P)

        def probe(window, frame, settings, aw, ah, render, percent, rect, report, uploaded, failure):
            if not result:
                tsp, tcw = source_header
                identity = reader.identify(frame, tsp, tcw)
                assert identity is not None and catalog.load(identity) is None
                size = S()
                address = reader.surface(frame, tcw & SURFACE_MASK, C.byref(size))
                assert address and size.value
                encoded = C.string_at(address, size.value)

                dark, light = b'\x32\x58\x88\xff', b'\xc9\xe4\xf4\xff'
                pixels = ((dark * 8 + light * 8) * 8) + ((light * 8 + dark * 8) * 8)
                catalog.install(identity, 16, 16, pixels)
                reopened = TextureCatalog(catalog.directory)
                assert reopened.load(identity) == (16, 16, pixels)
                assert len(reader.collect(frame, reopened, 4 << 20)[0]) == 1
                expect_value_error(lambda: reopened.load(identity, budget=1))
                expect_value_error(lambda: reopened.path(TextureIdentity('../bad', 8, 8)))
                expect_value_error(lambda: reopened.install(identity, 16, 8, pixels[:512]))

                relocated_frame, relocated_tcw = capture_relocated_frame(runtime, encoded, tsp)
                try:
                    assert (tcw & SURFACE_MASK) != (relocated_tcw & SURFACE_MASK)
                    before_lookup = reader.identity_stats()
                    assert reader.identify(relocated_frame, tsp, relocated_tcw) == identity
                    assert reader.identity_stats()['hits'] == before_lookup['hits'] + 1
                    pool = TexturePool(reopened, 2, 4 << 20)
                    rgba = pool.load(identity)[2]
                    address_of_bytes = C.pythonapi.PyBytes_AsString
                    address_of_bytes.argtypes = [C.py_object]
                    address_of_bytes.restype = P
                    entries, storage = reader.collect(relocated_frame, pool, 4 << 20)
                    assert len(entries) == len(storage) == 1
                    assert entries[0].surface_word == relocated_tcw & SURFACE_MASK
                    assert entries[0].rgba == address_of_bytes(rgba)
                    del rgba
                    pool.clear()
                    gc.collect()
                    assert C.string_at(entries[0].rgba, entries[0].bytes) == pixels
                    region, details, count, replaced = (U * 4)(), fixture.Report(), Q(), U()
                    rc = draw_hd(window, relocated_frame, settings, aw, ah, render, percent, 1,
                                 entries, len(entries), region, C.byref(details), C.byref(count),
                                 C.byref(replaced), failure)
                    assert rc == 0 and replaced.value == 1 and count.value == 341
                    width, height = region[2:4]
                    image = C.create_string_buffer(width * height * 4)
                    assert read(window, image, len(image), failure) == 0
                    top = dark * (width // 2) + light * (width // 2)
                    bottom = light * (width // 2) + dark * (width // 2)
                    assert image.raw == top * (height // 2) + bottom * (height // 2)
                    assert present(window, 0, failure) == 0
                    preview = output / 'catalog-hd-backbuffer.png'
                    png(preview, width, height, image.raw)

                    # Exercise palette identity without substituting these colors into the draw.
                    alternate = (tcw & SURFACE_MASK) | (6 << 27)
                    palette = [0xff000000] * 256
                    with_palette = reader.identify(frame, tsp, alternate, palette)
                    assert with_palette is not None
                    assert reader.identify(frame, tsp, alternate | (1 << 25), palette + palette) == with_palette
                    palette[0] = 0xffffffff
                    assert reader.identify(frame, tsp, alternate, palette) not in (None, with_palette)

                    # Changing bytes at a reused address must miss, and
                    # returning to the old bytes must recreate the same ID.
                    source = C.create_string_buffer(encoded, len(encoded))
                    limited = FrameTextures(Path(proof['DLL']), runtime.dll)
                    with patch.object(hd_texture_catalog, 'IDENTITY_CACHE_BYTES', len(encoded) + 12):
                        assert limited.identify_surface(tsp, tcw, source, len(encoded)) == identity
                        source[0] = bytes([encoded[0] ^ 1])
                        changed = limited.identify_surface(tsp, tcw, source, len(encoded))
                        assert changed is not None and changed != identity
                        assert limited.identity_stats()['entries'] == 1
                        source[0] = encoded[:1]
                        assert limited.identify_surface(tsp, tcw, source, len(encoded)) == identity
                        assert limited.identity_stats()['hashes'] == 3
                finally:
                    assert bind(runtime.dll, 'jp_frame_release', I, Q)(relocated_frame) == 0

                stored = catalog.path(identity)
                raw = stored.read_bytes()
                stored.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
                expect_value_error(lambda: catalog.load(identity))
                catalog.install(identity, 16, 16, pixels)
                assert catalog.load(identity) == (16, 16, pixels)
                assert not list(catalog.directory.glob('.hd-*'))
                result.update(content_identity=identity.sha256, original_surface_word=tcw & SURFACE_MASK,
                              relocated_surface_word=relocated_tcw & SURFACE_MASK,
                              catalog_sha256=sha(stored), preview_sha256=sha(preview),
                              pixels_checked=width * height, replacement_uploads=1,
                              palette_identity_checked=True, corruption_detected=True,
                              encoded_identity_cache=reader.identity_stats(),
                              byte_budget_eviction_verified=True,
                              borrowed_rgba_survived_pool_release=True)
            return original(window, frame, settings, aw, ah, render, percent, rect, report, uploaded, failure)

        return probe

    with patch.object(fixture, 'bind', probe_bind):
        fixture.verify(workspace, build, output / 'quality-regression')
    assert result
    result.update(manifest_sha256=sha(manifest), verifier_sha256=sha(Path(__file__).resolve()),
                  catalog_source_sha256=sha(Path(__file__).with_name('hd_texture_catalog.py')),
                  quality_regression_sha256=sha(output / 'quality-regression/verification.json'),
                  synthetic_rgba=True, supir_verified=False, playable=False)
    evidence = json.dumps(result, indent=2)
    (output / 'verification.json').write_text(evidence + '\n', encoding='utf-8')
    print(evidence)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'build', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    verify(args.workspace.resolve(), args.build.resolve(), args.output.resolve())
