"""Het gesprek van een run: wat een sessie doet (live meegeschreven) en berichten van de eigenaar aan een lopende sessie.

Per sessie schrijft call_claude in de logmap `<tag>.stream.jsonl`: elke gebeurtenis van Claude Code op een eigen
regel, plus een begin- en eindregel van de harness zelf. Berichten van de eigenaar komen in `messages.jsonl`
(alleen de afzender schrijft erin); welke de sessie heeft gekregen staat in `messages_done.json` (alleen de run
schrijft erin). De pagina en de opdracht `say` lezen en schrijven deze bestanden, de run leest ze.
"""
from __future__ import annotations

import datetime
import json
import os
import re
from pathlib import Path

import gate
from common import stamp
from work import alive

OWNER_TAG = re.compile(r'<owner_message id="([\w-]+)">\n?(.*?)\n?</owner_message>', re.S)
# Wat om de berichten van de eigenaar heen staat als de harness ze doorgeeft. De pagina laat dit weg.
LIVE_HEAD = "The owner is following your work and sent you this while you were working:"
LATE_HEAD = "The owner sent you this before you finished; you had not seen it yet:"
OWNER_TAIL = ("Take it into account: if it changes what you should build, change your work to match. Then continue "
              "with the ticket and answer in the same format as before. The same rules apply.")
# Een reactie van de eigenaar aan de planner (planner.reply_prompt); de tekst eromheen komt van de harness.
OWNER_REPLY = re.compile(r"<owner_reply>\n?(.*?)\n?</owner_reply>", re.S)
# Het besluit van de eigenaar over een verzoek om een beschermd bestand te wijzigen (run.permission_prompt).
OWNER_DECISION = re.compile(r"<owner_decision>\n?(.*?)\n?</owner_decision>", re.S)
ANSWERED = re.compile(r"\AThe owner answered your questions:\n\n(.*?)\n\nContinue\b[^\n]*\Z", re.S)
RESULT_LIMIT = 6000              # zoveel tekens van de uitvoer van een tool toont de pagina


# --- berichten van de eigenaar ---------------------------------------------------------------------------------

def post_message(outdir: Path, text: str) -> dict:
    """Zet een bericht klaar voor de sessie van deze run."""
    msg = {"id": f"{stamp()}-{os.urandom(2).hex()}", "time": stamp(), "text": text.strip()}
    with (outdir / "messages.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(msg) + "\n")
    return msg


def done_ids(outdir: Path) -> list[str]:
    try:
        return list(json.loads((outdir / "messages_done.json").read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return []


def messages(outdir: Path) -> list[dict]:
    """Alle berichten van deze run, elk met 'done': heeft de sessie het gekregen."""
    try:
        text = (outdir / "messages.jsonl").read_text(encoding="utf-8")
    except OSError:
        return []
    done, found = set(done_ids(outdir)), []
    for line in text.split("\n")[:-1]:                     # een regel zonder einde is nog niet af
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        if isinstance(msg, dict) and msg.get("id") and str(msg.get("text") or "").strip():
            found.append({**msg, "done": msg["id"] in done})
    return found


def pending(outdir: Path) -> list[dict]:
    return [m for m in messages(outdir) if not m["done"]]


def mark_done(outdir: Path, ids: list[str]) -> None:
    known = done_ids(outdir)
    new = [i for i in ids if i not in known]
    if not new:
        return
    temp = outdir / "messages_done.json.tmp"
    temp.write_text(json.dumps(known + new), encoding="utf-8")
    temp.replace(outdir / "messages_done.json")


def owner_block(msgs: list[dict], late: bool = False) -> str:
    """De tekst waarmee berichten van de eigenaar naar de sessie gaan."""
    tags = "\n\n".join('<owner_message id="{}">\n{}\n</owner_message>'.format(
        m["id"], m["text"].replace("</owner_message>", "")) for m in msgs)
    return f"{LATE_HEAD if late else LIVE_HEAD}\n\n{tags}\n\n{OWNER_TAIL}"


def take(outdir: Path) -> str:
    """De berichten die de sessie nog niet kreeg, als tekst voor de volgende prompt; ze tellen daarna als gekregen."""
    waiting = pending(outdir)
    if not waiting:
        return ""
    mark_done(outdir, [m["id"] for m in waiting])
    return owner_block(waiting, late=True)


def owner_ids(text: str) -> list[str]:
    return [found.group(1) for found in OWNER_TAG.finditer(text or "")]


def note(outdir: Path, tag: str, title: str, text: str = "", ok: bool | None = None) -> None:
    """Een regel van de harness zelf in het gesprek, na de sessie met dit label (bijv. de uitslag van de poort)."""
    with (outdir / "notes.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps({"tag": tag, "time": stamp(), "title": title, "text": text, "ok": ok}) + "\n")


# --- het gesprek lezen -------------------------------------------------------------------------------------------

def read_lines(path: Path) -> list[dict]:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    found = []
    for line in text.splitlines():
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict):
            found.append(item)
    return found


def tags(outdir: Path) -> list[str]:
    """De sessies van een run, in de volgorde waarin ze begonnen."""
    files = sorted(outdir.glob("*.prompt.md"), key=lambda p: (p.stat().st_mtime_ns, p.name))
    return [p.name[:-len(".prompt.md")] for p in files]


def has_stream(outdir: Path) -> bool:
    """Schrijft deze run zijn sessies mee? (Runs van vóór het gesprek doen dat niet.) Een run die zijn eerste
    sessie nog moet starten telt mee: wat je dan stuurt, krijgt die sessie bij haar begin."""
    found = tags(outdir)
    return not found or (outdir / f"{found[-1]}.stream.jsonl").exists()


def running(outdir: Path) -> bool:
    """Loopt de laatste sessie van deze map nog? Ze schreef haar eindregel niet en het proces dat haar startte leeft."""
    found = tags(outdir)
    events = read_lines(outdir / f"{found[-1]}.stream.jsonl") if found else []
    start = next((e for e in events if e.get("type") == "harness" and e.get("subtype") == "start"), None)
    ended = any(e.get("type") == "harness" and e.get("subtype") == "end" for e in events)
    return bool(start) and not ended and alive(start.get("pid") or 0)


def text_of(content) -> str:
    """De tekst uit de inhoud van een bericht of van de uitvoer van een tool."""
    if isinstance(content, str):
        return content
    parts = []
    for block in content or []:
        if isinstance(block, dict):
            parts.append(block.get("text") if block.get("type") == "text" else f"[{block.get('type', '?')}]")
        else:
            parts.append(str(block))
    return "\n".join(p for p in parts if p)


def tool_brief(name: str, data: dict) -> str:
    """Eén regel over wat een tool doet: de opdracht, het bestand of het patroon."""
    for key in ("command", "file_path", "pattern", "path", "url", "query", "description", "prompt", "skill"):
        if isinstance(data.get(key), str) and data[key].strip():
            extra = f" in {data['path']}" if key == "pattern" and isinstance(data.get("path"), str) else ""
            return data[key].strip() + extra
    return next((str(v) for v in data.values() if isinstance(v, (str, int, float)) and str(v).strip()), "")


def shorten(text: str, cwd: str) -> str:
    """Laat de projectmap weg uit paden, zodat de regel leesbaar blijft."""
    for root in dict.fromkeys((cwd, cwd.replace("\\", "/"), cwd.replace("/", "\\"))):
        if len(root) > 3:
            text = re.sub(re.escape(root) + r"[\\/]", "", text, flags=re.I)
            text = re.sub(re.escape(root), ".", text, flags=re.I)
    return text


def prompt_parts(text: str) -> list[dict]:
    """Splitst een prompt in wat van de harness komt en wat de eigenaar schreef."""
    answered = ANSWERED.match(text.strip())
    if answered:
        return [{"kind": "owner", "text": answered.group(1).strip(), "what": "antwoord"}]
    decided = OWNER_DECISION.search(text)
    if decided:
        # Het besluit van de eigenaar over een beschermd bestand; de uitleg eromheen komt van de harness.
        return [{"kind": "owner", "text": decided.group(1).strip(), "what": "besluit over beschermde bestanden"}]
    reply = OWNER_REPLY.search(text)
    if reply:
        rest = re.sub(r"\n{3,}", "\n\n", OWNER_REPLY.sub("", text)).strip()
        return [{"kind": "owner", "text": reply.group(1).strip(), "what": "reactie"}] \
            + ([{"kind": "prompt", "text": rest}] if rest else [])
    rest = OWNER_TAG.sub("", text)
    for fixed in (LIVE_HEAD, LATE_HEAD, OWNER_TAIL):
        rest = rest.replace(fixed, "")
    parts = [{"kind": "prompt", "text": rest.strip()}] if rest.strip() else []
    return parts + [{"kind": "owner", "text": found.group(2).strip(), "what": "bericht"}
                    for found in OWNER_TAG.finditer(text)]


def session_items(outdir: Path, tag: str) -> tuple[list[dict], bool]:
    """Eén sessie als lijst van onderdelen voor de pagina, en of de sessie haar eindregel al schreef."""
    try:
        prompt = (outdir / f"{tag}.prompt.md").read_text(encoding="utf-8")
    except OSError:
        prompt = ""
    events = read_lines(outdir / f"{tag}.stream.jsonl")
    start = next((e for e in events if e.get("type") == "harness" and e.get("subtype") == "start"), {})
    ended = any(e.get("type") == "harness" and e.get("subtype") == "end" for e in events)
    items = [{"kind": "start", "tag": tag, "model": start.get("model", ""), "effort": start.get("effort", ""),
              "resume": bool(start.get("resume")), "time": start.get("time", ""), "known": bool(start)}]
    items += prompt_parts(prompt)
    if not events:
        # Een sessie van vóór het gesprek: alleen het eindantwoord is bewaard, en pas als ze klaar is.
        try:
            res = json.loads((outdir / f"{tag}.claude.json").read_text(encoding="utf-8"))
            if isinstance(res, list):
                res = next((x for x in reversed(res) if isinstance(x, dict) and x.get("type") == "result"), {})
        except (OSError, ValueError):
            res = None
        items.append({"kind": "old", "running": res is None, **({"open": True} if res is None else {})})
        if isinstance(res, dict):
            items += result_items(res, with_answer=True)
        return items, True
    tools, activity = {}, ""
    cwd = next((e.get("cwd") for e in events if e.get("type") == "system" and e.get("subtype") == "init"), "") or ""
    for event in events:
        kind = event.get("type")
        if event.get("parent_tool_use_id"):
            continue                                       # het binnenwerk van een hulpagent
        message = event.get("message") if isinstance(event.get("message"), dict) else {}
        content = message.get("content")
        if kind == "assistant":
            for block in content if isinstance(content, list) else []:
                if block.get("type") == "text" and (block.get("text") or "").strip():
                    items.append({"kind": "text", "text": block["text"].strip()})
                elif block.get("type") == "thinking" and (block.get("thinking") or "").strip():
                    items.append({"kind": "thinking", "text": block["thinking"].strip()})
                elif block.get("type") == "tool_use":
                    data = block.get("input") if isinstance(block.get("input"), dict) else {}
                    if block.get("name") == "StructuredOutput":
                        items.append({"kind": "answer", "data": data})
                        tools[block.get("id")] = None
                        continue
                    item = {"kind": "tool", "name": block.get("name", "?"), "input": data, "result": None,
                            "error": False, "brief": shorten(tool_brief(block.get("name", ""), data), cwd)}
                    tools[block.get("id")] = item
                    items.append(item)
        elif kind == "user" and event.get("isReplay"):
            text = text_of(content)
            if text.strip() != prompt.strip():             # de prompt zelf staat er al
                items += [p for p in prompt_parts(text) if p["kind"] == "owner"] or [{"kind": "prompt", "text": text}]
        elif kind == "user":
            for block in content if isinstance(content, list) else []:
                if isinstance(block, dict) and block.get("type") == "tool_result":
                    item = tools.get(block.get("tool_use_id"))
                    if item is not None:
                        item["result"] = shorten(text_of(block.get("content")), cwd)
                        item["error"] = bool(block.get("is_error"))
        elif kind == "system" and event.get("subtype") == "task_summary":
            activity = event.get("detail") or activity
        elif kind == "result":
            items += result_items(event, with_answer=False)
        elif kind == "harness" and event.get("subtype") == "end" and event.get("error"):
            items.append({"kind": "note", "title": "Sessie afgebroken", "text": event["error"], "ok": False})
    for item in items:
        if item["kind"] == "tool" and item["result"] is None and not ended:
            item["open"] = True
    if not ended:
        items.append({"kind": "busy", "text": activity, "open": True})
    return items, ended


def result_items(res: dict, with_answer: bool) -> list[dict]:
    """Het slot van een beurt: het antwoord (bij oude runs) en de regel met beurten, kosten en duur."""
    items = []
    out = res.get("structured_output")
    if with_answer and not isinstance(out, dict):
        try:
            out = json.loads(res.get("result") or "")
        except ValueError:
            out = None
    if with_answer and isinstance(out, dict):
        items.append({"kind": "answer", "data": out})
    error = ""
    if res.get("is_error") or str(res.get("subtype") or "success") != "success":
        error = f"{res.get('subtype') or 'fout'}: {str(res.get('result') or '')[:600]}".strip(": ")
    items.append({"kind": "result", "turns": res.get("num_turns") or 0, "cost": res.get("total_cost_usd") or 0,
                  "seconds": round((res.get("duration_ms") or 0) / 1000), "error": error})
    return items


def moment(text: str) -> float:
    """Een tijdstempel van de harness (stamp) als seconden; 0 als het er geen is."""
    try:
        return datetime.datetime.strptime(str(text), "%Y%m%d-%H%M%S").timestamp()
    except ValueError:
        return 0.0


def gates(outdir: Path, live: bool, found: list[str]) -> list[dict]:
    """De poorten van een run met hun voortgang, elk bij de sessie ('tag') waar ze op volgden.

    De poort na een sessie heet naar die sessie (<tag>_gate). Een andere (de poort na het samenvoegen) hoort bij de
    laatste sessie die vóór hem begon."""
    began = {}
    for tag in found:
        try:
            began[tag] = (outdir / f"{tag}.prompt.md").stat().st_mtime
        except OSError:
            began[tag] = 0.0
    out = []
    for path in sorted(outdir.glob(f"*{gate.PROGRESS}")):
        data = gate.read_progress(path, lambda pid: live and alive(pid))
        if not data or not found:
            continue
        prefix = path.name[:-len(gate.PROGRESS)]
        tag = prefix[:-len("_gate")] if prefix.endswith("_gate") else prefix
        if tag not in began:
            earlier = [t for t in found if began[t] <= data["start"]]
            tag = earlier[-1] if earlier else found[0]
        out.append({"kind": "gate", "tag": tag, "prefix": prefix, "dir": outdir, **data,
                    **({"open": True} if data["live"] else {})})
    return out


def timeline(outdir: Path, live: bool) -> list[dict]:
    """Het hele gesprek van een run. 'live': er loopt nu een proces voor deze run.

    Onderdelen met 'open' kunnen nog veranderen (een tool die nog loopt, een bericht dat nog niet is afgeleverd);
    alles daarvóór staat vast. Elk onderdeel krijgt een 'id' dat bij een volgende lezing hetzelfde is.
    """
    notes = read_lines(outdir / "notes.jsonl")
    items, found = [], tags(outdir)
    polls = gates(outdir, live, found)
    for number, tag in enumerate(found):
        part, ended = session_items(outdir, tag)
        if not (live and number == len(found) - 1):
            # Een sessie die niet meer loopt: niets staat nog open, ook niet als ze haar eindregel nooit schreef.
            part = [p for p in part if p["kind"] != "busy"]
            for p in part:
                p.pop("open", None)
                if p["kind"] == "old":
                    p["running"] = False
            if not ended:
                part.append({"kind": "note", "title": "Deze sessie is gestopt zonder eindantwoord", "text": "",
                             "ok": False})
        # Wat de harness na de sessie deed, in de volgorde van de klok: de poort (met zijn voortgang) en de regels
        # die de run erbij schreef. Een poort staat vóór de regel met zijn uitslag.
        after = [(moment(n.get("time", "")), 1, {"kind": "note", "title": n.get("title", ""),
                                                 "text": n.get("text", ""), "ok": n.get("ok")})
                 for n in notes if n.get("tag") == tag]
        after += [(float(int(g["start"])), 0, g) for g in polls if g["tag"] == tag]
        part += [entry[2] for entry in sorted(after, key=lambda entry: entry[:2])]
        for i, p in enumerate(part):
            p["id"] = f"{tag}-{i}"
        items += part
    if live and found and not any(p.get("kind") in ("busy", "old", "gate") and (p.get("open") or p.get("running"))
                                  for p in items):
        # Tussen twee sessies in: de poort draait, of de harness maakt de volgende sessie klaar.
        items.append({"kind": "busy", "text": "", "between": True, "open": True, "id": "tussen"})
    for msg in pending(outdir):
        # Zonder lopende run leest niemand het nog: het bericht kwam te laat.
        items.append({"kind": "owner", "text": msg["text"], "what": "bericht", "waiting": live, "late": not live,
                      "open": True, "id": f"m-{msg['id']}"})
    return items


def stable(items: list[dict]) -> int:
    """Hoeveel onderdelen vooraan niet meer veranderen."""
    return next((i for i, item in enumerate(items) if item.get("open")), len(items))
