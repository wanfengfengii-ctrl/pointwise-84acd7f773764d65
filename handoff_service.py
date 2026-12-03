"""Business operations for ``POST /handoff`` and ``POST /resume``.

The source station issues a ticket for one still-open, never-handed stream and
records the designated target station/field.  The receiving station consumes
the ticket exactly once, checks the target identity, the shared script and
stream-id availability, then opens a silent continuation stream.
"""

import uuid

from edition.release import load_release
from gesture.requests import RequestIdentity, process_bound_request
from gesture.streams import load_stream, mark_stream_handed_off
from guide_errors import BusinessError
from handoff_store import (
    get_resumed_handoff_by_id,
    insert_handoff,
    insert_resumed_handoff,
)
from handoff_tickets import (
    build_match_seed,
    build_ticket,
    parse_ticket,
    script_fingerprint,
    ticket_bind,
)
from playback.progress import read_emitted_prefix
from session.binding import load_binding, require_active_session


def _new_handoff_id():
    return "handoff-" + uuid.uuid4().hex


def issue_handoff(db, *, session_id, stream_id, request_id,
                  target_station_id, target_session_id):
    # The session must exist before any request ledger row is written (FK).
    binding = load_binding(db, session_id)
    identity = RequestIdentity(
        session_id=session_id, stream_id=stream_id, request_id=request_id,
        operation="handoff", symbol=None,
    )
    bind = ticket_bind({
        "target_station_id": target_station_id,
        "target_session_id": target_session_id,
    })

    def issue():
        require_active_session(binding)
        stream = load_stream(db, session_id, stream_id)
        if stream is None:
            raise BusinessError(404, "stream_not_found", "Stream does not exist")
        if stream.handoff_id is not None or stream.state == "handed_off":
            raise BusinessError(409, "stream_handed_off", "Stream has already been handed off")
        if stream.state != "open":
            raise BusinessError(409, "stream_finished", "Only an open stream can be handed off")
        if target_station_id == binding.station_id:
            raise BusinessError(409, "same_station",
                                 "Target station must differ from the source station")
        release = load_release(db, binding.version_id)
        handoff_id = _new_handoff_id()
        seed = build_match_seed(release, stream.symbols)
        fingerprint = script_fingerprint(release)
        spoken = read_emitted_prefix(db, session_id, stream_id)
        input_offset = len(stream.symbols)
        position_offset = len(spoken)
        ticket = build_ticket(
            handoff_id=handoff_id,
            source_station_id=binding.station_id,
            target_station_id=target_station_id,
            target_session_id=target_session_id,
            stream_id=stream.stream_id,
            script_fp=fingerprint,
            input_offset=input_offset,
            position_offset=position_offset,
            seed=seed,
        )
        insert_handoff(
            db, handoff_id=handoff_id, session_id=session_id, stream_id=stream_id,
            request_id=request_id, target_station_id=target_station_id,
            target_session_id=target_session_id, ticket=ticket, script_fp=fingerprint,
            input_offset=input_offset, position_offset=position_offset,
        )
        mark_stream_handed_off(db, stream, handoff_id)
        return {"handoff_id": handoff_id, "ticket": ticket}

    receipt = process_bound_request(db, identity, bind, issue)
    return receipt.status, receipt.payload


def resume_handoff(db, *, session_id, request_id, ticket):
    # The receiving field reference is resolved first (unknown field -> 404);
    # the ticket envelope is a format check on the request document.
    binding = load_binding(db, session_id)
    ticket = parse_ticket(ticket)
    identity = RequestIdentity(
        session_id=session_id, stream_id=ticket["stream_id"], request_id=request_id,
        operation="resume", symbol=None,
    )
    bind = ticket_bind(ticket)

    def resume():
        require_active_session(binding)
        # The submitted field must be exactly the designated target field/station.
        if ticket["target_session_id"] != session_id or \
                ticket["target_station_id"] != binding.station_id:
            raise BusinessError(409, "handoff_target_mismatch",
                                "Ticket designates a different station or session")
        if ticket["source_station_id"] == binding.station_id or \
                ticket["target_station_id"] == ticket["source_station_id"]:
            raise BusinessError(409, "same_station",
                                "Source and target stations must have distinct identities")
        release = load_release(db, binding.version_id)
        if script_fingerprint(release) != ticket["script_fp"]:
            raise BusinessError(409, "script_mismatch",
                                "Target field does not install the same fixed script")
        # A consumed ticket presented under a new request number is rejected.
        already = get_resumed_handoff_by_id(db, ticket["handoff_id"])
        if already is not None:
            raise BusinessError(409, "handoff_already_resumed",
                                "Handoff ticket has already been accepted")
        # The original stream number must be free in this field.
        if load_stream(db, session_id, ticket["stream_id"]) is not None:
            raise BusinessError(409, "stream_id_taken",
                                "Stream id already exists in the target session")
        insert_resumed_handoff(db, session_id=session_id, ticket=ticket, request_id=request_id)
        from gesture.streams import create_handoff_stream
        create_handoff_stream(
            db, session_id, ticket["stream_id"], ticket["handoff_id"],
            ticket["input_offset"], ticket["position_offset"],
        )
        return {
            "handoff_id": ticket["handoff_id"],
            "session_id": session_id,
            "stream_id": ticket["stream_id"],
            "request_id": request_id,
            "version_id": binding.version_id,
        }

    receipt = process_bound_request(db, identity, bind, resume)
    return receipt.status, receipt.payload
