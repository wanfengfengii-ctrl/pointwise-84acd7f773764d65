from playback.progress import read_emitted_prefix, store_spoken_batch


def deliver_cues(db, binding, stream, release, guaranteed, request_id):
    if stream.session_id != binding.session_id or release.version_id != binding.version_id:
        raise RuntimeError("Playback handoff disagrees with the session binding")
    emitted = read_emitted_prefix(db, binding.session_id, stream.stream_id)
    size = len(emitted)
    for position, cue in enumerate(emitted, start=1):
        if cue.position != position or cue.version_id != binding.version_id:
            raise RuntimeError("Existing playback positions or release are inconsistent")
    if tuple(cue.text for cue in emitted) != guaranteed[:size]:
        raise RuntimeError("Guaranteed cues disagree with actual playback")
    return store_spoken_batch(db, binding, stream, request_id, size + 1, guaranteed[size:])
