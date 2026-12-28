"""Security headers on every response Django sends, so a build without Nginx (the desktop app) keeps them.

The policy is the one Nginx set before (``apps/legal/server/nginx.conf``): block outside connections and scripts,
but allow the local ``blob:``/``data:`` URLs that PDF.js and SuperDoc need. A view that sets its own, stricter header
(file and preview responses send ``default-src 'none'`` with ``sandbox``) keeps it: this middleware only fills in what
is missing.

``Referrer-Policy`` comes from ``SECURE_REFERRER_POLICY`` (Django's SecurityMiddleware) and ``X-Frame-Options`` from
``XFrameOptionsMiddleware``; this middleware adds them only if those were turned off. Keep ``CONTENT_SECURITY_POLICY``
and the ``add_header`` lines in ``nginx.conf`` (which serves the built web app's files) the same.
"""

from __future__ import annotations

CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self' blob:; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
    "font-src 'self' data:; connect-src 'self' blob: data:; worker-src 'self' blob:; object-src 'self' blob:; "
    "frame-src 'self' blob:; base-uri 'self'; form-action 'self';"
)

HEADERS: dict[str, str] = {
    "Content-Security-Policy": CONTENT_SECURITY_POLICY,
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "SAMEORIGIN",
}


class SecurityHeadersMiddleware:
    """Outermost middleware: sets each header in ``HEADERS`` unless the response already has one."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        # The web app saves files through a hidden frame of its own. An attachment is never shown, so framing it is safe.
        if response.get("Content-Disposition", "").startswith("attachment"):
            response["X-Frame-Options"] = "SAMEORIGIN"
        for name, value in HEADERS.items():
            if name not in response:
                response[name] = value
        return response
