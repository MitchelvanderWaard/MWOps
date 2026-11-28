# Which Python MWops runs with on Linux. launch.sh reads this file (sourced). install.sh carries
# its own copy of find_python, because it runs before this folder exists.

MIN_PYTHON='3.14'      # the oldest Python the harness has been run on; keep equal to install.sh and python.ps1

python_info() {
    # "version|path" of one interpreter, or nothing when it does not run or is too old.
    "$@" -c '
import sys
low = tuple(int(part) for part in sys.argv[1].split("."))
if sys.version_info[:len(low)] >= low:
    print(".".join(map(str, sys.version_info[:3])) + "|" + sys.executable)
' "$MIN_PYTHON" 2>/dev/null </dev/null
}

find_python() {
    # The newest Python that is new enough: sets PYTHON_PATH and PYTHON_VERSION, both empty when
    # there is none.
    PYTHON_PATH=''
    PYTHON_VERSION=''
    local candidates=(python3 python) name found best=''
    while IFS= read -r name; do
        candidates+=("$name")
    done < <(compgen -c python3. 2>/dev/null | grep -E '^python3\.[0-9]+$' | sort -u)
    # A Python that uv installed is not always on the PATH.
    if command -v uv >/dev/null 2>&1; then
        name="$(uv python find --system ">=$MIN_PYTHON" 2>/dev/null </dev/null)" && [ -n "$name" ] &&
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
        PYTHON_VERSION="${best%%|*}"
        PYTHON_PATH="${best#*|}"
    fi
}

get_requirements() {
    # The packages requirements.txt asks for. None: MWops runs on the Python found, without .venv.
    [ -f "$1/requirements.txt" ] || return 0
    grep -v -E '^[[:space:]]*(#|$)' "$1/requirements.txt"
}
