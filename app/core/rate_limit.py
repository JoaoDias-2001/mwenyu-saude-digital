from collections import defaultdict, deque
import time

from app.core.config import settings

_LOGIN_FAIL_BUCKETS: dict[str, deque[float]] = defaultdict(deque)


def reset_login_rate_limiter() -> None:
    """Limpa o estado em memória do limitador de login (isolamento de testes)."""
    _LOGIN_FAIL_BUCKETS.clear()


def _prune(bucket: deque[float], now_mono: float, window_seconds: float) -> None:
    cutoff = now_mono - window_seconds
    while bucket and bucket[0] < cutoff:
        bucket.popleft()


def check_login_ip_rate_limit(
    ip_address: str | None,
    *,
    max_failures: int | None = None,
    window_seconds: int | None = None,
) -> int | None:
    """Devolve segundos para Retry-After se o IP excedeu o limite de falhas de login, ou None."""
    if not ip_address:
        return None
    limit = max_failures if max_failures is not None else settings.login_ip_rate_limit_max_failures
    window = float(
        window_seconds if window_seconds is not None else settings.login_ip_rate_limit_window_seconds
    )
    now_mono = time.monotonic()
    bucket = _LOGIN_FAIL_BUCKETS[ip_address]
    _prune(bucket, now_mono, window)
    if len(bucket) >= limit:
        retry_after = max(1, int(window - (now_mono - bucket[0])))
        return retry_after
    return None


def record_login_ip_failure(
    ip_address: str | None,
    *,
    window_seconds: int | None = None,
) -> int:
    """Regista uma tentativa falhada para o IP e devolve o total na janela deslizante."""
    if not ip_address:
        return 0
    window = float(
        window_seconds if window_seconds is not None else settings.login_ip_rate_limit_window_seconds
    )
    now_mono = time.monotonic()
    bucket = _LOGIN_FAIL_BUCKETS[ip_address]
    _prune(bucket, now_mono, window)
    bucket.append(now_mono)
    return len(bucket)


def clear_login_ip_failures(ip_address: str | None) -> None:
    """Limpa o contador de falhas do IP após uma autenticação legítima bem-sucedida."""
    if ip_address and ip_address in _LOGIN_FAIL_BUCKETS:
        _LOGIN_FAIL_BUCKETS.pop(ip_address, None)
