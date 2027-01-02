"""Photo details as their source gave them, kept apart from where the files live."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable
from typing import Any

from .photos import Photo


def keep(conn: sqlite3.Connection, item: dict[str, Any]) -> None:
    """Save what Google says about a photo or video, unchanged."""
    if not item["mimeType"].startswith(("image/", "video/")):
        return
    photo, video = item.get("imageMediaMetadata") or {}, item.get("videoMediaMetadata") or {}
    where = photo.get("location") or {}
    conn.execute("INSERT OR REPLACE INTO photo_details (file_id, source, taken, camera_make, camera_model, latitude, longitude, altitude, width, height, duration_ms)"
                 " VALUES (?, 'drive', ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                 (item["id"], photo.get("time"), photo.get("cameraMake"), photo.get("cameraModel"), where.get("latitude"), where.get("longitude"), where.get("altitude"),
                  photo.get("width") or video.get("width"), photo.get("height") or video.get("height"), video.get("durationMillis")))


def _camera(row: sqlite3.Row) -> str | None:
    make, model = row["camera_make"] or "", row["camera_model"] or ""
    return (model if model.lower().startswith(make.lower()) else f"{make} {model}").strip() or None


def photos(conn: sqlite3.Connection, file_ids: Iterable[str]) -> dict[str, Photo]:
    """The plain details of each file, for grouping and naming."""
    return {row["id"]: Photo(row["id"], row["name"], row["created_time"], row["taken"], _camera(row), row["latitude"], row["longitude"]) for row in conn.execute(
        "SELECT f.id, f.name, f.created_time, d.* FROM files f LEFT JOIN photo_details d ON d.file_id = f.id WHERE f.id IN (SELECT value FROM json_each(?))", (json.dumps(list(file_ids)),))}


def coverage(conn: sqlite3.Connection) -> dict[str, int]:
    """How many of the owner's photos say where they were taken, and how many Google hasn't been asked about."""
    row = conn.execute("SELECT COUNT(*) AS photos, COUNT(d.latitude) AS placed, SUM(COALESCE(d.place_read, 0) = 0) AS unread FROM files f LEFT JOIN photo_details d ON d.file_id = f.id"
                       " WHERE f.owned_by_me = 1 AND f.trashed = 0 AND f.mime_type LIKE 'image/%'").fetchone()
    return {"photos": row["photos"], "placed": row["placed"], "unread": row["unread"] or 0}


def unread(conn: sqlite3.Connection, file_ids: Iterable[str]) -> bool:
    """Whether Google hasn't been asked yet when and where some of these photos were taken."""
    return bool(conn.execute("SELECT EXISTS (SELECT 1 FROM files f LEFT JOIN photo_details d ON d.file_id = f.id WHERE f.id IN (SELECT value FROM json_each(?))"
                             " AND f.mime_type LIKE 'image/%' AND COALESCE(d.place_read, 0) = 0)", (json.dumps(list(file_ids)),)).fetchone()[0])


def shown(conn: sqlite3.Connection, file_id: str) -> dict[str, Any] | None:
    """What to show about one photo or video."""
    row = conn.execute("SELECT * FROM photo_details WHERE file_id = ?", (file_id,)).fetchone()
    if row is None:
        return None
    place = photos(conn, [file_id])[file_id].place
    return {"taken": row["taken"], "camera": _camera(row), "place": place.full if place else None, "latitude": row["latitude"], "longitude": row["longitude"],
            "width": row["width"], "height": row["height"], "seconds": row["duration_ms"] and round(row["duration_ms"] / 1000), "place_read": bool(row["place_read"])}
