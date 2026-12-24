"""Tests for the until goal loop: parse, check, eval, runner, persist."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from lmloop.core.config import CHECK_OUTPUT_LIMIT
from lmloop.model.server import ServerError
from lmloop.loop import (
    UntilRun,
    check_status_from_output,
    clip_check_output,
    parse_eval_status,
    parse_until_arg_line,
    parse_until_args,
    run_until,
    superseded_until_hint,
)


def _cfg(**kwargs) -> dict:
    out = {
        "until_max_steps": 12,
        "until_mine": False,
        "confirm_shell": False,
        "shell_timeout_s": 5,
        "context_reserve": 2048,
    }
    out.update(kwargs)
    return out


class ParseUntilTests(unittest.TestCase):
    def test_goal_only(self):
        parsed = parse_until_args(["make", "tests", "pass"])
        self.assertIsNone(parsed.err)
        self.assertEqual(parsed.goal, "make tests pass")
        self.assertEqual(parsed.checks, ())
        self.assertEqual(parsed.keeps, ())

    def test_check_flag(self):
        parsed = parse_until_args(["--check", "pytest -q", "green"])
        self.assertIsNone(parsed.err)
        self.assertEqual(parsed.goal, "green")
        self.assertEqual(parsed.check_cmd, "pytest -q")
        self.assertEqual(parsed.checks, ("pytest -q",))

    def test_repeated_check_and_keep(self):
        parsed = parse_until_args([
            "--check", "pytest -q", "--keep", "ruff check .",
            "--check", "mypy", "ship", "it",
        ])
        self.assertIsNone(parsed.err)
        self.assertEqual(parsed.checks, ("pytest -q", "mypy"))
        self.assertEqual(parsed.keeps, ("ruff check .",))
        self.assertEqual(parsed.goal, "ship it")

    def test_missing_command_fails_closed(self):
        parsed = parse_until_args(["--check"])
        self.assertIsNotNone(parsed.err)
        parsed = parse_until_args(["--keep", "--check", "true", "goal"])
        self.assertIsNotNone(parsed.err)

    def test_missing_goal(self):
        parsed = parse_until_args(["--check", "true"])
        self.assertIsNotNone(parsed.err)
        self.assertEqual(parsed.goal, "")

    def test_shlex_quoted_check(self):
        parsed = parse_until_arg_line("--check 'pytest -q' --keep 'ruff check .' ship it")
        self.assertIsNone(parsed.err)
        self.assertEqual(parsed.checks, ("pytest -q",))
        self.assertEqual(parsed.keeps, ("ruff check .",))
        self.assertEqual(parsed.goal, "ship it")


class EvalStatusTests(unittest.TestCase):
    def test_last_line_pass(self):
        self.assertEqual(parse_eval_status("looks good\nSTATUS: pass"), "pass")

    def test_fail_and_blocked(self):
        self.assertEqual(parse_eval_status("STATUS: fail"), "fail")
        self.assertEqual(parse_eval_status("STATUS: blocked"), "blocked")

    def test_missing_token_is_blocked(self):
        self.assertEqual(parse_eval_status("I think it's done."), "blocked")

    def test_unknown_token_is_blocked(self):
        self.assertEqual(parse_eval_status("STATUS: maybe"), "blocked")

    def test_empty_is_blocked(self):
        self.assertEqual(parse_eval_status(""), "blocked")


class CheckStatusTests(unittest.TestCase):
    def test_exit_zero_is_pass(self):
        self.assertEqual(check_status_from_output("ok\n[exit code: 0]"), "pass")

    def test_nonzero_is_fail(self):
        self.assertEqual(check_status_from_output("[exit code: 1]"), "fail")

    def test_denied_is_blocked(self):
        self.assertEqual(
            check_status_from_output("DENIED: the user declined to run this"),
            "blocked",
        )

    def test_spawn_error_is_blocked(self):
        self.assertEqual(check_status_from_output("ERROR: boom"), "blocked")
        self.assertEqual(
            check_status_from_output(
                "ERROR: [Errno 2] No such file or directory: 'pytest'"
            ),
            "blocked",
        )

    def test_exit_126_127_are_blocked(self):
        self.assertEqual(check_status_from_output("[exit code: 126]"), "blocked")
        self.assertEqual(check_status_from_output("[exit code: 127]"), "blocked")

    def test_clip_marks_truncation(self):
        body = "x" * 2500 + "\n[exit code: 1]"
        out = clip_check_output(body, limit=2000)
        self.assertIn("[truncated", out)
        self.assertIn(str(len(body)), out)
        self.assertLess(len(out), len(body) + 80)
        self.assertEqual(check_status_from_output(body), "fail")
        clipped = clip_check_output(body, cfg={CHECK_OUTPUT_LIMIT: 100})
        self.assertIn("[truncated", clipped)
        self.assertLess(len(clipped), 180)
        self.assertEqual(clip_check_output("x" * 50, cfg={CHECK_OUTPUT_LIMIT: 0}), "x" * 50)


class UntilRunGraphTests(unittest.TestCase):
    def test_next_role_maker_then_eval(self):
        with tempfile.TemporaryDirectory() as d:
            with patch("lmloop.loop.project_dir", return_value=Path(d)):
                run = UntilRun.create("g")
                self.assertEqual(run.next_role(do_mine=False), "maker")
                run.append("maker", "next", handoff="did a bit")
                self.assertEqual(run.next_role(do_mine=False), "eval")

    def test_check_fail_goes_to_maker(self):
        with tempfile.TemporaryDirectory() as d:
            with patch("lmloop.loop.project_dir", return_value=Path(d)):
                run = UntilRun.create("g", check_cmd="false")
                run.append("maker", "next")
                self.assertEqual(run.next_role(do_mine=False), "check")
                run.append("check", "fail")
                self.assertEqual(run.next_role(do_mine=False), "maker")

    def test_check_blocked_goes_to_gate(self):
        with tempfile.TemporaryDirectory() as d:
            with patch("lmloop.loop.project_dir", return_value=Path(d)):
                run = UntilRun.create("g", check_cmd="sudo rm")
                run.append("maker", "next")
                run.append("check", "blocked")
                self.assertEqual(run.next_role(do_mine=False), "gate")

    def test_eval_pass_without_mine_is_done(self):
        with tempfile.TemporaryDirectory() as d:
            with patch("lmloop.loop.project_dir", return_value=Path(d)):
                run = UntilRun.create("g")
                run.append("eval", "pass")
                self.assertIsNone(run.next_role(do_mine=False))

    def test_gate_no_is_done(self):
        with tempfile.TemporaryDirectory() as d:
            with patch("lmloop.loop.project_dir", return_value=Path(d)):
                run = UntilRun.create("g")
                run.append("eval", "blocked")
                self.assertEqual(run.next_role(do_mine=False), "gate")
                run.append("gate", "no")
                self.assertTrue(run.is_done())
                self.assertIsNone(run.next_role(do_mine=False))

    def test_load_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            with patch("lmloop.loop.project_dir", return_value=Path(d)):
                run = UntilRun.create("ship", check_cmd="pytest")
                run.append("maker", "next", handoff="wip")
                loaded = UntilRun.load(run.path)
                self.assertEqual(loaded.goal, "ship")
                self.assertEqual(loaded.check_cmd, "pytest")
                self.assertEqual(loaded.last_handoff(), "wip")
                self.assertFalse(loaded.is_done())
                self.assertFalse(loaded.is_paused())

    def test_superseded_hint_when_open_run_exists(self):
        with tempfile.TemporaryDirectory() as d:
            with patch("lmloop.loop.project_dir", return_value=Path(d)):
                self.assertIsNone(superseded_until_hint())
                UntilRun.create("first")
                hint = superseded_until_hint()
                self.assertIsNotNone(hint)
                self.assertIn("still open", hint)


class UntilRunnerTests(unittest.TestCase):
    def _run(self, root: Path, cfg, fake_act, **kwargs):
        echo_status = kwargs.pop("echo_status", lambda *_a, **_k: None)
        propose = kwargs.pop("propose_checks", ())
        with patch("lmloop.loop.project_dir", return_value=root), \
             patch("lmloop.memory.project_dir", return_value=root), \
             patch("lmloop.loop.agent.act", side_effect=fake_act), \
             patch("lmloop.loop.skills.system_prompt", return_value="sys"), \
             patch("lmloop.loop._model_propose_checks", return_value=propose):
            run = UntilRun.create(
                kwargs.pop("goal", "make it work"),
                check_cmd=kwargs.pop("check_cmd", None),
                checks=kwargs.pop("checks", None),
                keeps=kwargs.pop("keeps", None),
            )
            return run_until(
                cfg, "m", run=run, echo=lambda *_a, **_k: None,
                echo_status=echo_status,
                workspace_root=root,
                **kwargs,
            )

    def test_act_eval_until_pass(self):
        evals = {"n": 0}

        def fake_act(cfg, model, messages, **kwargs):
            text = messages[-1]["content"]
            if "independent checker" in text:
                evals["n"] += 1
                status = "pass" if evals["n"] >= 2 else "fail"
                messages.append({
                    "role": "assistant",
                    "content": f"checked\nSTATUS: {status}",
                })
            else:
                messages.append({"role": "assistant", "content": "worked"})
            return messages

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            run = self._run(root, _cfg(), fake_act)
            self.assertTrue(run.is_done())
            roles = [
                e.get("role") for e in run.events
                if e.get("role") not in ("meta", "plan", "baseline")
            ]
            self.assertEqual(roles[:4], ["maker", "eval", "maker", "eval"])
            self.assertIn("done", roles)
            self.assertEqual(evals["n"], 2)

    def test_eval_uses_fresh_thread(self):
        seen = []
        users = []

        def fake_act(cfg, model, messages, **kwargs):
            seen.append([m.get("role") for m in messages])
            users.append(messages[-1]["content"])
            text = messages[-1]["content"]
            if "independent checker" in text:
                messages.append({
                    "role": "assistant",
                    "content": "ok\nSTATUS: pass",
                })
            else:
                messages.append({"role": "assistant", "content": "worked"})
            return messages

        with tempfile.TemporaryDirectory() as d:
            self._run(Path(d), _cfg(), fake_act)
        self.assertGreaterEqual(len(seen), 2)
        self.assertEqual(seen[0], ["system", "user"])
        self.assertEqual(seen[1], ["system", "user"])
        self.assertTrue(any("independent checker" in t for t in users))
        self.assertTrue(any("Do the next checkable increment" in t for t in users))

    def test_missing_status_token_is_blocked(self):
        def no_status(cfg, model, messages, **kwargs):
            messages.append({"role": "assistant", "content": "looks fine to me"})
            return messages

        with tempfile.TemporaryDirectory() as d:
            run = self._run(
                Path(d), _cfg(), no_status, ask_gate=lambda _p: False,
            )
        evals = [e for e in run.events if e.get("role") == "eval"]
        self.assertEqual(evals[0]["status"], "blocked")
        self.assertTrue(run.is_done())
        self.assertFalse(any(
            e.get("role") == "eval" and e.get("status") == "pass"
            for e in run.events
        ))

    def test_check_fail_never_calls_eval(self):
        users = []

        def fake_act(cfg, model, messages, **kwargs):
            users.append(messages[-1]["content"])
            messages.append({
                "role": "assistant",
                "content": "maker did the work on foo.py",
            })
            return messages

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            with patch("lmloop.loop.run_shell", return_value="fail\n[exit code: 1]"):
                run = self._run(
                    root, _cfg(until_max_steps=2), fake_act, check_cmd="false",
                )
        self.assertFalse(any("independent checker" in t for t in users))
        roles = [e.get("role") for e in run.events]
        self.assertNotIn("eval", roles)
        self.assertGreaterEqual(roles.count("maker"), 2)
        self.assertTrue(run.is_paused() or roles.count("maker") >= 2)

    def test_eval_uses_readonly_tools(self):
        seen = []

        def fake_act(cfg, model, messages, **kwargs):
            seen.append(bool(kwargs.get("readonly")))
            text = messages[-1]["content"]
            if "independent checker" in text:
                messages.append({
                    "role": "assistant",
                    "content": "ok\nSTATUS: pass",
                })
            else:
                messages.append({"role": "assistant", "content": "worked"})
            return messages

        with tempfile.TemporaryDirectory() as d:
            self._run(Path(d), _cfg(), fake_act)
        self.assertEqual(seen, [False, True])

    def test_eval_uses_eval_max_rounds(self):
        seen = []

        def fake_act(cfg, model, messages, **kwargs):
            seen.append(kwargs.get("max_rounds"))
            text = messages[-1]["content"]
            if "independent checker" in text:
                messages.append({
                    "role": "assistant",
                    "content": "ok\nSTATUS: pass",
                })
            else:
                messages.append({"role": "assistant", "content": "worked"})
            return messages

        with tempfile.TemporaryDirectory() as d:
            self._run(Path(d), _cfg(eval_max_rounds=5), fake_act)
        self.assertEqual(seen, [None, 5])

    def test_until_freezes_clock_across_maker_and_eval(self):
        clocks = []

        def fake_prompt(cfg, workspace_root=None, clock_now=None, memory_block=None):
            clocks.append(clock_now)
            return "sys"

        def fake_act(cfg, model, messages, **kwargs):
            text = messages[-1]["content"]
            if "independent checker" in text:
                messages.append({
                    "role": "assistant",
                    "content": "ok\nSTATUS: pass",
                })
            else:
                messages.append({"role": "assistant", "content": "worked"})
            return messages

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            echo_status = lambda *_a, **_k: None
            with patch("lmloop.loop.project_dir", return_value=root), \
                 patch("lmloop.memory.project_dir", return_value=root), \
                 patch("lmloop.loop.agent.act", side_effect=fake_act), \
                 patch("lmloop.loop.skills.system_prompt", side_effect=fake_prompt), \
                 patch("lmloop.loop._model_propose_checks", return_value=()):
                run = UntilRun.create("make it work")
                run_until(
                    _cfg(), "m", run=run, echo=lambda *_a, **_k: None,
                    echo_status=echo_status, workspace_root=root,
                )
        self.assertEqual(len(clocks), 2)
        self.assertIsNotNone(clocks[0])
        self.assertIs(clocks[0], clocks[1])

    def test_check_denied_goes_to_gate(self):
        def fake_act(cfg, model, messages, **kwargs):
            messages.append({"role": "assistant", "content": "worked"})
            return messages

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            with patch(
                "lmloop.loop.run_shell",
                return_value="DENIED: the user declined to run this",
            ):
                run = self._run(
                    root, _cfg(), fake_act, check_cmd="sudo rm",
                    ask_gate=lambda _p: False,
                )
        roles = [e.get("role") for e in run.events]
        self.assertIn("baseline", roles)
        self.assertNotIn("eval", roles)
        self.assertIn("gate", roles)
        self.assertTrue(run.is_done())

    def test_check_never_calls_act_on_pass(self):
        acts = {"n": 0}

        def fake_act(cfg, model, messages, **kwargs):
            acts["n"] += 1
            messages.append({"role": "assistant", "content": "worked"})
            return messages

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            with patch("lmloop.loop.run_shell", return_value="ok\n[exit code: 0]") as shell:
                run = self._run(
                    root, _cfg(until_baseline="off"), fake_act, check_cmd="true",
                )
            shell.assert_called_once()
            self.assertEqual(acts["n"], 1)
            self.assertTrue(run.is_done())
            roles = [e.get("role") for e in run.events]
            self.assertIn("check", roles)
            self.assertNotIn("eval", roles)

    def test_max_steps_pauses_and_continue_resumes(self):
        def always_fail(cfg, model, messages, **kwargs):
            if "independent checker" in messages[-1]["content"]:
                messages.append({"role": "assistant", "content": "STATUS: fail"})
            else:
                messages.append({"role": "assistant", "content": "worked"})
            return messages

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            run = self._run(root, _cfg(until_max_steps=1), always_fail)
            self.assertTrue(run.is_paused())
            self.assertFalse(run.is_done())
            with patch("lmloop.loop.project_dir", return_value=root), \
                 patch("lmloop.memory.project_dir", return_value=root), \
                 patch("lmloop.loop.agent.act", side_effect=always_fail), \
                 patch("lmloop.loop.skills.system_prompt", return_value="sys"):
                loaded = UntilRun.load(run.path)
                run_until(
                    _cfg(until_max_steps=1), "m", run=loaded,
                    echo=lambda *_a, **_k: None,
                    echo_status=lambda *_a, **_k: None,
                    workspace_root=root,
                )
            loaded = UntilRun.load(run.path)
            makers = [e for e in loaded.events if e.get("role") == "maker"]
            self.assertEqual(len(makers), 2)

    def test_gate_no_stops_without_another_maker(self):
        def blocked(cfg, model, messages, **kwargs):
            if "independent checker" in messages[-1]["content"]:
                messages.append({"role": "assistant", "content": "STATUS: blocked"})
            else:
                messages.append({"role": "assistant", "content": "worked"})
            return messages

        with tempfile.TemporaryDirectory() as d:
            run = self._run(
                Path(d), _cfg(), blocked, ask_gate=lambda _p: False,
            )
            self.assertTrue(run.is_done())
            makers = [e for e in run.events if e.get("role") == "maker"]
            self.assertEqual(len(makers), 1)
            gates = [e for e in run.events if e.get("role") == "gate"]
            self.assertEqual(gates[-1]["status"], "no")

    def test_pass_with_mine_invokes_callback(self):
        mined = {"n": 0}

        def fake_act(cfg, model, messages, **kwargs):
            if "independent checker" in messages[-1]["content"]:
                messages.append({"role": "assistant", "content": "STATUS: pass"})
            else:
                messages.append({"role": "assistant", "content": "worked"})
            return messages

        def mine(paths):
            mined["n"] += 1

        with tempfile.TemporaryDirectory() as d:
            run = self._run(
                Path(d), _cfg(until_mine=True), fake_act, mine=mine,
            )
            self.assertEqual(mined["n"], 1)
            self.assertTrue(run.is_done())
            self.assertTrue(any(e.get("role") == "mine" for e in run.events))

    def test_keyboard_interrupt_pauses(self):
        def boom(cfg, model, messages, **kwargs):
            raise KeyboardInterrupt

        with tempfile.TemporaryDirectory() as d:
            run = self._run(Path(d), _cfg(), boom)
            self.assertTrue(run.is_paused())
            self.assertFalse(run.is_done())

    def test_max_steps_status_mentions_cap(self):
        statuses = []

        def always_fail(cfg, model, messages, **kwargs):
            if "independent checker" in messages[-1]["content"]:
                messages.append({"role": "assistant", "content": "STATUS: fail"})
            else:
                messages.append({"role": "assistant", "content": "worked"})
            return messages

        with tempfile.TemporaryDirectory() as d:
            self._run(
                Path(d), _cfg(until_max_steps=1), always_fail,
                echo_status=statuses.append,
            )
        self.assertTrue(any("until_max_steps" in s for s in statuses))

    def test_interrupt_status_does_not_claim_max_steps(self):
        statuses = []

        def boom(cfg, model, messages, **kwargs):
            raise KeyboardInterrupt

        with tempfile.TemporaryDirectory() as d:
            self._run(Path(d), _cfg(), boom, echo_status=statuses.append)
        joined = "\n".join(statuses)
        self.assertIn("paused", joined)
        self.assertNotIn("until_max_steps", joined)

    def test_server_error_pauses(self):
        def boom(cfg, model, messages, **kwargs):
            raise ServerError("down")

        with tempfile.TemporaryDirectory() as d:
            run = self._run(Path(d), _cfg(), boom)
            self.assertTrue(run.is_paused())
            self.assertFalse(run.is_done())

    def test_gate_interrupt_pauses_not_done(self):
        def blocked(cfg, model, messages, **kwargs):
            if "independent checker" in messages[-1]["content"]:
                messages.append({"role": "assistant", "content": "STATUS: blocked"})
            else:
                messages.append({"role": "assistant", "content": "worked"})
            return messages

        def raise_ki(_p):
            raise KeyboardInterrupt

        with tempfile.TemporaryDirectory() as d:
            run = self._run(
                Path(d), _cfg(), blocked, ask_gate=raise_ki,
            )
            self.assertTrue(run.is_paused())
            self.assertFalse(run.is_done())
            self.assertFalse(any(e.get("role") == "gate" for e in run.events))

    def test_check_handoff_truncation_is_marked(self):
        def fake_act(cfg, model, messages, **kwargs):
            messages.append({"role": "assistant", "content": "worked"})
            return messages

        big = ("x" * 2500) + "\n[exit code: 0]"
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            with patch("lmloop.loop.run_shell", return_value=big):
                run = self._run(
                    root, _cfg(until_baseline="off"), fake_act, check_cmd="true",
                )
            checks = [e for e in run.events if e.get("role") == "check"]
            self.assertTrue(checks)
            self.assertIn("[truncated", checks[0]["handoff"])
            self.assertTrue(run.is_done())

    def test_fail_then_pass_proves_without_eval(self):
        outputs = iter(["[exit code: 1]", "ok\n[exit code: 0]"])

        def fake_act(cfg, model, messages, **kwargs):
            messages.append({"role": "assistant", "content": "worked"})
            return messages

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            with patch("lmloop.loop.run_shell", side_effect=lambda *_a, **_k: next(outputs)):
                run = self._run(
                    root, _cfg(), fake_act, check_cmd="pytest -q",
                    interactive=False,
                )
        roles = [e.get("role") for e in run.events]
        self.assertIn("baseline", roles)
        self.assertNotIn("eval", roles)
        self.assertTrue(run.is_done())
        self.assertEqual(
            [e.get("status") for e in run.events if e.get("role") == "check"],
            ["pass"],
        )

    def test_already_passing_check_also_asks_eval(self):
        def fake_act(cfg, model, messages, **kwargs):
            text = messages[-1]["content"]
            if "independent checker" in text:
                messages.append({"role": "assistant", "content": "ok\nSTATUS: pass"})
            else:
                messages.append({"role": "assistant", "content": "worked"})
            return messages

        notes = []
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            with patch("lmloop.loop.run_shell", return_value="ok\n[exit code: 0]"):
                run = self._run(
                    root, _cfg(), fake_act, check_cmd="true",
                    interactive=False, echo_status=notes.append,
                )
        roles = [e.get("role") for e in run.events]
        self.assertIn("eval", roles)
        self.assertTrue(run.is_done())
        self.assertTrue(any("cannot show the change" in note for note in notes))

    def test_passing_inferred_check_becomes_keep_and_eval(self):
        def fake_act(cfg, model, messages, **kwargs):
            text = messages[-1]["content"]
            if "independent checker" in text:
                messages.append({"role": "assistant", "content": "ok\nSTATUS: pass"})
            else:
                messages.append({"role": "assistant", "content": "worked"})
            return messages

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "Makefile").write_text("test:\n\ttrue\n")
            with patch("lmloop.loop.run_shell", return_value="ok\n[exit code: 0]"):
                run = self._run(root, _cfg(), fake_act, interactive=False)
        roles = [e.get("role") for e in run.events]
        self.assertEqual(roles.count("eval"), 1)
        self.assertTrue(run.is_done())
        plan = run.current_checks()
        self.assertTrue(plan)
        self.assertTrue(all(item.role == "keep" for item in plan))

    def test_broken_keep_blocks_before_maker(self):
        acts = {"n": 0}

        def fake_act(cfg, model, messages, **kwargs):
            acts["n"] += 1
            messages.append({"role": "assistant", "content": "worked"})
            return messages

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            with patch("lmloop.loop.run_shell", return_value="[exit code: 1]"):
                run = self._run(
                    root, _cfg(), fake_act, keeps=("make test",),
                    interactive=False, ask_gate=lambda _p: False,
                )
        self.assertEqual(acts["n"], 0)
        roles = [e.get("role") for e in run.events]
        self.assertIn("baseline", roles)
        self.assertIn("abstain", roles)
        self.assertNotIn("gate", roles)
        self.assertNotIn("maker", roles)
        self.assertTrue(run.is_done())

    def test_resume_does_not_rebaseline(self):
        calls = {"n": 0}

        def shell(*_a, **_k):
            calls["n"] += 1
            return "[exit code: 1]"

        def fake_act(cfg, model, messages, **kwargs):
            messages.append({"role": "assistant", "content": "worked"})
            return messages

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            with patch("lmloop.loop.run_shell", side_effect=shell):
                run = self._run(
                    root, _cfg(until_max_steps=1), fake_act, check_cmd="pytest -q",
                    interactive=False,
                )
                self.assertTrue(run.is_paused())
                self.assertEqual(calls["n"], 2)
                with patch("lmloop.loop.project_dir", return_value=root), \
                     patch("lmloop.memory.project_dir", return_value=root), \
                     patch("lmloop.loop.agent.act", side_effect=fake_act), \
                     patch("lmloop.loop.skills.system_prompt", return_value="sys"):
                    loaded = UntilRun.load(run.path)
                    run_until(
                        _cfg(until_max_steps=1), "m", run=loaded,
                        echo=lambda *_a, **_k: None,
                        echo_status=lambda *_a, **_k: None,
                        workspace_root=root, interactive=False,
                    )
        self.assertEqual(calls["n"], 3)

    def test_inference_off_skips_project_checks(self):
        def fake_act(cfg, model, messages, **kwargs):
            text = messages[-1]["content"]
            if "independent checker" in text:
                messages.append({"role": "assistant", "content": "ok\nSTATUS: pass"})
            else:
                messages.append({"role": "assistant", "content": "worked"})
            return messages

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "Makefile").write_text("test:\n\ttrue\n")
            with patch("lmloop.loop.run_shell") as shell:
                run = self._run(
                    root, _cfg(check_inference="off"), fake_act, interactive=False,
                )
            shell.assert_not_called()
        roles = [e.get("role") for e in run.events]
        self.assertNotIn("check", roles)
        self.assertIn("eval", roles)
        self.assertTrue(run.is_done())

    def test_unattended_plan_does_not_prompt(self):
        def fake_act(cfg, model, messages, **kwargs):
            text = messages[-1]["content"]
            if "independent checker" in text:
                messages.append({"role": "assistant", "content": "ok\nSTATUS: pass"})
            else:
                messages.append({"role": "assistant", "content": "worked"})
            return messages

        def explode(_prompt=""):
            raise AssertionError("prompted")

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "Makefile").write_text("test:\n\ttrue\n")
            with patch("builtins.input", side_effect=explode), \
                 patch("lmloop.loop.run_shell", return_value="ok\n[exit code: 0]"):
                run = self._run(root, _cfg(), fake_act, interactive=False)
        self.assertTrue(run.is_done())
        self.assertTrue(run.current_checks())


class UntilGatePolicyTests(unittest.TestCase):
    """Autonomous gates: recoverable ops auto-approve; irreversible ask at the boundary."""

    _run = UntilRunnerTests._run
    DESTRUCTIVE = "rm -rf build"

    def _maker_that_needs(self, command: str, prompts: list, gate_results: list):
        """Maker act that asks the gate once per cycle; eval always passes."""
        def fake_act(cfg, model, messages, **kwargs):
            text = messages[-1]["content"]
            if "independent checker" in text:
                messages.append({"role": "assistant", "content": "ok\nSTATUS: pass"})
                return messages
            prompts.append(text)
            gate = kwargs.get("confirm_gate")
            gate_results.append(gate(command) if gate else None)
            messages.append({"role": "assistant", "content": "did work"})
            return messages
        return fake_act

    def test_irreversible_denied_then_asked_once_and_rerun_with_approval(self):
        prompts, gates, asks, said = [], [], [], []
        fake_act = self._maker_that_needs(self.DESTRUCTIVE, prompts, gates)

        def ask(prompt):
            asks.append(prompt)
            return True

        with tempfile.TemporaryDirectory() as d:
            run = self._run(
                Path(d), _cfg(confirm_shell=True), fake_act,
                confirm_gate=lambda _c: False, ask_gate=ask,
                echo_status=said.append,
            )
        self.assertTrue(run.is_done())
        roles = [
            e.get("role") for e in run.events
            if e.get("role") not in ("meta", "plan", "baseline")
        ]
        self.assertEqual(roles[:4], ["maker", "approve", "maker", "eval"])
        # first maker: denied inside act(); second maker: pre-approved
        self.assertEqual(gates, [False, True])
        self.assertEqual(len(asks), 1)
        self.assertIn("1 irreversible action was denied", asks[0])
        self.assertNotIn("Approved for this step", prompts[0])
        self.assertIn("Approved for this step", prompts[1])
        self.assertIn("- " + self.DESTRUCTIVE, prompts[1])
        self.assertTrue(any("irreversible action denied" in s for s in said))
        self.assertTrue(any(s.strip() == self.DESTRUCTIVE for s in said))
        approve = [e for e in run.events if e.get("role") == "approve"][0]
        self.assertEqual(json.loads(approve["handoff"]), [self.DESTRUCTIVE])

    def test_declined_at_boundary_proceeds_to_eval_without_approve_row(self):
        prompts, gates = [], []
        fake_act = self._maker_that_needs(self.DESTRUCTIVE, prompts, gates)
        with tempfile.TemporaryDirectory() as d:
            run = self._run(
                Path(d), _cfg(confirm_shell=True), fake_act,
                confirm_gate=lambda _c: False, ask_gate=lambda _p: False,
            )
        roles = [
            e.get("role") for e in run.events
            if e.get("role") not in ("meta", "plan", "baseline")
        ]
        self.assertEqual(roles[:2], ["maker", "eval"])
        self.assertNotIn("approve", roles)
        self.assertEqual(gates, [False])
        self.assertTrue(run.is_done())

    def test_no_ask_gate_means_no_prompt_and_no_approval(self):
        prompts, gates = [], []
        fake_act = self._maker_that_needs(self.DESTRUCTIVE, prompts, gates)
        with tempfile.TemporaryDirectory() as d:
            run = self._run(
                Path(d), _cfg(confirm_shell=True), fake_act,
                confirm_gate=lambda _c: False,
            )
        roles = [e.get("role") for e in run.events if e.get("role") != "meta"]
        self.assertNotIn("approve", roles)
        self.assertEqual(gates, [False])
        self.assertTrue(run.is_done())

    def test_recoverable_file_op_auto_approves_without_asking(self):
        prompts, gates, asks, said = [], [], [], []
        fake_act = self._maker_that_needs("overwrite /ws/a.py", prompts, gates)
        interactive = []

        def never(cmd):
            interactive.append(cmd)
            return False

        with tempfile.TemporaryDirectory() as d:
            run = self._run(
                Path(d), _cfg(confirm_shell=True), fake_act,
                confirm_gate=never, ask_gate=asks.append,
                echo_status=said.append,
            )
        self.assertTrue(run.is_done())
        self.assertEqual(gates, [True])
        self.assertEqual(asks, [])
        self.assertEqual(interactive, [])
        self.assertTrue(any("[auto-approved: overwrite an existing file" in s for s in said))

    def test_autonomous_gates_none_defers_to_interactive_gate(self):
        prompts, gates = [], []
        fake_act = self._maker_that_needs("overwrite /ws/a.py", prompts, gates)
        interactive = []

        def yes(cmd):
            interactive.append(cmd)
            return True

        with tempfile.TemporaryDirectory() as d:
            run = self._run(
                Path(d), _cfg(confirm_shell=True, autonomous_gates="none"), fake_act,
                confirm_gate=yes, ask_gate=lambda _p: False,
            )
        self.assertTrue(run.is_done())
        self.assertEqual(interactive, ["overwrite /ws/a.py"])
        self.assertEqual(gates, [True])

    def test_approval_does_not_leak_into_eval(self):
        eval_gates, asks = [], []

        def fake_act(cfg, model, messages, **kwargs):
            text = messages[-1]["content"]
            gate = kwargs["confirm_gate"]
            if "independent checker" in text:
                eval_gates.append(gate(self.DESTRUCTIVE))
                messages.append({"role": "assistant", "content": "ok\nSTATUS: pass"})
            else:
                gate(self.DESTRUCTIVE)
                messages.append({"role": "assistant", "content": "did work"})
            return messages

        def ask(prompt):
            asks.append(prompt)
            return True

        with tempfile.TemporaryDirectory() as d:
            run = self._run(
                Path(d), _cfg(confirm_shell=True), fake_act,
                confirm_gate=lambda _c: False, ask_gate=ask,
            )
        self.assertTrue(run.is_done())
        # maker denied -> asked once -> maker re-run (pre-approved, nothing to ask)
        # -> eval must be denied again: the yes expired at the boundary
        self.assertEqual(eval_gates, [False])
        self.assertEqual(len(asks), 1)

    def test_eval_denials_are_dropped_not_asked(self):
        asks = []

        def fake_act(cfg, model, messages, **kwargs):
            text = messages[-1]["content"]
            if "independent checker" in text:
                kwargs["confirm_gate"](self.DESTRUCTIVE)  # checker tries a destructive shell
                messages.append({"role": "assistant", "content": "ok\nSTATUS: pass"})
            else:
                messages.append({"role": "assistant", "content": "did work"})
            return messages

        with tempfile.TemporaryDirectory() as d:
            run = self._run(
                Path(d), _cfg(confirm_shell=True), fake_act,
                confirm_gate=lambda _c: False, ask_gate=asks.append,
            )
        self.assertTrue(run.is_done())
        self.assertEqual(asks, [])

    def test_resume_after_approve_row_keeps_approval(self):
        prompts, gates = [], []
        fake_act = self._maker_that_needs(self.DESTRUCTIVE, prompts, gates)
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            with patch("lmloop.loop.project_dir", return_value=root), \
                 patch("lmloop.memory.project_dir", return_value=root), \
                 patch("lmloop.loop.agent.act", side_effect=fake_act), \
                 patch("lmloop.loop.skills.system_prompt", return_value="sys"):
                run = UntilRun.create("make it work")
                run.append("maker", "next", handoff="wip")
                run.append("approve", "yes", handoff=json.dumps([self.DESTRUCTIVE]))
                loaded = UntilRun.load(run.path)
                self.assertEqual(loaded.approved_commands(), [self.DESTRUCTIVE])
                run_until(
                    _cfg(confirm_shell=True), "m", run=loaded,
                    echo=lambda *_a, **_k: None,
                    echo_status=lambda *_a, **_k: None,
                    workspace_root=root,
                    confirm_gate=lambda _c: False,
                )
        self.assertEqual(gates, [True])
        self.assertIn("Approved for this step", prompts[0])


class UntilRollbackAndDeliveryParseTests(unittest.TestCase):
    def test_parse_until_args_worktree_and_deliver(self):
        from lmloop.run.until_parse import parse_until_args

        p = parse_until_args(["--worktree", "--check", "pytest", "fix bug"])
        self.assertIsNone(p.err)
        self.assertTrue(p.worktree)
        self.assertEqual(p.deliver, "")
        self.assertEqual(p.checks, ("pytest",))
        self.assertEqual(p.goal, "fix bug")

        p2 = parse_until_args(["--deliver", "draft-pr", "ship", "feature"])
        self.assertIsNone(p2.err)
        self.assertTrue(p2.worktree)
        self.assertEqual(p2.deliver, "draft-pr")
        self.assertEqual(p2.goal, "ship feature")

        bad = parse_until_args(["--deliver", "yolo", "fix"])
        self.assertIsNotNone(bad.err)

    def test_keep_regression_triggers_snapshot_rollback(self):
        import subprocess
        from lmloop.verify import snapshot as snap_mod

        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / "repo"
            state = Path(d) / "state"
            root.mkdir()
            state.mkdir()
            for cmd in (
                ["git", "-C", str(root), "init"],
                ["git", "-C", str(root), "config", "user.email", "t@example.com"],
                ["git", "-C", str(root), "config", "user.name", "t"],
            ):
                subprocess.run(cmd, check=True, capture_output=True)
            (root / "app.txt").write_text("good\n")
            subprocess.run(["git", "-C", str(root), "add", "app.txt"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(root), "commit", "-m", "init"], check=True, capture_output=True)

            maker_prompts = []
            cycle = {"n": 0}

            def fake_act(cfg, model, messages, **kwargs):
                maker_prompts.append(messages[-1]["content"])
                cycle["n"] += 1
                if cycle["n"] == 1:
                    # Break keep invariant on cycle 1.
                    (root / "app.txt").write_text("broken\n")
                    messages.append({"role": "assistant", "content": "tried bad edit"})
                else:
                    # Succeed on cycle 2 after rollback restored "good\n".
                    self.assertEqual((root / "app.txt").read_text(), "good\n")
                    (root / "done.txt").write_text("ok\n")
                    messages.append({"role": "assistant", "content": "fixed cleanly"})
                return messages

            statuses = []
            with patch("lmloop.loop.project_dir", return_value=state), \
                 patch("lmloop.memory.project_dir", return_value=state), \
                 patch("lmloop.loop.agent.act", side_effect=fake_act), \
                 patch("lmloop.loop.skills.system_prompt", return_value="sys"):
                run = UntilRun.create(
                    "create done.txt without breaking app.txt",
                    checks=("test -f done.txt",),
                    keeps=("grep -q good app.txt",),
                )
                run_until(
                    _cfg(confirm_shell=False, until_mine=False, autonomous_snapshot="git"),
                    "m", run=run,
                    echo=lambda *_a, **_k: None,
                    echo_status=statuses.append,
                    workspace_root=root,
                    interactive=False,
                )
            self.assertEqual(run.outcome(), "pass")
            self.assertEqual(cycle["n"], 2)
            self.assertTrue(any("rolled back" in s for s in statuses))
            self.assertIn("Rolled back workspace", maker_prompts[1])
            self.assertEqual((root / "app.txt").read_text(), "good\n")
            self.assertTrue((root / "done.txt").is_file())
            _ = snap_mod

    def test_exit_code_for_outcome(self):
        from lmloop.run.run_log import exit_code_for_outcome

        self.assertEqual(exit_code_for_outcome("pass"), 0)
        self.assertEqual(exit_code_for_outcome("blocked"), 2)
        self.assertEqual(exit_code_for_outcome("abstain"), 2)
        self.assertEqual(exit_code_for_outcome("paused"), 3)
        self.assertEqual(exit_code_for_outcome("open"), 1)


if __name__ == "__main__":
    unittest.main()
