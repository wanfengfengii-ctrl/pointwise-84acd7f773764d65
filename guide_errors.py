class BusinessError(Exception):
    def __init__(self, status, code, message, **details):
        super().__init__(message)
        self.status = status
        self.code = code
        self.details = details

    def as_json(self):
        payload = {"error": self.code, "message": str(self)}
        if self.details:
            payload["details"] = self.details
        return payload


def require_fields(value, required, optional=()):
    if not isinstance(value, dict):
        raise BusinessError(400, "invalid_fields", "Expected a JSON object")
    present = value.keys()
    if not set(required) <= present or present - set(required) - set(optional):
        raise BusinessError(400, "invalid_fields", "Missing or unexpected fields")


def require_text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise BusinessError(400, "invalid_text", "Expected a nonblank string", field=field)
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise BusinessError(400, "invalid_text", "Invalid Unicode text", field=field) from None
    return value


def require_text_list(value, field):
    if not isinstance(value, list) or not value:
        raise BusinessError(400, "invalid_sequence", "Expected a nonempty array", field=field)
    return tuple(require_text(item, field) for item in value)


def require_id(value, field):
    if type(value) is not int or not 1 <= value < 2**63:
        raise BusinessError(400, "invalid_id", "Expected a positive SQLite integer", field=field)
    return value
