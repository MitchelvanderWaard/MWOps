"""Het contextpakket van een ticket: wat eerdere tickets besloten en bouwden op de plek waar dit ticket aan werkt.

Een ticketsessie begint zonder kennis van eerdere tickets. Wat ze daarvan nodig heeft, moest ze opzoeken: in een
beslissingenbestand dat te groot is om te lezen, of ze vond het niet en ontdekte het opnieuw. De harness weet van
elk ticket de bestanden, de epic, het stadium en de voorgangers, heeft van elke geslaagde run het notitiebestand en
de lijst van gewijzigde bestanden, en kent het beslissingenbestand. Hieruit stelt dit bestand voor elk ticket een
kort blok samen dat in de prompt van de sessie komt (run.build_prompt). Het maken kost geen sessie en geen tokens,
en dezelfde invoer geeft byte voor byte dezelfde tekst: er staat geen datum of tijd in en elke volgorde ligt vast.

Profiel (staat uit als het ontbreekt; `true` geeft de standaardwaarden):
    "pack": {
        "chars": 8000,            hoogstens zoveel tekens voor het hele blok (ongeveer 3,7 tekens per token)
        "tickets": 3,             van hoogstens zoveel eerdere tickets komt een stuk uit de notities erin
        "docs": ["docs/*.md"]     documenten van het project waar het blok naar mag wijzen (de documenten van de
                                  notities tellen niet mee); zonder deze regel staat dat deel er niet in
    }

De delen, elk met herkomst:
  1. Tickets waar dit ticket op voortbouwt (sources): zijn voorgangers ('na'), tickets die het in zijn tekst noemt
     (ook als 'taak 12': het twaalfde ticket in de lijst 'Taken' van de epic), en tickets die een bestand wijzigden
     dat dit ticket noemt (changed.json van hun run; een bestand dat bijna elk ticket wijzigt, telt licht). Van elk:
     de eerste alinea van zijn notities en wat het niet controleerde.
  2. Lessen: de alinea's 'Lessons' uit de notities van die tickets en van de andere tickets van hetzelfde stadium.
  3. Beslissingen (decisions): hele rijen uit het beslissingenbestand, gekozen op de bestandsnamen en de namen uit
     het ticket en op de tickets van deel 1. Een rij waarvan een latere rij zegt dat zij haar vervangt of verbetert,
     komt er alleen in samen met die latere rij. Wat past maar te groot is, staat er met alleen de eerste woorden.
  4. De eerdere tickets van dezelfde epic en hetzelfde stadium, elk op één regel met de nummers van zijn
     beslissingen: de ingang om meer te vinden.
  5. Waar de bestanden van dit ticket beschreven staan (pointers): per document de koppen met hun regelnummer.

De onderwerpen van de index (notes.decisions.topics) kiezen geen rijen: op de opgenomen runs van een project leverde
dat niets op (zie de README). Het blok wijst naar de index, waar ze bovenaan staan.

De testset, de intake en de planner krijgen het blok niet (run.build_prompt met ask=None; eigen prompts).
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import notes
import work
from common import RUNS, lookup_config

DEFAULTS = {"chars": 8000, "tickets": 3, "docs": []}
# Zo begint in de notities van een ticket een alinea die een latere sessie moet kennen. De woorden volgen uit wat
# de regel over notities vraagt (notes.session_rule: "what was built and where, ..., what was not checked").
LESSON = re.compile(r"^(lessons?\b|for the next session|for a later session|to know when working)", re.I)
UNCHECKED = re.compile(r"^(not checked|not done|known and not checked|known limits?\b|what [^.:]{0,60} cannot\b)", re.I)
LABEL = re.compile(r"^[^.:]{0,70}?[.:]\s*")              # het opschrift van zo'n alinea ('Not checked:')
LEAD_CHARS, UNCHECKED_CHARS, LESSON_CHARS = 420, 520, 620   # zoveel tekens per stuk uit de notities
ROW_CHARS = 1500                                       # een beslissing die langer is, staat er niet als hele rij in
# Het deel van het budget dat elk deel hoogstens krijgt; wat overblijft is voor de beslissingen.
SHARE = {"sources": 0.34, "lessons": 0.16, "stage": 0.10, "docs": 0.07}
MIN_SCORE = 3                                          # een beslissing met minder dan dit komt er niet in
NAMED = 2                                              # zoveel moet een rij van namen uit het ticket hebben voor een hele rij
STEPS, LATEST = 30, (12,)                              # een voorganger van een voorganger; het laatst afgeronde ticket
HOOKS = 16                                             # hoogstens zoveel beslissingen met alleen hun eerste woorden
TERM = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+|[A-Z][a-z0-9]+(?:[A-Z][a-z0-9]+)+|[\w-]+\.[A-Za-z]{1,5}\b")
TASK = re.compile(r"\b(?:taak|task)\s+(\d{1,3})\b", re.I)


def config(profile: dict) -> dict | None:
    """De instellingen uit het profiel, aangevuld; None als het project geen contextpakket vraagt."""
    raw = profile.get("pack")
    if raw is True:
        raw = {}
    if not isinstance(raw, dict):
        return None
    cfg = {**DEFAULTS, **raw}
    try:
        cfg["chars"], cfg["tickets"] = max(1500, int(cfg["chars"])), max(0, int(cfg["tickets"]))
    except (TypeError, ValueError):
        cfg["chars"], cfg["tickets"] = DEFAULTS["chars"], DEFAULTS["tickets"]
    docs = cfg["docs"] if isinstance(cfg["docs"], list) else [cfg["docs"]]
    cfg["docs"] = [x for x in docs if x and isinstance(x, str)]
    return cfg


# --- wat er van eerdere tickets is ---------------------------------------------------------------------------------

def finished(project: str, before: str = "") -> dict:
    """Per ticket de laatste geslaagde run waarvan het werk in de projectmap staat: {id: {"when", "folder",
    "changed", "summary"}}. before: alleen runs die vóór dat moment begonnen (de naam van een logmap); daarmee
    is na te rekenen wat een ticket gekregen zou hebben toen het liep."""
    base, out = RUNS / project, {}
    names = sorted(d.name for d in base.iterdir() if d.is_dir() and not d.name.startswith("_")) if base.is_dir() else []
    for name in names:
        for folder in reversed(work.run_dirs(project, name)):
            if before and folder.name >= before:
                continue
            state = work.read_state(folder)
            if state.get("status") != "geslaagd" or (state.get("workdir") and not state.get("landed")):
                continue                                    # niet geslaagd, of het werk staat nog in een eigen werkmap
            try:
                changed = json.loads((folder / "changed.json").read_text(encoding="utf-8")).get("changed") or []
            except (OSError, ValueError, AttributeError):
                changed = []
            given = state.get("notes") if isinstance(state.get("notes"), dict) else {}
            out[name] = {"when": folder.name, "folder": folder, "summary": str(state.get("summary") or ""),
                         "changed": sorted(str(f).replace("\\", "/") for f in changed),
                         "numbers": [n for n in given.get("decisions") or [] if isinstance(n, int)]}
            break
    return out


def owners(done: dict) -> dict:
    """Van welk ticket een beslissing is, voor de nummers die de harness zelf uitdeelde: {nummer: ticket}. Dat staat
    in de stand van de run die de notities verwerkte, en is zekerder dan het ticket uit de tekst van de rij halen."""
    return {number: tid for tid, run in sorted(done.items()) for number in run.get("numbers", [])}


def _ticket_of(row: dict, given: dict) -> str:
    """Het ticket waar een rij van is: zoals de harness het uitdeelde, anders zoals de rij het vooraan of achteraan
    zegt ('T-013: ...', '... (T-017)'), anders het ene ticket dat in de andere kolommen staat ('Claude (T-025)')."""
    if row["number"] in given:
        return given[row["number"]]
    cells = row["cells"]
    found = notes._hook(cells[0] if cells else "", 10 ** 6)[0]
    if not found:
        named = set(re.findall(notes.TICKET, " ".join(cells[1:])))
        found = named.pop() if len(named) == 1 else ""
    return found


def _paragraphs(text: str) -> list[str]:
    """De alinea's van een stuk notitie; een regel die op een dubbele punt eindigt, hoort bij wat eronder staat."""
    blocks, current = [], []
    for line in text.splitlines():
        if line.strip():
            current.append(line.rstrip())
        elif current:
            blocks.append("\n".join(current))
            current = []
    if current:
        blocks.append("\n".join(current))
    out = []
    for block in blocks:
        if out and out[-1].rstrip().rstrip("*").endswith(":"):
            out[-1] += "\n" + block
        else:
            out.append(block)
    return out


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("**", "")).strip()


def _cut(text: str, limit: int) -> str:
    """Hoogstens 'limit' tekens, afgebroken na een zin als dat kan en anders na een woord, met ' [...]' erachter."""
    text = _flat(text)
    if len(text) <= limit:
        return text
    part = text[:max(1, limit - 6)]
    stop = max(part.rfind(". "), part.rfind("; "))
    part = part[:stop + 1] if stop > len(part) * 0.5 else part[:part.rfind(" ")] if part.rfind(" ") > 0 else part
    return part.rstrip(" ,;:(") + " [...]"


def read_notes(run: dict) -> dict:
    """Wat een latere sessie uit de notities van een run moet kennen: {"lead", "lessons", "unchecked", "from"}.
    Zonder notitiebestand (een project zonder notities, of een run van daarvoor) is 'lead' de samenvatting waarmee
    de sessie eindigde. Leeg als er geen van beide is."""
    try:
        text = (Path(run["folder"]) / "ticket_notes.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    hit = re.search(r"^##\s+Progress[\s#:]*$", text, re.M | re.I)
    parts = []
    if hit:
        rest = text[hit.end():]
        stop = re.search(r"^##\s+\S", rest, re.M)
        parts = _paragraphs(rest[:stop.start()] if stop else rest)
    if not parts:
        lead = _flat(run.get("summary") or "")
        return {"lead": lead, "lessons": [], "unchecked": [], "from": "its final summary"} if lead else {}
    # De eerste alinea tot waar een tabel of een lijst begint: die zijn op één regel niet te lezen.
    prose = []
    for line in parts[0].splitlines():
        if prose and re.match(r"\s*(\||[-*]\s|\d+[.)]\s)", line):
            break
        prose.append(line)
    out = {"lead": "\n".join(prose), "lessons": [], "unchecked": [], "from": "its notes"}
    for part in parts[1:]:
        flat = _flat(part)
        if LESSON.search(flat[:80]):
            out["lessons"].append(re.sub(r"^[-*]\s+", "", LABEL.sub("", flat, count=1)))
        elif UNCHECKED.search(flat[:80]):
            plain = LABEL.sub("", flat, count=1) if re.match(r"(?i)not checked|not done", flat) else flat
            out["unchecked"].append(re.sub(r"^[-*]\s+", "", plain))
    return out


# --- de tickets waar dit ticket op voortbouwt ----------------------------------------------------------------------

def _is_shared(profile: dict, path: str) -> bool:
    """Een document dat elk ticket raakt (de documenten van de notities en de index): zegt niets over verwantschap."""
    cfg = notes.config(profile)
    shared = (notes.targets(cfg) + ([notes.index_of(cfg)] if notes.index_of(cfg) else [])) if cfg else []
    return any(work._same(path, s) for s in shared)


def _names(ticket: dict) -> tuple[list[str], list[str]]:
    """(bestandsnamen, andere namen) waarop een beslissing of een document bij dit ticket past. Bestandsnamen komen
    uit 'Geraakte bestanden': van een bestand de laatste naam, van een map het hele pad. De andere namen komen uit
    de tekst van het ticket: namen met een liggend streepje, met hoofdletters middenin of met een extensie. Een
    document (.md) telt niet mee: dat wordt overal genoemd, om andere redenen."""
    files = []
    for path in ticket.get("files") or []:
        folder = path.endswith("/") or not re.search(r"\.\w{1,8}$", path)
        name = path.rstrip("/") if folder else path.rsplit("/", 1)[-1]
        if len(name) > 3 and name not in files and not any(ch in name for ch in "*?[") and not name.lower().endswith(".md"):
            files.append(name)
    body = "\n".join(text for key, text in (ticket.get("sections") or {}).items() if key != "geraakte bestanden")
    terms = []
    for hit in TERM.finditer(body):
        word = hit.group(0)
        if len(word) > 4 and word not in terms and word not in files and not re.fullmatch(r"[\d.,_]+", word) \
                and not word.lower().endswith(".md"):
            terms.append(word)
    return files, terms


def _mention(names: list[str]):
    """Een patroon dat een van deze namen als heel woord vindt; None zonder namen."""
    if not names:
        return None
    return re.compile(r"(?<![A-Za-z0-9_])(?:" + "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
                      + r")(?![A-Za-z0-9_])")


def _later_first(stamp: str) -> str:
    """Een sleutel die bij oplopend sorteren het laatste moment eerst zet."""
    return "".join(chr(ord("9") - ord(ch) + ord("0")) if ch.isdigit() else ch for ch in stamp)


def _touches(listed: str, changed: str) -> bool:
    """Wijzigde een run ('changed', een regel uit changed.json) een bestand dat het ticket noemt ('listed')? Ja bij
    hetzelfde pad, bij een wijziging binnen een map die het ticket noemt, en bij een kale bestandsnaam met dezelfde
    naam. Niet andersom: een run die een hele map nieuw aanmaakte (changed.json noemt dan alleen de map) heeft de
    bestanden die er later bij kwamen niet gemaakt."""
    listed, changed = listed.lower().strip("/"), changed.lower().strip("/")
    if listed == changed or changed.startswith(listed + "/"):
        return True
    return "/" not in listed and listed == changed.rsplit("/", 1)[-1]


def _group(ticket: dict, done: dict, items: list[dict]) -> list[str]:
    """De afgeronde tickets van dezelfde epic en hetzelfde stadium (zonder stadium: van dezelfde epic zonder
    stadium), in de volgorde waarin ze afgerond zijn."""
    if not ticket.get("epic"):
        return []
    same = [t["id"] for t in items if t["epic"] == ticket["epic"] and t["stage"] == ticket.get("stage", 0)
            and t["id"] != ticket["id"] and t["id"] in done]
    return sorted(same, key=lambda tid: (done[tid]["when"], tid))


def sources(profile: dict, ticket: dict, done: dict, limit: int, items: list[dict] | None = None) -> list[dict]:
    """De eerdere tickets waar dit ticket op voortbouwt, de belangrijkste eerst: [{"id", "score", "why", "run"}].
    Alleen tickets met een geslaagde run ('done', zie finished). Hoe zwaar wat telt:
      100  staat in 'na' van dit ticket
       60  wordt in de tekst van het ticket genoemd (T-021, of 'taak 12' via de lijst 'Taken' van de epic)
     3-40  wijzigde een bestand dat dit ticket noemt: 30 gedeeld door het aantal tickets dat dat bestand wijzigde,
           plus 10 voor het laatste dat het deed (dat kent het bestand zoals het nu is)
     7-15  een voorganger van een voorganger (2, 3 of 4 stappen terug)
       12  het laatst afgeronde ticket van dezelfde epic en hetzelfde stadium
    """
    name, own = profile["name"], ticket["id"]
    items = work.tickets(name) if items is None else items
    by_id = {t["id"]: t for t in items}
    found: dict = {}

    def add(tid: str, score: int, why: str) -> None:
        if tid != own and tid in done:
            entry = found.setdefault(tid, {"id": tid, "score": 0, "why": [], "run": done[tid]})
            entry["score"] += score
            if why and why not in entry["why"]:
                entry["why"].append(why)

    for tid in ticket.get("after") or []:
        add(tid, 100, "comes right before this ticket")
    body = ticket.get("body") or ""
    named = set(re.findall(notes.TICKET, body))
    epic = next((e for e in work.epics(name) if e["id"] == ticket.get("epic")), None) if ticket.get("epic") else None
    order = re.findall(rf"^\s*[-*]\s*({notes.TICKET})\b", epic["sections"].get("taken", ""), re.M) if epic else []
    for number in TASK.findall(body):
        if 0 < int(number) <= len(order):
            named.add(order[int(number) - 1])
    for tid in sorted(named):
        add(tid, 60, "named in the ticket")
    shared: dict = {}
    for path in ticket.get("files") or []:
        if _is_shared(profile, path):
            continue
        who = sorted((tid for tid, run in done.items() if tid != own and any(_touches(path, c) for c in run["changed"])),
                     key=lambda tid: (done[tid]["when"], tid))
        for tid in who:
            add(tid, round(30 / len(who)) + (10 if tid == who[-1] else 0), "")
            shared.setdefault(tid, []).append(path)
    for tid, paths in shared.items():
        found[tid]["why"].append("changed " + ", ".join(f"`{p}`" for p in paths[:2])
                                 + (f" and {len(paths) - 2} more of this ticket's files" if len(paths) > 2 else ""))
    seen, level, depth = set(ticket.get("after") or []) | {own}, list(ticket.get("after") or []), 1
    while level and depth < 4:
        depth += 1
        level = sorted({d for t in level for d in (by_id.get(t) or {}).get("after", []) if d not in seen})
        seen.update(level)
        for tid in level:
            add(tid, STEPS // depth, f"{depth} steps before this ticket")
    group = _group(ticket, done, items)
    for place, tid in enumerate(reversed(group[-len(LATEST):] if LATEST else [])):
        add(tid, LATEST[place], "the latest finished ticket of this stage")
    ranked = sorted(found.values(), key=lambda e: (-e["score"], _later_first(e["run"]["when"]), e["id"]))
    return ranked[:max(0, limit)]


# --- beslissingen ----------------------------------------------------------------------------------------------------

def _weight(count: int, top: int) -> int:
    """Hoe zwaar een naam telt die in 'count' beslissingen voorkomt: een naam die overal staat, zegt weinig."""
    return top if count <= 5 else top // 2 if count <= 15 else top // 4


def decisions(profile: dict, ticket: dict, picked: list[dict], below: int = 0,
              given: dict | None = None) -> tuple[list[dict], dict]:
    """De beslissingen die bij dit ticket passen, de beste eerst, en alle rijen op nummer:
    ([{"number", "ticket", "cells", "score", "named", "why", "marks", "later"}], {nummer: rij}). 'later': de
    nummers van latere rijen die in eigen woorden zeggen iets met deze rij te doen (vervangen, verbeteren,
    tegenspreken). below: alleen rijen met een lager nummer; daarmee is na te rekenen wat een ticket gekregen zou
    hebben. given: van welk ticket een nummer is (zie owners).

    Hoe zwaar wat telt: een bestandsnaam van het ticket in de rij 4 (2 of 1 als veel rijen die naam noemen; hoogstens
    twee namen), een andere naam uit de tekst van het ticket 2 (1 of 0; hoogstens drie), en 3, 2 of 1 als de rij van
    het eerste, tweede of een later ticket uit 'picked' komt. 'named' is het deel van de score dat van namen komt:
    alleen een rij met NAMED of meer komt als hele rij in het blok, de andere rijen van de tickets uit 'picked' met
    hun eerste woorden. Een rij onder MIN_SCORE die niet van zo'n ticket is, komt er niet in."""
    cfg = notes.config(profile)
    if not cfg or not cfg["decisions"]:
        return [], {}
    try:
        lines = notes._load(Path(profile["root"]) / cfg["decisions"]["file"])["lines"]
    except ValueError:
        return [], {}
    rows, _ = notes._rows(lines)
    if below:
        rows = [row for row in rows if row["number"] < below]
    count: dict = {}
    for row in rows:
        count[row["number"]] = count.get(row["number"], 0) + 1
    marks: dict = {}
    later: dict = {}
    for (does, other), kind in sorted(notes._links(rows).items()):
        later.setdefault(other, []).append(does)
        marks.setdefault(other, []).append(f"{notes.LINKS[kind][2]} #{does}")
        marks.setdefault(does, []).append(f"{notes.LINKS[kind][1]} #{other}")
    files, terms = _names(ticket)
    in_files, in_terms = _mention(files), _mention(terms)
    texts = [" ".join(row["cells"]).replace("`", "") for row in rows]
    seen: dict = {}
    for text in texts:
        for name in set(in_files.findall(text) if in_files else []) | set(in_terms.findall(text) if in_terms else []):
            seen[name] = seen.get(name, 0) + 1
    weight = {entry["id"]: 3 - min(i, 2) for i, entry in enumerate(picked)}
    scored, by_number = [], {}
    for row, text in zip(rows, texts):
        cell = row["cells"][0] if row["cells"] else ""
        item = {"number": row["number"], "ticket": _ticket_of(row, given or {}), "cells": row["cells"], "score": 0,
                "why": "", "later": sorted(set(later.get(row["number"], []))),
                "marks": marks.get(row["number"], []) + (["number used twice"] if count[row["number"]] > 1 else [])}
        by_number.setdefault(row["number"], item)
        hit_files = sorted(set(in_files.findall(text)) if in_files else [], key=lambda n: (-_weight(seen[n], 4), n))
        hit_terms = sorted(set(in_terms.findall(text)) if in_terms else [], key=lambda n: (-_weight(seen[n], 2), n))
        named = sum(_weight(seen[n], 4) for n in hit_files[:2]) + sum(_weight(seen[n], 2) for n in hit_terms[:3])
        score = named + weight.get(item["ticket"], 0)
        why = [f"names `{n}`" for n in (hit_files[:2] + hit_terms[:2])[:2]] or [f"from {item['ticket']}"]
        if score >= MIN_SCORE or item["ticket"] in weight:
            scored.append({**item, "score": score, "named": named, "why": ", ".join(why)})
    scored.sort(key=lambda r: (-r["score"], -r["number"]))
    return scored, by_number


def _row_text(row: dict, cols: list[str]) -> str:
    """Een hele rij op één regel: nummer, ticket, merken, dan de kolommen met hun naam."""
    cells = [re.sub(r"\s+", " ", c).strip() for c in row["cells"]]
    first = cells[0] if cells else ""
    if row["ticket"]:
        first = re.sub(rf"^{re.escape(row['ticket'])}\s*(?:\([^)]*\))?\s*[:,]\s+", "", first)
        first = re.sub(rf"\s*\({re.escape(row['ticket'])}\)\.?$", "", first)
    rest = [f"{cols[i] if i < len(cols) else 'Note'}: {c}" for i, c in enumerate(cells[1:], start=1) if c]
    head = f"#{row['number']}" + (f" ({row['ticket']})" if row["ticket"] else "")
    marks = f" [{'; '.join(row['marks'])}]" if row["marks"] else ""
    return f"- {head}{marks}: {first}" + "".join(f" | {r}" for r in rest)


def _hook_text(row: dict) -> str:
    """Een rij met alleen haar eerste woorden, zoals de index haar toont."""
    ticket, words = notes._hook(row["cells"][0] if row["cells"] else "", notes.HOOK)
    ticket = row["ticket"] or ticket
    return (f"- #{row['number']}" + (f" ({ticket})" if ticket else "")
            + (f" [{'; '.join(row['marks'])}]" if row["marks"] else "") + f": {words}")


# --- waar meer staat -------------------------------------------------------------------------------------------------

def pointers(profile: dict, ticket: dict, patterns: list[str], limit: int = 2) -> list[dict]:
    """Documenten van het project die de bestanden van dit ticket noemen, met de koppen waaronder dat gebeurt:
    [{"file", "kb", "places": [(regel van de kop, kop, namen)]}], het document met de meeste namen eerst."""
    root = Path(profile["root"])
    wanted = _mention(_names(ticket)[0])
    if not wanted:
        return []
    docs = set()
    for pattern in patterns:
        try:
            docs.update(p for p in root.glob(pattern) if p.is_file())
        except (NotImplementedError, ValueError, OSError):
            continue                                        # een patroon dat geen pad binnen de projectmap is
    out = []
    for path in sorted(docs):
        rel = path.relative_to(root).as_posix()
        if _is_shared(profile, rel):
            continue
        try:
            doc = notes._load(path)
        except ValueError:
            continue
        heads = dict(notes._headings(doc["lines"]))
        places: dict = {}
        title, at = "", 0
        for i, line in enumerate(doc["lines"]):
            if i in heads:
                title, at = line.strip().lstrip("#").strip(), i + 1
                continue
            for name in wanted.findall(line.replace("\\", "/")):
                places.setdefault((at, title), {})
                places[(at, title)][name] = places[(at, title)].get(name, 0) + 1
        if places:
            ranked = sorted(places.items(), key=lambda kv: (-len(kv[1]), -sum(kv[1].values()), kv[0][0]))
            out.append({"file": rel, "kb": round(len(doc["raw"]) / 1024), "sections": len(places),
                        "names": len({n for found in places.values() for n in found}),
                        "places": [(at, title, sorted(found)) for (at, title), found in ranked]})
    out.sort(key=lambda d: (-d["names"], -d["sections"], d["file"]))
    return out[:limit]


# --- het blok ----------------------------------------------------------------------------------------------------------

def _fit(header: str, lines: list[str], room: int, skip: bool = True) -> list[int]:
    """Welke regels (hun plaats in 'lines') met hun opschrift binnen 'room' tekens passen, van voren af. skip: een
    regel die niet past overslaan en de volgende proberen; anders stopt het daar."""
    kept, used = [], len(header) + 1
    for place, line in enumerate(lines):
        if used + len(line) + 1 > room:
            if skip:
                continue
            break
        kept.append(place)
        used += len(line) + 1
    return kept


def build(profile: dict, ticket: dict, before: str = "", below: int = 0) -> dict | None:
    """Het contextpakket van dit ticket: {"text", "chars", "picked", "tickets", "lessons", "decisions", "more",
    "stage", "docs", "sizes"}; None als het profiel er geen vraagt of er niets te melden is. before, below: wat
    het ticket gekregen zou hebben met alleen de runs van vóór dat moment en de beslissingen onder dat nummer."""
    cfg = config(profile)
    if not cfg:
        return None
    # Elke ticketsessie krijgt de lijst van tickets en de tools om op te zoeken (lookup_config, standaard): daarom
    # blijven de beslissingen (het zwakste deel: zelden opgezocht) en de regels van het stadium (die staan in de
    # lijst) uit het blok.
    lean = bool(lookup_config(profile))
    root = Path(profile["root"])
    ncfg = notes.config(profile)
    log = ncfg["decisions"]["file"] if ncfg and ncfg["decisions"] else ""
    index = notes.index_of(ncfg) if ncfg else ""
    index = index if index and (root / index).is_file() else ""
    progress = ncfg["progress"] if ncfg and ncfg["progress"] else None
    items = work.tickets(profile["name"])
    by_id = {t["id"]: t for t in items}
    done = finished(profile["name"], before)
    done.pop(ticket["id"], None)
    picked = sources(profile, ticket, done, cfg["tickets"], items)
    group = _group(ticket, done, items)
    scored, by_number = decisions(profile, ticket, picked, below, owners(done))
    files, terms = _names(ticket)
    budget = cfg["chars"]

    head = (f"Context pack for {ticket['id']}: what earlier tickets decided and built where this ticket works. The "
            "harness put it together from the notes of earlier tickets"
            + (f" and from `{log}`" if log else "")
            + ", choosing by the files and names in this ticket; no model wrote or checked it. Take it as a starting "
            "point, not as the whole picture: where it and the code differ, the code decides"
            + (f". To find more, start at the top of `{index}`." if index
               else f". To find more, search `{log}`." if log else ".")
            + (f" Decisions are not copied into this block: search `{log}` for the names this ticket touches, or "
               "ask ticket_summary for those of one ticket." if lean and log else ""))
    left = budget - len(head)                               # wat er nog bij kan; elk deel kost zijn tekst plus een witregel

    def part(header: str, lines: list[str], share: str, skip: bool = True) -> tuple[str, list[int]]:
        """Een deel van het blok: het opschrift en de regels die binnen zijn aandeel en binnen de rest passen."""
        nonlocal left
        kept = _fit(header, lines, min(int(budget * SHARE[share]) + len(header), left - 2), skip)
        if not kept:
            return "", []
        text = header + "\n" + "\n".join(lines[i] for i in kept)
        left -= len(text) + 2
        return text, kept

    # Waar de bestanden van dit ticket beschreven staan. Klein; als eerste, zodat de rest weet wat er over is.
    where = []
    for doc in pointers(profile, ticket, cfg["docs"]) if cfg["docs"] else []:
        places = [f"line {at} \"{_cut(title, 60)}\"" if at else "the top"       # de vier beste, in de volgorde van het document
                  for at, title, _ in sorted(doc["places"][:4])]
        where.append(f"- `{doc['file']}` ({doc['kb']} KB): " + "; ".join(places)
                     + (f"; and {len(doc['places']) - 4} more sections" if len(doc["places"]) > 4 else ""))
    where_text, kept = part("Where this ticket's files are described. Read those sections (Read with offset and limit) "
                            "rather than the whole document:", where, "docs")
    where = [where[i] for i in kept]

    # De eerdere tickets van dezelfde epic en hetzelfde stadium: één regel elk. De laatste gaan voor als niet alles past.
    numbers: dict = {}
    for number, row in sorted(by_number.items()):
        if row["ticket"]:
            numbers.setdefault(row["ticket"], []).append(number)
    lines = [f"- {tid}: " + _cut((by_id.get(tid) or {}).get("meta", {}).get("titel", ""), 70)
             + (f" (decisions {notes._ranges(numbers[tid])})" if numbers.get(tid) else "") for tid in reversed(group)]
    where_group = (f"{ticket['epic']}, stage {ticket['stage']}" if ticket.get("stage") else ticket.get("epic", ""))
    notes_place = (f". Each has its notes in `{progress['file']}` under a heading that starts with `"
                   + progress["entry"].split("{ticket}")[0] + "<ticket>`") if progress else ""

    def stage_head(count: int) -> str:
        return ("The " + (f"{count} latest of the {len(group)} " if count < len(group) else "")
                + f"tickets of {where_group} finished before this one, oldest first"
                + (", with the numbers of their decisions" if any("(decisions " in x for x in lines[:count]) else "")
                + notes_place + ":")

    longest = max((stage_head(n) for n in range(1, len(lines) + 1)), key=len, default="")
    kept = [] if lean else _fit(longest, lines, min(int(budget * SHARE["stage"]) + len(longest), left - 2), skip=False)
    stage_text = (stage_head(len(kept)) + "\n" + "\n".join(reversed([lines[i] for i in kept]))) if kept else ""
    left -= len(stage_text) + 2 if stage_text else 0

    # De tickets waar dit ticket op voortbouwt: het begin van hun notities en wat ze niet controleerden. Past een
    # ticket niet in zijn geheel, dan alleen het begin van zijn notities.
    header = "Tickets this one builds on (why each is listed stands in brackets):"
    told, lines, room = [], [], min(int(budget * SHARE["sources"]), left - 2 - len(header)) - 1
    for entry in picked:
        found = read_notes(entry["run"])
        own_notes = notes.path_of(ncfg, {"id": entry["id"]}) if ncfg else ""
        wrote = [f for f in entry["run"]["changed"]
                 if f.lower().endswith(".md") and not _is_shared(profile, f) and not work._same(f, own_notes or "-")]
        lead = (f"- {entry['id']} ({'; '.join(entry['why'])}), from {found.get('from') or 'its run'}:"
                + (f" {_cut(found['lead'], LEAD_CHARS)}" if found else " nothing was written down."))
        whole_item = (lead + ("\n  Not checked or not done: " + _cut(" ".join(found["unchecked"]), UNCHECKED_CHARS)
                              if found.get("unchecked") else "")
                      + ("\n  It wrote: " + ", ".join(f"`{f}`" for f in wrote[:3])
                         + (f" and {len(wrote) - 3} more" if len(wrote) > 3 else "") if wrote else ""))
        for text in (whole_item, lead):
            if len(text) + 1 <= room:
                lines.append(text)
                told.append(entry["id"])
                room -= len(text) + 1
                break
    notes_text = header + "\n" + "\n".join(lines) if lines else ""
    left -= len(notes_text) + 2 if notes_text else 0

    # Lessen uit de notities van eerdere tickets: eerst die van de tickets hierboven, dan die een naam uit dit
    # ticket noemen, dan de laatste eerst.
    wanted = _mention(files + terms)
    pool, rank = [], {entry["id"]: i for i, entry in enumerate(picked)}
    for tid in dict.fromkeys([e["id"] for e in picked] + group):
        for lesson in read_notes(done[tid]).get("lessons", []):
            hits = len(set(wanted.findall(lesson.replace("`", "")))) if wanted else 0
            pool.append((rank.get(tid, 99), -hits, _later_first(done[tid]["when"]), tid, lesson))
    pool.sort()
    lesson_text, kept = part("Lessons earlier tickets wrote down about working here (each from that ticket's notes; one "
                             "can be out of date):", [f"- {tid}: {_cut(lesson, LESSON_CHARS)}" for *_, tid, lesson in pool],
                             "lessons")
    lessons = [pool[i][3] for i in kept]

    # Beslissingen, tot het budget op is. Een hele rij voor wat een naam uit het ticket noemt; de andere rijen van de
    # tickets hierboven met alleen hun eerste woorden. Een rij met een latere rij erover komt er alleen samen mee in.
    cols = ["Decision"] + (notes.columns(ncfg, root) if log else [])[1:]
    intro = (f"Decisions that bear on this ticket, as whole rows of `{log}`: number, the ticket it came from, then "
             "the columns. A mark in brackets is there only where one of the two rows says so in its own words.")
    short = ("Other decisions of the tickets above, and ones that matched but were too long: first words only. "
             f"Before you rely on one, read the whole row: search `{log}` for the line that starts with "
             "`| <number> |`.")
    chosen, rest, taken = [], [], set()
    if lean:
        scored = []                                     # zie boven: de sessie zoekt een beslissing zelf op
    room = left - len(intro) - 3
    whole = [r for r in scored if r["named"] >= NAMED]
    # Ruimte die overblijft voor de regels met de eerste woorden: twee vijfde als er rijen zijn die alleen zo komen,
    # anders een vijfde als niet elke hele rij past.
    aside = (min(room * 2 // 5, 1800) if len(whole) < len(scored)
             else min(room // 5, 1400) if sum(len(_row_text(r, cols)) + 1 for r in whole) > room else 0)
    full = room - aside
    for row in scored:
        if row["number"] in taken:
            continue
        with_later = [row] + [by_number[n] for n in row["later"] if n in by_number and n not in taken]
        texts = [_row_text(r, cols) for r in with_later]
        size = sum(len(t) + 1 for t in texts)
        if row["named"] < NAMED or max(len(t) for t in texts) > ROW_CHARS or size > full:
            rest.append(row)
            continue
        chosen += [{"number": r["number"], "text": t} for r, t in zip(with_later, texts)]
        taken.update(r["number"] for r in with_later)
        full -= size
    chosen.sort(key=lambda r: r["number"])
    dec_text = intro + "\n" + "\n".join(r["text"] for r in chosen) if chosen else ""
    left -= len(dec_text) + 2 if dec_text else 0
    hooks: dict = {}
    room = left - len(short) - 3
    for row in rest:
        if len(hooks) >= HOOKS:
            break
        with_later = [r for r in [row] + [by_number[n] for n in row["later"] if n in by_number]
                      if r["number"] not in taken and r["number"] not in hooks]
        made = {r["number"]: _hook_text(r) for r in with_later}
        size = sum(len(t) + 1 for t in made.values())
        if row["number"] in taken or row["number"] in hooks or not made or size > room:
            continue
        hooks.update(made)
        room -= size
    hook_text = short + "\n" + "\n".join(hooks[n] for n in sorted(hooks)) if hooks else ""
    left -= len(hook_text) + 2 if hook_text else 0
    parts = [p for p in (notes_text, lesson_text, dec_text, hook_text, stage_text, where_text) if p]
    if not parts:
        return None                                         # niets gevonden: geen blok
    text = "\n\n".join([head] + parts)
    if len(text) > budget:
        raise ValueError(f"het blok is {len(text)} tekens, meer dan de {budget} van 'chars'")   # hoort niet te kunnen
    return {"text": text, "chars": len(text), "picked": [e["id"] for e in picked], "tickets": told,
            "lessons": lessons, "decisions": [r["number"] for r in chosen], "more": sorted(hooks),
            "stage": len(stage_text.splitlines()) - 1 if stage_text else 0, "docs": where,
            "sizes": {"head": len(head), "tickets": len(notes_text), "lessons": len(lesson_text),
                      "decisions": len(dec_text), "more": len(hook_text), "stage": len(stage_text),
                      "docs": len(where_text)}}


def session_block(profile: dict, ticket: dict) -> str:
    """Het blok voor de prompt van een ticketsessie; leeg als het profiel er geen vraagt of er niets te melden is.
    Het pakket is een hulpmiddel: een fout bij het samenstellen houdt een run niet tegen. Dan is er geen blok en
    staat de reden op stderr."""
    if not config(profile):
        return ""
    try:
        made = build(profile, ticket)
    except Exception as exc:                                # noqa: BLE001 (zie hierboven)
        print(f"Contextpakket voor {ticket.get('id', '?')} niet gemaakt: {type(exc).__name__}: {exc}", file=sys.stderr)
        return ""
    return made["text"] if made else ""
