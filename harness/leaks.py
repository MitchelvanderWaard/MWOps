"""Geheimen: de poort laat niets door waarmee een wachtwoord, sleutel of token in git terechtkomt.

Deze controle hoort bij elke poort van elk project, ook als het profiel geen stappen noemt, en draait vóór de
stappen (net als de beschermde bestanden). Ze bekijkt de bestanden die vastgelegd zouden worden: wat de run
wijzigde, of los gestart alles wat afwijkt van de laatste commit en dat git niet negeert. Twee soorten vondsten:

- een bestand dat naar zijn naam geheimen bevat (.env, *.pem, id_rsa, credentials.json, ...) en dat in git zou
  komen: dat hoort in .gitignore, met een voorbeeldbestand met nepwaarden ernaast (.env.example);
- een regel die eruitziet als een echte sleutel (een privésleutel, een token van GitHub, AWS, Anthropic, Slack,
  Stripe, Google, ...), een wachtwoord in een adres (postgres://naam:wachtwoord@host), of een letterlijke waarde
  voor een veld als password, api_key of secret.

Een vondst noemt het bestand, de regel en de soort, nooit de waarde zelf: de uitslag gaat naar logs, de sessie en
de pagina. Een nepwaarde in een test of voorbeeld mag als ze dat zegt (test, fake, dummy, example, placeholder,
changeme, ...), en een verwijzing naar een omgevingsvariabele is geen geheim. Wat toch ten onrechte gevonden wordt,
zet de eigenaar in 'secrets_allow' van het profiel (patronen van paden); een sessie kan dat niet zelf.

Er is geen git (de projectmap is geen repository): dan wordt er niets vastgelegd en is er niets te controleren.
"""
from __future__ import annotations

import fnmatch
import re
import subprocess
from pathlib import Path

NAME = "geheimen"                  # zo heet deze controle in de uitslag van de poort
MAX_BYTES = 2_000_000              # grotere bestanden zijn geen configuratie of code met een sleutel erin

# Bestanden die naar hun naam geheimen bevatten. Een voorbeeld ernaast (.env.example) is juist de bedoeling.
SECRET_FILES = [
    ".env", ".env.*", "*.env", ".envrc", "*.pem", "*.key", "*.p12", "*.pfx", "*.jks", "*.keystore", "*.ppk",
    "*.kdbx", "*.tfstate", "*.tfstate.*", "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", ".netrc", "_netrc",
    ".pgpass", ".pypirc", ".htpasswd", "credentials", "credentials.json", "credentials.yml", "credentials.yaml",
    "client_secret*.json", "service-account*.json", "service_account*.json", "secrets.json", "secrets.yml",
    "secrets.yaml", "secrets.toml", "secrets.ini", "secrets.env",
]
EXAMPLE_NAMES = (".example", ".sample", ".template", ".tmpl", ".dist", ".defaults")

# Sleutels die aan hun vorm te herkennen zijn: (soort, patroon).
TOKENS = [
    ("privésleutel", r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----"),
    ("AWS-sleutel", r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    ("GitHub-token", r"\bgh[pousr]_[A-Za-z0-9]{36,}\b|\bgithub_pat_[A-Za-z0-9_]{50,}"),
    ("GitLab-token", r"\bglpat-[A-Za-z0-9_-]{20,}"),
    ("Anthropic-sleutel", r"\bsk-ant-[A-Za-z0-9_-]{20,}"),
    ("OpenAI-sleutel", r"\bsk-(?:proj|svcacct|admin)-[A-Za-z0-9_-]{40,}|\bsk-[A-Za-z0-9]{48}\b"),
    ("Slack-token", r"\bxox[abposr]-[A-Za-z0-9-]{10,}"),
    ("Slack-webhook", r"https://hooks\.slack\.com/services/T[A-Za-z0-9]+/B[A-Za-z0-9]+/[A-Za-z0-9]+"),
    ("Discord-webhook", r"https://(?:ptb\.|canary\.)?discord(?:app)?\.com/api/webhooks/\d+/[A-Za-z0-9_-]{20,}"),
    ("Stripe-sleutel", r"\b[sr]k_live_[A-Za-z0-9]{20,}"),
    ("Google-API-sleutel", r"\bAIza[0-9A-Za-z_-]{35}\b"),
    ("npm-token", r"\bnpm_[A-Za-z0-9]{36}\b"),
    ("PyPI-token", r"\bpypi-AgEIcHlwaS5vcmc[A-Za-z0-9_-]{50,}"),
    ("SendGrid-sleutel", r"\bSG\.[A-Za-z0-9_-]{22}\.[A-Za-z0-9_-]{43}\b"),
]
TOKENS = [(kind, re.compile(pattern)) for kind, pattern in TOKENS]

# Een wachtwoord in een adres: schema://naam:wachtwoord@host.
URL_PASSWORD = re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s:/@'\"`]+:([^\s/@'\"`]+)@[^\s/'\"`]", re.I)

# Een letterlijke waarde voor een veld dat naar zijn naam geheim is: password = "...", "api_key": "...".
FIELD = (r"[A-Za-z0-9_.-]*(?:password|passwd|passphrase|secret|api[_-]?key|apikey|access[_-]?key|auth[_-]?token"
         r"|access[_-]?token|refresh[_-]?token|bearer[_-]?token|private[_-]?key|client[_-]?secret|credentials?)"
         r"[A-Za-z0-9_]*")
QUOTED = re.compile(r"(?i)[\"']?(" + FIELD + r")[\"']?\s*(?::=|=>|=|:)\s*[\"']([^\"'\r\n]{8,200})[\"']")
BARE = re.compile(r"(?i)^\s*(?:export\s+)?[\"']?(" + FIELD + r")[\"']?\s*(?:=|:)\s*([^\s\"'#;]{8,200})\s*(?:[#;].*)?$")
BARE_FILES = (".env", ".ini", ".cfg", ".conf", ".properties", ".yml", ".yaml", ".envrc")
# Velden die over een geheim gaan zonder er een te zijn: het label, de plek, de naam van de variabele.
NOT_SECRET_FIELD = re.compile(r"(?i)_?(?:name|label|field|prompt|hint|message|msg|text|title|path|file|dir|env|var"
                              r"|header|url|uri|type|length|len|min|max|regex|pattern|policy|id|enabled|required"
                              r"|placeholder|description|key_?name|param|column)s?$")
PLACEHOLDER = re.compile(r"(?i)test|fake|dummy|example|sample|placeholder|changeme|change[_-]me|your|xxx|redacted"
                         r"|todo|fixme|replace|secret_here|here|none|null|nil|undefined|\*\*\*|\.\.\.|<|>")
REFERENCE = re.compile(r"^\s*(?:\$|%|\{\{|@|env[.(:]|os\.|process\.env|getenv|environ|config[.\[(]|settings\.)",
                       re.I)
IDENTIFIER = re.compile(r"^(?:[a-z]+(?:[_.-][a-z]+)*|[A-Z]+(?:_[A-Z0-9]+)*|[a-z]+(?:[A-Z][a-z]+)+)$")


def _git(root: Path, *args: str, data: str | None = None) -> tuple[int, str]:
    try:
        proc = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", input=data, timeout=120)
    except (OSError, subprocess.SubprocessError):
        return 1, ""
    return proc.returncode, proc.stdout or ""


def is_repo(root: Path) -> bool:
    return (Path(root) / ".git").exists()


def pending(root: Path) -> list[str]:
    """Wat er vastgelegd zou worden als je nu alles vastlegt: elk bestand dat afwijkt van de laatste commit of nieuw
    is, en dat git niet negeert (los gestart heeft de poort geen lijst van wat een run wijzigde)."""
    rc, out = _git(root, "-c", "core.quotepath=false", "status", "--porcelain", "-z", "--untracked-files=all")
    if rc != 0:
        return []
    files, parts, i = [], out.split("\0"), 0
    while i < len(parts):
        entry = parts[i]
        i += 1
        if len(entry) < 4:
            continue
        if entry[0] in "RC":
            i += 1                                          # bij hernoemen volgt het oude pad als eigen veld
        files.append(entry[3:])
    return files


def _lfs(root: Path, files: list[str]) -> set[str]:
    """Welke bestanden via Git LFS gaan (binaire assets): die leest de controle niet."""
    if not files:
        return set()
    _, out = _git(root, "check-attr", "-z", "--stdin", "filter", data="\0".join(files))
    parts = out.split("\0")
    return {parts[i] for i in range(0, len(parts) - 2, 3) if parts[i + 2] == "lfs"}


def secret_name(rel: str) -> bool:
    """Zegt de naam van het bestand dat er geheimen in staan? Een voorbeeldbestand (.env.example) niet."""
    name = Path(rel).name.lower()
    if name.endswith(EXAMPLE_NAMES) or "example" in name or "sample" in name or "template" in name:
        return False
    return any(fnmatch.fnmatch(name, pattern) for pattern in SECRET_FILES)


def _real(value: str) -> bool:
    """Lijkt deze letterlijke waarde een echt geheim, en geen nepwaarde, verwijzing, zin of naam?"""
    value = value.strip()
    if len(value) < 8 or any(c.isspace() for c in value) or len(set(value)) < 4:
        return False
    if PLACEHOLDER.search(value) or REFERENCE.search(value) or IDENTIFIER.fullmatch(value):
        return False
    if value.lower().startswith(("http://", "https://", "file://")):
        return False
    return True


def scan_text(text: str, bare: bool = False) -> list[tuple[int, str]]:
    """De vondsten in één tekst: [(regelnummer, soort)]. 'bare': ook KEY=waarde zonder aanhalingstekens (.env)."""
    found = []
    for number, line in enumerate(text.splitlines(), start=1):
        if len(line) > 5000:
            line = line[:5000]
        kinds = [kind for kind, pattern in TOKENS if pattern.search(line)]
        hit = URL_PASSWORD.search(line)
        if hit and _real(hit.group(1)) and not hit.group(1).startswith("$"):
            kinds.append("wachtwoord in een adres")
        if not kinds:
            for pattern in ([QUOTED, BARE] if bare else [QUOTED]):
                hit = pattern.search(line)
                if hit and not NOT_SECRET_FIELD.search(hit.group(1)) and _real(hit.group(2)):
                    kinds.append(f"letterlijke waarde voor '{hit.group(1)}'")
                    break
        found += [(number, kind) for kind in dict.fromkeys(kinds)]
    return found


def scan(root: Path, files: list[str] | None, allow: list[str] | None = None) -> list[str] | None:
    """De vondsten in de bestanden die vastgelegd zouden worden, als regels voor de uitslag van de poort.

    files: de paden vanaf root (wat de run wijzigde); None = alles wat nu vastgelegd zou worden (pending).
    allow: patronen van paden die de eigenaar uitzondert ('secrets_allow' van het profiel).
    Geeft None als root geen git-map is: er wordt dan niets vastgelegd.
    """
    root = Path(root)
    if not is_repo(root):
        return None
    files = pending(root) if files is None else list(files)
    allow = [str(p).replace("\\", "/") for p in allow or []]
    files = [f.replace("\\", "/") for f in dict.fromkeys(files)
             if not any(fnmatch.fnmatch(f.replace("\\", "/"), p) for p in allow)]
    heavy = _lfs(root, files)
    found = []
    for rel in files:
        path = root / rel
        if rel in heavy or not path.is_file():
            continue                                        # verwijderd, een map, of een binair bestand via LFS
        if secret_name(rel):
            found.append(f"{rel}: een bestand met geheimen (naar zijn naam) dat in git zou komen")
            continue
        try:
            if path.stat().st_size > MAX_BYTES:
                continue
            data = path.read_bytes()
        except OSError:
            continue
        if b"\0" in data[:8000]:
            continue                                        # binair
        name = path.name.lower()
        bare = name.startswith(".env") or name.endswith(BARE_FILES)
        for number, kind in scan_text(data.decode("utf-8", "replace"), bare):
            found.append(f"{rel}:{number}: {kind}")
    return found


def advice(found: list[str]) -> list[str]:
    """Wat er moet gebeuren, voor de sessie en de eigenaar."""
    lines = ["Geheimen (wachtwoorden, sleutels, tokens) mogen niet in git komen. Haal de waarde uit het bestand: lees "
             "hem uit een omgevingsvariabele of uit een lokaal bestand dat in .gitignore staat, en leg alleen een "
             "voorbeeld met een nepwaarde vast (bijv. .env.example met API_KEY=your-key-here)."]
    if any("naar zijn naam" in f for f in found):
        lines.append("Een bestand met geheimen hoort in .gitignore; volgt git het al, haal het er dan uit met "
                     "'git rm --cached <bestand>' (het bestand zelf blijft staan).")
    lines.append("Is het een nepwaarde in een test of voorbeeld, laat dat dan aan de waarde zien (test, fake, dummy, "
                 "example of placeholder erin). Klopt een vondst niet, meld dat dan als blokkade: alleen de eigenaar "
                 "kan een pad uitzonderen (secrets_allow in het profiel).")
    return lines
