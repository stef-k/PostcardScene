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
            # Flask-WTF checks the Referer on HTTPS form submissions.
            "Referrer-Policy": "same-origin" if request.is_secure else "no-referrer",
            "X-Frame-Options": "DENY",
            "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
            "Content-Security-Policy": CSP,
        }
    )
    if "postcardscene.visit" in request.environ:
        # The isolated kiosk embeds only this authenticated namespace.
        response.headers["X-PostcardScene-Visit"] = "local"
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        response.headers["Content-Security-Policy"] = (
            CSP.replace("frame-ancestors 'none'", "frame-ancestors 'self'")
            + "; sandbox allow-forms allow-scripts allow-same-origin"
        )
    if request.endpoint != "static":
        response.headers["Cache-Control"] = "no-store"
    return response
