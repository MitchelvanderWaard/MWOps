"""De pagina van de harness (sinds 26 november 2026 de standaard; de oude, ui.py, start met 'ui --old').

  python harness/harness.py ui [--port 8765] [--lan [view|control]]

Zelfde server, zelfde afhandeling van formulieren en zelfde gegevens als ui.py; de indeling en de vormgeving zijn
nieuw. Links een menu per project (Needs you, Work, Knowledge, Blueprint, Evals, Settings, Ask), bovenaan wat er
loopt en de schakelaar van doorwerken. De tekst op de pagina is Engels; de bestanden, de standen daarin en de
uitvoer van de opdrachten blijven Nederlands (STATE en STAGE hieronder vertalen ze voor de weergave).

Eigen pagina's hier: Needs you (/), Work (/work), een ticket (/ticket) en een epic (/epic) met tabbladen, Ask
(/vraag, ook als la naast elke pagina, op vier niveaus: harness, project, epic, ticket), Evals en kosten (/evals).
De overige pagina's (onderzoek, opzet en blauwdruk, instellingen, de formulieren voor een ticket, een epic en een
project, het gesprek, de logmappen) komen nog uit ui.py: hun inhoud staat in het nieuwe kader en de vaste tekst
gaat via WORDS naar het Engels. Alle knoppen roepen de afhandeling van ui.py aan.

Doorwerken: precies één pagina start het volgende ticket. Draait er een oude pagina, dan doet die het; van meer
nieuwe pagina's tegelijk doet alleen die met het laagste procesnummer het (blocking_page).
"""
from __future__ import annotations

import html
import json
import os
import re
import subprocess
import sys
import threading
import time
import traceback
from urllib.parse import quote

import limits
import planner
import survey
import ui
import work

esc = html.escape

# Stand in de bestanden -> (tekst op de pagina, soort pil).
STATE = {"concept": ("Draft", "draft"), "klaar": ("Ready", "plain"), "bezig": ("Running", "run"),
         "wacht op antwoord": ("Question", "you"), "wacht op toestemming": ("Permission", "you"),
         work.LANDING: ("Waiting to merge", "you"), "geslaagd": ("Passed", "ok"), "vastgelegd": ("Committed", "plain"),
         "gezakt": ("Failed", "bad"), "geblokkeerd": ("Blocked", "bad")}
STAGE = {work.OPEN: ("Open", "plain"), work.TEST: ("Your test", "you"), work.EMPTY: ("Not planned yet", "draft"),
         work.APPROVED: ("Approved", "plain")}
# Standen van een ticket waarin de eigenaar aan zet is, met wat er dan bij staat.
NEEDS = {"wacht op toestemming": "wants to change a protected file", "wacht op antwoord": "the session asks a question",
         work.LANDING: "passed, not merged into the project yet", "geslaagd": "passed, not committed yet",
         "gezakt": "the gate failed", "geblokkeerd": "the session could not continue"}
FILTERS = (("", "All"), ("needs", "Needs you"), ("draft", "Draft"), ("ready", "Ready"), ("done", "Committed"))
COOKIE = "harness_project"

DARK = ("--bg:#2B2E32;--ink:#ECE9E1;--mut:#B6BBC0;--rule:#42474C;--panel:#25282B;--edge:#5F656C;--pri:#ECE9E1;"
        "--go:#F0A63A;--goon:#1A1206;--hlt:#F0A63A;--hlbg:rgba(240,166,58,.13);--hlln:rgba(240,166,58,.38);"
        "--ok:#7BD389;--okbg:rgba(123,211,137,.14);--bad:#FF9A8C;--badbg:rgba(255,154,140,.14);--plain:#3A3E43;"
        "--cnt:#F0A63A;--cnton:#1A1206;color-scheme:dark")

# De regels van de oude pagina blijven gelden voor inhoud die nog van daar komt; de kleuren daarvan wijzen hier
# naar de nieuwe.
CSS = ui.CSS + """
:root { --bg:#FFFFFF;--ink:#16181A;--mut:#5C6166;--rule:#E4E7EB;--panel:#F4F6F9;--edge:#B9BFC6;--pri:#1F3A5F;
        --go:#1F3A5F;--goon:#FFFFFF;--hlt:#8A4B08;--hlbg:#FDF3E3;--hlln:#F1D9B0;--ok:#1F7A3A;--okbg:#E8F4EA;
        --bad:#B3261E;--badbg:#FBEAE8;--plain:#EEF0F2;--cnt:#B45309;--cnton:#FFFFFF;color-scheme:light;
        --f:Barlow,Bahnschrift,'Segoe UI',system-ui,sans-serif;
        --fh:'Barlow Semi Condensed','Bahnschrift SemiCondensed',Bahnschrift,'Segoe UI',system-ui,sans-serif;
        --fm:'JetBrains Mono','Cascadia Mono',Consolas,ui-monospace,monospace }
html[data-mode=dark] { DARK }
@media (prefers-color-scheme: dark) { html:not([data-mode=light]) { DARK } }
html { --fg:var(--ink);--muted:var(--mut);--line:var(--rule);--soft:var(--panel);--link:var(--pri);--busy:var(--hlt) }
* { box-sizing: border-box }
body { font: 15px/1.45 var(--f); color: var(--ink); background: var(--bg); margin: 0; max-width: none; padding: 0 }
body.breed { max-width: none }
a { color: var(--pri) }
h1 { font: 600 28px/1.15 var(--fh); margin: 0 0 14px } h2 { font: 600 20px/1.2 var(--fh) }
pre, code, textarea, .num { font-family: var(--fm) }
.num { font-size: 13px; font-variant-numeric: tabular-nums; color: var(--mut) }
button, select, input, textarea { border: 1px solid var(--edge); border-radius: 6px; background: var(--bg);
                                  color: var(--ink) }
button, a.btn { font: 500 14px/1 var(--f); min-height: 36px; padding: 0 14px; cursor: pointer; display: inline-flex;
                align-items: center; border: 1px solid var(--edge); border-radius: 6px; background: var(--bg);
                color: var(--ink); text-decoration: none; white-space: nowrap }
button.go, a.btn.go { background: var(--go); border-color: var(--go); color: var(--goon); font-weight: 600 }
a.btn.q { width: 28px; min-height: 28px; padding: 0; justify-content: center; border-radius: 50%;
          border-color: var(--rule) }
a.btn.chip { border-radius: 999px } a.btn.on { background: var(--go); border-color: var(--go); color: var(--goon) }
.app { display: flex; min-height: 100vh }
.side { flex: none; width: 220px; background: var(--panel); padding: 16px 10px; display: flex;
        flex-direction: column; gap: 2px; position: sticky; top: 0; height: 100vh; overflow-y: auto }
.side a { display: flex; align-items: center; margin: 0; padding: 8px 12px; border-radius: 6px;
          text-decoration: none; color: var(--mut) }
.side a.on { color: var(--pri); background: var(--bg); font-weight: 600 }
.side select { margin: 0 0 12px } .side .fill { flex: 1 } .side button { background: none; border: 0; color: var(--mut);
               padding: 8px 12px; justify-content: flex-start }
.cnt { margin-left: auto; background: var(--cnt); color: var(--cnton); font: 500 12px/20px var(--fm);
       padding: 0 8px; border-radius: 999px }
.main { flex: 1; min-width: 0 }
.top { display: flex; flex-wrap: wrap; align-items: center; gap: 10px 14px; padding: 10px 28px;
       border-bottom: 1px solid var(--rule) }
.top .crumb { flex: 1 } .top select { display: none; width: auto; margin: 0 } .top a { text-decoration: none }
.content { padding: 22px 28px 48px; max-width: 1240px } .content.wide { max-width: 1800px }
.s { display: inline-flex; align-items: center; gap: 7px; padding: 2px 11px; border-radius: 999px;
     background: var(--plain); color: var(--mut); font: 600 13px/1.4 var(--f); white-space: nowrap }
.s i { width: 7px; height: 7px; border-radius: 50%; background: var(--mut) }
.s.ok { background: var(--okbg); color: var(--ok) } .s.ok i { background: var(--ok) }
.s.bad { background: var(--badbg); color: var(--bad) } .s.bad i { background: var(--bad) }
.s.you { background: var(--hlbg); color: var(--hlt) } .s.you i { background: var(--cnt) }
.s.run { background: var(--bg); border: 1px solid var(--pri); color: var(--pri) } .s.run i { background: var(--pri) }
.s.draft { background: transparent; border: 1px solid var(--edge) }
.s.draft i { background: transparent; border: 1px solid var(--mut) }
.lab { font: 600 12px/1.2 var(--fh); letter-spacing: .09em; text-transform: uppercase; color: var(--mut) }
.head { display: flex; flex-wrap: wrap; align-items: center; gap: 12px } .head h1 { flex: 1; margin: 0 }
.chips { display: flex; flex-wrap: wrap; gap: 8px; margin: 16px 0 0 }
.ep { display: flex; flex-wrap: wrap; align-items: center; gap: 10px 14px; padding: 12px 16px;
      background: var(--panel); border-radius: 8px; margin-top: 24px }
.ep h2 { margin: 0; border: 0; flex: 1 1 300px; font: 600 21px/1.2 var(--fh) }
.ep h2 a { color: var(--ink); text-decoration: none } .ep > .num:first-child { color: var(--pri) }
.st { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 14px; padding: 10px 16px;
      border-top: 1px solid var(--rule) }
.ep + .st { border-top: 0 } .st .lab { width: 62px } .st .ttl { flex: 1 1 240px; min-width: 0 }
.st form { margin: 0 } .st details { flex-basis: 100%; margin: 0 0 0 76px; color: var(--mut) }
.tk { display: grid; grid-template-columns: 70px minmax(0,1fr) 130px 150px 28px; gap: 14px; align-items: center;
      padding: 6px 16px 6px 92px }
.tk .t { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--mut) }
.tk .s { justify-self: start } .side [data-live] { margin-left: auto; display: flex }
select, input { font: 15px/1.3 var(--f) }
.tk a.num { color: var(--pri) } details.more { padding: 0 } details.more > summary { padding: 6px 16px 6px 92px;
                                                                                   color: var(--pri) }
.row { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 14px; padding: 10px 4px;
       border-bottom: 1px solid var(--rule) }
.row .what { flex: 1 1 320px; min-width: 0 } .row .s { min-width: 0 }
.empty { color: var(--mut); padding: 18px 4px }
#ask { position: fixed; top: 0; right: 0; bottom: 0; width: min(540px, 100vw); background: var(--bg);
       border-left: 1px solid var(--edge); display: flex; flex-direction: column; z-index: 5 }
#ask[hidden] { display: none }
.ask-top { display: flex; align-items: center; gap: 12px; padding: 12px 16px; border-bottom: 1px solid var(--rule) }
.ask-title { flex: 1; font: 600 18px/1.2 var(--fh) } .ask-body { flex: 1; overflow-y: auto; padding: 14px 16px 28px }
.v-vraag { border-radius: 8px } .v-antwoord { border-left: 0; padding: 0 2px }
.head .fill { flex: 1 } .head.tkt { margin-bottom: 10px } .head.tkt > .num { font-size: 15px; color: var(--pri) }
.meta { color: var(--mut); margin: 0 0 16px }
.band { border: 1px solid var(--hlln); border-radius: 8px; background: var(--hlbg); padding: 14px 16px;
        margin: 0 0 18px }
.band .lab { color: var(--hlt) }
.band.b-plain { border-color: var(--rule); background: var(--panel) } .band.b-plain .lab { color: var(--mut) }
.band.b-bad { border-color: var(--bad); background: var(--badbg) } .band.b-bad .lab { color: var(--bad) }
.band.b-ok { border-color: var(--okbg); background: var(--okbg) } .band.b-ok .lab { color: var(--ok) }
.band details { margin: 6px 0 } .band .tekst { max-height: 320px; overflow-y: auto }
.band h2 { margin: 4px 0 6px; border: 0; font: 500 18px/1.3 var(--f) }
.band form { margin: 10px 0 0 } .band ul, .band ol { margin: 6px 0; padding-left: 22px }
.band label, .sec label { font-weight: 400; margin: 8px 0 } label.chk { display: flex; gap: 8px; align-items: flex-start }
label.chk input { margin-top: 4px } .sub { margin: 2px 0 8px 24px; color: var(--mut) }
.line { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; margin-top: 10px }
.line > select, .line > input { min-width: 0; max-width: 100% }
.tabs { display: flex; flex-wrap: wrap; gap: 4px 26px; border-bottom: 1px solid var(--rule); margin: 0 0 18px }
.tabs a { padding: 10px 0; text-decoration: none; color: var(--mut); border-bottom: 2px solid transparent }
.tabs a.on { color: var(--pri); border-bottom-color: var(--pri); font-weight: 600 }
.sec { margin: 0 0 26px } .sec > .lab { display: block; margin-bottom: 8px }
.f { display: flex; flex-wrap: wrap; gap: 4px 12px; align-items: baseline; padding: 7px 0;
     border-bottom: 1px solid var(--rule) }
.f .num { flex: 1 1 200px; min-width: 0; overflow-wrap: anywhere; color: var(--ink) } .num.ink { color: var(--ink) }
#gesprek { border-color: var(--rule); border-radius: 8px }
.acts, .acts form, .top form, [data-live=top] { display: flex; flex-wrap: wrap; gap: 8px; align-items: center;
                                                 margin: 0 }
.row details { flex-basis: 100%; color: var(--mut) }
.top button.s { min-height: 0; padding: 2px 11px; border: 0; border-radius: 999px; font: 600 13px/1.4 var(--f) }
.tabbar { display: none } .s .sm { display: none }
.werkt { border: 1px solid var(--hlln); border-radius: 8px; background: var(--hlbg); padding: 12px 16px;
         margin: 0 0 18px } .werkt h2 { margin: 0 0 6px; border: 0; color: var(--hlt) } .werkt p { margin: 0 }
.werkt .duur { color: var(--mut); white-space: nowrap; font-variant-numeric: tabular-nums }
button .draait { margin-right: 8px }
@media (max-width: 760px) {
  .s .lg { display: none } .s .sm { display: inline }
  .top { column-gap: 8px } .top .crumb { flex-basis: 0; min-width: 0; overflow: hidden; white-space: nowrap }
  .side { display: none } .top { padding: 10px 16px } .top select { display: block }
  .content { padding: 16px 16px 90px } h1 { font-size: 24px }
  button, a.btn { min-height: 44px } a.btn.q { width: 44px; min-height: 44px }
  .tk { grid-template-columns: 62px minmax(0,1fr) 44px; padding: 8px 4px; row-gap: 2px }
  .tk .t { white-space: normal; grid-column: 2 } .tk .num.after { display: none }
  .tk .s { grid-column: 2; justify-self: start } .tk a.q { grid-row: 1 / span 2; grid-column: 3 }
  details.more > summary { padding-left: 4px } .st details { margin-left: 0 }
  .tabbar { display: grid; grid-template-columns: minmax(0,1.6fr) repeat(3, minmax(0,1fr)); position: fixed; left: 0; right: 0;
            bottom: 0; background: var(--panel); border-top: 1px solid var(--rule) }
  .tabbar a { min-height: 56px; display: flex; align-items: center; justify-content: center; gap: 6px;
              text-decoration: none; color: var(--mut); margin: 0; white-space: nowrap; font-size: 14px }
  .tabbar [data-live] { display: flex } .top .crumb { visibility: hidden }
  .tabbar a.on { color: var(--pri); font-weight: 600 } .tabbar .cnt { margin: 0 } }
""".replace("DARK", DARK)

# Vóór het tekenen: de gekozen stand (licht of donker), zodat de pagina niet eerst in de andere verschijnt.
MODE = """
try { const m = localStorage.getItem('harness-mode'); if (m) document.documentElement.dataset.mode = m; } catch (e) {}
"""

# Ververst de inhoud en de tellers in het kader elke 5 seconden, als er niets getypt wordt (zoals de oude pagina).
REFRESH = """
let last = document.querySelector('main').innerHTML;
const stand = document.getElementById('stand'), klok = () => new Date().toLocaleTimeString('en-GB');
let goed = klok();
setInterval(async () => {
  if (document.hidden) return;
  try {
    const res = await fetch(location.href, {cache: 'no-store'});
    const doc = new DOMParser().parseFromString(await res.text(), 'text/html');
    const neu = doc.querySelector('main').innerHTML;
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
    document.querySelectorAll('[data-live]').forEach(el => {
      const nu = doc.querySelector('[data-live="' + el.dataset.live + '"]');
      if (nu && nu.innerHTML !== el.innerHTML) el.innerHTML = nu.innerHTML;
    });
    goed = klok();
    stand.textContent = 'Updated at ' + goed + '; refreshes every 5 seconds.';
  } catch (e) {
    stand.textContent = 'No connection to the harness (stopped?). This is the state of ' + goed + '.';
  }
}, 5000);
"""

# Het menu: het project onthouden (een cookie, alleen voor deze pagina) en wisselen tussen licht en donker.
FRAME = """
const kies = p => { location.href = p === '+' ? '/project' : '/work?project=' + encodeURIComponent(p); };
document.querySelectorAll('select[data-project]').forEach(s => s.addEventListener('change', () => kies(s.value)));
const hier = new URLSearchParams(location.search).get('project');
if (hier) document.cookie = 'harness_project=' + encodeURIComponent(hier) + '; Path=/; SameSite=Strict; Max-Age=31536000';
const knop = document.getElementById('modus');
const donker = () => (document.documentElement.dataset.mode ||
  (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light')) === 'dark';
const zet = () => { knop.textContent = donker() ? 'Light mode' : 'Dark mode'; };
knop.addEventListener('click', () => {
  const nu = donker() ? 'light' : 'dark';
  document.documentElement.dataset.mode = nu;
  try { localStorage.setItem('harness-mode', nu); } catch (e) {}
  zet();
});
zet();
// Terwijl een sessie werkt: de tijd sinds het begin per seconde (de pagina zelf zegt hele minuten).
setInterval(() => {
  document.querySelectorAll('[data-sinds]').forEach(el => {
    const m = /^(\\d{4})(\\d\\d)(\\d\\d)-(\\d\\d)(\\d\\d)(\\d\\d)$/.exec(el.dataset.sinds);
    if (!m) return;
    const s = Math.max(0, Math.floor((Date.now() - new Date(m[1], m[2] - 1, m[3], m[4], m[5], m[6])) / 1000));
    el.textContent = 'Running for ' + (s >= 60 ? Math.floor(s / 60) + ' min ' : '') + (s % 60) + ' s';
  });
}, 1000);
// Een formulier dat iets start of opslaat: de knop laat meteen zien dat de pagina bezig is, tot de volgende pagina
// er is. Pas na het versturen uitgeschakeld, anders gaat de naam en waarde van de knop niet mee.
document.addEventListener('submit', e => {
  const f = e.target;
  if (e.defaultPrevented || f.target || (f.getAttribute('method') || '').toLowerCase() !== 'post') return;
  const knop = e.submitter || f.querySelector('button:not([type=button])');
  setTimeout(() => {
    f.querySelectorAll('button:not(:disabled)').forEach(b => { b.disabled = true; b.dataset.uit = '1'; });
    if (knop) { knop.dataset.was = knop.innerHTML; knop.innerHTML = '<span class="draait" aria-hidden="true"></span>Working…'; }
  }, 0);
});
addEventListener('pageshow', e => {
  if (!e.persisted) return;
  document.querySelectorAll('button[data-was]').forEach(b => { b.innerHTML = b.dataset.was; delete b.dataset.was; });
  document.querySelectorAll('button[data-uit]').forEach(b => { b.disabled = false; delete b.dataset.uit; });
});
const doel = location.hash.length > 1 && document.getElementById(location.hash.slice(1));
if (doel && doel.tagName === 'DETAILS') { doel.open = true; doel.scrollIntoView(); }
// Ask als la: een vraagteken (een link naar /vraag) opent het gesprek naast de pagina waar je bent. Op een telefoon
// en op de pagina van Ask zelf werkt de link gewoon.
const la = document.getElementById('ask');
if (la && location.pathname !== '/vraag') {
  const vak = la.querySelector('.ask-body'), groot = la.querySelector('.ask-full');
  let klok = 0;
  const laad = async (url, opts) => {
    let res;
    try { res = await fetch(url, opts || {cache: 'no-store'}); } catch (e) { return; }
    const doc = new DOMParser().parseFromString(await res.text(), 'text/html'), main = doc.querySelector('main');
    if (!main) return;
    const adres = new URL(res.url);
    groot.href = adres.pathname + adres.search;
    la.querySelector('.ask-title').textContent = (doc.querySelector('h1') || {}).textContent || 'Ask';
    vak.innerHTML = main.innerHTML;
    la.hidden = false;
    clearTimeout(klok);
    if (main.querySelector('.busy')) klok = setTimeout(() => { if (!la.hidden) laad(groot.href); }, 3000);
  };
  document.addEventListener('click', e => {
    const a = e.target.closest('a');
    if (!a || a === groot || a.target || e.ctrlKey || e.metaKey || e.shiftKey || !a.getAttribute('href')) return;
    const u = new URL(a.href, location.href);
    if (u.origin !== location.origin || u.pathname !== '/vraag' || matchMedia('(max-width: 760px)').matches) return;
    e.preventDefault();
    laad(u.pathname + u.search);
  });
  vak.addEventListener('submit', e => {
    const f = e.target, u = new URL(f.action, location.href);
    if (!u.pathname.startsWith('/vraag')) return;
    e.preventDefault();
    const body = new URLSearchParams(new FormData(f));
    laad(u.pathname, {method: 'POST', body});
  });
  la.querySelector('.ask-close').addEventListener('click', () => { la.hidden = true; clearTimeout(klok); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && !la.hidden) la.querySelector('.ask-close').click(); });
}
"""

# Welk menu-item hoort bij welk adres.
SECTIONS = {"/": "needs", "/work": "work", "/ticket": "work", "/epic": "work", "/nieuw": "work", "/plan": "work",
            "/gesprek": "work", "/onderzoek": "knowledge", "/kennis": "knowledge", "/opzet": "blueprint",
            "/blauwdruk": "blueprint", "/evals": "evals", "/instellingen": "settings", "/vraag": "ask",
            "/more": "more"}


def pill(label: str, kind: str = "plain") -> str:
    return f'<span class="s {kind}"><i></i>{esc(label)}</span>'


def state_pill(state: str) -> str:
    return pill(*STATE.get(state, (state, "plain")))


def money(value: float) -> str:
    return f"${value:,.2f}"


# --- de gegevens voor het kader en voor Needs you ----------------------------------------------------------------

_views = {"at": 0.0, "found": {}, "broken": {}}


def all_views() -> tuple[dict, dict]:
    """De stand per project (ui.view), hooguit eens per 3 seconden: het kader vraagt hem op elke pagina."""
    if time.time() - _views["at"] > 3:
        found, broken = {}, {}
        for project in ui.projects():
            try:
                found[project] = ui.view(project)
            except SystemExit as exc:                  # de projectmap is weg of het profiel is niet te lezen
                broken[project] = str(exc)
        _views.update(at=time.time(), found=found, broken=broken)
    return _views["found"], _views["broken"]


def epic_url(project: str, eid: str) -> str:
    return f"/epic?project={quote(project)}&id={quote(eid)}"


def work_url(project: str, show: str = "") -> str:
    return f"/work?project={quote(project)}" + (f"&show={quote(show)}" if show else "")


_needs: dict = {"at": 0.0, "by": {}}
ALLOW = ("The files go into mag_wijzigen of the ticket and the same session continues (that costs tokens). "
         "Go on?")
NONSTOP = ("Nonstop runs ticket after ticket, across all epics, until nothing is next or you switch it off. "
           "Every ticket costs tokens. Switch it on?")
# Volgorde op Needs you: eerst waar een sessie op wacht, dan jouw test en de planner, dan wat stilstaat, dan wat af is.
RANK = {"wacht op toestemming": 0, "wacht op antwoord": 1, "gezakt": 5, "geblokkeerd": 5, work.LANDING: 6,
        "geslaagd": 7}


def draft_kind(project: str, ticket: dict) -> str:
    """Waar een concept staat met zijn intake en de goedkeuring: running (de intake loopt), failed (de laatste intake
    mislukte), due (de intake moet nog), incomplete (eerst doel en acceptatie invullen), asks (er staan vragen open),
    approve (alleen de goedkeuring ontbreekt), of leeg."""
    if work.intake_running(project, ticket["id"]):
        return "running"
    if ui.run.intake_due(ticket):                      # ook als iemand de status al met de hand op klaar zette
        if not ui.run.intake_ready(ticket):
            return "incomplete"
        failed = work.intake_state(project, ticket["id"]).get("status") == "mislukt"
        # Lopen de intakes op de achtergrond al, dan is dit ticket aan de beurt zodra er plaats is (of net gestart).
        fresh = not failed or ticket["path"].stat().st_mtime > float(work.intake_state(project, ticket["id"])
                                                                      .get("begin") or 0)
        if fresh and ui.run.intakes_active(project):
            return "queued"
        return "failed" if failed else "due"
    if ticket["meta"].get("status", "").lower() == "klaar":
        return ""
    if ui.open_questions(ticket):
        return "asks"
    return "" if ui.other_problems(ticket) else "approve"


def approve_stage(form: dict) -> str:
    """Zet elk concept van een stadium (of van de tickets zonder stadium) op klaar waarbij de intake niets meer vraagt.
    Geeft een foutmelding terug, of leeg."""
    project, eid, stage = form.get("project", ""), form.get("epic", ""), form.get("stadium", "")
    if project not in ui.projects() or not re.fullmatch(r"E-\d+", eid) or not re.fullmatch(r"\d{0,4}", stage):
        return "This stage does not exist."
    nr = int(stage or 0)
    v = ui.view(project)
    found = [t for t in v["items"] if t["epic"] == eid and t["stage"] == nr and v["states"].get(t["id"]) == "concept"
             and draft_kind(project, t) == "approve"]
    if not found:
        return "No ticket of this stage waits only for approval."
    errors = [f'{t["id"]}: {tr(e)}' for t in found for e in [ui.set_ready(t)] if e]
    return "; ".join(errors)


def intake_form(project: str, name: str, label: str, here: str = "") -> str:
    return ('<form method="post" action="/intake"' + confirm("This starts a session that reads the ticket and the code. "
                                                             "Go on?") + ">"
            + ui.hidden(project=project, naam=name, **({"back": here} if here else {}))
            + f'<button class="go">{esc(label)}</button></form>')


def approve_all_form(project: str, eid: str, stage: int, count: int, here: str) -> str:
    return ('<form method="post" action="/klaar-alle"' + confirm(f"Approve {count} tickets? After that they may run.")
            + ">" + ui.hidden(project=project, epic=eid, stadium=str(stage), back=here)
            + f'<button class="go">Approve {count} tickets</button></form>')


def confirm(text: str) -> str:
    """Een onsubmit die eerst vraagt of het mag."""
    return f' onsubmit="return confirm({esc(json.dumps(text))})"'


def approve_form(project: str, eid: str, nr: int, here: str) -> str:
    return ('<form method="post" action="/keur"' + confirm("Approve this stage? The next stage then comes up.") + ">"
            + ui.hidden(project=project, id=eid, nr=str(nr), back=here) + '<button class="go">Approve</button></form>')


def ticket_item(project: str, v: dict, ticket: dict, state: str, here: str, repo: bool) -> dict:
    """Een ticket dat op de eigenaar wacht: wat er speelt en wat hij er vanaf deze regel aan kan doen."""
    tid, name = ticket["id"], ticket["path"].stem
    url = ui.ticket_url(project, name)
    note, actions = NEEDS[state], f'<a class="btn" href="{esc(url)}">Open</a>'
    details = f'<a class="btn" href="{esc(url)}">Details</a>'
    if state == "wacht op toestemming":
        found = work.waiting_permission(project, tid)
        perms = (found[1].get("permissions") or []) if found else []
        if perms:
            note = "wants to change " + ", ".join(p["file"] for p in perms)
            if not found[1].get("questions"):          # met vragen erbij: op de pagina van het ticket beantwoorden
                fields = {"project": project, "naam": name, "back": here,
                          **{f"pad{i}": "on" for i in range(len(perms))}}
                actions = ('<form method="post" action="/toestemming">' + ui.hidden(**fields)
                           + f'<button class="go" name="doe" value="toe" onclick="return confirm('
                             f'{esc(json.dumps(ALLOW))})">Allow</button>'
                             '<button name="doe" value="weiger">Deny</button></form>' + details)
    elif state == "wacht op antwoord":
        actions = f'<a class="btn go" href="{esc(url)}">Answer</a>'
    elif state == "gezakt":
        last = next((r for r in reversed(v["rows"]) if r["ticket"] == tid and r["agent_status"] != "intake"), None)
        if last and last.get("failed_step"):
            note = f'the gate failed at {last["failed_step"]}'
    elif repo:
        info = work.last_changes(project, tid)[1]
        merge = state == work.LANDING
        if merge or (info.get("changed") and not info.get("mixed")):
            ask = ("Put this work on the branch of the project? Nothing is pushed." if merge else
                   f'Commit {len(info["changed"])} changed file(s) of this ticket? Nothing is pushed.')
            actions = (f'<form method="post" action="/commit"{confirm(ask)}>'
                       + ui.hidden(project=project, naam=name, back=here)
                       + f'<button class="go">{"Merge" if merge else "Commit"}</button></form>' + details)
        elif info.get("changed"):
            note = f'passed; {len(info["mixed"])} of its {len(info["changed"])} files were already changed before the run'
            actions = f'<a class="btn" href="{esc(url)}">Review</a>'
    return {"project": project, "ref": tid, "pill": state_pill(state), "note": note, "rank": RANK.get(state, 5),
            "title": ticket["meta"].get("titel", ""), "url": url, "actions": actions, "extra": ""}


def needs(views: dict, procs: list[dict], here: str = "/") -> list[dict]:
    """Alles wat op de eigenaar wacht, over alle projecten: tickets, stadia, de planner, het onderzoek en de opzet.
    'here': het adres waar de knoppen in een regel naar terugkeren. Hooguit eens per 3 seconden per adres."""
    if time.time() - _needs["at"] > 3:
        _needs.update(at=time.time(), by={})
    if here in _needs["by"]:
        return _needs["by"][here]
    out = []
    for project, v in views.items():
        repo = None
        ready: dict = {}                               # (epic, stadium) -> concepten die alleen goedkeuring missen
        for ticket in v["items"]:
            tid, state = ticket["id"], v["states"][ticket["id"]]
            if state == "concept":
                kind, url = draft_kind(project, ticket), ui.ticket_url(project, ticket["path"].stem)
                title = ticket["meta"].get("titel", "")
                if kind in ("asks", "approve") and ticket["meta"].get("intake", "").strip().lower() != "gedaan":
                    kind = ""                          # een concept van vóór de verplichte intake: zoals vroeger
                if kind == "asks":
                    count = len(ui.open_questions(ticket))
                    out.append({"project": project, "ref": tid, "title": title, "url": url, "rank": 1, "extra": "",
                                "pill": pill("Intake asks", "you"),
                                "note": f"{count} open question{'s' if count != 1 else ''} before it can run",
                                "actions": f'<a class="btn go" href="{esc(url)}">Answer</a>'})
                elif kind == "failed":
                    out.append({"project": project, "ref": tid, "title": title, "url": url, "rank": 5, "extra": "",
                                "pill": pill("Intake failed", "bad"), "note": "the intake did not finish",
                                "actions": intake_form(project, ticket["path"].stem, "Run it again", here)
                                + f'<a class="btn" href="{esc(url)}">Details</a>'})
                elif kind == "approve":
                    ready.setdefault((ticket["epic"], ticket["stage"]), []).append(ticket)
                continue
            if state not in NEEDS or ui.is_busy(project, tid, procs):
                continue
            if repo is None:
                repo = bool(work.is_repo(v["profile"]["root"]))
            out.append(ticket_item(project, v, ticket, state, here, repo))
        # Concepten waarvan de intake klaar is en niets meer vraagt: één regel per stadium (met één knop voor
        # allemaal), een los ticket op een eigen regel.
        for (eid, nr), group in sorted(ready.items()):
            if eid and len(group) > 1:
                out.append({"project": project, "ref": f"{eid}" + (f" stage {nr}" if nr else ""), "rank": 3,
                            "title": f"{len(group)} tickets ready to approve", "url": epic_url(project, eid),
                            "pill": pill("Approve", "you"), "extra": "",
                            "note": "the intake asks nothing more: " + ", ".join(t["id"] for t in group),
                            "actions": approve_all_form(project, eid, nr, len(group), here)
                            + f'<a class="btn" href="{esc(epic_url(project, eid))}">Details</a>'})
                continue
            for ticket in group:
                url = ui.ticket_url(project, ticket["path"].stem)
                out.append({"project": project, "ref": ticket["id"], "title": ticket["meta"].get("titel", ""),
                            "url": url, "rank": 3, "pill": pill("Approve", "you"), "extra": "",
                            "note": "the intake asks nothing more; approve it to let it run",
                            "actions": '<form method="post" action="/klaar">'
                            + ui.hidden(project=project, naam=ticket["path"].stem, back=here)
                            + '<button class="go">Approve</button></form>'
                            + f'<a class="btn" href="{esc(url)}">Details</a>'})
        known = {e["id"]: e for e in v["epics"]}
        plans = ui.RUNS / project / "_plan"
        planned = {d.name for d in plans.glob("E-*") if d.is_dir()} if plans.is_dir() else set()
        for eid in sorted(set(known) | planned):
            if ui.is_busy(project, eid, procs):
                continue
            title, url = (known[eid]["meta"].get("titel", "") if eid in known else ""), epic_url(project, eid)
            wait = work.waiting(project, eid)
            if wait:
                draft = wait[1].get("fase") == planner.CONCEPT
                out.append({"project": project, "ref": eid, "title": title, "url": url, "rank": 3, "extra": "",
                            "pill": pill("Draft plan" if draft else "Briefing", "you"),
                            "note": "the planner waits for your " + ("OK on the plan" if draft else "reply"),
                            "actions": f'<a class="btn go" href="{esc(url)}">{"Review plan" if draft else "Reply"}</a>'})
            mine = [x for x in v["items"] if x["epic"] == eid]
            for s in work.stages(known.get(eid), mine, v["states"]):
                if s["stand"] != work.TEST:
                    continue
                test = (f'<details id="test-{esc(project)}-{esc(eid)}-{s["nr"]}"><summary>What to test</summary>'
                        f'{esc(s["test"])}</details>' if s["test"] else "")
                out.append({"project": project, "ref": f"{eid} stage {s['nr']}", "title": s["titel"] or title,
                            "url": url, "rank": 2, "pill": pill("Your test", "you"), "extra": test,
                            "note": f"{s['af']} of {len(s['tickets'])} tickets done; test it, then approve",
                            "actions": approve_form(project, eid, s["nr"], here)
                            + f'<a class="btn" href="{esc(url)}">Details</a>'})
        for what, state, url in (("Research", ui.research_state(project, procs)[0], ui.research_url(project)),
                                 ("Setup", ui.setup_state(project, procs)[0], ui.setup_url(project))):
            if state == "vraag":
                out.append({"project": project, "ref": what.lower(), "title": what, "url": url, "rank": 4, "extra": "",
                            "pill": pill(what, "you"), "note": f"the {what.lower()} session waits for your reply",
                            "actions": f'<a class="btn go" href="{esc(url)}">Reply</a>'})
    out.sort(key=lambda item: (item["rank"], item["project"]))
    _needs["by"][here] = out
    return out


def nonstop_button(project: str, here: str) -> str:
    """De schakelaar van doorwerken, bovenaan elke pagina. Of sessies vragen mogen stellen blijft zoals het stond."""
    mode = work.nonstop(project)
    if mode["aan"]:
        return ('<form method="post" action="/doorwerken">' + ui.hidden(project=project, back=here)
                + '<button class="s you" title="Switch nonstop off; a running ticket still finishes its work">'
                  "<i></i>Nonstop on</button></form>")
    fields = {"project": project, "back": here, "aan": "on", **({"vragen": "on"} if mode["vragen"] else {})}
    return (f'<form method="post" action="/doorwerken"{confirm(NONSTOP)}>' + ui.hidden(**fields)
            + '<button class="s plain" title="Switch nonstop on"><i></i>Nonstop off</button></form>')


def nonstop_lines(views: dict, procs: list[dict]) -> str:
    """Per project waar doorwerken aanstaat, of vanzelf stopte: wat het nu doet. De reden komt van de harness zelf."""
    out = []
    for project in views:
        mode = work.nonstop(project)
        if mode["aan"]:
            running = ", ".join(dict.fromkeys(p["ticket"] for p in procs if p["project"] == project and p["ticket"]))
            held = work.waiting_any(project)
            now = (f"running {running}" if running else f"paused: {', '.join(held)} waits for you" if held
                   else f"nothing is next ({mode['wacht']})" if mode["wacht"]
                   else f"the next ticket starts within {ui.WATCH_S} seconds")
            out.append(f'<div class="row">{pill("Nonstop on", "you")}<span class="num">{esc(project)}</span>'
                       f'<span class="what">{esc(now)}</span><span class="num">since {esc(ui.when(mode["sinds"]))}'
                       "</span></div>")
        elif mode["gestopt"] and mode["gestopt"] != "uitgezet door jou":
            out.append(f'<div class="row">{pill("Nonstop stopped", "bad")}<span class="num">{esc(project)}</span>'
                       f'<span class="what">{esc(mode["gestopt"])}</span><span class="num">{esc(ui.when(mode["om"]))}'
                       "</span></div>")
    return "".join(out)


# --- de gebruikslimiet van het abonnement ------------------------------------------------------------------------

_limit: dict = {"thread": None, "error": ""}            # het verversen dat nu loopt, en waarom het laatste mislukte
LIMIT_ERRORS = {"no_claude": 'Claude Code ("claude") was not found.',
                "timeout": "Claude Code gave no answer within two minutes.",
                "start": "Claude Code does not start", "error": "Refreshing failed",
                "none": "Claude Code reported no plan limit. With an API key there is none."}
LIMIT_SHORT = {"five_hour": "5h", "seven_day": "Wk", "seven_day_opus": "Wk Opus", "seven_day_sonnet": "Wk Sonnet",
               "overage": "Extra"}
DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def day_time(unix: float) -> str:
    """Een tijdstip met de dag erbij ('Tue 1 Dec 02:00'): de reset van een weekvenster ligt dagen vooruit."""
    t = time.localtime(unix)
    return f"{DAYS[t.tm_wday]} {t.tm_mday} {MONTHS[t.tm_mon - 1]} {t.tm_hour:02d}:{t.tm_min:02d}"


def limit_kind(left: int) -> str:
    return "bad" if left <= 10 else "you" if left <= 25 else "plain"


def limit_refreshing() -> bool:
    thread = _limit["thread"]
    return bool(thread and thread.is_alive())


def limit_refresh() -> None:
    """Start het verversen op de achtergrond. De vraag aan Claude duurt enkele seconden, en de pagina handelt één
    verzoek tegelijk af: zo blijft ze intussen bruikbaar."""
    if limit_refreshing():
        return

    def ask_once() -> None:
        try:
            code, detail = limits.refresh()
            _limit["error"] = (LIMIT_ERRORS.get(code, code) + (f": {detail}" if detail else "")) if code else ""
        except Exception as exc:                           # de draad mag de pagina niet raken
            _limit["error"] = f"Refreshing failed: {exc}"

    _limit["error"] = ""
    _limit["thread"] = threading.Thread(target=ask_once, name="limiet", daemon=True)
    _limit["thread"].start()


def limit_pills() -> str:
    """Bovenaan elke pagina: wat er nog over is in het venster van 5 uur en in het weekvenster; een ander venster
    alleen als het bijna op is. Alle vensters, met de resettijd, staan op Needs you."""
    out = []
    for w in limits.state():
        if w["left"] is None or (w["name"] not in ("five_hour", "seven_day") and w["left"] > 25):
            continue
        name = limits.label(w["name"], english=True)
        title = f"Plan limit, {name.lower()}: {w['left']}% left" \
                + (f"; resets {day_time(w['resets'])}" if w["resets"] else "") + f". Read {day_time(w['at'])}."
        # Op een telefoon de korte vorm ('Wk 93%'), zodat de bovenbalk daar klein blijft.
        short = LIMIT_SHORT.get(w["name"], name)
        out.append(f'<a href="/#limits" title="{esc(title)}"><span class="s {limit_kind(w["left"])}"><i></i>'
                   f'<span class="lg">{esc(name)} {w["left"]}% left</span>'
                   f'<span class="sm">{esc(short)} {w["left"]}%</span></span></a>')
    return "".join(out)


def limit_rows(here: str) -> str:
    """Op Needs you: per venster wat er over is, wanneer het opnieuw begint en van wanneer de meting is."""
    out = ['<h2 id="limits">Plan limits</h2>']
    found = limits.state()
    newest = max((w["at"] for w in found), default=0)
    for w in found:
        name = limits.label(w["name"], english=True)
        if w["past"]:
            kind, what = "draft", f"Started again {day_time(w['resets'])}; no reading since."
        elif w["left"] is None:
            kind, what = "draft", "Claude Code did not report the usage."
        else:
            kind = limit_kind(w["left"])
            what = f"{w['left']}% left <small>({100 - w['left']}% used)</small>"
        resets = f"resets {day_time(w['resets'])}" if w["resets"] and not w["past"] else ""
        # Een venster dat de laatste melding niet meer noemde, krijgt zijn eigen (oudere) meettijd erbij.
        older = f" · read {day_time(w['at'])}" if newest - w["at"] > 60 else ""
        out.append(f'<div class="row">{pill(name, kind)}<span class="what">{what}</span>'
                   f'<span class="num">{esc(resets + older)}</span></div>')
    busy = limit_refreshing()
    note = ("Asking Claude one short question..." if busy else
            f"Read {day_time(newest)}. Claude Code reports these with every session; Refresh asks one short "
            "question, which uses a very small part of your plan." if found else
            "No reading yet. Claude Code reports the plan limits with every session; Refresh asks one short "
            "question to get them now, which uses a very small part of your plan.")
    out.append(f'<div class="row"><span class="what"><small>{esc(note)}</small></span><span class="acts">'
               '<form method="post" action="/limiet">' + ui.hidden(back=here)
               + f'<button{" disabled" if busy else ""}>Refresh</button></form></span></div>')
    if _limit["error"] and not busy:
        out.append(f'<p class="bad">{esc(tr(_limit["error"]))}</p>')
    return "".join(out)


def page_needs(only: str = "", here: str = "/") -> str:
    views, broken = all_views()
    procs, error = ui.processes()
    out = [f'<p class="bad">{esc(project)}: {esc(why)}</p>' for project, why in broken.items()]
    found = needs(views, procs, here)
    counts: dict = {}
    for item in found:
        counts[item["project"]] = counts.get(item["project"], 0) + 1
    only = only if only in counts else ""
    if len(counts) > 1:
        out.append('<div class="chips" style="margin:0 0 10px">'
                   + f'<a class="btn chip{"" if only else " on"}" href="/">All {len(found)}</a>'
                   + "".join(f'<a class="btn chip{" on" if name == only else ""}" href="/?project={quote(name)}">'
                             f"{esc(name)} {count}</a>" for name, count in sorted(counts.items())) + "</div>")
    for item in found:
        if only and item["project"] != only:
            continue
        out.append(f'<div class="row">{item["pill"]}<span class="num"><a href="{esc(item["url"])}">{esc(item["ref"])}'
                   f'</a> · {esc(item["project"])}</span>'
                   f'<span class="what">{esc(item["title"])}<br><small>{esc(item["note"])}</small></span>'
                   f'<span class="acts">{item["actions"]}</span>{item["extra"]}</div>')
    if not found:
        out.append('<p class="empty">Nothing waits for you.</p>')
    out.append('<h2 id="running">Running</h2>')
    if error:
        out.append(f'<p class="bad">The running processes could not be read: {esc(error)}</p>')
    for proc in procs:
        ident, project = proc["ticket"], proc["project"]
        ticket = next((t for t in views.get(project, {}).get("items", []) if t["id"] == ident), None)
        epic = bool(re.fullmatch(r"E-\d+", ident or ""))
        url = (ui.ticket_url(project, ticket["path"].stem) if ticket else epic_url(project, ident) if epic else "")
        watch = (f'/gesprek?project={quote(project)}&naam={quote(ticket["path"].stem)}' if ticket else
                 f"/gesprek?project={quote(project)}&epic={quote(ident)}" if epic else "")
        ref = f'<a href="{esc(url)}">{esc(ident)}</a>' if url else esc(ident)
        folder = ui.log_dir(proc, procs)
        doing = tr(ui.gate_line(folder)) if proc["command"] in ui.RUN_JOBS else ""
        out.append(f'<div class="row">{pill(proc["command"], "run")}<span class="num">{ref} · {esc(project)}</span>'
                   f'<span class="what">{esc(doing)}</span><span class="num">since {esc(ui.when(proc["start"]))}</span>'
                   + (f'<span class="acts"><a class="btn" href="{esc(watch)}">Watch</a></span>' if watch else "")
                   + "</div>")
    if not procs and not error:
        out.append('<p class="empty">No session, gate or eval is running.</p>')
    out.append(nonstop_lines(views, procs))
    out.append(limit_rows(here))
    return "".join(out)


# --- Work: de epics van een project met hun stadia en tickets ----------------------------------------------------

def shown(state: str, show: str) -> bool:
    return (not show or (show == "needs" and state in NEEDS) or (show == "draft" and state == "concept")
            or (show == "ready" and state == "klaar") or (show == "done" and state == "vastgelegd"))


def ticket_row(project: str, ticket: dict, state: str) -> str:
    after = "after " + ", ".join(ticket["after"]) if ticket["after"] else ""
    ask = ask_url(project, ticket=ticket["id"])
    return (f'<div class="tk"><a class="num" href="{ui.ticket_url(project, ticket["path"].stem)}">{esc(ticket["id"])}</a>'
            f'<span class="t" title="{esc(ticket["meta"].get("titel", ""))}">{esc(ticket["meta"].get("titel", ""))}</span>'
            f'<span class="num after">{esc(after)}</span>{state_pill(state)}'
            f'<a class="btn q" href="{esc(ask)}" aria-label="Ask about {esc(ticket["id"])}">?</a></div>')


def ticket_rows(project: str, group: list[dict], states: dict, show: str, ident: str) -> str:
    """De tickets van één stadium, in volgorde van nummer. Vastgelegde tickets klappen in als het er veel zijn."""
    def key(t: dict) -> tuple:
        hit = re.search(r"\d+", t["id"])
        return (int(hit.group()) if hit else 0, t["id"])
    group = sorted((t for t in group if shown(states[t["id"]], show)), key=key)
    done = [t for t in group if states[t["id"]] == "vastgelegd"]
    if show or len(done) <= 4:
        return "".join(ticket_row(project, t, states[t["id"]]) for t in group)
    rest = [t for t in group if states[t["id"]] != "vastgelegd"]
    return (f'<details class="more" id="done-{esc(ident)}"><summary>{len(done)} committed tickets</summary>'
            + "".join(ticket_row(project, t, "vastgelegd") for t in done) + "</details>"
            + "".join(ticket_row(project, t, states[t["id"]]) for t in rest))


def stage_row(project: str, eid: str, s: dict, plan: int = 0, upto: int = 0, here: str = "") -> str:
    """Eén stadium. 'upto': het laatste van een rij stadia die nog niet zijn uitgewerkt; die delen één regel.
    'plan': het stadium dat als eerstvolgende uitgewerkt kan worden (0: geen knop)."""
    label, kind = STAGE.get(s["stand"], (s["stand"], "plain"))
    count = f'{s["af"]} of {len(s["tickets"])} done' if s["tickets"] and s["stand"] == work.OPEN else ""
    name = f'Stage {s["nr"]}' + (f'-{upto}' if upto > s["nr"] else "")
    out = [f'<div class="st"><span class="lab">{name}</span><span class="ttl">{esc(s["titel"])}</span>',
           f'<span class="num">{count}</span>' if count else "", pill(label, kind)]
    if s["stand"] == work.TEST:
        out.append(approve_form(project, eid, s["nr"], here))
        if s["test"]:
            out.append(f'<details id="test-{esc(eid)}-{s["nr"]}"><summary>What to test</summary>{esc(s["test"])}</details>')
    elif plan:
        out.append(f'<a class="btn" href="{epic_url(project, eid)}#plan-next">Plan stage {plan}</a>')
    return "".join(out) + "</div>"


def known_html(project: str, back: str) -> str:
    """De stappen van de poort die als bekende fout gemerkt zijn: zolang ze zakken, slagen tickets toch."""
    marks = ui.gate.known(project)
    out = []
    for step, info in marks.items():
        since = ui.when(str(info.get("sinds", "")))
        out.append(band(
            "plain", "Known failing check", f"The gate step <code>{esc(step)}</code> fails and does not count",
            f"<p>It already failed before the harness came in (marked {esc(since)}). Tickets pass while it fails; the "
            "mark clears itself the first time the step passes.</p>"
            f'<form method="post" action="/opzet" onsubmit="return confirm(\'From now on every ticket fails while '
            f"this step fails. Go on?')\">" + ui.hidden(project=project, doe="vergeet", stap=step, back=back)
            + "<button>Count this step again</button></form>"))
    return "".join(out)


def loose_html(project: str) -> str:
    """Vóór het eerste ticket: wat er in de projectmap niet is vastgelegd. Dat is werk van de eigenaar van vóór de
    harness; daarna houdt elke run zelf bij wat er vooraf al gewijzigd was."""
    try:
        profile = ui.load_profile(project)
    except SystemExit:
        return ""
    found = survey.look(profile["root"])
    count = found["changed_count"]
    if not count:
        return ""
    shown_files = found["changed"][:40]
    files = "".join(f"<li><code>{esc(path)}</code></li>" for path in shown_files)
    more = f"<li>and {count - len(shown_files)} more</li>" if count > len(shown_files) else ""
    why = ("Tickets run in their own folder from the last commit, so they do not see these changes."
           if work.separate(profile) else "A ticket that touches one of these files is not committed automatically.")
    doc = ui.bootstrap.BLUEPRINT_DOC                       # de opzet schreef de blauwdruk zelf in de projectmap
    wrote = (f" The list includes the blueprint the setup wrote ({esc(doc)})."
             if any(path in (doc, doc.split("/")[0] + "/") for path in found["changed"]) else "")
    return band("plain", "Before the first ticket",
                f"{count} uncommitted change{'' if count == 1 else 's'} in the project folder",
                f"<p>{why} Commit them yourself first, so they stay apart from what the sessions do.{wrote}</p>"
                f"<details><summary>Show the files</summary><ul>{files}{more}</ul></details>")


def page_work(project: str, show: str = "") -> str:
    views, broken = all_views()
    if project in broken:
        return f'<p class="bad">{esc(broken[project])}</p>'
    v = views[project]
    procs, _ = ui.processes()
    show = show if show in dict(FILTERS) else ""
    states = {t["id"]: "bezig" if ui.is_busy(project, t["id"], procs) else v["states"][t["id"]] for t in v["items"]}
    cost: dict = {}
    for row in v["rows"]:
        cost[row["ticket"]] = cost.get(row["ticket"], 0.0) + float(row["cost_usd"] or 0)
    counts = {key: sum(shown(s, key) for s in states.values()) for key, _ in FILTERS}
    out = ['<div class="head"><h1>Work</h1>'
           f'<span class="num">{len(v["items"])} tickets · {money(sum(cost.values()))}</span>'
           f'<a class="btn q" href="{ui.ask_url(project)}" aria-label="Ask about {esc(project)}">?</a>'
           f'<a class="btn" href="/plan?project={quote(project)}">New epic</a>'
           f'<a class="btn go" href="/nieuw?project={quote(project)}">New ticket</a></div>',
           '<div class="chips">' + "".join(
               f'<a class="btn chip{" on" if key == show else ""}" href="{work_url(project, key)}">{label} {counts[key]}</a>'
               for key, label in FILTERS) + "</div>"]
    out.append(known_html(project, work_url(project, show)))
    if not any(row["ticket"] in states for row in v["rows"]):      # nog geen enkel ticket heeft gedraaid
        out.append(loose_html(project))
    for epic in v["epics"]:
        eid = epic["id"]
        mine = [t for t in v["items"] if t["epic"] == eid]
        if show and not any(shown(states[t["id"]], show) for t in mine):
            continue
        found = work.stages(epic, mine, v["states"])
        wait, busy = work.waiting(project, eid), ui.is_busy(project, eid, procs)
        note = (pill("Draft plan" if wait[1].get("fase") == planner.CONCEPT else "Briefing", "you") if wait
                else pill("Planner running", "run") if busy else "")
        out.append(f'<div class="ep"><span class="num">{esc(eid)}</span>'
                   f'<h2><a href="{epic_url(project, eid)}">{esc(epic["meta"].get("titel", ""))}</a></h2>{note}'
                   f'<span class="num">{len(found)} stages · {money(sum(cost.get(t["id"], 0) for t in mine))}</span>'
                   f'<a class="btn q" href="{ui.ask_url(project, eid)}" aria-label="Ask about {esc(eid)}">?</a></div>')
        upcoming = work.next_stage(found) if not wait and not busy else None
        skip = 0
        for i, s in enumerate(found):
            rows = ticket_rows(project, s["tickets"], states, show, f"{eid}-{s['nr']}")
            if (show and not rows) or s["nr"] <= skip:
                continue
            if s["stand"] == work.EMPTY:
                # Stadia zonder tickets die op elkaar volgen: één regel, met de knop voor het eerstvolgende.
                run = [s]
                for later in found[i + 1:]:
                    if later["stand"] != work.EMPTY:
                        break
                    run.append(later)
                skip = run[-1]["nr"]
                plan = upcoming["nr"] if upcoming and any(r["nr"] == upcoming["nr"] for r in run) else 0
                out.append(stage_row(project, eid, s, plan, skip))
                continue
            out.append(stage_row(project, eid, s, here=work_url(project, show)) + rows)
        loose = [t for t in mine if not t["stage"]]
        rows = ticket_rows(project, loose, states, show, f"{eid}-0")
        if rows:
            out.append('<div class="st"><span class="lab">No stage</span></div>' + rows)
    known = {e["id"] for e in v["epics"]}
    loose = [t for t in v["items"] if t["epic"] not in known]
    rows = ticket_rows(project, loose, states, show, "none")
    if rows:
        out.append(f'<div class="ep"><h2>No epic</h2><span class="num">{len(loose)} tickets</span></div>' + rows)
    if not v["items"] and not v["epics"]:
        out.append(f'<p class="empty">No epics or tickets yet. Plan an epic or add a ticket to start. A new project '
                   f'begins with its <a href="{ui.setup_url(project)}">blueprint</a>.</p>')
    return "".join(out)


def page_more(project: str) -> str:
    """Op een telefoon: wat niet in de balk onderaan past. Zonder project blijft alleen het toevoegen ervan over."""
    items = [("Knowledge", ui.research_url(project)), ("Blueprint", ui.setup_url(project)),
             ("Evals and costs", f"/evals?project={quote(project)}"),
             ("Settings", f"/instellingen?project={quote(project)}")] if project else []
    items.append(("Add a project", "/project"))
    return ("".join(f'<div class="row"><a class="what" href="{esc(url)}">{esc(label)}</a></div>' for label, url in items)
            + '<p><button id="modus2" onclick="document.getElementById(\'modus\').click()">Light or dark mode</button></p>')


def page_no_project() -> str:
    """Een verse installatie heeft nog geen project: de pagina's die er een nodig hebben, wijzen naar het toevoegen."""
    return ('<p>There is no project yet. A project is a folder with code that sessions may work on.</p>'
            '<p><a href="/project">Add a project</a></p>')


# --- een ticket: bovenaan de ene handeling die nu aan de orde is, daaronder tabbladen, ernaast de sessie -----------

KIND = {"gemengd": "mixed", "klein": "small", "middel": "medium", "groot": "large"}
RUN_STATE = {"geslaagd": "passed", "gezakt": "failed", "vraag": "question", "toestemming": "permission",
             "bezig": "running", "geblokkeerd": "blocked", "afgebroken": "stopped"}
TABS = (("", "Status"), ("changes", "Changes"), ("runs", "Runs"), ("ticket", "Ticket"))
# De vaste woorden van de oude pagina in het vak van de sessie en in de lijst met wijzigingen, in het Engels.
CHAT_WORDS = (("'Je antwoord op de vragen van de sessie'", "'Your answer to the questions of the session'"),
              ("'Stuur de sessie een bericht, bijvoorbeeld: dat klopt niet, ik bedoelde ...'",
               "'Send the session a message, for example: that is not right, I meant ...'"),
              ("'Verstuur antwoord' : 'Verstuur'", "'Send answer' : 'Send'"),
              ("'Geen verbinding met de harness.'", "'No connection to the harness.'"))
PANEL_WORDS = (("<b>Gesprek</b>", "<b>Session</b>"), (">alleen het gesprek</a>", ">session only</a>"),
               ("<button disabled>Verstuur</button>", "<button disabled>Send</button>"))
DIFF_WORDS = ((" bestanden, ", " files, "), (" bestand, ", " file, "), ("</span> regels", "</span> lines"),
              (" · volledige diff: ", " · full diff: "), ("<p>Geen gewijzigde bestanden.</p>", "<p>No changed files.</p>"),
              ("Te veel om hier te tonen; zie de volledige diff.", "Too much to show here; see the full diff."))
CHAT = ui.CHAT
for _old, _new in CHAT_WORDS:
    CHAT = CHAT.replace(_old, _new)


def swap(text: str, words: tuple) -> str:
    for old, new in words:
        text = text.replace(old, new)
    return text


def tab_url(project: str, name: str, tab: str = "") -> str:
    return ui.ticket_url(project, name) + (f"&tab={tab}" if tab else "")


def band(kind: str, label: str, title: str, body: str = "") -> str:
    # 'b-' ervoor: de oude pagina kleurt alles met de klasse ok of bad, en dat hoort hier alleen bij het etiket.
    return f'<div class="band b-{kind}"><span class="lab">{esc(label)}</span><h2>{title}</h2>{body}</div>'


def ladder(steps: list[dict]) -> str:
    return ", then ".join(f"{s['model']} ({s['effort']})" for s in steps) or "no model"


def run_form(project: str, name: str, v: dict, ticket: dict, label: str = "Run this ticket") -> str:
    """Het formulier dat een run start, met dezelfde keuzes als op de oude pagina."""
    profile = v["profile"]
    steps = ui.run.ladder_for(ticket, profile, model=ticket["model"])
    out = ['<form method="post" action="/start"' + confirm("This starts a session in the project and then the gate. "
                                                           "Go on?") + ">", ui.hidden(project=project, naam=name),
           f'<label class="chk"><input type="checkbox" name="auto"{"" if profile["ask"] else " checked"}>'
           "Auto mode: the session asks no questions and notes its assumptions</label>"]
    if work.is_repo(profile["root"]):
        out.append(f'<label class="chk"><input type="checkbox" name="vastleggen"'
                   f'{" checked" if profile["auto_commit"] else ""}>Commit by itself once the gate passes '
                   "(nothing is pushed)</label>")
    if work.nonstop(project)["aan"]:
        out.append("<p><small>Nonstop is on for this project: the next ticket follows by itself.</small></p>")
    else:
        out.append(f'<label class="chk"><input type="checkbox" name="volgende"'
                   f'{" checked" if profile["auto_next"] else ""}>Then pick up the next ticket by itself (stops at a '
                   "question, a failed gate or your test of a stage)</label>")
    scope = ""
    if ui.selects(profile):
        found = work.gate_scope(profile, ticket, known=(v["items"], v["states"]))
        scope = " · gate: " + ("full" if found["full"] else "only the checks for the changed files")
    out.append(f'<div class="line"><button class="go">{esc(label)}</button>'
               f"<small>Model: {esc(ladder(steps))}{scope}</small></div></form>")
    return "".join(out)


def permission_form(project: str, name: str, state: dict) -> str:
    rows = []
    for i, p in enumerate(state.get("permissions") or []):
        rows.append(f'<label class="chk"><input type="checkbox" name="pad{i}" checked><span class="num">'
                    f'{esc(p["file"])}</span></label><p class="sub"><b>What:</b> {esc(p.get("change") or "not given")}'
                    f'<br><b>Why:</b> {esc(p.get("reason") or "not given")}</p>')
    said = (f'<details id="p-said"><summary>What the session said</summary>{ui.rich(state["summary"])}</details>'
            if state.get("summary") else "")
    asked = ("<p>The session also asks:</p><ol>" + "".join(f"<li>{esc(str(q))}</li>" for q in state["questions"])
             + "</ol>" if state.get("questions") else "")
    return ('<form method="post" action="/toestemming">' + ui.hidden(project=project, naam=name) + "".join(rows)
            + said + asked + '<label>Note for the session (optional)<textarea name="tekst" rows="3"></textarea></label>'
            + f'<div class="line"><button class="go" name="doe" value="toe" onclick="return confirm('
              f'{esc(json.dumps(ALLOW))})">Allow and continue</button><button name="doe" value="weiger">Deny</button>'
              "</div></form><p><small>Untick what is not allowed: that stays protected. After Deny the session picks "
              "another way or reports that it is blocked.</small></p>")


def answer_form(project: str, name: str, state: dict) -> str:
    done = f"<p>{esc(state['summary'])}</p>" if state.get("summary") else ""
    return (done + "<ol>" + "".join(f"<li>{esc(str(q))}</li>" for q in state.get("questions", [])) + "</ol>"
            '<form method="post" action="/antwoord">' + ui.hidden(project=project, doel=name)
            + '<label>Your answer<textarea name="tekst" rows="6" required></textarea></label>'
              '<button class="go">Send and continue</button></form>')


def intake_round(project: str, tid: str, profile: dict) -> tuple[int, int]:
    """(de ronde die de intake het laatst deed, hoeveel rondes er hoogstens zijn); (0, n) zonder intake."""
    return int(work.intake_state(project, tid, ok=True).get("round") or 0), ui.run.intake_config(profile)["rounds"]


def open_form(project: str, name: str, asked: list[str], rounds: tuple[int, int] = (0, 0)) -> str:
    """De open vragen in het ticket, elk met een vak voor het antwoord (zoals ui.open_questions_form). Daaronder twee
    knoppen: de antwoorden bewaren en het ticket goedkeuren, of de intake nog een ronde laten doen met de antwoorden."""
    bare = [re.sub(r"^[-*]\s+", "", q) for q in asked]
    rows = "".join(f'<p class="sub">{ui.rich_inline(bare[i])}</p>'
                   f'<input type="hidden" name="vraag{i}" value="{esc(q)}">'
                   f'<textarea name="antwoord{i}" rows="3" aria-label="Answer to question {i + 1}"></textarea>'
                   for i, q in enumerate(asked))
    done, most = rounds
    again = ""
    if done:
        last = done + 1 >= most
        where = f"in round {done + 1} of at most {most}" if done < most else "once more"
        again = (f'<button name="opnieuw" value="1">Answer and check again</button>'
                 f'<small>The intake reads your answers {where}'
                 + (" and then asks nothing more: it decides the rest itself and notes it in the ticket" if last
                    else " and asks only what is still open") + ".</small>")
    return ('<form method="post" action="/vragen">' + ui.hidden(project=project, naam=name) + rows
            + '<div class="line"><button class="go" name="klaar" value="1">Answer and approve</button>' + again
            + "</div><p><small>Approve sets the ticket to ready once no question is left open.</small></p></form>")


def commit_form(project: str, name: str, ticket: dict, info: dict, merge: bool, here: str) -> str:
    mixed = info.get("mixed", [])
    ask = ("Put this work on the branch of the project? Nothing is pushed." if merge
           else "Commit these files in the project? Nothing is pushed.")
    subject = f'{ticket["id"]}: {ticket["meta"].get("titel", "")}'
    return (f'<form method="post" action="/commit"{confirm(ask)}>' + ui.hidden(project=project, naam=name, back=here)
            + f'<div class="line"><input name="bericht" aria-label="First line of the commit" value="{esc(subject)}" '
              f'style="flex:1 1 280px;width:auto;margin:0"><button class="go">{"Merge" if merge else "Commit"}</button></div>'
            + (f'<label class="chk"><input type="checkbox" name="force">Also the {len(mixed)} file(s) that were already '
               "changed before the run (other work may be in them)</label>" if mixed and not merge else "") + "</form>")


def said_html(found: dict | None) -> str:
    """Wat de sessie of de poort zei bij een ticket dat stilstaat (de tekst komt van de sessie of de harness)."""
    if not found or not found.get("detail"):
        return ""
    text = found["detail"]
    if text.startswith("Claude Code is niet aangemeld"):   # een vaste zin van de harness (run.AUTH_HELP): in het Engels
        text = tr(text)
    body = (f'<pre class="wrap">{esc(text[-5000:])}</pre>' if found.get("gate") else ui.rich(text))
    return f'<details id="a-detail" open><summary>What the {"gate" if found.get("gate") else "session"} says</summary>{body}</details>'


def ticket_band(project: str, v: dict, ticket: dict, state: str, busy: bool, here: str) -> str:
    """De ene handeling die nu aan de orde is voor dit ticket."""
    name, tid, profile = ticket["path"].stem, ticket["id"], v["profile"]
    wait, perm = work.waiting(project, tid), work.waiting_permission(project, tid)
    problems, info = ui.ticket_problems(ticket), v["order"].get(tid)
    repo, linked = work.is_repo(profile["root"]), v["commits"].get(tid)
    if busy:
        doing = ui.gate_line((work.run_dirs(project, tid) or [None])[-1])
        return band("plain", "Running", "A session is working on this ticket"
                    + (f": {esc(tr(doing))}" if doing else ""),
                    "<p><small>Watch it in the session panel; you can send it a message there.</small></p>")
    if perm:
        files = ", ".join(p["file"] for p in perm[1].get("permissions") or [])
        return band("", "Needs you", f"The session wants to change {esc(files)}", permission_form(project, name, perm[1]))
    if wait:
        return band("", "Needs you", f'The session asks (round {esc(str(wait[1].get("asks", 1)))})',
                    answer_form(project, name, wait[1]))
    kind = draft_kind(project, ticket) if state in ("concept", "klaar") else ""
    if kind == "queued":
        return band("plain", "Intake", "The intake starts in a moment",
                    "<p><small>It runs in the background, a few at a time, and reads the ticket and the code. This "
                    "page shows the result when it is done.</small></p>")
    if kind == "running":
        info = work.intake_state(project, tid)
        return band("plain", "Intake", f'The intake is reading the ticket and the code (round {esc(str(info.get("round", 1)))})',
                    "<p><small>It fills in the kind, size, checks and files, and asks only what it cannot settle "
                    "itself. This page shows the result when it is done.</small></p>")
    if kind in ("due", "failed"):
        info = work.intake_state(project, tid)
        said = (f'<p class="note">{esc(str(info.get("reason", ""))[:600])}</p>' if kind == "failed" else
                "<p><small>Every new ticket gets an intake before it may run: a session that only reads goes through "
                "the ticket and the code, fills in what kind of task it is, and asks only what it cannot settle "
                "itself. It starts by itself when a ticket is created; this one has not had it yet.</small></p>")
        return band("bad" if kind == "failed" else "", "Needs you",
                    "The intake failed" if kind == "failed" else "The intake has not run yet",
                    said + intake_form(project, name, "Run the intake again" if kind == "failed" else "Start the intake"))
    if problems:
        asked = ui.open_questions(ticket)
        rest = ui.other_problems({**ticket, "sections": {k: s for k, s in ticket["sections"].items() if k != "open vragen"}})
        from_intake = bool(asked) and ticket["meta"].get("intake", "").strip().lower() == "gedaan"
        # Vraagt de intake iets, dan zijn de vragen zelf het punt; de lijst van wat nog ontbreekt zegt dan niets nieuws.
        body = "" if from_intake and not rest else \
            "<ul>" + "".join(f"<li>{esc(tr(p))}</li>" for p in problems) + "</ul>"
        if asked:
            body += open_form(project, name, asked, intake_round(project, tid, profile))
        if kind == "incomplete":
            body += ("<p><small>Fill in the goal and the acceptance in the ticket file; then start the intake here."
                     "</small></p>")
        elif rest:
            body += "<p><small>Fix the other points in the ticket file first; then it can be approved here.</small></p>"
        elif not asked:
            body += ('<form method="post" action="/klaar"' + confirm("Approve this ticket? After that it may run.")
                     + ">" + ui.hidden(project=project, naam=name) + '<button class="go">Approve</button></form>')
        title = ("The intake asks" if asked and ticket["meta"].get("intake", "").strip().lower() == "gedaan"
                 else "Ready to approve" if not asked and not rest else "Not ready to run yet")
        return band("", "Needs you", title, body)
    if state == work.LANDING:
        changed = work.last_changes(project, tid)[1]
        return band("", "Needs you", "Passed in its own work folder, not on the project branch yet",
                    commit_form(project, name, ticket, changed, True, here))
    if state == "geslaagd" and repo and not linked:
        changed = work.last_changes(project, tid)[1]
        if changed.get("changed"):
            count, mixed = len(changed["changed"]), len(changed.get("mixed", []))
            title = f"{count} changed file(s) are not committed" + (
                f"; {mixed} were already changed before the run" if mixed else "")
            return band("", "Needs you", title, commit_form(project, name, ticket, changed, False, here))
        return band("", "Needs you", "Passed, not committed",
                    "<p><small>This run did not record which files it changed. Commit them yourself with the ticket id "
                    "in the message.</small></p>")
    if info and (info["wacht_op"] or info["stadia"]):
        why = ([f"waits for {', '.join(info['wacht_op'])}"] if info["wacht_op"] else []) + work.stage_notes(info["stadia"])
        return band("plain", "Not up yet", "This ticket comes after other work",
                    "<ul>" + "".join(f"<li>{esc(tr(w))}</li>" for w in why) + "</ul>")
    if state in ("klaar", "gezakt", "geblokkeerd"):
        found = work.diagnose(project, ticket, state) if state != "klaar" else None
        title = {"klaar": "Ready to run", "gezakt": "The gate failed",
                 "geblokkeerd": "The session could not continue"}[state]
        hint = ("" if state == "klaar" else "<p><small>Change the ticket file if the reason is in the ticket, pick a "
                "stronger model below if you want, then run it again. The new session starts from the changes that "
                "are in the project now.</small></p>")
        return band("" if state == "klaar" else "bad", "Needs you" if state != "klaar" else "Ready", title,
                    said_html(found) + hint + run_form(project, name, v, ticket,
                                                       "Run this ticket" if state == "klaar" else "Run again"))
    if linked:
        return band("ok", "Done", "Committed as " + ", ".join(f"<code>{esc(c['hash'])}</code>" for c in linked))
    return band("ok", "Done", "Passed")


def files_html(project: str, name: str, tid: str, busy: bool, failed: bool) -> str:
    """De bijlagen van een ticket: wat er staat, weghalen en toevoegen (zoals ui.attachments_html)."""
    folder = ui.knowledge.ticket_files_dir(project, tid)
    if not folder:
        return ""
    out = ['<div class="sec"><span class="lab">Attachments</span>']
    if failed:
        out.append('<p class="bad">The ticket was saved, the files were not. Add them again below.</p>')
    for p in ui.knowledge.ticket_files(project, tid):
        remove = ("" if busy else '<form method="post" action="/bijlage" style="margin:0"'
                  + confirm("Remove this file from the ticket?") + ">" + ui.hidden(project=project, naam=name, weg=p.name)
                  + "<button>Remove</button></form>")
        out.append(f'<div class="f"><span class="num">{esc(p.name)}</span><small>{p.stat().st_size // 1024 + 1} kB'
                   f"</small>{remove}</div>")
    if busy:
        out.append("<p><small>Adding is possible again when the run is done.</small></p>")
    else:
        out.append('<form method="post" action="/bijlage" enctype="multipart/form-data" class="line">'
                   + ui.hidden(project=project, naam=name)
                   + '<input type="file" name="documenten" multiple required aria-label="Files to add" '
                     'style="flex:1 1 240px;width:auto;margin:0"><button>Add</button></form>'
                     "<p><small>The session that runs this ticket may read them, not change them.</small></p>")
    return "".join(out) + "</div>"


def tab_status(project: str, v: dict, ticket: dict, state: str, busy: bool, failed: bool) -> str:
    name, tid, profile = ticket["path"].stem, ticket["id"], v["profile"]
    out = []
    when, model, cost, took, link = ui.last_run(project, ticket, v["rows"], ui.processes()[0])
    if model or took:
        out.append('<div class="sec"><span class="lab">Last run</span><div class="num ink">'
                   + " · ".join(x for x in (when, model, cost.replace("$ ", "$"), took) if x)
                   + f"</div><small>{link.replace('>runs/', '>log folder: runs/')}</small></div>")
    info = work.last_changes(project, tid)[1]
    if info.get("changed"):
        flags = {**{f: "not listed in the ticket" for f in info.get("unlisted", [])},
                 **{f: "from an earlier run" for f in info.get("earlier", [])},
                 **{f: "changed before the run" for f in info.get("mixed", [])}}
        rows = "".join(f'<div class="f"><span class="num">{esc(f)}</span><small>{esc(flags.get(f, ""))}</small></div>'
                       for f in info["changed"][:8])
        more = (f'<div class="f" style="border:0"><a href="{tab_url(project, name, "changes")}">'
                f'{len(info["changed"]) - 8} more</a></div>' if len(info["changed"]) > 8 else "")
        out.append(f'<div class="sec"><span class="lab">Changed files</span>{rows}{more}</div>')
    if not busy:
        default = "default of the profile: " + ladder(ui.run.ladder_for(ticket, profile))
        out.append('<div class="sec"><span class="lab">Model for this ticket</span>'
                   '<form method="post" action="/model" class="line">' + ui.hidden(project=project, naam=name)
                   + ui.model_select(profile["models"], ticket["model"], default).replace(
                       "<select ", '<select aria-label="Model" style="flex:1 1 240px;width:auto;margin:0" ', 1)
                   + "<button>Save</button></form></div>")
    out.append(files_html(project, name, tid, busy, failed))
    if not busy and not work.waiting(project, tid) and state in ("concept", "klaar") \
            and not work.intake_running(project, tid):
        done = int(work.intake_state(project, tid, ok=True).get("round") or 0)
        out.append('<div class="sec"><span class="lab">Intake</span><p><small>A session that only reads goes through '
                   "the ticket and the code and notes in the ticket what kind of task it is, how large, which files "
                   "it touches and which questions are open"
                   + (f". It did {done} round{'s' if done != 1 else ''} so far; another round continues the same "
                      "session and reads what changed in the ticket" if done else "") + ".</small></p>"
                   '<form method="post" action="/intake"' + confirm("This starts a session that reads the project and "
                                                                    "completes the ticket. Go on?") + ">"
                   + ui.hidden(project=project, naam=name)
                   + f"<button>{'Run another intake round' if done else 'Run the intake'}</button></form></div>")
    return "".join(out) or '<p class="empty">Nothing has run yet.</p>'


def tab_changes(project: str, v: dict, ticket: dict, state: str) -> str:
    tid, linked = ticket["id"], v["commits"].get(ticket["id"])
    out = []
    if linked:
        out.append('<div class="sec"><span class="lab">Commits</span>' + "".join(
            f'<div class="f"><span class="num">{esc(c["hash"])} · {esc(c["date"])}</span><span>{esc(c["subject"])}</span>'
            "</div>" for c in linked) + "</div>")
    found = tr(swap(ui.changes_html(v["profile"], tid, state, linked), DIFF_WORDS))
    return "".join(out) + (found or '<p class="empty">No changes recorded for this ticket.</p>')


def tab_runs(project: str, v: dict, ticket: dict, state: str, busy: bool) -> str:
    name, tid = ticket["path"].stem, ticket["id"]
    dirs = sorted((d for d in (ui.RUNS / project / tid).glob("*") if d.is_dir()), key=lambda d: d.name[-15:],
                  reverse=True)
    out = []
    for d in dirs:
        status = work.read_state(d).get("status", "")
        out.append(f'<div class="f"><span class="num">{esc(ui.when(d.name[-15:]))} · '
                   f'{"intake" if d.name.startswith("intake") else "run"} · {esc(RUN_STATE.get(status, status))}</span>'
                   f'<a href="/gesprek?project={quote(project)}&naam={quote(name)}&run={quote(d.name)}">session</a>'
                   f"{ui.runs_link(d)}</div>")
    out = ['<div class="sec"><span class="lab">Runs</span>' + ("".join(out) or '<p class="empty">No runs yet.</p>')
           + "</div>"]
    if not busy and state in ("geslaagd", "vastgelegd") and not ui.ticket_problems(ticket):
        out.append('<div class="sec"><span class="lab">Run again</span>' + run_form(project, name, v, ticket, "Run again")
                   + "</div>")
    logs = sorted((ui.RUNS / project / "_jobs").glob(f"*-{tid}.log"))
    if logs:
        lines = logs[-1].read_text(encoding="utf-8", errors="replace").splitlines()[-45:]
        out.append(f'<div class="sec"><span class="lab">Last output</span><small>{ui.runs_link(logs[-1])}</small>'
                   f'<pre class="wrap">{esc(chr(10).join(lines))}</pre></div>')
    last = work.run_dirs(project, tid)
    if last and (last[-1] / "qa.md").exists():
        out.append('<div class="sec"><span class="lab">Questions and answers</span><pre class="wrap">'
                   f'{esc((last[-1] / "qa.md").read_text(encoding="utf-8"))}</pre></div>')
    session = work.read_state(last[-1]).get("session") if last else ""
    if session:
        own = work.read_state(last[-1]).get("workdir")
        out.append('<div class="sec"><span class="lab">Talk to the session yourself</span><p><small>Open the session '
                   f'of the last run in Claude Code, in <code>{esc(str(own or v["profile"]["root"]))}</code>. What you '
                   f'do there goes around the gate.</small></p>{ui.command(f"claude --resume {session}")}</div>')
    return "".join(out)


def tab_ticket(project: str, v: dict, ticket: dict) -> str:
    profile = v["profile"]
    rel = ticket["path"].relative_to(ui.HOME).as_posix()
    quoted = f'"{rel}"' if " " in rel else rel
    out = [f'<div class="sec"><span class="lab">Text</span><small>{esc(str(ticket["path"]))}</small>'
           f'<pre class="wrap">{esc(ticket["path"].read_text(encoding="utf-8"))}</pre></div>']
    try:
        repo = work.is_repo(profile["root"])
        prompt = ui.run.build_prompt(ticket, profile, ask=bool(profile["ask"]),
                                     commit=bool(profile["auto_commit"]) and repo)
        out.append('<div class="sec"><span class="lab">Prompt for the session</span><details id="t-prompt"><summary>'
                   f'What the first session of a run gets</summary><pre class="wrap">{esc(prompt)}</pre></details></div>')
    except SystemExit as exc:
        out.append(f'<p class="bad">{esc(str(exc))}</p>')
    out.append('<div class="sec"><span class="lab">Commands</span>' + "<br>".join(
        ui.command(f"python harness/harness.py {verb} --project {project} {quoted}{extra}") for verb, extra in (
            ("intake", ""), ("run", " --dry-run"), ("run", ""), ("run", " --auto"), ("answer", ""), ("allow", ""),
            ("allow", " --deny"), ("commit", ""), ("diff", " --patch"))) + "</div>")
    return "".join(out)


def page_ticket(project: str, ticket: dict, tab: str = "", here: str = "", failed: bool = False) -> str:
    try:
        v = ui.view(project)
    except SystemExit as exc:
        return f'<p class="bad">{esc(str(exc))}</p>'
    name, tid, meta = ticket["path"].stem, ticket["id"], ticket["meta"]
    busy = ui.is_busy(project, tid, ui.processes()[0])
    state = "bezig" if busy else v["states"][tid]
    tab = tab if tab in dict(TABS) else ""
    bits = []
    if ticket["epic"]:
        bits.append(f'epic <a href="{epic_url(project, ticket["epic"])}">{esc(ticket["epic"])}</a>'
                    + (f', stage {ticket["stage"]}' if ticket["stage"] else ""))
    if ticket["after"]:
        bits.append("after " + esc(", ".join(ticket["after"])))
    bits += [esc(x) for x in (", ".join(KIND.get(k, k) for k in (ticket["kind"], ticket["size"]) if k),
                              ticket["model"] and "model " + ticket["model"],
                              ticket["labels"] and "labels " + ", ".join(ticket["labels"]),
                              ticket["allow"] and "may change " + ", ".join(ticket["allow"]),
                              ticket["checks"] and "checks " + ", ".join(ticket["checks"])) if x]
    tags = ui.tags_html(project, v["profile"], ticket).replace("(geen dossier)", "(no dossier)")
    ask = ask_url(project, ticket=tid)
    counts = {"changes": len(work.last_changes(project, tid)[1].get("changed", [])) or "",
              "runs": len(work.run_dirs(project, tid)) or ""}
    tabs = "".join(f'<a href="{tab_url(project, name, key)}"{" class=on" if key == tab else ""}>{label}'
                   + (f' <span class="num">{counts[key]}</span>' if counts.get(key) else "") + "</a>"
                   for key, label in TABS)
    body = (tab_changes(project, v, ticket, state) if tab == "changes" else
            tab_runs(project, v, ticket, state, busy) if tab == "runs" else
            tab_ticket(project, v, ticket) if tab == "ticket" else
            tab_status(project, v, ticket, state, busy, failed))
    return (f'<div class="head tkt"><span class="num">{esc(tid)}</span>{state_pill(state)}<span class="fill"></span>'
            f'<a class="btn q" href="{esc(ask)}" aria-label="Ask about {esc(tid)}">?</a></div>'
            f'<h1>{esc(meta.get("titel", ""))}</h1><p class="meta">{" · ".join(bits)}{tags}</p>'
            + ticket_band(project, v, ticket, state, busy, here)
            + f'<div class="tabs">{tabs}</div>{body}')


# --- een epic: wat de planner vraagt bovenaan, daaronder de stadia met hun tickets, de planner, onderzoek, tekst ---

EPIC_TABS = (("", "Stages and tickets"), ("planner", "Planner"), ("research", "Research"), ("text", "Text"))


def bullets(items) -> str:
    return "<ul>" + "".join(f"<li>{ui.rich(str(x))}</li>" for x in items or [] if str(x).strip()) + "</ul>"


def docs_fields(label: str = "Documents for the planner (optional)") -> str:
    return (f'<label>{esc(label)}<input type="file" name="documenten" multiple></label>'
            "<label>Paths of files on this computer, or links (one per line, optional)"
            '<textarea name="bronnen" rows="2"></textarea></label>')


def briefing_html(briefing: dict, questions: list[str]) -> str:
    """De verkenning van de planner (zoals ui.briefing_html): de tekst is van de planner zelf."""
    b = briefing if isinstance(briefing, dict) else {}
    out = []
    if str(b.get("begrip") or "").strip():
        out.append("<h3>What the planner understands</h3>" + ui.rich(str(b["begrip"])))
    if b.get("bevindingen"):
        out.append("<h3>What it found</h3>" + bullets(b["bevindingen"]))
    if str(b.get("richting") or "").strip():
        out.append("<h3>Proposed direction</h3>" + ui.rich(str(b["richting"])))
    if b.get("ontbreekt"):
        out.append("<h3>What would still help</h3>" + bullets(b["ontbreekt"]))
    if questions:
        out.append("<h3>Questions for you</h3><ol>" + "".join(f"<li>{ui.rich(str(q))}</li>" for q in questions) + "</ol>")
    return "".join(out) or "<p>(The planner returned no briefing.)</p>"


def draft_html(plan: dict) -> str:
    """Een conceptplan (zoals ui.plan_html): epic, stadia en taken, per taak open te klappen."""
    epic = plan.get("epic") or {}
    out = [f"<h3>{esc(' '.join(str(epic.get('titel', '')).split()) or '(no title)')}</h3>"]
    for title, key in (("Goal", "doel"), ("Approach", "aanpak")):
        if str(epic.get(key) or "").strip():
            out.append(f"<p><b>{title}</b></p>" + ui.rich(str(epic[key])))
    stages = [s for s in epic.get("stadia") or [] if isinstance(s, dict)]
    if stages:
        out.append("<p><b>Stages</b></p>" + ui.table(["Stage", "Title", "You test"], [
            [esc(str(s.get("nr", ""))), esc(str(s.get("titel", ""))), esc(str(s.get("test", "")))]
            for s in sorted(stages, key=lambda s: s.get("nr") if isinstance(s.get("nr"), int) else 0)]))
    tasks = plan.get("tasks") or []
    out.append(f"<p><b>Tasks ({len(tasks)})</b></p>")
    for number, task in enumerate(tasks, start=1):
        bits = [f"stage {task['stadium']}" if isinstance(task.get("stadium"), int) else "",
                KIND.get(str(task.get("soort", "")), str(task.get("soort", ""))),
                KIND.get(str(task.get("omvang", "")), str(task.get("omvang", ""))),
                "after " + ", ".join(str(n) for n in task["na"]) if task.get("na") else ""]
        body = [ui.rich(str(task.get("doel", "")))]
        for title, key in (("Acceptance", "acceptatie"), ("Files", "bestanden"), ("Out of scope", "buiten_scope"),
                           ("Open questions", "open_vragen")):
            if task.get(key):
                body.append(f"<small>{title}</small>" + bullets([f"`{p}`" for p in task[key]] if key == "bestanden"
                                                               else task[key]))
        out.append(f'<details class="taak" id="task-{number}"><summary><b>{number}. {esc(str(task.get("titel", "")))}</b> '
                   f'<small>{esc(" · ".join(b for b in bits if b))}</small></summary>{"".join(body)}</details>')
    if epic.get("aannames"):
        out.append("<p><b>Assumptions</b></p>" + bullets(epic["aannames"]))
    return "".join(out)


def topics_form(project: str, eid: str, state: dict) -> str:
    """De onderwerpen die de planner eerst wil laten onderzoeken, met een vinkje per onderwerp."""
    topics = state.get("onderzoek") or []
    if not topics:
        return ""
    rows = []
    for number, tag in enumerate(topics, start=1):
        detail = esc(tag.get("afbakening", ""))
        if tag.get("waarom"):
            detail += f"<br><small>Why: {esc(tag['waarom'])}</small>"
        if tag.get("vragen"):
            detail += "<small><ul>" + "".join(f"<li>{esc(q)}</li>" for q in tag["vragen"]) + "</ul></small>"
        rows.append([f'<label class="chk" style="margin:0"><input type="checkbox" name="onderwerp{number}" checked>'
                     f'{number}. {esc(tag["naam"])}</label>', detail])
    return ('<form method="post" action="/antwoord">' + ui.hidden(project=project, doel=eid)
            + "<h3>Research proposed for this epic</h3>" + ui.table(["Topic", "Scope, why and the questions"], rows)
            + '<div class="line"><button name="doe" value="onderzoek"'
              + f' onclick="return confirm({esc(json.dumps("Research the ticked topics? Every session costs tokens."))})">'
                "Research the ticked topics</button><small>One session per topic; the dossier goes to this epic's "
                "attachments and the planner then updates its briefing.</small></div></form>")


def planner_band(project: str, eid: str, outdir, state: dict) -> str:
    """Wat de planner teruggaf en hoe de eigenaar reageert: op de verkenning, of op het conceptplan."""
    fields = ui.hidden(project=project, doel=eid)
    cost = f"<p><small>Planner cost so far: {money(float(state.get('total') or 0))}</small></p>"
    rnd = esc(str(state.get("asks", 1)))
    if state.get("fase") == planner.CONCEPT:
        try:
            concept = json.loads((outdir / "plan.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            concept = {}
        sure = esc(json.dumps("Approve the plan? The harness then writes the epic and the tickets."))
        return band("", "Needs you", f"Draft plan, round {rnd}: no tickets exist yet",
                    f'<div class="plan">{draft_html(concept)}</div>{cost}'
                    f'<form method="post" action="/antwoord" enctype="multipart/form-data">{fields}'
                    '<label>What should change (for "Have it changed")<textarea name="tekst" rows="5"></textarea></label>'
                    + docs_fields("Extra documents (optional)")
                    + '<div class="line"><button name="doe" value="aanpassen">Have it changed</button>'
                      f'<button class="go" name="doe" value="akkoord" onclick="return confirm({sure})">'
                      "Approve: write the tickets</button></div></form>")
    questions = [str(q) for q in state.get("questions") or []]
    return band("", "Needs you", f"Briefing of the planner, round {rnd}",
                f'<div class="plan">{briefing_html(state.get("briefing") or {}, questions)}</div>'
                + topics_form(project, eid, state) + cost
                + f'<form method="post" action="/antwoord" enctype="multipart/form-data">{fields}'
                  "<label>Your reply: answers, what it should look into, what you meant"
                  '<textarea name="tekst" rows="7"></textarea></label>' + docs_fields("Extra documents (optional)")
                + '<div class="line"><button name="doe" value="verder">Send and explore further</button>'
                  '<button class="go" name="doe" value="plan">Write the plan now</button>'
                  "<small>You see the plan as a draft first; tickets come only after your approval.</small></div></form>")


def plan_stage_form(project: str, eid: str, nr: int, v: dict, early: list[dict]) -> str:
    profile = v["profile"]
    default = f'default of the profile: {profile["planner"]["model"]} ({profile["planner"]["effort"]})'
    note = ('<p class="note">Not approved yet: ' + esc(", ".join(f"stage {s['nr']}" for s in early))
            + ". What you find in that test can change the plan for this stage.</p>" if early else "")
    return (f'<details id="plan-next" class="sec"><summary>Plan stage {nr}</summary>{note}'
            "<p><small>The planner reads the code as it is now and comes back with a briefing and questions first. "
            "Tickets for this stage come after your approval of the plan, as drafts.</small></p>"
            '<form method="post" action="/plan" enctype="multipart/form-data"'
            + confirm("This starts a session that reads the project. Go on?") + ">"
            + ui.hidden(project=project, epic=eid, stadium=str(nr))
            + "<label>Note for the planner (optional): what you found in your test, what should be different"
              '<textarea name="tekst" rows="4"></textarea></label>' + docs_fields()
            + "<label>Model of the planner" + ui.model_select(profile["models"], "", default) + "</label>"
              '<label class="chk"><input type="checkbox" name="onderzoek">Research for this epic: the planner proposes '
              "topics to research first; you pick which</label>"
              '<label class="chk"><input type="checkbox" name="auto">Auto mode: no conversation; the planner writes the '
              "tickets at once and notes its assumptions</label>"
            + f'<button class="go">Plan stage {nr}</button></form></details>')


def epic_stages(project: str, eid: str, v: dict, found: list[dict], mine: list[dict], states: dict, idle: bool,
                here: str) -> str:
    out = []
    for s in found:
        label, kind = STAGE.get(s["stand"], (s["stand"], "plain"))
        fields = ui.hidden(project=project, id=eid, nr=str(s["nr"]), back=here)
        if s["stand"] == work.TEST:
            action = approve_form(project, eid, s["nr"], here)
        elif s["stand"] == work.APPROVED:
            action = ('<form method="post" action="/keur">' + fields + ui.hidden(terug="1")
                      + "<button>Withdraw approval</button></form>")
        elif s["stand"] == work.EMPTY:
            action = ('<form method="post" action="/keur"' + confirm("This stage has no tickets. Approving means it "
                                                                    "was built outside the harness and you tested it.")
                      + ">" + fields + "<button>Already built and tested</button></form>")
        else:
            action = ""
        count = f'{s["af"]} of {len(s["tickets"])} done' if s["tickets"] else ""
        waiting = [t for t in s["tickets"] if states.get(t["id"]) == "concept" and draft_kind(project, t) == "approve"]
        if waiting:                                    # de intake vraagt bij deze concepten niets meer
            action += approve_all_form(project, eid, s["nr"], len(waiting), here) if len(waiting) > 1 else (
                '<form method="post" action="/klaar">' + ui.hidden(project=project, naam=waiting[0]["path"].stem,
                                                                   back=here)
                + f'<button class="go">Approve {esc(waiting[0]["id"])}</button></form>')
        test = (f'<details id="test-{esc(eid)}-{s["nr"]}"{" open" if s["stand"] == work.TEST else ""}>'
                f'<summary>You test</summary>{esc(s["test"])}</details>' if s["test"] else "")
        out.append(f'<div class="st"><span class="lab">Stage {s["nr"]}</span><span class="ttl">{esc(s["titel"])}</span>'
                   + (f'<span class="num">{count}</span>' if count else "") + pill(label, kind) + action + test
                   + "</div>" + ticket_rows(project, s["tickets"], states, "", f"{eid}-{s['nr']}"))
    loose = ticket_rows(project, [t for t in mine if not t["stage"]], states, "", f"{eid}-0")
    if loose:
        out.append('<div class="st"><span class="lab">No stage</span></div>' + loose)
    if not mine and not found:
        out.append('<p class="empty">This epic has no stages or tickets yet.</p>')
    upcoming = work.next_stage(found) if idle else None
    if upcoming:
        early = [s for s in found if s["nr"] < upcoming["nr"] and s["stand"] != work.APPROVED]
        out.append(plan_stage_form(project, eid, upcoming["nr"], v, early))
    if mine:
        text = work.schedule_text(v["profile"], v["items"], v["states"], [t["id"] for t in mine], v["epics"])
        out.append('<details id="order" class="sec"><summary>Order and what can run at the same time</summary>'
                   f"<pre>{esc(text)}</pre></details>")
    return "".join(out)


def page_epic(project: str, eid: str, tab: str = "", here: str = "") -> str | None:
    try:
        v = ui.view(project)
    except SystemExit as exc:
        return f'<p class="bad">{esc(str(exc))}</p>'
    epic = next((e for e in v["epics"] if e["id"] == eid), None)
    plans = ui.RUNS / project / "_plan" / eid
    dirs = sorted(d for d in plans.glob("[0-9]*") if d.is_dir()) if plans.is_dir() else []
    if not epic and not dirs:
        return None
    procs = ui.processes()[0]
    busy, wait = ui.is_busy(project, eid, procs), work.waiting(project, eid)
    mine = [t for t in v["items"] if t["epic"] == eid]
    states = {t["id"]: "bezig" if ui.is_busy(project, t["id"], procs) else v["states"][t["id"]] for t in mine}
    found = work.stages(epic, mine, v["states"]) if epic else []
    ids = {t["id"] for t in mine}
    cost = sum(float(r["cost_usd"] or 0) for r in v["rows"] if r["ticket"] in ids or r["ticket"] == eid)
    tab = tab if tab in dict(EPIC_TABS) else ""
    upcoming = work.next_stage(found) if epic and not wait and not busy else None
    watch = f"/gesprek?project={quote(project)}&epic={quote(eid)}"
    if busy:
        top = band("plain", "Running", "The planner is working on this epic",
                   f'<p><a class="btn" href="{esc(watch)}">Watch</a></p>')
    elif wait:
        top = planner_band(project, eid, *wait)
    elif not epic:
        status = work.read_state(dirs[-1]).get("status", "unknown")
        top = band("plain", "Planner", f"There is no plan yet (planner state: {esc(RUN_STATE.get(status, status))})")
    else:
        test = next((s for s in found if s["stand"] == work.TEST), None)
        top = (band("", "Needs you", f'Stage {test["nr"]} waits for your test: {esc(test["titel"])}',
                    (f"<p>{esc(test['test'])}</p>" if test["test"] else "") + approve_form(project, eid, test["nr"], here))
               if test else "")
    if tab == "planner":
        logs = sorted((ui.RUNS / project / "_jobs").glob(f"*-{eid}.log"))
        tail = ""
        if logs:
            lines = logs[-1].read_text(encoding="utf-8", errors="replace").splitlines()[-45:]
            tail = (f'<div class="sec"><span class="lab">Last output</span><small>{ui.runs_link(logs[-1])}</small>'
                    f'<pre class="wrap">{esc(chr(10).join(lines))}</pre></div>')
        files = planner.doc_files(project, eid)
        docs = ('<div class="sec"><span class="lab">Documents of this epic</span>' + "".join(
            f'<div class="f"><span class="num">{esc(p.name)}</span></div>' for p in files) + "</div>" if files else "")
        body = ((f'<div class="sec"><span class="lab">Conversation</span><div class="line" style="margin:0">'
                 f'<a class="btn" href="{esc(watch)}">Open the conversation with the planner</a>'
                 f"<small>{ui.runs_link(dirs[-1])}</small></div></div>" if dirs else
                 '<p class="empty">No planner has run for this epic.</p>') + docs + tail)
    elif tab == "research":
        own = ui.knowledge.epic_dossiers(project, eid)
        body = ("".join(f'<div class="f"><span>{ui.dossier_link(project, d["slug"], d["naam"], eid)}</span>'
                        f'<span class="num">{esc(d["afbakening"])}</span><small>{esc(d["datum"])}</small></div>'
                        for d in own) if own else
                '<p class="empty">No research was done for this epic. Tick "Research for this epic" when you have a '
                "stage planned.</p>")
    elif tab == "text":
        body = (f'<small>{esc(str(epic["path"]))}</small><pre class="wrap">{esc(epic["path"].read_text(encoding="utf-8"))}'
                "</pre>" if epic else '<p class="empty">The epic file does not exist yet.</p>')
    else:
        body = epic_stages(project, eid, v, found, mine, states, bool(epic) and not wait and not busy, here)
    tabs = "".join(f'<a href="{epic_url(project, eid)}{"&tab=" + key if key else ""}"{" class=on" if key == tab else ""}>'
                   f"{label}</a>" for key, label in EPIC_TABS)
    title = epic["meta"].get("titel", "") if epic else "(no plan yet)"
    return (f'<div class="head tkt"><span class="num">{esc(eid)}</span>'
            + (pill("Planner running", "run") if busy else pill("Draft plan" if wait[1].get("fase") == planner.CONCEPT
                                                                else "Briefing", "you") if wait else "")
            + '<span class="fill"></span>'
            + f'<a class="btn q" href="{ui.ask_url(project, eid if epic else "")}" aria-label="Ask about {esc(eid)}">?</a>'
            + (f'<a class="btn" href="/nieuw?project={quote(project)}&epic={quote(eid)}">New ticket</a>' if epic else "")
            + (f'<a class="btn" href="{epic_url(project, eid)}#plan-next">Plan stage {upcoming["nr"]}</a>'
               if upcoming else "")
            + f'</div><h1>{esc(title)}</h1><p class="meta">{len(found)} stages · {len(mine)} tickets · {money(cost)}</p>'
            + top + f'<div class="tabs">{tabs}</div>{body}')


# --- Ask: een vraag over de harness, een project, een epic of een ticket; opent als la naast de pagina ------------

def ask_url(project: str = "", epic: str = "", conv: str = "", ticket: str = "") -> str:
    """Het adres van een gesprek of van een nieuw gesprek op dit niveau. Bij een ticket volgt de epic uit het ticket."""
    parts = ([f"project={quote(project)}"] if project else []) \
        + ([f"ticket={quote(ticket)}"] if ticket else [f"epic={quote(epic)}"] if epic else []) \
        + ([f"gesprek={quote(conv)}"] if conv else [])
    return "/vraag" + ("?" + "&".join(parts) if parts else "")


def ask_target(values: dict) -> tuple[str, str, str, str]:
    """(project, epic, ticket, foutmelding) uit het adres of het formulier; alles leeg = de harness zelf."""
    project, epic, ticket = values.get("project", ""), values.get("epic", "").upper(), values.get("ticket", "")
    if project and project not in ui.projects():
        return "", "", "", "Unknown project."
    if ticket:
        found = next((t for t in ui.tickets(project) if t["id"] == ticket), None) if project else None
        if not found:
            return "", "", "", "This ticket does not exist."
        epic = found["epic"] if re.fullmatch(r"E-\d+", found["epic"] or "") else ""
    if epic and not (project and re.fullmatch(r"E-\d+", epic) and any(e["id"] == epic for e in work.epics(project))):
        return "", "", "", "This epic does not exist."
    return project, epic, ticket, ""


def proposals_html(project: str, epic: str, folder, conv: str) -> str:
    """De tickets die de sessie voorstelde, elk met de knop die er een echt ticket van maakt."""
    items = ui.ask.proposals(folder)
    if not items:
        return ""
    out = ['<div class="sec"><span class="lab">Proposed tickets</span><p><small>A proposal is not a ticket yet. '
           "Create ticket writes it to the epic as a draft.</small></p>"]
    for p in items:
        meta = [f"stage {p['stadium']}" if p.get("stadium") else "", "after " + ", ".join(p["na"]) if p.get("na") else "",
                KIND.get(p.get("soort", ""), p.get("soort", "")), KIND.get(p.get("omvang", ""), p.get("omvang", ""))]
        body = "".join(f"<p><b>{name}</b><br>{esc(str(p.get(key) or ''))}</p>" for name, key in (
            ("Goal", "doel"), ("Acceptance", "acceptatie"), ("Files", "geraakte_bestanden"),
            ("Out of scope", "buiten_scope")) if p.get(key))
        action = (f'<p class="ok">Ticket <a href="{ui.ticket_url(project, p["ticket"])}">{esc(p["ticket"])}</a> was '
                  "created.</p>" if p.get("ticket") else
                  '<form method="post" action="/vraag/ticket">'
                  + ui.hidden(project=project, epic=epic, gesprek=conv, voorstel=p["id"])
                  + "<button>Create ticket</button></form>")
        out.append(f'<details class="taak" id="v-{esc(p["id"])}"><summary><b>{esc(p["id"])}</b>: {esc(p["titel"])} '
                   f"<small>{esc(' · '.join(x for x in meta if x))}</small></summary>{body}</details>{action}")
    return "".join(out) + "</div>"


def page_ask(values: dict) -> tuple[str, str, bool]:
    """(titel, inhoud, verversen): een gesprek op het niveau uit het adres, of het begin van een nieuw."""
    project, epic, ticket, bad = ask_target(values)
    if bad:
        return "Ask", f'<p class="bad">{esc(bad)}</p>', False
    ask = ui.ask
    level, conv = ask.level_of(project, epic, ticket), values.get("gesprek", "")
    folder = ask.find(project, conv) if conv else None
    state = ask.load(folder) if folder else {}
    if folder and (state.get("niveau") != level or (state.get("ticket") or "") != ticket
                   or (level == "epic" and (state.get("epic") or "") != epic)):
        folder, state = None, {}
    busy = bool(folder) and ask.busy(state)
    try:
        profile = ui.load_profile(project) if project else {}
    except SystemExit:
        profile = {}
    conf = ask.settings(profile)
    # Waar de vraag over gaat, van breed naar smal; een breder niveau is één klik.
    scope = [("the harness", ask_url())] + ([(project, ask_url(project))] if project else []) \
        + ([(epic, ask_url(project, epic))] if epic else []) + ([(ticket, ask_url(project, ticket=ticket))] if ticket else [])
    chips = "".join(pill(name, "you") if i == len(scope) - 1 else f'<a class="btn chip" href="{esc(url)}">{esc(name)}</a>'
                    for i, (name, url) in enumerate(scope))
    hint = {"harness": "How something works in the harness, which command, page or setting to use.",
            "project": "The blueprint, epics, tickets and runs of this project: what is planned, built, or went wrong.",
            "epic": "Whether something is covered by this epic or already has a ticket. You can ask it to propose tickets.",
            "ticket": "What this ticket asks, what a run did, why the gate failed, what changed."}[level]
    out = [f'<div class="chips" style="margin:0 0 8px">{chips}</div><p><small>{hint} The session only reads and looks '
           "things up itself.</small></p>"]
    if folder:
        for turn in state.get("beurten") or []:
            out.append(f'<div class="v-vraag"><small>You, {esc(ui.when(turn.get("tijd", "")))}</small>'
                       f'{ui.rich(turn.get("vraag", ""))}</div>')
            tools = ask.looked_up(folder, int(turn.get("nr") or 0))
            seen = ("Looked up: " + " · ".join(esc(t) for t in tools)) if tools else "Looked up nothing"
            if turn.get("antwoord"):
                cost = f" · {ui.usd(turn.get('kosten'))} · {turn.get('seconden', '?')} s · {esc(turn.get('model', ''))}"
                out.append(f'<div class="v-antwoord">{ui.reply_html(project, turn["antwoord"])}'
                           f"<p><small>{seen}{cost}</small></p></div>")
            elif turn.get("fout"):
                out.append(f'<div class="v-antwoord"><p class="bad">{esc(turn["fout"])}</p></div>')
            elif busy:
                out.append(f'<div class="v-antwoord"><p class="busy">Looking things up and writing the answer…</p>'
                           f"<p><small>{seen}</small></p></div>")
            else:
                out.append('<div class="v-antwoord"><p class="bad">Stopped without an answer. Ask again; the output is '
                           f"in job.log in {ui.runs_link(folder)}.</p></div>")
        if level == "epic":
            out.append(proposals_html(project, epic, folder, folder.name))
        out.append(f'<p><small>Cost of this conversation: {ui.usd(state.get("total"))} · {ui.runs_link(folder)}</small></p>')
    if not busy:
        current = str(state.get("model") or conf["model"])
        models = list(dict.fromkeys((profile.get("models") if project else ui.all_models()) or ui.DEFAULTS["models"]))
        choice = "".join(f'<option{" selected" if m == current else ""}>{esc(m)}</option>'
                         for m in dict.fromkeys(models + [current]))
        out.append('<form method="post" action="/vraag">'
                   + ui.hidden(project=project, epic=epic, ticket=ticket, gesprek=folder.name if folder else "")
                   + f'<label>{"Follow-up question" if folder else "Your question"}'
                     '<textarea name="tekst" rows="4" required></textarea></label>'
                     f'<div class="line"><select name="model" aria-label="Model" style="width:auto;margin:0">{choice}</select>'
                     '<button class="go">Ask</button>'
                   + (f'<a href="{ask_url(project, epic, "", ticket)}">New conversation</a>' if folder else "")
                   + "</div></form>")
    earlier = [(f, s) for f, s in ask.conversations(project, epic, ticket) if not folder or f.name != folder.name]
    if earlier:
        rows = []
        for f, s in earlier[:15]:
            turns = s.get("beurten") or []
            first = " ".join((turns[0].get("vraag", "") if turns else "").split())
            rows.append(f'<div class="f"><a href="{ask_url(project, epic, f.name, ticket)}" style="flex:1 1 200px">'
                        f'{esc(first[:90] + ("…" if len(first) > 90 else ""))}</a>'
                        + (pill("answering", "run") if ask.busy(s) else "")
                        + f'<small>{esc(ui.when(s.get("begin", "")))} · {len(turns)} · {ui.usd(s.get("total"))}</small></div>')
        out.append('<div class="sec" style="margin-top:22px"><span class="lab">Earlier conversations</span>'
                   + "".join(rows) + "</div>")
    return "Ask about " + (ticket or epic or project or "the harness"), "".join(out), busy


def do_ask(form: dict) -> tuple[str, str]:
    """Een vraag stellen (zoals ui.do_ask, met het niveau ticket erbij): de beurt klaarzetten en 'ask --answer' op
    de achtergrond starten."""
    project, epic, ticket, bad = ask_target(form)
    if bad:
        return bad, ""
    ask = ui.ask
    conv, text = form.get("gesprek", ""), form.get("tekst", "").strip()
    back = ask_url(project, epic, conv, ticket)
    if not text:
        return "Write a question.", back
    model = form.get("model", "").strip()
    if model and not ui.MODEL_OK.fullmatch(model):
        return "This is not the name of a model.", back
    if conv:
        folder = ask.find(project, conv)
        if not folder:
            return "This conversation does not exist.", ask_url(project, epic, "", ticket)
        state = ask.load(folder)
        if ask.busy(state):
            return "This conversation is still being answered; wait for the answer.", back
        ask.add_turn(folder, state, text)
    else:
        folder, state = ask.new_conversation(project, epic, text, ticket)
    args = ["ask", *(["--project", project] if project else []), "--gesprek", folder.name, "--answer"] \
        + (["--model", model] if model else [])
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    where = ask_url(project, epic, folder.name, ticket)
    try:
        with (folder / "job.log").open("a", encoding="utf-8") as handle:
            subprocess.Popen([sys.executable, str(ui.HOME / "harness" / "harness.py"), *args], cwd=ui.HOME,
                             stdout=handle, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, creationflags=flags)
    except OSError as exc:
        state = ask.load(folder)
        state["beurten"][-1]["fout"] = f"Not started: {exc}"
        state.update(bezig=False, pid=None)
        ask.save(folder, state)
        return f"The question could not be started: {exc}", where
    return "", where


# --- de overige pagina's: Evals en kosten, en de Engelse tekst over de pagina's die nog van ui.py komen -----------

def page_evals(project: str) -> str:
    """Kosten per ticket en de metingen van een project. De tabellen zijn de uitvoer van de harness zelf."""
    out = [f'<div class="sec"><span class="lab">Cost per ticket</span><pre>{esc(ui.capture(ui.COSTS, None, {"name": project}))}'
           "</pre></div>"]
    rows = [r for r in ui.read_ledger("evals.csv") if r["project"] == project]
    labels = list(dict.fromkeys(r["label"] for r in rows))
    out.append('<div class="sec"><span class="lab">Evals</span>')
    for i, label in enumerate(reversed(labels)):
        folder = ui.RUNS / project / "_eval" / label
        out.append(f'<details id="m-{esc(label)}"{" open" if i == 0 else ""}><summary>{esc(label)}</summary>'
                   f'<pre>{esc(ui.capture(ui.evals.report, {"name": project}, label))}</pre>'
                   + (f"<p><small>Logs: {ui.runs_link(folder)}</small></p>" if folder.is_dir() else "") + "</details>")
    if not labels:
        out.append('<p class="empty">No evals yet.</p>')
    out.append('</div><div class="sec"><span class="lab">Start the gate or an eval yourself</span><p><small>The page '
               f"does not start these. Copy a command to a terminal in <code>{esc(str(ui.HOME))}</code>.</small></p>"
               + "<br>".join(ui.command(f"python harness/harness.py {rest}") for rest in (
                   f"gate --project {project}", f"selftest --project {project}",
                   f"eval --project {project} --variants basis --repeats 3 --label NAME",
                   f"report --project {project}", f"order --project {project}")) + "</div>")
    return "".join(out)


# Titels van de oude pagina's (het begin ervan) -> Engels.
TITLES = (("Ticket toevoegen", "New ticket"), ("Epic laten plannen", "Plan an epic"), ("Onderzoek", "Knowledge"),
          ("Opzet", "Setup"), ("Blauwdruk", "Blueprint"), ("Instellingen", "Settings"),
          ("Project toevoegen", "Add a project"), ("Project aangemaakt", "Project created"), ("Gesprek", "Session"),
          ("Logmap", "Log folder"), ("Niet gevonden", "Not found"), ("Niet gestart", "Not started"),
          ("Niet opgeslagen", "Not saved"), ("Niet gewijzigd", "Not changed"), ("Niet verstuurd", "Not sent"),
          ("Geweigerd", "Refused"), ("Alleen kijken", "View only"), ("Te groot", "Too large"), ("Fout", "Error"),
          ("Doorwerken", "Nonstop"), ("Vragen", "Ask"), ("Opgeslagen", "Saved"), ("Gestart", "Started"),
          ("Verstuurd", "Sent"), ("Aangemaakt", "Created"), ("Vastleggen", "Commit"))
GO_ON = "This starts a session that reads the project. Go on?"
# De vaste tekst van de oude pagina's -> Engels. x: precies deze tekst; t: een stuk tekst dat zo begint, tot de
# volgende tag; p: een hele alinea (<p> of <small>) die zo begint; r: een reguliere expressie.
WORDS = (
    # algemeen
    ("x", "<p>Deze pagina bestaat niet.</p>", "<p>This page does not exist.</p>"),
    ("x", ">Terug naar het ticket</a>", ">Back to the ticket</a>"), ("x", ">Terug naar de epic</a>", ">Back to the epic</a>"),
    ("x", ">Terug naar het onderzoek</a>", ">Back to the research</a>"),
    ("x", ">Terug naar het overzicht</a>", ">Back to the start</a>"),
    ("x", ">Terug naar het gesprek</a>", ">Back to the conversation</a>"),
    ("x", ">Terug naar de opzet</a>", ">Back to the setup</a>"),
    ("x", "<h2>Laatste uitvoer</h2>", "<h2>Last output</h2>"), ("t", "Kies een project:", "Pick a project:"),
    # bovenaan terwijl een sessie werkt (ui.working_html)
    ("r", r">Bezig sinds (\d+) min<", r">Running for \1 min<"),
    ("x", "De sessies onderzoeken de tags; hieronder de stand per tag. Deze pagina werkt zichzelf bij.",
     "The sessions research the tags; below is the state per tag. This page updates by itself."),
    ("x", "Claude leest het project en je beschrijving en stelt daarna vragen en tags voor. Dat kan enkele minuten "
     "duren. Deze pagina werkt zichzelf bij; je kunt haar ook sluiten en later terugkomen.",
     "Claude is reading the project and your description, and will then propose questions and tags. This can take a "
     "few minutes. This page updates by itself; you can also close it and come back later."),
    ("x", "Claude leest het project en stelt CLAUDE.md, de poort, de rest van het profiel en de eerste epics voor. Dat "
     "kan enkele minuten duren. Deze pagina werkt zichzelf bij; je kunt haar ook sluiten en later terugkomen.",
     "Claude is reading the project and will propose CLAUDE.md, the gate, the rest of the profile and the first epics. "
     "This can take a few minutes. This page updates by itself; you can also close it and come back later."),
    ("r", r"De gebruikslimiet van je abonnement is bereikt\. Het onderzoek wacht tot ([\d:\- ]+) en gaat dan vanzelf "
     r"verder met wat nog niet af is\. Wat af is, blijft staan\.", r"The usage limit of your plan is reached. The "
     r"research waits until \1 and then goes on by itself with what is not finished. What is finished stays."),
    ("x", "Hieronder de stand per stap. Deze pagina werkt zichzelf bij.",
     "Below is the state per step. This page updates by itself."),
    ("x", "Dit start een sessie die het project leest. Doorgaan?", GO_ON),
    ("x", "standaard uit het profiel", "default of the profile"), ("r", r">standaard: ", ">default: "),
    ("t", "Extra documenten (mag leeg)", "Extra documents (optional)"),
    ("t", "Documenten voor het onderzoek (mag leeg)", "Documents for the research (optional)"),
    ("t", "Documenten voor de planner (mag leeg)", "Documents for the planner (optional)"),
    ("t", "Documenten voor de opzet (mag leeg)", "Documents for the setup (optional)"),
    ("t", "Documenten voor deze fase (mag leeg)", "Documents for this phase (optional)"),
    ("t", "Paden van bestanden op deze computer, of links", "Paths of files on this computer, or links (one per line, optional)"),
    ("x", "<th>Naam</th>", "<th>Name</th>"), ("x", "<th>Stand</th>", "<th>State</th>"),
    ("x", "<th>Reden</th>", "<th>Reason</th>"), ("x", "<th>Datum</th>", "<th>Date</th>"),
    ("x", "<th>Stadium</th>", "<th>Stage</th>"), ("x", "<th>Titel</th>", "<th>Title</th>"),
    ("x", "<th>Jij test</th>", "<th>You test</th>"), ("x", "<th>Gewijzigd</th>", "<th>Changed</th>"),
    ("x", "<p>Deze map is leeg.</p>", "<p>This folder is empty.</p>"),
    ("x", "<h3>Wat de planner begrijpt</h3>", "<h3>What the session understands</h3>"),
    ("x", "<h3>Wat de sessie begrijpt</h3>", "<h3>What the session understands</h3>"),
    ("x", "<h3>Wat hij vond</h3>", "<h3>What it found</h3>"),
    ("x", "<h3>Voorgestelde richting</h3>", "<h3>Proposed direction</h3>"),
    ("x", "<h3>Wat nog zou helpen</h3>", "<h3>What would still help</h3>"),
    ("x", "<h3>Vragen aan jou</h3>", "<h3>Questions for you</h3>"), ("x", "<h3>Aannames</h3>", "<h3>Assumptions</h3>"),
    ("x", "<small>Waarom: ", "<small>Why: "), ("x", "<p><b>Advies:</b> ", "<p><b>Advice:</b> "),
    # instellingen
    ("t", "Opgeslagen. Het geldt voor runs", "Saved. It applies to runs that start from now on."),
    ("x", "<h2>Modelladder</h2>", "<h2>Model ladder</h2>"), ("x", "<th>Trede</th>", "<th>Step</th>"),
    ("x", "<th>Begint op trede</th>", "<th>Starts at step</th>"),
    ("p", "Een ticket begint op trede 0.", "A ticket starts at step 0. If that fails, the run goes on at the next step."),
    ("p", "Een ticket met een van deze labels", "A ticket with one of these labels starts at the chosen step; with "
     "several labels the highest counts. Several labels on one line: separated by commas."),
    ("x", "> weg</label>", "> remove</label>"), ("x", 'placeholder="nieuw label, bijv. ui"', 'placeholder="new label, e.g. ui"'),
    ("x", "<button>Opslaan</button>", "<button>Save</button>"),
    ("x", "Doorwerken: ticket na ticket uitvoeren, ook van epic naar epic, tot alles af is of ik dit uitvink",
     "Nonstop: run ticket after ticket, also from epic to epic, until all is done or I untick this"),
    ("x", "Doorwerken voert ticket na ticket uit, over alle epics, tot er niets meer aan de beurt is of je het uitzet. "
     "Elk ticket kost tokens. Aanzetten?", "Nonstop runs ticket after ticket, across all epics, until nothing is next "
     "or you switch it off. Every ticket costs tokens. Switch it on?"),
    ("x", ">Sessies mogen vragen stellen (dan pauzeert doorwerken tot je antwoordt; standaard beslissen ze zelf en "
     "noteren ze hun aannames)</label>", ">Sessions may ask questions (nonstop then pauses until you answer; by "
     "default they decide themselves and note their assumptions)</label>"),
    # onderzoek en kennis
    ("p", "Onderzoek legt vast wat er over", "Research records what is known about the topics of this project: a "
     "dossier per tag (recommended approach, common mistakes, security, rules for a session that builds, sources) and "
     "one foundation for the whole project."),
    ("x", "Kosten van dit onderzoek tot nu toe:", "Cost of this research so far:"),
    ("x", "Het onderzoek loopt</h2>", "The research is running</h2>"),
    ("x", "De sessie verkent het project of werkt de tags bij</h2>", "The session explores the project or updates the tags</h2>"),
    ("x", ">Verkenning: wacht op jou (ronde ", ">Briefing: waits for you (round "),
    ("x", "<h3>Voorgestelde tags</h3>", "<h3>Proposed tags</h3>"),
    ("x", "<th>Afbakening, waarom en de vragen voor het onderzoek</th>", "<th>Scope, why and the questions</th>"),
    ("t", "De sessie stelde nog geen tags voor.", "The session proposed no tags yet. Answer its questions first."),
    ("t", "Je reactie: antwoorden op de vragen, tags die erbij", "Your reply: answers, tags to add or drop, a different scope"),
    ("x", "Je hoeft niet alle vragen te beantwoorden. Beantwoord wat voor jou telt en stuur het; zijn de tags goed, "
     "druk dan op <b>Start het onderzoek naar de aangevinkte tags</b>. Daarmee stopt de vragenronde; de tags blijven "
     "zoals ze nu staan.", "You do not have to answer every question. To keep talking, write your answers and press "
     "<b>Reply with my answers</b>. When the tags are right, press <b>Next: research the ticked tags</b>: that ends the questions and starts the "
     "research with the tags as they are now."),
    ("x", "De sessie heeft geen vragen meer: de tags zijn klaar. Druk op <b>Start het onderzoek naar de aangevinkte "
     "tags</b> om de vragenronde te beëindigen en het onderzoek te beginnen.", "The session has no more questions: "
     "the tags are ready. Press <b>Next: research the ticked tags</b> to start the research."),
    ("x", ">Stuur en laat de tags bijwerken</button>", ">Reply with my answers</button>"),
    ("x", ">Start het onderzoek naar de aangevinkte tags</button>", ">Next: research the ticked tags</button>"),
    ("x", ">Stop zonder onderzoek</button>", ">Cancel: no research</button>"),
    ("x", "Het onderzoek starten naar de aangevinkte tags? Elke sessie kost tokens.",
     "Start the research into the ticked tags? Every session costs tokens."),
    ("x", "Dit gesprek afsluiten zonder onderzoek?", "Cancel? The conversation ends and no research starts."),
    ("x", "Bij starten voor alle tags: ", "When starting all tags: "),
    ("x", " Wat je in het vak schreef gaat bij starten niet mee; stuur het eerst.",
     " What you typed in the box is not sent with Next; press Reply with my answers first."),
    ("x", ">Het onderzoek is niet af</h2>", ">The research is not finished</h2>"),
    ("x", ">Ga verder met wat nog niet af is</button>", ">Continue with what is not done</button>"),
    # de opzet die na het onderzoek volgt (ui.page_setup)
    ("x", ">De opzet volgt na het onderzoek</h2>", ">The setup follows the research</h2>"),
    ("r", r"<p>Je keuze voor de opzet staat nog\. Ze start vanzelf zodra het onderzoek en het fundament klaar zijn; "
     r"je hoeft hier nu niets te doen\. (<a [^>]*>)Naar het onderzoek</a>\.</p>",
     r"<p>Your choice for the setup still stands. It starts by itself once the research and its foundation are "
     r"done; there is nothing to do here now. \1To the research</a>.</p>"),
    ("r", r"<p>Je keuze voor de opzet staat nog\. Ze start vanzelf na het onderzoek, maar het onderzoek wacht eerst "
     r"op jou: kies de tags op (<a [^>]*>)de pagina van het onderzoek</a> en druk op <b>Start het onderzoek naar de "
     r"aangevinkte tags</b>\.</p>",
     r"<p>Your choice for the setup still stands. It starts by itself after the research, but the research waits "
     r"for you first: pick the tags on \1the Knowledge page</a> and press <b>Next: research the ticked tags</b>.</p>"),
    ("r", r"<p>Je keuze voor de opzet staat nog\. Ze start vanzelf na het onderzoek, maar dat is niet af: ga verder op "
     r"(<a [^>]*>)de pagina van het onderzoek</a> met <b>Ga verder met wat nog niet af is</b>\.</p>",
     r"<p>Your choice for the setup still stands. It starts by itself after the research, but that is not "
     r"finished: go on at \1the Knowledge page</a> with <b>Continue with what is not done</b>.</p>"),
    ("x", "Wil je de opzet toch zonder (verder) onderzoek? Sluit dan eerst het onderzoek af op die pagina; daarna kun "
     "je de opzet hier zelf beginnen.", "Want the setup without (more) research? Close the research on that page "
     "first; then you can start the setup here yourself."),
    ("r", r"<p><small>Het onderzoek van dit project is nog niet af; de opzet start vanzelf zodra het fundament er is\. "
     r"(<a [^>]*>)Naar het onderzoek</a>\.</small></p>", r"<p><small>The research of this project is not finished; "
     r"the setup starts by itself once the foundation is there. \1To the research</a>.</small></p>"),
    ("r", r"<p><small>Het onderzoek van dit project is nog niet af; de opzet leest alleen wat er al is\. "
     r"(<a [^>]*>)Naar het onderzoek</a>\.</small></p>", r"<p><small>The research of this project is not finished; "
     r"the setup only reads what is there already. \1To the research</a>.</small></p>"),
    ("x", ">Sluit af; wat er is blijft staan</button>", ">Close; what exists stays</button>"),
    ("x", "De laatste verkenning is mislukt: ", "The last briefing failed: "),
    ("x", "Het fundament is niet geschreven: ", "The foundation was not written: "),
    ("t", "Dit project heeft nog geen dossiers.", "This project has no dossiers yet."),
    ("x", "<th>Afbakening</th>", "<th>Scope</th>"), ("x", "<th>Diepte</th>", "<th>Depth</th>"),
    ("x", "<th>Gecontroleerd</th>", "<th>Checked</th>"), ("x", "<th>Inhoud</th>", "<th>Content</th>"),
    ("x", ">Fundament</a></b>: wat de dossiers samen betekenen en welke beslissingen bij jou liggen. Bijgewerkt op ",
     ">Foundation</a></b>: what the dossiers mean together and which decisions are yours. Updated on "),
    ("r", r" uit (\S+) dossiers\.</p>", r" from \1 dossiers.</p>"),
    ("t", "Er is nog geen fundament.", "There is no foundation yet."),
    ("r", r"De bestanden staan in (<code>.*?</code>); (<a [^>]*>index\.md</a>) is dezelfde lijst als document\.",
     r"The files are in \1; \2 is the same list as a document."),
    ("r", r"(\d*) regels, (\d*) bronnen, (\d*) van (\d*) punten met bron", r"\1 lines, \2 sources, \3 of \4 points with a source"),
    ("x", "<h2>Opzet</h2>", "<h2>Setup</h2>"),
    ("x", "Het voorstel voor de opzet wacht op jou.", "The setup proposal waits for you."),
    ("x", "De opzet loopt.", "The setup is running."),
    ("x", "De opzet is goedgekeurd en geschreven. ", "The setup is approved and written. "),
    ("x", "De opzet start vanzelf zodra het onderzoek met het fundament klaar is. ",
     "The setup starts by itself once the research and its foundation are done. "),
    ("x", ">Naar de opzet</a>: CLAUDE.md, de poort, de rest van het profiel en de eerste epics laten voorstellen.",
     ">Go to the setup</a>: have CLAUDE.md, the gate, the rest of the profile and the first epics proposed."),
    ("x", "<h2>Nieuw onderzoek</h2>", "<h2>New research</h2>"),
    ("t", "Wat is het project en wat wil je ermee", "What is the project and what do you want with it"),
    ("x", "<label>Diepte<select", "<label>Depth<select"),
    ("x", "diep: meer bronnen, en een tweede sessie controleert de punten tegen hun bronnen (twee sessies per tag)",
     "deep: more sources, and a second session checks the points against their sources (two sessions per tag)"),
    ("x", "beknopt: één sessie per tag, geen controle", "brief: one session per tag, no check"),
    ("r", r">Daarna de opzet: als het onderzoek.*?goedkeurt\.</label>", ">Then the setup: once the research is done, a "
     "session proposes CLAUDE.md, the gate and the first epics. Nothing is written before you approve.</label>"),
    ("x", "<button>Begin met verkennen</button>", "<button>Start exploring</button>"),
    ("r", r"Eerst komt er een verkenning met vragen en een voorstel voor de tags\. Het onderzoek zelf start pas na jouw "
     r"akkoord, met hoogstens (\S+) tags en een plafond van (\S+) per sessie\.",
     r"First comes a briefing with questions and proposed tags. The research itself starts only after your OK, with at "
     r"most \1 tags and a ceiling of \2 per session."),
    ("x", "Logs van het laatste onderzoek: ", "Logs of the last research: "),
    # een nieuw project
    ("x", " is aangemaakt</h2>", " was created</h2>"), ("x", "<p>Profiel: <code>", "<p>Profile: <code>"),
    ("x", "</code>, projectmap: <code>", "</code>, project folder: <code>"),
    ("p", "De verkenning van het onderzoek is gestart", "The research briefing has started; below you see its "
     "progress and then its questions and proposed tags."),
    ("p", "Er is geen onderzoek gestart.", "No research was started. You can start it later with the form New "
     "research below; your description is already in it."),
    ("p", "Daarna de opzet: zodra het onderzoek", "Then the setup: once the research is done, a session proposes "
     "CLAUDE.md, the gate and the first epics by itself."),
    ("x", "<h2>Nog met de hand in te stellen voordat tickets kunnen draaien</h2>", "<h2>Still to set by hand before tickets can run</h2>"),
    ("r", r"<p>Laat de (<a [^>]*>)opzet</a> het voorstellen.*?voorbeeld\.</p>", r"<p>Have the \1setup</a> propose it (the "
     r"harness writes it after your OK), or set it by hand in the profile; the fields are in the table <i>Een "
     r"profiel</i> in <code>README.md</code>.</p>"),
    ("x", "Standaardwaarden: ", "Defaults: "), ("x", " Andere waarden zet je in het profiel.", " Set other values in the profile."),
    ("p", "Een nieuw project krijgt een profiel in", "A new project gets a profile in <code>projects/</code> with only "
     "the project folder and your description; the defaults of the harness apply to the rest. An existing profile is "
     "never overwritten."),
    ("p", "De poort, de opdrachten die een sessie mag uitvoeren", "The gate, the commands a session may run, the files "
     "the planner reads first and the protected files you set yourself afterwards in the profile, or you have the "
     "setup propose them (the second tick). Until there is a gate, every ticket passes without a check."),
    ("x", "Dit maakt het project en start een sessie die het project leest. Doorgaan?",
     "This creates the project and starts a session that reads it. Go on?"),
    ("t", "Naam (kleine letters, cijfers, - en _)", "Name (lower case, digits, - and _)"),
    ("t", "Projectmap: een bestaande map", "Project folder: pick one with Browse, or type a path. A folder that does "
     "not exist yet is created empty, with any missing folders above it"),
    ("x", ">Bladeren…</button>", ">Browse…</button>"),
    ("x", "Het venster om een map te kiezen staat open op deze computer. Zie je het niet, kijk dan achter de browser "
     "of op de taakbalk.", "The folder window is open on this computer. If you do not see it, look behind the browser "
     "or on the taskbar."),
    ("x", "Er staat al een venster om een map te kiezen open. Kies daar een map, of sluit het eerst.",
     "A folder window is already open. Pick a folder there, or close it first."),
    ("x", "Het venster om een map te kiezen kon niet openen. Typ het pad van de map in het veld.",
     "The folder window could not open. Type the path of the folder in the field."),
    ("x", "Bladeren kan alleen op de computer zelf. Typ het pad van de map in het veld.",
     "Browse only works on the computer itself. Type the path of the folder in the field."),
    ("x", "'Deze map is niet leeg (', ' of meer', ' dingen erin). Het project werkt in deze map zelf. Wil je een "
     "nieuwe map daarbinnen, typ er dan een naam achter; de harness maakt haar aan.'",
     "'This folder is not empty (', ' or more', ' items in it). The project works in this folder itself. For a new "
     "folder inside it, add " + ("\\\\" if sys.platform == "win32" else "/") + " and a name to the path; the "
     "harness creates it.'"),
    ("x", "'Deze map is leeg.'", "'This folder is empty.'"),
    ("r", r">Diep onderzoek: begin meteen.*?akkoord\.</label>", ">Deep research: start the conversation about the tags "
     "right away. A briefing with questions and a proposal comes first; the research starts only after your OK.</label>"),
    ("r", r">Opzet: laat daarna CLAUDE\.md.*?goedkeurt\.</label>", ">Setup: then have CLAUDE.md, the gate, the rest of "
     "the profile and the first epics proposed. Nothing is written before you approve the proposal.</label>"),
    ("t", "Diepte van het onderzoek", "Depth of the research"), ("t", "Model van het onderzoek", "Model of the research"),
    ("x", "<button>Maak het project</button>", "<button>Create the project</button>"),
    # opzet en blauwdruk
    ("r", r"<p>De opzet legt de fundering waarop ticketsessies.*?fase begint\.</p>", "<p>The setup lays the foundation "
     "that ticket sessions build on: a <b>blueprint</b> of the whole product in plain language, a "
     "<code>CLAUDE.md</code> for the project folder, the gate and the rest of the profile, and the epics of the first "
     "phase. A session that only reads proposes it; you reply as often as you like and approve. Then the harness "
     "writes it, never over something that already exists.</p>"),
    ("x", "<h2>Blauwdruk</h2>", "<h2>Blueprint</h2>"), ("x", ">Het document</a> ", ">The document</a> "),
    ("x", " in de projectmap) en de stand per fase:</p>", " in the project folder) and the state per phase:</p>"),
    ("x", "Kosten van deze opzet tot nu toe:", "Cost of this setup so far:"),
    ("x", ">De sessie stelt de opzet op of werkt hem bij</h2>", ">The session writes or updates the setup</h2>"),
    ("r", r">Voorstel( voor fase \d+)?: wacht op jou \(ronde ", lambda m: ">Proposal" + (m.group(1) or "").replace(
        "voor fase", "for phase") + ": waits for you (round "),
    ("x", '<p class="bad">Het voorstel is niet te lezen.</p>', '<p class="bad">The proposal cannot be read.</p>'),
    ("x", ">De opzet is goedgekeurd en geschreven</h2>", ">The setup is approved and written</h2>"),
    ("x", "De laatste opzet is mislukt: ", "The last setup failed: "),
    ("x", "<h2>Volgende fase</h2>", "<h2>Next phase</h2>"), ("x", "<h2>Opzet beginnen</h2>", "<h2>Start the setup</h2>"),
    ("x", "Logs van de laatste opzet: ", "Logs of the last setup: "),
    # een map waarin al werk staat (survey.lines, ui.folder_html) en het verschil met een bestaande CLAUDE.md
    ("x", "<h3>In deze map staat al werk</h3>", "<h3>This folder already has work in it</h3>"),
    ("r", r"<li>In de projectmap staat al iets: (meer dan )?(\d+) op het hoogste niveau \(",
     lambda m: f"<li>The project folder is not empty: {'more than ' if m.group(1) else ''}{m.group(2)} items at the "
               "top level ("),
    ("x", "<li>Het is geen git-repository.</li>", "<li>It is not a git repository.</li>"),
    ("x", "<li>Het is een git-repository zonder commits.</li>", "<li>It is a git repository without commits.</li>"),
    ("r", r"<li>Het is een git-repository op de tak ([^<]*?)\.</li>", r"<li>It is a git repository on branch \1.</li>"),
    ("x", "<li>Het is een git-repository zonder tak (losse HEAD).</li>",
     "<li>It is a git repository without a branch (detached HEAD).</li>"),
    ("x", "<li>De repository staat op GitHub: ", "<li>The repository is on GitHub: "),
    ("x", "<li>Er is al een CLAUDE.md; die blijft staan.</li>", "<li>There already is a CLAUDE.md; it stays as it is.</li>"),
    ("r", r"<li>Niet vastgelegd: (\d+) gewijzigd of nieuw \(([^<]*?)( en nog (\d+))?\)\.</li>",
     lambda m: f"<li>Not committed: {m.group(1)} changed or new ({m.group(2)}"
               + (f" and {m.group(4)} more" if m.group(4) else "") + ").</li>"),
    ("x", "<li>Of er iets niet is vastgelegd, was niet te lezen (git status lukte niet).</li>",
     "<li>Whether anything is uncommitted could not be read (git status failed).</li>"),
    ("x", "<p>De opzet leest eerst wat er is en plant vanaf daar. Er verandert niets in de map voordat jij een voorstel "
     "goedkeurt.</p>", "<p>The setup first reads what is there and plans from that point. Nothing in the folder changes "
     "before you approve a proposal.</p>"),
    ("x", "<p>Wat niet is vastgelegd, is jouw werk van vóór de harness. ",
     "<p>What is not committed is your work from before the harness. "),
    ("x", "Een ticket werkt in een eigen werkmap vanaf de laatste commit en ziet die wijzigingen niet. ",
     "A ticket works in its own folder from the last commit and does not see those changes. "),
    ("x", "Een ticket dat zo'n bestand raakt, legt de harness niet vanzelf vast. ",
     "A ticket that touches one of those files is not committed automatically. "),
    ("x", "Leg het zelf vast voordat de eerste tickets draaien.</p>", "Commit it yourself before the first tickets run.</p>"),
    ("x", "<summary>Het verschil met de CLAUDE.md die er al is</summary>",
     "<summary>The difference with the CLAUDE.md that is already there</summary>"),
    ("x", "CLAUDE.md (zoals hij nu is)", "CLAUDE.md (as it is now)"),
    ("x", "CLAUDE.md (het voorstel)", "CLAUDE.md (the proposal)"),
    ("x", "<p>Het voorstel is gelijk aan de CLAUDE.md die er al is.</p>",
     "<p>The proposal is the same as the CLAUDE.md that is already there.</p>"),
    ("x", "<p><small>Goedkeuren verandert je CLAUDE.md niet. Neem zelf over wat je wilt; het hele voorstel staat na "
     "goedkeuren in de logmap van de opzet.</small></p>", "<p><small>Approving does not change your CLAUDE.md. Take over "
     "what you want yourself; after approval the whole proposal is in the log folder of the setup.</small></p>"),
    ("x", "<b>Wat er nu al is</b>", "<b>What is there today</b>"),
    ("x", "<p>Je CLAUDE.md is niet veranderd. Het voorstel van de opzet staat in ",
     "<p>Your CLAUDE.md was not changed. The proposal of the setup is in "),
    # de voorgestelde poort proberen op de code van nu, en bekende fouten (bootstrap.try_gate, gate.known)
    ("x", ">De voorgestelde poort draait op de code zoals die nu is</h2>",
     ">The proposed gate is running on the code as it is now</h2>"),
    ("r", r"<p><small>Deze poort is nog niet geprobeerd op de code zoals die nu is"
     r"( \(de vorige proef was van een eerdere versie van de poort\))?\.</small></p>",
     lambda m: "<p><small>This gate has not been tried on the code as it is now"
     + (" (the last try was of an earlier version of the gate)" if m.group(1) else "") + ".</small></p>"),
    ("x", ">Geprobeerd op de code zoals die nu is: alle stappen slagen</h4>",
     ">Tried on the code as it is now: every step passes</h4>"),
    ("r", r">Geprobeerd op de code zoals die nu is: (\d+) van (\d+) zakt</h4>",
     r">Tried on the code as it is now: \1 of \2 fails</h4>"),
    ("x", "<details><summary>Uitvoer van ", "<details><summary>Output of "),
    ("r", r"<p><small>Proef van ([^<]*)\.</small></p>", r"<p><small>Tried on \1.</small></p>"),
    ("x", "<p><b>Stappen van de poort die nu al zakken</b></p>", "<p><b>Gate steps that already fail</b></p>"),
    ("r", r">Bekende fout: laat tickets slagen zolang <code>([^<]*)</code> zakt\. De markering verdwijnt vanzelf zodra "
     r"de stap slaagt\.</label>",
     r">Known failure: let tickets pass while <code>\1</code> fails. The mark clears itself as soon as the step "
     r"passes.</label>"),
    ("x", "<p><small>Zonder vinkje zakt elk ticket op zo'n stap tot hij slaagt. De vinkjes gelden bij goedkeuren. ",
     "<p><small>Without a tick every ticket fails on such a step until it passes. The ticks apply when you approve. "),
    ("x", "De sessie kent deze uitslag al.</small></p>", "The session already knows this result.</small></p>"),
    ("x", "De uitslag gaat mee met je volgende reactie, ook als je niets typt: de sessie past de poort of de eerste "
     "epic er dan op aan.</small></p>", "The result goes along with your next reply, also when you type nothing: the "
     "session then adjusts the gate or the first epic to it.</small></p>"),
    ("x", ">Probeer de poort op de code van nu</button>", ">Try the gate on the code as it is</button>"),
    ("x", "Dit draait de opdrachten van de voorgestelde poort in je projectmap, op de code zoals die nu is. Er start "
     "geen sessie en het voorstel verandert niet. Doorgaan?", "This runs the commands of the proposed gate in your "
     "project folder, on the code as it is now. No session starts and the proposal does not change. Go on?"),
    ("x", "<li>bekende fouten van de poort (tellen niet mee zolang ze zakken): ",
     "<li>known failures of the gate (do not count while they fail): "),
    ("r", r"de bekende fouten zijn niet gemerkt, want de poort uit het voorstel staat niet in het profiel; doe het "
     r"later met: ", "the known failures were not marked, because the gate from the proposal is not in the profile; "
     "do it later with: "),
    ("x", " · gezakt (bekend)", " · failed (known failure, does not count)"),
    ("x", "<summary>De tekst</summary>", "<summary>The text</summary>"), ("x", "<h3>De poort (gate)</h3>", "<h3>The gate</h3>"),
    ("x", "<th>Opdracht</th>", "<th>Command</th>"), ("x", "<th>Tijdslimiet</th>", "<th>Time limit</th>"),
    ("x", "<p>Deze opdrachten draait de harness na elk ticket in de projectmap; een ticket slaagt alleen als ze "
     "allemaal slagen.</p>", "<p>The harness runs these commands in the project folder after every ticket; a "
     "ticket only passes when all of them pass.</p>"),
    ("x", "<h3>Aanwijzing voor opdrachten (command_hint)</h3>", "<h3>Hint for commands (command_hint)</h3>"),
    ("x", "<h3>Wat goedkeuren niet schrijft</h3>", "<h3>What approving does not write</h3>"),
    ("t", "Je reactie: antwoorden op de vragen, wat er anders moet", "Your reply: answers, what should be different "
     "(another gate, an epic more or less, something in CLAUDE.md)"),
    ("x", "Je hoeft niet alle vragen te beantwoorden. Beantwoord wat voor jou telt en stuur het; is het voorstel "
     "goed, druk dan op <b>Keur goed en laat het schrijven</b>. Daarmee stopt de vragenronde; open vragen blijven "
     "zoals het voorstel ze nu invult.", "You do not have to answer every question. To keep talking, write your "
     "answers and press <b>Reply with my answers</b>. When the proposal is right, press <b>Next: write it and create the epics</b>: that ends the "
     "questions; open questions stay as the proposal fills them in now."),
    ("x", "De sessie heeft geen vragen meer: het voorstel is klaar. Druk op <b>Keur goed en laat het schrijven</b> "
     "om de vragenronde te beëindigen en de epics te laten aanmaken.", "The session has no more questions: the "
     "proposal is ready. Press <b>Next: write it and create the epics</b>."),
    ("x", ">Stuur en laat het voorstel bijwerken</button>", ">Reply with my answers</button>"),
    ("x", ">Keur goed en laat het schrijven</button>", ">Next: write it and create the epics</button>"),
    ("x", ">Stop zonder iets te schrijven</button>", ">Cancel: write nothing</button>"),
    ("x", "Goedkeuren? De harness schrijft CLAUDE.md, de velden in het profiel en de epics, voor zover ze er nog niet "
     "zijn. Er start geen sessie.", "Approve? The harness writes CLAUDE.md, the profile fields and the epics, as far "
     "as they do not exist yet. No session starts."),
    ("x", "Stoppen zonder iets te schrijven?", "Cancel? The conversation ends and nothing is written."),
    ("p", "Wat je in het vak schreef, gaat bij goedkeuren niet mee", "What you typed in the box is not sent with Next; press Reply with my answers first."),
    ("x", "Dit start een sessie die het project en het onderzoek leest. Doorgaan?",
     "This starts a session that reads the project and the research. Go on?"),
    ("x", "Dit start een sessie die de blauwdruk en de code leest. Doorgaan?",
     "This starts a session that reads the blueprint and the code. Go on?"),
    ("t", "Aanwijzing voor de opzet (mag leeg", "Note for the setup (optional; the session already gets the "
     "description from the profile and the research)"),
    ("x", "<button>Begin de opzet</button>", "<button>Start the setup</button>"),
    # de open issues van GitHub (ui.issues_tick en het formulier Project toevoegen)
    ("r", r">GitHub: lees eerst de open issues van <code>([^<]*)</code> en geef ze de sessie mee als document\. "
     r"Anderen schreven ze: de sessie weegt ze, ze volgt ze niet op\.( Laatst gelezen op (\S+): (\d+) issues\.)?</label>",
     lambda m: f">GitHub: first read the open issues of <code>{m.group(1)}</code> and give them to the session as a "
               "document. Other people wrote them: the session weighs them, it does not follow them."
               + (f" Last read on {m.group(3)}: {m.group(4)} issues." if m.group(2) else "") + "</label>"),
    ("x", ">GitHub: staat de map op GitHub, lees dan de open issues en bewaar ze als document voor de opzet. Anderen "
     "schreven ze: de sessie weegt ze, ze volgt ze niet op.</label>", ">GitHub: if the folder is on GitHub, read its "
     "open issues and keep them as a document for the setup. Other people wrote them: the session weighs them, it "
     "does not follow them.</label>"),
    ("r", r"Eén sessie per ronde, met een plafond van (\S+)\. Er wordt niets geschreven voordat jij het voorstel "
     r"goedkeurt\.", r"One session per round, with a ceiling of \1. Nothing is written before you approve the proposal."),
    ("t", "Aanwijzing voor deze fase (mag leeg)", "Note for this phase (optional)"),
    ("r", r"<button>Begin fase (\d+)</button>", r"<button>Start phase \1</button>"),
    ("p", "Een sessie leest de blauwdruk, de code zoals die nu is", "A session reads the blueprint, the code as it is "
     "now and the epics of earlier phases, and proposes the epics of this phase. Nothing is written before you approve."),
    ("x", "<h2>Stand per fase</h2>", "<h2>State per phase</h2>"), ("x", "<h2>Het document</h2>", "<h2>The document</h2>"),
    ("x", "<th>Fase</th>", "<th>Phase</th>"), ("x", "<summary>Woordenlijst</summary>", "<summary>Glossary</summary>"),
    ("x", "<p><b>Fasen</b></p>", "<p><b>Phases</b></p>"),
    ("x", "<small>(nieuw in de projectmap)</small>", "<small>(new in the project folder)</small>"),
    ("x", "<small>(er is al een CLAUDE.md: die blijft staan, dit voorstel komt alleen in de logmap)</small>",
     "<small>(there already is a CLAUDE.md: it stays as it is, this proposal only goes to the log folder)</small>"),
    ("r", r"<h3>Blauwdruk <small>\(nieuw in de projectmap: ([^)<]*)\)</small></h3>",
     r"<h3>Blueprint <small>(new in the project folder: \1)</small></h3>"),
    ("r", r"<h3>Blauwdruk <small>\(er is al een ([^:<]*): die blijft staan, dit voorstel komt alleen in de "
     r"logmap\)</small></h3>",
     r"<h3>Blueprint <small>(there already is a \1: it stays as it is, this proposal only goes to the log "
     r"folder)</small></h3>"),
    ("x", "<p><b>Het product</b></p>", "<p><b>The product</b></p>"),
    ("x", "<p><b>Wat de eerste versie kan</b></p>", "<p><b>What the first version can do</b></p>"),
    ("x", "<p><b>Wat later komt</b></p>", "<p><b>What comes later</b></p>"),
    ("x", "<p><b>Hoe het in elkaar zit</b></p>", "<p><b>How it is put together</b></p>"),
    ("x", "<p><b>Beslissingen</b></p>", "<p><b>Decisions</b></p>"),
    ("x", "<p><b>Risico's</b></p>", "<p><b>Risks</b></p>"),
    ("x", "<br><small>Jij probeert: ", "<br><small>You try: "),
    ("x", "<br><small>(uitgewerkt hieronder)</small>", "<br><small>(worked out below)</small>"),
    ("x", "<br><small>(gepland; uitgewerkt als de fase begint)</small>",
     "<br><small>(planned; worked out when the phase begins)</small>"),
    ("x", "<th>Doel en wat jij aan het eind probeert</th>", "<th>Goal and what you try at the end</th>"),
    # een ticket toevoegen en een epic laten plannen
    ("x", '<option value="">geen</option>', '<option value="">none</option>'), ("x", "<label>Titel<input", "<label>Title<input"),
    # het script van dit formulier bouwt de keuzes opnieuw op als je een project of epic kiest
    ("x", "new Option('geen', '')", "new Option('none', '')"),
    ("x", "'Dit profiel koppelt geen labels aan een trede; hier doen labels dan niets.'",
     "'This profile ties no labels to a step; labels do nothing here.'"),
    ("x", "'Dit project heeft nog geen dossiers.'", "'This project has no dossiers yet.'"),
    ("x", "<label>Stadium binnen de epic<select", "<label>Stage within the epic<select"),
    ("x", "<small>bepalen op welke trede van de modelladder het ticket begint.</small>",
     "<small>decide at which step of the model ladder the ticket starts.</small>"),
    ("x", "<small>noemen een onderwerp met een dossier; de sessie krijgt dat dossier te lezen.</small>",
     "<small>name a topic that has a dossier; the session gets that dossier to read.</small>"),
    ("t", "Dit profiel koppelt geen labels aan een trede", "This profile ties no labels to a step; labels do nothing here."),
    ("x", "<label>Doel<textarea", "<label>Goal<textarea"), ("x", "<label>Acceptatie<textarea", "<label>Acceptance<textarea"),
    ("x", "<label>Buiten scope<textarea", "<label>Out of scope<textarea"),
    ("t", "Bestanden bij dit ticket (mag leeg)", "Files for this ticket (optional)"),
    ("t", "Kies de bestanden opnieuw", "Pick the files again; the form does not keep them after an error."),
    ("p", "Een ontwerp, schermafbeelding, voorbeeld of log.", "A design, screenshot, example or log. The session that "
     "runs the ticket may read them, not change them."),
    ("x", "<button>Opslaan als concept</button>", "<button>Save as draft</button>"),
    ("r", r"<p>Een epic plannen is een gesprek met een sessie.*?</ol>", "<p>Planning an epic is a conversation with a "
     "session that only reads. It explores and comes back with a briefing and questions; you reply as often as you "
     "like; when you ask for it you get a draft plan; only after your approval the harness writes the tickets, as "
     "drafts.</p>"),
    ("t", "Wat moet er gebouwd worden", "What should be built"), ("t", "Model van de planner", "Model of the planner"),
    ("r", r">Onderzoek voor deze epic: de planner stelt.*?epic\.</label>", ">Research for this epic: the planner "
     "proposes topics to research first; you pick which.</label>"),
    ("r", r">Auto-modus: geen gesprek; de.*?aannames</label>", ">Auto mode: no conversation; the planner writes the "
     "tickets at once and notes its assumptions</label>"),
)


def translate(text: str) -> str:
    """De vaste tekst van een pagina uit ui.py in het Engels. Wat hier niet staat, blijft zoals het was."""
    def panel(m) -> str:                               # het paneel van een poort: de woorden van LOG
        part = m.group(1)
        for old, new in LOG:
            part = re.sub(old, new, part)
        return part

    text = re.sub(r"<!--poort-->(.*?)<!--/poort-->", panel, text, flags=re.S)
    for kind, old, new in WORDS:
        if kind == "x":
            text = text.replace(old, new)
        elif kind == "t" and old in text:
            text = re.sub(r">(\s*)" + re.escape(old) + r"[^<]*", lambda m: ">" + m.group(1) + new, text)
        elif kind == "p" and old in text:
            text = re.sub(r"<(p|small)>(<small>)?" + re.escape(old) + r".*?</\1>",
                          lambda m: f"<{m.group(1)}>{m.group(2) or ''}{new}{'</small>' if m.group(2) else ''}</{m.group(1)}>",
                          text, flags=re.S)
        elif kind == "r":
            text = re.sub(old, new, text, flags=re.S)
    for old, new in ERRORS:
        text = re.sub(old, new, text, flags=re.S)
    return tr(text)


def title_of(title: str) -> str:
    for old, new in TITLES:
        if title == old or title.startswith(old + " "):
            return new + title[len(old):]
    return title


# --- wat de harness zelf zegt (redenen, meldingen, het logboek van een sessie) in het Engels voor de weergave ------

def _run_title(m) -> str:
    return f"Run of {ui.when(m.group(1)[-15:])} ({RUN_STATE.get(m.group(2), m.group(2))})"


def _nonstop_now(text: str) -> str:
    for old, new in ((r"^bezig met ", "running "), (r"^pauzeert: (.*) wacht op jou$", r"paused: \1 waits for you"),
                     (r"^niets aan de beurt: ", "nothing is next: "),
                     (r"^het volgende ticket start binnen (\d+) seconden$", r"the next ticket starts within \1 seconds")):
        text = re.sub(old, new, text)
    return text


# Zinnen die work.py, common.py, project.py, bootstrap.py en research.py maken en die de pagina toont.
REASONS = (
    # Claude Code is niet aangemeld (run.AUTH_HELP en run.AUTH_SAID)
    (r"Claude Code is niet aangemeld: voer claude auth login uit op de computer waar de server draait en start dit "
     r"daarna opnieuw",
     "Claude Code is not signed in: run claude auth login on the computer where the server runs, then start this again"),
    (r"\(Claude Code meldde: ", "(Claude Code said: "),
    # de open issues van GitHub (issues.collect)
    (r"(\d+) open issues van (\S+) gelezen \(met de GitHub CLI\); de opzet krijgt ze als document\.",
     r"\1 open issues of \2 read (with the GitHub CLI); the setup gets them as a document."),
    (r"(\d+) open issues van (\S+) gelezen \(openbaar, zonder aanmelding\); de opzet krijgt ze als document\.",
     r"\1 open issues of \2 read (public, without signing in); the setup gets them as a document."),
    (r"Van GitHub gelezen op (\S+): (\d+) open issues van (\S+); de opzet krijgt ze als document\.",
     r"Read from GitHub on \1: \2 open issues of \3; the setup gets them as a document."),
    (r"(\S+) heeft geen open issues\.", r"\1 has no open issues."),
    (r"De open issues zijn niet gelezen: de projectmap heeft geen remote (&#x27;|')origin(&#x27;|') op GitHub\.",
     "The open issues were not read: the project folder has no remote 'origin' on GitHub."),
    (r"De open issues van (\S+) zijn niet gelezen: ", r"The open issues of \1 were not read: "),
    (r"GitHub kent deze repository niet of hij is privé", "GitHub does not know this repository, or it is private"),
    (r"GitHub weigert nu verzoeken zonder aanmelding", "GitHub refuses requests without signing in right now"),
    (r"GitHub antwoordde met code (\d+)", r"GitHub answered with code \1"),
    (r"GitHub is niet te bereiken", "GitHub cannot be reached"),
    (r"de GitHub CLI \(gh\) is niet geïnstalleerd", "the GitHub CLI (gh) is not installed"),
    (r"de GitHub CLI gaf geen antwoord", "the GitHub CLI gave no answer"),
    (r"de GitHub CLI meldde: ", "the GitHub CLI said: "),
    (r"Voor een privé-repository: installeer de GitHub CLI en meld je aan met (&#x27;|')gh auth login(&#x27;|')\. De "
     r"harness gebruikt dan jouw aanmelding en ziet zelf geen wachtwoord of token\.",
     "For a private repository: install the GitHub CLI and sign in with 'gh auth login'. The harness then uses your "
     "sign-in and never sees a password or token itself."),
    (r"Het project is aangemaakt\. ", "The project was created. "),
    (r"status is niet 'klaar'", "the status is not 'klaar' (ready)"),
    (r"sectie '(\w+)' is leeg", r"section '\1' is empty"),
    (r"er staan nog open vragen in", "it still has open questions"),
    (r"de intake is nog niet gedaan", "the intake has not run yet"),
    (r"na stadium (\d+) \(nog open\)", r"after stage \1 (still open)"),
    (r"wacht op jouw test van stadium (\d+)", r"waits for your test of stage \1"),
    (r"stadium (\d+) is niet uitgewerkt en niet goedgekeurd", r"stage \1 is not planned and not approved"),
    (r"Run van (\S+) \((\w+)\)", _run_title),
    (r"Commit (\w+) van (\S+): ", r"Commit \1 of \2: "),
    (r"nog niet vastgelegd; tegenover de laatste commit, zoals de run het achterliet",
     "not committed yet; compared with the last commit, as the run left it"),
    (r"; al gewijzigd voor de run, dus er kan ander werk in zitten: ",
     "; already changed before the run, so other work may be in it: "),
    (r"Van deze run is geen diff bewaard \(een run van vóór deze functie\)\. Gewijzigd:",
     "No diff was kept for this run (a run from before this feature). Changed:"),
    (r"(\S+) heeft al tickets of epics\. De opzet is voor een nieuw project.*?(?=</p>|$)",
     r"\1 already has tickets or epics. The setup is for a new project; for a project that is under way, plan on with "
     r"the planner or start the next phase of the blueprint."),
    (r"(\S+) heeft geen blauwdruk\. Die komt uit de opzet van een nieuw project\.",
     r"\1 has no blueprint. That comes from the setup of a new project."),
    (r"Elke fase van de blauwdruk heeft al epics\. Voor meer werk plan je verder met de planner\.",
     "Every phase of the blueprint already has epics. For more work, plan on with the planner."),
    (r"De poort \(gate\) is leeg\..*?(?=</li>|$)", "The gate is empty: every ticket passes without a check. Put at "
     "least the tests or the build of the project in it."),
    (r"allowed_tools is leeg\..*?(?=</li>|$)", "allowed_tools is empty: a ticket session may read and change files "
     "but run no command (no tests, no build, no git)."),
    (r"plan_context is leeg\..*?(?=</li>|$)", "plan_context is empty: the planner and the research briefing read "
     "CLAUDE.md first if it exists, and no other fixed files."),
    (r"protected is leeg\..*?(?=</li>|$)", "protected is empty: a session may change any file, including the tests "
     "the gate relies on."),
    (r"(\d+) tags, diepte (\w+): hoogstens (\d+) sessies \(([^,]+), effort (\w+)\), elk met een plafond van (\S+), "
     r"samen dus hoogstens (\S+) \(op een abonnement een geschat bedrag\)\. Er lopen er (\d+) tegelijk\.",
     r"\1 tags, depth \2: at most \3 sessions (\4, effort \5), each with a ceiling of \6, so at most \7 together (an "
     r"estimate on a subscription). \8 run at the same time."),
    (r"de poort draait: stap (\d+) van (\d+), ([^(]*?)( \((\d+) van (\d+) klaar\))?$",
     lambda m: f"the gate is running: step {m.group(1)} of {m.group(2)}, {m.group(3)}"
     + (f" ({m.group(5)} of {m.group(6)} done)" if m.group(4) else "")),
    (r"^de poort draait$", "the gate is running"),
    (r"Thuisnetwerk: wacht op een apparaat\. Open (\S+) op je telefoon \((.*?)\)\.",
     r"Home network: waiting for a device. Open \1 on your phone (\2)."),
    (r"Thuisnetwerk: gekoppeld met (\S+) \((.*?)\) sinds (\S+), (.*?)\. Andere apparaten krijgen geen antwoord\.",
     r"Home network: paired with \1 (\2) since \3, \4. Other devices get no answer."),
    (r"kijken en bedienen", "view and control"), (r"alleen kijken", "view only"),
    (r"<small>Aan sinds ([^;]+); sessies (mogen vragen stellen|stellen geen vragen \(auto-modus\))\. Nu: (.*?)\.<br>"
     r".*?</small>",
     lambda m: f"<small>On since {m.group(1)}; sessions "
     + ("may ask questions" if m.group(2).startswith("mogen") else "ask no questions (auto mode)")
     + f". Now: {_nonstop_now(re.sub(r'<[^>]+>', '', m.group(3)))}.<br>Stops by itself at a failed or blocked ticket "
       "and at work that is not committed. Unticking does not stop the running ticket: it finishes its work, then "
       "nothing more starts.</small>"),
    (r">Gestopt op ([^:<]+): ", r">Stopped on \1: "), (r"uitgezet door jou", "switched off by you"),
)
# Meldingen van de afhandeling in ui.py (de tekst in een foutpagina).
ERRORS = (
    (r"Met (\S+) is al iets bezig: (.*?)\. Wacht tot dat klaar is\.", r"Something is already running for \1: \2. Wait until it is done."),
    (r"In (\S+) loopt al iets: (.*?)\. Wacht tot dat klaar is\.", r"Something is already running in \1: \2. Wait until it is done."),
    (r"Met (\S+) is al iets bezig\. Wacht tot dat klaar is\.", r"Something is already running for \1. Wait until it is done."),
    (r"In (\S+) lopen al (\d+) tickets tegelijk; meer dan (\d+) mag niet \(max_parallel\)\. Wacht tot er een klaar is\.",
     r"\2 tickets are already running at the same time in \1; more than \3 is not allowed (max_parallel). Wait until one is done."),
    (r"Doorwerken is uitgezet: ", "Nonstop was switched off: "),
    (r"Dit project bestaat niet\.", "This project does not exist."), (r"Onbekend project\.", "Unknown project."),
    (r"Dit ticket bestaat niet\.", "This ticket does not exist."),
    (r"Dit ticket wordt nu uitgevoerd; wacht tot de run klaar is\.", "This ticket is running now; wait until the run is done."),
    (r"Dit bestand hoort niet bij het ticket\.", "This file does not belong to the ticket."),
    (r"Kies eerst een bestand\.", "Pick a file first."),
    (r"Dit ticket is nog niet klaar om uit te voeren\.", "This ticket is not ready to run yet."),
    (r"Dit ticket wacht op een antwoord; beantwoord eerst de vragen\.", "This ticket waits for an answer; answer the questions first."),
    (r"Dit ticket wacht op je toestemming voor een beschermd bestand; kies eerst Sta toe of Weiger\.",
     "This ticket waits for your permission for a protected file; choose Allow or Deny first."),
    (r"Dit ticket is nog niet aan de beurt: ", "This ticket is not up yet: "),
    (r"Dit ticket kan nu niet naast het andere werk starten: ", "This ticket cannot start beside the other work now: "),
    (r"Kies Sta toe en ga verder, of Weiger\.", "Choose Allow and continue, or Deny."),
    (r"Je vinkte geen enkel bestand aan\. Kies Weiger als niets mag\.", "You ticked no file. Choose Deny if nothing is allowed."),
    (r"(\S+) wacht niet \(meer\) op toestemming\.", r"\1 does not wait for permission (any more)."),
    (r"Dit is geen naam van een model\.", "This is not the name of a model."),
    (r"Dit ticket wordt nu uitgevoerd; het model van een lopende run verandert niet meer\.",
     "This ticket is running now; the model of a running run does not change any more."),
    (r"Vul een antwoord in\.", "Write an answer."),
    (r"De planner van (\S+) wacht niet \(meer\) op jou\.", r"The planner of \1 does not wait for you (any more)."),
    (r"Schrijf wat er anders moet, of voeg een document toe\.", "Write what should change, or add a document."),
    (r"Schrijf een reactie of voeg een document toe\.", "Write a reply or add a document."),
    (r"Er is nog geen conceptplan om goed te keuren\.", "There is no draft plan to approve yet."),
    (r"Er is al een conceptplan; onderzoek start vanuit de verkenning\.", "There is a draft plan already; research starts from the briefing."),
    (r"Vink minstens één onderwerp aan\.", "Tick at least one topic."),
    (r"Deze epic of dit stadium bestaat niet\.", "This epic or stage does not exist."),
    (r"Beschrijf wat er gebouwd moet worden\.", "Describe what should be built."),
    (r"Het profiel is intussen gewijzigd\. Hieronder staat de nieuwe stand; doe je wijziging opnieuw\.",
     "The profile was changed in the meantime. Below is the new state; make your change again."),
    (r"Een label bestaat uit kleine letters, cijfers, spatie, streepje of liggend streepje: ",
     "A label consists of lower-case letters, digits, space, hyphen or underscore: "),
    (r"Dit label staat in meer dan één regel: ", "This label is on more than one line: "),
    (r"Kies een trede uit de ladder\.", "Pick a step of the ladder."),
    (r"Het profiel is niet aangepast: (.*?)\. Pas 'route' in (\S+) met de hand aan\.",
     r"The profile was not changed: \1. Change 'route' in \2 by hand."),
    (r"De verkenning wacht niet \(meer\) op jou\.", "The briefing does not wait for you (any more)."),
    (r"Er is al een onderzoek dat loopt, op jou wacht of niet af is\. Rond dat eerst af\.",
     "A research is already running, waiting for you or unfinished. Finish that first."),
    (r"Beschrijf het project of het onderwerp\.", "Describe the project or the topic."),
    (r"Deze diepte of dit model bestaat niet\.( Er is niets aangemaakt\.)?",
     lambda m: "This depth or model does not exist." + (" Nothing was created." if m.group(1) else "")),
    (r"Er is geen onderzoek om mee verder te gaan\.", "There is no research to continue."),
    (r"Vink minstens één tag aan\.", "Tick at least one tag."), (r"Niet gevonden: ", "Not found: "),
    (r"(\S+) is een map; geef de bestanden zelf\.", r"\1 is a folder; give the files themselves."),
    (r"Beschrijf het project: de verkenning van het onderzoek begint daarmee\. Er is niets aangemaakt\.",
     "Describe the project: the research briefing starts from it. Nothing was created."),
    (r"Het project is aangemaakt, maar het onderzoek is niet gestart: ", "The project was created, but the research did not start: "),
    (r"Het project is aangemaakt, maar de opzet is niet gestart: ", "The project was created, but the setup did not start: "),
    (r"Het voorstel wacht niet \(meer\) op jou\.", "The proposal does not wait for you (any more)."),
    (r"Er is geen voorstel dat op jou wacht\.", "No proposal waits for you."),
    (r"Er is al een opzet die loopt of op jou wacht\.", "A setup is already running or waiting for you."),
    (r"Dit model bestaat niet\.", "This model does not exist."),
    (r"Er is geen vrij nummer gevonden; probeer het opnieuw\.", "No free number was found; try again."),
    (r"Vul een titel in\.", "Fill in a title."),
    (r"Epic (\S+) bestaat niet in (\S+)\.", r"Epic \1 does not exist in \2."),
    (r"Een stadium is een nummer en hoort bij een epic; kies ook de epic\.", "A stage is a number and belongs to an epic; pick the epic too."),
    (r"Het ticket zou buiten de ticketmap van het project komen\.", "The ticket would end up outside the ticket folder of the project."),
    (r"Het sjabloon tickets/TEMPLATE\.md heeft geen regel '(\w+):'\.", r"The template tickets/TEMPLATE.md has no line '\1:'."),
    (r"Dit ticket heeft nog andere punten die uitvoeren tegenhouden\.", "This ticket has other points that hold back running."),
    (r"De kop van het ticket heeft geen regel 'status:'\.", "The header of the ticket has no line 'status:'."),
    (r"Er loopt nu een sessie op dit ticket; wacht tot die klaar is\.", "A session is running on this ticket now; wait until it is done."),
    (r"De intake van dit ticket loopt al\.", "The intake of this ticket is already running."),
    (r"Vul eerst het doel en de acceptatie in; de intake leest wat het ticket moet worden\.",
     "Fill in the goal and the acceptance first; the intake reads what the ticket is meant to become."),
    (r"De antwoorden staan in het ticket, maar de intake ", "The answers are in the ticket, but the intake "),
    (r"De intake start niet: geen ticket met een doel en acceptatie wacht erop\.",
     "The intake did not start: no ticket with a goal and acceptance waits for it."),
    (r"start niet: geen ticket met een doel en acceptatie wacht erop", "did not start: no ticket with a goal and "
     "acceptance waits for it"),
    (r"Je vulde bij geen enkele vraag die nog open staat een antwoord in\.", "You answered none of the questions that are still open."),
    (r"Typ een bericht\.", "Type a message."),
    (r"Deze sessie wacht op je antwoord; gebruik het antwoordformulier\.", "This session waits for your answer; use the answer form."),
    (r"Tickets voorstellen kan alleen in een gesprek over een epic\.", "Proposing tickets is only possible in a conversation about an epic."),
    (r"<p>Dit verzoek komt niet van de overzichtspagina zelf\.</p>", "<p>This request does not come from the page itself.</p>"),
    (r"<p>Er is al een apparaat aan deze pagina gekoppeld\..*?</p>", "<p>A device is already paired with this page. Stop "
     "and start the page on the computer to pair another device.</p>"),
    (r'(<p class="bad">)Dit apparaat mag alleen kijken\..*?</p>', r"\1This device may only view. Start the page on the "
     r"computer with <code>--lan control</code> to operate it from here too.</p>"),
    (r"<p>Het formulier is te groot( \(samen hoogstens (\d+) MB\))?\.</p>",
     lambda m: "<p>The form is too large" + (f" (at most {m.group(2)} MB together)" if m.group(1) else "") + ".</p>"),
    # een stadium goedkeuren (work.approve)
    (r"Epic (\S+) heeft geen stadium (\d+)\.", r"Epic \1 has no stage \2."),
    (r"Stadium (\d+) van (\S+) was niet goedgekeurd\.", r"Stage \1 of \2 was not approved."),
    (r"Stadium (\d+) van (\S+) heeft nog open tickets \((.*?)\)\. Goedkeuren kan pas als die af zijn\.",
     r"Stage \1 of \2 still has open tickets (\3). Approving is possible once they are done."),
    (r"Stadium (\d+) van (\S+) was al goedgekeurd\.", r"Stage \1 of \2 was already approved."),
    # een project toevoegen (project.py)
    (r"Geef het project een naam\.", "Give the project a name."),
    (r"Een naam bestaat uit kleine letters, cijfers, - en _, begint met een letter of cijfer en is hoogstens 40 "
     r"tekens lang\.", "A name consists of lower-case letters, digits, - and _, starts with a letter or digit and is "
     "at most 40 characters long."),
    (r"Er is al een project met de naam (\S+) \((.*?)\)\.", r"A project named \1 already exists (\2)."),
    (r"Er staan nog bestanden van een project met de naam (\S+) in ([^<>]*?)\. Kies een andere naam, of ruim die map "
     r"eerst zelf op\.", r"Files of a project named \1 are still in \2. Pick another name, or clear that folder yourself first."),
    (r"Geef de projectmap\.", "Give the project folder."),
    (r"Een netwerkpad kan niet; geef een map op deze computer\.", "A network path is not possible; give a folder on this computer."),
    (r"Geef het volledige pad van de map, met de schijf erbij \(bijvoorbeeld ([^)]*)\)\.",
     r"Give the full path of the folder, including the drive (for example \1)."),
    (r"Geef het volledige pad van de map, vanaf / \(bijvoorbeeld ([^)]*)\); ~ voor je gebruikersmap mag ook\.",
     r"Give the full path of the folder, starting with / (for example \1); ~ for your home folder works too."),
    (r"Een pad met \. of \.\. kan niet; geef het pad zelf\.", "A path with . or .. is not possible; give the path itself."),
    (r"(&#x27;|')([^<>]*?)(&#x27;|') kan geen naam van een map zijn\.", r"\1\2\3 cannot be the name of a folder."),
    (r"([^<>]*?) is een bestand, geen map\.", r"\1 is a file, not a folder."),
    (r"De schijf ([^<>]*?) bestaat niet\.", r"The drive \1 does not exist."),
    (r"Deze map is niet te lezen: ", "This folder cannot be read: "),
    (r"Een hele schijf kan geen projectmap zijn; kies een map daarin\.", "A whole drive cannot be a project folder; pick a folder in it."),
    (r"De hoofdmap / kan geen projectmap zijn; kies een map daarin\.", "The root folder / cannot be a project folder; pick a folder in it."),
    (r"De projectmap mag niet in de map van de harness liggen \(([^)]*)\)\.[^<]*",
     r"The project folder may not be inside the folder of the harness (\1)."),
    (r"De projectmap mag de map van de harness \(([^)]*)\) niet bevatten\.",
     r"The project folder may not contain the folder of the harness (\1)."),
    (r"Je gebruikersmap \(of een map daarboven\) kan geen projectmap zijn; kies een map daarin\.",
     "Your user folder (or a folder above it) cannot be a project folder; pick a folder in it."),
    (r"Een map van Windows of van programma(&#x27;|')s \(([^)]*)\) kan geen projectmap zijn\.",
     r"A folder of Windows or of programs (\2) cannot be a project folder."),
    (r"Een map van het systeem zelf \(([^)]*)\) kan geen projectmap zijn\.",
     r"A folder of the system itself (\1) cannot be a project folder."),
    (r"Deze map valt samen met de map van het project (\S+) \(([^)]*)\), of ligt erin[^<]*",
     r"This folder is the same as, or lies inside, the folder of project \1 (\2)."),
    (r"Het profiel of de map bestaat al; er is niets overschreven\.", "The profile or the folder already exists; nothing was overwritten."),
    (r"Fout bij het schrijven: ", "Error while writing: "), (r" Er is niets aangemaakt\.", " Nothing was created."),
    (r"Tickets: (.*?), plafond (\S+) per sessie\. Planner: (.*?)\. Onderzoek: (.*?), (\S+) per sessie\.",
     lambda m: f"Tickets: {m.group(1).replace(' en daarna ', ' and then ')}, ceiling {m.group(2)} per session. "
               f"Planner: {m.group(3)}. Research: {m.group(4)}, {m.group(5)} per session."),
)
# Wat vastleggen of samenvoegen teruggeeft (de uitvoer van work.commit_ticket), voor op de pagina.
COMMIT = (
    (r"Vastgelegd als (\w+): ", r"Committed as \1: "), (r"Er is niets gepusht\.", "Nothing was pushed."),
    (r"Het samenvoegen is gestart\. Op de pagina van het ticket zie je onder 'Laatste uitvoer' hoe het gaat\.",
     "The merge has started. See Last output on the Runs tab of the ticket for how it goes."),
    (r"(\S.*?) is geen git-repository; er valt niets vast te leggen\.", r"\1 is not a git repository; there is nothing to commit."),
    (r"Ticket (\S+) is niet geslaagd \(stand: (.*?)\)\. Gebruik --force om toch vast te leggen\.",
     r"Ticket \1 did not pass (state: \2), so it is not committed."),
    (r"Van dit ticket is niet vastgelegd welke bestanden de run wijzigde.*?--files pad1,pad2\.",
     "It was not recorded which files the run of this ticket changed. Commit them yourself with the ticket id in the message."),
    (r"Geen van de bestanden van dit ticket wijkt nog af van de laatste commit; er valt niets vast te leggen\.",
     "None of the files of this ticket differs from the last commit any more; there is nothing to commit."),
    (r"Deze bestanden waren al gewijzigd voordat de run begon, dus er zit ook ander werk in:",
     "These files were already changed before the run began, so other work is in them too:"),
    (r"Bekijk ze, en leg vast met --force als ze er helemaal bij horen\.",
     "Look at them; if they belong to this ticket entirely, tick the box for those files on the ticket page and commit again."),
    (r"Er staan al andere bestanden klaar om vast te leggen \(staged\):", "Other files are already staged for a commit:"),
    (r"Leg die eerst zelf vast of haal ze uit de index\.", "Commit those yourself first or take them out of the index."),
    (r"git add mislukt: ", "git add failed: "), (r"git commit mislukt:", "git commit failed:"),
)


def commit_words(text: str) -> str:
    for old, new in COMMIT + ERRORS:
        text = re.sub(old, new, text, flags=re.S)
    return text
# Het logboek van een sessie (ui.chat_item en verwanten): de vaste woorden, niet wat de sessie zelf schreef.
ANSWER_WORDS = {"klaar": "done", "geblokkeerd": "blocked", "vraag aan jou": "question for you", "afgebroken": "stopped",
                "vraagt toestemming": "asks permission", "verkenning": "briefing", "conceptplan": "draft plan"}
OWNER_WORDS = {"antwoord": "answer", "besluit over beschermde bestanden": "decision on protected files",
               "reactie": "reply", "bericht": "message"}
LOG = (
    (r"<small>Antwoord van de sessie(?:: (<b class=\"[^\"]*\">)([^<]+)(</b>))?</small>",
     lambda m: "<small>Session answer" + (f": {m.group(1)}{ANSWER_WORDS.get(m.group(2), m.group(2))}{m.group(3)}"
                                          if m.group(1) else "") + "</small>"),
    (r"<small>Reden</small>", "<small>Reason</small>"),
    (r"<small>Vraagt toestemming voor</small>", "<small>Asks permission for</small>"), (r"<small>Waarom: ", "<small>Why: "),
    (r'(<span class="gevolg">⎿ )loopt\.\.\.(</span>)', r"\1running...\2"),
    (r'(<span class="gevolg">⎿ )geen uitvoer bewaard(</span>)', r"\1no output kept\2"),
    (r'(<span class="gevolg">⎿ )geen uitvoer(</span>)', r"\1no output\2"),
    (r"\(\+(\d+) regels\)</span>", r"(+\1 lines)</span>"),
    (r'<b>Poort</b> <span class="busy">draait</span>', '<b>Gate</b> <span class="busy">running</span>'),
    (r" · stap (\d+) van (\d+): ", r" · step \1 of \2: "), (r" · rondt af · ", " · finishing · "),
    (r'<b class="bad">Poort afgebroken</b> · de run stopte terwijl de poort draaide',
     '<b class="bad">Gate interrupted</b> · the run stopped while the gate was running'),
    (r'(<b class="ok">)Poort geslaagd(</b>)', r"\1Gate passed\2"),
    (r'(<b class="bad">)Poort gezakt(</b>)(?: op )?', lambda m: f"{m.group(1)}Gate failed{m.group(2)}"
     + (" at " if m.group(0).endswith(" op ") else "")),
    (r"beschermde bestanden", "protected files"), (r"</b> · ongewijzigd", "</b> · unchanged"),
    (r"<b>geheimen</b> · geen gevonden", "<b>secrets</b> · none found"),
    (r"<b>geheimen</b> · worden gezocht", "<b>secrets</b> · being checked"),
    (r"<b>geheimen</b> · gevonden", "<b>secrets</b> · found"), (r" · geheimen · ", " · secrets · "),
    (r"(Gate failed</b> at )geheimen", r"\1secrets"),
    (r"</b> · worden gecontroleerd", "</b> · being checked"), (r"</b> · gewijzigd", "</b> · changed"),
    # de stand van een stap van de poort
    (r"</b> · gezakt \(bekend\)", "</b> · failed (known failure, does not count)"),
    (r"</b> · geslaagd", "</b> · passed"), (r"</b> · gezakt", "</b> · failed"),
    (r"</b> · niet gedraaid", "</b> · not run"), (r"</b> · overgeslagen", "</b> · skipped"),
    (r"</b> · afgebroken", "</b> · interrupted"), (r"</b> · wacht(?= ·|<)", "</b> · waiting"),
    (r"</b> · bezig(?= ·|<)", "</b> · running"),
    (r"(\d+) van (\d+) klaar", r"\1 of \2 done"), (r"(\d+) gezakt</span>", r"\1 failed</span>"),
    (r" · nu: <b>", " · now: <b>"), (r'title="geslaagd bij herhaling"', 'title="passed on a retry"'),
    (r'title="wordt herhaald"', 'title="being repeated"'),
    (r'(<div class="g-start">)Nieuwe sessie', r"\1New session"),
    (r'(<div class="g-start">)De sessie gaat verder', r"\1The session continues"),
    (r'(<div class="g-start">)Sessie', r"\1Session"),
    (r"<small>Jij · ([^<·]+?)( · wacht tot de sessie het leest| · niet afgeleverd: de sessie was al klaar)?</small>",
     lambda m: "<small>You · " + OWNER_WORDS.get(m.group(1), m.group(1))
     + {" · wacht tot de sessie het leest": " · waits until the session reads it",
        " · niet afgeleverd: de sessie was al klaar": " · not delivered: the session was already done"}.get(m.group(2), "")
     + "</small>"),
    (r'(<div class="muted">)Denkt na(</div>)', r"\1Thinking\2"),
    (r'(<div class="g-meta">\d+) beurten', r"\1 turns"),
    (r"<b>Poort geslaagd</b>", "<b>Gate passed</b>"), (r"<b>Poort gezakt</b>", "<b>Gate failed</b>"),
    (r"<b>Notities verwerkt</b>", "<b>Notes processed</b>"), (r"<b>Sessie afgebroken</b>", "<b>Session stopped</b>"),
    (r"<b>Deze sessie is gestopt zonder eindantwoord</b>", "<b>This session stopped without a final answer</b>"),
    (r"Deze sessie is gestart voordat het gesprek werd meegeschreven: alleen haar eindantwoord is bewaard\.",
     "This session started before conversations were recorded: only its final answer is kept."),
    (r" Ze loopt nog\. Wat ze doet is hier niet te zien, en berichten kan ze niet ontvangen\.",
     " It is still running. What it does is not shown here, and it cannot receive messages."),
    (r"De harness is bezig: de poort draait, of de volgende sessie wordt klaargezet\.\.\.",
     "The harness is busy: the gate is running, or the next session is being prepared..."),
    (r"De sessie is bezig\.\.\.", "The session is working..."),
    (r"<h3>Wat de planner begrijpt</h3>", "<h3>What the planner understands</h3>"),
    (r"<h3>Wat hij vond</h3>", "<h3>What it found</h3>"), (r"<h3>Voorgestelde richting</h3>", "<h3>Proposed direction</h3>"),
    (r"<h3>Wat nog zou helpen</h3>", "<h3>What would still help</h3>"), (r"<h3>Vragen aan jou</h3>", "<h3>Questions for you</h3>"),
)
# De uitleg onder het typvak van een sessie (ui.chat_mode): het begin van de zin -> Engels.
EXPLAIN = (
    ("Nog geen sessie.", "No session yet. Run the ticket; then you see here what the session does and can send it a message."),
    ("Dit is een eerdere run", "This is an earlier run; typing is only possible in the last one."),
    ("De planner leest onderweg geen berichten.", "The planner reads no messages on the way. When it comes back with "
     "its briefing or plan, you reply here or on the page of the epic."),
    ("De sessie leest je bericht na de stap", "The session reads your message after the step it is on now. Enter "
     "sends, Shift+Enter is a new line."),
    ("Deze run kan geen berichten ontvangen", "This run cannot receive messages: it started before that was possible, "
     "or it is an intake. The next run can."),
    ("De planner wacht op je reactie", "The planner waits for your reply; what you type here goes to it. Adding "
     "documents, having the plan written or approving it is done on the page of the epic."),
    ("De sessie wacht op je antwoord", "The session waits for your answer and then continues in the same conversation."),
    ("De planner is klaar", "The planner is done; no session is running now."),
    ("De sessie wacht op je toestemming", "The session waits for your permission for a protected file. Choose Allow and "
     "continue, or Deny, at the top of the ticket page."),
    ("Er loopt nu geen sessie.", "No session is running now. If something is wrong, change the ticket and run it again."),
)


def tr(text: str) -> str:
    """Een zin of een stuk pagina van de harness in het Engels, voor zover het een vaste zin is (REASONS)."""
    for old, new in REASONS:
        text = re.sub(old, new, text, flags=re.S)
    return text


def log_words(text: str) -> str:
    for old, new in LOG:
        text = re.sub(old, new, text)
    return tr(text)


def session_data(data: dict) -> dict:
    """Wat ui.chat_data teruggeeft voor het vak van de sessie, met de vaste woorden in het Engels."""
    explain = str(data.get("uitleg") or "")
    late = re.match(r"(\d+) bericht(?:en)? kwam te laat: de sessie was al klaar\. ", explain)
    rest = explain[late.end():] if late else explain
    said = next((new for old, new in EXPLAIN if rest.startswith(old)), rest)
    if late:
        said = f"{late.group(1)} message(s) came too late: the session was already done. " + said
    stand = str(data.get("stand") or "")
    stand = re.sub(r">([^<>]+)<", lambda m: ">" + STATE.get(m.group(1), (RUN_STATE.get(m.group(1), m.group(1)),))[0] + "<",
                   stand) if "<" in stand else STATE.get(stand, (RUN_STATE.get(stand, stand),))[0]
    stand = stand.replace("wacht op de gebruikslimiet tot ", "waits for the usage limit until ")
    return {**data, "nieuw": [log_words(x) for x in data.get("nieuw") or []], "staart": log_words(data.get("staart") or ""),
            "uitleg": said, "stand": stand}


# --- het kader ---------------------------------------------------------------------------------------------------

def shell(ctx: dict, title: str, main: str, refresh: bool = False, side: str = "", full: bool = False) -> str:
    """De pagina: links het menu, bovenaan wat er loopt, daaronder de inhoud. 'side': het gesprek naast de inhoud."""
    project, section = ctx.get("project", ""), SECTIONS.get(ctx.get("path", ""), "")
    views, _ = all_views()
    procs, _ = ui.processes()
    count = len(needs(views, procs))
    badge = f'<span class="cnt">{count}</span>' if count else ""
    names = ui.projects()
    # Zonder project is er een eerste regel nodig: een lijst met één keuze meldt het kiezen daarvan niet.
    options = ("".join(f'<option{" selected" if n == project else ""}>{esc(n)}</option>' for n in names)
               or '<option value="" selected disabled>No project yet</option>') \
        + '<option value="+">+ Add a project</option>'
    q = quote(project)

    def item(key: str, label: str, url: str, extra: str = "") -> str:
        return f'<a href="{esc(url)}"{" class=on" if key == section else ""}>{label}{extra}</a>'

    side_nav = (f'<nav class="side" aria-label="Main"><select data-project aria-label="Project">{options}</select>'
                + item("needs", "Needs you", "/", f'<span data-live="count">{badge}</span>')
                + item("work", "Work", f"/work?project={q}")
                + item("knowledge", "Knowledge", f"/onderzoek?project={q}")
                + item("blueprint", "Blueprint", f"/opzet?project={q}")
                + item("evals", "Evals", f"/evals?project={q}")
                + item("settings", "Settings", f"/instellingen?project={q}")
                + '<div class="fill"></div>' + item("ask", "Ask", "/vraag")
                + '<button id="modus" type="button">Dark mode</button></nav>')
    running = (f'<a href="/#running">{pill(f"{len(procs)} running", "run")}</a>' if procs else "")
    nonstop = nonstop_button(project, ctx.get("here") or "/") if project in names else ""
    top = (f'<div class="top"><select data-project aria-label="Project">{options}</select>'
           f'<span class="num crumb">{esc(project)}</span>'
           + (f"<small>{esc(tr(ui.lan_state()))}</small>" if ui.LAN else "")
           + f'<span data-live="top">{limit_pills()} {running} {nonstop}</span></div>')
    body = (f'<div class="twee{" vol" if full else ""}"><main>{main}</main>{side}</div><script>{CHAT}</script>'
            if side else f"<main>{main}</main>")
    heading = "" if main.startswith('<div class="head') else f"<h1>{esc(title)}</h1>"
    bar = ('<nav class="tabbar" aria-label="Main">'
           + item("needs", "Needs you", "/", f' <span data-live="count2">{badge}</span>')
           + item("work", "Work", f"/work?project={q}") + item("ask", "Ask", "/vraag")
           + item("more", "More", "/more") + "</nav>")
    return ('<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            f"<title>{esc(title)} - harness</title><script>{MODE}</script><style>{CSS}</style><body>"
            f'<div class="app">{side_nav}<div class="main">{top}'
            f'<div class="content{" wide" if side and not full else ""}">{heading}{body}'
            + ('<footer id="stand">Refreshes every 5 seconds.</footer>' if refresh else "")
            + f"</div></div></div>{bar}"
              '<aside id="ask" hidden aria-label="Ask"><div class="ask-top"><span class="ask-title">Ask</span>'
              '<a class="ask-full" href="/vraag">Open as page</a>'
              '<button type="button" class="ask-close" aria-label="Close">Close</button></div>'
              '<div class="ask-body"></div></aside>'
            + f"<script>{FRAME}</script>"
            + (f"<script>{REFRESH}</script>" if refresh else "") + "</html>")


def pick_project(query: dict, form: dict, headers) -> str:
    """Het project van deze pagina: uit het adres of het formulier, anders het laatst gekozen (cookie), anders het
    eerste."""
    names = ui.projects()
    for value in (query.get("project"), form.get("project")):
        if value in names:
            return value
    for part in (headers.get("Cookie") or "").split(";"):
        name, _, value = part.strip().partition("=")
        if name == COOKIE and value in names:
            return value
    return names[0] if names else ""


class Handler(ui.Handler):
    ctx: dict = {}

    def page(self, title: str, main: str, status: int = 200, refresh: bool = False, location: str = "",
             side: str = "", full: bool = False) -> None:
        if status == 303 and self.ctx.get("back"):     # een knop in een regel: terug naar de pagina waar hij stond
            location = self.ctx["back"]
        if self.ctx.get("old") or not self.ctx:        # de inhoud komt van ui.py: de vaste tekst naar het Engels
            title, main, side = title_of(title), translate(main), swap(side, PANEL_WORDS)
        data = shell(self.ctx, title, main, refresh, side, full).encode("utf-8")
        self.send_response(status)
        if location:
            self.send_header("Location", location)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def route(self, path: str, query: dict, form: dict, post: bool) -> None:
        project = pick_project(query, form, self.headers)
        local = re.compile(r"/(?![/\\])[^\r\n]*")       # een adres op deze pagina zelf, geen andere website
        here = self.path if not post and local.fullmatch(self.path or "") else "/"
        back = form.get("back", "") if post else ""
        self.ctx = {"path": path, "project": project, "here": here, "back": back if local.fullmatch(back) else ""}
        if post:                                       # na een knop klopt de bewaarde stand niet meer
            _views["at"] = _needs["at"] = 0.0
        if post and path == "/commit":
            # De uitvoer van de harness zelf (Nederlands), met de weg terug naar waar de knop stond.
            text, where = ui.do_commit(form)
            links = " · ".join(f'<a href="{esc(url)}">{label}</a>' for label, url in (
                ("Back", self.ctx["back"]), ("Open the ticket", where)) if url)
            return self.page("Commit", f'<pre class="wrap">{esc(commit_words(text))}</pre><p>{links}</p>')
        if post and path == "/klaar-alle":             # de concepten van een stadium die alleen goedkeuring missen
            error = approve_stage(form)
            if error:
                return self.page("Not approved", f'<p class="bad">{esc(error)}</p>', 400)
            return self.page("Approved", "", 303, location=self.ctx["back"] or "/")
        if post and path == "/limiet":                 # een verse stand van de gebruikslimiet, op de achtergrond
            limit_refresh()
            return self.page("Plan limits", "", 303, location=self.ctx["back"] or "/#limits")
        if not post and path == "/":
            return self.page("Needs you", page_needs(query.get("project", ""), here), refresh=True)
        if not post and path == "/ticket":
            ticket = ui.find_ticket(query.get("project", ""), query.get("naam", ""))
            if ticket:
                side = swap(ui.chat_panel(ui.chat_target({"project": project, "naam": query["naam"]})), PANEL_WORDS)
                main = page_ticket(project, ticket, query.get("tab", ""), here, query.get("bijlagen") == "mislukt")
                return self.page(f"{ticket['id']}: {ticket['meta'].get('titel', '')}", main, refresh=True, side=side)
        if not post and path == "/epic" and query.get("project") in ui.projects() \
                and re.fullmatch(r"E-\d+", query.get("id", "")):
            main = page_epic(project, query["id"], query.get("tab", ""), here)
            if main is not None:
                return self.page(f"Epic {query['id']}", main, refresh=True)
        if not post and path == "/vraag":
            title, main, refresh = page_ask(query)
            return self.page(title, main, refresh=refresh)
        if post and path == "/vraag":
            error, where = do_ask(form)
            if error:
                link = f'<p><a href="{esc(where)}">Back to the conversation</a></p>' if where else ""
                return self.page("Ask", f'<p class="bad">{esc(error)}</p>{link}', 400)
            return self.page("Started", "", 303, location=where)
        if not post and path == "/evals":
            if not project:
                return self.page("Evals and costs", page_no_project())
            if query.get("project") not in ui.projects():
                return self.page("Evals", "", 303, location=f"/evals?project={quote(project)}")
            return self.page(f"Evals and costs · {project}", page_evals(project))
        if not post and path == "/instellingen" and query.get("project") in ui.projects():
            # De schakelaar van doorwerken (met de keuze of sessies vragen mogen stellen) hoort bij de instellingen.
            switch = ui.nonstop_html(project, ui.processes()[0]).replace(
                ui.hidden(project=project), ui.hidden(project=project, back=here), 1)
            main = ('<div class="sec"><span class="lab">Nonstop</span>' + translate(switch) + "</div>"
                    + translate(ui.page_settings(project, saved=query.get("ok") == "1")))
            return self.page(f"Settings · {project}", main)
        if not post and path == "/gesprek/stand":
            data = ui.chat_data(query)
            if data is not None:
                return self.json(session_data(data))
        if not post and path == "/overview":            # de oude overzichtspagina: alles daarvan staat nu elders
            return self.page("Needs you", "", 303, location="/")
        if not post and path == "/work":
            if query.get("project") in ui.projects():
                return self.page("Work", page_work(project, query.get("show", "")), refresh=True)
            if project:
                return self.page("Work", "", 303, location=work_url(project))
            return self.page("Work", page_no_project())
        if not post and path == "/more":
            return self.page("More", page_more(project))
        self.ctx["old"] = True
        return super().route(path, query, form, post)


# --- doorwerken en starten -----------------------------------------------------------------------------------------

def blocking_page(lines: list[str], me: int, windows: bool) -> bool:
    """Staat er in de proceslijst een andere pagina die bij doorwerken zelf het volgende ticket start? Een oude
    pagina (ui --old) doet dat altijd; van de nieuwe pagina's alleen die met het laagste procesnummer, zodat er
    steeds precies één start. Een starter (py.exe) en het proces dat hij start hebben dezelfde opdracht: alleen het
    gestarte proces telt."""
    rows = []
    for line in lines:
        parts = line.strip().split("|", 3) if windows else line.split(None, 2)
        if len(parts) >= 3 and parts[0].isdigit() and re.search(r"harness\.py[\"']?\s+ui\b", parts[-1]):
            rows.append((int(parts[0]), int(parts[1]) if parts[1].isdigit() else 0, parts[-1]))
    starters = {ppid for _, ppid, _ in rows}
    pages = [(pid, text) for pid, _, text in rows if pid not in starters]
    return any(pid != me and ("--old" in text or pid < me) for pid, text in pages)


def old_page_running() -> bool:
    """Moet deze pagina het starten bij doorwerken aan een andere pagina laten (blocking_page)? Is de proceslijst
    niet te lezen, dan telt dat als ja: liever niets starten dan een ticket twee keer."""
    windows = sys.platform == "win32"
    cmd = (["powershell", "-NoProfile", "-NonInteractive", "-Command", ui.PS_LIST] if windows
           else ["ps", "-eo", "pid=,ppid=,args="])
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired):
        return True
    if proc.returncode != 0:
        return True
    return blocking_page((proc.stdout or "").splitlines(), os.getpid(), windows)


def keep_working() -> None:
    """Zoals ui.keep_working, maar alleen als geen andere pagina het al doet (blocking_page)."""
    while True:
        time.sleep(ui.WATCH_S)
        try:
            wanted = [p for p in ui.projects() if work.nonstop(p)["aan"]]
            if not wanted or old_page_running():
                continue
            for project in wanted:
                with ui.LOCK:
                    ui.kick(project)
        except Exception:                                  # de draad moet blijven lopen, ook na een fout
            print("Doorwerken: fout bij het starten van het volgende ticket\n" + traceback.format_exc(), flush=True)


def serve(port: int, costs, lan: str = "") -> int:
    # ui.serve zoekt de afhandeling en de draad van doorwerken op bij het starten; hier krijgen ze de nieuwe.
    ui.Handler = Handler
    ui.keep_working = keep_working
    ui.PICK_TITLE = "Choose the project folder"
    return ui.serve(port, costs, lan)
