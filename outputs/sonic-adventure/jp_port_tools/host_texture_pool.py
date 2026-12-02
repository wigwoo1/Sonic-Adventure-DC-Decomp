"""Keep validated HD texture bytes resident across changing frame IDs."""

from collections import OrderedDict

from host_catalog_runtime import CatalogDisplayRuntime


class TexturePool:
    def __init__(self, catalog, max_entries, budget):
        if max_entries < 1 or budget < 1:
            raise ValueError('Choose positive HD texture pool limits')
        self.catalog = catalog
        self.max_entries = max_entries
        self.budget = budget
        self.entries = OrderedDict()
        self.hits = 0
        self.reads = 0
        self.payload_bytes = 0

    def load(self, identity, budget=None):
        if identity in self.entries:
            result, charge = self.entries[identity]
            if result is not None and budget is not None and charge > budget:
                raise ValueError('The HD replacement list exceeds its memory budget')
            self.entries.move_to_end(identity)
            self.hits += 1
            return result

        self.reads += 1
        result = self.catalog.load(identity, budget)
        charge = len(result[2]) if result is not None else 0
        if charge <= self.budget:
            while len(self.entries) >= self.max_entries or charge > self.budget - self.payload_bytes:
                _, (_, evicted) = self.entries.popitem(last=False)
                self.payload_bytes -= evicted
            self.entries[identity] = result, charge
            self.payload_bytes += charge
        return result

    def clear(self):
        self.entries.clear()
        self.payload_bytes = 0


class PooledDisplayRuntime(CatalogDisplayRuntime):
    def __init__(self, window, renderer, frames, store, simulation_hz, catalog=None, *,
                 cache_budget, catalog_budget, texture_pool_budget, max_textures=128):
        self.texture_pool = TexturePool(catalog, max_textures, texture_pool_budget) if catalog else None
        super().__init__(window, renderer, frames, store, simulation_hz, self.texture_pool,
                         cache_budget=cache_budget, catalog_budget=catalog_budget)

    def apply(self, pending):
        super().apply(pending)
        if self.texture_pool is not None:
            self.texture_pool.clear()

    def close(self):
        if self.texture_pool is not None:
            self.texture_pool.clear()
        super().close()
