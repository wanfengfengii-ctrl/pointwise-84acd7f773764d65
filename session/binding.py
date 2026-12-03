from dataclasses import dataclass

from guide_errors import BusinessError

SESSION_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS sessions (
        id INTEGER PRIMARY KEY,
        station_id TEXT NOT NULL REFERENCES installations(station_id),
        version_id INTEGER NOT NULL REFERENCES releases(id),
        state TEXT NOT NULL CHECK (state IN ('open', 'closed')),
        UNIQUE (id, version_id)
    )""",
    """CREATE UNIQUE INDEX IF NOT EXISTS one_open_session_per_station
       ON sessions(station_id) WHERE state = 'open'""",
)


@dataclass(frozen=True)
class SessionBinding:
    session_id: int
    station_id: str
    version_id: int
    state: str


def create_binding(db, station_id, version_id):
    cursor = db.execute(
        "INSERT INTO sessions(station_id, version_id, state) VALUES (?, ?, 'open')",
        (station_id, version_id),
    )
    return SessionBinding(cursor.lastrowid, station_id, version_id, "open")


def load_binding(db, session_id):
    row = db.execute(
        "SELECT station_id, version_id, state FROM sessions WHERE id = ?", (session_id,),
    ).fetchone()
    if row is None:
        raise BusinessError(404, "session_not_found", "Session does not exist")
    return SessionBinding(session_id, row["station_id"], row["version_id"], row["state"])


def active_session_for_station(db, station_id):
    row = db.execute(
        "SELECT id FROM sessions WHERE station_id = ? AND state = 'open'", (station_id,),
    ).fetchone()
    return None if row is None else row["id"]


def require_active_session(binding):
    if binding.state != "open":
        raise BusinessError(409, "session_closed", "Session is closed")
    return binding


def record_closure(db, binding):
    cursor = db.execute("UPDATE sessions SET state = 'closed' WHERE id = ? AND state = 'open'", (binding.session_id,))
    if cursor.rowcount != 1:
        raise RuntimeError("Closing an open session must change exactly one row")
