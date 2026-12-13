"""HTTP for online voices: bounded retries with backoff, and errors that never carry a key."""

from __future__ import annotations

import http.client
import ssl
import time
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from typing import TypeVar
from urllib.error import HTTPError

import truststore

from .. import __version__
from .base import VoiceError

T = TypeVar("T")
RETRY_STATUS = frozenset({408, 429, 500, 502, 503, 504})
# every HTTPS request trusts the certificates the system trusts: Python's own CA file can lack a root the system has
TLS = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
# Cloudflare refuses urllib's default "Python-urllib" agent on some services (Gnani.ai: error 1010)
USER_AGENT = f"manimvox/{__version__}"
_urlopen = urllib.request.build_opener(urllib.request.HTTPSHandler(context=TLS)).open


def _scrub(text: str, secrets: Sequence[str]) -> str:
    # a secret with a line break shows up raw, and escaped (repr without its quotes) in messages that repr a header
    for s in secrets:
        if s:
            for form in (s, repr(s)[1:-1]):
                text = text.replace(form, "***")
    return text


def untrusted(e: BaseException) -> str:
    """For a certificate the system does not trust, what is wrong and what to look at; otherwise ''."""
    reason = getattr(e, "reason", e)
    if not isinstance(reason, ssl.SSLCertVerificationError):
        return ""
    why = getattr(reason, "verify_message", None) or (reason.args[-1] if reason.args else "unverified")
    return (f"this computer does not trust the server's certificate ({why}): check the clock, "
            "and whether a proxy or antivirus intercepts HTTPS; its root must be in the system's certificates")


def _describe(e: BaseException | None) -> str:
    if e is not None and (hint := untrusted(e)):
        return hint
    if isinstance(e, HTTPError):
        return f"HTTP {e.code}"
    return str(e) or type(e).__name__


def with_retries(
    fn: Callable[[], T],
    service: str,
    *,
    retryable: Callable[[Exception], bool] = lambda e: True,
    attempts: int = 4,
    backoff: float = 1.0,
    sleep: Callable[[float], None] = time.sleep,
    secrets: Sequence[str] = (),
    resumable: bool = True,
) -> T:
    last: Exception | None = None
    for i in range(attempts):
        try:
            return fn()
        except VoiceError:
            raise
        except Exception as e:  # classified by retryable
            if not retryable(e):
                raise
            last = e
            if i < attempts - 1:
                sleep(backoff * 2**i)
    tail = "; lines already spoken are cached, so a re-run picks up where this stopped" if resumable else ""
    raise VoiceError(_scrub(f"{service} failed after {attempts} tries: {_describe(last)}{tail}", secrets)) from None


def request(
    service: str,
    method: str,
    url: str,
    *,
    headers: Mapping[str, str],
    body: bytes | None = None,
    timeout: float = 60.0,
    attempts: int = 4,
    backoff: float = 1.0,
    sleep: Callable[[float], None] = time.sleep,
    secrets: Sequence[str] = (),
    resumable: bool = True,
    opener: Callable[..., object] | None = None,
) -> bytes:
    """One HTTP request with retries. `opener` replaces urllib's urlopen, for a caller that limits redirects or
    hosts (assets)."""

    def once() -> bytes:
        req = urllib.request.Request(url, data=body, headers={"User-Agent": USER_AGENT, **headers}, method=method)
        with (opener or _urlopen)(req, timeout=timeout) as r:
            return r.read()

    def retryable(e: Exception) -> bool:
        if isinstance(e, HTTPError):
            return e.code in RETRY_STATUS
        if untrusted(e):  # the same certificate fails every time
            return False
        # URLError, timeouts, connection resets; and a body cut short or a dropped connection
        return isinstance(e, (OSError, http.client.HTTPException))

    try:
        return with_retries(once, service, retryable=retryable, attempts=attempts, backoff=backoff,
                            sleep=sleep, secrets=secrets, resumable=resumable)
    except HTTPError as e:
        try:
            detail = _scrub(e.read().decode("utf-8", "replace"), secrets).strip()[:300]
        except Exception:  # noqa: BLE001
            detail = ""
        raise VoiceError(_scrub(f"{service} refused the request (HTTP {e.code}): {detail or e.reason}",
                                secrets)) from None
    except VoiceError:
        raise
    except Exception as e:  # noqa: BLE001 - http.client can echo a header value in its message
        if hint := untrusted(e):
            raise VoiceError(f"{service} request failed: {hint}") from None
        raise VoiceError(f"{service} request failed: {type(e).__name__}: {_scrub(str(e), secrets)}") from None
