from dataclasses import dataclass

from edition.drafts import load_draft
from edition.rules import match_at, require_known_symbols, rule_texts, validate_rule_cues
from guide_errors import BusinessError


@dataclass(frozen=True)
class ProofResult:
    draft_id: int
    paths: tuple[tuple[tuple[int, ...], tuple[str, ...]], ...]

    def as_json(self):
        outcomes = {texts for _, texts in self.paths}
        return {
            "draft_id": self.draft_id,
            "status": "ambiguous" if len(outcomes) > 1 else "complete",
            "interpretations": [
                {"rule_numbers": list(numbers), "cues": list(texts)}
                for numbers, texts in self.paths
            ],
        }


def proof_draft(db, draft_id, symbols):
    draft = load_draft(db, draft_id)
    validate_rule_cues(draft.rules, draft.cues)
    require_known_symbols(symbols, set(draft.symbols))
    texts_by_rule = [rule_texts(rule, draft.cues) for rule in draft.rules]
    end = len(symbols)
    edges = {end: []}
    for start in range(end - 1, -1, -1):
        choices = []
        for index, rule in enumerate(draft.rules):
            match = match_at(rule, symbols, start)
            if match is not None and match.complete and match.end in edges:
                choices.append((index, match.end))
        if choices:
            edges[start] = choices
    if 0 not in edges:
        raise BusinessError(422, "no_complete_interpretation", "Trial input has no complete interpretation")

    paths = []
    pending = [(0, (), ())]
    while pending:
        start, numbers, texts = pending.pop()
        if start == end:
            paths.append((numbers, texts))
            continue
        for index, next_start in reversed(edges[start]):
            pending.append((next_start, numbers + (index + 1,), texts + texts_by_rule[index]))
    return ProofResult(draft_id, tuple(paths))
