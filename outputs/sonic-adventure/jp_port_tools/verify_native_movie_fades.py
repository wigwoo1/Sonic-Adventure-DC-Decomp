"""Exercise the original fade boundaries in a private native calculation DLL."""

import argparse
import ctypes as C
import hashlib
import json
from pathlib import Path


def verify(directory):
    manifest = json.loads((directory / 'build_verification.json').read_text())
    dll = directory / 'movie_fades.dll'
    assert hashlib.sha256(dll.read_bytes()).hexdigest() == manifest['dll_sha256']
    lib = C.CDLL(str(dll))
    begin, tick = lib.jp_movie_fade_begin, lib.jp_movie_fade_tick
    begin.argtypes = [C.c_int] * 2
    tick.argtypes = [C.c_int] * 4
    bright, volume, state, cast = [getattr(lib, 'jp_movie_fade_' + n)
                                   for n in ('brightness', 'volume', 'state', 'cast')]
    for f in (begin, tick, bright, volume, state, cast):
        f.restype = C.c_int
    checks = []

    def check(condition, label):
        assert condition, label
        checks.append(label)

    check(begin(1, 170) == 0 and bright() == 0, 'full fade begins black')
    for t in range(101):
        tick(0, t, t, 0)
        check(bright() == t * 192 // 100, 'fade-in brightness at hundredth ' + str(t))
    check(state() == 1, 'fade-in reaches play state')
    tick(0, 170, 566, 0)
    check(state() == 2 and bright() == 192, 'fade threshold changes state before changing brightness')
    tick(0, 171, 570, 0)
    check(bright() == 185, 'first full fade-out step')
    tick(0, 200, 666, 0)
    check(bright() == 0 and state() == 2, 'zero brightness precedes done state')
    tick(0, 201, 670, 0)
    check(state() == 3, 'full fade completes after zero boundary')
    check(tick(0, 202, 673, 1) == 1, 'opening Start exits already-dark movie')
    begin(2, 170)
    tick(1, 100, 100, 0)
    tick(1, 170, 566, 0)
    tick(1, 171, 570, 0)
    check(bright() == 92, 'half fade uses half-brightness denominator')
    begin(0, 390)
    check(bright() == 192 and state() == 1, 'out-only movie starts fully visible')
    tick(0, 20, 66, 1)
    check(state() == 5 and bright() == 192, 'Start begins skip fade immediately')
    tick(0, 25, 83, 0)
    check(bright() == 128 and volume() == -15, 'skip fades brightness and volume together')
    check(tick(0, 35, 116, 0) == 1 and bright() == 0, 'skip exits at fifteen frames')
    begin(1, 170)
    tick(0, 15, 50, 1)
    check(bright() == 96 and state() == 0, 'Start during fade-in defers skip')
    tick(0, 30, 100, 0)
    check(state() == 4 and bright() == 192, 'deferred skip activates after fade-in')
    tick(0, 31, 103, 0)
    check(tick(0, 46, 153, 0) == 1, 'deferred skip completes')
    begin(0, 390)
    tick(1, 20, 66, 1)
    check(state() == 1, 'retail non-opening Start does not skip')
    begin(1, 300)
    tick(7, 100, 100, 0)
    tick(7, 300, 1000, 0)
    tick(7, 315, 1050, 0)
    check(cast() == 127 and bright() == 192, 'credits fade raises overlay instead of dimming video')
    tick(7, 330, 1100, 0)
    check(cast() == -1 and state() == 3, 'credits reaches solid black sentinel')
    check(begin(-1, 0) == -1 and tick(9, 0, 0, 0) == -1, 'host wrapper rejects invalid selectors')
    return dict(checks=len(checks), labels=checks, build=manifest, runtime_verified=True,
                original_fade_bodies_unchanged=True, playable=False, overall_completion_percent=10,
                limitations=['Isolated calculation provider; not connected to movie rendering or audio.',
                             'Original main-loop cadence and physical synchronization remain unqualified.'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build', type=Path, required=True)
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    report = verify(args.build.resolve())
    with args.report.open('x') as output:
        json.dump(report, output, indent=2)
        output.write('\n')
    print(json.dumps(dict(checks=report['checks'], runtime_verified=True)))
