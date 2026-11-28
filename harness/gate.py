"""De poort: beschermde bestanden controleren en de build- en teststappen draaien.

De poort beslist of een ticket geslaagd is. Het oordeel van het model telt niet mee.

Een stap kan een 'select' hebben: dan draait hij na een ticket binnen een stadium alleen de controles die bij de
gewijzigde bestanden horen. De volledige stap draait bij het laatste ticket van het stadium en bij elk ticket
zonder stadium (zie work.gate_scope). Elke stap met een 'select' kan een eigen lijst van controles hebben; de
namen uit 'controles' van het ticket gaan naar de stap in wiens lijst ze staan (zie route). 'controles: geen'
zegt dat er gekeken is en dat geen bestaande controle bij de wijziging hoort.

Terwijl de poort draait, schrijft hij naast zijn logs `<prefix>_voortgang.json`: per stap of hij wacht, loopt,
slaagde of zakte. De pagina leest dat mee (zie Track en read_progress).
"""
from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import leaks
from common import HARNESS, HOME, stamp, trim


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _items(path: Path, key: str) -> dict:
    """Items van een JSON-lijst, per sleutel, in een vaste schrijfwijze."""
    data = json.loads(path.read_text(encoding="utf-8"))
    return {str(item.get(key)): json.dumps(item, sort_keys=True) for item in data if isinstance(item, dict)}


def snapshot(root: Path, profile: dict) -> dict:
    """Legt de toestand van de beschermde bestanden vast vóór de agent begint: die uit 'protected' en
    'append_only' van het profiel, en de controles uit de lijsten van de poort zelf (zie catalog_guard)."""
    files = {}
    for pattern in profile["protected"]:
        for path in root.glob(pattern):
            if path.is_file():
                files[path.relative_to(root).as_posix()] = _sha(path)
    extra, extra_lists = catalog_guard(root, profile)
    for rel in extra:
        files.setdefault(rel, _sha(root / rel))
    lists = {}
    for entry in profile["append_only"] + extra_lists:
        path = root / entry["file"]
        if path.is_file() and entry["file"] not in lists:
            lists[entry["file"]] = {"key": entry.get("key", "name"), "items": _items(path, entry.get("key", "name"))}
            files.pop(Path(entry["file"]).as_posix(), None)
    return {"files": files, "lists": lists}


def _tracked(root: Path, folder: str) -> set[str] | None:
    """De bestanden onder 'folder' die git volgt, als paden vanaf root. None als root geen git-map is."""
    try:
        proc = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "--", folder or "."],
                              capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    return {p for p in proc.stdout.decode("utf-8", "replace").split("\0") if p}


def catalog_guard(root: Path, profile: dict) -> tuple[list[str], list[dict]]:
    """De controles waar de poort op rekent, beschermd zonder dat het profiel ze apart noemt.

    Een stap met een lijst van controles in een map ('folder'): elk bestand dat al in die map staat (de controle
    zelf, haar script en wat de scripts delen). Een stap met één JSON-lijst ('file'): die lijst als append_only
    (nieuwe controles mogen erbij) en de scripts die de controles noemen. Nieuwe bestanden mogen altijd. In een
    git-map telt alleen wat git volgt: een controle die een eerdere, niet geslaagde run van hetzelfde ticket
    toevoegde en die nog niet is vastgelegd, is nog van dat ticket. Zonder git telt alles wat er staat.
    Daarbij wat een stap zelf onder 'protected' noemt: bestanden in het project waar de stap op draait en die
    niet in zijn lijst staan (bijv. het script dat de controles start). Die staan niet in 'protected' van het
    profiel, zodat de prompt van de testset gelijk blijft.
    Geeft (bestanden, lijsten in de vorm van append_only).
    """
    files: set[str] = set()
    lists: list[dict] = []
    for step in profile["gate"]:
        for pattern in step.get("protected") or []:
            files.update(p.relative_to(root).as_posix() for p in root.glob(pattern) if p.is_file())
        info = (step.get("select") or {}).get("catalog") or {}
        if info.get("folder"):
            folder = _folder(info)
            base = root / folder
            if not folder or not base.is_dir():
                continue
            tracked = _tracked(root, folder)
            for path in base.rglob("*"):
                if not path.is_file() or "__pycache__" in path.parts or path.suffix == ".pyc":
                    continue
                rel = path.relative_to(root).as_posix()
                if tracked is None or rel in tracked:
                    files.add(rel)
        elif info.get("file"):
            rel = str(info["file"]).replace("\\", "/").strip("/")
            lists.append({"file": rel, "key": info.get("key", "name")})
            own = info.get("script")
            if not own:
                continue
            base = str(info.get("dir", "")).replace("\\", "/").strip("/")
            tracked = _tracked(root, base)
            for item in (catalog(step, root) or {}).values():
                script = str(item.get(own) or "").replace("\\", "/").strip("/")
                path = f"{base}/{script}" if base and script else script
                if script and (root / path).is_file() and (tracked is None or path in tracked):
                    files.add(path)
    return sorted(files), lists


def protected_labels(profile: dict) -> list[str]:
    """De beschermde bestanden in woorden voor een prompt: die uit het profiel en de controles van de poort."""
    out = list(profile["protected"]) + [e["file"] for e in profile["append_only"]]
    for step in profile["gate"]:
        out += [str(p) for p in step.get("protected") or []]
        info = (step.get("select") or {}).get("catalog") or {}
        if info.get("folder") and _folder(info):
            out.append(f"every existing file in {_folder(info)}/")
        elif info.get("file"):
            rel = str(info["file"]).replace("\\", "/").strip("/")
            if rel not in out:
                out.append(rel)
            if info.get("script"):
                base = str(info.get("dir", "")).replace("\\", "/").strip("/")
                out.append("the scripts its checks name" + (f" in {base}/" if base else ""))
    return list(dict.fromkeys(out))


def violations(root: Path, snap: dict, allow: list[str]) -> list[str]:
    """Welke beschermde bestanden zijn gewijzigd of verwijderd. Nieuwe bestanden mogen."""
    def allowed(rel: str) -> bool:
        return any(fnmatch.fnmatch(rel, pattern) for pattern in allow)

    found = []
    for rel, sha in snap["files"].items():
        if allowed(rel):
            continue
        path = root / rel
        if not path.is_file():
            found.append(f"{rel}: verwijderd")
        elif _sha(path) != sha:
            found.append(f"{rel}: gewijzigd")
    for rel, info in snap["lists"].items():
        if allowed(rel):
            continue
        path = root / rel
        if not path.is_file():
            found.append(f"{rel}: verwijderd")
            continue
        try:
            now = _items(path, info["key"])
        except (ValueError, AttributeError):
            found.append(f"{rel}: geen geldige JSON-lijst meer")
            continue
        for name, old in info["items"].items():
            if name not in now:
                found.append(f"{rel}: item '{name}' verwijderd")
            elif now[name] != old:
                found.append(f"{rel}: bestaand item '{name}' gewijzigd")
    return found


def _command(cmd: list[str], workdir: Path) -> list[str]:
    fill = {"workdir": str(workdir), "harness": str(HARNESS), "home": str(HOME)}
    out = [part.format(**fill) for part in cmd]
    if out and out[0] == "python":
        out[0] = sys.executable
    if out and out[0].lower() in ("powershell", "powershell.exe") and "-ExecutionPolicy" not in out:
        # Windows blokkeert standaard elk PowerShell-script. Voor de scripts die de harness zelf start, geldt dat
        # beleid niet, alleen voor deze ene aanroep en wat die zelf weer start; de instelling van Windows blijft.
        out[1:1] = ["-ExecutionPolicy", "Bypass"]
    return out


# --- voortgang: wat de poort nu doet, voor de pagina --------------------------------------------------------------
#
# De uitvoer van een stap gaat tijdens het draaien al naar zijn logbestand. Een stap met 'items' in het profiel
# schrijft daar per onderdeel (bijv. per controle) een regel in; zo is per onderdeel te zien of het slaagde:
#   "items": {"line": "^(?P<name>\\S+)\\s+(?P<result>pass|FAIL)", "ok": ["pass"],
#             "again": "^HERHALING .*: (?P<names>.+)$"}
# 'line' herkent de regel van een onderdeel dat klaar is (groepen name en result, en als hij er is note), 'ok' zijn
# de uitslagen die als geslaagd tellen, 'again' herkent de regel die zegt welke onderdelen opnieuw draaien.

PROGRESS = "_voortgang.json"
WAIT, BUSY, PASSED, FAILED, SKIPPED, UNRUN, BROKEN = ("wacht", "bezig", "geslaagd", "gezakt", "overgeslagen",
                                                      "niet gedraaid", "afgebroken")
KNOWN = "gezakt (bekend)"          # een stap die zakt maar als bekende fout gemerkt is: hij telt niet mee


def _write(path: Path, data: dict) -> None:
    """Schrijft de voortgang weg. Lukt dat niet, dan gaat de poort gewoon door: de voortgang is er alleen om te tonen."""
    temp = path.with_name(path.name + ".tmp")
    for _ in range(5):
        try:
            temp.write_bytes(json.dumps(data).encode("utf-8"))
            temp.replace(path)
            return
        except OSError:
            time.sleep(0.05)                               # de pagina las het bestand net; zo nog een keer


class Track:
    """De voortgang van één poort, bijgehouden in <prefix>_voortgang.json."""

    def __init__(self, outdir: Path, prefix: str, names: list[str], protected: bool):
        self.path = outdir / f"{prefix}{PROGRESS}"
        self.data = {"pid": os.getpid(), "start": time.time(), "end": None, "ok": None, "mode": "",
                     "protected": {"state": BUSY, "found": []} if protected else None,
                     "secrets": {"state": BUSY, "found": []},
                     "steps": [{"name": name, "state": WAIT} for name in names]}
        try:
            outdir.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        _write(self.path, self.data)

    def plan(self, steps: list[dict], mode: str, workdir: Path, broken: list[str],
             leaked: list[str] | None = None) -> None:
        """De stappen zoals ze deze keer draaien, en de uitslag van de beschermde bestanden en van de geheimen
        (leaked None: niet gecontroleerd, want er is geen git)."""
        rows = []
        for step in steps:
            row = {"name": step["name"], "state": WAIT, "note": step.get("note", "")}
            if isinstance(step.get("items"), dict) and not step.get("skip"):
                expect = step.get("expect") or list(catalog(step, workdir) or [])
                row["items"] = {**step["items"], "expect": list(expect)}
            rows.append(row)
        self.data.update(mode=mode, steps=rows)
        if self.data["protected"]:
            self.data["protected"] = {"state": FAILED if broken else PASSED, "found": list(broken)}
        self.data["secrets"] = None if leaked is None else {"state": FAILED if leaked else PASSED,
                                                            "found": list(leaked)}
        _write(self.path, self.data)

    def step(self, index: int, **fields) -> None:
        if index < len(self.data["steps"]):
            self.data["steps"][index].update(fields)
            _write(self.path, self.data)

    def finish(self, ok: bool) -> None:
        for row in self.data["steps"]:
            if row["state"] in (WAIT, BUSY):
                row["state"] = UNRUN
        self.data.update(end=time.time(), ok=bool(ok))
        _write(self.path, self.data)


def add_step(outdir: Path, prefix: str, name: str, ok: bool, note: str = "") -> None:
    """Een uitslag die na de stappen bij de poort komt (bijv. het notitiebestand); zakt die, dan zakt het geheel."""
    path = outdir / f"{prefix}{PROGRESS}"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        data["steps"].append({"name": name, "state": PASSED if ok else FAILED, "note": note})
        data["ok"] = bool(data.get("ok")) and ok
    except (OSError, ValueError, KeyError, AttributeError):
        return
    _write(path, data)


def items_of(conf: dict, text: str) -> list[dict]:
    """De onderdelen van een stap met hun uitslag tot nu toe, uit wat de stap in zijn log schreef."""
    try:
        line = re.compile(conf["line"])
        again = re.compile(conf["again"]) if conf.get("again") else None
    except (KeyError, TypeError, re.error):
        return []
    good = conf.get("ok") or ["pass"]
    expect = [str(name) for name in conf.get("expect") or []]
    found = {name: {"name": name, "state": WAIT, "note": ""} for name in expect}
    for each in text.splitlines():                        # regel voor regel: een patroon loopt nooit een regel door
        hit = again.search(each) if again else None
        if hit:
            for name in re.split(r"[,\s]+", hit.groupdict().get("names") or ""):
                if name in found:
                    found[name].update(state=WAIT, again=True)
            continue
        hit = line.search(each)
        if not hit:
            continue
        groups = hit.groupdict()
        name = groups.get("name") or ""
        if not name or (expect and name not in found):
            continue
        row = found.setdefault(name, {"name": name, "state": WAIT, "note": ""})
        row.update(state=PASSED if groups.get("result") in good else FAILED, note=(groups.get("note") or "").strip())
    return list(found.values())


def read_progress(path: Path, running=None) -> dict | None:
    """De voortgang van een poort zoals de pagina hem toont. 'running(pid)' zegt of het proces van de poort nog
    leeft; een poort zonder einde waarvan het proces weg is, is afgebroken."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        steps = [dict(step) for step in data["steps"]]
        start = float(data["start"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    ended = data.get("end") is not None
    live = not ended and (bool(running(data.get("pid") or 0)) if running else True)
    for step in steps:
        conf = step.pop("items", None)
        if not ended and not live and step.get("state") in (WAIT, BUSY):
            step["state"] = BROKEN if step["state"] == BUSY else UNRUN
        if not isinstance(conf, dict):
            continue
        text = ""
        if step.get("log"):
            try:
                text = (path.parent / str(step["log"])).read_text(encoding="utf-8", errors="replace")
            except OSError:
                pass
        rows = items_of(conf, text)
        for row in rows:
            if row["state"] != WAIT:
                continue
            if step.get("state") == BUSY:
                # Onderdelen draaien een voor een: het eerste zonder uitslag is waar de stap nu mee bezig is.
                row["state"] = BUSY
                break
            if step.get("state") != WAIT:
                row["state"] = UNRUN
        step["items"] = rows
    protected = data.get("protected") if isinstance(data.get("protected"), dict) else None
    secrets = data.get("secrets") if isinstance(data.get("secrets"), dict) else None
    return {"start": start, "end": data.get("end"), "ok": data.get("ok"), "live": live,
            "broken": not ended and not live, "mode": str(data.get("mode") or ""), "protected": protected,
            "secrets": secrets, "steps": steps}


def watched(outdir: Path) -> list[Path]:
    """De bestanden waaraan te zien is dat de voortgang van een poort in deze map veranderde."""
    found = []
    for path in outdir.glob(f"*{PROGRESS}"):
        found.append(path)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("end") is None:
                found += [outdir / str(s["log"]) for s in data["steps"]
                          if s.get("state") == BUSY and s.get("items") and s.get("log")]
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass
    return [p for p in found if p.exists()]


# --- bekende fouten: stappen die al zakten voordat de harness erbij kwam ------------------------------------------
#
# Een project dat met bestaand werk begint, kan een poort hebben die op die code al zakt. De eigenaar kan zo'n stap
# als bekende fout merken: bij het goedkeuren van de opzet (bootstrap.accept) of met 'gate --known STAP'. Zolang de
# stap zakt, telt hij dan niet mee: een ticket slaagt als de andere stappen slagen. De eerste keer dat de stap
# volledig slaagt in een poort die slaagt (na een ticket, of los in de projectmap), verdwijnt de markering vanzelf;
# daarna telt hij weer gewoon. De stand staat in tickets/<project>/poort.json, waar een sessie niet mag schrijven.

def known_file(project: str) -> Path:
    return HOME / "tickets" / project / "poort.json"


def _known_data(project: str) -> dict:
    try:
        data = json.loads(known_file(project).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def known(project: str) -> dict:
    """De stappen die als bekende fout gemerkt zijn: naam -> {'sinds': tijdstempel, 'code': de code van toen}."""
    found = _known_data(project).get("bekend")
    return {str(k): v for k, v in found.items() if isinstance(v, dict)} if isinstance(found, dict) else {}


def solved(project: str) -> list[dict]:
    """De markeringen die verdwenen zijn: [{'naam', 'sinds', 'opgelost', 'door'}], de laatste achteraan."""
    found = _known_data(project).get("opgelost")
    return [x for x in found if isinstance(x, dict)] if isinstance(found, list) else []


def _save_known(project: str, marks: dict, done: list[dict]) -> None:
    path = known_file(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".nieuw")
    temp.write_text(json.dumps({"bekend": marks, "opgelost": done[-50:]}, indent=1, ensure_ascii=False) + "\n",
                    encoding="utf-8", newline="\n")
    os.replace(temp, path)


def mark_known(project: str, names: dict) -> None:
    """Merkt stappen als bekende fout. 'names': naam -> de code waarmee de stap zakte (None = onbekend)."""
    marks = known(project)
    for name, code in names.items():
        marks.setdefault(name, {"sinds": stamp(), "code": code})
    _save_known(project, marks, solved(project))


def forget_known(project: str, names: list[str], why: str) -> list[str]:
    """Haalt markeringen weg ('why': waarom, voor de eigenaar). Geeft terug welke er waren."""
    marks, done, gone = known(project), solved(project), []
    for name in names:
        if name in marks:
            done.append({"naam": name, "sinds": marks.pop(name).get("sinds", ""), "opgelost": stamp(), "door": why})
            gone.append(name)
    if gone:
        _save_known(project, marks, done)
    return gone


def run_steps(steps: list[dict], workdir: Path, outdir: Path, prefix: str = "gate",
              track: Track | None = None, known=(), go_on: bool = False) -> list[dict]:
    """Draait stappen in volgorde en stopt bij de eerste die faalt. De uitvoer gaat tijdens het draaien al naar een
    logbestand, zodat mee te lezen is waar een stap is.

    Een stap met 'skip' (de reden) wordt overgeslagen en telt als geslaagd; 'note' komt mee in de uitslag.
    'known': namen van stappen die als bekende fout gemerkt zijn; zakt zo'n stap, dan telt dat niet ('ok' blijft
    waar, 'known' zegt dat hij zakte) en gaat de poort door. 'go_on': ga ook door na een stap die echt zakt (de
    proef van een voorgestelde poort wil van elke stap de uitslag).
    """
    outdir.mkdir(parents=True, exist_ok=True)
    results = []
    for index, step in enumerate(steps):
        if step.get("skip"):
            results.append({"name": step["name"], "ok": True, "rc": 0, "seconds": 0, "log": "", "excerpt": "",
                            "skipped": True, "note": step["skip"]})
            if track:
                track.step(index, state=SKIPPED, note=step["skip"])
            continue
        log = outdir / f"{prefix}_{step['name']}.log"
        start, limit, extra = time.time(), step.get("timeout_s", 900), ""
        if track:
            track.step(index, state=BUSY, start=start, log=log.name)
        try:
            with log.open("wb") as handle:
                proc = subprocess.Popen(_command(step["cmd"], workdir), cwd=workdir, stdout=handle,
                                        stderr=subprocess.STDOUT)
                try:
                    rc = proc.wait(timeout=limit)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
                    rc, extra = -1, f"\nTIJDSLIMIET van {limit} s overschreden"
                except BaseException:
                    proc.kill()
                    raise
        except OSError as exc:
            rc, extra = -2, f"Kon de stap niet starten: {exc}"
        try:
            if extra:
                with log.open("ab") as handle:
                    handle.write(extra.encode("utf-8"))
            output = log.read_text(encoding="utf-8", errors="replace")
        except OSError:
            output = extra
        ok = rc == 0
        tolerated = not ok and step["name"] in known       # een bekende fout: de stap zakt, maar telt niet mee
        results.append({
            "name": step["name"], "ok": ok or tolerated, "rc": rc, "seconds": round(time.time() - start),
            "log": str(log), "excerpt": "" if ok else trim(output, step.get("trim")), "note": step.get("note", ""),
            "known": tolerated, "full": "expect" not in step,
        })
        if track:
            track.step(index, state=PASSED if ok else KNOWN if tolerated else FAILED,
                       seconds=results[-1]["seconds"], rc=rc)
        if not ok and not tolerated and not go_on:
            break
    return results


# --- selectie: alleen de controles die bij de gewijzigde bestanden horen ------------------------------------------

def _match(path: str, patterns: list[str]) -> bool:
    """Past een pad op een van de patronen. Een * gaat ook over mappen heen; hoofdletters tellen niet."""
    path = path.replace("\\", "/").lower().strip("/")
    for pattern in patterns:
        pattern = pattern.replace("\\", "/").lower().strip("/")
        if fnmatch.fnmatch(path, pattern) or fnmatch.fnmatch(path, pattern.replace("**/", "")) \
                or path.startswith(pattern + "/"):
            return True
    return False


def selects(profile: dict) -> bool:
    """Kent de poort van dit project een selectie?"""
    return any(step.get("select") for step in profile["gate"])


NONE = "geen"   # in 'controles': er is gekeken en geen bestaande controle dekt deze wijziging


def check_names(checks: list[str]) -> list[str]:
    """De namen uit 'controles', zonder het woord 'geen'."""
    return [c for c in checks or [] if c.strip() and c.strip().lower() != NONE]


def answered(checks: list[str]) -> bool:
    """Zegt 'controles' iets: namen, of 'geen'. Leeg betekent: niet te zeggen, dus bij twijfel alles."""
    return bool([c for c in checks or [] if c.strip()])


def _folder(info: dict) -> str:
    return str(info.get("folder", "")).replace("\\", "/").strip("/")


def catalog(step: dict, workdir: Path) -> dict | None:
    """De lijst van controles waar een stap uit kiest: naam -> item. None als de stap er geen heeft.

    Twee vormen: 'file', één JSON-lijst met een item per controle (de naam staat onder 'key'); of 'folder', een
    map met een bestand per controle (patroon 'pattern', standaard *.json; de naam is 'key' in het bestand of
    anders de bestandsnaam zonder extensie). Een lege uitkomst: de lijst is er wel maar niet te lezen.
    """
    info = (step.get("select") or {}).get("catalog")
    if not info:
        return None
    key = info.get("key", "name")
    if info.get("folder"):
        found = {}
        for path in sorted((workdir / _folder(info)).glob(info.get("pattern", "*.json"))):
            if not path.is_file():
                continue
            try:
                item = json.loads(path.read_text(encoding="utf-8-sig"))
            except (OSError, ValueError):
                item = {}
            item = item if isinstance(item, dict) else {}
            found[str(item.get(key) or path.stem)] = {**item, "_file": path.name}
        return found
    try:
        data = json.loads((workdir / info["file"]).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, KeyError):
        return {}
    return {str(item.get(key)): item for item in data if isinstance(item, dict) and item.get(key)}


def catalog_label(step: dict) -> str:
    """Waar de controles van een stap staan, in woorden voor een prompt of een melding."""
    info = (step.get("select") or {}).get("catalog") or {}
    if info.get("folder"):
        return (f"{_folder(info)}/{info.get('pattern', '*.json')} (one file per check; the name is the file name "
                "without extension)")
    return str(info.get("file", ""))


def _claims(step: dict, known: dict | None, snap: dict | None, changed: list[str]) -> tuple:
    """Wat de lijst, de scripts en de regels van één stap zeggen over de gewijzigde bestanden.

    Geeft (namen, geraakte paden, reden om de hele stap te draaien of '').
    """
    sel = step["select"]
    info = sel.get("catalog") or {}
    names, hits, whole = [], set(), ""
    folder = _folder(info)
    for path in changed:
        if folder and known is not None and _match(path, [folder]):
            hits.add(path)
            stem = Path(path).stem
            own = info.get("script")
            mine = [n for n, item in known.items() if Path(str(item.get("_file", ""))).stem == stem or n == stem
                    or (own and item.get(own) and _match(path, [f"{folder}/{item[own]}"]))]
            if mine:
                names += mine                           # het bestand van een controle (of zijn script ernaast)
            elif not whole:
                whole = f"alles, want {path} hoort bij geen enkele controle uit {folder}"
        if info.get("file") and _match(path, [info["file"]]):
            old = ((snap or {}).get("lists") or {}).get(info["file"])
            if old is not None and known is not None:
                fresh = [n for n, item in known.items() if old["items"].get(n) != json.dumps(item, sort_keys=True)]
                names += fresh                          # nieuw of gewijzigd tijdens deze run
                hits.add(path)
        if info.get("script") and known:
            base = str(info.get("dir", folder)).replace("\\", "/").strip("/")
            for name, item in known.items():
                own = str(item.get(info["script"]) or "")
                if own and _match(path, ["/".join(x for x in (base, own) if x)]):
                    names.append(name)
                    hits.add(path)
        for rule in sel.get("rules", []):
            if _match(path, rule.get("files", [])):
                names += rule.get("names", [])
                hits.add(path)
    return names, hits, whole


def route(steps: list[dict], knowns: dict, wanted: list[str]) -> tuple:
    """Verdeelt de namen uit 'controles' over de stappen met een selectie.

    Een naam gaat naar elke stap in wiens lijst hij staat (een patroon als enemy_* mag). 'stap:naam' gaat alleen
    naar die stap. Een naam die in geen lijst staat, gaat naar de stappen zonder lijst; zijn die er niet, dan is
    hij onbekend (heeft het project maar één lijst, dan meldt die stap hem zelf). Geeft (stapnaam -> namen, onbekend, in meer dan één lijst).
    """
    per = {step["name"]: [] for step in steps}
    unknown, double = [], []
    listed = [s["name"] for s in steps if knowns.get(s["name"]) is not None]
    bare = [s["name"] for s in steps if knowns.get(s["name"]) is None]
    for name in dict.fromkeys(check_names(wanted)):
        head, _, rest = name.partition(":")
        if rest and head.strip() in per:
            per[head.strip()].append(rest.strip())
            continue
        where = [s for s in listed if any(fnmatch.fnmatch(k, name) for k in knowns[s])]
        if len(where) > 1:
            double.append(f"{name} ({', '.join(where)})")
        for s in where or bare:
            per[s].append(name)
        if not where and not bare:
            if len(listed) == 1:
                per[listed[0]].append(name)             # één lijst: die stap meldt hem zelf als onbekend
            else:
                unknown.append(name)
    return per, unknown, double


def pick(step: dict, known: dict | None, claimed: tuple, wanted: list[str], loose: list[str],
         named: bool) -> tuple:
    """Welke controles van deze stap bij deze run horen.

    Geeft (namen, toelichting). namen is None als de hele stap moet draaien, en een lege lijst als geen enkele
    controle geraakt is.

    Een controle hoort erbij als: het ticket hem noemt ('controles', al verdeeld over de stappen in 'wanted'), hij
    tijdens de run aan de lijst is toegevoegd of daarin is gewijzigd, zijn bestand of script is gewijzigd, of een
    regel uit 'rules' een gewijzigd bestand aan hem koppelt. 'loose': gewijzigde bestanden die geen enkele stap
    aan een controle koppelt. Zegt het ticket iets over de controles ('named': namen of 'geen'), dan dekt dat die
    bestanden; anders draait de hele stap.
    """
    sel = step["select"]
    info = sel.get("catalog") or {}
    if info and not known:
        return None, f"alles, want de lijst van controles ({catalog_label(step)}) is niet te lezen"
    found, _, whole = claimed
    if whole:
        return None, whole
    if loose and not named:
        more = f" en {len(loose) - 3} andere" if len(loose) > 3 else ""
        return None, f"alles, want er is geen regel voor {', '.join(loose[:3])}{more}"
    names = list(wanted) + list(found)
    if known is not None:
        # Een naam mag een patroon zijn (enemy_*); de volgorde van de lijst blijft.
        chosen = [n for n in known if any(fnmatch.fnmatch(n, pattern) for pattern in names)]
        unknown = [n for n in dict.fromkeys(names) if not any(fnmatch.fnmatch(k, n) for k in known)]
    else:
        chosen, unknown = list(dict.fromkeys(names)), []
    if chosen:
        extra = [n for n in sel.get("always", []) if n not in chosen and (known is None or n in known)]
        if known is not None:
            chosen = [n for n in known if n in chosen or n in extra]
        else:
            chosen += extra
    note = ("alleen: " + ", ".join(chosen)) if chosen else "geen controle hoort bij de gewijzigde bestanden"
    if unknown:
        note += f"; onbekend en overgeslagen: {', '.join(unknown)}"
    return chosen, note


def narrow(profile: dict, workdir: Path, snap: dict | None, scope: dict | None, changed: list[str] | None) -> tuple:
    """De stappen zoals ze voor deze run draaien: (stappen, toelichting). Zonder selectie: de stappen uit het profiel."""
    steps = profile["gate"]
    if not scope or scope.get("full") or not selects(profile):
        return steps, ""
    if changed is None:
        return steps, "Volledige poort: niet vast te stellen welke bestanden zijn gewijzigd (geen git)."
    if not changed:
        return steps, "Volledige poort: er is geen gewijzigd bestand om een selectie op te baseren."
    files = [p for p in changed if not _match(p, profile.get("gate_ignore", []))]
    if not files:
        why = "alleen bestanden gewijzigd waar de poort niet om geeft (gate_ignore)"
        return [{**step, "skip": why} for step in steps], "Selectie op de gewijzigde bestanden."
    chosen = [s for s in steps if s.get("select")]
    knowns = {s["name"]: catalog(s, workdir) for s in chosen}
    claims = {s["name"]: _claims(s, knowns[s["name"]], snap, files) for s in chosen}
    hit = set().union(*(c[1] for c in claims.values())) if claims else set()
    loose = [p for p in files if p not in hit]          # bestanden die geen enkele stap aan een controle koppelt
    wanted = scope.get("checks") or []
    per, unknown, double = route(chosen, knowns, wanted)
    out = []
    for step in steps:
        if not step.get("select"):
            out.append(step)
            continue
        name = step["name"]
        names, note = pick(step, knowns[name], claims[name], per[name], loose, answered(wanted))
        if names is None:
            out.append({**step, "note": note})
        elif not names:
            out.append({**step, "skip": note})
        else:
            sel, cmd = step["select"], []
            for part in sel.get("cmd", step["cmd"]):
                if part == "{names}" and not sel.get("join"):
                    cmd += names                        # elke naam een eigen argument
                else:
                    cmd.append(part.replace("{names}", sel.get("join", ",").join(names)))
            out.append({**step, "cmd": cmd, "note": note, "expect": names})
    mode = "Selectie op de gewijzigde bestanden; de volledige poort draait bij het laatste ticket van het stadium."
    if answered(wanted) and not check_names(wanted):
        mode += " Het ticket zegt: geen bestaande controle hoort bij deze wijziging."
    if unknown:
        mode += f" Onbekende controles uit het ticket, overgeslagen: {', '.join(unknown)}."
    if double:
        mode += (" In meer dan één lijst, dus in elk ervan gedraaid: " + "; ".join(double)
                 + ". Schrijf 'stap:naam' voor één lijst.")
    return out, mode


def violation_files(found: list[str]) -> list[str]:
    """De bestanden achter de meldingen van violations(): 'pad: gewijzigd' -> 'pad', zonder dubbelen."""
    return list(dict.fromkeys(v.split(": ", 1)[0] for v in found))


def run_gate(profile: dict, workdir: Path, outdir: Path, snap: dict | None = None,
             allow: list[str] | None = None, prefix: str = "gate", scope: dict | None = None,
             changed: list[str] | None = None, permit: bool = False, clear: bool = False) -> dict:
    """Draait de poort. Met 'scope' (uit work.gate_scope) en de gewijzigde bestanden kan dat een selectie zijn.

    permit: de sessie mag om toestemming vragen voor een beschermd bestand; de uitslag zegt dat dan erbij.
    clear: deze poort beslist over het project zelf (een ticket, of los in de projectmap). Slaagt hij, en slaagt
    daarbij een stap die als bekende fout gemerkt is volledig, dan verdwijnt die markering (forget_known).

    Elke poort controleert ook, vóór de stappen, of er geheimen (wachtwoorden, sleutels, tokens) in de bestanden
    staan die vastgelegd zouden worden (leaks.scan): de gewijzigde bestanden, of zonder die lijst alles wat afwijkt
    van de laatste commit. Dat hangt niet van het profiel af en is geen stap die als bekende fout te merken is."""
    marks = known(profile["name"]) if profile.get("name") else {}
    track = Track(outdir, prefix, [step["name"] for step in profile["gate"]], bool(snap))
    broken = violations(workdir, snap, allow or []) if snap else []
    leaked = leaks.scan(workdir, changed, profile.get("secrets_allow"))
    wanted, mode = narrow(profile, workdir, snap, scope, changed)
    track.plan(wanted, mode, workdir, broken, leaked)
    steps = [] if broken or leaked else run_steps(wanted, workdir, outdir, prefix, track, known=set(marks))
    ok = not broken and not leaked and all(s["ok"] for s in steps) and len(steps) == len(profile["gate"])
    failed = "beschermde bestanden" if broken else leaks.NAME if leaked else \
        next((s["name"] for s in steps if not s["ok"]), "")
    cleared = [s["name"] for s in steps if s["name"] in marks and s["rc"] == 0 and s.get("full")
               and not s.get("skipped")] if clear and ok else []
    if cleared:
        forget_known(profile["name"], cleared, "slaagt weer")
    result = {"ok": ok, "failed_step": failed, "violations": broken, "violation_files": violation_files(broken),
              "secrets": leaked or [], "secrets_checked": leaked is not None, "steps": steps, "mode": mode, "known": [s["name"] for s in steps if s.get("known")],
              "cleared": cleared}
    result["summary"] = summary(result, profile, permit)
    track.finish(ok)
    return result


def summary(result: dict, profile: dict, permit: bool = False) -> str:
    """Korte uitslag voor de agent en voor de mens: geslaagd of gezakt, plus alleen de foutregels."""
    lines = ["POORT: " + ("GESLAAGD" if result["ok"] else f"GEZAKT (stap: {result['failed_step']})")]
    if result.get("mode") and not result["violations"] and not result.get("secrets"):
        lines.append(result["mode"])
    if result.get("secrets"):
        lines.append("Mogelijke geheimen in bestanden die vastgelegd zouden worden (de waarde zelf staat hier niet):")
        lines += [f"  - {v}" for v in result["secrets"]]
        lines += leaks.advice(result["secrets"])
    if result["violations"]:
        lines.append("Beschermde bestanden mogen niet gewijzigd of verwijderd worden:")
        lines += [f"  - {v}" for v in result["violations"]]
        lines.append("Zet ze terug zoals ze waren. Klopt een beschermde test niet, meld dat dan als blokkade."
                     if not permit else
                     "Zet ze terug zoals ze waren. Moet een van deze bestanden echt gewijzigd worden voor dit "
                     "ticket, wijzig het dan niet maar vraag de eigenaar toestemming: antwoord met status "
                     "\"permission\" en het bestand, wat je zou wijzigen en waarom in `permissions`.")
    for step in result["steps"]:
        note = f" ({step['note']})" if step.get("note") else ""
        if step.get("skipped"):
            lines.append(f"- {step['name']}: overgeslagen{note}")
            continue
        if step.get("known"):
            lines.append(f"- {step['name']}: GEZAKT (code {step['rc']}), {step['seconds']} s, maar dit is een "
                         f"bekende fout van vóór dit werk en telt niet mee{note}")
            lines.append(f"  volledig log: {step['log']}")
            continue
        state = "ok" if step["ok"] else f"GEZAKT (code {step['rc']})"
        lines.append(f"- {step['name']}: {state}, {step['seconds']} s{note}")
        if not step["ok"]:
            lines.append(step["excerpt"])
            lines.append(f"  volledig log: {step['log']}")
    for name in result.get("cleared") or []:
        lines.append(f"- {name} slaagt weer: de markering 'bekende fout' is weg, de stap telt vanaf nu gewoon mee")
    skipped = [s["name"] for s in profile["gate"][len(result["steps"]):]]
    if skipped and not result["ok"]:
        lines.append("- niet gedraaid: " + ", ".join(skipped))
    return "\n".join(lines)


def readable(result: dict, folder: Path | None) -> str:
    """De uitslag zoals een ticketsessie hem krijgt: het volledige log van de gezakte stap staat op een plek die
    zij mag openen.

    De uitslag noemt het log in de logmap van de run, en daar mag een sessie niet lezen (run.call_claude). Het log
    van de stap die zakte, wordt daarom gekopieerd naar 'folder', de leesmap van de run (run.read_dir), en de
    uitslag voor de sessie noemt die kopie. De uitslag voor de eigenaar (result['summary']) blijft zoals hij is.
    Zonder leesmap, of als kopiëren niet lukt: de uitslag zoals hij is.
    """
    text = result.get("summary", "")
    if not folder:
        return text
    for step in result.get("steps") or []:
        if (step.get("ok") and not step.get("known")) or not step.get("log"):
            continue
        copy = Path(folder) / Path(step["log"]).name
        try:
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(step["log"], copy)
        except OSError:
            continue
        text = text.replace(f"volledig log: {step['log']}", f"volledig log: {copy}")
    return text
