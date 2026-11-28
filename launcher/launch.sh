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
        # An API key for Claude Code is usually set in the settings of your own shell (~/.bashrc,
        # ~/.zshrc). A terminal reads those; a shortcut on the desktop does not, so MWops started
        # from a shortcut does not see the key. This asks your shell, the way a terminal starts it,
        # for the variables of Claude Code (ANTHROPIC_... and CLAUDE_CODE_USE_...) and takes over
        # the ones that are not set here. Values are never shown. Succeeds when it took any over;
        # their names are in IMPORTED_NAMES.
        IMPORTED_NAMES=''
        # The shell you sign in with, and any other shell that has settings of its own: a key in
        # ~/.zshrc is not seen by bash, and the other way round.
        local shells=() shell entry name seen other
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
            seen=0
            while IFS= read -r -d '' entry; do
                # What the shell settings print themselves comes before the mark and is skipped.
                if [ "$seen" -eq 0 ]; then
                    case "$entry" in *MWOPS-ENVIRONMENT) seen=1 ;; esac
                    continue
                fi
                name="${entry%%=*}"
                case "$name" in ANTHROPIC_*|CLAUDE_CODE_USE_*) ;; *) continue ;; esac
                case "$name" in *[!A-Za-z0-9_]*) continue ;; esac
                [ -z "${!name:-}" ] || continue
                export "$name=${entry#*=}"
                IMPORTED_NAMES="${IMPORTED_NAMES:+$IMPORTED_NAMES, }$name"
            done < <("$PYTHON_PATH" -c '
# The shell runs as a terminal would start it (-i), but in a session of its own: without that it
# would take the terminal of this window. Ten seconds at most, then it is stopped with what it started.
import os, signal, subprocess, sys
shell = subprocess.Popen([sys.argv[1], "-ic", "printf \"MWOPS-ENVIRONMENT\\0\"; env -0"], stdin=subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True)
try:
    out, _ = shell.communicate(timeout=10)
except subprocess.TimeoutExpired:
    os.killpg(shell.pid, signal.SIGKILL)
    out = b""
sys.stdout.buffer.write(out)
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
        local signed_in
        signed_in="$(claude_signed_in)"
        if [ "$signed_in" = 'False' ] && import_shell_environment; then
            signed_in="$(claude_signed_in)"
            if [ "$signed_in" != 'False' ]; then
                echo "Claude Code signs in with what your shell settings set ($IMPORTED_NAMES)."
            fi
        fi
        if [ "$signed_in" = 'False' ]; then
            echo "${yellow}Claude Code is not signed in. The page opens, but no session can run until it is.${plain}"
            echo "${yellow}With a Claude plan: sign in from another terminal window; MWops can stay open:${plain}"
            echo "${yellow}  claude auth login${plain}"
            echo "${yellow}With an API key: MWops has to see ANTHROPIC_API_KEY when it starts. Start MWops from a terminal${plain}"
            echo "${yellow}in which \"claude -p hi\" works, or put the key in ~/.bashrc (export ANTHROPIC_API_KEY=...), and${plain}"
            echo "${yellow}start MWops again.${plain}"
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
