import json
from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping

from edition.cues import Cue, parse_cues
from edition.rules import Rule, parse_rules
from guide_errors import BusinessError, require_fields, require_text_list

DRAFT_SCHEMA = """
CREATE TABLE IF NOT EXISTS drafts (
    id INTEGER PRIMARY KEY,
    definition TEXT NOT NULL
)
"""


@dataclass(frozen=True)
class Draft:
    draft_id: int
    symbols: tuple[str, ...]
    cues: Mapping[str, Cue]
    rules: tuple[Rule, ...]


def parse_definition(body):
    require_fields(body, ("symbols", "cues", "rules"))
    symbols = require_text_list(body["symbols"], "symbols")
    declared = set(symbols)
    if len(declared) != len(symbols):
        raise BusinessError(400, "duplicate_symbol", "Symbols must be distinct")
    cues = MappingProxyType(parse_cues(body["cues"]))
    rules = parse_rules(body["rules"], declared)
    return symbols, cues, rules


def encode_definition(symbols, cues, rules):
    return json.dumps({
        "symbols": symbols,
        "cues": {name: cue.text for name, cue in cues.items()},
        "rules": [{"symbols": rule.symbols, "cues": rule.cue_names} for rule in rules],
    }, ensure_ascii=False)


def create_draft(db, body):
    symbols, cues, rules = parse_definition(body)
    cursor = db.execute(
        "INSERT INTO drafts(definition) VALUES (?)",
        (encode_definition(symbols, cues, rules),),
    )
    return Draft(cursor.lastrowid, symbols, cues, rules)


def load_draft(db, draft_id):
    row = db.execute("SELECT definition FROM drafts WHERE id = ?", (draft_id,)).fetchone()
    if row is None:
        raise BusinessError(404, "draft_not_found", "Draft does not exist")
    return Draft(draft_id, *parse_definition(json.loads(row["definition"])))
