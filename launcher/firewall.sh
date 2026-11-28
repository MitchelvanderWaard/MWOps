#!/usr/bin/env bash
# MWops remote access on Linux: the firewall rules that let a device on your home network reach
# the page while MWops runs with remote access (the "MWops (remote)" shortcut, or start.sh --remote).
#
#   firewall.sh [--port 8765]            create the rules
#   firewall.sh [--port 8765] --remove   remove them again
#   firewall.sh [--port 8765] --check    only look: say what is wrong and how to repair it
#
# It knows two firewalls: ufw (usual on Ubuntu and Debian) and firewalld (usual on Fedora, RHEL and
# openSUSE). When neither is active it changes nothing. Another firewall (your own nftables or
# iptables rules, for example) has to allow the port itself.
#
# The rules allow inbound TCP on that one port from the private IPv4 ranges only (10.0.0.0/8,
# 172.16.0.0/12 and 192.168.0.0/16): the addresses a home network hands out. With firewalld they
# go into the zones that are in use at that moment.
#
# Changing a firewall needs administrator rights: sudo asks for your password. --check never
# changes anything; where looking needs administrator rights too (ufw), it says so instead.
#
# Exit code 0: the rules are as asked, or there is no firewall to change (--check: nothing is
# wrong). 1: they are not. 2: --check could not look.

main() {
    local port=8765 remove=0 check=0
    while [ $# -gt 0 ]; do
        case "$1" in
            --port) port="${2:-}"; shift ;;
            --port=*) port="${1#*=}" ;;
            --remove) remove=1 ;;
            --check) check=1 ;;
            -h|--help)
                echo 'firewall.sh [--port 8765] [--remove | --check]'
                return 0 ;;
            *) echo "Unknown option: $1" >&2; return 2 ;;
        esac
        shift
    done
    case "$port" in ''|*[!0-9]*) echo "--port needs a number, not '$port'." >&2; return 2 ;; esac

    local here ranges=(10.0.0.0/8 172.16.0.0/12 192.168.0.0/16) comment='MWops remote access'
    here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
    local fix="bash \"$here/firewall.sh\""
    [ "$port" = '8765' ] || fix="$fix --port $port"

    local red='' yellow='' green='' plain=''
    if [ -t 1 ]; then
        red=$'\033[31m'; yellow=$'\033[33m'; green=$'\033[32m'; plain=$'\033[0m'
    fi

    find_tool() {
        # ufw lives in /usr/sbin, which is not on every user's PATH.
        local folder
        if command -v "$1" 2>/dev/null; then return 0; fi
        for folder in /usr/sbin /sbin; do
            if [ -x "$folder/$1" ]; then echo "$folder/$1"; return 0; fi
        done
        return 1
    }

    is_root() { [ "$(id -u)" -eq 0 ]; }

    as_root() {
        if is_root; then "$@"; else sudo "$@"; fi
    }

    # --- Which firewall is active ----------------------------------------------------------------
    firewalld_runs() {
        [ "$("$tool" --state 2>/dev/null)" = 'running' ] && return 0
        # firewalld does not answer every user; then look whether the program itself runs.
        ps -eo comm= 2>/dev/null | grep -q -x 'firewalld'
    }

    local firewall='none' tool=''
    if tool="$(find_tool firewall-cmd)" && firewalld_runs; then
        firewall='firewalld'
    elif tool="$(find_tool ufw)" && grep -q -i '^[[:space:]]*ENABLED=yes' /etc/ufw/ufw.conf 2>/dev/null; then
        firewall='ufw'
    fi

    # --- ufw -------------------------------------------------------------------------------------
    ufw_missing() {
        # How many of the rules are not there. Reading the rules of ufw needs administrator rights.
        local status range missing=0
        status="$(as_root "$tool" status 2>/dev/null)" || return 2
        for range in "${ranges[@]}"; do
            printf '%s\n' "$status" | grep -q -E "^$port/tcp[[:space:]]+ALLOW([[:space:]]+IN)?[[:space:]]+$range([[:space:]]|\$)" ||
                missing=$((missing + 1))
        done
        echo "$missing"
    }

    ufw_set() {
        local range
        for range in "${ranges[@]}"; do
            if [ "$remove" -eq 1 ]; then
                as_root "$tool" delete allow proto tcp from "$range" to any port "$port" >/dev/null 2>&1
            else
                as_root "$tool" allow proto tcp from "$range" to any port "$port" comment "$comment" >/dev/null || return 1
            fi
        done
    }

    # --- firewalld -------------------------------------------------------------------------------
    firewalld_rule() {
        echo "rule family=\"ipv4\" source address=\"$1\" port port=\"$port\" protocol=\"tcp\" accept"
    }

    firewalld_zones() {
        # The zones in use now; the default zone when none is named. "$@" is how firewall-cmd is called.
        local zones
        zones="$("$@" --get-active-zones 2>/dev/null | sed -n 's/^\([^[:space:]][^[:space:]]*\).*/\1/p')"
        [ -n "$zones" ] || zones="$("$@" --get-default-zone 2>/dev/null)"
        echo "$zones"
    }

    firewalld_missing() {
        # How many of the rules are not there, counted over the zones in use. $1: 'root' to ask
        # with administrator rights; $2: '--permanent' for the saved rules, empty for the running ones.
        local call=("$tool") zone range answer missing=0 zones
        if [ "$1" = 'root' ]; then call=(as_root "$tool"); fi
        zones="$(firewalld_zones "${call[@]}")"
        [ -n "$zones" ] || return 2
        for zone in $zones; do
            for range in "${ranges[@]}"; do
                answer="$("${call[@]}" ${2:+"$2"} --zone="$zone" --query-rich-rule="$(firewalld_rule "$range")" 2>/dev/null)"
                case "$answer" in
                    yes) ;;
                    no) missing=$((missing + 1)) ;;
                    *) return 2 ;;
                esac
            done
        done
        echo "$missing"
    }

    firewalld_set() {
        local zone range verb='--add-rich-rule' zones
        [ "$remove" -eq 0 ] || verb='--remove-rich-rule'
        zones="$(firewalld_zones as_root "$tool")"
        [ -n "$zones" ] || return 1
        for zone in $zones; do
            for range in "${ranges[@]}"; do
                # Once for the running firewall and once for the saved one, so that nothing has to
                # be reloaded.
                as_root "$tool" --zone="$zone" "$verb=$(firewalld_rule "$range")" >/dev/null 2>&1
                as_root "$tool" --permanent --zone="$zone" "$verb=$(firewalld_rule "$range")" >/dev/null 2>&1
            done
        done
        return 0
    }

    missing_now() {
        # The number of missing rules, looked up with administrator rights; exit code 2 when that
        # does not work. With firewalld a rule counts when it is both running and saved (or, for
        # removing, gone from both).
        local saved running
        if [ "$firewall" = 'ufw' ]; then
            ufw_missing
            return
        fi
        running="$(firewalld_missing root '')" || return 2
        saved="$(firewalld_missing root --permanent)" || return 2
        if [ "$remove" -eq 1 ]; then
            echo $((running < saved ? running : saved))
        else
            echo $((running > saved ? running : saved))
        fi
    }

    # --- Only look ---------------------------------------------------------------------------------
    if [ "$check" -eq 1 ]; then
        local missing=''
        case "$firewall" in
            none)
                echo "  Firewall: no active ufw or firewalld was found. Another firewall on this computer has to allow TCP port $port itself."
                return 0 ;;
            ufw)
                # Reading the rules of ufw needs administrator rights; only when those are there
                # without a question.
                if is_root || sudo -n true 2>/dev/null; then missing="$(ufw_missing)" || missing=''; fi ;;
            firewalld)
                missing="$(firewalld_missing user '')" || missing=''
                if [ -z "$missing" ] && { is_root || sudo -n true 2>/dev/null; }; then
                    missing="$(firewalld_missing root '')" || missing=''
                fi ;;
        esac
        if [ -z "$missing" ]; then
            echo "  ${yellow}The firewall $firewall is active. Whether it lets the other device through on port $port cannot be seen${plain}"
            echo "  ${yellow}without administrator rights. If the other device gets no answer, create the rules with (sudo asks for your password):${plain}"
            echo "  ${yellow}  $fix${plain}"
            return 2
        fi
        if [ "$missing" -gt 0 ]; then
            echo "  ${yellow}The firewall $firewall has no MWops rules for port $port (or not all of them), so the other device may not get through.${plain}"
            echo "  ${yellow}Create them with (sudo asks for your password):${plain}"
            echo "  ${yellow}  $fix${plain}"
            return 1
        fi
        echo "  Firewall ($firewall): the MWops rules for port $port are in place."
        return 0
    fi

    # --- Create or remove --------------------------------------------------------------------------
    if [ "$firewall" = 'none' ]; then
        echo "No active ufw or firewalld was found, so nothing was changed. Another firewall on this computer has to allow TCP port $port itself."
        return 0
    fi
    if ! is_root; then
        if ! command -v sudo >/dev/null 2>&1; then
            echo "${red}Changing the firewall needs administrator rights and sudo was not found. Run this script as root.${plain}"
            return 1
        fi
        echo "Changing the firewall ($firewall) needs administrator rights: sudo may ask for your password."
        if ! sudo -v; then
            echo "${yellow}The firewall was not changed: no administrator rights.${plain}"
            return 1
        fi
    fi

    local before
    before="$(missing_now)" || before=''
    if [ "$remove" -eq 0 ] && [ "$before" = '0' ]; then
        echo "The firewall rules for port $port are there already ($firewall)."
        return 0
    fi
    if [ "$remove" -eq 1 ] && [ "$before" = "${#ranges[@]}" ]; then
        echo "There are no MWops firewall rules for port $port ($firewall)."
        return 0
    fi

    if [ "$firewall" = 'ufw' ]; then ufw_set; else firewalld_set; fi

    local after
    after="$(missing_now)" || after=''
    if [ "$remove" -eq 1 ]; then
        if [ "$after" != "${#ranges[@]}" ]; then
            echo "${yellow}The firewall rules were not all removed.${plain}"
            return 1
        fi
        echo "${green}Removed the firewall rules for port $port ($firewall).${plain}"
        return 0
    fi
    if [ "$after" != '0' ]; then
        echo "${yellow}The firewall was not changed.${plain}"
        return 1
    fi
    echo "${green}Created the firewall rules \"$comment\" ($firewall): inbound TCP port $port, from ${ranges[*]}.${plain}"
    return 0
}

main "$@"
