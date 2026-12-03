from edition.release import load_release
from edition.rules import require_known_symbols
from gesture.alternatives import interpret_input
from gesture.requests import process_request
from gesture.streams import append_symbol, load_stream
from guide_errors import BusinessError
from handoff_playback import handoff_append
from playback.delivery import deliver_cues
from playback.receipts import gesture_result
from session.binding import load_binding, require_active_session


def append_input(db, identity):
    binding = load_binding(db, identity.session_id)

    def accept():
        require_active_session(binding)
        release = load_release(db, binding.version_id)
        prior = load_stream(db, binding.session_id, identity.stream_id)
        if prior is not None and prior.state != "open":
            raise BusinessError(409, "stream_finished", "Stream has already finished")
        if prior is not None and prior.handoff_id is not None:
            return handoff_append(db, binding, identity, release, prior)
        require_known_symbols((identity.symbol,), set(release.symbols))
        previous = () if prior is None else prior.symbols
        candidate = previous + (identity.symbol,)
        explanation = interpret_input(release, candidate, finished=False)
        if explanation is None:
            raise BusinessError(422, "no_open_interpretation", "Input cannot extend to a complete gesture sequence")
        stream = append_symbol(db, binding.session_id, identity.stream_id, prior, identity.symbol, identity.request_id)
        emitted = deliver_cues(db, binding, stream, release, explanation.prefix, identity.request_id)
        return gesture_result(binding, stream, identity.request_id, "accepted", emitted)

    return process_request(db, identity, accept)
