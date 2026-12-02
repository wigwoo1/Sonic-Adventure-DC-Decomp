"""Exercise the HD byte pool on a fresh, moving GPU frame per presentation."""

import argparse
import ctypes as C
import json
from pathlib import Path
from statistics import median
import struct
import time
from unittest.mock import patch

from build_native_aspect_window import sha
from hd_texture_catalog import FrameTextures, SURFACE_MASK, TextureIdentity
from host_catalog_runtime import CatalogDisplayRuntime
from host_texture_pool import PooledDisplayRuntime
from native_packet_test_support import Failure, Plan, bind
from verify_native_gpu import png
import verify_host_texture_performance as fixture


def verify(workspace, build, settings_build, output):
    output.mkdir()
    manifest = build / 'build_verification.json'
    proof = json.loads(manifest.read_bytes())
    frame_lib = C.CDLL(proof['frames_DLL'])
    reader = FrameTextures(Path(proof['DLL']), frame_lib)
    I, P, Q, U = C.c_int, C.c_void_p, C.c_uint64, C.c_uint32
    reserve = bind(frame_lib, 'jp_queue_reserve', I, U, U)
    set_context = bind(frame_lib, 'jp_queue_set_context', I, U, P)
    prepare = bind(frame_lib, 'jp_frames_prepare_texture', I, U)
    enter = bind(frame_lib, 'njGetkmPointer', None)
    start = bind(frame_lib, 'njStartVertexTexOpaque', P)
    end = bind(frame_lib, 'njEndVertex', None, P)
    leave = bind(frame_lib, 'njSetkmPointer', None)
    submit = bind(frame_lib, 'jp_frames_submit', I, C.POINTER(Q))
    release = bind(frame_lib, 'jp_frame_release', I, Q)
    live = bind(frame_lib, 'jp_frames_live_count', U)
    original_sample = fixture.sample
    measurements = []
    use_pool = False

    def factory(*args, **kwargs):
        nonlocal use_pool
        pool = use_pool
        use_pool = True
        if pool:
            return PooledDisplayRuntime(*args, **kwargs, catalog_budget=1 << 20, texture_pool_budget=1 << 20)
        return CatalogDisplayRuntime(*args, **kwargs, catalog_budget=1 << 20)

    def verify_reload(display):
        pool = display.texture_pool
        catalog = pool.catalog
        identity = TextureIdentity(next(catalog.directory.glob('*.hdtex')).stem, 8, 8)
        width, height, pixels = pool.load(identity)
        changed = bytes([pixels[0] ^ 255, *pixels[1:4]]) * width * height
        catalog.install(identity, width, height, changed)
        try:
            assert pool.load(identity)[2] == pixels
            display.reload()
            assert pool.payload_bytes == 0 and pool.load(identity)[2] == changed
        finally:
            catalog.install(identity, width, height, pixels)
            display.reload()

    def motion_sample(display, frames, config):
        if not hasattr(display, 'cache_stats'):
            return original_sample(display, frames, config)
        plan, failure = P(), Failure()
        assert reader.decoder.frame(frames[0], config.budget, C.byref(plan), C.byref(failure)) == 0
        try:
            decoded = Plan.from_address(plan.value)
            assert decoded.batch_count == 1
            pcw, isp, tsp, tcw = decoded.batches[0].header[:4]
        finally:
            reader.decoder.destroy(plan)
        context = (U * 4)(pcw, isp, tsp, tcw)
        resident = getattr(display, 'texture_pool', None)
        if resident:
            verify_reload(display)
        disk = resident.catalog if resident else display.catalog
        load_disk = disk.load
        reads = 0

        def counted_load(*args, **kwargs):
            nonlocal reads
            reads += 1
            return load_disk(*args, **kwargs)

        ticks = presents = intervals = uploaded = 0
        ids = set()
        geometry = set()
        current = None
        times = []
        preview = None
        render = display.render
        present = display.present
        read = bind(C.CDLL(proof['DLL']), 'jp_window_readback', I, P, P, C.c_size_t, P)

        def advance(steps):
            nonlocal ticks
            ticks += steps

        def acquire():
            nonlocal current
            offset = ticks % 23
            geometry.add(offset)
            assert reserve(0, 4) == 0 and set_context(0, context) == 0 and prepare(tcw & SURFACE_MASK) == 0
            enter()
            pointer = start()
            assert pointer
            vertices = b''.join(struct.pack('<I5fII', flags, x + offset, y, 1.0, u, v, 0xffffffff, 0)
                                for flags, x, y, u, v in ((0xe0000000, 5, 5, 0, 0),
                                                          (0xe0000000, 44, 5, 1, 0),
                                                          (0xf0000000, 5, 50, 0, 1)))
            C.memmove(pointer, vertices, len(vertices))
            end(pointer + len(vertices))
            leave()
            frame = Q()
            assert submit(C.byref(frame)) == 0 and frame.value not in ids
            current = frame.value
            ids.add(current)
            return current

        def timed_render(*args):
            began = time.perf_counter_ns()
            result = render(*args)
            times.append(time.perf_counter_ns() - began)
            assert result.report.triangles == 1
            return result

        def capture_present(window, interval, error):
            nonlocal preview
            if preview is None and ticks >= 12:
                pixels = C.create_string_buffer(320 * 240 * 4)
                assert read(window, pixels, len(pixels), error) == 0
                preview = pixels.raw
                assert b'\x92\x63\xdb\xff' in preview
            return present(window, interval, error)

        count_before = live()
        assert display.clock_rebase(C.byref(display.clock))
        origin = display.clock.last_counter
        deadline = time.monotonic() + 10
        with (patch.object(disk, 'load', counted_load), patch.object(display, 'render', timed_render),
              patch.object(display, 'present', capture_present)):
            while display.clock.last_counter - origin < display.clock.frequency:
                assert time.monotonic() < deadline
                try:
                    batch, result = display.step(advance, acquire, config)
                    intervals += batch.presentation_intervals
                    if result is not None:
                        presents += 1
                        uploaded += result.uploaded_texels
                finally:
                    if current is not None:
                        display.forget_frame(current)
                        assert release(current) == 0
                        current = None
        assert count_before == live() and presents == len(ids) and len(geometry) >= 20
        elapsed = (display.clock.last_counter - origin) * 1_000_000_000 // display.clock.frequency
        assert ticks == elapsed * 60 // 1_000_000_000
        assert intervals == elapsed * 240 // 1_000_000_000 and presents <= intervals
        assert reads == (1 if resident else presents)
        assert display.lookup_cache.payload_bytes == 0 and uploaded == 341
        assert preview is not None
        capture = output / ('moving-scene-pooled.png' if resident else 'moving-scene-reference.png')
        png(capture, 320, 240, preview)
        result = dict(elapsed_ns=elapsed, simulation_steps=ticks, presentation_intervals=intervals,
                      presents=presents, uploaded_texels=uploaded, median_render_call_ns=int(median(times)))
        measurements.append(dict(**result, texture_pool=resident is not None, disk_reads=reads,
                                 distinct_frames=len(ids), geometry_positions=len(geometry),
                                 resident_bytes=resident.payload_bytes if resident else 0,
                                 screenshot_sha256=sha(capture)))
        return result

    with patch.object(fixture, 'CachedDisplayRuntime', factory), patch.object(fixture, 'sample', motion_sample):
        fixture.verify(workspace, build, settings_build, output / 'render-regression')
    assert len(measurements) == 2 and [sample['texture_pool'] for sample in measurements] == [False, True]
    evidence = dict(samples=measurements, fresh_frames_retired=True, explicit_reload_updated_texture_pool=True,
                    texture_regression_sha256=sha(output / 'render-regression/verification.json'),
                    source_sha256=sha(Path(__file__).with_name('host_texture_pool.py')),
                    verifier_sha256=sha(Path(__file__).resolve()), playable=False)
    report = json.dumps(evidence, indent=2)
    (output / 'verification.json').write_text(report + '\n', encoding='utf-8')
    print(report)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'build', 'settings_build', 'output'):
        parser.add_argument('--' + name.replace('_', '-'), type=Path, required=True)
    args = parser.parse_args()
    verify(args.workspace.resolve(), args.build.resolve(), args.settings_build.resolve(), args.output.resolve())
