#!/usr/bin/env bash
# MWops launcher for Linux, stage 1. This is what the shortcuts run.
#
#   1. If MWops is already running, only open the page.
#   2. Otherwise pull the latest version from git.
#   3. Hand over to launch.sh, which is read after the pull and so is always the new version.
#
#   start.sh [--port 8765] [--remote off|view|control] [--no-browser] [--no-update]
#
# Keep this file small and stable. Everything is inside main(), so bash has read the whole file
# before it runs anything and an update can replace it safely; a change here only takes effect at
# the start after the update.

main() {
    local port=8765 remote='off' no_browser=0 no_update=0
    while [ $# -gt 0 ]; do
        case "$1" in
            --port) port="${2:-}"; shift ;;
            --port=*) port="${1#*=}" ;;
            --remote) remote="${2:-}"; shift ;;
            --remote=*) remote="${1#*=}" ;;
            --no-browser) no_browser=1 ;;
            --no-update) no_update=1 ;;
            -h|--help)
                echo 'mwops [--port 8765] [--remote off|view|control] [--no-browser] [--no-update]'
                echo '(without the command: bash launcher/start.sh, with the same options)'
                return 0 ;;
            *) echo "Unknown option: $1" >&2; return 2 ;;
        esac
        shift
    done
    case "$port" in ''|*[!0-9]*) echo "--port needs a number, not '$port'." >&2; return 2 ;; esac
    case "$remote" in off|view|control) ;; *) echo "--remote is off, view or control, not '$remote'." >&2; return 2 ;; esac

    local here root url title
    here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
    root="$(dirname "$here")"
    url="http://127.0.0.1:$port/"
    title='MWops'
    [ "$remote" = 'off' ] || title='MWops (remote)'

    local red='' yellow='' green='' cyan='' gray='' plain=''
    if [ -t 1 ]; then
        red=$'\033[31m'; yellow=$'\033[33m'; green=$'\033[32m'; cyan=$'\033[36m'; gray=$'\033[90m'; plain=$'\033[0m'
        printf '\033]0;%s\007' "$title"      # the title of the window
    fi

    wait_before_close() {
        # A window opened by a shortcut closes when this script ends.
        if [ -t 0 ]; then
            echo
            read -r -p 'Press Enter to close this window' _ || true
        fi
    }

    test_port() {
        (exec 3<>"/dev/tcp/127.0.0.1/$port") 2>/dev/null
    }

    test_mwops_page() {
        # The page of the harness carries " - harness" in its title.
        local page=''
        if command -v curl >/dev/null 2>&1; then
            page="$(curl -fsS --max-time 5 --noproxy '*' "$url" 2>/dev/null)"
        elif command -v wget >/dev/null 2>&1; then
            page="$(wget -q -T 5 --no-proxy -O - "$url" 2>/dev/null)"
        elif command -v python3 >/dev/null 2>&1; then
            page="$(python3 -c '
import sys, urllib.request
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
sys.stdout.write(opener.open(sys.argv[1], timeout=5).read().decode("utf-8", "replace"))
' "$url" 2>/dev/null)"
        fi
        case "$page" in *'- harness</title>'*) return 0 ;; esac
        return 1
    }

    open_page() {
        if [ -z "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; then
            echo "No desktop was found to open a browser on. Open $url yourself."
        elif command -v xdg-open >/dev/null 2>&1; then
            xdg-open "$url" >/dev/null 2>&1 &
        elif command -v python3 >/dev/null 2>&1; then
            python3 -m webbrowser "$url" >/dev/null 2>&1 &
        else
            echo "Open $url in your browser."
        fi
    }

    running_jobs() {
        # Sessions the page started keep running after its window is closed. They read the code on
        # disk, so an update has to wait for them.
        local list
        list="$(ps -eo args= 2>/dev/null)"      # read first: a grep in a pipe would find itself
        grep -c -F -- "$root/harness/harness.py" <<<"$list"
    }

    listens_beyond_this_computer() {
        # With remote access the server also listens on an address other than this machine's own.
        # 0: it does. 1: it does not. 2: this computer has no tool to tell.
        command -v ss >/dev/null 2>&1 || return 2
        local local_address address
        while read -r _ _ _ local_address _; do
            case "$local_address" in
                *":$port")
                    address="${local_address%":$port"}"
                    if [ "$address" != '127.0.0.1' ] && [ "$address" != '[::1]' ]; then return 0; fi ;;
            esac
        done < <(ss -Hltn 2>/dev/null)
        return 1
    }

    # Tools installed a moment ago are not always on the PATH of a window opened from a shortcut.
    case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) [ -d "$HOME/.local/bin" ] && PATH="$PATH:$HOME/.local/bin" ;; esac
    export PATH

    echo "${cyan}MWops${plain}"

    if test_port; then
        if test_mwops_page; then
            echo "MWops is already running. Opening $url"
            echo 'It keeps the sign-in and the settings it was started with. To start it anew, stop it first:'
            echo 'Ctrl+C in its window, or close that window.'
            [ "$no_browser" -eq 1 ] || open_page
            if [ "$remote" != 'off' ]; then
                listens_beyond_this_computer
                if [ $? -eq 1 ]; then
                    echo "${yellow}It was started without remote access. To turn that on, close the other MWops window${plain}"
                    echo "${yellow}and use this shortcut again.${plain}"
                    wait_before_close
                    return 0
                fi
            fi
            sleep 2
            return 0
        fi
        echo "${red}Port $port is in use by another program, so MWops cannot start there.${plain}"
        echo 'Close that program, or start MWops on another port:'
        local again="  bash \"$here/start.sh\" --port 8770"
        [ "$remote" = 'off' ] || again="$again --remote $remote"
        echo "$again"
        wait_before_close
        return 1
    fi

    if [ "$no_update" -eq 1 ]; then
        echo 'Update skipped (--no-update).'
    elif [ ! -e "$root/.git" ]; then
        echo "${yellow}This folder is not a git checkout, so there is nothing to update.${plain}"
    elif ! command -v git >/dev/null 2>&1; then
        echo "${yellow}Git was not found, so the update is skipped. Run the MWops installer again to install it.${plain}"
    elif [ "$(running_jobs)" -gt 0 ]; then
        echo "${yellow}Update skipped: MWops jobs from an earlier start are still running.${plain}"
    else
        echo 'Checking for updates...'
        local before after output
        before="$(git -C "$root" rev-parse HEAD 2>/dev/null)"
        if ! output="$(git -C "$root" -c http.lowSpeedLimit=1000 -c http.lowSpeedTime=20 pull --ff-only 2>&1 </dev/null)"; then
            echo "${yellow}The update did not succeed; starting the installed version.${plain}"
            printf '%s\n' "$output" | sed -e '/^[[:space:]]*$/d' -e "s/^/  ${gray}/" -e "s/\$/${plain}/"
        else
            after="$(git -C "$root" rev-parse HEAD 2>/dev/null)"
            if [ "$before" != "$after" ]; then
                echo "${green}Updated to ${after:0:7}: $(git -C "$root" log -1 --format=%s 2>/dev/null)${plain}"
            else
                echo 'Already up to date.'
            fi
        fi
    fi

    local pass=(--port "$port" --remote "$remote")
    [ "$no_browser" -eq 0 ] || pass+=(--no-browser)
    exec bash "$here/launch.sh" "${pass[@]}"
}

main "$@"
