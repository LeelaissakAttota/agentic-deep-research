"""YouTube / remote media through yt-dlp: captions first, else download audio (and optional video)."""

from __future__ import annotations

import importlib.util
import ipaddress
import json
import re
from pathlib import Path
from typing import Any, Callable

from deep_research.media.config import MediaSettings
from deep_research.media.errors import MediaError, MediaUnavailable
from deep_research.media.timecode import Segment

_CAPTION_EXTS = ("json3", "vtt")
_VTT_TIME = re.compile(r"(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{3})\s*-->\s*(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{3})")
_TAG = re.compile(r"<[^>]+>")

# A-04: bounded caption download limit (default 10 MB, configurable via settings)
DEFAULT_MAX_CAPTION_MB = 10


def ytdlp_available() -> bool:
    return importlib.util.find_spec("yt_dlp") is not None


UrlValidator = Callable[[str], bool]


def public_url(url: str) -> bool:
    from deep_research.tools.web_tools import is_public_http_url

    return is_public_http_url(url)


def check_url(url: str, validator: UrlValidator | None = None) -> None:
    if not (validator or public_url)(url):
        raise MediaError("Blocked a media request to a private or non-public address.", "blocked_url")


def check_redirect_target(base: str, location: str, validator: UrlValidator | None = None) -> str:
    """Resolve and validate a 30x ``Location`` *before* the next request is issued (P3-06)."""
    from urllib.parse import urljoin

    target = urljoin(base, location)
    check_url(target, validator)
    return target


def _peer_host(response: Any) -> Any:
    """Find the connected peer host on an httpx, urllib or yt-dlp response.

    ``None`` means the transport exposes no peer metadata (injected transports);
    the pre-flight URL guard remains the only check available there. A malformed
    or present-but-unreadable peer is reported as ``"<unreadable>"`` so the
    caller fails closed.
    """
    extensions = getattr(response, "extensions", None)
    if isinstance(extensions, dict) and "network_stream" in extensions:
        stream = extensions["network_stream"]
        if stream is None:
            return "<unreadable>"
        try:
            addr = stream.get_extra_info("server_addr")
        except Exception:  # noqa: BLE001 - transport-specific
            return "<unreadable>"
        if not addr:
            return "<unreadable>"
        return addr[0] if isinstance(addr, (tuple, list)) else addr

    return _socket_peer_host(response)


def _socket_peer_host(response: Any) -> Any:
    """Walk a bounded fp/raw/_sock chain to find getpeername() on urllib responses."""
    queue = [response]
    seen: set[int] = set()
    for _ in range(12):
        if not queue:
            break
        current = queue.pop(0)
        if current is None or id(current) in seen:
            continue
        seen.add(id(current))
        getter = getattr(current, "getpeername", None)
        if callable(getter):
            return _peer_from_getter(getter)
        for attr in ("fp", "raw", "_sock", "sock"):
            child = getattr(current, attr, None)
            if child is not None and not isinstance(child, (bytes, str, int, float)):
                queue.append(child)
    return None


def _peer_from_getter(getter: Any) -> Any:
    try:
        addr = getter()
    except Exception:  # noqa: BLE001 - a closed/unreadable socket fails closed
        return "<unreadable>"
    if not addr:
        return "<unreadable>"
    return addr[0] if isinstance(addr, (tuple, list)) else addr


def _validate_peer_ip(response: Any, validator: UrlValidator | None = None) -> None:
    """Validate the connected peer IP after connection is established (DNS-rebinding guard).

    Raises ``MediaError`` with a ``blocked_url`` kind for private/non-public
    peers. Works for both httpx responses and urllib/yt-dlp responses.
    """
    host = _peer_host(response)
    if host is None:
        return  # injected transport: pre-flight URL guard only
    try:
        ip = ipaddress.ip_address(str(host))
    except (TypeError, ValueError):
        raise MediaError("Blocked a media connection to an unreadable peer.", "blocked_url") from None
    if not ip.is_global or ip.is_multicast:
        raise MediaError("Blocked a media connection to a private or non-public peer.", "blocked_url")


def _ydl(options: dict[str, Any], validator: UrlValidator | None = None) -> Any:
    """A YoutubeDL whose every HTTP request (extractor, captions, media) is SSRF-checked.

    The request URL is checked before it is sent, every redirect hop is validated before
    the next request is issued, the final URL is checked before any body is read,
    AND the connected peer IP is validated after the connection is established.
    Native downloaders are forced so ffmpeg never fetches URLs on its own.
    """

    try:
        import yt_dlp
    except ImportError as exc:
        raise MediaUnavailable("yt-dlp for YouTube and remote media") from exc

    class _Guarded(yt_dlp.YoutubeDL):  # type: ignore[misc]
        def urlopen(self, req: Any) -> Any:
            url = req if isinstance(req, str) else str(getattr(req, "url", "") or req.get_full_url())
            check_url(url, validator)
            response = super().urlopen(req)
            final = str(getattr(response, "url", "") or url)
            if final != url and not (validator or public_url)(final):
                response.close()
                raise MediaError("Blocked a media redirect to a private or non-public address.", "blocked_url")
            # A-01: validate connected peer IP (DNS-rebinding / TOCTOU guard)
            _validate_peer_ip(response, validator)
            return response

        def redirect_request(self, req: Any, fp: Any, code: int, msg: str,
                             headers: Any, newurl: str) -> Any:
            """Intercept each 30x hop before urllib issues the follow-up request."""
            base = req.get_full_url() if hasattr(req, "get_full_url") else str(getattr(req, "url", ""))
            check_redirect_target(str(base), str(newurl), validator)
            parent = getattr(super(), "redirect_request", None)
            return parent(req, fp, code, msg, headers, newurl) if callable(parent) else None

    base = {"quiet": True, "no_warnings": True, "noplaylist": True, "noprogress": True,
            "hls_prefer_native": True, "external_downloader": {}}
    return _Guarded({**base, **options})


def fetch_info(url: str, validator: UrlValidator | None = None) -> dict[str, Any]:
    try:
        with _ydl({"skip_download": True}, validator) as ydl:
            check_url(url, validator)
            info = ydl.extract_info(url, download=False)
            return dict(ydl.sanitize_info(info) or {})
    except MediaError:
        raise
    except Exception as exc:  # yt-dlp's DownloadError and friends
        raise MediaError(f"Could not read that media URL ({type(exc).__name__}: {_reason(exc)}).", "media_url_error") from exc


def pick_caption(info: dict[str, Any], language: str | None) -> tuple[str, str, bool] | None:
    """``(url, ext, auto_generated)``: manual subtitles beat auto captions; preferred language first."""

    want = (language or str(info.get("language") or "") or "en").lower()
    for auto, tracks in ((False, info.get("subtitles")), (True, info.get("automatic_captions"))):
        if not isinstance(tracks, dict) or not tracks:
            continue
        langs = sorted(tracks, key=lambda lang: (not lang.lower().startswith(want),
                                                 not lang.lower().startswith("en"), "-orig" not in lang, lang))
        for lang in langs:
            if auto and lang.lower().startswith(want) is False and not lang.endswith("-orig"):
                continue  # don't take machine *translations* of auto captions
            for ext in _CAPTION_EXTS:
                for fmt in tracks.get(lang) or []:
                    if isinstance(fmt, dict) and fmt.get("ext") == ext and fmt.get("url"):
                        return str(fmt["url"]), ext, auto
    return None


def download_caption(url: str, validator: UrlValidator | None = None, max_bytes: int | None = None) -> bytes:
    """Download a caption file with bounded streaming read.

    Args:
        url: Caption URL to download.
        validator: Optional URL validator (SSRF guard).
        max_bytes: Maximum bytes to read (default: ``DEFAULT_MAX_CAPTION_MB`` MB).

    Returns:
        Caption content as bytes.

    Raises:
        MediaError: If the download fails, exceeds the size limit, or the peer is not public.
    """
    if max_bytes is None:
        max_bytes = DEFAULT_MAX_CAPTION_MB * 1024 * 1024

    try:
        with _ydl({}, validator) as ydl:
            check_url(url, validator)
            response = ydl.urlopen(url)
            # A-01: validate connected peer IP before reading any body
            _validate_peer_ip(response, validator)

            # A-04: bounded streaming read
            chunks = []
            total = 0
            for chunk in iter(lambda: response.read(8192), b""):
                total += len(chunk)
                if total > max_bytes:
                    response.close()
                    raise MediaError(f"Caption download exceeds {max_bytes} bytes limit.", "caption_too_large")
                chunks.append(chunk)
            return b"".join(chunks)
    except MediaError:
        raise
    except Exception as exc:
        raise MediaError(f"Caption download failed ({type(exc).__name__}).", "media_url_error") from exc


def parse_captions(raw: bytes, ext: str) -> list[Segment]:
    text = raw.decode("utf-8", errors="replace")
    return parse_json3(text) if ext == "json3" else parse_vtt(text)


def parse_json3(text: str) -> list[Segment]:
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise MediaError("Captions were not valid JSON.", "invalid_captions") from exc
    events = data.get("events") if isinstance(data, dict) else None
    if not isinstance(events, list):
        raise MediaError("Captions JSON has no 'events' list.", "invalid_captions")
    out: list[Segment] = []
    try:
        for event in events:
            if not isinstance(event, dict):
                raise MediaError("Captions JSON has a malformed event.", "invalid_captions")
            segs = event.get("segs") or []
            if not isinstance(segs, list):
                raise MediaError("Captions JSON has malformed 'segs'.", "invalid_captions")
            words = " ".join("".join(str(s.get("utf8") or "") for s in segs if isinstance(s, dict)).split())
            if words:
                start = float(event.get("tStartMs") or 0) / 1000
                out.append(Segment(start, start + float(event.get("dDurationMs") or 0) / 1000, words))
    except (TypeError, ValueError) as exc:
        raise MediaError("Captions JSON has non-numeric timings.", "invalid_captions") from exc
    return _dedupe(out)


def parse_vtt(text: str) -> list[Segment]:
    out: list[Segment] = []
    for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n")):
        lines = block.strip().split("\n")
        for i, line in enumerate(lines):
            match = _VTT_TIME.search(line)
            if match:
                g = match.groups()
                start = int(g[0] or 0) * 3600 + int(g[1]) * 60 + int(g[2]) + int(g[3]) / 1000
                end = int(g[4] or 0) * 3600 + int(g[5]) * 60 + int(g[6]) + int(g[7]) / 1000
                words = " ".join(_TAG.sub("", " ".join(lines[i + 1:])).split())
                if words:
                    out.append(Segment(start, end, words))
                break
    return _dedupe(out)


def _dedupe(segments: list[Segment]) -> list[Segment]:
    """Auto captions repeat the previous line as a rolling window; keep only new text."""

    out: list[Segment] = []
    for seg in segments:
        if out and seg.text == out[-1].text:
            continue
        if out and seg.text.startswith(out[-1].text) and seg.start - out[-1].start < 10:
            tail = seg.text[len(out[-1].text):].strip()
            if not tail:
                continue
            seg = Segment(seg.start, seg.end, tail)
        out.append(seg)
    return out


def download(url: str, out_dir: Path, settings: MediaSettings, *, video: bool,
             validator: UrlValidator | None = None) -> Path:
    """Download bestaudio (or a <=360p video) into ``out_dir``; size-capped."""

    fmt = "worst[height>=240][ext=mp4]/worst[ext=mp4]/worst" if video else "bestaudio/best"
    options = {"format": fmt, "outtmpl": str(out_dir / ("video.%(ext)s" if video else "audio.%(ext)s")),
               "max_filesize": settings.max_download_mb * 1024 * 1024}
    try:
        with _ydl(options, validator) as ydl:
            check_url(url, validator)
            info = ydl.extract_info(url, download=False)
            for target in format_urls(info):  # the media hosts yt-dlp chose, before any byte is fetched
                check_url(target, validator)
            info = ydl.process_ie_result(info, download=True)
            path = Path(ydl.prepare_filename(info))
    except MediaError:
        raise
    except Exception as exc:
        raise MediaError(f"Media download failed ({type(exc).__name__}: {_reason(exc)}).", "media_url_error") from exc
    if not path.exists():
        raise MediaError(f"Media was not downloaded (over {settings.max_download_mb} MB?).", "media_too_large")
    return path


def format_urls(info: dict[str, Any]) -> list[str]:
    """Media URLs a download would fetch (single format or merged video+audio formats)."""

    picked = info.get("requested_formats") or [info]
    return [str(f["url"]) for f in picked if isinstance(f, dict) and f.get("url")]


def _reason(exc: Exception) -> str:
    """First line of yt-dlp's message (e.g. YouTube's bot check), without the ``ERROR:`` prefix."""

    text = str(exc).strip().split("\n")[0].removeprefix("ERROR:").strip()
    return text[:160] or "no detail"
