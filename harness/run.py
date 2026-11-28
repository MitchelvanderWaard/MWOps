"""Tickets uitvoeren: één sessie per poging, model vooraf gekozen, poort beslist, escalatie in een nieuwe sessie."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from common import (HARNESS, HOME, INTAKE_DONE, INTAKE_DUE, RUNS, intake_config, intake_due, ledger, lookup_config,
                    open_questions, parse_ticket, stamp, ticket_problems)
import chat
import knowledge
import leaks
import limits
import notes
import pack
import work
from gate import NONE, add_step, catalog_label, check_names, protected_labels, readable, run_gate, selects, snapshot

RUN_COLUMNS = [
    "time", "project", "ticket", "attempt", "round", "model", "effort", "agent_status", "gate",
    "failed_step", "turns", "cost_usd", "input", "cache_write", "cache_read", "output", "seconds", "denials",
    "session",
]

RESULT_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["done", "blocked"]},
        "summary": {"type": "string"},
        "reason": {"type": "string"},
    },
    "required": ["status", "summary"],
}

INTAKE_SCHEMA = {
    "type": "object",
    "properties": {
        "questions": {"type": "array", "items": {"type": "string"}},
        "touched_files": {"type": "array", "items": {"type": "string"}},
        "kind": {"type": "string", "enum": ["code", "config", "data", "docs", "tests", "gemengd"]},
        "size": {"type": "string", "enum": ["klein", "middel", "groot"]},
        "checks": {"type": "array", "items": {"type": "string"}},
        "assumptions": {"type": "array", "items": {"type": "string"}},
        "note": {"type": "string"},
    },
    "required": ["questions", "touched_files", "kind", "size"],
}
LOOKUP_SERVER = "harness"          # de MCP-server van lookup.py; zijn tools heten mcp__harness__<naam>


def usage_of(res: dict) -> dict:
    use = res.get("usage") or {}
    return {
        "turns": res.get("num_turns", ""),
        "cost_usd": round(res.get("total_cost_usd") or 0, 4),
        "input": use.get("input_tokens", ""),
        "cache_write": use.get("cache_creation_input_tokens", ""),
        "cache_read": use.get("cache_read_input_tokens", ""),
        "output": use.get("output_tokens", ""),
        "seconds": round((res.get("duration_ms") or 0) / 1000),
        "denials": len(res.get("permission_denials") or []),   # geweigerde opdrachten: verspilde beurten
        "session": res.get("session_id", ""),
    }


def structured(res: dict) -> dict:
    """Het gestructureerde eindantwoord van de sessie, of een lege uitkomst als de sessie is afgebroken."""
    out = res.get("structured_output")
    if isinstance(out, dict):
        return out
    try:
        out = json.loads(res.get("result") or "")
        if isinstance(out, dict):
            return out
    except ValueError:
        pass
    return {"status": "aborted", "summary": str(res.get("result") or res.get("subtype") or "")[:500]}


# Tekst waarmee Claude Code meldt dat de gebruikslimiet van het abonnement op is (de vorm verschilt per versie).
LIMIT_TEXT = re.compile(r"usage limit|limit reached|hit your limit|limit will reset|(5-hour|weekly|session|opus) limit",
                        re.I)
LIMIT_MARGIN_S = 120                                   # na de reset nog even wachten, de klok loopt niet overal gelijk
LIMIT_GUESS_S = 1800                                   # zonder resettijd: zo lang wachten en het opnieuw proberen
LIMIT_MAX_WAITS = 6                                    # hoogstens zoveel keer wachten per run


def limit_of(res: dict, event: dict | None, stderr: str = "") -> dict | None:
    """De gebruikslimiet waar een afgebroken sessie op stuitte: {"until": unix-tijd of 0, "kind": ...}, anders None.

    Claude Code meldt de stand van de limiet tijdens de sessie als 'rate_limit_event'; 'rejected' betekent dat er
    niets meer mag tot 'resetsAt'. Een sessie die toch een eindantwoord gaf, telt niet: alleen een afgebroken sessie
    kan door de limiet zijn gestopt.
    """
    if not res.get("is_error") and isinstance(res.get("structured_output"), dict):
        return None
    info = (event or {}).get("rate_limit_info") or {}
    text = f"{res.get('result') or ''}\n{stderr[-2000:]}"
    if info.get("status") != "rejected" and not LIMIT_TEXT.search(text):
        return None
    until = info.get("resetsAt") if info.get("status") == "rejected" else None
    if not until:
        found = re.search(r"\|(\d{10})\b", text)       # oude vorm: "Claude AI usage limit reached|<unix-tijd>"
        until = int(found.group(1)) if found else 0
    return {"until": int(until or 0), "kind": info.get("rateLimitType", ""), "text": str(res.get("result") or "")[:300]}


# Tekst waarmee Claude Code meldt dat het niet (meer) is aangemeld. Op 27 november 2026: "Not logged in · Please run
# /login" (geen aanmelding; zelf gezien, als eindantwoord met is_error en subtype 'success') en "Failed to
# authenticate: OAuth session expired and could not be refreshed" (de aanmelding is verlopen; gemeld door een
# gebruiker na een verse installatie).
AUTH_TEXT = re.compile(r"not logged in|please run /login|failed to authenticate|authentication_error"
                       r"|oauth (session|token)\b[^.\n]{0,60}\b(expired|revoked|invalid)|could not be refreshed"
                       r"|invalid (api key|bearer token)", re.I)
# Zonder aanhalingstekens: de pagina toont deze zin en herkent hem om hem te vertalen (ui2.REASONS).
AUTH_HELP = ("Claude Code is niet aangemeld: voer claude auth login uit op de computer waar de server draait en "
             "start dit daarna opnieuw.")
AUTH_SAID = " (Claude Code meldde: "


def auth_text(text: str) -> str:
    """Wat de eigenaar moet doen als 'text' de melding is dat Claude Code niet is aangemeld; anders leeg."""
    said = " ".join(str(text or "").split())
    if not AUTH_TEXT.search(said):
        return ""
    return f"{AUTH_HELP}{AUTH_SAID}{said[:150]})"


def auth_of(res: dict, stderr: str = "") -> str:
    """De melding waarmee een afgebroken sessie zei dat Claude Code niet (meer) is aangemeld, anders leeg.

    Zo'n melding is één korte regel in een eindantwoord met is_error; een lang antwoord is tekst van de sessie zelf
    en telt niet, ook niet als die woorden erin staan. Startte Claude Code niet eens (no_json), dan telt wat het op
    de foutuitvoer schreef.
    """
    if not res.get("is_error"):
        return ""
    said = " ".join(str(res.get("result") or "").split())
    if res.get("subtype") == "no_json":
        said = " ".join(stderr[-2000:].split())[-300:] or said
    elif len(said) > 300:
        return ""
    return said if AUTH_TEXT.search(said) or (res.get("api_error_status") == 401 and said) else ""


def merge_results(results: list[dict]) -> dict:
    """Eén resultaat voor een sessie die meer dan één beurt maakte (een bericht van de eigenaar kwam na het
    eindantwoord binnen). De kosten in het laatste resultaat gelden al voor het hele proces; beurten, duur en
    tokens meldt Claude Code per beurt, dus die tellen op."""
    res = dict(results[-1])
    if len(results) > 1:
        res["num_turns"] = sum(r.get("num_turns") or 0 for r in results)
        res["duration_ms"] = sum(r.get("duration_ms") or 0 for r in results)
        use = dict(res.get("usage") or {})
        for key in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens"):
            use[key] = sum((r.get("usage") or {}).get(key) or 0 for r in results)
        res["usage"] = use
        res["permission_denials"] = [d for r in results for d in (r.get("permission_denials") or [])]
    return res


def read_dir(outdir: Path) -> Path:
    """De leesmap van een run: wat de sessie van haar eigen run wel mag openen.

    De logmap van een run (runs/<project>/<ticket>/<tijd>/) is voor een sessie dicht, net als de rest van
    runs/<project>: daar staan de logs van eerdere runs en van de testset. Zakt de poort, dan wijst de uitslag naar
    het volledige log van de stap; een kopie daarvan komt hier (gate.readable), buiten de projectmap en buiten
    runs/<project>, en de sessie krijgt deze ene map erbij om te lezen (call_claude, 'reads'). De map bestaat zolang
    de run loopt of op de eigenaar wacht (drop_read_dir)."""
    outdir = Path(outdir)
    return RUNS / "_leesbaar" / outdir.parent.parent.name / outdir.parent.name / outdir.name


def drop_read_dir(outdir: Path) -> None:
    """Ruimt de leesmap van een run op: de run is voorbij, de logs zelf staan in de logmap."""
    folder = read_dir(outdir)
    shutil.rmtree(folder, ignore_errors=True)
    try:
        folder.parent.rmdir()                              # de map van het ticket, als die nu leeg is
    except OSError:
        pass


def call_claude(prompt: str, cwd: Path, profile: dict, outdir: Path, tag: str, model: str, effort: str,
                schema: dict, resume: str | None = None, tools: list[str] | None = None,
                env: dict | None = None, dry: bool = False, inbox: bool = False,
                allow: list[str] | None = None, dirs: list[Path] | None = None,
                reads: Path | None = None, lookup: str = "") -> dict:
    """Start één headless Claude Code-sessie (of zet een bestaande voort) en geeft het JSON-resultaat terug.

    De sessie wordt live meegeschreven in <tag>.stream.jsonl, zodat de pagina kan tonen wat ze doet. Met 'inbox'
    krijgt de sessie de berichten die de eigenaar intussen voor deze run klaarzet (chat.post_message); zij leest
    ze na de stap waar ze dan mee bezig is. 'allow': tools die zonder vragen mogen (bij een eigen 'tools'-lijst),
    'dirs': mappen buiten de projectmap die de sessie mag lezen. 'reads': de leesmap van de run (read_dir); de
    sessie mag daar lezen en niet schrijven, en de leesmappen van andere runs blijven dicht. 'lookup': het niveau
    van lookup.py (session of intake); de sessie krijgt dan die MCP-server erbij, naast die uit het profiel, en mag
    zijn tools zonder vragen gebruiken. Elke aanroep staat in lookup.jsonl van 'outdir'.
    """
    outdir.mkdir(parents=True, exist_ok=True)
    exe = shutil.which("claude")
    if not exe:
        raise SystemExit("De opdracht 'claude' is niet gevonden.")
    # De agent mag de harness, de profielen, de tickets en de verborgen controles niet aanpassen of lezen.
    def rule_path(path: Path) -> str:
        text = Path(path).as_posix()
        return "//" + text[0].lower() + text[2:] if text[1:2] == ":" else "/" + text

    base = rule_path(HOME)
    deny = [f"{tool}({base}/{folder}/**)" for folder in ("harness", "projects", "tickets", "evals")
            for tool in ("Edit", "Write")] + [f"Read({base}/evals/**)"]
    # De logs van eerdere runs laten zien wat de (verborgen) controles toetsen.
    deny.append(f"Read({base}/runs/{profile['name']}/**)")
    # Een sessie in een werkmap van de testset blijft uit de echte projectmap: daar staat de huidige code.
    if Path(cwd).resolve() != Path(profile["root"]).resolve():
        deny += [f"{tool}({rule_path(profile['root'])}/**)" for tool in ("Read", "Edit", "Write")]
        # En uit de werkmappen van andere tickets die nu openstaan: daar staat half werk van een andere sessie.
        for other in sorted((RUNS / "_work").glob(f"{profile['name']}-*")):
            if other.is_dir() and other.resolve() != Path(cwd).resolve():
                deny += [f"{tool}({rule_path(other.resolve())}/**)" for tool in ("Read", "Edit", "Write")]
    # Een map die erbij komt om te lezen (de dossiers van een ticket, de bijlagen van een epic) wordt via --add-dir
    # een werkmap; wijzigen wordt daarom apart verboden.
    for folder in dirs or []:
        deny += [f"{tool}({rule_path(Path(folder).resolve())}/**)" for tool in ("Edit", "Write")]
    if reads:
        reads = Path(reads)
        if not dry:
            reads.mkdir(parents=True, exist_ok=True)
        # Lezen in de leesmap mag via --add-dir; dat maakt er een werkmap van, dus schrijven wordt apart verboden.
        deny += [f"{tool}({rule_path(reads.resolve())}/**)" for tool in ("Edit", "Write")]
        # De leesmappen van andere runs van dit project (een run die wacht of tegelijk loopt) blijven dicht.
        try:
            others = sorted(reads.parent.parent.glob("*/*"))
        except OSError:
            others = []                                    # een andere run ruimde net zijn leesmap op
        for other in others:
            if other.is_dir() and other.resolve() != reads.resolve():
                deny += [f"{tool}({rule_path(other.resolve())}/**)" for tool in ("Read", "Edit", "Write")]
    settings = outdir / f"{tag}.settings.json"
    settings.write_text(json.dumps({"permissions": {"deny": deny}}), encoding="utf-8")
    # stream-json in en uit: elke stap van de sessie komt als regel op de uitvoer, en de invoer blijft open voor
    # berichten. --replay-user-messages meldt elk bericht terug op het moment dat de sessie het leest.
    cmd = [exe, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
           "--replay-user-messages", "--model", model, "--effort", effort,
           "--permission-mode", profile["permission_mode"],
           "--settings", str(settings), "--json-schema", json.dumps(schema)]
    if profile["budget_usd"]:                          # leeg of 0 = geen plafond (alleen vragen stellen, ask.py)
        cmd[cmd.index("--permission-mode"):cmd.index("--permission-mode")] = \
            ["--max-budget-usd", str(profile["budget_usd"])]
    extra = [f"mcp__{LOOKUP_SERVER}"] if lookup else []  # de tools van lookup.py: alleen lezen, zonder vragen
    if tools is not None:
        cmd += ["--tools", ",".join(tools)]
        if allow or extra:
            cmd += ["--allowedTools", ",".join((allow or []) + extra)]
    else:
        if profile["builtin_tools"]:                   # kleinere ingebouwde toolset = minder vaste tokens per sessie
            cmd += ["--tools", ",".join(profile["builtin_tools"])]
        if profile["allowed_tools"] or extra:
            cmd += ["--allowedTools", ",".join([x.replace("{home}", HOME.as_posix()) for x in profile["allowed_tools"]]
                                               + extra)]
    if profile["strict_mcp"]:
        cmd.append("--strict-mcp-config")
    configs = [str(profile["mcp_config"]).format(root=cwd)] if profile["mcp_config"] else []
    if lookup:
        # Een eigen bestand per sessie: de server schrijft elke aanroep met dit label in lookup.jsonl van de run.
        own = outdir / f"{tag}.lookup.mcp.json"
        own.write_text(json.dumps({"mcpServers": {LOOKUP_SERVER: {
            "type": "stdio", "command": sys.executable,
            "args": [str(HARNESS / "lookup.py"), "--level", lookup, "--project", profile["name"],
                     "--dir", str(outdir), "--session", tag]}}}), encoding="utf-8")
        configs.append(str(own))
    if configs:
        cmd += ["--mcp-config", *configs]             # meer dan één: met spaties erachter, zoals Claude Code vraagt
    for folder in (dirs or []) + ([reads] if reads else []):
        cmd += ["--add-dir", str(folder)]
    if resume:
        cmd += ["--resume", resume]
    (outdir / f"{tag}.prompt.md").write_text(prompt, encoding="utf-8")
    if dry:
        print(" ".join(cmd[1:]))
        return {"dry": True}
    session_env = {**os.environ, **(env or {})}
    if any("powershell" in str(rule).lower() for rule in profile["allowed_tools"]):
        # De sessie mag één vast PowerShell-script van de harness starten (zie allowed_tools). Zonder dit blokkeert
        # Windows dat script. Het geldt alleen voor dit proces en zijn kinderen, niet voor de machine.
        session_env["PSExecutionPolicyPreference"] = "Bypass"
    results, last, timed_out, background, grace, rate = [], [], threading.Event(), [], None, None
    stream = outdir / f"{tag}.stream.jsonl"
    with stream.open("w", encoding="utf-8", buffering=1) as log, \
            (outdir / f"{tag}.stderr.log").open("w+", encoding="utf-8", errors="replace") as errlog:
        log.write(json.dumps({"type": "harness", "subtype": "start", "time": stamp(), "model": model,
                              "effort": effort, "resume": bool(resume), "pid": os.getpid()}) + "\n")
        proc = subprocess.Popen(cmd, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errlog,
                                text=True, encoding="utf-8", errors="replace", env=session_env)
        feed = Feed(proc, outdir if inbox else None)
        feed.send(prompt)
        if inbox:
            threading.Thread(target=feed.forward, daemon=True).start()
        else:
            feed.close()                               # niemand stuurt nog iets: de sessie stopt na haar antwoord

        def expire() -> None:
            timed_out.set()
            proc.kill()

        timer = threading.Timer(profile["session_timeout_s"] or 0, expire)
        timer.daemon = True
        if profile["session_timeout_s"]:               # leeg of 0 = geen tijdslimiet (alleen vragen stellen, ask.py)
            timer.start()
        try:
            for line in proc.stdout:
                log.write(line if line.endswith("\n") else line + "\n")
                last = (last + [line])[-20:]
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(event, dict):
                    continue
                if event.get("type") == "user" and event.get("isReplay") and inbox:
                    # De sessie heeft deze berichten van de eigenaar nu gelezen.
                    chat.mark_done(outdir, chat.owner_ids(chat.text_of((event.get("message") or {}).get("content"))))
                elif event.get("type") == "rate_limit_event":
                    rate = event                       # de laatste stand van de gebruikslimiet
                    limits.record(event)               # ook bewaard, voor de pagina (runs/_limiet.json)
                elif event.get("type") == "system" and event.get("subtype") == "background_tasks_changed":
                    # Taken die de sessie op de achtergrond liet lopen (bijv. een lange controle). Claude Code
                    # houdt het proces dan in leven en geeft de sessie een nieuwe beurt als zo'n taak klaar is.
                    background = event.get("tasks") or []
                    if not background and results and not feed.closed.is_set():
                        # De laatste taak is klaar. Komt er geen beurt meer achteraan, dan gaat de invoer dicht.
                        grace = threading.Timer(120, feed.close)
                        grace.daemon = True
                        grace.start()
                elif event.get("type") == "result":
                    results.append(event)
                    if grace:
                        grace.cancel()
                        grace = None
                    # Na een eindantwoord gaat de invoer dicht. Wat al was doorgegeven en nog niet gelezen,
                    # handelt Claude Code daarna nog af als een extra beurt, met een eigen resultaat. Lopen er
                    # nog achtergrondtaken, dan blijft de invoer open: de sessie wacht daarop, en een bericht
                    # van de eigenaar bereikt haar dan meteen.
                    if not background:
                        feed.close()
            proc.wait()
        finally:
            timer.cancel()
            if grace:
                grace.cancel()
            feed.close()
            if proc.poll() is None:
                proc.kill()
        errlog.seek(0)
        stderr = errlog.read()
        if timed_out.is_set():
            res = {"is_error": True, "subtype": "timeout", "result": f"tijdslimiet: {profile['session_timeout_s']} s"}
        elif results:
            res = merge_results(results)
        else:
            res = {"is_error": True, "subtype": "no_json", "result": (stderr or "".join(last))[-800:]}
        hit = None if timed_out.is_set() else limit_of(res, rate, stderr)
        if hit:
            res["limit"] = hit
        said = "" if timed_out.is_set() or hit else auth_of(res, stderr)
        if said:
            # Niet aangemeld: geen sessie kan dan iets doen. Elke plek die de reden van een mislukte sessie toont,
            # leest 'result'; daar staat nu wat de eigenaar moet doen, met de melding van Claude Code erachter.
            res["auth"] = said
            res["result"] = auth_text(said) or f"{AUTH_HELP}{AUTH_SAID}{said[:150]})"
        log.write(json.dumps({"type": "harness", "subtype": "end", "time": stamp(),
                              "error": "" if results and not timed_out.is_set() else str(res["result"])}) + "\n")
    if not stderr.strip():
        (outdir / f"{tag}.stderr.log").unlink(missing_ok=True)
    (outdir / f"{tag}.claude.json").write_text(json.dumps(res), encoding="utf-8")
    return res


class Feed:
    """De invoer van een lopende sessie: eerst de prompt, daarna de berichten die de eigenaar klaarzet."""

    def __init__(self, proc: subprocess.Popen, outdir: Path | None) -> None:
        self.proc, self.outdir = proc, outdir
        self.lock, self.closed, self.sent = threading.Lock(), threading.Event(), set()

    def send(self, text: str) -> bool:
        with self.lock:
            if self.closed.is_set():
                return False
            try:
                self.proc.stdin.write(json.dumps({"type": "user", "message": {"role": "user", "content": text}}) + "\n")
                self.proc.stdin.flush()
                return True
            except (OSError, ValueError):
                return False                           # de sessie is al weg; het bericht blijft klaarstaan

    def forward(self) -> None:
        """Geeft nieuwe berichten door zolang de invoer open is. Een bericht telt pas als gelezen wanneer de sessie
        het terugmeldt; lukt dat niet meer in deze sessie, dan krijgt de volgende het."""
        while not self.closed.is_set():
            new = [m for m in chat.pending(self.outdir) if m["id"] not in self.sent]
            if new and self.send(chat.owner_block(new)):
                self.sent.update(m["id"] for m in new)
            self.closed.wait(1.0)

    def close(self) -> None:
        with self.lock:
            if not self.closed.is_set():
                self.closed.set()
                try:
                    self.proc.stdin.close()
                except (OSError, ValueError):
                    pass


def build_prompt(ticket: dict, profile: dict, handover: str = "", ask: bool | None = None,
                 commit: bool = False) -> str:
    """De prompt voor een ticketsessie. ask: True = vragen mogen, False = auto-modus, None = de vaste tekst
    zonder regel over vragen (de testset gebruikt die, zodat metingen vergelijkbaar blijven). commit: de harness
    legt na een geslaagde poort zelf vast; de sessie doet dat nooit."""
    gate_cmd = f'python "{HARNESS / "harness.py"}" gate --project {profile["name"]}'
    hint = profile["gate_hint"] or (
        f"Check your work with: {gate_cmd}\n"
        "  It prints pass or fail and only the relevant error lines.")
    hint = hint.replace("{home}", HOME.as_posix())
    # De testset (ask None) houdt de vaste tekst van vroeger, zodat metingen vergelijkbaar blijven; ticketsessies
    # horen ook welke controles de poort zelf beschermt.
    listed = (profile["protected"] + [e["file"] for e in profile["append_only"]] if ask is None
              else protected_labels(profile))
    protected = ", ".join(listed) or "none listed"
    parts = [
        "You are working on one ticket. Do this ticket and nothing else.",
        f"<ticket id=\"{ticket['id']}\">\n{ticket['body']}\n</ticket>",
        "Rules of this run:\n"
        f"- {hint}\n"
        "  The same gate is run after you finish and decides whether the ticket is accepted.\n"
        f"- Existing tests and checks are protected ({protected}): do not change or remove them. "
        "Adding new ones is fine.\n"
        + (f"  Exception for this ticket: you may change {', '.join(ticket['allow'])}, and only where the old "
           "expectation contradicts what the ticket asks. Leave every other expectation as it is.\n"
           if ticket["allow"] else "")
        + "- If the ticket contradicts itself or an existing test, or cannot be done as written, stop and "
        "answer with status \"blocked\" and the reason. That is a correct outcome.\n"
        + (PERMISSION_RULE if ask is not None else "")
        + (ASK_RULE if ask else AUTO_RULE if ask is False else "")
        + (notes.session_rule(profile, ticket) if ask is not None else "")
        + (SECRETS_RULE if ask is not None else "")
        + ("- Do not commit and do not stage anything; the harness commits your changes itself after the gate "
           "passes." if commit else "- Do not commit; the owner reviews and commits."),
    ]
    commands = command_rules(profile) if ask is not None else ""
    if commands:
        parts.append(commands)
    # De dossiers bij de tags van het ticket en de bijlagen van het ticket (knowledge.py). Niet in de vaste tekst
    # van de testset.
    background = knowledge.session_rule(profile, ticket) if ask is not None else ""
    if background:
        parts.append(background)
    # Het contextpakket: wat eerdere tickets besloten en bouwden waar dit ticket aan werkt (pack.py). Alleen als het
    # profiel erom vraagt ('pack'), en niet in de vaste tekst van de testset.
    context = pack.session_block(profile, ticket) if ask is not None else ""
    if context:
        parts.append(context)
    # De andere tickets van het project op één regel elk, met de tools om meer op te halen (profiel 'lookup').
    listing = ticket_listing(profile, ticket) if ask is not None else ""
    if listing:
        parts.append(listing)
    if profile["extra_prompt"]:
        parts.append(profile["extra_prompt"].replace("{home}", HOME.as_posix()))
    if handover:
        parts.append(handover)
    return "\n\n".join(parts)


def ticket_listing(profile: dict, ticket: dict, force: bool = False) -> str:
    """De lijst van tickets voor de prompt (lookup.ticket_list); leeg als het profiel er niet om vraagt ('lookup'),
    tenzij 'force' (de intake krijgt hem altijd). Een fout houdt een run niet tegen: dan is er geen lijst."""
    cfg = lookup_config(profile) or ({"chars": 4000} if force else None)
    if not cfg:
        return ""
    import lookup                                      # hier pas: lookup leest bootstrap, en dat leest dit bestand
    try:
        return lookup.ticket_list(profile, ticket, cfg["chars"])
    except Exception as exc:                            # noqa: BLE001 (zie hierboven)
        print(f"Lijst van tickets voor {ticket.get('id', '?')} niet gemaakt: {type(exc).__name__}: {exc}",
              file=sys.stderr)
        return ""


def lookup_level(profile: dict) -> str:
    """Het niveau van lookup.py voor een ticketsessie: 'session' als het profiel 'lookup' heeft, anders niets."""
    return "session" if lookup_config(profile) else ""


def bash_allowed(profile: dict) -> list[str]:
    """Het begin van elke opdracht die het profiel een sessie met de Bash-tool toestaat ('' = elke opdracht):
    'Bash(git status*)' in 'allowed_tools' geeft 'git status'."""
    found = []
    for rule in profile["allowed_tools"]:
        hit = re.fullmatch(r"Bash(?:\((.*)\))?", str(rule).strip(), re.S)
        if hit:
            found.append(re.sub(r"[:\s]*\*+$", "", hit.group(1) or "").strip())
    return found


def command_rules(profile: dict) -> str:
    """Het blok in de prompt van een ticketsessie over opdrachten die geweigerd worden, en wat wel werkt.

    Een sessie draait zonder toezicht: wat goedkeuring nodig heeft, wordt geweigerd en kost een beurt. Elke verse
    sessie ontdekte dat opnieuw (190 weigeringen in de eerste 22 tickets van één project; zie de README, 'Werkregels
    voor opdrachten'). Wat hier staat volgt uit hoe de harness een sessie start (call_claude) en uit het profiel:
    'permission_mode', 'builtin_tools' en 'allowed_tools'. Wat alleen voor één project geldt, komt als laatste regel
    uit 'command_hint' van het profiel. Leeg als de sessie geen Bash heeft of er niets geweigerd wordt. De testset
    krijgt het blok niet (build_prompt met ask=None)."""
    tools, mode, allowed = profile["builtin_tools"], profile["permission_mode"], bash_allowed(profile)

    def has(tool: str) -> bool:
        return tools is None or tool in tools

    def named(names: list[str]) -> str:
        return (", ".join(names[:-1]) + " and " + names[-1] if len(names) > 1 else names[0]) \
            + (" tools" if len(names) > 1 else " tool")

    if not has("Bash") or mode == "bypassPermissions" or "" in allowed:
        return ""
    listed = {str(rule).split("(")[0].strip() for rule in profile["allowed_tools"]}
    look = [tool for tool in ("Read", "Grep", "Glob") if has(tool)]
    edit = [tool for tool in ("Edit", "Write") if has(tool) and (mode == "acceptEdits" or tool in listed)]
    git = list(dict.fromkeys(rule for rule in allowed if rule.startswith("git ")))
    lines = [
        "Commands in this run: nobody can approve a command while you work, so a command that needs approval is "
        "refused and the call is lost. The shapes below are refused, some always and some often; use what stands "
        "next to them.",
        "- No `cd` in front of a command. The shell already starts in the project root, and after a `cd` reading "
        "files, git and writing output are refused. Use paths relative to the project root.",
        "- A chain with `&&`, `;` or `|` is refused as a whole when one part of it needs approval. Keep chains "
        "short, and when one is refused, send its parts as separate calls instead of rewording the chain."
        + (f" To look around, use the {named(look)} rather than chains of cat, ls, grep and wc." if look else ""),
    ]
    if edit:
        script = ""
        if "Write" in edit:
            script = (" For a script of your own: create the file with Write inside the project (writing outside "
                      "it, such as /tmp, is refused)"
                      + (" and run it with `python <file>`." if "python" in allowed else "."))
        lines.append(f"- Change files with the {named(edit)}, not with `sed -i` or a heredoc (`<<`).{script}")
    lines.append("- Write every command out in full. A command or path kept in a variable and used later in the same "
                 "call (`A=...; $A`) is refused.")
    if git and "git" not in allowed:
        # Alleen de git-opdrachten uit het profiel gaan door, en alleen in die vorm: 'git -C <pad> status' begint
        # niet met 'git status', en na een cd weigert Claude Code elke git-opdracht.
        shown = [f"`{rule} <file>`" if rule.endswith(" --") else f"`{rule}`" for rule in git]
        refused = [f"`git {sub}`" for sub in ("checkout", "hash-object")
                   if not any(rule.startswith(f"git {sub}") for rule in git)]
        # Mag de sessie een bestand terugzetten (git checkout of git restore), dan hoort de waarschuwing erbij: de
        # opdracht gooit ook weg wat er al stond voordat de sessie begon.
        undo = "`git checkout -- <file>`" if any(rule.startswith("git checkout") for rule in git) \
            else "`git restore <file>`" if any(rule.startswith("git restore") for rule in git) else ""
        lines.append(
            f"- git: only {' and '.join(filter(None, [', '.join(shown[:-1]), shown[-1]]))} "
            f"{'are' if len(shown) > 1 else 'is'} allowed, and only in that form: not as `git -C <path> ...` and "
            "not after a `cd`."
            + (f" {' and '.join(refused)} {'are' if len(refused) > 1 else 'is'} refused." if refused else "")
            + (f" {undo} throws away every uncommitted change in that file, also one that was there before you "
               "started: use it only to undo a change of your own, on one named file at a time, never on `.` or a "
               "folder." if undo else " Undo a change of your own with Edit." if "Edit" in edit else "")
            + (" See whether a file changed with `git status --short <file>`." if "git status" in git else ""))
    if profile["command_hint"].strip():
        lines.append("- " + profile["command_hint"].strip().replace("{home}", HOME.as_posix()))
    return "\n".join(lines)


def checks_rule(profile: dict, field: str) -> str:
    """De regel voor de intake en de planner over de controles van een taak; leeg als de poort geen selectie kent."""
    steps = [step for step in profile["gate"] if (step.get("select") or {}).get("catalog")]
    if not steps:
        return ""
    if len(steps) == 1:
        where = f"in {catalog_label(steps[0])} that cover what this task changes; read that list"
        clash = ""
    else:
        lists = "; ".join(f"{catalog_label(s)} (gate step `{s['name']}`)" for s in steps)
        where = f"that cover what this task changes, from all of these lists: {lists}; read them"
        clash = (" If a name is in more than one list, write it as `step:name` (for example "
                 f"`{steps[-1]['name']}:name`).")
    return (f"\n- `{field}`: the names of the existing checks {where}. After this task the harness runs only these "
            "checks, plus any check the task adds or whose file or script it changes; the full set runs at the "
            "end of the stage. Name every check the change could break, not just the obvious one." + clash
            + f" Write only `{NONE}` when you have read the lists and no existing check covers what this task "
            "changes: then only the checks the task adds or changes run. Leave it empty when you cannot tell: "
            "then every check runs.")


def start_rung(ticket: dict, profile: dict) -> int:
    start = 0
    for rule in profile["route"]:
        if set(l.lower() for l in rule.get("labels", [])) & set(ticket["labels"]):
            start = max(start, int(rule.get("start", 0)))
    return min(start, len(profile["ladder"]) - 1)


def ladder_for(ticket: dict, profile: dict, rung: int | None = None, model: str = "",
               effort: str = "") -> list[dict]:
    """De treden die deze run doorloopt, vanaf de starttrede van het ticket.

    Met een eigen model (uit de kop van het ticket of van --model) houden de treden hun effort en krijgen ze dat
    model; treden die daardoor gelijk worden, vallen samen. Zonder: de ladder van het profiel.
    """
    first = start_rung(ticket, profile) if rung is None else rung
    steps = [dict(step) for step in profile["ladder"][first:]]
    if not (model or effort):
        return steps
    out = []
    for step in steps:
        new = {"model": model or step["model"], "effort": effort or step["effort"]}
        if new not in out:
            out.append(new)
    return out


ASK_RULE = (
    "- You may put questions to the owner. Do that when a decision is the owner's to make and you cannot settle "
    "it from the ticket, the project's documents or the code: a choice that changes what the player or user "
    "sees, the scope of the work, or a design that is hard to change later. Ask before you build on a guess. "
    "To ask, stop and answer with status \"question\" and the questions (at most 5, in the language of the "
    "ticket; for each one give the options and the one you recommend), each question as its own item in the "
    "`questions` field of your answer. Your session continues with the answers, "
    "so leave your work as it is. Do not ask what an engineer decides alone or what you can look up.\n")
AUTO_RULE = (
    "- Auto mode: nobody answers questions during this run, so do not ask any. Where the ticket leaves a choice "
    "open, take the option that fits the project's documents and existing code best, and list every such choice "
    "under \"Assumptions\" in your summary.\n")
# Geheimen (leaks.py): elke poort zakt op een wachtwoord, sleutel of token in een bestand dat vastgelegd zou worden.
# Alleen voor ticketsessies; de vaste tekst van de testset blijft gelijk.
SECRETS_RULE = (
    "- Never write a credential (password, API key, token, private key, connection string with a password) into a "
    "file. Code reads it from an environment variable or from a local file that `.gitignore` lists (for example "
    "`.env`); commit only an example with a placeholder value (for example `.env.example` with "
    "`API_KEY=your-key-here`), and add the local file to `.gitignore` if it is not there yet. Fake values in tests "
    "say so (`test`, `fake`, `dummy`, `example` or `placeholder` in the value). The gate fails on anything that "
    "looks like a real secret in the files you changed.\n")

PERMISSION_RULE = (
    "- Instead of blocking: if the ticket can be done but only by changing a protected file that is not named in "
    "the exception above (for example an existing test script or check whose expectation the ticket contradicts, "
    "or a shared test script that has to be fixed first), do not change it and do not work around it. Ask the "
    "owner first: stop and "
    "answer with status \"permission\" and list every such file in `permissions`: `file` (path relative to the "
    "project root), `change` (what exactly you would change) and `reason` (why this ticket needs it), in the "
    "language of the ticket. Ask before you edit the file: the gate fails on a protected file you changed without "
    "permission. This is not a question, so it also works in auto mode. Your session continues when the owner "
    "has decided; leave your other work as it is. Do not ask for files that are not protected.\n")

PERMISSION_ITEM = {
    "type": "object",
    "properties": {"file": {"type": "string"}, "change": {"type": "string"}, "reason": {"type": "string"}},
    "required": ["file", "change", "reason"],
}


def result_schema(ask: bool | None) -> dict:
    """Het antwoordschema van een ticketsessie. De sessie mag 'permission' antwoorden, met de beschermde bestanden
    die ze moet wijzigen in 'permissions'; met vragen aan ook 'question', met de vragen erbij."""
    states = ["done", "blocked", "permission"] + (["question"] if ask else [])
    props = {**RESULT_SCHEMA["properties"], "status": {"type": "string", "enum": states},
             "permissions": {"type": "array", "items": PERMISSION_ITEM}}
    if ask:
        props["questions"] = {"type": "array", "items": {"type": "string"}}
    return {**RESULT_SCHEMA, "properties": props}


def permissions_of(answer: dict, snap: dict | None) -> list[dict]:
    """De beschermde bestanden die de sessie wil wijzigen, uit haar antwoord. Elk bestand wordt vergeleken met de
    beschermde bestanden van de run: een kale bestandsnaam of een patroon wordt het volledige pad ('known').
    Bestanden die de profielen niet als beschermd kennen, krijgen known=False."""
    found, seen = [], set()
    for item in answer.get("permissions") or []:
        if isinstance(item, str):
            item = {"file": item}
        if not isinstance(item, dict) or not str(item.get("file") or "").strip():
            continue
        what, why = str(item.get("change") or "").strip(), str(item.get("reason") or "").strip()
        keys = work.protected_match(snap, str(item["file"]))
        for key in keys or [work.norm_path(str(item["file"]))]:
            if key.lower() not in seen:
                seen.add(key.lower())
                found.append({"file": key, "change": what, "reason": why, "known": bool(keys)})
    return found


def permission_prompt(state: dict, decision: dict) -> tuple[str, list[str]]:
    """De prompt waarmee de sessie na het besluit van de eigenaar verdergaat, en de paden die erbij op de lijst
    'mag_wijzigen' van het ticket moeten komen. decision: {"allow": [paden], "text": toelichting}."""
    asked = [p["file"] for p in state.get("permissions") or []]
    allowed = [f for f in asked if f.lower() in {x.lower() for x in decision.get("allow") or []}]
    denied = [f for f in asked if f not in allowed]
    owner = []
    if allowed:
        owner.append("Toegestaan: " + ", ".join(allowed))
    if denied:
        owner.append("Niet toegestaan: " + ", ".join(denied))
    if (decision.get("text") or "").strip():
        owner.append("Toelichting: " + decision["text"].strip())
    parts = ["The owner decided on your request to change protected files.",
             "<owner_decision>\n" + "\n".join(owner) + "\n</owner_decision>"]
    if allowed:
        parts.append(
            f"You may now change {', '.join(allowed)}. The harness has put it on this ticket's exception list, so "
            "the gate lets changes to it through. Change it only where the ticket needs it, leave every other "
            "expectation in it as it is, and keep to what you described in your request.")
    if denied:
        parts.append(
            f"You may NOT change {', '.join(denied)}; it stays protected. If you already changed it, restore it "
            "to exactly how it was before you touched it (the gate compares it with the original). Then choose "
            "another solution that does not need that change. If there is none, answer with status \"blocked\" "
            "and say why.")
    parts.append("Continue with the ticket. The same rules apply.")
    return "\n\n".join(parts), allowed


def questions_of(answer: dict) -> list[str]:
    """De vragen uit het antwoord van een sessie. Een model zet ze soms niet in het veld 'questions' maar als
    tekst in de samenvatting; dan worden ze daaruit gehaald, en anders telt de toelichting als de ene vraag."""
    found = [str(q).strip() for q in (answer.get("questions") or []) if str(q).strip()]
    if found:
        return found
    text = str(answer.get("summary") or "")
    leak = re.search(r'name="questions">\s*(\[.*\])', text, re.S)
    if leak:
        try:
            found = [str(q).strip() for q in json.loads(leak.group(1)) if str(q).strip()]
        except ValueError:
            found = []
        if found:
            answer["summary"] = text[:leak.start()].split("</summary>")[0].rsplit("<parameter", 1)[0].strip()
            return found
    rest = str(answer.get("reason") or text).strip()
    return [rest] if rest else []


def save_state(outdir: Path, state: dict) -> None:
    (outdir / "state.json").write_text(json.dumps(state, indent=1), encoding="utf-8")


def log_qa(outdir: Path, title: str, text: str) -> None:
    with (outdir / "qa.md").open("a", encoding="utf-8") as handle:
        handle.write(f"## {title} ({stamp()})\n{text.strip()}\n\n")


def run_ticket(profile: dict, ticket_path: str, rung: int | None = None, force: bool = False,
               dry: bool = False, ask: bool | None = None, answers: str | None = None, model: str = "",
               effort: str = "", commit: bool | None = None, follow: bool | None = None, full: bool = False,
               left: int | None = None, decision: dict | None = None) -> int:
    """Voert een ticket uit. Met 'answers' gaat de run verder die op een antwoord van de eigenaar wacht.

    decision: het besluit van de eigenaar over een verzoek om een beschermd bestand te wijzigen:
    {"allow": [paden], "text": toelichting}. De run die op toestemming wacht, gaat verder; wat is toegestaan komt in
    'mag_wijzigen' van het ticket (zie work.grant), de rest blijft beschermd.
    model, effort: een ander model dan het profiel voor deze run (anders 'model:' uit de kop van het ticket).
    commit: de harness legt na een geslaagde poort zelf vast (None = 'auto_commit' van het profiel).
    follow: na een geslaagd ticket het volgende oppakken (None = 'auto_next'); 'left' = hoeveel er nog mogen.
    full: de volledige poort, ook als het ticket anders een selectie zou krijgen.

    Uitkomst: 0 geslaagd, 1 niet geslaagd, 2 ticket niet klaar, 3 geblokkeerd, 4 wacht op antwoord.
    """
    ticket = parse_ticket(ticket_path)
    root, name = profile["root"], profile["name"]
    grant: list[str] = []
    workdir, apart, locked = root, False, False              # apart: de run werkt in een eigen werkmap (work.separate)
    if answers is None and decision is None:
        apart = work.separate(profile)
        ask = profile["ask"] if ask is None else ask
        problems = ticket_problems(ticket)
        if problems and not force:
            print(f"Ticket {ticket['id']} is nog niet klaar om uit te voeren: " + "; ".join(problems))
            return 2
        # In een eigen werkmap staat het halve werk van een wachtende run niemand in de weg.
        held = [x for x in work.waiting_any(name)] if not dry and not apart else []
        if held and not force:
            # Een wachtende run heeft half werk in de projectmap staan; een tweede run zou dat door elkaar halen.
            print(f"In dit project wacht {', '.join(held)} nog op jou: op een antwoord of op toestemming voor een "
                  "beschermd bestand. Beantwoord dat eerst (answer, of allow), of start met --force als je die run "
                  "laat vallen.")
            return 2
        early = work.blocked(profile, ticket) if not force else []
        if early:
            print(f"Ticket {ticket['id']} is nog niet aan de beurt: " + "; ".join(early) + "."
                  + (" Een stadium keur je goed op de pagina van de epic of met approve." if ticket["stage"] else "")
                  + " Met --force start het ticket toch.")
            return 2
        if apart and not dry:
            beside = work.clash(profile, ticket) if not force else []
            if beside:
                print(f"Ticket {ticket['id']} kan nu niet naast het andere werk starten: " + "; ".join(beside)
                      + ". Wacht tot dat af is; met --force start het ticket toch.")
                return 2
            try:
                # Vóór de logmap ontstaat: lukt het slot niet (alle plekken bezet), dan blijft er niets achter.
                work.take_lock(name, f"run {ticket['id']}", ticket["id"], own=True, limit=work.slots(profile))
            except SystemExit as exc:
                print(exc)
                return 2
            locked = True
        outdir = RUNS / name / ticket["id"] / stamp()
        outdir.mkdir(parents=True, exist_ok=True)
        snap = snapshot(root, profile)
        (outdir / "snapshot.json").write_text(json.dumps(snap), encoding="utf-8")
        (outdir / "allow.json").write_text(json.dumps(ticket["allow"]), encoding="utf-8")
        own = model or ticket["model"]
        commit = bool(profile["auto_commit"] if commit is None else commit) and work.is_repo(root)
        follow = bool(profile["auto_next"] if follow is None else follow)
        scope = work.gate_scope(profile, ticket, full)
        (outdir / "scope.json").write_text(json.dumps(scope), encoding="utf-8")
        state = {"ticket": ticket["id"], "status": "bezig", "ask": bool(ask), "first": 0,
                 "ladder": ladder_for(ticket, profile, rung, own, effort), "attempt": 1, "round": 0, "asks": 0,
                 "session": None, "billed": 0.0, "total": 0.0, "handover": "", "questions": [],
                 "commit": commit, "next": follow,
                 "next_left": int(profile["auto_next_max"]) - 1 if left is None else left}
        prompt = None
        print(f"Ticket {ticket['id']} in {root}\nLogmap: {outdir}"
              + ("" if ask else "\nAuto-modus: de sessie stelt geen vragen.")
              + (f"\nModel voor dit ticket: {own}" + (" (uit de kop van het ticket)" if not model else "")
                 if own else "")
              + (f"\nPoort: {'volledig' if scope['full'] else 'selectie op de gewijzigde bestanden'}, want "
                 f"{scope['why']}." if selects(profile) else ""))
    else:
        found = work.waiting(name, ticket["id"]) if decision is None else work.waiting_permission(name, ticket["id"])
        if not found:
            print(f"Ticket {ticket['id']} heeft geen run die op "
                  f"{'een antwoord' if decision is None else 'toestemming'} wacht.")
            return 2
        outdir, state = found
        if state.get("workdir"):
            apart, workdir = True, Path(state["workdir"])
            if not (workdir / ".git").exists():
                print(f"De werkmap van deze run bestaat niet meer ({workdir}). Start het ticket opnieuw met run.")
                return 2
        ask = True if decision is None else bool(state.get("ask", True))
        snap = json.loads((outdir / "snapshot.json").read_text(encoding="utf-8"))
        try:
            scope = json.loads((outdir / "scope.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            scope = None                                   # een run van vóór de selectie: de volledige poort
        if decision is None:
            log_qa(outdir, f"Antwoord, ronde {state['asks']}", answers)
            free = state.pop("free", None) or []
            prompt = ("The owner answered your questions:\n\n" + answers.strip()
                      + ("\n\nYou also asked permission for files that are not protected in this project, so you do "
                         "not need permission for them: " + ", ".join(free) + ". Change them as the ticket requires."
                         if free else "")
                      + "\n\nContinue with the ticket. The same rules apply.")
            if state["asks"] >= profile["max_asks"]:
                prompt += (" This was the last round of questions: decide anything else yourself and list it under "
                           "\"Assumptions\" in your summary.")
            print(f"Ticket {ticket['id']} gaat verder met de antwoorden.\nLogmap: {outdir}")
        else:
            prompt, grant = permission_prompt(state, decision)
            owner = prompt.split("<owner_decision>\n", 1)[1].split("\n</owner_decision>", 1)[0]
            log_qa(outdir, f"Besluit over beschermde bestanden, ronde {state.get('perms', 1)}", owner)
            print(f"Ticket {ticket['id']} gaat verder na je besluit:\n  " + owner.replace("\n", "\n  ")
                  + f"\nLogmap: {outdir}")
    # HARNESS_PERMIT: de poort die de sessie zelf draait, zegt dat ze om toestemming kan vragen.
    # HARNESS_READ_DIR: die poort zet het log van een gezakte stap in de leesmap van de run (read_dir).
    env = {"HARNESS_RUN_DIR": str(outdir), "HARNESS_WORKDIR": str(workdir), "HARNESS_PERMIT": "1",
           "HARNESS_READ_DIR": str(read_dir(outdir))}
    if dry:
        return _run_loop(profile, ticket, outdir, snap, state, prompt, ask, env, True, scope)
    if not locked:
        try:
            work.take_lock(name, f"run {ticket['id']}", ticket["id"], own=apart, limit=work.slots(profile))
        except SystemExit as exc:
            if not apart:
                raise
            print(exc)                                     # alle plekken bezet: de run blijft wachten op de eigenaar
            return 2
    code = None
    try:
        if answers is None and decision is None:
            # Een nieuwe run van dit ticket: wat een eerdere run die nooit afliep in zijn leesmap liet staan, gaat weg.
            shutil.rmtree(read_dir(outdir).parent, ignore_errors=True)
        if apart and not state.get("workdir"):
            # Een nieuwe run in een eigen werkmap: de map maken (of die van de vorige, niet geslaagde run hergebruiken)
            # en de beschermde bestanden vastleggen zoals ze dáár staan.
            workdir, fresh = work.make_workdir(profile, ticket["id"])
            branch = work.branch_name(ticket["id"])
            snap = snapshot(workdir, profile)
            (outdir / "snapshot.json").write_text(json.dumps(snap), encoding="utf-8")
            (outdir / "workdir.json").write_text(
                json.dumps({"path": str(workdir), "branch": branch, "root": str(root)}), encoding="utf-8")
            state.update(workdir=str(workdir), branch=branch)
            env["HARNESS_WORKDIR"] = str(workdir)
            print(f"Werkmap: {workdir} (tak {branch}, begonnen op {work.target_branch(root)})"
                  + ("" if fresh else "; het werk van de vorige run van dit ticket staat er nog"))
        if grant:
            # Wat de eigenaar toestond, komt op de lijst van het ticket en in de lijst van deze run (voor de poort
            # die de sessie zelf draait); daarna kent dit proces het ticket zoals het nu is.
            work.grant(ticket["path"], grant)
            ticket = parse_ticket(ticket_path)
            (outdir / "allow.json").write_text(json.dumps(ticket["allow"]), encoding="utf-8")
        if answers is None and decision is None and work.is_repo(root) and not apart:
            (outdir / "files_before.json").write_text(json.dumps(work.dirty(root)), encoding="utf-8")
        code = _run_loop(profile, ticket, outdir, snap, state, prompt, ask, env, False, scope, workdir)
    finally:
        try:
            if code == 0 and not apart:
                # De poort is geslaagd: de notities van de sessie gaan nu de gedeelde documenten in, vóór wordt
                # vastgesteld wat de run wijzigde, zodat ze in dezelfde commit komen. Bij een eigen werkmap gebeurt
                # dat pas bij het samenvoegen, in de projectmap (zie _land): daar staan de documenten van nu.
                fold_notes(profile, ticket, outdir, state)
            if work.is_repo(root) and (not apart or (Path(workdir) / ".git").exists()):
                unlisted = work.record_changes(workdir, outdir,
                                               ticket["files"] and ticket["files"] + notes.own_files(profile, ticket))
                if unlisted:
                    print("\nLet op: de run wijzigde bestanden die niet bij 'Geraakte bestanden' van het ticket staan: "
                          + ", ".join(unlisted) + ". De indeling van wat tegelijk kan, ging daar niet van uit.")
                try:
                    work.save_diff(workdir, outdir)        # voor 'Wijzigingen' op de pagina en de opdracht diff
                except (OSError, ValueError) as exc:
                    print(f"\nDe diff van deze run is niet bewaard: {exc}")
                if code == 0 and apart:
                    # Geslaagd in de eigen werkmap. Vastleggen is hier: het werk op de tak van de projectmap zetten.
                    if state.get("commit"):
                        code = land(profile, ticket, outdir, state, env)
                    else:
                        state["land_note"] = "zo gevraagd (--no-commit): bekijk het werk en voeg het zelf samen."
                        save_state(outdir, state)
                        print(f"Niet samengevoegd: het werk staat in {workdir}. Voeg het samen met 'commit' of op "
                              "de pagina van het ticket.")
                elif code == 0 and state.get("commit"):
                    state["committed"] = work.auto_commit(profile, ticket, outdir)
                    save_state(outdir, state)
                    if state["committed"] and chat.tags(outdir):
                        chat.note(outdir, chat.tags(outdir)[-1], "Vastgelegd in git", "", True)
        finally:
            work.drop_lock(name)
            if code != 4:
                drop_read_dir(outdir)                      # wacht de run op de eigenaar, dan blijft de leesmap
    return code


def fold_notes(profile: dict, ticket: dict, outdir: Path, state: dict) -> dict | None:
    """Zet de notities van een geslaagd ticket in de gedeelde documenten van de projectmap (notes.fold), en meldt
    de uitkomst in de stand van de run en in het gesprek. None als het project geen notities gebruikt."""
    try:
        folded = notes.fold(profile, ticket, outdir)
    except (OSError, ValueError) as exc:
        folded = {"ok": False, "decisions": [], "files": [], "text": f"De notities zijn niet verwerkt: {exc}"}
    if folded:
        state["notes"] = folded
        save_state(outdir, state)
        print(("\nNotities verwerkt: " if folded["ok"] else "\nLET OP: ") + folded["text"])
        if chat.tags(outdir):
            chat.note(outdir, chat.tags(outdir)[-1],
                      "Notities verwerkt" if folded["ok"] else "Notities niet verwerkt", folded["text"],
                      folded["ok"])
    return folded


def land_note(outdir: Path, state: dict, text: str, title: str = "Niet samengevoegd", ok: bool | None = False) -> None:
    """Zet in de stand van de run en in het gesprek waarom het samenvoegen (nog) niet lukte, en meldt het."""
    state["land_note"] = text
    save_state(outdir, state)
    if chat.tags(outdir):
        chat.note(outdir, chat.tags(outdir)[-1], title, text, ok)
    print(f"{title}: {text}")


def land(profile: dict, ticket: dict, outdir: Path, state: dict, env: dict | None = None,
         message: str = "") -> int:
    """Zet het werk van een ticket uit zijn eigen werkmap als één commit op de tak van de projectmap.

    Eén ticket tegelijk (work.take_landing). Is de tak van de projectmap sinds het begin van de run verder gegaan,
    dan komt dat werk eerst in de werkmap (git merge) en draait de poort daar opnieuw, op het geheel. Botst het, dan
    lost de sessie van het ticket het op; zakt de poort, dan krijgt ze de herkansingen van het profiel. De volledige
    poort van een stadium draait hier, bij het laatste ticket van het stadium dat samenvoegt. Daarna worden de
    werkmap en de eigen tak opgeruimd.

    Uitkomst: 0 als de run klaar is (state['committed'] zegt of het werk er nu staat; zo niet, dan blijft het ticket
    'wacht op samenvoegen' en staat de reden in state['land_note']), 1 als het geheel de poort niet haalt of de
    botsing niet is opgelost: het ticket is dan gezakt en de werkmap blijft staan.
    """
    name, root, tid = profile["name"], profile["root"], ticket["id"]
    workdir, branch = Path(state["workdir"]), state.get("branch") or work.branch_name(ticket["id"])
    env = env or {"HARNESS_RUN_DIR": str(outdir), "HARNESS_WORKDIR": str(workdir), "HARNESS_PERMIT": "1",
                  "HARNESS_READ_DIR": str(read_dir(outdir))}
    state.update(committed=False, landed=False)
    state.pop("land_note", None)
    save_state(outdir, state)
    print("\nSamenvoegen met de tak van de projectmap:", flush=True)
    if not work.take_landing(name, tid, float(profile["session_timeout_s"])):
        land_note(outdir, state, "een ander ticket was te lang bezig met samenvoegen. Probeer het opnieuw met "
                                 "'commit' of op de pagina van het ticket.")
        return 0
    try:
        return _land(profile, ticket, outdir, state, env, workdir, branch, message)
    finally:
        work.drop_landing(name)


def _land(profile: dict, ticket: dict, outdir: Path, state: dict, env: dict, workdir: Path, branch: str,
          message: str) -> int:
    name, root, tid, git = profile["name"], profile["root"], ticket["id"], work.git
    row = {"project": name, "ticket": tid, "attempt": state.get("attempt", 1), "round": state.get("round", 0),
           "model": state.get("model", ""), "effort": state.get("effort", "")}
    schema = result_schema(False)
    try:
        first = json.loads((outdir / "scope.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        first = {"full": True}

    def failed(text: str, gate: dict | None = None) -> int:
        """Het geheel haalt het niet: het ticket is gezakt en gaat terug naar de eigenaar; de werkmap blijft."""
        state.update(status="gezakt", failed_step=(gate or {}).get("failed_step", "") or "samenvoegen",
                     gate_summary=(gate or {}).get("summary", "")[-6000:])
        ledger("tickets.csv", RUN_COLUMNS, {**row, "time": stamp(), "agent_status": "samenvoegen", "gate": "gezakt",
                                            "failed_step": state["failed_step"]})
        land_note(outdir, state, text)
        return 1

    def session(prompt: str, label: str) -> dict:
        """Eén beurt van de sessie van het ticket, om een botsing of een gezakte poort na het samenvoegen op te lossen."""
        state["lands"] = state.get("lands", 0) + 1
        tag = f"a{state.get('attempt', 1)}s{state['lands']}"
        res = call_claude(prompt, workdir, profile, outdir, tag, state.get("model") or profile["ladder"][0]["model"],
                          state.get("effort") or profile["ladder"][0]["effort"], schema, resume=state.get("session"),
                          env=env, inbox=True, reads=read_dir(outdir), dirs=knowledge.session_dirs(profile, ticket),
                          lookup=lookup_level(profile))
        answer, use = structured(res), usage_of(res)
        if state.get("session") and use["session"] == state["session"]:
            whole = use["cost_usd"]
            use["cost_usd"] = round(max(whole - state.get("billed", 0.0), 0.0), 4)
            state["billed"] = whole
        state["session"] = use["session"] or state.get("session")
        state["total"] = round(state.get("total", 0.0) + use["cost_usd"], 4)
        ledger("tickets.csv", RUN_COLUMNS, {**row, "time": stamp(), "agent_status": label, **use})
        save_state(outdir, state)
        print(f"  sessie ({label}): {answer['status']}, {use['turns']} beurten, ${use['cost_usd']}, {use['seconds']} s")
        return answer

    for _ in range(4):                                     # de tak van de projectmap kan intussen weer verder zijn
        target = work.target_branch(root)
        if not target:
            land_note(outdir, state, f"de projectmap {root} staat niet op een tak (losse HEAD). Zet hem op de tak "
                                     "waar het werk op moet komen en voeg dan samen.")
            return 0
        if not work.commit_all(workdir, f"{tid}: werk in de werkmap"):
            land_note(outdir, state, f"het werk in {workdir} is niet vast te leggen op de eigen tak (git commit "
                                     "mislukt; een hook of een ontbrekende naam in git?).")
            return 0
        tip = git(root, "rev-parse", target)[1].strip()
        moved = git(workdir, "merge-base", "--is-ancestor", tip, "HEAD")[0] != 0
        if moved:
            print(f"  {target} is verder gegaan sinds dit ticket begon; dat werk komt eerst in de werkmap.", flush=True)
            rc, out, err = git(workdir, "merge", "--no-ff", "-m", f"{tid}: {target} erbij", tip)
            clashing = [x for x in git(workdir, "diff", "--name-only", "--diff-filter=U", "-z")[1].split("\0") if x]
            if rc != 0 and not clashing:
                git(workdir, "merge", "--abort")
                return failed(f"git kon {target} niet in de werkmap samenvoegen: {(err or out).strip()[:400]}")
            if clashing:
                print(f"  botsing in: {', '.join(clashing)}", flush=True)
                answer = {"status": "aborted", "summary": "er is geen sessie meer om de botsing op te lossen"}
                if state.get("session"):
                    answer = session(
                        f"The gate passed on your work for this ticket. Meanwhile other tickets were committed to "
                        f"`{target}`, and merging those into your working folder gave conflicts in: "
                        f"{', '.join(clashing)}.\n\nThese files now contain conflict markers (<<<<<<<, =======, "
                        ">>>>>>>). Resolve every conflict so that both sides keep working: what the other tickets "
                        f"changed stays as it is on `{target}`, and this ticket still does what it asks. Only edit "
                        "files; do not run git commands that change the repository (no add, commit, merge, rebase, "
                        "reset or checkout). The harness finishes the merge and runs the gate again. The same rules "
                        "apply.", "botsing")
                left = [f for f in clashing if (workdir / f).is_file() and re.search(
                    r"(?m)^(<<<<<<<|>>>>>>>) ", (workdir / f).read_text(encoding="utf-8", errors="replace"))]
                if answer.get("status") != "done" or left:
                    git(workdir, "merge", "--abort")
                    return failed(f"het werk botst met {target} in {', '.join(clashing)} en de sessie loste dat niet "
                                  f"op ({(answer.get('reason') or answer.get('summary') or '')[:300]}). De werkmap "
                                  "staat weer zoals vóór het samenvoegen.")
                if git(workdir, "add", "-A")[0] != 0 or git(workdir, "commit", "-q", "--no-edit")[0] != 0:
                    git(workdir, "merge", "--abort")
                    return failed(f"de opgeloste botsing met {target} is niet vast te leggen in de werkmap.")
        # De poort op het geheel: nodig als er werk van anderen bij kwam, of als dit het laatste ticket van zijn
        # stadium is en de run zelf alleen een selectie draaide.
        scope = work.gate_scope(profile, ticket, full="--full" in str(first.get("why", "")))
        if moved or (selects(profile) and scope["full"] and not first.get("full")):
            rounds = 0
            while True:
                changed = work.since_base(workdir, work.base_of(workdir, root))
                tag = f"land{state.get('lands', 0)}r{rounds}"
                # De beschermde bestanden tegenover de projectmap van nu: wat andere tickets er met toestemming aan
                # wijzigden hoort erbij, wat dit ticket eraan wijzigde niet (behalve 'mag_wijzigen').
                gate = run_gate(profile, workdir, outdir, snapshot(root, profile), ticket["allow"],
                                prefix=f"{tag}_gate", scope=scope, changed=changed, clear=True)
                if chat.tags(outdir):
                    chat.note(outdir, chat.tags(outdir)[-1], "Poort na samenvoegen geslaagd" if gate["ok"] else
                              "Poort na samenvoegen gezakt", gate["summary"], gate["ok"])
                print("  " + gate["summary"].replace("\n", "\n  "), flush=True)
                if gate["ok"]:
                    break
                if rounds >= profile["fix_rounds"] or not state.get("session"):
                    return failed(f"na het samenvoegen met {target} zakt de poort"
                                  + (f" op stap '{gate['failed_step']}'" if gate.get("failed_step") else "")
                                  + ". Het samengevoegde werk staat in de werkmap.", gate)
                rounds += 1
                answer = session(
                    f"Other tickets were committed to `{target}` and merged into your working folder. On the "
                    f"combined work the gate does not pass:\n\n{readable(gate, read_dir(outdir))}\n\n"
                    "Fix this so that both this "
                    "ticket and the other tickets' work keep working. Only edit files; do not run git commands "
                    "that change the repository. The same rules apply.", "herstel")
                if answer.get("status") != "done":
                    return failed(f"na het samenvoegen met {target} zakt de poort en de sessie loste dat niet op "
                                  f"({(answer.get('reason') or answer.get('summary') or '')[:300]}).", gate)
                if not work.commit_all(workdir, f"{tid}: herstel na samenvoegen"):
                    return failed("het herstel na het samenvoegen is niet vast te leggen in de werkmap.", gate)
            work.record_changes(workdir, outdir,
                                ticket["files"] and ticket["files"] + notes.own_files(profile, ticket))
            try:
                work.save_diff(workdir, outdir)
            except (OSError, ValueError):
                pass
        # Het werk op de tak van de projectmap zetten, als één commit met het ticket-id.
        if work.target_branch(root) != target or git(root, "rev-parse", target)[1].strip() != tip:
            continue                                       # iemand legde intussen iets vast in de projectmap: opnieuw
        staged = [s for s in git(root, "diff", "--cached", "--name-only")[1].splitlines() if s]
        if staged:
            land_note(outdir, state, "in de projectmap staan al bestanden klaar om vast te leggen (staged): "
                                     + ", ".join(staged[:5]) + ". Leg die eerst zelf vast of haal ze uit de index.")
            return 0
        # Gedeelde documenten (notities) die in de projectmap al gewijzigd en niet vastgelegd zijn: werk van een
        # andere sessie. Die gaan straks niet mee in de commit van dit ticket.
        shared = notes.own_files(profile, ticket)[1:]
        loose = [p for p in work.dirty(root) if any(work._same(p, s) for s in shared)] if shared else []
        rc, out, err = git(root, "merge", "--squash", branch)
        if rc != 0:
            if git(root, "diff", "--cached", "--quiet")[0] != 0:
                git(root, "reset", "--merge")
            land_note(outdir, state, "git kon het werk niet in de projectmap zetten; meestal staan daar eigen "
                                     "wijzigingen in dezelfde bestanden. Leg die vast of zet ze weg. Melding van "
                                     f"git: {(err or out).strip()[:400]}")
            return 0
        # De notities van het ticket gaan hier de gedeelde documenten in: in de projectmap, waar de documenten van
        # nu staan en de nummers van de beslissingen kloppen, en vóór de commit, zodat ze erin meekomen.
        folded = fold_notes(profile, ticket, outdir, state)
        if folded and folded["ok"]:
            git(root, "add", "-A", "--", notes.own_files(profile, ticket)[0])   # het notitiebestand is nu weg
            mine = [f for f in folded["files"] if f not in loose]
            if mine:
                git(root, "add", "--", *mine)
            if len(mine) < len(folded["files"]):
                print("Al gewijzigd in de projectmap en daarom niet mee vastgelegd: "
                      + ", ".join(f for f in folded["files"] if f in loose) + ". De notities van dit ticket staan er "
                      "wel in; leg die bestanden vast samen met het andere werk dat erin zit.")
        sha = ""
        # Het laatste vangnet vóór de commit: geen geheimen in wat er nu klaarstaat (ook wat het samenvoegen of de
        # notities erbij brachten).
        staged = [s for s in git(root, "-c", "core.quotepath=false", "diff", "--cached", "--name-only")[1]
                  .splitlines() if s]
        found = leaks.scan(root, staged, profile.get("secrets_allow")) or []
        if found:
            git(root, "reset", "--merge")
            land_note(outdir, state, "er staan mogelijke geheimen in wat vastgelegd zou worden; er is niets "
                                     "vastgelegd:\n  " + "\n  ".join(found) + "\n" + "\n".join(leaks.advice(found)))
            return 0
        if git(root, "diff", "--cached", "--quiet")[0] != 0:
            subject, body = work.commit_text(profile, ticket, message)
            rc, out, err = git(root, "commit", "-m", subject, "-m", body)
            if rc != 0:
                git(root, "reset", "--merge")
                land_note(outdir, state, f"git commit in de projectmap mislukte: {(out + err).strip()[:400]}")
                return 0
            sha = git(root, "rev-parse", "--short", "HEAD")[1].strip()
        state.update(committed=True, landed=True, landed_as=sha)
        state.pop("land_note", None)
        save_state(outdir, state)
        ledger("tickets.csv", RUN_COLUMNS, {**row, "time": stamp(), "agent_status": "samenvoegen", "gate": "ok"})
        text = (f"Vastgelegd op {target} als {sha}: {work.commit_text(profile, ticket, message)[0]}" if sha else
                f"Het ticket wijzigde niets tegenover {target}; er is niets vast te leggen.")
        left = work.drop_workdir(profile, tid)
        if chat.tags(outdir):
            chat.note(outdir, chat.tags(outdir)[-1], "Samengevoegd", text + (f"\n{left}" if left else ""), True)
        print(f"{text} Er is niets gepusht." + (f"\n{left}" if left else ""))
        return 0
    land_note(outdir, state, "de tak van de projectmap bleef veranderen tijdens het samenvoegen. Probeer het opnieuw "
                             "met 'commit' of op de pagina van het ticket.")
    return 0


def land_waiting(profile: dict, ticket: dict, message: str = "") -> int:
    """De opdracht commit voor een ticket dat op samenvoegen wacht: voegt het alsnog samen (zie land)."""
    name, tid = profile["name"], ticket["id"]
    found = work.unlanded(name, tid)
    if not found:
        print(f"{tid} wacht niet op samenvoegen.")
        return 2
    outdir, state = found
    if not (Path(state["workdir"]) / ".git").exists():
        print(f"De werkmap van {tid} bestaat niet meer ({state['workdir']}). Voer het ticket opnieuw uit.")
        return 1
    try:
        work.take_lock(name, f"commit {tid}", tid, own=True, limit=work.slots(profile))
    except SystemExit as exc:
        print(exc)
        return 2
    try:
        code = land(profile, ticket, outdir, state, message=message)
    finally:
        work.drop_lock(name)
        drop_read_dir(outdir)
    return code if code else (0 if state.get("committed") else 1)


def _run_loop(profile: dict, ticket: dict, outdir: Path, snap: dict, state: dict, prompt: str | None,
              ask: bool, env: dict, dry: bool, scope: dict | None = None, workdir: Path | None = None) -> int:
    # root: waar de sessie werkt en de poort draait. Dat is de projectmap, of de eigen werkmap van het ticket.
    root, schema = Path(workdir or profile["root"]), result_schema(ask)
    # Een run die al wachtte toen de keuze van een model per ticket erbij kwam, heeft geen eigen ladder.
    ladder = state["ladder"] if "ladder" in state else profile["ladder"]
    answer, gate = {"summary": ""}, {"summary": ""}
    told = ""                                              # de uitslag van de poort zoals de sessie hem krijgt
    while state["first"] + state["attempt"] - 1 < len(ladder):
        step = ladder[state["first"] + state["attempt"] - 1]
        model, effort, attempt = step["model"], step["effort"], state["attempt"]
        if prompt is None:
            print(f"\nPoging {attempt}: {model}, effort {effort}")
            prompt = build_prompt(ticket, profile, state["handover"], ask, bool(state.get("commit")))
            state.update(session=None, billed=0.0)
        while state["round"] <= profile["fix_rounds"]:
            rnd = state["round"]
            tag = (f"a{attempt}r{rnd}" + (f"v{state['asks']}" if state["asks"] else "")
                   + (f"p{state['perms']}" if state.get("perms") else "")
                   + (f"m{state['said']}" if state.get("said") else "")
                   + (f"l{state['limits']}" if state.get("limits") else ""))
            res = call_claude(prompt, root, profile, outdir, tag, model, effort, schema,
                              resume=state["session"], env=env, dry=dry, inbox=True, reads=read_dir(outdir),
                              dirs=knowledge.session_dirs(profile, ticket), lookup=lookup_level(profile))
            if dry:
                print(f"\n--- prompt ---\n{prompt}")
                return 0
            answer, use = structured(res), usage_of(res)
            # Een voortgezette sessie meldt de kosten van de hele sessie tot dan toe (de tokens wel per ronde).
            # Boek alleen wat deze ronde erbij kwam, anders telt een herkansing de eerste ronde nog een keer mee.
            if state["session"] and use["session"] == state["session"]:
                whole = use["cost_usd"]
                use["cost_usd"] = round(max(whole - state["billed"], 0.0), 4)
                state["billed"] = whole
            else:
                state["billed"] = use["cost_usd"]
            state["session"] = use["session"] or state["session"]
            state["total"] = round(state["total"] + use["cost_usd"], 4)
            row = {"time": stamp(), "project": profile["name"], "ticket": ticket["id"], "attempt": attempt,
                   "round": rnd, "model": model, "effort": effort}
            if res.get("limit") and answer["status"] == "aborted":
                # De gebruikslimiet van het abonnement is op. Dat zegt niets over het werk: de run wacht tot de
                # reset en gaat dan verder in dezelfde sessie, zonder dat het als poging of herkansing telt.
                ledger("tickets.csv", RUN_COLUMNS, {**row, "agent_status": "limiet", **use})
                if not wait_for_limit(profile, ticket, outdir, state, res["limit"], tag):
                    return 3
                state["limits"] = state.get("limits", 0) + 1
                if state["session"]:
                    prompt = ("Your session was interrupted because the usage limit of the subscription was reached. "
                              "It has reset now. Continue with the ticket where you left off; check what is already "
                              "in the working tree first. The same rules apply.")
                else:
                    prompt = build_prompt(ticket, profile, state["handover"], ask, bool(state.get("commit")))
                continue
            if res.get("auth") and answer["status"] == "aborted":
                # Claude Code is niet aangemeld. Dat zegt niets over het werk, en de poort draaien of een zwaarder
                # model proberen helpt niet: de run stopt hier, zonder dat het als mislukte poging telt.
                ledger("tickets.csv", RUN_COLUMNS, {**row, "agent_status": "aanmelden", **use})
                state.update(status="geblokkeerd", stop="aanmelden", reason=str(res["result"]), summary="")
                save_state(outdir, state)
                chat.note(outdir, tag, "Niet aangemeld", str(res["result"]), False)
                print(f"\nGESTOPT: {res['result']}\nDe wijzigingen tot nu toe staan nog in de werkmap.")
                return 3
            alive = answer["status"] != "aborted" and bool(state["session"])
            late = chat.take(outdir) if alive else ""
            if late:
                # Een bericht van de eigenaar dat de sessie niet meer las: zij gaat er eerst mee verder, vóór de
                # poort of haar vragen. Dit telt niet als herkansing.
                ledger("tickets.csv", RUN_COLUMNS, {**row, "agent_status": "bericht", **use})
                print(f"  sessie: {answer['status']}, {use['turns']} beurten, ${use['cost_usd']}, {use['seconds']} s")
                print("  Na haar antwoord kwam een bericht van jou binnen; de sessie gaat er eerst mee verder.")
                state["said"] = state.get("said", 0) + 1
                prompt = late
                continue
            asking = answer["status"] == "question"
            questions = questions_of(answer) if asking else []
            blocked = answer["status"] == "blocked" or (asking and (not ask or not questions))
            # Een beschermd bestand dat gewijzigd moet worden: de sessie meldt het zelf, vóór ze eraan zit
            # (status 'permission', of 'permissions' naast haar andere antwoord), of de poort ziet het achteraf.
            wants, source = [], "gemeld"
            free: list[str] = []            # onbeschermde bestanden waarvoor de sessie naast haar vragen toestemming vroeg
            if not blocked and answer["status"] in ("permission", "done", "question") \
                    and (answer["status"] == "permission" or answer.get("permissions")):
                wants = permissions_of(answer, snap)
                if wants:
                    asking = False
                elif answer["status"] == "permission":
                    blocked = True
                    answer["reason"] = answer.get("reason") or "De sessie vroeg om toestemming maar noemde geen bestand."
            also = (questions or [str(q).strip() for q in answer.get("questions") or [] if str(q).strip()]) if ask else []
            if wants and not any(w["known"] for w in wants) and also:
                # Geen van deze bestanden is beschermd, maar de sessie stelde er ook vragen bij. Die gaan naar de
                # eigenaar; dat ze voor deze bestanden geen toestemming nodig heeft, hoort ze bij zijn antwoord.
                # (21 november 2026: de vragen verdwenen en de sessie ging door zonder antwoord.)
                free, wants = [w["file"] for w in wants], []
                asking, questions = True, also
            if wants and not any(w["known"] for w in wants):
                # Geen van deze bestanden is beschermd: er is niets te beslissen, de sessie gaat gewoon door.
                ledger("tickets.csv", RUN_COLUMNS, {**row, "time": stamp(), "agent_status": "permission", **use})
                print(f"  sessie: vroeg toestemming voor onbeschermde bestanden ({', '.join(w['file'] for w in wants)}); "
                      "ze gaat door zonder te wachten.")
                state["said"] = state.get("said", 0) + 1
                prompt = ("These files are not protected in this project, so you do not need permission: "
                          + ", ".join(w["file"] for w in wants) + ". Change them as the ticket requires and "
                          "continue. The same rules apply.")
                continue
            stop = blocked or asking or bool(wants)
            lacking = [] if stop else notes.problems(profile, ticket, root)   # root: ook de eigen werkmap van de run
            if lacking and alive and state.get("notes_asks", 0) < notes.REMINDERS:
                # Het notitiebestand ontbreekt of klopt niet. De sessie maakt het eerst af, vóór de poort draait;
                # dat telt niet als herkansing.
                ledger("tickets.csv", RUN_COLUMNS, {**row, "time": stamp(), "agent_status": "notities", **use})
                print(f"  sessie: {answer['status']}, {use['turns']} beurten, ${use['cost_usd']}, {use['seconds']} s")
                print("  Het notitiebestand is nog niet in orde; de sessie maakt het eerst af:\n    "
                      + "\n    ".join(lacking))
                state["notes_asks"] = state.get("notes_asks", 0) + 1
                state["said"] = state.get("said", 0) + 1
                prompt = notes.reminder(profile, ticket, lacking)
                continue
            gate = {"ok": False, "failed_step": "", "summary": ""} if stop else \
                run_gate(profile, root, outdir, snap, ticket["allow"], prefix=f"{tag}_gate", scope=scope,
                         changed=work.changed_now(root, outdir), permit=True, clear=True)
            if lacking and gate["ok"]:
                gate = notes.failed(gate, lacking, profile, ticket)   # de rest slaagde; zonder notities telt het niet
                add_step(outdir, f"{tag}_gate", "notities", False, "; ".join(lacking))
            # Zakte een stap, dan noemt de uitslag voor de sessie het log in de leesmap: de logmap mag ze niet lezen.
            told = gate["summary"] if stop or gate["ok"] else readable(gate, read_dir(outdir))
            if not stop and not gate["ok"] and gate.get("violation_files") and answer["status"] == "done" and alive:
                # De poort zag dat de sessie een beschermd bestand wijzigde zonder te vragen. Dat is geen gewone
                # mislukking: de eigenaar beslist of het mag.
                source, stop = "poort", True
                wants = [{"file": f, "known": True, "reason": "",
                          "change": "De sessie heeft dit bestand al aangepast (de poort zag: "
                                    + "; ".join(v.split(": ", 1)[1] for v in gate["violations"]
                                                if v.split(": ", 1)[0] == f) + ")."}
                         for f in gate["violation_files"]]
            ledger("tickets.csv", RUN_COLUMNS, {
                **row, "time": stamp(),
                "agent_status": "blocked" if blocked else "permission" if wants else
                                "question" if asking else answer["status"],
                "gate": "" if stop else ("ok" if gate["ok"] else "gezakt"),
                "failed_step": gate["failed_step"], **use,
            })
            if source == "poort":
                chat.note(outdir, tag, "Poort: beschermde bestanden gewijzigd zonder toestemming",
                          "\n".join(gate["violations"]), False)
            elif not stop:
                chat.note(outdir, tag, "Poort geslaagd" if gate["ok"] else "Poort gezakt", gate["summary"], gate["ok"])
            # Wat de eigenaar stuurde terwijl de poort draaide, krijgt de sessie alsnog.
            late = chat.take(outdir) if alive and not stop else ""
            print(f"  sessie: {answer['status']}, {use['turns']} beurten, ${use['cost_usd']}, {use['seconds']} s")
            if wants:
                state.update(status="toestemming", perms=state.get("perms", 0) + 1, permissions=wants,
                             perm_source=source, questions=[str(q).strip() for q in answer.get("questions") or []
                                                            if str(q).strip()],
                             summary=answer.get("summary", ""), reason=answer.get("reason", ""),
                             model=model, effort=effort)
                save_state(outdir, state)
                lines = "\n".join(f"- {w['file']}\n    wat: {w['change'] or '(niet opgegeven)'}\n"
                                  f"    waarom: {w['reason'] or '(niet opgegeven)'}" for w in wants)
                log_qa(outdir, f"{'Poort zag wijziging van' if source == 'poort' else 'Toestemming gevraagd voor'} "
                               f"beschermde bestanden, ronde {state['perms']}", lines)
                rel = ticket["path"].relative_to(HOME).as_posix() if HOME in ticket["path"].parents else ticket["path"]
                head = ("DE POORT ZAG dat de sessie beschermde bestanden wijzigde zonder toestemming:"
                        if source == "poort" else "DE SESSIE VRAAGT TOESTEMMING om beschermde bestanden te wijzigen:")
                print(f"\n{head}\n{lines}\n\nWat de sessie zegt: {answer.get('summary', '')}\n\n"
                      f"Sta toe en ga verder:  python harness/harness.py allow --project {profile['name']} {rel}\n"
                      f"Weiger:                python harness/harness.py allow --project {profile['name']} {rel} --deny\n"
                      "of op de overzichtspagina. De run gaat daarna verder in dezelfde sessie.")
                return 4
            if asking and not blocked:
                if state["asks"] >= profile["max_asks"]:
                    state.update(status="geblokkeerd", stop="max_asks", summary=answer.get("summary", ""),
                                 reason=f"De sessie bleef na {profile['max_asks']} vragenrondes doorvragen.")
                    save_state(outdir, state)
                    print(f"\nGESTOPT: de sessie vraagt na {profile['max_asks']} vragenrondes nog door. "
                          "Verwerk de antwoorden in het ticket en start opnieuw.")
                    return 3
                state.update(status="vraag", asks=state["asks"] + 1, questions=questions, free=free,
                             summary=answer.get("summary", ""), model=model, effort=effort)
                save_state(outdir, state)
                numbered = "\n".join(f"{i}. {q}" for i, q in enumerate(questions, start=1))
                if free:
                    numbered += (f"\n\nDe sessie vroeg ook toestemming voor {', '.join(free)}. Dat is in dit project "
                                 "niet beschermd: bij je antwoord krijgt ze te horen dat ze het mag wijzigen.")
                log_qa(outdir, f"Vragen, ronde {state['asks']}", numbered)
                rel = ticket["path"].relative_to(HOME).as_posix() if HOME in ticket["path"].parents else ticket["path"]
                print(f"\nDE SESSIE HEEFT VRAGEN (ronde {state['asks']}):\n{numbered}\n\n"
                      f"Wat er tot nu toe is gedaan: {answer.get('summary', '')}\n\n"
                      f"Antwoord met:  python harness/harness.py answer --project {profile['name']} {rel}\n"
                      "of op de overzichtspagina. De run gaat daarna verder in dezelfde sessie.")
                return 4
            if blocked:
                state.update(status="geblokkeerd", stop="agent", summary=answer.get("summary", ""),
                             reason=answer.get("reason", ""))
                save_state(outdir, state)
                print(f"\nGEBLOKKEERD door de agent: {answer.get('reason') or answer['summary']}")
                print("Pas het ticket aan en start opnieuw. Er is niet geëscaleerd.")
                return 3
            print("  " + gate["summary"].replace("\n", "\n  "))
            if gate["ok"] and late:
                print("  Tijdens de poort kwam een bericht van jou binnen; de sessie gaat er eerst mee verder.")
                state["said"] = state.get("said", 0) + 1
                prompt = "The gate passed on your work so far.\n\n" + late
                continue
            if gate["ok"]:
                state.update(status="geslaagd", summary=answer.get("summary", ""), model=model, effort=effort)
                save_state(outdir, state)
                print(f"\nGESLAAGD. Totale kosten ${state['total']}. Samenvatting van de agent:\n{answer['summary']}")
                if not state.get("commit") and not state.get("workdir"):
                    print("Niets is gecommit: bekijk de wijzigingen en commit zelf.")
                return 0
            if answer["status"] == "aborted" or not state["session"]:
                break                                  # budget op of sessie mislukt: niet in dezelfde sessie verder
            prompt = (f"The gate did not pass:\n\n{told}\n\nFix this. The same rules apply."
                      + (f"\n\n{late}" if late else ""))
            state["round"] += 1
        state["handover"] = (
            f"A previous attempt ({model}, effort {effort}) did not pass the gate. Its changes are still in the "
            f"working tree; judge them critically and keep, fix or redo them.\n"
            f"Its own summary: {answer['summary'][:1500]}\n\nLast gate result:\n{told}")
        state.update(attempt=attempt + 1, round=0)
        prompt = None

    state.update(status="gezakt", failed_step=gate.get("failed_step", ""), gate_summary=gate.get("summary", "")[-6000:],
                 summary=answer.get("summary", ""))
    save_state(outdir, state)
    if chat.tags(outdir):
        chat.note(outdir, chat.tags(outdir)[-1], "Niet geslaagd na alle treden",
                  "De wijzigingen van de laatste poging staan nog in de werkmap; het ticket gaat terug naar jou.", False)
    print(f"\nNIET GESLAAGD na alle treden. Totale kosten ${state['total']}. "
          "De wijzigingen van de laatste poging staan nog in de werkmap; het ticket gaat terug naar jou.")
    return 1


def wait_for_limit(profile: dict, ticket: dict, outdir: Path, state: dict, hit: dict, tag: str) -> bool:
    """Wacht tot de gebruikslimiet weer vrij is. False als dat te lang duurt: de run stopt dan als geblokkeerd.

    Het proces blijft intussen lopen en houdt het project vast, zodat er geen ander ticket op het halve werk start.
    Staat doorwerken aan, dan zegt het vakje op de pagina waarop het wacht.
    """
    name, now = profile["name"], time.time()
    until = hit["until"] if hit["until"] > now else now + LIMIT_GUESS_S
    when = time.strftime("%H:%M" if until - now < 20 * 3600 else "%d-%m %H:%M", time.localtime(until))
    known = "" if hit["until"] else " (de resettijd is onbekend; de harness probeert het dan opnieuw)"
    longest = float(profile.get("limit_wait_h", 6)) * 3600
    if until - now > longest or state.get("limits", 0) >= LIMIT_MAX_WAITS:
        why = (f"de gebruikslimiet van je abonnement is op tot {when}"
               + (f", langer dan de {profile.get('limit_wait_h', 6)} uur die de harness wacht (limit_wait_h)"
                  if until - now > longest else f", na {LIMIT_MAX_WAITS} keer wachten"))
        state.update(status="geblokkeerd", stop="limiet", reason=why[0].upper() + why[1:] + ".",
                     summary=hit.get("text", ""))
        save_state(outdir, state)
        chat.note(outdir, tag, "Gebruikslimiet bereikt", why[0].upper() + why[1:] + ".", False)
        print(f"\nGESTOPT: {why}. De wijzigingen tot nu toe staan nog in de werkmap; start het ticket opnieuw "
              "als de limiet weer vrij is.")
        return False
    state.update(status="limiet", limit_until=round(until))
    save_state(outdir, state)
    chat.note(outdir, tag, "Gebruikslimiet bereikt",
              f"De run wacht tot {when}{known} en gaat dan verder in dezelfde sessie.", False)
    work.note_nonstop(name, wacht=f"{ticket['id']} wacht op de gebruikslimiet tot {when}")
    print(f"\nDE GEBRUIKSLIMIET VAN JE ABONNEMENT IS BEREIKT{known}. De run wacht tot {when} en gaat dan verder "
          "in dezelfde sessie. Dit telt niet als mislukte poging.", flush=True)
    time.sleep(max(until - time.time(), 0) + LIMIT_MARGIN_S)
    state["status"] = "bezig"
    state.pop("limit_until", None)
    save_state(outdir, state)
    work.note_nonstop(name, wacht="")
    print(f"Verder na de gebruikslimiet ({time.strftime('%H:%M')}).", flush=True)
    return True


def follow_up(profile: dict, ticket: dict, code: int) -> int:
    """Na een geslaagd ticket: pak het volgende op, als de run dat moest doen en niets het tegenhoudt.

    Of er wordt doorgewerkt staat in de stand van de run ('next'), zodat ook een run die na een antwoord van de
    eigenaar slaagt, doorgaat. De keten stopt bij alles wat niet geslaagd is, bij werk dat niet is vastgelegd
    terwijl dat wel moest, bij een test van de eigenaar en na 'auto_next_max' tickets.

    Staat doorwerken voor het project aan (work.nonstop), dan gaat de keten over epics heen door, zonder maximum,
    tot er niets meer aan de beurt is of de eigenaar het uitzet; dat wordt vóór elk volgend ticket opnieuw gelezen.
    Een gezakt of geblokkeerd ticket en werk dat niet is vastgelegd zetten doorwerken uit.
    """
    name = profile["name"]
    while True:
        always = work.nonstop(name)
        if always["aan"]:
            work.note_nonstop(name, laatste=ticket["id"])
            if code in (1, 3):
                dirs = work.run_dirs(name, ticket["id"])
                last = work.read_state(dirs[-1]) if dirs else {}
                why = f"{ticket['id']} is {'niet geslaagd' if code == 1 else 'geblokkeerd'}; de wijzigingen staan " \
                      "nog in de werkmap"
                if last.get("stop") in ("limiet", "aanmelden"):
                    reason = last.get("reason", "").rstrip(".")
                    reason = AUTH_HELP.rstrip(".") if last["stop"] == "aanmelden" else reason[:1].lower() + reason[1:]
                    why = f"{ticket['id']} stopte: {reason}; de wijzigingen staan nog in de werkmap"
                work.set_nonstop(name, False, why=why)
                print(f"\nDoorwerken is uitgezet: {why}. Zet het weer aan als dat is opgelost.")
            elif code == 4:
                print("\nDoorwerken pauzeert tot je hebt geantwoord of beslist; daarna gaat het vanzelf verder.")
        if code != 0:
            break
        dirs = work.run_dirs(name, ticket["id"])
        state = work.read_state(dirs[-1]) if dirs else {}
        if not state.get("next") and not always["aan"]:
            break
        stop = ""
        if state.get("commit") and not state.get("committed"):
            stop = f"het werk van {ticket['id']} is niet vastgelegd"
        elif int(state.get("next_left", 0)) <= 0 and not always["aan"]:
            stop = f"het maximum van {profile['auto_next_max']} tickets achter elkaar is bereikt (auto_next_max)"
        nxt = None
        if not stop:
            nxt, stop = work.next_ticket(profile, ticket, everywhere=always["aan"])
        if not nxt:
            print(f"\nGeen volgende taak gestart: {stop}.")
            if always["aan"] and stop.startswith("het werk van"):
                work.set_nonstop(name, False, why=stop)
                print("Doorwerken is uitgezet. Leg het werk vast en zet het weer aan.")
            elif always["aan"]:
                work.note_nonstop(name, wacht=stop)
                print("Doorwerken blijft aan: zodra er iets aan de beurt is, start de overzichtspagina het.")
            break
        print(f"\n=== VOLGENDE TAAK: {nxt['id']} {nxt['meta'].get('titel', '')} ===", flush=True)
        jobs = os.environ.get("HARNESS_JOBS")
        if jobs and Path(jobs).is_dir():
            # Gestart vanaf de overzichtspagina: elk ticket krijgt daar zijn eigen uitvoerbestand.
            log = Path(jobs) / f"{stamp()}-run-{nxt['id']}.log"
            print(f"De uitvoer van {nxt['id']} staat in {log}", flush=True)
            sys.stdout = sys.stderr = log.open("w", encoding="utf-8", errors="replace", buffering=1)
        if always["aan"]:
            # Doorwerken bepaalt zelf of er wordt doorgegaan ('next' uit), zodat uitzetten de keten echt stopt.
            work.note_nonstop(name, laatste=nxt["id"], wacht="")
            code = run_ticket(profile, str(nxt["path"]), ask=always["vragen"], commit=True, follow=False)
        else:
            code = run_ticket(profile, str(nxt["path"]), ask=bool(state.get("ask")),
                              commit=bool(state.get("commit")), follow=True, left=int(state.get("next_left", 0)) - 1)
        ticket = nxt
    return code


INTAKE_LAST = (
    "This is the last round with the owner: ask no questions. Decide what is still open yourself and put each "
    "choice under assumptions, in the language of the ticket.")
INTAKE_LOCK = "_intake.json"       # in runs/<project>/: de intakes op de achtergrond (intake_all) lopen al


def intake_ready(ticket: dict) -> bool:
    """Of de intake van dit ticket nu kan beginnen: hij is nodig en het ticket zegt wat het moet worden."""
    return intake_due(ticket) and bool(ticket["sections"].get("doel")) and bool(ticket["sections"].get("acceptatie"))


def intake_report_rules(profile: dict) -> str:
    """Wat de intake behalve vragen meldt; hetzelfde in de eerste ronde en de rondes daarna."""
    return ("Also report what you found, so the work can be planned before anything is built:\n"
            "- touched_files: every file you expect this ticket to change or add, as paths relative to the project "
            "root. Be complete; this list decides which tickets can be done side by side."
            + notes.plan_rule(profile) + "\n"
            "- kind: code (program logic), config (settings and build files), data (assets and data files changed "
            "through an editor or tool), docs, tests (only tests or checks), or gemengd when no single kind covers "
            "most of the work.\n"
            "- size: klein (one place, a few lines), middel (a few files, one coherent change) or groot (many files, "
            "or better split into several tickets).\n"
            "- assumptions: only choices you made yourself where the ticket leaves room and the outcome would differ "
            "for the owner; empty is normal.\n"
            "- note: one sentence on anything the planner should know, for example that the ticket should be "
            "split or that it changes behaviour an existing test describes."
            + checks_rule(profile, "checks"))


def intake_prompt(profile: dict, ticket: dict, last: bool) -> str:
    """De eerste ronde: de intake leest het ticket en de code, en vraagt alleen wat ze niet zelf kan beslissen."""
    # Wat de eigenaar bij het ticket gaf (schermafbeeldingen, een log) en de dossiers van zijn tags: de intake
    # krijgt ze net als de run te lezen, anders vraagt ze naar iets dat er al ligt.
    background = knowledge.session_rule(profile, ticket)
    listing = ticket_listing(profile, ticket, force=True)
    settled = []
    if ticket["after"]:
        settled.append(f"This ticket comes after {', '.join(ticket['after'])}: those are built first, so their work "
                       "may not be in the code yet. Take what their goals say they deliver as given (ticket_summary or "
                       "get_ticket when you need the detail) and do not ask about it.")
    if ticket["epic"]:
        settled.append(f"This ticket belongs to epic {ticket['epic']}. The owner already discussed that work with the "
                       f"planner: get_epic(\"{ticket['epic']}\") has the conversation under 'Vragen en antwoorden'. Look "
                       "there before you ask something the plan may have settled.")
    return (
        "Read this ticket and the code it touches. Do not change anything.\n"
        f"<ticket id=\"{ticket['id']}\">\n{ticket['body']}\n</ticket>\n\n"
        + (f"{background}\n\n" if background else "")
        + (f"{listing}\n\n" if listing else "")
        + ("\n".join(settled) + "\n\n" if settled else "")
        + "List the questions you would need answered before building this: only things that are missing, "
        "ambiguous or contradictory, that you cannot settle by reading the code, and that the owner has not settled "
        "already (in this ticket under 'Antwoorden van de eigenaar', in its epic, or in an earlier ticket). "
        "Engineering choices you can make yourself are not questions. Ask only what would change what gets built; "
        "no questions is a good answer. Write the questions in the language of the ticket.\n"
        + (f"{INTAKE_LAST}\n" if last else "") + "\n"
        + intake_report_rules(profile))


def intake_followup(profile: dict, ticket: dict, last: bool) -> str:
    """Een volgende ronde in dezelfde sessie: de eigenaar antwoordde (of paste het ticket aan)."""
    return (
        "The owner answered your questions or changed the ticket. It now reads:\n"
        f"<ticket id=\"{ticket['id']}\">\n{ticket['body']}\n</ticket>\n\n"
        "Report again in the same form, as you see it now. Ask only what is still unsettled: a question the answers "
        "raise, or one that is still missing. Do not repeat a question that is still under 'Open vragen'; it waits "
        "for the owner. No questions is a good answer.\n"
        + (f"{INTAKE_LAST}\n" if last else "") + "\n"
        + intake_report_rules(profile))


def intake(profile: dict, ticket_path: str, model: str | None = None, effort: str | None = None) -> int:
    """Eén intakeronde: een sessie die alleen mag lezen vult soort, omvang, controles en bestanden in en zet haar
    vragen in het ticket. Na een eerdere ronde die lukte gaat dezelfde sessie verder (de eigenaar antwoordde), tot
    'rounds' uit het profiel; in de laatste ronde vraagt ze niets meer en noemt ze haar keuzes. Daarna staat
    'intake: gedaan' in de kop. Uitkomst: 0 gelukt, 1 mislukt, 2 er loopt al een intake van dit ticket."""
    ticket = parse_ticket(ticket_path)
    name, tid, cfg = profile["name"], ticket["id"], intake_config(profile)
    if work.intake_running(name, tid):
        print(f"De intake van {tid} loopt al.")
        return 2
    model, effort = model or cfg["model"], effort or cfg["effort"]
    before = work.intake_state(name, tid, ok=True)
    resume = str(before.get("session") or "")
    round_nr = int(before.get("round") or 0) + 1 if resume else 1
    last = round_nr >= cfg["rounds"]
    outdir = RUNS / name / tid / f"intake-{stamp()}"
    outdir.mkdir(parents=True, exist_ok=True)
    state = {"status": "bezig", "pid": os.getpid(), "round": round_nr, "model": model, "effort": effort,
             "begin": time.time(), "resume": resume}
    save_state(outdir, state)
    root, dirs = profile["root"], knowledge.session_dirs(profile, ticket)

    def ask(prompt: str, tag: str, again: str = "") -> tuple[dict, dict]:
        res = call_claude(prompt, root, profile, outdir, tag, model, effort, INTAKE_SCHEMA, resume=again or None,
                          tools=["Read", "Glob", "Grep"], dirs=dirs, lookup="intake")
        use = usage_of(res)
        ledger("tickets.csv", RUN_COLUMNS, {"time": stamp(), "project": name, "ticket": tid, "attempt": 0,
                                            "round": round_nr, "model": model, "effort": effort,
                                            "agent_status": "intake", **use})
        return res, use

    res, use = ask(intake_followup(profile, ticket, last) if resume else intake_prompt(profile, ticket, last),
                   "intake", resume)
    answer, cost = structured(res), use["cost_usd"]
    if resume and answer.get("questions") is None and not res.get("limit") and not res.get("auth"):
        # De oude sessie is niet voort te zetten (opgeruimd, of een andere computer): dan een verse sessie, die
        # de antwoorden van de eigenaar in het ticket leest.
        print("De vorige sessie van de intake is niet voort te zetten; een nieuwe sessie leest het ticket.")
        res, use = ask(intake_prompt(profile, ticket, last), "intakeb")
        answer, cost = structured(res), round(cost + use["cost_usd"], 4)
    questions, files = answer.get("questions"), answer.get("touched_files") or []
    if questions is None:
        reason = str(answer.get("summary") or res.get("result") or "geen antwoord")[:600]
        state.update(status="mislukt", reason=reason, cost=cost, session=use.get("session") or "")
        save_state(outdir, state)
        print(f"De intake is mislukt: {reason}")
        return 1
    ticket = parse_ticket(ticket_path)                   # de eigenaar kan het bestand intussen hebben aangepast
    lines = Path(ticket_path).read_text(encoding="utf-8").rstrip().splitlines()

    def heading(title: str):
        return next((i for i, line in enumerate(lines) if line.strip().lower() == f"## {title}"), None)

    # Bestanden die het ticket zelf nog niet noemt komen erbij, zodat de volgorde ermee rekent.
    files = [f for f in files if not any(work._same(f, known) for known in ticket["files"])]
    kind, size = answer.get("kind", ""), answer.get("size", "")
    checks = list(dict.fromkeys(ticket["checks"] + [str(c).strip() for c in answer.get("checks") or []
                                                    if str(c).strip()]))
    checks = ", ".join(check_names(checks) or ([NONE] if checks else []))   # 'geen' alleen zonder namen
    for key, value in (("soort", kind), ("omvang", size), ("controles", checks), ("intake", INTAKE_DONE)):
        if not value:
            continue
        at = next((i for i, line in enumerate(lines) if re.match(rf"{key}\s*:", line)), None)
        end = next((i for i, line in enumerate(lines[1:], start=1) if line.strip() == "---"), None)
        if at is not None and (end is None or at < end):
            lines[at] = f"{key}: {value}"
        elif end is not None:
            lines.insert(end, f"{key}: {value}")
    if files:
        proposal = [f"- `{f}` (voorstel van de intake)" for f in files]
        at = heading("geraakte bestanden")
        if at is not None:
            lines[at + 1:at + 1] = proposal
        else:
            at = heading("open vragen")
            at = len(lines) if at is None else at
            lines[at:at] = ["## Geraakte bestanden", *proposal, ""]
    # Een vraag die er nog staat (de eigenaar beantwoordde hem nog niet) komt er niet twee keer in, en een vraag die
    # de eigenaar al beantwoordde (onder 'Antwoorden van de eigenaar') komt niet terug.
    known = {re.sub(r"^[-*]\s+", "", q).strip().lower() for q in open_questions(ticket)}
    known |= {m.strip().lower() for m in re.findall(r"(?m)^- Vraag: (.+)$",
                                                    ticket["sections"].get("antwoorden van de eigenaar", ""))}
    questions = [str(q).strip() for q in questions if str(q).strip() and str(q).strip().lower() not in known]
    if questions:
        at = heading("open vragen")
        if at is None:
            lines += ["", "## Open vragen"]
            at = len(lines) - 1
        lines[at + 1:at + 1] = [f"- {q}" for q in questions]
    text = "\n".join(lines) + "\n"
    assumptions = [str(a).strip() for a in answer.get("assumptions") or [] if str(a).strip()]
    if assumptions:
        text = work.set_section(text, "Aannames van de intake",
                                "\n".join(f"- (ronde {round_nr}) {a}" for a in assumptions), append=True)
    Path(ticket_path).write_text(text, encoding="utf-8", newline="\n")
    state.update(status="klaar", session=use.get("session") or "", cost=cost, questions=questions,
                 assumptions=assumptions, kind=kind, size=size, files=files, note=answer.get("note", ""), end=stamp())
    save_state(outdir, state)
    print(f"Intake ronde {round_nr} klaar (${cost}): {len(questions)} vragen in {ticket_path}")
    print(f"  soort: {kind or 'onbekend'}, omvang: {size or 'onbekend'}"
          + (f"; {answer['note']}" if answer.get("note") else ""))
    if checks:
        print(f"  controles: {checks}")
    after = parse_ticket(ticket_path)
    print("  geraakte bestanden: " + (", ".join(after["files"]) or "geen")
          + (f"  (door de intake toegevoegd: {', '.join(files)})" if files else ""))
    for q in questions:
        print(f"  - {q}")
    for a in assumptions:
        print(f"  aanname: {a}")
    if open_questions(after):
        print("Beantwoord de vragen op de pagina van het ticket: daarna keur je het goed, of laat je de intake nog een "
              "ronde doen. Zonder de pagina: verwerk ze zelf in het bestand, maak 'Open vragen' leeg en zet status "
              "op 'klaar'.")
    else:
        print("Geen open vragen: keur het ticket goed (status klaar) op de pagina of in het bestand.")
    return 0


# --- de intakes op de achtergrond ----------------------------------------------------------------------------------

def intakes_due(profile: dict) -> list[dict]:
    """De tickets waarvan de intake nu kan beginnen: nodig, met doel en acceptatie, niet al bezig, en niet net mislukt
    zonder dat het ticket daarna veranderde (anders zou elke nieuwe start een sessie kosten voor niets)."""
    found = []
    for ticket in work.tickets(profile["name"]):
        if not intake_ready(ticket) or work.intake_running(profile["name"], ticket["id"]):
            continue
        last = work.intake_state(profile["name"], ticket["id"])
        if last.get("status") == "mislukt" and ticket["path"].stat().st_mtime <= float(last.get("begin") or 0):
            continue
        found.append(ticket)
    return found


def _take_intake_lock(path: Path) -> bool:
    """Het slot van de intakes op de achtergrond: één proces per project. Een slot van een proces dat weg is, telt
    niet meer."""
    for _ in range(3):
        try:
            with path.open("x", encoding="utf-8") as handle:
                handle.write(json.dumps({"pid": os.getpid(), "begin": stamp()}))
            return True
        except FileExistsError:
            try:
                pid = int(json.loads(path.read_text(encoding="utf-8")).get("pid") or 0)
            except (OSError, ValueError, TypeError):
                pid = 0
            if pid and (pid == os.getpid() or work.alive(pid)):
                return pid == os.getpid()
            path.unlink(missing_ok=True)
    return False


def _drop_intake_lock(path: Path) -> None:
    try:
        if int(json.loads(path.read_text(encoding="utf-8")).get("pid") or 0) == os.getpid():
            path.unlink()
    except (OSError, ValueError, TypeError):
        pass


def intake_all(profile: dict) -> int:
    """Doet de intake van elk ticket dat erop wacht, 'parallel' tegelijk, elk in een eigen proces (dan toont de pagina
    per ticket dat zijn intake loopt). Wat er intussen bij komt, gaat mee. Stopt als er niets meer wacht."""
    name, cfg = profile["name"], intake_config(profile)
    lock = RUNS / name / INTAKE_LOCK
    lock.parent.mkdir(parents=True, exist_ok=True)
    if not _take_intake_lock(lock):
        print(f"De intakes van {name} lopen al op de achtergrond; wat erbij komt, nemen ze mee.")
        return 0
    jobs = os.environ.get("HARNESS_JOBS")
    running: dict = {}
    tried: set = set()                                 # (ticket, tijd van het bestand): elk ticket één keer per versie
    try:
        while True:
            for tid, (proc, handle) in list(running.items()):
                if proc.poll() is not None:
                    if handle:
                        handle.close()
                    print(f"{tid}: intake {'klaar' if proc.returncode == 0 else 'mislukt'} ({stamp()})", flush=True)
                    del running[tid]
            due = [t for t in intakes_due(profile) if t["id"] not in running
                   and (t["id"], t["path"].stat().st_mtime) not in tried]
            for ticket in due[:max(0, cfg["parallel"] - len(running))]:
                tried.add((ticket["id"], ticket["path"].stat().st_mtime))
                handle = None
                if jobs and Path(jobs).is_dir():
                    handle = (Path(jobs) / f"{stamp()}-intake-{ticket['id']}.log").open("w", encoding="utf-8")
                rel = ticket["path"].relative_to(HOME).as_posix() if ticket["path"].is_relative_to(HOME) \
                    else str(ticket["path"])
                proc = subprocess.Popen([sys.executable, str(HARNESS / "harness.py"), "intake", "--project", name, rel],
                                        cwd=HOME, stdout=handle or None, stderr=subprocess.STDOUT if handle else None,
                                        stdin=subprocess.DEVNULL)
                running[ticket["id"]] = (proc, handle)
                print(f"{ticket['id']}: intake gestart ({stamp()})", flush=True)
            if not running:
                _drop_intake_lock(lock)
                again = [t for t in intakes_due(profile) if (t["id"], t["path"].stat().st_mtime) not in tried]
                if again and _take_intake_lock(lock):
                    continue                           # er kwam net iets bij nadat de laatste klaar was
                return 0
            time.sleep(1)
    finally:
        _drop_intake_lock(lock)


def intakes_active(project: str) -> bool:
    """Of de intakes van dit project nu op de achtergrond lopen (intake_all): een wachtend ticket komt dan vanzelf."""
    try:
        held = int(json.loads((RUNS / project / INTAKE_LOCK).read_text(encoding="utf-8")).get("pid") or 0)
    except (OSError, ValueError, TypeError):
        return False
    return bool(held) and work.alive(held)


def start_intakes(profile: dict) -> str:
    """Start intake_all op de achtergrond, los van dit proces. Leeg als dat gebeurde; anders wat er in plaats daarvan
    is (de intakes lopen al, of er wacht geen ticket dat kan beginnen)."""
    name = profile["name"]
    if not intakes_due(profile):
        return "start niet: geen ticket met een doel en acceptatie wacht erop"
    if intakes_active(name):
        return "loopt al op de achtergrond en neemt de nieuwe tickets mee"
    folder = RUNS / name / "_jobs"
    folder.mkdir(parents=True, exist_ok=True)
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    with (folder / f"{stamp()}-intake-alle.log").open("w", encoding="utf-8") as handle:
        subprocess.Popen([sys.executable, str(HARNESS / "harness.py"), "intake", "--project", name, "--pending"],
                         cwd=HOME, stdout=handle, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                         creationflags=flags, start_new_session=sys.platform != "win32",
                         env={**os.environ, "HARNESS_JOBS": str(folder)})
    return ""
