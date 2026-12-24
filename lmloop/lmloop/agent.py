"""The agent loop: OpenAI-compatible multi-round tool calling against LM Studio.

Chat HTTP lives in ``model/chat.py``. The loop is a gather/answer state machine:
the model may call tools for up to ``max_rounds`` gather steps, then one
tools-off answer. Gather ends early when the model stops requesting tools, or
when it repeats a tool set already run this turn (exact name+args). Tool errors
are reported back as text so it can self-correct instead of crashing the session.

Stream assembly lives in ``model/stream.py``. Live printers live in
``model/display.py``. Skill playbooks live in ``prompts/skills/``. LMS bring-up
lives in ``model/server.py``.
"""

import json
from dataclasses import dataclass, field
from pathlib import Path

from .capabilities import extract
from . import memory
from .model import server
from .prompts import skills
from .capabilities import tools
from .core.config import Config, DEFAULTS, cfg_bool, cfg_int
from .core import status as status_mod
from .core.continue_policy import (
    _should_nudge_continue,
    _should_nudge_halt,
    _warn_stopped_unfinished,
)
from .model.chat import _chat, _chat_stream
from .model.display import RoundDisplay
from .ui import estimate_context_tokens

CONTEXT_PRESSURE_RATIO = 0.80
CONTEXT_COMPACT_RATIO = 0.65
COMPACT_KEEP_RECENT_TOOLS = 6
COMPACT_MIN_TOOL_CHARS = 1500
_COMPACTED_TAG = "[older tool output compacted:"
_FILE_MUTATION_TOOLS = frozenset({
    "write_file", "update_file", "move_file", "delete_file",
})


def _tool_succeeded(result: str) -> bool:
    return not str(result).startswith(("error", "ERROR", "refused", "DENIED"))
SUBAGENT_MAX_ROUNDS = 16
_USAGE_TOTALS = ("prompt_tokens", "completion_tokens", "total_tokens")


def generate_skill_draft(cfg: Config, model: str, name: str, brief: str) -> str:
    """One-shot (no tools) generation of a new skill markdown body."""
    author = skills.load_skill("_author")
    brief = brief.strip() or f"A reusable playbook named '{name}'."
    user = (
        f"Author a new lmloop skill named `{name}`.\n\n"
        f"User brief:\n{brief}\n\n"
        f"Existing skills (do not duplicate; complement them): "
        f"{', '.join(skills.list_skills()) or '(none)'}\n"
    )
    messages = [
        {"role": "system", "content": author},
        {"role": "user", "content": user},
    ]
    msg, _usage = _chat(cfg, model, messages, tool_specs=None)
    return skills.extract_skill_markdown(msg.get("content") or "")


# ---------------------------------------------------------------- chat call
# HTTP lives in chat.py. Imported as _chat / _chat_stream for tests that patch
# this module.

def _accumulate_usage(stats: "dict | None", usage: dict) -> None:
    # ``{}`` is a real accumulator: until/graph steps start from an empty dict.
    if stats is None:
        return
    if not usage:
        # A halted stream closes before the server's usage chunk. Zero the
        # per-round numbers so the round line / footer do not repeat the
        # previous round; context fill falls back to the estimate.
        stats["last_prompt_tokens"] = 0
        stats["last_completion_tokens"] = 0
        return
    stats["prompt_tokens"] = stats.get("prompt_tokens", 0) + int(usage.get("prompt_tokens") or 0)
    stats["completion_tokens"] = stats.get("completion_tokens", 0) + int(usage.get("completion_tokens") or 0)
    stats["total_tokens"] = stats.get("total_tokens", 0) + int(usage.get("total_tokens") or 0)
    stats["last_prompt_tokens"] = int(usage.get("prompt_tokens") or 0)
    stats["last_completion_tokens"] = int(usage.get("completion_tokens") or 0)



def _tool_call_fingerprint(call: dict) -> tuple:
    """Stable (name, args) so JSON key order / whitespace do not evade a match."""
    fn = call.get("function") or {}
    name = str(fn.get("name") or "").strip()
    raw = fn.get("arguments")
    if raw is None:
        args = ""
    elif isinstance(raw, str):
        args = raw.strip()
        try:
            parsed = json.loads(args) if args else {}
            args = json.dumps(parsed, sort_keys=True, separators=(",", ":"))
        except (json.JSONDecodeError, TypeError, ValueError):
            pass
    else:
        args = json.dumps(raw, sort_keys=True, separators=(",", ":"))
    return (name, args)


def _tool_calls_fingerprint(tool_calls: list) -> tuple:
    """Ordered fingerprints for one gather round. Same set = no new information."""
    return tuple(_tool_call_fingerprint(c) for c in (tool_calls or []))


def _rollback_incomplete_messages(messages: list, start: int) -> None:
    """Pop trailing incomplete tool rounds / nudge prompts after abort.

    Keeps completed assistant+tool pairs and final text-only assistant replies.
    """
    while len(messages) > start:
        last = messages[-1]
        role = last.get("role")
        if role == "user" and status_mod.is_control_message(last):
            messages.pop()
            continue
        if role == "tool":
            i = len(messages) - 1
            while i >= start and messages[i].get("role") == "tool":
                i -= 1
            if i < start or messages[i].get("role") != "assistant":
                messages.pop()
                continue
            n_tools = len(messages) - 1 - i
            n_calls = len(messages[i].get("tool_calls") or [])
            if n_calls and n_tools < n_calls:
                del messages[i:]
                continue
            break
        if role == "assistant" and (last.get("tool_calls") or []):
            # Assistant requested tools but none (or not all) were recorded yet.
            messages.pop()
            continue
        break


def compact_stale_tool_outputs(
    messages: list,
    *,
    keep_recent: int = COMPACT_KEEP_RECENT_TOOLS,
    min_chars: int = COMPACT_MIN_TOOL_CHARS,
) -> "tuple[int, int]":
    """Shrink bulky tool results older than the latest ``keep_recent`` tool rows.

    Preserves the first non-empty line (so ``read_file`` headers stay intact
    for ``/context`` and the model remembers what it already saw). Returns
    ``(compacted_count, saved_chars)``.
    """
    tool_indices = [
        i for i, m in enumerate(messages)
        if isinstance(m, dict) and m.get("role") == "tool"
    ]
    cutoff = max(0, len(tool_indices) - max(0, keep_recent))
    compacted = 0
    saved = 0
    for idx in tool_indices[:cutoff]:
        content = messages[idx].get("content")
        if not isinstance(content, str) or len(content) <= min_chars:
            continue
        if _COMPACTED_TAG in content:
            continue
        first_line = next(
            (ln.strip()[:200] for ln in content.splitlines() if ln.strip()),
            "",
        )
        stub = f"{_COMPACTED_TAG} {len(content)} chars — re-read if needed]"
        replacement = f"{first_line}\n{stub}" if first_line else stub
        if len(replacement) >= len(content):
            continue
        saved += len(content) - len(replacement)
        messages[idx]["content"] = replacement
        compacted += 1
    return compacted, saved


# ---------------------------------------------------------------- act loop

@dataclass
class GatherTurn:
    """Mutable gather/answer state for one ``act()`` call."""

    max_gather: int
    max_nudges: int
    checkpoint: int
    read_budget: int = 0
    readonly: bool = False
    gathering: bool = True
    seen_fps: set = field(default_factory=set)
    read_cache: dict = field(default_factory=dict)
    read_streak: int = 0
    turn_rounds: int = 0
    turn_tools: int = 0
    nudge_count: int = 0
    context_warned: bool = False

    def is_answer_round(self, round_idx: int, echo_status) -> bool:
        if self.gathering and round_idx >= self.max_gather:
            self.gathering = False
            echo_status(status_mod.msg_gather_budget())
        return not self.gathering

    def _context_usage(self, messages: list, stats: "dict | None",
                       context_limit: int, context_reserve: int) -> float:
        used = 0
        if stats is not None:
            used = int(stats.get("last_prompt_tokens") or 0)
        if not used:
            used = estimate_context_tokens(messages)
        effective = max(context_limit - max(context_reserve, 0), 1)
        return min(used / effective, 1.0)

    def maybe_compact_context(self, messages: list, stats: "dict | None",
                              context_limit: int, context_reserve: int,
                              echo_status) -> bool:
        if not context_limit:
            return False
        if self._context_usage(messages, stats, context_limit, context_reserve) < CONTEXT_COMPACT_RATIO:
            return False
        count, saved = compact_stale_tool_outputs(messages)
        if not count:
            return False
        # Re-reads of compacted files must hit disk again.
        self.read_cache.clear()
        if stats is not None:
            stats["last_prompt_tokens"] = 0
        echo_status(status_mod.msg_context_compacted(count, saved))
        return True

    def warn_context(self, messages: list, stats: "dict | None",
                     context_limit: int, context_reserve: int,
                     echo_status) -> None:
        if not context_limit or self.context_warned:
            return
        ratio = self._context_usage(messages, stats, context_limit, context_reserve)
        if ratio >= CONTEXT_PRESSURE_RATIO:
            echo_status(status_mod.msg_context_pressure(int(ratio * 100)))
            self.context_warned = True

    def note_tools(self, fp: tuple) -> bool:
        """Record a tool-set fingerprint. True if this set already ran."""
        if fp in self.seen_fps:
            return True
        self.seen_fps.add(fp)
        return False

    def after_tool_round(self, outcomes: list, defs: "dict | None",
                         echo_status, messages: list) -> None:
        """Track consecutive read-only rounds; reset on any mutating/shell step.

        A successful file edit changes workspace state, so prior tool-set
        fingerprints (e.g. re-running tests or re-reading the edited file)
        are no longer redundant loops.
        """
        names = [name for name, _ok in outcomes]
        all_reads = bool(names) and all(
            tools.tool_wave(name, defs) == tools.WAVE_SHARED for name in names
        )
        if not all_reads:
            self.read_streak = 0
            self.read_cache.clear()
            if any(name in _FILE_MUTATION_TOOLS and ok for name, ok in outcomes):
                self.seen_fps.clear()
            return
        if self.readonly or self.read_budget <= 0:
            return
        self.read_streak += 1
        if self.read_streak >= self.read_budget:
            echo_status(status_mod.msg_read_streak(self.read_streak))
            messages.append(status_mod.read_budget_message(self.read_streak))
            self.read_streak = 0

    def after_empty_gather(self, content: str, halted: bool, round_idx: int,
                           echo_status, messages: list) -> str:
        """No tool_calls this gather round. Returns ``nudge`` or ``stop``."""
        can_nudge = (
            self.nudge_count < self.max_nudges and round_idx + 1 < self.max_gather
        )
        if halted:
            if can_nudge and _should_nudge_halt(
                content, self.nudge_count, self.max_nudges,
            ):
                self.nudge_count += 1
                echo_status(status_mod.msg_halted_continuing())
                messages.append(status_mod.nudge_message())
                return "nudge"
            echo_status(status_mod.msg_stopped_unfinished())
            return "stop"
        if (
            _should_nudge_continue(content, self.nudge_count, self.max_nudges)
            and round_idx + 1 < self.max_gather
        ):
            self.nudge_count += 1
            echo_status(status_mod.msg_paused_continuing())
            messages.append(status_mod.nudge_message())
            return "nudge"
        if _warn_stopped_unfinished(content, self.nudge_count, self.max_nudges):
            echo_status(status_mod.msg_stopped_unfinished())
        return "stop"

    def commit_stats(self, stats: "dict | None") -> None:
        if stats is None:
            return
        stats["turns"] = stats.get("turns", 0) + 1
        stats["rounds"] = stats.get("rounds", 0) + self.turn_rounds
        stats["tool_calls"] = stats.get("tool_calls", 0) + self.turn_tools
        stats["interrupted"] = False

    @staticmethod
    def mark_interrupted(stats: "dict | None") -> None:
        if stats is not None:
            stats["interrupted"] = True


def _dispatch_tools(
    turn: GatherTurn, tool_calls: list, *, round_idx: int, impls: dict,
    echo_tool, echo_status, stats, session_log, workspace_root, messages: list,
    cfg: Config, model: str,
) -> None:
    from .harness import traces as traces_mod

    round_media = []
    prepared = []
    to_run = []
    run_slots = []
    cached_results: dict[int, str] = {}
    for call_idx, call in enumerate(tool_calls):
        turn.turn_tools += 1
        fn = call.get("function", {})
        name, args = fn.get("name", ""), fn.get("arguments", "")
        arg_preview = tools.format_tool_preview(
            name, args, workspace_root=workspace_root, cfg=cfg,
        )
        echo_tool(name, arg_preview, stats)
        fp = _tool_call_fingerprint(call)
        prepared.append((call, call_idx, name, args, arg_preview, fp))
        if name == tools.TOOL_READ_FILE and fp in turn.read_cache:
            cached_results[call_idx] = (
                f"[Already read earlier in this turn (unchanged since): "
                f"{turn.read_cache[fp]} — reuse what is already in context "
                "or read a different line range]"
            )
        else:
            run_slots.append(call_idx)
            to_run.append((name, args))
    executed = tools.run_tool_calls(impls, to_run, cfg=cfg) if to_run else []
    raw_by_idx: dict[int, object] = dict(cached_results)
    for slot, raw in zip(run_slots, executed):
        raw_by_idx[slot] = raw
    outcomes: list[tuple[str, bool]] = []
    for call, call_idx, name, _args, arg_preview, fp in prepared:
        raw_result = raw_by_idx[call_idx]
        result, attachments = tools.unwrap_tool_result(raw_result)
        ok = _tool_succeeded(result)
        outcomes.append((name, ok))
        if (
            name == tools.TOOL_READ_FILE
            and call_idx not in cached_results
            and not attachments
            and ok
        ):
            first_line = next(
                (ln.strip()[:200] for ln in str(result).splitlines() if ln.strip()),
                arg_preview.splitlines()[0] if arg_preview else "",
            )
            if first_line:
                turn.read_cache[fp] = first_line
        traces_mod.note_tool(name, result, round_idx=round_idx)
        notice = tools.user_notice(name, result)
        if notice:
            echo_status(notice)
        from .spirit import note_tool
        note_tool(
            cfg, name=name, args=_args, result=result, session_log=session_log,
            ok=ok,
        )
        if session_log:
            memory.log_event(
                session_log, "tool",
                f"{name}({arg_preview}) -> {result[:500]}",
            )
        messages.append({
            "role": "tool",
            "tool_call_id": call.get("id") or f"call_{round_idx}_{call_idx}",
            "content": result,
        })
        round_media.extend(attachments)
    if round_media and server.model_has_vision(model, cfg):
        messages.append({
            "role": "user",
            "content": extract.image_user_content(
                "[lmloop] Image from tool result",
                round_media,
            ),
        })
    defs = getattr(impls, "defs", None)
    turn.after_tool_round(outcomes, defs, echo_status, messages)


@dataclass
class ActTurn:
    """Knobs ``ActDisplay`` does not carry. ``act()`` still accepts keywords."""

    confirm_gate: object = None
    stats: "dict | None" = None
    session_log: "Path | None" = None
    echo_delta: object = None
    on_thinking: object = None
    readonly: bool = False
    no_tools: bool = False
    max_rounds: "int | None" = None
    extra_readable: "list | None" = None
    tool_only: "frozenset[str] | None" = None


def _make_subagent(cfg: Config, model: str, messages: list, *, confirm_gate,
                   echo_tool, echo_status, stats: "dict | None",
                   workspace_root: "Path | None",
                   extra_readable: "list | None") -> tools.SubagentRunner:
    """``task`` runner: a child ``act()`` on a fresh thread; only its answer returns.

    The child reuses the parent's system message, cannot spawn its own task,
    and adds its token usage to the parent's stats.
    """
    system = messages[0] if messages and messages[0].get("role") == "system" else None

    def child_echo_tool(name, preview, child_stats=None):
        echo_tool(f"↳ {name}", preview, child_stats)

    def run(prompt: str, description: str, read_only: bool) -> str:
        label = (description or prompt).strip().splitlines()[0][:60] or "task"
        echo_status(status_mod.msg_task_start(label, read_only))
        child = ([system] if system else []) + [{"role": "user", "content": prompt}]
        child_stats: dict = {}
        act(
            cfg, model, child, confirm_gate=confirm_gate,
            echo=lambda *_args: None, echo_tool=child_echo_tool, echo_delta=False,
            echo_status=echo_status, stats=child_stats, workspace_root=workspace_root,
            readonly=read_only, max_rounds=SUBAGENT_MAX_ROUNDS,
            extra_readable=extra_readable, allow_task=False,
        )
        if stats is not None:
            for key in _USAGE_TOTALS:
                stats[key] = stats.get(key, 0) + child_stats.get(key, 0)
        echo_status(status_mod.msg_task_done(label, child_stats.get("tool_calls", 0)))
        answer = next(
            (m.get("content") for m in reversed(child)
             if m.get("role") == "assistant" and m.get("content")),
            "",
        )
        return answer or "(the helper finished without an answer)"

    return run


def act(cfg: Config, model: str, messages: list, session_log: "Path | None" = None,
        confirm_gate=None, echo=print, echo_tool=None, echo_delta=None,
        echo_status=None, stats: "dict | None" = None, echo_round=None,
        on_thinking=None, context_limit: int = 0,
        context_reserve: int = DEFAULTS["context_reserve"],
        workspace_root: "Path | None" = None,
        readonly: bool = False,
        no_tools: bool = False,
        max_rounds: "int | None" = None,
        extra_readable: "list | None" = None,
        tool_only: "frozenset[str] | None" = None,
        allow_task: bool = True) -> list:
    """Run the multi-round tool loop. Mutates and returns `messages`.

    ``extra_readable`` is a turn-scoped list of paths the user attached with
    ``@``; ``read_file`` / ``list_dir`` may open those even outside the
    workspace. Writes to those outside paths require confirmation. Do not
    copy attached files into the workspace.

    ``no_tools=True`` omits the tools array (and ``tool_choice``) on every
    round — used by ``/save``. ``readonly`` still applies when tools are on.
    ``max_rounds`` overrides ``cfg['max_rounds']`` when set (eval budget).
    ``allow_task=False`` omits the ``task`` subagent tool (helpers, tool_only runs).

    When streaming is enabled (config ``stream``, default True), the HTTP body
    is SSE and tokens are shown live:
    - ``echo_delta=None`` (default): rich.Live markdown when available, else plain
    - ``echo_delta=True``: live plain tokens
    - ``echo_delta=False``: spinner only; ``echo`` once when the round completes
    - callable: custom live writer
    Live modes do not also call ``echo`` (avoids plain+rich doubles).
    When tool_calls start, Live is closed so a long argument stream cannot
    redraw the preamble; the spinner resumes until the round finishes.

    Optional callbacks:
    - ``echo_status(text)`` for lmloop status lines (defaults to ``echo``)
    - ``echo_round(round_idx, stats, messages)`` after each model round
    - ``on_thinking(text)`` when thinking is stored for Ctrl+O

    Gather may run tools for up to ``max_rounds`` steps. A tools-off answer
    follows when gather repeats a tool set already run this turn, or hits that
    budget. A gather round with no tool_calls is the final reply (no extra
    answer call).

    On interrupt or server error, display is cleaned up and any incomplete
    trailing tool round is rolled back; completed rounds in this turn are kept.
    """
    from .harness import traces as traces_mod
    from .core import usage as usage_mod

    opts = ActTurn(
        confirm_gate=confirm_gate,
        stats=stats,
        session_log=session_log,
        echo_delta=echo_delta,
        on_thinking=on_thinking,
        readonly=readonly,
        no_tools=no_tools,
        max_rounds=max_rounds,
        extra_readable=extra_readable,
        tool_only=tool_only,
    )
    usage_mod.record("agent.act", readonly=opts.readonly, no_tools=opts.no_tools)
    if echo_status is None:
        echo_status = echo
    if echo_tool is None:
        def echo_tool(name, preview, stats=None):
            preview = preview or ""
            path, sep, rest = preview.partition("\n")
            if sep:
                echo(f"  ⚙ {name}")
                if path:
                    echo(f"    {path}")
                if rest:
                    echo(f"    {rest}")
                return
            echo(f"  ⚙ {name}({preview})")
    color = cfg_bool(cfg, "color")
    if opts.no_tools:
        tool_specs, impls = None, {}
    else:
        subagent = None
        if allow_task and opts.tool_only is None:
            subagent = _make_subagent(
                cfg, model, messages, confirm_gate=opts.confirm_gate,
                echo_tool=echo_tool, echo_status=echo_status, stats=opts.stats,
                workspace_root=workspace_root, extra_readable=opts.extra_readable,
            )
        tool_specs, impls = tools.build_tools(
            cfg, confirm_gate=opts.confirm_gate, workspace_root=workspace_root,
            readonly=opts.readonly, extra_readable=opts.extra_readable,
            only=opts.tool_only, subagent=subagent,
        )
    use_stream = cfg_bool(cfg, "stream")
    gather_budget = (
        opts.max_rounds if opts.max_rounds is not None else cfg_int(cfg, "max_rounds")
    )
    turn = GatherTurn(
        max_gather=max(1, int(gather_budget)),
        max_nudges=max(0, cfg_int(cfg, "max_continue_nudges")),
        checkpoint=len(messages),
        read_budget=max(0, cfg_int(cfg, "agent_read_budget")),
        readonly=opts.readonly,
    )
    prev_session = memory.set_active_session(opts.session_log)
    act_ok = False

    def _finish() -> list:
        nonlocal act_ok
        act_ok = True
        turn.commit_stats(opts.stats)
        return messages

    try:
        traces_mod.start_turn()
        for round_idx in range(turn.max_gather + 1):
            is_answer = turn.is_answer_round(round_idx, echo_status)
            if is_answer and not (
                messages and status_mod.is_answer_message(messages[-1])
            ):
                messages.append(status_mod.answer_message())
            turn.maybe_compact_context(
                messages, opts.stats, context_limit, context_reserve, echo_status,
            )
            turn.warn_context(
                messages, opts.stats, context_limit, context_reserve, echo_status,
            )

            round_ui = RoundDisplay(
                opts.echo_delta, color=color, use_stream=use_stream,
                on_thinking=opts.on_thinking,
            )
            try:
                round_specs = None if (is_answer or opts.no_tools) else tool_specs
                msg, chat_usage = _chat(
                    cfg, model, messages, round_specs,
                    **round_ui.chat_kwargs(),
                )
                _accumulate_usage(opts.stats, chat_usage)
                turn.turn_rounds += 1
                tool_calls, content = round_ui.settle(msg, is_answer or opts.no_tools)
                halted = bool(msg.get("_halted"))

                assistant_entry = {"role": "assistant", "content": content or ""}
                if tool_calls:
                    assistant_entry["tool_calls"] = tool_calls
                messages.append(assistant_entry)
                round_ui.emit(echo, content, opts.session_log)

                if echo_round is not None:
                    echo_round(
                        round_idx + 1, opts.stats, messages,
                        context_limit, context_reserve,
                    )

                if is_answer:
                    return _finish()

                if not tool_calls:
                    if turn.after_empty_gather(
                        content, halted, round_idx, echo_status, messages,
                    ) == "nudge":
                        continue
                    return _finish()

                if turn.note_tools(_tool_calls_fingerprint(tool_calls)):
                    echo_status(status_mod.msg_repeated_tools())
                    messages[-1].pop("tool_calls", None)
                    turn.gathering = False
                    continue

                _dispatch_tools(
                    turn, tool_calls, round_idx=round_idx, impls=impls,
                    echo_tool=echo_tool, echo_status=echo_status, stats=opts.stats,
                    session_log=opts.session_log,
                    workspace_root=workspace_root, messages=messages,
                    cfg=cfg, model=model,
                )
                if round_idx + 1 >= turn.max_gather:
                    echo_status(status_mod.msg_gather_budget())
                    turn.gathering = False
            finally:
                round_ui.close()

        echo_status(status_mod.msg_hit_max_rounds())
        return _finish()
    except (KeyboardInterrupt, Exception):
        GatherTurn.mark_interrupted(opts.stats)
        _rollback_incomplete_messages(messages, turn.checkpoint)
        raise
    finally:
        usage_mod.record(
            "agent.act.finish",
            readonly=opts.readonly,
            no_tools=opts.no_tools,
            rounds=turn.turn_rounds,
            tools=turn.turn_tools,
            interrupted=bool(opts.stats and opts.stats.get("interrupted")),
            ok=act_ok,
        )
        from .harness.harness_bundle import bundle_id as harness_bundle_id_for

        traces_mod.finish_turn(
            rounds=turn.turn_rounds,
            tools=turn.turn_tools,
            interrupted=bool(opts.stats and opts.stats.get("interrupted")),
            ok=act_ok,
            readonly=opts.readonly,
            no_tools=opts.no_tools,
            output=traces_mod.output_excerpt(messages),
            harness_bundle_id=harness_bundle_id_for(
                cfg, workspace_root=workspace_root,
            ),
        )
        memory.set_active_session(prev_session)
