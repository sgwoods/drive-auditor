"""Photo details and places. The places are well-known cities, and everything else is made up."""

import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from app import db, photo_details, photos, places, queries
from fake_drive import SharingDrive
from test_sync import conn, full, home  # noqa: F401


@pytest.mark.parametrize(("point", "name"), [((48.8584, 2.2945), "Paris"), ((64.15, -21.9), "Reykjavík"), ((-33.86, 151.21), "Sydney"), ((0.0, 0.0), None), ((0.0, -30.0), None), ((95.0, 10.0), None)])
def test_places_come_from_the_stored_list(point, name):
    found = places.near(*point)
    assert (found and found.name) == name


def test_the_photo_code_knows_nothing_about_drive_or_the_database():
    for module in (photos, places):
        source = open(module.__file__, encoding="utf-8").read()
        assert "sqlite" not in source and "drive_client" not in source and "http" not in source


def test_each_part_can_be_loaded_first():
    parts = sorted(path.stem for path in Path(photos.__file__).parent.glob("*.py"))
    for part in ("sync", "search", "photo_details", "filing", "batches"):
        assert part in parts and subprocess.run([sys.executable, "-B", "-c", f"import app.{part}"], cwd=Path(photos.__file__).parent.parent, capture_output=True).returncode == 0, part


def test_details_are_kept_as_given_and_shown(conn):  # noqa: F811
    drive = SharingDrive()
    drive.add("pic", name="IMG_1.jpg", mimeType="image/jpeg", sha256Checksum="ab12", imageMediaMetadata={
        "time": "2018:06:02 10:00:05", "cameraMake": "Acme", "cameraModel": "Acme One", "width": 4000, "height": 3000, "location": {"latitude": 48.8584, "longitude": 2.2945, "altitude": 35.5}})
    drive.add("clip", name="MOV_1.mov", mimeType="video/quicktime", videoMediaMetadata={"width": 1920, "height": 1080, "durationMillis": "61500"})
    drive.add("note", name="Note")
    full(conn, client=drive)
    assert queries.file_detail(conn, "pic")["photo"] == {"taken": "2018:06:02 10:00:05", "camera": "Acme One", "place": "Paris, Ile-de-France, France", "latitude": 48.8584, "longitude": 2.2945,
                                                         "width": 4000, "height": 3000, "seconds": None, "place_read": True}
    clip = queries.file_detail(conn, "clip")["photo"]
    assert (clip["taken"], clip["place"], clip["width"], clip["seconds"]) == (None, None, 1920, 62)
    assert queries.file_detail(conn, "note")["photo"] is None
    assert conn.execute("SELECT sha256 FROM files WHERE id = 'pic'").fetchone()[0] == "ab12"
    full(conn, client=drive)
    assert conn.execute("SELECT COUNT(*) FROM photo_details").fetchone()[0] == 2


def test_an_older_database_keeps_the_dates_it_had(tmp_path):
    old = sqlite3.connect(tmp_path / "old.db")
    for script in db.MIGRATIONS[:24]:
        for statement in script.split(";"):
            if statement.strip():
                old.execute(statement)
    old.execute("PRAGMA user_version = 24")
    columns = "(id, name, mime_type, is_folder, owned_by_me, shared, trashed, can_share, synced_at, taken_time, camera)"
    for row in (("a", "a.jpg", "image/jpeg", "2018:06:02 10:00:00", "Acme One"), ("b", "b.jpg", "image/jpeg", None, None), ("c", "c.txt", "text/plain", "", "")):
        old.execute(f"INSERT INTO files {columns} VALUES (?, ?, ?, 0, 1, 0, 0, 1, 'now', ?, ?)", row)
    old.commit()
    old.close()
    new = db.connect(tmp_path / "old.db")
    assert [tuple(row) for row in new.execute("SELECT file_id, taken, camera_model, place_read FROM photo_details")] == [("a", "2018:06:02 10:00:00", "Acme One", 0)]
    assert photo_details.photos(new, ["a"])["a"].day == "2018-06-02" and photo_details.coverage(new) == {"photos": 2, "placed": 0, "unread": 2}
