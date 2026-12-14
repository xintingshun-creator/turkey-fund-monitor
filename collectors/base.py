"""Shared HTTP + parsing helpers for official-source collectors."""
from __future__ import annotations

import json
import re
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime
from html import unescape
from pathlib import Path
from zoneinfo import ZoneInfo

import config as C

# macOS Python does NOT use the system keychain, so `ssl.create_default_context()`
# rejects perfectly valid public certificates with CERTIFICATE_VERIFY_FAILED.
# Export the macOS system roots once and reuse them, so official sites are
# still verified instead of silently disabling TLS for every collector.
_CA_FILE = C.DATA_DIR / "system_roots.pem"
_VERIFIED_CTX = None
_INSECURE_LOGGED = False


def _macos_root_bundle():
    # The checked-in system_roots.pem is a macOS-keychain export. It exists on
    # the owner's Mac and in a Git checkout (GitHub Actions), but on Linux the
    # OS-owned CA bundle (/etc/ssl/certs/ca-certificates.crt) is the correct,
    # maintained source. Using a stale macOS export there can reject valid
    # certificates. So only consider the export on macOS; everywhere else
    # return None and let _verified_context() fall through to the system CA.
    if sys.platform != "darwin":
        return None
    if _CA_FILE.exists() and _CA_FILE.stat().st_size > 10000:
        return str(_CA_FILE)
    keychain = "/System/Library/Keychains/SystemRootCertificates.keychain"
    if not Path(keychain).exists():
        return None
    try:
        proc = subprocess.run(
            ["security", "find-certificate", "-a", "-p", keychain],
            capture_output=True, timeout=25, check=True,
        )
        if b"BEGIN CERTIFICATE" not in proc.stdout:
            return None
        C.DATA_DIR.mkdir(parents=True, exist_ok=True)
        _CA_FILE.write_bytes(proc.stdout)
        return str(_CA_FILE)
    except (OSError, subprocess.SubprocessError):
        return None


def _verified_context():
    global _VERIFIED_CTX
    if _VERIFIED_CTX is None:
        cafile = _macos_root_bundle()
        if not cafile:
            for candidate in ("/etc/ssl/certs/ca-certificates.crt",
                              "/etc/pki/tls/certs/ca-bundle.crt"):
                if Path(candidate).exists():
                    cafile = candidate
                    break
        _VERIFIED_CTX = (ssl.create_default_context(cafile=cafile)
                         if cafile else ssl.create_default_context())
    return _VERIFIED_CTX


class CollectError(Exception):
    """Base class for every collection failure."""


class SourceBlocked(CollectError):
    """The official site actively refused the request (WAF / anti-bot)."""


class ParseError(CollectError):
    """The page was reachable but its structure could not be parsed."""


@dataclass
class CollectResult:
    fund_code: str
    source: str
    data_date: str
    values: dict = field(default_factory=dict)
    allocation: list = field(default_factory=list)
    nav: list = field(default_factory=list)          # [{date: YYYY-MM-DD, value: float}]
    notes: list = field(default_factory=list)
    # V3.1: per-field provenance {field_key: {source, source_url,
    # source_label, data_date, status, note}}
    field_meta: dict = field(default_factory=dict)


def log_line(message: str, run_id: str | None = None):
    C.LOG_DIR.mkdir(parents=True, exist_ok=True)
    # V3.1: every system-facing timestamp is Beijing time (UTC+8).
    stamp = datetime.now(ZoneInfo(C.TIMEZONE)).isoformat(timespec="seconds")
    with C.LOG_FILE.open("a", encoding="utf-8") as fh:
        fh.write(f"{stamp} [{run_id or '-'}] {message}\n")


def http_get(url: str, params: dict | None = None, *, retries: int | None = None,
             timeout: int | None = None, extra_headers: dict | None = None,
             verify_ssl: bool = True) -> str:
    if params:
        url = url + ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    retries = C.HTTP_RETRIES if retries is None else retries
    timeout = C.HTTP_TIMEOUT if timeout is None else timeout
    headers = {
        "User-Agent": C.USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9,tr;q=0.8",
        "Connection": "close",
    }
    if extra_headers:
        headers.update(extra_headers)
    last = ""
    # QInvest (formerly astraportfoy.com) serves an incomplete certificate
    # chain that fails verification even with the OS root bundle. It is a
    # read-only public page and the only collector that opts out; the choice
    # is logged once so it is never silent.
    global _INSECURE_LOGGED
    if not verify_ssl:
        ctx = ssl._create_unverified_context()
        if not _INSECURE_LOGGED:
            log_line("TLS: QInvest 官网证书链不完整，该站点单独使用不校验证书的只读连接")
            _INSECURE_LOGGED = True
    else:
        ctx = _verified_context()
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
                body = resp.read().decode("utf-8", errors="replace")
            if "Request Rejected" in body or "Your support ID is" in body:
                raise SourceBlocked(
                    "官方站点返回 Request Rejected（WAF/反爬拦截），未取得任何数据")
            if len(body) < 400 and "<html" in body.lower():
                raise CollectError("官方站点返回异常短的页面，拒绝视为有效数据")
            return body
        except SourceBlocked:
            raise
        except urllib.error.HTTPError as exc:
            last = f"HTTP {exc.code}"
            if exc.code in (400, 401, 403, 404):
                detail = exc.read().decode("utf-8", errors="replace")[:200]
                raise CollectError(f"{last}: {detail}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last = f"{type(exc).__name__}: {exc}"
        if attempt < retries:
            time.sleep(C.HTTP_BACKOFF ** attempt)
    raise CollectError(f"请求失败，已重试 {retries} 次：{last}")


def http_json(url: str, params: dict | None = None,
              extra_headers: dict | None = None) -> dict:
    headers = {"Accept": "application/json"}
    if extra_headers:
        headers.update(extra_headers)
    raw = http_get(url, params, extra_headers=headers)
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ParseError(f"官方接口返回的不是有效 JSON：{exc}") from exc


def text_of(html: str) -> str:
    """Lightweight HTML -> text, enough for label/value extraction."""
    s = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", html)
    s = re.sub(r"(?s)<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", unescape(s)).strip()


MONTHS = {m: i for i, m in enumerate(
    ["January", "February", "March", "April", "May", "June", "July",
     "August", "September", "October", "November", "December"], 1)}


def parse_long_english_date(value: str) -> str | None:
    m = re.search(r"(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})", value or "")
    if not m or m.group(2) not in MONTHS:
        return None
    return f"{int(m.group(3)):04d}-{MONTHS[m.group(2)]:02d}-{int(m.group(1)):02d}"


def parse_turkish_date(value: str) -> str | None:
    m = re.search(r"(\d{2})\.(\d{2})\.(\d{4})", value or "")
    return f"{m.group(3)}-{m.group(2)}-{m.group(1)}" if m else None
