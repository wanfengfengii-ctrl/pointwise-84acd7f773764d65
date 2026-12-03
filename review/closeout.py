import json
from dataclasses import dataclass

from playback.live_view import get_history
from review.edition_links import build_edition_link
from review.input_links import build_input_links

REVIEW_SCHEMA = """
CREATE TABLE IF NOT EXISTS reviews (
    id INTEGER PRIMARY KEY,
    session_id INTEGER NOT NULL UNIQUE REFERENCES sessions(id),
    snapshot TEXT NOT NULL
)
"""


@dataclass(frozen=True)
class ReviewRecord:
    review_id: int
    session_id: int
    snapshot: dict

    def as_json(self):
        return {"review_id": self.review_id, "session_id": self.session_id, **self.snapshot}


def create_review_record(db, binding):
    history = get_history(db, binding.session_id)
    edition = build_edition_link(binding, history)
    streams, outputs = build_input_links(db, binding.session_id, history["outputs"])
    snapshot = {**edition, "streams": streams, "outputs": outputs}
    cursor = db.execute(
        "INSERT INTO reviews(session_id, snapshot) VALUES (?, ?)",
        (binding.session_id, json.dumps(snapshot, ensure_ascii=False)),
    )
    return ReviewRecord(cursor.lastrowid, binding.session_id, snapshot)


def review_id_for_session(db, session_id):
    row = db.execute("SELECT id FROM reviews WHERE session_id = ?", (session_id,)).fetchone()
    if row is None:
        raise RuntimeError("Closed session has no frozen review")
    return row["id"]
