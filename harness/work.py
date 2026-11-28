"""Werk overzien: de stand van een ticket, epics, volgorde en wat tegelijk kan, en commits per taak."""
from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path

from common import HOME, RUNS, parse_ticket, read_ledger, stamp, ticket_problems

DONE = ("geslaagd", "vastgelegd")            # standen waarin een ticket af is voor wie erop wacht
LANDING = "wacht op samenvoegen"             # geslaagd in een eigen werkmap, nog niet op de tak van de projectmap


# --- tickets en epics ------------------------------------------------------------------------------------------

def tickets(project: str) -> list[dict]:
    return [parse_ticket(p) for p in sorted((HOME / "tickets" / project).glob("*.md"))]


def epic_dir(project: str) -> Path:
    return HOME / "tickets" / project / "epics"


def epics(project: str) -> list[dict]:
    """Epics hebben dezelfde kop als tickets en staan in tickets/<project>/epics/."""
    return [parse_ticket(p) for p in sorted(epic_dir(project).glob("*.md"))]


def next_id(prefix: str, taken: list[str]) -> str:
    numbers = [int(m.group(1)) for m in (re.fullmatch(rf"{prefix}-(\d+)", x) for x in taken) if m]
    return f"{prefix}-{max(numbers, default=0) + 1:03d}"


def set_header(path: Path, key: str, value: str) -> None:
    """Zet één regel in de kop van een ticket of epic; de rest van het bestand blijft zoals het is."""
    with path.open(encoding="utf-8", newline="") as handle:
        text = handle.read()
    found = re.match(r"\A(\s*---[ \t]*\r?\n)(.*?)(\r?\n---[ \t]*\r?\n)", text, re.S)
    if not found:
        raise SystemExit(f"{path} heeft geen kop tussen --- en ---.")
    line = f"{key}: {value}".rstrip()
    head, hits = re.subn(rf"(?m)^{re.escape(key)}:[^\r\n]*", lambda _: line, found.group(2), count=1)
    if not hits:
        head = found.group(2) + ("\r\n" if "\r\n" in found.group(1) else "\n") + line
    with path.open("w", encoding="utf-8", newline="") as handle:
        handle.write(text[:found.start(2)] + head + text[found.end(2):])


def set_section(text: str, name: str, body: str, append: bool = False) -> str:
    """Vervangt de tekst onder '## name', of voegt er regels aan toe. Bestaat de sectie niet, dan komt ze erbij."""
    found = re.search(rf"(?ms)^## {re.escape(name)}[ \t]*\n(.*?)(?=^## |\Z)", text)
    if not found:
        return text.rstrip("\n") + f"\n\n## {name}\n{body.strip()}\n"
    old = found.group(1).strip("\n")
    new = (old + "\n" + body.strip("\n")).strip("\n") if append else body.strip("\n")
    return text[:found.start(1)] + new + "\n\n" + text[found.end(1):]


def norm_path(path: str) -> str:
    """Een pad zoals de poort het kent: schuine strepen vooruit, zonder aanhalingstekens en zonder './' ervoor."""
    return re.sub(r"^(\./)+", "", str(path).strip().strip("`\"'").replace("\\", "/"))


def protected_match(snap: dict | None, path: str) -> list[str]:
    """Welke beschermde bestanden uit de momentopname (snapshot.json van de run) dit pad bedoelt: precies dat pad,
    een patroon dat erop past, of een pad dat eindigt op wat de sessie opgaf (ook een kale bestandsnaam). Leeg =
    geen beschermd bestand volgens het profiel."""
    keys = list((snap or {}).get("files", {})) + list((snap or {}).get("lists", {}))
    want = norm_path(path).lower()
    if not want:
        return []
    exact = [k for k in keys if k.lower() == want]
    if exact:
        return exact
    if any(ch in want for ch in "*?["):
        return [k for k in keys if fnmatch.fnmatch(k.lower(), want)]
    return [k for k in keys if k.lower().endswith("/" + want)]


def grant(ticket_path: Path, files: list[str]) -> list[str]:
    """Zet paden in 'mag_wijzigen' in de kop van het ticket. De bestaande waarde blijft staan zoals ze is, een pad
    dat er al in staat komt niet nog een keer, en de rest van het bestand (ook de regeleinden) blijft gelijk.
    Geeft de lijst van paden terug die er daarna in staat."""
    ticket = parse_ticket(ticket_path)
    have = {x.lower() for x in ticket["allow"]}
    new = []
    for f in files:
        f = norm_path(f)
        if f and f.lower() not in have and f.lower() not in {n.lower() for n in new}:
            new.append(f)
    if new:
        raw = ticket["meta"].get("mag_wijzigen", "").strip()
        set_header(ticket_path, "mag_wijzigen", ", ".join(([raw] if raw else []) + new))
    return parse_ticket(ticket_path)["allow"]


def all_states(profile: dict) -> tuple[list[dict], dict, dict]:
    """Alle tickets van het project, hun stand en hun commits."""
    items = tickets(profile["name"])
    commits = commits_for(profile["root"], [t["id"] for t in items])
    rows = read_ledger("tickets.csv")
    return items, {t["id"]: ticket_state(profile["name"], t, rows, commits) for t in items}, commits


# --- stadia binnen een epic ------------------------------------------------------------------------------------
#
# Een stadium is een groep tickets van één epic die eindigt met een test van de eigenaar. Tickets van een later
# stadium komen pas aan de beurt als alle eerdere stadia af zijn en door de eigenaar zijn goedgekeurd.

OPEN, TEST, EMPTY, APPROVED = "open", "wacht op jouw test", "niet uitgewerkt", "goedgekeurd"


def epic_stages(epic: dict) -> list[dict]:
    """De stadia uit de sectie 'Stadia' van een epic: regels als '- 2: Titel | Jij test: wat je probeert'."""
    found = []
    for line in epic["sections"].get("stadia", "").splitlines():
        hit = re.match(r"^\s*[-*]\s*(\d+)\s*[:.]\s*(.*)$", line)
        if hit:
            title, _, test = hit.group(2).partition("|")
            found.append({"nr": int(hit.group(1)), "titel": title.strip(),
                          "test": re.sub(r"(?i)^\s*jij test:\s*", "", test).strip()})
    return found


def stages(epic: dict | None, mine: list[dict], states: dict) -> list[dict]:
    """Per stadium van een epic: de tickets, hoeveel er af zijn en de stand.

    open: er zijn tickets die nog niet af zijn. wacht op jouw test: alle tickets zijn af, de eigenaar heeft nog
    niet goedgekeurd. niet uitgewerkt: er zijn geen tickets en er is geen goedkeuring. goedgekeurd: de eigenaar
    keurde goed en er staat geen ticket meer open (een stadium zonder tickets kan ook goedgekeurd zijn: werk dat
    buiten de harness om is gedaan).
    """
    defined = {s["nr"]: s for s in epic_stages(epic)} if epic else {}
    approved = set(epic["approved"]) if epic else set()
    out = []
    for nr in sorted(set(defined) | {t["stage"] for t in mine if t["stage"]}):
        members = [t for t in mine if t["stage"] == nr]
        done = sum(states.get(t["id"]) in DONE for t in members)
        if done < len(members):
            state = OPEN
        elif nr in approved:
            state = APPROVED
        else:
            state = TEST if members else EMPTY
        out.append({"nr": nr, "titel": defined.get(nr, {}).get("titel", ""), "test": defined.get(nr, {}).get("test", ""),
                    "tickets": members, "af": done, "stand": state, "akkoord": nr in approved})
    return out


def stages_text(epic: dict, mine: list[dict], states: dict) -> str:
    lines = []
    for s in stages(epic, mine, states):
        count = f"{s['af']} van {len(s['tickets'])} tickets af" if s["tickets"] else "geen tickets"
        lines.append(f"  stadium {s['nr']}: {s['titel'] or '(zonder titel)'}  [{s['stand']}; {count}]")
    return "\n".join(lines)


def next_stage(found: list[dict]) -> dict | None:
    """Het stadium dat als eerstvolgende uitgewerkt moet worden: het eerste zonder tickets na al het werk dat er ligt."""
    reached = max((s["nr"] for s in found if s["tickets"] or s["akkoord"]), default=0)
    empty = [s for s in found if not s["tickets"] and not s["akkoord"]]
    return next((s for s in empty if s["nr"] > reached), empty[0] if empty else None)


def approve(profile: dict, epic_id: str, nr: int, undo: bool = False) -> tuple[bool, str]:
    """De eigenaar keurt een stadium goed (of trekt dat in). Staat in de kop van de epic: 'goedgekeurd: 1, 2'."""
    project = profile["name"]
    epic = next((e for e in epics(project) if e["id"] == epic_id), None)
    if not epic:
        return False, f"Epic {epic_id} bestaat niet in {project}."
    items, states, _ = all_states(profile)
    mine = [t for t in items if t["epic"] == epic_id]
    stage = next((s for s in stages(epic, mine, states) if s["nr"] == nr), None)
    if not stage:
        return False, f"Epic {epic_id} heeft geen stadium {nr}."
    marked = set(epic["approved"])
    if undo:
        if nr not in marked:
            return False, f"Stadium {nr} van {epic_id} was niet goedgekeurd."
        marked.discard(nr)
        text = f"De goedkeuring van stadium {nr} van {epic_id} is ingetrokken."
    else:
        if stage["stand"] == OPEN:
            still = ", ".join(t["id"] for t in stage["tickets"] if states.get(t["id"]) not in DONE)
            return False, (f"Stadium {nr} van {epic_id} heeft nog open tickets ({still}). Goedkeuren kan pas als "
                           "die af zijn.")
        if nr in marked:
            return False, f"Stadium {nr} van {epic_id} was al goedgekeurd."
        marked.add(nr)
        text = f"Stadium {nr} van {epic_id} is goedgekeurd" + (
            "." if stage["tickets"] else " (er hoorden geen tickets bij: werk van buiten de harness).")
    set_header(epic["path"], "goedgekeurd", ", ".join(str(n) for n in sorted(marked)))
    return True, text


# --- de stand van een ticket -----------------------------------------------------------------------------------

def run_dirs(project: str, ticket_id: str) -> list[Path]:
    return sorted(d for d in (RUNS / project / ticket_id).glob("[0-9]*") if d.is_dir())


def read_state(folder: Path) -> dict:
    try:
        return json.loads((folder / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def intake_dirs(project: str, ticket_id: str) -> list[Path]:
    """De logmappen van de intakes van een ticket (intake-<tijd>), oudste eerst."""
    return sorted(d for d in (RUNS / project / ticket_id).glob("intake-*") if d.is_dir())


def intake_state(project: str, ticket_id: str, ok: bool = False) -> dict:
    """De stand van de laatste intake van dit ticket, met 'folder' erbij; met 'ok' de laatste die lukte. Leeg als er
    geen is. Intakes van vóór de verplichte intake hebben geen state.json en tellen niet."""
    for folder in reversed(intake_dirs(project, ticket_id)):
        state = read_state(folder)
        if state and (not ok or state.get("status") == "klaar"):
            return {**state, "folder": folder}
    return {}


def intake_running(project: str, ticket_id: str) -> bool:
    """Of er nu een intake van dit ticket loopt (de laatste staat op bezig en haar proces leeft nog)."""
    state = intake_state(project, ticket_id)
    return state.get("status") == "bezig" and bool(state.get("pid")) and alive(int(state["pid"]))


def waiting(project: str, ticket_id: str) -> tuple[Path, dict] | None:
    """De laatste run van dit ticket (of plan van deze epic), als die op een antwoord van de eigenaar wacht."""
    base = RUNS / project / "_plan" / ticket_id if ticket_id.startswith("E-") else RUNS / project / ticket_id
    dirs = sorted(d for d in base.glob("[0-9]*") if d.is_dir())
    if dirs:
        state = read_state(dirs[-1])
        if state.get("status") == "vraag":
            return dirs[-1], state
    return None


def waiting_permission(project: str, ticket_id: str) -> tuple[Path, dict] | None:
    """De laatste run van dit ticket, als die wacht op toestemming van de eigenaar om een beschermd bestand te
    wijzigen (stand 'toestemming' in state.json). De sessie of de poort meldde dat."""
    dirs = run_dirs(project, ticket_id)
    if dirs:
        state = read_state(dirs[-1])
        if state.get("status") == "toestemming" and state.get("permissions"):
            return dirs[-1], state
    return None


def waiting_any(project: str) -> list[str]:
    """Tickets van dit project waarvan de laatste run op de eigenaar wacht: op een antwoord of op toestemming."""
    base = RUNS / project
    names = [d.name for d in base.iterdir() if d.is_dir() and not d.name.startswith("_")] if base.is_dir() else []
    return sorted(n for n in names if waiting(project, n) or waiting_permission(project, n))


def unlanded(project: str, ticket_id: str) -> tuple[Path, dict] | None:
    """De laatste run van dit ticket, als die in een eigen werkmap slaagde en nog niet op de tak van de projectmap
    staat (zie run.land). Tickets die erop wachten, zijn dan nog niet aan de beurt: hun werkmap zou dit werk missen."""
    dirs = run_dirs(project, ticket_id)
    if dirs:
        state = read_state(dirs[-1])
        if state.get("status") == "geslaagd" and state.get("workdir") and not state.get("landed"):
            return dirs[-1], state
    return None


def ticket_state(project: str, ticket: dict, rows: list[dict], commits: dict | None = None) -> str:
    """concept, klaar, wacht op antwoord, wacht op toestemming, wacht op samenvoegen, geslaagd, vastgelegd, gezakt
    of geblokkeerd."""
    tid = ticket["id"]
    if waiting(project, tid):
        return "wacht op antwoord"
    if waiting_permission(project, tid):
        return "wacht op toestemming"
    if unlanded(project, tid):
        return LANDING
    mine = [r for r in rows if r["project"] == project and r["ticket"] == tid and r["agent_status"] != "intake"]
    if mine:
        last = mine[-1]
        if last["gate"] == "ok":
            return "vastgelegd" if commits and commits.get(tid) else "geslaagd"
        if last["agent_status"] in ("blocked", "aanmelden"):   # 'aanmelden': Claude Code was niet aangemeld (run.py)
            return "geblokkeerd"
        if last["agent_status"] == "question":
            return "wacht op antwoord"
        if last["agent_status"] == "permission":
            return "wacht op toestemming"
        return "gezakt"
    if commits and commits.get(tid):
        return "vastgelegd"
    return "klaar" if ticket["meta"].get("status", "").lower() == "klaar" else "concept"


def last_answer(folder: Path) -> dict:
    """Het laatste gestructureerde antwoord van een sessie in deze run (uit <label>.claude.json), of leeg."""
    for path in sorted(folder.glob("*.claude.json"), key=lambda p: (p.stat().st_mtime_ns, p.name), reverse=True):
        try:
            res = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(res, list):
            res = next((x for x in reversed(res) if isinstance(x, dict) and x.get("type") == "result"), {})
        if not isinstance(res, dict):
            continue
        out = res.get("structured_output")
        if isinstance(out, dict):
            return out
        try:
            out = json.loads(res.get("result") or "")
            if isinstance(out, dict):
                return out
        except ValueError:
            pass
        return {"status": "aborted", "summary": str(res.get("result") or res.get("subtype") or "")[:800]}
    return {}


def last_gate_text(folder: Path) -> str:
    """De uitslag van de laatste poort die zakte, zoals de run hem als regel in het gesprek zette (notes.jsonl)."""
    text = ""
    try:
        for line in (folder / "notes.jsonl").read_text(encoding="utf-8").splitlines():
            try:
                note = json.loads(line)
            except ValueError:
                continue
            if isinstance(note, dict) and note.get("title") == "Poort gezakt":
                text = str(note.get("text") or "")
    except OSError:
        pass
    return text


def diagnose(project: str, ticket: dict, state: str) -> dict | None:
    """Waarom staat dit ticket op geblokkeerd, gezakt of wacht-op-jou, en wat moet de eigenaar nu doen?

    Geeft {"waarom": korte uitleg in gewone woorden, "detail": de tekst van de sessie of de foutregels van de
    poort, "wat_nu": [stappen], "map": logmap van de laatste run} of None bij een andere stand. De reden komt uit de
    laatste run: state.json en wat de sessie of de poort daar zei.
    """
    if state not in ("geblokkeerd", "gezakt", "wacht op antwoord", "wacht op toestemming", LANDING):
        return None
    dirs = run_dirs(project, ticket["id"])
    folder = dirs[-1] if dirs else None
    st = read_state(folder) if folder else {}
    ans = last_answer(folder) if folder else {}
    path = ticket["path"].relative_to(HOME).as_posix() if HOME in ticket["path"].parents else str(ticket["path"])
    # Een run in een eigen werkmap laat zijn werk daar achter, niet in de projectmap.
    place = f"de werkmap van het ticket (`{st['workdir']}`)" if st.get("workdir") else "de projectmap"
    restart = ("Start het ticket opnieuw met *Voer dit ticket uit* verderop; kies eerst bij *Model* een sterker model "
               f"als je dat wilt. De nieuwe sessie begint met de wijzigingen die nu in {place} staan.")
    if state == LANDING:
        note = (st.get("land_note") or "").strip()
        return {"waarom": "De poort slaagde in de eigen werkmap van het ticket, maar het werk staat nog niet op de tak "
                          "van de projectmap. Tickets die hierop wachten, starten pas daarna."
                          + (f" Reden: {note}" if note else ""),
                "detail": "", "map": folder,
                "wat_nu": ["Los op wat het samenvoegen tegenhoudt, als hierboven een reden staat (bijvoorbeeld eigen "
                           "wijzigingen in de projectmap vastleggen of wegzetten).",
                           "Kies daarna *Voeg samen* onder Commit, of `commit` in de terminal. Is de tak van de "
                           "projectmap intussen verder gegaan, dan draait de poort eerst opnieuw op het geheel."]}
    if state == "wacht op antwoord":
        count = len(st.get("questions") or [])
        return {"waarom": f"De sessie stelde {count or 'een paar'} vra{'ag' if count == 1 else 'gen'} en wacht op je "
                          "antwoord. Ze bouwt pas verder als jij beslist hebt.",
                "detail": "", "map": folder,
                "wat_nu": ["Beantwoord de vragen hieronder (of in het vak van het gesprek). Daarna gaat dezelfde "
                           "sessie verder; je hoeft niets opnieuw te starten."]}
    if state == "wacht op toestemming":
        perms = st.get("permissions") or []
        files = ", ".join(p.get("file", "") for p in perms)
        what = "een beschermd bestand" if len(perms) == 1 else f"{len(perms)} beschermde bestanden"
        how = (f"De poort zag dat de sessie zonder toestemming {what} wijzigde" if st.get("perm_source") == "poort"
               else f"De sessie meldde zelf dat ze {what} moet wijzigen")
        return {"waarom": f"{how}: {files}. Beschermde bestanden mag een sessie niet zomaar aanpassen; dat is aan jou.",
                "detail": "", "map": folder,
                "wat_nu": ["Kies *Sta toe en ga verder* als het bestand echt aangepast mag worden: de paden komen in "
                           "`mag_wijzigen` van het ticket en dezelfde sessie gaat verder.",
                           "Kies *Weiger* als het niet mag: de sessie zoekt een andere oplossing of meldt dat ze "
                           "geblokkeerd is."]}
    if state == "geblokkeerd":
        reason = (st.get("reason") or ans.get("reason") or ans.get("summary") or st.get("summary") or "").strip()
        if st.get("stop") == "aanmelden":
            return {"waarom": "Claude Code is niet aangemeld; de sessie kon daardoor niet werken. Aan het ticket ligt "
                              "het niet.",
                    "detail": reason, "map": folder,
                    "wat_nu": ["Open een terminal op de computer waar de server draait en voer `claude auth login` uit.",
                               restart]}
        why = ("De sessie bleef vragen stellen na het maximum aan vragenrondes." if st.get("stop") == "max_asks" else
               "De sessie meldde een blokkade: het ticket is zo niet uit te voeren, en ze koos er niet voor om "
               "door te gaan.")
        steps = ["Lees de reden hierboven: wat de sessie zegt dat niet klopt of ontbreekt.",
                 f"Pas het ticket aan in `{path}` (doel, acceptatie of de kop) zodat de botsing weg is. Moet een "
                 "beschermd bestand bewust anders worden, zet het pad dan onder `mag_wijzigen:`.", restart]
        if st.get("stop") == "max_asks":
            steps[1] = (f"Verwerk de antwoorden die je al gaf in het ticket (`{path}`), zodat de sessie niets meer "
                        "hoeft te vragen.")
        else:
            # Noemt de reden beschermde bestanden, dan zijn dat de kandidaten voor 'mag_wijzigen'.
            try:
                snap = json.loads((folder / "snapshot.json").read_text(encoding="utf-8")) if folder else None
            except (OSError, ValueError):
                snap = None
            named = list(dict.fromkeys(k for tok in re.findall(r"[\w./\\-]+\.\w{1,6}", reason)
                                       for k in protected_match(snap, tok)))
            if named:
                steps[1] = (f"De reden noemt beschermde bestanden: {', '.join(f'`{n}`' for n in named)}. Moet zo'n "
                            f"bestand echt anders, zet het pad dan onder `mag_wijzigen:` in de kop van `{path}`; "
                            "anders pas je de tekst van het ticket aan.")
        return {"waarom": why, "detail": reason, "map": folder, "wat_nu": steps}
    # gezakt
    failed = st.get("failed_step") or ""
    gate = (st.get("gate_summary") or (last_gate_text(folder) if folder else "")).strip()
    rungs = len(st.get("ladder") or [])
    if ans.get("status") == "aborted":
        why = ("De sessie is afgebroken voordat ze klaar was (budget op, tijdslimiet of verbinding weg)"
               + (f": {ans.get('summary', '')[:200]}" if ans.get("summary") else "") + ".")
    else:
        why = ("De poort zakte" + (f" op stap '{failed}'" if failed else "") + ", ook na een herkansing"
               + (f" en na {rungs} trede{'n' if rungs != 1 else ''} van het model" if rungs else "")
               + f". Het werk van de laatste poging staat nog in {place}.")
    if st.get("land_note"):
        why = "Het samenvoegen met de tak van de projectmap lukte niet: " + st["land_note"]
    steps = ["Bekijk de foutregels hierboven; het volledige log staat in de logmap van de laatste run."
             if gate else "Bekijk het gesprek en de logmap van de laatste run voor wat er misging.",
             f"Herstel het zelf in {place}, of pas het ticket aan (`{path}`) als de fout aan de opdracht ligt.",
             restart]
    return {"waarom": why, "detail": gate, "map": folder, "wat_nu": steps, "gate": True}


# --- volgorde en wat tegelijk kan ------------------------------------------------------------------------------

def _same(a: str, b: str) -> bool:
    """Wijzen twee opgegeven paden (mogelijk) hetzelfde bestand aan. Bij twijfel: ja."""
    a, b = a.lower().strip("/"), b.lower().strip("/")
    if a == b or a.startswith(b + "/") or b.startswith(a + "/"):
        return True
    if any(ch in a + b for ch in "*?["):
        return fnmatch.fnmatch(a, b) or fnmatch.fnmatch(b, a)
    if "/" not in a or "/" not in b:                       # een kale bestandsnaam past op elk pad met die naam
        return a.rsplit("/", 1)[-1] == b.rsplit("/", 1)[-1]
    return False


def conflicts(one: dict, other: dict) -> list[str]:
    """Bestanden die beide tickets zeggen te raken."""
    return sorted({a for a in one["files"] for b in other["files"] if _same(a, b)})


def schedule(items: list[dict], states: dict, known_epics: list[dict] | None = None) -> dict:
    """Per open ticket: waar het op wacht, in welke golf het valt en met welke tickets het tegelijk kan.

    Een golf is een stap in de volgorde: golf 1 kan nu, golf 2 nadat golf 1 af is. Binnen een golf staan tickets
    in dezelfde groep als ze geen bestanden delen; tickets in verschillende groepen raken dezelfde bestanden en
    gaan dus na elkaar. Een ticket zonder opgegeven bestanden is niet te beoordelen en krijgt een eigen groep.

    Een ticket met een stadium wacht bovendien op elk eerder stadium van zijn epic dat niet is goedgekeurd:
    'stadia' noemt die, met hun stand. Zonder 'known_epics' is van geen enkel stadium een goedkeuring bekend.
    """
    by_id = {t["id"]: t for t in items}
    by_epic = {e["id"]: e for e in known_epics or []}
    todo = [t for t in items if states.get(t["id"]) not in DONE]
    staged: dict = {}
    info = {}
    for t in todo:
        unknown = [d for d in t["after"] if d not in by_id]
        earlier = []
        if t["epic"] and t["stage"]:
            if t["epic"] not in staged:
                staged[t["epic"]] = stages(by_epic.get(t["epic"]), [x for x in items if x["epic"] == t["epic"]], states)
            earlier = [s for s in staged[t["epic"]] if s["nr"] < t["stage"] and s["stand"] != APPROVED]
        info[t["id"]] = {"wacht_op": [d for d in t["after"] if d in by_id and states.get(d) not in DONE],
                         "onbekend": unknown, "golf": 0, "groep": 0, "botst": {}, "kring": False,
                         "stadia": [(s["nr"], s["stand"]) for s in earlier],
                         "eerder": [x["id"] for s in earlier for x in s["tickets"] if states.get(x["id"]) not in DONE]}

    def wave(tid: str, trail: tuple) -> int:
        if tid in trail:
            for x in trail[trail.index(tid):]:
                info[x]["kring"] = True
            return 1
        if not info[tid]["golf"]:
            deps = [d for d in info[tid]["wacht_op"] + info[tid]["eerder"] if d in info]
            info[tid]["golf"] = 1 + max((wave(d, trail + (tid,)) for d in deps), default=0)
        return info[tid]["golf"]

    for t in todo:
        wave(t["id"], ())
    for number in sorted({i["golf"] for i in info.values()}):
        groups: list[list[dict]] = []
        for t in [t for t in todo if info[t["id"]]["golf"] == number]:
            for other in [o for o in todo if o is not t and info[o["id"]]["golf"] == number]:
                shared = conflicts(t, other)
                if shared:
                    info[t["id"]]["botst"][other["id"]] = shared
            place = None
            if t["files"]:
                place = next((g for g in groups if all(o["files"] and not conflicts(t, o) for o in g)), None)
            if place is None:
                groups.append([t])
            else:
                place.append(t)
            info[t["id"]]["groep"] = next(i for i, g in enumerate(groups, start=1) if t in g)
    for t in todo:
        i = info[t["id"]]
        i["kan"] = states.get(t["id"]) in ("klaar", "gezakt") and not i["wacht_op"] and not i["onbekend"] \
            and not i["kring"] and not i["stadia"]
    return info


def stage_notes(found: list[tuple]) -> list[str]:
    """Waarom een ticket op eerdere stadia wacht, als korte zinnen."""
    said = {OPEN: "na stadium {} (nog open)", TEST: "wacht op jouw test van stadium {}",
            EMPTY: "stadium {} is niet uitgewerkt en niet goedgekeurd"}
    return [said[state].format(nr) for nr, state in found]


def blocked(profile: dict, ticket: dict) -> list[str]:
    """Waarom dit ticket volgens de volgorde nog niet aan de beurt is (leeg = het mag)."""
    items, states, _ = all_states(profile)
    info = schedule(items, states, epics(profile["name"])).get(ticket["id"])
    if not info:
        return []
    return ([f"wacht op {', '.join(info['wacht_op'])}"] if info["wacht_op"] else []) + stage_notes(info["stadia"])


def schedule_text(profile: dict, items: list[dict], states: dict, only: list[str] | None = None,
                  known_epics: list[dict] | None = None) -> str:
    """De volgorde als tekst. Met 'only' worden alleen die tickets getoond; de rest telt wel mee als afhankelijkheid."""
    info = schedule(items, states, known_epics)
    if only is not None:
        info = {k: v for k, v in info.items() if k in only}
    if not info:
        return "Geen open tickets."

    def line(t: dict) -> str:
        i = info[t["id"]]
        notes = [f"stand: {states.get(t['id'])}"] + ([f"stadium {t['stage']}"] if t["stage"] else [])
        if i["wacht_op"]:
            notes.append("wacht op " + ", ".join(i["wacht_op"]))
        notes += stage_notes(i["stadia"])
        if i["onbekend"]:
            notes.append("verwijst naar onbekend ticket " + ", ".join(i["onbekend"]))
        if i["kring"]:
            notes.append("zit in een kring van afhankelijkheden")
        if not t["files"]:
            notes.append("geen bestanden opgegeven, dus niet te beoordelen")
        for other, shared in i["botst"].items():
            notes.append(f"deelt met {other}: {', '.join(shared[:3])}" + (" ..." if len(shared) > 3 else ""))
        return f"    {t['id']:<8} {t['meta'].get('titel', '')[:60]}  [{'; '.join(notes)}]"

    # Tickets die op een test van de eigenaar wachten, staan apart: geen golf maakt ze vrij, alleen een goedkeuring.
    held = {k for k, i in info.items() if any(state != OPEN for _, state in i["stadia"])}
    lines = []
    for number in sorted({i["golf"] for k, i in info.items() if k not in held}):
        lines.append(f"Golf {number}" + (" (kan nu, als het ticket op klaar staat)" if number == 1 else
                                         f" (nadat golf {number - 1} af is)"))
        mine = [t for t in items if t["id"] in info and t["id"] not in held and info[t["id"]]["golf"] == number]
        for group in sorted({info[t["id"]]["groep"] for t in mine}):
            members = [t for t in mine if info[t["id"]]["groep"] == group]
            lines.append(f"  groep {group}: " + ", ".join(t["id"] for t in members)
                         + ("  (delen geen bestanden)" if len(members) > 1 else ""))
            lines += [line(t) for t in members]
    if held:
        lines.append("Wacht op een eerder stadium dat jij nog niet hebt goedgekeurd")
        lines += [line(t) for t in sorted((t for t in items if t["id"] in held), key=lambda t: (t["epic"], t["stage"]))]
    limit = slots(profile)
    lines.append("")
    if limit <= 1:
        lines.append("Dit project voert één taak tegelijk uit; tickets in dezelfde groep kunnen dus in elke volgorde, "
                     "niet tegelijk."
                     + (" (max_parallel staat hoger, maar dat werkt alleen met run_workspace worktree.)"
                        if int(profile.get("max_parallel", 1)) > 1 else ""))
    else:
        lines.append(f"Dit project voert tot {limit} tickets tegelijk uit, elk in een eigen werkmap: tickets uit "
                     "dezelfde golf die geen bestanden delen. Hun werk komt een voor een op de tak van de projectmap.")
    return "\n".join(lines)


# --- een eigen werkmap per ticket (run_workspace: worktree) ------------------------------------------------------
#
# Met "run_workspace": "worktree" werkt elke ticketrun in een eigen map met een eigen tak (een git worktree van de
# projectmap), in runs/_work/<project>-<ticket>. De projectmap zelf blijft onaangeroerd tot het ticket geslaagd is;
# dan zet run.land het werk als één commit op de tak van de projectmap. Daardoor kunnen er 'max_parallel' tickets
# tegelijk lopen, en houdt een run die op de eigenaar wacht het project niet meer vast.

def separate(profile: dict) -> bool:
    """Werkt een ticketrun van dit project in een eigen werkmap in plaats van in de projectmap?"""
    return profile.get("run_workspace") == "worktree"


def slots(profile: dict) -> int:
    """Hoeveel tickets er tegelijk mogen lopen. In de projectmap zelf is dat altijd één."""
    return max(int(profile.get("max_parallel", 1)), 1) if separate(profile) else 1


def branch_name(ticket_id: str) -> str:
    return f"harness/{ticket_id}"


def workdir_path(project: str, ticket_id: str) -> Path:
    return RUNS / "_work" / f"{project}-{ticket_id}"


def target_branch(root) -> str:
    """De tak waarop de projectmap staat; leeg bij een losse HEAD."""
    rc, out, _ = git(root, "symbolic-ref", "--short", "-q", "HEAD")
    return out.strip() if rc == 0 else ""


def _force_remove(func, path, _exc) -> None:
    os.chmod(path, stat.S_IWRITE)                          # git zet objecten op alleen-lezen
    func(path)


def make_workdir(profile: dict, ticket_id: str) -> tuple[Path, bool]:
    """De werkmap van een ticket: een git worktree op de tak harness/<ticket>, begonnen op de laatste commit van
    de projectmap. Staat de werkmap er nog van een eerdere run (gezakt of geblokkeerd), dan gaat de nieuwe run
    daar verder. Geeft (pad, nieuw)."""
    root, path, branch = profile["root"], workdir_path(profile["name"], ticket_id), branch_name(ticket_id)
    if not is_repo(root):
        raise SystemExit(f"{root} is geen git-repository; een eigen werkmap per ticket (run_workspace worktree) kan "
                         "alleen met git.")
    if not target_branch(root) or git(root, "rev-parse", "--verify", "-q", "HEAD")[0] != 0:
        raise SystemExit(f"De projectmap {root} staat niet op een tak met een commit (losse HEAD of nog geen "
                         "commit). Zet hem op een tak; daar komt het werk van de tickets op.")
    _, listed, _ = git(root, "worktree", "list", "--porcelain")
    known = {Path(line[9:].strip()).resolve() for line in listed.splitlines() if line.startswith("worktree ")}
    if path.resolve() in known and (path / ".git").exists():
        return path, False
    git(root, "worktree", "prune")
    if path.exists():
        shutil.rmtree(path, onexc=_force_remove)
    path.parent.mkdir(parents=True, exist_ok=True)
    rc, out, err = git(root, "worktree", "add", "-B", branch, str(path), "HEAD")
    if rc != 0:
        raise SystemExit(f"De werkmap van {ticket_id} is niet te maken (git worktree): {(err or out).strip()}")
    return path, True


def drop_workdir(profile: dict, ticket_id: str) -> str:
    """Ruimt de werkmap en de eigen tak van een ticket op. Geeft een melding terug als dat niet helemaal lukt."""
    root, path = profile["root"], workdir_path(profile["name"], ticket_id)
    git(root, "worktree", "remove", "--force", str(path))
    try:
        if path.exists():
            shutil.rmtree(path, onexc=_force_remove)
    except OSError as exc:
        return f"De werkmap {path} is niet helemaal opgeruimd ({exc}); verwijder hem zelf."
    git(root, "worktree", "prune")
    git(root, "branch", "-D", branch_name(ticket_id))
    return ""


def run_workdir(outdir: Path) -> dict | None:
    """De eigen werkmap van een run, uit zijn logmap: {"path", "branch", "root"}. None bij een run in de projectmap."""
    try:
        return json.loads((Path(outdir) / "workdir.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def base_of(workdir, root) -> str:
    """De commit waarop het werk in een werkmap begon: het laatste punt dat hij deelt met de tak van de projectmap."""
    rc, out, _ = git(workdir, "merge-base", "HEAD", target_branch(root) or "HEAD")
    return out.strip() if rc == 0 and out.strip() else "HEAD"


def since_base(workdir, base: str) -> list[str]:
    """Alle bestanden die in een werkmap afwijken van 'base': vastgelegd op de eigen tak of nog los in de map."""
    _, tracked, _ = git(workdir, "-c", "core.quotepath=false", "diff", "--name-only", "-z", base)
    _, new, _ = git(workdir, "ls-files", "-z", "--others", "--exclude-standard")
    return sorted({x for x in (tracked + new).split("\0") if x})


def commit_all(workdir, subject: str) -> bool:
    """Legt alles wat los in een werkmap staat vast op de eigen tak. Geeft terug of dat lukte (ook: er was niets)."""
    if git(workdir, "add", "-A")[0] != 0:
        return False
    if git(workdir, "diff", "--cached", "--quiet")[0] == 0:
        return True
    return git(workdir, "commit", "-q", "-m", subject)[0] == 0


def clash(profile: dict, ticket: dict, also: list[str] | None = None) -> list[str]:
    """Waarom dit ticket nu niet naast het andere werk in eigen werkmappen kan starten (leeg = het kan).

    Het andere werk: tickets die nu lopen, tickets waarvan de run op de eigenaar wacht, tickets die op samenvoegen
    wachten, en 'also' (tickets die net gestart zijn en hun slot nog niet hebben). Twee tickets kunnen naast elkaar
    als ze allebei hun 'Geraakte bestanden' noemen en er geen delen. Dat is geen harde grens (botst het toch, dan
    merkt het samenvoegen dat), maar het voorkomt werk dat daarna opnieuw moet.
    """
    name = profile["name"]
    busy = {str(x.get("ticket")): "loopt nu" for x in locks(name) if x.get("own") and x.get("ticket")}
    for tid in also or []:
        busy.setdefault(tid, "is net gestart")
    for item in tickets(name):
        tid = item["id"]
        if tid in busy or tid == ticket["id"]:
            continue
        if unlanded(name, tid):
            busy[tid] = "wacht op samenvoegen"
        elif (waiting(name, tid) or waiting_permission(name, tid)) and read_state(run_dirs(name, tid)[-1]).get("workdir"):
            busy[tid] = "wacht op jou"
    busy.pop(ticket["id"], None)
    if not busy:
        return []
    by_id = {t["id"]: t for t in tickets(name)}
    found = []
    for tid, why in busy.items():
        other = by_id.get(tid)
        if not ticket["files"]:
            found.append(f"het noemt geen 'Geraakte bestanden', dus of het naast {tid} ({why}) kan is niet te beoordelen")
        elif other is None or not other["files"]:
            found.append(f"{tid} ({why}) noemt geen 'Geraakte bestanden', dus of het ernaast kan is niet te beoordelen")
        else:
            shared = conflicts(ticket, other)
            if shared:
                found.append(f"het deelt {', '.join(shared[:3])}{' ...' if len(shared) > 3 else ''} met {tid} ({why})")
    return found


# --- sloten: wat er nu in een project loopt ----------------------------------------------------------------------
#
# In de projectmap loopt één run tegelijk: runs/<project>/_lock.json. Runs in een eigen werkmap hebben elk een eigen
# slot in runs/<project>/_locks/<ticket>.json, hoogstens 'max_parallel' tegelijk. Samenvoegen met de tak van de
# projectmap doet één ticket tegelijk: runs/<project>/_land.json.

def alive(pid: int) -> bool:
    if sys.platform == "win32":
        import ctypes
        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))    # alleen opvragen, niets beëindigen
        if not handle:
            return False
        code = ctypes.c_ulong()
        ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        ctypes.windll.kernel32.CloseHandle(handle)
        return code.value == 259                                               # STILL_ACTIVE
    try:
        os.kill(int(pid), 0)
        return True
    except OSError:
        return False


def _read_lock(path: Path) -> dict | None:
    try:
        info = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return info if isinstance(info, dict) and alive(info.get("pid", 0)) else None


def lock_info(project: str) -> dict | None:
    """Het slot van de projectmap: de ene run die daar nu loopt."""
    return _read_lock(RUNS / project / "_lock.json")


def locks(project: str) -> list[dict]:
    """Alles wat nu in dit project loopt: de run in de projectmap en de runs in een eigen werkmap ('own')."""
    folder = RUNS / project / "_locks"
    found = [lock_info(project)] + ([_read_lock(p) for p in sorted(folder.glob("*.json"))] if folder.is_dir() else [])
    return [x for x in found if x]


def lock_of(project: str, ticket_id: str) -> dict | None:
    """Het slot van de run die nu met dit ticket bezig is, of None."""
    return next((x for x in locks(project) if x.get("ticket") == ticket_id), None)


class _Guard:
    """Eén proces tegelijk kijkt naar de sloten en schrijft er een bij: een bestand dat maar één keer kan ontstaan.
    Een bestand dat is blijven liggen (het proces viel weg) telt na een halve minuut niet meer."""

    def __init__(self, project: str) -> None:
        self.path = RUNS / project / "_locks" / "bezig.guard"

    def __enter__(self) -> "_Guard":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        for _ in range(400):
            try:
                os.close(os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
                return self
            except FileExistsError:
                try:
                    if time.time() - self.path.stat().st_mtime > 30:
                        self.path.unlink(missing_ok=True)
                        continue
                except OSError:
                    pass
                time.sleep(0.05)
            except OSError:
                time.sleep(0.05)                            # Windows: het bestand wordt net verwijderd
        raise SystemExit(f"De sloten van dit project zijn niet te lezen ({self.path} blijft bezet).")

    def __exit__(self, *_exc) -> None:
        self.path.unlink(missing_ok=True)


def take_lock(project: str, what: str, ticket: str = "", own: bool = False, limit: int = 1) -> None:
    """Houdt het project vast voor een run. own: de run werkt in een eigen werkmap; daarvan mogen er 'limit'
    tegelijk lopen, elk met een eigen slot, zolang er niets in de projectmap zelf loopt."""
    me = os.getpid()
    if not own:
        held = next((x for x in locks(project) if x.get("pid") != me), None)
        if held:
            raise SystemExit(f"Er loopt al iets in dit project: {held.get('what')} (sinds {held.get('start')}, "
                             f"proces {held.get('pid')}). Wacht tot dat klaar is.")
        (RUNS / project).mkdir(parents=True, exist_ok=True)
        (RUNS / project / "_lock.json").write_text(
            json.dumps({"pid": me, "what": what, "ticket": ticket, "start": stamp()}), encoding="utf-8")
        return
    with _Guard(project):
        others = [x for x in locks(project) if x.get("pid") != me]
        whole = next((x for x in others if not x.get("own")), None)
        same = next((x for x in others if x.get("ticket") == ticket), None)
        if whole or same:
            held = whole or same
            raise SystemExit(f"Er loopt al iets {'in de projectmap' if whole else 'met dit ticket'}: {held.get('what')} "
                             f"(sinds {held.get('start')}, proces {held.get('pid')}). Wacht tot dat klaar is.")
        if len(others) >= limit:
            raise SystemExit(f"Er lopen al {len(others)} tickets tegelijk in dit project ("
                             + ", ".join(str(x.get("ticket")) for x in others)
                             + f"); meer dan {limit} mag niet (max_parallel). Wacht tot er een klaar is.")
        (RUNS / project / "_locks" / f"{ticket}.json").write_text(
            json.dumps({"pid": me, "what": what, "ticket": ticket, "start": stamp(), "own": True}), encoding="utf-8")


def drop_lock(project: str) -> None:
    """Laat alles los wat dit proces in het project vasthoudt."""
    me = os.getpid()
    held = lock_info(project)
    if held and held.get("pid") == me:
        (RUNS / project / "_lock.json").unlink(missing_ok=True)
    folder = RUNS / project / "_locks"
    for path in folder.glob("*.json") if folder.is_dir() else []:
        info = _read_lock(path)                             # een slot van een proces dat weg is, telt al niet meer
        if info and info.get("pid") == me:
            path.unlink(missing_ok=True)


def take_landing(project: str, ticket: str, wait_s: float = 3600) -> bool:
    """Wacht tot dit ticket aan de beurt is om samen te voegen en houdt die beurt vast. False als het te lang duurt."""
    path, me, told, end = RUNS / project / "_land.json", os.getpid(), False, time.time() + wait_s
    while True:
        with _Guard(project):
            held = _read_lock(path)
            if not held or held.get("pid") == me:
                path.write_text(json.dumps({"pid": me, "ticket": ticket, "start": stamp()}), encoding="utf-8")
                return True
        if time.time() > end:
            return False
        if not told:
            print(f"  wacht tot {held.get('ticket')} klaar is met samenvoegen", flush=True)
            told = True
        time.sleep(2)


def drop_landing(project: str) -> None:
    path = RUNS / project / "_land.json"
    held = _read_lock(path)
    if held and held.get("pid") == os.getpid():
        path.unlink(missing_ok=True)


# --- git: wat een run wijzigde en welke commit bij welk ticket hoort ---------------------------------------------

def git(root, *args: str, env: dict | None = None, data: str | None = None) -> tuple[int, str, str]:
    proc = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", input=data, env={**os.environ, **env} if env else None)
    return proc.returncode, proc.stdout or "", proc.stderr or ""


def is_repo(root) -> bool:
    return (Path(root) / ".git").exists()


def dirty(root) -> dict:
    """Wat afwijkt van de laatste commit: pad -> vingerafdruk van de inhoud. Nieuwe mappen staan er als map in."""
    rc, out, _ = git(root, "status", "--porcelain", "-z")
    files, parts, i = {}, out.split("\0"), 0
    while i < len(parts):
        entry = parts[i]
        i += 1
        if len(entry) < 4:
            continue
        code, rel = entry[:2], entry[3:]
        if code[0] in "RC":
            i += 1                                          # bij hernoemen volgt het oude pad als eigen veld
        path = Path(root) / rel
        if rel.endswith("/") or path.is_dir():
            files[rel] = "map"
        elif not path.exists():
            files[rel] = "verwijderd"
        else:
            info = path.stat()
            files[rel] = (hashlib.sha256(path.read_bytes()).hexdigest() if info.st_size <= 64_000_000
                          else f"{info.st_size}:{int(info.st_mtime)}")
    return files


def earlier_run(outdir: Path) -> tuple[dict, set]:
    """Wat de vorige run van hetzelfde ticket achterliet: (pad -> vingerafdruk van elk bestand dat die run als
    gewijzigd telde, de paden daarvan waar ook ander werk in zat). Uit files_after.json en changed.json van die
    run; leeg als er geen eerdere run is, of geen die dat bewaarde."""
    older = sorted((d for d in outdir.parent.glob("[0-9]*") if d.is_dir() and d.name < outdir.name), reverse=True)
    for folder in older:
        try:
            left = json.loads((folder / "files_after.json").read_text(encoding="utf-8"))
            info = json.loads((folder / "changed.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(left, dict) and isinstance(info, dict):
            return left, set(info.get("mixed") or [])
    return {}, set()


def record_changes(root, outdir: Path, listed: list[str] | None = None) -> list[str]:
    """Na een run: welke bestanden heeft de run gewijzigd, welke waren vooraf al gewijzigd, en welke staan niet
    bij de 'Geraakte bestanden' van het ticket. Geeft die laatste terug.

    Wat een eerdere run van hetzelfde ticket achterliet (geblokkeerd, gezakt of niet vastgelegd) en sindsdien niet
    is aangeraakt, is werk van dit ticket en geen ander werk: het telt mee als gewijzigd ('earlier') en niet als
    'mixed'. Is zo'n bestand tussen de runs door iets anders gewijzigd, of zat er bij die eerdere run al ander werk
    in, dan is het wel 'mixed'."""
    own = run_workdir(outdir)
    earlier: list[str] = []
    if own:
        # Een eigen werkmap is van dit ticket alleen: alles wat afwijkt van waar hij begon, is van deze run.
        before, changed = {}, since_base(root, base_of(root, own["root"]))
    else:
        try:
            before = json.loads((outdir / "files_before.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        after = dirty(root)
        prev, foreign = earlier_run(outdir)
        carried = [p for p in prev if p in after and p in before]          # van een eerdere run, nog niet vastgelegd
        # ... en alleen van dit ticket: sindsdien door niets anders gewijzigd, en er zat toen geen ander werk in.
        earlier = sorted(p for p in carried if before[p] == prev[p] and p not in foreign)
        changed = sorted({p for p, mark in after.items() if before.get(p) != mark} | set(carried))
    mixed = [p for p in changed if p in before and p not in earlier]
    unlisted = [p for p in changed if not any(_same(p, known) for known in listed or [])] if listed else []
    (outdir / "changed.json").write_text(json.dumps(
        {"changed": changed, "mixed": mixed, "unlisted": unlisted, "earlier": earlier}, indent=1), encoding="utf-8")
    if not own:
        # Het werk van het ticket zoals deze run het achterlaat; een volgende run van dit ticket herkent het eraan.
        (outdir / "files_after.json").write_text(json.dumps({p: after[p] for p in changed}), encoding="utf-8")
    return unlisted


def expand(root, paths: list[str]) -> list[str]:
    """Zet de mappen uit 'dirty' om in de bestanden erin (alleen wat git niet negeert)."""
    out = []
    for rel in paths:
        if rel.endswith("/") or (Path(root) / rel).is_dir():
            _, listed, _ = git(root, "ls-files", "-z", "--others", "--exclude-standard", "--", rel)
            out += [x for x in listed.split("\0") if x]
        else:
            out.append(rel)
    return out


def changed_now(root, outdir: Path) -> list[str] | None:
    """De bestanden die sinds het begin van de run zijn gewijzigd; None als dat niet vast te stellen is."""
    if not is_repo(root):
        return None
    own = run_workdir(outdir)
    if own:
        return since_base(root, base_of(root, own["root"]))
    try:
        before = json.loads((outdir / "files_before.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    after = dirty(root)
    # Ook wat vooraf afweek van de laatste commit en nu niet meer: de run heeft het teruggezet. En wat een eerdere
    # run van dit ticket achterliet: dat is nog door geen poort gegaan.
    return expand(root, sorted({p for p, mark in after.items() if before.get(p) != mark}
                               | {p for p in before if p not in after}
                               | {p for p in earlier_run(outdir)[0] if p in after and p in before}))


def lfs_files(root, files: list[str]) -> set[str]:
    """Welke van deze bestanden via Git LFS gaan (binaire assets): die leest de harness niet in voor een diff."""
    if not files:
        return set()
    _, out, _ = git(root, "check-attr", "-z", "--stdin", "filter", data="\0".join(files))
    parts = out.split("\0")
    return {parts[i] for i in range(0, len(parts) - 2, 3) if parts[i + 2] == "lfs"}


def save_diff(root, outdir: Path) -> Path | None:
    """Bewaart wat de run wijzigde als diff tegen de laatste commit: diff.patch in de logmap.

    Werkt met een eigen, tijdelijke index, zodat de index en de werkmap van het project blijven zoals ze zijn.
    Bestanden die via Git LFS gaan staan in de diff als gewijzigd, zonder inhoud. Kost geen sessie en geen tokens.
    """
    try:
        info = json.loads((outdir / "changed.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    files = expand(root, info.get("changed", []))
    if not files:
        return None
    own = run_workdir(outdir)
    base = base_of(root, own["root"]) if own else "HEAD"    # een eigen werkmap: tegenover waar het ticket begon
    heavy = lfs_files(root, files)
    light = [f for f in files if f not in heavy]
    index = outdir / "diff.index"
    env = {"GIT_INDEX_FILE": str(index), "GIT_LITERAL_PATHSPECS": "1"}
    text = ""
    try:
        if light:
            git(root, "read-tree", base, env=env)               # zonder commits mislukt dit: de index blijft dan leeg
            rc, _, err = git(root, "add", "-A", "--pathspec-from-file=-", "--pathspec-file-nul", env=env,
                             data="\0".join(light))
            if rc != 0:
                text = f"(de diff is niet te maken: {err.strip()[:300]})\n"
            else:
                _, text, _ = git(root, "-c", "core.quotepath=false", "diff", "--cached", "--no-color",
                                 "--no-ext-diff", "-M", *([base] if own else []), env=env)
    finally:
        index.unlink(missing_ok=True)
        Path(str(index) + ".lock").unlink(missing_ok=True)
    for rel in sorted(heavy):
        gone = not (Path(root) / rel).exists()
        text += (f"diff --git a/{rel} b/{rel}\nBinair bestand (Git LFS): "
                 f"{'verwijderd' if gone else 'nieuw of gewijzigd'}; de inhoud staat niet in deze diff.\n")
    target = outdir / "diff.patch"
    target.write_text(text, encoding="utf-8", newline="\n")
    return target


def split_diff(text: str) -> list[dict]:
    """Een diff per bestand: [{"file", "added", "removed", "text"}]."""
    out = []
    for block in re.split(r"(?m)^(?=diff --git )", text or ""):
        head = re.match(r"diff --git a/(.*?) b/(.*)", block)
        if not head:
            continue
        added = removed = 0
        inside = False
        for line in block.splitlines():
            if line.startswith("@@"):
                inside = True
            elif inside and line.startswith("+"):
                added += 1
            elif inside and line.startswith("-"):
                removed += 1
        out.append({"file": head.group(2).strip().strip('"'), "added": added, "removed": removed,
                    "text": block.rstrip("\n")})
    return out


_shown: dict = {}


def commit_diff(root, sha: str) -> str:
    """De diff van één commit. Een commit verandert niet, dus de tekst wordt onthouden."""
    key = (str(root), sha)
    if key not in _shown:
        rc, out, _ = git(root, "-c", "core.quotepath=false", "show", "--format=", "--no-color", "--no-ext-diff",
                         "-M", sha)
        if rc != 0:
            return ""
        _shown[key] = out
    return _shown[key]


def ticket_changes(profile: dict, ticket_id: str, state: str, commits: list[dict] | None) -> list[dict]:
    """Wat er voor dit ticket is gewijzigd, nieuwste eerst.

    Elk blok: {"titel", "bron": "commit" of "run", "map": logmap of None, "bestanden": split_diff(...),
    "namen": bestanden zonder diff, "opmerking"}. Van een vastgelegd ticket komen de wijzigingen uit zijn commits;
    van een ticket dat nog niet is vastgelegd uit de diff die de laatste run bewaarde.
    """
    blocks = []
    if state != "vastgelegd":
        for folder in reversed(run_dirs(profile["name"], ticket_id)):
            try:
                info = json.loads((folder / "changed.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            patch = folder / "diff.patch"
            files = split_diff(patch.read_text(encoding="utf-8", errors="replace")) if patch.exists() else []
            note = "nog niet vastgelegd; tegenover de laatste commit, zoals de run het achterliet"
            if info.get("mixed"):
                note += "; al gewijzigd voor de run, dus er kan ander werk in zitten: " + ", ".join(info["mixed"])
            blocks.append({"titel": f"Run van {folder.name} ({read_state(folder).get('status', 'onbekend')})",
                           "bron": "run", "map": folder, "bestanden": files,
                           "namen": [] if files else info.get("changed", []), "opmerking": note})
            break
    for c in commits or []:
        blocks.append({"titel": f"Commit {c['hash']} van {c['date']}: {c['subject']}", "bron": "commit", "map": None,
                       "bestanden": split_diff(commit_diff(profile["root"], c["hash"])), "namen": [],
                       "opmerking": ""})
    return blocks


def auto_commit(profile: dict, ticket: dict, outdir: Path) -> bool:
    """Legt na een geslaagde poort vast wat de run wijzigde. Dat doet de harness zelf: geen sessie, geen tokens.

    Geeft terug of het werk van dit ticket daarna is vastgelegd (of er niets vast te leggen was).
    """
    if not is_repo(profile["root"]):
        return True
    try:
        info = json.loads((outdir / "changed.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        info = {}
    print("\nAutomatisch vastleggen:")
    if not info.get("changed"):
        print("De run wijzigde geen bestanden; er is niets vast te leggen.")
        return True
    import notes                                            # hier en niet bovenaan: notes gebruikt work
    files, left = notes.without_shared(profile, ticket, info)
    if left:
        print("Al gewijzigd vóór de run en daarom niet mee vastgelegd: " + ", ".join(left) + ". De notities van dit "
              "ticket staan er wel in; leg die bestanden vast samen met het andere werk dat erin zit.")
        if not files:
            print("Verder wijzigde de run niets; er is niets vast te leggen.")
            return True
    if commit_ticket(profile, ticket, "geslaagd", files=files) != 0:
        print("Er is dus niets automatisch vastgelegd. Leg het zelf vast met 'commit' of op de pagina van het "
              "ticket.")
        return False
    if info.get("earlier"):
        print("Daarbij uit een eerdere run van dit ticket, die nog niet was vastgelegd: "
              + ", ".join(info["earlier"]) + ".")
    return True


# --- welk deel van de poort een ticket krijgt, en welk ticket daarna vanzelf volgt --------------------------------

def gate_scope(profile: dict, ticket: dict, full: bool = False, known: tuple | None = None) -> dict:
    """Krijgt dit ticket de volledige poort of een selectie op de gewijzigde bestanden.

    Volledig: het ticket hoort niet bij een stadium van een epic, of het is het laatste ticket van zijn stadium
    dat nog openstaat (daarna is het stadium klaar voor de test van de eigenaar). Anders een selectie: alleen de
    controles die bij de gewijzigde bestanden horen (zie gate.pick).
    """
    checks = ticket.get("checks") or []
    if full:
        return {"full": True, "why": "zo gevraagd (--full)", "checks": checks}
    if not (ticket["epic"] and ticket["stage"]):
        return {"full": True, "why": "het ticket hoort niet bij een stadium van een epic", "checks": checks}
    items, states = known or all_states(profile)[:2]
    rest = [t["id"] for t in items if t["epic"] == ticket["epic"] and t["stage"] == ticket["stage"]
            and t["id"] != ticket["id"] and states.get(t["id"]) not in DONE]
    where = f"stadium {ticket['stage']} van {ticket['epic']}"
    if not rest:
        return {"full": True, "why": f"dit is het laatste open ticket van {where}", "checks": checks}
    return {"full": False, "why": f"{where} heeft nog open tickets ({', '.join(rest)})", "checks": checks}


def next_ticket(profile: dict, done: dict | None, everywhere: bool = False,
                skip: list[str] | None = None) -> tuple[dict | None, str]:
    """Het ticket dat na 'done' vanzelf aan de beurt is, of None met de reden waarom er niets start.

    Er start alleen iets als niets het tegenhoudt: het ticket staat op klaar en is nog niet eerder uitgevoerd,
    heeft geen open vragen, alles uit 'na' is af en elk eerder stadium van zijn epic is door de eigenaar
    goedgekeurd. Een gezakt of geblokkeerd ticket start nooit vanzelf opnieuw.

    De keten blijft binnen de epic van het afgeronde ticket (na een los ticket: alleen losse tickets), eerst het
    eigen stadium. Zo komt er geen ander werk in de projectmap terwijl een stadium op de test van de eigenaar wacht.
    Met 'everywhere' (doorwerken voor het hele project) mag het ook een ticket van een andere epic of een los
    ticket zijn: eerst de eigen epic en het eigen stadium, dan de epics op volgorde, de losse tickets als laatste.
    'done' mag dan None zijn: er is nog geen ticket afgerond.

    Werken tickets in een eigen werkmap (separate), dan houdt een run die op de eigenaar wacht niets tegen, en
    komt alleen een ticket in aanmerking dat geen bestanden deelt met wat er al loopt of wacht (clash). 'skip':
    tickets die de aanroeper net zelf startte.
    """
    name, own, skip = profile["name"], separate(profile), list(skip or [])
    held = [] if own else waiting_any(name)                # in een eigen werkmap staat half werk niemand in de weg
    if held:
        return None, f"{', '.join(held)} wacht op jou (een antwoord of toestemming voor een beschermd bestand)"
    items, states, _ = all_states(profile)
    known = epics(name)
    info = schedule(items, states, known)
    here = done or {"id": "", "epic": "", "stage": 0}
    lane = [t for t in items if t["id"] != here["id"] and t["id"] not in skip
            and (everywhere or t["epic"] == here["epic"])]
    ready = [t for t in lane if states.get(t["id"]) == "klaar" and info.get(t["id"], {}).get("kan")
             and not ticket_problems(t)]
    beside: dict = {}
    if own:
        # Naast het werk dat al loopt of wacht: alleen tickets die er geen bestanden mee delen.
        beside = {t["id"]: clash(profile, t, skip) for t in ready}
        beside.update({t["id"]: ["het loopt al"] for t in ready if lock_of(name, t["id"])})
        ready = [t for t in ready if not beside[t["id"]]]
    if ready:
        # Eerst het eigen stadium, dan het laagste; bij gelijke rang de volgorde van de lijst. Over epics heen:
        # eerst de eigen epic, dan de epics op id, losse tickets als laatste.
        return min(ready, key=lambda t: (not here["epic"] or t["epic"] != here["epic"], not t["epic"], t["epic"],
                                         t["stage"] != here["stage"], t["stage"], items.index(t))), ""
    where = "in het project" if everywhere else f"in {here['epic']}" if here["epic"] else "zonder epic"
    notes = []
    for epic in known:
        if not (everywhere or (epic["id"] == here["epic"] and here["stage"])):
            continue
        mine = [t for t in items if t["epic"] == epic["id"]]
        for stage in stages(epic, mine, states):
            if stage["stand"] == TEST and (everywhere or stage["nr"] == here["stage"]):
                notes.append(f"stadium {stage['nr']} van {epic['id']} is klaar en wacht op jouw test")
    todo = [t for t in lane if states.get(t["id"]) not in DONE]
    if not todo and not notes:
        return None, f"er staat geen {'' if everywhere else 'ander '}ticket {where} open"
    for t in todo[:6]:
        i, state = info.get(t["id"], {}), states.get(t["id"])
        if state != "klaar":
            why = [f"stand {state}"]
        else:
            why = ([f"wacht op {', '.join(i['wacht_op'])}"] if i.get("wacht_op") else []) \
                + stage_notes(i.get("stadia", [])) + ticket_problems(t) + beside.get(t["id"], []) \
                + (["verwijst naar een onbekend ticket"] if i.get("onbekend") else []) \
                + (["zit in een kring van afhankelijkheden"] if i.get("kring") else [])
        notes.append(f"{t['id']}: {', '.join(why) or 'kan nu niet'}")
    if len(todo) > 6:
        notes.append(f"en nog {len(todo) - 6} andere")
    return None, "; ".join(notes)


# --- doorwerken: ticket na ticket voor het hele project ----------------------------------------------------------
#
# Staat doorwerken aan, dan pakt de harness na elk geslaagd ticket het volgende op dat aan de beurt is, ook in een
# andere epic, tot er niets meer aan de beurt is of de eigenaar het uitzet. Kleine blokkers (een ticket dat op een
# ander ticket of op jouw test van een stadium wacht) slaat het over. Een grote blokker zet het uit: een ticket dat
# zakt of geblokkeerd raakt (zijn wijzigingen staan nog in de werkmap), werk dat niet is vastgelegd terwijl dat
# moest, of een run die halverwege stopte. Een vraag of een verzoek om toestemming pauzeert het tot je antwoordt.
# De stand staat in runs/<project>/_doorwerken.json; de overzichtspagina kijkt er elke halve minuut naar.

def _nonstop_file(project: str) -> Path:
    return RUNS / project / "_doorwerken.json"


def nonstop(project: str) -> dict:
    """De stand van doorwerken: aan, vragen (mogen sessies vragen stellen), sinds, laatste (het laatst gestarte
    ticket), wacht (waarom er nu niets start), gestopt en om (waarom en wanneer het uitging)."""
    try:
        data = json.loads(_nonstop_file(project).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    return {"aan": bool(data.get("aan")), "vragen": bool(data.get("vragen")), "sinds": str(data.get("sinds", "")),
            "laatste": str(data.get("laatste", "")), "wacht": str(data.get("wacht", "")),
            "gestopt": str(data.get("gestopt", "")), "om": str(data.get("om", ""))}


def _save_nonstop(project: str, data: dict) -> None:
    (RUNS / project).mkdir(parents=True, exist_ok=True)
    path = _nonstop_file(project)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    os.replace(tmp, path)                                  # de pagina leest nooit een half geschreven bestand


def set_nonstop(project: str, on: bool, ask: bool | None = None, why: str = "") -> dict:
    """Zet doorwerken aan of uit. Uit met 'why': de harness stopte zelf, om die reden."""
    data = nonstop(project)
    if on:
        data.update(aan=True, sinds=stamp(), laatste="", wacht="", gestopt="", om="")
        if ask is not None:
            data["vragen"] = bool(ask)
    else:
        data.update(aan=False, wacht="", gestopt=why or "uitgezet door jou", om=stamp())
    _save_nonstop(project, data)
    return data


def note_nonstop(project: str, **fields: str) -> None:
    """Werkt 'laatste' of 'wacht' bij, alleen als doorwerken nog aanstaat en er iets verandert."""
    data = nonstop(project)
    if data["aan"] and any(data.get(k) != v for k, v in fields.items()):
        data.update(fields)
        _save_nonstop(project, data)


def nonstop_trouble(project: str) -> str:
    """Een grote blokker bij het laatst gestarte ticket, als er niets meer loopt: waarom doorwerken moet stoppen.

    Leeg als dat ticket slaagde of op de eigenaar wacht (dan pauzeert doorwerken alleen). Voor een run die halverwege
    stopte (het proces verdween terwijl de run 'bezig' was) of zakte: de wijzigingen staan nog in de werkmap en een
    volgend ticket zou daarop verder bouwen.
    """
    last = nonstop(project)["laatste"]
    dirs = run_dirs(project, last) if last else []
    if not dirs:
        return ""
    state = read_state(dirs[-1])
    status = state.get("status", "")
    if status == "geslaagd" and state.get("commit") and not state.get("committed"):
        return f"het werk van {last} is niet vastgelegd"
    if status in ("geslaagd", "vraag", "toestemming"):
        return ""
    if lock_of(project, last):
        return ""                                     # het loopt nog (naast ander werk, in een eigen werkmap)
    if status in ("bezig", "limiet"):                 # 'limiet': het proces verdween terwijl het op de reset wachtte
        return f"de run van {last} stopte halverwege; de wijzigingen staan mogelijk nog in de werkmap"
    return f"{last} is {status or 'niet afgerond'}; de wijzigingen staan nog in de werkmap"


def commits_for(root, ids: list[str]) -> dict:
    """Commits waarvan de tekst een ticket-id noemt: id -> [{hash, date, subject}], nieuwste eerst."""
    if not ids or not is_repo(root):
        return {}
    rc, out, _ = git(root, "log", "-n", "3000", "--date=short", "--format=%h%x1f%ad%x1f%s%x1f%b%x1e")
    pattern = re.compile(r"(?<![\w-])(" + "|".join(re.escape(i) for i in ids) + r")(?![\w-])")
    found: dict = {}
    for record in out.split("\x1e"):
        fields = record.strip("\n").split("\x1f")
        if len(fields) < 4:
            continue
        for tid in dict.fromkeys(pattern.findall(fields[2] + "\n" + fields[3])):
            found.setdefault(tid, []).append({"hash": fields[0], "date": fields[1], "subject": fields[2]})
    return found


def last_changes(project: str, ticket_id: str) -> tuple[Path | None, dict]:
    """De bestanden die de laatste geslaagde run van dit ticket wijzigde."""
    for folder in reversed(run_dirs(project, ticket_id)):
        if read_state(folder).get("status") == "geslaagd" and (folder / "changed.json").exists():
            return folder, json.loads((folder / "changed.json").read_text(encoding="utf-8"))
    return None, {}


def commit_text(profile: dict, ticket: dict, message: str = "") -> tuple[str, str]:
    """De eerste regel en de rest van de commit van een ticket; het ticket-id staat altijd in de eerste regel."""
    subject = message.strip() or f"{ticket['id']}: {ticket['meta'].get('titel', '')}"
    if ticket["id"] not in subject:
        subject = f"{ticket['id']}: {subject}"
    body = [f"Ticket: {ticket['id']}"] + ([f"Epic: {ticket['epic']}"] if ticket["epic"] else []) \
        + ([profile["commit_trailer"]] if profile.get("commit_trailer") else [])
    return subject, "\n".join(body)


def commit_ticket(profile: dict, ticket: dict, state: str, message: str = "", files: list[str] | None = None,
                  force: bool = False) -> int:
    """Legt de wijzigingen van één ticket vast, met het ticket-id in de commit. Alleen op uitdrukkelijk verzoek.

    Zet precies de bestanden van dit ticket in de commit en niets anders. Pusht niet en herschrijft niets.
    """
    root = profile["root"]
    if not is_repo(root):
        print(f"{root} is geen git-repository; er valt niets vast te leggen.")
        return 1
    if state not in DONE and not force:
        print(f"Ticket {ticket['id']} is niet geslaagd (stand: {state}). Gebruik --force om toch vast te leggen.")
        return 1
    mixed: list[str] = []
    if not files:
        folder, info = last_changes(profile["name"], ticket["id"])
        files, mixed = info.get("changed", []), info.get("mixed", [])
        if not files:
            print("Van dit ticket is niet vastgelegd welke bestanden de run wijzigde (een run van vóór deze "
                  "functie, of er is niets gewijzigd). Geef ze op met --files pad1,pad2.")
            return 1
    now = dirty(root)
    files = [f for f in files if f in now]
    if not files:
        print("Geen van de bestanden van dit ticket wijkt nog af van de laatste commit; er valt niets vast te leggen.")
        return 1
    if mixed and not force:
        print("Deze bestanden waren al gewijzigd voordat de run begon, dus er zit ook ander werk in:\n  "
              + "\n  ".join(mixed) + "\nBekijk ze, en leg vast met --force als ze er helemaal bij horen.")
        return 1
    rc, staged, _ = git(root, "diff", "--cached", "--name-only")
    others = [s for s in staged.splitlines() if s and s not in files]
    if others:
        print("Er staan al andere bestanden klaar om vast te leggen (staged):\n  " + "\n  ".join(others)
              + "\nLeg die eerst zelf vast of haal ze uit de index.")
        return 1
    import leaks                                            # hier en niet bovenaan, zoals notes
    found = leaks.scan(Path(root), files, profile.get("secrets_allow")) or []
    if found:
        # Ook met --force niet: een geheim in git is niet terug te draaien door het later weg te halen.
        print("Niet vastgelegd: mogelijke geheimen in deze bestanden (de waarde zelf staat hier niet):\n  "
              + "\n  ".join(found) + "\n" + "\n".join(leaks.advice(found)))
        return 1
    subject, body = commit_text(profile, ticket, message)
    rc, _, err = git(root, "add", "--", *files)
    if rc != 0:
        print(f"git add mislukt: {err.strip()}")
        return 1
    rc, out, err = git(root, "commit", "-m", subject, "-m", body, "--only", "--", *files)
    if rc != 0:
        print(f"git commit mislukt:\n{(out + err).strip()}")
        return 1
    rc, sha, _ = git(root, "rev-parse", "--short", "HEAD")
    print(f"Vastgelegd als {sha.strip()}: {subject}\n  " + "\n  ".join(files) + "\nEr is niets gepusht.")
    return 0
