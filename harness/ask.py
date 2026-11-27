"""Vragen stellen: een gesprek met een sessie die alleen leest, over de harness, een project, één epic of één ticket.

Vier niveaus:
  harness  hoe werkt iets in de harness, welke opdracht of instelling, hoe pak ik iets aan.
  project  over de blauwdruk, de epics, de tickets en de runs van één project.
  epic     over één epic: komt een onderwerp aan bod, bestaat er al een ticket voor; en tickets laten voorstellen.
  ticket   over één ticket: wat het vraagt, wat een run deed, waarom de poort zakte, wat er wijzigde. Zo'n gesprek
           begint op de pagina (het vraagteken bij een ticket); de sessie gebruikt de tools van het project.

De sessie krijgt vooraf alleen wie ze is en de vraag, niet de inhoud van het project. Wat ze nodig heeft haalt ze
op met de tools van lookup.py (een MCP-server die de harness per beurt start), zoals project_overview,
list_tickets, get_epic of run_log. Zo blijft haar context klein. In de projectmap (op niveau harness: de map van de
harness) mag ze verder lezen met Read, Glob en Grep; wijzigen kan ze niet.

Een gesprek staat in runs/<project>/_vragen/<id>/ (niveau harness: runs/_vragen/<id>/): gesprek.json met de
beurten, per beurt de logs van de sessie (vraagN.*), lookup.jsonl met elke toolaanroep, en op niveau epic
voorstellen.json. Een vervolgvraag zet dezelfde sessie voort (--resume), dus ze weet wat ze al opzocht.

Een voorstel voor een ticket (propose_ticket) is nog geen ticket. Pas als de eigenaar het aanmaakt (de knop op de
pagina, of 'ask --ticket P-1') schrijft de harness het ticket, met status concept, bij de epic.
"""
from __future__ import annotations

import datetime
import json
import os
import re
import sys
from pathlib import Path

import lookup
import work
from common import DEFAULTS, HARNESS, HOME, RUNS, ledger, load_profile, stamp
from run import RUN_COLUMNS, call_claude, structured, usage_of

LEVELS = ("harness", "project", "epic", "ticket")
STATE = "gesprek.json"
TOOLS = ["Read", "Glob", "Grep"]
SERVER = "harness"                       # de naam van de MCP-server: de tools heten mcp__harness__<naam>
SCHEMA = {"type": "object", "properties": {"antwoord": {"type": "string"}}, "required": ["antwoord"]}
START_S = 90                             # zo lang telt een gesprek als bezig voordat het proces zich heeft gemeld
# Het logboek van alle vragen, om later van te leren (welke vragen, welke antwoorden, wat er werd opgezocht, wat het
# kostte, welke voorstellen tickets werden). Eén JSON-regel per beurt of per aangemaakt ticket; alleen erbij, nooit
# herschreven. De volledige uitkomst van elke tool staat in lookup.jsonl van het gesprek, de hele sessie in
# vraagN.stream.jsonl.
LOG = RUNS / "vragen.jsonl"


def record(entry: dict) -> None:
    """Zet één regel in het logboek van de vragen. Een fout bij schrijven mag een antwoord niet tegenhouden."""
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"time": stamp(), **entry}, ensure_ascii=False) + "\n")
    except OSError as exc:
        print(f"Het logboek {LOG} kon niet worden bijgewerkt: {exc}")


def tool_calls(folder: Path, nr: int) -> list[dict]:
    """De aanroepen van de tools van lookup.py in beurt nr, zonder hun uitkomst (die staat in lookup.jsonl)."""
    found = []
    try:
        lines = (folder / "lookup.jsonl").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return found
    for line in lines:
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict) and item.get("beurt") == nr:
            found.append({k: item.get(k) for k in ("tool", "args", "chars", "ms", "error")})
    return found


def turn_entry(folder: Path, state: dict, turn: dict) -> dict:
    """Wat het logboek over één beurt bewaart."""
    nr = int(turn.get("nr") or 0)
    calls = tool_calls(folder, nr)
    made = [p["id"] for p in proposals(folder) if p.get("beurt") == nr]
    return {"soort": "beurt", "gesprek": state.get("id") or folder.name, "niveau": state.get("niveau"),
            "project": state.get("project") or "", "epic": state.get("epic") or "",
            "ticket": state.get("ticket") or "", "nr": nr,
            "vraag": turn.get("vraag", ""), "antwoord": turn.get("antwoord", ""), "fout": turn.get("fout", ""),
            "model": turn.get("model", ""), "effort": turn.get("effort", ""), "kosten": turn.get("kosten", 0),
            "seconden": turn.get("seconden", 0), "sessie": state.get("session", ""),
            "opgezocht": looked_up(folder, nr), "tools": calls, "voorstellen": made,
            "map": folder.relative_to(HOME).as_posix() if folder.is_relative_to(HOME) else str(folder)}


# --- waar een gesprek staat ------------------------------------------------------------------------------------

def base_dir(project: str = "") -> Path:
    return RUNS / project / "_vragen" if project else RUNS / "_vragen"


def level_of(project: str, epic: str, ticket: str = "") -> str:
    return "ticket" if ticket else "epic" if epic else "project" if project else "harness"


def load(folder: Path) -> dict:
    try:
        data = json.loads((folder / STATE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save(folder: Path, state: dict) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    temp = folder / (STATE + ".tmp")
    temp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    for attempt in range(20):                     # Windows weigert soms een vervanging terwijl de pagina leest
        try:
            temp.replace(folder / STATE)
            return
        except PermissionError:
            if attempt == 19:
                raise
            import time
            time.sleep(0.1)


def busy(state: dict) -> bool:
    """Is er een beurt bezig? Ja als het proces dat haar beantwoordt nog leeft, of net gestart wordt."""
    if not state.get("bezig"):
        return False
    pid = state.get("pid")
    if pid:
        return work.alive(int(pid))
    try:
        since = datetime.datetime.strptime(state.get("sinds", ""), "%Y%m%d-%H%M%S")
    except ValueError:
        return False
    return (datetime.datetime.now() - since).total_seconds() < START_S


def conversations(project: str = "", epic: str = "", ticket: str = "") -> list[tuple[Path, dict]]:
    """De gesprekken op dit niveau, nieuwste eerst. Met 'ticket': de gesprekken over dat ene ticket."""
    base, level, found = base_dir(project), level_of(project, epic, ticket), []
    for folder in sorted((d for d in base.glob("[0-9]*") if d.is_dir()), reverse=True) if base.is_dir() else []:
        state = load(folder)
        same = (state.get("ticket") or "") == ticket if ticket else (state.get("epic") or "") == (epic or "")
        if state.get("niveau") == level and same:
            found.append((folder, state))
    return found


def find(project: str, conv: str) -> Path | None:
    if not re.fullmatch(r"\d{8}-\d{6}(-\w+)?", conv or ""):
        return None
    folder = base_dir(project) / conv
    return folder if (folder / STATE).is_file() else None


def new_conversation(project: str, epic: str, question: str, ticket: str = "") -> tuple[Path, dict]:
    """Maakt een gesprek met de eerste vraag als beurt die nog beantwoord moet worden."""
    base = base_dir(project)
    base.mkdir(parents=True, exist_ok=True)
    for _ in range(50):
        name = f"{stamp()}-{os.urandom(2).hex()}"
        try:
            (base / name).mkdir()
            break
        except FileExistsError:
            continue
    folder = base / name
    state = {"id": name, "niveau": level_of(project, epic, ticket), "project": project, "epic": epic,
             "ticket": ticket, "begin": stamp(),
             "session": "", "billed": 0.0, "total": 0.0, "bezig": False, "beurten": []}
    add_turn(folder, state, question)
    return folder, state


def add_turn(folder: Path, state: dict, question: str) -> None:
    """Zet een vraag klaar als nieuwe beurt; het proces dat haar beantwoordt pakt de laatste open beurt."""
    state["beurten"].append({"nr": len(state["beurten"]) + 1, "vraag": question.strip(), "tijd": stamp(),
                             "antwoord": "", "fout": ""})
    state.update(bezig=True, sinds=stamp(), pid=None)
    save(folder, state)


def looked_up(folder: Path, nr: int) -> list[str]:
    """Wat de sessie in beurt nr opzocht, zoals 'get_epic E-002' of 'Read inventory.py' (ook terwijl ze bezig is)."""
    found = []
    try:
        lines = (folder / f"vraag{nr}.stream.jsonl").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return found
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict) or event.get("type") != "assistant":
            continue
        for block in (event.get("message") or {}).get("content") or []:
            if isinstance(block, dict) and block.get("type") == "tool_use" and block.get("name") != "StructuredOutput":
                name =str(block.get("name") or "").removeprefix(f"mcp__{SERVER}__")
                data = block.get("input") if isinstance(block.get("input"), dict) else {}
                words = [str(v) for k, v in data.items() if k not in ("doel", "acceptatie", "geraakte_bestanden",
                                                                       "buiten_scope", "na") and str(v).strip()]
                brief = " ".join(" ".join(words).split())
                brief = brief.replace(str(HOME), "").replace(HOME.as_posix(), "")
                found.append(f"{name} {brief[:80]}".strip())
    return found


def open_turn(state: dict) -> dict | None:
    last = (state.get("beurten") or [None])[-1]
    return last if last and not last.get("antwoord") and not last.get("fout") else None


# --- de sessie -------------------------------------------------------------------------------------------------

def settings(profile: dict | None) -> dict:
    return {**DEFAULTS["ask"], **((profile or {}).get("ask") or {})}


def session_profile(level: str, project: str, folder: Path, epic: str, turn: int = 0) -> tuple[dict, dict]:
    """Het profiel waarmee call_claude de sessie start: dat van het project (of de standaard op niveau harness),
    met alleen de lees-tools en de MCP-server van lookup.py. Een vraag heeft geen plafond en geen tijdslimiet:
    het gesprek blijft interactief (alleen als 'ask' in het profiel budget_usd of timeout_s noemt, gelden die)."""
    if level == "harness":
        profile = {**DEFAULTS, "name": "_vragen", "root": HOME.resolve()}
    else:
        profile = load_profile(project)
    conf = settings(profile)
    config = folder / "lookup.mcp.json"
    config.write_text(json.dumps({"mcpServers": {SERVER: {
        "type": "stdio", "command": sys.executable,
        "args": [str(HARNESS / "lookup.py"), "--level", level, "--project", project, "--epic", epic,
                 "--dir", str(folder), "--turn", str(turn)]}}}), encoding="utf-8")
    return {**profile, "mcp_config": str(config), "strict_mcp": True, "allowed_tools": [], "builtin_tools": None,
            "budget_usd": float(conf["budget_usd"]) if conf.get("budget_usd") else None,
            "session_timeout_s": int(conf["timeout_s"]) if conf.get("timeout_s") else None,
            "permission_mode": "default"}, conf


COMMON = (
    "You answer questions from the owner of this harness, who asks them on the harness's own page. You only look "
    "things up: you never change files, start work or run commands.\n\n"
    "{level}\n\n"
    "How to find things: the tools of the server `harness` (mcp__harness__*) fetch exactly what you need. On "
    "purpose you get nothing in advance. Start with the smallest tool that can answer (an overview, a list or a "
    "search), then open only the items that matter; do not open everything to be sure. Long texts come in parts: "
    "ask for the next part only if you need it. {files}\n\n"
    "Answer in Dutch, plainly and briefly; the owner is not necessarily a programmer. Name what your answer rests "
    "on (ticket and epic ids such as T-012 or E-002, README sections by their heading, never by number, files), "
    "so the owner can check it. If you could not find something, say what you looked at. If something does not exist (yet), say so instead of "
    "guessing. Put your whole answer in `antwoord` (Markdown: short paragraphs, lists, `code`)."
)
HARNESS_LEVEL = (
    "The questions are about the harness itself: how a feature works, which command, page or profile setting to "
    "use, how to approach something with it. The README is its manual (docs_sections, docs_read, docs_search); "
    "harness_overview lists the commands, modules and projects.")
HARNESS_FILES = ("Your working folder is the harness folder: Read, Glob and Grep show its code in harness/ and the "
                 "profiles in projects/. Where the README and the code disagree, the code is what happens; say so.")
PROJECT_LEVEL = (
    "The questions are about project `{name}`{about}: its blueprint, epics, tickets, what was built, what failed "
    "and why. project_overview is the place to start. The README tools (docs_*) explain the harness itself, for "
    "questions about how to do something with it.")
PROJECT_FILES = ("Your working folder is the project folder: Read, Glob and Grep show the code as it is now, when "
                 "a question needs it. Tickets, epics and run logs are only reachable through the tools.")
EPIC_LEVEL = (
    "\n\nThis conversation is about epic {epic} ({title}). Start with get_epic. When the owner asks whether "
    "something will be done by this epic, check its goal, stages and tickets, and search the whole project before "
    "you answer yes or no; if another epic or ticket covers it, name it.\n\n"
    "The owner may ask you to create tickets. Use propose_ticket, one call per ticket, after checking that no "
    "ticket covers it yet. Write a proposal the way the planner would: one clear goal; acceptance that can be "
    "checked by a test or check; the files, classes and existing tests involved; what is out of scope; the stage "
    "it belongs to and which tickets must be done first. Keep a ticket small enough for one session. Do not "
    "propose tickets the owner did not ask for; suggest them in your answer instead. A proposal is not a ticket: "
    "tell the owner they can create it on the page.")


TICKET_LEVEL = (
    "\n\nThis conversation is about ticket {ticket} ({title}){epic}. Start with get_ticket for it. For what a run "
    "did, why it failed or what the gate said, use ticket_runs and run_log (part 'poort' for the gate output, part "
    "'verloop' for what the session did, part 'bestand' with file 'diff.patch' for what it changed). Answer about "
    "this ticket unless the owner asks wider. You cannot create tickets here; if one is needed, say so and point "
    "to the question mark of the epic.")


def first_prompt(level: str, project: str, epic: str, profile: dict, ticket: str = "") -> str:
    if level == "harness":
        text, files = HARNESS_LEVEL, HARNESS_FILES
    else:
        about = f" ({str(profile.get('description'))[:300]})" if profile.get("description") else ""
        text, files = PROJECT_LEVEL.format(name=project, about=about), PROJECT_FILES
        if level == "epic":
            found = next((e for e in work.epics(project) if e["id"] == epic), None)
            text += EPIC_LEVEL.format(epic=epic, title=(found or {}).get("meta", {}).get("titel", "?"))
        if level == "ticket":
            found = next((t for t in work.tickets(project) if t["id"] == ticket), None)
            text += TICKET_LEVEL.format(ticket=ticket, title=(found or {}).get("meta", {}).get("titel", "?"),
                                        epic=f", part of epic {epic}" if epic else "")
    return COMMON.format(level=text, files=files)


def answer(project: str, conv: str, model: str = "", effort: str = "", dry: bool = False) -> int:
    """Beantwoordt de laatste open beurt van een gesprek."""
    folder = find(project, conv)
    if not folder:
        print(f"Gesprek {conv} bestaat niet.")
        return 1
    state = load(folder)
    turn = open_turn(state)
    if not turn:
        print("Dit gesprek heeft geen vraag die nog beantwoord moet worden.")
        return 1
    if state.get("pid") and state["pid"] != os.getpid() and busy(state):
        print("Aan dit gesprek wordt al gewerkt.")
        return 1
    state.update(bezig=True, pid=os.getpid())
    save(folder, state)
    level, epic = state.get("niveau") or level_of(project, ""), state.get("epic") or ""
    ticket = state.get("ticket") or ""
    try:
        # Een gesprek over één ticket gebruikt de tools van het project; alleen de opdracht aan de sessie verschilt.
        profile, conf = session_profile("project" if level == "ticket" else level, project, folder, epic,
                                        int(turn["nr"]))
        prompt = (first_prompt(level, project, epic, profile, ticket) + "\n\nThe owner asks:\n\n" if not state["session"]
                  else "The owner asks a follow-up question:\n\n") + turn["vraag"]
        # Wat de eigenaar voor deze vraag koos; anders wat het gesprek al gebruikte; anders de standaard.
        model = model or state.get("model") or conf["model"]
        effort = effort or state.get("effort") or conf["effort"]
        tag = f"vraag{turn['nr']}"
        cwd = HOME if level == "harness" else Path(profile["root"])
        print(f"Vraag {turn['nr']} ({level}{' ' + epic if epic else ''}), model {model}/{effort}.\nLogmap: {folder}",
              flush=True)
        res = call_claude(prompt, cwd, profile, folder, tag, model, effort, SCHEMA, resume=state["session"] or None,
                          tools=TOOLS, allow=TOOLS + [f"mcp__{SERVER}"], dry=dry)
    except (Exception, SystemExit) as exc:
        state = load(folder)
        state["beurten"][-1]["fout"] = f"De vraag kon niet gesteld worden: {exc}"
        state.update(bezig=False, pid=None)
        save(folder, state)
        if not dry:
            record(turn_entry(folder, state, state["beurten"][-1]))
        print(state["beurten"][-1]["fout"])
        return 1
    if dry:
        state = load(folder)
        state.update(bezig=False, pid=None)
        state["beurten"].pop()
        if state["beurten"]:
            save(folder, state)
        else:
            import shutil
            shutil.rmtree(folder, ignore_errors=True)  # een droogloop laat geen leeg gesprek achter
        print(f"\n--- prompt ---\n{prompt}")
        return 0
    out, use = structured(res), usage_of(res)
    state = load(folder)                                   # de pagina kan intussen niets gewijzigd hebben, maar toch
    if state["session"] and use["session"] == state["session"]:
        whole = use["cost_usd"]
        use["cost_usd"] = round(max(whole - float(state.get("billed") or 0), 0.0), 4)
        state["billed"] = whole
    else:
        state["billed"] = use["cost_usd"]
    state["session"] = use["session"] or state["session"]
    state["total"] = round(float(state.get("total") or 0) + use["cost_usd"], 4)
    turn = state["beurten"][-1]
    text = str(out.get("antwoord") or "").strip()
    if res.get("is_error") or not text:
        reason = str(res.get("result") or out.get("summary") or res.get("subtype") or "geen antwoord")[:600]
        if res.get("limit"):
            reason = "De gebruikslimiet van het abonnement is bereikt. Stel de vraag later opnieuw."
        turn["fout"] = f"Geen antwoord: {reason}"
    turn.update(antwoord=text, model=model, effort=effort, kosten=use["cost_usd"], seconden=use["seconds"], tag=tag)
    state.update(bezig=False, pid=None, model=model, effort=effort)
    save(folder, state)
    record({**turn_entry(folder, state, turn), "sessie_beurten": use["turns"]})
    if level != "harness":
        ledger("tickets.csv", RUN_COLUMNS, {"time": stamp(), "project": project, "ticket": "vragen", "attempt": 0,
                                            "round": turn["nr"], "model": model, "effort": effort,
                                            "agent_status": "vraag", **use})
    print(f"  sessie: {use['turns']} beurten, ${use['cost_usd']}, {use['seconds']} s")
    print(text or turn["fout"])
    return 0 if text else 1


def ask(project: str, epic: str, question: str, conv: str = "", model: str = "", effort: str = "",
        dry: bool = False, ticket: str = "") -> int:
    """Een nieuwe vraag: in een bestaand gesprek (conv) of als begin van een nieuw."""
    if conv:
        folder = find(project, conv)
        if not folder:
            print(f"Gesprek {conv} bestaat niet.")
            return 1
        state = load(folder)
        if busy(state):
            print("Aan dit gesprek wordt nog gewerkt; wacht op het antwoord.")
            return 1
        add_turn(folder, state, question)
    else:
        folder, state = new_conversation(project, epic, question, ticket)
    return answer(project, folder.name, model, effort, dry)


def status(project: str, epic: str) -> int:
    found = conversations(project, epic)
    if not found:
        print("Nog geen gesprekken op dit niveau.")
        return 0
    for folder, state in found[:20]:
        turns = state.get("beurten") or []
        first = " ".join((turns[0]["vraag"] if turns else "").split())[:80]
        print(f"{folder.name}  {len(turns)} vragen, ${float(state.get('total') or 0):.2f}"
              f"{'  (bezig)' if busy(state) else ''}  {first}")
    return 0


# --- een voorstel wordt een ticket -----------------------------------------------------------------------------

def proposals(folder: Path) -> list[dict]:
    try:
        data = json.loads((folder / lookup.PROPOSALS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [p for p in data if isinstance(p, dict) and p.get("id")] if isinstance(data, list) else []


def make_ticket(project: str, conv: str, pid: str) -> tuple[str, str]:
    """Schrijft het ticket van een voorstel (status concept, bij de epic). Geeft (foutmelding, ticket-id) terug."""
    folder = find(project, conv)
    if not folder:
        return "Dit gesprek bestaat niet.", ""
    found = proposals(folder)
    item = next((p for p in found if p["id"] == pid), None)
    if not item:
        return f"Voorstel {pid} bestaat niet in dit gesprek.", ""
    if item.get("ticket"):
        return f"Van voorstel {pid} is al ticket {item['ticket']} gemaakt.", item["ticket"]
    epic = next((e for e in work.epics(project) if e["id"] == item.get("epic")), None)
    if not epic:
        return f"Epic {item.get('epic')} bestaat niet meer.", ""
    made = {p["id"]: p.get("ticket") for p in found if p.get("ticket")}
    after = []
    for ref in item.get("na") or []:
        if re.fullmatch(r"P-\d+", ref):
            if not made.get(ref):
                return f"Maak eerst voorstel {ref}: dit voorstel moet daarna komen.", ""
            ref = made[ref]
        after.append(ref)
    folder_t = HOME / "tickets" / project
    template = (HOME / "tickets" / "TEMPLATE.md").read_text(encoding="utf-8")
    head = {"titel": item["titel"], "epic": epic["id"], "stadium": str(item.get("stadium") or ""),
            "na": ", ".join(after), "soort": item.get("soort", ""), "omvang": item.get("omvang", ""),
            "status": "concept"}
    bodies = {"Doel": item.get("doel", ""), "Acceptatie": item.get("acceptatie", ""),
              "Geraakte bestanden": item.get("geraakte_bestanden", ""), "Buiten scope": item.get("buiten_scope", "")}
    for _ in range(20):
        taken = [x.upper() for t in work.tickets(project) for x in (t["id"], t["path"].stem)]
        tid = work.next_id("T", taken)
        text = re.sub(r"(?m)^id:.*$", f"id: {tid}", template, count=1)
        for key, value in head.items():
            text, hits = re.subn(rf"(?m)^{key}:.*$", lambda m, k=key, v=value: f"{k}: {v}".rstrip(), text, count=1)
            if not hits:
                return f"Het sjabloon tickets/TEMPLATE.md heeft geen regel '{key}:'.", ""
        for name, body in bodies.items():
            body = "\n".join(str(body).splitlines()).strip()
            if not body:
                continue
            text, hits = re.subn(rf"(?ms)^(## {re.escape(name)}[ \t]*\n(?:<!--.*?-->[ \t]*\n)?)",
                                 lambda m, b=body: m.group(1) + b + "\n", text, count=1)
            if not hits:
                text = text.rstrip("\n") + f"\n\n## {name}\n{body}\n"
        text = text.rstrip("\n") + f"\n\n<!-- Voorgesteld in gesprek {conv} ({item['id']}) en aangemaakt door de eigenaar. -->\n"
        folder_t.mkdir(parents=True, exist_ok=True)
        try:
            with (folder_t / f"{tid}.md").open("x", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
        except FileExistsError:
            continue
        break
    else:
        return "Er is geen vrij nummer gevonden; probeer het opnieuw.", ""
    # De epic noemt zijn taken; het nieuwe ticket komt erbij, zoals de planner het zou schrijven.
    try:
        with epic["path"].open(encoding="utf-8", newline="") as handle:
            etext = handle.read()
        nl = "\r\n" if "\r\n" in etext else "\n"
        etext = work.set_section(etext.replace("\r\n", "\n"), "Taken", f"- {tid}: {item['titel']}", append=True)
        with epic["path"].open("w", encoding="utf-8", newline="") as handle:
            handle.write(etext.replace("\n", nl))
    except OSError:
        pass                                               # het ticket staat er; de lijst in de epic is een extra
    item["ticket"] = tid
    state = load(folder)
    record({"soort": "ticket", "gesprek": conv, "niveau": "epic", "project": project, "epic": epic["id"],
            "voorstel": item["id"], "ticket": tid, "titel": item["titel"], "beurt": item.get("beurt", 0),
            "voorgesteld": item.get("time", ""), "map": folder.relative_to(HOME).as_posix()
            if folder.is_relative_to(HOME) else str(folder), "aantal_beurten": len(state.get("beurten") or [])})
    temp = folder / (lookup.PROPOSALS + ".tmp")
    temp.write_text(json.dumps(found, ensure_ascii=False, indent=1), encoding="utf-8")
    temp.replace(folder / lookup.PROPOSALS)
    return "", tid
