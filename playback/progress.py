from dataclasses import asdict, dataclass

OUTPUT_SCHEMA = """
CREATE TABLE IF NOT EXISTS spoken_cues (
    session_id INTEGER NOT NULL,
    stream_id TEXT NOT NULL,
    position INTEGER NOT NULL CHECK (position > 0),
    sequence INTEGER NOT NULL CHECK (sequence > 0),
    text TEXT NOT NULL,
    version_id INTEGER NOT NULL,
    request_id TEXT NOT NULL,
    input_position INTEGER NOT NULL CHECK (input_position > 0),
    PRIMARY KEY (session_id, sequence),
    UNIQUE (session_id, stream_id, position),
    FOREIGN KEY (session_id, version_id) REFERENCES sessions(id, version_id),
    FOREIGN KEY (session_id, request_id) REFERENCES requests(session_id, request_id)
)
"""

SELECT_FIELDS = "stream_id, position, sequence, text, version_id, request_id, input_position"


@dataclass(frozen=True)
class SpokenCue:
    stream_id: str
    position: int
    sequence: int
    text: str
    version_id: int
    request_id: str
    input_position: int

    def as_json(self):
        return asdict(self)


def read_emitted_prefix(db, session_id, stream_id):
    rows = db.execute(
        f"SELECT {SELECT_FIELDS} FROM spoken_cues WHERE session_id = ? AND stream_id = ? ORDER BY position",
        (session_id, stream_id),
    )
    return tuple(SpokenCue(**dict(row)) for row in rows)


def store_spoken_batch(db, binding, stream, request_id, first_position, texts):
    if not texts:
        return ()
    last = db.execute(
        "SELECT COALESCE(MAX(sequence), 0) AS last FROM spoken_cues WHERE session_id = ?",
        (binding.session_id,),
    ).fetchone()["last"]
    input_position = len(stream.symbols)
    entries = tuple(
        SpokenCue(stream.stream_id, first_position + offset, last + offset + 1,
                  text, binding.version_id, request_id, input_position)
        for offset, text in enumerate(texts)
    )
    db.executemany(
        """INSERT INTO spoken_cues(session_id, stream_id, position, sequence, text, version_id,
                                   request_id, input_position) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        [(binding.session_id, cue.stream_id, cue.position, cue.sequence, cue.text,
          cue.version_id, cue.request_id, cue.input_position) for cue in entries],
    )
    return entries


def read_session_outputs(db, session_id):
    rows = db.execute(
        f"SELECT {SELECT_FIELDS} FROM spoken_cues WHERE session_id = ? ORDER BY sequence",
        (session_id,),
    )
    return tuple(SpokenCue(**dict(row)) for row in rows)


def store_positioned_batch(db, session_id, stream_id, version_id, request_id,
                           first_position, texts, input_position):
    """Store a batch whose stream positions and input position may be continuation offsets."""
    if not texts:
        return ()
    last = db.execute(
        "SELECT COALESCE(MAX(sequence), 0) AS last FROM spoken_cues WHERE session_id = ?",
        (session_id,),
    ).fetchone()["last"]
    entries = tuple(
        SpokenCue(stream_id, first_position + offset, last + offset + 1,
                  text, version_id, request_id, input_position)
        for offset, text in enumerate(texts)
    )
    db.executemany(
        """INSERT INTO spoken_cues(session_id, stream_id, position, sequence, text, version_id,
                                   request_id, input_position) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        [(session_id, cue.stream_id, cue.position, cue.sequence, cue.text,
          cue.version_id, cue.request_id, cue.input_position) for cue in entries],
    )
    return entries


def store_handoff_batch(db, binding, stream, request_id, first_position, texts, input_position):
    return store_positioned_batch(
        db, binding.session_id, stream.stream_id, binding.version_id, request_id,
        first_position, texts, input_position,
    )
