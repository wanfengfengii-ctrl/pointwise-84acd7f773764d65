from dataclasses import dataclass

STREAM_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS streams (
        session_id INTEGER NOT NULL REFERENCES sessions(id),
        stream_id TEXT NOT NULL,
        stream_number INTEGER NOT NULL CHECK (stream_number > 0),
        state TEXT NOT NULL CHECK (state IN ('open', 'finished', 'ambiguous')),
        finish_request_id TEXT,
        PRIMARY KEY (session_id, stream_id),
        UNIQUE (session_id, stream_number),
        FOREIGN KEY (session_id, finish_request_id) REFERENCES requests(session_id, request_id),
        CHECK ((state = 'open') = (finish_request_id IS NULL))
    )""",
    """CREATE TABLE IF NOT EXISTS accepted_inputs (
        session_id INTEGER NOT NULL,
        stream_id TEXT NOT NULL,
        position INTEGER NOT NULL CHECK (position > 0),
        symbol TEXT NOT NULL,
        request_id TEXT NOT NULL,
        PRIMARY KEY (session_id, stream_id, position),
        FOREIGN KEY (session_id, stream_id) REFERENCES streams(session_id, stream_id),
        FOREIGN KEY (session_id, request_id) REFERENCES requests(session_id, request_id)
    )""",
)


@dataclass(frozen=True)
class Stream:
    session_id: int
    stream_id: str
    state: str
    symbols: tuple[str, ...]
    input_requests: tuple[str, ...]
    finish_request_id: str | None


def load_stream(db, session_id, stream_id):
    row = db.execute(
        "SELECT state, finish_request_id FROM streams WHERE session_id = ? AND stream_id = ?",
        (session_id, stream_id),
    ).fetchone()
    if row is None:
        return None
    inputs = db.execute(
        """SELECT symbol, request_id FROM accepted_inputs WHERE session_id = ? AND stream_id = ?
           ORDER BY position""",
        (session_id, stream_id),
    ).fetchall()
    return Stream(
        session_id, stream_id, row["state"], tuple(item["symbol"] for item in inputs),
        tuple(item["request_id"] for item in inputs), row["finish_request_id"],
    )


def append_symbol(db, session_id, stream_id, previous, symbol, request_id):
    if previous is None:
        db.execute(
            """INSERT INTO streams(session_id, stream_id, stream_number, state)
               SELECT ?, ?, COALESCE(MAX(stream_number), 0) + 1, 'open'
               FROM streams WHERE session_id = ?""",
            (session_id, stream_id, session_id),
        )
        symbols, requests = (), ()
    else:
        if previous.state != "open" or (previous.session_id, previous.stream_id) != (session_id, stream_id):
            raise RuntimeError("Input must extend the same open stream")
        symbols, requests = previous.symbols, previous.input_requests
    db.execute(
        """INSERT INTO accepted_inputs(session_id, stream_id, position, symbol, request_id)
           VALUES (?, ?, ?, ?, ?)""",
        (session_id, stream_id, len(symbols) + 1, symbol, request_id),
    )
    return Stream(session_id, stream_id, "open", symbols + (symbol,), requests + (request_id,), None)


def record_finish(db, stream, state, request_id):
    cursor = db.execute(
        """UPDATE streams SET state = ?, finish_request_id = ?
           WHERE session_id = ? AND stream_id = ? AND state = 'open'""",
        (state, request_id, stream.session_id, stream.stream_id),
    )
    if cursor.rowcount != 1:
        raise RuntimeError("Finishing an open stream must change exactly one row")


def open_stream_ids(db, session_id):
    rows = db.execute(
        "SELECT stream_id FROM streams WHERE session_id = ? AND state = 'open' ORDER BY stream_number",
        (session_id,),
    )
    return [row["stream_id"] for row in rows]


def list_streams(db, session_id):
    rows = db.execute("SELECT stream_id FROM streams WHERE session_id = ? ORDER BY stream_number", (session_id,))
    return [load_stream(db, session_id, row["stream_id"]) for row in rows]
