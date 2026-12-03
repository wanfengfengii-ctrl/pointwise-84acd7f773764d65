from gesture.streams import open_stream_ids
from guide_errors import BusinessError
from review.closeout import create_review_record, review_id_for_session
from session.binding import load_binding, record_closure


def close_session(db, session_id):
    binding = load_binding(db, session_id)
    if binding.state == "closed":
        return review_id_for_session(db, session_id)
    unfinished = open_stream_ids(db, session_id)
    if unfinished:
        raise BusinessError(409, "open_streams", "Finish every stream before closing", stream_ids=unfinished)
    review = create_review_record(db, binding)
    record_closure(db, binding)
    return review.review_id
