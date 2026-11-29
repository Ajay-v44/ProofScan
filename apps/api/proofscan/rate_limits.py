import logging
from functools import lru_cache
from time import time

from redis.asyncio import Redis
from redis.exceptions import RedisError

from .config import settings

AUTH_WRITES = frozenset(f"/api/v1/auth/{action}" for action in ("login", "register", "recover", "reset"))
GUEST_WRITES = ("/api/v1/guest/", "/api/v1/capture/")
log = logging.getLogger("uvicorn.error")


@lru_cache(maxsize=1)
def counters() -> Redis:
    return Redis.from_url(settings().redis_url, socket_connect_timeout=1, socket_timeout=1)


async def reserve(bucket: str, limit: int, window: int) -> int | None:
    seconds = int(time())
    period, elapsed = divmod(seconds, window)
    key = f"proofscan:limits:{bucket}:{period}"
    async with counters().pipeline(transaction=True) as transaction:
        transaction.incr(key)
        transaction.expire(key, window, nx=True)
        count, _ = await transaction.execute()
    if count == limit + 1:
        log.warning("ProofScan rate limit reached for %s", bucket)
    return window - elapsed if count > limit else None


async def public_request_retry_after(method: str, path: str) -> int | None:
    config = settings()
    if config.deployment_environment != "production" or method != "POST":
        return None
    path = path.rstrip("/")
    if path in AUTH_WRITES:
        return await reserve("auth:" + path.rsplit("/", 1)[-1], config.auth_requests_per_minute, 60)
    if path.endswith("/photos"):
        return await reserve("photos", config.photo_requests_per_minute, 60)
    if path.startswith(GUEST_WRITES) or (
        path.startswith("/api/v1/handoffs/") and path.endswith("/accept")
    ):
        return await reserve("guest", config.guest_requests_per_minute, 60)
    return None


async def moonshot_allowed() -> bool:
    config = settings()
    if config.deployment_environment != "production":
        return True
    try:
        return await reserve("moonshot", config.moonshot_requests_per_day, 86_400) is None
    except (RedisError, OSError):
        log.warning("ProofScan skipped a Moonshot request because the quota service is unavailable")
        return False
