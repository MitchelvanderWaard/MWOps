"""De gebruikslimiet van het abonnement: hoeveel er per venster is verbruikt en wanneer het venster opnieuw begint.

Claude Code meldt die stand bij elke sessie als 'rate_limit_event'. call_claude (run.py) geeft elke melding hier af
(record); de laatste stand per venster staat in runs/_limiet.json, voor de pagina en voor 'harness.py limits'. De
stand is dus zo vers als de laatste sessie; refresh() stelt één korte vraag om een nieuwe te krijgen. Er is geen
opdracht van Claude Code die de stand geeft zonder sessie.

Welke vensters er zijn hangt af van het abonnement (five_hour, seven_day, seven_day_opus, seven_day_sonnet,
overage); wat Claude Code meldt, wordt getoond. Met een API-sleutel is er geen abonnementslimiet en komt er niets.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from common import RUNS

FILE = RUNS / "_limiet.json"
KEEP_S = 8 * 24 * 3600                                 # zo lang niet meer gemeld: dat venster is er niet (meer)
REFRESH_TIMEOUT_S = 120
QUESTION = "Reply with the single word READY."
# Venster -> (naam in de uitvoer van de opdracht, naam op de pagina). Een onbekend venster houdt zijn eigen naam.
LABELS = {"five_hour": ("5 uur", "5 hours"), "seven_day": ("week", "Week"),
          "seven_day_opus": ("week (Opus)", "Week (Opus)"), "seven_day_sonnet": ("week (Sonnet)", "Week (Sonnet)"),
          "overage": ("extra verbruik", "Extra usage")}
ORDER = list(LABELS)


def label(name: str, english: bool = False) -> str:
    return LABELS[name][1 if english else 0] if name in LABELS else name.replace("_", " ")


def _number(value) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def windows_of(event) -> dict:
    """De vensters uit één melding: {naam: {"used": 0..1 of None, "resets": unix-tijd of 0, "status": tekst}}.

    'unifiedWindows' noemt alle vensters tegelijk, maar staat niet in de documentatie van Claude Code. Ontbreekt
    het, dan geldt het ene venster dat de melding zelf noemt (rateLimitType, utilization, resetsAt).
    """
    info = event.get("rate_limit_info") if isinstance(event, dict) else None
    if not isinstance(info, dict):
        return {}

    def one(raw: dict) -> dict:
        used = _number(raw.get("utilization"))
        resets = _number(raw.get("resetsAt", raw.get("resets_at"))) or 0
        if resets > 1e11:                              # milliseconden in plaats van seconden
            resets /= 1000
        return {"used": None if used is None else min(max(used, 0.0), 1.0), "resets": int(resets),
                "status": str(raw.get("status") or "")}

    found = {}
    unified = info.get("unifiedWindows")
    if isinstance(unified, dict):
        for name, raw in unified.items():
            if isinstance(raw, dict):
                found[str(name)] = one(raw)
    kind = info.get("rateLimitType", info.get("rate_limit_type"))
    if kind and str(kind) not in found:
        found[str(kind)] = one(info)
    return found


def load() -> dict:
    """De bewaarde stand: {"at": unix-tijd van de laatste melding, "windows": {naam: venster met "at"}}."""
    try:
        data = json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = None
    if not isinstance(data, dict) or not isinstance(data.get("windows"), dict):
        return {"at": 0, "windows": {}}
    data["windows"] = {name: w for name, w in data["windows"].items() if isinstance(w, dict)}
    return data


def record(event, now: float | None = None) -> bool:
    """Bewaart de stand uit één melding. Geeft nooit een fout: een sessie mag hier niet op stuklopen."""
    try:
        found = windows_of(event)
        if not found:
            return False
        now = int(now or time.time())
        data = load()
        for name, window in found.items():
            old = data["windows"].get(name) or {}
            if window["used"] is None and old.get("used") is not None and old.get("resets") == window["resets"]:
                continue                               # deze melding noemt geen verbruik: het laatst bekende blijft
            data["windows"][name] = {**window, "at": now}
        data["windows"] = {name: w for name, w in data["windows"].items() if now - (w.get("at") or 0) < KEEP_S}
        data["at"] = now
        RUNS.mkdir(parents=True, exist_ok=True)
        tmp = FILE.with_name(f"{FILE.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        os.replace(tmp, FILE)
        return True
    except Exception:
        return False


def state(now: float | None = None) -> list[dict]:
    """De vensters voor de weergave, het kortste eerst. Per venster: name, used (0..1 of None), left (procent dat
    nog over is, of None), resets, at, status, en past: het venster is na de meting opnieuw begonnen, dus het
    verbruik van toen zegt niets meer."""
    now = now or time.time()
    out = []
    for name, w in load()["windows"].items():
        used = _number(w.get("used"))
        resets = int(_number(w.get("resets")) or 0)
        past = bool(resets and resets <= now)
        out.append({"name": name, "used": used, "left": None if used is None or past else round((1 - used) * 100),
                    "resets": resets, "at": int(_number(w.get("at")) or 0), "status": str(w.get("status") or ""),
                    "past": past})
    return sorted(out, key=lambda w: (ORDER.index(w["name"]) if w["name"] in ORDER else len(ORDER), w["name"]))


def read_stream(lines) -> tuple[bool, str]:
    """Bewaart de meldingen uit de uitvoer van een sessie (stream-json). Geeft (er kwam een stand binnen, de
    foutmelding van de sessie of leeg)."""
    found, error = False, ""
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        if event.get("type") == "rate_limit_event":
            found = record(event) or found
        elif event.get("type") == "result" and event.get("is_error"):
            error = str(event.get("result") or event.get("subtype") or "")
    return found, error


def refresh() -> tuple[str, str]:
    """Stelt Claude één korte vraag, met het goedkoopste model: die sessie meldt de limiet zoals elke andere.

    Geeft (code, toelichting); de code is leeg als er een stand binnenkwam. Anders: 'no_claude', 'timeout',
    'start' (Claude Code start niet), 'error' (de sessie gaf een fout) of 'none' (een antwoord zonder limiet,
    bijvoorbeeld met een API-sleutel)."""
    exe = shutil.which("claude")
    if not exe:
        return "no_claude", ""
    cmd = [exe, "-p", QUESTION, "--model", "haiku", "--output-format", "stream-json", "--verbose",
           "--no-session-persistence", "--strict-mcp-config", "--disable-slash-commands"]
    # In een lege map, zodat er geen instellingen van een project meekomen.
    with tempfile.TemporaryDirectory(prefix="harness-limiet-") as folder:
        try:
            proc = subprocess.run(cmd, cwd=folder, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=REFRESH_TIMEOUT_S,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired:
            return "timeout", ""
        except OSError as exc:
            return "start", str(exc)
    found, error = read_stream((proc.stdout or "").splitlines())
    if found:
        return "", ""
    if error or proc.returncode != 0:
        said = " ".join((error or proc.stderr or "").split())[:300]
        from run import auth_text                          # hier en niet bovenaan: run importeert deze module
        return "error", auth_text(said) or said            # niet aangemeld: zeg wat de eigenaar moet doen
    return "none", ""


REFRESH_TEXT = {"no_claude": "De opdracht 'claude' is niet gevonden.",
                "timeout": "Claude Code gaf binnen twee minuten geen antwoord.",
                "start": "Claude Code start niet",
                "error": "De sessie gaf een fout",
                "none": "Claude Code meldde geen limiet (met een API-sleutel is er geen abonnementslimiet)."}


def moment(unix: float) -> str:
    return time.strftime("%d-%m %H:%M", time.localtime(unix)) if unix else "onbekend"


def cmd_limits(args) -> int:
    """harness.py limits [--refresh] [--from BESTAND] [--json]"""
    code, detail = "", ""
    if args.source:
        try:
            lines = Path(args.source).read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError as exc:
            raise SystemExit(f"Niet te lezen: {exc}")
        read_stream(lines)
    if args.refresh:
        code, detail = refresh()
    found = state()
    if args.json:
        print(json.dumps({"error": code, "detail": detail, "at": load().get("at") or 0,
                          "windows": [{**w, "label": label(w["name"], english=True)} for w in found]}))
        return 1 if code else 0
    if code:
        print(REFRESH_TEXT[code] + (f": {detail}" if detail else ""))
    if not found:
        print("Nog geen stand bekend: die komt met de eerste sessie, of met --refresh.")
        return 1 if code else 0
    print(f"Gebruikslimiet van het abonnement (laatste melding: {moment(load().get('at') or 0)})")
    for w in found:
        if w["past"]:
            usage = f"opnieuw begonnen op {moment(w['resets'])}; sindsdien geen meting"
        elif w["used"] is None:
            usage = f"verbruik onbekend; begint opnieuw op {moment(w['resets'])}"
        else:
            usage = (f"{w['left']}% over ({100 - w['left']}% verbruikt); begint opnieuw op {moment(w['resets'])}"
                     if w["resets"] else f"{w['left']}% over ({100 - w['left']}% verbruikt)")
        print(f"  {label(w['name']):<16}{usage}   (gemeten {moment(w['at'])})")
    return 1 if code else 0
