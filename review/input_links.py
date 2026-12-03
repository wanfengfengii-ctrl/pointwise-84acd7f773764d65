from gesture.streams import list_streams


def build_input_links(db, session_id, outputs):
    streams = list_streams(db, session_id)
    by_stream = {stream.stream_id: stream for stream in streams}
    input_rows = [
        {
            "stream_id": stream.stream_id,
            "symbols": list(stream.symbols),
            "input_requests": list(stream.input_requests),
            "state": stream.state,
            "finish_request_id": stream.finish_request_id,
        }
        for stream in streams
    ]
    linked_outputs = []
    for output in outputs:
        stream = by_stream.get(output["stream_id"])
        position = output["input_position"]
        if stream is None or not 1 <= position <= len(stream.symbols):
            raise RuntimeError("Spoken cue has no matching accepted input")
        linked_outputs.append({**output, "input_symbols": list(stream.symbols[:position])})
    return input_rows, linked_outputs
