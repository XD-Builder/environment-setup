"""lmloop CLI.

    lmloop                          interactive REPL
    lmloop "prompt"                 task, then REPL prompt when stdin is a TTY
    lmloop until [--check cmd] [--keep cmd] [--control off|budget|meta] goal  until checks/eval pass; REPL on a TTY
    lmloop plan run <path> [--worktree|--no-worktree]   implementation plan with a red-green ledger
    lmloop plan status [<path>]                         plan ledger
    lmloop plan finish [--choice merge|pr|keep]         land the branch, or keep it
    lmloop until analyze [run] [--json]   offline metrics for one until run
    lmloop until                    resume latest open until-run
    lmloop graph <name>             run an authored workflow graph; REPL on a TTY
    lmloop graph                    resume latest open graph-run
    lmloop skills [names]           list skill prompts (names = one per line)
    lmloop skills new <name> [brief]  draft a skill with AI, review, then save
    lmloop skill <name> [task]      start with a skill
    lmloop memory [query]           peek dashboard or search learnings
    lmloop memory list              same dashboard (top learnings + decisions)
    lmloop memory decisions         top active decisions
    lmloop memory dump              readable view of injected memory
    lmloop memory mine [N]          mine last N sessions into learnings (writes)
    lmloop memory kg                knowledge-graph stats (use_graph)
    lmloop memory index             memory index status
    lmloop memory reindex           rebuild the memory index from JSONL
    lmloop memory canvas [query]    knowledge canvas (full-screen TTY, else text)
    lmloop memory audit [task]      run the learn skill (REPL: side session)
    lmloop memory reconcile         review contradicts clusters (use_graph)
    lmloop retro [N]                deprecated — use memory mine
    lmloop decisions                deprecated — use memory decisions
    lmloop history [n]              list past session transcript files (bare paths)
    lmloop models                   list models on the server
    lmloop config get|set|show      settings
    lmloop completion zsh           print zsh completion script
    lmloop eval [--json | --design | --abstention | --gate commit|pr|nightly|harness-adopt | --harness-report [--run PATH] | --drain | --inbox]
                                    (--design-doc aliases --design; --json may
                                     accompany --abstention, --gate, --drain, --inbox)
    lmloop sandbox [status|build|shell|reset|rm]  Docker sandbox (opt-in; default is host)
    lmloop --docker …                         ephemeral container for this process
    lmloop --docker-persist …                 long-lived container (implies --docker)
    lmloop --docker company run --goal TEXT   opt-in company (remote allowlist, worktrees)
    lmloop campaign start --goal TEXT         multi-day campaign store
    lmloop campaign resume [id]               daily tick, then status
    lmloop spirit log|review|distill          project spirit layer

Project memory commands:

    memory            peek dashboard; list | decisions | dump | kg | mine | reconcile
    memory mine [N]   mine last N sessions into learnings (N > 0, default 3)
    memory kg         knowledge-graph stats (requires use_graph)
    memory index      memory index status
    memory reindex    rebuild the memory index from JSONL
    memory canvas     text knowledge canvas (requires use_graph)
    memory audit      run the learn skill
    memory reconcile  review contradicts clusters (requires use_graph)
    retro [N]         deprecated — use memory mine
    decisions         deprecated — use memory decisions
    history [n]       list past session transcript files (bare paths)
"""

import argparse
import json
import sys
from pathlib import Path

from .. import agent
from ..memory import knowledge_graph
from .. import loop as loop_mod, memory
from ..model import server
from ..prompts import skills
from .. import graph as graph_mod
from ..core.commands import (
    HISTORY_DEFAULT_CLI,
    MSG_DEPRECATE_DECISIONS,
    MSG_DEPRECATE_RETRO,
    MSG_RECONCILE_INCOMPLETE,
    cli_subcommand_names,
    count_usage,
    parse_count_words,
    parse_eval_words,
    parse_flow_words,
    parse_graph_words,
    parse_memory_words,
)
from ..core.config import (
    Config,
    CONFIG_PATH,
    DEFAULTS,
    cfg_bool,
    cfg_int,
    cfg_str,
    coerce_config_value,
    load_config,
    save_config,
)
from .completion import cmd_completion_cli
from .repl import make_session_miner, mine_sessions, run_repl
from .sandbox_cli import activate_sandbox, cmd_sandbox, sandbox_ready
from ..ui import Console, ask_until_gate, ask_yes_no, make_confirm_gate
from ..core import usage

EPILOG = """
project memory commands:
  memory [query]     peek dashboard or search learnings
  memory list        same dashboard (HUD + top learnings/decisions)
  memory decisions   top active decisions
  memory dump        readable view of injected memory
  memory mine [N]    mine last N sessions (N > 0, default 3)
  memory kg          knowledge-graph stats (requires use_graph)
  memory index       memory index status; reindex rebuilds it
  memory canvas      text knowledge canvas (requires use_graph)
  memory audit       run the learn skill
  memory reconcile   review contradicts clusters (requires use_graph)
  retro [N]          deprecated — use memory mine
  decisions          deprecated — use memory decisions
  history [n]        list past session transcript files (bare paths; n > 0, default 15)

examples:
  lmloop
  lmloop "why does setup.sh fail?"
  lmloop until --check 'pytest -q' make tests pass
  lmloop until
  lmloop graph company
  lmloop graph
  lmloop skills
  lmloop skills new deploy "roll out staging safely"
  lmloop skill investigate "vim plug install hangs"
  lmloop skill review
  lmloop memory mine 3
  lmloop memory kg
  lmloop eval --json
"""


_MINE_DETAIL_CLI = "  N is a positive session count (default 3)"


def _require_model(cfg: Config, console: Console) -> "str | None":
    return server.require_model(cfg, echo=console.info, on_error=console.error)


def _cli_display(cfg: Config, console: Console, model: str,
                 workspace_root: "Path | None" = None):
    return console.act_display(
        context_limit=server.get_context_limit(model, cfg),
        context_reserve=cfg_int(cfg, "context_reserve"),
        workspace_root=(workspace_root or Path.cwd()).resolve(),
    )


def _reject_memory(console: Console, request) -> int:
    console.error(request.error)
    if request.detail:
        console.info(request.detail)
    return 1


def cmd_memory_mine(cfg: Config, count: int, console: Console) -> int:
    sessions = memory.list_sessions(limit=count)
    if not sessions:
        console.info("no sessions recorded yet")
        return 0
    model = _require_model(cfg, console)
    if model is None:
        return 1
    try:
        return mine_sessions(cfg, model, sessions, console, make_confirm_gate(console))
    except KeyboardInterrupt:
        console.hint("\n[interrupted]")
        return 1


def cmd_retro(cfg: Config, count: int, console: Console) -> int:
    console.hint(MSG_DEPRECATE_RETRO)
    console.hint("[memory mine]")
    return cmd_memory_mine(cfg, count, console)


def cmd_skills(console: Console, names_only: bool = False, *, repl: bool = False) -> int:
    names = skills.list_skills()
    if names_only:
        for name in names:
            print(name)
        return 0
    if not names:
        console.info("(no skills yet)")
        return 0
    for name in names:
        blurb = skills.skill_blurb(name)
        line = f"  /{name}"
        if blurb:
            line += f"  — {blurb}"
        path = skills.skill_path(name)
        if path and path.parent == skills.USER_SKILLS_DIR:
            line += "  (user)"
        console.info(line)
    if repl:
        console.hint("  create: /skills new <name> [brief]")
    else:
        console.hint("  run: lmloop skill <name> [task]   or in REPL: /name")
        console.hint("  create: lmloop skills new <name> [brief]")
    return 0


def cmd_skills_new(cfg: Config, name: str, brief: str, console: Console) -> int:
    """Generate a skill draft, show it, and save to ~/.lmloop/skills/ on confirm."""
    err = skills.validate_skill_name(name)
    if err:
        console.error(err)
        return 1
    existing = skills.skill_path(name)
    if existing is not None:
        console.warn(f"skill '{name}' already exists at {existing}")
        if not ask_yes_no("  overwrite? [y/N] "):
            console.info("cancelled")
            return 0

    model = _require_model(cfg, console)
    if model is None:
        return 1

    console.info(f"drafting skill '{name}'…")
    try:
        draft = agent.generate_skill_draft(cfg, model, name, brief)
    except server.ServerError as e:
        console.error(server.server_error_text(e))
        return 1
    except KeyboardInterrupt:
        console.hint("\n[interrupted — draft not saved]")
        return 1

    if not draft.strip():
        console.error("model returned an empty draft")
        return 1

    console.info("")
    console.info("── draft ─────────────────────────────────────────────")
    console.print_markdown(draft)
    console.info("──────────────────────────────────────────────────────")
    console.warn(f"Save to {skills.USER_SKILLS_DIR / (name + '.md')}?")
    if not ask_yes_no("  save skill? [y/N] "):
        console.info("cancelled — draft not saved")
        return 0

    try:
        path = skills.save_user_skill(name, draft)
    except ValueError as e:
        console.error(str(e))
        return 1
    console.info(f"saved {path}")
    console.hint(f"  try: lmloop skill {name}   or in REPL: /{name}")
    return 0


def cmd_config(cfg: Config, words: list, console: Console) -> int:
    if len(words) >= 2 and words[0] == "set":
        key, value = words[1], " ".join(words[2:])
        if key not in DEFAULTS:
            console.error(f"unknown key '{key}'. Keys: {', '.join(DEFAULTS)}")
            return 1
        default = DEFAULTS[key]
        coerced = coerce_config_value(key, value)
        if coerced is None:
            console.error(f"invalid value for {key}: expected {type(default).__name__}")
            return 1
        cfg[key] = coerced
        save_config(cfg)
        console.info(f"{key} = {cfg[key]}")
        return 0
    if len(words) >= 2 and words[0] == "get":
        key = words[1]
        if key not in DEFAULTS:
            console.error(f"unknown key '{key}'. Keys: {', '.join(DEFAULTS)}")
            return 1
        console.info(str(cfg.get(key, DEFAULTS[key])))
        return 0
    console.info(f"# {CONFIG_PATH}")
    for k in DEFAULTS:
        console.info(f"{k} = {cfg[k]}")
    return 0


def cmd_memory(cfg: Config, words: list, console: Console) -> int:
    request = parse_memory_words(
        words,
        mine_default=3,
        mine_usage="usage: lmloop memory mine [N]",
        mine_detail=_MINE_DETAIL_CLI,
    )
    if request.error:
        return _reject_memory(console, request)
    if request.hint:
        console.hint(request.hint)
    if request.verb == "mine":
        return cmd_memory_mine(cfg, request.mine_count or 3, console)
    if request.verb == "audit":
        console.hint("[memory audit · learn skill]")
        return cmd_skill_cli(cfg, ["learn", *request.rest], console)
    if request.verb == "reconcile":
        return _reconcile_cli(cfg, console)
    memory.render_memory_view(cfg, request, console)
    return 0


def _reconcile_cli(cfg: Config, console: Console) -> int:
    plan = knowledge_graph.prepare_reconcile(cfg)
    if plan.notice:
        console.info(plan.notice)
        return 0
    if plan.error:
        console.error(plan.error)
        return 1
    model = _require_model(cfg, console)
    if model is None:
        return 1
    result = loop_mod.isolated_act(
        cfg, model, plan.prompt,
        confirm_gate=make_confirm_gate(console),
        **_cli_display(cfg, console, model).for_isolated(),
        log_label="/memory reconcile",
    )
    if result is None:
        console.error(MSG_RECONCILE_INCOMPLETE)
        return 1
    return 0


def cmd_decisions(cfg: Config, words: list, console: Console) -> int:
    console.hint(MSG_DEPRECATE_DECISIONS)
    console.write_lines(memory.decision_list_lines(limit=30))
    return 0


def cmd_history(cfg: Config, words: list, console: Console) -> int:
    request = parse_count_words(
        words,
        default=HISTORY_DEFAULT_CLI,
        usage=count_usage("lmloop history"),
    )
    if request.error:
        console.error(request.error)
        return 1
    for path in memory.list_sessions(limit=request.count):
        console.info(path)
    return 0


def cmd_models(cfg: Config, words: list, console: Console) -> int:
    models = server.list_models(cfg["base_url"], cfg=cfg)
    console.info("\n".join(models) if models else f"(no server at {cfg['base_url']} or nothing loaded)")
    return 0


def cmd_mcp(cfg: Config, words: list, console: Console) -> int:
    from ..mcp.admin import run_mcp_words

    report = run_mcp_words(words, Path.cwd())
    if report.out:
        console.info("\n".join(report.out))
    for line in report.err:
        console.error(line)
    return report.code


def cmd_until_analyze(cfg: Config, words: list, console: Console) -> int:
    from ..run.run_artifacts import analyze_until_run, format_until_analyze

    as_json = False
    rest: list[str] = []
    for word in words:
        if word == "--json":
            as_json = True
        else:
            rest.append(word)
    run_key = rest[0] if rest else ""
    until_dir = loop_mod.until_dir()
    if run_key:
        candidate = until_dir / run_key
        if not candidate.suffix:
            candidate = until_dir / f"{run_key}.jsonl"
        path = candidate
    else:
        runs = loop_mod.all_until_runs()
        if not runs:
            console.error("no until runs to analyze")
            return 1
        path = runs[-1]
    try:
        metrics = analyze_until_run(path, cfg)
    except (OSError, FileNotFoundError) as exc:
        console.error(str(exc))
        return 1
    console.info(format_until_analyze(metrics, as_json=as_json))
    return 0


def _until_worktree_name(run_path: Path, goal: str) -> str:
    slug = "".join(c if c.isalnum() else "-" for c in (goal or "").lower())
    slug = "-".join(part for part in slug.split("-") if part)[:28] or "goal"
    stamp = "".join(c for c in run_path.stem if c.isalnum())[-8:] or "run"
    return f"until-{slug}-{stamp}"


def cmd_until_cli(cfg: Config, words: list, console: Console) -> int:
    if words and words[0] == "analyze":
        return cmd_until_analyze(cfg, words[1:], console)
    if not words:
        run = loop_mod.latest_open_until_run()
        if run is None:
            console.error(
                "usage: lmloop until [--check <cmd>] [--keep <cmd>] "
                "[--control off|budget|meta] [--worktree] "
                "[--deliver branch|pr|draft-pr|merge] <goal>"
            )
            console.info("  no open until-run to resume")
            return 1
        return _cli_run_until(cfg, console, run)
    parsed = loop_mod.parse_until_args(words)
    if parsed.err:
        console.error(parsed.err)
        return 1
    model = _require_model(cfg, console)
    if model is None:
        return 1
    hint = loop_mod.superseded_until_hint()
    control = parsed.control or cfg_str(cfg, "until_control")
    run = loop_mod.UntilRun.create(
        parsed.goal, checks=parsed.checks, keeps=parsed.keeps,
        until_control=control,
    )
    repo = Path.cwd().resolve()
    workspace_root = repo
    deliver_branch = ""
    if parsed.worktree or parsed.deliver:
        from ..company.worktree import WorktreeError, feature_worktree
        wt_name = _until_worktree_name(run.path, parsed.goal)
        try:
            workspace_root = feature_worktree(repo, wt_name, auto_exclude=True)
        except WorktreeError as exc:
            console.error(str(exc))
            return 1
        deliver_branch = f"lmloop/{wt_name}"
        console.hint(f"[worktree · {workspace_root} ({deliver_branch})]")
    console.hint(f"[until · {parsed.goal}]")
    if hint:
        console.hint(hint)
    return _cli_run_until(
        cfg, console, run, model=model,
        workspace_root=workspace_root,
        deliver=parsed.deliver,
        deliver_repo=repo if deliver_branch else None,
        deliver_branch=deliver_branch,
    )


def _cli_run_until(
    cfg: Config, console: Console, run: loop_mod.UntilRun,
    model: "str | None" = None,
    *,
    workspace_root: "Path | None" = None,
    deliver: str = "",
    deliver_repo: "Path | None" = None,
    deliver_branch: str = "",
) -> int:
    from ..core import status as status_mod
    from ..run.run_log import exit_code_for_outcome

    if model is None:
        model = _require_model(cfg, console)
        if model is None:
            return 1
    confirm_gate = make_confirm_gate(console)
    loop_mod.run_until(
        cfg, model, run=run,
        confirm_gate=confirm_gate,
        **_cli_display(cfg, console, model, workspace_root=workspace_root).for_isolated(),
        ask_gate=ask_until_gate,
        mine=make_session_miner(cfg, model, console, confirm_gate)
        if cfg_bool(cfg, "until_mine") else None,
    )
    loaded = loop_mod.UntilRun.load(run.path)
    outcome = loaded.outcome()
    if outcome == "pass" and deliver_repo is not None and workspace_root is not None:
        from ..company.worktree import commit_all, detect_base, land_branch
        title = f"lmloop: {(loaded.goal or 'until goal').strip()[:72]}"
        ok, commit_detail = commit_all(workspace_root, title)
        if not ok:
            console.error(f"commit failed: {commit_detail}")
            return 1
        if deliver:
            base = detect_base(deliver_repo)
            ok, detail = land_branch(
                deliver_repo, deliver,
                base=base, branch=deliver_branch,
                worktree_path=workspace_root,
                title=title,
                body=loaded.last_maker_handoff() or title,
            )
            if not ok:
                console.error(detail)
                return 1
            console.info(status_mod.msg_until_delivered(deliver, detail))
        else:
            console.hint(f"[worktree ready · {deliver_branch} at {workspace_root}]")
    if sys.stdin.isatty() and not deliver:
        return run_repl(cfg, console=console, until_run=loaded)
    if loaded.is_paused():
        console.hint("paused — run `lmloop until` with no goal to resume")
    return exit_code_for_outcome(outcome)


def cmd_flow_cli(cfg: Config, words: list, console: Console) -> int:
    from ..flow import workflow

    request = parse_flow_words(words, invocation="lmloop flow")
    if request.error:
        console.error(request.error)
        return 1
    stats = workflow.collect_flow_stats()
    console.info(workflow.render_flow(stats, cfg, request))
    return 0


def offer_proposed_graph(cfg: Config, model: str, name: str, console: Console) -> int:
    """Draft a graph, show the diff, and save only on an explicit ``y``."""
    try:
        draft = graph_mod.propose_graph_draft(
            cfg, model, name, echo_status=console.hint,
        )
    except graph_mod.GraphError as e:
        console.error(str(e))
        return 1
    if not draft:
        return 1
    console.info(graph_mod.diff_proposed_graph(name, draft))
    console.info("")
    console.info("--- proposed graph ---")
    console.info(draft)
    if not sys.stdin.isatty():
        console.hint("non-interactive — not saved")
        return 0
    if not ask_yes_no(f"Save to {graph_mod.USER_GRAPHS_DIR}/? [y/N] "):
        console.hint("not saved")
        return 0
    try:
        path = graph_mod.save_proposed_graph(name, draft)
    except graph_mod.GraphError as e:
        console.error(str(e))
        return 1
    console.info(f"saved {path}")
    return 0


def _plan_host(cfg: Config, console: Console, model: str):
    from ..company.worktree import WorktreeError, plan_workspace_git
    from ..run.plan_runner import PlanError, PlanHost, default_run_check

    repo = Path.cwd().resolve()
    try:
        git_facts = plan_workspace_git(repo)
    except WorktreeError as exc:
        raise PlanError(str(exc)) from exc
    return PlanHost(
        cfg=cfg,
        model=model,
        workspace=repo,
        echo=console.info,
        error=console.error,
        ask=ask_yes_no,
        isatty=sys.stdin.isatty(),
        run_check=default_run_check,
        **git_facts,
    )


def cmd_plan_cli(cfg: Config, words: list, console: Console) -> int:
    from ..core.commands import parse_plan_words
    from ..run.plan_runner import PlanError, serve_plan

    request = parse_plan_words(words)
    if request.error:
        console.error(request.error)
        return 2
    model = ""
    if request.action == "run":
        model = _require_model(cfg, console)
        if model is None:
            return 1
    try:
        host = _plan_host(cfg, console, model or str(cfg.get("model") or ""))
        return serve_plan(request, host)
    except PlanError as exc:
        console.error(str(exc))
        return 2


def cmd_graph_cli(cfg: Config, words: list, console: Console) -> int:
    request = parse_graph_words(
        words,
        run_usage="usage: lmloop graph <name>",
        propose_usage="usage: lmloop graph propose <name>",
    )
    if request.error:
        console.error(request.error)
        return 1
    if request.action == "propose":
        model = _require_model(cfg, console)
        if model is None:
            return 1
        return offer_proposed_graph(cfg, model, request.name, console)
    if request.action == "resume":
        run = graph_mod.latest_open_graph_run()
        if run is None:
            console.error("usage: lmloop graph <name>")
            console.info("  no open graph-run to resume")
            known = ", ".join(graph_mod.list_graphs()) or "(none)"
            console.info(f"  graphs: {known}")
            return 1
        try:
            defn = graph_mod.load_graph(run.name)
        except graph_mod.GraphError as e:
            console.error(str(e))
            return 1
        return _cli_run_graph(cfg, console, run, defn)
    name = request.name
    try:
        defn = graph_mod.load_graph(name)
    except graph_mod.GraphError as e:
        console.error(str(e))
        return 1
    model = _require_model(cfg, console)
    if model is None:
        return 1
    hint = graph_mod.superseded_graph_hint()
    run = graph_mod.GraphRun.create(name)
    console.hint(f"[graph · {name}]")
    if hint:
        console.hint(hint)
    return _cli_run_graph(cfg, console, run, defn, model=model)


def _cli_run_graph(cfg: Config, console: Console, run: graph_mod.GraphRun,
                   defn: graph_mod.GraphDef, model: "str | None" = None) -> int:
    if model is None:
        model = _require_model(cfg, console)
        if model is None:
            return 1
    confirm_gate = make_confirm_gate(console)
    graph_mod.run_graph(
        cfg, model, run=run, defn=defn,
        confirm_gate=confirm_gate,
        **_cli_display(cfg, console, model).for_isolated(),
        ask_gate=ask_until_gate,
        mine=make_session_miner(cfg, model, console, confirm_gate)
        if cfg_bool(cfg, "graph_mine") else None,
    )
    loaded = graph_mod.GraphRun.load(run.path)
    if sys.stdin.isatty():
        return run_repl(cfg, console=console, graph_run=loaded)
    if loaded.is_paused():
        console.hint("paused — run `lmloop graph` with no name to resume")
    from ..run.run_log import exit_code_for_outcome
    return exit_code_for_outcome(loaded.outcome())


def cmd_retro_cli(cfg: Config, words: list, console: Console) -> int:
    request = parse_memory_words(
        ["mine", *words],
        mine_default=3,
        mine_usage="usage: lmloop retro [N]",
        mine_detail=_MINE_DETAIL_CLI,
    )
    if request.error:
        console.hint(MSG_DEPRECATE_RETRO)
        return _reject_memory(console, request)
    return cmd_retro(cfg, request.mine_count or 3, console)


def cmd_skills_cli(cfg: Config, words: list, console: Console) -> int:
    if words and words[0] == "new":
        if len(words) < 2:
            console.error("usage: lmloop skills new <name> [brief…]")
            return 1
        return cmd_skills_new(cfg, words[1], " ".join(words[2:]), console)
    names_only = bool(words) and words[0] in ("names", "--names")
    return cmd_skills(console, names_only=names_only)


def cmd_skill_cli(cfg: Config, words: list, console: Console) -> int:
    if not words:
        console.error("usage: lmloop skill <name> [task]")
        console.info(f"  skills: {', '.join(skills.list_skills()) or '(none)'}")
        return 1
    name = words[0]
    try:
        skills.load_skill(name, public_only=True)
    except FileNotFoundError as e:
        console.error(str(e))
        return 1
    task = " ".join(words[1:]) or None
    return run_repl(cfg, console=console, skill=name, first_task=task)


def cmd_eval_cli(cfg: Config, words: list, console: Console) -> int:
    from ..harness import contracts, evals, traces

    request = parse_eval_words(words, invocation="lmloop eval")
    if request.error:
        console.error(request.error)
        return 1
    if request.mode == "abstention":
        payload = evals.abstention_report()
        if request.as_json:
            console.info(json.dumps(payload, indent=2))
            return 0
        train = evals.load_abstention_pairs(split="train")
        validation = evals.load_abstention_pairs(split="validation")
        console.info(evals.format_abstention(train, validation))
        return 0
    if request.mode == "gate":
        report = contracts.run_gate(request.gate)
        if request.as_json:
            console.info(json.dumps(report.to_dict(), indent=2))
        else:
            console.info(contracts.format_gate(report))
        return 0 if report.ok else 1
    if request.mode == "harness-report":
        from ..harness import harness_report
        from ..core.config import load_config
        from pathlib import Path as PathLib

        run_path = request.harness_run.strip()
        if run_path:
            path = PathLib(run_path)
        else:
            path = harness_report.latest_run_path()
        if path is None or not path.is_file():
            console.error("no until/graph run log found — pass --run PATH")
            return 1
        out = harness_report.write_harness_execution_report(path, cfg=load_config())
        payload = harness_report.build_harness_execution_report(path, cfg=load_config())
        if request.as_json:
            console.info(json.dumps(payload, indent=2))
        else:
            console.info(harness_report.format_harness_report(payload))
            console.info(f"  wrote: {out}")
        return 0
    if request.mode == "drain":
        report = traces.drain()
        if request.as_json:
            console.info(json.dumps(report, indent=2))
        else:
            console.info(traces.format_drain(report))
        return 1 if report["failed"] else 0
    if request.mode == "inbox":
        rows = traces.read_inbox()
        if request.as_json:
            console.info(json.dumps(rows, indent=2))
        else:
            console.info(traces.format_inbox(rows))
        return 0
    if request.mode == "design":
        stats = evals.load_stats()
        gaps = evals.find_gaps(stats)
        console.info(evals.design_doc_skeleton(gaps))
        return 0
    from ..flow.workflow import collect_flow_stats
    stats = evals.load_stats()
    gaps = evals.find_gaps(stats)
    flow = collect_flow_stats()
    payload = evals.report_dict(stats, gaps)
    payload["flow"] = flow.to_dict()
    evals.write_last_report(payload)
    if request.mode == "json":
        console.info(json.dumps(payload, indent=2))
        return 0
    console.info(evals.format_report(stats, gaps, flow=flow, cfg=cfg))
    return 0


def cmd_company(cfg: Config, words: list, console: Console) -> int:
    from ..company.manifest import MANIFEST_REL, ManifestError, allowlist_errors, load_manifest
    from ..company.allowlist import effective_allowlist
    from ..company.orchestrator import CompanyError, read_company_goal, run_company
    from ..company.worker import spawn_worker

    verb = words[0] if words else ""
    if verb in ("", "manifest"):
        path = Path(words[1]) if len(words) > 1 and verb == "manifest" else Path.cwd() / MANIFEST_REL
        try:
            manifest = load_manifest(path)
        except ManifestError as exc:
            console.error(str(exc))
            return 1
        errors = allowlist_errors(manifest, set(effective_allowlist(cfg)))
        if errors:
            for line in errors:
                console.error(line)
            return 1
        console.info(f"manifest {manifest.sha[:12]} graph {manifest.graph} roles {len(manifest.roles)}")
        return 0
    if verb != "run":
        console.error("usage: lmloop company run --goal TEXT [--campaign ID]")
        return 1
    goal, campaign = read_company_goal(words[1:])
    if not goal:
        console.error("company run needs --goal TEXT")
        return 1
    try:
        result = run_company(
            cfg, repo=Path.cwd(), goal=goal, sandbox_ready=sandbox_ready(),
            launcher=spawn_worker, campaign_id=campaign,
        )
    except CompanyError as exc:
        console.error(str(exc))
        return 1
    console.info(f"company {result.status} {result.run_path}")
    return 0 if result.status == "pass" else 1


def cmd_worker(cfg: Config, words: list, console: Console) -> int:
    from ..company.worker import main_worker

    if words and words[0] not in ("run",):
        console.error("usage: lmloop worker run")
        return 1
    return main_worker(cfg)


def cmd_campaign(cfg: Config, words: list, console: Console) -> int:
    from ..host import campaign as campaign_mod

    verb = words[0] if words else "status"
    try:
        if verb == "start":
            tail = words[1:]
            if "--goal" in tail:
                idx = tail.index("--goal")
                goal = tail[idx + 1] if idx + 1 < len(tail) else ""
            else:
                goal = " ".join(tail)
            meta = campaign_mod.start(goal, company="--company" in tail, workspace=Path.cwd())
            console.info(f"campaign {meta['id']} open")
            return 0
        if verb == "resume":
            cid = words[1] if len(words) > 1 else ""
            report = campaign_mod.prepare_resume(cfg, cid, workspace=Path.cwd())
            console.info(report.get("message") or report.get("status"))
            return 0 if report.get("ok") else 1
        if verb == "status":
            cid = words[1] if len(words) > 1 else (campaign_mod.latest_open() or "")
            console.info(campaign_mod.status_text(cid))
            return 0
        if verb == "board":
            cid = words[1] if len(words) > 1 else (campaign_mod.latest_open() or "")
            console.info(campaign_mod.board_text(cid))
            return 0
        if verb == "extend":
            cid = words[1] if len(words) > 1 else (campaign_mod.latest_open() or "")
            meta = campaign_mod.extend(cid, cfg)
            console.info(f"extended through {meta.get('extended_through')}")
            return 0
    except campaign_mod.CampaignError as exc:
        console.error(str(exc))
        return 1
    console.error("usage: lmloop campaign start --goal TEXT | resume | status | board | extend")
    return 1


def cmd_spirit(cfg: Config, words: list, console: Console) -> int:
    from ..spirit import SpiritError, apply_distill, log_text, review_text

    verb = words[0] if words else "log"
    try:
        if verb == "log":
            console.info(log_text())
            return 0
        if verb == "review":
            console.info(review_text())
            return 0
        if verb == "distill":
            if "--patch" not in words:
                console.error("usage: lmloop spirit distill --patch file.json")
                return 1
            path = Path(words[words.index("--patch") + 1])
            patch = json.loads(path.read_text())
            result = apply_distill(patch, cfg)
            console.info(f"distill thoughts {len(result['thoughts'])} self {result['self']}")
            return 0
    except (SpiritError, json.JSONDecodeError, OSError, IndexError) as exc:
        console.error(str(exc))
        return 1
    console.error("usage: lmloop spirit log | review | distill --patch file.json")
    return 1


def cli_handlers() -> dict:
    """Stem -> handler(cfg, remaining_words, console). Keys match CommandMeta."""
    handlers = {
        "config": cmd_config,
        "memory": cmd_memory,
        "until": cmd_until_cli,
        "plan": cmd_plan_cli,
        "graph": cmd_graph_cli,
        "flow": cmd_flow_cli,
        "decisions": cmd_decisions,
        "history": cmd_history,
        "models": cmd_models,
        "retro": cmd_retro_cli,
        "skills": cmd_skills_cli,
        "skill": cmd_skill_cli,
        "completion": cmd_completion_cli,
        "eval": cmd_eval_cli,
        "sandbox": cmd_sandbox,
        "company": cmd_company,
        "worker": cmd_worker,
        "campaign": cmd_campaign,
        "spirit": cmd_spirit,
        "mcp": cmd_mcp,
    }
    names = cli_subcommand_names()
    if set(handlers) != set(names):
        missing = sorted(set(names) - set(handlers))
        extra = sorted(set(handlers) - set(names))
        raise RuntimeError(f"cli handlers drifted: missing {missing} extra {extra}")
    return handlers


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="lmloop",
        description=__doc__,
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--model", help="override model for this run")
    parser.add_argument(
        "--docker", action="store_true",
        help="run shell commands inside an ephemeral container (removed on exit)",
    )
    parser.add_argument(
        "--docker-persist", action="store_true",
        help="reattach a long-lived sandbox container (implies --docker)",
    )
    parser.add_argument(
        "--docker-image", default="",
        help="one-run image override; must contain @sha256:",
    )
    parser.add_argument(
        "--company", action="store_true",
        help="with --docker, run the rest of the line as a company goal",
    )
    parser.add_argument("cmd", nargs="?", default="", help="task / subcommand")
    # REMAINDER keeps flags like until --check from being eaten as argparse options.
    parser.add_argument("args", nargs=argparse.REMAINDER, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    cfg = load_config()
    if args.model:
        cfg["model"] = args.model
    console = Console(cfg_bool(cfg, "color"))
    code = activate_sandbox(cfg, args, console)
    if code:
        return code

    words = ([args.cmd] if args.cmd else []) + list(args.args)
    sub = words[0] if words else ""
    handlers = cli_handlers()
    if args.company and sub not in ("company", "worker", "campaign"):
        if sub in handlers:
            console.error("--company is only valid with a goal or company run")
            return 2
        goal = " ".join(words).strip()
        if not goal:
            console.error("usage: lmloop --docker --company --goal is required")
            return 2
        usage.record("cli.command", command="company")
        return cmd_company(cfg, ["run", "--goal", goal], console)
    if sub in handlers:
        usage.record("cli.command", command=sub)
        return handlers[sub](cfg, words[1:], console)
    if sub in cli_subcommand_names():
        console.error(f"internal error: no handler for '{sub}'")
        return 1

    task = " ".join(words) if words else None
    usage.record("cli.repl", has_task=bool(task))
    return run_repl(cfg, console=console, skill=None, first_task=task)


if __name__ == "__main__":
    raise SystemExit(main())
