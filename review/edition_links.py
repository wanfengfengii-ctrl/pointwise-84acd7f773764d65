def build_edition_link(binding, history):
    if history["session_id"] != binding.session_id or history["version_id"] != binding.version_id:
        raise RuntimeError("History does not belong to the closing session and release")
    if any(output["version_id"] != binding.version_id for output in history["outputs"]):
        raise RuntimeError("Review includes a spoken cue from another release")
    return {"station_id": binding.station_id, "version_id": binding.version_id}
