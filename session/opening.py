from guide_errors import BusinessError
from session.binding import active_session_for_station, create_binding
from session.install import record_installation, resolve_installation


def open_session(db, station_id, version_id):
    release = resolve_installation(db, version_id)
    active_id = active_session_for_station(db, station_id)
    if active_id is not None:
        raise BusinessError(409, "station_active", "Station already has an open session", session_id=active_id)
    record_installation(db, station_id, release)
    return create_binding(db, station_id, release.version_id)
