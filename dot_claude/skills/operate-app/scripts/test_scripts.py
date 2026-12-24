"""Isolated regression tests; no real agents or systemd services are started.

Run with: python3 path/to/scripts/test_scripts.py
"""
import fcntl
import http.server
import json
import os
from datetime import datetime, timedelta
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import threading
import unittest
from zoneinfo import ZoneInfo


FAKE_CLAUDE = r"""
import glob, json, os, sys, time
env = {k: os.environ.get(k) for k in ("CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY")}
assert not os.environ.get("ANTHROPIC_BASE_URL") and not os.environ.get("CLAUDE_CODE_USE_BEDROCK")
open(os.environ["CLAUDE_LOG"], "w").write(json.dumps({"args": sys.argv[1:], "cwd": os.getcwd(), "env": env}))
if os.environ.get("CLAUDE_BANNER"):
    print(os.environ["CLAUDE_BANNER"], flush=True)
time.sleep(float(os.environ.get("CLAUDE_SLEEP", "0")))
if os.environ.get("CLAUDE_WRITE_UPDATE", "1") == "1":
    for d in glob.glob(os.path.join(os.environ["XDG_STATE_HOME"], "operate-app", "*", "updates")):
        with open(os.path.join(d, "update.md"), "a") as f:
            f.write("checked\\n")
# CLAUDE_LIMITED holds usage-limit messages, one per line: each start uses up one.
limits = os.environ["CLAUDE_LOG"] + ".limits"
if not os.path.exists(limits):
    open(limits, "w").write(os.environ.get("CLAUDE_LIMITED", ""))
left = open(limits).read().splitlines()
if left:
    open(limits, "w").write("\\n".join(left[1:]))
    print(left[0])
    sys.exit(1)
print(os.environ.get("CLAUDE_REPORT", "all good"))
sys.exit(int(os.environ.get("CLAUDE_EXIT", "0")))
"""


class ScriptsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="operate-app-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.scripts = self.root / "scripts"
        self.scripts.mkdir()
        source = Path(__file__).resolve().parent
        for name in ("install-timer.sh", "run.sh", "common.sh", "approve.sh", "morning.sh", "trim_settings.py", "watch.py"):
            src = source / name
            if not src.exists():
                src = source / ("executable_" + name)
            dest = self.scripts / name
            shutil.copyfile(src, dest)
            dest.chmod(0o755)
        self.env = dict(os.environ)
        for name in list(self.env):
            if name.startswith("OPERATE_APP_"):
                del self.env[name]
        self.env.update(
            PATH=str(self.bin) + ":" + os.environ["PATH"],
            XDG_CONFIG_HOME=str(self.root / "config"),
            XDG_STATE_HOME=str(self.root / "state"),
            CALL_LOG=str(self.root / "calls"),
            CLAUDE_LOG=str(self.root / "claude.json"),
        )
        self.env.pop("CLAUDE_CODE_OAUTH_TOKEN", None)
        self.env["ANTHROPIC_API_KEY"] = "sk-should-be-dropped"
        (self.root / "config").mkdir()
        self.env_file = self.root / "config/operate-app.env"
        self.env_file.write_text("CLAUDE_CODE_OAUTH_TOKEN=test-token\n")
        self.mock("curl", 'printf "%s\\n" "$*" >> "$CALL_LOG.curl"\n')
        self.mock("systemctl", 'printf "%s\\n" "$*" >> "$CALL_LOG"\nexit "${SYSTEMCTL_EXIT:-0}"\n')
        self.mock("loginctl", "echo yes\n")
        (self.root / "fake_claude.py").write_text(FAKE_CLAUDE)
        self.mock("claude", 'exec python3 "%s" "$@"\n' % (self.root / "fake_claude.py"))
        self.repo = self.make_repo("one/app")

    def mock(self, name, body):
        path = self.bin / name
        path.write_text("#!/bin/sh\n" + body)
        path.chmod(0o755)

    def make_repo(self, name):
        repo = self.root / name
        repo.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        (repo / "docs/ops").mkdir(parents=True)
        (repo / "docs/ops/runbook.md").write_text("# Fixture runbook\n")
        return repo

    def run_script(self, name, *args, **env):
        return subprocess.run(
            [str(self.scripts / name), *map(str, args)],
            env=dict(self.env, **env), capture_output=True, text=True, timeout=8,
        )

    def install(self, *args, repo=None, **env):
        return self.run_script("install-timer.sh", repo or self.repo, *args, **env)

    def run_agent(self, mode="health", repo=None, **env):
        return self.run_script("run.sh", repo or self.repo, mode, **env)

    def state(self):
        return next((self.root / "state/operate-app").iterdir())

    def units(self):
        return self.root / "config/systemd/user"

    def test_dry_uninstall_changes_nothing(self):
        self.assertEqual(self.install().returncode, 0)
        before = {p.name: p.read_bytes() for p in self.units().iterdir()}
        calls = (self.root / "calls").read_bytes()
        result = self.install("--uninstall", "--dry-run")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.units().iterdir()})
        self.assertEqual(calls, (self.root / "calls").read_bytes())

    def test_same_basename_different_repositories_have_distinct_units(self):
        other = self.make_repo("two/app")
        self.assertEqual(self.install().returncode, 0)
        self.assertEqual(self.install(repo=other).returncode, 0)
        self.assertEqual(len(list(self.units().glob("*.timer"))), 4)
        self.assertEqual(self.run_agent().returncode, 0)
        self.assertEqual(self.run_agent(repo=other).returncode, 0)
        self.assertEqual(len(list((self.root / "state/operate-app").iterdir())), 2)

    def test_symlink_uses_same_units_and_state(self):
        alias = self.root / "alias"
        alias.symlink_to(self.repo, target_is_directory=True)
        self.assertEqual(self.install().stdout, self.install(repo=alias).stdout)
        self.assertEqual(self.run_agent().returncode, 0)
        self.assertEqual(self.run_agent(repo=alias).returncode, 0)
        self.assertEqual(len(list((self.root / "state/operate-app").iterdir())), 1)

    def test_invalid_health_intervals_fail_before_mutation(self):
        for value in ("08", "00", "5", "-1", "18446744073709551619", "oops"):
            with self.subTest(value=value):
                result = self.install("--health", value)
                self.assertEqual(result.returncode, 2, result.stderr)
        self.assertFalse((self.root / "calls").exists())
        self.assertFalse(self.units().exists())

    def test_valid_calendars(self):
        for value in (0, 1, 2, 3, 4, 6, 8, 12, 24):
            with self.subTest(value=value):
                result = self.install("--health", value, "--dry-run")
                self.assertEqual(result.returncode, 0, result.stderr)
                for calendar in re.findall(r"^OnCalendar=(.*)$", result.stdout, re.M):
                    checked = subprocess.run(["systemd-analyze", "calendar", calendar], capture_output=True, text=True)
                    self.assertEqual(checked.returncode, 0, checked.stderr)
        self.assertFalse((self.root / "calls").exists())

    def test_units_pass_systemd_parser_with_spaces(self):
        repo = self.make_repo("space here/app name")
        result = self.install(repo=repo)
        self.assertEqual(result.returncode, 0, result.stderr)
        checked = subprocess.run(["systemd-analyze", "--user", "verify", *map(str, self.units().glob("*"))], capture_output=True, text=True)
        self.assertEqual(checked.returncode, 0, checked.stderr)

    def test_unsafe_unit_values_are_rejected(self):
        for char in ('"', "'", "$", "%", "\\", "\n"):
            repo = self.make_repo("special" + char + "/app")
            result = self.install("--dry-run", repo=repo)
            self.assertEqual(result.returncode, 2, repr(char))
        result = self.install("--dry-run", PATH=self.env["PATH"] + ":/tmp/unsafe%path")
        self.assertEqual(result.returncode, 2)
        self.assertFalse((self.root / "calls").exists())

    def test_runs_have_private_separate_transcripts_and_use_checkout(self):
        for _ in range(2):
            result = self.run_agent()
            self.assertEqual(result.returncode, 0, result.stderr)
        logs = list((self.state() / "runs").glob("*.log"))
        self.assertEqual(len(logs), 2)
        self.assertTrue(all(p.stat().st_mode & 0o777 == 0o600 for p in logs))
        self.assertEqual(self.state().stat().st_mode & 0o777, 0o700)
        call = json.loads((self.root / "claude.json").read_text())
        self.assertEqual(call["cwd"], str(self.repo))
        self.assertEqual(call["args"][-4:], ["--permission-mode", "auto", "--permission-prompts", "none"])

    def test_requires_runbook_and_checkout_root(self):
        (self.repo / "docs/ops/runbook.md").unlink()
        for result in (self.run_agent(), self.install("--dry-run"), self.run_agent(repo=self.repo / "docs")):
            self.assertEqual(result.returncode, 2)
        self.assertFalse((self.root / "claude.json").exists())

    def test_permission_bypass_and_raw_arguments_rejected(self):
        for env in ({"OPERATE_APP_PERMISSION_MODE": "bypassPermissions"}, {"OPERATE_APP_CLAUDE_ARGS": "--dangerously-skip-permissions"}):
            self.assertEqual(self.run_agent(**env).returncode, 2)
        self.assertFalse((self.root / "claude.json").exists())

    def test_same_repo_lock_serializes_health_and_daily(self):
        self.assertEqual(self.run_agent().returncode, 0)
        (self.root / "claude.json").unlink()
        with (self.state() / "lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertEqual(self.run_agent("daily").returncode, 0)
        self.assertFalse((self.root / "claude.json").exists())
        self.assertIn("daily skipped", (self.state() / "runs/skipped.log").read_text())

    def test_agent_exit_code_and_timeout_preserved(self):
        self.assertEqual(self.run_agent(CLAUDE_EXIT="7").returncode, 7)
        self.assertEqual(self.run_agent(CLAUDE_SLEEP="5", OPERATE_APP_HEALTH_LIMIT="1s").returncode, 124)
        log = "\n".join(p.read_text() for p in (self.state() / "runs").glob("*.log"))
        self.assertIn("exit=7", log)
        self.assertIn("exit=124", log)

    def test_disabling_health_removes_timer_and_has_no_broken_start_hint(self):
        self.assertEqual(self.install().returncode, 0)
        result = self.install("--health", "0")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(list(self.units().glob("*-health.*")))
        self.assertNotIn("start", result.stdout)

    def test_retention_preserves_newest_logs_with_unusual_state_path(self):
        self.env["XDG_STATE_HOME"] = str(self.root / "state with\nnewline")
        self.assertEqual(self.run_agent().returncode, 0)
        state = next((Path(self.env["XDG_STATE_HOME"]) / "operate-app").iterdir())
        runs = state / "runs"
        for i in range(205):
            log = runs / f"old-{i:03}.log"
            log.write_text("old transcript")
            os.utime(log, (i + 1, i + 1))
        (runs / "skipped.log").write_text("skip history")
        self.assertEqual(self.run_agent().returncode, 0)
        self.assertEqual(len(list(runs.glob("*.log"))), 201)
        self.assertFalse((runs / "old-000.log").exists())
        self.assertTrue((runs / "old-204.log").exists())
        self.assertEqual((runs / "skipped.log").read_text(), "skip history")

    def test_failed_disable_does_not_delete_units(self):
        self.assertEqual(self.install().returncode, 0)
        before = {p.name: p.read_bytes() for p in self.units().iterdir()}
        result = self.install("--uninstall", SYSTEMCTL_EXIT="1")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.units().iterdir()})

    def test_uninstall_preserves_transcripts_and_other_repo_units(self):
        other = self.make_repo("two/app")
        self.assertEqual(self.install().returncode, 0)
        self.assertEqual(self.install(repo=other).returncode, 0)
        self.assertEqual(self.run_agent().returncode, 0)
        self.assertEqual(self.install("--uninstall").returncode, 0)
        self.assertEqual(len(list(self.units().glob("*.timer"))), 2)
        self.assertTrue(list((self.state() / "runs").glob("*.log")))
        self.assertEqual(self.install("--uninstall").returncode, 0)


    def curl_calls(self):
        path = Path(str(self.root / "calls") + ".curl")
        return path.read_text().splitlines() if path.exists() else []

    def test_token_loaded_from_env_file_and_api_key_dropped(self):
        result = self.run_agent()
        self.assertEqual(result.returncode, 0, result.stderr)
        call = json.loads((self.root / "claude.json").read_text())
        self.assertEqual(call["env"], {"CLAUDE_CODE_OAUTH_TOKEN": "test-token", "ANTHROPIC_API_KEY": None})

    def test_missing_token_fails_before_agent_and_pings_fail(self):
        self.env_file.unlink()
        result = self.run_agent(OPERATE_APP_HEARTBEAT_URL="https://hb.example/api/v1/heartbeat/abc")
        self.assertEqual(result.returncode, 78)
        self.assertIn("claude setup-token", result.stderr)
        self.assertFalse((self.root / "claude.json").exists())
        self.assertTrue(self.curl_calls()[-1].endswith("https://hb.example/api/v1/heartbeat/abc/fail"))

    def test_billing_fallback_is_stopped(self):
        banner = ("Warning: the claude.ai login on this machine has ended. This run uses the sign-in "
                  "from ant auth login instead, and its usage is billed to \u201cExample Org\u201d (Claude Console).")
        result = self.run_agent(CLAUDE_BANNER=banner, CLAUDE_SLEEP="6", CLAUDE_WRITE_UPDATE="0")
        self.assertEqual(result.returncode, 79)
        self.assertIn("exit=79", next((self.state() / "runs").glob("*.log")).read_text())

    def test_report_quoting_billing_words_is_not_a_failure(self):
        for report in ("Healthy. Cost review: nothing billed to the Claude Console org.",
                       "Failed to authenticate to GA4, so usage is missing today."):
            with self.subTest(report=report):
                self.assertEqual(self.run_agent(CLAUDE_REPORT=report).returncode, 0)

    def test_auth_failure_after_other_warnings(self):
        report = "\n".join(["MCP server foo failed to connect"] * 9 + ["Failed to authenticate. API Error: 401 Invalid bearer token"])
        self.assertEqual(self.run_agent(CLAUDE_REPORT=report, CLAUDE_EXIT="1", CLAUDE_WRITE_UPDATE="0").returncode, 79)

    def limit_message(self, wait, kind="5-hour", dated=False):
        at = datetime.now(ZoneInfo("America/Los_Angeles")) + wait
        clock = at.strftime("%I:%M%p").lstrip("0").lower()
        day = at.strftime("%b ") + "%d, " % at.day if dated else ""
        return "You've hit your %s limit \u00b7 resets %s%s (America/Los_Angeles) \u00b7 out of usage credits" % (kind, day, clock)

    def run_limited(self, *messages, **env):
        """A daily run whose first attempts end in these messages; long sleeps are recorded, not slept."""
        self.mock("sleep", 'if [ "$1" -gt 5 ]; then echo "$1" >> "$CALL_LOG.sleep"; else exec /bin/sleep "$1"; fi\n')
        result = self.run_agent("daily", CLAUDE_LIMITED="\n".join(messages), OPERATE_APP_HEARTBEAT_URL="https://hb.example/x", **env)
        sleeps = Path(str(self.root / "calls") + ".sleep")
        log = next((self.state() / "runs").glob("*.log")).read_text()
        return result.returncode, sleeps.read_text().split() if sleeps.exists() else [], log

    def test_usage_limit_far_off_has_its_own_code_and_reset_time(self):
        wait = timedelta(days=5)
        code, sleeps, log = self.run_limited(self.limit_message(wait, "Opus", dated=True))
        self.assertEqual((code, sleeps), (81, []))
        self.assertRegex(log, r"usage limit reached; resets=\d{4}-\d\d-\d\dT\d\d:\d\d:00Z; not retrying")
        reset = datetime.fromisoformat(re.search(r"resets=(\S+)Z;", log).group(1) + "+00:00")
        expected = datetime.now(ZoneInfo("UTC")) + wait
        self.assertLess(abs(reset - expected), timedelta(minutes=2))
        self.assertIn("exit=81", log)
        self.assertEqual(self.curl_calls()[-1].split()[-1], "https://hb.example/x/fail")

    def test_usage_limit_is_retried_once_after_the_reset(self):
        code, sleeps, log = self.run_limited(self.limit_message(timedelta(hours=1)))
        self.assertEqual(code, 0, log)
        self.assertEqual(len(sleeps), 1)
        self.assertTrue(3500 < int(sleeps[0]) <= 3600 + 20 * 60, sleeps)
        self.assertIn("cut off by the usage limit", json.loads((self.root / "claude.json").read_text())["args"][1])
        self.assertEqual(self.curl_calls()[-1].split()[-1], "https://hb.example/x")

    def test_usage_limit_is_not_retried_twice(self):
        code, sleeps, log = self.run_limited(*[self.limit_message(timedelta(hours=1))] * 3)
        self.assertEqual((code, len(sleeps)), (81, 1))
        self.assertEqual(log.count("usage limit reached"), 2)

    def test_usage_limit_retry_must_leave_a_quarter_of_the_run_limit(self):
        code, sleeps, _ = self.run_limited(self.limit_message(timedelta(hours=3, minutes=30)))
        self.assertEqual((code, sleeps), (81, []))

    def test_usage_limit_with_an_unreadable_reset_is_not_retried(self):
        for message in ("You\u2019ve hit your weekly limit", "You've hit your 5-hour limit \u00b7 resets 6am (Nowhere/Atall)"):
            with self.subTest(message=message):
                code, sleeps, log = self.run_limited(message)
                self.assertEqual((code, sleeps), (81, []))
                self.assertIn("resets=unknown", log)
            shutil.rmtree(self.root / "state")
            (self.root / "claude.json.limits").unlink()

    def test_update_from_the_cut_off_attempt_does_not_count_for_the_retry(self):
        # The first attempt writes an update, then hits the limit; the second writes none.
        self.mock("claude", 'if [ -e "$CALL_LOG.once" ]; then export CLAUDE_WRITE_UPDATE=0; fi\ntouch "$CALL_LOG.once"\nexec python3 "%s" "$@"\n' % (self.root / "fake_claude.py"))
        code, sleeps, _ = self.run_limited(self.limit_message(timedelta(hours=1)))
        self.assertEqual((code, len(sleeps)), (80, 1))

    def test_report_quoting_the_usage_limit_is_not_a_failure(self):
        report = "You've hit your 5-hour limit, said yesterday's log."
        self.assertEqual(self.run_agent(CLAUDE_REPORT=report).returncode, 0)

    def test_provider_overrides_are_dropped(self):
        env = dict(ANTHROPIC_BASE_URL="https://proxy.example", CLAUDE_CODE_USE_BEDROCK="1")
        self.assertEqual(self.run_agent(**env).returncode, 0)
        self.assertNotIn("Autonomy", json.loads((self.root / "claude.json").read_text())["args"][1])

    def test_run_without_update_fails(self):
        result = self.run_agent(CLAUDE_WRITE_UPDATE="0", OPERATE_APP_HEARTBEAT_URL="https://hb.example/x")
        self.assertEqual(result.returncode, 80)
        self.assertEqual(self.curl_calls()[-1].split()[-1], "https://hb.example/x/fail")

    def test_successful_run_pings_heartbeat(self):
        self.assertEqual(self.run_agent(OPERATE_APP_HEARTBEAT_URL="https://hb.example/x").returncode, 0)
        self.assertEqual(self.curl_calls()[-1].split()[-1], "https://hb.example/x")

    def test_install_writes_token_permission_and_heartbeat(self):
        result = self.install("--heartbeat-url", "https://hb.example/api/v1/heartbeat/abc")
        self.assertEqual(result.returncode, 0, result.stderr)
        daily = next(self.units().glob("*-daily.service")).read_text()
        self.assertIn("EnvironmentFile=-%s" % self.env_file, daily)
        self.assertIn('Environment="OPERATE_APP_PERMISSION_MODE=auto"', daily)
        self.assertIn('Environment="OPERATE_APP_HEARTBEAT_URL=https://hb.example/api/v1/heartbeat/abc"', daily)
        health = next(self.units().glob("*-health.service")).read_text()
        self.assertNotIn("OPERATE_APP_HEARTBEAT_URL", health)

    def test_install_refuses_without_token(self):
        self.env_file.unlink()
        result = self.install()
        self.assertEqual(result.returncode, 2)
        self.assertIn("claude setup-token", result.stderr)
        self.assertFalse(self.units().exists())
        self.assertEqual(self.install("--dry-run").returncode, 0)

    def test_install_rejects_bad_heartbeat_and_permission(self):
        for args in (("--heartbeat-url", "http://hb.example/x"), ("--heartbeat-url", "https://hb.example/x?a=1"),
                     ("--permission-mode", "bypassPermissions")):
            with self.subTest(args=args):
                self.assertEqual(self.install(*args, "--dry-run").returncode, 2)

    def approve(self, *args, repo=None, **env):
        return self.run_script("approve.sh", repo or self.repo, *args, **env)

    def settings_file(self):
        files = list((self.root / "config/operate-app").glob("*.settings.json"))
        return files[0] if files else None

    def test_approve_merge_writes_settings_for_the_permission_check(self):
        subprocess.run(["git", "-C", str(self.repo), "remote", "add", "origin", "https://user:secret@example.com/o/app.git"], check=True)
        result = self.approve("--ship", "merge", "--branch", "main", "--approve", 'Pushing "master" to the prod branch')
        self.assertEqual(result.returncode, 0, result.stderr)
        doc = json.loads(self.settings_file().read_text())
        self.assertEqual(self.settings_file().stat().st_mode & 0o777, 0o600)
        self.assertEqual(doc["autoMode"]["environment"][0], "$defaults")
        self.assertIn("https://example.com/o/app.git", doc["autoMode"]["environment"][1])
        self.assertNotIn("secret", self.settings_file().read_text())
        allow = doc["autoMode"]["allow"]
        self.assertEqual(allow[0], "$defaults")
        self.assertEqual(len(allow), 3)
        self.assertIn("Operate-app merge", allow[1])
        self.assertIn('Pushing "master" to the prod branch', allow[2])
        self.assertNotIn("permissions", doc)  # the classifier still reviews every command

    def test_approve_keeps_earlier_approvals_until_reset(self):
        self.assertEqual(self.approve("--ship", "merge", "--branch", "main", "--approve", "deploy from the prod branch").returncode, 0)
        self.assertEqual(self.approve("--ship", "push", "--branch", "main", "--approve", "deploy from the prod branch").returncode, 0)
        allow = json.loads(self.settings_file().read_text())["autoMode"]["allow"]
        self.assertEqual(sum("deploy from the prod branch" in a for a in allow), 1)
        self.assertEqual(self.approve("--ship", "pr", "--reset").returncode, 0)
        self.assertNotIn("allow", json.loads(self.settings_file().read_text())["autoMode"])
        self.settings_file().write_text("{broken")
        result = self.approve("--ship", "pr")
        self.assertEqual(result.returncode, 2)
        self.assertIn("--reset", result.stderr)
        self.assertEqual(self.approve("--ship", "pr", "--reset").returncode, 0)

    def test_approve_modes(self):
        self.assertEqual(self.approve("--ship", "pr").returncode, 0)
        doc = json.loads(self.settings_file().read_text())
        self.assertNotIn("allow", doc["autoMode"])
        self.assertNotIn("permissions", doc)
        self.assertEqual(self.approve("--ship", "push", "--branch", "main").returncode, 0)
        allow = json.loads(self.settings_file().read_text())["autoMode"]["allow"]
        self.assertTrue(any("Operate-app push" in a and "`main`" in a for a in allow))
        self.assertTrue(any("Operate-app merge" in a for a in allow))

    def test_approve_rejects_bad_input_and_dry_run_writes_nothing(self):
        for args in (("--ship", "yolo"), (), ("--ship", "merge"), ("--ship", "push", "--branch", "a b"),
                     ("--ship", "pr", "--approve", "two\nlines"), ("--ship", "pr", "--approve", " ")):
            with self.subTest(args=args):
                self.assertEqual(self.approve(*args).returncode, 2)
        result = self.approve("--ship", "merge", "--branch", "main", "--dry-run")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Operate-app merge", result.stdout)
        self.assertIsNone(self.settings_file())

    def test_run_passes_settings_and_names_approvals_in_daily_prompt_only(self):
        self.assertEqual(self.run_agent("daily").returncode, 0)
        args = json.loads((self.root / "claude.json").read_text())["args"]
        self.assertNotIn("--settings", args)
        self.assertNotIn("owner has approved", args[1])
        self.assertEqual(self.approve("--ship", "merge", "--branch", "main").returncode, 0)
        self.assertEqual(self.run_agent("daily").returncode, 0)
        args = json.loads((self.root / "claude.json").read_text())["args"]
        self.assertEqual(args[2:4], ["--settings", str(self.settings_file())])
        self.assertIn("owner has approved", args[1])
        self.assertIn("Operate-app merge", args[1])
        self.assertNotIn("$defaults", args[1])
        self.assertEqual(args[-4:], ["--permission-mode", "auto", "--permission-prompts", "none"])
        self.assertIn("settings=%s" % self.settings_file(), "".join(p.read_text() for p in (self.state() / "runs").glob("*.log")))
        # Health runs are read-only: they never see the approvals.
        self.assertEqual(self.run_agent("health").returncode, 0)
        args = json.loads((self.root / "claude.json").read_text())["args"]
        self.assertNotIn("--settings", args)
        self.assertNotIn("owner has approved", args[1])

    def test_trim_file_hides_tools_and_cannot_allow_any(self):
        self.assertEqual(self.approve("--ship", "merge", "--branch", "main").returncode, 0)
        approvals = json.loads(self.settings_file().read_text())
        trim = self.root / "config/operate-app/trim.json"
        narrow = {
            "permissions": {"deny": ["mcp__example__create_*"]}, "enabledPlugins": {"a@b": False},
            "skillOverrides": {"c": "off"}, "deniedMcpServers": [{"serverName": "d"}],
        }
        trim.write_text(json.dumps(narrow))
        for mode, expected in (("daily", {**approvals, **narrow}), ("health", narrow)):
            result = self.run_agent(mode)
            self.assertEqual(result.returncode, 0, result.stderr)
            args = json.loads((self.root / "claude.json").read_text())["args"]
            self.assertEqual(args.count("--settings"), 1)
            self.assertEqual(json.loads(args[args.index("--settings") + 1]), expected)
            self.assertEqual("owner has approved" in args[1], mode == "daily")
        for wider in (
            '{"permissions": {"allow": ["Bash"]}}', '{"permissions": {"deny": [], "defaultMode": "auto"}}',
            '{"autoMode": {}}', '{"enabledPlugins": {"a@b": true}}', '{"enabledPlugins": {"a@b": 0}}',
            '{"skillOverrides": {"c": "on"}}', '{"skillOverrides": {"c": "name-only"}}', '{"hooks": {}}', '[]', '{',
        ):
            with self.subTest(wider=wider):
                trim.write_text(wider)
                # The run goes ahead with exactly the approvals it would have had.
                for mode in ("daily", "health"):
                    result = self.run_agent(mode)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn("ignoring", result.stderr)
                    args = json.loads((self.root / "claude.json").read_text())["args"]
                    if mode == "daily":
                        self.assertEqual(args[args.index("--settings") + 1], str(self.settings_file()))
                    else:
                        self.assertNotIn("--settings", args)

    def test_run_and_approve_agree_on_a_custom_settings_path(self):
        custom = self.root / "elsewhere/approvals.json"
        self.assertEqual(self.approve("--ship", "merge", "--branch", "main", OPERATE_APP_SETTINGS=str(custom)).returncode, 0)
        self.assertIsNone(self.settings_file())
        self.assertEqual(self.run_agent("daily", OPERATE_APP_SETTINGS=str(custom)).returncode, 0)
        args = json.loads((self.root / "claude.json").read_text())["args"]
        self.assertEqual(args[2:4], ["--settings", str(custom)])

    def test_run_refuses_a_broken_settings_file(self):
        self.assertEqual(self.approve("--ship", "pr").returncode, 0)
        self.settings_file().write_text("{not json")
        result = self.run_agent("daily")
        self.assertEqual(result.returncode, 2)
        self.assertIn("approve.sh", result.stderr)
        self.assertFalse((self.root / "claude.json").exists())

    def test_install_ship_writes_settings_and_dry_run_does_not(self):
        for args in (("--ship", "merge", "--dry-run"), ("--ship", "merge")):  # no origin HEAD in the fixture
            self.assertEqual(self.install(*args).returncode, 2)
        self.assertFalse(self.units().exists())
        self.assertFalse((self.root / "calls").exists())
        subprocess.run(["git", "-C", str(self.repo), "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/trunk"], check=True)
        result = self.install("--ship", "merge", "--dry-run")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("`trunk`", result.stdout)
        self.assertIsNone(self.settings_file())
        result = self.install("--ship", "merge")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIsNotNone(self.settings_file())
        self.assertNotIn("no --ship", result.stderr)
        self.assertIn('Environment="OPERATE_APP_SETTINGS=%s"' % self.settings_file(), next(self.units().glob("*-daily.service")).read_text())
        self.assertIn("no --ship", self.install(repo=self.make_repo("two/app")).stderr)

    def test_incident_run_gets_the_facts_and_only_its_own_approvals(self):
        subprocess.run(["git", "-C", self.repo, "remote", "add", "origin", "git@example.com:me/app.git"], check=False)
        result = self.approve("--ship", "push", "--branch", "main")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.run_script("run.sh", self.repo, "incident").returncode, 2)
        own = self.settings_file().with_name(self.settings_file().name.replace(".settings.json", ".incident.json"))
        for approved in (False, True):
            if approved:
                own.write_text(json.dumps({"autoMode": {"allow": ["$defaults", "Rollback approved."]}}))
            result = self.run_agent("incident", OPERATE_APP_INCIDENT="Shop answers 502.")
            self.assertEqual(result.returncode, 0, result.stderr)
            args = json.loads((self.root / "claude.json").read_text())["args"]
            self.assertIn("Shop answers 502.", args[1])
            self.assertNotIn("Operate-app push", args[1])
            self.assertEqual("Rollback approved." in args[1], approved)
            self.assertEqual(str(own) in args, approved)

    def watch_fixture(self):
        """Two apps on a local server; `answers` maps a path to a status."""
        self.answers = {}
        answers = self.answers

        class Page(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                status, body = answers.get(self.path, (200, b"fine"))
                self.send_response(status)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Page)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.site = f"http://127.0.0.1:{server.server_port}"
        apps = []
        for name in ("shop", "blog"):
            repo = self.make_repo(f"watched/{name}")
            self.run_agent("health", repo=repo)
            folder = next((self.root / "state/operate-app").glob(f"{name}-*"))
            (folder / "checks.txt").write_text(f"url 200 {self.site}/{name}\nlive {self.site}/{name}/version\naws p r\n")
            apps.append({"name": name, "repo": str(repo)})
        self.watch_config = self.root / "watch-config.json"
        self.watch_config.write_text(json.dumps({"apps": apps, "online": [self.site + "/online"]}))
        self.mock("systemd-run", 'printf "%s\\n" "$*" >> "$CALL_LOG.runs"\n')

    def watch(self, *args):
        result = self.run_script("watch.py", self.watch_config, "--no-wait", *args)
        self.assertEqual(result.returncode, 0, result.stderr)
        runs = Path(str(self.root / "calls") + ".runs")
        return result.stdout, runs.read_text().splitlines() if runs.exists() else []

    def test_watch_starts_one_run_for_the_app_that_is_down(self):
        self.watch_fixture()
        self.assertEqual(self.watch(), ("", []))
        self.answers["/shop"] = (502, b"")
        out, runs = self.watch("--dry-run")
        self.assertIn("would start", out)
        self.assertEqual(runs, [])
        for _ in range(3):
            out, runs = self.watch()
        self.assertEqual(len(runs), 1)
        self.assertIn("answered 502, not 200", runs[0])
        self.assertIn("watched/shop incident", runs[0])
        self.assertNotIn("Also down", runs[0])
        self.answers.clear()
        out, runs = self.watch()
        self.assertIn("shop is back", out)
        self.assertEqual(len(runs), 1)

    def test_watch_sees_an_error_page_and_names_a_shared_outage(self):
        self.watch_fixture()
        self.answers["/shop"] = (200, b"<h2>Application error: a client-side exception has occurred</h2>")
        self.answers["/blog/version"] = (500, b"")
        _, runs = self.watch()
        self.assertEqual(len(runs), 2)
        self.assertIn("shows an error page", runs[0])
        self.assertIn("Also down: blog", runs[0])

    def test_watch_waits_for_a_run_that_is_at_work_and_stops_at_the_daily_limit(self):
        self.watch_fixture()
        self.answers["/shop"] = (502, b"")
        folder = next((self.root / "state/operate-app").glob("shop-*"))
        with open(folder / "lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertEqual(self.watch()[1], [])
        memory = self.root / "state/operate-app/watch.json"
        kept = json.loads(memory.read_text())
        kept["runs"] = [{"app": "other", "at": datetime.now().timestamp()}] * 3
        memory.write_text(json.dumps(kept))
        self.assertEqual(self.watch()[1], [])
        kept["runs"] = kept["runs"][:2]
        memory.write_text(json.dumps(kept))
        self.assertEqual(len(self.watch()[1]), 1)

    def test_watch_blames_nobody_when_this_host_is_offline(self):
        self.watch_fixture()
        config = json.loads(self.watch_config.read_text())
        config["online"] = ["http://127.0.0.1:1/"]
        self.watch_config.write_text(json.dumps(config))
        self.answers["/shop"] = (502, b"")
        out, runs = self.watch()
        self.assertIn("no connection", out)
        self.assertEqual(runs, [])

    def git(self, *args):
        subprocess.run(
            ["git", "-C", str(self.repo), "-c", "user.name=t", "-c", "user.email=t@example.com", *map(str, args)],
            check=True, capture_output=True, env=dict(self.env, GIT_CONFIG_GLOBAL="/dev/null"),
        )

    def morning(self, **env):
        """The report as {heading: text}, and all of it."""
        result = self.run_script("morning.sh", self.repo, GIT_CONFIG_GLOBAL="/dev/null", **env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        parts = re.split(r"^## (.*)\n", result.stdout, flags=re.M)
        return dict(zip(parts[1::2], parts[2::2])), result.stdout

    def morning_fixture(self):
        """A repo with an origin, a good run, a failed one, state, an update and tools that answer."""
        self.assertEqual(self.run_agent("health").returncode, 0)  # makes the state directory
        subprocess.run(["git", "init", "-q", "--bare", str(self.root / "origin")], check=True)
        self.git("remote", "add", "origin", self.root / "origin")
        self.git("add", "-A")
        self.git("commit", "-qm", "Add the runbook")
        self.git("push", "-q", "origin", "HEAD:main")
        self.git("fetch", "-q")
        runs = self.state() / "runs"
        for day, end in (("01", "== end=x exit=0\n"), ("02", "== end=x exit=81\n"), ("03", "")):
            (runs / f"2020-01-{day}T000000Z-daily-a.log").write_text(
                f"== operate-app daily repo=/x start=2020-01-{day}T00:00:00Z limit=4h\n{end}")
        (self.state() / "state.json").write_text('{"owner_decisions": [{"raised": "2020-01-01", "ask": "Price?"}, "Name?"]}')
        (self.state() / "updates/2020-01-01.md").write_text("# Quiet day\n")
        self.mock("gh", 'case "$1" in pr) echo "#7 someone MERGEABLE" ;; esac\n')
        self.mock("aws", 'printf "%s\\n" "$*" >> "$CALL_LOG.aws"\ncase "$*" in *history*) ;; *) printf "OK\\tone\\nALARM\\ttwo\\n" ;; esac\n')
        self.mock("curl", """for url; do :; done
case "$url" in
  *down*) echo "curl: (7) no route"; exit 7 ;;
  *old*) printf "<html>\\n404 0.1s" ;;
  *) printf "release 9\\n200 0.1s" ;;
esac
""")

    def test_morning_reports_runs_changes_health_and_decisions(self):
        self.morning_fixture()
        (self.repo / "docs/ops/checks.txt").write_text(
            "# public addresses\nurl 200 https://example.com/\nurl 200 https://example.com/old\n"
            "live https://example.com/health\nurl 200 https://example.com/down")
        # Account profiles stay out of a public repository.
        (self.state() / "checks.txt").write_text("aws my-profile us-east-1\n")
        before = {p: p.read_bytes() for p in self.repo.rglob("*") if p.is_file()}
        report, _ = self.morning()
        self.assertIn("last good one started 2020-01-01T00:00:00Z", report["Daily runs"])
        self.assertIn("2020-01-02T000000Z exit=81\n", report["Daily runs"])
        self.assertIn("2020-01-03T000000Z did not finish", report["Daily runs"])
        self.assertIn("t: Add the runbook", report["Repository"])
        self.assertIn("#7 someone MERGEABLE", report["Repository"])
        self.assertIn("newest first:\nnone\n", report["Repository"])
        self.assertIn("ok   200 0.1s https://example.com/\n", report["Health"])
        self.assertIn("FAIL 404 0.1s (want 200) https://example.com/old", report["Health"])
        self.assertIn("live 200 0.1s https://example.com/health: release 9", report["Health"])
        self.assertIn("FAIL no good answer from https://example.com/down: curl: (7) no route", report["Health"])
        self.assertIn("2 alarms; not OK now:\nALARM\ttwo\nalarm changes since then:\nnone\n", report["Health"])
        self.assertIn("2020-01-01 Price?\nName?\n", report["Open owner decisions"])
        self.assertTrue(any("# Quiet day" in text for text in report.values()))
        self.assertNotIn("unknown", "".join(report.values()))
        calls = (self.root / "calls.aws").read_text().splitlines()
        self.assertEqual(len(calls), 2)
        for call in calls:
            self.assertRegex(call, "^--profile my-profile --region us-east-1 cloudwatch describe-")
        self.assertIn("--start-date 2020-01-01T00:00:00Z", calls[1])
        self.assertEqual(before, {p: p.read_bytes() for p in self.repo.rglob("*") if p.is_file()})

    def test_morning_says_unknown_when_a_check_fails(self):
        self.morning_fixture()
        (self.repo / "docs/ops/checks.txt").write_text("aws my-profile us-east-1\nurl https://example.com/\n")
        for tool in ("gh", "aws"):
            self.mock(tool, "echo token expired >&2\nexit 1\n")
        shutil.rmtree(self.root / "origin")
        (self.state() / "state.json").write_text('{"pending_owner": ["Price?"]}')
        report, _ = self.morning()
        self.assertIn("unknown: git failed", report["Repository"])
        self.assertIn("as of the last fetch", report["Repository"])
        self.assertEqual(report["Repository"].count("unknown: gh failed (1): token expired"), 2)
        self.assertEqual(report["Health"].count("unknown: aws failed (1): token expired"), 2)
        self.assertIn("unknown: can't read this line of docs/ops/checks.txt: url https://example.com/", report["Health"])
        self.assertIn("unknown: checks.txt has no url or live line", report["Health"])
        self.assertIn("unknown: no owner_decisions list; keys that may hold it: pending_owner", report["Open owner decisions"])
        self.assertNotRegex(report["Repository"].split("open pull requests:")[1] + report["Health"], r"(?m)^(none|ok .*)$")
        # An account with no alarms at all is usually the wrong one.
        self.mock("aws", "exit 0\n")
        self.assertIn("unknown: no alarms found", self.morning()[0]["Health"])

    def test_morning_works_without_tools_checks_or_history(self):
        tools = self.root / "tools"
        tools.mkdir()
        for folder in os.environ["PATH"].split(":"):
            for path in Path(folder).glob("*") if os.path.isdir(folder) else ():
                if path.name not in ("gh", "aws", "jq", "curl") and not os.path.lexists(tools / path.name):
                    (tools / path.name).symlink_to(path)
        for name in ("curl", "claude"):
            (self.bin / name).unlink()
        report, text = self.morning(PATH="%s:%s" % (self.bin, tools))
        self.assertIn("unknown: no good daily run on record", report["Daily runs"])
        self.assertEqual(report["Repository"].count("unknown: gh is not installed"), 2)
        self.assertIn("unknown: no checks.txt", report["Health"])
        self.assertIn("unknown: no state.json", report["Open owner decisions"])
        self.assertIn("Last update: none", text)
        self.assertFalse((self.root / "state").exists())
        (self.repo / "docs/ops/checks.txt").write_text("url 200 https://example.com/\naws my-profile us-east-1\n")
        report, _ = self.morning(PATH="%s:%s" % (self.bin, tools))
        self.assertIn("unknown: curl is not installed; https://example.com/ not checked", report["Health"])
        self.assertEqual(report["Health"].count("unknown: aws is not installed"), 2)

    def test_morning_counts_unfinished_work_and_flags_a_missing_worktree(self):
        self.morning_fixture()
        self.assertIn("\nnone\n", "\n" + self.morning()[0]["Unfinished work in worktrees under the state directory"])
        tree, gone = self.state() / "wt/fix", self.state() / "wt/gone"
        for path in (tree, gone):
            self.git("worktree", "add", "-q", "-b", path.name, path)
        (tree / "new.txt").write_text("x")
        shutil.rmtree(gone)
        section = self.morning()[0]["Unfinished work in worktrees under the state directory"]
        self.assertIn("fix (fix): 1 uncommitted files, 0 unpushed commits", section)
        self.assertIn("unknown: can't read %s" % gone, section)


if __name__ == "__main__":
    unittest.main(verbosity=2)
