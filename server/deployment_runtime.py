"""Explicit public origins and bounded readiness checks for hosted deployments."""
import os
import ssl
import time
from urllib.parse import urlsplit


def _origin(value):
    try:
        parsed = urlsplit(value)
        if (parsed.scheme not in ('http', 'https') or not parsed.hostname
                or parsed.username is not None or parsed.password is not None
                or parsed.path not in ('', '/') or parsed.query or parsed.fragment):
            return None
        parsed.port  # Reject malformed ports instead of trusting the Host header.
        return parsed.scheme + '://' + parsed.netloc.lower()
    except (ValueError, TypeError):
        return None


def same_public_origin(handler):
    """Accept only an explicitly allowed origin paired with its own Host."""
    origin = _origin(handler.headers.get('Origin'))
    if origin is None:
        return False
    configured = os.environ.get('BB_PUBLIC_ORIGIN', '')
    if configured:
        allowed = {_origin(configured)}
        allowed.update(_origin(v.strip()) for v in os.environ.get('BB_ADDITIONAL_ORIGINS', '').split(',') if v.strip())
        allowed.discard(None)
    else:
        scheme = 'https' if isinstance(getattr(handler, 'connection', None), ssl.SSLSocket) else 'http'
        allowed = {_origin(scheme + '://' + handler.headers.get('Host', ''))}
    return origin in allowed and urlsplit(origin).netloc == handler.headers.get('Host', '').lower()


def wait_for_mysql(connect, *, timeout=120, interval=2, clock=time.monotonic,
                   sleep=time.sleep, report=print):
    """Wait for a sleeping/restarting database, never create or reseed one."""
    from pymysql import OperationalError
    deadline = clock() + timeout
    while True:
        probe = None
        try:
            probe = connect()
            probe.direct('SELECT 1').fetchone()
            return
        except OperationalError as exc:
            code = exc.args[0] if exc.args else None
            if code not in (1040, 2002, 2003, 2006, 2013) or clock() >= deadline:
                raise
            report(f'[mysql] Waiting for database readiness (connection error {code})', flush=True)
            sleep(min(interval, max(0, deadline - clock())))
        finally:
            if probe is not None:
                probe.close()
