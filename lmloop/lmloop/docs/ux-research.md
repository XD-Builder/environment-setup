# UX & Tooling Pain Points: lmloop Agentic Development

> Comprehensive analysis of display, tool output, REPL, HUD, session review, safety flows,
> and agent-loop UX — benchmarked against Cursor 2.0, Claude Code, Aider, Serena, and Grok Build.

---

## Table of Contents

1. [Display / Streaming Layer](#1-display--streaming-layer)
2. [Tool Output Layer](#2-tool-output-layer)
3. [REPL / Interactive Prompt](#3-repl--interactive-prompt)
4. [HUD / Status Display](#4-hud--status-display)
5. [Session Transcript / Viewing](#5-session-transcript--viewing)
6. [Safety / Confirmation Flow](#6-safety--confirmation-flow)
7. [Agent Loop Display](#7-agent-loop-display)
8. [Until / Plan / Graph Runners](#8-until--plan--graph-runners)
9. [Harness / Tracing / Debugging](#9-harness--tracing--debugging)
10. [Competitor Benchmark](#10-competitor-benchmark)
11. [Summary: Priority Improvements](#11-summary-priority-improvements)

---

## 1. Display / Streaming Layer

**File:** `lmloop/model/display.py`

### What works well

- **Rich Live with transient=True** provides a clean, in-place streaming experience. The Live context renders markdown directly in the terminal without leaving scrollback artifacts.
- **_TailMarkdown** re-crops rendered markdown to terminal height on each render (`__rich_console__`). This prevents the output from growing beyond what fits the screen during long streams.
- **_ThinkingLive** gives a separate, collapsible thinking display. Users can see the model's chain-of-thought if it's enabled.
- **_UnboundedMarkdown** handles long outputs that shouldn't be cropped — useful for tool results or final answers.
- **finish()** correctly stops the Live context and calls `print_markdown()` with `soft_wrap=True`, reflowing final output on terminal resize.

### What's janky / confusing

1. **SIGWINCH / resize gap (known pitfall):** There is zero SIGWINCH/resize handling in the codebase. When the terminal is resized during streaming, Rich's Live context re-renders at new dimensions, causing markdown to wrap differently and extra newlines to appear. This is the root cause of the "one newline per resize" bug. The user sees visual artifacts mid-stream that don't appear in the final output.

2. **Live re-rendering artifacts:** The Live's intermediate re-rendering (before finish) is not cleaned up when resize happens. The `finish()` path correctly reflows, but the intermediate Live state leaves artifacts. Users see a "flicker" or extra blank lines when they resize mid-stream.

3. **_MarkdownLivePrinter complexity:** The class has many internal states (`indicator`, `printer`, `thinking`, `printer_finished`) and the `close()` method has to manually clear each one. There's no single cleanup path. If an exception occurs between `start()` and `close()`, partial state can leak into the terminal.

4. **_refresh() is a manual step:** The refresh cycle is not fully automated — it depends on the caller to invoke `_refresh()` at the right moments. If the caller misses a refresh (e.g., during a tool dispatch), the user sees stale content until the next round.

5. **_ensure_live() creates a new Live context each time:** There's no persistent Live manager. Each call to `_ensure_live()` can create a fresh Rich Live context, which means the terminal buffer can accumulate partial renders from previous contexts if `close()` wasn't called.

6. **No "what am I watching?" indicator:** During streaming, the user sees text flowing but has no clear indicator of *which phase* the agent is in (thinking, tool-calling, answering, idle). The thinking indicator exists but is separate from the main display.

### What's missing

- A **phase badge** (e.g., `[thinking]`, `[tool: run_shell]`, `[answer]`) that updates in real-time above the streaming content.
- **SIGWINCH handling** — either trap the signal and trigger a clean re-render, or document that resizing during streaming may produce artifacts.
- **Single cleanup path** — wrap all streaming in a context manager that guarantees `close()` is called.
- **Render queue** — if the caller misses a refresh, queue the update rather than dropping it.

---

## 2. Tool Output Layer

**File:** `lmloop/capabilities/tools.py`

### What works well

- **Unified diffs for file edits:** `update_file()` returns a proper unified diff via `difflib.unified_diff`, which is the gold standard for showing what changed.
- **Truncation with context:** `_truncate()` limits output to `max_tool_output` config, and returns a count message like `"[{len(matches)} of {total} matches; narrow the pattern]"` so the user knows something was cut.
- **Backup tracking:** File operations include backup paths (`_backup_note`), so users know where to find pre-edits versions.
- **Line-range precision:** `update_file()` returns the exact lines where changes were made, which is incredibly helpful for verification.

### What's confusing / hard to read

1. **Tool output is mixed with streaming text:** Tool results are emitted via `echo()` inside the agent loop, which means they appear interleaved with the model's prose. There's no visual separator between "agent is talking" and "tool returned data." The user can't easily distinguish tool output from model reasoning.

2. **No syntax highlighting for tool output:** Shell output, file diffs, and search results are displayed as plain text. Aider and Claude Code use syntax highlighting for diffs and shell output. lmloop's tool output is monochrome text.

3. **Truncation is silent on large diffs:** `_truncate()` cuts output at a line limit but the message `"[{n} lines total]"` is buried in the text. The user may not notice the truncation until they're trying to verify something that was cut off.

4. **search_files output has no context:** `search_files()` returns file paths and line matches, but there's no line-number highlighting or context lines shown. Claude Code shows the matched line with the pattern highlighted.

5. **run_shell output can be enormous:** Shell commands can produce kilobytes of output. While `_truncate()` applies, the user has no way to scroll through or paginate the output — it's all dumped inline.

### What's missing

- **Tool output boxes:** Aider wraps tool results in visual boxes (e.g., `── run_shell ──` with horizontal rules). Claude Code uses `> Tool: run_shell` with a distinct visual block. lmloop uses plain `echo()` with no framing.
- **Syntax highlighting:** Use Rich's `Syntax` or `Highlighter` for diffs, shell output, and code.
- **Collapsible tool results:** For large outputs (e.g., `grep` on a big repo), show a summary line and let the user expand.
- **Tool result badges:** Show tool name, duration, and exit code as a badge/header for each tool invocation.

---

## 3. REPL / Interactive Prompt

**File:** `lmloop/entry/repl.py`

### What works well

- **Rich prompt_toolkit integration:** Uses PromptSession for a proper readline-like experience with history, completion, and multi-line input.
- **Slash commands are comprehensive:** `/new`, `/continue`, `/undo`, `/compact`, `/save`, `/memory mine`, `/memory reconcile`, `/checkpoints`, `/history`, `/restore`, `/until`, `/graph`, `/plan`, `/flow`, `/company`, `/campaign`, `/spirit`, `/sandbox`, `/grill` — a rich command set covering the full workflow.
- **/undo restores the rewind stack:** `_cmd_undo()` removes the last user message and restores the previous thread state. The rewind mechanism is solid.
- **/compact replaces the thread with a summary:** Uses the compact skill to compress the conversation, with a human confirmation step (`ask_yes_no`).
- **/restore can replay old sessions:** Supports restoring from checkpoints or full session transcripts.

### What's confusing / hard to read

1. **No visible prompt prefix:** The REPL prompt doesn't show the current mode (normal, until-run paused, graph-run paused). When an until-run is paused, the user sees the same prompt as a normal session. There's a hint message (`[until · goal]`) but it can scroll off screen.

2. **Command discovery is hidden:** There's no `/help` command documented in the REPL itself. Users have to read the code or external docs to discover slash commands. Claude Code shows available commands in a tooltip. Aider shows `/help` with a categorized list.

3. **No status line at the bottom:** The prompt_toolkit session doesn't show a persistent status bar (token usage, context fill %, active until-run). The HUD in console.py shows some of this, but it's not at the prompt.

4. **Multi-line input is unintuitive:** Prompt_toolkit supports multi-line input with Shift-Enter, but there's no visual indicator of this. Users hitting Enter mid-sentence submit prematurely.

5. **Interrupt handling is inconsistent:** `KeyboardInterrupt` during `_isolated_act()` returns `None` and the user sees a blank line with no explanation. During streaming, Ctrl-C pauses the run but the message is `"[interrupted — current conversation unchanged; type /continue to resume]"` — which is good, but the same interrupt during a REPL command just returns silently.

### What's missing

- **Mode-aware prompt:** Show `[until]`, `[graph]`, or `[compact]` prefix on the prompt.
- **`/help` command:** A built-in `/help` that lists available commands with descriptions.
- **Persistent status bar:** A bottom toolbar showing context %, tokens used, and active workflow state.
- **Multi-line indicator:** Show `[multi-line]` or similar when the user is composing multiple lines.
- **Consistent interrupt feedback:** Always show a message on Ctrl-C, even during slash commands.

---

## 4. HUD / Status Display

**File:** `lmloop/ui/console.py`

### What works well

- **Console.info / console.warn / console.error:** Color-coded message levels. Info is green, warn is yellow, error is red. This maps to standard terminal conventions.
- **`console.hint()` for subtle guidance:** Hints are less prominent than info messages — used for things like "[save · current conversation unchanged]" which don't need the user's full attention.
- **`make_confirm_gate()` wraps shell commands:** The confirmation gate shows `⚠ {command}` in red before asking for y/N. This is the primary safety mechanism.
- **Context fill bar:** The HUD shows a context fill percentage bar (e.g., `~85% full`) which is genuinely useful.
- **Round breadcrumbs:** The agent loop prints round numbers and stats, giving a sense of progress.

### What's confusing / hard to read

1. **Status lines use `[lmloop]` prefix:** Every status message starts with `[lmloop]`. This is consistent but visually noisy — every status line looks the same. Claude Code uses different prefixes for different subsystems (`[system]`, `[tool]`, `[user]`).

2. **No persistent HUD bar:** The context fill bar and stats are printed as messages, not as a persistent status line. They appear once and scroll away. The user can't glance at the bottom of the terminal to see current context usage.

3. **Stats are verbose:** `echo_round()` prints round number, tokens in/out, total tokens, context %, and context limit. That's a lot of text per round. Most of it is noise after the first few rounds.

4. **Color is config-dependent:** `color = cfg_bool(cfg, "color")` — if color is disabled (e.g., in CI or piped output), all the color-coding is lost and the only differentiation is the `[lmloop]` prefix.

### What's missing

- **Persistent bottom bar:** A Rich Live panel or prompt_toolkit toolbar that shows context %, tokens, and round number continuously.
- **Subsystem-specific prefixes:** Use different prefixes for different message types (e.g., `[agent]`, `[tool]`, `[system]`, `[gate]`).
- **Progress bar for until/graph runs:** Show a visual progress bar with the current step, not just text.
- **Minimal stats mode:** After the first few rounds, suppress token stats unless the user requests them.

---

## 5. Session Transcript / Viewing

**Files:** `lmloop/ui/session_views.py`, `lmloop/ui/markdown_view.py`

### What works well

- **Session logs are structured:** Each session is logged as a JSON file with role-based messages. This is parseable and queryable.
- **`format_messages_transcript()` produces readable text:** Converts the session log to a markdown-format transcript for compacting or reviewing.
- **`format_sessions_for_retro()` batches multiple sessions:** The mine function can process multiple sessions at once.

### What's confusing / hard to read

1. **No dedicated session viewer:** There's no `lmloop view <session>` command or interactive viewer. Users have to `cat` the JSON files or write their own scripts to review sessions. Claude Code has a built-in session history panel. Cursor 2.0 has a sidebar with past conversations.

2. **Session files are raw JSON:** The session log format is not human-readable without parsing. There's no pretty-printed or markdown export by default.

3. **No diff between sessions:** When comparing two sessions (e.g., before and after a compact), there's no tool to show what changed in the conversation or the codebase.

4. **Checkpoints are text blobs:** Saved checkpoints are just text summaries with no structured data. You can't search or filter them.

### What's missing

- **`lmloop view <session>` command:** A pager-based viewer that shows sessions in a readable format (markdown-style, with tool results collapsed).
- **Session search:** Search across all sessions for specific tool calls, errors, or topics.
- **Session diff:** Compare two sessions to see what changed.
- **Structured checkpoint metadata:** Store checkpoints with tags, timestamps, and summaries in a searchable index.

---

## 6. Safety / Confirmation Flow

**File:** `lmloop/capabilities/tools.py`, `lmloop/ui/console.py`

### What works well

- **GatePolicy for irreversible actions:** `GatePolicy` tracks denied actions and re-asks them in a batch at the next gate step. This prevents the user from being bombarded with individual confirmations.
- **`make_confirm_gate()` shows the command:** Before asking y/N, it prints `⚠ {label} requested:\n    {command}` which is clear about what's being confirmed.
- **`confirm_label()` gives context:** The gate label (e.g., "file write", "shell command") tells the user the *type* of action, not just the raw command.
- **Backup before overwrite:** `write_file()` and `update_file()` create backups of existing files. The backup path is included in the result.
- **Workspace boundary enforcement:** `_check_workspace()` ensures all file operations stay within the workspace root.

### What's confusing / hard to read

1. **Confirmation prompt is plain text:** `ask_yes_no("run it? [y/N] ")` — the prompt is generic. It doesn't show a diff preview or explain *why* the command is being run. Claude Code shows the command, a brief explanation, and the user must type "y" or "n".

2. **Batch gate re-asking can be overwhelming:** When `boundary_approval()` re-asks multiple denied actions at once, the user sees a list of commands but doesn't know which ones were actually executed in the current step vs. which ones are pending. The `APPROVED_NOTE` says "Approved for this step" but the model has to re-read the full list each time.

3. **No confirmation preview:** The user sees the command but not what it will *do*. For `run_shell rm -rf foo`, the confirmation just shows the command — there's no "this will delete the foo directory and all contents" explanation.

4. **Destructive vs. non-destructive distinction is unclear:** `confirm_destructive` and `confirm_shell_syntax` are config flags, but the user never sees them. They're internal policy decisions. A user might not understand why some commands are confirmed and others aren't.

5. **No "allow all" option:** The gate only supports y/n per action (or batch). There's no "approve all remaining" or "whitelist this command for this session."

### What's missing

- **Confirmation preview with diff/explanation:** Show what the command will change before asking.
- **"Approve all" option:** Let the user approve all pending denied actions in one click.
- **Confirmation history:** Log all confirmations (approved/denied) so the user can review what was allowed.
- **Destructive action labels:** Clearly label commands as "DESTRUCTIVE" vs. "DANGEROUS" vs. "SAFE" based on the command pattern.

---

## 7. Agent Loop Display

**File:** `lmloop/agent.py`

### What works well

- **Round-based display:** `RoundDisplay` manages the display state for each gather/answer round. It tracks thinking, streaming, and tool-calling phases.
- **`echo_tool()` shows tool invocations:** When tools are dispatched, a preview line is printed (e.g., `  ⚙ run_shell git status`). This gives the user a quick sense of what the agent is doing.
- **`echo_round()` prints stats per round:** Round number, tokens, context pressure — useful for understanding resource usage.
- **Continuation detection:** `GatherTurn` detects when the model is soft-stopping mid-task and nudges it to continue. This prevents the agent from getting stuck in "I'll do it next" loops.
- **Repeated tool detection:** `_tool_calls_fingerprint()` detects when the model is repeating the same tool calls and forces a final answer.

### What's confusing / hard to read

1. **Tool preview is minimal:** `echo_tool()` shows `  ⚙ {name}({preview})` — just the tool name and a preview string. There's no indication of *why* the tool is being called, no duration, no result preview. The user sees a stream of tool names but doesn't know if they're succeeding or failing.

2. **No tool result visibility during the loop:** Tool results are returned to the model but not shown to the user. The user sees tool invocations (`  ⚙ read_file main.py`) but never sees the file contents that were read. Claude Code shows tool results in collapsible blocks. Aider shows diffs inline.

3. **Round transitions are invisible:** When the agent moves from gather to answer (tools-off), there's no explicit visual marker. The user doesn't know when the agent has stopped tool-calling and is writing the final response.

4. **Nudge messages are invisible to the user:** The nudge (added to the conversation to keep the model going) is not shown in the terminal. The user has no idea the agent is being prompted to continue.

5. **Subagent execution is opaque:** When `_make_subagent()` creates a subagent for task delegation, the subagent's execution is not visible. The user sees the parent agent calling a tool and then waiting, with no visibility into the subagent's work.

### What's missing

- **Tool result visibility:** Show tool output (at least truncated) as it comes in.
- **Answer-phase indicator:** Clear visual marker when the agent switches to answer mode.
- **Nudge visibility:** Show nudge messages in the terminal (e.g., `[nudge: continue]`).
- **Subagent visibility:** Show subagent activity in a nested display (like Claude Code's plan mode).
- **Tool timing:** Show how long each tool took.

---

## 8. Until / Plan / Graph Runners

**Files:** `lmloop/run/until_runner.py`, `lmloop/run/plan_runner.py`

### What works well

- **Plan baseline before work:** `run_until` runs the check plan once before any maker step, establishing a baseline. This is a strong safety pattern.
- **Ledger-based progress tracking:** `plan_runner` uses a JSON ledger (`progress.json`) to track task status. The ledger is persisted and resumable.
- **Check inference:** The agent can propose additional checks for the plan, which are run as advisory commands.
- **Goal handoff between maker/checker cycles:** Each cycle produces a handoff message that becomes the next cycle's context.

### What's confusing / hard to read

1. **Until-run state is invisible between cycles:** When the maker step runs (the agent editing files), the user sees the normal agent display. But when the checker step runs (running commands), the user sees `status_mod.msg_until_baseline()` and check output. There's no clear visual distinction between "agent is working" and "agent is checking."

2. **Plan steps are not shown as checkboxes:** `plan_runner` parses checkboxes (`- [ ]`, `- [x]`) from the plan text, but the user never sees a visual progress indicator. The ledger tracks progress internally but it's not shown in the terminal.

3. **Graph node transitions are text-only:** `msg_graph_step()` prints `graph {node} · step {step}/{max_steps}` — just a text line. There's no graph visualization or node description.

4. **Check results are raw output:** `clip_check_output()` truncates check output but doesn't format it. The user sees raw command output without any interpretation of pass/fail.

### What's missing

- **Visual progress bar for until runs:** Show the current step (maker/checker) with a progress indicator.
- **Plan task checkboxes in terminal:** Render plan tasks as `- [ ]` / `- [x]` with a live-updating progress bar.
- **Graph visualization:** Show the graph structure with the current node highlighted.
- **Check result summaries:** Instead of raw output, show "PASS: 3/3 tests passed" or "FAIL: 1/3 tests passed."

---

## 9. Harness / Tracing / Debugging

**Files:** `lmloop/harness/traces.py`, `lmloop/harness/harness_bundle.py`, `lmloop/harness/harness_report.py`

### What works well

- **Turn-level tracing:** `traces_mod.start_turn()` and `traces_mod.finish_turn()` wrap each agent turn with metadata (rounds, tools, interrupted, ok).
- **Harness bundles:** `harness_bundle_id()` creates an identifier for each run, linking traces to a specific configuration and workspace.
- **Output excerpt:** `traces_mod.output_excerpt(messages)` captures a truncated view of the final messages for debugging.

### What's confusing / hard to read

1. **Traces are opaque files:** The trace data is written to files but there's no viewer or debugger. Users can't inspect traces to understand what happened during a run.
2. **No real-time tracing:** Traces are written after the turn finishes. There's no live trace viewer that shows what the agent is doing as it happens.
3. **Harness reports are post-hoc:** `harness_report.py` generates reports after a run, but there's no interactive report viewer.

### What's missing

- **Live trace viewer:** A real-time view of the agent's turns, tool calls, and token usage.
- **Trace export:** Ability to export traces to a format that can be shared or analyzed (JSONL, OpenTelemetry).
- **Error correlation:** When a run fails, correlate the error with the relevant trace data.

---

## 10. Competitor Benchmark

### Cursor 2.0

- **Agents as objects in the editor:** Cursor 2.0 exposes agents as visible, manageable processes in a sidebar. Each agent has its own status, progress, and output.
- **Inline file editing:** Edits appear directly in the editor with a visual diff. The user can accept/reject changes inline.
- **Checkpoint system:** Automatic checkpoints before significant changes, with a restore button in the chat timeline.
- **Queued messages:** Users can queue follow-up messages that wait for the current task to finish, or send immediate follow-ups that steer the agent at the next tool call.
- **Side chats:** Durable side conversations that use the parent thread as hidden context.
- **Conversation search:** Local search index across all agent transcripts.

### Claude Code

- **Tool use display:** Shows `> Tool: {name}` with a distinct visual block for each tool invocation. Tool results are shown in collapsible blocks.
- **Streaming with thinking:** Shows the model's thinking process in a collapsible panel, separate from the main response.
- **Confirmation flow:** Shows the command, asks for y/N, and displays the result. Denials are tracked and re-asked in a batch.
- **Session history:** Built-in session history panel with search and restore.
- **Plan mode:** Shows plan tasks as checkboxes with live progress updates.

### Aider

- **Diff display:** Shows unified diffs for every file edit, with clear headers (`--- a/file.py` / `+++ b/file.py`).
- **Repository map:** Shows the current repo context and which files are "added to the chat."
- **In-chat commands:** `/help` lists all available commands with descriptions. `/add`, `/drop`, `/model` are prominent.
- **Chat modes:** `code`, `architect`, `ask`, `help` modes with different UI behaviors.
- **Git integration:** All AI changes are git-committed automatically. `/undo` reverts the last AI changes.
- **Notifications:** Can notify the user when waiting for input (via terminal bell or system notifications).

### Serena

- **Agent-first tool design:** Tools are described as IDE capabilities (symbol-level operations) rather than primitive commands. The UX focus is on the agent, not the human.
- **REPL-based interface:** Serena v2 has a REPL-based agent interface that's optimized for agent interaction, not human readability.
- **Semantic tools:** Cross-file renames, reference lookups, and refactoring tools that collapse multi-step manual processes into single calls.

### Grok Build (xAI)

- **Agents Window:** Side panel with agent status, tool progress, and chat. Shows `Thought`, `Read`, `Editing` as phase indicators.
- **Tool progress:** Shows `Grok 4.7` with a percentage progress indicator.
- **Checkpoints:** Automatic checkpoints before significant changes, with a restore button.
- **Queued and immediate messages:** Enter to queue, Cmd+Enter to send immediately.
- **Side chats:** `/side` or `/btw` for tangential conversations.
- **Terminal UI:** Pressing Enter while the agent works steers at a safe boundary; pressing Enter again interrupts.

### Key Takeaways from Competitors

| Feature | Cursor 2.0 | Claude Code | Aider | Serena | Grok Build | lmloop |
|---------|-----------|-------------|-------|--------|------------|--------|
| Tool result visibility | ✅ Inline diff | ✅ Collapsible blocks | ✅ Diffs | ❌ Agent-focused | ✅ Phase badges | ❌ Hidden |
| Streaming indicator | ✅ Phase badges | ✅ Thinking panel | ❌ | ❌ | ✅ Progress % | ⚠️ Partial |
| Confirmation preview | ✅ Diff + explain | ✅ Command + explain | ✅ Command only | ❌ | ❌ | ⚠️ Command only |
| Session viewer | ✅ Sidebar | ✅ Built-in | ❌ | ❌ | ✅ Search | ❌ Raw JSON |
| Plan progress | ✅ Sidebar | ✅ Checkboxes | ✅ Diffs | ❌ | ✅ Progress | ⚠️ Text only |
| Multi-agent visibility | ✅ Separate agents | ❌ | ❌ | ✅ Subagents | ✅ Side chats | ⚠️ Opaque |
| Persistent HUD | ✅ Bottom bar | ❌ | ❌ | ❌ | ✅ Progress | ❌ Scrolling |

---

## 11. Summary: Priority Improvements

### P0 — High Impact, Low Effort

1. **Tool output boxes:** Wrap tool invocations and results in visual blocks (e.g., `── read_file ──`). This is the single highest-impact change for readability. Aider and Claude Code both do this.
   - *Effort:* ~50 lines in `agent.py`'s `_dispatch_tools` and `echo_tool`.
   - *Impact:* Users can instantly distinguish tool output from model prose.

2. **Mode-aware prompt:** Show `[until]`, `[graph]`, or `[normal]` prefix on the REPL prompt.
   - *Effort:* ~10 lines in `repl.py`'s prompt configuration.
   - *Impact:* Users always know what mode they're in.

3. **`/help` command:** Built-in command listing in the REPL.
   - *Effort:* ~30 lines in `repl.py`.
   - *Impact:* Users discover commands without reading docs.

### P1 — High Impact, Medium Effort

4. **Persistent HUD bar:** A bottom status line showing context %, tokens, round, and active workflow.
   - *Effort:* ~100 lines (Rich Live panel or prompt_toolkit toolbar).
   - *Impact:* Users always have visibility into resource usage.

5. **SIGWINCH handling:** Trap terminal resize and trigger a clean re-render.
   - *Effort:* ~20 lines (signal handler + re-render call).
   - *Impact:* Eliminates visual artifacts during streaming.

6. **Confirmation preview:** Show a brief explanation of what a command will do before asking y/N.
   - *Effort:* ~50 lines in `tools.py` and `console.py`.
   - *Impact:* Users understand the stakes of each confirmation.

7. **Session viewer:** `lmloop view <session>` with a pager-based, readable format.
   - *Effort:* ~100 lines in a new `lmloop/ui/session_viewer.py`.
   - *Impact:* Users can review past sessions without writing scripts.

### P2 — Medium Impact, Higher Effort

8. **Syntax highlighting for tool output:** Use Rich's `Syntax` for diffs and shell output.
   - *Effort:* ~50 lines in the display layer.
   - *Impact:* Easier to read diffs and shell output.

9. **Plan task checkboxes:** Render plan tasks as `- [ ]` / `- [x]` with live progress.
   - *Effort:* ~80 lines in `plan_runner.py` display logic.
   - *Impact:* Clear visual progress for plan-based workflows.

10. **Live trace viewer:** Real-time view of agent turns and tool calls.
    - *Effort:* ~200 lines (new module).
    - *Impact:* Debugging becomes much easier.

11. **Tool timing:** Show how long each tool took.
    - *Effort:* ~30 lines in `_dispatch_tools`.
    - *Impact:* Users can identify slow tools.

### P3 — Lower Impact, Variable Effort

12. **Single cleanup path for streaming:** Wrap all streaming in a context manager.
    - *Effort:* ~40 lines refactoring `display.py`.
    - *Impact:* Fewer edge cases with leaked terminal state.

13. **Confirmation history:** Log all confirmations for review.
    - *Effort:* ~50 lines.
    - *Impact:* Audit trail for safety decisions.

14. **Graph visualization:** Show graph structure with current node highlighted.
    - *Effort:* ~150 lines (new module).
    - *Impact:* Much clearer understanding of graph runs.

---

## Appendix: Competitive Feature Mapping

### How each competitor handles streaming

| Aspect | Cursor 2.0 | Claude Code | Aider | lmloop |
|--------|-----------|-------------|-------|--------|
| Main display | Side panel chat | Terminal streaming | Terminal streaming | Terminal streaming (Rich Live) |
| Thinking | Collapsible panel | Collapsible panel | None | _ThinkingLive (separate) |
| Phase indicator | `Thought`/`Read`/`Editing` | `> Tool: name` | None | Minimal (`  ⚙ name`) |
| Progress | `%` bar | None | None | Round count |
| Resize handling | N/A (browser) | N/A (terminal) | N/A (terminal) | ❌ Broken |

### How each competitor handles confirmations

| Aspect | Cursor 2.0 | Claude Code | Aider | lmloop |
|--------|-----------|-------------|-------|--------|
| Shell confirm | Inline accept/reject | `⚠ command` + y/N | Command only | `⚠ command` + y/N |
| File confirm | Diff preview | Diff preview | Diff shown after | Backup shown after |
| Batch approval | N/A | Batch re-ask | N/A | Batch re-ask |
| "Approve all" | ✅ | ✅ | ❌ | ❌ |

### How each competitor handles session review

| Aspect | Cursor 2.0 | Claude Code | Aider | lmloop |
|--------|-----------|-------------|-------|--------|
| Session viewer | Sidebar | Built-in | ❌ | ❌ |
| Session search | ✅ Local index | ✅ | ❌ | ❌ |
| Restore | ✅ Checkpoint | ✅ Session list | `/undo` | `/restore` |
| Compact | ✅ | ✅ | ✅ | ✅ |
| Structured data | ✅ JSON | ✅ JSON | ❌ | JSON files |
