from dataclasses import dataclass

from edition.rules import match_at, rule_texts


@dataclass(frozen=True)
class InterpretationResult:
    prefix: tuple[str, ...]
    ambiguous: bool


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


def interpret_input(release, symbols, *, finished):
    # Each reachable boundary summarizes a set of output sequences. Prepending
    # a rule joins its texts to every sequence in the successor language.
    prepared = [(rule, rule_texts(rule, release.cues)) for rule in release.rules]
    end = len(symbols)
    suffixes = {end: InterpretationResult((), False)}
    for start in range(end - 1, -1, -1):
        summary = None
        for rule, texts in prepared:
            match = match_at(rule, symbols, start)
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
