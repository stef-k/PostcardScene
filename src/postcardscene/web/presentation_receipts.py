"""Short-lived navigation feedback. A receipt never authorizes an action."""

from secrets import token_hex

from flask import current_app, request
from itsdangerous import BadSignature, TimestampSigner


def _signer(book, destination, instance):
    scope = (
        "presentation-feedback",
        book.login,
        book.login_context,
        destination,
        instance,
    )
    return TimestampSigner(current_app.secret_key, salt=repr(scope))


def receipt(book, destination, outcome, *, instance=None):
    """Give each committed operation a distinct link, even within one second."""
    value = f"{token_hex(8)}:{outcome}"
    return _signer(book, destination, instance).sign(value).decode()


def feedback(book, destination, *, instance=None):
    """Accept feedback only on the matching GET in the originating login."""
    values = request.args.getlist("receipt")
    if request.method != "GET" or len(values) != 1 or len(values[0]) > 160:
        return None
    try:
        value = _signer(book, destination, instance).unsign(values[0], max_age=120)
    except BadSignature:
        return None
    return value.decode().partition(":")[2]
