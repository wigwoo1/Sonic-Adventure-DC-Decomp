"""Review local SUPIR batch candidates side by side and save a new review file."""

import argparse
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageDraw, ImageTk

from supir_texture_bridge import (
    read_job, read_review, replacement_image, validate_review_result,
)


def review_images(entry, jobs, results):
    identity = entry['identity']
    if not re.fullmatch('[0-9a-f]{64}', identity):
        raise ValueError('Invalid texture identity in the review.')
    job = Path(entry['job']).resolve()
    candidate = (results / identity).resolve()
    if not job.is_relative_to(jobs) or not candidate.is_relative_to(results):
        raise ValueError('The review entry points outside the selected job or result folder.')
    texture, size, original = read_job(job, entry['job_sha256'])
    if texture.sha256 != identity:
        raise ValueError('The source job has a different texture identity.')
    rendered, checksum, receipt = validate_review_result(candidate, size, job)
    if checksum != entry['png_sha256'] or receipt != entry['run_sha256']:
        raise ValueError('This result has changed. Generate a fresh batch review.')
    return original, replacement_image(original, size, rendered, checksum)


def thumbnail(image):
    image.thumbnail((320, 320), Image.Resampling.NEAREST)
    if max(image.size) <= 160:
        zoom = max(1, 320 // max(image.size))
        image = image.resize((image.width * zoom, image.height * zoom), Image.Resampling.NEAREST)
    canvas = Image.new('RGBA', (320, 320), '#34383f')
    draw = ImageDraw.Draw(canvas)
    for y in range(0, 320, 16):
        for x in range(0, 320, 16):
            if (x // 16 + y // 16) % 2:
                draw.rectangle((x, y, x + 15, y + 15), fill='#515662')
    canvas.alpha_composite(image, ((320 - image.width) // 2, (320 - image.height) // 2))
    return canvas


def write_review(manifest, output):
    with TemporaryDirectory(dir=output.parent, prefix='.supir-review-') as directory:
        stage = Path(directory) / 'review.json'
        stage.write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
        os.link(stage, output)


class ReviewPanel:
    def __init__(self, window, manifest, jobs, results, output):
        self.window, self.manifest = window, manifest
        self.jobs, self.results, self.output = jobs, results, output
        self.entries = [entry for entry in manifest['entries'] if entry.get('status') == 'available']
        if not self.entries:
            raise ValueError('This review has no available candidates.')
        self.index = 0
        self.images = []
        self.saved = False
        window.title('HD Texture Review')
        frame = ttk.Frame(window, padding=16)
        frame.pack(fill='both', expand=True)
        self.position, self.status = tk.StringVar(window), tk.StringVar(window)
        ttk.Label(frame, textvariable=self.position).grid(row=0, column=0, columnspan=2, sticky='w')
        self.views = []
        for col, title in enumerate(('Original', 'HD replacement')):
            ttk.Label(frame, text=title).grid(row=1, column=col, pady=(10, 4))
            image = ttk.Label(frame)
            image.grid(row=2, column=col, padx=6)
            self.views.append(image)
        ttk.Label(frame, textvariable=self.status, wraplength=640).grid(
            row=3, column=0, columnspan=2, sticky='w', pady=(8, 4))
        actions = ttk.Frame(frame)
        actions.grid(row=4, column=0, columnspan=2, sticky='ew', pady=(6, 0))
        self.previous = ttk.Button(actions, text='Previous', command=lambda: self.move(-1))
        self.previous.pack(side='left', padx=(0, 6))
        self.next = ttk.Button(actions, text='Next', command=lambda: self.move(1))
        self.next.pack(side='left', padx=(0, 14))
        self.decisions = {}
        for label, decision in (('Approve', 'approved'), ('Reject', 'rejected'), ('Pending', 'pending')):
            control = ttk.Button(actions, text=label, command=lambda value=decision: self.decide(value))
            control.pack(side='left', padx=(0, 4))
            self.decisions[decision] = control
        self.save_button = ttk.Button(actions, text='Save review', command=self.save)
        self.save_button.pack(side='right')
        window.bind('<Left>', lambda _event: self.move(-1))
        window.bind('<Right>', lambda _event: self.move(1))
        self.show()

    @property
    def current(self):
        return self.entries[self.index]

    def move(self, offset):
        target = self.index + offset
        if 0 <= target < len(self.entries):
            self.index = target
            self.show()

    def show(self):
        self.previous.state(['disabled' if self.index == 0 else '!disabled'])
        self.next.state(['disabled' if self.index == len(self.entries) - 1 else '!disabled'])
        self.position.set(f'Texture {self.index + 1} of {len(self.entries)}')
        try:
            images = review_images(self.current, self.jobs, self.results)
        except (KeyError, OSError, ValueError) as error:
            self.status.set(str(error))
            images = (Image.new('RGBA', (320, 320)),) * 2
            self.available = False
        else:
            original, replacement = images
            self.status.set(f'{original.width} × {original.height} → {replacement.width} × {replacement.height}'
                            f'   ·   {self.current["decision"].capitalize()}')
            self.available = True
        self.images = [ImageTk.PhotoImage(thumbnail(image), master=self.window) for image in images]
        for view, icon in zip(self.views, self.images, strict=True):
            view.configure(image=icon)
        for decision, control in self.decisions.items():
            enabled = not self.saved and (self.available or decision == 'pending')
            control.state(['!disabled' if enabled else 'disabled'])

    def decide(self, value):
        if self.saved or not self.available and value != 'pending':
            return
        self.current['decision'] = value
        self.show()

    def save(self):
        try:
            write_review(self.manifest, self.output)
        except OSError as error:
            self.status.set(f'Could not save a new review file. {error}')
            return
        self.saved = True
        for button in (*self.decisions.values(), self.save_button):
            button.state(['disabled'])
        self.status.set(f'Review saved to {self.output.name}.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('jobs', 'result', 'review', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists() or not output.parent.is_dir():
        parser.error('Choose a new output filename in an existing directory.')
    window = tk.Tk()
    try:
        ReviewPanel(window, read_review(args.review), args.jobs.resolve(), args.result.resolve(), output)
    except (OSError, ValueError) as error:
        window.destroy()
        parser.exit(1, f'Could not open the texture review. {error}\n')
    window.mainloop()


if __name__ == '__main__':
    main()
