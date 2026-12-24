# UI & Tooling Improvements for Agentic Development

## Research: Making agentic development under a workspace seamless, safe, and easy to read

---

## 1. Current State (lmloop)

### What exists today
| Area | What lmloop does | Gap |
|------|-------------------|-----|
| **Streaming output** | Rich Live with `_UnboundedMarkdown` / `_TailMarkdown`, SIGWINCH handling | Streaming shows thinking then answer; no persistent task/step list |
| **Tool calls** | `⚙ name` + args preview via `echo_tool` | No diff preview for file edits, no inline approve/deny |
| **Context bars** | Color-coded fill bar in `stats_footer()` | Good, but only shown at session end or in `stats_detail()` |
| **Thinking display** | `_ThinkingLive` with dim `▎` prefix, erase-on-tool | Works; no way to expand/collapse mid-stream |
| **Session nav** | Rewind stack, shell context (`!cmd`), `/permissions` | No session sidebar, no task tracker |
| **Graph / plan mode** | Graph DSL + runner, plan mode blocks tools | No visual task board showing graph state |
| **Markdown display** | Custom `PlainQuote` (no ▌ gutter), fold overflow, `less -R` pager | Solid foundation |
| **Confirmation gates** | Plain `run it? [y/N]` prompt | Fine for one command; no diff preview alongside |

---

## 2. Ecosystem Landscape

### 2.1 Terminal-first agents

| Tool | Differentiator | Lesson for lmloop |
|------|---------------|-------------------|
| **Claude Code** | Streams thinking + tool calls inline; plan mode; MCP; hooks | Inline thinking display is mature; plan mode UX is clean |
| **Aider** | Git-first: shows diffs *before* applying; auto-commits | Diff-before-apply is the gold standard for safety |
| **OpenCode** | Split TUI with tabs (terminal, diff, chat); command palette (Ctrl+P); session list | Tab-based multi-view + command palette are key UX patterns |
| **Cline** (VS Code) | Tool cards with inline diff preview; approve/deny; MCP plugin system | Visual tool cards with diff preview earn trust |
| **sidecar** | Go TUI companion: tracks diffs, files, chat history, staged/unstaged, token totals | Sidecar as a parallel dashboard is a valid architecture |
| **agentic-tui** (PyPI) | Python library: streaming markdown, tool-call blocks, unified diffs, confirm prompts, slash commands, @-file picker, zero flicker | Direct API reference for reusable components |
| **Orca** | Kanban board for tasks; worktree-per-card; diff word wrap | Task board + worktree mapping is powerful for complex agents |

### 2.2 Protocol-level standards

| Protocol | Purpose | Relevance |
|----------|---------|-----------|
| **AG-UI** (CopilotKit) | Real-time event stream between agent backend and frontend | Defines 16 capabilities: streaming, tool rendering, thinking visualization, mid-stream steering |
| **A2UI** (Google) | Agents declare UI components in structured JSON | For terminal: could define "tool card" components the agent can request |
| **OSC 7501** (Herdr) | Open status protocol for terminal agents | Agents report "working / done / need you" to terminal shells |

### 2.3 Design research findings

From Fuse Lab Creative, Zylos Research, and industry sources:

1. **The Chatbot Fallacy**: Chat-only interfaces produce 3× abandonment vs. sessions with live progress panels (Augment Code research)
2. **Transparency > Citations**: Users don't click citations; they need reasoning visible at decision points
3. **Step-level intervention**: Pause/modify/skip individual steps without restarting — this is the #1 trust pattern
4. **Proactive status**: "Searching three databases" vs. silence changes 30s wait from "broken?" to "working"
5. **Structured error recovery**: Failed tool calls need structured error context, not just text explanations

---

## 3. Recommended Improvements (Priority-ranked)

### P0 — Safety & Trust (highest impact)

#### 3.1 Diff-before-apply display

**Problem**: Tool calls show `⚙ write_file` with args preview, but the user never sees *what* will change until after it happens.

**Pattern from Aider**: Before any file-editing tool executes, show a unified diff in a bounded region. The user can approve, deny, or edit before execution.

**Implementation sketch**:
```
Before:
  ⚙ write_file
    src/auth.py

After:
  ⚙ write_file  src/auth.py  (3 additions, 1 deletion)
  ───────────────────────────────────────────────
    @@ -14,7 +14,10 @@
    -    if not user.is_active:
    -        return False
    +    if not user.is_active:
    +        log.warn("inactive user", user.id)
    +        return False
    +    user.last_login = now()
  ───────────────────────────────────────────────
  apply? [y/N]
```

- Reuse lmloop's `tools.run_tool_calls` — intercept file-editing tools, compute diff before dispatch
- Use Rich's `Diff` renderable (from `rich.diff import render_diff`)
- Store the diff in the tool result and echo it via `echo_status` or a new `echo_diff` callback
- Non-interactive mode: auto-apply with logged diff (current behavior, but with diff visible in output)

**Why this matters**: This is the single biggest trust signal. The user sees exactly what changes before they happen.

#### 3.2 Per-turn summary banner

**Problem**: After a long agent run with 12 tool calls and 3 rounds, the user has no quick summary of what happened.

**Pattern**: Show a structured summary after each user-turn completes:

```
  ─── turn 3 summary ───────────────────────────────
  ✍ wrote 3 files · ran 2 commands · read 1 file
  ─── session summary ──────────────────────────────
  3 turns · 15 tool calls · 42k tokens · 2m 34s
  ─── working tree ─────────────────────────────────
  M src/auth.py  M src/middleware.py  + tests/test_auth.py
```

- Compute from `GatherTurn.turn_tools` and `RoundDisplay` tracking
- Show at turn boundary (between user input and agent response)
- Use existing `_LINE_ROLE_ATTR` semantic roles for coloring

---

### P1 — Readability & Navigation

#### 3.3 Task/step tracker sidebar

**Problem**: During a long agentic session (10+ turns), the user has no persistent view of progress toward the original goal.

**Pattern from OpenCode/Orca**: A compact task list displayed in the terminal header or as a persistent banner:

```
  [▶] Implement auth middleware          turn 3/5
  [✓] Add test fixtures                 turn 1
  [✓] Write auth middleware             turn 2
  [ ] Add rate limiting                 pending
  [ ] Update docs                       pending
```

- The agent proposes tasks in its first turn; lmloop tracks completion
- Each completed tool-call that touches a task-related file marks it done
- Displayed as a dim banner at the top of the terminal (above the Live region)
- Can be toggled with `/tasks` or `Ctrl+T`

**Implementation**: Add a `_TaskTracker` class in `session_views.py` or a new `lmloop/ui/task_view.py`. Render as a Rich `Panel` or plain dim text above the Live region.

#### 3.4 Collapsible thinking display

**Problem**: Thinking lines stream with `▎` prefix in dim text. They're erased when tools run, but the user can't review reasoning mid-stream.

**Current**: Ctrl+O opens prior-turn thinking (good). But during streaming, thinking is visible then erased.

**Improvement**:
- Keep thinking lines visible until the answer starts (already done)
- Add a way to collapse thinking to a one-line summary during streaming:
  ```
  ▎ Thinking… [340 tokens, 12 lines] ▾
  ```
  Clicking/expanding reveals full text.
- In practice: count lines, show `[collapsed N lines]` instead of erasing

#### 3.5 Command palette (Ctrl+P)

**Problem**: Slash commands require typing `/` and hoping to remember what's available.

**Pattern from OpenCode**: Press `Ctrl+P` to open a searchable command palette.

- Overlay menu listing all slash commands, skill names, and `@` files
- Filter as you type
- Already partially implemented via prompt_toolkit completion — this would extend it to all views

---

### P2 — Workspace Safety

#### 3.6 Pre-flight workspace snapshot

**Problem**: Before a long agentic run, the user doesn't have a clear picture of the workspace state.

**Pattern from sidecar/Aider**: Before the agent starts acting, show:
```
  ─── workspace snapshot ───────────────────────────
  HEAD: a3f8c2d — "add auth middleware"
  Branch: feature/auth
  Working tree: 3 modified, 1 untracked, 0 deleted
  Tests: 42 passed, 0 failed (last run)
  Token budget: 128k context · ~45k used
```

- Run `git status --short`, `git diff --stat HEAD`, `git log --oneline -1`
- Run test suite if a test runner is detected
- Display as a dim banner at session start (before the first agent turn)

#### 3.7 Post-run verification summary

**Problem**: After the agent finishes, the user doesn't know if things are correct.

**Pattern**: Automatically run checks and show results:
```
  ─── post-run verification ────────────────────────
  ✓ git diff: 3 files changed (review above)
  ✓ tests passed: 44/44 (2 new tests)
  ✓ linter: clean
  ⚠ 1 TODO left: src/auth.py:45 — rate limit config
```

- Configurable via `.lmloop/hooks` or `lmloop config set post_run_checks`
- Runs: `git diff --stat`, test runner, linter if configured
- Display as semantic rows with ✓/⚠/✗ markers

#### 3.8 Atomic commit per turn

**Problem**: After a multi-turn session, all changes are unstaged and hard to undo incrementally.

**Pattern from Aider**: Auto-commit after each turn with a descriptive message.

- If git is available, auto-commit at turn boundaries
- Message format: `lmloop: {summary of changes}`
- User can `git log` to see turn-by-turn history and `git reset --hard HEAD~N` to undo
- Configurable: `lmloop config set auto_commit true/false`

---

### P3 — Protocol & Architecture

#### 3.9 AG-UI event stream integration

**Pattern**: Define a lightweight event stream that mirrors AG-UI's core capabilities:
- `tool_start(name, args_preview)` → displayed as `⚙ name`
- `tool_progress(name, status)` → spinner or status text
- `tool_complete(name, diff_preview)` → diff display
- `thinking_step(text)` → dim thinking line
- `turn_complete(summary)` → summary banner

This would make lmloop's terminal output machine-parseable and compatible with future AG-UI frontends.

#### 3.10 Parallel agent awareness (Herdr-style)

**Pattern**: If running multiple lmloop instances in parallel, a status indicator shows which agent is active:
```
  lmloop[auth] · generating…  ⠙
  lmloop[tests] · idle
  lmloop[lint] · idle
```

- OSC 7501 status protocol support
- Per-agent color coding in terminal

---

## 4. What NOT to do

| Idea | Why skip it |
|------|-------------|
| Full TUI rewrite (like OpenCode) | lmloop's single-column streaming is already solid; a TUI would be a massive rewrite |
| Web dashboard | Contradicts terminal-native design; adds infrastructure |
| Real-time diff editor | Overly complex for terminal; users can use their editor for that |
| Agentic kanban board | Powerful for teams, but overkill for single-user terminal workflow |
| OSC 7501 terminal integration | Good for multi-agent, but adds terminal-emulator dependency |

---

## 5. Implementation Phasing

### Phase 1 (quick wins, high impact)
- [ ] **Diff-before-apply** for file-editing tools (3.1)
- [ ] **Pre-flight workspace snapshot** (3.6)
- [ ] **Per-turn summary banner** (3.2)

### Phase 2 (readability & navigation)
- [ ] **Task/step tracker** (3.3)
- [ ] **Post-run verification** (3.7)
- [ ] **Collapsible thinking** (3.4)

### Phase 3 (safety & workflow)
- [ ] **Atomic commit per turn** (3.8)
- [ ] **Command palette extension** (3.5)

### Phase 4 (protocol)
- [ ] **AG-UI event stream** (3.9)
- [ ] **Parallel agent awareness** (3.10)

---

## 6. Key Design Principles (from research)

1. **Transparency at decision points** — show reasoning before actions, not just outputs
2. **Step-level intervention** — the user should be able to pause, review, and redirect at any step
3. **Proactive status** — always communicate what the agent is doing, especially during waits
4. **Structured error recovery** — failed actions need structured context, not just text
5. **Diff-before-apply** — the single most important safety pattern for file-editing agents
6. **Persistent progress visibility** — a task board or summary prevents "where am I?" anxiety
7. **Git as the safety net** — atomic commits give the user full undo capability

---

*Research date: 2026-12-22*
*Sources: Fuse Lab Creative (Agent UX 2026), Zylos Research (Agentic UX patterns), Claude Code docs, Aider docs, OpenCode docs, sidecar project, agentic-tui PyPI, AG-UI protocol, Herdr OSC 7501, Augment Code research, Claude Code design space paper (arXiv 2604.14228)*
