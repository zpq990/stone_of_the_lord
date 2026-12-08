"""Redis error classification shared by degradation paths."""

from __future__ import annotations

from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError

# Only connectivity/timeout failures are treated as Redis unavailability.
# Protocol/response errors (e.g. WRONGTYPE) remain programming errors.
REDIS_IO_ERRORS = (RedisConnectionError, RedisTimeoutError, OSError, TimeoutError)
