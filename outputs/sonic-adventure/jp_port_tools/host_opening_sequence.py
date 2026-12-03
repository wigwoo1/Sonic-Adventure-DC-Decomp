"""Play the pinned Japanese opening list using local assets and native providers."""

import argparse
from contextlib import nullcontext
import json
from pathlib import Path

from host_movie_preview import preview
from host_movie_window import MovieWindow
from native_movie_plan import read_plan


def opening_sequence(upstream, assets, build, decoder, audio, fades, input_library=None,
                     *, muted=False, input_source_factory=None, display=None, input_device=None):
    plan = read_plan(upstream)
    opening = plan['lists'][0]
    if opening['repeat'] or not opening['start_skips']:
        raise ValueError('Unexpected opening list policy.')
    files = [(assets / entry['file']).resolve() for entry in opening['movies']]
    if any(not file.is_relative_to(assets.resolve()) or not file.is_file() for file in files):
        raise ValueError('Both opening movies must be available in the local asset directory.')
    results = []
    owner = MovieWindow(build, 640, 480) if display is None else nullcontext(display)
    with owner as display:
        for index, (entry, movie) in enumerate(zip(opening['movies'], files)):
            if entry['fade'] != 'FADE_FULL':
                raise ValueError('Unsupported opening fade policy.')
            source = input_source_factory(index) if input_source_factory is not None else None
            result = preview(build, decoder, movie, 320, 448, 30000, 1001,
                             opening_geometry=True, audio_library=audio, mute_audio=muted,
                             fade_build=fades, fade_frame=entry['fade_frame'],
                             input_library=input_library, input_source=source, display=display,
                             input_device=input_device)
            results.append(dict(file=entry['file'], playback=result))
            if result.get('closed'):
                return dict(movies=results, closed=True, opening_completed=False, playable=False)
            if result['fades']['skipped']:
                break
    return dict(movies=results, opening_completed=True, opening_result=1, playable=False, shared_window=True,
                window_closed_after_sequence=display.closed,
                upstream_commit=plan['upstream_commit'],
                scope='Standalone host opening list; original game dispatcher is not integrated.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('upstream', 'assets', 'build', 'decoder', 'audio', 'fades'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--input-library', type=Path)
    parser.add_argument('--mute-audio', action='store_true')
    args = parser.parse_args()
    print(json.dumps(opening_sequence(args.upstream, args.assets, args.build, args.decoder,
                                     args.audio, args.fades, args.input_library,
                                     muted=args.mute_audio), indent=2))
