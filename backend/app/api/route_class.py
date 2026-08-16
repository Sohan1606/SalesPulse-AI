"""A route class that sanitises endpoint return values.

FastAPI infers a response model from the endpoint's return annotation and
serialises with pydantic *before* any custom Response class renders. numpy /
pandas scalars therefore raise `PydanticSerializationError` deep in the stack.

Wrapping the endpoint callable itself means every route - present and future -
returns plain JSON-safe Python, so a stray `np.bool_` can never 500 a response.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable
from typing import Any, get_type_hints

from fastapi.routing import APIRoute
from starlette.responses import Response

from ..core.serialization import to_jsonable


class SanitizingRoute(APIRoute):
    def __init__(self, path: str, endpoint: Callable[..., Any], **kwargs: Any) -> None:
        super().__init__(path, _wrap(endpoint), **kwargs)


def _wrap(endpoint: Callable[..., Any]) -> Callable[..., Any]:
    if getattr(endpoint, "_sanitized", False):
        return endpoint

    if inspect.iscoroutinefunction(endpoint):

        async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
            result = await endpoint(*args, **kwargs)
            return result if isinstance(result, Response) else to_jsonable(result)

        wrapper: Callable[..., Any] = async_wrapper
    else:

        def sync_wrapper(*args: Any, **kwargs: Any) -> Any:
            result = endpoint(*args, **kwargs)
            return result if isinstance(result, Response) else to_jsonable(result)

        wrapper = sync_wrapper

    # Preserve the signature and annotations FastAPI relies on for DI + docs.
    #
    # These modules use `from __future__ import annotations`, so annotations are
    # strings that must be resolved against the *endpoint's* module globals -
    # not this module's. Resolving them here and attaching concrete objects
    # keeps FastAPI's dependency injection and OpenAPI generation working.
    wrapper.__name__ = endpoint.__name__
    wrapper.__doc__ = endpoint.__doc__
    wrapper.__module__ = endpoint.__module__
    wrapper.__qualname__ = endpoint.__qualname__

    try:
        hints = get_type_hints(endpoint, include_extras=True)
    except Exception:
        hints = dict(getattr(endpoint, "__annotations__", {}))

    sig = inspect.signature(endpoint)
    params = [p.replace(annotation=hints.get(name, p.annotation)) for name, p in sig.parameters.items()]
    wrapper.__signature__ = sig.replace(  # type: ignore[attr-defined]
        parameters=params,
        return_annotation=hints.get("return", sig.return_annotation),
    )
    wrapper.__annotations__ = hints
    if hasattr(endpoint, "__defaults__"):
        wrapper.__defaults__ = endpoint.__defaults__  # type: ignore[attr-defined]
    if hasattr(endpoint, "__kwdefaults__"):
        wrapper.__kwdefaults__ = endpoint.__kwdefaults__  # type: ignore[attr-defined]
    wrapper._sanitized = True  # type: ignore[attr-defined]
    return wrapper
