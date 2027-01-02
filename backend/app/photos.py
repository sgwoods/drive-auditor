"""What is known about photos, and what a set of them has in common. It takes plain details, and knows nothing about Drive or the database,
so photos from anywhere can be grouped and named the same way."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from . import places

FIRST_YEAR = 1990  # A camera whose clock was never set gives an early date.
TAKEN = re.compile(r"(\d{4})[:-](\d\d)[:-](\d\d)")
FEWEST = 3
MOST = 0.6
ELSEWHERE = 50  # Kilometres between places that are worth a group each.


@dataclass(frozen=True)
class Photo:
    """One file, as its source described it. The time it was taken has no time zone."""
    id: str
    name: str = ""
    created: str | None = None
    taken: str | None = None
    camera: str | None = None
    latitude: float | None = None
    longitude: float | None = None

    @property
    def day(self) -> str | None:
        return taken_day(self.taken, self.created)

    @property
    def place(self) -> places.Place | None:
        return None if self.latitude is None or self.longitude is None else places.near(self.latitude, self.longitude)


def taken_day(taken: str | None, created: str | None) -> str | None:
    """The day a photo says it was taken, unless that can't be true."""
    found = TAKEN.match(taken or "")
    if not found:
        return None
    try:
        day = datetime(*map(int, found.groups()))  # type: ignore[arg-type]
    except ValueError:
        return None
    latest = moment(created).replace(tzinfo=None) + timedelta(days=2) if created else None
    return None if day.year < FIRST_YEAR or latest and day > latest else day.strftime("%Y-%m-%d")


def moment(created: str) -> datetime:
    return datetime.fromisoformat(created.replace("Z", "+00:00")).astimezone()  # The day it was here, not in London.


def main_place(photos: Iterable[Photo]) -> tuple[places.Place, int, int] | None:
    """Where most of these were taken, how many were there, and how many say where they were. Nothing if they don't agree."""
    found = [place for photo in photos if (place := photo.place)]
    if len(found) < FEWEST:
        return None
    place, number = Counter(found).most_common(1)[0]
    return (place, number, len(found)) if number >= max(FEWEST, len(found) * MOST) else None


def by_place(photos: list[Photo]) -> list[list[Photo]]:
    """Split photos taken far apart. Ones that don't say where go with the largest set, and so do a few strays."""
    sets: list[list[Photo]] = []
    for place, _ in Counter(place for photo in photos if (place := photo.place)).most_common():
        here = [photo for photo in photos if photo.place == place]
        for known in sets:
            if places.apart(_point(known[0]), _point(here[0])) <= ELSEWHERE:
                known += here
                break
        else:
            sets.append(here)
    large = sorted((one for one in sets if len(one) >= FEWEST), key=len, reverse=True)
    if len(large) < 2:
        return [photos]
    placed = {photo.id for one in large for photo in one}
    large[0] += [photo for photo in photos if photo.id not in placed]
    return large


def _point(photo: Photo) -> tuple[float, float]:
    assert photo.latitude is not None and photo.longitude is not None
    return photo.latitude, photo.longitude
