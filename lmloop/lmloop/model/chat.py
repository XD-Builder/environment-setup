"""OpenAI-compatible chat HTTP. Leaf: urllib + SSE ingest + status copy.

``act()`` and ``generate_skill_draft()`` call ``_chat``. Server bring-up and
model metadata stay in ``server.py``. This module must not import agent,
tools, loop, or graph.
"""

import json
import time
import urllib.error
import urllib.request

from . import server
from ..core import status as status_mod
from ..core.config import Config, cfg_bool, cfg_float, cfg_int, chat_request_headers
from .stream import StreamError, _read_sse

API_CHAT_PATH = "/chat/completions"
RETRYABLE_HTTP_CODES = frozenset({408, 429, 500, 502, 503, 504})
RETRY_BASE_DELAY_S = 1.0


def _retry_sleep(attempt: int) -> None:
    """Exponential backoff between transient chat retries. Patched in tests."""
    time.sleep(RETRY_BASE_DELAY_S * (2 ** attempt))


def _chat_retry_limit(cfg: Config) -> int:
    return max(0, cfg_int(cfg, "chat_retries"))


def completion_token_cap(cfg: Config, messages: list) -> int:
    """Completion token budget for one chat request. 0 means omit ``max_tokens``.

    ``max_tokens`` is the cap (default large enough for several file-edit tool
    calls). When ``context_length`` is set, the cap is clamped to the room
    left after a rough prompt estimate so a small window is not rejected.
    """
    want = cfg_int(cfg, "max_tokens")
    if want < 1:
        return 0
    ctx = cfg_int(cfg, "context_length")
    if ctx < 1:
        return want
    try:
        prompt = len(json.dumps(status_mod.api_messages(messages))) // 4
    except (TypeError, ValueError):
        prompt = 0
    room = ctx - prompt - 64
    if room < 1:
        return 1
    return min(want, room)


def _chat_request(cfg: Config, model: str, messages: list, tool_specs: "list | None",
                  stream: bool) -> urllib.request.Request:
    payload = {
        "model": model,
        "messages": status_mod.api_messages(messages),
        "temperature": cfg_float(cfg, "temperature"),
        "stream": stream,
    }
    cap = completion_token_cap(cfg, messages)
    if cap > 0:
        payload["max_tokens"] = cap
    if stream:
        # Ask the server for a final usage chunk (OpenAI-compatible; ignored if unsupported).
        payload["stream_options"] = {"include_usage": True}
    if tool_specs:
        payload["tools"] = tool_specs
        payload["tool_choice"] = "auto"
    return urllib.request.Request(
        cfg["base_url"].rstrip("/") + API_CHAT_PATH,
        data=json.dumps(payload).encode(),
        headers=chat_request_headers(cfg, stream=stream),
    )


def _raise_http_error(e: urllib.error.HTTPError, cfg: Config, body: "str | None" = None) -> None:
    if body is None:
        try:
            body = e.read().decode("utf-8", errors="replace")[:800]
        except OSError:
            body = ""
    lower = (body or "").lower()
    if e.code in (400, 413) and any(
        t in lower for t in ("context", "token", "length", "too long", "maximum")
    ):
        raise server.ServerError(status_mod.msg_context_overflow()) from e
    raise server.ServerError(f"LM Studio returned HTTP {e.code}: {(body or '')[:500]}") from e


def _chat_once(cfg: Config, model: str, messages: list, tool_specs: "list | None") -> "tuple[dict, dict]":
    """Non-streaming chat completion with retries on transient transport errors."""
    req = _chat_request(cfg, model, messages, tool_specs, stream=False)
    slots = server.model_slots(cfg)
    retries = _chat_retry_limit(cfg)

    def _wait(limit: int) -> None:
        print(f"[waiting for model slot · {limit}/{limit} busy]")

    data = None
    for attempt in range(retries + 1):
        try:
            with slots.acquire(on_wait=_wait):
                with urllib.request.urlopen(req, timeout=cfg_int(cfg, "timeout_s")) as resp:
                    data = json.loads(resp.read().decode())
            break
        except urllib.error.HTTPError as e:
            if e.code in RETRYABLE_HTTP_CODES and attempt < retries:
                _retry_sleep(attempt)
                continue
            _raise_http_error(e, cfg)
        except OSError as e:
            if attempt < retries:
                _retry_sleep(attempt)
                continue
            raise server.ServerError(f"Cannot reach LM Studio at {cfg['base_url']}: {e}")
    try:
        usage = data.get("usage") or {}
        return data["choices"][0]["message"], usage
    except (AttributeError, KeyError, IndexError):
        raise server.ServerError(f"Unexpected response shape: {json.dumps(data)[:500]}")


def _chat_stream(cfg: Config, model: str, messages: list, tool_specs: "list | None",
                 on_delta=None, on_activity=None, on_reasoning=None,
                 on_tools=None) -> "tuple[dict, dict]":
    """Streaming chat completion (SSE). Retries transient drops before first token."""
    req = _chat_request(cfg, model, messages, tool_specs, stream=True)
    slots = server.model_slots(cfg)
    retries = _chat_retry_limit(cfg)

    def _wait(limit: int) -> None:
        print(f"[waiting for model slot · {limit}/{limit} busy]")

    def _open_and_read(request):
        emitted = False

        def _delta(piece):
            nonlocal emitted
            if piece:
                emitted = True
            if on_delta is not None:
                on_delta(piece)

        def _reasoning(piece):
            nonlocal emitted
            if piece:
                emitted = True
            if on_reasoning is not None:
                on_reasoning(piece)

        try:
            with slots.acquire(on_wait=_wait):
                with urllib.request.urlopen(request, timeout=cfg_int(cfg, "timeout_s")) as resp:
                    return _read_sse(
                        resp,
                        on_delta=_delta if on_delta is not None else None,
                        on_activity=on_activity,
                        on_reasoning=_reasoning if on_reasoning is not None else None,
                        on_tools=on_tools,
                    )
        except Exception as exc:
            exc._lmloop_emitted = emitted  # type: ignore[attr-defined]
            raise

    active_req = req
    for attempt in range(retries + 1):
        try:
            return _open_and_read(active_req)
        except StreamError as e:
            if not getattr(e, "_lmloop_emitted", False) and attempt < retries:
                _retry_sleep(attempt)
                continue
            raise server.ServerError(str(e)) from e
        except urllib.error.HTTPError as e:
            try:
                body = e.read().decode("utf-8", errors="replace")[:800]
            except OSError:
                body = ""
            payload = json.loads(active_req.data.decode())
            # Older / stricter servers may reject stream_options — retry without it.
            if e.code == 400 and "stream_options" in payload:
                payload.pop("stream_options", None)
                active_req = urllib.request.Request(
                    active_req.full_url,
                    data=json.dumps(payload).encode(),
                    headers=chat_request_headers(cfg, stream=True),
                )
                try:
                    return _open_and_read(active_req)
                except StreamError as e2:
                    raise server.ServerError(str(e2)) from e2
                except urllib.error.HTTPError as e2:
                    _raise_http_error(e2, cfg)
                except OSError as e2:
                    raise server.ServerError(f"Cannot reach LM Studio at {cfg['base_url']}: {e2}")
            if e.code in RETRYABLE_HTTP_CODES and attempt < retries:
                _retry_sleep(attempt)
                continue
            _raise_http_error(e, cfg, body=body)
        except OSError as e:
            if not getattr(e, "_lmloop_emitted", False) and attempt < retries:
                _retry_sleep(attempt)
                continue
            raise server.ServerError(f"Cannot reach LM Studio at {cfg['base_url']}: {e}")
    raise server.ServerError(f"Cannot reach LM Studio at {cfg['base_url']}")


def _chat(cfg: Config, model: str, messages: list, tool_specs: "list | None",
          on_delta=None, on_activity=None, on_reasoning=None,
          on_tools=None) -> "tuple[dict, dict]":
    """Chat completion. Streams when cfg['stream'] is true (default)."""
    from ..company.allowlist import rejection
    reason = rejection(cfg, model)
    if reason:
        raise server.ServerError(reason)
    if cfg_bool(cfg, "stream"):
        return _chat_stream(
            cfg, model, messages, tool_specs,
            on_delta=on_delta, on_activity=on_activity,
            on_reasoning=on_reasoning, on_tools=on_tools,
        )
    return _chat_once(cfg, model, messages, tool_specs)
