
from copy import copy

from fastapi import FastAPI
from fastapi.routing import RouteContext, iter_route_contexts
from starlette.routing import BaseRoute


def _concrete_route(route_context: RouteContext) -> BaseRoute:
    """Return a concrete route carrying its effective included-router path."""

    route = route_context.original_route
    if route_context.path == getattr(route, "path", None):
        return route

    concrete_route = copy(route)
    for attribute in vars(route):
        try:
            value = getattr(route_context, attribute)
        except AttributeError:
            continue
        setattr(concrete_route, attribute, value)
    return concrete_route


class AveliFastAPI(FastAPI):
    """Keep the concrete ordered route view used by Aveli authority gates."""

    @property
    def routes(self) -> list[BaseRoute]:
        return [
            _concrete_route(route_context)
            for route_context in iter_route_contexts(self.router.routes)
        ]
