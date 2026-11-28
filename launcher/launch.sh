#!/usr/bin/env bash
# MWops launcher for Linux, stage 2. start.sh calls this after the update, so this file is always
# the version that was just pulled.
#
#   1. Check the tools MWops needs: Python, Git, Claude Code, and that Claude Code is signed in
#      (with a Claude plan, or with an API key from your shell settings).
#   2. Install new Python packages when requirements.txt changed.
#   3. With --remote: say which address the other device opens, and say what to do about a firewall.
#   4. Start the server in this window and open the page in the browser.
#
#   launch.sh [--port 8765] [--remote off|view|control] [--no-browser]

main() {
    local port=8765 remote='off' no_browser=0
    while [ $# -gt 0 ]; do
        case "$1" in
            --port) port="${2:-}"; shift ;;
            --port=*) port="${1#*=}" ;;
            --remote) remote="${2:-}"; shift ;;
            --remote=*) remote="${1#*=}" ;;
            --no-browser) no_browser=1 ;;
            *) echo "Unknown option: $1" >&2; return 2 ;;
        esac
        shift
    done

    local here root url
    here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
    root="$(dirname "$here")"
    url="http://127.0.0.1:$port/"
    # shellcheck source=launcher/python.sh
    . "$here/python.sh"      # MIN_PYTHON, find_python, get_requirements

    local red='' yellow='' green='' cyan='' plain=''
    if [ -t 1 ]; then
        red=$'\033[31m'; yellow=$'\033[33m'; green=$'\033[32m'; cyan=$'\033[36m'; plain=$'\033[0m'
    fi

    wait_before_close() {
        # A window opened by a shortcut closes when this script ends.
        if [ -t 0 ]; then
            echo
            read -r -p 'Press Enter to close this window' _ || true
        fi
    }

    stop_with_message() {
        echo "${red}$1${plain}"
        wait_before_close
        exit 1
    }

    test_port() {
        (exec 3<>"/dev/tcp/127.0.0.1/$port") 2>/dev/null
    }

    open_page() {
        if [ -z "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; then
            echo "No desktop was found to open a browser on. Open $url yourself."
        elif command -v xdg-open >/dev/null 2>&1; then
            xdg-open "$url" >/dev/null 2>&1 &
        else
            "$PYTHON_PATH" -m webbrowser "$url" >/dev/null 2>&1 &
        fi
    }

    claude_signed_in() {
        # Prints True or False, or nothing when Claude Code cannot say.
        timeout -k 2 10 claude auth status --json 2>/dev/null </dev/null | "$PYTHON_PATH" -c '
import json, sys
try:
    print(json.load(sys.stdin).get("loggedIn"))
except Exception:
    pass
' 2>/dev/null
    }

    import_shell_environment() {
        # Makes Claude Code start for MWops the way it starts when you type "claude" in your own
        # terminal. Two things from the settings of your shell (~/.zshrc, ~/.bashrc) are not there
        # for a program by themselves:
        #   - an alias or function named claude that adds a key, an address or settings: that
        #     exists only inside the shell;
        #   - with a start from a shortcut on the desktop, everything those files export.
        # So this asks your shell, started the way a terminal starts it, what claude is and which
        # variables of Claude Code (ANTHROPIC_..., CLAUDE_CODE_USE_..., CLAUDE_CONFIG_DIR) the
        # program gets when you type it. What an alias or function adds is always taken over;
        # what the shell only exports is taken over when $1 is 'all' (Claude Code is not signed
        # in). Values are never shown. Sets IMPORTED_NAMES (the names taken over) and
        # IMPORTED_FROM (how: "alias in zsh", for example); succeeds when it took anything over.
        IMPORTED_NAMES=''
        IMPORTED_FROM=''
        local take_all="${1:-}" shells=() shell other entry name kind
        case "${SHELL##*/}" in bash|zsh) command -v "$SHELL" >/dev/null 2>&1 && shells+=("$SHELL") ;; esac
        for other in zsh bash; do
            case "$other" in
                zsh) [ -f "${ZDOTDIR:-$HOME}/.zshrc" ] || continue ;;
                bash) [ -f "$HOME/.bashrc" ] || continue ;;
            esac
            command -v "$other" >/dev/null 2>&1 || continue
            case " ${shells[*]##*/} " in *" $other "*) ;; *) shells+=("$other") ;; esac
        done
        for shell in "${shells[@]}"; do
            kind=''
            while IFS= read -r -d '' entry; do
                case "$entry" in
                    K=*) kind="${entry#K=}"; continue ;;
                    P:*) [ "$kind" = 'alias' ] || [ "$kind" = 'function' ] || continue ;;      # what claude gets
                    S:*) [ "$take_all" = 'all' ] || continue ;;                               # what the shell exports
                    *) continue ;;
                esac
                entry="${entry#?:}"
                name="${entry%%=*}"
                case "$name" in ''|*[!A-Za-z0-9_]*) continue ;; esac
                # An alias or function decides what claude gets, also over what is set here already.
                if [ "$kind" = 'alias' ] || [ "$kind" = 'function' ]; then
                    [ "${!name:-}" != "${entry#*=}" ] || continue
                else
                    [ -z "${!name:-}" ] || continue
                fi
                export "$name=${entry#*=}"
                case ", $IMPORTED_NAMES, " in
                    *", $name, "*) ;;
                    *) IMPORTED_NAMES="${IMPORTED_NAMES:+$IMPORTED_NAMES, }$name" ;;
                esac
                if [ "$kind" = 'alias' ] || [ "$kind" = 'function' ]; then
                    IMPORTED_FROM="the $kind claude in ${shell##*/}"
                else
                    IMPORTED_FROM="${IMPORTED_FROM:-the settings of ${shell##*/}}"
                fi
            done < <("$PYTHON_PATH" -c '
# Asks one shell: what is claude there, what does the program get when claude is typed, and what
# does the shell export. The shell runs as a terminal would start it (-i), in a session of its own
# so that it cannot take the terminal of this window, for ten seconds at most. In place of the
# program a stand-in named claude is first on the PATH: it only writes down what it was given, so
# Claude Code itself is not started. Prints K=kind, P:NAME=value and S:NAME=value, each ended by NUL.
import os, re, signal, subprocess, sys, tempfile
shell = sys.argv[1]
wanted = re.compile(rb"^(ANTHROPIC_[A-Za-z0-9_]+|CLAUDE_CODE_USE_[A-Za-z0-9_]+|CLAUDE_CONFIG_DIR|CLAUDE_CODE_OAUTH_TOKEN)=")
ask = "whence -w claude" if os.path.basename(shell) == "zsh" else "type -t claude"
with tempfile.TemporaryDirectory(prefix="mwops-shell-") as folder:
    stand_in = os.path.join(folder, "claude")
    with open(stand_in, "w") as handle:
        handle.write("#!/bin/sh\nprintf \"MWOPS-PROGRAM\\0\"\nenv -0\nprintf \"MWOPS-END\\0\"\n")
    os.chmod(stand_in, 0o755)
    script = ("printf \"MWOPS-KIND\\0\"; " + ask + "; printf \"\\0\"; "
              "PATH=\"$MWOPS_STAND_IN:$PATH\"; claude --version </dev/null; "
              "printf \"MWOPS-SHELL\\0\"; env -0; printf \"MWOPS-END\\0\"")
    child = subprocess.Popen([shell, "-ic", script], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, start_new_session=True,
                             env={**os.environ, "MWOPS_STAND_IN": folder})
    try:
        out, _ = child.communicate(timeout=10)
    except subprocess.TimeoutExpired:
        os.killpg(child.pid, signal.SIGKILL)
        out = b""
parts = out.split(b"\0")

def section(mark):
    # The entries between a mark and the next MWOPS-END; what the shell settings print themselves
    # can stand before a mark in the same entry.
    for index, part in enumerate(parts):
        if part.endswith(mark):
            rest = parts[index + 1:]
            return rest[:rest.index(b"MWOPS-END")] if b"MWOPS-END" in rest else []
    return None

kind = ""
for index, part in enumerate(parts):
    if part.endswith(b"MWOPS-KIND") and index + 1 < len(parts):
        kind = parts[index + 1].decode("utf-8", "replace").strip().split(":")[-1].strip()
        break
program, exported = section(b"MWOPS-PROGRAM"), section(b"MWOPS-SHELL")
result = [b"K=" + kind.encode()]
result += [b"P:" + item for item in (program or []) if wanted.match(item)]
result += [b"S:" + item for item in (exported or []) if wanted.match(item)]
sys.stdout.buffer.write(b"\0".join(result) + b"\0")
' "$shell" 2>/dev/null </dev/null)
        done
        [ -n "$IMPORTED_NAMES" ]
    }

    # --- 1. Tools ------------------------------------------------------------------------------
    case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) [ -d "$HOME/.local/bin" ] && PATH="$PATH:$HOME/.local/bin" ;; esac
    export PATH

    find_python
    [ -n "$PYTHON_PATH" ] ||
        stop_with_message "Python $MIN_PYTHON or newer was not found. Run the MWops installer again to install it."
    command -v git >/dev/null 2>&1 ||
        stop_with_message 'Git was not found. Run the MWops installer again to install it.'
    if ! command -v claude >/dev/null 2>&1; then
        echo "${yellow}Claude Code (\"claude\") was not found. The page opens, but no session can run until it is${plain}"
        echo "${yellow}installed. Run the MWops installer again to install it.${plain}"
    else
        # Is Claude Code signed in? This reads what is stored on this computer; no request goes out.
        # Only a clear "no" gives a warning: an older Claude Code that cannot say, or no answer
        # within ten seconds, passes in silence.
        local signed_in take=''
        signed_in="$(claude_signed_in)"
        [ "$signed_in" != 'False' ] || take='all'
        if import_shell_environment "$take"; then
            echo "Claude Code starts for MWops as it does in your terminal, with $IMPORTED_NAMES from $IMPORTED_FROM."
            signed_in="$(claude_signed_in)"
        fi
        if [ "$signed_in" = 'False' ]; then
            echo "${yellow}Claude Code is not signed in. The page opens, but no session can run until it is.${plain}"
            echo "${yellow}With a Claude plan: sign in from another terminal window; MWops can stay open:${plain}"
            echo "${yellow}  claude auth login${plain}"
            echo "${yellow}With an API key: put it in the settings of your shell (~/.zshrc or ~/.bashrc), as${plain}"
            echo "${yellow}  export ANTHROPIC_API_KEY=...${plain}"
            echo "${yellow}and start MWops again. To see what MWops and Claude Code find:  bash \"$here/check.sh\"${plain}"
        fi
    fi

    # --- 2. Dependencies -----------------------------------------------------------------------
    local exe="$PYTHON_PATH"
    if [ -n "$(get_requirements "$root")" ]; then
        local venv="$root/.venv" venv_python="$root/.venv/bin/python" stamp_file="$root/.venv/requirements.sha256"
        local hash installed=''
        if ! { [ -x "$venv_python" ] && "$venv_python" -c 'pass' 2>/dev/null; }; then
            echo 'Creating the Python environment (.venv)...'
            "$PYTHON_PATH" -m venv --clear "$venv" ||
                stop_with_message "Creating the Python environment failed. On Debian and Ubuntu this needs the package python${PYTHON_VERSION%.*}-venv."
        fi
        hash="$("$PYTHON_PATH" -c '
import hashlib, sys
print(hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest())
' "$root/requirements.txt")"
        [ -f "$stamp_file" ] && installed="$(tr -d '[:space:]' < "$stamp_file")"
        if [ "$installed" != "$hash" ]; then
            echo 'Installing new dependencies...'
            "$venv_python" -m pip install --disable-pip-version-check -r "$root/requirements.txt" ||
                stop_with_message 'Installing the dependencies failed. Check the internet connection and start MWops again.'
            printf '%s\n' "$hash" > "$stamp_file"
            echo "${green}Dependencies are up to date.${plain}"
        fi
        exe="$venv_python"
    fi

    # --- 3. Remote access ----------------------------------------------------------------------
    local server_args=("$root/harness/harness.py" ui --port "$port")
    if [ "$remote" != 'off' ]; then
        # The addresses the server will listen on, asked from the harness itself so that the
        # address shown here is the one it uses.
        local addresses=() address
        while IFS= read -r address; do
            [ -n "$address" ] && addresses+=("$address")
        done < <("$exe" -c '
import sys
sys.path.insert(0, sys.argv[1])
import ui
print("\n".join(ui.lan_addresses()))
' "$root/harness" 2>/dev/null </dev/null)

        echo
        if [ "${#addresses[@]}" -eq 0 ]; then
            echo "${yellow}Remote access: no connection to a home network was found, so MWops starts${plain}"
            echo "${yellow}for this computer only.${plain}"
        else
            server_args+=(--lan "$remote")
            local rights='the other device can only watch'
            [ "$remote" = 'control' ] && rights='the other device can also use the buttons'
            echo "${cyan}Remote access is on: $rights.${plain}"
            for address in "${addresses[@]}"; do
                echo "  On the other device, open:  http://$address:$port/"
            done
            echo '  The first device that opens the page is paired; after that no other device gets an answer.'
            echo '  The connection is plain http: use this only on a network you trust.'
            # The check only reads: it says what is wrong and which command repairs it.
            [ -f "$here/firewall.sh" ] && bash "$here/firewall.sh" --check --port "$port"
        fi
    fi

    # --- 4. Server and browser -----------------------------------------------------------------
    echo
    echo "Starting MWops on $url (Python $PYTHON_VERSION)"
    echo 'Keep this window open while you use MWops. Closing it, or Ctrl+C, stops the server.'
    echo

    # The server runs in the foreground, so that Ctrl+C reaches it; what waits for it to answer
    # runs beside it.
    (
        local tries=0
        while [ "$tries" -lt 120 ]; do
            if test_port; then
                [ "$no_browser" -eq 1 ] || open_page
                exit 0
            fi
            sleep 0.25
            tries=$((tries + 1))
        done
        echo "${yellow}The server has not answered after 30 seconds. Open $url yourself once it is ready.${plain}"
    ) &
    local waiter=$!

    trap ':' INT      # Ctrl+C is for the server; this script goes on to report how it ended
    cd "$root" || stop_with_message "The folder $root cannot be opened."
    "$exe" "${server_args[@]}"
    local code=$?
    trap - INT
    kill "$waiter" 2>/dev/null
    if [ "$code" -ne 0 ] && [ "$code" -ne 130 ]; then
        echo
        echo "${red}The server stopped (exit code $code).${plain}"
        wait_before_close
    fi
    exit "$code"
}

main "$@"
