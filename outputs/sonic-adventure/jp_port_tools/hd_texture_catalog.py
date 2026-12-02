"""Local content-addressed storage for authored-renderer RGBA8 replacements."""

import ctypes as C
from collections import OrderedDict
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import re
import struct
import tempfile

from native_packet_test_support import Decoder, Failure, Plan, bind
from verify_native_texels import Level


HEADER = struct.Struct('<8sII32s')
MAGIC = b'HDRGBA1\0'
SURFACE_MASK = 0x1fffff
IDENTITY_CACHE_ENTRIES = 64
IDENTITY_CACHE_BYTES = 8 << 20


@dataclass(frozen=True)
class TextureIdentity:
    sha256: str
    width: int
    height: int


class Replacement(C.Structure):
    _fields_ = [('surface_word', C.c_uint32), ('width', C.c_uint32), ('height', C.c_uint32),
                ('rgba', C.c_void_p), ('bytes', C.c_size_t)]


class TextureBudgetError(ValueError):
    """The replacement exceeds the remaining catalog payload budget."""


@dataclass(frozen=True)
class TextureFallback:
    reason: str
    surface_word: int | None = None
    identity: str | None = None


@dataclass(frozen=True)
class CatalogSelection:
    entries: object
    buffers: list
    fallbacks: tuple


def rgba_size(width, height):
    if not 1 <= width <= 8192 or not 1 <= height <= 8192:
        raise ValueError('HD texture dimensions must be between 1 and 8192')
    return width * height * 4


def validate_dimensions(identity, width, height):
    size = rgba_size(width, height)
    if (width < identity.width or height < identity.height or
            width * identity.height != height * identity.width):
        raise ValueError('HD texture must preserve the source aspect ratio and meet its dimensions')
    return size


class TextureCatalog:
    def __init__(self, directory):
        self.directory = Path(directory)

    def path(self, identity):
        if not re.fullmatch('[0-9a-f]{64}', identity.sha256):
            raise ValueError('Invalid texture identity')
        return self.directory / (identity.sha256 + '.hdtex')

    def install(self, identity, width, height, rgba):
        if len(rgba) != validate_dimensions(identity, width, height):
            raise ValueError('Unexpected RGBA byte count')
        destination = self.path(identity)
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(dir=destination.parent, prefix='.hd-', delete=False) as file:
                temporary = Path(file.name)
                file.write(HEADER.pack(MAGIC, width, height, hashlib.sha256(rgba).digest()))
                file.write(rgba)
                file.flush()
                os.fsync(file.fileno())
            os.replace(temporary, destination)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def load(self, identity, budget=None):
        try:
            file = self.path(identity).open('rb')
        except FileNotFoundError:
            return None
        with file:
            header = file.read(HEADER.size)
            if len(header) != HEADER.size:
                raise ValueError('Truncated HD texture header')
            magic, width, height, checksum = HEADER.unpack(header)
            if magic != MAGIC:
                raise ValueError('Unknown HD texture format')
            size = validate_dimensions(identity, width, height)
            if budget is not None and size > budget:
                raise TextureBudgetError('The HD replacement list exceeds its memory budget')
            rgba = file.read(size + 1)
        if len(rgba) != size or hashlib.sha256(rgba).digest() != checksum:
            raise ValueError('HD texture pixels do not match their stored checksum or dimensions')
        return width, height, rgba


class FrameTextures:
    def __init__(self, renderer_dll, frames_library):
        self.decoder = Decoder(renderer_dll)
        self.surface = bind(frames_library, 'jp_frame_surface', C.c_void_p,
                            C.c_uint64, C.c_uint32, C.POINTER(C.c_size_t))
        self.describe = bind(self.decoder.dll, 'jp_texel_describe', C.c_int,
                             C.c_uint32, C.c_uint32, C.c_uint, C.c_uint, C.POINTER(Level))
        self.identities = OrderedDict()
        self.identity_payload_bytes = 0
        self.identity_hits = 0
        self.identity_hashes = 0

    def identity_stats(self):
        return dict(hits=self.identity_hits, hashes=self.identity_hashes, entries=len(self.identities),
                    payload_bytes=self.identity_payload_bytes)

    def identify(self, frame, tsp, tcw, palette=(), stride=0):
        source_size = C.c_size_t()
        source = self.surface(frame, tcw & SURFACE_MASK, C.byref(source_size))
        return self.identify_surface(tsp, tcw, source, source_size.value, palette, stride)

    def identify_surface(self, tsp, tcw, source, source_size, palette=(), stride=0):
        level = Level()
        if self.describe(tsp, tcw, 0, stride, C.byref(level)) != 0:
            return None
        if not source or source_size < level.required_source_bytes:
            return None

        layout = tcw & ~SURFACE_MASK
        if level.format == 5:
            palette_start, palette_count = ((tcw >> 21) & 63) * 16, 16
        elif level.format == 6:
            palette_start, palette_count = ((tcw >> 25) & 3) * 256, 256
        else:
            palette_start = palette_count = 0
        if palette_count:
            if len(palette) < palette_start + palette_count:
                return None
            # The bank number only relocates the same colors in palette memory.
            layout &= 0xf8000000
        colors = palette[palette_start:palette_start + palette_count]
        source_stride = stride if not palette_count and (tcw & 0x06000000) == 0x06000000 else 0
        metadata = struct.pack('<III', tsp & 63, layout, source_stride) + struct.pack(
            '<' + 'I' * len(colors), *colors)
        encoded = C.string_at(source, level.required_source_bytes)
        # Compare the complete encoding and palette. A surface address can be
        # reused or show changed content even while the preview remains open.
        key = metadata, encoded
        known = self.identities.get(key)
        if known is not None:
            self.identity_hits += 1
            self.identities.move_to_end(key)
            return known
        self.identity_hashes += 1
        fingerprint = hashlib.sha256(b'host-scene-texture-v1\0')
        fingerprint.update(metadata)
        fingerprint.update(encoded)
        identity = TextureIdentity(fingerprint.hexdigest(), level.width, level.height)
        charge = len(metadata) + len(encoded)
        if charge <= IDENTITY_CACHE_BYTES:
            while (len(self.identities) >= IDENTITY_CACHE_ENTRIES or
                   charge > IDENTITY_CACHE_BYTES - self.identity_payload_bytes):
                (old_metadata, old_encoded), _ = self.identities.popitem(last=False)
                self.identity_payload_bytes -= len(old_metadata) + len(old_encoded)
            self.identities[key] = identity
            self.identity_payload_bytes += charge
        return identity

    def references(self, frame, budget):
        if budget < 0:
            raise ValueError('The frame inspection budget must be nonnegative')
        plan, failure = C.c_void_p(), Failure()
        if self.decoder.frame(frame, budget, C.byref(plan), C.byref(failure)) != 0:
            raise ValueError(f'Cannot inspect the retained frame packet list ({failure.code})')
        references = {}
        try:
            owned = Plan.from_address(plan.value)
            for i in range(owned.batch_count):
                batch = owned.batches[i]
                if not batch.triangle_count or not batch.header[0] & 8:
                    continue
                tsp, tcw = batch.header[2:4]
                references.setdefault((tsp & 63, tcw), (tsp, tcw))
        finally:
            self.decoder.destroy(plan)
        return tuple(references.values())

    def collect(self, frame, catalog, budget, palette=(), stride=0):
        selection = self.collect_with_fallbacks(frame, catalog, budget, palette, stride)
        return selection.entries, selection.buffers

    def collect_with_fallbacks(self, frame, catalog, budget, palette=(), stride=0):
        identities = {}
        ambiguous = set()
        for tsp, tcw in self.references(frame, budget):
            word, identity = tcw & SURFACE_MASK, self.identify(frame, tsp, tcw, palette, stride)
            if word in identities and identities[word] != identity:
                ambiguous.add(word)
            identities[word] = identity
        entries = []
        buffers = []
        fallbacks = []
        for word, identity in sorted(identities.items()):
            if word in ambiguous or identity is None:
                fallbacks.append(TextureFallback('ambiguous' if word in ambiguous else 'unidentified', word))
                continue
            try:
                payload = catalog.load(identity, budget)
                if payload is not None:
                    width, height, rgba = payload
                    # The renderer reads a const pointer synchronously. Keep
                    # the original immutable bytes pinned instead of copying
                    # each cached HD payload for every new frame.
                    pixels = C.c_char_p(rgba)
                    buffers.append(pixels)
                    entries.append(Replacement(word, width, height, C.cast(pixels, C.c_void_p), len(rgba)))
                    budget -= len(rgba)
                    continue
                reason = 'missing'
            except TextureBudgetError:
                reason = 'budget'
            except ValueError:
                reason = 'invalid'
            except OSError:
                reason = 'unavailable'
            except MemoryError:
                reason = 'allocation'
            fallbacks.append(TextureFallback(reason, word, identity.sha256))
        # Keep the buffers alive until the synchronous native render completes.
        return CatalogSelection((Replacement * len(entries))(*entries), buffers, tuple(fallbacks))
