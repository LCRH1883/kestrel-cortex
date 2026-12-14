"""Makes the request's IP address and browser available to ``audit.record`` while the request runs."""

from .service import bind_request, unbind


class AuditContextMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        token = bind_request(request)
        try:
            return self.get_response(request)
        finally:
            unbind(token)
