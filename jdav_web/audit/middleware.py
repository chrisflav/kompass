from . import context
from . import reads


class AuditMiddleware:
    """Collect the request's audit entries and write them once it is answered.

    One bulk insert, and none for a request that recorded nothing. It happens
    when the response is closed, which the WSGI server does after sending it:
    the client does not wait for the trail. The response carries the request
    id (``X-Request-ID``) its entries share.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        scope = context.Scope(request=request)
        token = context._scope.set(scope)
        try:
            response = self.get_response(request)
            reads.denied(request, response)
        except BaseException:
            scope.close()
            raise
        finally:
            context._scope.reset(token)
        response["X-Request-ID"] = scope.request_id
        response._resource_closers.append(scope.close)
        return response
