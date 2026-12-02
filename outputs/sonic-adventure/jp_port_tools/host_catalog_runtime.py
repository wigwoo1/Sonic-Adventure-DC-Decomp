"""Bounded reuse of catalog lookup results for immutable retained frames."""

from collections import OrderedDict

from host_cached_display_runtime import CachedDisplayRuntime


class FrameLookupCache:
    def __init__(self, reader, max_frames, budget):
        if max_frames < 1 or budget < 1:
            raise ValueError('Choose positive frame and payload limits for the catalog cache')
        self.reader = reader
        self.max_frames = max_frames
        self.budget = budget
        self.entries = OrderedDict()
        self.payload_bytes = 0
        self.hits = 0
        self.misses = 0

    def collect(self, frame, catalog, budget, palette=(), stride=0):
        selection = self.collect_with_fallbacks(frame, catalog, budget, palette, stride)
        return selection.entries, selection.buffers

    def collect_with_fallbacks(self, frame, catalog, budget, palette=(), stride=0):
        key = frame, catalog, budget, tuple(palette), stride
        if key in self.entries:
            self.hits += 1
            self.entries.move_to_end(key)
            return self.entries[key][0]

        self.misses += 1
        selection = self.reader.collect_with_fallbacks(frame, catalog, budget, palette, stride)
        self.remember(key, selection)
        return selection

    def remember(self, key, selection):
        charge = sum(entry.bytes for entry in selection.entries)
        if charge <= self.budget:
            prior = self.entries.pop(key, None)
            if prior is not None:
                self.payload_bytes -= prior[1]
            while len(self.entries) >= self.max_frames or charge > self.budget - self.payload_bytes:
                _, (_, released) = self.entries.popitem(last=False)
                self.payload_bytes -= released
            self.entries[key] = selection, charge
            self.payload_bytes += charge

    def forget(self, frame):
        for key in tuple(self.entries):
            if key[0] == frame:
                _, charge = self.entries.pop(key)
                self.payload_bytes -= charge

    def clear(self):
        self.entries.clear()
        self.payload_bytes = 0


class CatalogDisplayRuntime(CachedDisplayRuntime):
    """Cache catalog bindings while the caller's retained frame IDs stay live."""

    def __init__(self, window, renderer, frames, store, simulation_hz, catalog=None, *,
                 cache_budget, catalog_budget, max_catalog_frames=8):
        self.lookup_cache = None
        super().__init__(window, renderer, frames, store, simulation_hz, catalog, cache_budget=cache_budget)
        if self.textures is not None:
            try:
                self.lookup_cache = FrameLookupCache(self.textures, max_catalog_frames, catalog_budget)
            except ValueError:
                self.close()
                raise
            self.textures = self.lookup_cache

    def apply(self, pending):
        super().apply(pending)
        if self.lookup_cache is not None:
            self.lookup_cache.clear()

    def forget_frame(self, frame):
        """Drop catalog buffers when the caller retires a retained frame."""
        if self.lookup_cache is not None:
            self.lookup_cache.forget(frame)
        if self.catalog_cache is not None and self.catalog_cache[0][0] == frame:
            self.catalog_cache = None

    def _remember_budget_fallback(self, key, selection):
        super()._remember_budget_fallback(key, selection)
        if self.lookup_cache is not None:
            self.lookup_cache.remember(key, selection)

    def close(self):
        if self.lookup_cache is not None:
            self.lookup_cache.clear()
        super().close()
