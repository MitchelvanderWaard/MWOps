"""Een nieuw project aanmaken: het profiel in projects/ en, als dat gevraagd wordt, één lege projectmap.

  python harness/harness.py project NAAM --root MAP "Wat het project is" [--doc PAD] [--research [--depth beknopt]]

Het profiel is zo klein mogelijk: de projectmap (`root`) en de beschrijving (`description`); voor al het andere
gelden de standaardwaarden uit common.py. Een bestaand profiel wordt nooit overschreven. De poort, `allowed_tools`,
`plan_context` en de beschermde bestanden stel je daarna zelf in (zie todo()).

Met onderzoek begint daarna het gesprek over de tags van research.py, met de beschrijving als verzoek: alles wat
daarop volgt (vragen, tags, onderzoek, fundament) is dat bestaande gesprek.

Deze module schrijft alleen projects/<naam>.json en maakt hooguit de ene projectmap aan die de eigenaar noemt (en
alleen de laatste map van dat pad). De pagina mag op het thuisnetwerk bediend worden (--lan control); daarom
worden naam en map hier streng gecontroleerd, vóórdat er iets geschreven wordt.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from common import DEFAULTS, HOME, RUNS

NAME_OK = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}")
# Namen die Windows voor apparaten gebruikt; als map of bestand zijn ze niet te gebruiken.
RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(10)), *(f"lpt{i}" for i in range(10))}
BAD_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def profiles_dir() -> Path:
    return HOME / "projects"


def profile_path(name: str) -> Path:
    return profiles_dir() / f"{name}.json"


def check_name(name: str) -> str:
    """Waarom deze naam niet kan ('' = goed). De naam wordt een bestandsnaam en een map in runs/, tickets/ en
    kennis/; een map met de resten van een oud project van die naam zou het nieuwe project meteen vullen."""
    if not name:
        return "Geef het project een naam."
    if not NAME_OK.fullmatch(name):
        return ("Een naam bestaat uit kleine letters, cijfers, - en _, begint met een letter of cijfer en is "
                "hoogstens 40 tekens lang.")
    if name in RESERVED:
        return f"'{name}' kan niet: Windows gebruikt die naam zelf."
    taken = {p.stem.lower() for p in profiles_dir().glob("*.json")}
    if name in taken:
        return f"Er is al een project met de naam {name} (projects/{name}.json)."
    for folder in (HOME / "tickets" / name, HOME / "kennis" / name, RUNS / name):
        if folder.exists():
            return (f"Er staan nog bestanden van een project met de naam {name} in {folder}. Kies een andere naam, "
                    "of ruim die map eerst zelf op.")
    return ""


def _inside(path: Path, base: Path) -> bool:
    return path == base or base in path.parents


def other_roots() -> list[tuple[str, Path]]:
    """De projectmappen van de bestaande profielen (ook als die map er niet meer is)."""
    found = []
    for file in sorted(profiles_dir().glob("*.json")):
        try:
            raw = json.loads(file.read_text(encoding="utf-8")).get("root")
        except (OSError, ValueError, AttributeError):
            continue
        if not raw:
            continue
        root = Path(raw)
        root = root if root.is_absolute() else HOME / root
        try:
            found.append((file.stem, root.resolve()))
        except OSError:
            continue
    return found


def system_dirs() -> list[Path]:
    dirs = []
    for key in ("SystemRoot", "windir", "ProgramFiles", "ProgramFiles(x86)", "ProgramW6432", "ProgramData"):
        value = os.environ.get(key)
        if value:
            try:
                dirs.append(Path(value).resolve())
            except OSError:
                pass
    return dirs


def check_root(text: str) -> tuple[Path | None, bool, str]:
    """Controleert de projectmap die de eigenaar typte. Geeft (map, nieuw, foutmelding) terug; 'nieuw' = de map
    bestaat nog niet en de harness maakt haar aan. Er wordt hier niets geschreven.

    Toegestaan: een bestaande map, of een nieuwe map waarvan de map erboven al bestaat (alleen die laatste map
    wordt aangemaakt). Geweigerd: een pad dat niet volledig is, een netwerkpad, een schijf zelf, de map van de
    harness en alles daarbinnen of daarboven, de eigen gebruikersmap, de mappen van Windows en van programma's, en
    een map die samenvalt met (of binnen of boven) de map van een ander project.
    """
    raw = (text or "").strip().strip('"').strip()
    if not raw:
        return None, False, "Geef de projectmap."
    if raw.startswith(("\\\\", "//")):
        return None, False, "Een netwerkpad kan niet; geef een map op deze computer."
    path = Path(raw)
    if not path.is_absolute():
        return None, False, "Geef het volledige pad van de map, met de schijf erbij (bijvoorbeeld C:\\Projecten\\spel)."
    parts = path.parts[1:]
    if any(p in ("..", ".") for p in parts):
        return None, False, "Een pad met . of .. kan niet; geef het pad zelf."
    for part in parts:
        if BAD_CHARS.search(part) or part != part.rstrip(" .") or part.split(".")[0].lower() in RESERVED:
            return None, False, f"'{part}' kan geen naam van een map zijn."
    try:
        if path.exists():
            if not path.is_dir():
                return None, False, f"{path} is een bestand, geen map."
            root, new = path.resolve(strict=True), False
        else:
            parent = path.parent
            if not parent.is_dir():
                return None, False, (f"De map {parent} bestaat niet. De harness maakt alleen de laatste map aan; "
                                     "maak de mappen erboven eerst zelf, of kies een andere plek.")
            root, new = parent.resolve(strict=True) / path.name, True
    except OSError as exc:
        return None, False, f"Deze map is niet te lezen: {exc}"
    if root.parent == root:
        return None, False, "Een hele schijf kan geen projectmap zijn; kies een map daarin."
    home = HOME.resolve()
    if _inside(root, home):
        return None, False, (f"De projectmap mag niet in de map van de harness liggen ({home}). Daar staan de "
                             "profielen, tickets en logs, en een sessie mag daar niets wijzigen.")
    if root in home.parents:
        return None, False, f"De projectmap mag de map van de harness ({home}) niet bevatten."
    user = Path.home().resolve()
    if root == user or root in user.parents:
        return None, False, "Je gebruikersmap (of een map daarboven) kan geen projectmap zijn; kies een map daarin."
    for system in system_dirs():
        if _inside(root, system):
            return None, False, f"Een map van Windows of van programma's ({system}) kan geen projectmap zijn."
    for name, other in other_roots():
        if _inside(root, other) or _inside(other, root):
            return None, False, (f"Deze map valt samen met de map van het project {name} ({other}), of ligt erin "
                                 "of erboven. Elk project heeft een eigen map.")
    return root, new, ""


def profile_data(root: Path, description: str) -> dict:
    """Het nieuwe profiel: alleen wat afwijkt van de standaard. De poort blijft leeg; die stel je zelf in."""
    data = {"root": root.as_posix()}
    if description.strip():
        data["description"] = description.strip()
    return data


def profile_text(data: dict) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def create(name: str, root_text: str, description: str = "", dry: bool = False) -> tuple[dict, str]:
    """Maakt het project: eerst alles controleren, dan de map (als die nieuw is), dan het profiel. Lukt het profiel
    niet, dan verdwijnt de map weer die hier net is aangemaakt. Geeft (wat er gemaakt is, foutmelding) terug."""
    name = (name or "").strip()
    error = check_name(name)
    if error:
        return {}, error
    root, new, error = check_root(root_text)
    if error:
        return {}, error
    data = profile_data(root, description)
    info = {"name": name, "root": root, "new": new, "profile": profile_path(name), "data": data}
    if dry:
        return info, ""
    made = False
    try:
        if new:
            root.mkdir()                                   # alleen de laatste map, en nooit over een bestaande heen
            made = True
        # Een verse installatie heeft nog geen map projects/: die ontstaat bij het eerste project.
        profile_path(name).parent.mkdir(exist_ok=True)
        # "x": het profiel wordt nooit overschreven, ook niet als het tussen controle en schrijven ontstond.
        with profile_path(name).open("x", encoding="utf-8", newline="\n") as handle:
            handle.write(profile_text(data))
    except OSError as exc:
        if made:
            try:
                root.rmdir()
            except OSError:
                pass
        if isinstance(exc, FileExistsError):
            return {}, (f"{exc.filename} bestaat al; er is niets overschreven." if exc.filename else
                        "Het profiel of de map bestaat al; er is niets overschreven.")
        return {}, f"Fout bij het schrijven: {exc}."
    return info, ""


def todo(profile: dict) -> list[str]:
    """Wat er nog met de hand in het profiel moet voordat tickets zinvol kunnen draaien (leeg = niets)."""
    items = []
    if not profile.get("gate"):
        items.append("De poort (gate) is leeg. Dan slaagt elk ticket: de harness draait geen enkele controle en telt "
                     "dat als geslaagd. Alleen de beschermde bestanden worden nog bewaakt, en in een map met git legt "
                     "de harness het werk daarna ook vast (auto_commit staat standaard aan). Zet er minstens de tests "
                     "of de build van het project in.")
    if not profile.get("allowed_tools"):
        items.append("allowed_tools is leeg. Een ticketsessie mag dan lezen en bestanden wijzigen, maar geen enkele "
                     "opdracht uitvoeren: geen tests, geen build, geen git.")
    if not profile.get("plan_context"):
        items.append("plan_context is leeg. De planner en de verkenning van het onderzoek lezen dan eerst CLAUDE.md "
                     "als die er is, en verder geen vaste bestanden.")
    if not profile.get("protected") and not profile.get("append_only"):
        items.append("protected is leeg. Een sessie mag dan elk bestand wijzigen, ook de tests waar de poort op "
                     "rekent.")
    return items


def defaults_text(profile: dict) -> str:
    """De standaardwaarden die een nieuw project krijgt, in één regel per onderdeel."""
    ladder = " en daarna ".join(f"{s['model']} ({s['effort']})" for s in profile["ladder"])
    conf = {**DEFAULTS["research"], **(profile.get("research") or {})}
    plan = profile["planner"]
    return (f"Tickets: {ladder}, plafond ${float(profile['budget_usd']):g} per sessie. "
            f"Planner: {plan['model']} ({plan['effort']}). "
            f"Onderzoek: {conf['model']} ({conf['effort']}), ${float(conf['budget_usd']):g} per sessie.")
