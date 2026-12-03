from edition.release import load_release

INSTALL_SCHEMA = """
CREATE TABLE IF NOT EXISTS installations (
    station_id TEXT PRIMARY KEY,
    version_id INTEGER NOT NULL REFERENCES releases(id)
)
"""


def resolve_installation(db, version_id):
    return load_release(db, version_id)


def record_installation(db, station_id, release):
    db.execute(
        """INSERT INTO installations(station_id, version_id) VALUES (?, ?)
           ON CONFLICT(station_id) DO UPDATE SET version_id = excluded.version_id""",
        (station_id, release.version_id),
    )
