"""Opzoeken voor een vraagsessie: een kleine MCP-server (stdio) met tools die precies ophalen wat nodig is.

Een sessie die een vraag van de eigenaar beantwoordt (ask.py) krijgt niet alles vooraf in haar prompt. Ze haalt
zelf op wat ze nodig heeft: een overzicht, de epics met hun tickets, één ticket, de runs en logs van een ticket,
een stuk van de README. Elke tool geeft ingekorte tekst terug; een lange tekst komt in delen (part).

Drie niveaus (--level):
  harness  vragen over de harness zelf: de README per sectie, de opdrachten, de modules, de projecten.
  project  vragen over een project: blauwdruk, epics, tickets, runs en hun logs, dossiers.
  epic     als project, met één epic als uitgangspunt (--epic), plus propose_ticket: een voorstel voor een
           ticket. Dat wordt pas een ticket als de eigenaar het op de pagina aanmaakt.
  session  voor een ticketsessie (profiel 'lookup'): alleen list_tickets, ticket_summary en get_ticket.
  intake   voor een intake: die drie plus get_epic (wat de eigenaar met de planner al besprak).

Een ticketsessie en een intake krijgen daarnaast de lijst van tickets in hun prompt (ticket_list), zodat ze niet
eerst list_tickets hoeven te vragen; de tools zijn voor wat ze maar soms nodig hebben.

  python harness/lookup.py --level project --project demo [--epic E-001] [--dir MAP]

Het protocol is JSON-RPC 2.0 met één bericht per regel op stdin en stdout (MCP over stdio). Alleen de standaard-
bibliotheek. Dezelfde functies zijn ook gewoon aan te roepen (call), zodat ze zonder sessie te testen zijn.
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bootstrap
import knowledge
import pack
import work
from common import HARNESS, HOME, RUNS, load_profile, read_ledger, stamp

PART = 12000                      # zoveel tekens per deel van een lange tekst
HITS = 50                         # hoogstens zoveel zoekresultaten
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,80}")
PROPOSALS = "voorstellen.json"    # in de map van het gesprek: de voorstellen voor tickets (alleen niveau epic)
TURN = {"nr": 0}                  # de beurt van het gesprek waarvoor deze server draait (--turn)


# --- hulp ------------------------------------------------------------------------------------------------------

def paged(text: str, part: int = 1, size: int = PART) -> str:
    """Een lange tekst in delen; boven een deel staat welk deel het is en hoe je het volgende vraagt."""
    text = text.strip()
    if len(text) <= size:
        return text
    parts, rest = [], text
    while rest:
        cut = rest.rfind("\n", 0, size) if len(rest) > size else len(rest)
        cut = cut if cut > size // 2 else min(size, len(rest))
        parts.append(rest[:cut])
        rest = rest[cut:].lstrip("\n")
    part = min(max(int(part or 1), 1), len(parts))
    more = f" Vraag het volgende deel met part={part + 1}." if part < len(parts) else " Dit is het laatste deel."
    return f"[deel {part} van {len(parts)}.{more}]\n\n{parts[part - 1]}"


def plain(text: str) -> str:
    """Zonder de toelichting in <!-- --> uit het sjabloon en zonder lege regels achter elkaar."""
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def check_id(value: str, what: str) -> str:
    value = str(value or "").strip()
    if not ID.fullmatch(value):
        raise LookupError(f"Ongeldig {what}: {value!r}.")
    return value


def inside(path: Path, folder: Path) -> bool:
    try:
        path.resolve().relative_to(folder.resolve())
        return True
    except ValueError:
        return False


# --- niveau harness --------------------------------------------------------------------------------------------

def readme_sections() -> list[dict]:
    """De README als secties: nummer, niveau (aantal #), kop, eerste en laatste regel."""
    lines = read(HOME / "README.md").splitlines()
    found, fence = [], False
    for i, line in enumerate(lines):
        if line.startswith("```"):
            fence = not fence
        hit = None if fence else re.match(r"^(#{1,4})\s+(.*)$", line)
        if hit:
            found.append({"level": len(hit.group(1)), "kop": hit.group(2).strip(), "start": i})
    for n, sec in enumerate(found):
        # Een sectie loopt tot de volgende kop van hetzelfde of een hoger niveau: een ## neemt zijn ### mee.
        sec["end"] = next((s["start"] for s in found[n + 1:] if s["level"] <= sec["level"]), len(lines))
        sec["eigen"] = found[n + 1]["start"] if n + 1 < len(found) else len(lines)
        sec["nr"] = n + 1
    return [{**s, "lines": lines} for s in found]


def docs_sections(filter: str = "") -> str:
    secs = readme_sections()
    words = [w.lower() for w in str(filter or "").split()]
    rows = []
    for s in secs:
        own = "\n".join(s["lines"][s["start"]:s["eigen"]]).lower()
        if words and not all(w in own for w in words):
            continue
        rows.append(f"{s['nr']:>3}. {'  ' * (s['level'] - 1)}{s['kop']}  ({s['end'] - s['start']} regels)")
    if not rows:
        return f"Geen sectie bevat {' en '.join(words)}. Probeer docs_search met één woord."
    return ("README.md van de harness, per sectie (nummer, kop, lengte met onderliggende secties). Lees er een met "
            "docs_read.\n\n" + "\n".join(rows))


def docs_read(section: str, part: int = 1) -> str:
    secs = readme_sections()
    key = str(section or "").strip()
    pick = None
    if key.isdigit():
        pick = next((s for s in secs if s["nr"] == int(key)), None)
    else:
        low = key.lower().lstrip("#").strip()
        pick = next((s for s in secs if s["kop"].lower() == low), None) or \
            next((s for s in secs if low and low in s["kop"].lower()), None)
    if not pick:
        return f"Geen sectie {key!r}. docs_sections geeft de nummers en koppen."
    text = "\n".join(pick["lines"][pick["start"]:pick["end"]])
    return paged(f"(README.md, sectie {pick['nr']}, regels {pick['start'] + 1}-{pick['end']})\n\n{text}", part)


def docs_search(text: str) -> str:
    words = [w.lower() for w in str(text or "").split()]
    if not words:
        return "Geef een of meer woorden."
    secs = readme_sections()
    if not secs:
        return "De README is leeg of ontbreekt."
    hits = []
    for n, line in enumerate(secs[0]["lines"]):
        low = line.lower()
        if all(w in low for w in words):
            sec = next((s for s in reversed(secs) if s["start"] <= n), None)
            hits.append(f"[{sec['nr'] if sec else '-'}. {sec['kop'] if sec else ''}] regel {n + 1}: {line.strip()[:240]}")
    if not hits:
        return f"Niets gevonden voor {' '.join(words)}."
    extra = f"\n(en nog {len(hits) - HITS} treffers; maak de zoekterm specifieker)" if len(hits) > HITS else ""
    return "\n".join(hits[:HITS]) + extra


def module_line(path: Path) -> str:
    try:
        doc = ast.get_docstring(ast.parse(read(path))) or ""
    except SyntaxError:
        doc = ""
    return doc.strip().split("\n\n")[0].replace("\n", " ")[:300]


def harness_overview() -> str:
    try:
        usage = ast.get_docstring(ast.parse(read(HARNESS / "harness.py"))) or ""
    except SyntaxError:
        usage = ""
    mods = "\n".join(f"- harness/{p.name}: {module_line(p)}" for p in sorted(HARNESS.glob("*.py")))
    projects = []
    for path in sorted((HOME / "projects").glob("*.json")):
        try:
            data = json.loads(read(path))
        except ValueError:
            continue
        projects.append(f"- {path.stem}: map {data.get('root', '?')}"
                        + (f"; {str(data['description'])[:200]}" if data.get("description") else ""))
    return paged(f"De harness staat in {HOME}. Code in harness/, profielen in projects/, tickets in tickets/<project>/, "
                 f"logs in runs/<project>/, onderzoek in kennis/<project>/.\n\n## Opdrachten\n{usage}\n\n## Modules\n"
                 f"{mods}\n\n## Projecten\n" + ("\n".join(projects) or "(geen)")
                 + f"\n\nDe README heeft {len(readme_sections())} secties: docs_sections en docs_read.")


# --- niveau project en epic ------------------------------------------------------------------------------------

class Project:
    """Wat de tools over één project nodig hebben; de stand van de tickets wordt per aanroep opnieuw gelezen."""

    def __init__(self, name: str):
        self.name = name
        self.profile = load_profile(name)

    def states(self) -> tuple[list[dict], dict, dict]:
        return work.all_states(self.profile)

    def ticket(self, tid: str) -> dict | None:
        tid = check_id(tid, "ticket").upper()
        return next((t for t in work.tickets(self.name) if t["id"].upper() == tid or t["path"].stem.upper() == tid),
                    None)

    def epic(self, eid: str) -> dict | None:
        eid = check_id(eid, "epic").upper()
        return next((e for e in work.epics(self.name) if e["id"].upper() == eid), None)


def ticket_line(t: dict, states: dict) -> str:
    extra = [f"epic {t['epic']}" + (f" stadium {t['stage']}" if t["stage"] else "") if t["epic"] else "los"]
    if t["after"]:
        extra.append("na " + ", ".join(t["after"]))
    if t["tags"]:
        extra.append("tags " + ", ".join(t["tags"]))
    return f"{t['id']} [{states.get(t['id'], '?')}] {t['meta'].get('titel', '')}  ({'; '.join(extra)})"


def project_overview(p: Project) -> str:
    items, states, _ = p.states()
    epics = work.epics(p.name)
    prof = p.profile
    out = [f"Project {p.name}: map {prof['root']}"]
    if prof.get("description"):
        out.append(f"Beschrijving: {prof['description']}")
    bp = bootstrap.read_blueprint(p.name)
    if bp:
        out.append("\n## Blauwdruk (fasen; blueprint() geeft het hele document)\n"
                   + bootstrap.progress_text(bootstrap.progress(prof, bp)))
    count: dict = {}
    for t in items:
        count[states.get(t["id"], "?")] = count.get(states.get(t["id"], "?"), 0) + 1
    out.append(f"\n## Tickets: {len(items)}\n" + ", ".join(f"{k}: {v}" for k, v in sorted(count.items())))
    rows = []
    for e in epics:
        mine = [t for t in items if t["epic"] == e["id"]]
        done = sum(states.get(t["id"]) in work.DONE for t in mine)
        rows.append(f"{e['id']} [{e['meta'].get('status', '')}] {e['meta'].get('titel', '')}: "
                    f"{done} van {len(mine)} tickets af")
    out.append(f"\n## Epics: {len(epics)} (list_epics voor stadia en tickets)\n" + ("\n".join(rows) or "(geen)"))
    loose = [t for t in items if not t["epic"]]
    if loose:
        out.append(f"\nLosse tickets zonder epic: {len(loose)} (list_tickets epic='los')")
    busy = [f"{x.get('what', '')} {x.get('ticket', '')}".strip() for x in work.locks(p.name)]
    waiting = work.waiting_any(p.name)
    if busy or waiting:
        out.append("\n## Nu\n" + "".join(f"- bezig: {b}\n" for b in busy) + "".join(f"- wacht op de eigenaar: {w}\n"
                                                                              for w in waiting))
    tags = knowledge.read_tags(p.name)["tags"]
    if tags:
        out.append(f"\nOnderzoeksdossiers: {len(tags)} (knowledge())")
    return "\n".join(out)


def list_epics(p: Project) -> str:
    items, states, _ = p.states()
    out = []
    for e in work.epics(p.name):
        mine = [t for t in items if t["epic"] == e["id"]]
        head = f"{e['id']} [{e['meta'].get('status', '')}] {e['meta'].get('titel', '')}"
        if e["meta"].get("fase"):
            head += f" (fase {e['meta']['fase']} van de blauwdruk)"
        out.append(head)
        found = work.stages(e, mine, states)
        for s in found:
            count = f"{s['af']} van {len(s['tickets'])} af" if s["tickets"] else "geen tickets"
            out.append(f"  stadium {s['nr']}: {s['titel'] or '(zonder titel)'} [{s['stand']}; {count}]")
            out += [f"    {ticket_line(t, states)}" for t in s["tickets"]]
        out += [f"  {ticket_line(t, states)}" for t in mine if not t["stage"] or not found]
        if not mine and not found:
            out.append("  (nog geen tickets)")
    loose = [t for t in items if not t["epic"]]
    if loose:
        out.append("Losse tickets:")
        out += [f"  {ticket_line(t, states)}" for t in loose]
    return paged("\n".join(out) or "Dit project heeft nog geen epics of tickets.")


def list_tickets(p: Project, epic: str = "", state: str = "", text: str = "", tag: str = "") -> str:
    items, states, _ = p.states()
    epic, state, words = str(epic or "").strip(), str(state or "").strip().lower(), str(text or "").lower().split()
    tag = knowledge.plain(str(tag or "")) if str(tag or "").strip() else ""
    found = []
    for t in items:
        if tag and not any(knowledge.plain(x) == tag for x in t["tags"]):
            continue
        if epic.lower() == "los" and t["epic"]:
            continue
        if epic and epic.lower() != "los" and t["epic"].upper() != epic.upper():
            continue
        if state and state not in states.get(t["id"], "").lower():
            continue
        if words and not all(w in (t["meta"].get("titel", "") + "\n" + t["body"]).lower() for w in words):
            continue
        found.append(ticket_line(t, states))
    if not found:
        return "Geen tickets die hierop passen."
    return paged(f"{len(found)} tickets (id [stand] titel (epic, stadium, na)). get_ticket geeft er een helemaal.\n\n"
                 + "\n".join(found))


def runs_summary(p: Project, tid: str) -> list[str]:
    rows = [r for r in read_ledger("tickets.csv") if r["project"] == p.name and r["ticket"] == tid]
    return [f"{r['time']} poging {r['attempt']} ronde {r['round']}: {r['model']}/{r['effort']}, sessie "
            f"{r['agent_status']}, poort {r['gate'] or '-'}{' (' + r['failed_step'] + ')' if r['failed_step'] else ''}"
            f", ${r['cost_usd']}, {r['seconds']} s" for r in rows]


def get_ticket(p: Project, id: str, part: int = 1) -> str:
    t = p.ticket(id)
    if not t:
        return f"Ticket {id} bestaat niet in {p.name}. list_tickets geeft de bestaande."
    _, states, commits = p.states()
    sha = (commits or {}).get(t["id"])
    runs = runs_summary(p, t["id"])
    tail = (f"\n\n---\nStand: {states.get(t['id'], '?')}" + (f"; commit {sha}" if isinstance(sha, str) else "")
            + (f"\nRuns ({len(runs)}, nieuwste laatst; run_log voor de logs):\n" + "\n".join(runs[-8:]) if runs
               else "\nNog niet gedraaid."))
    return paged(f"(tickets/{p.name}/{t['path'].name})\n\n{plain(read(t['path']))}{tail}", part)


SUMMARY_ROWS, SUMMARY_ROW_CHARS, SUMMARY_FILES = 12, 300, 30   # zoveel laat ticket_summary zien zonder full


def finished_run(project: str, tid: str) -> tuple[Path | None, dict]:
    """De laatste geslaagde run van een ticket waarvan het werk in de projectmap staat (zoals pack.finished)."""
    for folder in reversed(work.run_dirs(project, tid)):
        state = work.read_state(folder)
        if state.get("status") == "geslaagd" and not (state.get("workdir") and not state.get("landed")):
            return folder, state
    return None, {}


def note_rows(text: str) -> list[str]:
    """De rijen van de tabel onder '## Decisions' in een notitiebestand, zonder kop en scheidingsregel."""
    hit = re.search(r"^##\s+Decisions[\s#:]*$", text, re.M | re.I)
    if not hit:
        return []
    rest = text[hit.end():]
    stop = re.search(r"^##\s+\S", rest, re.M)
    rows = [line.strip() for line in (rest[:stop.start()] if stop else rest).splitlines()
            if line.strip().startswith("|")]
    return [r for r in rows[1:] if not re.fullmatch(r"\|[\s:|-]*\|?", r)] if len(rows) > 1 else []


def ticket_summary(p: Project, id: str, full: bool = False, part: int = 1) -> str:
    """Wat een afgerond ticket besloot en bouwde, kort; met full zijn hele notities. Van een ticket dat nog niet af is
    alleen zijn stand en doel: half werk van een andere sessie hoort niet in deze context."""
    t = p.ticket(id)
    if not t:
        return f"Ticket {id} bestaat niet in {p.name}. list_tickets geeft de bestaande."
    full = str(full).strip().lower() in ("true", "1", "ja", "yes")
    _, states, commits = p.states()
    state, sha = states.get(t["id"], "?"), (commits or {}).get(t["id"])
    where = f" (epic {t['epic']}" + (f" stadium {t['stage']}" if t["stage"] else "") + ")" if t["epic"] else ""
    head = f"{t['id']} [{state}] {t['meta'].get('titel', '')}{where}" + (f", commit {sha}" if isinstance(sha, str) else "")
    goal = pack._cut(t["sections"].get("doel", ""), 400)
    folder, run = finished_run(p.name, t["id"])
    if not folder:
        return (f"{head}\nNog niet af: er is geen geslaagde run waarvan het werk in de code staat.\nDoel: {goal or '-'}"
                "\nget_ticket geeft het ticket zelf.")
    text = read(folder / "ticket_notes.md")
    if full:
        body = text.strip() or f"(geen notitiebestand; de samenvatting van de sessie)\n{run.get('summary', '')}"
        return paged(f"{head}\n(notities van de run {folder.name})\n\n{body}", part)
    out = [head, f"Doel: {goal or '-'}"]
    rows = note_rows(text)
    if rows:
        out.append(f"Besluiten ({len(rows)}):")
        out += [f"- {pack._cut(r, SUMMARY_ROW_CHARS)}" for r in rows[:SUMMARY_ROWS]]
        if len(rows) > SUMMARY_ROWS:
            out.append(f"- en nog {len(rows) - SUMMARY_ROWS}: ticket_summary(id, full=true)")
    found = pack.read_notes({"folder": folder, "summary": run.get("summary", "")})
    if found.get("lead"):
        out.append(f"Wat het bouwde ({found['from']}): {pack._cut(found['lead'], 800)}")
    out += [f"Les: {pack._cut(x, 400)}" for x in found.get("lessons", [])[:3]]
    if found.get("unchecked"):
        out.append("Niet gecontroleerd of niet gedaan: " + pack._cut(" ".join(found["unchecked"]), 400))
    try:
        changed = json.loads(read(folder / "changed.json") or "{}").get("changed") or []
    except (ValueError, AttributeError):
        changed = []
    if changed:
        out.append(f"Gewijzigde bestanden ({len(changed)}): " + ", ".join(f"`{f}`" for f in changed[:SUMMARY_FILES])
                   + (f" en nog {len(changed) - SUMMARY_FILES}" if len(changed) > SUMMARY_FILES else ""))
    out.append("Meer: ticket_summary(id, full=true) geeft de hele notities, get_ticket(id) het ticket zelf.")
    return "\n".join(out)


def ticket_list(profile: dict, ticket: dict, chars: int) -> str:
    """De tickets van het project, één regel elk zoals list_tickets ze geeft, voor de prompt van een ticketsessie of
    een intake. Is dat meer dan 'chars' tekens, dan de tickets van de eigen epic helemaal en elke andere epic (en de
    losse tickets) op één regel. Het ticket zelf staat er niet in: dat staat al in de prompt."""
    items, states, _ = work.all_states(profile)
    others = [t for t in items if t["id"] != ticket["id"]]
    if not others:
        return ""
    lines = [ticket_line(t, states) for t in others]
    intro = ("Tickets of this project besides this one, as they stood when this session started: id [state] title "
             "(epic, stage, after, tags).")
    if len("\n".join(lines)) > chars:
        own = [t for t in others if ticket["epic"] and t["epic"] == ticket["epic"]]
        lines = [ticket_line(t, states) for t in own]
        for e in work.epics(profile["name"]):
            mine = [t for t in others if t["epic"] == e["id"]]
            if e["id"] != ticket["epic"] and mine:
                done = sum(states.get(t["id"]) in work.DONE for t in mine)
                lines.append(f"{e['id']} {e['meta'].get('titel', '')}: {len(mine)} tickets, {done} done "
                             f"(list_tickets epic={e['id']})")
        loose = [t for t in others if not t["epic"]]
        if loose and ticket["epic"]:
            lines.append(f"Tickets without an epic: {len(loose)} (list_tickets epic=los)")
        elif loose:
            lines = [ticket_line(t, states) for t in loose] + lines
        intro = ("Tickets of this project, as they stood when this session started: those of "
                 + (f"epic {ticket['epic']}" if ticket["epic"] else "no epic")
                 + " one per line (id [state] title (epic, stage, after, tags)), the other epics in one line each.")
    return (f"{intro}\n" + "\n".join(lines) + "\n\nThe server `harness` has read-only tools for more: "
            "ticket_summary(id) for what a finished ticket decided and built, get_ticket(id) for one ticket in full, "
            "list_tickets(tag, epic, state, text) to filter. Look an earlier ticket up only when this ticket depends on "
            "what it did or decided; the list above is usually enough.")


def get_epic(p: Project, id: str, part: int = 1) -> str:
    e = p.epic(id)
    if not e:
        return f"Epic {id} bestaat niet in {p.name}. list_epics geeft de bestaande."
    items, states, _ = p.states()
    mine = [t for t in items if t["epic"] == e["id"]]
    found = work.stages(e, mine, states)
    lines = []
    for s in found:
        lines.append(f"stadium {s['nr']}: {s['titel'] or '(zonder titel)'} [{s['stand']}]"
                     + (f" | test van de eigenaar: {s['test']}" if s["test"] else ""))
        lines += [f"  {ticket_line(t, states)}" for t in s["tickets"]]
    lines += [ticket_line(t, states) for t in mine if not t["stage"] or not found]
    docs = [x.name for x in sorted(knowledge.epic_docs_dir(p.name, e["id"]).glob("*")) if x.is_file()] \
        if knowledge.epic_docs_dir(p.name, e["id"]).is_dir() else []
    tail = ("\n\n---\nStadia en tickets nu:\n" + ("\n".join(lines) or "(nog geen tickets)")
            + (f"\nBijlagen van deze epic: {', '.join(docs)} (knowledge(name) leest een onderzoek van de epic)"
               if docs else ""))
    return paged(f"(tickets/{p.name}/epics/{e['path'].name})\n\n{plain(read(e['path']))}{tail}", part)


def search(p: Project, text: str) -> str:
    words = [w.lower() for w in str(text or "").split()]
    if not words:
        return "Geef een of meer woorden."
    files = [(t["id"], t["path"]) for t in work.tickets(p.name)] + \
            [(e["id"], e["path"]) for e in work.epics(p.name)]
    doc = Path(p.profile["root"]) / bootstrap.BLUEPRINT_DOC
    if doc.is_file():
        files.append(("blauwdruk", doc))
    kdir = knowledge.knowledge_dir(p.name)
    files += [(f"dossier {x.stem}", x) for x in sorted(kdir.glob("*.md"))] if kdir.is_dir() else []
    files += [(f"epic-onderzoek {x.parent.name}/{x.stem}", x)
              for x in sorted((HOME / "tickets" / p.name / "bijlagen").glob(f"E-*/{knowledge.EPIC_PREFIX}*.md"))]
    full, some = [], []
    for name, path in files:
        for n, line in enumerate(plain(read(path)).splitlines()):
            low = line.lower()
            hits = sum(w in low for w in words)
            if hits == len(words):
                full.append(f"{name} regel {n + 1}: {line.strip()[:240]}")
            elif hits and len(words) > 1:
                some.append((hits, f"{name} regel {n + 1}: {line.strip()[:240]}"))
    if full:
        extra = f"\n(en nog {len(full) - HITS}; maak de zoekterm specifieker)" if len(full) > HITS else ""
        return f"Regels met alle woorden (tickets, epics, blauwdruk, dossiers):\n" + "\n".join(full[:HITS]) + extra
    if some:
        some.sort(key=lambda x: -x[0])
        return "Geen regel met alle woorden; regels met een deel ervan:\n" + "\n".join(x[1] for x in some[:HITS])
    return f"Niets gevonden voor {' '.join(words)} in tickets, epics, blauwdruk en dossiers."


def blueprint(p: Project, part: int = 1) -> str:
    doc = Path(p.profile["root"]) / bootstrap.BLUEPRINT_DOC
    bp = bootstrap.read_blueprint(p.name)
    if not doc.is_file() and not bp:
        return "Dit project heeft geen blauwdruk (die komt uit de opzet: harness.py setup)."
    head = "Fasen nu:\n" + bootstrap.progress_text(bootstrap.progress(p.profile, bp)) + "\n\n---\n" if bp else ""
    return paged(head + (f"({bootstrap.BLUEPRINT_DOC} in de projectmap)\n\n{read(doc)}" if doc.is_file() else ""), part)


def knowledge_tool(p: Project, epic: str, name: str = "", part: int = 1) -> str:
    kdir = knowledge.knowledge_dir(p.name)
    own = knowledge.epic_dossiers(p.name, epic) if epic else []
    if not str(name or "").strip():
        tags = knowledge.read_tags(p.name)["tags"]
        rows = [f"- {t['slug']}: {t.get('naam', '')}" + (f" ({t['afbakening']})" if t.get("afbakening") else "")
                for t in tags]
        if (kdir / "fundament.md").is_file():
            rows.insert(0, "- fundament: het fundament van het project (wat het is, de stack)")
        rows += [f"- epic:{d['slug']}: onderzoek voor {epic}: {d['naam']}" for d in own]
        return ("Dossiers (lees er een met knowledge(name)):\n" + "\n".join(rows)) if rows else \
            "Dit project heeft geen onderzoeksdossiers."
    key = check_id(str(name).removeprefix("epic:"), "dossier")
    if str(name).startswith("epic:"):
        hit = next((d["path"] for d in own if d["slug"] == key), None)
    else:
        hit = kdir / f"{key}.md"
        hit = hit if hit.is_file() and inside(hit, kdir) else None
    if not hit:
        return f"Geen dossier {name!r}. knowledge() zonder naam geeft de lijst."
    return paged(read(hit), part)


def ticket_runs(p: Project, id: str) -> str:
    key = check_id(id, "ticket of epic")
    base = RUNS / p.name / "_plan" / key.upper() if key.upper().startswith("E-") else RUNS / p.name / key.upper()
    dirs = sorted(d for d in base.glob("[0-9]*") if d.is_dir()) if base.is_dir() else []
    if not dirs and not key.upper().startswith("E-"):
        t = p.ticket(key)
        if t:
            base = RUNS / p.name / t["id"]
            dirs = sorted(d for d in base.glob("[0-9]*") if d.is_dir()) if base.is_dir() else []
    ledger = runs_summary(p, key.upper())
    out = [f"Logmappen van {key} ({len(dirs)}, nieuwste laatst; run_log(id, run=naam) leest er een):"]
    for d in dirs[-15:]:
        st = work.read_state(d)
        out.append(f"- {d.name}: stand {st.get('status', '?')}" + (f", fase {st['fase']}" if st.get("fase") else ""))
    if ledger:
        out.append("\nSessies volgens het logboek:")
        out += [f"- {x}" for x in ledger[-20:]]
    return "\n".join(out) if dirs or ledger else f"{key} heeft nog geen runs."


def stream_story(path: Path, limit: int = 60) -> list[str]:
    """Wat een sessie schreef en welke tools ze gebruikte, zonder de uitvoer van die tools."""
    out = []
    for line in read(path).splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if not isinstance(ev, dict) or ev.get("type") != "assistant":
            continue
        for block in (ev.get("message") or {}).get("content") or []:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "text" and str(block.get("text") or "").strip():
                out.append("tekst: " + " ".join(str(block["text"]).split())[:600])
            elif block.get("type") == "tool_use":
                data = block.get("input") or {}
                brief = data.get("command") or data.get("file_path") or data.get("pattern") or data.get("query") or ""
                out.append(f"tool {block.get('name')}: {str(brief)[:200]}")
    return out[-limit:]


RUN_PARTS = ("samenvatting", "antwoord", "poort", "verloop", "bestanden", "bestand")


def run_log(p: Project, id: str, run: str = "", part: str = "samenvatting", file: str = "", page: int = 1) -> str:
    key = check_id(id, "ticket of epic").upper()
    base = RUNS / p.name / "_plan" / key if key.startswith("E-") else RUNS / p.name / key
    dirs = sorted(d for d in base.glob("[0-9]*") if d.is_dir()) if base.is_dir() else []
    if not dirs:
        return f"{key} heeft geen logmappen. ticket_runs geeft wat er is."
    run = str(run or "").strip()
    folder = next((d for d in dirs if d.name == run), None) if run else dirs[-1]
    if not folder:
        return f"Geen run {run!r} bij {key}. Bestaand: {', '.join(d.name for d in dirs[-10:])}."
    part = str(part or "samenvatting").strip().lower()
    where = f"(runs/{p.name}/{folder.relative_to(RUNS / p.name).as_posix()})\n\n"
    if part == "bestanden":
        rows = [f"- {x.relative_to(folder).as_posix()} ({x.stat().st_size} bytes)"
                for x in sorted(folder.rglob("*")) if x.is_file()]
        return where + "\n".join(rows[:200])
    if part == "bestand":
        target = folder / str(file or "")
        if not file or not target.is_file() or not inside(target, folder):
            return "Geef met file de naam van een bestand uit part='bestanden'."
        return paged(where + read(target), page)
    if part == "antwoord":
        return paged(where + json.dumps(work.last_answer(folder), ensure_ascii=False, indent=1), page)
    if part == "poort":
        text = work.last_gate_text(folder)
        logs = sorted(folder.glob("*gate*.log"))
        body = (f"Laatste gezakte poort:\n{text}\n\n" if text else "Geen gezakte poort in deze run.\n\n")
        for log in logs[-4:]:
            body += f"--- {log.name} (einde) ---\n{read(log)[-3000:]}\n\n"
        return paged(where + body, page)
    if part == "verloop":
        rows = []
        for s in sorted(folder.glob("*.stream.jsonl")):
            rows.append(f"## sessie {s.name.removesuffix('.stream.jsonl')}")
            rows += stream_story(s)
        return paged(where + ("\n".join(rows) or "Geen sessielog in deze run."), page)
    if part != "samenvatting":
        return f"Onbekend part {part!r}; kies uit {', '.join(RUN_PARTS)}."
    st = work.read_state(folder)
    ans = work.last_answer(folder)
    # De samenvatting staat ook in het laatste antwoord; de overdracht is voor de volgende sessie, niet voor hier.
    small = {k: v for k, v in st.items() if (isinstance(v, (str, int, float, bool)) or k == "questions")
             and k not in ("handover",) and not (k == "summary" and ans.get("summary"))}
    gate = work.last_gate_text(folder)
    return paged(where + "Stand: " + json.dumps(small, ensure_ascii=False)[:2500]
                 + "\n\nLaatste antwoord van de sessie: " + json.dumps(
                     {k: ans.get(k) for k in ("status", "summary", "questions", "blocker", "risks") if ans.get(k)},
                     ensure_ascii=False)[:4000]
                 + (f"\n\nLaatste gezakte poort (ingekort):\n{gate[-2500:]}" if gate else "")
                 + "\n\nMeer: part='verloop' (wat de sessie deed), 'poort', 'antwoord', 'bestanden'.", page)


def propose_ticket(p: Project, epic: str, folder: Path | None, args: dict) -> str:
    if not folder:
        return "Voorstellen kunnen alleen in een gesprek op de pagina."
    title = " ".join(str(args.get("titel") or "").split())[:120]
    goal = str(args.get("doel") or "").strip()
    if not title or not goal:
        return "Een voorstel heeft minstens een titel en een doel."
    e = p.epic(epic)
    if not e:
        return f"Epic {epic} bestaat niet."
    items, _, _ = p.states()
    known = {t["id"].upper() for t in items}
    after = [x.strip().upper() for x in args.get("na") or [] if str(x).strip()]
    wrong = [x for x in after if x not in known and not re.fullmatch(r"P-\d+", x)]
    if wrong:
        return f"Deze tickets in 'na' bestaan niet: {', '.join(wrong)}. Gebruik ids uit list_tickets."
    stage = args.get("stadium")
    if stage not in (None, ""):
        try:
            stage = int(stage)
        except (TypeError, ValueError):
            return "Een stadium is een nummer."
    else:
        stage = ""
    path = folder / PROPOSALS
    try:
        found = json.loads(read(path) or "[]")
    except ValueError:
        found = []
    nr = f"P-{len(found) + 1}"
    item = {"id": nr, "time": stamp(), "beurt": TURN["nr"], "epic": e["id"], "titel": title, "doel": goal,
            "acceptatie": str(args.get("acceptatie") or "").strip(),
            "geraakte_bestanden": str(args.get("geraakte_bestanden") or "").strip(),
            "buiten_scope": str(args.get("buiten_scope") or "").strip(), "stadium": stage, "na": after,
            "soort": str(args.get("soort") or "").strip(), "omvang": str(args.get("omvang") or "").strip(),
            "ticket": ""}
    found.append(item)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(found, ensure_ascii=False, indent=1), encoding="utf-8")
    temp.replace(path)
    return (f"Voorstel {nr} staat op de pagina: '{title}' bij {e['id']}"
            + (f", stadium {stage}" if stage else "") + ". Het wordt pas een ticket (status concept) als de eigenaar "
            "op 'Maak ticket' klikt. Noem het voorstel in je antwoord.")


# --- de tools per niveau ---------------------------------------------------------------------------------------

def _s(desc: str) -> dict:
    return {"type": "string", "description": desc}


_PART = {"type": "integer", "description": "Welk deel van een lange tekst (1 = het eerste)."}
HARNESS_TOOLS = [
    ("harness_overview", "Start here: the harness commands (CLI usage), one line per module, and the projects.", {}),
    ("docs_sections", "The table of contents of the harness README: numbered sections with their length. Optional "
     "filter: only sections whose own text contains all these words.", {"filter": _s("Words to filter on.")}),
    ("docs_read", "Read one README section (with its subsections) by number or heading text. Long sections come in "
     "parts.", {"section": _s("Section number or (part of) the heading."), "part": _PART}),
    ("docs_search", "Find README lines containing all given words; shows the section of each hit.",
     {"text": _s("Words to find.")}),
]
PROJECT_TOOLS = [
    ("project_overview", "Start here: the project's description, blueprint phases, epics with progress, ticket counts "
     "by state, and what is running or waiting now.", {}),
    ("list_epics", "All epics with their stages (state, owner test) and the tickets in each, one line per ticket.", {}),
    ("list_tickets", "Tickets as one line each (id, state, title, epic, stage, depends on, tags). Filter by epic "
     "('los' = no epic), by state (e.g. concept, klaar, gezakt, vastgelegd), by tag and/or by words in title or body.",
     {"epic": _s("Epic id, or 'los'."), "state": _s("Part of a state name."), "text": _s("Words that must occur."),
      "tag": _s("A tag the ticket has (e.g. a research topic).")}),
    ("get_ticket", "One ticket in full (goal, acceptance, files, scope, Q&A), its state, commit and run history.",
     {"id": _s("Ticket id, e.g. T-012."), "part": _PART}),
    ("get_epic", "One epic in full (request, goal, approach, assumptions, stages, Q&A with the owner) plus its "
     "stages and tickets as they stand now.", {"id": _s("Epic id, e.g. E-002."), "part": _PART}),
    ("search", "Find lines containing all given words in tickets, epics, the blueprint and research dossiers. Use "
     "this to check whether a topic is covered anywhere.", {"text": _s("Words to find.")}),
    ("blueprint", "The project's blueprint (docs/blauwdruk.md): phases, plan in plain language, glossary; plus the "
     "progress per phase.", {"part": _PART}),
    ("knowledge", "Without name: the list of research dossiers. With name: read one (e.g. 'fundament', a tag slug, "
     "or 'epic:<slug>' for research of this epic).", {"name": _s("Dossier name from the list."), "part": _PART}),
    ("ticket_runs", "The run folders of a ticket (or the planner runs of an epic, id E-...) and the sessions in the "
     "ledger: model, outcome, gate, cost, duration.", {"id": _s("Ticket or epic id.")}),
    ("run_log", "Logs of one run of a ticket or epic planner (default: the newest). part: samenvatting (state, last "
     "answer, failed gate), verloop (what the session wrote and which tools it used), poort (gate output), "
     "antwoord (full final answer), bestanden (files in the run folder), bestand (one file, give 'file').",
     {"id": _s("Ticket or epic id."), "run": _s("Run folder name from ticket_runs; empty = newest."),
      "part": {"type": "string", "enum": list(RUN_PARTS)}, "file": _s("File name for part='bestand'."),
      "page": _PART}),
]
_LIST = {"type": "array", "items": {"type": "string"}}
EPIC_TOOLS = [
    ("propose_ticket", "Propose a new ticket for this epic. It is NOT created: the owner sees the proposal on the "
     "page and turns it into a ticket (status concept) with one click. Check first with list_tickets/search that "
     "no ticket covers it yet.",
     {"titel": _s("Short title."), "doel": _s("What must be different after this ticket, one or two sentences."),
      "acceptatie": _s("Executable requirements: which test or check must pass, what behaviour is measurable."),
      "geraakte_bestanden": _s("Paths, classes and interfaces involved, and existing tests that belong to it."),
      "buiten_scope": _s("What the agent must explicitly not touch."),
      "stadium": {"type": "integer", "description": "Stage number within the epic, if the epic has stages."},
      "na": {**_LIST, "description": "Ticket ids that must be done first (or P-n of an earlier proposal)."},
      "soort": {"type": "string", "enum": ["code", "config", "data", "docs", "tests", "gemengd"]},
      "omvang": {"type": "string", "enum": ["klein", "middel", "groot"]}}),
]
SUMMARY_TOOL = ("ticket_summary", "What a finished ticket decided and built: its decisions, the start of its progress "
                "notes, its lessons, what it did not check and the files it changed. Short by default; full=true gives "
                "its whole notes. For a ticket that is not finished: only its state and goal.",
                {"id": _s("Ticket id, e.g. T-012."), "full": {"type": "boolean", "description": "The whole notes."},
                 "part": _PART})
REQUIRED = {"docs_read": ["section"], "docs_search": ["text"], "get_ticket": ["id"], "get_epic": ["id"],
            "search": ["text"], "ticket_runs": ["id"], "run_log": ["id"], "propose_ticket": ["titel", "doel"],
            "ticket_summary": ["id"]}
# Een ticketsessie en een intake: alleen wat ze over andere tickets nodig kunnen hebben, zodat de beschrijvingen van
# de tools zelf haar context klein houden. Geen logs van runs (die zijn ook voor de sessie zelf dicht), geen README.
LEVELS = ("harness", "project", "epic", "session", "intake")
SESSION_TOOLS = ("list_tickets", "ticket_summary", "get_ticket")
INTAKE_TOOLS = SESSION_TOOLS + ("get_epic",)


def tools_for(level: str) -> list[dict]:
    # Op project- en epicniveau kan de README ook: 'hoe keur ik een stadium goed' hoort daar net zo goed.
    if level in ("session", "intake"):
        known = {t[0]: t for t in PROJECT_TOOLS + [SUMMARY_TOOL]}
        chosen = [known[n] for n in (SESSION_TOOLS if level == "session" else INTAKE_TOOLS)]
    else:
        chosen = HARNESS_TOOLS if level == "harness" else \
            PROJECT_TOOLS + HARNESS_TOOLS[1:] + (EPIC_TOOLS if level == "epic" else [])
    return [{"name": name, "description": desc,
             "inputSchema": {"type": "object", "properties": props, **({"required": REQUIRED[name]}
                                                                      if name in REQUIRED else {})}}
            for name, desc, props in chosen]


def call(level: str, project: str, epic: str, folder: Path | None, name: str, args: dict) -> str:
    """Voert één tool uit en geeft de tekst terug. Een fout in de invoer wordt een uitleg, geen uitzondering."""
    if name not in {t["name"] for t in tools_for(level)}:
        raise LookupError(f"Onbekende tool {name!r} op niveau {level}.")
    if name in {n for n, _, _ in HARNESS_TOOLS}:
        return {"harness_overview": harness_overview, "docs_sections": docs_sections, "docs_read": docs_read,
                "docs_search": docs_search}[name](**args)
    p = Project(project)
    if name == "propose_ticket":
        return propose_ticket(p, epic, folder, args)
    if name == "knowledge":
        return knowledge_tool(p, epic, **args)
    return {"project_overview": project_overview, "list_epics": list_epics, "list_tickets": list_tickets,
            "get_ticket": get_ticket, "get_epic": get_epic, "search": search, "blueprint": blueprint,
            "ticket_runs": ticket_runs, "run_log": run_log, "ticket_summary": ticket_summary}[name](p, **args)


# --- MCP over stdio --------------------------------------------------------------------------------------------

def serve(level: str, project: str, epic: str, folder: Path | None, turn: int = 0, session: str = "") -> int:
    """Beantwoordt MCP-berichten tot stdin dichtgaat. Elke toolaanroep komt met zijn volledige uitkomst in
    lookup.jsonl van het gesprek (met de beurt en de duur), zodat later na te gaan is wat de sessie zag. Bij een
    ticketsessie of intake is dat de logmap van de run, en 'session' de sessie (het label, zoals a1r0)."""
    log = (folder / "lookup.jsonl") if folder else None
    TURN["nr"] = turn
    out = sys.stdout.buffer

    def send(msg: dict) -> None:
        out.write((json.dumps(msg, ensure_ascii=False) + "\n").encode("utf-8"))
        out.flush()

    for raw in sys.stdin.buffer:
        try:
            msg = json.loads(raw.decode("utf-8", "replace"))
        except ValueError:
            continue
        if not isinstance(msg, dict):
            continue
        method, mid, params = msg.get("method"), msg.get("id"), msg.get("params") or {}
        if mid is None:
            continue                                   # een melding (bijv. notifications/initialized): geen antwoord
        if method == "initialize":
            send({"jsonrpc": "2.0", "id": mid, "result": {
                "protocolVersion": params.get("protocolVersion") or "2025-06-18",
                "capabilities": {"tools": {}}, "serverInfo": {"name": "harness", "version": "1"}}})
        elif method == "ping":
            send({"jsonrpc": "2.0", "id": mid, "result": {}})
        elif method == "tools/list":
            send({"jsonrpc": "2.0", "id": mid, "result": {"tools": tools_for(level)}})
        elif method == "tools/call":
            name, args = params.get("name", ""), params.get("arguments") or {}
            began = time.perf_counter()
            try:
                text, error = call(level, project, epic, folder, name, args if isinstance(args, dict) else {}), False
            except (LookupError, TypeError, ValueError, SystemExit) as exc:
                text, error = f"Fout: {exc}", True
            except Exception as exc:                   # de sessie moet door kunnen, ook als een tool hapert
                text, error = f"Interne fout in {name}: {type(exc).__name__}: {exc}", True
            if log:
                try:
                    with log.open("a", encoding="utf-8") as handle:
                        handle.write(json.dumps({"time": stamp(), "beurt": turn, **({"sessie": session} if session else {}),
                                                 "tool": name, "args": args,
                                                 "chars": len(text), "ms": round((time.perf_counter() - began) * 1000),
                                                 "error": error, "tekst": text}, ensure_ascii=False) + "\n")
                except OSError:
                    pass
            send({"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": text}],
                                                          "isError": error}})
        else:
            send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"onbekend: {method}"}})
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Opzoektools voor een vraagsessie (MCP over stdio).")
    ap.add_argument("--level", choices=LEVELS, required=True)
    ap.add_argument("--project", default="")
    ap.add_argument("--epic", default="")
    ap.add_argument("--dir", default="", help="map van het gesprek (voor voorstellen en het toollog)")
    ap.add_argument("--turn", type=int, default=0, help="het nummer van de beurt (voor het toollog)")
    ap.add_argument("--session", default="", help="het label van de sessie van een run (voor het toollog)")
    ap.add_argument("--call", default="", help="één tool aanroepen en de tekst tonen (om te testen)")
    ap.add_argument("--args", default="{}", help="JSON met de argumenten voor --call")
    a = ap.parse_args()
    folder = Path(a.dir) if a.dir else None
    if a.call:
        sys.stdout.reconfigure(encoding="utf-8")
        print(call(a.level, a.project, a.epic, folder, a.call, json.loads(a.args)))
        return 0
    return serve(a.level, a.project, a.epic, folder, a.turn, a.session)


if __name__ == "__main__":
    raise SystemExit(main())
