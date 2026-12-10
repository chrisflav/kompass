from . import context


class AuditMiddleware:
    """Collect the request's audit entries and write them when it is answered.

    One bulk insert at the end, and none for a request that recorded nothing.
    The response carries the request id (``X-Request-ID``) its entries share.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        with context.scope(request=request) as scope:
            request.audit_request_id = scope.request_id
            response = self.get_response(request)
        response["X-Request-ID"] = scope.request_id
        return response
