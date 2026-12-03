from gesture.streams import load_stream
from guide_errors import BusinessError
from playback.progress import read_emitted_prefix, read_session_outputs
from session.binding import load_binding


def get_history(db, session_id, stream_id=None):
    binding = load_binding(db, session_id)
    result = {"session_id": session_id, "version_id": binding.version_id}
    if stream_id is None:
        outputs = read_session_outputs(db, session_id)
    else:
        if load_stream(db, session_id, stream_id) is None:
            raise BusinessError(404, "stream_not_found", "Stream does not exist")
        result["stream_id"] = stream_id
        outputs = read_emitted_prefix(db, session_id, stream_id)
    result["outputs"] = [cue.as_json() for cue in outputs]
    return result
