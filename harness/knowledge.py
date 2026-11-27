"""Waar het onderzoek staat en wie het te lezen krijgt: de planner en de sessie van een ticket.

Het onderzoek zelf doet research.py. Dit bestand kent alleen de documenten:

  kennis/<project>/                              de dossiers van het project (tags.json, <tag>.md, fundament.md)
  tickets/<project>/bijlagen/<epic>/onderzoek-<tag>.md   eenmalig onderzoek voor één epic, bij de bijlagen van die epic
  tickets/<project>/bijlagen/<ticket>/           wat de eigenaar zelf bij een ticket gaf (pagina Ticket toevoegen)

Een ticket noemt in zijn kop de tags waar het aan raakt (`tags:`). De sessie van dat ticket krijgt de dossiers van
die tags te lezen: een verwijzing in haar prompt en de map erbij als leesmap. Met de bijlagen van het ticket gaat
het net zo. De planner krijgt de lijst van alle dossiers van het project en het fundament. Dit bestand hangt van geen ander deel van de harness af dan common, zodat
run.py, planner.py en research.py het alle drie kunnen gebruiken.
"""
from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

from common import HOME

RESERVED = {"index", "fundament", "tags"}
EPIC_PREFIX = "onderzoek-"          # zo begint de naam van een dossier dat voor één epic is geschreven
EPIC_TOPICS = 4                     # hoogstens zoveel onderwerpen stelt de planner voor het onderzoek van een epic voor


def knowledge_dir(project: str) -> Path:
    return HOME / "kennis" / project


def epic_docs_dir(project: str, epic_id: str) -> Path:
    """De bijlagen van een epic; dezelfde map als planner.docs_dir."""
    return HOME / "tickets" / project / "bijlagen" / epic_id


def read_tags(project: str) -> dict:
    """De tags van een project die een dossier hebben, en wanneer het fundament is geschreven."""
    try:
        data = json.loads((knowledge_dir(project) / "tags.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    tags = [t for t in data.get("tags") or [] if isinstance(t, dict) and t.get("slug")]
    return {"tags": tags, "fundament": data.get("fundament") if isinstance(data.get("fundament"), dict) else {}}


def plain(name: str) -> str:
    """Een naam zoals hij vergeleken wordt: kleine letters, cijfers en streepjes."""
    text = unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")


def slug_of(name: str, taken: set[str]) -> str:
    """Een bestandsnaam voor een tag: kleine letters, cijfers en streepjes, nog niet in gebruik."""
    base = plain(name)[:40].strip("-") or "tag"
    if base in RESERVED:
        base += "-tag"
    slug, count = base, 2
    while slug in taken:
        slug, count = f"{base}-{count}", count + 1
    return slug


def clean_tags(raw, limit: int) -> list[dict]:
    """Een voorstel van een sessie in vaste vorm: tags zonder naam of met een dubbele naam vallen weg."""
    found, seen = [], set()
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        name = " ".join(str(item.get("naam") or "").replace(",", " ").split())[:60]
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        found.append({"naam": name,
                      "afbakening": " ".join(str(item.get("afbakening") or "").split()),
                      "waarom": " ".join(str(item.get("waarom") or "").split()),
                      "vragen": [" ".join(str(q).split()) for q in item.get("vragen") or [] if str(q).strip()]})
    return found[:max(1, int(limit))]


def tags_text(tags: list[dict]) -> str:
    """Een genummerde lijst van tags met afbakening, reden en vragen, voor de eigenaar."""
    rows = []
    for number, tag in enumerate(tags, start=1):
        rows.append(f"{number}. {tag['naam']}: {tag.get('afbakening', '')}"
                    + (f"\n   Waarom: {tag['waarom']}" if tag.get("waarom") else "")
                    + "".join(f"\n   - {q}" for q in tag.get("vragen") or []))
    return "\n".join(rows)


def header_of(path: Path) -> dict:
    """De regels tussen --- en --- bovenaan een dossier."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {}
    found = re.match(r"^\s*---\s*\n(.*?)\n---\s*\n", text, re.S)
    head = {}
    for line in found.group(1).splitlines() if found else []:
        if ":" in line:
            key, value = line.split(":", 1)
            head[key.strip().lower()] = value.strip()
    return head


def epic_dossiers(project: str, epic_id: str) -> list[dict]:
    """De dossiers die voor één epic zijn geschreven: naam van de tag, bestandsnaam zonder voorvoegsel, pad."""
    folder = epic_docs_dir(project, epic_id) if epic_id else None
    if not folder or not folder.is_dir():
        return []
    found = []
    for path in sorted(folder.glob(f"{EPIC_PREFIX}*.md")):
        head = header_of(path)
        slug = path.stem[len(EPIC_PREFIX):]
        found.append({"naam": head.get("tag") or slug, "slug": slug, "afbakening": head.get("afbakening", ""),
                      "datum": head.get("datum", ""), "path": path})
    return found


def ticket_docs(profile: dict, ticket: dict) -> list[dict]:
    """De dossiers bij de tags van een ticket: eerst die van het project, dan die van zijn epic. Een tag zonder
    dossier telt niet mee."""
    wanted = {plain(t) for t in ticket.get("tags") or [] if plain(t)}
    if not wanted:
        return []
    name, found, seen = profile["name"], [], set()
    for tag in read_tags(name)["tags"]:
        path = knowledge_dir(name) / str(tag.get("bestand") or f"{tag['slug']}.md")
        if {plain(tag["naam"]), tag["slug"]} & wanted and path.is_file():
            found.append({"naam": tag["naam"], "path": path, "soort": "project"})
            seen.add(plain(tag["naam"]))
    for doc in epic_dossiers(name, ticket.get("epic", "")):
        if {plain(doc["naam"]), doc["slug"]} & wanted and plain(doc["naam"]) not in seen:
            found.append({"naam": doc["naam"], "path": doc["path"], "soort": "epic"})
    return found


def ticket_files_dir(project: str, ticket_id: str) -> Path | None:
    """De bijlagen van een ticket: wat de eigenaar er zelf bij gaf. Dezelfde plek als bij een epic
    (planner.docs_dir met het id van het ticket); None bij een id dat geen mapnaam kan zijn."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", str(ticket_id or "")):
        return None
    return HOME / "tickets" / project / "bijlagen" / ticket_id


def ticket_files(project: str, ticket_id: str) -> list[Path]:
    folder = ticket_files_dir(project, ticket_id)
    return sorted(p for p in folder.iterdir() if p.is_file()) if folder and folder.is_dir() else []


def session_rule(profile: dict, ticket: dict) -> str:
    """Het blok in de prompt van een ticketsessie dat naar de dossiers van haar tags en naar de bijlagen van het
    ticket wijst; leeg als er geen van beide is."""
    parts = []
    docs = ticket_docs(profile, ticket)
    if docs:
        parts.append("Background research for this ticket. Read these files before you design or change anything; "
                     "each one starts with a short list of rules, the rest explains them and names the sources:\n"
                     + "\n".join(f"- {doc['naam']}: {doc['path'].as_posix()}" for doc in docs) + "\n"
                     "Follow the rules that apply to what this ticket changes. Where a rule contradicts the ticket, the "
                     "ticket decides; say in your summary which rule you set aside and why. You can read these files "
                     "and not change them.")
    files = ticket_files(profile["name"], ticket.get("id", ""))
    if files:
        parts.append("Files the owner attached to this ticket. They belong to the request: open them before you "
                     "design or change anything, and use what they show (a design, an example, a log, data):\n"
                     + "\n".join(f"- {p.as_posix()}" for p in files) + "\n"
                     "Where a file and the ticket text disagree, the ticket text decides; say so in your summary. You "
                     "can read these files and not change them. If the work needs one of them inside the project, "
                     "copy it there.")
    return "\n\n".join(parts)


def session_dirs(profile: dict, ticket: dict) -> list[Path]:
    """De mappen buiten de projectmap die een ticketsessie daarvoor moet kunnen lezen."""
    dirs = [doc["path"].parent for doc in ticket_docs(profile, ticket)]
    if ticket_files(profile["name"], ticket.get("id", "")):
        dirs.append(ticket_files_dir(profile["name"], ticket["id"]))
    return list(dict.fromkeys(dirs))


def plan_rule(profile: dict) -> str:
    """Wat de planner over het onderzoek van het project te lezen krijgt: het fundament en de lijst van dossiers.
    Leeg als het project geen dossiers heeft."""
    name = profile["name"]
    data, folder = read_tags(name), knowledge_dir(name)
    rows = [f"- {t['naam']}: {t.get('afbakening', '')} ({(folder / t['bestand']).as_posix()})"
            for t in data["tags"] if (folder / str(t.get("bestand", ""))).is_file()]
    if not rows:
        return ""
    base = folder / "fundament.md"
    return ("Research for this project, as plain documents outside the project folder (you can read them). "
            + (f"Read the foundation first: {base.as_posix()}. Then open" if base.is_file() else "Open")
            + " the dossier of every topic this work touches; a dossier starts with its rules.\n" + "\n".join(rows))


def plan_dirs(profile: dict) -> list[Path]:
    folder = knowledge_dir(profile["name"])
    return [folder] if read_tags(profile["name"])["tags"] and folder.is_dir() else []
