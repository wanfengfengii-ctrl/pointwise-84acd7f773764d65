from edition.release import load_release
from gesture.alternatives import interpret_input
from gesture.requests import process_request
from gesture.streams import load_stream, record_finish
from guide_errors import BusinessError
from handoff_playback import handoff_finish
from playback.delivery import deliver_cues
from playback.receipts import gesture_result
from session.binding import load_binding, require_active_session


def finish_input(db, identity):
    binding = load_binding(db, identity.session_id)

    def finish():
        require_active_session(binding)
        stream = load_stream(db, binding.session_id, identity.stream_id)
        if stream is None:
            raise BusinessError(404, "stream_not_found", "Stream does not exist")
        if stream.state != "open":
            raise BusinessError(409, "stream_finished", "Stream has already finished")
        release = load_release(db, binding.version_id)
        if stream.handoff_id is not None:
            return handoff_finish(db, binding, identity, release, stream)
        explanation = interpret_input(release, stream.symbols, finished=True)
        if explanation is None:
            raise BusinessError(422, "no_complete_interpretation", "Input has no complete interpretation")
        state = "ambiguous" if explanation.ambiguous else "finished"
        record_finish(db, stream, state, identity.request_id)
        emitted = deliver_cues(db, binding, stream, release, explanation.prefix, identity.request_id)
        return gesture_result(binding, stream, identity.request_id, state, emitted)

    return process_request(db, identity, finish)
