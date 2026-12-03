"""Read the pinned Japanese movie lists for a native playback provider."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess


PIN = '25a3d3154dbe657325e97dbe8c5291086f6af5c0'


def read_plan(upstream):
    relative = 'modules/movie/movie.c'
    source = (upstream / relative).read_bytes()
    pinned = subprocess.check_output(['git', '-C', str(upstream), 'show', PIN + ':' + relative])
    if source != pinned:
        raise ValueError('The movie source differs from the supported Japanese revision.')
    text = re.sub(r'/\*.*?\*/', '', source.decode('utf-8'), flags=re.S)
    table, = re.findall(r'static struct movie movies\[10\]\s*=\s*\{(.*?)\};', text, re.S)
    movies = []
    for filename, fade, frame in re.findall(
            r'\{"([A-Z0-9_]+\.SFD)",\s*(FADE_OUT_ONLY|FADE_FULL|FADE_HALF),\s*(\d+)\}', table):
        movies.append(dict(file=filename, fade=fade, fade_frame=int(frame)))
    if len(movies) != 10:
        raise ValueError('Unexpected movie table.')
    lists = []
    for index in range(9):
        body, = re.findall(r'static Sint8 movie_list' + str(index) + r'\[\]\s*=\s*\{([^}]+)\};', text)
        entries = [part.strip() for part in body.split(',')]
        if entries[-1] not in ('LIST_END', 'LIST_REPEAT'):
            raise ValueError('Unknown movie list terminator.')
        indices = [int(value) for value in entries[:-1]]
        if not indices or any(value < 0 or value >= len(movies) for value in indices):
            raise ValueError('Invalid movie list index.')
        lists.append(dict(index=index, movies=[movies[value] for value in indices],
                          repeat=entries[-1] == 'LIST_REPEAT', start_skips=index == 0))
    return dict(upstream_commit=PIN, source_sha256=hashlib.sha256(source).hexdigest(),
                lists=lists, decoder_integrated=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--upstream', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(read_plan(args.upstream.resolve()), indent=2))
