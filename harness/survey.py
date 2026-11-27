"""Wat er al in een projectmap staat, voordat de harness er iets mee doet.

Een project hoeft niet leeg te beginnen: de eigenaar kan een map toevoegen waarin al code staat. Deze module kijkt
dan wat er is, zonder sessie en zonder iets te schrijven: staan er bestanden, is het een git-repository (met welke
tak, en waar staat hij op GitHub), is er al een CLAUDE.md, en welke bestanden zijn gewijzigd en niet vastgelegd.

  look(root)     de feiten als dict (kort bewaard: de pagina ververst elke paar seconden)
  lines(found)   dezelfde feiten als zinnen voor de eigenaar (de opdrachtregel en de pagina)
  facts(found)   dezelfde feiten voor de opdracht aan de sessie van de opzet (Engels)

De opzet (bootstrap.py) gebruikt dit om een project met bestaande code anders aan te pakken dan een lege map: eerst
beschrijven wat er is, dan plannen vanaf daar.
"""
from __future__ import annotations

import os
import re
import subprocess
import threading
import time
from pathlib import Path

TOP = 200            # zoveel namen op het hoogste niveau worden hoogstens geteld
NAMED = 12           # zoveel daarvan worden genoemd
LISTED = 200         # zoveel gewijzigde bestanden worden hoogstens bewaard
GIT_S = 15           # zo lang mag één git-opdracht duren; daarna geldt de stand als onbekend
KEEP_S = 20          # zo lang blijft een stand bewaard

_seen: dict = {}
_lock = threading.Lock()


def _git(root: Path, *args: str) -> tuple[int, str]:
    try:
        # --no-optional-locks: de pagina kijkt elke paar seconden; zo zit ze een git-opdracht van de eigenaar
        # in dezelfde map niet in de weg.
        proc = subprocess.run(["git", "--no-optional-locks", "-C", str(root), *args], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=GIT_S,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired):
        return 1, ""
    return proc.returncode, proc.stdout or ""


def clean_url(url: str) -> str:
    """Het adres van een remote zonder naam of wachtwoord erin (https://naam:geheim@host/... komt voor)."""
    return re.sub(r"^(\w+://)[^/@\s]+@", r"\1", url.strip())


def github_name(url: str) -> str:
    """'eigenaar/naam' als de remote op github.com staat, anders ''."""
    hit = re.match(r"(?:https?://|ssh://(?:git@)?|git@)github\.com[:/]([\w.-]+)/([\w.-]+?)(?:\.git)?/?$", clean_url(url),
                   re.I)
    return f"{hit.group(1)}/{hit.group(2)}" if hit else ""


def _changed(root: Path) -> tuple[list[str], bool]:
    """De paden die afwijken van de laatste commit, en of dat te lezen was."""
    code, out = _git(root, "status", "--porcelain", "-z")
    if code != 0:
        return [], False
    paths, parts, i = [], out.split("\0"), 0
    while i < len(parts):
        entry = parts[i]
        i += 1
        if len(entry) < 4:
            continue
        if entry[0] in "RC":
            i += 1                                          # bij hernoemen volgt het oude pad als eigen veld
        paths.append(entry[3:])
    return paths, True


def look(root, fresh: bool = False) -> dict:
    """De feiten over de projectmap. 'existing': er staat al iets in (de map .git telt niet mee)."""
    root = Path(root)
    key = str(root)
    with _lock:
        kept = _seen.get(key)
        if kept and not fresh and time.time() - kept[0] < KEEP_S:
            return kept[1]
    found = {"folder": root.is_dir(), "existing": False, "count": 0, "more": False, "names": [], "git": False,
             "commits": False, "branch": "", "remote": "", "github": "", "claude": False, "changed": [],
             "changed_count": 0, "known": True}
    if found["folder"]:
        try:
            names = sorted((e.name + ("/" if e.is_dir() else "") for e in _first(root, TOP + 1) if e.name != ".git"),
                           key=lambda n: (not n.endswith("/"), n.lower()))
        except OSError:
            names, found["known"] = [], False
        found.update(count=min(len(names), TOP), more=len(names) > TOP, names=names[:NAMED], existing=bool(names),
                     claude=(root / "CLAUDE.md").is_file(), git=(root / ".git").exists())
    if found["git"]:
        found["commits"] = _git(root, "rev-parse", "--verify", "--quiet", "HEAD")[0] == 0
        code, out = _git(root, "symbolic-ref", "--short", "-q", "HEAD")
        found["branch"] = out.strip() if code == 0 else ""
        code, out = _git(root, "remote", "get-url", "origin")
        if code == 0 and out.strip():
            found["remote"] = clean_url(out.splitlines()[0])
            found["github"] = github_name(found["remote"])
        if found["commits"]:
            paths, ok = _changed(root)
            found.update(changed=paths[:LISTED], changed_count=len(paths), known=found["known"] and ok)
    with _lock:
        _seen[key] = (time.time(), found)
    return found


def _first(root: Path, limit: int) -> list:
    """De eerste 'limit' dingen in de map; een map met honderdduizend bestanden wordt niet helemaal gelezen."""
    out = []
    with os.scandir(root) as entries:
        for entry in entries:
            out.append(entry)
            if len(out) >= limit + 1:                       # één extra, voor het geval .git ertussen zit
                break
    return out


def _count(found: dict) -> str:
    return f"{'meer dan ' if found['more'] else ''}{found['count']}"


def lines(found: dict, limit: int = 8) -> list[str]:
    """De feiten als zinnen voor de eigenaar. Leeg als de map leeg is of nog niet bestaat."""
    if not found["existing"]:
        return []
    names = ", ".join(n.rstrip("/") for n in found["names"]) + (", ..." if found["count"] > len(found["names"]) else "")
    out = [f"In de projectmap staat al iets: {_count(found)} op het hoogste niveau ({names})."]
    if not found["git"]:
        out.append("Het is geen git-repository.")
    elif not found["commits"]:
        out.append("Het is een git-repository zonder commits.")
    else:
        out.append("Het is een git-repository" + (f" op de tak {found['branch']}." if found["branch"] else
                                                  " zonder tak (losse HEAD)."))
    if found["github"]:
        out.append(f"De repository staat op GitHub: {found['github']}.")
    if found["claude"]:
        out.append("Er is al een CLAUDE.md; die blijft staan.")
    if found["changed_count"]:
        shown = found["changed"][:limit]
        rest = found["changed_count"] - len(shown)
        out.append(f"Niet vastgelegd: {found['changed_count']} gewijzigd of nieuw ({', '.join(shown)}"
                   + (f" en nog {rest}" if rest else "") + ").")
    elif found["git"] and found["commits"] and not found["known"]:
        out.append("Of er iets niet is vastgelegd, was niet te lezen (git status lukte niet).")
    return out


def facts(found: dict, limit: int = 30) -> str:
    """De feiten voor de sessie van de opzet, als regels in de opdracht (Engels)."""
    names = ", ".join(found["names"]) + (", ..." if found["count"] > len(found["names"]) else "")
    rows = [f"- {'more than ' if found['more'] else ''}{found['count']} files and folders at the top level: {names}"]
    if not found["git"]:
        rows.append("- not a git repository")
    elif not found["commits"]:
        rows.append("- a git repository without commits yet")
    else:
        rows.append("- a git repository" + (f" on branch {found['branch']}" if found["branch"] else
                                            " with a detached HEAD")
                    + (f", on GitHub as {found['github']}" if found["github"] else ""))
    rows.append("- CLAUDE.md exists" if found["claude"] else "- no CLAUDE.md yet")
    if found["changed_count"]:
        shown = found["changed"][:limit]
        rest = found["changed_count"] - len(shown)
        rows.append(f"- {found['changed_count']} files or folders with uncommitted changes: {', '.join(shown)}"
                    + (f" and {rest} more" if rest else ""))
    elif found["git"] and found["commits"] and found["known"]:
        rows.append("- no uncommitted changes")
    return "\n".join(rows)
