from dataclasses import dataclass

from guide_errors import BusinessError
from playback.receipts import Receipt, load_receipt, save_receipt

REQUEST_SCHEMA = """
CREATE TABLE IF NOT EXISTS requests (
    session_id INTEGER NOT NULL REFERENCES sessions(id),
    request_id TEXT NOT NULL,
    stream_id TEXT NOT NULL,
    operation TEXT NOT NULL CHECK (operation IN ('append', 'finish', 'handoff', 'resume')),
    symbol TEXT,
    bind TEXT,
    PRIMARY KEY (session_id, request_id),
    CHECK ((operation = 'append') = (symbol IS NOT NULL))
)
"""


@dataclass(frozen=True)
class RequestIdentity:
    session_id: int
    stream_id: str
    request_id: str
    operation: str
    symbol: str | None


def classify_request(db, identity):
    row = db.execute(
        "SELECT stream_id, operation, symbol FROM requests WHERE session_id = ? AND request_id = ?",
        (identity.session_id, identity.request_id),
    ).fetchone()
    if row is None:
        return "new"
    original = (row["stream_id"], row["operation"], row["symbol"])
    supplied = (identity.stream_id, identity.operation, identity.symbol)
    if original != supplied:
        raise BusinessError(409, "request_conflict", "Request number already identifies different parameters")
    return "replay"


def record_request(db, identity):
    db.execute(
        "INSERT INTO requests(session_id, request_id, stream_id, operation, symbol) VALUES (?, ?, ?, ?, ?)",
        (identity.session_id, identity.request_id, identity.stream_id, identity.operation, identity.symbol),
    )


def process_request(db, identity, apply):
    if classify_request(db, identity) == "replay":
        return load_receipt(db, identity.session_id, identity.request_id)
    record_request(db, identity)
    db.execute("SAVEPOINT gesture_work")
    try:
        receipt = Receipt(200, apply())
    except BusinessError as error:
        db.execute("ROLLBACK TO gesture_work")
        receipt = Receipt(error.status, error.as_json())
    db.execute("RELEASE gesture_work")
    save_receipt(db, identity.session_id, identity.request_id, receipt)
    return receipt


def classify_bound_request(db, identity, bind):
    row = db.execute(
        "SELECT stream_id, operation, symbol, bind FROM requests WHERE session_id = ? AND request_id = ?",
        (identity.session_id, identity.request_id),
    ).fetchone()
    if row is None:
        return "new"
    original = (row["stream_id"], row["operation"], row["symbol"])
    supplied = (identity.stream_id, identity.operation, identity.symbol)
    if original != supplied:
        raise BusinessError(409, "request_conflict", "Request number already identifies different parameters")
    if bind is not None or row["bind"] is not None:
        if row["bind"] != bind:
            raise BusinessError(409, "request_conflict", "Request number already identifies different parameters")
    return "replay"


def record_bound_request(db, identity, bind):
    db.execute(
        "INSERT INTO requests(session_id, request_id, stream_id, operation, symbol, bind) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (identity.session_id, identity.request_id, identity.stream_id,
         identity.operation, identity.symbol, bind),
    )


def process_bound_request(db, identity, bind, apply):
    """Like process_request, but the request number also binds the full operation parameters."""
    if classify_bound_request(db, identity, bind) == "replay":
        return load_receipt(db, identity.session_id, identity.request_id)
    record_bound_request(db, identity, bind)
    db.execute("SAVEPOINT gesture_work")
    try:
        receipt = Receipt(200, apply())
    except BusinessError as error:
        db.execute("ROLLBACK TO gesture_work")
        receipt = Receipt(error.status, error.as_json())
    db.execute("RELEASE gesture_work")
    save_receipt(db, identity.session_id, identity.request_id, receipt)
    return receipt
