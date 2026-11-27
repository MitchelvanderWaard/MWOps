"""Notities per ticket: wat een sessie besloot en bereikte, en hoe dat in de gedeelde documenten komt.

Een ticketsessie schrijft niet zelf in de gedeelde documenten van het project (bijv. docs/DECISIONS.md en
docs/PROGRESS.md). Twee sessies tegelijk nemen daar hetzelfde beslissingsnummer of schrijven over elkaars tekst
heen, en een bestand dat elk ticket raakt, maakt dat geen twee tickets naast elkaar kunnen. De sessie schrijft
daarom één eigen bestand per ticket. Na een geslaagde poort zet de harness de inhoud daarvan in de documenten,
terwijl hij het project vasthoudt, en deelt hij op dat moment de nummers van de beslissingen uit. Dat kost geen
sessie en geen tokens.

Profiel:
    "notes": {
        "file": "docs/notes/{ticket}.md",
        "decisions": {"file": "docs/DECISIONS.md", "columns": ["Decision", "By", "Why"]},
        "progress": {"file": "docs/PROGRESS.md", "heading": "## Ticket notes", "entry": "### {ticket}, {date}"}
    }
'decisions' en 'progress' mogen ook alleen een pad zijn, en een van de twee mag ontbreken. Zonder 'columns' komen
de kolommen uit de laatste genummerde tabel van het beslissingenbestand.

Twee dingen bij 'decisions' zijn er voor een beslissingenbestand dat te groot is om in één keer te lezen. Beide
staan uit als ze ontbreken; dan gaat alles zoals hierboven.
    "index": "docs/DECISIONS_INDEX.md"   een index die de harness zelf maakt en bijhoudt: één regel per beslissing
                                         (nummer, ticket, eerste woorden), per kop van het bestand, met een merk
                                         waar een rij in eigen woorden zegt dat zij een andere vervangt, verbetert
                                         of tegenspreekt. Geen sessie schrijft erin. 'hook' (getal) is de lengte
                                         van de eerste woorden. Bovenaan staat een inhoudsopgave met de regel waar
                                         elk deel begint.
    "topics": {"login": ["login*", "password"]}   bij een index: onderwerpen. Een beslissing waarin (of in wier kop)
                                         een van de woorden staat, krijgt in de index het merk ~boss achteraan,
                                         en bovenaan de index staan de onderwerpen met hun woorden en aantallen.
                                         Een * achter een woord: ook als begin van een langer woord.
    "section": true                      nieuwe rijen komen onder een eigen kop met een eigen tabel, in plaats van
                                         onder de laatste genummerde rij (en dus onder de kop die daar toevallig
                                         staat). true geeft de koppen van SECTIONS; een tekst of een lijst van
                                         teksten geeft eigen koppen, met {date}, {epic}, {stage}, {ticket}, {title}
                                         en {name} (de naam bij de opdracht 'notes'). De eerste kop waarvan alles
                                         is in te vullen, geldt. Rijen van dezelfde groep komen onder dezelfde kop.

Het notitiebestand heeft twee delen: '## Decisions' (een tabel zonder nummerkolom, of het woord None) en
'## Progress' (vrije tekst). Zonder dat bestand is een run niet geslaagd. Na het verwerken staat het als
ticket_notes.md in de logmap van de run en is het uit de projectmap weg.

Een sessie die buiten de harness in de projectmap werkt, gebruikt dezelfde weg: zij schrijft
docs/notes/<naam>.md en roept 'harness.py notes --project <project> <naam>' aan (fold_named). Eén proces tegelijk
verwerkt notities van een project (_turn), ook terwijl er een run loopt. Met de naam 'index' maakt die opdracht
alleen de index opnieuw (reindex), bijvoorbeeld nadat iemand het beslissingenbestand met de hand heeft bewerkt.
"""
from __future__ import annotations

import contextlib
import datetime
import os
import re
import time
from pathlib import Path

import work
from common import RUNS, stamp

REMINDERS = 2                                         # zo vaak herinnert de harness een sessie vóór de poort
NOTHING = {"none", "geen", "-", "n/a", "nvt", "n.v.t", "nothing", "no decisions"}
ROW = re.compile(r"^\|\s*(\d+)\s*\|")                  # een genummerde rij in het beslissingenbestand
SEPARATOR = re.compile(r"\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?")
BOM = b"\xef\xbb\xbf"
HOOK = 90                                             # zoveel tekens van een beslissing staan in de index
INDEX_NAME = "index"                                  # 'notes <project> index': alleen de index opnieuw maken
HEADING_WORD = "heading:"                             # een woord van een onderwerp dat op de kop past, niet op de rij
# De koppen voor nieuwe rijen bij "section": true. De eerste waarvan alle velden een waarde hebben, geldt.
SECTIONS = ["## {date} — {epic}, stage {stage} (tickets)", "## {date} — {epic} (tickets)",
            "## {date} — {name} (session notes)", "## {date} — Tickets"]
TICKET = r"[A-Z]{1,5}-\d{1,6}"                        # een ticket-id zoals het voor of achter een beslissing staat
REF = re.compile(r"(?:\b(decisions?)\s+#?|#)(\d+)\b", re.I)   # een andere beslissing, bij nummer genoemd
# Woorden waarmee een rij zegt wat zij met een andere beslissing doet: (hoe het er staat, wat deze rij doet, wat
# dat voor de andere rij betekent, het woord in de lijdende vorm: 'replaced by decision 12' in de oude rij zelf).
LINKS = [(r"\breplaces?\b", "replaces", "replaced by", "replaced"),
         (r"\bsupersedes?\b", "supersedes", "superseded by", "superseded"),
         (r"\boverrules?\b|\boverrides?\b", "overrules", "overruled by", "overruled|overridden"),
         (r"\bcorrects\b|\bcorrections?\s+(?:to|of|on)\b", "corrects", "corrected by", "corrected"),
         (r"\bcontradicts?\b", "contradicts", "contradicted by", "contradicted"),
         (r"\bnarrows\b", "narrows", "narrowed by", "narrowed"),
         (r"\bsoftens\b", "softens", "softened by", "softened"),
         (r"\bwithdraws\b|\brevokes\b|\breverses\b|\bundoes\b", "withdraws", "withdrawn by",
          "withdrawn|revoked|reversed|undone"),
         (r"(?:^|(?<=[.;!?]\s))Changes\b", "changes", "changed by", "changed")]
LINKS = [(re.compile(how, 0 if "Changes" in how else re.I), does, done, re.compile(
    rf"\b(?:{passive})\s+by\s+(?=(?:decisions?\s+#?|#)\d)", re.I)) for how, does, done, passive in LINKS]
CONTRADICTS = 4                                       # de plaats van 'contradicts' in LINKS
DENIED = re.compile(r"\b(?:not|never|no longer|nothing)\b|n't\b", re.I)
CLAUSE_END = re.compile(r";|[.!?](?=\s|$)|\bbut\b|\bexcept\b|\bthe rest\b", re.I)
NOT_AS = re.compile(r"\bnot\b(?:[^.;]|\.(?!\s)){0,160}?\bas\s+(?:decision\s+#?|#)(\d+)\s+"
                    r"(?:says|said|states|stated|claims|has it)\b", re.I)


# --- instellingen ------------------------------------------------------------------------------------------------

def config(profile: dict) -> dict | None:
    """De instellingen uit het profiel, aangevuld; None als het project geen notities gebruikt."""
    raw = profile.get("notes")
    if not isinstance(raw, dict):
        return None
    dec, pro = ({"file": x} if isinstance(x, str) else x for x in (raw.get("decisions"), raw.get("progress")))
    dec = {"columns": [], **dec} if isinstance(dec, dict) and dec.get("file") else None
    pro = ({"heading": "## Ticket notes", "entry": "### {ticket}, {date}", **pro}
           if isinstance(pro, dict) and pro.get("file") else None)
    if not dec and not pro:
        return None
    return {"file": raw.get("file") or "docs/notes/{ticket}.md", "decisions": dec, "progress": pro}


def path_of(cfg: dict, ticket: dict) -> str:
    return cfg["file"].replace("{ticket}", ticket["id"])


def targets(cfg: dict) -> list[str]:
    """De gedeelde documenten waar de notities in terechtkomen."""
    return [part["file"] for part in (cfg["decisions"], cfg["progress"]) if part]


def index_of(cfg: dict | None) -> str:
    """Het pad van de index van het beslissingenbestand; leeg als het profiel er geen heeft."""
    dec = cfg["decisions"] if cfg else None
    return str(dec.get("index") or "") if dec else ""


def own_files(profile: dict, ticket: dict) -> list[str]:
    """Bestanden die bij elke run horen zonder dat het ticket ze noemt: het notitiebestand, de documenten en de
    index die de harness van het beslissingenbestand maakt."""
    cfg = config(profile)
    if not cfg:
        return []
    return [path_of(cfg, ticket), *targets(cfg), *([index_of(cfg)] if index_of(cfg) else [])]


# --- lezen ---------------------------------------------------------------------------------------------------------

def _load(path: Path) -> dict:
    """Een tekstbestand met zijn regeleinden, zodat het terug te schrijven is zoals het was."""
    try:
        raw = path.read_bytes()
    except OSError:
        raw = b""
    text = raw[len(BOM):].decode("utf-8") if raw.startswith(BOM) else raw.decode("utf-8")
    return {"raw": raw, "lines": text.splitlines(), "nl": "\r\n" if "\r\n" in text else "\n",
            "bom": raw.startswith(BOM)}


def _bytes(doc: dict, lines: list[str]) -> bytes:
    return (BOM if doc["bom"] else b"") + (doc["nl"].join(lines) + doc["nl"]).encode("utf-8")


def _cells(line: str) -> list[str]:
    text = line.strip()
    text = text[1:] if text.startswith("|") else text
    text = text[:-1] if text.endswith("|") and not text.endswith("\\|") else text
    return [cell.strip() for cell in re.split(r"(?<!\\)\|", text)]


def _is_separator(line: str) -> bool:
    return "-" in line and bool(SEPARATOR.fullmatch(line.strip()))


def _headings(lines: list[str]):
    """(regelnummer, niveau) van elke kop; regels binnen een codeblok tellen niet."""
    fenced = False
    for i, line in enumerate(lines):
        if line.lstrip().startswith("```"):
            fenced = not fenced
        elif not fenced:
            head = re.match(r"^(#{1,6})\s+\S", line)
            if head:
                yield i, len(head.group(1))


def columns(cfg: dict, root: Path) -> list[str]:
    """De kolommen van een beslissing, zonder de nummerkolom."""
    dec = cfg["decisions"]
    if dec.get("columns"):
        return [str(c) for c in dec["columns"]]
    try:
        lines = _load(Path(root) / dec["file"])["lines"]
    except ValueError:
        lines = []
    last = max((i for i, line in enumerate(lines) if ROW.match(line)), default=-1)
    for i in range(last - 1, -1, -1):
        if lines[i].lstrip().startswith("|") and _is_separator(lines[i + 1]) and len(_cells(lines[i])) > 1:
            return _cells(lines[i])[1:]
    return ["Decision", "By", "Why"]


def read_notes(profile: dict, ticket: dict, root: Path | None = None, loose: bool = False) -> dict:
    """Het notitiebestand van een ticket: de rijen met beslissingen, de tekst over de voortgang en wat eraan
    ontbreekt ('problems', in het Engels: die regels gaan naar de sessie).

    root: een andere map dan de projectmap (een werkmap van de run). loose: notities van een sessie buiten de
    harness; dan mag een van de twee delen ontbreken."""
    cfg = config(profile)
    root, rel = Path(root or profile["root"]), path_of(cfg, ticket)
    out = {"file": rel, "rows": [], "progress": "", "problems": [], "raw": b""}
    path = root / rel
    if not path.is_file():
        out["problems"].append(f"`{rel}` does not exist.")
        return out
    try:
        doc = _load(path)
    except ValueError:
        out["problems"].append(f"`{rel}` is not UTF-8 text.")
        return out
    out["raw"] = doc["raw"]
    parts, current = {}, None
    for i, line in enumerate(doc["lines"]):
        head = re.match(r"^##\s+(.+?)[\s#:]*$", line)
        if head and head.group(1).strip().lower() in ("decisions", "progress"):
            current = head.group(1).strip().lower()
            parts[current] = []
        elif current:
            parts[current].append(line)
    if loose and not parts:
        out["problems"].append(f"`{rel}` has neither `## Decisions` nor `## Progress`.")
        return out
    if cfg["decisions"] and (not loose or "decisions" in parts):
        cols = columns(cfg, root)
        shape = " | ".join(cols)
        if "decisions" not in parts:
            out["problems"].append(f"The heading `## Decisions` is missing. Under it: a table with the columns "
                                   f"{shape}, or the single word None.")
        else:
            table = [line.strip() for line in parts["decisions"] if line.strip().startswith("|")]
            for i, line in enumerate(table):
                if _is_separator(line) or (i + 1 < len(table) and _is_separator(table[i + 1])):
                    continue                                # de streepjesregel en de kopregel erboven
                cells = _cells(line)
                if len(cells) == len(cols) + 1 and cells[0].strip("#. ").isdigit():
                    cells = cells[1:]                       # toch een nummer gegeven: de harness nummert zelf
                if [c.lower() for c in cells] == [c.lower() for c in cols]:
                    continue                                # een kopregel zonder streepjesregel
                if len(cells) != len(cols):
                    out["problems"].append(
                        f"A row under `## Decisions` has {len(cells)} cells instead of {len(cols)} ({shape}; no "
                        f"number column, and no | inside a cell): {line[:80]}")
                elif not cells[0]:
                    out["problems"].append(f"A row under `## Decisions` has an empty first cell: {line[:80]}")
                else:
                    out["rows"].append(cells)
            rest = " ".join(line.strip() for line in parts["decisions"] if not line.strip().startswith("|")).strip()
            if not table and rest.lower().rstrip(".") not in NOTHING:
                out["problems"].append(f"Under `## Decisions` there is no table. Write a table with the columns "
                                       f"{shape} (one row per decision), or the single word None when this "
                                       "ticket made no decision worth recording.")
    if cfg["progress"] and (not loose or "progress" in parts):
        out["progress"] = "\n".join(parts.get("progress", [])).strip("\n")
        if not out["progress"].strip():
            out["problems"].append("`## Progress` is missing or empty. Under it: what was built, what was measured "
                                   "and the results, the values that can be tuned, and what was not checked.")
    return out


def problems(profile: dict, ticket: dict, root: Path | None = None) -> list[str]:
    """Wat er aan het notitiebestand van dit ticket ontbreekt; leeg als het in orde is of het project er geen
    gebruikt."""
    return read_notes(profile, ticket, root)["problems"] if config(profile) else []


def without_shared(profile: dict, ticket: dict, info: dict) -> tuple:
    """Voor het automatisch vastleggen: (bestanden, weggelaten). Waren vóór de run alleen de gedeelde documenten
    al gewijzigd (werk van een andere sessie dat nog niet is vastgelegd), dan houdt dat het ticket niet tegen: de
    andere bestanden van de run worden vastgelegd en de documenten blijven liggen. Anders (None, [])."""
    cfg, mixed = config(profile), info.get("mixed") or []
    index = index_of(cfg)
    if not index:
        if not cfg or not mixed or not all(any(work._same(m, shared) for shared in targets(cfg)) for m in mixed):
            return None, []
        return [f for f in info.get("changed", []) if f not in mixed], mixed
    # Met een index. Die maakt de harness zelf, geheel uit het beslissingenbestand: was hij vóór de run al gewijzigd
    # of nog nooit vastgelegd, dan zit er geen werk van een ander in en gaat hij gewoon mee. Blijft het
    # beslissingenbestand zelf liggen, dan blijft ook de index liggen: hij beschrijft rijen die niet in de commit
    # zitten.
    changed = info.get("changed", [])
    held = [m for m in mixed if not work._same(m, index)]
    if not all(any(work._same(m, shared) for shared in targets(cfg)) for m in held):
        return None, []
    if any(work._same(m, cfg["decisions"]["file"]) for m in held):
        held += [f for f in changed if work._same(f, index)]
    if not held:
        return (list(changed), []) if mixed else (None, [])
    return [f for f in changed if f not in held], held


# --- wat de sessies en de planner erover te lezen krijgen ----------------------------------------------------------

def _named(files: list[str], join: str = "or") -> str:
    return f" {join} ".join(f"`{f}`" for f in files)


def session_rule(profile: dict, ticket: dict) -> str:
    """De regel in de prompt van een ticketsessie; leeg als het project geen notities gebruikt."""
    cfg = config(profile)
    if not cfg:
        return ""
    rel, shared = path_of(cfg, ticket), targets(cfg)
    listed = [f for f in shared if any(work._same(f, known) for known in ticket["files"])]
    parts = []
    if cfg["decisions"]:
        parts.append(
            f"  `## Decisions`: a table with the columns {' | '.join(columns(cfg, Path(profile['root'])))}, one "
            "row per decision of this ticket that the owner or a later session has to know: a choice the ticket "
            "left open, a rule you found by measuring, an answer of the owner. Fill the columns the way the rows "
            f"already in `{cfg['decisions']['file']}` do. No number column and no | inside a cell. The single "
            "word None when there is nothing to record.\n")
    if cfg["progress"]:
        parts.append(
            "  `## Progress`: what the owner and a fresh session need to carry on from the documents alone: what "
            "was built and where, what was measured and the results, the values that can be tuned and where they "
            "live, what was not checked. Paragraphs, lists and tables; no headings.\n")
    return (
        f"- Decisions and progress go into a notes file of your own, not straight into {_named(shared)}. Do not "
        "edit those documents yourself, also where the project's own instructions tell you to log there: other "
        "sessions may be writing them at the same moment, and two that write at once take the same decision "
        f"number or lose each other's text. Read them as always, and write `{rel}` instead (create it). After "
        "the gate passes, the harness moves its contents into those documents and hands out the decision numbers. "
        "The file has these parts, under exactly these headings:\n"
        + "".join(parts)
        + f"  Write it in the language of those documents. Where you would cite one of these decisions, in the "
        f"notes or in a code comment, cite this ticket ({ticket['id']}): its decisions have no numbers yet. "
        "Finish the file before you answer; the run is not accepted without it.\n"
        + (f"  Exception for this ticket: it lists {_named(listed, 'and')} under the files it touches, so make the "
           "changes the ticket spells out there directly. Anything else you decided or found still goes into "
           "the notes file.\n" if listed else "")
        + _index_rule(cfg, Path(profile["root"])))


def _index_rule(cfg: dict, root: Path) -> str:
    """Wat een sessie over de index te lezen krijgt; leeg als het profiel er geen heeft of hij nog niet bestaat."""
    index = index_of(cfg)
    if not index or not (root / index).is_file():
        return ""
    log = cfg["decisions"]["file"]
    tagged = (", or all decisions of a topic by searching it for a tag such as `~" + topic_rules(cfg)[0][0] + "`"
              if topic_rules(cfg) else "")
    return (f"  `{log}` is too long to read in one go. `{index}` lists every decision on one line (number, ticket, "
            "first words; the harness generates it, do not edit it). Start with the top of that file: it gives the "
            f"line where each part starts{' and the topics' if tagged else ''}. Then read the parts your work "
            f"touches{tagged}, and open the decisions you need by searching `{log}` for the line that starts with "
            "`| <number> |`.\n")


def reminder(profile: dict, ticket: dict, lacking: list[str]) -> str:
    """De prompt waarmee een sessie haar notitiebestand afmaakt, vóór de poort draait."""
    cfg = config(profile)
    return ("Before the gate runs: your notes file is not in order yet.\n"
            + "\n".join(f"- {item}" for item in lacking)
            + f"\n\nWrite or repair `{path_of(cfg, ticket)}` as the rules of this run describe, and do not edit "
            f"{_named(targets(cfg))} for it. Leave the rest of your work as it is, then give your final answer "
            "again.")


def failed(gate: dict, lacking: list[str], profile: dict, ticket: dict) -> dict:
    """De uitslag van de poort als alles slaagde behalve het notitiebestand."""
    cfg = config(profile)
    lines = ["POORT: GEZAKT (stap: notities)", *gate.get("summary", "").splitlines()[1:],
             f"- notities: GEZAKT ({path_of(cfg, ticket)})", *[f"  - {item}" for item in lacking]]
    return {**gate, "ok": False, "failed_step": "notities", "summary": "\n".join(lines)}


def plan_rule(profile: dict) -> str:
    """Wat de planner en de intake over de gedeelde documenten moeten weten; leeg zonder notities."""
    cfg = config(profile)
    if not cfg:
        return ""
    return (f" Leave {_named(targets(cfg), 'and')} out when a task would only log its own decisions and progress "
            "there: every session does that through a notes file of its own, which the harness moves into those "
            "documents after the gate. Do not plan a task that writes up the decisions of the other tasks "
            "afterwards. List these documents only for a task that has to rewrite text that is already in them "
            "(a status table, a summary at the end of a stage).")


# --- verwerken na een geslaagde poort ------------------------------------------------------------------------------

def _update(path: Path, change) -> list[str]:
    """Leest een document, past het aan en schrijft het terug. Is het bestand tussen lezen en schrijven door een
    ander gewijzigd, dan opnieuw. Daarna wordt nagelezen of de nieuwe regels er echt in staan."""
    for _ in range(4):
        doc = _load(path)
        lines, added = change(list(doc["lines"]))
        try:
            now = path.read_bytes()
        except OSError:
            now = b""
        if now != doc["raw"]:
            continue                                        # een andere sessie schreef net; opnieuw vanaf haar tekst
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(_bytes(doc, lines))
        have = set(_load(path)["lines"])
        if all(line in have for line in added if line.strip()):
            return added
    raise ValueError(f"{path.name} bleef veranderen tijdens het schrijven; de notities staan er niet in")


def _add_decisions(lines: list[str], rows: list[list[str]], cols: list[str], ticket_id: str,
                   heading: str = "") -> tuple:
    """Zet de rijen in het beslissingenbestand, genummerd vanaf het hoogste nummer dat erin staat. Zonder
    'heading' onder de laatste genummerde rij; met 'heading' onder die kop, die zo nodig onderaan wordt geopend
    met een eigen tabel. Bestaande rijen blijven staan waar ze staan."""
    numbered = [(i, int(ROW.match(line).group(1))) for i, line in enumerate(lines) if ROW.match(line)]
    first = max((number for _, number in numbered), default=0) + 1
    new = []
    for offset, cells in enumerate(rows):
        if ticket_id and ticket_id not in " ".join(cells):
            cells = [f"{ticket_id}: {cells[0]}", *cells[1:]]  # zo is een rij terug te vinden vanuit de code
        new.append(f"| {first + offset} | " + " | ".join(cells) + " |")
    head = ["| # | " + " | ".join(cols) + " |", "|" + "---|" * (len(cols) + 1)]
    if heading:
        return _add_under(lines, numbered, new, head, heading.strip()), new
    if numbered:
        at = numbered[-1][0] + 1                            # onder de laatste rij van de laatste tabel
        lines[at:at] = new
        return lines, new
    while lines and not lines[-1].strip():
        lines.pop()
    return lines + ([""] if lines else []) + head + new, new


def _add_under(lines: list[str], numbered: list[tuple], new: list[str], head: list[str], heading: str) -> list[str]:
    """Nieuwe rijen onder hun eigen kop. Staat de kop er al (de laatste met die tekst), dan komen ze onder de
    laatste genummerde rij van dat deel; anders komt de kop onderaan het bestand, met de kopregel van de tabel
    erbij zodat de tabel geldig blijft."""
    if numbered:                                            # de kopregel zoals de laatste tabel hem schrijft
        last = numbered[-1][0]
        for i in range(last - 1, -1, -1):
            if not lines[i].lstrip().startswith("|"):
                break
            if _is_separator(lines[i + 1]) and len(_cells(lines[i])) == len(_cells(head[0])):
                if [c.lower() for c in _cells(lines[i])[1:]] == [c.lower() for c in _cells(head[0])[1:]]:
                    head = [lines[i], lines[i + 1]]
                break
    level = len(heading) - len(heading.lstrip("#"))
    found = list(_headings(lines))
    at = next((i for i, _ in reversed(found) if lines[i].strip().lower() == heading.lower()), None)
    if at is None:
        while lines and not lines[-1].strip():
            lines.pop()
        return lines + ([""] if lines else []) + [heading, "", *head, *new]
    end = next((i for i, depth in found if i > at and depth <= level), len(lines))
    inside = [i for i, _ in numbered if at < i < end]
    if inside:
        lines[inside[-1] + 1:inside[-1] + 1] = new
        return lines
    keep = end                                              # de kop staat er, nog zonder tabel
    while keep > at + 1 and not lines[keep - 1].strip():
        keep -= 1
    lines[keep:end] = ["", *head, *new] + ([""] if end < len(lines) else [])
    return lines


def _section(cfg: dict, ticket: dict, loose: bool) -> str:
    """De kop waaronder de rijen van dit ticket komen; leeg als het profiel 'section' niet heeft (dan komen ze
    onder de laatste genummerde rij, zoals altijd)."""
    raw = cfg["decisions"].get("section")
    if not raw:
        return ""
    own = [raw] if isinstance(raw, str) else [str(x) for x in raw] if isinstance(raw, list) else []
    values = {"date": datetime.date.today().isoformat(), "epic": ticket.get("epic") or "",
              "stage": str(ticket.get("stage") or ""), "title": (ticket.get("meta") or {}).get("titel", ""),
              "ticket": "" if loose else ticket["id"], "name": ticket["id"] if loose else ""}
    for template in own + SECTIONS:
        keys = re.findall(r"\{(\w+)\}", template)
        if all(values.get(key) for key in keys):
            text = re.sub(r"\{(\w+)\}", lambda hit: values[hit.group(1)], template)
            text = re.sub(r"\s+", " ", text).strip()
            return text if text.startswith("#") else "## " + text
    return ""


# --- de index van het beslissingenbestand -------------------------------------------------------------------------
#
# Het beslissingenbestand van een project dat een tijd loopt, past niet meer in één keer lezen. De index is de
# ingang: per kop van het bestand één regel per beslissing. Hij wordt geheel uit het bestand gemaakt, zonder datum
# of tijd erin, dus twee keer maken uit hetzelfde bestand geeft byte voor byte hetzelfde.

def _rows(lines: list[str]) -> tuple:
    """De genummerde rijen van het beslissingenbestand, in de volgorde van het bestand, elk met de kop waaronder
    zij staat: ([{"number", "cells", "group"}], [koppen die rijen hebben]). Een kop die twee keer voorkomt, is
    twee groepen."""
    heads, fenced, rows, groups = dict(_headings(lines)), False, [], []
    title, current = "", None                               # rijen vóór de eerste kop: een groep zonder naam
    for i, line in enumerate(lines):
        if line.lstrip().startswith("```"):
            fenced = not fenced
        if fenced:
            continue
        if i in heads:
            title, current = line.strip().lstrip("#").strip().rstrip("#").strip(), None
            continue
        hit = ROW.match(line)
        if not hit:
            continue
        if current is None:
            groups.append(title)
            current = len(groups) - 1
        rows.append({"number": int(hit.group(1)), "cells": _cells(line)[1:], "group": current})
    return rows, groups


def _named_numbers(text: str, own: int, known: set) -> list[int]:
    """De nummers van andere beslissingen die in dit stuk tekst bij naam staan: 'decision 12', 'decisions 12, 14
    and 15', 'decisions 12 to 15', '#12 and #14'. Daarbij ook het kale getal in 'X of decision 76 and Y of 110',
    alleen als dat een bestaande, eerdere beslissing is."""
    out, tail = [], None
    for hit in REF.finditer(text):
        out.append(int(hit.group(2)))
        plural, at = (hit.group(1) or "").lower() == "decisions", hit.end()
        if plural:
            upto = re.match(r"\s*(?:to|through|-|–)\s*#?(\d+)\b", text[at:])
            if upto and 0 < int(upto.group(1)) - out[-1] <= 30:
                out += range(out[-1] + 1, int(upto.group(1)) + 1)
                at += upto.end()
        while True:
            more = re.match(r"\s*(?:,\s*(?:and\s+)?|and\s+|&\s*|or\s+)(#?)(\d+)\b", text[at:])
            if not more or not (plural or more.group(1)):
                break
            out.append(int(more.group(2)))
            at += more.end()
        tail = at if tail is None else tail
    if tail is not None:
        for hit in re.finditer(r"\band\b[^.;]{0,60}?\bof\s+(\d+)\b(?=\s*(?:[.;,)]|$))", text[tail:]):
            if int(hit.group(1)) < own:
                out.append(int(hit.group(1)))
    return [n for n in dict.fromkeys(out) if n in known and n != own]


def _links(rows: list[dict]) -> dict:
    """Welke rij zegt in eigen woorden iets over een andere te doen: {(nummer dat het doet, nummer waar het over
    gaat): plaats in LINKS}. Alleen wat er staat: een woord uit LINKS met in hetzelfde zinsdeel een beslissing bij
    nummer. Niets wordt afgeleid uit de inhoud."""
    known = {row["number"] for row in rows}
    found: dict = {}
    for row in rows:
        own = row["number"]
        for cell in row["cells"]:
            text = re.sub(r"\s+", " ", cell)
            for kind, (how, _, _, passive) in enumerate(LINKS):
                for hit in passive.finditer(text):          # 'superseded by #114', in de oude rij zelf
                    rest = text[hit.end():]
                    stop = CLAUSE_END.search(rest)
                    for other in _named_numbers(rest[:stop.start()] if stop else rest, own, known):
                        found.setdefault((other, own), kind)
                for hit in how.finditer(text):               # 'Replaces the fallback of decision 47'
                    before = re.split(r"[.;!?]\s", text[:hit.start()])[-1]   # alleen de eigen zin telt
                    if DENIED.search(before[-30:]):
                        continue                            # 'does not replace decision 12'
                    rest = text[hit.end():]
                    stop = CLAUSE_END.search(rest)
                    for other in _named_numbers(rest[:stop.start()] if stop else rest, own, known):
                        found.setdefault((own, other), kind)
            for hit in NOT_AS.finditer(text):                # 'not X as decision 249 says'
                other = int(hit.group(1))
                if other in known and other != own:
                    found.setdefault((own, other), CONTRADICTS)
    return found


def _hook(cell: str, width: int) -> tuple:
    """(ticket, eerste woorden) van een beslissing. Het ticket-id staat vooraan ('T-013: ...', zo zet de harness
    het erin) of achteraan tussen haakjes ('... (T-022)')."""
    text = re.sub(r"\s+", " ", cell.replace("**", "").replace("`", "").replace("\\|", "|")).strip()
    ticket = ""
    front = re.match(rf"({TICKET})\s*(?:\([^)]*\))?\s*[:,]\s+", text)   # ook 'T-009 (recorded afterwards): ...'
    back = re.search(rf"\s*\(({TICKET})\)\.?$", text)
    if front:
        ticket, text = front.group(1), text[front.end():]
    elif back:
        ticket, text = back.group(1), text[:back.start()]
    if len(text) > width:
        cut = text[:width + 1]
        cut = cut[:cut.rfind(" ")] if cut.rfind(" ") > width * 0.6 else cut[:width]
        text = cut.rstrip(" ,;:([\"'") + "…"
    return ticket, text


def topic_rules(cfg: dict | None) -> list[tuple]:
    """De onderwerpen uit het profiel (notes.decisions.topics: {"login": ["login*", "password"], ...}), als
    [(merk, woorden, patroon voor de beslissing, patroon voor de kop)] in de volgorde van het profiel. Een woord
    past als heel woord in de tekst van de beslissing, zonder op hoofdletters te letten; met een * erachter ook als
    begin van een langer woord ('roof*' past op 'roofs'). Een woord dat met 'heading:' begint, past op de kop
    waaronder de beslissing staat ('heading:First boss'): zo valt een heel deel van het bestand onder een
    onderwerp."""
    raw = cfg["decisions"].get("topics") if cfg and cfg.get("decisions") else None
    out = []
    for name, words in (raw.items() if isinstance(raw, dict) else []):
        tag = re.sub(r"[^a-z0-9]+", "-", str(name).lower()).strip("-")
        words = [re.sub(r"\s+", " ", str(w)).strip() for w in (words if isinstance(words, list) else [words])]
        words = [w for w in words if w.removeprefix(HEADING_WORD).strip(" *")]
        if not tag or not words:
            continue
        patterns = []
        for group in ([w for w in words if not w.startswith(HEADING_WORD)],
                      [w.removeprefix(HEADING_WORD).strip() for w in words if w.startswith(HEADING_WORD)]):
            parts = [re.escape(w.rstrip("*")) + ("" if w.endswith("*") else r"(?![A-Za-z0-9_])") for w in group]
            patterns.append(re.compile(r"(?<![A-Za-z0-9_])(?:" + "|".join(parts) + ")", re.I) if parts else None)
        out.append((tag, words, *patterns))
    return out


def _ranges(numbers: list[int]) -> str:
    """[1, 2, 3, 6] als '1-3, 6'."""
    out, numbers = [], sorted(set(numbers))
    for n in numbers:
        if out and n == out[-1][1] + 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in out)


def build_index(lines: list[str], source: str, width: int = HOOK, topics: list[tuple] | None = None) -> tuple:
    """De regels van de index bij deze regels van het beslissingenbestand, en wat erin staat:
    (regels, {"rows", "groups", "links", "double", "top", "topics", "untagged"}).

    Drie lagen. Bovenaan: de inleiding, de inhoudsopgave (per kop van het bestand de regel in de index waar dat
    deel begint) en de onderwerpen (topics, zie topic_rules). Daaronder per kop één regel per beslissing, met
    achteraan een merk per onderwerp (~boss) waar een sessie op kan zoeken. 'top' is de laatste regel van het
    bovenste deel: zover leest een sessie als het hele bestand niet meer in één keer past."""
    topics = topics or []
    rows, groups = _rows(lines)
    links = _links(rows)
    count: dict = {}
    for row in rows:
        count[row["number"]] = count.get(row["number"], 0) + 1
    double = sorted(n for n, times in count.items() if times > 1)
    marks: dict = {}
    for (does, other), kind in sorted(links.items()):
        marks.setdefault(other, {}).setdefault((0, kind, LINKS[kind][2]), []).append(does)
        marks.setdefault(does, {}).setdefault((1, kind, LINKS[kind][1]), []).append(other)
    numbers = [row["number"] for row in rows]
    out = ["# Decision index", ""]
    if not rows:
        out += [f"Generated by the harness from `{source}`, which has no numbered decisions yet. Do not edit this "
                "file: it is written again whenever decisions are added."]
        return out, {"rows": 0, "groups": 0, "links": 0, "double": [], "top": len(out), "topics": {}, "untagged": 0}
    # De regels per beslissing, per kop van het bestand, en hoe vaak elk onderwerp voorkomt.
    body, used, untagged = [[] for _ in groups], {topic[0]: 0 for topic in topics}, 0
    for row in rows:
        cell = row["cells"][0] if row["cells"] else ""
        ticket, text = _hook(cell, width)
        said = ["; ".join(f"{word} " + ", ".join(f"#{n}" for n in sorted(set(others)))
                          for (_, _, word), others in sorted(marks.get(row["number"], {}).items()))]
        if row["number"] in double:
            said.append("number used twice")
        said = "; ".join(part for part in said if part)
        where, title = re.sub(r"\s+", " ", cell.replace("`", "").replace("**", "")), groups[row["group"]]
        tags = [tag for tag, _, in_row, in_heading in topics
                if (in_row and in_row.search(where)) or (in_heading and in_heading.search(title))]
        for tag in tags:
            used[tag] += 1
        untagged += not tags
        body[row["group"]].append(f"- {row['number']}" + (f" ({ticket})" if ticket else "") + f": {text}"
                                  + (f" [{said}]" if said else "") + "".join(f" ~{tag}" for tag in tags))

    def top(first: int, at_topics: int, starts: list[int]) -> list[str]:
        """Het bovenste deel; 'first' is zijn laatste regel, de andere getallen zijn de regels waar de delen
        beginnen. Het aantal regels hangt niet van die getallen af."""
        made = ["# Decision index", "",
                f"Generated by the harness from `{source}`: {len(rows)} decisions, numbers {min(numbers)} to "
                f"{max(numbers)}, under {len(groups)} headings. Do not edit this file: it is written again whenever "
                "decisions are added.",
                "",
                f"Lines 1 to {first} are this introduction, the contents" + (" and the topics" if topics else "")
                + f". After that comes one line per decision, under the headings of `{source}` and in its order. "
                f"When this file is too long to read in one go, read lines 1 to {first} and then only the parts "
                "you need.",
                "",
                "Each decision line gives the number, the ticket it came from where the row names one, and the "
                "first words" + (", then a tag for each topic it belongs to" if topics else "") + ". That is a "
                "hook, not the decision: before you rely on one, read the whole row. To open decision 222, search "
                f"`{source}` for the line that starts with `| 222 |` (as a Grep pattern: `^\\| 222 \\|`).",
                "",
                "A mark in brackets, such as [replaced by #222] or [corrects #102], is there only where one of the "
                "two rows says so in its own words. It can be about a part of the decision, so read both rows. A "
                "decision without a mark can still have been changed by a later one."]
        if double:
            made += ["", "Used for two different rows, both listed here: number "
                     + ", ".join(str(n) for n in double) + ". A reference to such a number can mean either row."]
        made += ["", "## Contents", "",
                 "The line of this file where each part starts (read a part with Read, offset and limit).", ""]
        if topics:
            made.append(f"- line {at_topics}: Topics")
        for group, title in enumerate(groups):
            inside = [row["number"] for row in rows if row["group"] == group]
            made.append(f"- line {starts[group]}: {title or '(no heading)'} (decision"
                        + ("s " if len(inside) > 1 else " ") + _ranges(inside) + ")")
        if topics:
            made += ["", "## Topics", "",
                     "A decision line ends with a tag for each topic it belongs to, such as `~" + topics[0][0]
                     + "`. For all decisions of a topic, search this file for its tag (Grep `~" + topics[0][0]
                     + "`). A topic is matched on the words listed here in the text of the decision (a * stands "
                     "for any ending; `heading:` means the heading it stands under), so a tag helps you search "
                     "and is not a judgement: a decision can have several tags or none, and one that uses other "
                     "words is missed. Search for a word of your own as well.", ""]
            made += [f"- ~{topic[0]} ({used[topic[0]]}): " + ", ".join(topic[1]) for topic in topics]
            made.append(f"- no tag ({untagged}): Grep `^- \\d[^~]*$`")
        return made

    size = len(top(0, 0, [0] * len(groups)))
    starts, at = [], size
    for lines_of_group in body:
        starts.append(at + 2)                               # een lege regel, dan de kop
        at += 3 + len(lines_of_group)
    head = top(size, 0, starts)
    at_topics = head.index("## Topics") + 1 if topics else 0
    out = top(size, at_topics, starts)
    for group, title in enumerate(groups):
        out += ["", f"## {title or '(no heading)'}", "", *body[group]]
    return out, {"rows": len(rows), "groups": len(groups), "links": len(links), "double": double, "top": size,
                 "topics": used, "untagged": untagged}


def write_index(cfg: dict, root: Path) -> dict | None:
    """Maakt de index opnieuw uit het beslissingenbestand zoals het nu is. None als het profiel geen index heeft,
    anders {"file", "written": is het bestand veranderd, "bytes", en de tellingen van build_index}. Roep dit aan
    terwijl je de notities van het project vasthoudt (_turn)."""
    rel = index_of(cfg)
    if not rel:
        return None
    source = cfg["decisions"]["file"]
    doc = _load(Path(root) / source)
    try:
        width = max(20, int(cfg["decisions"].get("hook") or HOOK))
    except (TypeError, ValueError):
        width = HOOK
    lines, info = build_index(doc["lines"], source, width, topic_rules(cfg))
    data = (doc["nl"].join(lines) + doc["nl"]).encode("utf-8")
    path = Path(root) / rel
    try:
        same = path.read_bytes() == data
    except OSError:
        same = False
    if not same:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return {"file": rel, "written": not same, "bytes": len(data), **info}


def reindex(profile: dict, root: Path | None = None) -> int:
    """Alleen de index opnieuw maken, zonder ticket en zonder notitiebestand: voor de eerste keer, en nadat iemand
    het beslissingenbestand met de hand heeft bewerkt. Via 'harness.py notes --project <project> index'."""
    cfg = config(profile)
    if not index_of(cfg):
        print(f"Het profiel {profile['name']} heeft geen index (notes.decisions.index); er valt niets te maken.")
        return 2
    try:
        with _turn(profile["name"]):
            made = write_index(cfg, Path(root or profile["root"]))
    except (OSError, ValueError) as exc:
        print(f"De index is niet gemaakt: {exc}")
        return 1
    print(("Index gemaakt: " if made["written"] else "De index was al bij: ") + _index_text(made) + ".")
    if made["written"]:
        print("Hij is niet vastgelegd in git. Het eerstvolgende ticket dat een beslissing toevoegt, neemt hem mee "
              "in zijn commit; je kunt hem ook zelf vastleggen.")
    return 0


def _index_text(made: dict) -> str:
    return (f"{made['file']} ({made['rows']} beslissingen onder {made['groups']} koppen, {made['bytes']} bytes, "
            f"{made['links']} verwijzingen tussen rijen"
            + (f", {len(made['topics'])} onderwerpen en {made['untagged']} beslissingen zonder onderwerp"
               if made.get("topics") else "")
            + (", dubbel gebruikt nummer: " + ", ".join(str(n) for n in made["double"]) if made["double"] else "")
            + ")")


def _add_progress(lines: list[str], heading: str, entry: str, body: str) -> tuple:
    text = body.splitlines()
    for i, _ in list(_headings(text)):
        text[i] = "**" + text[i].lstrip("#").strip() + "**"  # een kop in de notitie zou de indeling breken
    new = [entry, "", *text]
    level = len(heading) - len(heading.lstrip("#"))
    found = list(_headings(lines))
    at = next((i for i, _ in found if lines[i].strip().lower() == heading.strip().lower()), None)
    if at is None:
        while lines and not lines[-1].strip():
            lines.pop()
        return lines + ([""] if lines else []) + [heading.strip(), "", *new], new
    end = next((i for i, depth in found if i > at and depth <= level), len(lines))
    keep = end
    while keep > at + 1 and not lines[keep - 1].strip():
        keep -= 1
    lines[keep:end] = ["", *new] + ([""] if end < len(lines) else [])
    return lines, new


def _span(numbers: list[int]) -> str:
    if len(numbers) == 1:
        return f"beslissing {numbers[0]}"
    return f"beslissingen {numbers[0]} tot en met {numbers[-1]}"


@contextlib.contextmanager
def _turn(project: str):
    """Eén proces tegelijk verwerkt notities van een project: zo delen twee runs, of een run en een sessie die
    'notes' aanroept, nooit tegelijk nummers uit. Dit staat los van het slot van een run (dat uren duurt)."""
    path = RUNS / project / "_notes.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(300):
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            break
        except OSError:
            try:
                if time.time() - path.stat().st_mtime > 60:
                    path.unlink()                           # achtergebleven van een proces dat is gestopt
            except OSError:
                pass
            time.sleep(0.1)
    else:
        raise ValueError("een ander proces houdt de notities van dit project al een halve minuut vast")
    try:
        yield
    finally:
        path.unlink(missing_ok=True)


def fold(profile: dict, ticket: dict, outdir: Path, root: Path | None = None, loose: bool = False) -> dict | None:
    """Zet de notities van een geslaagd ticket in de gedeelde documenten en ruimt het notitiebestand op.

    Geeft None als het project geen notities gebruikt, anders {"ok", "text", "decisions": nummers, "files":
    gewijzigde documenten}. root: de map waarin het notitiebestand en de documenten staan, als dat niet de
    projectmap is (een werkmap van de run). loose: notities van een sessie buiten de harness (zie fold_named).
    """
    cfg = config(profile)
    if not cfg:
        return None
    root = Path(root or profile["root"])
    with _turn(profile["name"]):
        return _fold(profile, cfg, ticket, Path(outdir), root, loose)


def fold_named(profile: dict, name: str) -> int:
    """De opdracht 'notes': verwerkt het notitiebestand van een sessie die buiten de harness in de projectmap
    werkt. Zij schrijft docs/notes/<naam>.md en roept dit aan, in plaats van zelf nummers te nemen."""
    cfg = config(profile)
    if not cfg:
        print(f"Het profiel {profile['name']} heeft geen 'notes'; er valt niets te verwerken.")
        return 2
    if not re.fullmatch(r"[\w.-]+", name):
        print("Geef alleen de naam van het notitiebestand, zonder map en zonder .md (letters, cijfers, - en _).")
        return 2
    ticket = {"id": name, "meta": {}, "files": [], "epic": "", "stage": 0}
    if name == INDEX_NAME and index_of(cfg) and not (Path(profile["root"]) / path_of(cfg, ticket)).is_file():
        return reindex(profile)                             # geen notities met die naam: alleen de index opnieuw
    out = fold(profile, ticket, RUNS / profile["name"] / "_notes" / f"{stamp()}-{name}", loose=True)
    print(("Notities verwerkt: " if out["ok"] else "NIET VERWERKT. ") + out["text"])
    if out["ok"] and out["decisions"]:
        print("Nummers van de beslissingen: " + ", ".join(str(n) for n in out["decisions"]))
    return 0 if out["ok"] else 1


def _fold(profile: dict, cfg: dict, ticket: dict, outdir: Path, root: Path, loose: bool) -> dict:
    found = read_notes(profile, ticket, root, loose)
    if found["problems"]:
        return {"ok": False, "decisions": [], "files": [],
                "text": f"De notities zijn niet verwerkt; {found['file']} is niet in orde: "
                        + " ".join(found["problems"])}
    for rel in targets(cfg):
        _load(root / rel)                                   # eerst zeker weten dat beide documenten te lezen zijn
    said, files, numbers = [], [], []
    if cfg["decisions"]:
        rel = cfg["decisions"]["file"]
        if found["rows"]:
            cols, tag = columns(cfg, root), "" if loose else ticket["id"]
            heading = _section(cfg, ticket, loose)
            added = _update(root / rel, lambda lines: _add_decisions(lines, found["rows"], cols, tag, heading))
            numbers = [int(ROW.match(line).group(1)) for line in added]
            files.append(rel)
            said.append(f"{_span(numbers)} in {rel}" + (f" onder '{heading}'" if heading else ""))
        else:
            said.append("geen beslissingen")
    if cfg["progress"] and found["progress"].strip():
        rel, heading = cfg["progress"]["file"], cfg["progress"]["heading"]
        entry = cfg["progress"]["entry"]
        for key, value in (("ticket", ticket["id"]), ("date", datetime.date.today().isoformat()),
                           ("epic", ticket.get("epic", "")), ("stage", str(ticket.get("stage") or "")),
                           ("title", ticket["meta"].get("titel", ""))):
            entry = entry.replace("{" + key + "}", value)
        _update(root / rel, lambda lines: _add_progress(lines, heading, entry, found["progress"]))
        files.append(rel)
        said.append(f"voortgang in {rel} onder '{heading.strip()}'")
    if index_of(cfg):
        # De index volgt het beslissingenbestand zoals het nu is, ook als dit ticket er niets in zette (dan haalt
        # hij in wat iemand met de hand wijzigde). Mislukt het, dan staan de notities er toch in.
        try:
            made = write_index(cfg, root)
        except (OSError, ValueError) as exc:
            said.append(f"LET OP: de index {index_of(cfg)} is niet bijgewerkt ({exc})")
        else:
            if made["written"]:
                files.append(made["file"])
                said.append(f"index bijgewerkt in {made['file']}")
    Path(outdir).mkdir(parents=True, exist_ok=True)
    (Path(outdir) / "ticket_notes.md").write_bytes(found["raw"])
    path = root / found["file"]
    try:
        path.unlink()
        path.parent.rmdir()                                 # alleen als de map nu leeg is
    except OSError:
        pass
    return {"ok": True, "decisions": numbers, "files": files,
            "text": "; ".join(said) + f". {found['file']} is uit de projectmap weg en staat als ticket_notes.md "
                                      "in de logmap."}
