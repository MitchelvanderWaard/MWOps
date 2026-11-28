#!/usr/bin/env bash
# Installs MWops on Linux: the tools it needs, the code, and shortcuts if you want them.
#
# Run it from a terminal:
#
#     curl -fsSL https://raw.githubusercontent.com/MitchelvanderWaard/MWOps/main/install.sh | bash
#
# It asks before it installs anything. Running it again repairs or updates an existing
# installation; nothing in an existing install folder is deleted.
#
# What it does:
#   1. Installs Git, Python and Claude Code when they are missing. Git and Python come from the
#      package manager of your distribution (apt, dnf, pacman or zypper; sudo asks for your
#      password). When the distribution has no Python that is new enough, it offers to install
#      one in your user folder with uv.
#   2. Clones MWops into a folder of your choice (default: MWops in your home folder).
#   3. Creates the command "mwops", so that typing mwops in a terminal starts MWops, and a shortcut
#      on the Desktop and one in the application menu, each only if you say yes.
#   4. Sets up remote access if you say yes: a second shortcut, "MWops (remote)", and rules in the
#      firewall when ufw or firewalld is active (sudo asks for your password for that).
#   5. Tests Claude Code: is it signed in (it offers to sign in when not), and does it answer one
#      short test question. A failed test is a warning; the installation stays. With the answer
#      it shows how much of your plan limits is left and when they reset.
#   6. Offers to start MWops.
#
# Settings, as options when you run the file (with curl: "... | bash -s -- --no-start"), the first
# two also as environment variables:
#   --repo-url URL / MWOPS_REPO     where to clone from
#   --install-dir DIR / MWOPS_DIR   where to install
#   --no-command                    do not create the command "mwops"
#   --shortcuts ask|both|desktop|menu|none
#   --remote ask|no|view|control    remote access: only watch (view) or also use the buttons (control)
#   --no-firewall                   set up remote access without changing the firewall
#   --no-claude-test                do not ask Claude the test question (the sign-in is still checked)
#   --no-prompt                     take every default without asking
#   --no-start                      do not start MWops at the end
#
# Everything is inside main(), so bash has read the whole file before it runs anything: a download
# that breaks off halfway runs nothing.

main() {
    local min_python='3.14'      # the oldest Python the harness has been run on; keep equal to launcher/python.sh
    local default_repo_url='https://github.com/MitchelvanderWaard/MWOps.git'
    local repo_url="${MWOPS_REPO:-}" install_dir="${MWOPS_DIR:-}" shortcuts='ask' remote='ask'
    local desktop_dir='' menu_dir='' no_firewall=0 no_claude_test=0 no_prompt=0 no_start=0
    local command_dir='' no_command=0
    local path_at_start="$PATH"      # the PATH of this terminal, before this installer adds to it

    local red='' yellow='' green='' cyan='' plain=''
    if [ -t 1 ]; then
        red=$'\033[31m'; yellow=$'\033[33m'; green=$'\033[32m'; cyan=$'\033[36m'; plain=$'\033[0m'
    fi

    die() {
        echo
        echo "${red}The installation stopped: $1${plain}"
        exit 1
    }

    warn() { echo "${yellow}$1${plain}"; }

    step() {
        echo
        echo "${cyan}== $1${plain}"
    }

    while [ $# -gt 0 ]; do
        case "$1" in
            --repo-url) repo_url="${2:-}"; shift ;;
            --repo-url=*) repo_url="${1#*=}" ;;
            --install-dir) install_dir="${2:-}"; shift ;;
            --install-dir=*) install_dir="${1#*=}" ;;
            --shortcuts) shortcuts="${2:-}"; shift ;;
            --shortcuts=*) shortcuts="${1#*=}" ;;
            --remote) remote="${2:-}"; shift ;;
            --remote=*) remote="${1#*=}" ;;
            --desktop-dir) desktop_dir="${2:-}"; shift ;;
            --desktop-dir=*) desktop_dir="${1#*=}" ;;
            --menu-dir) menu_dir="${2:-}"; shift ;;
            --menu-dir=*) menu_dir="${1#*=}" ;;
            --command-dir) command_dir="${2:-}"; shift ;;
            --command-dir=*) command_dir="${1#*=}" ;;
            --no-command) no_command=1 ;;
            --no-firewall) no_firewall=1 ;;
            --no-claude-test) no_claude_test=1 ;;
            --no-prompt) no_prompt=1 ;;
            --no-start) no_start=1 ;;
            -h|--help)
                echo 'install.sh [--repo-url URL] [--install-dir DIR] [--no-command] [--shortcuts ask|both|desktop|menu|none]'
                echo '           [--remote ask|no|view|control] [--no-firewall] [--no-claude-test] [--no-prompt] [--no-start]'
                return 0 ;;
            *) die "Unknown option: $1" ;;
        esac
        shift
    done
    case "$shortcuts" in ask|both|desktop|menu|none) ;; *) die "--shortcuts is ask, both, desktop, menu or none, not '$shortcuts'." ;; esac
    case "$remote" in ask|no|view|control) ;; *) die "--remote is ask, no, view or control, not '$remote'." ;; esac

    # --- Asking ------------------------------------------------------------------------------------
    # With curl | bash the script itself comes in on the standard input, so questions are asked on
    # the terminal directly (file descriptor 3).
    if [ "$no_prompt" -eq 0 ]; then
        if [ -t 0 ]; then
            exec 3<&0
        elif (: </dev/tty) 2>/dev/null; then
            exec 3</dev/tty
        else
            no_prompt=1
            echo 'There is no terminal to ask questions on, so every default is taken.'
        fi
    fi

    confirm() {
        # confirm "question" [y|n]: the second argument is the answer of an empty line.
        local default="${2:-y}" hint='[Y/n]' answer
        [ "$default" = 'y' ] || hint='[y/N]'
        if [ "$no_prompt" -eq 1 ]; then [ "$default" = 'y' ]; return; fi
        while true; do
            printf '%s %s ' "$1" "$hint"
            if ! IFS= read -r answer <&3; then echo; [ "$default" = 'y' ]; return; fi
            answer="${answer//[[:space:]]/}"
            case "${answer,,}" in
                '') [ "$default" = 'y' ]; return ;;
                y|yes) return 0 ;;
                n|no) return 1 ;;
            esac
        done
    }

    # --- Tools of this installer ---------------------------------------------------------------------
    update_path() {
        # A tool installed a moment ago is on the PATH of new terminals only. The installers of
        # Claude Code and uv put their programs in ~/.local/bin.
        case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) [ -d "$HOME/.local/bin" ] && PATH="$PATH:$HOME/.local/bin" ;; esac
        export PATH
        hash -r
    }

    is_root() { [ "$(id -u)" -eq 0 ]; }

    as_root() {
        if is_root; then "$@"; else sudo "$@"; fi
    }

    local pm=''
    for pm in apt-get dnf pacman zypper ''; do
        [ -z "$pm" ] || ! command -v "$pm" >/dev/null 2>&1 || break
    done

    install_packages() {
        # install_packages "Git" git ...: asks, then installs with the package manager of the
        # distribution. Fails when there is none, when the answer is no or when it does not work.
        local name="$1" command=()
        shift
        case "$pm" in
            apt-get) command=(apt-get install -y "$@") ;;
            dnf) command=(dnf install -y "$@") ;;
            pacman) command=(pacman -S --needed --noconfirm "$@") ;;
            zypper) command=(zypper --non-interactive install "$@") ;;
            *)
                warn "$name is missing, and this installer does not know the package manager of this distribution."
                return 1 ;;
        esac
        if ! is_root && ! command -v sudo >/dev/null 2>&1; then
            warn "$name is missing, and installing it needs administrator rights (sudo was not found). As root, run:  ${command[*]}"
            return 1
        fi
        local how="${command[*]}"
        is_root || how="sudo $how"
        confirm "$name is not installed. Install it now? This runs:  $how" || return 1
        local code
        if [ "$pm" = 'apt-get' ]; then
            as_root apt-get update </dev/null
            as_root env DEBIAN_FRONTEND=noninteractive "${command[@]}" </dev/null
            code=$?
        else
            as_root "${command[@]}" </dev/null
            code=$?
        fi
        if [ "$code" -ne 0 ] && [ "$pm" = 'pacman' ]; then
            warn 'pacman could not install it. On Arch that usually means the system needs an update first:  sudo pacman -Syu'
        fi
        update_path
        return "$code"
    }

    download() {
        # Prints what is at an address.
        if command -v curl >/dev/null 2>&1; then
            curl -fsSL "$1"
        else
            wget -q -O - "$1"
        fi
    }

    need_download_tool() {
        command -v curl >/dev/null 2>&1 || command -v wget >/dev/null 2>&1 || install_packages 'curl' curl
    }

    version_at_least() {
        # Is version $1 the same as or newer than $2?
        [ -n "$1" ] && [ "$(printf '%s\n%s\n' "$1" "$2" | sort -V | head -n 1)" = "$2" ]
    }

    # --- Python ------------------------------------------------------------------------------------
    local python_path='' python_version=''

    python_info() {
        # "version|path" of one interpreter, or nothing when it does not run or is too old.
        "$@" -c '
import sys
low = tuple(int(part) for part in sys.argv[1].split("."))
if sys.version_info[:len(low)] >= low:
    print(".".join(map(str, sys.version_info[:3])) + "|" + sys.executable)
' "$min_python" 2>/dev/null </dev/null
    }

    find_python() {
        # The newest Python that is new enough: sets python_path and python_version, both empty
        # when there is none. Keep equal to launcher/python.sh.
        python_path=''
        python_version=''
        local candidates=(python3 python) name found best=''
        while IFS= read -r name; do
            candidates+=("$name")
        done < <(compgen -c python3. 2>/dev/null | grep -E '^python3\.[0-9]+$' | sort -u)
        # A Python that uv installed is not always on the PATH.
        if command -v uv >/dev/null 2>&1; then
            name="$(uv python find --system ">=$min_python" 2>/dev/null </dev/null)" && [ -n "$name" ] &&
                candidates+=("$name")
        fi
        for name in "${candidates[@]}"; do
            command -v "$name" >/dev/null 2>&1 || continue
            found="$(python_info "$name")"
            [ -n "$found" ] || continue
            if [ -z "$best" ] || [ "$(printf '%s\n%s\n' "${best%%|*}" "${found%%|*}" | sort -V | tail -n 1)" != "${best%%|*}" ]; then
                best="$found"
            fi
        done
        if [ -n "$best" ]; then
            python_version="${best%%|*}"
            python_path="${best#*|}"
        fi
    }

    distro_python_packages() {
        # The packages that give Python $min_python on this distribution, or nothing when its
        # package manager has none. Only looks; needs no administrator rights.
        local package="python$min_python" version
        case "$pm" in
            apt-get)
                apt-cache policy "$package" 2>/dev/null | grep -q 'Candidate: [0-9]' && echo "$package $package-venv" ;;
            dnf)
                [ -n "$(dnf -q repoquery "$package" 2>/dev/null </dev/null)" ] && echo "$package" ;;
            pacman)
                version="$(pacman -Si python 2>/dev/null | sed -n 's/^Version[[:space:]]*:[[:space:]]*//p' | head -n 1)"
                version_at_least "${version%%-*}" "$min_python" && echo 'python' ;;
            zypper)
                package="python${min_python//./}"
                zypper --non-interactive --quiet search --match-exact "$package" 2>/dev/null </dev/null |
                    grep -q -E "\\|[[:space:]]*${package}[[:space:]]*\\|" && echo "$package" ;;
        esac
    }

    install_python_with_uv() {
        # Python in the user folder, without administrator rights. uv is a Python manager from
        # Astral; it downloads a ready-made Python.
        echo "No package with Python $min_python or newer was found for this distribution."
        if command -v uv >/dev/null 2>&1; then
            confirm "Install Python $min_python in your user folder with uv? Nothing is installed system-wide." || return 1
        else
            need_download_tool || return 1
            confirm "Install Python $min_python in your user folder with uv? Nothing is installed system-wide. This downloads and runs the installer of uv from https://astral.sh/uv/install.sh, and uv then downloads Python." || return 1
            # In its own process, so that nothing the other installer does can end this one.
            download https://astral.sh/uv/install.sh | sh
            update_path
            if ! command -v uv >/dev/null 2>&1; then
                warn 'uv was not found after its installation.'
                return 1
            fi
        fi
        uv python install "$min_python" </dev/null
        update_path
    }

    # --- Claude Code -------------------------------------------------------------------------------
    local claude='' work=''

    find_claude() {
        claude="$(command -v claude 2>/dev/null)"
        if [ -z "$claude" ] && [ -x "$HOME/.local/bin/claude" ]; then claude="$HOME/.local/bin/claude"; fi
    }

    run_claude() {
        # run_claude SECONDS ARGUMENTS...: runs Claude Code with a time limit, in an empty folder so
        # that no project settings come along. What it printed is in $work/out and $work/err; the
        # exit code is 124 when the time ran out.
        local seconds="$1"
        shift
        mkdir -p "$work/empty"
        (cd "$work/empty" && timeout -k 5 "$seconds" "$claude" "$@" >"$work/out" 2>"$work/err" </dev/null)
    }

    claude_sign_in() {
        # 'yes', 'no', or 'unknown' when this Claude Code cannot say (an older version, for example).
        # Only reads what is stored on this computer: no request goes out.
        run_claude 30 auth status --json
        "$python_path" -c '
import json, sys
try:
    state = json.load(open(sys.argv[1], encoding="utf-8", errors="replace")).get("loggedIn")
except Exception:
    state = None
print("yes" if state is True else "no" if state is False else "unknown")
' "$work/out" 2>/dev/null || echo 'unknown'
    }

    claude_answer_problem() {
        # One real question, asked the way MWops starts its sessions (claude -p). Only this shows
        # that the sign-in, the plan or credit and the connection work together. Prints nothing
        # when Claude answered, otherwise the reason. What Claude Code reported stays in $work/out,
        # one JSON message per line, which includes the state of the plan limits.
        run_claude 120 -p 'Reply with the single word READY.' --model haiku --output-format stream-json \
            --verbose --no-session-persistence --strict-mcp-config --disable-slash-commands
        local code=$?
        if [ "$code" -eq 124 ] || [ "$code" -eq 137 ]; then
            echo 'there was no answer within two minutes.'
            return
        fi
        "$python_path" -c '
import json, re, sys
out = open(sys.argv[1], encoding="utf-8", errors="replace").read()
err = open(sys.argv[2], encoding="utf-8", errors="replace").read()
code = int(sys.argv[3])
answer = None
for line in out.splitlines():
    if "\"result\"" in line:
        try:
            message = json.loads(line)
        except ValueError:
            continue
        if isinstance(message, dict) and message.get("type") == "result":
            answer = message
if code == 0 and answer and not answer.get("is_error") and str(answer.get("result") or "").strip():
    sys.exit(0)
reason = str(answer.get("result") or "") if answer else ""
reason = reason.strip() or err.strip() or out.strip()
reason = re.sub(r"\s+", " ", reason).strip()
if len(reason) > 300:
    reason = reason[:300] + "..."
print(reason or "Claude Code stopped with exit code %d." % code)
' "$work/out" "$work/err" "$code"
    }

    show_plan_limits() {
        # What Claude Code reported about the plan limits along with the test question: per window
        # how much is left and when it resets. MWops reads the report and keeps it, so its page
        # shows the same from the first start. Says nothing when there is no report (an API key
        # has no plan limits) or when this version of MWops cannot read it.
        "$python_path" "$install_dir/harness/harness.py" limits --from "$work/out" --json 2>/dev/null </dev/null |
            "$python_path" -c '
import json, sys, time
try:
    state = json.load(sys.stdin)
except Exception:
    sys.exit(0)
for window in state.get("windows") or []:
    # Only what was measured just now, not what an earlier session left behind.
    if window.get("left") is None or time.time() - (window.get("at") or 0) > 300:
        continue
    resets = ""
    if window.get("resets"):
        moment = time.localtime(window["resets"])
        resets = ", resets " + time.strftime("%a ", moment) + str(moment.tm_mday) + time.strftime(" %b %H:%M", moment)
    print("  Plan limit, %s: %s%% left%s" % (str(window.get("label") or "").lower(), window["left"], resets))
' 2>/dev/null
    }

    # --- The install folder ------------------------------------------------------------------------
    folder_problem() {
        # Why MWops cannot be installed in this folder, or nothing when it can. Found here, before
        # the download, so that the answer is a sentence and not an error from git halfway.
        local dir="$1" root
        [ -e "$dir/.git" ] && return 0      # an installation: it is updated
        if [ -e "$dir" ] && [ ! -d "$dir" ]; then echo "$dir is a file, not a folder."; return 0; fi
        if [ "$dir" = '/' ]; then echo 'That is the root of the file system, not a folder for MWops.'; return 0; fi
        for root in /bin /boot /dev /etc /lib /lib32 /lib64 /proc /sbin /sys /usr; do
            case "$dir/" in
                "$root"/*)
                    echo "$dir is inside a folder of the system itself. MWops writes your projects and tickets in its folder and needs a place it may write without administrator rights."
                    return 0 ;;
            esac
        done
        if [ -d "$dir" ] && [ -n "$(ls -A "$dir" 2>/dev/null)" ]; then
            echo "The folder $dir exists and is not an MWops installation."
            return 0
        fi
        # The folder itself stays: git downloads into an empty folder.
        if ! { mkdir -p "$dir" && : > "$dir/.mwops-write-test" && rm -f "$dir/.mwops-write-test"; } 2>/dev/null; then
            echo "You are not allowed to write in $dir."
        fi
        return 0
    }

    full_path() {
        # A path without ".." and double slashes; the folder does not have to exist.
        realpath -m -- "$1" 2>/dev/null || printf '%s\n' "$1"
    }

    run_git() {
        # Shows what git says, indented. The exit code is git's.
        git "$@" 2>&1 </dev/null | sed -e '/^[[:space:]]*$/d' -e 's/^/  /'
        return "${PIPESTATUS[0]}"
    }

    # --- Shortcuts ---------------------------------------------------------------------------------
    desktop_quote() {
        # One argument for the Exec line of a desktop entry: in double quotes, with a backslash
        # before " ` $ and \, then every backslash doubled once more (the rule for a text value),
        # and % doubled.
        local text="$1"
        text=${text//\\/\\\\}
        text=${text//\"/\\\"}
        text=${text//\`/\\\`}
        text=${text//\$/\\\$}
        text=${text//\\/\\\\}
        text=${text//%/%%}
        printf '"%s"' "$text"
    }

    new_shortcut() {
        # new_shortcut FOLDER FILE NAME EXTRA COMMENT: writes a desktop entry and prints its path.
        local folder="$1" file="$1/$2" name="$3" extra="$4" comment="$5"
        mkdir -p "$folder" 2>/dev/null || return 1
        {
            echo '[Desktop Entry]'
            echo 'Type=Application'
            echo "Name=$name"
            echo "Comment=$comment"
            echo "Exec=bash $(desktop_quote "$start_script")${extra:+ $extra}"
            echo "Path=${install_dir//\\/\\\\}"
            echo 'Icon=utilities-terminal'
            echo 'Terminal=true'
            echo 'Categories=Development;'
        } > "$file" 2>/dev/null || return 1
        chmod +x "$file"
        # A desktop that shows icons asks to trust a new launcher first; this marks it as trusted
        # where the desktop keeps that mark with gio.
        if command -v gio >/dev/null 2>&1; then gio set "$file" metadata::trusted true >/dev/null 2>&1; fi
        printf '%s\n' "$file"
    }

    make_shortcut() {
        local path
        if path="$(new_shortcut "$@")"; then
            echo "Created $path"
        else
            warn "The shortcut in $1 could not be written."
        fi
    }

    # --- The command -------------------------------------------------------------------------------
    make_command() {
        # The command "mwops": a small script in ~/.local/bin that starts the launcher and passes
        # on what is typed after it (mwops --port 8770). Fails when it could not be written.
        local file="$command_dir/mwops" mark='# The MWops command.'
        if [ -e "$file" ] && ! grep -q -F -- "$mark" "$file" 2>/dev/null; then
            warn "$file exists and is not the MWops command, so it was left as it is."
            return 1
        fi
        if ! {
            mkdir -p "$command_dir" && {
                echo '#!/usr/bin/env bash'
                echo "$mark Written by the MWops installer; running the installer again writes it anew."
                printf 'exec bash %q "$@"\n' "$start_script"
            } > "$file" && chmod +x "$file"
        } 2>/dev/null; then
            warn "The command could not be written in $command_dir."
            return 1
        fi
        echo "Created $file"
    }

    explain_command() {
        # A command is found only when its folder is on the PATH. Says how to use the command, and
        # offers to put the folder on the PATH when it is not.
        case ":$path_at_start:" in
            *":$command_dir:"*)
                echo 'Type mwops in a terminal to start MWops.'
                return ;;
        esac
        # The file a new terminal reads, for the shells this installer knows.
        local settings='' shown
        case "${SHELL##*/}" in
            bash) settings="$HOME/.bashrc" ;;
            zsh) settings="${ZDOTDIR:-$HOME}/.zshrc" ;;
        esac
        shown="${command_dir/#"$HOME"/\~}"
        if [ -n "$settings" ] && grep -q -F -- "${command_dir#"$HOME"/}" "$settings" 2>/dev/null; then
            echo "The folder $shown is not on the PATH of this terminal, but ${settings/#"$HOME"/\~} adds it."
            echo 'Open a new terminal and type mwops to start MWops.'
            return
        fi
        echo "The folder $shown is not on your PATH, so a terminal does not find the command yet."
        if [ -n "$settings" ] && confirm "Add the folder to your PATH in ${settings/#"$HOME"/\~}?"; then
            local folder="$command_dir"
            # Written with $HOME, so that the line stays right when the home folder moves.
            case "$folder" in "$HOME"/*) folder="\$HOME/${folder#"$HOME"/}" ;; esac
            if {
                echo
                echo '# Added by the MWops installer, so that the command mwops is found.'
                echo "case \":\$PATH:\" in *\":$folder:\"*) ;; *) export PATH=\"\$PATH:$folder\" ;; esac"
            } >> "$settings" 2>/dev/null; then
                echo "Added. Open a new terminal and type mwops to start MWops."
                return
            fi
            warn "$settings could not be written."
        fi
        echo "Add $shown to your PATH to use the command. Until then, start MWops with:"
        echo "  bash \"$start_script\""
    }

    # ------------------------------------------------------------------------------------------------
    echo "${cyan}MWops installer${plain}"

    [ "$(uname -s)" = 'Linux' ] || die 'This installer is for Linux. On Windows, use install.ps1.'
    [ -n "$repo_url" ] || repo_url="$default_repo_url"
    work="$(mktemp -d 2>/dev/null)" || die 'A temporary folder could not be made.'
    # shellcheck disable=SC2064      # the folder is named now: after main() the variable is gone
    trap "rm -rf '$work'" EXIT
    update_path
    if is_root; then
        warn 'This installer runs as root, so MWops and Claude Code are set up for the root user. To install for yourself, run it without sudo.'
    fi

    # --- 1. Tools ------------------------------------------------------------------------------------
    step 'Git'
    if ! command -v git >/dev/null 2>&1; then
        install_packages 'Git' git
        command -v git >/dev/null 2>&1 || die 'Git is required. Install it and run this installer again.'
    fi
    echo "Found: $(git --version)"

    step 'Python'
    find_python
    if [ -z "$python_path" ]; then
        local packages
        packages="$(distro_python_packages)"
        if [ -n "$packages" ]; then
            # shellcheck disable=SC2086      # a list of package names
            install_packages "Python $min_python" $packages
            find_python
        fi
    fi
    if [ -z "$python_path" ]; then
        install_python_with_uv
        find_python
    fi
    [ -n "$python_path" ] || die "Python $min_python or newer is required. Install it and run this installer again."
    echo "Found: Python $python_version at $python_path"

    step 'Claude Code'
    find_claude
    if [ -z "$claude" ] &&
            confirm 'Claude Code is not installed. Install it now? This downloads and runs the official installer from https://claude.ai/install.sh.' &&
            need_download_tool; then
        # In its own process, so that nothing the other installer does can end this one.
        download https://claude.ai/install.sh | bash
        update_path
        find_claude
    fi
    if [ -n "$claude" ]; then
        echo "Found: $claude"
    else
        warn 'Claude Code is not installed. MWops will open, but no session can run until it is.'
        warn 'Install it later with:  curl -fsSL https://claude.ai/install.sh | bash'
    fi

    # --- 2. The code ---------------------------------------------------------------------------------
    step 'MWops'
    local problem
    if [ -n "$install_dir" ]; then
        # Given as an option or in MWOPS_DIR: a relative path counts from the current folder.
        case "$install_dir" in
            '~') install_dir="$HOME" ;;
            '~/'*) install_dir="$HOME/${install_dir:2}" ;;
            /*) ;;
            *) install_dir="$PWD/$install_dir" ;;
        esac
        install_dir="$(full_path "$install_dir")"
        problem="$(folder_problem "$install_dir")"
        [ -z "$problem" ] || die "$problem Choose another folder."
    else
        install_dir="$HOME/MWops"
        if [ "$no_prompt" -eq 1 ]; then
            problem="$(folder_problem "$install_dir")"
            [ -z "$problem" ] || die "$problem Choose another folder with --install-dir or MWOPS_DIR."
        else
            echo 'Your projects, tickets and run logs are kept in this folder too, so pick a place you can find.'
            echo 'Press Enter to use the folder between the brackets, or type the full path of another folder.'
            local tries=0 answer choice
            while true; do
                tries=$((tries + 1))
                [ "$tries" -le 10 ] || die 'No usable install folder was given.'
                printf 'Install folder [%s] ' "$install_dir"
                IFS= read -r answer <&3 || die 'No usable install folder was given.'
                # Without the spaces around it and the quotes a pasted path can carry.
                answer="$(printf '%s' "$answer" | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//' -e 's/^"\(.*\)"$/\1/' -e "s/^'\(.*\)'\$/\1/")"
                choice="$install_dir"
                # 'y' is a yes to the folder shown, not a folder named y.
                case "${answer,,}" in
                    ''|y|yes) ;;
                    *)
                        case "$answer" in
                            '~') answer="$HOME" ;;
                            '~/'*) answer="$HOME/${answer:2}" ;;
                        esac
                        # A bare name would land in the folder this terminal happens to be in.
                        case "$answer" in
                            /*) ;;
                            *)
                                warn "'$answer' is not a full path. Type one that starts with /, like $HOME/$answer, or press Enter for the folder between the brackets."
                                continue ;;
                        esac
                        choice="$(full_path "$answer")" ;;
                esac
                problem="$(folder_problem "$choice")"
                if [ -n "$problem" ]; then
                    warn "$problem Type the full path of another folder."
                    continue
                fi
                install_dir="$choice"
                break
            done
        fi
    fi

    if [ -e "$install_dir/.git" ]; then
        echo "There is an installation in $install_dir already; updating it."
        run_git -C "$install_dir" pull --ff-only ||
            warn 'The update did not succeed; the installed version stays as it is.'
    else
        echo "Downloading MWops to $install_dir"
        run_git clone "$repo_url" "$install_dir" ||
            die "Downloading from $repo_url failed. Check the internet connection and run this installer again."
    fi

    local start_script="$install_dir/launcher/start.sh"
    if [ ! -f "$start_script" ] || [ ! -f "$install_dir/harness/harness.py" ]; then
        die "The download in $install_dir is incomplete: the launcher for Linux or the harness is missing."
    fi
    "$python_path" "$install_dir/harness/harness.py" --help >/dev/null 2>&1 </dev/null ||
        die "MWops does not start with Python $python_version. Nothing else was changed."
    echo "${green}MWops is installed and starts.${plain}"

    # --- 3. Command and shortcuts --------------------------------------------------------------------
    step 'Command and shortcuts'
    [ -n "$command_dir" ] || command_dir="$HOME/.local/bin"
    local has_command=0
    if [ "$no_command" -eq 0 ] &&
            confirm 'Create the command "mwops", so that typing mwops in a terminal starts MWops?' &&
            make_command; then
        has_command=1
        explain_command
    fi
    if [ -z "$desktop_dir" ]; then
        if command -v xdg-user-dir >/dev/null 2>&1; then desktop_dir="$(xdg-user-dir DESKTOP 2>/dev/null)"; fi
        # xdg-user-dir answers with the home folder when no Desktop folder is set.
        if [ -z "$desktop_dir" ] || [ "${desktop_dir%/}" = "${HOME%/}" ]; then desktop_dir="$HOME/Desktop"; fi
    fi
    [ -n "$menu_dir" ] || menu_dir="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
    local on_desktop=0 in_menu=0 has_desktop='n'
    case "$shortcuts" in both|desktop) on_desktop=1 ;; esac
    case "$shortcuts" in both|menu) in_menu=1 ;; esac
    if [ "$shortcuts" = 'ask' ]; then
        # A shortcut is of use on a computer with a desktop only; without one the answer of an
        # empty line is no.
        if [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}${XDG_CURRENT_DESKTOP:-}" ] || [ -d "$desktop_dir" ]; then has_desktop='y'; fi
        [ "$has_desktop" = 'y' ] || echo 'No desktop was found on this computer.'
        confirm 'Create a shortcut on the Desktop?' "$has_desktop" && on_desktop=1
        confirm 'Create a shortcut in the application menu?' "$has_desktop" && in_menu=1
    fi
    local start_text='Start MWops: update, start the server and open the page'
    [ "$on_desktop" -eq 0 ] || make_shortcut "$desktop_dir" 'mwops.desktop' 'MWops' '' "$start_text"
    [ "$in_menu" -eq 0 ] || make_shortcut "$menu_dir" 'mwops.desktop' 'MWops' '' "$start_text"
    if [ "$on_desktop" -eq 0 ] && [ "$in_menu" -eq 0 ] && [ "$has_command" -eq 0 ]; then
        echo 'No command and no shortcuts. Start MWops with:'
        echo "  bash \"$start_script\""
    fi

    # --- 4. Remote access ----------------------------------------------------------------------------
    step 'Remote access'
    local remote_mode="$remote"
    if [ "$remote" = 'ask' ]; then
        remote_mode='no'
        echo 'MWops can also show its page on a phone or another device on your home network. That stays off unless you start'
        echo 'MWops with a second shortcut, "MWops (remote)".'
        if confirm 'Set up remote access?' n; then
            remote_mode='view'
            if confirm 'May the other device also use the buttons (approve, start runs)? No: it can only watch.' n; then
                remote_mode='control'
            fi
        fi
    fi
    if [ "$remote_mode" = 'no' ]; then
        echo 'Not set up. Run this installer again to add it later.'
    else
        local remote_text='Start MWops with remote access: the page also opens on a phone or another device on your home network'
        [ "$on_desktop" -eq 0 ] ||
            make_shortcut "$desktop_dir" 'mwops-remote.desktop' 'MWops (remote)' "--remote $remote_mode" "$remote_text"
        [ "$in_menu" -eq 0 ] ||
            make_shortcut "$menu_dir" 'mwops-remote.desktop' 'MWops (remote)' "--remote $remote_mode" "$remote_text"
        if [ "$has_command" -eq 1 ]; then
            echo "With the command, start MWops with remote access with:  mwops --remote $remote_mode"
        elif [ "$on_desktop" -eq 0 ] && [ "$in_menu" -eq 0 ]; then
            echo 'Start MWops with remote access with:'
            echo "  bash \"$start_script\" --remote $remote_mode"
        fi

        local firewall_script="$install_dir/launcher/firewall.sh"
        if [ "$no_firewall" -eq 1 ]; then
            echo 'The firewall was left as it is (--no-firewall).'
        elif [ ! -f "$firewall_script" ]; then
            warn 'This version of MWops has no firewall script for Linux; the firewall was left as it is.'
        elif ! bash "$firewall_script" --check --port 8765 >/dev/null 2>&1; then
            # ufw or firewalld is active and the rules are missing, or looking needs administrator rights.
            echo 'A firewall is active on this computer. The other device gets through it with rules for inbound TCP port 8765,'
            echo 'from the private addresses of a home network only.'
            if [ "$no_prompt" -eq 1 ] && ! is_root && ! sudo -n true 2>/dev/null; then
                warn 'That needs your password, so it was not done. Create the rules later with:'
                warn "  bash \"$firewall_script\""
            else
                local made=0
                if [ "$no_prompt" -eq 1 ]; then
                    bash "$firewall_script" --port 8765 </dev/null && made=1
                else
                    bash "$firewall_script" --port 8765 <&3 && made=1
                fi
                if [ "$made" -eq 0 ]; then
                    warn 'Without the rules the other device may not get through. Create them later with:'
                    warn "  bash \"$firewall_script\""
                fi
            fi
        else
            bash "$firewall_script" --check --port 8765
        fi
    fi

    # --- 5. Claude Code test -------------------------------------------------------------------------
    if [ -n "$claude" ]; then
        step 'Claude Code test'
        echo 'MWops runs its sessions through Claude Code. That needs a paid Claude plan or an API key, and'
        echo 'signing in once in your browser.'
        local signed_in
        signed_in="$(claude_sign_in)"
        if [ "$signed_in" = 'no' ]; then
            warn 'Claude Code is not signed in.'
            if [ "$no_prompt" -eq 0 ] && confirm 'Sign in now with a Claude plan? Your browser opens for it. (With an API key: answer no.)'; then
                "$claude" auth login <&3
                signed_in="$(claude_sign_in)"
            fi
        fi
        if [ "$signed_in" = 'no' ]; then
            warn 'MWops will open, but no session can run until Claude Code is signed in. Sign in with:'
            warn '  claude auth login'
            warn 'With an API key instead of a Claude plan: put it in ~/.bashrc (export ANTHROPIC_API_KEY=...) and open a new terminal.'
            warn 'Run this installer again afterwards to test it.'
        elif [ "$no_claude_test" -eq 1 ]; then
            [ "$signed_in" != 'yes' ] || echo 'Claude Code is signed in.'
            echo 'The test question was skipped (--no-claude-test).'
        else
            [ "$signed_in" != 'yes' ] || echo 'Claude Code is signed in.'
            echo 'Asking Claude one short test question, to see that a session really runs. This uses a very'
            echo 'small part of your plan or credit...'
            problem="$(claude_answer_problem)"
            if [ -z "$problem" ]; then
                echo "${green}Claude answered: Claude Code works.${plain}"
                show_plan_limits
            else
                warn "Claude Code did not answer the test question: $problem"
                warn 'MWops will open, but its sessions will fail the same way. Check the sign-in, your plan or'
                warn 'credit and the internet connection, and test again with:'
                warn '  claude -p "Say ready"'
            fi
        fi
    fi

    step 'Done'
    echo "MWops is in $install_dir"
    echo 'Every start checks for a new version, installs new dependencies and opens the page in your browser.'
    if [ "$no_start" -eq 0 ] && confirm 'Start MWops now? It runs in this terminal; closing it stops MWops.'; then
        rm -rf "$work"
        trap - EXIT
        if [ "$no_prompt" -eq 0 ]; then
            exec bash "$start_script" <&3
        fi
        exec bash "$start_script"
    fi
}

main "$@"
