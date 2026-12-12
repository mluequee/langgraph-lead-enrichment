"""Phase 2 area registry: where the sourcing job pulls from and where its data lives (plan sections 3 and 4).

An `Area` is a longitude/latitude box, an optional address locality, an optional two-letter address region, and a
data folder that must sit inside <repo>/data/ (checked with paths.resolve_data_dir, so the data stays gitignored).

AREAS holds `charlotte_dev` only: the phase 0 NC/SC box plus locality "charlotte" (protocol section 2.1, D7). Any
other area is added word for word from the protocol, in its own commit, before the `e2e-sealed-run` tag (plan
decision 17). Nothing here reads data or touches the network.
"""
import math
import os
import re
from dataclasses import dataclass

import paths

_REGION_RE = re.compile(r"[A-Z]{2}")


def _as_float(label, v):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValueError(f"{label} must be a number (got {type(v).__name__})")
    f = float(v)
    if not math.isfinite(f):
        raise ValueError(f"{label} must be finite")
    return f


@dataclass(frozen=True)
class Area:
    name: str
    lon_lo: float
    lon_hi: float
    lat_lo: float
    lat_hi: float
    data_dir: str                      # repo-relative, e.g. data/e2e/charlotte
    locality: str | None = None        # compared case-insensitively with addresses[1].locality
    region: str | None = None          # two capital letters, compared with addresses[1].region

    def __post_init__(self):
        if not isinstance(self.name, str) or not re.fullmatch(r"[a-z][a-z0-9_]*", self.name):
            raise ValueError("area name must be lowercase letters, digits and underscores")
        for f in ("lon_lo", "lon_hi", "lat_lo", "lat_hi"):
            object.__setattr__(self, f, _as_float(f, getattr(self, f)))
        if not (-180.0 <= self.lon_lo < self.lon_hi <= 180.0):
            raise ValueError("longitude box must satisfy -180 <= lon_lo < lon_hi <= 180")
        if not (-90.0 <= self.lat_lo < self.lat_hi <= 90.0):
            raise ValueError("latitude box must satisfy -90 <= lat_lo < lat_hi <= 90")
        if self.locality is not None and (not isinstance(self.locality, str) or not self.locality.strip()):
            raise ValueError("locality must be a non-empty string or None")
        if self.region is not None and (not isinstance(self.region, str) or not _REGION_RE.fullmatch(self.region)):
            raise ValueError("region must be two capital letters (e.g. 'NC') or None")
        if not isinstance(self.data_dir, str) or not self.data_dir or os.path.isabs(self.data_dir):
            raise ValueError("data_dir must be a repo-relative path inside data/")
        self.data_path()               # raises ValueError unless the folder sits inside <repo>/data/

    def data_path(self, root=paths.ROOT):
        """Absolute data folder, checked by paths.resolve_data_dir (read from the repo root, not the current folder)."""
        return paths.resolve_data_dir(os.path.join(root, self.data_dir), root)


AREAS = {
    "charlotte_dev": Area(
        name="charlotte_dev",
        lon_lo=-84.4, lon_hi=-75.4, lat_lo=32.0, lat_hi=36.6,     # phase 0 NC/SC box (overture_coverage.BBOX)
        locality="charlotte",
        data_dir="data/e2e/charlotte",
    ),
}


def get_area(name):
    """The registered area, or KeyError naming the registered ones."""
    try:
        return AREAS[name]
    except KeyError:
        raise KeyError(f"unknown area {name!r}; registered: {sorted(AREAS)}") from None
