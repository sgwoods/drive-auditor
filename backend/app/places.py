"""Names of places for coordinates, from a list stored with the tool. Nothing is looked up online.

The list comes from GeoNames (geonames.org), licensed under CC BY 4.0.
"""

from __future__ import annotations

import gzip
import json
import math
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

LIST = Path(__file__).parent / "data" / "places.tsv.gz"
FAR = 60  # Kilometres. Beyond this no place on the list says much about a photo.


class Place(NamedTuple):
    name: str
    region: str
    country: str

    @property
    def full(self) -> str:
        return ", ".join(dict.fromkeys(part for part in self if part))


Town = tuple[float, float, int, str, int]  # Latitude, longitude, people, name and number of the region.


@lru_cache(maxsize=1)
def _towns() -> tuple[list[list[str]], dict[tuple[int, int], list[Town]]]:
    """The list, in squares of one degree. Read once, on first use."""
    with gzip.open(LIST, "rt", encoding="utf-8") as lines:
        next(lines)  # Where it comes from.
        regions = json.loads(next(lines))
        squares: dict[tuple[int, int], list[Town]] = defaultdict(list)
        for line in lines:
            name, latitude, longitude, people, region = line.rstrip("\n").split("\t")
            squares[math.floor(float(latitude)), math.floor(float(longitude))].append((float(latitude), float(longitude), int(people), name, int(region)))
    return regions, dict(squares)


def apart(one: tuple[float, float], other: tuple[float, float]) -> float:
    """Kilometres between two points."""
    a, b = math.radians(one[0]), math.radians(other[0])
    half = math.sin((b - a) / 2) ** 2 + math.cos(a) * math.cos(b) * math.sin(math.radians(other[1] - one[1]) / 2) ** 2
    return 12742 * math.asin(math.sqrt(min(1.0, half)))


@lru_cache(maxsize=20000)
def near(latitude: float, longitude: float) -> Place | None:
    """The town or city a point is in, or the nearest one. A city reaches further than a village, so its own districts don't hide it."""
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180) or (latitude, longitude) == (0, 0):  # What a camera without a signal may save.
        return None
    regions, squares = _towns()
    wide = min(180, math.ceil(FAR / 111 / max(0.01, math.cos(math.radians(latitude)))))
    row, column = math.floor(latitude), math.floor(longitude)
    best: tuple[float, Town] | None = None
    for y in range(row - 1, row + 2):
        for x in {(column + step + 180) % 360 - 180 for step in range(-wide, wide + 1)}:
            for town in squares.get((y, x), ()):
                away = apart((latitude, longitude), (town[0], town[1]))
                if away <= FAR:
                    score = away - math.sqrt(town[2] / 6000)  # A rough size in kilometres, from how many people live there.
                    if best is None or score < best[0]:
                        best = score, town
    return Place(best[1][3], *regions[best[1][4]]) if best else None
