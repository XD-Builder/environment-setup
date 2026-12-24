"""Tests for lmloop CLI routing, skills listing, and completion."""

import io
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from unittest.mock import Mock, patch

from lmloop.prompts import skills
from lmloop.entry.cli import main
from lmloop.entry.repl import _build_slash_commands
from lmloop.ui import Console


class CliRoutingTests(unittest.TestCase):
    def test_skills_lists_blurbs(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = main(["skills"])
        self.assertEqual(code, 0)
        out = buf.getvalue()
        self.assertIn("/ceo", out)
        self.assertIn("/investigate", out)

    def test_skills_names_only(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = main(["skills", "names"])
        self.assertEqual(code, 0)
        names = buf.getvalue().strip().splitlines()
        self.assertIn("ceo", names)
        self.assertNotIn("system", names)
        self.assertTrue(all(" " not in n for n in names))

    def test_skill_missing_name(self):
        err = io.StringIO()
        with redirect_stderr(err):
            code = main(["skill"])
        self.assertEqual(code, 1)
        self.assertIn("usage:", err.getvalue())

    def test_skill_unknown(self):
        err = io.StringIO()
        with redirect_stderr(err):
            code = main(["skill", "no-such-skill-xyz"])
        self.assertEqual(code, 1)
        self.assertIn("No skill", err.getvalue())

    def test_no_skill_flag(self):
        err = io.StringIO()
        with self.assertRaises(SystemExit) as ctx:
            with redirect_stderr(err):
                main(["--skill", "investigate", "x"])
        self.assertEqual(ctx.exception.code, 2)

    def test_completion_zsh(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = main(["completion", "zsh"])
        self.assertEqual(code, 0)
        script = buf.getvalue()
        self.assertIn("#compdef lmloop", script)
        self.assertIn("_lmloop", script)
        self.assertIn("skills names", script)
        self.assertIn("list", script)
        self.assertIn("dump", script)
        self.assertIn("decisions", script)

    def test_completion_bad_shell(self):
        err = io.StringIO()
        with redirect_stderr(err):
            code = main(["completion", "bash"])
        self.assertEqual(code, 1)

    def test_freeform_task_not_reserved(self):
        # "hello world" should reach the REPL, not a subcommand
        with patch("lmloop.entry.cli.run_repl", return_value=0) as repl:
            code = main(["hello", "world"])
        self.assertEqual(code, 0)
        repl.assert_called_once()
        kwargs = repl.call_args.kwargs
        self.assertIsNone(kwargs.get("skill"))
        self.assertEqual(kwargs.get("first_task"), "hello world")

    def test_skill_subcommand_routes_to_repl(self):
        with patch("lmloop.entry.cli.run_repl", return_value=0) as repl:
            code = main(["skill", "ceo", "review", "this"])
        self.assertEqual(code, 0)
        kwargs = repl.call_args.kwargs
        self.assertEqual(kwargs.get("skill"), "ceo")
        self.assertEqual(kwargs.get("first_task"), "review this")

    def test_skills_new_usage(self):
        err = io.StringIO()
        with redirect_stderr(err):
            code = main(["skills", "new"])
        self.assertEqual(code, 1)
        self.assertIn("usage:", err.getvalue())

    def test_skills_new_confirm_save(self):
        draft = "# Skill: demoskill — demo\n\nDo the thing.\n"
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            with patch.object(skills, "USER_SKILLS_DIR", root), \
                 patch("lmloop.entry.cli.server.ensure_server", return_value="m"), \
                 patch("lmloop.entry.cli.agent.generate_skill_draft", return_value=draft), \
                 patch("builtins.input", return_value="y"):
                buf = io.StringIO()
                with redirect_stdout(buf):
                    code = main(["skills", "new", "demoskill", "a", "brief"])
            self.assertEqual(code, 0)
            self.assertTrue((root / "demoskill.md").exists())
            self.assertIn("saved", buf.getvalue())

    def test_skills_new_cancel(self):
        draft = "# Skill: demoskill — demo\n\nDo the thing.\n"
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            with patch.object(skills, "USER_SKILLS_DIR", root), \
                 patch("lmloop.entry.cli.server.ensure_server", return_value="m"), \
                 patch("lmloop.entry.cli.agent.generate_skill_draft", return_value=draft), \
                 patch("builtins.input", return_value="n"):
                buf = io.StringIO()
                with redirect_stdout(buf):
                    code = main(["skills", "new", "demoskill"])
            self.assertEqual(code, 0)
            self.assertFalse((root / "demoskill.md").exists())
            self.assertIn("cancelled", buf.getvalue())


class AutoSlashTests(unittest.TestCase):
    def test_skills_get_slash_shortcuts(self):
        cmds = _build_slash_commands(lambda _: False)
        names = {c.name for c in cmds}
        self.assertIn("/ceo", names)
        self.assertIn("/investigate", names)
        self.assertIn("/review", names)
        self.assertIn("/skills", names)
        self.assertIn("/compact", names)
        self.assertIn("/until", names)
        self.assertIn("/graph", names)
        self.assertIn("/retro", names)
        self.assertEqual(sum(1 for c in cmds if c.name == "/compact"), 1)
        self.assertEqual(sum(1 for c in cmds if c.name == "/retro"), 1)
        retro = next(c for c in cmds if c.name == "/retro")
        self.assertTrue(retro.hidden)
        help_text = Console(color=False).help_text(cmds)
        help_all = Console(color=False).help_text(cmds, show_all=True)
        self.assertIn("/until", help_text)
        self.assertIn("/graph", help_text)
        self.assertNotIn("/graphs", help_text)
        self.assertIn("/memory", help_text)
        self.assertIn("mine", help_text)
        self.assertIn("dump", help_text)
        self.assertIn("list", help_text)
        self.assertNotIn("/restore", help_text)
        self.assertIn("/restore", help_all)
        self.assertIn("/help all", help_text)
        mem = next(c for c in cmds if c.name == "/memory")
        self.assertIn("list", mem.arg_choices)
        self.assertIn("dump", mem.arg_choices)
        self.assertIn("kg", mem.arg_choices)
        self.assertNotIn("/retro", help_text)
        learn = next(c for c in cmds if c.name == "/learn")
        self.assertTrue(learn.advanced)
        self.assertIn("/copy", names)
        self.assertIn("/copy", help_text)
        self.assertIn("transcript", help_text)


class AtRefTurnTests(unittest.TestCase):
    def test_run_turn_expands_at_refs(self):
        from lmloop.entry.repl import SessionState, _run_turn
        from lmloop.ui import Console, fresh_stats

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "a.py").write_text("x\n")
            state = SessionState(
                cfg={},
                model="m",
                messages=[{"role": "system", "content": "s"}],
                session_log=root / "session.jsonl",
                stats=fresh_stats(),
                console=Console(color=False),
                workspace_root=root.resolve(),
            )
            state.session_log.write_text("")
            captured = {}

            def fake_act(cfg, model, messages, **kwargs):
                captured["content"] = messages[-1]["content"]
                captured["extra"] = kwargs.get("extra_readable")
                return messages

            with patch("lmloop.entry.repl.agent.act", side_effect=fake_act), \
                 redirect_stdout(io.StringIO()) as out:
                # Skill-style turn (previously missed expand_at_refs)
                _run_turn(state, "# Skill\n\nTask: look at @a.py", lambda _: False)

            resolved = (root / "a.py").resolve()
            self.assertIn("Referenced files (use read_file / list_dir", captured["content"])
            self.assertIn(f"- @a.py → {resolved.as_posix()}", captured["content"])
            self.assertEqual(captured["extra"], [resolved])
            self.assertIn(f"[referenced @a.py → {resolved}]", out.getvalue())

    def test_run_turn_inlines_docx_and_resolves_spaces(self):
        from lmloop.entry.repl import SessionState, _run_turn
        from lmloop.ui import Console, fresh_stats
        from tests.test_extract import _docx_bytes

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            name = "Module 2 Team Assignment Proposal(1).docx"
            (root / name).write_bytes(_docx_bytes(["Positioning statement required"]))
            state = SessionState(
                cfg={},
                model="m",
                messages=[{"role": "system", "content": "s"}],
                session_log=root / "session.jsonl",
                stats=fresh_stats(),
                console=Console(color=False),
                workspace_root=root.resolve(),
            )
            state.session_log.write_text("")
            captured = {}

            def fake_act(cfg, model, messages, **kwargs):
                captured["content"] = messages[-1]["content"]
                captured["extra"] = kwargs.get("extra_readable")
                return messages

            with patch("lmloop.entry.repl.agent.act", side_effect=fake_act), \
                 redirect_stdout(io.StringIO()) as out:
                _run_turn(
                    state,
                    f"Read @{name} and write a positioning statement",
                    lambda _: False,
                )

            resolved = (root / name).resolve()
            self.assertEqual(captured["extra"], [resolved])
            self.assertIn("Attached file contents", captured["content"])
            self.assertIn("Positioning statement required", captured["content"])
            self.assertIn(f"[referenced @{name} → {resolved}]", out.getvalue())
            self.assertNotIn("[no file at", out.getvalue())

    def test_run_turn_warns_on_missing_at_ref(self):
        from lmloop.entry.repl import SessionState, _run_turn
        from lmloop.ui import Console, fresh_stats

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            state = SessionState(
                cfg={},
                model="m",
                messages=[{"role": "system", "content": "s"}],
                session_log=root / "session.jsonl",
                stats=fresh_stats(),
                console=Console(color=False),
                workspace_root=root.resolve(),
            )
            state.session_log.write_text("")

            def fake_act(cfg, model, messages, **kwargs):
                return messages

            with patch("lmloop.entry.repl.agent.act", side_effect=fake_act), \
                 redirect_stdout(io.StringIO()) as out:
                _run_turn(state, "see @nope.py", lambda _: False)

            self.assertIn("[no file at @nope.py]", out.getvalue())
            self.assertNotIn("Referenced files", state.messages[-1]["content"])

    def test_run_turn_attaches_png_when_vision(self):
        from lmloop.entry.repl import SessionState, _run_turn
        from lmloop.ui import Console, fresh_stats
        from tests.test_extract import PNG_1X1

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "shot.png").write_bytes(PNG_1X1)
            log = root / "session.jsonl"
            log.write_text("")
            state = SessionState(
                cfg={"vision": "true"},
                model="qwen3.6-35b-a3b",
                messages=[{"role": "system", "content": "s"}],
                session_log=log,
                stats=fresh_stats(),
                console=Console(color=False),
                workspace_root=root.resolve(),
            )
            captured = {}

            def fake_act(cfg, model, messages, **kwargs):
                captured["content"] = messages[-1]["content"]
                return messages

            with patch("lmloop.entry.repl.agent.act", side_effect=fake_act), \
                 patch("lmloop.entry.repl.server.model_has_vision", return_value=True), \
                 redirect_stdout(io.StringIO()):
                _run_turn(state, "read @shot.png", lambda _: False)

            content = captured["content"]
            self.assertIsInstance(content, list)
            self.assertEqual(content[0]["type"], "text")
            self.assertEqual(content[-1]["type"], "image_url")
            logged = log.read_text()
            self.assertNotIn("base64", logged)
            self.assertIn("[image]", logged)

    def test_compact_expands_focus_at_refs(self):
        from lmloop.entry.repl import SessionState, _cmd_compact
        from lmloop.ui import Console, fresh_stats

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "a.py").write_text("x\n")
            log = root / "s.jsonl"
            log.write_text("")
            state = SessionState(
                cfg={},
                model="m",
                messages=[
                    {"role": "system", "content": "sys"},
                    {"role": "user", "content": "keep me"},
                    {"role": "assistant", "content": "ok"},
                ],
                session_log=log,
                stats=fresh_stats(),
                console=Console(color=False),
                workspace_root=root.resolve(),
            )
            captured = {}

            def fake_act(cfg, model, messages, **kwargs):
                captured["user"] = messages[-1]["content"]
                captured["extra"] = kwargs.get("extra_readable")
                messages.append({"role": "assistant", "content": "summary"})
                return messages

            with patch("lmloop.loop.agent.act", side_effect=fake_act), \
                 patch("lmloop.loop.skills.system_prompt", return_value="sys"), \
                 patch("lmloop.entry.repl.skills.load_skill", return_value="# Skill: compact"), \
                 patch("lmloop.memory.project_dir", return_value=root), \
                 patch("lmloop.entry.repl.ask_yes_no", return_value=False), \
                 redirect_stdout(io.StringIO()):
                _cmd_compact(state, "look at @a.py", lambda _: False)

            resolved = (root / "a.py").resolve()
            self.assertIn("Focus:", captured["user"])
            self.assertIn(f"@a.py → {resolved.as_posix()}", captured["user"])
            self.assertEqual(captured["extra"], [resolved])
            # Transcript body is not re-expanded as a whole (no second block).
            self.assertEqual(captured["user"].count("Referenced files"), 1)

    def test_run_turn_keeps_repl_on_unexpected_error(self):
        from lmloop.entry.repl import SessionState, _run_turn
        from lmloop.ui import Console, fresh_stats

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            state = SessionState(
                cfg={},
                model="m",
                messages=[{"role": "system", "content": "s"}],
                session_log=root / "session.jsonl",
                stats=fresh_stats(),
                console=Console(color=False),
            )
            state.session_log.write_text("")
            with patch("lmloop.entry.repl.agent.act", side_effect=RuntimeError("boom")), \
                 redirect_stdout(io.StringIO()), \
                 redirect_stderr(io.StringIO()) as err:
                ok = _run_turn(state, "hello", lambda _: False)
            self.assertFalse(ok)
            self.assertIn("RuntimeError", err.getvalue())
            self.assertEqual(state.messages[-1]["role"], "user")
            logged = state.session_log.read_text(encoding="utf-8")
            self.assertIn("Traceback", logged)
            self.assertIn("RuntimeError", logged)

    def test_cli_skill_rejects_author(self):
        err = io.StringIO()
        with redirect_stderr(err), redirect_stdout(io.StringIO()):
            code = main(["skill", "_author"])
        self.assertEqual(code, 1)
        self.assertIn("No skill", err.getvalue())


class CopyCommandTests(unittest.TestCase):
    def _state(self, messages):
        from lmloop.entry.repl import SessionState
        from lmloop.ui import Console, fresh_stats
        return SessionState(
            cfg={},
            model="m",
            messages=messages,
            session_log=Path("/tmp/unused.jsonl"),
            stats=fresh_stats(),
            console=Console(color=False),
        )

    def test_copy_last_answer_omits_live_bar(self):
        from lmloop.entry.repl import _cmd_copy
        answer = (
            "By integrating Burt's Bees into the Greenworks line, Clorox "
            "resolves the brand identity conflict."
        )
        state = self._state([
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "recommend an option"},
            {"role": "assistant", "content": answer},
        ])
        with patch("lmloop.entry.repl.write_clipboard", return_value=None) as clip, \
             redirect_stdout(io.StringIO()) as buf:
            self.assertTrue(_cmd_copy(state, ""))
        clip.assert_called_once_with(answer)
        self.assertFalse(clip.call_args[0][0].startswith("▌"))
        self.assertNotIn("▌ ", clip.call_args[0][0])
        self.assertIn("copied answer", buf.getvalue())

    def test_copy_skips_empty_assistant_and_tool_only_turns(self):
        from lmloop.entry.repl import _cmd_copy
        state = self._state([
            {"role": "user", "content": "q"},
            {"role": "assistant", "content": "keep this"},
            {"role": "assistant", "content": "", "tool_calls": [{"id": "1"}]},
        ])
        with patch("lmloop.entry.repl.write_clipboard", return_value=None) as clip, \
             redirect_stdout(io.StringIO()):
            self.assertTrue(_cmd_copy(state, ""))
        clip.assert_called_once_with("keep this")

    def test_copy_no_assistant(self):
        from lmloop.entry.repl import _cmd_copy
        state = self._state([{"role": "system", "content": "sys"}])
        with patch("lmloop.entry.repl.write_clipboard") as clip, \
             redirect_stdout(io.StringIO()) as buf:
            self.assertTrue(_cmd_copy(state, ""))
        clip.assert_not_called()
        self.assertIn("no assistant reply", buf.getvalue())

    def test_copy_transcript(self):
        from lmloop.ui.markdown_view import messages_to_markdown
        from lmloop.entry.repl import _cmd_copy
        messages = [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "q"},
            {"role": "assistant", "content": "a"},
        ]
        state = self._state(messages)
        with patch("lmloop.entry.repl.write_clipboard", return_value=None) as clip, \
             redirect_stdout(io.StringIO()) as buf:
            self.assertTrue(_cmd_copy(state, "transcript"))
        clip.assert_called_once_with(messages_to_markdown(messages))
        self.assertIn("copied transcript", buf.getvalue())
        self.assertNotIn("▌ ", clip.call_args[0][0])

    def test_copy_empty_transcript(self):
        from lmloop.entry.repl import _cmd_copy
        state = self._state([{"role": "system", "content": "sys"}])
        with patch("lmloop.entry.repl.write_clipboard") as clip, \
             redirect_stdout(io.StringIO()) as buf:
            self.assertTrue(_cmd_copy(state, "transcript"))
        clip.assert_not_called()
        self.assertIn("empty transcript", buf.getvalue())

    def test_copy_unknown_arg(self):
        from lmloop.entry.repl import _cmd_copy
        state = self._state([{"role": "assistant", "content": "a"}])
        with patch("lmloop.entry.repl.write_clipboard") as clip, \
             redirect_stderr(io.StringIO()) as buf:
            self.assertTrue(_cmd_copy(state, "tools"))
        clip.assert_not_called()
        self.assertIn("usage: /copy", buf.getvalue())

    def test_copy_clipboard_error(self):
        from lmloop.entry.repl import _cmd_copy
        state = self._state([{"role": "assistant", "content": "a"}])
        with patch("lmloop.entry.repl.write_clipboard", return_value="no clipboard tool"), \
             redirect_stderr(io.StringIO()) as buf:
            self.assertTrue(_cmd_copy(state, ""))
        self.assertIn("copy failed", buf.getvalue())


class RestoreArgTests(unittest.TestCase):
    def test_bare_index_is_session(self):
        from lmloop.entry.repl import parse_restore_arg
        self.assertEqual(parse_restore_arg("2"), ("session", "2", False))
        self.assertEqual(parse_restore_arg("2 fresh"), ("session", "2", True))
        self.assertEqual(parse_restore_arg("session 1"), ("session", "1", False))
        self.assertEqual(parse_restore_arg("session 2 fresh"), ("session", "2", True))
        self.assertEqual(parse_restore_arg("checkpoint latest"), ("checkpoint", "latest", False))
        self.assertEqual(parse_restore_arg("latest"), ("session", "latest", False))
        self.assertEqual(
            parse_restore_arg('session "my notes"'),
            ("session", "my notes", False),
        )
        self.assertEqual(
            parse_restore_arg("checkpoint 'plan v2' fresh"),
            ("checkpoint", "plan v2", True),
        )
        self.assertIsNone(parse_restore_arg(""))
        self.assertIsNone(parse_restore_arg("session 1 extra"))


class RestoreCommandTests(unittest.TestCase):
    def _state(self, root: Path, current: Path):
        from lmloop.entry.repl import SessionState
        from lmloop.ui import Console, fresh_stats
        return SessionState(
            cfg={},
            model="m",
            messages=[{"role": "system", "content": "sys"},
                      {"role": "user", "content": "current work"}],
            session_log=current,
            stats=fresh_stats(),
            console=Console(color=False),
        )

    def _write_session(self, path: Path, rows: list) -> None:
        import json
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w") as f:
            for row in rows:
                f.write(json.dumps(row) + "\n")

    def test_restore_session_reloads_last_result_without_act(self):
        from lmloop.entry.repl import _cmd_restore

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            sessions = root / "sessions"
            prior = sessions / "20250814-090000.jsonl"
            current = sessions / "20250814-110000.jsonl"
            self._write_session(prior, [
                {"role": "user", "content": "when can I get an epidural"},
                {"role": "assistant", "content": "ACOG: request is sufficient."},
                {"role": "system", "content": "interrupted"},
            ])
            current.write_text("")
            state = self._state(root, current)

            with patch("lmloop.entry.repl.agent.act") as act, \
                 patch("lmloop.entry.repl.skills.system_prompt", return_value="sys"), \
                 patch("lmloop.memory.project_dir", return_value=root), \
                 redirect_stdout(io.StringIO()) as buf:
                ok = _cmd_restore(state, "1")

            self.assertTrue(ok)
            act.assert_not_called()
            self.assertEqual(state.session_log, prior)
            self.assertEqual(
                [(m["role"], m["content"]) for m in state.messages],
                [
                    ("system", "sys"),
                    ("user", "when can I get an epidural"),
                    ("assistant", "ACOG: request is sufficient."),
                ],
            )
            out = buf.getvalue()
            self.assertIn("ACOG: request is sufficient.", out)
            self.assertIn("restored session", out)
            self.assertIn("interrupted", out)

    def test_restore_bare_two_matches_history_index(self):
        from lmloop.entry.repl import _cmd_restore, parse_restore_arg
        self.assertEqual(parse_restore_arg("2"), ("session", "2", False))

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            sessions = root / "sessions"
            s1 = sessions / "20250814-010000.jsonl"
            s2 = sessions / "20250814-020000.jsonl"
            current = sessions / "20250814-030000.jsonl"
            self._write_session(s1, [
                {"role": "user", "content": "session one"},
                {"role": "assistant", "content": "result one"},
            ])
            self._write_session(s2, [
                {"role": "user", "content": "find lmloop"},
                {"role": "assistant", "content": "Found the codebase."},
                {"role": "tool", "content": "run_shell(ls) -> lmloop"},
            ])
            current.write_text("")
            state = self._state(root, current)

            with patch("lmloop.entry.repl.agent.act") as act, \
                 patch("lmloop.entry.repl.skills.system_prompt", return_value="sys"), \
                 patch("lmloop.memory.project_dir", return_value=root), \
                 redirect_stdout(io.StringIO()) as buf:
                _cmd_restore(state, "2")

            act.assert_not_called()
            self.assertEqual(state.session_log, s2)
            self.assertEqual(state.messages[-1]["content"], "Found the codebase.")
            self.assertNotIn("run_shell", buf.getvalue())
            self.assertIn("Found the codebase.", buf.getvalue())

    def test_history_index_matches_restore_and_rejects_bad_counts(self):
        from lmloop.entry.repl import _cmd_history

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            sessions = root / "sessions"
            s1 = sessions / "20250814-010000.jsonl"
            s2 = sessions / "20250814-020000.jsonl"
            current = sessions / "20250814-030000.jsonl"
            self._write_session(s1, [{"role": "user", "content": "session one"}])
            self._write_session(s2, [{"role": "user", "content": "find lmloop"}])
            current.write_text("")
            state = self._state(root, current)
            with patch("lmloop.memory.project_dir", return_value=root), \
                 redirect_stdout(io.StringIO()) as buf:
                _cmd_history(state, "2")
            text = buf.getvalue()
            self.assertIn("2.", text)
            self.assertIn("find lmloop", text)
            self.assertNotIn("session one", text)
            with redirect_stdout(io.StringIO()) as bad:
                _cmd_history(state, "0")
            self.assertIn("usage: /history [n]", bad.getvalue())

    def test_restore_fresh_copies_into_new_log(self):
        from lmloop.entry.repl import _cmd_restore

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            sessions = root / "sessions"
            prior = sessions / "20250814-090000.jsonl"
            current = sessions / "20250814-110000.jsonl"
            self._write_session(prior, [
                {"role": "user", "content": "hello"},
                {"role": "assistant", "content": "hi there"},
            ])
            current.write_text("")
            state = self._state(root, current)

            with patch("lmloop.entry.repl.agent.act") as act, \
                 patch("lmloop.entry.repl.skills.system_prompt", return_value="sys"), \
                 patch("lmloop.memory.project_dir", return_value=root), \
                 redirect_stdout(io.StringIO()):
                _cmd_restore(state, "session 1 fresh")

            act.assert_not_called()
            self.assertNotEqual(state.session_log, prior)
            self.assertNotEqual(state.session_log, current)
            self.assertTrue(state.session_log.exists())
            self.assertEqual(state.messages[-1]["content"], "hi there")

    def test_restore_checkpoint_does_not_call_act(self):
        from lmloop.entry.repl import _cmd_restore
        from lmloop.memory import save_checkpoint

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            current = root / "sessions" / "now.jsonl"
            current.parent.mkdir(parents=True)
            current.write_text("")
            state = self._state(root, current)
            with patch("lmloop.memory.project_dir", return_value=root):
                save_checkpoint("handoff", "We were fixing restore.")
            with patch("lmloop.entry.repl.agent.act") as act, \
                 patch("lmloop.entry.repl.skills.system_prompt", return_value="sys"), \
                 patch("lmloop.memory.project_dir", return_value=root), \
                 redirect_stdout(io.StringIO()) as buf:
                _cmd_restore(state, "checkpoint latest")
            act.assert_not_called()
            self.assertIn("We were fixing restore.", buf.getvalue())
            self.assertEqual(state.messages[-1]["role"], "assistant")


class RetroIsolationTests(unittest.TestCase):
    def test_retro_does_not_mutate_live_thread(self):
        from lmloop.entry.repl import SessionState, _cmd_retro
        from lmloop.ui import Console, fresh_stats
        import json

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            log = root / "sessions" / "live.jsonl"
            log.parent.mkdir(parents=True)
            with log.open("w") as f:
                f.write(json.dumps({"role": "user", "content": "do work"}) + "\n")
                f.write(json.dumps({"role": "assistant", "content": "done"}) + "\n")
            original = [
                {"role": "system", "content": "sys"},
                {"role": "user", "content": "do work"},
                {"role": "assistant", "content": "done"},
            ]
            state = SessionState(
                cfg={},
                model="m",
                messages=list(original),
                session_log=log,
                stats=fresh_stats(),
                console=Console(color=False),
            )
            captured = {}

            def fake_act(cfg, model, messages, **kwargs):
                captured["messages"] = list(messages)
                captured["log"] = kwargs.get("session_log")
                return messages

            with patch("lmloop.loop.agent.act", side_effect=fake_act), \
                 patch("lmloop.loop.skills.system_prompt", return_value="sys"), \
                 patch("lmloop.entry.repl.server.get_context_limit", return_value=0), \
                 patch("lmloop.entry.repl.skills.load_skill", return_value="# Skill: retro"), \
                 patch("lmloop.memory.project_dir", return_value=root), \
                 redirect_stdout(io.StringIO()) as buf:
                _cmd_retro(state, "", lambda _: False)

            self.assertIn("memory mine", buf.getvalue())
            self.assertEqual(state.messages, original)
            self.assertEqual(state.session_log, log)
            self.assertIn("retro", captured["messages"][-1]["content"].lower())
            self.assertIn("[user] do work", captured["messages"][-1]["content"])
            self.assertNotEqual(captured["log"], log)


class CompactSaveUndoTests(unittest.TestCase):
    def _state(self, messages, log):
        from lmloop.entry.repl import SessionState
        from lmloop.ui import Console, fresh_stats
        return SessionState(
            cfg={},
            model="m",
            messages=list(messages),
            session_log=log,
            stats=fresh_stats(),
            console=Console(color=False),
        )

    def test_save_skips_checkpoint_on_interrupt(self):
        from lmloop.entry.repl import _cmd_save

        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / "s.jsonl"
            log.write_text("")
            state = self._state(
                [{"role": "system", "content": "sys"},
                 {"role": "user", "content": "hi"},
                 {"role": "assistant", "content": "old reply"}],
                log,
            )

            def boom(*_a, **_k):
                raise KeyboardInterrupt()

            with patch("lmloop.loop.agent.act", side_effect=boom), \
                 patch("lmloop.loop.skills.system_prompt", return_value="sys"), \
                 patch("lmloop.memory.project_dir", return_value=Path(d)), \
                 patch("lmloop.memory.save_checkpoint") as save, \
                 redirect_stdout(io.StringIO()):
                _cmd_save(state, "title", lambda _: False)
            save.assert_not_called()
            self.assertEqual(
                [(m["role"], m["content"]) for m in state.messages],
                [("system", "sys"), ("user", "hi"), ("assistant", "old reply")],
            )
            self.assertEqual(state.session_log, log)

    def test_save_does_not_mutate_live_thread(self):
        from lmloop.entry.repl import _cmd_save

        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / "s.jsonl"
            log.write_text("")
            original = [
                {"role": "system", "content": "sys"},
                {"role": "user", "content": "hi"},
                {"role": "assistant", "content": "old reply"},
            ]
            state = self._state(original, log)
            seen = []

            def fake_act(cfg, model, messages, **kwargs):
                seen.append(bool(kwargs.get("no_tools")))
                messages.append({"role": "assistant", "content": "checkpoint body"})
                return messages

            with patch("lmloop.loop.agent.act", side_effect=fake_act), \
                 patch("lmloop.loop.skills.system_prompt", return_value="sys"), \
                 patch("lmloop.memory.project_dir", return_value=Path(d)), \
                 redirect_stdout(io.StringIO()):
                _cmd_save(state, "title", lambda _: False)

            self.assertEqual(seen, [True])
            self.assertEqual(state.messages, original)
            self.assertEqual(state.session_log, log)
            cps = list((Path(d) / "checkpoints").glob("*.md"))
            self.assertEqual(len(cps), 1)
            self.assertIn("checkpoint body", cps[0].read_text())

    def test_compact_does_not_mutate_until_confirm(self):
        from lmloop.entry.repl import _cmd_compact

        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / "s.jsonl"
            log.write_text("")
            original = [
                {"role": "system", "content": "sys"},
                {"role": "user", "content": "keep me"},
                {"role": "assistant", "content": "ok"},
            ]
            state = self._state(original, log)

            def fake_act(cfg, model, messages, **kwargs):
                messages.append({"role": "assistant", "content": "## Goal\nDone."})
                return messages

            with patch("lmloop.loop.agent.act", side_effect=fake_act), \
                 patch("lmloop.loop.skills.system_prompt", return_value="sys"), \
                 patch("lmloop.entry.repl.skills.load_skill", return_value="# Skill: compact"), \
                 patch("lmloop.memory.project_dir", return_value=Path(d)), \
                 patch("lmloop.entry.repl.ask_yes_no", return_value=False), \
                 redirect_stdout(io.StringIO()):
                _cmd_compact(state, "", lambda _: False)

            self.assertEqual(state.messages, original)

    def test_compact_replace_starts_new_log(self):
        from lmloop.entry.repl import _cmd_compact

        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / "s.jsonl"
            log.write_text("")
            original = [
                {"role": "system", "content": "sys"},
                {"role": "user", "content": "keep me"},
                {"role": "assistant", "content": "ok"},
            ]
            state = self._state(original, log)

            def fake_act(cfg, model, messages, **kwargs):
                messages.append({"role": "assistant", "content": "## Goal\nDone."})
                return messages

            with patch("lmloop.loop.agent.act", side_effect=fake_act), \
                 patch("lmloop.loop.skills.system_prompt", return_value="sys"), \
                 patch("lmloop.entry.repl.skills.load_skill", return_value="# Skill: compact"), \
                 patch("lmloop.memory.project_dir", return_value=Path(d)), \
                 patch("lmloop.entry.repl.ask_yes_no", return_value=True), \
                 redirect_stdout(io.StringIO()):
                _cmd_compact(state, "", lambda _: False)

            self.assertNotEqual(state.session_log, log)
            self.assertIn("compacted", state.messages[1]["content"])
            self.assertIn("Done.", state.messages[1]["content"])
            logged = state.session_log.read_text()
            self.assertIn("compacted", logged)
            self.assertNotIn("keep me", logged)

    def test_compact_uses_live_messages_not_undone_log(self):
        from lmloop.entry.repl import _cmd_compact, _cmd_undo
        import json

        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / "s.jsonl"
            rows = [
                {"role": "user", "content": "first"},
                {"role": "assistant", "content": "one"},
                {"role": "user", "content": "undo me"},
                {"role": "assistant", "content": "two"},
            ]
            with log.open("w") as f:
                for r in rows:
                    f.write(json.dumps(r) + "\n")
            state = self._state(
                [{"role": "system", "content": "sys"}] + rows, log,
            )
            captured = {}

            def fake_act(cfg, model, messages, **kwargs):
                captured["task"] = messages[-1]["content"]
                messages.append({"role": "assistant", "content": "summary"})
                return messages

            with patch("lmloop.loop.agent.act", side_effect=fake_act), \
                 patch("lmloop.loop.skills.system_prompt", return_value="sys"), \
                 patch("lmloop.entry.repl.skills.load_skill", return_value="# Skill: compact"), \
                 patch("lmloop.memory.project_dir", return_value=Path(d)), \
                 patch("lmloop.entry.repl.ask_yes_no", return_value=False), \
                 redirect_stdout(io.StringIO()):
                _cmd_undo(state, "")
                _cmd_compact(state, "", lambda _: False)

            self.assertNotIn("undo me", captured["task"])
            self.assertIn("first", captured["task"])

    def test_new_clears_thinking_history(self):
        from lmloop.entry.repl import _cmd_new

        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / "s.jsonl"
            log.write_text("")
            state = self._state([{"role": "system", "content": "sys"}], log)
            state.push_thinking("old thoughts")
            with patch("lmloop.entry.repl.skills.system_prompt", return_value="sys"), \
                 patch("lmloop.memory.project_dir", return_value=Path(d)), \
                 redirect_stdout(io.StringIO()):
                _cmd_new(state, "")
            self.assertEqual(state.thinking_history, [])


class MemoryMineAndUntilTests(unittest.TestCase):
    def _state(self, root: Path, log: Path, messages=None):
        from lmloop.entry.repl import SessionState
        from lmloop.ui import Console, fresh_stats
        return SessionState(
            cfg={},
            model="m",
            messages=messages or [
                {"role": "system", "content": "sys"},
                {"role": "user", "content": "do work"},
                {"role": "assistant", "content": "done"},
            ],
            session_log=log,
            stats=fresh_stats(),
            console=Console(color=False),
        )

    def test_memory_mine_cli_uses_count(self):
        with patch("lmloop.entry.cli.cmd_memory_mine", return_value=0) as mine:
            code = main(["memory", "mine", "5"])
        self.assertEqual(code, 0)
        self.assertEqual(mine.call_args[0][1], 5)

    def test_memory_mine_cli_rejects_bad_count(self):
        from lmloop.entry.cli import cmd_memory

        cases = (
            ["memory", "mine", "foo"],
            ["memory", "mine", "0"],
            ["memory", "mine", "3", "extra"],
            ["retro", "nope"],
        )
        for argv in cases:
            with self.subTest(argv=argv):
                with patch("lmloop.entry.cli.cmd_memory_mine") as mine:
                    err = io.StringIO()
                    with redirect_stderr(err), redirect_stdout(io.StringIO()):
                        code = main(argv)
                self.assertEqual(code, 1)
                mine.assert_not_called()
                self.assertIn("usage:", err.getvalue())
        # Direct call covers the helper without argparse.
        err = io.StringIO()
        with redirect_stderr(err), redirect_stdout(io.StringIO()):
            self.assertEqual(cmd_memory({}, ["mine", "x"], Console(color=False)), 1)

    def test_retro_cli_alias_hints_and_mines(self):
        with patch("lmloop.entry.cli.cmd_memory_mine", return_value=0) as mine:
            buf = io.StringIO()
            with redirect_stdout(buf):
                code = main(["retro"])
        self.assertEqual(code, 0)
        self.assertEqual(mine.call_args[0][1], 3)
        self.assertIn("memory mine", buf.getvalue())

    def test_memory_mine_n_uses_prior_files(self):
        from lmloop.entry.repl import _cmd_memory_mine
        import json

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            sessions = root / "sessions"
            sessions.mkdir()
            prior1 = sessions / "20250814-010000.jsonl"
            prior2 = sessions / "20250814-020000.jsonl"
            current = sessions / "20250814-030000.jsonl"
            for p, text in ((prior1, "one"), (prior2, "two")):
                p.write_text(json.dumps({"role": "user", "content": text}) + "\n")
            current.write_text("")
            state = self._state(root, current)
            with patch("lmloop.entry.repl.mine_sessions", return_value=0) as mine, \
                 patch("lmloop.memory.project_dir", return_value=root), \
                 redirect_stdout(io.StringIO()):
                _cmd_memory_mine(state, 2, lambda _: False)
            mine.assert_called_once()
            paths = mine.call_args[0][2]
            self.assertEqual([p.resolve() for p in paths], [prior1.resolve(), prior2.resolve()])

    def test_memory_mine_reports_failure(self):
        from lmloop.entry.repl import _cmd_memory_mine

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            log = root / "s.jsonl"
            log.write_text("")
            state = self._state(root, log)
            err = io.StringIO()
            with patch("lmloop.entry.repl.mine_sessions", return_value=1), \
                 redirect_stdout(io.StringIO()), redirect_stderr(err):
                _cmd_memory_mine(state, None, lambda _: False)
            self.assertIn("memory mine did not finish", err.getvalue())
            self.assertEqual(len(state.messages), 3)

    def test_mine_sessions_requires_recall_memory(self):
        from lmloop.capabilities import tools
        from lmloop.entry.repl import mine_sessions

        hints = []
        console = Console(color=False)
        console.hint = lambda msg: hints.append(msg)
        display = Mock()
        display.for_isolated.return_value = {
            "echo": lambda *a, **k: None,
            "echo_status": lambda *a, **k: None,
            "context_limit": 8192,
            "context_reserve": 4096,
            "workspace_root": Path.cwd(),
        }
        session_log = Path(tempfile.gettempdir()) / "mine-test.jsonl"
        refuse_msgs = [
            {"role": "user", "content": "task"},
            {"role": "assistant", "content": "cannot mine"},
        ]
        ok_msgs = [
            {"role": "user", "content": "task"},
            {
                "role": "assistant",
                "tool_calls": [{"function": {"name": "recall_memory", "arguments": "{}"}}],
            },
            {"role": "assistant", "content": "saved nothing"},
        ]
        with patch("lmloop.entry.repl.skills.load_skill", return_value="# retro"), \
             patch("lmloop.entry.repl.loop_mod.isolated_act") as iso:
            iso.return_value = (refuse_msgs, session_log)
            rc = mine_sessions(
                {"confirm_shell": False}, "m", None, console, lambda _: False,
                transcript="transcript", display=display,
            )
            self.assertEqual(rc, 1)
            self.assertEqual(iso.call_args.kwargs.get("tool_only"), tools.MINE_TOOLS)
            self.assertFalse(any("learnings →" in h for h in hints))

            hints.clear()
            iso.return_value = (ok_msgs, session_log)
            with patch("lmloop.memory.learnings_file", return_value=Path("/tmp/learnings.jsonl")):
                rc = mine_sessions(
                    {"confirm_shell": False}, "m", None, console, lambda _: False,
                    transcript="transcript", display=display,
                )
            self.assertEqual(rc, 0)
            self.assertTrue(any("learnings →" in h for h in hints))

    def test_memory_audit_leaves_live_thread(self):
        from lmloop.entry.repl import _build_slash_commands, _cmd_memory

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            log = root / "s.jsonl"
            log.write_text("")
            state = self._state(root, log)
            before = list(state.messages)

            def fake_iso(_state, text, _gate, *, log_label, **_kwargs):
                self.assertEqual(log_label, "/memory audit")
                self.assertIn("Task: tidy", text)
                return [{"role": "assistant", "content": "audited"}]

            with patch("lmloop.entry.repl._isolated_act", side_effect=fake_iso), \
                 patch("lmloop.entry.repl.skills.load_skill", return_value="# Skill: learn"), \
                 patch("lmloop.memory.knowledge_graph.record_skill_use") as recorded, \
                 redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                _cmd_memory(state, "audit tidy", lambda _: False)
                learn = next(c for c in _build_slash_commands(lambda _: False) if c.name == "/learn")
                learn.handler(state, "tidy")
            self.assertEqual(state.messages, before)
            self.assertEqual(recorded.call_count, 2)

    def test_until_cli_runs_goal(self):
        fake = Mock()
        fake.path = Path("/tmp/until.jsonl")
        fake.is_paused.return_value = False
        fake.outcome.return_value = "pass"
        with patch("lmloop.entry.cli.server.ensure_server", return_value="m"), \
             patch("lmloop.entry.cli.loop_mod.UntilRun.create", return_value=fake) as create, \
             patch("lmloop.entry.cli.loop_mod.run_until") as run, \
             patch("lmloop.entry.cli.loop_mod.UntilRun.load", return_value=fake), \
             patch("sys.stdin.isatty", return_value=False), \
             redirect_stdout(io.StringIO()):
            code = main(["until", "--check", "true", "green"])
        self.assertEqual(code, 0)
        create.assert_called_once_with(
            "green", checks=("true",), keeps=(), until_control="off",
        )
        run.assert_called_once()

    def test_until_empty_resumes_open_run(self):
        fake = Mock()
        fake.path = Path("/tmp/until.jsonl")
        fake.is_paused.return_value = True
        fake.outcome.return_value = "paused"
        with patch("lmloop.entry.cli.server.ensure_server", return_value="m"), \
             patch("lmloop.entry.cli.loop_mod.latest_open_until_run", return_value=fake), \
             patch("lmloop.entry.cli.loop_mod.run_until") as run, \
             patch("lmloop.entry.cli.loop_mod.UntilRun.load", return_value=fake), \
             patch("sys.stdin.isatty", return_value=False), \
             redirect_stdout(io.StringIO()):
            code = main(["until"])
        self.assertEqual(code, 3)
        run.assert_called_once()

    def test_until_cli_tty_enters_repl(self):
        fake = Mock()
        fake.path = Path("/tmp/until.jsonl")
        fake.is_paused.return_value = False
        with patch("lmloop.entry.cli.server.ensure_server", return_value="m"), \
             patch("lmloop.entry.cli.loop_mod.UntilRun.create", return_value=fake), \
             patch("lmloop.entry.cli.loop_mod.run_until"), \
             patch("lmloop.entry.cli.loop_mod.UntilRun.load", return_value=fake), \
             patch("lmloop.entry.cli.loop_mod.superseded_until_hint", return_value=None), \
             patch("sys.stdin.isatty", return_value=True), \
             patch("lmloop.entry.cli.run_repl", return_value=0) as repl, \
             redirect_stdout(io.StringIO()):
            code = main(["until", "green"])
        self.assertEqual(code, 0)
        repl.assert_called_once()
        self.assertIs(repl.call_args.kwargs["until_run"], fake)

    def test_until_empty_errors_without_open_run(self):
        err = io.StringIO()
        with patch("lmloop.entry.cli.loop_mod.latest_open_until_run", return_value=None), \
             redirect_stderr(err), redirect_stdout(io.StringIO()):
            code = main(["until"])
        self.assertEqual(code, 1)
        self.assertIn("usage", err.getvalue())

    def test_continue_resumes_paused_until(self):
        from lmloop.loop import UntilRun
        from lmloop.entry.repl import _cmd_continue

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            with patch("lmloop.loop.project_dir", return_value=root), \
                 patch("lmloop.memory.project_dir", return_value=root):
                run = UntilRun.create("ship it")
                run.append("pause", "paused")
            log = root / "s.jsonl"
            log.write_text("")
            state = self._state(root, log)
            state.until_run = run.path
            with patch("lmloop.entry.repl._advance_until") as adv, \
                 redirect_stdout(io.StringIO()):
                _cmd_continue(state, "", lambda _: False)
            adv.assert_called_once()
            self.assertEqual(adv.call_args[0][1].path, run.path)

    def test_continue_without_until_runs_turn(self):
        from lmloop.entry.repl import _cmd_continue

        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / "s.jsonl"
            log.write_text("")
            state = self._state(Path(d), log)
            with patch("lmloop.entry.repl._run_turn") as turn, \
                 redirect_stdout(io.StringIO()):
                _cmd_continue(state, "", lambda _: False)
            turn.assert_called_once()

    def test_until_appends_handoff_to_live_thread(self):
        from lmloop.loop import UntilRun
        from lmloop.entry.repl import attach_until_result
        from lmloop.core.status import MSG_UNTIL_FOLLOWUP

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            log = root / "s.jsonl"
            log.write_text("")
            with patch("lmloop.loop.project_dir", return_value=root), \
                 patch("lmloop.memory.project_dir", return_value=root):
                run = UntilRun.create("ship it")
                run.append("eval", "pass", handoff="wrote findings.md")
                run.append("done", "pass")
                state = self._state(root, log)
                prior = len(state.messages)
                with redirect_stdout(io.StringIO()):
                    attach_until_result(state, run)
            self.assertEqual(len(state.messages), prior + 2)
            self.assertIn("ship it", state.messages[-2]["content"])
            self.assertIn("wrote findings.md", state.messages[-2]["content"])
            self.assertEqual(state.messages[-1]["content"], MSG_UNTIL_FOLLOWUP)
            self.assertIsNone(state.until_run)


    def test_graph_propose_prints_draft(self):
        out = io.StringIO()
        with patch("lmloop.entry.cli.server.ensure_server", return_value="m"), \
             patch("lmloop.entry.cli.graph_mod.propose_graph_draft", return_value="name: demo\n"), \
             patch("lmloop.entry.cli.graph_mod.diff_proposed_graph", return_value="--- diff"), \
             patch("sys.stdin.isatty", return_value=False), \
             redirect_stdout(out):
            code = main(["graph", "propose", "demo"])
        self.assertEqual(code, 0)
        text = out.getvalue()
        self.assertIn("--- diff", text)
        self.assertIn("name: demo", text)
        self.assertIn("non-interactive", text)

    def test_graph_propose_saves_only_on_yes(self):
        from lmloop.entry.cli import offer_proposed_graph

        console = Console(color=False)
        with patch("lmloop.entry.cli.graph_mod.propose_graph_draft", return_value="name: demo\n"), \
             patch("lmloop.entry.cli.graph_mod.diff_proposed_graph", return_value="--- diff"), \
             patch("lmloop.entry.cli.ask_yes_no", return_value=False), \
             patch("lmloop.entry.cli.graph_mod.save_proposed_graph") as save, \
             patch("sys.stdin.isatty", return_value=True), \
             redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            code = offer_proposed_graph({}, "m", "demo", console)
        self.assertEqual(code, 0)
        save.assert_not_called()

        with patch("lmloop.entry.cli.graph_mod.propose_graph_draft", return_value="name: demo\n"), \
             patch("lmloop.entry.cli.graph_mod.diff_proposed_graph", return_value="--- diff"), \
             patch("lmloop.entry.cli.ask_yes_no", return_value=True), \
             patch("lmloop.entry.cli.graph_mod.save_proposed_graph", return_value=Path("/tmp/demo.md")) as save, \
             patch("sys.stdin.isatty", return_value=True), \
             redirect_stdout(io.StringIO()):
            code = offer_proposed_graph({}, "m", "demo", console)
        self.assertEqual(code, 0)
        save.assert_called_once()

    def test_graph_rejects_extra_name_tokens(self):
        err = io.StringIO()
        with redirect_stderr(err), redirect_stdout(io.StringIO()):
            code = main(["graph", "company", "extra"])
        self.assertEqual(code, 1)
        self.assertIn("usage: lmloop graph <name>", err.getvalue())

    def test_repl_graph_propose_uses_shared_offer(self):
        from lmloop.entry.repl import _cmd_graph

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            log = root / "s.jsonl"
            log.write_text("")
            state = self._state(root, log)
            with patch("lmloop.entry.cli.offer_proposed_graph", return_value=0) as offer, \
                 redirect_stdout(io.StringIO()):
                self.assertTrue(_cmd_graph(state, "propose demo", lambda _: False))
            offer.assert_called_once()
            self.assertEqual(offer.call_args[0][2], "demo")

    def test_graph_cli_requires_name_or_open_run(self):
        err = io.StringIO()
        with patch("lmloop.entry.cli.graph_mod.latest_open_graph_run", return_value=None), \
             patch("lmloop.entry.cli.graph_mod.list_graphs", return_value=["company"]), \
             redirect_stderr(err), redirect_stdout(io.StringIO()):
            code = main(["graph"])
        self.assertEqual(code, 1)
        self.assertIn("usage", err.getvalue())

    def test_graph_empty_resumes_open_run(self):
        fake = Mock()
        fake.path = Path("/tmp/graphs/company/run.jsonl")
        fake.name = "company"
        fake.is_paused.return_value = True
        fake.outcome.return_value = "paused"
        defn = Mock()
        with patch("lmloop.entry.cli.server.ensure_server", return_value="m"), \
             patch("lmloop.entry.cli.graph_mod.latest_open_graph_run", return_value=fake), \
             patch("lmloop.entry.cli.graph_mod.load_graph", return_value=defn), \
             patch("lmloop.entry.cli.graph_mod.run_graph") as run, \
             patch("lmloop.entry.cli.graph_mod.GraphRun.load", return_value=fake), \
             patch("sys.stdin.isatty", return_value=False), \
             redirect_stdout(io.StringIO()):
            code = main(["graph"])
        self.assertEqual(code, 3)
        run.assert_called_once()

    def test_graph_cli_runs_named(self):
        fake = Mock()
        fake.path = Path("/tmp/graphs/company/run.jsonl")
        fake.name = "company"
        fake.is_paused.return_value = False
        fake.outcome.return_value = "pass"
        defn = Mock()
        with patch("lmloop.entry.cli.server.ensure_server", return_value="m"), \
             patch("lmloop.entry.cli.graph_mod.load_graph", return_value=defn), \
             patch("lmloop.entry.cli.graph_mod.GraphRun.create", return_value=fake) as create, \
             patch("lmloop.entry.cli.graph_mod.superseded_graph_hint", return_value=None), \
             patch("lmloop.entry.cli.graph_mod.run_graph") as run, \
             patch("lmloop.entry.cli.graph_mod.GraphRun.load", return_value=fake), \
             patch("sys.stdin.isatty", return_value=False), \
             redirect_stdout(io.StringIO()):
            code = main(["graph", "company"])
        self.assertEqual(code, 0)
        create.assert_called_once_with("company")
        run.assert_called_once()

    def test_continue_resumes_graph_over_until(self):
        from lmloop.graph import GraphRun
        from lmloop.loop import UntilRun
        from lmloop.entry.repl import _cmd_continue

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            with patch("lmloop.graph.project_dir", return_value=root), \
                 patch("lmloop.loop.project_dir", return_value=root), \
                 patch("lmloop.memory.project_dir", return_value=root):
                grun = GraphRun.create("company")
                grun.append("pause", "paused", node="ceo")
                urun = UntilRun.create("ship it")
                urun.append("pause", "paused")
            log = root / "s.jsonl"
            log.write_text("")
            state = self._state(root, log)
            state.graph_run = grun.path
            state.until_run = urun.path
            with patch("lmloop.entry.repl.graph_mod.load_graph") as load, \
                 patch("lmloop.entry.repl._advance_graph") as adv, \
                 redirect_stdout(io.StringIO()):
                _cmd_continue(state, "", lambda _: False)
            load.assert_called_once_with("company")
            adv.assert_called_once()
            self.assertEqual(adv.call_args[0][1].path, grun.path)


class EvalCliTests(unittest.TestCase):
    def test_eval_json_writes_report(self):
        import json

        from lmloop.harness.evals import EvalStats
        from lmloop.flow.workflow import FlowStats

        stats = EvalStats(events=2, features={"cli.command": 2})
        flow = FlowStats(until_runs=1)
        with tempfile.TemporaryDirectory() as d:
            report = Path(d) / "last_report.json"
            out = io.StringIO()
            with patch("lmloop.harness.evals.load_stats", return_value=stats), \
                 patch("lmloop.flow.workflow.collect_flow_stats", return_value=flow), \
                 patch("lmloop.harness.evals.last_report_path", return_value=report), \
                 redirect_stdout(out):
                code = main(["eval", "--json"])
            self.assertEqual(code, 0)
            payload = json.loads(out.getvalue())
            self.assertEqual(payload["events"], 2)
            self.assertIn("gaps", payload)
            self.assertIn("flow", payload)
            self.assertEqual(json.loads(report.read_text(encoding="utf-8"))["events"], 2)

    def test_eval_design_doc_alias(self):
        from lmloop.harness.evals import EvalStats
        from lmloop.flow.workflow import FlowStats

        with tempfile.TemporaryDirectory() as d:
            report = Path(d) / "last_report.json"
            out = io.StringIO()
            with patch("lmloop.harness.evals.load_stats", return_value=EvalStats()), \
                 patch("lmloop.flow.workflow.collect_flow_stats", return_value=FlowStats()), \
                 patch("lmloop.harness.evals.last_report_path", return_value=report), \
                 redirect_stdout(out):
                code = main(["eval", "--design-doc"])
        self.assertEqual(code, 0)
        text = out.getvalue()
        self.assertIn("lmloop eval --json", text)
        self.assertNotIn("--gaps-json", text)

    def test_eval_rejects_unknown_flag(self):
        err = io.StringIO()
        with redirect_stderr(err), redirect_stdout(io.StringIO()):
            code = main(["eval", "--nope"])
        self.assertEqual(code, 1)
        self.assertIn("usage:", err.getvalue())

    def test_eval_rejects_combined_modes(self):
        err = io.StringIO()
        with redirect_stderr(err), redirect_stdout(io.StringIO()):
            code = main(["eval", "--json", "--design"])
        self.assertEqual(code, 1)
        self.assertIn(
            "usage: lmloop eval [--json | --design | --abstention | "
            "--gate commit|pr|nightly|harness-adopt | --harness-report [--run PATH] | "
            "--drain | --inbox]",
            err.getvalue(),
        )

    def test_flow_json_and_text(self):
        import json

        from lmloop.flow.workflow import FlowStats

        flow = FlowStats(until_runs=2, until_pass=1)
        out = io.StringIO()
        with patch("lmloop.flow.workflow.collect_flow_stats", return_value=flow), \
             redirect_stdout(out):
            code = main(["flow", "--json"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out.getvalue())["until_runs"], 2)

        out = io.StringIO()
        with patch("lmloop.flow.workflow.collect_flow_stats", return_value=flow), \
             redirect_stdout(out):
            code = main(["flow"])
        self.assertEqual(code, 0)
        self.assertIn("lmloop flow", out.getvalue())

        err = io.StringIO()
        with redirect_stderr(err), redirect_stdout(io.StringIO()):
            code = main(["flow", "--json", "extra"])
        self.assertEqual(code, 1)
        self.assertIn("usage:", err.getvalue())

    def test_repl_flow_prints_text_and_json(self):
        import json

        from lmloop.entry.repl import SessionState, _cmd_flow
        from lmloop.ui import fresh_stats
        from lmloop.flow.workflow import FlowStats

        flow = FlowStats(until_runs=1, until_pass=1)
        with tempfile.TemporaryDirectory() as d:
            state = SessionState(
                cfg={"until_max_steps": 12},
                model="m",
                messages=[],
                session_log=Path(d) / "s.jsonl",
                stats=fresh_stats(),
                console=Console(color=False),
            )
            out = io.StringIO()
            with patch("lmloop.flow.workflow.collect_flow_stats", return_value=flow), \
                 redirect_stdout(out):
                self.assertTrue(_cmd_flow(state, ""))
            self.assertIn("lmloop flow", out.getvalue())
            out = io.StringIO()
            with patch("lmloop.flow.workflow.collect_flow_stats", return_value=flow), \
                 redirect_stdout(out):
                self.assertTrue(_cmd_flow(state, "--json"))
            self.assertEqual(json.loads(out.getvalue())["until_runs"], 1)
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertTrue(_cmd_flow(state, "--json extra"))
            self.assertIn("usage:", out.getvalue())


class RegistryTests(unittest.TestCase):
    def test_every_slash_meta_has_a_handler(self):
        from lmloop.core.commands import slash_command_metas
        cmds = _build_slash_commands(lambda _: False)
        names = {c.name.lstrip("/") for c in cmds}
        for meta in slash_command_metas():
            self.assertIn(meta.name, names, f"missing handler for /{meta.name}")

    def test_cli_subcommands_match_registry(self):
        from lmloop.entry.cli import cli_handlers
        from lmloop.core.commands import cli_subcommand_names
        self.assertEqual(set(cli_subcommand_names()), set(cli_handlers()))

    def test_completion_script_lists_cli_stems(self):
        from lmloop.core.commands import cli_subcommand_names
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["completion", "zsh"])
        self.assertEqual(code, 0)
        script = out.getvalue()
        for name in cli_subcommand_names():
            self.assertIn(f"'{name}:", script)
        self.assertIn("compadd - --json --design --design-doc", script)
        self.assertIn("compadd - propose", script)
        self.assertIn("compadd - --json", script)


class MemoryInspectTests(unittest.TestCase):
    def _console(self):
        return Console(color=False)

    def test_cli_memory_list_and_decisions_and_dump(self):
        from lmloop.entry.cli import cmd_memory
        from lmloop import memory as memory_mod

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            with patch("lmloop.memory.project_dir", return_value=root):
                for i in range(6):
                    memory_mod.add_learning(f"tip {i}", key=f"tip-{i}", confidence=9 - i)
                memory_mod.add_decision("ship stdlib", rationale="no extra deps")
                buf = io.StringIO()
                with redirect_stdout(buf):
                    self.assertEqual(cmd_memory({}, ["list"], self._console()), 0)
                listed = buf.getvalue()
                self.assertIn("[Mem:", listed)
                self.assertIn("Learnings", listed)
                self.assertIn("Decisions", listed)
                self.assertEqual(sum(1 for i in range(6) if f"tip-{i}" in listed), 5)
                self.assertIn("tip 0", listed)
                buf = io.StringIO()
                with redirect_stdout(buf):
                    self.assertEqual(cmd_memory({}, ["decisions"], self._console()), 0)
                decisions = buf.getvalue()
                self.assertIn("Decisions", decisions)
                self.assertIn("ship stdlib", decisions)
                self.assertIn("why: no extra deps", decisions)
                buf = io.StringIO()
                with redirect_stdout(buf):
                    self.assertEqual(cmd_memory({}, ["dump"], self._console()), 0)
                dumped = buf.getvalue()
                self.assertIn("Learnings", dumped)
                self.assertIn("tip-0", dumped)
                self.assertIn("Decisions", dumped)
                self.assertIn("ship stdlib", dumped)
                self.assertNotIn("<<<untrusted-memory>>>", dumped)
                buf = io.StringIO()
                with redirect_stdout(buf):
                    self.assertEqual(cmd_memory({"use_graph": False}, ["kg"], self._console()), 0)
                self.assertIn("use_graph true", buf.getvalue())
                buf = io.StringIO()
                with redirect_stdout(buf):
                    self.assertEqual(cmd_memory({"use_graph": False}, ["graph"], self._console()), 0)
                self.assertIn("deprecated", buf.getvalue().lower())

    def test_repl_memory_list_is_not_a_query(self):
        from lmloop.entry.repl import SessionState, _cmd_memory
        from lmloop import memory as memory_mod
        from lmloop.ui import fresh_stats

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            log = root / "s.jsonl"
            log.write_text("")
            with patch("lmloop.memory.project_dir", return_value=root):
                memory_mod.add_learning("the list command", key="not-a-verb", confidence=9)
                state = SessionState(
                    cfg={},
                    model="m",
                    messages=[{"role": "system", "content": "s"}],
                    session_log=log,
                    stats=fresh_stats(),
                    console=self._console(),
                )
                buf = io.StringIO()
                with redirect_stdout(buf):
                    _cmd_memory(state, "list", lambda _: False)
                out = buf.getvalue()
                self.assertIn("[Mem:", out)
                self.assertIn("not-a-verb", out)
                self.assertIn("the list command", out)
                self.assertNotIn("(no learnings", out)

    def test_repl_stats_includes_hud(self):
        from lmloop.entry.repl import SessionState, _cmd_stats
        from lmloop import memory as memory_mod
        from lmloop.ui import fresh_stats

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            log = root / "s.jsonl"
            log.write_text("")
            with patch("lmloop.memory.project_dir", return_value=root):
                memory_mod.add_learning("keep it", key="keep")
                state = SessionState(
                    cfg={},
                    model="m",
                    messages=[{"role": "system", "content": "s"}],
                    session_log=log,
                    stats=fresh_stats(),
                    console=self._console(),
                )
                buf = io.StringIO()
                with redirect_stdout(buf):
                    _cmd_stats(state, "")
                out = buf.getvalue()
                self.assertIn(
                    "[Mem: 1 learning | 0 decisions | graph: off | checkpoint: no]",
                    out,
                )
                self.assertIn("graph", out)
                self.assertIn("checkpoint", out)

    def test_repl_context_lists_files_then_durable_memory(self):
        from lmloop.entry.repl import SessionState, _cmd_context, _cmd_memory_dump
        from lmloop import memory as memory_mod
        from lmloop.capabilities.tools import read_file
        from lmloop.ui import fresh_stats

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            log = root / "s.jsonl"
            log.write_text("")
            (root / "notes.md").write_text("hello\n")
            body = read_file("notes.md", workspace_root=root)
            with patch("lmloop.memory.project_dir", return_value=root):
                memory_mod.add_learning("keep", key="keep")
                state = SessionState(
                    cfg={},
                    model="m",
                    messages=[
                        {"role": "system", "content": "s"},
                        {
                            "role": "assistant",
                            "tool_calls": [{
                                "id": "c1",
                                "function": {
                                    "name": "read_file",
                                    "arguments": '{"path": "notes.md"}',
                                },
                            }],
                        },
                        {"role": "tool", "tool_call_id": "c1", "content": body},
                    ],
                    session_log=log,
                    stats=fresh_stats(),
                    console=self._console(),
                    workspace_root=root.resolve(),
                )
                buf_dump = io.StringIO()
                with redirect_stdout(buf_dump):
                    _cmd_memory_dump(state)
                buf_ctx = io.StringIO()
                with redirect_stdout(buf_ctx):
                    _cmd_context(state, "")
                dumped = buf_dump.getvalue()
                ctx = buf_ctx.getvalue()
                self.assertNotIn("Active files", dumped)
                self.assertIn("keep", dumped)
                self.assertNotIn("<<<untrusted-memory>>>", dumped)
                self.assertIn("Active files", ctx)
                self.assertIn("notes.md", ctx)
                self.assertIn("read · lines 1-1 of 1", ctx)
                self.assertIn("Durable memory", ctx)
                self.assertIn(dumped.strip(), ctx)
                self.assertNotEqual(dumped, ctx)

    def test_run_turn_prints_memory_hud(self):
        from lmloop.entry.repl import SessionState, _run_turn
        from lmloop.ui import fresh_stats

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            log = root / "s.jsonl"
            log.write_text("")
            state = SessionState(
                cfg={},
                model="m",
                messages=[{"role": "system", "content": "s"}],
                session_log=log,
                stats=fresh_stats(),
                console=self._console(),
                workspace_root=root.resolve(),
            )
            with patch("lmloop.entry.repl.agent.act", return_value=state.messages), \
                 patch("lmloop.memory.project_dir", return_value=root), \
                 redirect_stdout(io.StringIO()) as out:
                ok = _run_turn(state, "hello", lambda _: False)
            self.assertTrue(ok)
            self.assertIn(
                "[Mem: 0 learnings | 0 decisions | graph: off | checkpoint: no]",
                out.getvalue(),
            )


class SharedSurfaceTests(unittest.TestCase):
    def test_history_cli_honors_count(self):
        from lmloop.core.commands import HISTORY_DEFAULT_CLI

        with patch("lmloop.entry.cli.memory.list_sessions", return_value=[]) as listed, \
             redirect_stdout(io.StringIO()):
            self.assertEqual(main(["history"]), 0)
        listed.assert_called_once_with(limit=HISTORY_DEFAULT_CLI)

        with patch("lmloop.entry.cli.memory.list_sessions", return_value=[]) as listed, \
             redirect_stdout(io.StringIO()):
            self.assertEqual(main(["history", "2"]), 0)
        listed.assert_called_once_with(limit=2)

        err = io.StringIO()
        with redirect_stderr(err), redirect_stdout(io.StringIO()):
            self.assertEqual(main(["history", "foo"]), 1)
        self.assertIn("usage: lmloop history [n]", err.getvalue())

    def test_repl_skill_start_uses_skill_prompt(self):
        from lmloop.entry.repl import run_repl

        with patch("lmloop.entry.repl.server.require_model", return_value="m"), \
             patch("lmloop.entry.repl.project_slug", return_value="demo"), \
             patch("lmloop.entry.repl._fresh_messages", return_value=[{"role": "system", "content": "sys"}]), \
             patch("lmloop.entry.repl.memory.new_session_log", return_value=Path("/tmp/s.jsonl")), \
             patch("lmloop.core.usage.record"), \
             patch("lmloop.entry.repl.skills.skill_prompt", return_value="BODY\n\nTask: tidy") as prompt, \
             patch("lmloop.entry.repl._run_turn") as turn, \
             patch("sys.stdin.isatty", return_value=False), \
             redirect_stdout(io.StringIO()):
            code = run_repl({"color": False}, skill="review", first_task="tidy")
        self.assertEqual(code, 0)
        prompt.assert_called_once_with("review", "tidy", public_only=True)
        self.assertIn("Task: tidy", turn.call_args[0][1])

    def test_reconcile_reports_incomplete_on_both_surfaces(self):
        from lmloop.core.commands import MSG_RECONCILE_INCOMPLETE
        from lmloop.entry.repl import SessionState, _cmd_memory
        from lmloop.ui import fresh_stats

        err = io.StringIO()
        plan = Mock(notice="", error="", prompt="reconcile this")
        with patch("lmloop.entry.cli.knowledge_graph.prepare_reconcile", return_value=plan), \
             patch("lmloop.entry.cli.server.ensure_server", return_value="m"), \
             patch("lmloop.entry.cli.loop_mod.isolated_act", return_value=None), \
             redirect_stderr(err), redirect_stdout(io.StringIO()):
            self.assertEqual(main(["memory", "reconcile"]), 1)
        self.assertIn(MSG_RECONCILE_INCOMPLETE, err.getvalue())

        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / "s.jsonl"
            log.write_text("")
            state = SessionState(
                cfg={},
                model="m",
                messages=[{"role": "system", "content": "sys"}],
                session_log=log,
                stats=fresh_stats(),
                console=Console(color=False),
            )
            err = io.StringIO()
            with patch("lmloop.entry.repl.knowledge_graph.prepare_reconcile", return_value=plan), \
                 patch("lmloop.entry.repl._isolated_act", return_value=None), \
                 redirect_stderr(err), redirect_stdout(io.StringIO()):
                _cmd_memory(state, "reconcile", lambda _: False)
            self.assertIn(MSG_RECONCILE_INCOMPLETE, err.getvalue())
            self.assertEqual(len(state.messages), 1)

    def test_cli_until_headless_exit_codes_and_worktree_delivery(self):
        import os
        import subprocess
        from lmloop.entry.cli import _cli_run_until, cmd_until_cli
        from lmloop.loop import UntilRun

        with tempfile.TemporaryDirectory() as d:
            state = Path(d) / "state"
            state.mkdir()
            with patch("lmloop.loop.project_dir", return_value=state), \
                 patch("lmloop.memory.project_dir", return_value=state), \
                 patch("lmloop.entry.cli.server.get_context_limit", return_value=0), \
                 patch("sys.stdin.isatty", return_value=False), \
                 redirect_stdout(io.StringIO()):
                # Paused run returns exit code 3.
                paused = UntilRun.create("g1")
                paused.append("pause", "paused")
                with patch("lmloop.entry.cli.loop_mod.run_until", return_value=paused):
                    self.assertEqual(
                        _cli_run_until({"until_mine": False}, Console(color=False), paused, model="m"),
                        3,
                    )
                # Blocked (gate no) run returns exit code 2.
                blocked = UntilRun.create("g2")
                blocked.append("gate", "no")
                with patch("lmloop.entry.cli.loop_mod.run_until", return_value=blocked):
                    self.assertEqual(
                        _cli_run_until({"until_mine": False}, Console(color=False), blocked, model="m"),
                        2,
                    )

            # End-to-end --worktree --deliver branch commits cleanly in worktree.
            repo = Path(d) / "repo"
            repo.mkdir()
            for cmd in (
                ["git", "-C", str(repo), "init", "-b", "main"],
                ["git", "-C", str(repo), "config", "user.email", "t@example.com"],
                ["git", "-C", str(repo), "config", "user.name", "t"],
            ):
                subprocess.run(cmd, check=True, capture_output=True)
            (repo / "a.txt").write_text("v1\n")
            subprocess.run(["git", "-C", str(repo), "add", "a.txt"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-m", "init"], check=True, capture_output=True)

            def fake_run_until(cfg, model, *, run, workspace_root=None, **kw):
                self.assertIsNotNone(workspace_root)
                self.assertNotEqual(workspace_root.resolve(), repo.resolve())
                (workspace_root / "delivered.txt").write_text("ok\n")
                run.append("maker", "next", handoff="wrote delivered.txt")
                run.append("done", "pass")
                return run

            prev_cwd = os.getcwd()
            os.chdir(repo)
            try:
                out = io.StringIO()
                with patch("lmloop.loop.project_dir", return_value=state), \
                     patch("lmloop.memory.project_dir", return_value=state), \
                     patch("lmloop.entry.cli._require_model", return_value="m"), \
                     patch("lmloop.entry.cli.server.get_context_limit", return_value=0), \
                     patch("lmloop.entry.cli.loop_mod.run_until", side_effect=fake_run_until), \
                     patch("sys.stdin.isatty", return_value=False), \
                     redirect_stdout(out):
                    code = cmd_until_cli(
                        {"until_mine": False, "until_control": "off"},
                        ["--deliver", "branch", "add delivered.txt"],
                        Console(color=False),
                    )
            finally:
                os.chdir(prev_cwd)
            self.assertEqual(code, 0)
            self.assertIn("until delivered (branch)", out.getvalue())
            # Main checkout remained completely clean.
            self.assertFalse((repo / "delivered.txt").exists())


if __name__ == "__main__":
    unittest.main()
