from dataclasses import dataclass

from edition.cues import resolve_cue
from guide_errors import BusinessError, require_fields, require_text_list


@dataclass(frozen=True)
class Rule:
    symbols: tuple[str, ...]
    cue_names: tuple[str, ...]


@dataclass(frozen=True)
class RuleMatch:
    end: int
    complete: bool


def require_known_symbols(symbols, declared):
    for symbol in symbols:
        if symbol not in declared:
            raise BusinessError(422, "unknown_symbol", "Symbol is outside the guide alphabet", symbol=symbol)


def parse_rules(raw_rules, declared):
    if not isinstance(raw_rules, list) or not raw_rules:
        raise BusinessError(400, "invalid_rules", "Expected a nonempty array of rules")
    rules = []
    seen = set()
    for raw in raw_rules:
        require_fields(raw, ("symbols", "cues"))
        pattern = require_text_list(raw["symbols"], "rule symbols")
        refs = require_text_list(raw["cues"], "rule cues")
        if any(symbol not in declared for symbol in pattern):
            raise BusinessError(400, "invalid_rule_symbol", "Rule uses an undeclared symbol")
        if pattern in seen:
            raise BusinessError(400, "duplicate_rule", "A gesture may have only one rule")
        seen.add(pattern)
        rules.append(Rule(pattern, refs))
    return tuple(rules)


def validate_rule_cues(rules, cues):
    for rule in rules:
        rule_texts(rule, cues)


def rule_texts(rule, cues):
    return tuple(resolve_cue(cues, name).text for name in rule.cue_names)


def match_at(rule, symbols, start):
    remaining = len(symbols) - start
    if remaining <= 0:
        return None
    size = min(remaining, len(rule.symbols))
    if symbols[start:start + size] != rule.symbols[:size]:
        return None
    return RuleMatch(start + size, size == len(rule.symbols))
