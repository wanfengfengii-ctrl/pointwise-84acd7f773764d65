from dataclasses import dataclass

from guide_errors import BusinessError, require_text


@dataclass(frozen=True)
class Cue:
    name: str
    text: str


def parse_cues(raw_cues):
    if not isinstance(raw_cues, dict):
        raise BusinessError(400, "invalid_cues", "Expected a cue object")
    cues = {}
    for name, text in raw_cues.items():
        name = require_text(name, "cue name")
        cues[name] = Cue(name, require_text(text, "cue text"))
    return cues


def resolve_cue(cues, name):
    try:
        return cues[name]
    except KeyError:
        raise BusinessError(422, "invalid_reference", "Cue is missing from this draft", cue=name) from None
