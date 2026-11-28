"""Een nieuw project aanmaken: het profiel in projects/ en, als dat gevraagd wordt, een lege projectmap.

  python harness/harness.py project NAAM --root MAP "Wat het project is" [--doc PAD] [--research [--depth beknopt]]

Het profiel is zo klein mogelijk: de projectmap (`root`) en de beschrijving (`description`); voor al het andere
gelden de standaardwaarden uit common.py. Een bestaand profiel wordt nooit overschreven. De poort, `allowed_tools`,
`plan_context` en de beschermde bestanden stel je daarna zelf in (zie todo()).

Met onderzoek begint daarna het gesprek over de tags van research.py, met de beschrijving als verzoek: alles wat
daarop volgt (vragen, tags, onderzoek, fundament) is dat bestaande gesprek.

Deze module schrijft alleen projects/<naam>.json en maakt hooguit de projectmap aan die de eigenaar noemt, met de
mappen erboven die er nog niet zijn (alle leeg). De pagina mag op het thuisnetwerk bediend worden (--lan control);
daarom worden naam en map hier streng gecontroleerd, vóórdat er iets geschreven wordt.
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

from common import DEFAULTS, HOME, RUNS

NAME_OK = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}")
# Namen die Windows voor apparaten gebruikt; als map of bestand zijn ze niet te gebruiken.
RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(10)), *(f"lpt{i}" for i in range(10))}
BAD_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
# De regels hierboven zijn die van Windows. Daarbuiten mag een map zo heten; alleen stuurtekens blijven geweigerd.
WINDOWS = sys.platform == "win32"
CONTROL_CHARS = re.compile(r"[\x00-\x1f]")
# Buiten Windows: de mappen van het systeem zelf. /tmp, /var, /opt, /mnt, /media en /run (aangekoppelde schijven)
# horen er niet bij: daar kan een project staan.
UNIX_SYSTEM_DIRS = ("/bin", "/boot", "/dev", "/etc", "/lib", "/lib32", "/lib64", "/proc", "/sbin", "/sys", "/usr")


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
    if WINDOWS and name in RESERVED:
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
    if not WINDOWS:
        for value in UNIX_SYSTEM_DIRS:
            for folder in (Path(value), Path(value).resolve()):    # /bin is vaak een koppeling naar /usr/bin
                if folder not in dirs:
                    dirs.append(folder)
        return dirs
    for key in ("SystemRoot", "windir", "ProgramFiles", "ProgramFiles(x86)", "ProgramW6432", "ProgramData"):
        value = os.environ.get(key)
        if value:
            try:
                dirs.append(Path(value).resolve())
            except OSError:
                pass
    return dirs


def example_root(name: str) -> str:
    """Een voorbeeld van een projectmap zoals dit systeem paden schrijft, voor een melding of een invulveld."""
    return f"C:\\Projecten\\{name}" if WINDOWS else f"{Path.home().as_posix()}/projecten/{name}"


def check_root(text: str) -> tuple[Path | None, bool, str]:
    """Controleert de projectmap die de eigenaar typte. Geeft (map, nieuw, foutmelding) terug; 'nieuw' = de map
    bestaat nog niet en de harness maakt haar aan. Er wordt hier niets geschreven.

    Toegestaan: een bestaande map, of een nieuwe map; de mappen erboven die er nog niet zijn maakt create() mee
    aan. Geweigerd: een pad dat niet volledig is, een netwerkpad, een schijf zelf of een schijf die er niet is, de
    map van de harness en alles daarbinnen of daarboven, de eigen gebruikersmap, de mappen van Windows en van
    programma's, en een map die samenvalt met (of binnen of boven) de map van een ander project. De controles
    gelden voor de projectmap zelf; de mappen erboven die nieuw zijn liggen op het pad daarnaartoe en zijn leeg.
    """
    raw = (text or "").strip().strip('"').strip()
    if not raw:
        return None, False, "Geef de projectmap."
    if raw.startswith(("\\\\", "//")):
        return None, False, "Een netwerkpad kan niet; geef een map op deze computer."
    if not WINDOWS and (raw == "~" or raw.startswith("~/")):
        raw = str(Path.home()) + raw[1:]                   # ~ is de gebruikersmap, zoals in een terminal
    path = Path(raw)
    if not path.is_absolute():
        if WINDOWS:
            return None, False, "Geef het volledige pad van de map, met de schijf erbij (bijvoorbeeld C:\\Projecten\\spel)."
        return None, False, (f"Geef het volledige pad van de map, vanaf / (bijvoorbeeld {example_root('spel')}); "
                             "~ voor je gebruikersmap mag ook.")
    parts = path.parts[1:]
    if any(p in ("..", ".") for p in parts):
        return None, False, "Een pad met . of .. kan niet; geef het pad zelf."
    for part in parts:
        if WINDOWS:
            bad = BAD_CHARS.search(part) or part != part.rstrip(" .") or part.split(".")[0].lower() in RESERVED
        else:
            bad = CONTROL_CHARS.search(part)
        if bad:
            return None, False, f"'{part}' kan geen naam van een map zijn."
    try:
        if path.exists():
            if not path.is_dir():
                return None, False, f"{path} is een bestand, geen map."
            root, new = path.resolve(strict=True), False
        else:
            base = path.parent                             # de diepste map op dit pad die er al is
            while not base.exists():
                if base.parent == base:
                    return None, False, f"De schijf {base} bestaat niet."
                base = base.parent
            if not base.is_dir():
                return None, False, f"{base} is een bestand, geen map."
            root, new = base.resolve(strict=True) / path.relative_to(base), True
    except OSError as exc:
        return None, False, f"Deze map is niet te lezen: {exc}"
    if root.parent == root:
        if WINDOWS:
            return None, False, "Een hele schijf kan geen projectmap zijn; kies een map daarin."
        return None, False, "De hoofdmap / kan geen projectmap zijn; kies een map daarin."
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
            if WINDOWS:
                return None, False, f"Een map van Windows of van programma's ({system}) kan geen projectmap zijn."
            return None, False, f"Een map van het systeem zelf ({system}) kan geen projectmap zijn."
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
    """Maakt het project: eerst alles controleren, dan de map (als die nieuw is, met de mappen erboven die er nog
    niet zijn), dan het profiel. Lukt een map of het profiel niet, dan verdwijnen de mappen weer die hier net zijn
    aangemaakt. Geeft (wat er gemaakt is, foutmelding) terug; 'made' daarin: de mappen die nieuw zijn."""
    name = (name or "").strip()
    error = check_name(name)
    if error:
        return {}, error
    root, new, error = check_root(root_text)
    if error:
        return {}, error
    data = profile_data(root, description)
    # Van boven naar beneden: de mappen op het pad die er nog niet zijn, met de projectmap als laatste.
    missing = [p for p in (*reversed(root.parents), root) if not p.exists()] if new else []
    info = {"name": name, "root": root, "new": new, "profile": profile_path(name), "data": data, "made": missing}
    if dry:
        return info, ""
    made = []
    try:
        for folder in missing:
            folder.mkdir()                                 # nooit over een bestaande map of een bestand heen
            made.append(folder)
        # Een verse installatie heeft nog geen map projects/: die ontstaat bij het eerste project.
        profile_path(name).parent.mkdir(exist_ok=True)
        # "x": het profiel wordt nooit overschreven, ook niet als het tussen controle en schrijven ontstond.
        with profile_path(name).open("x", encoding="utf-8", newline="\n") as handle:
            handle.write(profile_text(data))
    except OSError as exc:
        for folder in reversed(made):                      # alleen wat hier is aangemaakt, en alleen als het leeg is
            try:
                folder.rmdir()
            except OSError:
                break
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
