import json
from dataclasses import dataclass
from typing import Mapping

from edition.cues import Cue
from edition.drafts import encode_definition, load_draft, parse_definition
from edition.rules import Rule, validate_rule_cues
from guide_errors import BusinessError

RELEASE_SCHEMA = """
CREATE TABLE IF NOT EXISTS releases (
    id INTEGER PRIMARY KEY,
    draft_id INTEGER NOT NULL REFERENCES drafts(id),
    definition TEXT NOT NULL
)
"""


@dataclass(frozen=True)
class Release:
    version_id: int
    draft_id: int
    symbols: tuple[str, ...]
    cues: Mapping[str, Cue]
    rules: tuple[Rule, ...]


def freeze_release(db, draft_id):
    draft = load_draft(db, draft_id)
    validate_rule_cues(draft.rules, draft.cues)
    cursor = db.execute(
        "INSERT INTO releases(draft_id, definition) VALUES (?, ?)",
        (draft_id, encode_definition(draft.symbols, draft.cues, draft.rules)),
    )
    return Release(cursor.lastrowid, draft_id, draft.symbols, draft.cues, draft.rules)


def load_release(db, version_id):
    row = db.execute(
        "SELECT draft_id, definition FROM releases WHERE id = ?", (version_id,),
    ).fetchone()
    if row is None:
        raise BusinessError(404, "version_not_found", "Released version does not exist")
    return Release(version_id, row["draft_id"], *parse_definition(json.loads(row["definition"])))
