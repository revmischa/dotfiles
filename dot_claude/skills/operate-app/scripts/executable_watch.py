#!/usr/bin/env python3
"""Check every app from this host; start an incident run when one is down.

Usage: watch.py <config.json> [--dry-run] [--no-wait]

Meant for a timer every 15 minutes. It calls no model while the apps answer.
Config:
  {"apps": [{"name": "shop", "repo": "/srv/shop"}],
   "online": ["https://www.gstatic.com/generate_204"]}
The pages come from <state>/<repo-id>/checks.txt, the file morning.sh reads:
`url <status> <address>` and `live <address>` lines.

A page has to fail three times over 90 seconds. When none of the `online`
addresses answers either, the trouble is on this side and nothing is started.
One incident run per app in six hours, and three a day for all of them together;
the limits stop a page that stays down from using up the subscription.
"""
import argparse
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

TRIES, PAUSE, TIMEOUT = 3, 45, 20
PER_APP, PER_DAY = 6 * 3600, 3
BROKEN = re.compile(rb"Application error: a (client|server)-side exception|Internal Server Error", re.I)
HERE = Path(__file__).resolve().parent


def state_home():
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "operate-app"


def repo_id(repo):
    """The same name common.sh gives a checkout."""
    path = os.path.realpath(repo)
    slug = re.sub(r"[^a-z0-9]", "-", os.path.basename(path).lower() + "\n")[:48]
    return f"{slug}-{hashlib.sha256(path.encode()).hexdigest()[:16]}"


def pages(folder):
    """(address, wanted status) for each page in checks.txt."""
    found = []
    for line in (folder / "checks.txt").read_text().splitlines():
        match line.split():
            case ["url", status, address]:
                found.append((address, int(status)))
            case ["live", address, *_]:
                found.append((address, 200))
    return found


def ask(address, wanted=None):
    """What is wrong with this address, or None."""
    try:
        request = urllib.request.Request(address, headers={"User-Agent": "curl/8 (operate-app watch)", "Cache-Control": "no-cache"})
        with urllib.request.urlopen(request, timeout=TIMEOUT) as answer:
            status, body = answer.status, answer.read(300_000)
    except urllib.error.HTTPError as error:
        status, body = error.code, b""
    except Exception as error:  # no name, no connection, no answer in time
        return f"no answer ({getattr(error, 'reason', None) or type(error).__name__})"
    if wanted is None:
        return None
    if status != wanted:
        return f"answered {status}, not {wanted}"
    if BROKEN.search(body):
        return "shows an error page"
    return None


def failing(todo):
    with ThreadPoolExecutor(8) as pool:
        answers = pool.map(lambda page: ask(*page), todo)
        return {page: problem for page, problem in zip(todo, answers) if problem}


def stamp(when=None):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(when))


def busy(folder):
    """Whether a run already holds this app's lock."""
    with open(folder / "lock", "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return True
    return False


def start(app, facts):
    """Its own unit, so this check can end and the next one runs on time."""
    unit = f"operate-app-incident-{repo_id(app['repo'])}"
    command = ["systemd-run", "--user", "--collect", "--quiet", f"--unit={unit}",
               "--property=TimeoutStartSec=2h", "--property=RuntimeMaxSec=2h", "--property=UMask=0077",
               f"--setenv=PATH={os.environ['PATH']}", f"--setenv=OPERATE_APP_INCIDENT={facts}",
               str(HERE / "run.sh"), app["repo"], "incident"]
    subprocess.run(command, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("config", type=Path)
    parser.add_argument("--dry-run", action="store_true", help="say what would be started")
    parser.add_argument("--no-wait", action="store_true", help="for tests: no pause between tries")
    args = parser.parse_args()
    config = json.loads(args.config.read_text())
    home = state_home()
    memory_file = home / "watch.json"
    memory = json.loads(memory_file.read_text()) if memory_file.exists() else {}
    down, runs = memory.setdefault("down", {}), memory.setdefault("runs", [])

    def note(text):
        print(text)
        with open(home / "watch.log", "a") as log:
            log.write(f"{stamp()} {text}\n")

    owner = {page: app for app in config["apps"] for page in pages(home / repo_id(app["repo"]))}
    first = time.time()
    bad = failing(list(owner))
    for _ in range(TRIES - 1):
        if not bad:
            break
        if not args.no_wait:
            time.sleep(PAUSE)
        bad = failing(list(bad))

    offline = bool(bad) and bool(config.get("online")) and all(ask(address) for address in config["online"])
    if offline:
        note("this host has no connection; nothing checked")
    else:
        now = time.time()
        for app in config["apps"]:
            name = app["name"]
            problems = [f"{page[0]} {bad[page]}" for page in bad if owner[page] is app]
            if not problems:
                if name in down:
                    note(f"{name} is back, down since {down.pop(name)}")
                continue
            if name not in down:
                down[name] = stamp(first)
                note(f"{name} is down: {'; '.join(problems)}")
            runs[:] = [run for run in runs if now - run["at"] < 86400]
            if any(run["app"] == name and now - run["at"] < PER_APP for run in runs) or len(runs) >= PER_DAY:
                continue
            if busy(home / repo_id(app["repo"])):
                note(f"{name}: another run is at work there; asking again next time")
                continue
            others = sorted(set(owner[page]["name"] for page in bad) - {name})
            facts = f"Failing since {down[name]}, three times in a row: {'; '.join(problems)}."
            if others:
                facts += f" Also down: {', '.join(others)}, so look for a shared cause first."
            if args.dry_run:
                note(f"{name}: would start an incident run. {facts}")
                continue
            try:
                start(app, facts)
            except (OSError, subprocess.CalledProcessError) as error:
                note(f"{name}: the incident run did not start: {error}")
                continue
            runs.append({"app": name, "at": now})
            note(f"{name}: started an incident run")
        memory["checked"] = stamp()
    temporary = memory_file.with_suffix(".tmp")
    temporary.write_text(json.dumps(memory, indent=1))
    temporary.replace(memory_file)
    return 0


if __name__ == "__main__":
    sys.exit(main())
