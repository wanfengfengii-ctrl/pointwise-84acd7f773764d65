"""Cross-station handoff ticket and continuation interpretation.

The ticket is the only artifact carried from the source station (甲台) to the
designated receiving station (乙台).  It never records the source touch
sequence, the per-touch request executions or the already spoken entries.
Instead it carries:

* identity and routing fields (handoff id, source/target stations and fields,
  the original stream id);
* a content fingerprint of the shared fixed script (cue dictionary key order
  does not matter);
* aggregate continuation counters accepted at the source;
* a compact rule-match seed describing how the source prefix matched the
  shared rules, expressed as rule indices per boundary.  The receiving station
  already holds the same script, so its seeded interpreter can reproduce the
  exact guaranteed-cue progression once local touches are appended.
"""

import hashlib
import json

from edition.rules import RuleMatch, match_at, rule_texts
from gesture.alternatives import InterpretationResult
from guide_errors import BusinessError

TICKET_KIND = "pointwise-handoff-ticket/1"


def canonical_definition(release):
    return json.dumps(
        {
            "symbols": list(release.symbols),
            "cues": {name: release.cues[name].text for name in sorted(release.cues)},
            "rules": [
                {"symbols": list(rule.symbols), "cues": list(rule.cue_names)}
                for rule in release.rules
            ],
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def script_fingerprint(release):
    return hashlib.sha256(canonical_definition(release).encode("utf-8")).hexdigest()


def build_match_seed(release, symbols):
    """Per-boundary rule indices that match the source prefix.

    A recorded index means ``match_at(rule, symbols, boundary)`` matched; the
    matched length is determined by the boundary distance and the rule pattern,
    so no source symbol values need to be stored.
    """
    boundaries = []
    for start in range(len(symbols)):
        boundaries.append([
            index for index, rule in enumerate(release.rules)
            if match_at(rule, symbols, start) is not None
        ])
    return {"m": len(symbols), "boundaries": boundaries}


def build_ticket(*, handoff_id, source_station_id, target_station_id,
                 target_session_id, stream_id, script_fp,
                 input_offset, position_offset, seed):
    return {
        "kind": TICKET_KIND,
        "handoff_id": handoff_id,
        "source_station_id": source_station_id,
        "target_station_id": target_station_id,
        "target_session_id": target_session_id,
        "stream_id": stream_id,
        "script_fp": script_fp,
        "input_offset": input_offset,
        "position_offset": position_offset,
        "seed": seed,
    }


_REQUIRED_TICKET_FIELDS = (
    "kind", "handoff_id", "source_station_id", "target_station_id",
    "target_session_id", "stream_id", "script_fp", "input_offset",
    "position_offset", "seed",
)


def _is_nonblank_text(value):
    return isinstance(value, str) and bool(value.strip())


def parse_ticket(ticket):
    """Validate the ticket envelope shape. Raises 400 for malformed documents."""
    if not isinstance(ticket, dict):
        raise BusinessError(400, "invalid_ticket", "Handoff ticket must be a JSON object")
    missing = [name for name in _REQUIRED_TICKET_FIELDS if name not in ticket]
    if missing:
        raise BusinessError(400, "invalid_ticket", "Handoff ticket is missing fields",
                            fields=missing)
    if ticket["kind"] != TICKET_KIND:
        raise BusinessError(400, "invalid_ticket", "Unsupported handoff ticket kind")
    for field in ("handoff_id", "source_station_id", "target_station_id",
                 "stream_id", "script_fp"):
        if not _is_nonblank_text(ticket[field]):
            raise BusinessError(400, "invalid_ticket", "Ticket field must be a nonblank string",
                                field=field)
    target_session = ticket["target_session_id"]
    if type(target_session) is not int or not 1 <= target_session < 2**63:
        raise BusinessError(400, "invalid_ticket", "Ticket target session must be a positive integer",
                            field="target_session_id")
    for field in ("input_offset", "position_offset"):
        value = ticket[field]
        if type(value) is not int or value < 0:
            raise BusinessError(400, "invalid_ticket", "Ticket offsets must be non-negative integers",
                               field=field)
    seed = ticket["seed"]
    if not isinstance(seed, dict) or type(seed.get("m")) is not int or seed["m"] < 0:
        raise BusinessError(400, "invalid_ticket", "Ticket seed is invalid")
    boundaries = seed.get("boundaries")
    if not isinstance(boundaries, list) or len(boundaries) != seed["m"]:
        raise BusinessError(400, "invalid_ticket", "Ticket seed boundaries are invalid")
    for boundary in boundaries:
        if not isinstance(boundary, list) or any(type(index) is not int or index < 0
                                                 for index in boundary):
            raise BusinessError(400, "invalid_ticket", "Ticket seed boundary is invalid")
    return ticket


def ticket_bind(ticket):
    return json.dumps(ticket, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _merge(left, right):
    if left is None:
        return right
    length = 0
    for first, second in zip(left.prefix, right.prefix):
        if first != second:
            break
        length += 1
    return InterpretationResult(
        left.prefix[:length],
        left.ambiguous or right.ambiguous or left.prefix != right.prefix,
    )


def _seeded_match(rule, rule_index, start, seed, local):
    """Match one rule against the virtual sequence (source prefix + local touches)."""
    m = seed["m"]
    if start >= m:
        match = match_at(rule, local, start - m)
        if match is None:
            return None
        # match.end is local-coordinate; translate it to the virtual boundary.
        return RuleMatch(m + match.end, match.complete)
    boundaries = seed["boundaries"]
    if rule_index not in boundaries[start]:
        return None
    p_tail = m - start
    pattern = rule.symbols
    p_part = min(p_tail, len(pattern))
    if len(pattern) <= p_tail:
        # The whole rule pattern lies inside the source prefix and matched there.
        return RuleMatch(start + len(pattern), True)
    # The source prefix only covered a prefix of the rule; continue into local symbols.
    need = len(pattern) - p_part
    take = min(len(local), need)
    if take and pattern[p_part:p_part + take] != local[:take]:
        return None
    size = p_part + take
    return RuleMatch(start + size, size == len(pattern))


def interpret_handoff(release, seed, local_symbols, *, finished):
    """Interpret source seed plus the receiving station's own accepted symbols.

    Mirrors gesture.alternatives.interpret_input on the concatenated virtual
    sequence without ever materializing the source symbols.
    """
    local = tuple(local_symbols)
    m = seed["m"]
    n = m + len(local)
    prepared = [(rule, rule_texts(rule, release.cues)) for rule in release.rules]
    # Validate seed rule indices against this script before running the DP.
    for boundary in seed["boundaries"]:
        for index in boundary:
            if index >= len(prepared):
                raise BusinessError(400, "invalid_ticket",
                                    "Ticket seed references an unknown rule")
    suffixes = {n: InterpretationResult((), False)}
    for start in range(n - 1, -1, -1):
        summary = None
        for rule_index, (rule, texts) in enumerate(prepared):
            match = _seeded_match(rule, rule_index, start, seed, local)
            if match is None:
                continue
            if match.complete:
                suffix = suffixes.get(match.end)
                if suffix is None:
                    continue
                candidate = InterpretationResult(texts + suffix.prefix, suffix.ambiguous)
            elif finished:
                continue
            else:
                candidate = InterpretationResult(texts, False)
            summary = _merge(summary, candidate)
        if summary is not None:
            suffixes[start] = summary
    return suffixes.get(0)
