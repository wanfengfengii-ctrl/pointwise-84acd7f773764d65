"""Persistence for cross-station handoff records.

Each station keeps its own independent SQLite database.  The source ledger
records the designated target station/field and the issued ticket; the
receiving ledger records each consumed ticket so a ticket is accepted once.
Neither table stores the source touch sequence, per-touch request executions
or spoken entries -- those remain only in the source station's own tables.
"""

import json
from dataclasses import dataclass

HANDOFF_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS handoffs (
        handoff_id TEXT PRIMARY KEY,
        session_id INTEGER NOT NULL REFERENCES sessions(id),
        stream_id TEXT NOT NULL,
        request_id TEXT NOT NULL,
        target_station_id TEXT NOT NULL,
        target_session_id INTEGER NOT NULL,
        ticket TEXT NOT NULL,
        script_fp TEXT NOT NULL,
        input_offset INTEGER NOT NULL CHECK (input_offset >= 0),
        position_offset INTEGER NOT NULL CHECK (position_offset >= 0),
        UNIQUE (session_id, stream_id)
    )""",
    """CREATE TABLE IF NOT EXISTS resumed_handoffs (
        handoff_id TEXT PRIMARY KEY,
        session_id INTEGER NOT NULL REFERENCES sessions(id),
        stream_id TEXT NOT NULL,
        request_id TEXT NOT NULL,
        source_station_id TEXT NOT NULL,
        target_station_id TEXT NOT NULL,
        script_fp TEXT NOT NULL,
        ticket TEXT NOT NULL,
        input_offset INTEGER NOT NULL CHECK (input_offset >= 0),
        position_offset INTEGER NOT NULL CHECK (position_offset >= 0),
        UNIQUE (session_id, stream_id)
    )""",
)


@dataclass(frozen=True)
class ResumedHandoff:
    handoff_id: str
    session_id: int
    stream_id: str
    request_id: str
    ticket: dict
    input_offset: int
    position_offset: int


def insert_handoff(db, *, handoff_id, session_id, stream_id, request_id,
                   target_station_id, target_session_id, ticket,
                   script_fp, input_offset, position_offset):
    db.execute(
        """INSERT INTO handoffs(handoff_id, session_id, stream_id, request_id,
                                target_station_id, target_session_id, ticket,
                                script_fp, input_offset, position_offset)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (handoff_id, session_id, stream_id, request_id, target_station_id,
         target_session_id, json.dumps(ticket, ensure_ascii=False), script_fp,
         input_offset, position_offset),
    )


def get_resumed_handoff_by_id(db, handoff_id):
    row = db.execute(
        "SELECT handoff_id, session_id, stream_id, request_id, ticket, "
        "input_offset, position_offset FROM resumed_handoffs WHERE handoff_id = ?",
        (handoff_id,),
    ).fetchone()
    if row is None:
        return None
    return ResumedHandoff(
        row["handoff_id"], row["session_id"], row["stream_id"], row["request_id"],
        json.loads(row["ticket"]), row["input_offset"], row["position_offset"],
    )


def get_resumed_handoff_for_stream(db, session_id, stream_id):
    row = db.execute(
        "SELECT handoff_id, session_id, stream_id, request_id, ticket, "
        "input_offset, position_offset FROM resumed_handoffs "
        "WHERE session_id = ? AND stream_id = ?",
        (session_id, stream_id),
    ).fetchone()
    if row is None:
        return None
    return ResumedHandoff(
        row["handoff_id"], row["session_id"], row["stream_id"], row["request_id"],
        json.loads(row["ticket"]), row["input_offset"], row["position_offset"],
    )


def insert_resumed_handoff(db, *, session_id, ticket, request_id):
    db.execute(
        """INSERT INTO resumed_handoffs(handoff_id, session_id, stream_id, request_id,
                                        source_station_id, target_station_id, script_fp,
                                        ticket, input_offset, position_offset)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (ticket["handoff_id"], session_id, ticket["stream_id"], request_id,
         ticket["source_station_id"], ticket["target_station_id"], ticket["script_fp"],
         json.dumps(ticket, ensure_ascii=False), ticket["input_offset"],
         ticket["position_offset"]),
    )
