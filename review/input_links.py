from gesture.streams import list_streams


def build_input_links(db, session_id, outputs):
    streams = list_streams(db, session_id)
    by_stream = {stream.stream_id: stream for stream in streams}
    input_rows = []
    for stream in streams:
        row = {
            "stream_id": stream.stream_id,
            "symbols": list(stream.symbols),
            "input_requests": list(stream.input_requests),
            "state": stream.state,
            "finish_request_id": stream.finish_request_id,
        }
        if stream.handoff_id is not None:
            row["handoff_id"] = stream.handoff_id
        input_rows.append(row)
    linked_outputs = []
    for output in outputs:
        stream = by_stream.get(output["stream_id"])
        position = output["input_position"]
        if stream is None:
            raise RuntimeError("Spoken cue has no matching accepted input")
        # Handoff cues carry the source-continued global input position; the
        # review's input_symbols are the prefix accepted on THIS station only.
        local_count = position - stream.input_offset
        if not 0 <= local_count <= len(stream.symbols):
            raise RuntimeError("Spoken cue has no matching accepted input")
        linked_outputs.append({**output, "input_symbols": list(stream.symbols[:local_count])})
    return input_rows, linked_outputs
