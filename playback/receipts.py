import json
from dataclasses import dataclass

RECEIPT_SCHEMA = """
CREATE TABLE IF NOT EXISTS receipts (
    session_id INTEGER NOT NULL,
    request_id TEXT NOT NULL,
    status INTEGER NOT NULL,
    response TEXT NOT NULL,
    PRIMARY KEY (session_id, request_id),
    FOREIGN KEY (session_id, request_id) REFERENCES requests(session_id, request_id)
)
"""


@dataclass(frozen=True)
class Receipt:
    status: int
    payload: dict


def gesture_result(binding, stream, request_id, status, emitted):
    return {
        "session_id": binding.session_id,
        "stream_id": stream.stream_id,
        "request_id": request_id,
        "version_id": binding.version_id,
        "status": status,
        "input_count": len(stream.symbols),
        "emitted": [cue.as_json() for cue in emitted],
    }


def save_receipt(db, session_id, request_id, receipt):
    db.execute(
        "INSERT INTO receipts(session_id, request_id, status, response) VALUES (?, ?, ?, ?)",
        (session_id, request_id, receipt.status, json.dumps(receipt.payload, ensure_ascii=False)),
    )


def load_receipt(db, session_id, request_id):
    row = db.execute(
        "SELECT status, response FROM receipts WHERE session_id = ? AND request_id = ?",
        (session_id, request_id),
    ).fetchone()
    if row is None:
        raise RuntimeError("Recorded request has no committed receipt")
    return Receipt(row["status"], json.loads(row["response"]))
