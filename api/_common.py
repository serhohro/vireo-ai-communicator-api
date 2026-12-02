"""Small helpers shared by the API blueprints."""

from flask import request


def json_body() -> dict:
    """The request's JSON object, or ``{}`` for a missing/invalid/non-object body."""
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def message_bytes(message) -> bytes:
    """
    Bytes to sign/verify for a ``message`` field.

    A string that is valid hex is decoded as hex; any other string is UTF-8
    encoded. (Historical API behaviour — note that short words such as
    "cafe" are valid hex. Clients that need unambiguous text should hex-encode.)

    Raises:
        ValueError: ``message`` is not a string.
    """
    if not isinstance(message, str):
        raise ValueError("'message' must be a string")
    try:
        return bytes.fromhex(message)
    except ValueError:
        return message.encode("utf-8")
