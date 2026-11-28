"""Lokale overzichtspagina: epics, tickets en hun stand, wat er bezig is, kosten en metingen.

  python harness/harness.py ui [--port 8765] [--lan [view|control]]

Luistert alleen op 127.0.0.1. Met --lan ook op het thuisnetwerk, voor één apparaat: het eerste dat de pagina
opent wordt gekoppeld, daarna krijgt geen ander apparaat nog antwoord. Dat apparaat mag kijken (view) of ook
bedienen (control). Vanaf de pagina kun je een ticket laten uitvoeren, de vragen van een sessie
beantwoorden, een epic of het volgende stadium ervan plannen in gesprek met de planner (verkenning, reacties en
documenten, conceptplan, akkoord), een stadium goedkeuren na je eigen test en een geslaagd ticket vastleggen. Per ticket kies je er een model en zie je wat het wijzigde (de diff).
Een ticket dat op de eigenaar wacht of terug is bij hem (geblokkeerd, gezakt, wacht op antwoord of toestemming)
toont bovenaan waarom en wat nu; bij een beschermd bestand dat gewijzigd moet worden staan daar de knoppen om toe
te staan of te weigeren.
Naast een ticket staat het gesprek van de laatste run: wat de sessie doet, live, met een vak om haar onderweg een
bericht te sturen.
Een poort of meting los starten doet de pagina niet: daarvoor toont ze de opdracht om te kopiëren.
Onder Onderzoek spreek je per project de tags af met een sessie die verkent, start je het onderzoek en lees je de
dossiers en het fundament (research.py).
Onder Vragen stel je een vraag over de harness, een project of één epic aan een sessie die alleen leest en zelf
opzoekt wat ze nodig heeft (ask.py, lookup.py); bij een epic kan ze tickets voorstellen die jij aanmaakt.
Onder Project toevoegen maak je een nieuw profiel (project.py), met als je wilt meteen het begin van dat onderzoek.
Onder Opzet stelt een sessie de blauwdruk (het hele product in fasen), CLAUDE.md, de poort, de rest van het profiel
en de epics van de eerste fase voor; na je akkoord schrijft de harness ze (bootstrap.py). Daar begin je ook de
volgende fase; onder Blauwdruk staat het document met de stand per fase.
"""
from __future__ import annotations

import contextlib
import datetime
import difflib
import hmac
import html
import io
import ipaddress
import json
import os
import re
import secrets
import shlex
import shutil
import socket
import subprocess
import sys
import threading
import time
import traceback
from email import policy
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit

import ask
import bootstrap
import chat
import evals
import issues
import planner
import project as projects_new
import research
import run
import survey
import work
from common import (DEFAULTS, HOME, INTAKE_DUE, RUNS, listval, load_profile, open_questions, parse_ticket,
                    read_ledger, stamp, ticket_problems)
import gate
import knowledge
from gate import selects

# De secties van het formulier Ticket toevoegen. 'Geraakte bestanden' vult de intake (of de planner).
SECTIONS = ("Doel", "Acceptatie", "Buiten scope")
ID_OK = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
MODEL_OK = re.compile(r"[A-Za-z0-9][A-Za-z0-9._\[\]-]{0,60}")
LOCK = threading.Lock()          # één verzoek tegelijk: capture() leent de standaarduitvoer van het hele proces
COSTS = None                     # cmd_costs uit harness.py; serve() zet hem
LAN = ""                         # "" (alleen deze machine), "view" of "control"; serve() zet hem
LAN_URL = ""                     # het adres voor het apparaat op het thuisnetwerk; serve() zet hem
DEVICE: dict = {}                # het ene gekoppelde apparaat: adres, sleutel, browser, sinds
DEVICE_LOCK = threading.Lock()
REFUSED: set = set()             # adressen die al als geweigerd gemeld zijn, zodat de melding één keer komt
COOKIE = "harness_apparaat"
esc = html.escape

# Alleen lezen: de proceslijst van Windows met de opdrachtregel erbij, één regel per proces.
PS_LIST = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
           "Get-CimInstance Win32_Process -Filter 'Name like ''py%'' and CommandLine like ''%harness.py%''' | "
           "ForEach-Object { '{0}|{1}|{2}|{3}' -f $_.ProcessId,$_.ParentProcessId,"
           "$_.CreationDate.ToString('yyyyMMdd-HHmmss'),$_.CommandLine }")

# Alleen lezen: de IPv4-adressen van de echte netwerkkaarten die verbonden zijn, één per regel.
PS_LAN = ("Get-NetAdapter -Physical | Where-Object Status -eq 'Up' | Get-NetIPAddress -AddressFamily IPv4 "
          "-ErrorAction SilentlyContinue | ForEach-Object { $_.IPAddress }")

CSS = """
:root { color-scheme: light dark; --fg:#1c1c1c; --bg:#fbfbfb; --muted:#6a6a6a; --line:#d8d8d8; --soft:#efefef;
        --link:#0b57d0; --ok:#1a7f37; --bad:#b3261e; --busy:#8a5a00 }
@media (prefers-color-scheme: dark) {
  :root { --fg:#e4e4e4; --bg:#191919; --muted:#9c9c9c; --line:#3b3b3b; --soft:#262626;
          --link:#8ab4f8; --ok:#56d364; --bad:#ff7b72; --busy:#e3b341 } }
body { font: 15px/1.45 system-ui, sans-serif; color: var(--fg); background: var(--bg); margin: 0 auto;
       max-width: 1150px; padding: 12px 18px 40px }
a { color: var(--link) } nav a { margin-right: 16px }
h1 { font-size: 21px; margin: 14px 0 6px } h2 { font-size: 18px; margin: 28px 0 6px; border-bottom: 1px solid var(--line) }
h3 { font-size: 15px; margin: 18px 0 4px }
.scroll { overflow-x: auto } table { border-collapse: collapse; width: 100% }
th, td { text-align: left; padding: 5px 14px 5px 0; border-bottom: 1px solid var(--line); vertical-align: top;
         white-space: nowrap }
td:nth-child(2), td small { white-space: normal }
th { font-weight: 600; color: var(--muted); font-size: 13px }
pre, code { font: 13px/1.4 ui-monospace, Consolas, monospace }
pre { background: var(--soft); padding: 10px; overflow-x: auto; margin: 6px 0 } pre.wrap { white-space: pre-wrap }
code.cmd { background: var(--soft); padding: 2px 6px; user-select: all; display: inline-block; margin: 2px 0 }
small, .muted, footer { color: var(--muted) } .ok { color: var(--ok) } .bad { color: var(--bad) }
.busy { color: var(--busy); font-weight: 600 }
.werkt { border-left: 3px solid var(--busy); padding: 2px 12px; margin: 10px 0 } .werkt h2 { margin: 4px 0 }
.draait { display: inline-block; width: .75em; height: .75em; margin-right: .5em; border: 2px solid currentColor;
          border-right-color: transparent; border-radius: 50%; animation: draai .9s linear infinite }
@keyframes draai { to { transform: rotate(360deg) } }
.uitgang { border-left: 3px solid var(--link); padding: 6px 12px; background: var(--soft) }
@media (prefers-reduced-motion: reduce) { .draait { animation-duration: 3s } }
label { display: block; margin: 10px 0; font-weight: 600 }
input, select, textarea { display: block; width: 100%; box-sizing: border-box; font: inherit; padding: 5px;
                          margin-top: 3px; color: var(--fg); background: var(--bg); border: 1px solid var(--line) }
textarea { font: 13px/1.4 ui-monospace, Consolas, monospace } button { font: inherit; padding: 6px 14px }
input[type=checkbox] { display: inline; width: auto; margin: 0 6px 0 0 }
.kies { display: flex; gap: 8px; align-items: stretch; margin-top: 3px; font-weight: normal }
.kies input { flex: 1; min-width: 0; margin-top: 0 } .kies button { flex: none; white-space: nowrap }
.note { border-left: 3px solid var(--busy); padding: 4px 10px; background: var(--soft) }
.plan { border: 1px solid var(--line); border-radius: 6px; padding: 4px 14px 10px; margin: 8px 0 }
.plan h3 { margin: 14px 0 4px } details.taak { margin: 4px 0; padding: 4px 8px; border: 1px solid var(--line);
                                               border-radius: 4px } details.taak summary { cursor: pointer }
summary { cursor: pointer } footer { margin-top: 30px; font-size: 13px }
pre.diff { margin: 4px 0 10px } details.file { margin: 2px 0 }
body.breed { max-width: 1800px }
.twee { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 26px; align-items: start }
.twee.vol { display: block }
#gesprek { position: sticky; top: 8px; height: calc(100vh - 92px); display: flex; flex-direction: column;
           border: 1px solid var(--line); border-radius: 6px; background: var(--bg); min-width: 0 }
.twee.vol #gesprek { position: static; height: calc(100vh - 150px) }
@media (max-width: 1000px) { .twee { display: block } #gesprek { position: static; height: 75vh; margin: 10px 0 } }
.g-kop { padding: 7px 12px; border-bottom: 1px solid var(--line); display: flex; gap: 12px; align-items: baseline }
.g-kop .g-stand { flex: 1 } .g-kop a { font-size: 13px }
.g-log { flex: 1; overflow-y: auto; padding: 10px 12px; font-size: 14px }
.g-log > div > * { margin: 0 0 9px }
.v-vraag { background: var(--soft); border-radius: 6px; padding: 4px 12px; margin: 14px 0 6px }
.v-antwoord { border-left: 3px solid var(--line); padding: 0 12px; margin: 0 0 10px }
.tekst { white-space: pre-wrap; overflow-wrap: anywhere } .tekst pre { white-space: pre; margin: 4px 0 }
.tekst code { background: var(--soft); padding: 0 3px }
.g-start { color: var(--muted); font-size: 12px; text-align: center; border-top: 1px solid var(--line);
           padding-top: 8px; margin-top: 14px !important }
.g-van { background: var(--soft); border-left: 3px solid var(--line); padding: 6px 10px; border-radius: 0 4px 4px 0 }
.g-van.jij { border-left-color: var(--link) } .g-van.wacht { opacity: .65 }
.g-van > small { display: block; font-weight: 600; margin-bottom: 2px }
.g-van .kort { max-height: 190px; overflow-y: auto }
.g-zegt, .g-bezig { display: flex; gap: 8px } .g-zegt .tekst { flex: 1; min-width: 0 }
.stip { flex: none } .stip.ok { color: var(--ok) } .stip.bad { color: var(--bad) } .stip.busy { color: var(--busy) }
.puls { animation: puls 1.2s ease-in-out infinite } @keyframes puls { 50% { opacity: .25 } }
.g-tool summary { list-style: none; display: flex; gap: 8px } .g-tool summary::-webkit-details-marker { display: none }
.g-tool summary > div { min-width: 0; flex: 1 } .g-tool code { overflow-wrap: anywhere }
.g-tool .gevolg { display: block; color: var(--muted); font-size: 13px; overflow: hidden; text-overflow: ellipsis;
                  white-space: nowrap }
.g-tool pre { margin: 4px 0 4px 20px; max-height: 420px; overflow: auto; font-size: 12px }
.g-antwoord { border: 1px solid var(--line); border-radius: 6px; padding: 8px 10px }
.g-antwoord > small { display: block; margin-bottom: 3px } .g-antwoord ol { margin: 6px 0; padding-left: 22px }
.g-meta { color: var(--muted); font-size: 12px }
.g-note { border-left: 3px solid var(--line); padding: 4px 10px; background: var(--soft) }
.g-note.ok { border-left-color: var(--ok) } .g-note.bad { border-left-color: var(--bad) }
.g-note pre { background: none; padding: 0; margin: 4px 0 0; max-height: 260px; overflow: auto; font-size: 12px }
.g-bezig { color: var(--muted) }
.g-poort { border: 1px solid var(--line); border-left: 3px solid var(--busy); border-radius: 0 6px 6px 0;
           padding: 7px 10px 8px; background: var(--soft) }
.g-poort.ok { border-left-color: var(--ok) } .g-poort.bad { border-left-color: var(--bad) }
.g-poort > small { display: block; margin-top: 2px }
.p-stap { display: flex; gap: 8px; margin-top: 6px } .p-stap > div { flex: 1; min-width: 0 }
.p-stap.wacht { color: var(--muted) } .p-stap small { overflow-wrap: anywhere }
.p-stap details { margin-top: 2px } .p-stap summary { font-size: 13px; color: var(--muted) }
.p-tel { font-size: 13px; margin-top: 2px }
.p-balk { display: flex; height: 6px; background: var(--line); border-radius: 3px; margin: 4px 0 6px; overflow: hidden }
.p-balk i { display: block; height: 100% } .p-balk i.ok { background: var(--ok) } .p-balk i.bad { background: var(--bad) }
.p-items { display: flex; flex-wrap: wrap; gap: 4px 5px; font-size: 12px; margin: 5px 0 2px }
.p-item { border: 1px solid var(--line); border-radius: 10px; padding: 0 7px; background: var(--bg); white-space: nowrap }
.p-item.wacht { color: var(--muted) } .p-item.nu { border-color: var(--busy); color: var(--busy); font-weight: 600 }
.p-item.bad { border-color: var(--bad) } .p-fout { font-size: 13px; overflow-wrap: anywhere }
.g-typ { border-top: 1px solid var(--line); padding: 8px 12px; margin: 0 }
.g-typ textarea { font: inherit; resize: vertical; margin: 0 } .g-typ textarea:disabled { background: var(--soft) }
.g-onder { display: flex; gap: 12px; align-items: center; margin-top: 6px } .g-onder small { flex: 1 }
.g-fout { margin: 4px 0 0 } .g-fout:empty { display: none }
.letop { border: 2px solid var(--busy); border-radius: 6px; padding: 4px 16px 12px; margin: 14px 0; background: var(--soft) }
.letop h2 { margin-top: 12px; border-bottom: none; font-size: 17px } .letop h3 { margin: 12px 0 2px }
.letop.slecht { border-color: var(--bad) }
.doorwerken { border: 1px solid var(--line); border-radius: 6px; padding: 8px 12px; margin: 6px 0 10px }
.doorwerken.aan { border: 2px solid var(--busy); background: var(--soft) } .doorwerken label { font-weight: 600 }
.letop ol { margin: 4px 0; padding-left: 22px }
.letop .bestand { border-top: 1px solid var(--line); padding: 6px 0 } .letop .bestand label { margin: 0 }
.letop .knoppen { display: flex; gap: 12px; flex-wrap: wrap; margin-top: 10px }
.letop button.toe { font-weight: 600 }
.letop details { margin: 6px 0 } .letop .tekst { max-height: 320px; overflow-y: auto }
"""

# Haalt elke 5 seconden dezelfde pagina op en vervangt de inhoud alleen als die veranderd is.
REFRESH = """
let last = document.querySelector('main').innerHTML;
const stand = document.getElementById('stand'), klok = () => new Date().toLocaleTimeString('nl-NL');
let goed = klok();
setInterval(async () => {
  if (document.hidden) return;
  try {
    const res = await fetch(location.href, {cache: 'no-store'});
    const neu = new DOMParser().parseFromString(await res.text(), 'text/html').querySelector('main').innerHTML;
    const main = document.querySelector('main'), veld = document.activeElement;
    const bezig = veld && main.contains(veld) && ['TEXTAREA', 'INPUT', 'SELECT'].includes(veld.tagName);
    const getypt = [...document.querySelectorAll('main textarea')].some(a => a.value.trim() !== '') ||
      [...document.querySelectorAll('main input[type=checkbox]')].some(c => c.checked !== c.defaultChecked) ||
      [...document.querySelectorAll('main input[type=file]')].some(f => f.files.length > 0);
    if (neu !== last && !bezig && !getypt) {
      const open = {};
      main.querySelectorAll('details[id]').forEach(d => open[d.id] = d.open);
      main.innerHTML = last = neu;
      main.querySelectorAll('details[id]').forEach(d => { if (d.id in open) d.open = open[d.id]; });
    }
    goed = klok();
    stand.textContent = 'Bijgewerkt om ' + goed + '; ververst elke 5 seconden.';
  } catch (e) {
    stand.textContent = 'Geen verbinding met de harness (gestopt?). Dit is de stand van ' + goed + '.';
  }
}, 5000);
"""


# Het gesprek naast een ticket: haalt elke 2 seconden op wat erbij kwam en plakt dat onderaan. Wat vaststaat
# wordt één keer getekend; alleen het eind (een tool die nog loopt, een bericht dat nog wacht) wordt vervangen.
CHAT = """
const paneel = document.getElementById('gesprek');
if (paneel) {
  const log = paneel.querySelector('.g-log'), vastEl = paneel.querySelector('.g-vast');
  const staartEl = paneel.querySelector('.g-staart'), form = paneel.querySelector('form');
  const veld = form.querySelector('textarea'), knop = form.querySelector('button');
  const uitleg = paneel.querySelector('.g-uitleg'), fout = paneel.querySelector('.g-fout');
  const standEl = paneel.querySelector('.g-stand');
  let run = '', vast = 0, staart = '', modus = 'uit', eerste = true, loopt = false, nogeens = false;
  async function haal() {
    // Eén ophaling tegelijk: twee door elkaar zouden hetzelfde stuk twee keer onderaan plakken.
    if (loopt) { nogeens = true; return; }
    loopt = true;
    try { await ververs(); } finally {
      loopt = false;
      if (nogeens) { nogeens = false; haal(); }
    }
  }
  async function ververs() {
    let d;
    try {
      const res = await fetch(paneel.dataset.src + '&vanaf=' + vast + '&ken=' + encodeURIComponent(run),
                              {cache: 'no-store'});
      d = await res.json();
    } catch (e) { return; }
    const onder = eerste || log.scrollHeight - log.scrollTop - log.clientHeight < 80, open = {};
    log.querySelectorAll('details[id]').forEach(el => open[el.id] = el.open);
    if (d.opnieuw) vastEl.innerHTML = '';
    if (d.nieuw.length) vastEl.insertAdjacentHTML('beforeend', d.nieuw.join(''));
    if (d.opnieuw || d.staart !== staart) staartEl.innerHTML = staart = d.staart;
    log.querySelectorAll('details[id]').forEach(el => { if (open[el.id]) el.open = true; });
    run = d.run; vast = d.vast; modus = d.modus; eerste = false;
    standEl.innerHTML = d.stand;
    uitleg.textContent = d.uitleg;
    veld.disabled = knop.disabled = modus === 'uit';
    veld.placeholder = modus === 'antwoord' ? 'Je antwoord op de vragen van de sessie'
      : modus === 'bericht' ? 'Stuur de sessie een bericht, bijvoorbeeld: dat klopt niet, ik bedoelde ...' : '';
    knop.textContent = modus === 'antwoord' ? 'Verstuur antwoord' : 'Verstuur';
    tel();
    if (onder) log.scrollTop = log.scrollHeight;
  }
  // Een duur die doorloopt (de poort, een stap die draait): de pagina telt zelf verder, elke seconde.
  function tel() {
    paneel.querySelectorAll('[data-sinds]').forEach(el => {
      const s = Math.max(0, Math.floor(Date.now() / 1000 - el.dataset.sinds));
      el.textContent = s >= 60 ? Math.floor(s / 60) + ' min ' + String(s % 60).padStart(2, '0') + ' s' : s + ' s';
    });
  }
  setInterval(tel, 1000);
  form.addEventListener('submit', async e => {
    e.preventDefault();
    const tekst = veld.value.trim();
    if (!tekst || modus === 'uit') return;
    knop.disabled = true;
    const body = new URLSearchParams({project: paneel.dataset.project, tekst});
    body.set(modus === 'antwoord' ? 'doel' : 'naam', paneel.dataset.naam);
    try {
      const res = await fetch(modus === 'antwoord' ? '/antwoord' : '/bericht', {method: 'POST', body});
      if (res.ok) { veld.value = ''; fout.textContent = ''; log.scrollTop = log.scrollHeight; }
      else {
        const doc = new DOMParser().parseFromString(await res.text(), 'text/html');
        fout.textContent = (doc.querySelector('.bad') || doc.body).textContent.trim();
      }
    } catch (err) { fout.textContent = 'Geen verbinding met de harness.'; }
    await haal();
  });
  veld.addEventListener('keydown', e => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); form.requestSubmit(); }
  });
  haal();
  setInterval(() => { if (!document.hidden) haal(); }, 2000);
}
"""


def shell(title: str, main: str, refresh: bool = False, side: str = "", full: bool = False) -> str:
    """De pagina. 'side': het gesprek, naast de inhoud (of eronder met 'full': de pagina van het gesprek zelf)."""
    body = (f'<div class="twee{" vol" if full else ""}"><main>{main}</main>{side}</div><script>{CHAT}</script>'
            if side else f"<main>{main}</main>")
    return (f'<!doctype html><html lang="nl"><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            f"<title>{esc(title)} - harness</title><style>{CSS}</style>"
            + ('<body class="breed">' if side and not full else "")
            + '<nav><a href="/">Overzicht</a><a href="/nieuw">Ticket toevoegen</a>'
            '<a href="/plan">Epic laten plannen</a><a href="/onderzoek">Onderzoek</a>'
            '<a href="/opzet">Opzet</a><a href="/vraag">Vragen</a><a href="/project">Project toevoegen</a>'
            '<a href="/instellingen">Instellingen</a></nav>'
            + (f"<p><small>{esc(lan_state())}</small></p>" if LAN else "")
            + f"<h1>{esc(title)}</h1>{body}"
            + ('<footer id="stand">Ververst elke 5 seconden.</footer>' f"<script>{REFRESH}</script>" if refresh else "")
            + "</html>")


def table(heads: list[str], rows: list[list[str]]) -> str:
    """Cellen zijn al HTML."""
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>" for row in rows)
    return ('<div class="scroll"><table><tr>' + "".join(f"<th>{esc(h)}</th>" for h in heads)
            + f"</tr>{body}</table></div>")


def command(text: str) -> str:
    return f'<code class="cmd">{esc(text)}</code>'


def capture(func, *args) -> str:
    """Wat een opdracht van de harness zou printen, als tekst."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        func(*args)
    return out.getvalue().strip("\n")


def when(stamp: str) -> str:
    return f"{stamp[6:8]}-{stamp[4:6]} {stamp[9:11]}:{stamp[11:13]}" if re.fullmatch(r"\d{8}-\d{6}", stamp) else stamp


def duration(start: str, end: str | None = None) -> str:
    """Tijd tussen twee tijdstempels; zonder einde tot nu, in hele minuten zodat de pagina niet elke tel verandert."""
    try:
        begin = datetime.datetime.strptime(start, "%Y%m%d-%H%M%S")
        stop = datetime.datetime.strptime(end, "%Y%m%d-%H%M%S") if end else datetime.datetime.now()
    except ValueError:
        return ""
    seconds = max(0, int((stop - begin).total_seconds()))
    return f"{seconds // 60} min {seconds % 60} s" if end else f"{seconds // 60} min"


def runs_link(path: Path) -> str:
    rel = path.relative_to(RUNS).as_posix()
    return f'<a href="/runs/{quote(rel)}/">runs/{esc(rel)}</a>'


def projects() -> list[str]:
    return sorted(p.stem for p in (HOME / "projects").glob("*.json"))


def tickets(project: str) -> list[dict]:
    return [parse_ticket(p) for p in sorted((HOME / "tickets" / project).glob("*.md"))]


def find_ticket(project: str, name: str) -> dict | None:
    """Zoekt op bestandsnaam. De naam uit het verzoek wordt alleen vergeleken, nooit als pad gebruikt."""
    if project not in projects():
        return None
    return next((t for t in tickets(project) if t["path"].stem == name), None)


def ticket_url(project: str, name: str) -> str:
    return f"/ticket?project={quote(project)}&naam={quote(name)}"


# --- wat er bezig is -------------------------------------------------------------------------------------------

_seen = {"at": 0.0, "rows": [], "error": ""}
RUN_JOBS = ("run", "answer", "allow", "commit")   # opdrachten die een ticket uitvoeren of zijn werk vastleggen


def reads_only(proc: dict) -> bool:
    """Een plan, een intake, een onderzoek of een reactie aan de planner van een epic: die leest de projectmap
    alleen (wat ze schrijft, staat in de map van de harness) en mag daarom naast een ticketrun lopen."""
    return proc["command"] in ("plan", "intake", "research", "setup") or (proc["command"] in RUN_JOBS and proc["ticket"].startswith("E-"))


def processes(fresh: bool = False) -> tuple[list[dict], str]:
    """Lopende opdrachten van harness.py, uit de proceslijst van het systeem. Hooguit eens per 4 seconden."""
    if not fresh and time.time() - _seen["at"] < 4:
        return _seen["rows"], _seen["error"]
    windows = sys.platform == "win32"
    cmd = (["powershell", "-NoProfile", "-NonInteractive", "-Command", PS_LIST] if windows
           else ["ps", "-eo", "pid=,ppid=,args="])
    rows, error = [], ""
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if proc.returncode != 0:
            error = (proc.stderr or "").strip()[-300:] or f"foutcode {proc.returncode}"
        for line in (proc.stdout or "").splitlines():
            parts = line.strip().split("|", 3) if windows else line.split(None, 2)
            if not windows and len(parts) == 3:
                parts.insert(2, "")
            found = re.search(r"harness\.py[\"']?\s+(run|answer|allow|commit|plan|intake|gate|eval|selftest|research|setup)\b(.*)",
                              parts[-1]) \
                if len(parts) == 4 else None
            if not found:
                continue
            try:
                words = shlex.split(found.group(2), posix=False)
            except ValueError:
                words = found.group(2).split()
            words = [w.strip("\"'") for w in words]

            def option(name: str) -> str:
                for i, word in enumerate(words):
                    if word == name and i + 1 < len(words):
                        return words[i + 1]
                    if word.startswith(name + "="):
                        return word.split("=", 1)[1]
                return ""

            ticket = Path(next((w for w in words if w.lower().endswith(".md") and w != option("--file")), ""))
            file = ticket if ticket.is_absolute() else HOME / ticket
            epic = next((w for w in words if re.fullmatch(r"E-\d+", w)), "")
            rows.append({
                "pid": parts[0], "ppid": parts[1], "start": parts[2], "command": found.group(1),
                "project": option("--project"), "label": option("--label"),
                "ticket": research.IDENT if found.group(1) == "research" else
                bootstrap.IDENT if found.group(1) == "setup" else
                epic or (parse_ticket(file)["id"] if file.is_file() else ticket.stem),
                "text": "harness.py " + found.group(1) + found.group(2).rstrip(),
            })
    except (OSError, subprocess.TimeoutExpired) as exc:
        error = str(exc)
    # Een Python-starter en het proces dat hij start hebben dezelfde opdracht: dat is één regel.
    by_pid = {r["pid"]: r["text"] for r in rows}
    kids: dict = {}
    for r in rows:
        if by_pid.get(r["ppid"]) == r["text"]:
            kids.setdefault(r["ppid"], set()).add(r["pid"])
    rows = [r for r in rows if by_pid.get(r["ppid"]) != r["text"]]
    # Een run die doorwerkt (auto_next) is na het eerste ticket met een ander ticket bezig dan in zijn opdracht
    # staat. Het slot zegt welk: dat van de projectmap, of (bij runs in een eigen werkmap, waarvan er meer tegelijk
    # kunnen lopen) het slot dat dit proces zelf vasthoudt.
    for row in rows:
        if row["command"] not in RUN_JOBS or not row["project"]:
            continue
        mine = {str(row["pid"])} | {str(k) for k in kids.get(row["pid"], ())}
        found = work.locks(row["project"])
        held = next((x for x in found if str(x.get("pid")) in mine), None) \
            or next((x for x in found if not x.get("own")), None)
        if held and held.get("ticket"):
            row["ticket"] = held["ticket"]
    _seen.update(at=time.time(), rows=rows, error=error)
    return rows, error


def newest(path: Path, depth: int) -> Path:
    """Daalt 'depth' keer af naar de laatst gewijzigde submap; mappen met een _ ervoor tellen niet mee."""
    for _ in range(depth):
        subs = [d for d in path.iterdir() if d.is_dir() and not d.name.startswith("_")] if path.is_dir() else []
        if not subs:
            break
        path = max(subs, key=lambda d: d.stat().st_mtime)
    return path


def log_dir(proc: dict, procs: list[dict]) -> Path | None:
    """De logmap waarin dit proces schrijft, afgeleid uit de opdracht: de nieuwste map op de vaste plek."""
    if not proc["project"]:
        return None
    base = RUNS / proc["project"]
    if proc["command"] == "research":
        found = newest(base / "_onderzoek", 1)
    elif proc["command"] == "setup":
        found = newest(base / "_opzet", 1)
    elif proc["command"] == "plan" or proc["ticket"].startswith("E-"):
        found = newest(base / "_plan" / proc["ticket"], 1) if proc["ticket"] else newest(base / "_plan", 2)
    elif proc["command"] in ("run", "intake", "answer", "allow", "commit"):
        found = newest(base / proc["ticket"], 1)
    elif proc["command"] == "selftest":
        found = newest(base / "_selftest", 2)
    elif proc["command"] == "eval":
        found = newest(base / "_eval" / proc["label"], 2) if proc["label"] else newest(base / "_eval", 3)
    else:
        # Een poort die een sessie zelf draait, schrijft in de logmap van die run of meting.
        outer = next((p for p in procs if p["command"] in ("run", "eval") and p["project"] == proc["project"]), None)
        inner = log_dir(outer, procs) if outer else None
        found = inner / "agent_gate" if inner and (inner / "agent_gate").is_dir() else newest(base / "_gate", 1)
    return found if found.is_dir() else None


def busy_html(procs: list[dict], error: str) -> str:
    if error:
        return f'<p class="bad">De lopende processen zijn niet op te vragen: {esc(error)}</p>'
    if not procs:
        return "<p>Er loopt nu geen run, plan, intake, poort of meting.</p>"
    rows = []
    for proc in procs:
        found = log_dir(proc, procs)
        doing = gate_line(found) if proc["command"] in RUN_JOBS else ""
        rows.append([f'<span class="busy">{esc(proc["command"])}</span>'
                     + (f"<br><small>{esc(doing)}</small>" if doing else ""), esc(proc["project"]), command(proc["text"]),
                     esc(when(proc["start"])), esc(proc["pid"]), runs_link(found) if found else "onbekend"])
    return table(["Bezig", "Project", "Opdracht", "Gestart", "PID", "Logmap"], rows)


# --- stand per project, taken starten ----------------------------------------------------------------------------

UPLOAD_LIMIT = 30_000_000        # een formulier met documenten voor de planner, alle bestanden samen


def parse_multipart(kind: str, raw: bytes) -> dict:
    """Een formulier met bestanden: de tekstvelden als gewoon formulier, de bestanden in '_files' als
    (naam, inhoud). Een leeg bestandsveld telt niet mee."""
    message = BytesParser(policy=policy.HTTP).parsebytes(
        b"Content-Type: " + kind.encode("latin-1", "replace") + b"\r\nMIME-Version: 1.0\r\n\r\n" + raw)
    form, files = {}, []
    for part in message.iter_parts() if message.is_multipart() else []:
        name = part.get_param("name", header="content-disposition")
        if not name:
            continue
        data = part.get_payload(decode=True) or b""
        filename = part.get_filename()
        if filename is None:
            form.setdefault(str(name), data.decode("utf-8", "replace"))
        elif filename and data:
            try:                                       # browsers sturen de naam als UTF-8 zonder codering erbij
                filename = filename.encode("ascii", "surrogateescape").decode("utf-8")
            except (UnicodeError, ValueError):
                pass
            files.append((filename, data))
    form["_files"] = files
    return form


STATE_CLASS = {"geslaagd": "ok", "vastgelegd": "ok", "gezakt": "bad", "geblokkeerd": "bad",
               "wacht op antwoord": "busy", "wacht op toestemming": "busy", "bezig": "busy", "concept": "muted",
               work.LANDING: "busy"}
_commits: dict = {}


def view(project: str) -> dict:
    """Wat de pagina over een project toont: tickets, hun stand, de volgorde en de commits."""
    profile = load_profile(project)
    items = tickets(project)
    cached = _commits.get(project)
    if not cached or time.time() - cached[0] > 15:
        cached = _commits[project] = (time.time(), work.commits_for(profile["root"], [x["id"] for x in items]))
    rows = [r for r in read_ledger("tickets.csv") if r["project"] == project]
    states = {x["id"]: work.ticket_state(project, x, rows, cached[1]) for x in items}
    known = work.epics(project)
    return {"profile": profile, "items": items, "rows": rows, "commits": cached[1], "states": states,
            "epics": known, "order": work.schedule(items, states, known)}


def is_busy(project: str, ident: str, procs: list[dict]) -> bool:
    return any(p["project"] == project and p["ticket"] == ident and p["command"] in (*RUN_JOBS, "plan")
               for p in procs)


def state_html(state: str) -> str:
    return f'<span class="{STATE_CLASS.get(state, "")}">{esc(state)}</span>'


def order_html(info: dict | None) -> str:
    """Waar een open ticket in de volgorde staat."""
    if not info:
        return ""
    parts = ['<span class="ok">kan nu</span>' if info["kan"] else f'golf {info["golf"]}, groep {info["groep"]}']
    if info["wacht_op"]:
        parts.append("wacht op " + esc(", ".join(info["wacht_op"])))
    parts += [f'<span class="busy">{esc(note)}</span>' if "jouw test" in note else esc(note)
              for note in work.stage_notes(info["stadia"])]
    if info["onbekend"]:
        parts.append('<span class="bad">onbekend: ' + esc(", ".join(info["onbekend"])) + "</span>")
    if info["kring"]:
        parts.append('<span class="bad">kring van afhankelijkheden</span>')
    if info["botst"]:
        parts.append("deelt bestanden met " + esc(", ".join(info["botst"])))
    return "<br>".join(parts)


def commit_html(found: list[dict] | None) -> str:
    return "<br>".join(f'<code>{esc(c["hash"])}</code> {esc(c["date"])}' for c in found or [])


def start_job(project: str, what: str, args: list[str]) -> tuple[str, Path | None]:
    """Start een opdracht van de harness op de achtergrond.

    Per project loopt er één ticketrun tegelijk. Een plan of intake mag daarnaast (hooguit één): die leest de
    projectmap alleen en schrijft in de map van de harness. Werken tickets in een eigen werkmap (run_workspace
    worktree), dan mogen er 'max_parallel' ticketruns tegelijk lopen."""
    procs, _ = processes(fresh=True)
    held = work.lock_info(project)
    active = [p for p in procs if p["project"] == project]
    try:
        profile = load_profile(project)
    except SystemExit:
        profile = {}
    ident = what.split("-", 1)[1] if "-" in what else ""
    is_run = args[0] in RUN_JOBS and not ident.startswith("E-")
    runs = [p for p in active if p["command"] in RUN_JOBS and not reads_only(p)]
    same = next((p for p in active if ident and p["ticket"] == ident), None)
    if same:
        return f"Met {ident} is al iets bezig: {same['text']}. Wacht tot dat klaar is.", None
    if not is_run:
        # Naast een ticketrun mag het (ook naast de poort die zijn sessie zelf draait), naast een ander plan, een
        # intake, een meting of een zelftest niet.
        # Een onderzoek leest alleen en schrijft in kennis/: het mag naast een plan lopen, en een plan ernaast. Een
        # intake ook: die begint vanzelf bij elk nieuw ticket en mag een plan of een andere intake niet tegenhouden.
        rest = [] if args[0] in ("research", "intake") else \
            [p for p in active if p not in runs and p["command"] not in ("gate", "research", "intake")]
        if rest:
            return f"In {project} loopt al iets: {rest[0]['text']}. Wacht tot dat klaar is.", None
    elif work.separate(profile) and not held:
        count = max(len(runs), len([x for x in work.locks(project) if x.get("own")]))
        if work.lock_of(project, ident):
            return f"Met {ident} is al iets bezig. Wacht tot dat klaar is.", None
        if count >= work.slots(profile):
            return (f"In {project} lopen al {count} tickets tegelijk; meer dan {work.slots(profile)} mag niet "
                    "(max_parallel). Wacht tot er een klaar is."), None
    else:
        rest = [p for p in active if not reads_only(p)]
        if held or rest:
            what_runs = held["what"] if held else rest[0]["text"]
            return f"In {project} loopt al iets: {what_runs}. Wacht tot dat klaar is.", None
    folder = RUNS / project / "_jobs"
    folder.mkdir(parents=True, exist_ok=True)
    log = folder / f"{stamp()}-{what}.log"
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    with log.open("w", encoding="utf-8") as handle:
        # HARNESS_JOBS: een run die doorwerkt, geeft elk volgend ticket hier zijn eigen uitvoerbestand.
        subprocess.Popen([sys.executable, str(HOME / "harness" / "harness.py"), *args], cwd=HOME, stdout=handle,
                         stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, creationflags=flags,
                         env={**os.environ, "HARNESS_JOBS": str(folder)})
    _seen["at"] = 0.0
    return "", log


WATCH_S = 30                     # zo vaak kijkt de pagina of doorwerken een volgend ticket moet starten


def kick(project: str) -> str:
    """Doorwerken: start het volgende ticket als het aanstaat en er in het project niets loopt of wacht.

    Na een geslaagd ticket gaat de run zelf door (run.follow_up); dit vangt de rest op: het eerste ticket na het
    aanzetten, en werk dat later aan de beurt komt (jij keurt een stadium goed, zet een ticket op klaar, of een
    wachtende run is na je antwoord klaar). Een grote blokker bij het laatst gestarte ticket zet doorwerken uit.
    Geeft terug wat er gebeurde (leeg: niets te doen).
    """
    mode = work.nonstop(project)
    if not mode["aan"] or work.lock_info(project):
        return ""
    try:
        profile = load_profile(project)
    except SystemExit:                                     # de projectmap is weg: er valt niets te starten
        return ""
    own, free = work.separate(profile), 1
    procs, error = processes(fresh=True)
    mine = [p for p in procs if p["project"] == project and not reads_only(p)]   # een plan of intake houdt niets op
    if error or (mine and not own):
        return ""
    if own:
        # Tickets in een eigen werkmap: vul de plekken die vrij zijn, naast wat er al loopt.
        runs = [p for p in mine if p["command"] in RUN_JOBS]
        free = work.slots(profile) - max(len(runs), len([x for x in work.locks(project) if x.get("own")]))
        if free <= 0:
            return ""
    trouble = work.nonstop_trouble(project)
    if trouble:
        work.set_nonstop(project, False, why=trouble)
        return f"Doorwerken is uitgezet: {trouble}."
    last = next((t for t in tickets(project) if t["id"] == mode["laatste"]), None) if mode["laatste"] else None
    started: list[str] = []
    for _ in range(free):
        nxt, why = work.next_ticket(profile, last, everywhere=True, skip=started)
        if not nxt:
            if not started:
                work.note_nonstop(project, wacht=why)
            break
        rel = nxt["path"].relative_to(HOME).as_posix()
        work.note_nonstop(project, laatste=nxt["id"], wacht="")
        error, _ = start_job(project, f"run-{nxt['id']}",
                             ["run", "--project", project, rel, "--ask" if mode["vragen"] else "--auto", "--commit",
                              "--no-next"])
        if error:
            if started:
                break
            work.note_nonstop(project, laatste=mode["laatste"], wacht=error)
            return error
        started.append(nxt["id"])
    return f"{', '.join(started)} gestart." if started else ""


def keep_working() -> None:
    """Achtergronddraad van de pagina: elke WATCH_S seconden kick() voor elk project waar doorwerken aanstaat."""
    while True:
        time.sleep(WATCH_S)
        for project in projects():
            try:
                if work.nonstop(project)["aan"]:
                    with LOCK:
                        kick(project)
            except Exception:                              # de draad moet blijven lopen, ook na een fout
                print(f"Doorwerken in {project}: fout bij het starten van het volgende ticket\n"
                      + traceback.format_exc(), flush=True)


def nonstop_html(project: str, procs: list[dict]) -> str:
    """Het vak Doorwerken bovenaan een project op het overzicht: de schakelaar en de stand."""
    mode = work.nonstop(project)
    sure = ("Doorwerken voert ticket na ticket uit, over alle epics, tot er niets meer aan de beurt is of je het "
            "uitzet. Elk ticket kost tokens. Aanzetten?")
    box = (f'<form method="post" action="/doorwerken" style="margin:0">{hidden(project=project)}'
           f'<p style="margin:0"><label><input type="checkbox" name="aan"{" checked" if mode["aan"] else ""} '
           f'onchange="if (!this.checked || confirm(\'{esc(sure)}\')) this.form.submit(); else this.checked = false">'
           "Doorwerken: ticket na ticket uitvoeren, ook van epic naar epic, tot alles af is of ik dit uitvink"
           "</label></p>")
    if mode["aan"]:
        running = ", ".join(dict.fromkeys(p["ticket"] for p in procs if p["project"] == project and p["ticket"]))
        held = work.waiting_any(project)
        if running and "gebruikslimiet" in mode["wacht"]:
            now = f'<span class="busy">{esc(mode["wacht"])}</span>'
        elif running:
            now = f'<span class="busy">bezig met {esc(running)}</span>'
        elif held:
            now = f'<span class="busy">pauzeert: {esc(", ".join(held))} wacht op jou</span>'
        elif mode["wacht"]:
            now = "niets aan de beurt: " + esc(mode["wacht"])
        else:
            now = f"het volgende ticket start binnen {WATCH_S} seconden"
        box += (f'<p style="margin:4px 0 0"><small>Aan sinds {esc(when(mode["sinds"]))}; sessies '
                f'{"mogen vragen stellen" if mode["vragen"] else "stellen geen vragen (auto-modus)"}. Nu: {now}.'
                "<br>Stopt vanzelf bij een gezakt of geblokkeerd ticket en bij werk dat niet is vastgelegd. "
                "Is de gebruikslimiet van je abonnement op, dan wacht het lopende ticket tot de reset. "
                "Uitvinken breekt het lopende ticket niet af: dat maakt zijn werk af, daarna start er niets meer."
                "</small></p>")
    else:
        box += ('<p style="margin:4px 0 0 22px"><label style="font-weight:normal"><input type="checkbox" '
                f'name="vragen"{" checked" if mode["vragen"] else ""}>Sessies mogen vragen stellen (dan pauzeert '
                "doorwerken tot je antwoordt; standaard beslissen ze zelf en noteren ze hun aannames)</label></p>")
        if mode["gestopt"]:
            stopped = mode["gestopt"] != "uitgezet door jou"
            box += (f'<p style="margin:4px 0 0"><small{" class=bad" if stopped else ""}>Gestopt op '
                    f'{esc(when(mode["om"]))}: {esc(mode["gestopt"])}.</small></p>')
    return f'<div class="doorwerken{" aan" if mode["aan"] else ""}">{box}</form></div>'


def do_nonstop(form: dict) -> tuple[str, str]:
    """De schakelaar Doorwerken van een project. Aanzetten start meteen het eerste ticket als dat kan."""
    project = form.get("project", "")
    if project not in projects():
        return "Dit project bestaat niet.", ""
    if form.get("aan"):
        work.set_nonstop(project, True, ask=bool(form.get("vragen")))
        text = kick(project)
        if text and not text.endswith("gestart."):
            return text, ""
    else:
        work.set_nonstop(project, False)
    return "", "/"


def working_html(project: str, ident: str, title: str, what: str) -> str:
    """Bovenaan een pagina terwijl een sessie werkt: een draaiend teken, wat er gebeurt en hoe lang al (vanaf het
    begin van de laatste opdracht van de pagina). De nieuwe pagina telt de tijd per seconde bij (data-sinds)."""
    logs = sorted((RUNS / project / "_jobs").glob(f"*-{ident}.log"))
    begin = logs[-1].name[:15] if logs else ""
    since = duration(begin) if begin else ""
    return (f'<div class="werkt" role="status"><h2 class="busy"><span class="draait" aria-hidden="true"></span>'
            f'{esc(title)}</h2><p>{esc(what)}'
            + (f' <small class="duur" data-sinds="{esc(begin)}">Bezig sinds {since}</small>' if since else "")
            + "</p></div>")


def job_tail(project: str, ident: str, count: int = 45) -> str:
    """De laatste regels van de laatste opdracht die vanaf de pagina voor dit ticket of deze epic is gestart."""
    logs = sorted((RUNS / project / "_jobs").glob(f"*-{ident}.log"))
    if not logs:
        return ""
    lines = logs[-1].read_text(encoding="utf-8", errors="replace").splitlines()[-count:]
    return (f"<h2>Laatste uitvoer</h2><p>{runs_link(logs[-1])}</p>"
            f'<pre class="wrap">{esc(chr(10).join(lines))}</pre>')


def hidden(**fields: str) -> str:
    return "".join(f'<input type="hidden" name="{esc(k)}" value="{esc(v)}">' for k, v in fields.items())


def questions_form(project: str, ident: str, state: dict) -> str:
    items = "".join(f"<li>{esc(str(q))}</li>" for q in state.get("questions", []))
    done = f"<p>Wat er tot nu toe is gedaan: {esc(state['summary'])}</p>" if state.get("summary") else ""
    return (f'<h2 class="busy">Wacht op jouw antwoord (ronde {esc(str(state.get("asks", 1)))})</h2>{done}'
            f'<ol>{items}</ol><form method="post" action="/antwoord">{hidden(project=project, doel=ident)}'
            '<label>Antwoord<textarea name="tekst" rows="8" required></textarea></label>'
            "<button>Verstuur en ga verder</button></form>"
            "<p><small>Na het versturen gaat dezelfde sessie verder met je antwoord.</small></p>")


ANSWERS = "Antwoorden van de eigenaar"


def open_questions_form(project: str, name: str, asked: list[str]) -> str:
    """De vragen onder 'Open vragen' in het ticket (van de intake, de planner of jezelf), met per vraag een antwoord.
    De tekst van elke vraag gaat mee, zodat alleen een vraag die nog in het ticket staat als beantwoord telt."""
    bare = [re.sub(r"^[-*]\s+", "", q) for q in asked]
    rows = "".join(
        f'<div class="bestand"><p style="margin:4px 0">{rich_inline(bare[i])}</p>'
        f'<input type="hidden" name="vraag{i}" value="{esc(q)}">'
        f'<textarea name="antwoord{i}" rows="3" aria-label="Antwoord op vraag {i + 1}"></textarea></div>'
        for i, q in enumerate(asked))
    return ('<div class="letop"><h2 class="busy">Open vragen in het ticket</h2>'
            f'<form method="post" action="/vragen">{hidden(project=project, naam=name)}{rows}'
            '<p><label style="font-weight:normal"><input type="checkbox" name="klaar" checked>Zet daarna de status '
            "op klaar als er niets meer tegenhoudt</label></p>"
            "<button>Bewaar de antwoorden</button></form>"
            f"<p><small>Je antwoorden komen in het ticket onder <i>{ANSWERS}</i> en gaan zo mee naar de sessie; de "
            "beantwoorde vragen gaan uit <i>Open vragen</i>. Een vraag zonder antwoord blijft open. Er start nog "
            "niets.</small></p></div>")


def permission_form(project: str, name: str, state: dict) -> str:
    """De bestanden die de sessie wil wijzigen (of die de poort al gewijzigd zag), met per bestand wat en waarom, en
    de knoppen om toe te staan of te weigeren."""
    perms = state.get("permissions") or []
    rows = []
    for i, p in enumerate(perms):
        note = ("" if p.get("known", True) else " <small>(staat niet in de beschermde lijst van het profiel: "
                                               "toestemming is hier niet nodig)</small>")
        why = p.get("reason") or ("de sessie gaf geen reden; zie wat ze zegt hieronder"
                                  if state.get("perm_source") == "poort" else "niet opgegeven")
        rows.append(f'<div class="bestand"><label style="font-weight:normal"><input type="checkbox" name="pad{i}" checked>'
                    f'<code>{esc(p["file"])}</code>{note}</label>'
                    f'<p style="margin:4px 0 0 24px"><b>Wat:</b> {esc(p.get("change") or "niet opgegeven")}<br>'
                    f'<b>Waarom:</b> {esc(why)}</p></div>')
    said = (f'<details id="p-zegt"><summary>Wat de sessie erover zei</summary>{rich(state["summary"])}</details>'
            if state.get("summary") else "")
    asked = ("<h3>Vragen die de sessie er ook bij stelde</h3><ol>"
             + "".join(f"<li>{esc(str(q))}</li>" for q in state["questions"])
             + "</ol><p><small>Beantwoord ze in de toelichting hieronder.</small></p>" if state.get("questions") else "")
    ask_ok = ("De aangevinkte paden komen in mag_wijzigen van het ticket en dezelfde sessie gaat verder "
              "(dat kost tokens). Doorgaan?")
    return (f'<h3>Welke bestanden</h3><form method="post" action="/toestemming">{hidden(project=project, naam=name)}'
            + "".join(rows) + said + asked
            + '<label>Toelichting voor de sessie (mag leeg)<textarea name="tekst" rows="3"></textarea></label>'
              f'<div class="knoppen"><button class="toe" name="doe" value="toe" onclick="return confirm({esc(json.dumps(ask_ok))})">'
              'Sta toe en ga verder</button>'
              '<button name="doe" value="weiger">Weiger</button></div></form>'
              "<p><small>Vink uit wat niet mag: dat blijft beschermd. Bij <i>Weiger</i> krijgt de sessie te horen "
              "dat het niet mag; ze kiest dan een andere oplossing of meldt dat ze geblokkeerd is.</small></p>")


ATTENTION = {work.LANDING: ("Geslaagd, nog niet samengevoegd", ""),
             "geblokkeerd": ("Geblokkeerd: de sessie kon niet verder", "bad"),
             "gezakt": ("Niet geslaagd: de poort zakte", "bad"),
             "wacht op antwoord": ("Wacht op jouw antwoord", ""),
             "wacht op toestemming": ("Wacht op jouw toestemming", "")}


def rich_inline(text: str) -> str:
    """Een korte zin met `code` en *cursief*, voor de stappen onder 'Wat nu'."""
    out = re.sub(r"`([^`\n]+)`", r"<code>\1</code>", esc(text))
    return re.sub(r"\*([^*\n]+)\*", r"<i>\1</i>", out)


def attention_html(project: str, ticket: dict, state: str, extra: str = "") -> str:
    """Bovenaan de pagina van een ticket dat op de eigenaar wacht of terug is bij hem: waarom, en wat nu. De reden
    komt uit de laatste run (work.diagnose). 'extra': wat er nog bij hoort, zoals het formulier voor toestemming."""
    found = work.diagnose(project, ticket, state)
    if not found:
        return ""
    title, cls = ATTENTION[state]
    detail = ""
    if found["detail"]:
        text = found["detail"]
        detail = (f'<pre class="wrap" style="max-height:320px;overflow-y:auto">{esc(text[-5000:])}</pre>'
                  if found.get("gate") else
                  f'<details id="a-detail" open><summary>Wat de sessie zegt</summary>{rich(text)}</details>')
    where = f'<p><small>Logmap van de laatste run: {runs_link(found["map"])}</small></p>' if found["map"] else ""
    return (f'<div class="letop{" slecht" if cls else ""}"><h2 class="{cls or "busy"}">{esc(title)}</h2>'
            f'<h3>Waarom</h3><p>{esc(found["waarom"])}</p>{detail}'
            "<h3>Wat nu</h3><ol>"
            + "".join(f"<li>{rich_inline(step)}</li>" for step in found["wat_nu"]) + f"</ol>{where}{extra}</div>")


def model_select(models: list[str], current: str, default: str, name: str = "model") -> str:
    """Een keuzelijst van modellen; de lege keuze is de standaard van het profiel."""
    names = list(dict.fromkeys(list(models) + ([current] if current else [])))
    return (f'<select name="{esc(name)}"><option value="">{esc(default)}</option>'
            + "".join(f'<option{" selected" if m == current else ""}>{esc(m)}</option>' for m in names) + "</select>")


def ladder_text(steps: list[dict]) -> str:
    return ", daarna ".join(f"{s['model']} ({s['effort']})" for s in steps) or "geen trede"


def all_models() -> list[str]:
    """De modellen uit alle profielen samen, voor formulieren waar het project nog gekozen wordt."""
    found = list(DEFAULTS["models"])
    for project in projects():
        try:
            found += load_profile(project)["models"]
        except SystemExit:
            pass
    return list(dict.fromkeys(found))


_diffs: dict = {}


def diff_lines(text: str, limit: int = 120_000) -> str:
    """Een diff als HTML: toegevoegde regels groen, verwijderde rood."""
    out = []
    for line in text[:limit].splitlines():
        if line.startswith("+") and not line.startswith("+++"):
            out.append(f'<span class="ok">{esc(line)}</span>')
        elif line.startswith("-") and not line.startswith("---"):
            out.append(f'<span class="bad">{esc(line)}</span>')
        elif line.startswith("@@"):
            out.append(f'<span class="muted">{esc(line)}</span>')
        else:
            out.append(esc(line))
    more = "\n... (ingekort; het volledige bestand staat in de logmap of in git)" if len(text) > limit else ""
    return f'<pre class="diff">{chr(10).join(out)}{esc(more)}</pre>'


def changes_html(profile: dict, tid: str, state: str, commits: list[dict] | None) -> str:
    """De sectie Wijzigingen van een ticket: per commit of run de bestanden, elk met zijn diff om open te klappen."""
    out, budget = [], 600_000
    for number, block in enumerate(work.ticket_changes(profile, tid, state, commits)):
        patch = block["map"] / "diff.patch" if block["map"] else None
        key = (tid, block["titel"], patch.stat().st_mtime if patch and patch.exists() else 0, len(block["bestanden"]))
        if key not in _diffs:
            files, part = block["bestanden"], [f"<h3>{esc(block['titel'])}</h3>"]
            if block["opmerking"]:
                part.append(f"<p><small>{esc(block['opmerking'])}</small></p>")
            if files:
                plus, minus = sum(f["added"] for f in files), sum(f["removed"] for f in files)
                part.append(f'<p>{len(files)} {"bestand" if len(files) == 1 else "bestanden"}, '
                            f'<span class="ok">+{plus}</span> <span class="bad">-{minus}</span> regels'
                            + (f" · volledige diff: {runs_link(patch)}" if patch and patch.exists() else "") + "</p>")
                for i, item in enumerate(files):
                    if budget > 0:
                        body = diff_lines(item["text"])
                        budget -= len(item["text"])
                    else:
                        body = "<p><small>Te veel om hier te tonen; zie de volledige diff.</small></p>"
                    part.append(f'<details class="file" id="d-{esc(tid)}-{number}-{i}"><summary><code>'
                                f'{esc(item["file"])}</code> <span class="ok">+{item["added"]}</span> '
                                f'<span class="bad">-{item["removed"]}</span></summary>{body}</details>')
            elif block["namen"]:
                part.append("<p>Van deze run is geen diff bewaard (een run van vóór deze functie). Gewijzigd:</p><ul>"
                            + "".join(f"<li><code>{esc(f)}</code></li>" for f in block["namen"]) + "</ul>")
            else:
                part.append("<p>Geen gewijzigde bestanden.</p>")
            if len(_diffs) > 200:
                _diffs.clear()
            _diffs[key] = "".join(part)
        out.append(_diffs[key])
    return "".join(out)


STAGE_CLASS = {work.APPROVED: "ok", work.TEST: "busy", work.EMPTY: "muted"}


def stage_state(stand: str) -> str:
    return f'<span class="{STAGE_CLASS.get(stand, "")}">{esc(stand)}</span>'


def epics_html(project: str, v: dict, procs: list[dict]) -> str:
    known = {e["id"]: e for e in v["epics"]}
    planned = {d.name: d for d in (RUNS / project / "_plan").glob("E-*") if d.is_dir()}
    rows = []
    for eid in sorted(set(known) | set(planned)):
        mine = [x for x in v["items"] if x["epic"] == eid]
        dirs = sorted(d for d in planned[eid].glob("[0-9]*") if d.is_dir()) if eid in planned else []
        plan_state = work.read_state(dirs[-1]).get("status", "") if dirs else ""
        wait = work.waiting(project, eid)
        if wait:
            state = ('<span class="busy">conceptplan: wacht op jou</span>' if wait[1].get("fase") == planner.CONCEPT
                     else '<span class="busy">verkenning: wacht op jou</span>')
        elif is_busy(project, eid, procs):
            state = state_html("bezig")
        elif eid in known:
            done = sum(v["states"][x["id"]] in work.DONE for x in mine)
            state = f"{done} van {len(mine)} af"
        elif plan_state == "mislukt":
            state = '<span class="bad">plan mislukt</span>'
        else:
            continue                                   # een plan dat nooit iets opleverde (bijv. een droogloop)
        title = known[eid]["meta"].get("titel", "") if eid in known else "(nog geen plan)"
        # Het stadium waar de epic nu staat: het eerste dat nog niet is goedgekeurd.
        found = work.stages(known.get(eid), mine, v["states"])
        now = next((s for s in found if s["stand"] != work.APPROVED), None)
        stage = (f'{now["nr"]} van {len(found)}: {stage_state(now["stand"])}' if now
                 else ('<span class="ok">alle goedgekeurd</span>' if found else ""))
        rows.append([f'<a href="/epic?project={quote(project)}&id={quote(eid)}">{esc(eid)}</a>', esc(title), state,
                     stage, esc(", ".join(x["id"] for x in mine))])
    return table(["Epic", "Titel", "Stand", "Stadium", "Tickets"], rows) if rows else "<p>Nog geen epics.</p>"


# --- overzicht -------------------------------------------------------------------------------------------------

def last_run(project: str, ticket: dict, rows: list[dict], procs: list[dict]) -> list[str]:
    """Cellen voor de laatste run van een ticket: begin, model, kosten, duur, logmap."""
    dirs = work.run_dirs(project, ticket["id"])
    if not dirs:
        return ['<span class="muted">nog niet uitgevoerd</span>', "", "", "", ""]
    last = dirs[-1]
    mine = [r for r in rows if r["ticket"] == ticket["id"] and r["agent_status"] != "intake" and r["time"] >= last.name]
    busy = is_busy(project, ticket["id"], procs)
    cost = f"$ {sum(float(r['cost_usd'] or 0) for r in mine):.3f}" if mine else ""
    took = duration(last.name) if busy else (duration(last.name, mine[-1]["time"]) if mine else "")
    model = f"{mine[-1]['model']} ({mine[-1]['effort']})" if mine else ""
    return [esc(when(last.name)), esc(model), cost, took, runs_link(last)]


def permission_overview(views: dict, procs: list[dict]) -> str:
    """Een opvallend vak bovenaan het overzicht voor elk ticket dat wacht op toestemming voor een beschermd bestand."""
    lines = []
    for project, v in views.items():
        for ticket in v["items"]:
            tid = ticket["id"]
            found = work.waiting_permission(project, tid)
            if v["states"][tid] != "wacht op toestemming" or not found or is_busy(project, tid, procs):
                continue
            files = ", ".join(p["file"] for p in found[1]["permissions"])
            lines.append(f'<li>{esc(project)} · <a href="{ticket_url(project, ticket["path"].stem)}">{esc(tid)}</a> '
                         f'{esc(ticket["meta"].get("titel", ""))}: wil <code>{esc(files)}</code> wijzigen '
                         f'(beschermd). <a href="{ticket_url(project, ticket["path"].stem)}">Bekijk en beslis</a></li>')
    if not lines:
        return ""
    return ('<div class="letop"><h2 class="busy">Wacht op jouw toestemming</h2><p>Een sessie moet een beschermd '
            "bestand wijzigen en mag dat pas als jij het toestaat. Op de pagina van het ticket staat waarom, met de "
            "knoppen <i>Sta toe en ga verder</i> en <i>Weiger</i>.</p><ul>" + "".join(lines) + "</ul></div>")


def page_overview() -> str:
    procs, error = processes()
    views, broken = {}, {}
    for project in projects():
        # Een profiel waarvan de projectmap weg is (of dat niet te lezen is), breekt alleen zijn eigen deel.
        try:
            views[project] = view(project)
        except SystemExit as exc:
            broken[project] = str(exc)
    out = [permission_overview(views, procs), "<h2>Bezig</h2>", busy_html(procs, error)]
    eval_rows = read_ledger("evals.csv")
    for project in projects():
        if project in broken:
            out.append(f'<h2>{esc(project)}</h2><p class="bad">{esc(broken[project])}. Pas <code>root</code> aan in '
                       f"<code>projects/{esc(project)}.json</code>, of haal dat profiel weg.</p>")
            continue
        v = views[project]
        out.append(f"<h2>{esc(project)}</h2>")
        if not v["profile"]["gate"]:
            out.append(setup_html(project, v["profile"], short=True))
        out.append(nonstop_html(project, procs))
        out.append("<h3>Epics</h3>" + epics_html(project, v, procs))
        out.append(f'<p><a href="/plan?project={quote(project)}">Epic laten plannen</a> · '
                   f'<a href="{ask_url(project)}">Vraag over {esc(project)}</a></p>')
        out.append("<h3>Kennis</h3>" + research_line(project, procs))
        lines = []
        for ticket in v["items"]:
            tid, problems = ticket["id"], ticket_problems(ticket)
            state = "bezig" if is_busy(project, tid, procs) else v["states"][tid]
            cell = state_html(state)
            if state == "concept" and problems:
                cell += f'<br><small>{esc("; ".join(problems))}</small>'
            if state == "wacht op toestemming":
                found = work.waiting_permission(project, tid)
                if found:
                    cell += ('<br><small>wil wijzigen: '
                             + esc(", ".join(p["file"] for p in found[1]["permissions"])) + "</small>")
            epic = (f'<a href="/epic?project={quote(project)}&id={quote(ticket["epic"])}">{esc(ticket["epic"])}</a>'
                    if ticket["epic"] else "")
            if ticket["stage"]:
                epic += f'<br><small>stadium {ticket["stage"]}</small>'
            lines.append([
                f'<a href="{ticket_url(project, ticket["path"].stem)}">{esc(tid)}</a>',
                esc(ticket["meta"].get("titel", ""))
                + (f'<br><small>{esc(", ".join(x for x in (ticket["kind"], ticket["size"], ticket["model"] and "model: " + ticket["model"]) if x))}</small>'
                   if ticket["kind"] or ticket["size"] or ticket["model"] else ""),
                epic, cell, order_html(v["order"].get(tid)),
                commit_html(v["commits"].get(tid)), *last_run(project, ticket, v["rows"], procs),
            ])
        out.append("<h3>Tickets</h3>")
        out.append(table(["Ticket", "Titel", "Epic", "Stand", "Volgorde", "Commit", "Laatste run", "Model", "Kosten",
                          "Duur", "Logmap"], lines) if lines else "<p>Nog geen tickets.</p>")
        out.append(f'<p><a href="/nieuw?project={quote(project)}">Ticket toevoegen</a></p>')
        costs = capture(COSTS, None, {"name": project})
        out.append(f'<h3>Kosten per ticket</h3><pre>{esc(costs)}</pre>')
        out.append("<h3>Metingen</h3>")
        labels = list(dict.fromkeys(r["label"] for r in eval_rows if r["project"] == project))
        for i, label in enumerate(reversed(labels)):
            folder = RUNS / project / "_eval" / label
            out.append(f'<details id="m-{esc(project)}-{esc(label)}"{" open" if i == 0 else ""}>'
                       f"<summary>{esc(label)}</summary>"
                       f'<pre>{esc(capture(evals.report, {"name": project}, label))}</pre>'
                       + (f"<p>Logs: {runs_link(folder)}</p>" if folder.is_dir() else "") + "</details>")
        if not labels:
            out.append("<p>Nog geen metingen.</p>")
        out.append("<h3>Poort en metingen zelf starten</h3><p>Die start de pagina niet. Kopieer de opdracht naar "
                   f"een terminal in <code>{esc(str(HOME))}</code>:</p><p>"
                   + "<br>".join(command(f"python harness/harness.py {rest}") for rest in (
                       f"gate --project {project}", f"selftest --project {project}",
                       f"eval --project {project} --variants basis --repeats 3 --label NAAM",
                       f"report --project {project}", f"order --project {project}")) + "</p>")
    return "".join(out)


# --- een ticket bekijken, toevoegen en op klaar zetten ---------------------------------------------------------

def other_problems(ticket: dict) -> list[str]:
    """Wat uitvoeren nog tegenhoudt als de status op klaar zou staan."""
    return ticket_problems({**ticket, "meta": {**ticket["meta"], "status": "klaar"}})


def dossier_link(project: str, name: str, text: str, epic: str = "") -> str:
    return (f'<a href="/kennis?project={quote(project)}&naam={quote(name)}'
            + (f"&epic={quote(epic)}" if epic else "") + f'">{esc(text)}</a>')


def tags_html(project: str, profile: dict, ticket: dict) -> str:
    """De tags van een ticket; een tag met een dossier is een link, want dat dossier krijgt de sessie te lezen."""
    if not ticket["tags"]:
        return ""
    docs = {knowledge.plain(d["naam"]): d for d in knowledge.ticket_docs(profile, ticket)}
    parts = []
    for tag in ticket["tags"]:
        doc = docs.get(knowledge.plain(tag))
        if doc and doc["soort"] == "epic":
            parts.append(dossier_link(project, doc["path"].stem[len(knowledge.EPIC_PREFIX):], tag, ticket["epic"]))
        elif doc:
            parts.append(dossier_link(project, doc["path"].stem, tag))
        else:
            parts.append(esc(tag) + " <small>(geen dossier)</small>")
    return " · tags: " + ", ".join(parts)


def attachments_html(project: str, name: str, tid: str, busy: bool, failed: bool = False) -> str:
    """De bijlagen van een ticket, met een formulier om er een toe te voegen of weg te halen zolang er geen run
    loopt (een lopende sessie kreeg de map bij haar start mee, of niet)."""
    folder = knowledge.ticket_files_dir(project, tid)
    if not folder:
        return ""
    files = knowledge.ticket_files(project, tid)
    out = ["<h2>Bijlagen</h2>"]
    if failed:
        out.append('<p class="bad">Het ticket is opgeslagen, de bestanden niet. Voeg ze hieronder opnieuw toe.</p>')
    if files:
        rows = []
        for p in files:
            remove = ("" if busy else
                      '<form method="post" action="/bijlage" style="display:inline" onsubmit="return confirm('
                      "'Dit bestand weghalen bij het ticket?')\">" + hidden(project=project, naam=name, weg=p.name)
                      + '<button style="padding:.1em .6em">Weghalen</button></form>')
            rows.append(f"<li><code>{esc(p.name)}</code> <small>({p.stat().st_size // 1024 + 1} kB)</small> {remove}</li>")
        out.append("<ul>" + "".join(rows) + "</ul>"
                   f"<p><small>In <code>{esc(folder.relative_to(HOME).as_posix())}</code>. De sessie krijgt ze te lezen "
                   "en mag ze niet wijzigen.</small></p>")
    elif busy:
        return ""
    else:
        out.append("<p><small>Nog geen. De sessie die dit ticket uitvoert krijgt ze te lezen.</small></p>")
    if not busy:
        out.append('<form method="post" action="/bijlage" enctype="multipart/form-data">'
                   + hidden(project=project, naam=name)
                   + '<label>Bestanden toevoegen<input type="file" name="documenten" multiple required></label>'
                   "<button>Voeg toe</button></form>")
    else:
        out.append("<p><small>Toevoegen kan weer als de run klaar is; deze sessie kreeg bij haar start mee wat er "
                   "toen stond.</small></p>")
    return "".join(out)


def do_attachment(form: dict) -> tuple[str, str]:
    """Voegt bestanden toe aan een ticket of haalt er één weg. Geeft (foutmelding, adres van het ticket) terug."""
    project, name = form.get("project", ""), form.get("naam", "")
    ticket = find_ticket(project, name)
    if not ticket:
        return "Dit ticket bestaat niet.", ""
    procs, _ = processes(fresh=True)
    if is_busy(project, ticket["id"], procs):
        return "Dit ticket wordt nu uitgevoerd; wacht tot de run klaar is.", ""
    tid, gone = ticket["id"], form.get("weg", "")
    if gone:
        # De naam uit het verzoek wordt alleen vergeleken met wat er staat, nooit als pad gebruikt.
        match = next((p for p in knowledge.ticket_files(project, tid) if p.name == gone), None)
        if not match:
            return "Dit bestand hoort niet bij het ticket.", ""
        match.unlink()
    elif form.get("_files"):
        store_ticket_files(project, tid, form["_files"])
    else:
        return "Kies eerst een bestand.", ""
    return "", ticket_url(project, name)


def page_ticket(project: str, ticket: dict, failed: bool = False) -> str:
    name, tid, problems = ticket["path"].stem, ticket["id"], ticket_problems(ticket)
    rel = ticket["path"].relative_to(HOME).as_posix()
    quoted = f'"{rel}"' if " " in rel else rel
    meta, v = ticket["meta"], view(project)
    procs, _ = processes()
    busy = is_busy(project, tid, procs)
    state = "bezig" if busy else v["states"][tid]
    epic = (f' · epic <a href="/epic?project={quote(project)}&id={quote(ticket["epic"])}">{esc(ticket["epic"])}</a>'
            + (f', stadium {ticket["stage"]}' if ticket["stage"] else "") if ticket["epic"] else "")
    out = [f'<p>Project {esc(project)} · stand <b>{state_html(state)}</b>{epic} · na: '
           f'{esc(", ".join(ticket["after"]) or "niets")} · soort: {esc(ticket["kind"] or "onbekend")}'
           f'{esc(", " + ticket["size"] if ticket["size"] else "")} · labels: {esc(", ".join(ticket["labels"]) or "geen")} · '
           f'mag wijzigen: {esc(", ".join(ticket["allow"]) or "niets")}'
           + (f' · controles: {esc(", ".join(ticket["checks"]))}' if ticket["checks"] else "")
           + tags_html(project, v["profile"], ticket)
           + f"<br><small>{esc(str(ticket['path']))}</small></p>"]
    wait, wait_perm = work.waiting(project, tid), work.waiting_permission(project, tid)
    if not busy:
        out.append(attention_html(project, ticket, state,
                                  permission_form(project, name, wait_perm[1]) if wait_perm else ""))
    profile = v["profile"]
    steps = run.ladder_for(ticket, profile, model=ticket["model"])
    repo = work.is_repo(profile["root"])
    info = v["order"].get(tid)
    if info:
        out.append(f"<p>Volgorde: {order_html(info).replace('<br>', '; ')}</p>")
    if wait and not busy:
        out.append(questions_form(project, name, wait[1]))
    if problems:
        out.append("<h2>Wat uitvoeren tegenhoudt</h2><ul>" + "".join(f"<li>{esc(p)}</li>" for p in problems) + "</ul>")
        asked = open_questions(ticket)
        if asked and not busy:
            out.append(open_questions_form(project, name, asked))
        rest = other_problems({**ticket, "sections": {k: s for k, s in ticket["sections"].items() if k != "open vragen"}})
        if rest:
            out.append("<p>Los de andere punten eerst op in het bestand; daarna kan de status hier op klaar.</p>")
        elif not asked:
            out.append('<form method="post" action="/klaar" onsubmit="return confirm(\'Status op klaar zetten? '
                       'Daarna mag run dit ticket uitvoeren.\')">' + hidden(project=project, naam=name)
                       + "<button>Zet status op klaar</button></form>")
    elif busy:
        doing = gate_line((work.run_dirs(project, tid) or [None])[-1])
        out.append('<h2 class="busy">Wordt nu uitgevoerd</h2>'
                   + (f'<p class="busy">{esc(doing[0].upper() + doing[1:])}. De stand per stap staat in het gesprek '
                      "hiernaast.</p>" if doing else "")
                   + '<p>In het gesprek hiernaast zie je wat de sessie doet '
                   'en kun je haar een bericht sturen. Zie ook "Laatste uitvoer" hieronder en het blok Bezig op het '
                   '<a href="/">overzicht</a>.</p>')
    elif not (wait or wait_perm) and info and (info["wacht_op"] or info["stadia"]):
        why = ([f"wacht op {', '.join(info['wacht_op'])}"] if info["wacht_op"] else []) + work.stage_notes(info["stadia"])
        out.append("<h2>Nog niet aan de beurt</h2><ul>" + "".join(f"<li>{esc(w)}</li>" for w in why) + "</ul>"
                   + ("<p>Een stadium keur je goed op de pagina van de epic, na je eigen test.</p>"
                      if info["stadia"] else ""))
    elif not (wait or wait_perm):
        auto = "" if profile["ask"] else " checked"
        scope = work.gate_scope(profile, ticket, known=(v["items"], v["states"]))
        out.append("<h2>Uitvoeren</h2>"
                   + f"<p>Model: {esc(ladder_text(steps))}"
                   + (" <small>(gekozen voor dit ticket)</small>" if ticket["model"] else "")
                   + (f"<br>Poort: {'volledig' if scope['full'] else 'alleen de controles die bij de gewijzigde bestanden horen'}"
                      f" <small>({esc(scope['why'])})</small>" if selects(profile) else "") + "</p>"
                   + '<form method="post" action="/start" onsubmit="return confirm(\'Dit start een sessie in het '
                   'project en daarna de poort. Doorgaan?\')">' + hidden(project=project, naam=name)
                   + f'<p><label style="font-weight:normal"><input type="checkbox" name="auto"{auto}>Auto-modus: de '
                   "sessie stelt geen vragen en noteert haar aannames</label></p>"
                   + (f'<p><label style="font-weight:normal"><input type="checkbox" name="vastleggen"'
                      f'{" checked" if profile["auto_commit"] else ""}>Na een geslaagde poort legt de harness de '
                      "wijzigingen zelf vast (kost geen tokens; er wordt niet gepusht)</label></p>" if repo else "")
                   + ('<p><small>Doorwerken staat aan voor dit project (zie het <a href="/">overzicht</a>): '
                      "daarna gaat het vanzelf verder met het volgende ticket, ook in een andere epic.</small></p>"
                      if work.nonstop(project)["aan"] else
                      f'<p><label style="font-weight:normal"><input type="checkbox" name="volgende"'
                      f'{" checked" if profile["auto_next"] else ""}>Daarna vanzelf het volgende ticket oppakken dat '
                      "aan de beurt is (stopt bij een vraag, een gezakte poort of jouw test van een stadium)</label></p>")
                   + "<button>Voer dit ticket uit</button></form>"
                   "<p><small>Zonder auto-modus mag de sessie vragen stellen; de run wacht dan hier op je "
                   "antwoord.</small></p>")
    out.append(attachments_html(project, name, tid, busy, failed))
    if not busy:
        out.append("<h2>Model</h2>"
                   '<form method="post" action="/model">' + hidden(project=project, naam=name)
                   + "<label>Model voor dit ticket"
                   + model_select(profile["models"], ticket["model"],
                                  "standaard uit het profiel: " + ladder_text(run.ladder_for(ticket, profile)))
                   + "</label><button>Bewaar</button></form>"
                   "<p><small>Staat als <code>model:</code> in de kop van het ticket en geldt voor elke run ervan, "
                   "ook als het vanzelf wordt opgepakt. De treden houden hun effort.</small></p>")
    if not busy and not wait and state in ("concept", "klaar"):
        out.append("<h2>Vooraf bekijken</h2><p>Een sessie die alleen leest, neemt het ticket en de code door en "
                   "zet in het ticket: wat voor taak het is, hoe groot, welke bestanden het raakt en welke vragen "
                   "er nog zijn. Daar rekent de volgorde daarna mee.</p>"
                   '<form method="post" action="/intake" onsubmit="return confirm(\'Dit start een sessie die het '
                   'project leest en het ticket aanvult. Doorgaan?\')">' + hidden(project=project, naam=name)
                   + "<button>Bekijk dit ticket vooraf</button></form>")
    out.append(job_tail(project, tid))
    # vastleggen
    if work.is_repo(v["profile"]["root"]):
        out.append("<h2>Commit</h2>")
        linked = v["commits"].get(tid)
        if linked:
            out.append("<ul>" + "".join(f"<li><code>{esc(c['hash'])}</code> {esc(c['date'])} {esc(c['subject'])}</li>"
                                        for c in linked) + "</ul>")
        if state == work.LANDING:
            # Geslaagd in de eigen werkmap van het ticket; vastleggen is hier het werk op de tak van het project zetten.
            folder, info = work.last_changes(project, tid)
            out.append("<p>Het werk staat in de eigen werkmap van het ticket en nog niet op de tak van de projectmap. "
                       "Samenvoegen zet het daar als één commit; ging die tak intussen verder, dan draait eerst de "
                       "poort opnieuw op het geheel.</p>"
                       + ("<ul>" + "".join(f"<li><code>{esc(f)}</code></li>" for f in info.get("changed", [])) + "</ul>"
                          if info.get("changed") else "")
                       + '<form method="post" action="/commit" onsubmit="return confirm(\'Dit werk op de tak van '
                       'het project zetten? Er wordt niets gepusht.\')">' + hidden(project=project, naam=name)
                       + f'<label>Eerste regel van de commit<input name="bericht" value="{esc(tid)}: '
                       f'{esc(meta.get("titel", ""))}"></label><button>Voeg samen</button></form>')
        elif linked:
            pass
        elif state == "geslaagd":
            folder, info = work.last_changes(project, tid)
            if info.get("changed"):
                mixed = info.get("mixed", [])
                extra = info.get("unlisted", [])
                older = info.get("earlier", [])
                out.append("<p>Nog niet vastgelegd. De laatste geslaagde run wijzigde:</p><ul>"
                           + "".join(f"<li><code>{esc(f)}</code>{' (was al gewijzigd voor de run)' if f in mixed else ''}"
                                     f"{' (uit een eerdere run van dit ticket)' if f in older else ''}"
                                     f"{' (staat niet bij de geraakte bestanden van het ticket)' if f in extra else ''}"
                                     "</li>" for f in info["changed"]) + "</ul>"
                           '<form method="post" action="/commit" onsubmit="return confirm(\'Deze bestanden '
                           'vastleggen in het project? Er wordt niets gepusht.\')">'
                           + hidden(project=project, naam=name)
                           + f'<label>Eerste regel van de commit<input name="bericht" value="{esc(tid)}: '
                           f'{esc(meta.get("titel", ""))}"></label>'
                           + ('<p><label style="font-weight:normal"><input type="checkbox" name="force">Ook de '
                              "bestanden die al gewijzigd waren voor de run (er kan ander werk in zitten)</label></p>"
                              if mixed else "")
                           + "<button>Leg vast</button></form>")
            else:
                out.append("<p>Nog niet vastgelegd, en van deze run is niet bewaard welke bestanden hij wijzigde. "
                           "Leg zelf vast met het ticket-id in de tekst, of:</p><p>"
                           + command(f"python harness/harness.py commit --project {project} {quoted} --files "
                                     "pad1,pad2") + "</p>")
        else:
            out.append("<p>Nog geen commit met dit ticket-id.</p>")
    changes = changes_html(profile, tid, state, v["commits"].get(tid))
    if changes:
        out.append("<h2>Wijzigingen</h2>" + changes)
    dirs = [d for d in (RUNS / project / tid).glob("*") if d.is_dir()]
    out.append("<h2>Runs</h2>")
    out.append(table(["Begin", "Soort", "Stand", "Gesprek", "Logmap"], [
        [esc(when(d.name[-15:])), "intake" if d.name.startswith("intake") else "run",
         esc(work.read_state(d).get("status", "")),
         f'<a href="/gesprek?project={quote(project)}&naam={quote(name)}&run={quote(d.name)}">gesprek</a>',
         runs_link(d)]
        for d in sorted(dirs, key=lambda d: d.name[-15:], reverse=True)]) if dirs else "<p>Nog geen runs.</p>")
    last = work.run_dirs(project, tid)
    if last:
        if (last[-1] / "qa.md").exists():
            out.append('<h2>Vragen en antwoorden</h2><pre class="wrap">'
                       f'{esc((last[-1] / "qa.md").read_text(encoding="utf-8"))}</pre>')
        session, own = work.read_state(last[-1]).get("session"), work.read_state(last[-1]).get("workdir")
        if session:
            out.append("<h2>Zelf met de sessie praten</h2><p>De sessie van de laatste run is in Claude Code te "
                       + (f"openen, in de werkmap van het ticket <code>{esc(str(own))}</code> (zolang die er staat)"
                          if own else f"openen, in de projectmap <code>{esc(str(v['profile']['root']))}</code>")
                       + ":</p><p>"
                       + command(f"claude --resume {session}") + "</p><p><small>Wat je daar doet, gaat buiten de "
                       "poort van de harness om.</small></p>")
    out.append("<h2>Opdrachten</h2><p>"
               + "<br>".join(command(f"python harness/harness.py {verb} --project {project} {quoted}{extra}")
                             for verb, extra in (("intake", ""), ("run", " --dry-run"), ("run", ""), ("run", " --auto"),
                                                 ("run", " --model fable"), ("run", " --next"), ("answer", ""), ("allow", ""), ("allow", " --deny"),
                                                 ("commit", ""), ("diff", " --patch"))) + "</p>")
    out.append(f'<h2>Tekst</h2><pre class="wrap">{esc(ticket["path"].read_text(encoding="utf-8"))}</pre>')
    out.append("<h2>Prompt voor de sessie</h2>")
    try:
        step = steps[0] if steps else {"model": "?", "effort": "?"}
        out.append(f"<p>Dit krijgt de eerste sessie van <code>run</code>, op {esc(step['model'])} met effort "
                   f"{esc(step['effort'])}, als vragen stellen "
                   f"{'mag' if profile['ask'] else 'niet mag (auto-modus)'}.</p>"
                   f'<pre class="wrap">'
                   f'{esc(run.build_prompt(ticket, profile, ask=bool(profile["ask"]), commit=bool(profile["auto_commit"]) and repo))}'
                   "</pre>")
    except SystemExit as exc:
        out.append(f'<p class="bad">{esc(str(exc))}</p>')
    return "".join(out)


def page_epic(project: str, eid: str) -> str | None:
    v = view(project)
    epic = next((e for e in work.epics(project) if e["id"] == eid), None)
    dirs = sorted(d for d in (RUNS / project / "_plan" / eid).glob("[0-9]*") if d.is_dir())
    if not epic and not dirs:
        return None
    procs, _ = processes()
    out = []
    wait = work.waiting(project, eid)
    if is_busy(project, eid, procs):
        out.append('<h2 class="busy">De planner is bezig</h2><p>Hij onderzoekt, of schrijft zijn verkenning of '
                   'plan, of het onderzoek voor deze epic loopt (zie de laatste uitvoer hieronder). '
                   f'<a href="/gesprek?project={quote(project)}&epic={quote(eid)}">Kijk mee in het '
                   "gesprek</a>.</p>")
    elif wait:
        out.append(planner_html(project, eid, *wait))
    elif not epic:
        out.append(f"<p>Er is nog geen plan. Stand van de planner: "
                   f"{esc(work.read_state(dirs[-1]).get('status', 'onbekend'))}.</p>")
    out.append(job_tail(project, eid))
    own = knowledge.epic_dossiers(project, eid)
    if own:
        out.append("<h2>Onderzoek voor deze epic</h2><p>Eenmalig onderzoek, bij de bijlagen van deze epic. Een "
                   "ticket dat zo\'n onderwerp als tag heeft, krijgt het dossier te lezen.</p><ul>"
                   + "".join(f"<li>{dossier_link(project, d['slug'], d['naam'], eid)}: {esc(d['afbakening'])} "
                             f"<small>({esc(d['datum'])})</small></li>" for d in own) + "</ul>")
    if epic:
        mine = sorted((x for x in v["items"] if x["epic"] == eid), key=lambda x: (x["stage"] or 10 ** 6, x["id"]))
        found = work.stages(epic, mine, v["states"])
        idle = not wait and not is_busy(project, eid, procs)
        if found:
            upcoming = work.next_stage(found)
            lines = []
            for s in found:
                count = f"{s['af']} van {len(s['tickets'])} af" if s["tickets"] else "geen tickets"
                fields = hidden(project=project, id=eid, nr=str(s["nr"]))
                if s["stand"] == work.APPROVED:
                    action = ('<form method="post" action="/keur">' + fields + hidden(terug="1")
                              + "<button>Trek goedkeuring in</button></form>")
                elif s["stand"] == work.TEST:
                    action = ('<form method="post" action="/keur" onsubmit="return confirm(\'Dit stadium '
                              'goedkeuren? Daarna komt het volgende stadium aan de beurt.\')">'
                              + fields + "<button>Keur goed na je test</button></form>")
                elif s["stand"] == work.EMPTY:
                    action = ('<form method="post" action="/keur" onsubmit="return confirm(\'Dit stadium heeft geen '
                              'tickets. Goedkeuren betekent: het is buiten de harness om gebouwd en door jou '
                              'getest.\')">' + fields + "<button>Al gebouwd en getest</button></form>")
                else:
                    action = ""
                lines.append([esc(str(s["nr"])), esc(s["titel"]) + (f"<br><small>Jij test: {esc(s['test'])}</small>"
                                                                  if s["test"] else ""),
                              stage_state(s["stand"]) + (" <small>(was goedgekeurd; er staat weer een ticket open)"
                                                         "</small>" if s["akkoord"] and s["stand"] == work.OPEN else ""),
                              count, action])
            out.append("<h2>Stadia</h2><p>Een stadium eindigt met jouw test. Tickets van een later stadium komen "
                       "pas aan de beurt als elk eerder stadium is goedgekeurd.</p>"
                       + table(["Stadium", "Titel", "Stand", "Tickets", ""], lines))
            if upcoming and idle:
                early = [s for s in found if s["nr"] < upcoming["nr"] and s["stand"] != work.APPROVED]
                out.append(f"<h3>Stadium {upcoming['nr']} laten uitwerken</h3>"
                           + ("<p class=\"note\">Nog niet goedgekeurd: "
                              + esc(", ".join(f"stadium {s['nr']} ({s['stand']})" for s in early))
                              + ". Wat jij in die test vindt, kan het plan voor dit stadium veranderen.</p>"
                              if early else "")
                           + "<p>De planner leest de code zoals die nu is en komt eerst terug met een verkenning en "
                           "vragen. Jij reageert tot je het plan wilt zien; na jouw akkoord op het plan komen de "
                           "tickets voor dit stadium (status concept).</p>"
                           '<form method="post" action="/plan" enctype="multipart/form-data" onsubmit="return '
                           'confirm(\'Dit start een sessie die het project leest. Doorgaan?\')">'
                           + hidden(project=project, epic=eid, stadium=str(upcoming["nr"]))
                           + '<label>Aanwijzing voor de planner (mag leeg): wat je in je test vond, wat anders moet'
                           '<textarea name="tekst" rows="4"></textarea></label>' + docs_input()
                           + "<label>Model van de planner"
                           + model_select(v["profile"]["models"], "", "standaard uit het profiel: "
                                          f"{v['profile']['planner']['model']} ({v['profile']['planner']['effort']})")
                           + "</label>"
                           '<p><label style="font-weight:normal"><input type="checkbox" name="onderzoek">Onderzoek voor deze epic: de '
                           "planner stelt in zijn verkenning onderwerpen voor die eerst onderzocht moeten worden; jij kiest welke. "
                           "Het dossier komt bij de bijlagen van de epic.</label></p>"
                           '<p><label style="font-weight:normal"><input type="checkbox" name="auto">Auto-modus: geen '
                           "gesprek; de planner schrijft meteen de tickets en noteert zijn aannames</label></p>"
                           f"<button>Laat stadium {upcoming['nr']} plannen</button></form>")
        rows = [[f'<a href="{ticket_url(project, x["path"].stem)}">{esc(x["id"])}</a>', esc(x["meta"].get("titel", "")),
                 esc(str(x["stage"] or "")),
                 state_html("bezig" if is_busy(project, x["id"], procs) else v["states"][x["id"]]),
                 esc(", ".join(x["after"])), order_html(v["order"].get(x["id"])), commit_html(v["commits"].get(x["id"]))]
                for x in mine]
        out.append("<h2>Tickets</h2>" + (table(["Ticket", "Titel", "Stadium", "Stand", "Na", "Volgorde", "Commit"], rows)
                                         if rows else "<p>Deze epic heeft geen tickets.</p>"))
        text = work.schedule_text(v["profile"], v["items"], v["states"], [x["id"] for x in mine], v["epics"])
        out.append(f"<h2>Volgorde en wat tegelijk kan</h2><pre>{esc(text)}</pre>")
        out.append(f'<h2>Tekst</h2><pre class="wrap">{esc(epic["path"].read_text(encoding="utf-8"))}</pre>')
    if epic:
        out.append(f'<p><a href="{ask_url(project, eid)}">Vraag over deze epic</a> <small>(komt iets aan bod, bestaat '
                   "er al een ticket voor; of laat tickets voorstellen)</small></p>")
    if dirs:
        out.append(f'<p><a href="/gesprek?project={quote(project)}&epic={quote(eid)}">Gesprek met de planner</a> · '
                   f"logs van de planner: {runs_link(dirs[-1])}</p>")
    return "".join(out)


def page_plan(values: dict, error: str = "") -> str:
    options = "".join(f'<option{" selected" if p == values.get("project") else ""}>{esc(p)}</option>'
                      for p in projects())
    return ((f'<p class="bad">{esc(error)}</p>' if error else "")
            + "<p>Een epic plannen is een gesprek met een sessie die alleen leest:</p><ol>"
            "<li><b>Verkennen.</b> De planner leest het project en je documenten, zoekt op het web waar dat helpt en "
            "komt terug met wat hij begrijpt, wat hij vond, de richting die hij voorstelt, wat hij nog mist en zijn "
            "vragen.</li>"
            "<li><b>Jouw reactie.</b> Antwoorden, extra documenten, iets dat hij verder moet uitzoeken. Hij werkt "
            "zijn verkenning bij. Zo vaak als je wilt.</li>"
            "<li><b>Conceptplan.</b> Als jij erom vraagt: epic, stadia en taken. Laat het aanpassen of keur het "
            "goed.</li>"
            "<li><b>Tickets.</b> Pas na je akkoord schrijft de harness de tickets, met status <b>concept</b>; jij "
            "leest ze na en zet ze op klaar.</li></ol>"
            '<form method="post" action="/plan" enctype="multipart/form-data" onsubmit="return confirm(\'Dit start '
            'een sessie die het project leest. Doorgaan?\')">'
            f'<label>Project<select name="project">{options}</select></label>'
            '<label>Wat moet er gebouwd worden<textarea name="tekst" rows="10" required>'
            f'{esc(values.get("tekst", ""))}</textarea></label>'
            + docs_input() +
            "<label>Model van de planner"
            + model_select(all_models(), values.get("model", ""), "standaard uit het profiel (planner)") + "</label>"
            '<p><label style="font-weight:normal"><input type="checkbox" name="onderzoek">Onderzoek voor deze epic: de '
            "planner stelt in zijn verkenning onderwerpen voor die eerst onderzocht moeten worden; jij kiest welke. "
            "Het dossier komt bij de bijlagen van de epic.</label></p>"
            '<p><label style="font-weight:normal"><input type="checkbox" name="auto">Auto-modus: geen gesprek; de '
            "planner schrijft meteen de tickets en noteert zijn aannames</label></p>"
            "<button>Begin met verkennen</button></form>")


# Het voorbeeld in het veld voor paden van documenten, zoals dit systeem paden schrijft.
DOC_EXAMPLE = "C:\\pad\\naar\\ontwerp.pdf" if sys.platform == "win32" else "~/documenten/ontwerp.pdf"


def typed_path(line: str) -> str:
    """Een pad of link zoals de eigenaar het typte, zonder aanhalingstekens; ~ is de gebruikersmap."""
    item = line.strip().strip('"')
    return os.path.expanduser(item) if item == "~" or item.startswith(("~/", "~\\")) else item


def docs_input(label: str = "Documenten voor de planner (mag leeg)") -> str:
    """Velden om documenten mee te geven: bestanden uploaden, of paden en links (één per regel)."""
    return (f'<label>{esc(label)}<input type="file" name="documenten" multiple></label>'
            '<label>Paden van bestanden op deze computer, of links (één per regel, mag leeg)'
            f'<textarea name="bronnen" rows="2" placeholder="{esc(DOC_EXAMPLE)}&#10;https://..."></textarea>'
            "</label>")


def collect_docs(project: str, form: dict) -> tuple[list[str], list[str], str]:
    """De documenten uit een formulier: (paden voor --doc, links, foutmelding). Geüploade bestanden komen eerst in
    een map van de pagina; de planner kopieert ze naar de bijlagen van de epic."""
    paths, links = [], []
    files = form.get("_files") or []
    if files:
        folder = RUNS / project / "_plan" / "_vragen" / f"{stamp()}-{os.urandom(2).hex()}"
        folder.mkdir(parents=True, exist_ok=True)
        for name, data in files:
            target = folder / planner.safe_name(name)
            count = 2
            while target.exists():
                target = folder / f"{Path(planner.safe_name(name)).stem}-{count}{Path(planner.safe_name(name)).suffix}"
                count += 1
            target.write_bytes(data)
            paths.append(str(target))
    for line in form.get("bronnen", "").splitlines():
        item = typed_path(line)
        if not item:
            continue
        if re.match(r"https?://", item, re.I):
            links.append(item)
        elif Path(item).is_file():
            paths.append(item)
        elif Path(item).is_dir():
            return [], [], f"{item} is een map; geef de bestanden zelf."
        else:
            return [], [], f"Niet gevonden: {item}"
    return paths, links, ""


def with_links(text: str, links: list[str]) -> str:
    return (text.strip() + ("\n\nLinks van de eigenaar:\n" + "\n".join(f"- {u}" for u in links) if links else "")).strip()


def briefing_html(briefing: dict, questions: list[str]) -> str:
    """De verkenning van de planner: begrip, bevindingen, richting, wat ontbreekt, vragen."""
    b = briefing if isinstance(briefing, dict) else {}
    items = lambda xs: "<ul>" + "".join(f"<li>{rich(str(x))}</li>" for x in xs if str(x).strip()) + "</ul>"
    out = []
    if str(b.get("begrip") or "").strip():
        out.append("<h3>Wat de planner begrijpt</h3>" + rich(str(b["begrip"])))
    if b.get("bevindingen"):
        out.append("<h3>Wat hij vond</h3>" + items(b["bevindingen"]))
    if str(b.get("richting") or "").strip():
        out.append("<h3>Voorgestelde richting</h3>" + rich(str(b["richting"])))
    if b.get("ontbreekt"):
        out.append("<h3>Wat nog zou helpen</h3>" + items(b["ontbreekt"]))
    if questions:
        out.append("<h3>Vragen aan jou</h3><ol>" + "".join(f"<li>{rich(str(q))}</li>" for q in questions) + "</ol>")
    return "".join(out) or "<p>(De planner gaf geen verkenning terug.)</p>"


def plan_html(plan: dict) -> str:
    """Een conceptplan: epic, stadia en taken, met per taak de details om open te klappen."""
    epic = plan.get("epic") or {}
    lines = lambda xs: "<ul>" + "".join(f"<li>{rich(str(x))}</li>" for x in xs or [] if str(x).strip()) + "</ul>"
    out = [f"<h3>{esc(' '.join(str(epic.get('titel', '')).split()) or '(geen titel)')}</h3>"]
    for title, key in (("Doel", "doel"), ("Aanpak", "aanpak")):
        if str(epic.get(key) or "").strip():
            out.append(f"<p><b>{title}</b></p>" + rich(str(epic[key])))
    stadia = [s for s in epic.get("stadia") or [] if isinstance(s, dict)]
    if stadia:
        out.append("<p><b>Stadia</b></p>" + table(["Stadium", "Titel", "Jij test"], [
            [esc(str(s.get("nr", ""))), esc(str(s.get("titel", ""))), esc(str(s.get("test", "")))]
            for s in sorted(stadia, key=lambda s: s.get("nr") if isinstance(s.get("nr"), int) else 0)]))
    tasks = plan.get("tasks") or []
    out.append(f"<p><b>Taken ({len(tasks)})</b></p>")
    for number, task in enumerate(tasks, start=1):
        bits = [f"stadium {task['stadium']}" if isinstance(task.get("stadium"), int) else "",
                str(task.get("soort", "")), str(task.get("omvang", "")),
                "na " + ", ".join(str(n) for n in task.get("na") or []) if task.get("na") else ""]
        body = [rich(str(task.get("doel", "")))]
        for title, key in (("Acceptatie", "acceptatie"), ("Bestanden", "bestanden"), ("Buiten scope", "buiten_scope"),
                           ("Open vragen", "open_vragen")):
            if task.get(key):
                body.append(f"<small>{title}</small>" + (lines(f"`{p}`" for p in task[key]) if key == "bestanden"
                                                          else lines(task[key])))
        out.append(f'<details class="taak"><summary><b>{number}. {esc(str(task.get("titel", "")))}</b> '
                   f'<small>{esc(" · ".join(b for b in bits if b))}</small></summary>{"".join(body)}</details>')
    if epic.get("aannames"):
        out.append("<p><b>Aannames</b></p>" + lines(epic["aannames"]))
    return "".join(out)


def topics_form(project: str, eid: str, state: dict) -> str:
    """De onderwerpen die de planner voorstelt om eerst te onderzoeken, met een vinkje per onderwerp."""
    topics = state.get("onderzoek") or []
    if not topics:
        return ""
    rows = []
    for number, tag in enumerate(topics, start=1):
        detail = esc(tag.get("afbakening", ""))
        if tag.get("waarom"):
            detail += f"<br><small>Waarom: {esc(tag['waarom'])}</small>"
        if tag.get("vragen"):
            detail += "<small><ul>" + "".join(f"<li>{esc(q)}</li>" for q in tag["vragen"]) + "</ul></small>"
        rows.append([f'<label style="margin:0"><input type="checkbox" name="onderwerp{number}" checked>{number}. '
                     f'{esc(tag["naam"])}</label>', detail])
    conf = research.settings(load_profile(project))
    return ('<form method="post" action="/antwoord">' + hidden(project=project, doel=eid)
            + "<h3>Voorstel voor onderzoek bij deze epic</h3>"
            + table(["Onderwerp", "Afbakening, waarom en de vragen voor het onderzoek"], rows)
            + '<p><button name="doe" value="onderzoek" onclick="return confirm(\'De aangevinkte onderwerpen laten '
            'onderzoeken? Elke sessie kost tokens.\')">Onderzoek de aangevinkte onderwerpen</button></p>'
            f"<p><small>Eén sessie per onderwerp ({esc(conf['model'])}, effort {esc(conf['effort'])}), elk met een "
            f"plafond van ${conf['budget_usd']:g}. Het dossier komt bij de bijlagen van deze epic; daarna leest de "
            "planner het en werkt hij zijn verkenning bij.</small></p></form>")


def planner_html(project: str, eid: str, outdir: Path, state: dict) -> str:
    """Wat de planner van een epic teruggaf en hoe jij reageert: op de verkenning, of op het conceptplan."""
    files = planner.doc_files(project, eid)
    docs = (f"<p><small>Documenten bij deze epic (in <code>{esc(planner.docs_dir(project, eid).relative_to(HOME).as_posix())}"
            "</code>): " + ", ".join(f"<code>{esc(p.name)}</code>" for p in files) + "</small></p>" if files else "")
    cost = f"<p><small>Kosten van de planner tot nu toe: ${float(state.get('total') or 0):.2f}</small></p>"
    fields = hidden(project=project, doel=eid)
    if state.get("fase") == planner.CONCEPT:
        try:
            concept = json.loads((outdir / "plan.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            concept = {}
        return (f'<h2 class="busy">Conceptplan: wacht op jou (ronde {esc(str(state.get("asks", 1)))})</h2>'
                "<p>Er zijn nog geen tickets. Laat het plan aanpassen, of keur het goed: dan schrijft de harness de "
                "epic en de tickets (status concept).</p>"
                f'<div class="plan">{plan_html(concept)}</div>{docs}{cost}'
                f'<form method="post" action="/antwoord" enctype="multipart/form-data">{fields}'
                '<label>Wat moet er anders (voor "Laat aanpassen")<textarea name="tekst" rows="5"></textarea></label>'
                + docs_input("Extra documenten (mag leeg)") +
                '<p><button name="doe" value="aanpassen">Laat aanpassen</button> '
                '<button name="doe" value="akkoord" onclick="return confirm(\'Het plan goedkeuren? De harness '
                'schrijft dan de epic en de tickets.\')">Akkoord: schrijf de tickets</button></p></form>')
    questions = [str(q) for q in state.get("questions") or []]
    return (f'<h2 class="busy">Verkenning van de planner: wacht op jou (ronde {esc(str(state.get("asks", 1)))})</h2>'
            f'<div class="plan">{briefing_html(state.get("briefing") or {}, questions)}</div>'
            + topics_form(project, eid, state) + f"{docs}{cost}"
            f'<form method="post" action="/antwoord" enctype="multipart/form-data">{fields}'
            "<label>Je reactie: antwoorden op de vragen, wat hij verder moet uitzoeken, wat je bedoelde"
            '<textarea name="tekst" rows="8"></textarea></label>'
            + docs_input("Extra documenten (mag leeg)") +
            '<p><button name="doe" value="verder">Stuur en laat verder verkennen</button> '
            '<button name="doe" value="plan">Schrijf nu het plan</button></p>'
            "<p><small>Bij <i>Schrijf nu het plan</i> gaat wat je hierboven schreef mee als laatste aanwijzing. Je "
            "krijgt het plan eerst als concept te zien; tickets komen pas na je akkoord.</small></p></form>")


def do_start(form: dict) -> tuple[str, str]:
    project, ticket = form.get("project", ""), find_ticket(form.get("project", ""), form.get("naam", ""))
    if not ticket:
        return "Dit ticket bestaat niet.", ""
    if ticket_problems(ticket):
        return "Dit ticket is nog niet klaar om uit te voeren.", ""
    if work.waiting(project, ticket["id"]):
        return "Dit ticket wacht op een antwoord; beantwoord eerst de vragen.", ""
    if work.waiting_permission(project, ticket["id"]):
        return "Dit ticket wacht op je toestemming voor een beschermd bestand; kies eerst Sta toe of Weiger.", ""
    profile = load_profile(project)
    early = work.blocked(profile, ticket)
    if early:
        return f"Dit ticket is nog niet aan de beurt: {'; '.join(early)}.", ""
    beside = work.clash(profile, ticket) if work.separate(profile) else []
    if beside:
        return f"Dit ticket kan nu niet naast het andere werk starten: {'; '.join(beside)}.", ""
    rel = ticket["path"].relative_to(HOME).as_posix()
    error, _ = start_job(project, f"run-{ticket['id']}",
                         ["run", "--project", project, rel, "--auto" if form.get("auto") else "--ask",
                          "--commit" if form.get("vastleggen") else "--no-commit",
                          "--next" if form.get("volgende") else "--no-next"])
    return error, ticket_url(project, ticket["path"].stem)


def do_permission(form: dict) -> tuple[str, str]:
    """Het besluit over een beschermd bestand dat de sessie wil wijzigen: toestaan (de aangevinkte paden) of weigeren.
    De opdracht allow doet de rest: de paden in mag_wijzigen zetten en dezelfde sessie laten verdergaan."""
    project, ticket = form.get("project", ""), find_ticket(form.get("project", ""), form.get("naam", ""))
    if not ticket:
        return "Dit ticket bestaat niet.", ""
    wait = work.waiting_permission(project, ticket["id"])
    if not wait:
        return f"{ticket['id']} wacht niet (meer) op toestemming.", ""
    where, perms = ticket_url(project, ticket["path"].stem), wait[1]["permissions"]
    if form.get("doe") not in ("toe", "weiger"):
        return "Kies Sta toe en ga verder, of Weiger.", ""
    # De bestanden komen uit de stand van de run, niet uit het formulier: alleen welke zijn aangevinkt telt.
    chosen = [p["file"] for i, p in enumerate(perms) if form.get(f"pad{i}")] if form.get("doe") == "toe" else []
    if form.get("doe") == "toe" and not chosen:
        return "Je vinkte geen enkel bestand aan. Kies Weiger als niets mag.", ""
    args = ["allow", "--project", project, ticket["path"].relative_to(HOME).as_posix()]
    if not chosen:
        args.append("--deny")
    elif len(chosen) < len(perms):
        for f in chosen:
            args += ["--only", f]
    text = form.get("tekst", "").strip()
    if text:
        file = wait[0] / f"toestemming_{wait[1].get('perms', 1)}.txt"
        file.write_text(text, encoding="utf-8")
        args += ["--file", str(file)]
    error, _ = start_job(project, f"allow-{ticket['id']}", args)
    return error, where


def do_model(form: dict) -> tuple[str, str]:
    """Zet het model van een ticket in de kop ('model:'); leeg = de standaard van het profiel."""
    project, ticket = form.get("project", ""), find_ticket(form.get("project", ""), form.get("naam", ""))
    model = form.get("model", "").strip()
    if not ticket:
        return "Dit ticket bestaat niet.", ""
    if model and not MODEL_OK.fullmatch(model):
        return "Dit is geen naam van een model.", ""
    procs, _ = processes(fresh=True)
    if is_busy(project, ticket["id"], procs):
        return "Dit ticket wordt nu uitgevoerd; het model van een lopende run verandert niet meer.", ""
    work.set_header(ticket["path"], "model", model)
    return "", ticket_url(project, ticket["path"].stem)


def do_intake(form: dict) -> tuple[str, str]:
    project, ticket = form.get("project", ""), find_ticket(form.get("project", ""), form.get("naam", ""))
    if not ticket:
        return "Dit ticket bestaat niet.", ""
    if work.intake_running(project, ticket["id"]):
        return "De intake van dit ticket loopt al.", ""
    if not ticket["sections"].get("doel") or not ticket["sections"].get("acceptatie"):
        return "Vul eerst het doel en de acceptatie in; de intake leest wat het ticket moet worden.", ""
    # Eén weg voor elke intake: het ticket wacht erop ('intake: nodig') en de intakes op de achtergrond nemen het op.
    # Na een eerdere ronde gaat dezelfde sessie verder.
    work.set_header(ticket["path"], "intake", INTAKE_DUE)
    said = run.start_intakes(load_profile(project))
    if said and not said.startswith("loopt al"):
        return f"De intake {said}.", ""
    return "", ticket_url(project, ticket["path"].stem)


def do_answer(form: dict) -> tuple[str, str]:
    project, goal, text = form.get("project", ""), form.get("doel", ""), form.get("tekst", "").strip()
    if project in projects() and re.fullmatch(r"E-\d+", goal):
        return answer_planner(project, goal, form)
    if project not in projects() or not text:
        return "Vul een antwoord in.", ""
    ticket = find_ticket(project, goal)
    if not ticket:
        return "Dit ticket bestaat niet.", ""
    ident, target = ticket["id"], ticket["path"].relative_to(HOME).as_posix()
    where = ticket_url(project, ticket["path"].stem)
    wait = work.waiting(project, ident)
    if not wait:
        return (f"{ident} wacht niet (meer) op een antwoord."
                + (" Het wacht op toestemming voor een beschermd bestand: kies Sta toe of Weiger."
                   if work.waiting_permission(project, ident) else "")), ""
    file = wait[0] / f"answer_{wait[1].get('asks', 1)}.txt"
    file.write_text(text, encoding="utf-8")
    error, _ = start_job(project, f"answer-{ident}", ["answer", "--project", project, target, "--file", str(file)])
    return error, where


def answer_planner(project: str, eid: str, form: dict) -> tuple[str, str]:
    """Jouw reactie aan de planner van een epic: verder verkennen, het plan laten schrijven, het conceptplan laten
    aanpassen of goedkeuren ('doe'). Zonder 'doe' (het gespreksvak) is het een gewone reactie."""
    where = f"/epic?project={quote(project)}&id={quote(eid)}"
    wait = work.waiting(project, eid)
    if not wait:
        return f"De planner van {eid} wacht niet (meer) op jou.", ""
    outdir, state = wait
    concept = state.get("fase") == planner.CONCEPT
    action = form.get("doe", "")
    if action == "akkoord":
        if not concept:
            return "Er is nog geen conceptplan om goed te keuren.", ""
        error, _ = start_job(project, f"answer-{eid}", ["answer", "--project", project, eid, "--accept"])
        return error, where
    if action == "onderzoek":
        topics = state.get("onderzoek") or []
        picked = [str(n) for n in range(1, len(topics) + 1) if form.get(f"onderwerp{n}")]
        if concept or not picked:
            return ("Er is al een conceptplan; onderzoek start vanuit de verkenning." if concept
                    else "Vink minstens één onderwerp aan."), ""
        error, _ = start_job(project, f"answer-{eid}", ["answer", "--project", project, eid, "--research"]
                             + (["--only", ",".join(picked)] if len(picked) < len(topics) else []))
        return error, where
    paths, links, error = collect_docs(project, form)
    if error:
        return error, ""
    text = with_links(form.get("tekst", ""), links)
    wants_plan = action == "plan" and not concept
    if not text and not paths and not wants_plan:
        return ("Schrijf wat er anders moet, of voeg een document toe." if concept
                else "Schrijf een reactie of voeg een document toe."), ""
    args = ["answer", "--project", project, eid] + (["--plan"] if wants_plan else [])
    if text:
        file = outdir / f"answer_{state.get('asks', 1)}.txt"
        file.write_text(text, encoding="utf-8")
        args += ["--file", str(file)]
    for path in paths:
        args += ["--doc", path]
    error, _ = start_job(project, f"answer-{eid}", args)
    return error, where


def do_plan(form: dict) -> tuple[str, str]:
    """Een nieuwe epic laten plannen, of (met 'epic') het volgende stadium van een bestaande."""
    project, text, eid = form.get("project", ""), form.get("tekst", "").strip(), form.get("epic", "")
    if project not in projects():
        return "Onbekend project.", ""
    if eid and not (re.fullmatch(r"E-\d+", eid) and re.fullmatch(r"\d{1,4}", form.get("stadium", ""))
                    and any(e["id"] == eid for e in work.epics(project))):
        return "Deze epic of dit stadium bestaat niet.", ""
    if not text and not eid:
        return "Beschrijf wat er gebouwd moet worden.", ""
    model = form.get("model", "").strip()
    if model and not MODEL_OK.fullmatch(model):
        return "Dit is geen naam van een model.", ""
    paths, links, error = collect_docs(project, form)
    if error:
        return error, ""
    folder = RUNS / project / "_plan" / "_vragen"
    folder.mkdir(parents=True, exist_ok=True)
    file = folder / f"{stamp()}.md"
    file.write_text(with_links(text, links), encoding="utf-8")
    extra = ["--epic", eid, "--stage", form["stadium"]] if eid else []
    error, _ = start_job(project, f"plan-{eid}" if eid else "plan",
                         ["plan", "--project", project, "--file", str(file), *extra]
                         + [x for path in paths for x in ("--doc", path)]
                         + (["--model", model] if model else []) + (["--auto"] if form.get("auto") else [])
                         + (["--research"] if form.get("onderzoek") else []))
    return error, f"/epic?project={quote(project)}&id={quote(eid)}" if eid else "/"


# --- onderzoek per tag -----------------------------------------------------------------------------------------

RESEARCH_CLASS = {research.DONE: "ok", research.FAILED: "bad", research.BUSY: "busy", research.CHECK: "busy",
                  research.WAIT: "muted"}


def research_url(project: str) -> str:
    return f"/onderzoek?project={quote(project)}"


def research_state(project: str, procs: list[dict]) -> tuple[str, Path | None, dict]:
    """Waar het onderzoek van een project staat ('' = er is er geen), met de logmap en de stand. Een opdracht die
    net gestart is en nog geen stand heeft geschreven, telt als 'loopt'. De proceslijst loopt een paar tellen
    achter en noemt een opdracht die net klaar is nog even; daarom telt alleen een proces dat nu nog leeft."""
    found = research.current(project)
    where = research.situation(found[1]) if found else ""
    live = {str(p["pid"]) for p in procs if p["project"] == project and p["command"] == "research"
            and work.alive(p["pid"])}
    # Een onderzoek met 'daarna: opzet' start de opzet in zijn eigen proces: is het onderzoek zelf klaar, dan is
    # dat proces de opzet, niet het onderzoek.
    if live and not (where == "klaar" and found and str(found[1].get("pid")) in live):
        where = "loopt"
    return where, (found[0] if found else None), (found[1] if found else {})


def research_line(project: str, procs: list[dict]) -> str:
    """Eén regel op het overzicht: hoeveel dossiers er zijn en of het onderzoek op de eigenaar wacht."""
    data = research.read_tags(project)
    where, _, state = research_state(project, procs)
    parts = [f"{len(data['tags'])} dossiers" if data["tags"] else "nog geen dossiers"]
    if data["fundament"]:
        parts.append(f"fundament van {esc(str(data['fundament'].get('datum', '')))}")
    note = {"vraag": '<span class="busy">verkenning: wacht op jou</span>',
            "loopt": '<span class="busy">bezig</span>',
            "onderbroken": '<span class="bad">niet af: ga verder of sluit af</span>'}.get(where)
    if note:
        parts.append(note)
    opzet = setup_note(project, procs)
    if opzet:
        parts.append(opzet)
    return (f'<p>{" · ".join(parts)} · <a href="{research_url(project)}">Onderzoek</a> · '
            f'<a href="{setup_url(project)}">Opzet</a></p>')


def md_html(project: str, text: str) -> str:
    """Een dossier, het fundament of de index (Markdown uit research.py) als HTML: koppen, lijsten, een tabel,
    links, vet en code. De kop tussen --- en --- wordt één regel kleine tekst."""
    def inline(part: str) -> str:
        part = esc(part)
        part = re.sub(r"`([^`\n]+)`", r"<code>\1</code>", part)
        part = re.sub(r"\*\*([^*\n]+)\*\*", r"<b>\1</b>", part)
        part = re.sub(r"\[([^\]\n]+)\]\((https?://[^\s()]+)\)", r'<a href="\2" rel="noreferrer">\1</a>', part)
        return re.sub(r"\[([^\]\n]+)\]\(([a-z0-9-]+)\.md\)",
                      lambda m: f'<a href="/kennis?project={quote(project)}&naam={m.group(2)}">{m.group(1)}</a>', part)

    out, kind, rows = [], "", []

    def close() -> None:
        nonlocal kind, rows
        if kind in ("ul", "ol"):
            out.append(f"<{kind}>" + "".join(f"<li>{x}</li>" for x in rows) + f"</{kind}>")
        elif kind == "table" and rows:
            out.append(table([], rows[1:]).replace("<tr></tr>", "<tr>" + "".join(f"<th>{c}</th>" for c in rows[0])
                                                    + "</tr>", 1))
        kind, rows = "", []

    lines = text.splitlines()
    if lines and lines[0].strip() == "---" and "---" in [x.strip() for x in lines[1:]]:
        end = [x.strip() for x in lines[1:]].index("---") + 1
        out.append("<p><small>" + " · ".join(esc(x.strip()) for x in lines[1:end] if x.strip()) + "</small></p>")
        lines = lines[end + 1:]
    for line in lines:
        item = re.match(r"^\s*(?:(-)|(\d+)\.)\s+(.*)$", line)
        head = re.match(r"^(#{1,4})\s+(.*)$", line)
        if line.startswith("|"):
            cells = [inline(c.strip()) for c in line.strip().strip("|").split("|")]
            if kind != "table":
                close()
                kind = "table"
            if not all(re.fullmatch(r":?-{2,}:?", c) for c in cells):
                rows.append(cells)
        elif item:
            want = "ul" if item.group(1) else "ol"
            if kind != want:
                close()
                kind = want
            rows.append(inline(item.group(3)))
        elif head:
            close()
            level = len(head.group(1))
            if level > 1:                                  # de titel (#) staat al boven de pagina
                out.append(f"<h{level}>{inline(head.group(2))}</h{level}>")
        elif not line.strip():
            close()
        else:
            close()
            out.append(f"<p>{inline(line.strip())}</p>")
    close()
    return "".join(out)


def knowledge_html(project: str) -> str:
    """De dossiers van een project, met het fundament erboven."""
    data = research.read_tags(project)
    if not data["tags"]:
        return "<p>Dit project heeft nog geen dossiers.</p>"
    link = lambda name, text: f'<a href="/kennis?project={quote(project)}&naam={quote(name)}">{esc(text)}</a>'
    base = data["fundament"]
    rows = [[link(t["slug"], t["naam"]), esc(t.get("afbakening", "")), esc(t.get("diepte", "")),
             esc(t.get("gecontroleerd", "")), esc(f"{t.get('regels', '')} regels, {t.get('bronnen', '')} bronnen, "
                                                  f"{t.get('met_bron', '')} van {t.get('punten', '')} punten met bron"),
             esc(t.get("datum", ""))] for t in data["tags"]]
    folder = research.knowledge_dir(project)
    return ((f"<p><b>{link('fundament', 'Fundament')}</b>: wat de dossiers samen betekenen en welke beslissingen bij "
             f"jou liggen. Bijgewerkt op {esc(str(base.get('datum', '')))} uit {esc(str(base.get('dossiers', '')))} "
             "dossiers.</p>" if base else "<p>Er is nog geen fundament.</p>")
            + table(["Tag", "Afbakening", "Diepte", "Gecontroleerd", "Inhoud", "Datum"], rows)
            + f"<p><small>De bestanden staan in <code>{esc(str(folder))}</code>; "
            f"{link('index', 'index.md')} is dezelfde lijst als document.</small></p>")


def page_knowledge(project: str, name: str, epic: str = "") -> tuple[str, str] | None:
    """Eén document uit kennis/<project>/: een dossier, het fundament of de index; met 'epic' een dossier dat voor
    die epic is geschreven. De naam uit het verzoek wordt alleen vergeleken met wat er is, nooit als pad gebruikt."""
    if epic:
        doc = next((d for d in knowledge.epic_dossiers(project, epic) if d["slug"] == name), None) \
            if re.fullmatch(r"E-\d+", epic) else None
        try:
            return doc and (f"{doc['naam']} ({epic})",
                            f'<p><a href="/epic?project={quote(project)}&id={quote(epic)}">Terug naar de epic</a>'
                            "</p>" + md_html(project, doc["path"].read_text(encoding="utf-8")))
        except OSError:
            return None
    data = research.read_tags(project)
    known = {t["slug"]: (t["bestand"], t["naam"]) for t in data["tags"]}
    known.update(fundament=("fundament.md", "Fundament"), index=("index.md", "Kennis"))
    if name not in known:
        return None
    file, title = known[name]
    try:
        text = (research.knowledge_dir(project) / file).read_text(encoding="utf-8")
    except OSError:
        return None
    return (f"{title} ({project})", f'<p><a href="{research_url(project)}">Terug naar het onderzoek</a></p>'
            + md_html(project, text))


def tags_form(project: str, state: dict) -> str:
    """De voorgestelde tags met een vinkje per tag, en de knoppen: bijwerken, starten of stoppen."""
    tags = state.get("tags") or []
    depth = state.get("diepte") or research.DEEP
    rows = []
    for number, tag in enumerate(tags, start=1):
        detail = rich_inline(tag.get("afbakening", ""))
        if tag.get("waarom"):
            detail += f"<br><small>Waarom: {esc(tag['waarom'])}</small>"
        if tag.get("vragen"):
            detail += "<small><ul>" + "".join(f"<li>{esc(q)}</li>" for q in tag["vragen"]) + "</ul></small>"
        rows.append([f'<label style="margin:0"><input type="checkbox" name="tag{number}" checked>{number}. '
                     f'{esc(tag["naam"])}</label>', detail])
    cost = research.cost_text(load_profile(project), len(tags), depth)
    exit_hint = ""
    if rows:
        exit_hint = ('<p class="uitgang">' + (
            "Je hoeft niet alle vragen te beantwoorden. Beantwoord wat voor jou telt en stuur het; zijn de tags "
            "goed, druk dan op <b>Start het onderzoek naar de aangevinkte tags</b>. Daarmee stopt de vragenronde; "
            "de tags blijven zoals ze nu staan." if state.get("questions") else
            "De sessie heeft geen vragen meer: de tags zijn klaar. Druk op <b>Start het onderzoek naar de "
            "aangevinkte tags</b> om de vragenronde te beëindigen en het onderzoek te beginnen.") + "</p>")
    return ('<form method="post" action="/onderzoek" enctype="multipart/form-data">' + hidden(project=project)
            + "<h3>Voorgestelde tags</h3>"
            + (table(["Tag", "Afbakening, waarom en de vragen voor het onderzoek"], rows) if rows else
               "<p>De sessie stelde nog geen tags voor. Beantwoord eerst haar vragen.</p>")
            + "<label>Je reactie: antwoorden op de vragen, tags die erbij of eraf moeten, een andere afbakening"
            '<textarea name="tekst" rows="7"></textarea></label>' + docs_input("Extra documenten (mag leeg)")
            + exit_hint + '<p><button name="doe" value="verder">Stuur en laat de tags bijwerken</button> '
            + ('<button name="doe" value="start" class="go" onclick="return confirm(\'Het onderzoek starten naar de aangevinkte '
               'tags? Elke sessie kost tokens.\')">Start het onderzoek naar de aangevinkte tags</button> ' if rows
               else "")
            + '<button name="doe" value="stop" onclick="return confirm(\'Dit gesprek afsluiten zonder onderzoek?\')">'
            "Stop zonder onderzoek</button></p>"
            f"<p><small>Bij starten voor alle tags: {esc(cost)} Wat je in het vak schreef gaat bij starten niet mee; "
            "stuur het eerst.</small></p></form>")


def progress_html(state: dict) -> str:
    chosen = state.get("gekozen") or []
    if not chosen:
        return ""
    stands, failed = state.get("voortgang") or {}, state.get("mislukt") or {}
    rows = [[esc(t["naam"]),
             f'<span class="{RESEARCH_CLASS.get(stands.get(t["slug"], ""), "")}">{esc(stands.get(t["slug"], ""))}</span>',
             esc(failed.get(t["slug"], ""))] for t in chosen]
    wait = ""
    if state.get("limit_until"):
        until = datetime.datetime.fromtimestamp(int(state["limit_until"]))
        when = until.strftime("%H:%M" if until - datetime.datetime.now() < datetime.timedelta(hours=20) else "%d-%m %H:%M")
        wait = (f'<p class="uitgang">De gebruikslimiet van je abonnement is bereikt. Het onderzoek wacht tot {when} '
                "en gaat dan vanzelf verder met wat nog niet af is. Wat af is, blijft staan.</p>")
    return wait + table(["Tag", "Stand", "Reden"], rows)


def research_start_form(project: str, profile: dict) -> str:
    conf = research.settings(profile)
    return ('<form method="post" action="/onderzoek" enctype="multipart/form-data" onsubmit="return confirm(\'Dit '
            'start een sessie die het project leest. Doorgaan?\')">' + hidden(project=project, doe="begin")
            + '<label>Wat is het project en wat wil je ermee (of: welk onderwerp moet erbij of opnieuw)'
            f'<textarea name="tekst" rows="8" required>{esc(str(profile.get("description") or ""))}</textarea></label>'
            '<label>Diepte<select name="diepte">'
            f'<option value="{research.DEEP}">diep: meer bronnen, en een tweede sessie controleert de punten tegen '
            "hun bronnen (twee sessies per tag)</option>"
            f'<option value="{research.LIGHT}">beknopt: één sessie per tag, geen controle</option></select></label>'
            + docs_input("Documenten voor het onderzoek (mag leeg)")
            + "<label>Model" + model_select(profile["models"], "", f"standaard uit het profiel: {conf['model']} "
                                            f"({conf['effort']})") + "</label>"
            + ("" if bootstrap.blocker(profile) else
               '<p><label style="font-weight:normal"><input type="checkbox" name="opzet">Daarna de opzet: als het '
               "onderzoek met het fundament klaar is, stelt een sessie vanzelf CLAUDE.md, de poort en de eerste epics "
               "voor (zie <i>Opzet</i>). Er wordt niets geschreven voordat jij dat goedkeurt.</label></p>")
            + "<button>Begin met verkennen</button></form>"
            "<p><small>Eerst komt er een verkenning met vragen en een voorstel voor de tags. Het onderzoek zelf start "
            f"pas na jouw akkoord, met hoogstens {esc(str(conf['max_tags']))} tags en een plafond van "
            f"${conf['budget_usd']:g} per sessie.</small></p>")


# --- instellingen: labels en starttrede -------------------------------------------------------------------------

LABEL_OK = re.compile(r"[a-z0-9][a-z0-9 _\-]*")


def profile_raw(project: str) -> str:
    return (HOME / "projects" / f"{project}.json").read_bytes().decode("utf-8")


def text_version(text: str) -> str:
    import hashlib
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def replace_route(text: str, rules: list[dict]) -> str:
    """Het profiel met een nieuwe lijst 'route'. Alleen dat blok verandert; de opmaak van de rest blijft staan."""
    block = ("[\n" + ",\n".join("    " + json.dumps(r, ensure_ascii=False) for r in rules) + "\n  ]") if rules else "[]"
    decoder = json.JSONDecoder()
    found = re.search(r'(?m)^  "route"[ \t]*:[ \t]*', text)
    if found:
        _, end = decoder.raw_decode(text, found.end())
        new = text[:found.end()] + block + text[end:]
    else:
        found = re.search(r'(?m)^  "ladder"[ \t]*:[ \t]*', text)
        if found:
            _, end = decoder.raw_decode(text, found.end())
            new = text[:end] + ',\n  "route": ' + block + text[end:]
        else:
            at = text.rstrip().rfind("}")
            head = text[:at].rstrip()
            new = head + ("" if head.endswith("{") else ",") + '\n  "route": ' + block + "\n" + text[at:]
    before, after = json.loads(text), json.loads(new)
    before.pop("route", None)
    if after.pop("route") != rules or after != before:
        raise ValueError("het route-blok is niet veilig te vervangen")
    return new


def page_settings_pick() -> str:
    return ("<p>Kies een project:</p><ul>"
            + "".join(f'<li><a href="/instellingen?project={quote(p)}">{esc(p)}</a></li>' for p in projects())
            + "</ul>")


def page_settings(project: str, error: str = "", saved: bool = False) -> str:
    """De ladder van het project en de regels die labels aan een starttrede koppelen, om te wijzigen."""
    profile = load_profile(project)
    ladder = profile["ladder"]
    rules = [r for r in profile.get("route") or [] if isinstance(r, dict)]

    def step(nr: int) -> str:
        s = ladder[nr]
        return f"{nr}: {s.get('model', '')} {s.get('effort', '')}".strip()

    def start_select(i: int, picked: int) -> str:
        return (f'<select name="start_{i}">'
                + "".join(f'<option value="{n}"{" selected" if n == picked else ""}>{esc(step(n))}</option>'
                          for n in range(len(ladder))) + "</select>")

    rows = [[f'<input name="labels_{i}" value="{esc(", ".join(str(l) for l in r.get("labels") or []))}">',
             start_select(i, int(r.get("start", 0))),
             f'<label class="vinkje"><input type="checkbox" name="weg_{i}"> weg</label>']
            for i, r in enumerate(rules)]
    n = len(rules)
    rows.append([f'<input name="labels_{n}" placeholder="nieuw label, bijv. ui">',
                 start_select(n, min(1, len(ladder) - 1)), ""])
    return ((f'<p class="bad">{esc(error)}</p>' if error else "")
            + ('<p class="ok">Opgeslagen. Het geldt voor runs die vanaf nu starten.</p>' if saved else "")
            + "<h2>Modelladder</h2>"
            + table(["Trede", "Model", "Effort"], [[str(i), esc(str(s.get("model", ""))), esc(str(s.get("effort", "")))]
                                                   for i, s in enumerate(ladder)])
            + "<p><small>Een ticket begint op trede 0. Lukt het daar niet, dan gaat de run verder op de volgende.</small></p>"
            + "<h2>Labels</h2>"
            + "<p><small>Een ticket met een van deze labels begint op de gekozen trede; bij meer labels telt de hoogste. "
              "Meer labels in één regel: door komma's gescheiden.</small></p>"
            + '<form method="post" action="/instellingen">'
            + hidden(project=project, versie=text_version(profile_raw(project)), regels=str(n + 1))
            + table(["Labels", "Begint op trede", ""], rows)
            + "<style>td input, td select { width: 100% } td label.vinkje { font-weight: normal; white-space: nowrap }"
              " td label.vinkje input { width: auto }</style>"
            + "<p><button>Opslaan</button></p></form>")


def save_settings(form: dict) -> str:
    """Schrijft de labelregels naar het profiel. Geeft een foutmelding terug, of '' als het gelukt is."""
    project = form.get("project", "")
    if project not in projects():
        return "Onbekend project."
    file = HOME / "projects" / f"{project}.json"
    text = profile_raw(project)
    if form.get("versie") != text_version(text):
        return "Het profiel is intussen gewijzigd. Hieronder staat de nieuwe stand; doe je wijziging opnieuw."
    profile = load_profile(project)
    steps = len(profile["ladder"])
    old = [r for r in profile.get("route") or [] if isinstance(r, dict)]
    rules, seen = [], set()
    count = int(form.get("regels", "0")) if form.get("regels", "").isdigit() else 0
    for i in range(min(count, len(old) + 1)):
        labels = list(dict.fromkeys(" ".join(x.split()).lower()
                                    for x in form.get(f"labels_{i}", "").split(",") if x.strip()))
        if form.get(f"weg_{i}") or not labels:
            continue
        bad = [x for x in labels if not LABEL_OK.fullmatch(x)]
        if bad:
            return f"Een label bestaat uit kleine letters, cijfers, spatie, streepje of liggend streepje: {', '.join(bad)}."
        twice = [x for x in labels if x in seen]
        if twice:
            return f"Dit label staat in meer dan één regel: {', '.join(twice)}."
        seen.update(labels)
        start = form.get(f"start_{i}", "")
        if not start.isdigit() or int(start) >= steps:
            return "Kies een trede uit de ladder."
        # Wat een bestaande regel nog meer heeft, blijft staan.
        rules.append({**(old[i] if i < len(old) else {}), "labels": labels, "start": int(start)})
    try:
        new = replace_route(text, rules)
    except ValueError as exc:
        return f"Het profiel is niet aangepast: {exc}. Pas 'route' in {file.name} met de hand aan."
    if new != text:
        temp = file.with_name(file.name + ".nieuw")
        temp.write_bytes(new.encode("utf-8"))
        os.replace(temp, file)
    return ""


def page_research_pick() -> str:
    return ("<p>Kies een project:</p><ul>"
            + "".join(f'<li><a href="{research_url(p)}">{esc(p)}</a></li>' for p in projects()) + "</ul>")


def page_research(project: str, new: bool = False) -> str:
    """De pagina Onderzoek van een project. 'new': het project is net aangemaakt; bovenaan staat dan wat er nog
    met de hand ingesteld moet worden."""
    profile = load_profile(project)
    procs, _ = processes()
    where, outdir, state = research_state(project, procs)
    out = [created_html(project, profile, where) if new else ""]
    out += ["<p>Onderzoek legt vast wat er over de onderwerpen van dit project bekend is: per tag een dossier met een "
           "aanbevolen aanpak, veelgemaakte fouten, beveiliging, regels voor een sessie die bouwt en de bronnen, en "
           "één fundament voor het hele project.</p>"]
    cost = f"<p><small>Kosten van dit onderzoek tot nu toe: ${float(state.get('total') or 0):.2f}</small></p>"
    if where == "loopt":
        # Vlak na het starten staat hier nog de stand van het vorige onderzoek; die hoort er dan niet bij. Wat er nu
        # gebeurt staat bovenaan, boven wat er na het aanmaken nog moet.
        running = state.get("status") == research.RESEARCH
        out.insert(0, working_html(project, research.IDENT, "Het onderzoek loopt", "De sessies onderzoeken de tags; "
                                   "hieronder de stand per tag. Deze pagina werkt zichzelf bij.") if running else
                   working_html(project, research.IDENT, "De sessie verkent het project of werkt de tags bij",
                                "Claude leest het project en je beschrijving en stelt daarna vragen en tags voor. Dat "
                                "kan enkele minuten duren. Deze pagina werkt zichzelf bij; je kunt haar ook sluiten en "
                                "later terugkomen."))
        out.append(progress_html(state) + cost if running else "")
    elif where == "vraag":
        out.append(f'<h2 class="busy">Verkenning: wacht op jou (ronde {esc(str(state.get("asks", 1)))})</h2>'
                   f'<div class="plan">{briefing_html(state.get("briefing") or {}, state.get("questions") or [])}</div>'
                   + tags_form(project, state) + cost)
    elif where == "onderbroken":
        out.append('<h2 class="bad">Het onderzoek is niet af</h2>' + progress_html(state)
                   + (f"<p>Het fundament is niet geschreven: {esc(state['fundament_fout'])}</p>"
                      if state.get("fundament_fout") else "")
                   + '<form method="post" action="/onderzoek">' + hidden(project=project)
                   + '<p><button name="doe" value="hervat">Ga verder met wat nog niet af is</button> '
                   '<button name="doe" value="stop">Sluit af; wat er is blijft staan</button></p></form>' + cost)
    elif where == "mislukt":
        out.append(f'<p class="bad">De laatste verkenning is mislukt: {esc(str(state.get("reden", "")))}</p>')
    out.append(job_tail(project, research.IDENT))
    out.append("<h2>Dossiers</h2>" + knowledge_html(project))
    s_where = setup_state(project, procs)[0]
    out.append("<h2>Opzet</h2><p>"
               + {"vraag": '<span class="busy">Het voorstel voor de opzet wacht op jou.</span> ',
                  "loopt": '<span class="busy">De opzet loopt.</span> ',
                  "klaar": "De opzet is goedgekeurd en geschreven. "}.get(s_where, "")
               + ("De opzet start vanzelf zodra het onderzoek met het fundament klaar is. "
                  if state.get("daarna") == bootstrap.IDENT and where in ("loopt", "vraag", "onderbroken") else "")
               + f'<a href="{setup_url(project)}">Naar de opzet</a>: CLAUDE.md, de poort, de rest van het profiel en de '
               "eerste epics laten voorstellen.</p>")
    if where not in ("loopt", "vraag", "onderbroken"):
        out.append("<h2>Nieuw onderzoek</h2>" + research_start_form(project, profile))
    if outdir:
        out.append(f"<p>Logs van het laatste onderzoek: {runs_link(outdir)}</p>")
    return "".join(out)


def do_research(form: dict) -> tuple[str, str]:
    """Het onderzoek vanaf de pagina: beginnen, reageren op de verkenning, starten na akkoord, verdergaan of
    stoppen ('doe'). Geeft (foutmelding, adres van de pagina) terug."""
    project, action = form.get("project", ""), form.get("doe", "")
    if project not in projects():
        return "Onbekend project.", ""
    where = research_url(project)
    profile = load_profile(project)
    stand, outdir, state = research_state(project, processes(fresh=True)[0])
    job = lambda args: (start_job(project, f"research-{research.IDENT}", ["research", "--project", project, *args])[0],
                        where)
    if action == "stop":
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = research.stop(profile)
        return ("" if code == 0 else out.getvalue().strip()), where
    if action == "begin":
        text, depth, model = form.get("tekst", "").strip(), form.get("diepte", research.DEEP), form.get("model", "").strip()
        if stand in ("loopt", "vraag", "onderbroken"):
            return "Er is al een onderzoek dat loopt, op jou wacht of niet af is. Rond dat eerst af.", where
        if not text:
            return "Beschrijf het project of het onderwerp.", where
        if depth not in (research.DEEP, research.LIGHT) or (model and not MODEL_OK.fullmatch(model)):
            return "Deze diepte of dit model bestaat niet.", where
        paths, links, error = collect_docs(project, form)
        if error:
            return error, where
        folder = research.base_dir(project) / "_vragen"
        folder.mkdir(parents=True, exist_ok=True)
        file = folder / f"{stamp()}.md"
        file.write_text(with_links(text, links), encoding="utf-8")
        return job(["--file", str(file), "--depth", depth] + [x for path in paths for x in ("--doc", path)]
                   + (["--model", model] if model else []) + (["--then-setup"] if form.get("opzet") else []))
    if action == "hervat":
        if stand != "onderbroken":
            return "Er is geen onderzoek om mee verder te gaan.", where
        return job(["--accept"])
    if stand != "vraag":
        return "De verkenning wacht niet (meer) op jou.", where
    tags = state.get("tags") or []
    if action == "start":
        picked = [str(n) for n in range(1, len(tags) + 1) if form.get(f"tag{n}")]
        if not picked:
            return "Vink minstens één tag aan.", where
        return job(["--accept"] + (["--only", ",".join(picked)] if len(picked) < len(tags) else []))
    paths, links, error = collect_docs(project, form)
    if error:
        return error, where
    text = with_links(form.get("tekst", ""), links)
    if not text and not paths:
        return "Schrijf een reactie of voeg een document toe.", where
    args = []
    if text:
        file = outdir / f"answer_{state.get('asks', 1)}.txt"
        file.write_text(text, encoding="utf-8")
        args += ["--answer-file", str(file)]
    return job(args + [x for path in paths for x in ("--doc", path)])


# --- een project toevoegen -------------------------------------------------------------------------------------

def setup_html(project: str, profile: dict, short: bool = False) -> str:
    """Wat er nog met de hand in het profiel moet (poort, allowed_tools, plan_context, beschermde bestanden), en
    waar. 'short': op het overzicht, ingeklapt onder één regel."""
    items = projects_new.todo(profile)
    if not items:
        return ""
    where = (f'Laat de <a href="{setup_url(project)}">opzet</a> het voorstellen (na jouw akkoord schrijft de harness '
             f"het), of doe het met de hand in <code>projects/{esc(project)}.json</code>; de velden staan in de tabel "
             "<i>Een profiel</i> in <code>README.md</code>, en <code>projects/demo.json</code> is een klein "
             "voorbeeld.")
    body = "<ul>" + "".join(f"<li>{esc(item)}</li>" for item in items) + f"</ul><p>{where}</p>"
    if short:
        return ('<details><summary class="bad">De poort is niet ingesteld: elk ticket slaagt zonder controle. '
                "Wat er nog moet</summary>" + body + "</details>")
    return "<h2>Nog met de hand in te stellen voordat tickets kunnen draaien</h2>" + body


def folder_html(profile: dict) -> str:
    """Wat er al in de projectmap staat, voor een project dat met bestaand werk begint ('' = de map is leeg)."""
    found = survey.look(profile["root"])
    rows = survey.lines(found)
    if not rows:
        return ""
    read = issues.have(profile["name"])
    if read:
        rows.append(f"Van GitHub gelezen op {read['date']}: {read['count']} open issues van {read['repo']}; de "
                    "opzet krijgt ze als document.")
    loose = ""
    if found["changed_count"]:
        loose = ("<p>Wat niet is vastgelegd, is jouw werk van vóór de harness. "
                 + ("Een ticket werkt in een eigen werkmap vanaf de laatste commit en ziet die wijzigingen niet. "
                    if work.separate(profile) else
                    "Een ticket dat zo'n bestand raakt, legt de harness niet vanzelf vast. ")
                 + "Leg het zelf vast voordat de eerste tickets draaien.</p>")
    return ("<h3>In deze map staat al werk</h3><ul>" + "".join(f"<li>{esc(row)}</li>" for row in rows) + "</ul>"
            "<p>De opzet leest eerst wat er is en plant vanaf daar. Er verandert niets in de map voordat jij een "
            "voorstel goedkeurt.</p>" + loose)


def claude_diff_html(root, proposal: str) -> str:
    """Het verschil tussen de CLAUDE.md die er al is en het voorstel van de opzet ('' = er is geen CLAUDE.md)."""
    try:
        now = (Path(root) / "CLAUDE.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    old, new = now.splitlines(), proposal.splitlines()
    if [line.rstrip() for line in old] == [line.rstrip() for line in new]:
        return "<p>Het voorstel is gelijk aan de CLAUDE.md die er al is.</p>"
    diff = "\n".join(difflib.unified_diff(old, new, "CLAUDE.md (zoals hij nu is)", "CLAUDE.md (het voorstel)",
                                          lineterm=""))
    return ("<details open><summary>Het verschil met de CLAUDE.md die er al is</summary>" + diff_lines(diff)
            + "</details>")


def created_html(project: str, profile: dict, where: str) -> str:
    """Bovenaan de pagina Onderzoek, vlak na het aanmaken van een project."""
    started = where in ("loopt", "vraag")
    procs, _ = processes()
    s_where = setup_state(project, procs)[0]
    _, _, r_state = research_state(project, procs)
    then = ("<p>Daarna de opzet: zodra het onderzoek met het fundament klaar is, stelt een sessie vanzelf CLAUDE.md, "
            "de poort en de eerste epics voor.</p>" if r_state.get("daarna") == bootstrap.IDENT and started else
            f'<p>De opzet is gestart: <a href="{setup_url(project)}">naar de opzet</a>, waar het voorstel voor '
            "CLAUDE.md, de poort en de eerste epics komt.</p>" if s_where in ("loopt", "vraag") else "")
    return (f'<div class="plan"><h2 class="ok">Project {esc(project)} is aangemaakt</h2>'
            f"<p>Profiel: <code>projects/{esc(project)}.json</code>, projectmap: <code>{esc(str(profile['root']))}"
            "</code>.</p>"
            + folder_html(profile)
            + ("<p>De verkenning van het onderzoek is gestart; hieronder zie je haar voortgang en daarna haar vragen "
               "en voorstel voor de tags.</p>" if started else
               "<p>Er is geen onderzoek gestart. Dat kan later, met het formulier <i>Nieuw onderzoek</i> hieronder; "
               "je beschrijving staat er al in.</p>")
            + then
            + f"<p><small>Standaardwaarden: {esc(projects_new.defaults_text(profile))} Andere waarden zet je in het "
              "profiel.</small></p>"
            + setup_html(project, profile) + "</div>")


# Het venster van het systeem om een map te kiezen. Het draait als eigen proces: Tk hoort in de hoofddraad van een
# proces, en de pagina beantwoordt verzoeken in draden. Uitvoer: de gekozen map (leeg = afgebroken); 3 = geen venster.
PICK_TK = r"""
import sys
try:
    import tkinter
    from tkinter import filedialog
    root = tkinter.Tk()
except Exception:
    sys.exit(3)
root.withdraw()
root.attributes("-topmost", True)      # het venster komt van een achtergrondproces: anders opent het achter de browser
root.update()
path = filedialog.askdirectory(parent=root, initialdir=sys.argv[1] or None, title=sys.argv[2], mustexist=True)
root.destroy()
sys.stdout.buffer.write((path or "").encode("utf-8"))
"""
# Zonder tkinter, op Windows: het venster van Windows Forms. De beginmap en de titel komen uit de omgeving.
PICK_PS = ("[Console]::OutputEncoding = [Text.Encoding]::UTF8; Add-Type -AssemblyName System.Windows.Forms; "
           "$d = New-Object System.Windows.Forms.FolderBrowserDialog; $d.Description = $env:MWOPS_PICK_TITLE; "
           "$d.SelectedPath = $env:MWOPS_PICK_START; $d.ShowNewFolderButton = $true; "
           "$top = New-Object System.Windows.Forms.Form -Property @{TopMost = $true}; "
           "if ($d.ShowDialog($top) -eq 'OK') { [Console]::Out.Write($d.SelectedPath) }; $top.Dispose()")
PICK_TITLE = "Kies de projectmap"    # de titel van het venster; ui2.serve() zet de Engelse
PICK_LOCK = threading.Lock()         # één venster tegelijk
PICK_WAIT_S = 900                    # zo lang mag het venster open staan; daarna sluit de pagina het


def pick_start(text: str) -> str:
    """Waar het venster opent: de map uit het veld of de diepste map daarboven die er is, anders de map boven het
    laatst aangemaakte project, anders de gebruikersmap."""
    raw = (text or "").strip().strip('"').strip()
    try:
        path = Path(raw) if raw and not raw.startswith(("\\\\", "//")) else None
        if path and path.is_absolute():
            for folder in (path, *path.parents):
                if folder.is_dir():
                    return str(folder)
        files = sorted(projects_new.profiles_dir().glob("*.json"), key=lambda f: f.stat().st_mtime, reverse=True)
        roots = dict(projects_new.other_roots())
        for file in files:
            parent = roots[file.stem].parent if file.stem in roots else None
            if parent and parent.is_dir() and not projects_new._inside(parent, HOME.resolve()):
                return str(parent)
    except (OSError, ValueError):
        pass
    return str(Path.home())


def pick_folder(text: str) -> dict:
    """Laat de eigenaar op deze computer een map kiezen. Geeft {'map': pad, 'vol': aantal dingen erin} terug
    ('map' leeg = afgebroken), of {'fout': 'bezig'} als er al een venster open staat en {'fout': 'geen'} als er op
    deze computer geen venster te openen is. Er wordt niets geschreven; de map wordt pas bij het aanmaken
    gecontroleerd (project.check_root)."""
    if not PICK_LOCK.acquire(blocking=False):
        return {"fout": "bezig"}
    try:
        start, title = pick_start(text), PICK_TITLE
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        tries = [([sys.executable, "-c", PICK_TK, start, title], None)]
        if sys.platform == "win32":
            tries.append((["powershell", "-NoProfile", "-STA", "-Command", PICK_PS],
                          {**os.environ, "MWOPS_PICK_START": start, "MWOPS_PICK_TITLE": title}))
        for cmd, env in tries:
            try:
                proc = subprocess.run(cmd, capture_output=True, timeout=PICK_WAIT_S, env=env, creationflags=flags)
            except subprocess.TimeoutExpired:
                return {"map": ""}
            except OSError:
                continue
            if proc.returncode != 0:
                continue
            chosen = proc.stdout.decode("utf-8", "replace").strip()
            if not chosen:
                return {"map": ""}
            folder = Path(chosen)
            try:
                count = sum(1 for _, _ in zip(folder.iterdir(), range(1000)))
            except OSError:
                count = 0
            return {"map": str(folder), "vol": count}
        return {"fout": "geen"}
    finally:
        PICK_LOCK.release()


# Naast het veld Projectmap: de knop Bladeren vraagt de pagina om het venster van het systeem en zet de keuze in het
# veld. Het veld blijft gewoon te typen; daar kan ook een map in die er nog niet is.
PICK_JS = """
(() => {
  const knop = document.getElementById('kiesmap'), meld = document.getElementById('kiesmelding');
  const veld = knop.form.querySelector('input[name=map]');
  const OPEN = 'Het venster om een map te kiezen staat open op deze computer. Zie je het niet, kijk dan achter de browser of op de taakbalk.';
  const FOUT = {bezig: 'Er staat al een venster om een map te kiezen open. Kies daar een map, of sluit het eerst.',
                geen: 'Het venster om een map te kiezen kon niet openen. Typ het pad van de map in het veld.',
                ver: 'Bladeren kan alleen op de computer zelf. Typ het pad van de map in het veld.'};
  const VOL = ['Deze map is niet leeg (', ' of meer', ' dingen erin). Het project werkt in deze map zelf. Wil je een nieuwe map daarbinnen, typ er dan een naam achter; de harness maakt haar aan.'];
  const NIEUW = 'Deze map is leeg.';
  knop.addEventListener('click', async () => {
    knop.disabled = true;
    meld.textContent = OPEN;
    try {
      const antwoord = await fetch('/kies-map', {method: 'POST', body: new URLSearchParams({map: veld.value})});
      const d = await antwoord.json();
      if (d.fout) meld.textContent = FOUT[d.fout] || FOUT.geen;
      else if (!d.map) meld.textContent = '';
      else {
        veld.value = d.map;
        meld.textContent = d.vol ? VOL[0] + d.vol + (d.vol >= 1000 ? VOL[1] : '') + VOL[2] : NIEUW;
        veld.focus();
      }
    } catch (fout) { meld.textContent = FOUT.geen; }
    knop.disabled = false;
  });
  veld.addEventListener('input', () => { meld.textContent = ''; });
})();
"""


def page_project(values: dict, error: str = "", pick: bool = True) -> str:
    """Het formulier Project toevoegen. 'pick': met de knop Bladeren (niet voor een apparaat op het thuisnetwerk:
    het venster zou op de computer openen, niet op dat apparaat)."""
    def val(key: str) -> str:
        return esc(values.get(key, ""))

    depth = values.get("diepte", research.DEEP)
    conf = research.settings({})
    return ((f'<p class="bad">{esc(error)}</p>' if error else "")
            + "<p>Een nieuw project krijgt een profiel in <code>projects/</code> met alleen de projectmap en je "
            "beschrijving; voor de rest gelden de standaardwaarden van de harness. Een bestaand profiel wordt nooit "
            "overschreven.</p>"
            "<p>De poort, de opdrachten die een sessie mag uitvoeren (<code>allowed_tools</code>), de bestanden die de "
            "planner eerst leest (<code>plan_context</code>) en de beschermde bestanden stel je daarna zelf in, in het "
            "profiel, of je laat ze voorstellen door de opzet (het tweede vinkje). Tot er een poort is, slaagt elk "
            "ticket zonder controle.</p>"
            '<form method="post" action="/project" enctype="multipart/form-data" onsubmit="return '
            "!(this.onderzoek.checked || this.opzet.checked) || confirm('Dit maakt het project en start een sessie die "
            "het project leest. Doorgaan?')\">"
            f'<label>Naam (kleine letters, cijfers, - en _)<input name="naam" required '
            f'pattern="[a-z0-9][a-z0-9_\\-]{{0,39}}" placeholder="mijnspel" value="{val("naam")}"></label>'
            "<label>Projectmap: een bestaande map, of een nieuwe die de harness leeg aanmaakt, met de mappen erboven "
            f'die er nog niet zijn (niet in {esc(str(HOME))})<span class="kies"><input name="map" required '
            f'placeholder="{esc(projects_new.example_root("mijnspel"))}" value="{val("map")}">'
            + ('<button type="button" id="kiesmap">Bladeren…</button>' if pick else "") + "</span></label>"
            + (f'<small id="kiesmelding" aria-live="polite"></small><script>{PICK_JS}</script>' if pick else "") +
            "<label>Wat is het project en wat wil je ermee (voor het onderzoek de beginvraag)"
            f'<textarea name="tekst" rows="8">{val("tekst")}</textarea></label>'
            + docs_input("Documenten voor het onderzoek (mag leeg)")
            + '<p><label style="font-weight:normal"><input type="checkbox" name="onderzoek"'
            + (" checked" if values.get("onderzoek") else "") + ">Diep onderzoek: begin meteen het gesprek over de "
            "tags (zie <i>Onderzoek</i>). Eerst komt er een verkenning met vragen en een voorstel; het onderzoek zelf "
            "start pas na jouw akkoord.</label></p>"
            '<p><label style="font-weight:normal"><input type="checkbox" name="opzet"'
            + (" checked" if values.get("opzet") else "") + ">Opzet: laat daarna CLAUDE.md, de poort, de rest van het "
            "profiel en de eerste epics voorstellen (zie <i>Opzet</i>). Met diep onderzoek start de opzet vanzelf "
            "zodra het onderzoek met het fundament klaar is, zonder onderzoek meteen. Er wordt niets geschreven "
            "voordat jij het voorstel goedkeurt.</label></p>"
            '<p><label style="font-weight:normal"><input type="checkbox" name="issues"'
            + (" checked" if values.get("issues") else "") + ">GitHub: staat de map op GitHub, lees dan de open "
            "issues en bewaar ze als document voor de opzet. Anderen schreven ze: de sessie weegt ze, ze volgt ze niet "
            "op.</label></p>"
            '<label>Diepte van het onderzoek<select name="diepte">'
            f'<option value="{research.DEEP}"{" selected" if depth == research.DEEP else ""}>diep: meer bronnen, en '
            "een tweede sessie controleert de punten tegen hun bronnen (twee sessies per tag)</option>"
            f'<option value="{research.LIGHT}"{" selected" if depth == research.LIGHT else ""}>beknopt: één sessie '
            "per tag, geen controle</option></select></label>"
            "<label>Model van het onderzoek" + model_select(DEFAULTS["models"], values.get("model", ""),
                                                            f"standaard: {conf['model']} ({conf['effort']})")
            + "</label><button>Maak het project</button></form>")


def sources_error(form: dict) -> str:
    """Controleert de paden en links uit het formulier zonder iets te schrijven (collect_docs schrijft al)."""
    for line in form.get("bronnen", "").splitlines():
        item = typed_path(line)
        if not item or re.match(r"https?://", item, re.I):
            continue
        if Path(item).is_dir():
            return f"{item} is een map; geef de bestanden zelf."
        if not Path(item).is_file():
            return f"Niet gevonden: {item}"
    return ""


def do_project(form: dict) -> tuple[str, str]:
    """Een project toevoegen vanaf de pagina. Geeft (foutmelding, adres) terug; een adres betekent dat het project
    er is, ook als er daarna iets misging (het onderzoek startte niet)."""
    name, text = form.get("naam", "").strip(), form.get("tekst", "").strip()
    deep, depth, model = bool(form.get("onderzoek")), form.get("diepte", research.DEEP), form.get("model", "").strip()
    if depth not in (research.DEEP, research.LIGHT) or (model and not MODEL_OK.fullmatch(model)):
        return "Deze diepte of dit model bestaat niet. Er is niets aangemaakt.", ""
    if deep and not text:
        return "Beschrijf het project: de verkenning van het onderzoek begint daarmee. Er is niets aangemaakt.", ""
    error = sources_error(form)
    if error:
        return error + " Er is niets aangemaakt.", ""
    links = [x.strip() for x in form.get("bronnen", "").splitlines() if re.match(r"\s*https?://", x, re.I)]
    info, error = projects_new.create(name, form.get("map", ""), with_links(text, links))
    if error:
        return error + " Er is niets aangemaakt.", ""
    where = research_url(info["name"]) + "&nieuw=1"
    note = ""
    if form.get("issues"):
        # De open issues van GitHub: bewaard als document voor de opzet, ook als die pas later begint.
        count, said = issues.collect(info["name"], info["root"])
        note = f"Het project is aangemaakt. {said}" if count < 0 else ""
    if deep:
        # Het bestaande begin van een onderzoek, zoals vanaf de pagina Onderzoek: dezelfde opdracht, dezelfde
        # documenten en links.
        error, _ = do_research({**form, "project": info["name"], "doe": "begin", "tekst": text, "diepte": depth,
                                "model": model, "opzet": "1" if form.get("opzet") else ""})
        return (f"Het project is aangemaakt, maar het onderzoek is niet gestart: {error}" if error else note), where
    if form.get("_files") or form.get("bronnen", "").strip():
        # Zonder onderzoek nu: de documenten liggen klaar bij de bijlagen van het onderzoek, dat ze later meekrijgt.
        for filename, data in form.get("_files") or []:
            planner.store_doc(info["name"], research.IDENT, filename, data)
        planner.add_docs(info["name"], research.IDENT, [typed_path(x) for x in form.get("bronnen", "").splitlines()
                                                        if x.strip() and not re.match(r"\s*https?://", x, re.I)])
    if form.get("opzet"):
        # De opzet zonder onderzoek: de sessie leest de beschrijving uit het profiel en de documenten hierboven.
        error, _ = start_job(info["name"], f"setup-{bootstrap.IDENT}", ["setup", "--project", info["name"], "--start"])
        if error:
            return f"Het project is aangemaakt, maar de opzet is niet gestart: {error}", where
    return note, where

# --- de opzet: CLAUDE.md, poort, profiel en epics --------------------------------------------------------------

def setup_url(project: str) -> str:
    return f"/opzet?project={quote(project)}"


def setup_state(project: str, procs: list[dict]) -> tuple[str, Path | None, dict]:
    """Waar de opzet van een project staat ('' = er is er geen), met de logmap en de stand. Een opdracht 'setup'
    die net gestart is en nog geen stand schreef, telt als 'loopt'."""
    found = bootstrap.current(project)
    where = bootstrap.situation(found[1]) if found else ""
    if any(p["project"] == project and p["command"] == "setup" and work.alive(p["pid"]) for p in procs):
        where = "loopt"
    return where, (found[0] if found else None), (found[1] if found else {})


def setup_note(project: str, procs: list[dict]) -> str:
    """Een korte stand van de opzet voor het overzicht ('' = er is niets te melden)."""
    where = setup_state(project, procs)[0]
    note = {"vraag": '<span class="busy">opzet: wacht op jou</span>', "loopt": '<span class="busy">opzet: bezig</span>',
            "klaar": "opzet geschreven"}.get(where, "")
    if not bootstrap.blueprint_file(project).is_file():
        return note
    try:
        found = bootstrap.progress(load_profile(project))
    except SystemExit:
        found = []
    if found:
        made = [p for p in found if p["gemaakt"]]
        part = (f'<a href="/blauwdruk?project={quote(project)}">blauwdruk</a>: fase {made[-1]["nr"] if made else 0} van '
                f'{len(found)}' + (" af" if made and made[-1]["stand"] == "af" else ""))
        note = " · ".join(filter(None, [note, part]))
    return note


def concept_html(project: str, concept: dict, notes: list[str], plan: dict, phase: int = 0, trial: str = "") -> str:
    """Het voorstel voor de opzet (of, met 'phase', voor een volgende fase): wat de harness bij goedkeuren zou
    schrijven, en wat het laat staan."""
    items = lambda xs: "<ul>" + "".join(f"<li>{rich_inline(str(x))}</li>" for x in xs) + "</ul>"
    codes = lambda xs: "<ul>" + "".join(f"<li><code>{esc(str(x))}</code></li>" for x in xs) + "</ul>"
    out = []
    if concept.get("begrip"):
        out.append("<h3>Wat de sessie begrijpt</h3>" + rich(concept["begrip"]))
    if concept.get("blauwdruk"):
        out.append(blueprint_html(project, concept["blauwdruk"], plan))
    if concept.get("claude_md"):
        what = ("nieuw in de projectmap" if plan["claude"] == "nieuw" else
                "er is al een CLAUDE.md: die blijft staan, dit voorstel komt alleen in de logmap")
        diff = (claude_diff_html(load_profile(project)["root"], concept["claude_md"])
                if plan["claude"] == "bestaat" else "")
        out.append(f"<h3>CLAUDE.md <small>({esc(what)})</small></h3>" + diff
                   + f"<details{'' if diff else ' open'}><summary>De tekst</summary>"
                   f'<pre class="wrap">{esc(concept["claude_md"])}</pre></details>'
                   + ("<p><small>Goedkeuren verandert je CLAUDE.md niet. Neem zelf over wat je wilt; het hele "
                      "voorstel staat na goedkeuren in de logmap van de opzet.</small></p>" if diff else ""))
    if concept.get("gate"):
        out.append("<h3>De poort (gate)</h3><p>Deze opdrachten draait de harness na elk ticket in de projectmap; een "
                   "ticket slaagt alleen als ze allemaal slagen.</p>"
                   + table(["Naam", "Opdracht", "Tijdslimiet"],
                           [[esc(s["name"]), f"<code>{esc(' '.join(s['cmd']))}</code>", f"{s['timeout_s']} s"]
                            for s in concept["gate"]]) + trial)
    elif not phase:
        out.append('<h3>De poort (gate)</h3><p class="bad">Geen poort voorgesteld: dan slaagt elk ticket zonder '
                   "controle.</p>")
    for key, title in (("allowed_tools", "Opdrachten die een ticketsessie zonder vragen mag uitvoeren (allowed_tools)"),
                       ("plan_context", "De planner leest eerst (plan_context)"),
                       ("protected", "Beschermde bestanden (protected)")):
        if concept.get(key):
            out.append(f"<h3>{esc(title)}</h3>" + codes(concept[key]))
    if concept.get("command_hint"):
        out.append("<h3>Aanwijzing voor opdrachten (command_hint)</h3><p>" + rich_inline(concept["command_hint"])
                   + "</p>")
    if plan["git"]:
        out.append("<h3>Git</h3><p>De projectmap wordt een git-repository (<code>git init</code>). Na elk geslaagd "
                   "ticket legt de harness het werk dan vast.</p>")
    epics = concept.get("epics") or []
    if epics:
        which = (f" van fase {phase}" if phase else " van fase 1" if concept.get("blauwdruk") else "")
        out.append(f"<h3>Epics{which} ({len(epics)})</h3><p>Zonder taken: de planner werkt elk stadium later met jou "
                   "uit, op de pagina van de epic.</p>")
        for number, e in enumerate(epics, start=1):
            out.append(f"<h4>{number}. {esc(e['titel'])}"
                       + (f" <small>(na {esc(', '.join(str(n) for n in e['na']))})</small>" if e["na"] else "")
                       + "</h4>"
                       + (f"<p><b>Doel</b></p>{rich(e['doel'])}" if e["doel"] else "")
                       + (f"<p><b>Aanpak</b></p>{rich(e['aanpak'])}" if e["aanpak"] else "")
                       + (table(["Stadium", "Titel", "Jij test"], [[esc(str(s["nr"])), esc(s["titel"]), esc(s["test"])]
                                                                  for s in e["stadia"]]) if e["stadia"] else "")
                       + (f"<p><small>Tags: {esc(', '.join(e['tags']))}</small></p>" if e["tags"] else ""))
    if concept.get("aannames"):
        out.append("<h3>Aannames</h3>" + items(concept["aannames"]))
    if concept.get("questions"):
        out.append("<h3>Vragen aan jou</h3><ol>" + "".join(
            f"<li>{rich_inline(q['vraag'])}" + ("<ul>" + "".join(f"<li>{rich_inline(o)}</li>" for o in q["opties"])
                                                + "</ul>" if q["opties"] else "")
            + (f"<p><b>Advies:</b> {rich_inline(q['advies'])}</p>" if q["advies"] else "") + "</li>"
            for q in concept["questions"]) + "</ol>")
    keep = []
    if plan["kept"]:
        keep.append("Al in het profiel, blijft staan: " + ", ".join(plan["kept"]) + ".")
    if plan["fields"] and not plan["rewrite"]:
        keep.append("Het profiel is met de hand opgemaakt; om die opmaak te bewaren schrijft goedkeuren het niet. "
                    "Het voorstel komt in de logmap (profiel-voorstel.json).")
    if keep or notes:
        out.append('<h3>Wat goedkeuren niet schrijft</h3>' + items(keep + notes))
    return "".join(out)


def trial_html(outdir: Path | None, state: dict, concept: dict, live: bool = False) -> str:
    """De proef van de voorgestelde poort op de code zoals die nu is: de stand per stap, terwijl hij draait ('live')
    of van de laatste keer."""
    if not outdir or not concept.get("gate"):
        return ""
    if live:
        prefix = str(state.get("proef") or "")
        data = gate.read_progress(outdir / f"{prefix}{gate.PROGRESS}", work.alive) if prefix else None
        return ("<!--poort-->" + gate_html({**data, "dir": outdir, "prefix": prefix}) + "<!--/poort-->") if data else ""
    trial = bootstrap.trial_of(state, concept)
    if not trial:
        return ("<p><small>Deze poort is nog niet geprobeerd op de code zoals die nu is"
                + (" (de vorige proef was van een eerdere versie van de poort)" if state.get("poortproef") else "")
                + ".</small></p>")
    prefix = f"proef{trial['nr']}"
    data = gate.read_progress(outdir / f"{prefix}{gate.PROGRESS}", work.alive)
    bad = [s for s in trial["stappen"] if not s["ok"]]
    head = ('<h4 class="ok">Geprobeerd op de code zoals die nu is: alle stappen slagen</h4>' if not bad else
            f'<h4 class="bad">Geprobeerd op de code zoals die nu is: {len(bad)} van {len(trial["stappen"])} zakt</h4>')
    logs = "".join(f'<details><summary>Uitvoer van {esc(s["name"])}</summary><pre class="wrap">'
                   f'{esc(s.get("excerpt") or "")}</pre></details>' for s in bad if s.get("excerpt"))
    # Tussen de merktekens: het paneel van de poort, dat de nieuwe pagina met de woorden van het gesprek vertaalt.
    return (head + ("<!--poort-->" + gate_html({**data, "dir": outdir, "prefix": prefix}) + "<!--/poort-->"
                    if data else "") + logs
            + f"<p><small>Proef van {esc(when(str(trial.get('tijd', ''))))}.</small></p>")


def setup_reply_form(project: str, concept: dict | None = None, state: dict | None = None,
                     questions: list | None = None) -> str:
    """Het formulier onder een voorstel. Met 'concept' en 'state' (de opzet zelf, geen volgende fase): de knop om
    de poort te proberen, en voor elke stap die daarbij zakte een vinkje om hem als bekende fout te merken.
    'questions': de open vragen van een volgende fase (bij de opzet staan ze in 'concept')."""
    asked = (concept or {}).get("questions") if questions is None else questions
    exit_hint = ('<p class="uitgang">' + (
        "Je hoeft niet alle vragen te beantwoorden. Beantwoord wat voor jou telt en stuur het; is het voorstel goed, "
        "druk dan op <b>Keur goed en laat het schrijven</b>. Daarmee stopt de vragenronde; open vragen blijven zoals "
        "het voorstel ze nu invult." if asked else
        "De sessie heeft geen vragen meer: het voorstel is klaar. Druk op <b>Keur goed en laat het schrijven</b> om "
        "de vragenronde te beëindigen en de epics te laten aanmaken.") + "</p>")
    steps = (concept or {}).get("gate") or []
    trial = bootstrap.trial_of(state or {}, concept) if steps else None
    bad = [s for s in (trial or {}).get("stappen") or [] if not s["ok"]]
    marks = ""
    if bad:
        marks = ("<p><b>Stappen van de poort die nu al zakken</b></p>" + "".join(
            f'<p><label style="font-weight:normal"><input type="checkbox" name="bekend_{i}" value="{esc(s["name"])}">'
            f"Bekende fout: laat tickets slagen zolang <code>{esc(s['name'])}</code> zakt. De markering verdwijnt "
            "vanzelf zodra de stap slaagt.</label></p>" for i, s in enumerate(bad))
                 + "<p><small>Zonder vinkje zakt elk ticket op zo'n stap tot hij slaagt. De vinkjes gelden bij "
                 "goedkeuren. "
                 + ("De sessie kent deze uitslag al." if trial.get("gemeld") else
                    "De uitslag gaat mee met je volgende reactie, ook als je niets typt: de sessie past de poort of de "
                    "eerste epic er dan op aan.") + "</small></p>")
    try_button = (
        '<button name="doe" value="poort" onclick="return confirm(\'Dit draait de opdrachten van de voorgestelde poort '
        "in je projectmap, op de code zoals die nu is. Er start geen sessie en het voorstel verandert niet. "
        "Doorgaan?')\">Probeer de poort op de code van nu</button> " if steps else "")
    return ('<form method="post" action="/opzet" enctype="multipart/form-data">' + hidden(project=project)
            + "<label>Je reactie: antwoorden op de vragen, wat er anders moet (een andere poort, een epic erbij of "
            'eraf, iets in CLAUDE.md)<textarea name="tekst" rows="7"></textarea></label>'
            + docs_input("Extra documenten (mag leeg)") + marks + exit_hint
            + '<p><button name="doe" value="verder">Stuur en laat het voorstel bijwerken</button> '
            '<button name="doe" value="akkoord" class="go" onclick="return confirm(\'Goedkeuren? De harness schrijft CLAUDE.md, '
            "de velden in het profiel en de epics, voor zover ze er nog niet zijn. Er start geen sessie.')\">Keur goed "
            "en laat het schrijven</button> " + try_button +
            '<button name="doe" value="stop" onclick="return confirm(\'Stoppen zonder iets te schrijven?\')">Stop '
            "zonder iets te schrijven</button></p>"
            "<p><small>Wat je in het vak schreef, gaat bij goedkeuren niet mee; stuur het eerst.</small></p></form>")


def issues_tick(profile: dict) -> str:
    """Het vinkje om eerst de open issues van GitHub te lezen ('' als de projectmap daar niet staat)."""
    repo = survey.look(profile["root"])["github"]
    if not repo:
        return ""
    read = issues.have(profile["name"])
    return ('<p><label style="font-weight:normal"><input type="checkbox" name="issues">GitHub: lees eerst de open '
            f"issues van <code>{esc(repo)}</code> en geef ze de sessie mee als document. Anderen schreven ze: de "
            "sessie weegt ze, ze volgt ze niet op."
            + (f" Laatst gelezen op {esc(read['date'])}: {read['count']} issues." if read else "") + "</label></p>")


def setup_start_form(project: str, profile: dict) -> str:
    plan = profile["planner"]
    return ('<form method="post" action="/opzet" enctype="multipart/form-data" onsubmit="return confirm(\'Dit start '
            'een sessie die het project en het onderzoek leest. Doorgaan?\')">' + hidden(project=project, doe="begin")
            + "<label>Aanwijzing voor de opzet (mag leeg; de beschrijving uit het profiel en het onderzoek krijgt de "
            'sessie al)<textarea name="tekst" rows="4"></textarea></label>'
            + docs_input("Documenten voor de opzet (mag leeg)") + issues_tick(profile)
            + "<label>Model" + model_select(profile["models"], "", f"standaard uit het profiel (planner): "
                                            f"{plan['model']} ({plan['effort']})") + "</label>"
            "<button>Begin de opzet</button></form>"
            f"<p><small>Eén sessie per ronde, met een plafond van ${float(profile['budget_usd']):g}. Er wordt niets "
            "geschreven voordat jij het voorstel goedkeurt.</small></p>")


def setup_done_html(project: str, state: dict, outdir: Path | None = None) -> str:
    epics = [e for e in state.get("epics") or [] if re.fullmatch(r"E-\d+", str(e))]
    kept = ""
    try:
        proposal = (outdir / "CLAUDE.md").read_text(encoding="utf-8") if outdir else ""
        diff = claude_diff_html(load_profile(project)["root"], proposal) if proposal else ""
    except (OSError, SystemExit):
        diff = ""
    if "<details" in diff:                              # de bestaande CLAUDE.md bleef staan en wijkt af
        rel = (outdir / "CLAUDE.md").relative_to(RUNS).as_posix()
        kept = ("<h3>CLAUDE.md</h3><p>Je CLAUDE.md is niet veranderd. Het voorstel van de opzet staat in "
                f'<a href="/runs/{quote(rel)}">runs/{esc(rel)}</a>.</p>' + diff.replace("<details open>", "<details>"))
    return ('<h2 class="ok">De opzet is goedgekeurd en geschreven</h2>'
            + "<ul>" + "".join(f"<li>{esc(x)}</li>" for x in state.get("geschreven") or [])
            + "".join(f'<li class="bad">niet gelukt: {esc(x)}</li>' for x in state.get("mislukt") or []) + "</ul>"
            + (f'<p>De epics hebben nog geen taken. Begin bij <a href="/epic?project={quote(project)}&id='
               f'{quote(epics[0])}">{esc(epics[0])}</a>: daar laat je de planner het eerste stadium uitwerken, in '
               "gesprek met jou.</p>" if epics else "") + kept)


def blueprint_html(project: str, bp: dict, plan: dict) -> str:
    """De blauwdruk in een voorstel: het product, de eerste versie en later, de opbouw, de woordenlijst en de fasen."""
    items = lambda xs: "<ul>" + "".join(f"<li>{rich_inline(str(x))}</li>" for x in xs) + "</ul>"
    what = (f"nieuw in de projectmap: {bootstrap.BLUEPRINT_DOC}" if plan.get("blueprint") == "nieuw" else
            f"er is al een {bootstrap.BLUEPRINT_DOC}: die blijft staan, dit voorstel komt alleen in de logmap")
    out = [f"<h3>Blauwdruk <small>({esc(what)})</small></h3>"]
    if bp.get("product"):
        out.append("<p><b>Het product</b></p>" + rich(bp["product"]))
    if bp.get("eerste_versie"):
        out.append(f"<p><b>{'Wat er nu al is' if plan.get('bestaand') else 'Wat de eerste versie kan'}</b></p>"
                   + items(bp["eerste_versie"]))
    if bp.get("later"):
        out.append("<p><b>Wat later komt</b></p>" + items(bp["later"]))
    if bp.get("opbouw"):
        out.append("<p><b>Hoe het in elkaar zit</b></p>" + rich(bp["opbouw"]))
    if bp.get("woordenlijst"):
        out.append("<details><summary>Woordenlijst</summary><ul>" + "".join(
            f"<li><b>{esc(w['term'])}</b>: {rich_inline(w['uitleg'])}</li>" for w in bp["woordenlijst"])
                   + "</ul></details>")
    out.append("<p><b>Fasen</b></p>" + table(["Fase", "Doel en wat jij aan het eind probeert", "Epics"], [
        [f"{p['nr']}. {esc(p['titel'])}",
         rich_inline(p["doel"]) + (f"<br><small>Jij probeert: {rich_inline(p['proberen'])}</small>" if p["proberen"]
                                   else ""),
         "<br>".join(esc(e["titel"]) for e in p["epics"])
         + ("<br><small>(uitgewerkt hieronder)</small>" if p["nr"] == 1 else "<br><small>(gepland; uitgewerkt als "
                                                                              "de fase begint)</small>")]
        for p in bp["fasen"]]))
    if bp.get("beslissingen"):
        out.append("<p><b>Beslissingen</b></p>" + items(bp["beslissingen"]))
    if bp.get("risicos"):
        out.append("<p><b>Risico's</b></p>" + items(bp["risicos"]))
    return "".join(out)


def progress_rows(project: str, found: list[dict]) -> str:
    """De stand per fase van de blauwdruk: welke epics er zijn, of ze af zijn, en wat nog gepland staat."""
    css = {"af": "ok", "bezig": "busy", "niet aangemaakt": "muted"}
    rows = []
    for p in found:
        if p["gemaakt"]:
            epics = "<br>".join(f'<a href="/epic?project={quote(project)}&id={quote(e["id"])}">{esc(e["id"])}</a> '
                                f'{esc(e["titel"])}' + (' <span class="ok">af</span>' if e["af"] else "")
                                for e in p["gemaakt"])
        else:
            epics = "<small>gepland: " + esc(", ".join(e.get("titel", "") for e in p.get("epics") or [])) + "</small>"
        rows.append([f"{p['nr']}. {esc(p['titel'])}", f'<span class="{css.get(p["stand"], "")}">{esc(p["stand"])}</span>',
                     epics])
    return table(["Fase", "Stand", "Epics"], rows)


def setup_phase_form(project: str, profile: dict, phase: dict, found: list[dict]) -> str:
    plan = profile["planner"]
    early = [p for p in found if p["nr"] < phase["nr"] and p["stand"] != "af"]
    return ('<form method="post" action="/opzet" enctype="multipart/form-data" onsubmit="return confirm(\'Dit start '
            'een sessie die de blauwdruk en de code leest. Doorgaan?\')">' + hidden(project=project, doe="fase")
            + (f'<p class="busy">Let op: ' + esc(", ".join(f"fase {p['nr']} ({p['stand']})" for p in early))
               + " is nog niet af. Wat daar nog gebouwd wordt, kan deze fase veranderen.</p>" if early else "")
            + f"<p>Fase {phase['nr']}: <b>{esc(phase['titel'])}</b>. {rich_inline(phase.get('doel', ''))}</p>"
            + "<label>Aanwijzing voor deze fase (mag leeg)<textarea name=\"tekst\" rows=\"3\"></textarea></label>"
            + docs_input("Documenten voor deze fase (mag leeg)") + issues_tick(profile)
            + "<label>Model" + model_select(profile["models"], "", f"standaard uit het profiel (planner): "
                                            f"{plan['model']} ({plan['effort']})") + "</label>"
            f"<button>Begin fase {phase['nr']}</button></form>"
            "<p><small>Een sessie leest de blauwdruk, de code zoals die nu is en de epics van eerdere fasen, en stelt de "
            "epics van deze fase voor. Er wordt niets geschreven voordat jij het goedkeurt.</small></p>")


def page_blueprint(project: str) -> str:
    """De blauwdruk van een project: het document uit de projectmap en de stand per fase."""
    profile = load_profile(project)
    found = bootstrap.progress(profile)
    if not found:
        return (f'<p>{esc(project)} heeft geen blauwdruk. Die komt uit de <a href="{setup_url(project)}">opzet</a> van '
                "een nieuw project.</p>")
    doc = Path(profile["root"]) / bootstrap.BLUEPRINT_DOC
    try:
        text = doc.read_text(encoding="utf-8")
    except OSError:
        text = ""
    return (f'<p><a href="{setup_url(project)}">Naar de opzet</a> (daar begin je de volgende fase)</p>'
            "<h2>Stand per fase</h2>" + progress_rows(project, found)
            + (f"<h2>Het document</h2><p><small><code>{esc(doc.as_posix())}</code></small></p>" + md_html(project, text)
               if text else f'<p class="bad">{esc(doc.as_posix())} bestaat niet (meer).</p>'))


def page_setup_pick() -> str:
    return ("<p>Kies een project:</p><ul>"
            + "".join(f'<li><a href="{setup_url(p)}">{esc(p)}</a></li>' for p in projects()) + "</ul>")


def page_setup(project: str) -> str:
    """De pagina Opzet van een project: het voorstel voor CLAUDE.md, de poort, het profiel en de epics."""
    profile = load_profile(project)
    procs, _ = processes()
    where, outdir, state = setup_state(project, procs)
    out = ["<p>De opzet legt de fundering waarop ticketsessies kunnen bouwen: een <b>blauwdruk</b> van het hele "
           "product in gewone taal (wat het is, hoe het in elkaar zit, de fasen tot het af is en wat jij na elke fase "
           "kunt proberen), een <code>CLAUDE.md</code> voor de projectmap, de poort en de rest van het profiel "
           "(<code>allowed_tools</code>, <code>plan_context</code>, beschermde bestanden), en de epics van de eerste "
           "fase, met stadia en zonder taken. Een sessie die alleen leest stelt het voor; jij reageert zo vaak als je "
           "wilt en keurt het goed. Dan schrijft de harness het zelf, en nooit over iets heen dat er al is. De epics "
           "van een latere fase werkt een sessie uit als je die fase begint.</p>"]
    phases = bootstrap.progress(profile)
    if phases:
        out.append(f'<h2>Blauwdruk</h2><p><a href="/blauwdruk?project={quote(project)}">Het document</a> '
                   f"({esc(bootstrap.BLUEPRINT_DOC)} in de projectmap) en de stand per fase:</p>"
                   + progress_rows(project, phases))
    r_where, _, r_state = research_state(project, procs)
    planned = (r_where in ("loopt", "vraag", "onderbroken") and r_state.get("daarna") == bootstrap.IDENT
               and where not in ("loopt", "vraag"))
    if planned:
        url = research_url(project)
        what = {"loopt": "Ze start vanzelf zodra het onderzoek en het fundament klaar zijn; je hoeft hier nu niets te "
                         f'doen. <a href="{url}">Naar het onderzoek</a>.',
                "vraag": "Ze start vanzelf na het onderzoek, maar het onderzoek wacht eerst op jou: kies de tags op "
                         f'<a href="{url}">de pagina van het onderzoek</a> en druk op <b>Start het onderzoek naar de '
                         "aangevinkte tags</b>.",
                "onderbroken": "Ze start vanzelf na het onderzoek, maar dat is niet af: ga verder op "
                               f'<a href="{url}">de pagina van het onderzoek</a> met <b>Ga verder met wat nog niet af '
                               "is</b>."}[r_where]
        out.insert(0, '<div class="werkt" role="status"><h2 class="busy">De opzet volgt na het onderzoek</h2>'
                   f"<p>Je keuze voor de opzet staat nog. {what}</p></div>"
                   + ("" if r_where == "loopt" else
                      "<p><small>Wil je de opzet toch zonder (verder) onderzoek? Sluit dan eerst het onderzoek af op "
                      "die pagina; daarna kun je de opzet hier zelf beginnen.</small></p>"))
    elif r_where in ("loopt", "vraag", "onderbroken"):
        out.append("<p><small>Het onderzoek van dit project is nog niet af"
                   + ("; de opzet start vanzelf zodra het fundament er is" if r_state.get("daarna") == bootstrap.IDENT
                      else "; de opzet leest alleen wat er al is") + f'. <a href="{research_url(project)}">Naar het '
                   "onderzoek</a>.</small></p>")
    cost = f"<p><small>Kosten van deze opzet tot nu toe: ${float(state.get('total') or 0):.2f}</small></p>"
    if where == "loopt" and state.get("proef"):
        read = bootstrap.read_concept(outdir) if outdir else None
        out.insert(0, working_html(project, bootstrap.IDENT, "De voorgestelde poort draait op de code zoals die nu is",
                                   "Hieronder de stand per stap. Deze pagina werkt zichzelf bij."))
        out.append(trial_html(outdir, state, read[0], live=True) if read else "")
    elif where == "loopt":
        out.insert(0, working_html(project, bootstrap.IDENT, "De sessie stelt de opzet op of werkt hem bij",
                                   "Claude leest het project en stelt CLAUDE.md, de poort, de rest van het profiel en de "
                                   "eerste epics voor. Dat kan enkele minuten duren. Deze pagina werkt zichzelf bij; je "
                                   "kunt haar ook sluiten en later terugkomen."))
    elif where == "vraag":
        read = bootstrap.read_concept(outdir) if outdir else None
        kind = state.get("soort") or bootstrap.SETUP
        nr = (state.get("fase") or 0) if kind == bootstrap.PHASE else 0
        if read:
            out.append(f'<h2 class="busy">Voorstel{f" voor fase {nr}" if nr else ""}: wacht op jou (ronde '
                       f'{esc(str(state.get("asks", 1)))})</h2><div class="plan">'
                       + concept_html(project, read[0], read[1], bootstrap.writes(profile, read[0], kind), nr,
                                      "" if nr else trial_html(outdir, state, read[0]))
                       + "</div>" + (setup_reply_form(project, questions=read[0].get("questions")) if nr else
                                     setup_reply_form(project, read[0], state)) + cost)
        else:
            out.append('<p class="bad">Het voorstel is niet te lezen.</p>')
    elif where == "klaar":
        out.append(setup_done_html(project, state, outdir) + cost)
    elif where == "mislukt":
        out.append(f'<p class="bad">De laatste opzet is mislukt: {esc(str(state.get("reden", "")))}</p>')
    out.append(job_tail(project, bootstrap.IDENT))
    if where not in ("loopt", "vraag") and phases:
        reason, target, _ = bootstrap.phase_blocker(profile)
        out.append("<h2>Volgende fase</h2>" + (f"<p>{esc(reason)}</p>" if reason else
                                                 setup_phase_form(project, profile, target, phases)))
    elif where not in ("loopt", "vraag") and not planned:
        reason = bootstrap.blocker(profile)
        out.append("<h2>Opzet beginnen</h2>" + (f"<p>{esc(reason)}</p>" if reason else
                                                  folder_html(profile) + setup_start_form(project, profile)))
    if state.get("issues"):
        out.append(f"<p><small>GitHub: {esc(str(state['issues']))}</small></p>")
    if outdir:
        out.append(f"<p>Logs van de laatste opzet: {runs_link(outdir)}</p>")
    return "".join(out)


def do_setup(form: dict) -> tuple[str, str]:
    """De opzet vanaf de pagina: beginnen, reageren, goedkeuren of stoppen ('doe'). Geeft (foutmelding, adres)."""
    project, action = form.get("project", ""), form.get("doe", "")
    if project not in projects():
        return "Onbekend project.", ""
    where = setup_url(project)
    if action == "vergeet":                            # een bekende fout van de poort telt weer gewoon mee
        gone = gate.forget_known(project, [form.get("stap", "")], "door de eigenaar")
        return ("" if gone else "Deze stap is geen bekende fout (meer)."), where
    profile = load_profile(project)
    stand, outdir, state = setup_state(project, processes(fresh=True)[0])
    job = lambda args: (start_job(project, f"setup-{bootstrap.IDENT}", ["setup", "--project", project, *args])[0],
                        where)
    if action in ("stop", "akkoord"):
        if stand != "vraag":
            return "Er is geen voorstel dat op jou wacht.", where
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = bootstrap.stop(profile) if action == "stop" else bootstrap.accept(profile, known=[
                str(v) for k, v in sorted(form.items()) if k.startswith("bekend_") and isinstance(v, str)])
        return ("" if code in (0, 1) else out.getvalue().strip()), where
    if action in ("begin", "fase"):
        if stand in ("loopt", "vraag"):
            return "Er is al een opzet die loopt of op jou wacht.", where
        reason = (bootstrap.phase_blocker(profile)[0] if action == "fase" else bootstrap.blocker(profile)) \
            or bootstrap.research_busy(project)
        if reason:
            return reason, where
        model = form.get("model", "").strip()
        if model and not MODEL_OK.fullmatch(model):
            return "Dit model bestaat niet.", where
        paths, links, error = collect_docs(project, form)
        if error:
            return error, where
        text = with_links(form.get("tekst", ""), links)
        args = ["--next-phase"] if action == "fase" else ["--start"]
        if text:
            folder = bootstrap.base_dir(project) / "_vragen"
            folder.mkdir(parents=True, exist_ok=True)
            file = folder / f"{stamp()}.md"
            file.write_text(text, encoding="utf-8")
            args = args[:1] * (action == "fase") + ["--file", str(file)]
        return job(args + [x for path in paths for x in ("--doc", path)] + (["--model", model] if model else [])
                   + (["--issues"] if form.get("issues") else []))
    if stand != "vraag":
        return "Het voorstel wacht niet (meer) op jou.", where
    if action == "poort":
        return job(["--try-gate"])
    paths, links, error = collect_docs(project, form)
    if error:
        return error, where
    text = with_links(form.get("tekst", ""), links)
    # Een proef van de poort waarin iets zakte en die de sessie nog niet kent, gaat mee: ook zonder tekst.
    read = bootstrap.read_concept(outdir) if outdir else None
    trial = bootstrap.trial_of(state, read[0]) if read else None
    unsent = bool(trial) and not trial.get("gemeld") and any(not s["ok"] for s in trial["stappen"])
    if not text and not paths and not unsent:
        return "Schrijf een reactie of voeg een document toe.", where
    args = []
    if text or unsent:
        file = outdir / f"answer_{state.get('asks', 1)}.txt"
        file.write_text(text, encoding="utf-8")
        args += ["--answer-file", str(file)]
    return job(args + [x for path in paths for x in ("--doc", path)])


def do_approve(form: dict) -> tuple[str, str]:
    """De eigenaar keurt een stadium goed of trekt dat in. Geeft (foutmelding, adres van de epic) terug."""
    project, eid, nr = form.get("project", ""), form.get("id", ""), form.get("nr", "")
    if project not in projects() or not re.fullmatch(r"E-\d+", eid) or not re.fullmatch(r"\d{1,4}", nr):
        return "Deze epic of dit stadium bestaat niet.", ""
    ok, text = work.approve(load_profile(project), eid, int(nr), undo=bool(form.get("terug")))
    return ("" if ok else text), f"/epic?project={quote(project)}&id={quote(eid)}"


def do_commit(form: dict) -> tuple[str, str]:
    """Legt een geslaagd ticket vast. Geeft (uitvoer, adres van het ticket) terug."""
    project, ticket = form.get("project", ""), find_ticket(form.get("project", ""), form.get("naam", ""))
    if not ticket:
        return "Dit ticket bestaat niet.", ""
    v = view(project)
    if work.unlanded(project, ticket["id"]):
        # Samenvoegen kan de poort opnieuw draaien en de sessie erbij halen: dat loopt als opdracht op de achtergrond.
        args = ["commit", "--project", project, ticket["path"].relative_to(HOME).as_posix()]
        if form.get("bericht", "").strip():
            args += ["-m", form["bericht"].strip()]
        error, _ = start_job(project, f"commit-{ticket['id']}", args)
        return error or ("Het samenvoegen is gestart. Op de pagina van het ticket zie je onder 'Laatste uitvoer' "
                         "hoe het gaat."), ticket_url(project, ticket["path"].stem)
    text = capture(work.commit_ticket, v["profile"], ticket, v["states"][ticket["id"]], form.get("bericht", ""),
                   None, bool(form.get("force")))
    _commits.pop(project, None)
    return text, ticket_url(project, ticket["path"].stem)


def next_ticket_id(project: str) -> str:
    """Het eerstvolgende vrije nummer: T- plus één meer dan het hoogste nummer (id of bestandsnaam) in het project."""
    taken = [x.upper() for t in tickets(project) for x in (t["id"], t["path"].stem)]
    return work.next_id("T", taken)


def new_ticket_choices(project: str) -> dict:
    """Wat het formulier Ticket toevoegen per project laat kiezen: het volgende id, de epics met hun stadia, de
    labels die het profiel aan een starttrede koppelt en de tags met een dossier."""
    mine = tickets(project)
    found = []
    for e in work.epics(project):
        stadia = work.stages(e, [t for t in mine if t["epic"] == e["id"]], {})
        found.append({"id": e["id"], "titel": e["meta"].get("titel", ""),
                      "stadia": [{"nr": s["nr"], "titel": s["titel"]} for s in stadia]})
    try:
        route = load_profile(project).get("route") or []
    except (OSError, ValueError, SystemExit):
        route = []
    labels = list(dict.fromkeys(["bugfix", *(str(l) for rule in route for l in rule.get("labels") or [])]))
    tags = [str(t.get("naam") or t["slug"]) for t in knowledge.read_tags(project)["tags"]]
    return {"id": next_ticket_id(project), "epics": found, "labels": labels, "tags": tags}


NEW_TICKET_JS = r"""
const data = JSON.parse(document.getElementById('keuzes').textContent);
const proj = document.getElementById('n-project'), epic = document.getElementById('n-epic'),
      stad = document.getElementById('n-stadium');
function opties(sel, lijst, kies) {
  sel.replaceChildren(new Option('geen', ''));
  for (const [waarde, tekst] of lijst) sel.add(new Option(tekst, waarde, false, waarde === kies));
}
function stadia(kies) {
  const e = (data[proj.value] || {epics: []}).epics.find(x => x.id === epic.value);
  opties(stad, e ? e.stadia.map(s => [String(s.nr), s.nr + (s.titel ? ': ' + s.titel : '')]) : [], kies);
  stad.disabled = !e || !e.stadia.length;
}
function project(kies) {
  const d = data[proj.value] || {id: '', epics: [], labels: [], tags: []};
  document.getElementById('n-id').textContent = d.id;
  opties(epic, d.epics.map(e => [e.id, e.id + (e.titel ? ': ' + e.titel : '')]), kies);
  epic.disabled = !d.epics.length;
  vinkjes('n-labels', 'label', d.labels, 'Dit profiel koppelt geen labels aan een trede; hier doen labels dan niets.');
  vinkjes('n-tags', 'tag', d.tags, 'Dit project heeft nog geen dossiers.');
  stadia();
}
function vinkjes(id, naam, lijst, leeg) {
  const vak = document.getElementById(id);
  vak.replaceChildren();
  if (!lijst.length) { const s = document.createElement('small'); s.textContent = leeg; vak.append(s); return; }
  lijst.forEach((waarde, i) => {
    const l = document.createElement('label'), v = document.createElement('input');
    l.className = 'vinkje'; v.type = 'checkbox'; v.name = naam + '_' + i; v.value = waarde;
    l.append(v, ' ' + waarde); vak.append(l);
  });
}
proj.addEventListener('change', () => project());
epic.addEventListener('change', () => stadia());
"""


def picked_values(form: dict, name: str) -> set[str]:
    """De aangevinkte waarden van een groep vinkjes 'name_0', 'name_1', ... (het formulier houdt per naam één
    waarde over, dus elk vinkje heeft een eigen naam)."""
    return {str(v).strip() for k, v in form.items() if re.fullmatch(rf"{name}_\d+", k)}


def files_input(again: bool = False) -> str:
    """Het veld voor bijlagen bij een ticket. 'again': het formulier kwam terug met een fout, en een browser vult
    een bestandsveld nooit opnieuw in."""
    return ('<label>Bestanden bij dit ticket (mag leeg)<input type="file" name="documenten" multiple></label>'
            + ('<p class="bad"><small>Kies de bestanden opnieuw; die neemt het formulier niet mee na een fout.'
               "</small></p>" if again else "")
            + "<p><small>Een ontwerp, schermafbeelding, voorbeeld of log. De sessie die het ticket uitvoert krijgt ze "
            "te lezen en mag ze niet wijzigen. Ze komen in <code>tickets/&lt;project&gt;/bijlagen/&lt;id&gt;/</code>."
            "</small></p>")


def store_ticket_files(project: str, tid: str, files: list) -> list[Path]:
    """Bewaart geüploade bestanden bij een ticket (dezelfde map als bij een epic: planner.docs_dir)."""
    if not knowledge.ticket_files_dir(project, tid):
        raise SystemExit(f"{tid} kan geen naam van een map zijn.")
    return [planner.store_doc(project, tid, name, data) for name, data in files]


def page_new(values: dict, error: str = "") -> str:
    def val(key: str) -> str:
        return esc(values.get(key, ""))

    names = projects()
    chosen = values.get("project") if values.get("project") in names else (names[0] if names else "")
    choices = {p: new_ticket_choices(p) for p in names}
    mine = choices.get(chosen, {"id": "", "epics": [], "labels": [], "tags": []})
    options = "".join(f'<option{" selected" if p == chosen else ""}>{esc(p)}</option>' for p in names)

    def select(name: str, items: list[tuple[str, str]], picked: str) -> str:
        rows = "".join(f'<option value="{esc(v)}"{" selected" if v == picked else ""}>{esc(t)}</option>'
                       for v, t in items)
        return (f'<select name="{name}" id="n-{name}"{"" if items else " disabled"}>'
                f'<option value="">geen</option>{rows}</select>')

    epic = next((e for e in mine["epics"] if e["id"] == values.get("epic")), None)
    epics = [(e["id"], e["id"] + (f": {e['titel']}" if e["titel"] else "")) for e in mine["epics"]]
    stadia = [(str(s["nr"]), f"{s['nr']}" + (f": {s['titel']}" if s["titel"] else "")) for s in
              (epic["stadia"] if epic else [])]

    def boxes(name: str, items: list[str], empty: str) -> str:
        picked = picked_values(values, name)
        return "".join(f'<label class="vinkje"><input type="checkbox" name="{name}_{i}" value="{esc(x)}"'
                       f'{" checked" if x in picked else ""}> {esc(x)}</label>'
                       for i, x in enumerate(items)) or f"<small>{esc(empty)}</small>"

    labels = boxes("label", mine["labels"], "Dit profiel koppelt geen labels aan een trede; hier doen labels dan niets.")
    tags = boxes("tag", mine["tags"], "Dit project heeft nog geen dossiers.")
    areas = "".join(f'<label>{s}<textarea name="{s}" rows="5">\n{val(s)}</textarea></label>' for s in SECTIONS)
    # In een <script type="application/json"> mag geen '</' staan; json.dumps laat '<' anders gewoon staan.
    blob = json.dumps(choices, ensure_ascii=False).replace("</", "<\\/")
    return ((f'<p class="bad">{esc(error)}</p>' if error else "")
            + '<form method="post" action="/nieuw" enctype="multipart/form-data">'
            f'<label>Project<select name="project" id="n-project">{options}</select></label>'
            f'<p>Id: <b id="n-id">{esc(mine["id"])}</b></p>'
            f'<label>Titel<input name="titel" required value="{val("titel")}"></label>'
            f'<label>Epic{select("epic", epics, values.get("epic", ""))}</label>'
            f'<label>Stadium binnen de epic{select("stadium", stadia, values.get("stadium", ""))}</label>'
            "<label>Model" + model_select(all_models(), values.get("model", ""), "standaard uit het profiel")
            + "</label>"
            '<div class="keuzes"><b>Labels</b> <small>bepalen op welke trede van de modelladder het ticket '
            f'begint.</small><div id="n-labels">{labels}</div></div>'
            '<div class="keuzes"><b>Tags</b> <small>noemen een onderwerp met een dossier; de sessie krijgt dat '
            f'dossier te lezen.</small><div id="n-tags">{tags}</div></div>'
            "<style>.keuzes { margin: .6em 0 } .keuzes label.vinkje { display: inline-block; font-weight: normal; "
            "margin: .2em 1.2em .2em 0 } .keuzes label.vinkje input { width: auto; margin: 0 }</style>"
            f"{areas}{files_input(bool(error and values.get('_files')))}<button>Opslaan als concept</button></form>"
            f'<script type="application/json" id="keuzes">{blob}</script><script>{NEW_TICKET_JS}</script>')


def start_intake_quietly(project: str) -> None:
    """Na het aanmaken van een ticket: de intake begint vanzelf (als het doel en de acceptatie er staan). Lukt dat
    niet, dan staat het ticket er toch; zijn pagina toont dan de knop om de intake te starten."""
    try:
        run.start_intakes(load_profile(project))
    except (OSError, SystemExit) as exc:
        print(f"De intake van {project} startte niet: {exc}", file=sys.stderr)


def create_ticket(form: dict) -> tuple[str, str]:
    """Schrijft een nieuw ticket uit het sjabloon, met het eerstvolgende vrije id. Geeft (foutmelding, adres van
    het ticket) terug."""
    project = form.get("project", "")
    title = " ".join(form.get("titel", "").split())
    if project not in projects():
        return "Onbekend project.", ""
    if not title:
        return "Vul een titel in.", ""
    folder = HOME / "tickets" / project
    template = (HOME / "tickets" / "TEMPLATE.md").read_text(encoding="utf-8")
    epic, stage = form.get("epic", "").strip(), form.get("stadium", "").strip()
    if epic and not any(e["id"] == epic for e in work.epics(project)):
        return f"Epic {epic} bestaat niet in {project}.", ""
    if stage and not (epic and re.fullmatch(r"\d{1,4}", stage)):
        return "Een stadium is een nummer en hoort bij een epic; kies ook de epic.", ""
    model = form.get("model", "").strip()
    if model and not MODEL_OK.fullmatch(model):
        return "Dit is geen naam van een model.", ""
    known = new_ticket_choices(project)
    labels = [x for x in known["labels"] if x in picked_values(form, "label")]
    tags = [x for x in known["tags"] if x in picked_values(form, "tag")]
    folder.mkdir(parents=True, exist_ok=True)
    # Twee keer tegelijk opslaan kan hetzelfde nummer opleveren: wie als tweede schrijft, neemt het volgende.
    for _ in range(20):
        tid = next_ticket_id(project)
        target = folder / f"{tid}.md"
        if not ID_OK.fullmatch(tid) or target.resolve().parent != folder.resolve():
            return "Het ticket zou buiten de ticketmap van het project komen.", ""
        text = template
        head = {"id": tid, "titel": title, "labels": ", ".join(labels), "tags": ", ".join(tags),
                "epic": epic, "stadium": stage, "model": model, "status": "concept"}
        for key, value in head.items():
            text, hits = re.subn(rf"(?m)^{key}:.*$", lambda m: f"{key}: {value}".rstrip(), text, count=1)
            if not hits:
                return f"Het sjabloon tickets/TEMPLATE.md heeft geen regel '{key}:'.", ""
        for name in SECTIONS:
            body = "\n".join(form.get(name, "").splitlines()).strip()
            if not body:
                continue
            # De tekst komt onder de kop en de toelichting uit het sjabloon.
            text, hits = re.subn(rf"(?ms)^(## {name}[ \t]*\n(?:<!--.*?-->[ \t]*\n)?)",
                                 lambda m: m.group(1) + body + "\n", text, count=1)
            if not hits:
                text = text.rstrip("\n") + f"\n\n## {name}\n{body}\n"
        try:
            with target.open("x", encoding="utf-8") as handle:
                handle.write(text)
        except FileExistsError:
            continue
        try:
            store_ticket_files(project, tid, form.get("_files") or [])
        except (OSError, SystemExit):
            # Het ticket staat er al; nog eens opslaan zou een tweede maken. De pagina ervan meldt het.
            start_intake_quietly(project)
            return "", ticket_url(project, tid) + "&bijlagen=mislukt"
        start_intake_quietly(project)
        return "", ticket_url(project, tid)
    return "Er is geen vrij nummer gevonden; probeer het opnieuw.", ""


def set_ready(ticket: dict) -> str:
    """Zet 'status: klaar' in de kop van het ticket; de rest van het bestand blijft byte voor byte gelijk."""
    if other_problems(ticket):
        return "Dit ticket heeft nog andere punten die uitvoeren tegenhouden."
    with ticket["path"].open(encoding="utf-8", newline="") as handle:
        text = handle.read()
    text, hits = re.subn(r"\A(\s*---[ \t]*\r?\n(?:(?!---)[^\n]*\n)*?status:)[^\r\n]*", r"\1 klaar", text, count=1)
    if not hits:
        return "De kop van het ticket heeft geen regel 'status:'."
    with ticket["path"].open("w", encoding="utf-8", newline="") as handle:
        handle.write(text)
    return ""


def answer_open_questions(path: Path, answers: list[tuple[str, str]]) -> None:
    """Zet de antwoorden onder '## Antwoorden van de eigenaar' en haalt die vragen uit '## Open vragen'.
    Een vraag is een regel zoals open_questions() hem geeft; regels in een <!-- --> blijven staan. De regeleinden
    van het bestand blijven zoals ze waren."""
    with path.open(encoding="utf-8", newline="") as handle:
        text = handle.read()
    nl = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines()

    def heading(title: str):
        return next((i for i, line in enumerate(lines) if re.fullmatch(rf"##\s+{re.escape(title)}\s*", line, re.I)),
                    None)

    def section_end(start: int) -> int:
        return next((i for i in range(start + 1, len(lines)) if re.match(r"##\s", lines[i])), len(lines))

    done = {q for q, _ in answers}
    at = heading("open vragen")
    if at is not None:
        keep, comment = [], False
        for line in lines[at + 1:section_end(at)]:
            if not comment and line.strip() in done:
                continue
            keep.append(line)
            if "<!--" in line or "-->" in line:
                comment = line.rfind("<!--") > line.rfind("-->")
        lines[at + 1:section_end(at)] = keep
    entries = []
    for question, answer in answers:
        entries.append("- Vraag: " + re.sub(r"^[-*]\s+", "", question))
        said = [line.rstrip() for line in answer.strip().splitlines()]
        entries.append("  Antwoord: " + said[0])
        entries += ["  " + line if line else "" for line in said[1:]]     # ingesprongen: nooit een nieuwe '## '-kop
    own = heading(ANSWERS)
    if own is not None:
        end = section_end(own)
        while end > own + 1 and not lines[end - 1].strip():
            end -= 1
        lines[end:end] = entries
    else:
        at = heading("open vragen")
        at = len(lines) if at is None else at
        lines[at:at] = [f"## {ANSWERS}", *entries, ""]
    with path.open("w", encoding="utf-8", newline="") as handle:
        handle.write(nl.join(lines) + nl)


def do_open_questions(form: dict) -> tuple[str, str]:
    """De antwoorden op de open vragen van een ticket, vanaf de pagina van het ticket; daarna eventueel op klaar."""
    project, ticket = form.get("project", ""), find_ticket(form.get("project", ""), form.get("naam", ""))
    if not ticket:
        return "Dit ticket bestaat niet.", ""
    procs, _ = processes(fresh=True)
    if is_busy(project, ticket["id"], procs) or work.intake_running(project, ticket["id"]) or \
            any(p["project"] == project and p["ticket"] == ticket["id"] and p["command"] == "intake" for p in procs):
        return "Er loopt nu een sessie op dit ticket; wacht tot die klaar is.", ""
    current, answers = open_questions(ticket), []
    for key in sorted((k for k in form if re.fullmatch(r"vraag\d+", k)), key=lambda k: int(k[5:])):
        question, answer = form[key].strip(), form.get("antwoord" + key[5:], "").strip()
        if answer and question in current and question not in (q for q, _ in answers):
            answers.append((question, answer))
    if not answers:
        return "Je vulde bij geen enkele vraag die nog open staat een antwoord in.", ""
    answer_open_questions(ticket["path"], answers)
    if form.get("opnieuw"):
        # Nog een ronde: dezelfde sessie van de intake leest de antwoorden en vraagt alleen wat dan nog open is.
        work.set_header(ticket["path"], "intake", INTAKE_DUE)
        said = run.start_intakes(load_profile(project))
        if said and not said.startswith("loopt al"):
            return f"De antwoorden staan in het ticket, maar de intake {said}.", ""
    elif form.get("klaar"):
        after = parse_ticket(ticket["path"])
        if not other_problems(after):
            error = set_ready(after)
            if error:
                return error, ""
    return "", ticket_url(project, ticket["path"].stem)


# --- het gesprek van een run -------------------------------------------------------------------------------------

ANSWER_STATE = {"done": ("klaar", "ok"), "blocked": ("geblokkeerd", "bad"), "question": ("vraag aan jou", "busy"),
                "aborted": ("afgebroken", "bad"), "permission": ("vraagt toestemming", "busy"), "briefing": ("verkenning", "busy"), "plan": ("conceptplan", "ok")}
_talks: dict = {}


def rich(text: str) -> str:
    """Tekst van een sessie als HTML: codeblokken, `code`, **vet** en koppen; de rest blijft zoals geschreven."""
    out = []
    for i, part in enumerate(re.split(r"```[^\n]*\n?(.*?)(?:```|\Z)", text, flags=re.S)):
        if i % 2:
            out.append(f"<pre>{esc(part.rstrip())}</pre>")
            continue
        part = esc(part)
        part = re.sub(r"`([^`\n]+)`", r"<code>\1</code>", part)
        part = re.sub(r"\*\*([^*\n]+)\*\*", r"<b>\1</b>", part)
        out.append(re.sub(r"(?m)^#{1,4} +(.+)$", r"<b>\1</b>", part))
    return f'<div class="tekst">{"".join(out).strip()}</div>'


def tool_html(item: dict) -> str:
    """Eén stap van een sessie: de tool en waar hij op werkt, met de invoer en uitvoer om open te klappen."""
    name, data, result = item["name"], item["input"], item["result"]
    shown = " · ".join(name.split("__")[1:]) if name.startswith("mcp__") else name
    brief = item["brief"].replace("\n", " ")
    if item.get("open"):
        dot, after = '<span class="stip busy puls">●</span>', "loopt..."
    else:
        lines = [l for l in (result or "").splitlines() if l.strip()]
        after = (lines[0][:160] + (f"  (+{len(lines) - 1} regels)" if len(lines) > 1 else "")) if lines else \
            ("geen uitvoer" if result is not None else "geen uitvoer bewaard")
        dot = f'<span class="stip {"bad" if item["error"] else "ok"}">●</span>'
    if name == "Edit" and isinstance(data.get("old_string"), str) and isinstance(data.get("new_string"), str):
        detail = diff_lines("\n".join(["-" + l for l in data["old_string"].splitlines()]
                                      + ["+" + l for l in data["new_string"].splitlines()]), 12_000)
    elif name == "Write" and isinstance(data.get("content"), str):
        detail = diff_lines("\n".join("+" + l for l in data["content"].splitlines()), 12_000)
    else:
        text = json.dumps(data, indent=1, ensure_ascii=False)
        detail = f'<pre class="wrap">{esc(text[:6000])}</pre>' if len(data) > 1 or len(brief) > 160 else ""
    if result:
        more = "\n... (ingekort)" if len(result) > 6000 else ""
        detail += f'<pre class="wrap{" bad" if item["error"] else ""}">{esc(result[:6000] + more)}</pre>'
    return (f'<details class="g-tool" id="g-{esc(item["id"])}"><summary>{dot}<div><b>{esc(shown)}</b> '
            f'<code>{esc(brief[:160])}{"..." if len(brief) > 160 else ""}</code>'
            f'<span class="gevolg">⎿ {esc(after)}</span></div></summary>{detail}</details>')


def answer_html(data: dict) -> str:
    """Het gestructureerde antwoord van een sessie: haar uitkomst, samenvatting en vragen."""
    label, cls = ANSWER_STATE.get(str(data.get("status")), (str(data.get("status") or ""), ""))
    out = ["<small>Antwoord van de sessie" + (f': <b class="{cls}">{esc(label)}</b>' if label else "") + "</small>"]
    asked = [str(q) for q in data.get("questions") or [] if str(q).strip()] \
        if isinstance(data.get("questions"), list) else []
    if data.get("status") == "briefing" or isinstance(data.get("verkenning"), dict):
        out.append(briefing_html(data.get("verkenning") or {}, asked))     # de verkenning van de planner
        return f'<div class="g-antwoord">{"".join(out)}</div>'
    if data.get("status") == "plan" and isinstance(data.get("tasks"), list):
        out.append(plan_html(data))                                         # het (concept)plan van de planner
        return f'<div class="g-antwoord">{"".join(out)}</div>'
    if data.get("summary"):
        out.append(rich(str(data["summary"])))
    if data.get("reason"):
        out.append("<small>Reden</small>" + rich(str(data["reason"])))
    asked = [str(q) for q in data.get("questions") or [] if str(q).strip()] \
        if isinstance(data.get("questions"), list) else []
    if asked:
        out.append("<ol>" + "".join(f"<li>{rich(q)}</li>" for q in asked) + "</ol>")
    asked_files = [x for x in data.get("permissions") or [] if isinstance(x, dict)] \
        if isinstance(data.get("permissions"), list) else []
    if asked_files:
        out.append("<small>Vraagt toestemming voor</small><ul>" + "".join(
            f"<li><code>{esc(str(x.get('file', '')))}</code>: {esc(str(x.get('change', '')))}"
            f"<br><small>Waarom: {esc(str(x.get('reason', '')))}</small></li>" for x in asked_files) + "</ul>")
    rest = {k: v for k, v in data.items()
            if k not in ("status", "summary", "reason", "questions", "permissions") and v not in ("", [], None)}
    if rest:
        out.append(f'<pre class="wrap">{esc(json.dumps(rest, indent=1, ensure_ascii=False)[:8000])}</pre>')
    return f'<div class="g-antwoord">{"".join(out)}</div>'


def span(seconds) -> str:
    """Een duur in seconden, kort: '41 s' of '12 min 05 s'."""
    seconds = max(0, int(seconds or 0))
    return f"{seconds // 60} min {seconds % 60:02d} s" if seconds >= 60 else f"{seconds} s"


def since(start) -> str:
    """Een duur die doorloopt: de pagina telt zelf verder vanaf 'start' (zie tel in CHAT)."""
    return f'<span data-sinds="{float(start or 0):.0f}">{span(time.time() - float(start or 0))}</span>'


GATE_MARK = {gate.PASSED: ("✓", "ok"), gate.FAILED: ("✗", "bad"), gate.BROKEN: ("✗", "bad"),
             gate.BUSY: ("●", "busy puls"), gate.SKIPPED: ("–", "muted"), gate.KNOWN: ("!", "busy")}


def gate_items(rows: list[dict], state: str, ident: str) -> str:
    """De onderdelen van een poortstap (bijv. de controles): hoeveel er klaar zijn, een balk en de stand per onderdeel."""
    total = len(rows)
    good = sum(r["state"] == gate.PASSED for r in rows)
    bad = [r for r in rows if r["state"] == gate.FAILED]
    now = next((r["name"] for r in rows if r["state"] == gate.BUSY), "")
    head = (f"{good + len(bad)} van {total} klaar" + (f', <span class="bad">{len(bad)} gezakt</span>' if bad else "")
            + (f" · nu: <b>{esc(now)}</b>" if now else ""))
    chips = []
    for row in rows:
        mark, cls = {gate.PASSED: ("✓", "ok"), gate.FAILED: ("✗", "bad"), gate.BUSY: ("●", "nu")}.get(
            row["state"], ("↻" if row.get("again") else "○", "wacht"))
        tip = row.get("note") or ("geslaagd bij herhaling" if row.get("again") and row["state"] == gate.PASSED
                                  else "wordt herhaald" if row.get("again") else row["state"])
        chips.append(f'<span class="p-item {cls}" title="{esc(tip)}">{mark} {esc(row["name"])}</span>')
    body = f'<div class="p-items">{"".join(chips)}</div>'
    if state == gate.PASSED:
        # Een stap die slaagde: de onderdelen staan er nog, ingeklapt.
        return f'<details id="g-{esc(ident)}"><summary>{head}</summary>{body}</details>'
    fails = "".join(f'<div class="p-fout bad">✗ {esc(r["name"])}: {esc(r["note"])}</div>' for r in bad if r.get("note"))
    bar = (f'<div class="p-balk"><i class="ok" style="width:{100 * good / total:.1f}%"></i>'
           f'<i class="bad" style="width:{100 * len(bad) / total:.1f}%"></i></div>')
    return f'<div class="p-tel">{head}</div>{bar}{fails}{body}'


def gate_html(item: dict) -> str:
    """De poort van een run, live: per stap of hij wacht, loopt, slaagde of zakte, en wat er nog komt."""
    steps, guard, secrets = item["steps"], item.get("protected"), item.get("secrets")
    at = next((i for i, s in enumerate(steps) if s["state"] == gate.BUSY), None)
    if item["live"]:
        where = (f"stap {at + 1} van {len(steps)}: {esc(steps[at]['name'])}" if at is not None else
                 "beschermde bestanden" if guard and guard["state"] == gate.BUSY else
                 "geheimen" if secrets and secrets["state"] == gate.BUSY else "rondt af")
        head, cls = f'<b>Poort</b> <span class="busy">draait</span> · {where} · {since(item["start"])}', ""
    elif item["broken"]:
        head, cls = '<b class="bad">Poort afgebroken</b> · de run stopte terwijl de poort draaide', " bad"
    else:
        took = span((item.get("end") or item["start"]) - item["start"])
        failed = "beschermde bestanden" if guard and guard["state"] == gate.FAILED else \
            "geheimen" if secrets and secrets["state"] == gate.FAILED else \
            next((s["name"] for s in steps if s["state"] == gate.FAILED), "")
        head, cls = (f'<b class="ok">Poort geslaagd</b> · {took}', " ok") if item.get("ok") else \
            ('<b class="bad">Poort gezakt</b>' + (f" op {esc(failed)}" if failed else "") + f" · {took}", " bad")
    rows = []
    if guard:
        mark, mcls = GATE_MARK.get(guard["state"], ("○", "muted"))
        text = {gate.PASSED: "ongewijzigd", gate.BUSY: "worden gecontroleerd"}.get(guard["state"], "gewijzigd")
        found = "".join(f'<div class="p-fout bad">{esc(v)}</div>' for v in guard.get("found") or [])
        rows.append(f'<div class="p-stap"><span class="stip {mcls}">{mark}</span><div><b>beschermde bestanden</b> '
                    f'· {text}{found}</div></div>')
    if secrets:
        mark, mcls = GATE_MARK.get(secrets["state"], ("○", "muted"))
        text = {gate.PASSED: "geen gevonden", gate.BUSY: "worden gezocht"}.get(secrets["state"], "gevonden")
        found = "".join(f'<div class="p-fout bad">{esc(v)}</div>' for v in secrets.get("found") or [])
        rows.append(f'<div class="p-stap"><span class="stip {mcls}">{mark}</span><div><b>geheimen</b> '
                    f'· {text}{found}</div></div>')
    for step in steps:
        state = step["state"]
        mark, mcls = GATE_MARK.get(state, ("○", "muted"))
        bits = [state]
        if state == gate.BUSY and step.get("start"):
            bits.append(since(step["start"]))
        elif state in (gate.PASSED, gate.FAILED, gate.KNOWN) and step.get("seconds") is not None:
            bits.append(span(step["seconds"]))
        if state in (gate.FAILED, gate.KNOWN) and step.get("rc") is not None:
            bits.append(f"code {step['rc']}")
        if step.get("log") and item.get("dir"):
            try:
                rel = (Path(item["dir"]) / step["log"]).relative_to(RUNS).as_posix()
                bits.append(f'<a href="/runs/{quote(rel)}" target="_blank">log</a>')
            except ValueError:
                pass
        note = f'<br><small>{esc(step["note"])}</small>' if step.get("note") else ""
        parts = gate_items(step["items"], state, f'{item.get("id", item.get("prefix", ""))}-{step["name"]}') \
            if step.get("items") else ""
        rows.append(f'<div class="p-stap{" wacht" if state in (gate.WAIT, gate.UNRUN, gate.SKIPPED) else ""}">'
                    f'<span class="stip {mcls}">{mark}</span><div><b>{esc(step["name"])}</b> · {" · ".join(bits)}'
                    f"{note}{parts}</div></div>")
    mode = f'<small>{esc(item["mode"])}</small>' if item.get("mode") else ""
    return f'<div class="g-poort{cls}"><div>{head}</div>{mode}{"".join(rows)}</div>'


def gate_line(folder: Path | None) -> str:
    """Eén regel over de poort die nu in deze logmap draait; leeg als er geen draait."""
    paths = sorted(folder.glob(f"*{gate.PROGRESS}"), key=lambda p: p.stat().st_mtime) if folder else []
    data = gate.read_progress(paths[-1], work.alive) if paths else None
    if not data or not data["live"]:
        return ""
    steps = data["steps"]
    at = next((i for i, s in enumerate(steps) if s["state"] == gate.BUSY), None)
    if at is None:
        return "de poort draait"
    rows = steps[at].get("items") or []
    done = sum(r["state"] in (gate.PASSED, gate.FAILED) for r in rows)
    return (f"de poort draait: stap {at + 1} van {len(steps)}, {steps[at]['name']}"
            + (f" ({done} van {len(rows)} klaar)" if rows else ""))


def chat_item(item: dict) -> str:
    kind = item["kind"]
    if kind == "gate":
        return gate_html(item)
    if kind == "start":
        model = item["model"] + (f" ({item['effort']})" if item["model"] and item["effort"] else "")
        label = "Sessie" if not item["known"] else ("De sessie gaat verder" if item["resume"] else "Nieuwe sessie")
        bits = [label, model, when(item["time"])]
        return f'<div class="g-start">{esc(" · ".join(b for b in bits if b))}</div>'
    if kind == "prompt":
        return f'<div class="g-van"><small>Harness</small><div class="kort">{rich(item["text"])}</div></div>'
    if kind == "owner":
        label = "Jij · " + item["what"] + (" · wacht tot de sessie het leest" if item.get("waiting") else
                                           " · niet afgeleverd: de sessie was al klaar" if item.get("late") else "")
        return (f'<div class="g-van jij{" wacht" if item.get("waiting") or item.get("late") else ""}">'
                f'<small>{esc(label)}</small>'
                f'{rich(item["text"])}</div>')
    if kind == "text":
        return f'<div class="g-zegt"><span class="stip">●</span>{rich(item["text"])}</div>'
    if kind == "thinking":
        return (f'<details class="g-tool" id="g-{esc(item["id"])}"><summary><span class="stip">●</span>'
                f'<div class="muted">Denkt na</div></summary><pre class="wrap">{esc(item["text"][:6000])}</pre></details>')
    if kind == "tool":
        return tool_html(item)
    if kind == "answer":
        return answer_html(item["data"])
    if kind == "result":
        bits = [f"{item['turns']} beurten", f"$ {item['cost']:.3f}", f"{item['seconds'] // 60} min {item['seconds'] % 60} s"]
        return (f'<div class="g-meta">{esc(" · ".join(bits))}'
                + (f'<br><span class="bad">{esc(item["error"])}</span>' if item["error"] else "") + "</div>")
    if kind == "note":
        cls = {True: " ok", False: " bad"}.get(item.get("ok"), "")
        return (f'<div class="g-note{cls}"><b>{esc(item["title"])}</b>'
                + (f"<pre class=\"wrap\">{esc(item['text'])}</pre>" if item["text"] else "") + "</div>")
    if kind == "old":
        return ('<div class="g-note">Deze sessie is gestart voordat het gesprek werd meegeschreven: alleen haar '
                "eindantwoord is bewaard."
                + (" Ze loopt nog. Wat ze doet is hier niet te zien, en berichten kan ze niet ontvangen."
                   if item["running"] else "") + "</div>")
    if kind == "busy":
        text = ("De harness is bezig: de poort draait, of de volgende sessie wordt klaargezet..."
                if item.get("between") else "De sessie is bezig...")
        return (f'<div class="g-bezig"><span class="stip busy puls">●</span><div>{esc(text)}'
                + (f"<br><small>{esc(item['text'])}</small>" if item.get("text") else "") + "</div></div>")
    return ""


def chat_target(query: dict) -> dict | None:
    """Het gesprek waar een verzoek om vraagt: dat van een ticket (naam) of van de planner van een epic (epic).
    'run' kiest een eerdere run; de naam wordt alleen vergeleken met de mappen die er zijn."""
    project = query.get("project", "")
    if project not in projects():
        return None
    ticket, epic = None, query.get("epic", "")
    if re.fullmatch(r"E-\d+", epic):
        ident, name = epic, epic
        runs = sorted(d for d in (RUNS / project / "_plan" / epic).glob("[0-9]*") if d.is_dir())
        every = runs
    else:
        ticket = find_ticket(project, query.get("naam", ""))
        if not ticket:
            return None
        ident, name = ticket["id"], ticket["path"].stem
        runs = work.run_dirs(project, ident)
        every = sorted((d for d in (RUNS / project / ident).glob("*") if d.is_dir()), key=lambda d: d.name[-15:])
    chosen = next((d for d in every if d.name == query.get("run")), runs[-1] if runs else (every[-1] if every else None))
    return {"project": project, "ident": ident, "name": name, "ticket": ticket, "dirs": every, "dir": chosen,
            "latest": bool(runs) and chosen == runs[-1]}


def chat_mode(target: dict) -> tuple[bool, str, str, str]:
    """Of de run nu loopt, of je kunt typen ('bericht', 'antwoord' of 'uit'), de uitleg daarbij en de stand."""
    project, ident, folder = target["project"], target["ident"], target["dir"]
    if not folder:
        return False, "uit", ("Nog geen sessie. Voer het ticket uit; dan zie je hier wat de sessie doet en kun je "
                              "haar een bericht sturen."), ""
    mine = bool(work.lock_of(project, ident) and target["latest"])
    live = mine or chat.running(folder)
    state = work.read_state(folder).get("status", "")
    until = work.read_state(folder).get("limit_until") if state == "limiet" else None
    stand = ('<span class="busy">wacht op de gebruikslimiet tot '
             + esc(datetime.datetime.fromtimestamp(until).strftime("%H:%M")) + "</span>") if live and until else \
        state_html("bezig") if live else (
        state_html("wacht op antwoord") if state == "vraag" else
        state_html("wacht op toestemming") if state == "toestemming" else esc(state))
    if not target["latest"]:
        return live, "uit", "Dit is een eerdere run; typen kan alleen bij de laatste.", stand
    if live and not target["ticket"]:
        return live, "uit", ("De planner leest onderweg geen berichten. Komt hij terug met zijn verkenning of "
                             "plan, dan reageer je hier of op de pagina van de epic."), stand
    if mine and chat.has_stream(folder):
        return live, "bericht", ("De sessie leest je bericht na de stap waar ze nu mee bezig is. "
                                 "Enter verstuurt, Shift+Enter is een nieuwe regel."), stand
    if live:
        return live, "uit", ("Deze run kan geen berichten ontvangen: hij is gestart voordat dat kon, of het is een "
                             "intake. Bij de volgende run kan het."), stand
    if work.waiting(project, ident):
        if not target["ticket"]:
            return live, "antwoord", ("De planner wacht op je reactie; wat je hier typt gaat naar hem toe. "
                                      "Documenten toevoegen, het plan laten schrijven of het goedkeuren doe je op "
                                      "de pagina van de epic."), stand
        return live, "antwoord", "De sessie wacht op je antwoord en gaat daarna verder in hetzelfde gesprek.", stand
    if not target["ticket"]:
        return live, "uit", "De planner is klaar; er loopt nu geen sessie.", stand
    if work.waiting_permission(project, ident):
        return live, "uit", ("De sessie wacht op je toestemming voor een beschermd bestand. Kies bovenaan de pagina "
                             "van het ticket Sta toe en ga verder, of Weiger."), stand
    left = len(chat.pending(folder))
    return live, "uit", ((f"{left} bericht{'en' if left != 1 else ''} kwam te laat: de sessie was al klaar. " if left else "")
                         + "Er loopt nu geen sessie. Staat er iets verkeerd, pas dan het ticket aan en voer het "
                         "opnieuw uit."), stand


def chat_data(query: dict) -> dict | None:
    """Wat de pagina ophaalt: de onderdelen die erbij kwamen sinds 'vanaf', het eind dat nog kan veranderen, en
    of je kunt typen."""
    target = chat_target(query)
    if not target:
        return None
    folder = target["dir"]
    live, mode, hint, stand = chat_mode(target)
    parts, fixed = [], 0
    if folder:
        watched = [p for pattern in ("*.prompt.md", "*.stream.jsonl", "*.claude.json", "notes.jsonl", "messages*")
                   for p in folder.glob(pattern)] + gate.watched(folder)
        key =(str(folder), live, tuple(sorted((p.name, p.stat().st_size, p.stat().st_mtime_ns) for p in watched)))
        if _talks.get(str(folder), (None,))[0] != key:
            items = chat.timeline(folder, live)
            if len(_talks) > 40:
                _talks.clear()
            _talks[str(folder)] = (key, [chat_item(i) for i in items], chat.stable(items))
        _, parts, fixed = _talks[str(folder)]
    run_name = folder.name if folder else ""
    try:
        since = max(0, int(query.get("vanaf", "0")))
    except ValueError:
        since = 0
    # De pagina kent een andere run, of meer dan er nu vaststaat: dan begint ze opnieuw.
    again = query.get("ken", "") != run_name or since > fixed
    since = 0 if again else since
    return {"run": run_name, "opnieuw": again or since == 0, "vast": fixed, "nieuw": parts[since:fixed],
            "staart": "".join(parts[fixed:]), "modus": mode, "uitleg": hint, "stand": stand}


def chat_panel(target: dict, run_name: str = "", link: bool = True) -> str:
    """Het vak met het gesprek. De inhoud haalt de pagina zelf op (CHAT), zodat ze live meeloopt."""
    key = "epic" if not target["ticket"] else "naam"
    base = f"project={quote(target['project'])}&{key}={quote(target['name'])}" + (f"&run={quote(run_name)}" if run_name else "")
    return (f'<aside id="gesprek" data-src="/gesprek/stand?{esc(base)}" data-project="{esc(target["project"])}" '
            f'data-naam="{esc(target["name"])}"><div class="g-kop"><b>Gesprek</b><span class="g-stand"></span>'
            + (f'<a href="/gesprek?{esc(base)}">alleen het gesprek</a>' if link else "") + "</div>"
            '<div class="g-log"><div class="g-vast"></div><div class="g-staart"></div></div>'
            '<form class="g-typ"><textarea name="tekst" rows="3" disabled></textarea><div class="g-onder">'
            '<small class="g-uitleg"></small><button disabled>Verstuur</button></div><p class="bad g-fout"></p>'
            "</form></aside>")


def page_chat(target: dict, run_name: str) -> str:
    """De pagina met alleen het gesprek: terug naar het ticket of de epic, en de andere runs."""
    project, name = target["project"], target["name"]
    back = (f'<a href="{ticket_url(project, name)}">Terug naar het ticket</a>' if target["ticket"]
            else f'<a href="/epic?project={quote(project)}&id={quote(name)}">Terug naar de epic</a>')
    key = "epic" if not target["ticket"] else "naam"
    links = []
    for d in reversed(target["dirs"]):
        text = ("intake " if d.name.startswith("intake") else "") + when(d.name[-15:])
        state = work.read_state(d).get("status", "")
        text += f" ({state})" if state else ""
        links.append(f"<b>{esc(text)}</b>" if d == target["dir"] else
                     f'<a href="/gesprek?project={quote(project)}&{key}={quote(name)}&run={quote(d.name)}">{esc(text)}</a>')
    return f"<p>{back}" + (" · runs: " + " · ".join(links) if links else "") + "</p>"


def do_message(form: dict) -> tuple[str, str]:
    """Een bericht van de eigenaar aan de lopende sessie van een ticket."""
    target, text = chat_target(form), form.get("tekst", "").strip()
    if not target or not target["ticket"]:
        return "Dit ticket bestaat niet.", ""
    if not text:
        return "Typ een bericht.", ""
    _, mode, hint, _ = chat_mode(target)
    if mode != "bericht":
        return ("Deze sessie wacht op je antwoord; gebruik het antwoordformulier." if mode == "antwoord" else hint), ""
    chat.post_message(target["dir"], text)
    return "", ticket_url(target["project"], target["name"])


# --- logmappen bekijken ----------------------------------------------------------------------------------------

# --- vragen stellen (ask.py) -----------------------------------------------------------------------------------

def ask_url(project: str = "", epic: str = "", conv: str = "") -> str:
    parts = ([f"project={quote(project)}"] if project else []) + ([f"epic={quote(epic)}"] if epic else []) \
        + ([f"gesprek={quote(conv)}"] if conv else [])
    return "/vraag" + ("?" + "&".join(parts) if parts else "")


def ask_target(values: dict) -> tuple[str, str, str]:
    """(project, epic, foutmelding) uit de adresregel of het formulier; beide leeg = de harness zelf."""
    project, epic = values.get("project", ""), values.get("epic", "").upper()
    if project and project not in projects():
        return "", "", "Onbekend project."
    if epic and not (project and re.fullmatch(r"E-\d+", epic) and any(e["id"] == epic for e in work.epics(project))):
        return "", "", "Deze epic bestaat niet."
    return project, epic, ""


def proposals_html(project: str, epic: str, folder: Path, conv: str) -> str:
    """De tickets die de sessie voorstelde, elk met de knop die er een echt ticket van maakt."""
    items = ask.proposals(folder)
    if not items:
        return ""
    out = ["<h2>Voorgestelde tickets</h2><p><small>Een voorstel is nog geen ticket. Met <i>Maak ticket</i> schrijft "
           "de harness het bij de epic, met status concept; daarna bekijk en pas je het aan zoals elk ticket.</small></p>"]
    for p in items:
        meta = [f"stadium {p['stadium']}" if p.get("stadium") else "",
                "na " + ", ".join(p["na"]) if p.get("na") else "", p.get("soort", ""), p.get("omvang", "")]
        body = "".join(f"<p><b>{name}</b><br>{esc(str(p.get(key) or ''))}</p>"
                       for name, key in (("Doel", "doel"), ("Acceptatie", "acceptatie"),
                                         ("Geraakte bestanden", "geraakte_bestanden"), ("Buiten scope", "buiten_scope"))
                       if p.get(key))
        if p.get("ticket"):
            action = (f'<p class="ok">Ticket <a href="{ticket_url(project, p["ticket"])}">{esc(p["ticket"])}</a> is '
                      "aangemaakt.</p>")
        else:
            action = (f'<form method="post" action="/vraag/ticket">'
                      + hidden(project=project, epic=epic, gesprek=conv, voorstel=p["id"])
                      + "<button>Maak ticket</button></form>")
        out.append(f'<details class="taak" id="v-{esc(p["id"])}"><summary><b>{esc(p["id"])}</b>: {esc(p["titel"])} '
                   f"<small>{esc(' · '.join(x for x in meta if x))}</small></summary>{body}</details>{action}")
    return "".join(out)


def usd(value) -> str:
    """Een bedrag; onder een cent met drie decimalen, anders lijkt een vraag op Haiku gratis."""
    amount = float(value or 0)
    return f"${amount:.3f}" if 0 < amount < 0.01 else f"${amount:.2f}"


def reply_html(project: str, text: str) -> str:
    """Een antwoord van een vraagsessie: Markdown zoals md_html, plus codeblokken tussen ```."""
    out = []
    for i, part in enumerate(re.split(r"```[^\n]*\n?(.*?)(?:```|\Z)", text, flags=re.S)):
        out.append(f"<pre>{esc(part.rstrip())}</pre>" if i % 2 else md_html(project, part))
    return "".join(out)


def page_ask(values: dict) -> tuple[str, str, bool]:
    """(titel, inhoud, verversen): een gesprek op het niveau uit de adresregel, of het begin van een nieuw."""
    project, epic, bad = ask_target(values)
    if bad:
        return "Vragen", f'<p class="bad">{esc(bad)}</p>', False
    level, conv = ask.level_of(project, epic), values.get("gesprek", "")
    folder = ask.find(project, conv) if conv else None
    state = ask.load(folder) if folder else {}
    if folder and (state.get("niveau") != level or (state.get("epic") or "") != epic):
        folder, state = None, {}
    busy = bool(folder) and ask.busy(state)
    try:
        profile = load_profile(project) if project else {}
    except SystemExit:
        profile = {}
    conf = ask.settings(profile)
    where = ["de harness" if level == "harness" else f'<a href="{ask_url()}">de harness</a>']
    for name in projects():
        where.append(f"<b>{esc(name)}</b>" if name == project and level == "project" else
                     f'<a href="{ask_url(name)}">{esc(name)}</a>')
    out = ["<p><small>Vraag over: " + " · ".join(where) + "</small></p>"]
    if level == "harness":
        title = "Vraag over de harness"
        out.append("<p>Hoe werkt iets in de harness, welke opdracht, pagina of instelling gebruik je, hoe pak je iets "
                   "aan. De sessie zoekt het op in de README en leest zo nodig de code van de harness.</p>")
    elif level == "project":
        title = f"Vraag over {project}"
        epics = work.epics(project)
        out.append(f"<p>Over de blauwdruk, de epics, de tickets en de runs van {esc(project)}: wat er gepland is, wat "
                   "er gebouwd is, wat er misging en waarom. De sessie kan ook de code in de projectmap lezen.</p>"
                   + ("<p><small>Over één epic, en om tickets te laten voorstellen: "
                      + " · ".join(f'<a href="{ask_url(project, e["id"])}">{esc(e["id"])}</a>' for e in epics)
                      + "</small></p>" if epics else ""))
    else:
        found = next((e for e in work.epics(project) if e["id"] == epic), None)
        title = f"Vraag over {epic}"
        out.append(f'<p>Over epic <a href="/epic?project={quote(project)}&id={quote(epic)}">{esc(epic)}</a>: '
                   f"{esc((found or {}).get('meta', {}).get('titel', ''))}. Vraag of iets in deze epic aan bod komt "
                   "of er al een ticket voor is, of laat tickets voorstellen: die komen hieronder te staan en worden "
                   "pas een ticket als jij op <i>Maak ticket</i> klikt.</p>"
                   f'<p><small><a href="{ask_url(project)}">Vraag over heel {esc(project)}</a></small></p>')
    limits = [f"hoogstens ${float(conf['budget_usd']):.2f}" if conf.get("budget_usd") else "",
              f"hoogstens {int(conf['timeout_s']) // 60} minuten" if conf.get("timeout_s") else ""]
    out.append("<p><small>De sessie krijgt vooraf niets mee en zoekt zelf op wat ze nodig heeft; per antwoord zie "
               "je wat. Ze leest alleen. Het model kies je bij elke vraag; een vervolgvraag houdt het model van het "
               "gesprek, tenzij je een ander kiest. "
               + (f"Per vraag {' en '.join(x for x in limits if x)} (instelling <code>ask</code> in het profiel)."
                  if any(limits) else "Geen plafond en geen tijdslimiet: een vraag loopt tot ze beantwoord is.")
               + " Elke vraag, elk antwoord en wat er werd opgezocht wordt bewaard (<code>runs/vragen.jsonl</code> en "
                 "de map van het gesprek), om de harness later mee te verbeteren.</small></p>")
    if folder:
        out.append(f"<h2>Gesprek van {esc(when(state.get('begin', '')))}</h2>")
        for turn in state.get("beurten") or []:
            out.append(f'<div class="v-vraag"><small>Jij, {esc(when(turn.get("tijd", "")))}</small>'
                       f'{rich(turn.get("vraag", ""))}</div>')
            tools = ask.looked_up(folder, int(turn.get("nr") or 0))
            seen = ("Opgezocht: " + " · ".join(esc(t) for t in tools)) if tools else "Niets opgezocht"
            if turn.get("antwoord"):
                cost = f" · {usd(turn.get('kosten'))} · {turn.get('seconden', '?')} s · {esc(turn.get('model', ''))}"
                out.append(f'<div class="v-antwoord">{reply_html(project, turn["antwoord"])}'
                           f"<p><small>{seen}{cost}</small></p></div>")
            elif turn.get("fout"):
                out.append(f'<div class="v-antwoord"><p class="bad">{esc(turn["fout"])}</p></div>')
            elif busy:
                out.append(f'<div class="v-antwoord"><p class="busy">Zoekt op en schrijft het antwoord…</p>'
                           f"<p><small>{seen}</small></p></div>")
            else:
                out.append('<div class="v-antwoord"><p class="bad">Gestopt zonder antwoord. Stel de vraag opnieuw; de '
                           f'uitvoer staat in job.log in {runs_link(folder)}.</p></div>')
        if level == "epic":
            out.append(proposals_html(project, epic, folder, folder.name))
        out.append(f'<p><small>Kosten van dit gesprek: {usd(state.get("total"))} · logs: '
                   f"{runs_link(folder)}</small></p>")
    if not busy:
        # De eigenaar kiest het model zelf: voorgekozen is dat van het gesprek, of anders de standaard.
        current = str(state.get("model") or conf["model"])
        models = list(dict.fromkeys((profile.get("models") if project else all_models()) or DEFAULTS["models"]))
        names = list(dict.fromkeys(models + [current]))
        choice = ('<select name="model">' + "".join(f'<option{" selected" if m == current else ""}>{esc(m)}</option>'
                                                    for m in names) + "</select>")
        out.append(f'<form method="post" action="/vraag">'
                   + hidden(project=project, epic=epic, gesprek=folder.name if folder else "")
                   + f'<label>{"Vervolgvraag (de sessie weet wat ze al opzocht)" if folder else "Je vraag"}'
                   '<textarea name="tekst" rows="4"></textarea></label><label>Model ' + choice + "</label>"
                   + "<p><button>Vraag</button>"
                   + (f' <a href="{ask_url(project, epic)}">Nieuw gesprek</a>' if folder else "") + "</p></form>")
    earlier = [(f, s) for f, s in ask.conversations(project, epic) if not folder or f.name != folder.name]
    if earlier:
        rows = []
        for f, s in earlier[:15]:
            turns = s.get("beurten") or []
            first = " ".join((turns[0].get("vraag", "") if turns else "").split())
            rows.append([esc(when(s.get("begin", ""))),
                         f'<a href="{ask_url(project, epic, f.name)}">{esc(first[:90] + ("…" if len(first) > 90 else ""))}</a>'
                         + (' <span class="busy">bezig</span>' if ask.busy(s) else ""),
                         esc(str(len(turns))), usd(s.get("total"))])
        out.append("<h2>Eerdere gesprekken</h2>" + table(["Begin", "Eerste vraag", "Vragen", "Kosten"], rows))
    return title, "".join(out), busy


def do_ask(form: dict) -> tuple[str, str]:
    """Een vraag stellen: een nieuwe beurt klaarzetten en 'ask --answer' op de achtergrond starten."""
    project, epic, bad = ask_target(form)
    if bad:
        return bad, ""
    conv, text = form.get("gesprek", ""), form.get("tekst", "").strip()
    back = ask_url(project, epic, conv)
    if not text:
        return "Schrijf een vraag.", back
    model = form.get("model", "").strip()
    if model and not MODEL_OK.fullmatch(model):
        return "Dit is geen naam van een model.", back
    if conv:
        folder = ask.find(project, conv)
        if not folder:
            return "Dit gesprek bestaat niet.", ask_url(project, epic)
        state = ask.load(folder)
        if ask.busy(state):
            return "Aan dit gesprek wordt nog gewerkt; wacht op het antwoord.", back
        ask.add_turn(folder, state, text)
    else:
        folder, state = ask.new_conversation(project, epic, text)
    args = ["ask", *(["--project", project] if project else []), "--gesprek", folder.name, "--answer"] \
        + (["--model", model] if model else [])
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    try:
        with (folder / "job.log").open("a", encoding="utf-8") as handle:
            subprocess.Popen([sys.executable, str(HOME / "harness" / "harness.py"), *args], cwd=HOME, stdout=handle,
                             stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, creationflags=flags)
    except OSError as exc:
        state = ask.load(folder)
        state["beurten"][-1]["fout"] = f"Niet gestart: {exc}"
        state.update(bezig=False, pid=None)
        ask.save(folder, state)
        return f"De vraag kon niet gestart worden: {exc}", ask_url(project, epic, folder.name)
    return "", ask_url(project, epic, folder.name)


def do_ask_ticket(form: dict) -> tuple[str, str]:
    """Van een voorgesteld ticket een echt ticket maken (status concept, bij de epic)."""
    project, epic, bad = ask_target(form)
    if bad or not epic:
        return bad or "Tickets voorstellen kan alleen in een gesprek over een epic.", ""
    conv, pid = form.get("gesprek", ""), form.get("voorstel", "")
    error, _ = ask.make_ticket(project, conv, pid)
    if not error:
        start_intake_quietly(project)
    return error, ask_url(project, epic, conv) + (f"#v-{quote(pid)}" if not error else "")


def runs_path(rel: str) -> Path | None:
    """Een pad binnen runs/, of None. De werkmappen (runs/_work) horen er niet bij."""
    root = RUNS.resolve()
    path = (root / rel).resolve()
    if root not in path.parents or path.relative_to(root).parts[0].startswith("_") or not path.exists():
        return None
    return path


def page_runs(path: Path) -> str:
    parts = path.relative_to(RUNS.resolve()).parts
    crumbs = " / ".join(f'<a href="/runs/{quote("/".join(parts[:i + 1]))}/">{esc(p)}</a>' for i, p in enumerate(parts))
    items = sorted(path.iterdir(), key=lambda p: (p.is_file(), p.name.lower()))
    rows = [[f'<a href="/runs/{quote("/".join(parts + (p.name,)))}{"" if p.is_file() else "/"}">{esc(p.name)}'
             f'{"" if p.is_file() else "/"}</a>', f"{p.stat().st_size:,}".replace(",", ".") if p.is_file() else "",
             datetime.datetime.fromtimestamp(p.stat().st_mtime).strftime("%d-%m %H:%M:%S")] for p in items]
    return (f"<p>runs / {crumbs}<br>{command(str(path))}</p>"
            + (table(["Naam", "Bytes", "Gewijzigd"], rows) if rows else "<p>Deze map is leeg.</p>"))


# --- het thuisnetwerk: één gekoppeld apparaat ---------------------------------------------------------------------

def say(text: str) -> None:
    """Naar het venster van de pagina zelf; capture() kan de gewone uitvoer op dat moment geleend hebben."""
    print(text, file=sys.__stdout__ or sys.stderr, flush=True)


def lan_addresses() -> list[str]:
    """De eigen adressen op het thuisnetwerk. Op Windows die van de echte netwerkkaarten (kabel, wifi): een VPN of
    een virtuele kaart heeft ook een privé-adres, maar daar zit de telefoon niet op."""
    found = []
    if sys.platform == "win32":
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            proc = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", PS_LAN],
                                  capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            found = [word for word in (proc.stdout or "").split() if re.fullmatch(r"[0-9.]+", word)]
    if not found:
        with contextlib.suppress(OSError), socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("192.0.2.1", 9))  # verstuurt niets: vraagt alleen welk eigen adres het systeem zou kiezen
            found.append(probe.getsockname()[0])
        with contextlib.suppress(OSError):
            found += socket.gethostbyname_ex(socket.gethostname())[2]
    keep = []
    for address in found:
        with contextlib.suppress(ValueError):
            ip = ipaddress.ip_address(address)
            if ip.is_private and not ip.is_loopback and not ip.is_link_local and address not in keep:
                keep.append(address)
    return keep


def is_remote(address: str, own: str) -> bool:
    """Komt dit verzoek van een ander apparaat? 'own': het adres van deze machine waarop het binnenkwam."""
    try:
        return not ipaddress.ip_address(address).is_loopback and address != own
    except ValueError:
        return True


def browser_name(agent: str) -> str:
    system = next((name for mark, name in (("Android", "Android"), ("iPhone", "iPhone"), ("iPad", "iPad"),
                                           ("Windows", "Windows"), ("Mac OS", "Mac"), ("Linux", "Linux"))
                   if mark in agent), "")
    browser = next((name for mark, name in (("Edg", "Edge"), ("SamsungBrowser", "Samsung Internet"),
                                            ("Firefox", "Firefox"), ("FxiOS", "Firefox"), ("CriOS", "Chrome"),
                                            ("Chrome", "Chrome"), ("Safari", "Safari")) if mark in agent), "")
    return " op ".join(part for part in (browser, system) if part) or "onbekende browser"


def lan_state() -> str:
    rights = "kijken en bedienen" if LAN == "control" else "alleen kijken"
    with DEVICE_LOCK:
        if DEVICE:
            return (f"Thuisnetwerk: gekoppeld met {DEVICE['adres']} ({DEVICE['browser']}) sinds {DEVICE['sinds']}, "
                    f"{rights}. Andere apparaten krijgen geen antwoord.")
    return f"Thuisnetwerk: wacht op een apparaat. Open {LAN_URL} op je telefoon ({rights})."


def may_connect(address: str, own: str) -> bool:
    """Vóór er iets gelezen wordt: mag dit adres een verbinding maken?"""
    if not is_remote(address, own):
        return True
    try:
        home = bool(LAN) and ipaddress.ip_address(address).is_private
    except ValueError:
        home = False
    with DEVICE_LOCK:
        allowed = home and (not DEVICE or DEVICE["adres"] == address)
        first = not allowed and address not in REFUSED
        if first:
            REFUSED.add(address)
    if first:
        say(f"Geweigerd: {address} probeerde de pagina te openen"
            + (" (er is al een apparaat gekoppeld)." if home else " (geen adres op het thuisnetwerk)."))
    return allowed


def pair(address: str, headers) -> tuple[bool, str]:
    """(toegelaten, nieuwe sleutel). Het eerste apparaat dat zich meldt wordt gekoppeld; daarna alleen dat ene,
    herkend aan zijn adres en aan de sleutel die het bij het koppelen als cookie kreeg."""
    sent = ""
    for part in (headers.get("Cookie") or "").split(";"):
        name, _, value = part.strip().partition("=")
        if name == COOKIE:
            sent = value
    with DEVICE_LOCK:
        if DEVICE:
            return address == DEVICE["adres"] and hmac.compare_digest(sent, DEVICE["sleutel"]), ""
        DEVICE.update(adres=address, sleutel=secrets.token_urlsafe(32),
                      browser=browser_name(headers.get("User-Agent") or ""),
                      sinds=datetime.datetime.now().strftime("%H:%M"))
        key, name = DEVICE["sleutel"], DEVICE["browser"]
    say(f"Gekoppeld: {address} ({name}). Andere apparaten krijgen vanaf nu geen antwoord meer; "
        "stop en start de pagina om een ander apparaat te koppelen.")
    return True, key


# --- de server -------------------------------------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    fresh_key = ""                   # de sleutel voor een apparaat dat in dit verzoek gekoppeld is
    remote = False                   # komt dit verzoek van een apparaat op het thuisnetwerk?

    def log_message(self, *args) -> None:
        pass

    def end_headers(self) -> None:
        if self.fresh_key:
            self.send_header("Set-Cookie", f"{COOKIE}={self.fresh_key}; Path=/; HttpOnly; SameSite=Strict")
        super().end_headers()

    def handle(self) -> None:
        # Een tabblad dat ververst of sluit terwijl een antwoord onderweg is, is geen fout van de pagina.
        try:
            super().handle()
        except ConnectionError:
            pass

    def json(self, value: dict) -> None:
        data = json.dumps(value).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def page(self, title: str, main: str, status: int = 200, refresh: bool = False, location: str = "",
             side: str = "", full: bool = False) -> None:
        data = shell(title, main, refresh, side, full).encode("utf-8")
        self.send_response(status)
        if location:
            self.send_header("Location", location)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def handle_any(self, post: bool) -> None:
        # Alleen de pagina zelf mag hier iets vragen of opslaan; een andere website in dezelfde browser niet.
        here = self.connection.getsockname()[0]
        remote = is_remote(self.client_address[0], here)
        own = {f"{host}:{self.server.server_port}"
               for host in ((here,) if remote else ("127.0.0.1", "localhost") + ((here,) if LAN else ()))}
        if self.headers.get("Host") not in own or \
                (post and (self.headers.get("Origin") or "").removeprefix("http://") not in own):
            return self.page("Geweigerd", "<p>Dit verzoek komt niet van de overzichtspagina zelf.</p>", 403)
        if remote:
            allowed, self.fresh_key = pair(self.client_address[0], self.headers)
            if not allowed:
                return self.page("Geweigerd", "<p>Er is al een apparaat aan deze pagina gekoppeld. Stop en start de "
                                 "pagina op de computer om een ander apparaat te koppelen.</p>", 403)
            if post and LAN != "control":
                return self.page("Alleen kijken", '<p class="bad">Dit apparaat mag alleen kijken. Start de pagina op '
                                 "de computer met <code>--lan control</code> om ook vanaf hier te bedienen.</p>"
                                 '<p><a href="/">Terug naar het overzicht</a></p>', 403)
        url = urlsplit(self.path)
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        form = {}
        if post:
            size = int(self.headers.get("Content-Length") or 0)
            kind = self.headers.get("Content-Type") or ""
            files = kind.lower().startswith("multipart/form-data")
            if size > (UPLOAD_LIMIT if files else 1_000_000):
                return self.page("Te groot", "<p>Het formulier is te groot"
                                 + (f" (samen hoogstens {UPLOAD_LIMIT // 1_000_000} MB)" if files else "") + ".</p>", 413)
            raw = self.rfile.read(size)
            form = parse_multipart(kind, raw) if files else \
                {k: v[0] for k, v in parse_qs(raw.decode("utf-8", "replace"), keep_blank_values=True).items()}
        self.remote = remote
        if post and url.path == "/kies-map":
            # Buiten LOCK: het venster blijft open zolang de eigenaar kiest, en de pagina moet intussen blijven
            # antwoorden. Alleen op de computer zelf: het venster opent hier, niet op een gekoppeld apparaat.
            try:
                return self.json({"fout": "ver"} if remote else pick_folder(form.get("map", "")))
            except ConnectionError:
                return None
        try:
            with LOCK:
                self.route(unquote(url.path), query, form, post)
        except ConnectionError:
            return None              # de browser brak het verzoek zelf af; er is niemand meer om een foutpagina te tonen
        except (Exception, SystemExit):
            self.page("Fout", f"<pre>{esc(traceback.format_exc())}</pre>", 500)

    def route(self, path: str, query: dict, form: dict, post: bool) -> None:
        if post and path == "/nieuw":
            error, where = create_ticket(form)
            if error:
                return self.page("Ticket toevoegen", page_new(form, error), 400)
            return self.page("Opgeslagen", "", 303, location=where)
        if post and path == "/bijlage":
            error, where = do_attachment(form)
            if error:
                return self.page("Niet gewijzigd", f'<p class="bad">{esc(error)}</p>', 400)
            return self.page("Opgeslagen", "", 303, location=where)
        if post and path == "/klaar":
            ticket = find_ticket(form.get("project", ""), form.get("naam", ""))
            error = set_ready(ticket) if ticket else "Dit ticket bestaat niet."
            if error:
                return self.page("Niet gewijzigd", f'<p class="bad">{esc(error)}</p>', 400)
            return self.page("Opgeslagen", "", 303, location=ticket_url(form["project"], form["naam"]))
        if post and path == "/vragen":
            error, where = do_open_questions(form)
            if error:
                return self.page("Niet opgeslagen", f'<p class="bad">{esc(error)}</p>', 400)
            return self.page("Opgeslagen", "", 303, location=where)
        if post and path in ("/start", "/antwoord", "/intake", "/toestemming"):
            error, where = {"/start": do_start, "/antwoord": do_answer, "/intake": do_intake,
                            "/toestemming": do_permission}[path](form)
            if error:
                return self.page("Niet gestart", f'<p class="bad">{esc(error)}</p>', 400)
            return self.page("Gestart", "", 303, location=where)
        if post and path in ("/vraag", "/vraag/ticket"):
            error, where = (do_ask if path == "/vraag" else do_ask_ticket)(form)
            if error:
                back = f'<p><a href="{esc(where)}">Terug naar het gesprek</a></p>' if where else ""
                return self.page("Vragen", f'<p class="bad">{esc(error)}</p>{back}', 400)
            return self.page("Gestart", "", 303, location=where)
        if not post and path == "/vraag":
            title, main, refresh = page_ask(query)
            return self.page(title, main, refresh=refresh)
        if post and path == "/bericht":
            error, where = do_message(form)
            if error:
                return self.page("Niet verstuurd", f'<p class="bad">{esc(error)}</p>', 400)
            return self.page("Verstuurd", "", 303, location=where)
        if post and path == "/model":
            error, where = do_model(form)
            if error:
                return self.page("Niet gewijzigd", f'<p class="bad">{esc(error)}</p>', 400)
            return self.page("Opgeslagen", "", 303, location=where)
        if post and path == "/plan":
            error, where = do_plan(form)
            if error and form.get("epic"):
                return self.page("Niet gestart", f'<p class="bad">{esc(error)}</p>', 400)
            if error:
                return self.page("Epic laten plannen", page_plan(form, error), 400)
            return self.page("Gestart", "", 303, location=where)
        if post and path == "/instellingen":
            error = save_settings(form)
            if error:
                ok = form.get("project") in projects()
                return self.page(f"Instellingen {form.get('project', '')}" if ok else "Instellingen",
                                 page_settings(form["project"], error) if ok else f'<p class="bad">{esc(error)}</p>', 400)
            return self.page("Opgeslagen", "", 303, location=f"/instellingen?project={quote(form['project'])}&ok=1")
        if not post and path == "/instellingen":
            if query.get("project") in projects():
                return self.page(f"Instellingen {query['project']}",
                                 page_settings(query["project"], saved=query.get("ok") == "1"))
            return self.page("Instellingen", page_settings_pick())
        if post and path == "/onderzoek":
            error, where = do_research(form)
            if error:
                back = f'<p><a href="{esc(where)}">Terug naar het onderzoek</a></p>' if where else ""
                return self.page("Onderzoek", f'<p class="bad">{esc(error)}</p>{back}', 400)
            return self.page("Gestart", "", 303, location=where)
        if post and path == "/project":
            error, where = do_project(form)
            if error and not where:
                return self.page("Project toevoegen", page_project(form, error, not self.remote), 400)
            if error:
                return self.page("Project aangemaakt", f'<p class="bad">{esc(error)}</p>'
                                 f'<p><a href="{esc(where)}">Naar het onderzoek van dit project</a></p>')
            return self.page("Aangemaakt", "", 303, location=where)
        if not post and path == "/project":
            return self.page("Project toevoegen", page_project({}, pick=not self.remote))
        if post and path == "/opzet":
            error, where = do_setup(form)
            if error:
                back = f'<p><a href="{esc(where)}">Terug naar de opzet</a></p>' if where else ""
                return self.page("Opzet", f'<p class="bad">{esc(error)}</p>{back}', 400)
            return self.page("Opgeslagen", "", 303, location=where)
        if not post and path == "/blauwdruk" and query.get("project") in projects():
            return self.page(f"Blauwdruk {query['project']}", page_blueprint(query["project"]))
        if not post and path == "/opzet":
            if query.get("project") in projects():
                return self.page(f"Opzet {query['project']}", page_setup(query["project"]), refresh=True)
            return self.page("Opzet", page_setup_pick())
        if not post and path == "/onderzoek":
            if query.get("project") in projects():
                return self.page(f"Onderzoek {query['project']}",
                                 page_research(query["project"], new=query.get("nieuw") == "1"), refresh=True)
            return self.page("Onderzoek", page_research_pick())
        if not post and path == "/kennis" and query.get("project") in projects():
            found = page_knowledge(query["project"], query.get("naam", ""), query.get("epic", ""))
            if found:
                return self.page(*found)
        if post and path == "/doorwerken":
            error, where = do_nonstop(form)
            if error:
                return self.page("Doorwerken", f'<p class="bad">{esc(error)}</p><p><a href="/">Terug naar het '
                                 'overzicht</a></p>', 400)
            return self.page("Opgeslagen", "", 303, location=where)
        if post and path == "/keur":
            error, where = do_approve(form)
            if error:
                back = f'<p><a href="{esc(where)}">Terug naar de epic</a></p>' if where else ""
                return self.page("Niet gewijzigd", f'<p class="bad">{esc(error)}</p>{back}', 400)
            return self.page("Opgeslagen", "", 303, location=where)
        if post and path == "/commit":
            text, where = do_commit(form)
            back = f'<p><a href="{esc(where)}">Terug naar het ticket</a></p>' if where else ""
            return self.page("Vastleggen", f'<pre class="wrap">{esc(text)}</pre>{back}')
        if not post and path == "/":
            return self.page("Overzicht", page_overview(), refresh=True)
        if not post and path == "/nieuw":
            return self.page("Ticket toevoegen", page_new(query))
        if not post and path == "/plan":
            return self.page("Epic laten plannen", page_plan(query))
        if not post and path == "/ticket":
            ticket = find_ticket(query.get("project", ""), query.get("naam", ""))
            if ticket:
                title = f"{ticket['id']}: {ticket['meta'].get('titel', '')}"
                side = chat_panel(chat_target({"project": query["project"], "naam": query["naam"]}))
                main = page_ticket(query["project"], ticket, query.get("bijlagen") == "mislukt")
                return self.page(title, main, refresh=True, side=side)
        if not post and path == "/gesprek/stand":
            data = chat_data(query)
            if data is not None:
                return self.json(data)
        if not post and path == "/gesprek":
            target = chat_target(query)
            if target:
                run_name = target["dir"].name if target["dir"] and not target["latest"] else ""
                return self.page(f"Gesprek {target['ident']}", page_chat(target, run_name),
                                 side=chat_panel(target, run_name, link=False), full=True)
        if not post and path == "/epic" and query.get("project") in projects() \
                and re.fullmatch(r"E-\d+", query.get("id", "")):
            main = page_epic(query["project"], query["id"])
            if main is not None:
                return self.page(f"Epic {query['id']}", main, refresh=True)
        if not post and path.startswith("/runs/"):
            found = runs_path(path[len("/runs/"):])
            if found and found.is_dir():
                return self.page("Logmap", page_runs(found))
            if found:
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(found.stat().st_size))
                self.end_headers()
                with found.open("rb") as handle:
                    shutil.copyfileobj(handle, self.wfile)
                return None
        return self.page("Niet gevonden", "<p>Deze pagina bestaat niet.</p>", 404)

    def do_GET(self) -> None:
        self.handle_any(False)

    def do_POST(self) -> None:
        self.handle_any(True)


class Server(ThreadingHTTPServer):
    # Op Windows zou een tweede pagina anders ongemerkt dezelfde poort delen. Op Linux deelt een tweede pagina de
    # poort ook hiermee niet, en zonder dit lukt opnieuw starten pas een minuut na het stoppen (TIME_WAIT).
    allow_reuse_address = sys.platform != "win32"
    daemon_threads = True

    def verify_request(self, request, client_address) -> bool:
        # Wie niet mag, krijgt geen antwoord: de verbinding gaat dicht voordat er iets gelezen is.
        return may_connect(client_address[0], request.getsockname()[0])


def serve(port: int, costs, lan: str = "") -> int:
    global COSTS, LAN, LAN_URL
    COSTS = costs
    addresses = lan_addresses() if lan else []
    if lan and not addresses:
        print("Geen adres op een thuisnetwerk gevonden; is deze computer met wifi of een kabel verbonden?")
        return 1
    host = "127.0.0.1"
    try:
        server = Server((host, port), Handler)
        # Op het thuisnetwerk luistert de pagina alleen op de adressen van dat netwerk, niet op die van een VPN.
        extra = []
        for host in addresses:
            extra.append(Server((host, port), Handler))
    except OSError as exc:
        print(f"Kan niet luisteren op {host}:{port}: {exc}")
        return 1
    print(f"Overzichtspagina: http://127.0.0.1:{port}/  (stoppen met Ctrl+C)", flush=True)
    if lan:
        LAN, LAN_URL = lan, f"http://{addresses[0]}:{port}/"
        print(f"Thuisnetwerk: wacht op een apparaat. Open op je telefoon: {LAN_URL}\n"
              + "".join(f"  (of http://{other}:{port}/)\n" for other in addresses[1:])
              + "Het eerste apparaat dat de pagina opent wordt gekoppeld en mag "
              + ("kijken en bedienen" if lan == "control" else "alleen kijken")
              + "; daarna krijgt geen ander apparaat nog antwoord.\n"
              + ("Vraagt Windows Firewall of Python mag communiceren, sta dat dan toe voor het soort netwerk (Privé of "
                 "Openbaar)\nwaar deze computer op zit. " if sys.platform == "win32" else
                 "Staat er op deze computer een firewall aan (ufw, firewalld), dan moet die deze poort toelaten:\n"
                 "launcher/firewall.sh regelt dat. ")
              + "Een VPN op deze computer moet apparaten op het lokale netwerk toelaten.", flush=True)
    for other in extra:
        threading.Thread(target=other.serve_forever, name="thuisnetwerk", daemon=True).start()
    threading.Thread(target=keep_working, name="doorwerken", daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Gestopt.")
    return 0
