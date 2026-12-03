import sqlite3
from contextlib import closing, contextmanager

from edition.drafts import DRAFT_SCHEMA
from edition.release import RELEASE_SCHEMA
from gesture.requests import REQUEST_SCHEMA
from gesture.streams import STREAM_SCHEMA
from handoff_store import HANDOFF_SCHEMA
from playback.progress import OUTPUT_SCHEMA
from playback.receipts import RECEIPT_SCHEMA
from review.closeout import REVIEW_SCHEMA
from session.binding import SESSION_SCHEMA
from session.install import INSTALL_SCHEMA

SCHEMA = (
    DRAFT_SCHEMA, RELEASE_SCHEMA, INSTALL_SCHEMA, *SESSION_SCHEMA,
    REQUEST_SCHEMA, *STREAM_SCHEMA, OUTPUT_SCHEMA, RECEIPT_SCHEMA, REVIEW_SCHEMA,
    *HANDOFF_SCHEMA,
)


def connect_database(database):
    db = sqlite3.connect(database, isolation_level=None)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys = ON")
    except BaseException:
        db.close()
        raise
    return db


@contextmanager
def _transaction(db, begin):
    db.execute(begin)
    try:
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise


def read_transaction(db):
    return _transaction(db, "BEGIN")


def write_transaction(db):
    return _transaction(db, "BEGIN IMMEDIATE")


def initialize_database(database):
    with closing(connect_database(database)) as db, write_transaction(db):
        for statement in SCHEMA:
            db.execute(statement)
