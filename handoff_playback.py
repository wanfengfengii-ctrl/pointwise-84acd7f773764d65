"""Continuation processing for a stream received through a handoff ticket.

The receiving station records only its own touches in ``accepted_inputs`` and
only its own spoken entries in ``spoken_cues`` (with continuation positions).
The ticket seed lets the shared-script interpreter reproduce the same
guaranteed-cue progression the stream would have had on the source station.
"""

from edition.rules import require_known_symbols
from gesture.streams import append_symbol, record_finish
from guide_errors import BusinessError
from handoff_store import get_resumed_handoff_for_stream
from handoff_tickets import interpret_handoff
from playback.progress import read_emitted_prefix, store_handoff_batch


def _context(db, session_id, stream_id):
    ctx = get_resumed_handoff_for_stream(db, session_id, stream_id)
    if ctx is None:
        raise RuntimeError("Handoff stream has no consumed ticket")
    return ctx


def deliver_handoff_cues(db, binding, stream, ctx, guaranteed, request_id):
    emitted = read_emitted_prefix(db, binding.session_id, stream.stream_id)
    b_size = len(emitted)
    for offset, cue in enumerate(emitted):
        expected_position = ctx.position_offset + offset + 1
        if cue.position != expected_position or cue.version_id != binding.version_id:
            raise RuntimeError("Existing handoff playback positions or release are inconsistent")
    already = guaranteed[ctx.position_offset:ctx.position_offset + b_size]
    if tuple(cue.text for cue in emitted) != tuple(already):
        raise RuntimeError("Guaranteed handoff cues disagree with actual playback")
    new_texts = guaranteed[ctx.position_offset + b_size:]
    first_position = ctx.position_offset + b_size + 1
    input_position = ctx.input_offset + len(stream.symbols)
    return store_handoff_batch(
        db, binding, stream, request_id, first_position, new_texts, input_position,
    )


def handoff_append(db, binding, identity, release, prior):
    require_known_symbols((identity.symbol,), set(release.symbols))
    ctx = _context(db, binding.session_id, identity.stream_id)
    candidate = prior.symbols + (identity.symbol,)
    explanation = interpret_handoff(
        release, ctx.ticket["seed"], candidate, finished=False,
    )
    if explanation is None:
        raise BusinessError(422, "no_open_interpretation",
                             "Input cannot extend to a complete gesture sequence")
    stream = append_symbol(
        db, binding.session_id, identity.stream_id, prior, identity.symbol, identity.request_id,
    )
    emitted = deliver_handoff_cues(
        db, binding, stream, ctx, explanation.prefix, identity.request_id,
    )
    return {
        "session_id": binding.session_id,
        "stream_id": stream.stream_id,
        "request_id": identity.request_id,
        "version_id": binding.version_id,
        "status": "accepted",
        "input_count": ctx.input_offset + len(stream.symbols),
        "emitted": [cue.as_json() for cue in emitted],
    }


def handoff_finish(db, binding, identity, release, stream):
    ctx = _context(db, binding.session_id, identity.stream_id)
    explanation = interpret_handoff(
        release, ctx.ticket["seed"], stream.symbols, finished=True,
    )
    if explanation is None:
        raise BusinessError(422, "no_complete_interpretation",
                            "Input has no complete interpretation")
    state = "ambiguous" if explanation.ambiguous else "finished"
    record_finish(db, stream, state, identity.request_id)
    emitted = deliver_handoff_cues(
        db, binding, stream, ctx, explanation.prefix, identity.request_id,
    )
    return {
        "session_id": binding.session_id,
        "stream_id": stream.stream_id,
        "request_id": identity.request_id,
        "version_id": binding.version_id,
        "status": state,
        "input_count": ctx.input_offset + len(stream.symbols),
        "emitted": [cue.as_json() for cue in emitted],
    }
