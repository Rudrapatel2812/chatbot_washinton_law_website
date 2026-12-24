from fastapi import Request
from slowapi import Limiter
from slowapi.util import get_remote_address


def client_address(request: Request) -> str:
    """Identify a visitor for rate limiting.

    Render sits behind Cloudflare, which always sets CF-Connecting-IP itself. The address
    taken from X-Forwarded-For can be faked by the visitor, so it is only a local fallback.
    """
    return request.headers.get("cf-connecting-ip") or get_remote_address(request)


def all_visitors() -> str:
    """Shared key, for limits that cap total usage (and OpenAI spend) across everyone."""
    return "all"


limiter = Limiter(key_func=client_address)
