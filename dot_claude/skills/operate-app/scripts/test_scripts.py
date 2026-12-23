"""Isolated regression tests; no real agents or systemd services are started.

Run with: python3 path/to/scripts/test_scripts.py
"""
import fcntl
import json
import os
from datetime import datetime, timedelta
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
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
        for name in ("install-timer.sh", "run.sh", "common.sh", "approve.sh"):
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
