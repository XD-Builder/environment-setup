"""Live terminal display: spinner, token printers, thinking lines.

Close methods (clear / finish / erase / reset) must not raise — act() calls
them from ``finally`` during interrupt. Catch OSError at the write site.
"""

import signal
import sys
import threading

from .stream import _think_line_similar
from ..core.continue_policy import _is_noise
from ..ui import terminal_size

# Live markdown on a real TTY uses the alternate screen. A resize reflows
# lines the terminal already painted; Rich would then cursor-up by the old
# row count and leave a blank line per SIGWINCH in scrollback. The alt
# screen is discarded on finish(), which reprints the answer on the main
# screen. Inline Live (tests, injected consoles) still grows and never
# shrinks: a heading reflow that drops rows would leave leftovers if Live's
# cursor-up count fell. Crop to the newest lines only once the render would
# overflow. The Live console is one column short of the TTY so a full-width
# rule cannot wrap an extra row and desync Live.
# Refresh only on new tokens; close Live when tool_calls start.

# Live thinking prints as it streams; erased when tools/answer start.
# Ctrl+O opens prior-turn thinking (chronological), not a newest-first cycle.
THINK_LINE_PREFIX = "  ▎"
# Must cover a repeating plan block (often 8–16 lines), not just consecutive
# paraphrases. Stream halt is the real stop; this only skips painting.
_THINK_RECENT_LINES = 24

# Cached optional rich imports: (Console, Live, Markdown) or False if unavailable.
_RICH = None


def _visual_rows(text: str, cols: int) -> int:
    """Terminal rows taken by ``text`` when the TTY wraps at ``cols``."""
    if cols <= 0:
        return 1
    n = len(text)
    if n <= 0:
        return 1
    return (n + cols - 1) // cols


def _tty_write(text: str) -> None:
    if not text:
        return
    try:
        sys.stdout.write(text)
        sys.stdout.flush()
    except OSError:
        pass


def _take_visible_start(leading: str, piece: str) -> "tuple[str, str | None]":
    """Skip leading whitespace. Returns (leading, start_text or None)."""
    leading += piece
    if not leading.strip():
        return leading, None
    return "", leading.lstrip("\r\n")


def _default_echo_delta(piece: str) -> None:
    _tty_write(piece)


class _GeneratingIndicator:
    """TTY spinner while waiting for streamed tokens.

    ``clear`` stops ticks so a usage chunk cannot paint the spinner onto the
    round/tool lines. ``resume`` is for the wait after Live closes (tool
    arguments can stream for minutes with no new content tokens).
    """

    _FRAMES = "⠋⠙⠹⠸⠴⠦⠧⠇⠏"

    def __init__(self):
        self._n = 0
        self._shown = False
        self._stopped = False

    def tick(self) -> None:
        if self._stopped or not sys.stdout.isatty():
            return
        frame = self._FRAMES[self._n % len(self._FRAMES)]
        self._n += 1
        _tty_write(f"\r  {frame} generating…")
        self._shown = True

    def resume(self) -> None:
        """Allow ``tick`` again after ``clear`` (tool-argument wait)."""
        self._stopped = False

    def clear(self) -> None:
        self._stopped = True
        if not self._shown:
            return
        _tty_write("\r\033[K")
        self._shown = False


def _load_rich():
    """Load rich Console/Live/Markdown once. Returns the tuple or False."""
    global _RICH
    if _RICH is not None:
        return _RICH
    try:
        from rich.console import Console
        from rich.live import Live
        from rich.markdown import Markdown
        _RICH = (Console, Live, Markdown)
    except ImportError:
        _RICH = False
    return _RICH


def _rich_live_available() -> bool:
    if not sys.stdout.isatty():
        return False
    return _load_rich() is not False


class _StreamPrinter:
    """Live plain-token writer with blank-line suppression (or silent tracker)."""

    def __init__(self, write=None):
        self._write = write
        self._leading = ""
        self._trailing_nl = ""
        self._started = False
        self._emitted = False

    @property
    def visible(self) -> bool:
        return self._started

    def feed(self, piece: str) -> None:
        if not piece:
            return
        if not self._started:
            self._leading, text = _take_visible_start(self._leading, piece)
            if text is None:
                return
            self._started = True
            if text:
                self._emit(text)
            return
        self._emit(piece)

    def _out(self, text: str) -> None:
        if text and self._write is not None:
            try:
                self._write(text)
            except OSError:
                pass

    def _emit(self, text: str) -> None:
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        i = len(text)
        while i > 0 and text[i - 1] == "\n":
            i -= 1
        body, nl = text[:i], text[i:]
        if body:
            if self._trailing_nl:
                self._out(self._trailing_nl)
                self._trailing_nl = ""
            self._out(body)
        if nl:
            self._trailing_nl += nl

    def reset(self) -> None:
        self._leading = ""
        self._trailing_nl = ""
        self._started = False

    def finish(self) -> bool:
        if self._emitted and not self._started:
            return True
        self._leading = ""
        if not self._started:
            self._trailing_nl = ""
            self.reset()
            return False
        self._out("\n")
        self._trailing_nl = ""
        started = self._started
        self._emitted = True
        self.reset()
        return started


class _TailMarkdown:
    """Markdown that grows with the answer; tails only if it exceeds the viewport.

    Short replies occupy as many Live rows as they need. ``min_rows`` pads blank
    lines at the top so a later reflow cannot shrink the Live region (leftover
    rows would stack in scrollback). Once the render is taller than the
    terminal, keep the newest lines — Rich Live ``vertical_overflow="ellipsis"``
    would keep the *start* and hide new tokens behind a red ``...``.
    """

    def __init__(self, text: str, min_rows: int = 0):
        self.text = text
        self.min_rows = max(0, int(min_rows))

    def _lines(self, console, options) -> list:
        from ..ui.markdown_view import render_markdown_lines
        cap = options.height or options.max_height or options.size.height
        lines = render_markdown_lines(console, self.text, options)
        if cap and len(lines) > cap:
            lines = lines[-cap:]
        pad = max(0, self.min_rows - len(lines))
        if cap:
            pad = min(pad, max(0, cap - len(lines)))
        if pad:
            lines = [[]] * pad + lines
        return lines

    def row_count(self, console) -> int:
        """Rows this renderable will occupy on ``console`` (including padding)."""
        return len(self._lines(console, console.options))

    def __rich_console__(self, console, options):
        from rich.segment import Segment
        lines = self._lines(console, options)
        new_line = Segment.line()
        for i, line in enumerate(lines):
            yield from line
            if i < len(lines) - 1:
                yield new_line


class _UnboundedMarkdown:
    """Markdown that shows all content without cropping.

    Used for fullscreen Live with transient=False/screen=False so the Live
    region accumulates content in terminal scrollback instead of cropping to
    the newest lines and flashing on finish().
    """

    def __init__(self, text: str):
        self.text = text

    def _lines(self, console, options) -> list:
        from ..ui.markdown_view import render_markdown_lines
        return render_markdown_lines(console, self.text, options)

    def row_count(self, console) -> int:
        """Rows this renderable will occupy on ``console``."""
        return len(self._lines(console, console.options))

    def __rich_console__(self, console, options):
        from rich.segment import Segment
        lines = self._lines(console, options)
        new_line = Segment.line()
        for i, line in enumerate(lines):
            yield from line
            if i < len(lines) - 1:
                yield new_line


def _live_preview_height() -> int:
    """Max inline Live rows: grow with content up to the terminal, not a 16-line box."""
    _, lines = terminal_size()
    return max(4, lines - 2)


def _live_preview_width() -> int:
    """Live console width: one column short so a full-width rule cannot wrap."""
    cols, _ = terminal_size()
    return max(1, cols - 1)


def _live_console_dimensions(*, fullscreen: bool) -> tuple:
    """Width, height for the Live console at the current terminal size."""
    width = _live_preview_width()
    if fullscreen:
        _, lines = terminal_size()
        return width, max(1, lines)
    return width, _live_preview_height()


class _MarkdownLivePrinter:
    """Stream tokens into a rich.Live Markdown view (live + prettied)."""

    def __init__(self, color: bool = True, *, console=None):
        self._parts: list = []
        self._leading = ""
        self._started = False
        self._emitted = False
        self._live = None
        self._live_rows = 0
        self._color = color
        self._console_override = console
        self._fullscreen = console is None
        self._lock = threading.Lock()
        self._winch_installed = False
        self._prev_winch = None
        self._winch_gen = 0
        self._resize_scheduled = False

    @property
    def visible(self) -> bool:
        return self._started

    def feed(self, piece: str) -> None:
        if not piece:
            return
        if not self._started:
            self._leading, text = _take_visible_start(self._leading, piece)
            if text is None:
                return
            self._started = True
            self._ensure_live()
            if text:
                self._parts.append(text)
                self._refresh()
            return
        self._parts.append(piece)
        self._refresh()

    def _on_winch(self, signum, frame) -> None:
        """SIGWINCH: repaint on a thread. The handler itself only bumps a counter."""
        self._winch_gen += 1
        if self._resize_scheduled:
            return
        self._resize_scheduled = True
        try:
            threading.Thread(target=self._resize_worker, daemon=True).start()
        except RuntimeError:
            self._resize_scheduled = False

    def _resize_worker(self) -> None:
        seen = -1
        try:
            while seen != self._winch_gen and self._live is not None:
                seen = self._winch_gen
                self._refresh()
        finally:
            self._resize_scheduled = False
            if seen != self._winch_gen and self._live is not None:
                self._on_winch(None, None)

    def _arm_winch(self) -> None:
        if not self._fullscreen or not hasattr(signal, "SIGWINCH"):
            return
        if threading.current_thread() is not threading.main_thread():
            return
        try:
            if not sys.stdout.isatty():
                return
        except OSError:
            return
        self._prev_winch = signal.getsignal(signal.SIGWINCH)
        try:
            signal.signal(signal.SIGWINCH, self._on_winch)
        except ValueError:
            self._prev_winch = None
            return
        self._winch_installed = True

    def _disarm_winch(self) -> None:
        if not self._winch_installed:
            return
        try:
            signal.signal(signal.SIGWINCH, self._prev_winch)
        except (ValueError, OSError):
            pass
        self._winch_installed = False
        self._prev_winch = None

    def _sync_live_geometry_locked(self) -> bool:
        """Retarget the Live console after a resize. Caller holds ``_lock``."""
        if not self._fullscreen or self._live is None:
            return False
        console = getattr(self._live, "console", None)
        if console is None:
            return False
        width, height = _live_console_dimensions(fullscreen=True)
        if console.width == width and console.height == height:
            return False
        console.size = (width, height)
        render = getattr(self._live, "_live_render", None)
        if render is not None:
            render._shape = None
        self._live_rows = 0
        # Alt-screen reflow is already wrong; clear before the next full frame.
        if getattr(self._live, "_alt_screen", False) is True:
            _tty_write("\033[2J\033[H")
        return True

    def _ensure_live(self) -> None:
        if self._live is not None:
            return
        rich = _load_rich()
        if not rich:
            return
        _Console, Live, _Markdown = rich
        from ..ui.markdown_view import make_console
        if self._console_override is not None:
            console = self._console_override
        else:
            width, height = _live_console_dimensions(fullscreen=True)
            console = make_console(
                self._color, force_terminal=True,
                width=width,
                height=height,
            )
        # Always paint inline (transient=False, screen=False): no alt-screen
        # flash, no screen-clear on every update, and content persists after
        # finish() so terminal scrollback holds the full history.  _TailMarkdown
        # still crops for inline Live (tests, injected consoles) to keep the
        # frame bounded.  For real TTY we use _UnboundedMarkdown so all content
        # is visible and scrollable.
        # Refresh only on feed — auto_refresh would redraw an unchanged
        # preamble 12×/s while write_file arguments stream (minutes), and
        # those frames leak into scrollback if anything else writes.
        md_renderable = (
            _UnboundedMarkdown("")
            if self._fullscreen and self._console_override is None
            else _TailMarkdown("")
        )
        self._live = Live(
            md_renderable,
            console=console,
            refresh_per_second=12,
            vertical_overflow="crop",
            auto_refresh=False,
            redirect_stdout=False,
            redirect_stderr=False,
            transient=False,
            screen=False,
        )
        self._live.start()
        self._arm_winch()

    def _measure_rows(self, md: _TailMarkdown) -> int:
        """Rows ``md`` will occupy. Skip mock consoles that tests inject."""
        console = getattr(self._live, "console", None)
        options = getattr(console, "options", None)
        size = getattr(options, "size", None)
        width = getattr(size, "width", None)
        if not isinstance(width, int):
            return md.min_rows
        return md.row_count(console)

    def _refresh(self) -> None:
        with self._lock:
            if self._live is None:
                return
            self._sync_live_geometry_locked()
            rich = _load_rich()
            if not rich:
                return
            # Real TTY (fullscreen, no injected console): show all content
            # without cropping so the terminal scrollback holds the full history.
            # Inline Live (tests, injected consoles): crop and preserve height
            # to avoid leftover rows on shrink.
            if self._fullscreen and self._console_override is None:
                md: object = _UnboundedMarkdown("".join(self._parts))
            else:
                min_rows = self._live_rows
                md = _TailMarkdown("".join(self._parts), min_rows=min_rows)
                self._live_rows = max(self._live_rows, self._measure_rows(md))
                md.min_rows = self._live_rows
            self._live.update(md, refresh=not self._live.auto_refresh)

    def _stop_live(self) -> None:
        with self._lock:
            live = self._live
            self._live = None
            self._disarm_winch()
        if live is None:
            return
        try:
            live.stop()
        except OSError:
            pass

    def reset(self) -> None:
        self._parts = []
        self._leading = ""
        self._started = False
        self._live_rows = 0
        self._stop_live()

    def finish(self) -> bool:
        if self._emitted and not self._started:
            return True
        self._leading = ""
        body = "".join(self._parts)
        if not self._started:
            self.reset()
            return False
        if self._live is not None:
            self._refresh()
            self._stop_live()
        # No reprint for real TTY: with transient=False/screen=False the Live
        # content stays on screen after stop() — the final _UnboundedMarkdown
        # frame is already visible.  Reprinting would flash and duplicate.
        started = self._started
        self._emitted = True
        self._parts = []
        self._started = False
        self._live_rows = 0
        return started


class _ThinkingLive:
    """Stream thinking lines live; erase when tools/answer arrive.

    Full text is kept for Ctrl+O (prior-turn history). Mid-stream Ctrl+O is
    not handled here — keys are drained before the next prompt.

    SSE already halt-loops with ``_repeated_near_trailing_lines``; this layer
    skips painting near-duplicate lines that still arrived as distinct tokens.
    """

    def __init__(self, color: bool = True):
        self._color = color
        self._parts: list = []
        self._line_buf = ""
        self._lines_shown = 0
        self._active = False
        self._erased = False
        self._recent_printed: list = []
        self._last_shown_blank = False

    @property
    def active(self) -> bool:
        return self._active and not self._erased

    def text(self) -> str:
        return "".join(self._parts)

    def feed(self, piece: str) -> None:
        if not piece or self._erased:
            return
        piece = piece.replace("\r\n", "\n")
        self._active = True
        self._parts.append(piece.replace("\r", ""))
        self._line_buf += piece
        while self._line_buf:
            cr = self._line_buf.find("\r")
            nl = self._line_buf.find("\n")
            if cr != -1 and (nl == -1 or cr < nl):
                self._line_buf = self._line_buf[cr + 1:]
                continue
            if nl == -1:
                break
            line, self._line_buf = self._line_buf.split("\n", 1)
            self._write_line(line.replace("\r", ""))

    def _use_tty(self) -> bool:
        return sys.stdout.isatty()

    def _write_line(self, line: str) -> None:
        stripped = line.strip()
        if stripped and any(
            _think_line_similar(stripped, prev) for prev in self._recent_printed
        ):
            return
        if not stripped:
            if self._last_shown_blank:
                return
            self._last_shown_blank = True
        else:
            self._last_shown_blank = False
            self._recent_printed.append(stripped)
            if len(self._recent_printed) > _THINK_RECENT_LINES:
                del self._recent_printed[0]
        dim = "\033[2m" if self._color and self._use_tty() else ""
        reset = "\033[0m" if dim else ""
        prefixed = f"{THINK_LINE_PREFIX}{line}"
        _tty_write(f"{dim}{prefixed}{reset}\n")
        cols, _ = terminal_size()
        self._lines_shown += _visual_rows(prefixed, cols)

    def _flush_partial(self) -> None:
        if self._line_buf:
            self._write_line(self._line_buf.replace("\r", "").rstrip("\n"))
            self._line_buf = ""

    def _rewind_shown_lines(self) -> None:
        if self._lines_shown and self._use_tty():
            _, height = terminal_size()
            n = min(self._lines_shown, max(height - 1, 1))
            for _ in range(n):
                _tty_write("\033[1A\033[2K")
        self._lines_shown = 0

    def erase(self) -> str:
        """Remove thinking lines from the TTY; return full text for history."""
        if not self._active and not self._parts:
            return ""
        self._flush_partial()
        text = self.text()
        self._rewind_shown_lines()
        self._active = False
        self._erased = True
        return text

    def finish_keep(self) -> str:
        """Flush and rewind gray lines (answer is echoed as normal markdown)."""
        self._flush_partial()
        text = self.text()
        self._rewind_shown_lines()
        self._active = False
        return text

    def retire_for_round(self, tool_calls: list, content: str, reasoning_text: str) -> tuple:
        """Erase or keep thinking after a round. Returns (content, retired_text)."""
        if not self.active:
            return content, ""
        if tool_calls:
            return content, self.erase()
        if content and content == reasoning_text:
            return content, self.finish_keep()
        if content:
            return content, self.erase()
        kept = self.finish_keep()
        if kept.strip():
            content = kept.strip()
        return content, kept


def _emit_assistant_content(echo, content: str, printer, live_mode: str) -> None:
    """Finish live display; echo only when nothing was streamed on-screen."""
    streamed = False
    if printer is not None:
        streamed = bool(printer.finish())
    if not content:
        return
    # Live modes already painted tokens; skip only when something was shown.
    # Reasoning→content fallback never hits the printer — must echo.
    if live_mode in ("plain", "markdown") and streamed:
        return
    echo(content)


def _open_live_display(echo_delta, color: bool = True):
    """Return (printer, mode) where mode is silent|plain|markdown."""
    if echo_delta is False:
        return _StreamPrinter(None), "silent"
    if echo_delta is True:
        return _StreamPrinter(_default_echo_delta), "plain"
    if callable(echo_delta):
        return _StreamPrinter(echo_delta), "plain"
    # None = auto: stream markdown live when possible, else plain tokens.
    if _rich_live_available():
        return _MarkdownLivePrinter(color=color), "markdown"
    return _StreamPrinter(_default_echo_delta), "plain"


def _named_tool_calls(tool_calls: list) -> list:
    """Drop tool_calls with an empty function name (incomplete stream)."""
    out = []
    for call in tool_calls or []:
        if not isinstance(call, dict):
            continue
        name = (call.get("function") or {}).get("name") or ""
        if str(name).strip():
            out.append(call)
    return out


class RoundDisplay:
    """Printer / thinking / spinner wiring for one model round."""

    def __init__(self, echo_delta, *, color: bool, use_stream: bool,
                 on_thinking=None):
        self.use_stream = use_stream
        self.on_thinking = on_thinking
        self.printer, self.live_mode = _open_live_display(echo_delta, color=color)
        self.thinking = _ThinkingLive(color=color) if use_stream else None
        self.indicator = None
        if use_stream and self.live_mode in ("silent", "markdown"):
            self.indicator = _GeneratingIndicator()
        self.thinking_cleared = False
        self.printer_finished = False

    def retire_thinking(self, *, keep: bool = False) -> str:
        if self.thinking_cleared or self.thinking is None:
            return ""
        text = self.thinking.finish_keep() if keep else self.thinking.erase()
        self.thinking_cleared = True
        if text.strip() and self.on_thinking:
            self.on_thinking(text)
        return text

    def on_delta(self, piece: str) -> None:
        self.retire_thinking()
        if self.indicator is not None:
            self.indicator.clear()
        was = self.printer.visible
        self.printer.feed(piece)
        if (
            self.indicator is not None
            and self.live_mode == "markdown"
            and self.printer.visible
            and not was
        ):
            self.indicator.clear()

    def on_reasoning(self, piece: str) -> None:
        if self.thinking is None:
            return
        # Content Live owns the TTY. Painting thinking alongside it
        # desyncs Live and stacks the preamble in scrollback.
        if self.printer.visible:
            return
        if self.indicator is not None:
            self.indicator.clear()
        self.thinking.feed(piece)

    def on_tools(self) -> None:
        self.retire_thinking()
        # Close Live before tool arguments stream (write_file can take
        # minutes). Leaving Live up redraws the same preamble and
        # leaks copies into scrollback.
        if (
            self.live_mode in ("plain", "markdown")
            and self.printer is not None
            and not self.printer_finished
        ):
            self.printer.finish()
            self.printer_finished = True
        if self.indicator is not None:
            self.indicator.resume()

    def chat_kwargs(self) -> dict:
        return {
            "on_delta": self.on_delta if self.use_stream else None,
            "on_activity": self.indicator.tick if self.indicator else None,
            "on_reasoning": self.on_reasoning if self.use_stream else None,
            "on_tools": self.on_tools if self.use_stream else None,
        }

    def settle(self, msg: dict, is_answer: bool) -> "tuple[list, str]":
        """Clear the spinner; return (tool_calls, content) for this round."""
        if self.indicator is not None:
            self.indicator.clear()
        halted = bool(msg.get("_halted"))
        tool_calls = (
            [] if is_answer
            else _named_tool_calls(msg.get("tool_calls") or [])
        )
        content = (msg.get("content") or "").strip()
        reasoning_text = (msg.get("_reasoning") or "").strip()
        # A halt is an unfinished round, not an answer. Do not promote
        # looping reasoning into content (that made gather stop).
        if halted and not tool_calls:
            if _is_noise(content):
                content = ""  # punctuation loop: nothing to keep, log, or show
            if self.thinking is not None and self.thinking.active:
                retired = self.thinking.erase()
                if retired.strip() and self.on_thinking:
                    self.on_thinking(retired)
        else:
            if not content and not tool_calls and reasoning_text:
                content = reasoning_text
            if self.thinking is not None:
                content, retired = self.thinking.retire_for_round(
                    tool_calls, content, reasoning_text,
                )
                if retired.strip() and self.on_thinking:
                    self.on_thinking(retired)
        return tool_calls, content

    def emit(self, echo, content: str, session_log) -> None:
        # Finish Live/stream display before any other stdout writes
        # (round breadcrumb, tool lines). Printing while rich.Live is
        # active bypasses its cursor control and corrupts the frame.
        if content:
            if not self.printer_finished:
                _emit_assistant_content(
                    echo, content,
                    self.printer if self.use_stream else None,
                    self.live_mode,
                )
                self.printer_finished = True
            if session_log:
                from .. import memory
                memory.log_event(session_log, "assistant", content)
        elif self.use_stream and not self.printer_finished:
            self.printer.finish()
            self.printer_finished = True

    def close(self) -> None:
        if self.indicator is not None:
            self.indicator.clear()
        if self.thinking is not None and self.thinking.active:
            self.thinking.erase()
        if not self.printer_finished and self.printer is not None:
            self.printer.finish()

