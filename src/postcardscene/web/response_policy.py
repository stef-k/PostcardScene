"""Security policy for the control origin, including static and error responses."""

from flask import request

CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; "
    "img-src 'self' data:; font-src 'self'; connect-src 'self'; "
    "object-src 'none'; base-uri 'none'; frame-ancestors 'none'; "
    "form-action 'self'; frame-src 'none'; worker-src 'none'"
)


def control_response(response):
    response.headers.update(
        {
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "X-Frame-Options": "DENY",
            "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
            "Content-Security-Policy": CSP,
        }
    )
    if request.is_secure or request.endpoint == "presentations.edit":
        # Same-origin POSTs need Referer for Flask-WTF HTTPS checks.
        response.headers["Referrer-Policy"] = "same-origin"
    if request.endpoint == "presentations.edit" and request.method == "GET":
        response.headers["Content-Security-Policy"] += "; media-src blob:"
    if (
        request.endpoint == "presentations.video"
        and response.status_code >= 400
        and not response.is_json
    ):
        response.set_data('{"error":"invalid"}')
        response.content_type = "application/json"
    if request.endpoint != "static":
        response.headers["Cache-Control"] = "no-store"
    return response
