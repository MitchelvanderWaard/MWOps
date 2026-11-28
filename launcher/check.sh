#!/usr/bin/env bash
# MWops check for Linux: shows what MWops and Claude Code see on this computer, to find out why a
# session does not run (not signed in, a key that is refused, a server started without the key).
#
#   bash launcher/check.sh [--port 8765] [--no-question]
#
# It changes nothing. It never shows a key or a token: of variables only the names, of the sign-in
# only the kind. Unless --no-question is given it asks Claude one short question, the way MWops
# starts its sessions; that uses a very small part of your plan or credit.

main() {
    local port=8765 question=1
    while [ $# -gt 0 ]; do
        case "$1" in
            --port) port="${2:-}"; shift ;;
            --port=*) port="${1#*=}" ;;
            --no-question) question=0 ;;
            -h|--help) echo 'check.sh [--port 8765] [--no-question]'; return 0 ;;
            *) echo "Unknown option: $1" >&2; return 2 ;;
        esac
        shift
    done

    local here root
    here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
    root="$(dirname "$here")"
    # shellcheck source=launcher/python.sh
    . "$here/python.sh"
    case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) [ -d "$HOME/.local/bin" ] && PATH="$PATH:$HOME/.local/bin" ;; esac
    export PATH
    find_python
    if [ -z "$PYTHON_PATH" ]; then
        echo "Python $MIN_PYTHON or newer was not found, so the check cannot run. Run the MWops installer again."
        return 1
    fi

    "$PYTHON_PATH" - "$root" "$port" "$question" <<'PYTHON'
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

root, port, question = Path(sys.argv[1]), sys.argv[2], sys.argv[3] == "1"
NAMES = re.compile(r"^(ANTHROPIC_|CLAUDE_CODE_USE_|CLAUDE_CODE_OAUTH_TOKEN$|CLAUDE_CONFIG_DIR$)")


def run(cmd, cwd=None, timeout=30):
    try:
        proc = subprocess.run(cmd, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout)
        return proc.returncode, proc.stdout, proc.stderr
    except subprocess.TimeoutExpired:
        return None, "", f"no answer within {timeout} seconds"
    except OSError as exc:
        return None, "", str(exc)


def names(env) -> str:
    found = sorted(name for name in env if NAMES.match(name))
    return ", ".join(found) if found else "none"


def sign_in(claude, cwd=None) -> str:
    code, out, err = run([claude, "auth", "status", "--json"], cwd=cwd)
    try:
        data = json.loads(out)
    except ValueError:
        return "Claude Code could not say (" + " ".join((err or out).split())[:120] + ")"
    kind = data.get("authMethod") or "unknown"
    source = f", from {data['apiKeySource']}" if data.get("apiKeySource") else ""
    provider = f", provider {data['apiProvider']}" if data.get("apiProvider") not in (None, "firstParty") else ""
    return ("signed in" if data.get("loggedIn") else "NOT signed in") + f" (kind: {kind}{source}{provider})"


print("MWops check")
print()
print("1. MWops")
code, out, _ = run(["git", "-C", str(root), "log", "-1", "--format=%h %cd %s", "--date=short"])
print(f"   folder:  {root}")
print(f"   version: {out.strip()[:90] if code == 0 else 'not a git checkout'}")
print(f"   Python:  {sys.version.split()[0]} at {sys.executable}")

print()
print("2. Claude Code, as a program started from this terminal sees it")
claude = shutil.which("claude")
if not claude:
    print("   The command claude was not found on the PATH. An alias or function in your shell does not count:")
    print("   MWops starts the program itself.")
    sys.exit(1)
code, out, err = run([claude, "--version"])
print(f"   program: {claude}")
print(f"   version: {(out or err).strip()[:60]}")
print(f"   sign-in: {sign_in(claude, tempfile.gettempdir())}")
print(f"   variables of Claude Code set here (names only): {names(os.environ)}")
# In your own shell "claude" can be something else than this program: an alias or a function from
# ~/.zshrc or ~/.bashrc that adds a key or settings. MWops starts the program itself, without those.
shell = os.environ.get("SHELL") or ""
if os.path.basename(shell) in ("zsh", "bash") and shutil.which(shell):
    ask = "whence -w claude" if shell.endswith("zsh") else "type -t claude"
    try:
        proc = subprocess.run([shell, "-ic", f"printf 'MWOPS-KIND:'; {ask}"], stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=10, start_new_session=True)
        kind = proc.stdout.rsplit("MWOPS-KIND:", 1)[-1].strip().split(":")[-1].strip() if "MWOPS-KIND:" in proc.stdout else ""
    except (OSError, subprocess.SubprocessError):
        kind = ""
    if kind in ("alias", "function"):
        print(f"   >> In your shell ({os.path.basename(shell)}), claude is a shell {kind}, not this program directly.")
        print("      What it adds is there when you type claude, not for a program by itself. MWops takes over the")
        print("      variables of Claude Code that it sets, each time MWops starts (its window names them). To see")
        print("      what the program does without it:  command claude -p hi")
    elif kind:
        print(f"   in your shell ({os.path.basename(shell)}), claude is: a {kind}")

print()
print(f"3. A running MWops (port {port})")
needle = str(root / "harness" / "harness.py")
servers = []
code, out, _ = run(["ps", "-eo", "pid=,args="])
for line in out.splitlines():
    pid, _, args = line.strip().partition(" ")
    if needle in args and re.search(r"\bui\b", args) and pid.isdigit():
        servers.append(int(pid))
if not servers:
    print("   MWops is not running now.")
for pid in servers:
    try:
        raw = Path(f"/proc/{pid}/environ").read_bytes().split(b"\0")
        env = {item.split(b"=", 1)[0].decode("utf-8", "replace") for item in raw if b"=" in item}
        there = names(env)
        print(f"   process {pid}; variables of Claude Code it was started with (names only): {there}")
        here_set = {name for name in os.environ if NAMES.match(name)}
        missing = sorted(here_set - env)
        if missing:
            print(f"   >> It was started WITHOUT {', '.join(missing)}, which this terminal has. Its sessions do not get")
            print("      that either. Stop MWops (Ctrl+C in its window) and start it again from this terminal.")
    except OSError as exc:
        print(f"   process {pid}; its start settings cannot be read ({exc})")

print()
print("4. One question to Claude, asked the way MWops starts a session")
if not question:
    print("   skipped (--no-question)")
else:
    cmd = [claude, "-p", "Reply with the single word READY.", "--model", "haiku", "--output-format", "stream-json",
           "--verbose", "--no-session-persistence", "--strict-mcp-config", "--disable-slash-commands"]
    with tempfile.TemporaryDirectory(prefix="mwops-check-") as folder:
        code, out, err = run(cmd, cwd=folder, timeout=120)
    result, model = None, ""
    for line in out.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        if event.get("type") == "system" and event.get("subtype") == "init":
            model = str(event.get("model") or "")
        if event.get("type") == "result":
            result = event
    if result and not result.get("is_error") and str(result.get("result") or "").strip():
        print(f"   Claude answered. Model that served it: {model or 'not reported'}")
    else:
        said = str(result.get("result") or result.get("subtype") or "") if result else (err or out or "no output")
        status = result.get("api_error_status") if result else None
        print("   >> Claude did NOT answer. Claude Code reported: " + " ".join(said.split())[:300])
        if status:
            print(f"      (the API answered with status {status})")
        if code is None:
            print(f"      ({err})")

print()
print("5. Sessions of MWops that ended with an error (the newest last)")
errors = []
for log in sorted((root / "runs").rglob("*.jsonl"), key=lambda p: p.stat().st_mtime) if (root / "runs").is_dir() else []:
    try:
        lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        continue
    for line in lines:
        if '"result"' not in line:
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get("type") == "result" and event.get("is_error"):
            said = " ".join(str(event.get("result") or event.get("subtype") or "").split())[:200]
            errors.append(f"   {log.relative_to(root)}\n      {said} (API status: {event.get('api_error_status')})")
if not (root / "runs").is_dir():
    print("   There is no runs folder yet: no session has been started from this installation.")
elif not errors:
    print("   none")
for item in errors[-5:]:
    print(item)
PYTHON
}

main "$@"
