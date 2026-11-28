"""Harness voor codeeragents: tickets, poort en meting.

  python harness/harness.py new      --project demo T-001 "Korte titel"
  python harness/harness.py intake   --project demo tickets/demo/T-001.md
  python harness/harness.py intake   --project demo --pending      (elk ticket dat op zijn intake wacht)
  python harness/harness.py run      --project demo tickets/demo/T-001.md
  python harness/harness.py gate     --project demo
  python harness/harness.py selftest --project demo
  python harness/harness.py eval     --project demo --variants basis,zuinig --repeats 3
  python harness/harness.py report   --project demo
  python harness/harness.py costs    --project demo
  python harness/harness.py ui       [--port 8765] [--lan [view|control]]

  python harness/harness.py plan     --project demo "Wat er gebouwd moet worden"   (epic met taken laten opstellen)
  python harness/harness.py answer   --project demo tickets/demo/T-001.md          (vragen van een sessie beantwoorden)
  python harness/harness.py allow    --project demo tickets/demo/T-001.md          (beschermd bestand toestaan, sessie gaat verder)
  python harness/harness.py allow    --project demo tickets/demo/T-001.md --deny   (weigeren; --only pad om één bestand toe te staan)
  python harness/harness.py say      --project demo tickets/demo/T-001.md "tekst"  (bericht aan de lopende sessie)
  python harness/harness.py plan     --project demo --epic E-001                   (het volgende stadium uitwerken)
  python harness/harness.py approve  --project demo E-001 2                        (stadium 2 goedkeuren na je test)
  python harness/harness.py order    --project demo [--epic E-001]                 (volgorde en wat tegelijk kan)
  python harness/harness.py nonstop  --project demo --on | --off                   (doorwerken: ticket na ticket, alle epics)
  python harness/harness.py commits  --project demo                                (welke commit bij welk ticket)
  python harness/harness.py commit   --project demo tickets/demo/T-001.md          (een geslaagd ticket vastleggen)
  python harness/harness.py diff     --project demo tickets/demo/T-001.md [--patch] (wat een ticket wijzigde)

  python harness/harness.py research --project demo "Wat het project is"           (tags laten voorstellen: een gesprek)
  python harness/harness.py research --project demo --answer "..." [--doc PAD]     (reageren op de verkenning)
  python harness/harness.py research --project demo --accept [--only 1,3]          (akkoord op de tags: het onderzoek start)
  python harness/harness.py research --project demo                                (welke dossiers er zijn, wat er wacht)
  python harness/harness.py plan     --project demo "..." --research               (de planner stelt onderzoek voor de epic voor)
  python harness/harness.py answer   --project demo E-001 --research [--only 1,2]  (dat onderzoek laten doen)

  python harness/harness.py project  NAAM --root MAP "Wat het project is" [--doc PAD] [--research [--depth beknopt]]
                                     [--setup]
                                     (een nieuw project: het profiel, zo nodig een lege map, met --research meteen
                                     het gesprek over de tags, en met --setup daarna de opzet)
  python harness/harness.py setup    --project demo ["aanwijzing"] [--doc PAD]     (de opzet: CLAUDE.md, poort, profiel en
                                     epics laten voorstellen; een gesprek)
  python harness/harness.py setup    --project demo --answer "..." | --accept | --stop   (reageren, goedkeuren: de
                                     harness schrijft wat er nog niet is, of stoppen; zonder optie: de stand)
  python harness/harness.py setup    --project demo --next-phase ["aanwijzing"]   (de epics van de volgende fase van de
                                     blauwdruk laten voorstellen; een gesprek)

  python harness/harness.py ask      "vraag"                                       (vraag over de harness zelf)
  python harness/harness.py ask      --project demo [--epic E-001] "vraag"         (vraag over een project of een epic)
  python harness/harness.py ask      --project demo --gesprek ID "vraag"           (vervolgvraag in hetzelfde gesprek)
  python harness/harness.py ask      --project demo --gesprek ID --ticket P-1      (een voorgesteld ticket aanmaken)
  python harness/harness.py ask      [--project demo [--epic E-001]]               (de gesprekken op dat niveau)

  run --model fable         een ander model voor dit ticket (of 'model: fable' in de kop van het ticket)
  run --next / --no-next     na een geslaagd ticket het volgende oppakken (standaard: auto_next uit het profiel)
  run --commit / --no-commit de harness legt na een geslaagde poort zelf vast (standaard: auto_commit)
  run --full                 de volledige poort, ook waar een selectie zou volstaan
  plan --model fable         een ander model voor de planner

  Met "run_workspace": "worktree" in het profiel werkt elk ticket in een eigen werkmap en tak, en mogen er
  'max_parallel' tegelijk lopen. Vastleggen is dan samenvoegen: het werk komt als één commit op de tak van de
  projectmap (na een geslaagde poort vanzelf, of met commit).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
for stream in (sys.stdout, sys.stderr):
    # line_buffering: een opdracht die vanaf de pagina start, schrijft naar een logbestand. Zonder dit houdt
    # Python de uitvoer vast tot het proces stopt en blijft dat bestand (en "Laatste uitvoer") al die tijd leeg.
    stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)

import ask  # noqa: E402
import bootstrap  # noqa: E402
import chat  # noqa: E402
import evals  # noqa: E402
import issues  # noqa: E402
import notes  # noqa: E402
import planner  # noqa: E402
import project  # noqa: E402
import research  # noqa: E402
import run  # noqa: E402
import survey  # noqa: E402
import work  # noqa: E402
from common import HOME, RUNS, listval, load_profile, read_ledger, stamp  # noqa: E402
from gate import forget_known, known as known_marks, mark_known, readable, run_gate, solved  # noqa: E402


def cmd_gate_known(args, profile) -> int:
    """De bekende fouten van de poort: een stap merken, een markering weghalen, of tonen wat er staat."""
    name, steps = profile["name"], [s["name"] for s in profile["gate"]]
    wrong = [s for s in args.known if s not in steps]
    if wrong:
        print(f"De poort van {name} heeft geen stap {', '.join(wrong)} (wel: {', '.join(steps) or 'geen'}). Er is "
              "niets gewijzigd.")
        return 2
    if args.known:
        mark_known(name, {s: None for s in args.known})
    gone = forget_known(name, args.forget, "door de eigenaar")
    missing = [s for s in args.forget if s not in gone]
    if missing:
        print("Geen bekende fout, dus niets weg te halen: " + ", ".join(missing))
    marks = known_marks(name)
    if marks:
        print(f"Bekende fouten van de poort van {name} (tickets slagen zolang deze stappen zakken; de markering "
              "verdwijnt zodra de stap slaagt):")
        for step, info in marks.items():
            print(f"  {step}: sinds {info.get('sinds', '')}"
                  + ("" if step in steps else " (deze stap staat niet meer in de poort)"))
    else:
        print(f"De poort van {name} heeft geen bekende fouten: elke stap telt mee.")
    for item in solved(name)[-5:]:
        print(f"  eerder: {item.get('naam')} van {item.get('sinds')} tot {item.get('opgelost')} ({item.get('door')})")
    return 0


def cmd_gate(args, profile) -> int:
    """De poort los draaien. Binnen een ticketsessie worden de beschermde bestanden meegecontroleerd, en geldt
    dezelfde selectie op de gewijzigde bestanden als in de poort na de sessie. Los gestart: altijd volledig."""
    run_dir = os.environ.get("HARNESS_RUN_DIR")
    if args.known or args.forget or args.marks:
        if run_dir:
            print("Binnen een ticketsessie zijn de bekende fouten van de poort niet te wijzigen.")
            return 2
        return cmd_gate_known(args, profile)
    workdir = Path(args.workdir or os.environ.get("HARNESS_WORKDIR") or profile["root"]).resolve()
    snap = allow = scope = changed = None
    if run_dir and (Path(run_dir) / "snapshot.json").exists():
        snap = json.loads((Path(run_dir) / "snapshot.json").read_text(encoding="utf-8"))
        allow = json.loads((Path(run_dir) / "allow.json").read_text(encoding="utf-8"))
        # In de projectmap, of in de eigen werkmap van de run (run_workspace worktree).
        own = work.run_workdir(Path(run_dir))
        home = Path(own["path"]).resolve() if own else Path(profile["root"]).resolve()
        if (Path(run_dir) / "scope.json").exists() and workdir == home:
            scope = json.loads((Path(run_dir) / "scope.json").read_text(encoding="utf-8"))
            changed = work.changed_now(workdir, Path(run_dir))
    outdir = Path(run_dir) / "agent_gate" if run_dir else RUNS / profile["name"] / "_gate" / stamp()
    # Los gestart in de projectmap zelf beslist deze poort over het project: een bekende fout die nu slaagt, is weg.
    result = run_gate(profile, workdir, outdir, snap, allow, prefix=stamp(), scope=scope, changed=changed,
                      permit=os.environ.get("HARNESS_PERMIT") == "1",
                      clear=not run_dir and workdir == Path(profile["root"]).resolve())
    # Binnen een ticketsessie: het log van een gezakte stap staat in de logmap, waar de sessie niet mag lezen. Ze
    # krijgt het pad van een kopie in de leesmap van haar run (HARNESS_READ_DIR, zie run.read_dir).
    reads = os.environ.get("HARNESS_READ_DIR") if run_dir else None
    print(readable(result, Path(reads)) if reads else result["summary"])
    return 0 if result["ok"] else 1


def cmd_new(args, profile) -> int:
    target = HOME / "tickets" / profile["name"] / f"{args.id}.md"
    if target.exists():
        print(f"Bestaat al: {target}")
        return 1
    target.parent.mkdir(parents=True, exist_ok=True)
    text = (HOME / "tickets" / "TEMPLATE.md").read_text(encoding="utf-8")
    target.write_text(text.replace("T-000", args.id).replace("Korte titel", args.title), encoding="utf-8")
    print(f"Nieuw ticket: {target}")
    print("Vul het doel en de acceptatie in en start dan de intake (verplicht voordat het ticket mag lopen):\n"
          f"  python harness/harness.py intake --project {profile['name']} {target.relative_to(HOME).as_posix()}")
    return 0


def cmd_costs(args, profile) -> int:
    rows = [r for r in read_ledger("tickets.csv") if r["project"] == profile["name"]]
    if not rows:
        print("Nog geen ticketruns.")
        return 0
    print(f"{'ticket':<16}{'sessies':>8}{'uitkomst':>11}{'$':>9}{'beurten':>9}{'cache gelezen':>15}{'uitvoer':>10}")
    for ticket in dict.fromkeys(r["ticket"] for r in rows):
        mine = [r for r in rows if r["ticket"] == ticket]
        work = [r for r in mine if r["agent_status"] != "intake"]
        last = work[-1] if work else mine[-1]
        outcome = "geslaagd" if last["gate"] == "ok" else (last["agent_status"] if last["gate"] == "" else "gezakt")

        def total(col):
            return sum(float(r[col] or 0) for r in mine)

        sessions = len([r for r in mine if r["agent_status"] != "samenvoegen"])   # die regel is de poort na samenvoegen
        print(f"{ticket:<16}{sessions:>8}{outcome:>11}{total('cost_usd'):>9.3f}{total('turns'):>9.0f}"
              f"{total('cache_read'):>15.0f}{total('output'):>10.0f}")
    return 0


def read_answer(args, questions: list[str]) -> str:
    """Het antwoord van de eigenaar: uit --text, uit --file, of anders gevraagd in de terminal."""
    if args.text:
        return args.text
    if args.file:
        return Path(args.file).read_text(encoding="utf-8")
    print("De vragen:")
    for i, q in enumerate(questions, start=1):
        print(f"{i}. {q}")
    print("\nTyp je antwoord (meerdere regels mag); sluit af met een regel met alleen een punt.")
    lines = []
    while True:
        try:
            line = input()
        except EOFError:
            break
        if line.strip() == ".":
            break
        lines.append(line)
    return "\n".join(lines)


def cmd_answer(args, profile) -> int:
    """Beantwoordt de vragen van een wachtende ticketrun, of reageert op de planner van een epic en laat die
    verdergaan (met --plan: schrijf nu het plan; met --accept: keur het conceptplan goed)."""
    target = args.target
    is_epic = bool(re.fullmatch(r"E-\d+", target))
    ident = target if is_epic else run.parse_ticket(target)["id"]
    if not is_epic and (args.plan or args.accept or args.doc or args.research or args.only):
        print("--plan, --accept, --doc en --research horen bij het plan van een epic (E-001), niet bij een ticket.")
        return 2
    if args.only and not args.research:
        print("--only hoort bij --research.")
        return 2
    found = work.waiting(profile["name"], ident)
    if not found:
        print(f"{ident} wacht niet op een antwoord."
              + (" Het wacht wel op toestemming voor een beschermd bestand: gebruik allow (of allow --deny)."
                 if not is_epic and work.waiting_permission(profile["name"], ident) else ""))
        return 2
    if is_epic and args.accept:
        return planner.accept(profile, ident)
    if is_epic and args.research:
        # De onderwerpen die de planner voorstelde laten onderzoeken; daarna gaat de planner ermee verder.
        only = [int(n) for n in re.findall(r"\d+", args.only or "")]
        if args.only and not only:
            print("--only verwacht de nummers van de onderwerpen, bijvoorbeeld --only 1,2.")
            return 2
        return research.epic(profile, ident, only)
    if is_epic and (args.plan or args.doc) and not (args.text or args.file):
        return planner.plan(profile, answers="", epic_id=ident, action="plan" if args.plan else "reply",
                            docs=args.doc)
    text = read_answer(args, found[1].get("questions", []))
    if not text.strip():
        print("Leeg antwoord; er is niets verstuurd.")
        return 2
    if is_epic:
        return planner.plan(profile, answers=text, epic_id=ident, action="plan" if args.plan else "reply",
                            docs=args.doc)
    return run.follow_up(profile, run.parse_ticket(target), run.run_ticket(profile, target, answers=text))


def cmd_allow(args, profile) -> int:
    """Het besluit van de eigenaar over een beschermd bestand dat de sessie wil wijzigen. Staat het toe: de paden
    komen in 'mag_wijzigen' van het ticket en dezelfde sessie gaat verder. Met --deny (of een leeg --only): de sessie
    gaat verder met de mededeling dat het niet mag."""
    ticket = run.parse_ticket(args.ticket)
    found = work.waiting_permission(profile["name"], ticket["id"])
    if not found:
        print(f"{ticket['id']} wacht niet op toestemming voor een beschermd bestand.")
        return 2
    asked = [p["file"] for p in found[1]["permissions"]]
    if args.deny:
        allowed = []
    elif args.only:
        allowed = []
        for item in args.only:
            hits = [f for f in asked if work.norm_path(item).lower() in (f.lower(), f.lower().rsplit("/", 1)[-1])
                    or f.lower().endswith("/" + work.norm_path(item).lower())]
            if not hits:
                print(f"'{item}' hoort niet bij wat de sessie vroeg: {', '.join(asked)}.")
                return 2
            allowed += hits
    else:
        allowed = asked
    text = Path(args.file).read_text(encoding="utf-8") if args.file else (args.text or "")
    decision = {"allow": list(dict.fromkeys(allowed)), "text": text}
    return run.follow_up(profile, ticket, run.run_ticket(profile, args.ticket, decision=decision))


def states_of(profile) -> tuple[list[dict], dict, dict]:
    return work.all_states(profile)


def cmd_order(args, profile) -> int:
    items, states, _ = states_of(profile)
    known = work.epics(profile["name"])
    for epic in known:
        mine = [t for t in items if t["epic"] == epic["id"]]
        text = work.stages_text(epic, mine, states) if not args.epic or args.epic == epic["id"] else ""
        if text:
            print(f"{epic['id']}: {epic['meta'].get('titel', '')}\n{text}\n")
    only = [t["id"] for t in items if t["epic"] == args.epic] if args.epic else None
    print(work.schedule_text(profile, items, states, only, known))
    return 0


def cmd_say(args, profile) -> int:
    """Een bericht van de eigenaar aan de sessie van een ticket dat nu wordt uitgevoerd."""
    ticket = run.parse_ticket(args.ticket)
    name, tid = profile["name"], ticket["id"]
    held, dirs = work.lock_of(name, tid), work.run_dirs(name, tid)
    if not (held and dirs):
        print(f"Er loopt nu geen run van {tid}; een bericht kan alleen naar een lopende sessie."
              + (" Deze run wacht op je antwoord: gebruik answer." if work.waiting(name, tid) else
                 " Deze run wacht op je toestemming voor een beschermd bestand: gebruik allow."
                 if work.waiting_permission(name, tid) else ""))
        return 1
    if not chat.has_stream(dirs[-1]):
        print("Deze run is gestart voordat berichten konden; bij de volgende run kan het.")
        return 1
    text = Path(args.file).read_text(encoding="utf-8") if args.file else (args.text or "")
    if not text.strip():
        print("Geef het bericht mee, of --file met het bericht.")
        return 2
    chat.post_message(dirs[-1], text)
    print("Het bericht staat klaar. De sessie leest het na de stap waar ze nu mee bezig is.")
    return 0


def cmd_nonstop(args, profile) -> int:
    """Doorwerken voor het hele project aan- of uitzetten, of de stand tonen."""
    name = profile["name"]
    if args.on:
        work.set_nonstop(name, True, ask=args.ask)
    elif args.off:
        work.set_nonstop(name, False)
    mode = work.nonstop(name)
    if mode["aan"]:
        print(f"Doorwerken staat aan sinds {mode['sinds']}: ticket na ticket, over alle epics, tot er niets meer aan "
              "de beurt is of je het uitzet. Sessies " + ("mogen vragen stellen." if mode["vragen"] else
                                                          "stellen geen vragen (auto-modus)."))
        if mode["laatste"]:
            print(f"Laatst gestart: {mode['laatste']}.")
        if mode["wacht"]:
            print(f"Nu start er niets: {mode['wacht']}.")
        if args.on:
            nxt, why = work.next_ticket(profile, None, everywhere=True)
            print(f"Als eerste aan de beurt: {nxt['id']} {nxt['meta'].get('titel', '')}." if nxt else
                  f"Nu is er niets aan de beurt: {why}.")
            print("De overzichtspagina (ui) start het volgende ticket zodra het project stil ligt, binnen een halve "
                  "minuut. Zonder pagina: start zelf een ticket met run; daarna gaat de keten vanzelf door.")
    else:
        print("Doorwerken staat uit." + (f" Gestopt op {mode['om']}: {mode['gestopt']}." if mode["gestopt"] else ""))
    return 0


def cmd_approve(args, profile) -> int:
    """De eigenaar keurt een stadium van een epic goed, of trekt dat in."""
    ok, text = work.approve(profile, args.epic, args.stage, args.undo)
    print(text)
    return 0 if ok else 1


def cmd_commits(args, profile) -> int:
    items, states, commits = states_of(profile)
    if not work.is_repo(profile["root"]):
        print(f"{profile['root']} is geen git-repository.")
        return 0
    print(f"{'ticket':<10}{'epic':<8}{'stand':<22}commit")
    for t in items:
        mine = commits.get(t["id"], [])
        text = "; ".join(f"{c['hash']} {c['date']} {c['subject'][:60]}" for c in mine) or "-"
        print(f"{t['id']:<10}{t['epic'] or '-':<8}{states[t['id']]:<22}{text}")
    print("\nEen commit hoort bij een ticket als het ticket-id in de tekst van de commit staat.")
    return 0


def cmd_commit(args, profile) -> int:
    ticket = run.parse_ticket(args.ticket)
    if work.unlanded(profile["name"], ticket["id"]):
        # Geslaagd in een eigen werkmap: vastleggen is het werk op de tak van de projectmap zetten.
        return run.land_waiting(profile, ticket, args.message or "")
    _, states, _ = states_of(profile)
    return work.commit_ticket(profile, ticket, states.get(ticket["id"], ""), args.message or "",
                              listval(args.files), args.force)


def cmd_diff(args, profile) -> int:
    """Wat een ticket wijzigde: uit zijn commits, of uit de diff die de laatste run bewaarde."""
    ticket = run.parse_ticket(args.ticket)
    _, states, commits = states_of(profile)
    blocks = work.ticket_changes(profile, ticket["id"], states.get(ticket["id"], ""), commits.get(ticket["id"]))
    if not blocks:
        print(f"Van {ticket['id']} zijn geen wijzigingen bekend: geen commit met dit id en geen run die ze bewaarde.")
        return 1
    for block in blocks:
        print(block["titel"] + (f"\n  ({block['opmerking']})" if block["opmerking"] else ""))
        for item in block["bestanden"]:
            print(f"  {item['file']}  +{item['added']} -{item['removed']}")
        for rel in block["namen"]:
            print(f"  {rel}  (geen diff bewaard)")
        if block["map"] and (block["map"] / "diff.patch").exists():
            print(f"  volledige diff: {block['map'] / 'diff.patch'}")
        if args.patch:
            print("\n".join(item["text"] for item in block["bestanden"]))
        print()
    return 0


def cmd_research(args, profile) -> int:
    """Onderzoek per tag: het gesprek over de tags beginnen of voortzetten, het onderzoek starten na akkoord,
    stoppen, of (zonder iets) de stand tonen."""
    chosen = [bool(args.request or args.file), bool(args.answer or args.answer_file), args.accept, args.stop]
    if sum(chosen) > 1:
        print("Kies één ding: een beschrijving (begin), --answer (reageer), --accept (start het onderzoek) of --stop.")
        return 2
    if args.stop:
        return research.stop(profile)
    if args.accept:
        only = [int(n) for n in re.findall(r"\d+", args.only or "")]
        if args.only and not only:
            print("--only verwacht de nummers van de tags, bijvoorbeeld --only 1,3.")
            return 2
        return research.accept(profile, only, dry=args.dry_run)
    if args.only:
        print("--only hoort bij --accept.")
        return 2
    if args.answer or args.answer_file:
        text = Path(args.answer_file).read_text(encoding="utf-8") if args.answer_file else args.answer
        return research.explore(profile, answers=text, docs=args.doc, dry=args.dry_run)
    if args.request or args.file:
        text = Path(args.file).read_text(encoding="utf-8") if args.file else args.request
        if not text.strip():
            print("De beschrijving is leeg.")
            return 2
        return research.explore(profile, request=text, docs=args.doc, depth=args.depth, model=args.model,
                                effort=args.effort, dry=args.dry_run, then=bootstrap.IDENT if args.then_setup else "")
    if args.then_setup:
        print("--then-setup hoort bij het begin van een onderzoek (met een beschrijving).")
        return 2
    if args.doc:
        return research.explore(profile, answers="", docs=args.doc, dry=args.dry_run)
    return research.status(profile)


def cmd_setup(args, profile) -> int:
    """De opzet: het voorstel voor CLAUDE.md, de poort, het profiel en de epics beginnen of erop reageren,
    goedkeuren (de harness schrijft), stoppen, of (zonder iets) de stand tonen."""
    chosen = [bool(args.request or args.file or args.start or args.next_phase or args.issues),
              args.answer is not None or bool(args.answer_file), args.accept, args.stop, args.try_gate]
    if sum(chosen) > 1:
        print("Kies één ding: een aanwijzing (begin), --answer (reageer), --try-gate (de poort proberen), "
              "--accept (goedkeuren) of --stop.")
        return 2
    if args.known and not args.accept:
        print("--known hoort bij --accept: het merkt stappen die bij de proef van de poort zakten.")
        return 2
    if args.stop:
        return bootstrap.stop(profile)
    if args.try_gate:
        return bootstrap.try_gate(profile)
    if args.accept:
        return bootstrap.accept(profile, known=[x for item in args.known for x in listval(item)])
    if args.answer is not None or args.answer_file:
        text = Path(args.answer_file).read_text(encoding="utf-8") if args.answer_file else args.answer
        return bootstrap.converse(profile, answers=text, docs=args.doc, dry=args.dry_run)
    if args.request or args.file or args.start or args.next_phase or args.issues:
        text = Path(args.file).read_text(encoding="utf-8") if args.file else (args.request or "")
        return bootstrap.converse(profile, request=text, docs=args.doc, model=args.model, effort=args.effort,
                                  dry=args.dry_run, phase=args.next_phase, read_issues=args.issues)
    if args.doc:
        found = bootstrap.current(profile["name"])
        if found and bootstrap.situation(found[1]) == "vraag":
            return bootstrap.converse(profile, answers="", docs=args.doc, dry=args.dry_run)
        return bootstrap.converse(profile, request="", docs=args.doc, model=args.model, effort=args.effort,
                                  dry=args.dry_run)
    return bootstrap.status(profile)


def cmd_ask(args) -> int:
    """Vragen stellen op drie niveaus: de harness (zonder --project), een project, of één epic (--epic)."""
    project, epic = args.project or "", (args.epic or "").upper()
    if epic and not project:
        print("--epic hoort bij --project.")
        return 2
    if project:
        load_profile(project)                         # stopt met een melding als het project niet bestaat
        if epic and not any(e["id"] == epic for e in work.epics(project)):
            print(f"Epic {epic} bestaat niet in {project}.")
            return 1
    if args.ticket:
        if not (project and args.gesprek):
            print("--ticket hoort bij --project en --gesprek.")
            return 2
        error, tid = ask.make_ticket(project, args.gesprek, args.ticket.upper())
        print(error or f"Ticket {tid} aangemaakt (status concept) bij de epic.")
        return 1 if error else 0
    text = Path(args.file).read_text(encoding="utf-8") if args.file else (args.question or "")
    if args.answer:
        return ask.answer(project, args.gesprek or "", args.model, args.effort)
    if not text.strip():
        if args.gesprek:
            print("Geef een vraag mee.")
            return 2
        return ask.status(project, epic)
    return ask.ask(project, epic, text, args.gesprek or "", args.model, args.effort, args.dry_run)


def cmd_project(args) -> int:
    """Een nieuw project: het profiel, zo nodig een lege projectmap, en met --research het gesprek over de tags.

    Volgorde: eerst alles controleren (naam, map, beschrijving, documenten), dan de map en het profiel, dan het
    onderzoek. Het profiel komt vóór het onderzoek omdat de sessies van het onderzoek het profiel en de projectmap
    nodig hebben."""
    text = Path(args.file).read_text(encoding="utf-8") if args.file else (args.description or "")
    if args.depth and not args.research:
        print("--depth hoort bij --research. Er is niets aangemaakt.")
        return 2
    if args.setup and args.dry_run:
        print("Met --dry-run wordt er niets aangemaakt, dus ook geen opzet gestart.")
    if args.research and not text.strip():
        print("Met --research hoort er een beschrijving bij: wat het project is en wat je ermee wilt. De verkenning "
              "begint daarmee. Er is niets aangemaakt.")
        return 2
    missing = [d for d in args.doc if not Path(str(d).strip().strip('"')).is_file()]
    if missing:
        print("Geen bestand: " + ", ".join(missing) + ". Er is niets aangemaakt.")
        return 2
    info, error = project.create(args.name, args.root, text, dry=args.dry_run)
    if error:
        print(error + " Er is niets aangemaakt.")
        return 2
    name = info["name"]
    print(("Droogloop, er wordt niets geschreven.\n" if args.dry_run else "")
          + f"Project {name}\n  profiel: projects/{name}.json\n  map:     {info['root']}"
          + (" (nieuw, leeg)" if info["new"] else " (bestaat al)")
          + f"\n\n{project.profile_text(info['data']).rstrip()}")
    folder = survey.lines(survey.look(info["root"], fresh=True))
    if folder:
        # Een map met bestaand werk: de opzet beschrijft eerst wat er is en plant vanaf daar.
        print("\n" + "\n".join(folder) + "\nDe opzet leest eerst wat er is en plant vanaf daar; er wordt niets in de "
              "map veranderd voordat jij een voorstel goedkeurt.")
    if args.dry_run:
        print("\nMet --research zou daarna de verkenning van het onderzoek starten." if args.research else "")
        return 0
    profile = load_profile(name)
    if args.issues:
        print("\n" + issues.collect(name, profile["root"])[1])
    print("\nStandaardwaarden (niet in het profiel, uit harness/common.py): " + project.defaults_text(profile))
    todo = project.todo(profile)
    if todo:
        print(f"\nNog zelf in te stellen in projects/{name}.json voordat tickets zinvol draaien (zie de tabel "
              "'Een profiel' in README.md):\n" + "\n".join(f"- {item}" for item in todo))
    if not args.research:
        if args.doc:
            stored = planner.add_docs(name, research.IDENT, args.doc)
            print(f"\nDocumenten bewaard voor een later onderzoek: {len(stored)}, in tickets/{name}/bijlagen/"
                  f"{research.IDENT}/.")
        if args.setup:
            print("")
            return bootstrap.converse(profile, request="")
        print(f"\nOnderzoek kan later, op de pagina onder Onderzoek of met:\n  python harness/harness.py research "
              f"--project {name} \"Wat het project is\" [--depth beknopt]\nDe opzet (CLAUDE.md, poort en epics) "
              f"met:\n  python harness/harness.py setup --project {name}")
        return 0
    print("")
    if args.setup:
        print("Na het onderzoek (als het fundament er is) start de opzet vanzelf.\n")
    return research.explore(profile, request=text, docs=args.doc, depth=args.depth or research.DEEP,
                            model=args.model, effort=args.effort, then=bootstrap.IDENT if args.setup else "")


def main() -> int:
    parser = argparse.ArgumentParser(description="Harness voor codeeragents")
    sub = parser.add_subparsers(dest="command", required=True)

    def add(name, **kwargs):
        p = sub.add_parser(name, **kwargs)
        p.add_argument("--project", required=True, help="naam van het profiel in projects/")
        return p

    p = add("new", help="nieuw ticket uit het sjabloon")
    p.add_argument("id")
    p.add_argument("title")
    p = add("intake", help="een intakeronde (alleen lezen); na een eerdere ronde gaat dezelfde sessie verder")
    p.add_argument("ticket", nargs="?", default="")
    p.add_argument("--model")
    p.add_argument("--effort")
    p.add_argument("--pending", action="store_true",
                   help="de intake van elk ticket dat erop wacht ('intake: nodig'), een paar tegelijk")
    p = add("run", help="ticket uitvoeren")
    p.add_argument("ticket")
    p.add_argument("--rung", type=int, help="begin op deze trede van de ladder (0 = eerste)")
    p.add_argument("--force", action="store_true", help="ook uitvoeren als het ticket niet klaar is")
    p.add_argument("--dry-run", action="store_true", help="toon opdracht en prompt, start niets")
    p.add_argument("--auto", action="store_true", help="auto-modus: de sessie stelt geen vragen")
    p.add_argument("--ask", action="store_true", help="de sessie mag vragen stellen (ook als het profiel auto is)")
    p.add_argument("--model", default="", help="een ander model voor dit ticket (bijv. fable); de effort van de "
                                               "treden blijft. Standaard: 'model:' uit het ticket, anders het profiel")
    p.add_argument("--effort", default="", help="een andere effort voor elke trede van deze run")
    p.add_argument("--commit", action=argparse.BooleanOptionalAction, default=None,
                   help="de harness legt na een geslaagde poort zelf vast (standaard: auto_commit uit het profiel)")
    p.add_argument("--next", action=argparse.BooleanOptionalAction, default=None,
                   help="na een geslaagd ticket het volgende oppakken (standaard: auto_next uit het profiel)")
    p.add_argument("--full", action="store_true", help="de volledige poort, ook waar een selectie zou volstaan")
    p = add("answer", help="vragen van een wachtende run of van de planner beantwoorden")
    p.add_argument("target", help="pad van het ticket, of het id van een epic (E-001)")
    p.add_argument("--text", help="het antwoord")
    p.add_argument("--file", help="bestand met het antwoord")
    p.add_argument("--plan", action="store_true", help="epic: de verkenning is genoeg, schrijf nu het plan")
    p.add_argument("--accept", action="store_true", help="epic: keur het conceptplan goed en schrijf de tickets")
    p.add_argument("--doc", action="append", default=[], help="epic: een document voor de planner (mag vaker)")
    p.add_argument("--research", action="store_true",
                   help="epic: laat de onderwerpen onderzoeken die de planner voorstelde; daarna gaat hij verder")
    p.add_argument("--only", help="met --research: alleen deze onderwerpen, als nummers uit de verkenning (1,2)")
    p = add("allow", help="een beschermd bestand dat de sessie wil wijzigen toestaan (of met --deny weigeren) en "
                          "de sessie laten verdergaan")
    p.add_argument("ticket")
    p.add_argument("--deny", action="store_true", help="weiger: de sessie zoekt een andere oplossing of meldt dat ze geblokkeerd is")
    p.add_argument("--only", action="append", default=[],
                   help="sta alleen dit bestand toe (mag vaker); wat de sessie nog meer vroeg, wordt geweigerd")
    p.add_argument("--text", help="een toelichting voor de sessie")
    p.add_argument("--file", help="bestand met de toelichting")
    p = add("say", help="een bericht sturen aan de sessie van een ticket dat nu wordt uitgevoerd")
    p.add_argument("ticket")
    p.add_argument("text", nargs="?", help="het bericht")
    p.add_argument("--file", help="bestand met het bericht")
    p = add("plan", help="een epic plannen in gesprek met een sessie die alleen leest (verkennen, plan, tickets)")
    p.add_argument("request", nargs="?", help="wat er gebouwd moet worden")
    p.add_argument("--file", help="bestand met de beschrijving")
    p.add_argument("--auto", action="store_true", help="geen gesprek: de planner schrijft meteen de tickets")
    p.add_argument("--doc", action="append", default=[], help="een document voor de planner (mag vaker)")
    p.add_argument("--dry-run", action="store_true", help="toon opdracht en prompt, start niets")
    p.add_argument("--epic", help="een bestaande epic: werk het eerstvolgende stadium uit (of voeg taken toe)")
    p.add_argument("--stage", type=int, help="met --epic: werk dit stadium uit in plaats van het eerstvolgende")
    p.add_argument("--model", default="", help="een ander model voor de planner (standaard: planner uit het profiel)")
    p.add_argument("--effort", default="", help="een andere effort voor de planner")
    p.add_argument("--research", action="store_true",
                   help="de planner stelt in zijn verkenning onderwerpen voor die eerst onderzocht moeten worden; "
                        "jij kiest welke (answer --research), het dossier komt bij de bijlagen van de epic")
    p = add("research", help="onderzoek per tag: tags afspreken in een gesprek, daarna per tag een dossier en één "
                             "fundament in kennis/<project>/ (zonder optie: de stand)")
    p.add_argument("request", nargs="?", help="wat het project is en wat je ermee wilt: begint het gesprek")
    p.add_argument("--file", help="bestand met die beschrijving")
    p.add_argument("--answer", help="je reactie op de verkenning: antwoorden, tags erbij of eraf")
    p.add_argument("--answer-file", help="bestand met je reactie")
    p.add_argument("--doc", action="append", default=[], help="een document voor het onderzoek (mag vaker)")
    p.add_argument("--accept", action="store_true", help="akkoord op de tags: start het onderzoek (of ga verder "
                                                         "met een onderzoek dat niet af is)")
    p.add_argument("--only", help="met --accept: alleen deze tags, als nummers uit de verkenning (1,3)")
    p.add_argument("--stop", action="store_true", help="sluit het gesprek of een onderbroken onderzoek af")
    p.add_argument("--depth", choices=(research.DEEP, research.LIGHT), default=research.DEEP,
                   help="diep (standaard): meer bronnen en een tweede sessie die de punten tegen hun bronnen "
                        "controleert; beknopt: één sessie per tag")
    p.add_argument("--model", default="", help="een ander model dan 'research' uit het profiel")
    p.add_argument("--effort", default="", help="een andere effort")
    p.add_argument("--dry-run", action="store_true", help="toon opdracht en prompt, start niets")
    p.add_argument("--then-setup", action="store_true",
                   help="bij het begin: als het onderzoek met het fundament klaar is, start daarna de opzet")
    p = add("setup", help="de opzet van een project: CLAUDE.md, de poort, het profiel en de epics laten voorstellen "
                          "in een gesprek; na goedkeuring schrijft de harness wat er nog niet is (zonder optie: de stand)")
    p.add_argument("request", nargs="?", help="een aanwijzing voor de opzet (mag leeg: dan --start)")
    p.add_argument("--start", action="store_true", help="begin zonder aanwijzing")
    p.add_argument("--next-phase", action="store_true", help="de epics van de volgende fase van de blauwdruk laten "
                                                             "voorstellen (een gesprek, zoals de opzet)")
    p.add_argument("--file", help="bestand met de aanwijzing")
    p.add_argument("--answer", help="je reactie op het voorstel")
    p.add_argument("--answer-file", help="bestand met je reactie")
    p.add_argument("--doc", action="append", default=[], help="een document voor de opzet (mag vaker)")
    p.add_argument("--accept", action="store_true", help="keur het voorstel goed: de harness schrijft CLAUDE.md, het "
                                                         "profiel en de epics, voor zover ze er nog niet zijn")
    p.add_argument("--stop", action="store_true", help="stop zonder iets te schrijven")
    p.add_argument("--try-gate", action="store_true", help="draai de poort uit het voorstel op de code zoals die nu "
                                                            "is (geen sessie; er wordt niets geschreven)")
    p.add_argument("--known", action="append", default=[], metavar="STAP",
                   help="met --accept: een stap die bij die proef zakte is een bekende fout; tickets slagen zolang "
                        "hij zakt, en de markering verdwijnt zodra hij slaagt (mag vaker)")
    p.add_argument("--issues", action="store_true",
                   help="bij het begin (of --next-phase): lees eerst de open issues van de GitHub-repository van de "
                        "projectmap en geef ze de sessie mee als document")
    p.add_argument("--model", default="", help="een ander model dan 'planner' uit het profiel")
    p.add_argument("--effort", default="", help="een andere effort")
    p.add_argument("--dry-run", action="store_true", help="toon opdracht en prompt, start niets")
    p = add("order", help="volgorde van de open tickets en wat tegelijk kan")
    p.add_argument("--epic")
    p = add("approve", help="een stadium van een epic goedkeuren na je eigen test")
    p.add_argument("epic", help="het id van de epic (E-001)")
    p.add_argument("stage", type=int, help="het nummer van het stadium")
    p.add_argument("--undo", action="store_true", help="de goedkeuring intrekken")
    p = add("nonstop", help="doorwerken: ticket na ticket voor het hele project, over epics heen (zonder optie: "
                            "de stand tonen)")
    p.add_argument("--on", action="store_true", help="aanzetten")
    p.add_argument("--off", action="store_true", help="uitzetten; een lopend ticket maakt zijn werk af")
    p.add_argument("--ask", action="store_true", help="met --on: sessies mogen vragen stellen (standaard auto-modus)")
    add("commits", help="welke commit bij welk ticket hoort")
    p = add("notes", help="de notities van een sessie buiten de harness in de gedeelde documenten zetten")
    p.add_argument("name", help="de naam van het notitiebestand, zonder map en zonder .md")
    p = add("commit", help="de wijzigingen van een geslaagd ticket vastleggen, met het ticket-id in de commit")
    p.add_argument("ticket")
    p.add_argument("-m", "--message", help="eerste regel van de commit; standaard de titel van het ticket")
    p.add_argument("--files", default="", help="bestanden, door komma's gescheiden; standaard wat de run wijzigde")
    p.add_argument("--force", action="store_true", help="ook als het ticket niet geslaagd is of er ander werk in zit")
    p = add("diff", help="wat een ticket wijzigde, per bestand")
    p.add_argument("ticket")
    p.add_argument("--patch", action="store_true", help="toon ook de regels zelf")
    p = add("gate", help="de poort draaien")
    p.add_argument("--workdir")
    p.add_argument("--known", action="append", default=[], metavar="STAP",
                   help="merk een stap die nu al zakt als bekende fout: tickets slagen zolang hij zakt, en de "
                        "markering verdwijnt zodra hij slaagt (mag vaker; draait de poort niet)")
    p.add_argument("--forget", action="append", default=[], metavar="STAP", help="haal die markering weg")
    p.add_argument("--marks", action="store_true", help="toon de bekende fouten, draai de poort niet")
    for name, text in (("selftest", "testset controleren zonder model"), ("eval", "testset draaien")):
        p = add(name, help=text)
        p.add_argument("--split", help="dev of heldout")
        p.add_argument("--only", default="", help="taken, gescheiden door komma's")
        if name == "eval":
            p.add_argument("--variants", default="basis")
            p.add_argument("--repeats", type=int, default=3)
            p.add_argument("--label")
    p = add("report", help="uitslag van een meting")
    p.add_argument("--label")
    add("costs", help="kosten per ticket")
    p = sub.add_parser("project", help="een nieuw project aanmaken: het profiel in projects/, zo nodig een lege "
                                       "projectmap, en met --research meteen het gesprek over de tags")
    p.add_argument("name", help="naam van het nieuwe profiel: kleine letters, cijfers, - en _")
    p.add_argument("description", nargs="?", help="wat het project is en wat je ermee wilt")
    p.add_argument("--root", required=True, help="de projectmap: een bestaande map, of een nieuwe die de harness "
                                                 "leeg aanmaakt (met de mappen erboven die er nog niet zijn)")
    p.add_argument("--file", help="bestand met de beschrijving")
    p.add_argument("--doc", action="append", default=[], help="een document voor het onderzoek (mag vaker)")
    p.add_argument("--research", action="store_true", help="begin meteen het gesprek over de tags (onderzoek per tag)")
    p.add_argument("--issues", action="store_true",
                   help="staat de map op GitHub: lees de open issues en bewaar ze als document voor de opzet")
    p.add_argument("--depth", choices=(research.DEEP, research.LIGHT), default=None,
                   help="met --research: diep (standaard) of beknopt")
    p.add_argument("--model", default="", help="met --research: een ander model dan de standaard voor onderzoek")
    p.add_argument("--effort", default="", help="met --research: een andere effort")
    p.add_argument("--setup", action="store_true", help="daarna de opzet (CLAUDE.md, poort en epics): meteen, of met "
                                                        "--research zodra het onderzoek met het fundament klaar is")
    p.add_argument("--dry-run", action="store_true", help="alleen controleren en tonen wat er zou komen")
    p = sub.add_parser("ask", help="een vraag stellen over de harness, een project (--project) of een epic (--epic); "
                                   "de sessie leest alleen en zoekt zelf op wat ze nodig heeft")
    p.add_argument("question", nargs="?", help="de vraag")
    p.add_argument("--project", default="", help="naam van het profiel; zonder: een vraag over de harness zelf")
    p.add_argument("--epic", default="", help="een vraag over deze epic (met --project); daar kan ze ook tickets "
                                              "voorstellen")
    p.add_argument("--gesprek", default="", help="het id van een gesprek: de vraag is een vervolgvraag")
    p.add_argument("--file", help="bestand met de vraag")
    p.add_argument("--ticket", default="", help="met --gesprek: maak van dit voorstel (bijv. P-1) een ticket")
    p.add_argument("--answer", action="store_true", help="beantwoord de open vraag van --gesprek (zo start de "
                                                         "pagina een beurt)")
    p.add_argument("--model", default="", help="een ander model dan 'ask' in het profiel")
    p.add_argument("--effort", default="")
    p.add_argument("--dry-run", action="store_true", help="alleen de prompt en de opdracht tonen")
    p = sub.add_parser("limits", help="de gebruikslimiet van het abonnement: per venster wat er over is en wanneer "
                                      "het opnieuw begint, zoals de laatste sessie het meldde")
    p.add_argument("--refresh", action="store_true", help="eerst één korte vraag aan Claude stellen voor een verse "
                                                          "stand (kost een heel klein beetje verbruik)")
    p.add_argument("--from", dest="source", default="", help="eerst de meldingen uit dit bestand bewaren (de uitvoer "
                                                             "van een sessie, stream-json)")
    p.add_argument("--json", action="store_true", help="de stand als JSON, voor een ander programma")
    p = sub.add_parser("ui", help="lokale overzichtspagina op 127.0.0.1")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--lan", nargs="?", const="view", default="", choices=("view", "control"),
                   help="ook op het thuisnetwerk, voor het eerste apparaat dat de pagina opent: "
                        "kijken (view, standaard) of ook bedienen (control)")
    p.add_argument("--old", action="store_true",
                   help="de oude pagina (ui.py), voor als de nieuwe iets mist; kan ernaast draaien op een andere --port")
    p.add_argument("--new", action="store_true", help="doet niets meer: de nieuwe pagina is de standaard")

    args = parser.parse_args()
    if args.command == "ui":
        if args.old:
            import ui
            return ui.serve(args.port, cmd_costs, args.lan)
        import ui2
        return ui2.serve(args.port, cmd_costs, args.lan)
    if args.command == "limits":
        import limits
        return limits.cmd_limits(args)
    if args.command == "project":
        return cmd_project(args)
    if args.command == "ask":
        return cmd_ask(args)
    profile = load_profile(args.project)
    if args.command == "gate":
        return cmd_gate(args, profile)
    if args.command == "new":
        return cmd_new(args, profile)
    if args.command == "costs":
        return cmd_costs(args, profile)
    if args.command == "intake":
        if args.pending:
            return run.intake_all(profile)
        if not args.ticket:
            print("Geef een ticket, of --pending voor elk ticket dat op zijn intake wacht.")
            return 2
        return run.intake(profile, args.ticket, args.model, args.effort)
    if args.command == "run":
        ask = False if args.auto else (True if args.ask else None)
        code = run.run_ticket(profile, args.ticket, args.rung, args.force, args.dry_run, ask, model=args.model,
                              effort=args.effort, commit=args.commit, follow=args.next, full=args.full)
        return code if args.dry_run else run.follow_up(profile, run.parse_ticket(args.ticket), code)
    if args.command == "answer":
        return cmd_answer(args, profile)
    if args.command == "allow":
        return cmd_allow(args, profile)
    if args.command == "say":
        return cmd_say(args, profile)
    if args.command == "plan":
        request = Path(args.file).read_text(encoding="utf-8") if args.file else (args.request or "")
        if args.epic:
            return planner.plan(profile, request, ask=False if args.auto else None, epic_id=args.epic,
                                dry=args.dry_run, extend=True, stage=args.stage, model=args.model,
                                effort=args.effort, docs=args.doc, research=args.research)
        if not request.strip():
            print("Geef een beschrijving mee, of --file met de beschrijving.")
            return 2
        return planner.plan(profile, request, ask=False if args.auto else None, dry=args.dry_run,
                            model=args.model, effort=args.effort, docs=args.doc, research=args.research)
    if args.command == "research":
        return cmd_research(args, profile)
    if args.command == "setup":
        return cmd_setup(args, profile)
    if args.command == "order":
        return cmd_order(args, profile)
    if args.command == "approve":
        return cmd_approve(args, profile)
    if args.command == "nonstop":
        return cmd_nonstop(args, profile)
    if args.command == "commits":
        return cmd_commits(args, profile)
    if args.command == "notes":
        return notes.fold_named(profile, args.name)
    if args.command == "commit":
        return cmd_commit(args, profile)
    if args.command == "diff":
        return cmd_diff(args, profile)
    if args.command == "selftest":
        return evals.selftest(profile, args.split, listval(args.only))
    if args.command == "eval":
        return evals.run_eval(profile, listval(args.variants), args.repeats, args.split, listval(args.only), args.label)
    return evals.report(profile, args.label)


if __name__ == "__main__":
    sys.exit(main())
