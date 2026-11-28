"""Gedeelde hulpfuncties: projectprofielen, tickets, uitvoer inkorten, logboek."""
from __future__ import annotations

import csv
import datetime
import json
import re
from pathlib import Path

HARNESS = Path(__file__).resolve().parent
HOME = HARNESS.parent
RUNS = HOME / "runs"

DEFAULTS = {
    "workspace": "inplace",          # inplace | copy | worktree (copy en worktree alleen voor evals)
    "copy_ignore": [],
    "eval_workdir": "",              # vaste werkmap voor evals van een groot project (git-kopie); leeg = verse kopie per run
    "eval_clean": [],                # mappen die daar vóór elke run worden opgeschoond (git clean)
    "eval_wipe": [],                 # mappen buiten git die daar vóór elke run worden verwijderd (uitvoer van eerdere runs)
    "eval_before": [],               # stappen vóór elke run van een meting; zakt er een, dan stopt de meting
    "eval_invalid": [],              # patronen in de logs van een run die zeggen: de omgeving stoorde, run telt niet
    "eval_keep": [],                 # mappen uit de werkmap die na de controle bij de logs van de run bewaard worden
    "eval_after": [],               # stappen die na elke controle draaien, ook als die zakt (bijv. editor sluiten)
    "ask": True,                     # een ticketsessie mag vragen stellen aan de eigenaar; False = auto-modus
    "max_asks": 3,                   # hoogstens zoveel vragenrondes per run
    "run_workspace": "inplace",      # waar een ticketrun werkt: inplace (de projectmap) of worktree (eigen map en tak per ticket)
    "max_parallel": 1,               # hoeveel tickets tegelijk mogen lopen; meer dan 1 kan alleen met run_workspace worktree
    "planner": {"model": "opus", "effort": "high"},   # model dat epics en taken opstelt
    "plan_context": [],              # bestanden die de planner eerst leest (bijv. CLAUDE.md, docs/PROGRESS.md)
    # Vragen stellen (ask.py): het model dat de pagina voorstelt (de eigenaar kiest per vraag). Geen plafond en geen
    # tijdslimiet, het gesprek blijft interactief; wie toch een grens wil, zet budget_usd of timeout_s in het profiel.
    "ask": {"model": "sonnet", "effort": "medium", "budget_usd": None, "timeout_s": None},
    # Onderzoek per tag (research.py): model, plafond en tijdslimiet per sessie, hoeveel tags tegelijk, hoeveel tags
    # een voorstel hoogstens telt. Een profiel hoeft alleen te noemen wat afwijkt.
    "research": {"model": "opus", "effort": "high", "budget_usd": 5.0, "timeout_s": 3600, "parallel": 3,
                 "max_tags": 12},
    "commit_trailer": "",            # extra regel onder een commit van 'commit' (bijv. Co-Authored-By: ...)
    "models": ["opus", "fable", "sonnet", "haiku"],   # modellen waaruit je per ticket of per plan kunt kiezen
    "auto_commit": True,             # na een geslaagde poort legt de harness de wijzigingen van het ticket zelf vast
    "auto_next": False,              # na een geslaagd ticket pakt de harness het volgende ticket op dat aan de beurt is
    "auto_next_max": 10,             # hoogstens zoveel tickets achter elkaar in één keten
    "limit_wait_h": 6,               # gebruikslimiet op: zo lang wacht een run hoogstens op de reset, daarna stopt hij
    "gate_ignore": [],               # bestanden waar geen poortstap om geeft (bijv. docs/*); telt alleen bij een selectie
    "secrets_allow": [],             # paden (patronen) die de controle op geheimen overslaat; alleen voor vondsten die niet kloppen
    "notes": None,                   # notities per ticket die de harness in gedeelde documenten zet (zie notes.py)
    "pack": None,                    # contextpakket per ticket in de prompt van de sessie (zie pack.py); None = uit
    # De lijst van tickets in de prompt van een ticketsessie en de tools van lookup.py om meer op te halen (zie
    # lookup_config). Standaard voor elk project; het profiel kan alleen de lengte van de lijst kiezen.
    "lookup": {"chars": 4000},
    # De intake: verplicht voor tickets met 'intake: nodig' in de kop (zie run.intake). Model en effort van de sessie,
    # hoeveel intakes tegelijk lopen (ze lezen alleen), hoeveel rondes met de eigenaar er hoogstens zijn.
    "intake": {"model": "sonnet", "effort": "medium", "parallel": 3, "rounds": 3},
    "permission_mode": "acceptEdits",
    "allowed_tools": [],
    "builtin_tools": None,           # bijv. ["Read","Edit","Write","Glob","Grep","Bash"]; None = standaardset
    "strict_mcp": True,             # alleen MCP-servers uit mcp_config laden (kleine toolset)
    "mcp_config": None,
    "budget_usd": 3.0,               # plafond per sessie
    "session_timeout_s": 7200,
    "fix_rounds": 1,                 # herkansingen in dezelfde sessie na een gezakte poort
    "ladder": [
        {"model": "opus", "effort": "medium"},
        {"model": "opus", "effort": "high"},
    ],
    "route": [],                     # [{"labels": [...], "start": <trede>}]
    "protected": [],                 # bestaande bestanden die niet gewijzigd of verwijderd mogen worden
    "append_only": [],               # JSON-lijsten waar alleen items bij mogen: [{"file":..., "key":"name"}]
    "gate": [],                      # [{"name":..., "cmd":[...], "timeout_s":..., "trim":..., "select": {...}}]
    "gate_hint": "",
    "command_hint": "",              # extra regel voor dit project in het blok 'Commands in this run' (niet in de testset)
    "extra_prompt": "",
    "variants": {"basis": {}},
}

# Voorinstellingen voor het inkorten van uitvoer: welke regels blijven, hoeveel van het einde.
TRIM_PRESETS = {
    "unreal_build": {
        "keep": [r"\berror\b", r"\bLNK\d+", r"Result:", r"Unable to build", r"BUILD FAILED",
                 r"Total execution time"],
        "tail": 3, "max_lines": 40,
    },
    "tests": {"keep": [r"(?i)\b(fail|failed|error|traceback|assert\w*)\b"], "tail": 12, "max_lines": 50},
    "tail": {"keep": [], "tail": 40, "max_lines": 40},
}


def stamp() -> str:
    return datetime.datetime.now().strftime("%Y%m%d-%H%M%S")


def load_profile(name: str) -> dict:
    path = HOME / "projects" / f"{name}.json"
    if not path.exists():
        raise SystemExit(f"Geen projectprofiel gevonden: {path}")
    prof = {**DEFAULTS, **json.loads(path.read_text(encoding="utf-8"))}
    prof["name"] = name
    root = Path(prof["root"])
    prof["root"] = (root if root.is_absolute() else HOME / root).resolve()
    if not prof["root"].is_dir():
        raise SystemExit(f"Projectmap bestaat niet: {prof['root']}")
    return prof


def listval(text: str) -> list[str]:
    return [x.strip() for x in (text or "").split(",") if x.strip()]


def numbers(text: str) -> list[int]:
    return [int(x) for x in re.findall(r"\d+", text or "")]


def parse_ticket(path) -> dict:
    """Leest een ticket: kopregels tussen --- en secties onder '## '."""
    text = Path(path).read_text(encoding="utf-8")
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    meta, body = {}, text
    m = re.match(r"^\s*---\s*\n(.*?)\n---\s*\n(.*)$", text, re.S)
    if m:
        for line in m.group(1).splitlines():
            if ":" in line and not line.lstrip().startswith("#"):
                key, value = line.split(":", 1)
                meta[key.strip().lower()] = value.strip()
        body = m.group(2)
    sections, current = {}, None
    for line in body.splitlines():
        head = re.match(r"^##\s+(.*)$", line)
        if head:
            current = head.group(1).strip().lower()
            sections[current] = []
        elif current is not None:
            sections[current].append(line)
    sections = {k: "\n".join(v).strip() for k, v in sections.items()}
    return {
        "path": Path(path),
        "id": meta.get("id") or Path(path).stem,
        "meta": meta,
        "labels": [x.lower() for x in listval(meta.get("labels", ""))],
        "tags": listval(meta.get("tags", "")),                # onderwerpen met een dossier (zie knowledge.py)
        "allow": listval(meta.get("mag_wijzigen", "")),
        "epic": meta.get("epic", ""),
        "stage": (numbers(meta.get("stadium", "")) or [0])[0],   # stadium binnen de epic; 0 = geen
        "approved": numbers(meta.get("goedgekeurd", "")),      # alleen in een epic: stadia die de eigenaar goedkeurde
        "kind": meta.get("soort", ""),                       # code, config, data, docs, tests of gemengd
        "size": meta.get("omvang", ""),                        # klein, middel of groot
        "after": listval(meta.get("na", "")),                  # tickets die eerst af moeten zijn
        "model": meta.get("model", "").strip(),                # ander model dan het profiel voor dit ticket; leeg = profiel
        "checks": listval(meta.get("controles", "")),          # controles die bij dit ticket horen (selectie in de poort)
        "files": touched_files(sections.get("geraakte bestanden", "")),
        "sections": sections,
        "body": body.strip(),
    }


def touched_files(text: str) -> list[str]:
    """De paden uit de sectie 'Geraakte bestanden': alles tussen backticks dat op een pad lijkt."""
    found = []
    for item in re.findall(r"`([^`]+)`", text or ""):
        item = item.strip().replace("\\", "/")
        if item.startswith(".") or " " in item or item in found:
            continue                                        # een losse extensie (`.h`) of een zin is geen pad
        if "/" in item or re.search(r"\.\w{1,8}$", item):
            found.append(item)
    return found


def open_questions(ticket: dict) -> list[str]:
    empty = {"-", "geen", "geen.", "- geen", "n.v.t.", "- n.v.t."}
    lines = ticket["sections"].get("open vragen", "").splitlines()
    return [l.strip() for l in lines if l.strip() and l.strip().lower() not in empty]


INTAKE_DUE, INTAKE_DONE = "nodig", "gedaan"            # de waarden van 'intake:' in de kop van een ticket


def intake_due(ticket: dict) -> bool:
    """Of dit ticket nog een intakeronde moet hebben. Alleen tickets met 'intake: nodig' (het sjabloon en de planner
    zetten dat bij een nieuw ticket); tickets van vóór de verplichte intake hebben de regel niet en blijven vrij."""
    return ticket["meta"].get("intake", "").strip().lower() == INTAKE_DUE


def intake_config(profile: dict) -> dict:
    """'intake' uit het profiel, aangevuld met de standaard; een profiel hoeft alleen te noemen wat afwijkt."""
    raw = profile.get("intake")
    cfg = {**DEFAULTS["intake"], **(raw if isinstance(raw, dict) else {})}
    try:
        cfg["parallel"], cfg["rounds"] = max(1, int(cfg["parallel"])), max(1, int(cfg["rounds"]))
    except (TypeError, ValueError):
        cfg["parallel"], cfg["rounds"] = DEFAULTS["intake"]["parallel"], DEFAULTS["intake"]["rounds"]
    return cfg


def lookup_config(profile: dict) -> dict:
    """'lookup' uit het profiel: de lijst van tickets in de prompt van een ticketsessie en de tools van lookup.py.
    Dat is standaard voor elk project, ook als een ouder profiel 'lookup' uit had staan (false of null): die waarde
    telt niet meer. chars: zoveel tekens mag de lijst hoogstens zijn; is hij langer, dan staan alleen de tickets van
    de eigen epic er helemaal in en de andere epics op één regel."""
    raw = profile.get("lookup")
    raw = raw if isinstance(raw, dict) else {}
    try:
        chars = max(500, int(raw.get("chars", 4000)))
    except (TypeError, ValueError):
        chars = 4000
    return {"chars": chars}


def ticket_problems(ticket: dict) -> list[str]:
    """Waarom een ticket nog niet uitgevoerd mag worden (leeg = klaar)."""
    problems = []
    if ticket["meta"].get("status", "").lower() != "klaar":
        problems.append("status is niet 'klaar'")
    if intake_due(ticket):
        problems.append("de intake is nog niet gedaan")
    for needed in ("doel", "acceptatie"):
        if not ticket["sections"].get(needed):
            problems.append(f"sectie '{needed}' is leeg")
    if open_questions(ticket):
        problems.append("er staan nog open vragen in")
    return problems


def trim(text: str, spec) -> str:
    """Houdt alleen de regels over die ertoe doen; de volledige tekst staat in het logbestand."""
    if not spec:
        spec = "tail"
    if isinstance(spec, str):
        spec = TRIM_PRESETS.get(spec, TRIM_PRESETS["tail"])
    lines = text.splitlines()
    keep = spec.get("keep", [])
    tail = spec.get("tail", 0)
    limit = spec.get("max_lines", 40)
    wanted = [i for i, line in enumerate(lines) if any(re.search(p, line) for p in keep)]
    wanted += list(range(max(0, len(lines) - tail), len(lines)))
    seen, out = set(), []
    for i in sorted(set(wanted)):
        line = lines[i].rstrip()
        if not line.strip() or line in seen:
            continue
        seen.add(line)
        out.append(line[:300])
    if len(out) > limit:
        out = out[:limit] + [f"... ({len(out) - limit} regels meer in het logbestand)"]
    return "\n".join(out)


def ledger(filename: str, columns: list[str], row: dict) -> None:
    """Voegt een regel toe aan een CSV-logboek in runs/."""
    RUNS.mkdir(parents=True, exist_ok=True)
    path = RUNS / filename
    new = not path.exists()
    with path.open("a", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="ignore")
        if new:
            writer.writeheader()
        writer.writerow({c: row.get(c, "") for c in columns})


def read_ledger(filename: str) -> list[dict]:
    path = RUNS / filename
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))
