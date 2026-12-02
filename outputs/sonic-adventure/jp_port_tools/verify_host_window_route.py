"""Read adapter routing from an actual DXGI swapchain and check prior rendering."""

import argparse
import ctypes as C
import json
from pathlib import Path
from unittest.mock import patch

from build_native_aspect_window import sha
import verify_native_aspect_window as fixture


class Route(C.Structure):
    _fields_ = [
        ('render_low', C.c_uint32), ('render_high', C.c_int32),
        ('output_low', C.c_uint32), ('output_high', C.c_int32),
        ('output_matches', C.c_uint32),
        ('width', C.c_uint32), ('height', C.c_uint32),
        ('desktop_rect', C.c_int32 * 4),
        ('render_adapter', C.c_wchar * 128), ('output_adapter', C.c_wchar * 128),
        ('monitor_name', C.c_wchar * 32),
    ]


def verify(workspace, build, output):
    output.mkdir()
    results = []
    fixture_bind = fixture.bind

    def intercept(lib, name, *types):
        original = fixture_bind(lib, name, *types)
        if name != 'jp_window_resize':
            return original
        query = fixture_bind(lib, 'jp_window_query_route', fixture.I, fixture.P,
                             C.POINTER(Route), fixture.P)

        def resize(window, width, height, failure):
            if not results:
                route = Route()
                C.memset(C.byref(route), 0xa5, C.sizeof(route))
                unchanged = bytes(route)
                assert query(None, C.byref(route), failure) == 1
                assert query(window, None, failure) == 1 and bytes(route) == unchanged
                for size in ((320, 240), (3840, 2160), (7680, 4320)):
                    assert original(window, *size, failure) == 0
                    assert query(window, C.byref(route), failure) == 0
                    assert (route.width, route.height) == size
                    assert route.monitor_name and route.render_adapter
                    left, top, right, bottom = route.desktop_rect
                    assert right > left and bottom > top
                    render_luid = (route.render_high, route.render_low)
                    output_luid = (route.output_high, route.output_low)
                    assert any(render_luid)
                    assert bool(route.output_adapter) == (route.output_matches == 1)
                    if route.output_matches != 1:
                        assert not any(output_luid)
                    results.append(dict(backbuffer=size, desktop_rect=list(route.desktop_rect),
                                        monitor=route.monitor_name, render=route.render_adapter,
                                        output=route.output_adapter or None,
                                        output_matches=route.output_matches,
                                        same_adapter=(render_luid == output_luid)
                                        if route.output_matches == 1 else None))
            return original(window, width, height, failure)

        return resize

    with patch.object(fixture, 'bind', intercept):
        fixture.verify(workspace, build, output / 'aspect-regression')
    assert len(results) == 3
    evidence = dict(samples=results, invalid_arguments_verified=2, physical_scanout_verified=False,
                    playable=False, build_manifest_sha256=sha(build / 'build_verification.json'),
                    aspect_regression_sha256=sha(output / 'aspect-regression/verification.json'),
                    verifier_sha256=sha(Path(__file__).resolve()))
    report = json.dumps(evidence, indent=2) + '\n'
    (output / 'verification.json').write_text(report, encoding='utf-8')
    print(report)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'build', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    verify(args.workspace.resolve(), args.build.resolve(), args.output.resolve())
