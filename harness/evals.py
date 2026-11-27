"""De testset: vaste taken herhaald draaien in een verse werkmap, met controles die de agent niet ziet."""
from __future__ import annotations

import json
import os
import random
import re
import shutil
import stat
import statistics
import subprocess
from pathlib import Path

from common import HOME, RUNS, ledger, parse_ticket, read_ledger, stamp
from gate import run_steps
from run import RESULT_SCHEMA, build_prompt, call_claude, structured, usage_of

EVAL_COLUMNS = [
    "time", "label", "project", "task", "split", "variant", "repeat", "model", "effort", "passed",
    "agent_status", "failed_step", "turns", "cost_usd", "input", "cache_write", "cache_read", "output", "seconds",
    "denials",
]


def load_tasks(profile: dict, split: str | None = None, only: list[str] | None = None) -> list[dict]:
    base = HOME / "evals" / profile["name"]
    tasks = []
    for path in sorted(base.glob("*/task.json")):
        task = json.loads(path.read_text(encoding="utf-8"))
        task.update(id=path.parent.name, dir=path.parent, split=task.get("split", "dev"))
        if (split is None or task["split"] == split) and (not only or task["id"] in only):
            tasks.append(task)
    return tasks


def _force_remove(func, path, _exc):
    os.chmod(path, stat.S_IWRITE)
    func(path)


def reset_fixed(profile: dict, task: dict) -> Path:
    """Vaste werkmap voor een groot project: terug naar de basiscommit van de taak, zonder resten van de vorige run.

    Build-uitvoer blijft staan, zodat alleen gewijzigde code opnieuw gebouwd wordt. Alleen de mappen uit
    'eval_clean' worden opgeschoond; daar horen ook de verborgen controles van de vorige run bij.
    """
    work = Path(profile["eval_workdir"])
    if not (work / ".git").exists():
        raise SystemExit(f"De vaste werkmap bestaat nog niet: {work}. Maak hem eerst aan (zie de README).")
    if not task.get("base"):
        raise SystemExit(f"Taak {task['id']} heeft geen 'base' (de commit waarop de taak begint).")
    steps = [["checkout", "--quiet", "--force", "--detach", task["base"]]]
    if profile["eval_clean"]:
        steps.append(["clean", "-fdq", "--", *profile["eval_clean"]])
    for args in steps:
        proc = subprocess.run(["git", "-C", str(work), *args], capture_output=True, text=True)
        if proc.returncode != 0:
            raise SystemExit(f"git {args[0]} in de werkmap mislukt: {proc.stderr.strip()}")
    # Uitvoer van eerdere runs (ook van de verborgen controles) staat buiten git en moet weg vóór een sessie begint.
    for folder in profile["eval_wipe"]:
        target = (work / folder).resolve()
        if work.resolve() in target.parents and target.is_dir():
            shutil.rmtree(target, onexc=_force_remove)
    return work


def make_workdir(profile: dict, task: dict, name: str) -> Path:
    """Verse kopie van het project voor één run."""
    if profile.get("eval_workdir"):
        return reset_fixed(profile, task)
    work = RUNS / "_work" / name
    if work.exists():
        shutil.rmtree(work, onexc=_force_remove)
    work.parent.mkdir(parents=True, exist_ok=True)
    root = profile["root"]
    if profile["workspace"] == "worktree":
        ref = task.get("base") or "HEAD"
        proc = subprocess.run(["git", "-C", str(root), "worktree", "add", "--detach", str(work), ref],
                              capture_output=True, text=True)
        if proc.returncode != 0:
            raise SystemExit(f"git worktree mislukt: {proc.stderr.strip()}")
    elif profile["workspace"] == "copy":
        shutil.copytree(root, work, ignore=shutil.ignore_patterns(*profile["copy_ignore"]))
    else:
        raise SystemExit("Evals hebben een verse werkmap nodig: zet 'workspace' in het profiel op 'copy' of 'worktree'.")
    return work


def drop_workdir(profile: dict, work: Path) -> None:
    if profile.get("eval_workdir"):
        return                                              # vaste werkmap: blijft staan, de volgende run zet hem terug
    if profile["workspace"] == "worktree":
        subprocess.run(["git", "-C", str(profile["root"]), "worktree", "remove", "--force", str(work)],
                       capture_output=True)
    if work.exists():
        shutil.rmtree(work, onexc=_force_remove)


def clear_session_traces(profile: dict, work: Path, keep: Path) -> None:
    """Haalt weg wat Claude Code zelf over sessies in deze werkmap bewaart: het geheugen en de transcripten.

    Een volgende run in dezelfde werkmap zou er anders de oplossing van een vorige run in kunnen vinden. Het
    geheugen wordt gewist; transcripten gaan naar 'keep' (de logmap van de run), waar een sessie niet mag lezen.
    Alleen voor werkmappen van de testset, nooit voor de echte projectmap.
    """
    if Path(work).resolve() == Path(profile["root"]).resolve():
        return
    store = Path.home() / ".claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(Path(work).resolve()))
    if not store.is_dir():
        return
    for item in store.iterdir():
        if item.name == "memory":
            for entry in item.iterdir():
                shutil.rmtree(entry, onexc=_force_remove) if entry.is_dir() else entry.unlink()
        else:
            keep.mkdir(parents=True, exist_ok=True)
            target = keep / item.name
            if target.exists():
                shutil.rmtree(target, onexc=_force_remove) if target.is_dir() else target.unlink()
            shutil.move(str(item), str(target))


def invalid_run(profile: dict, outdir: Path) -> str:
    """Een regel uit de logs die zegt dat de run door de omgeving is mislukt, niet door het model; anders leeg."""
    for pattern in profile["eval_invalid"]:
        for log in sorted(outdir.glob("*.log")):
            for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
                if re.search(pattern, line):
                    return line.strip()
    return ""


def save_changes(profile: dict, work: Path, outdir: Path) -> None:
    """Bewaart wat de sessie gewijzigd heeft, vóór de verborgen controles eroverheen komen.

    Zonder dit is na afloop niet meer na te gaan of een gezakte run aan de code lag: de werkmap wordt hergebruikt.
    Alleen voor een werkmap met git; nieuwe bestanden alleen uit de mappen van 'eval_clean' en tot 200 kB.
    """
    if not (work / ".git").exists():
        return

    def git(*args: str) -> str:
        return subprocess.run(["git", "-C", str(work), *args], capture_output=True, text=True,
                              encoding="utf-8", errors="replace").stdout or ""

    outdir.mkdir(parents=True, exist_ok=True)
    (outdir / "changes.diff").write_text("\n".join([git("status", "--short"), git("diff")]), encoding="utf-8")
    if profile["eval_clean"]:
        for rel in git("ls-files", "--others", "--exclude-standard", "--", *profile["eval_clean"]).splitlines():
            src = work / rel
            if src.is_file() and src.stat().st_size <= 200_000:
                dst = outdir / "new_files" / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(src, dst)


def keep_output(profile: dict, work: Path, outdir: Path) -> None:
    """Kopieert de mappen uit 'eval_keep' (bijv. de details van de controles) naar de logmap van de run."""
    for folder in profile["eval_keep"]:
        src = work / folder
        if src.is_dir():
            shutil.copytree(src, outdir / "kept" / Path(folder).name, dirs_exist_ok=True)


def overlay(source: Path, work: Path) -> None:
    if source.is_dir():
        # shutil.copy geeft de kopie de tijd van nu. Met de oude tijd erbij ziet een bouwsysteem dat op
        # bestandstijden let (Unreal) de wijziging niet en bouwt het niets opnieuw.
        shutil.copytree(source, work, dirs_exist_ok=True, copy_function=shutil.copy)


def check(task: dict, work: Path, outdir: Path, profile: dict | None = None) -> list[dict]:
    """Zet de verborgen controles in de werkmap en draait ze. 'eval_after' ruimt daarna altijd op."""
    overlay(task["dir"] / "hidden", work)
    try:
        return run_steps(task["check"], work, outdir, prefix="check")
    finally:
        if profile and profile["eval_after"]:
            run_steps(profile["eval_after"], work, outdir, prefix="after")


def selftest(profile: dict, split: str | None, only: list[str] | None) -> int:
    """Zonder model: de kale basis moet zakken en de referentieoplossing moet slagen."""
    bad = 0
    for task in load_tasks(profile, split, only):
        outdir = RUNS / profile["name"] / "_selftest" / task["id"]
        work = make_workdir(profile, task, f"selftest-{task['id']}")
        steps = check(task, work, outdir / "leeg", profile)
        empty = all(s["ok"] for s in steps) and len(steps) == len(task["check"])
        where = next((s["name"] for s in steps if not s["ok"]), "")
        drop_workdir(profile, work)
        solved = None
        if (task["dir"] / "solution").is_dir():
            work = make_workdir(profile, task, f"selftest-{task['id']}")
            overlay(task["dir"] / "solution", work)
            steps = check(task, work, outdir / "oplossing", profile)
            solved = all(s["ok"] for s in steps) and len(steps) == len(task["check"])
            drop_workdir(profile, work)
        ok = (not empty) and solved is not False
        bad += not ok
        note = "geen referentieoplossing" if solved is None else ("slaagt" if solved else "ZAKT")
        print(f"{'ok ' if ok else 'FOUT'} {task['id']:<24} kale basis: {'SLAAGT (fout)' if empty else 'zakt op stap ' + where}; "
              f"referentieoplossing: {note}")
    return 1 if bad else 0


def run_eval(profile: dict, variants: list[str], repeats: int, split: str | None, only: list[str] | None,
             label: str | None) -> int:
    tasks = load_tasks(profile, split, only)
    if not tasks:
        print("Geen taken gevonden.")
        return 2
    for name in variants:
        if name not in profile["variants"]:
            raise SystemExit(f"Onbekende variant '{name}'. In het profiel staan: {', '.join(profile['variants'])}")
    label = label or stamp()
    total = len(tasks) * len(variants) * repeats
    print(f"Meting '{label}': {len(tasks)} taken x {len(variants)} varianten x {repeats} herhalingen = {total} runs")
    done = 0
    # Een meting die onderbroken is gaat verder waar hij was: runs die al in het logboek staan worden overgeslagen.
    finished = {(r["task"], r["variant"], str(r["repeat"])) for r in read_ledger("evals.csv")
                if r["project"] == profile["name"] and r["label"] == label}
    again = f"Start dezelfde opdracht met --label {label} opnieuw; afgeronde runs worden overgeslagen."
    for rep in range(1, repeats + 1):
        for task in tasks:
            order = variants[:]
            random.shuffle(order)                      # varianten door elkaar, zodat volgorde geen rol speelt
            for name in order:
                variant = {**profile, **task.get("profile", {}), **profile["variants"][name]}
                step = variant["ladder"][0]
                model, effort = variant.get("model", step["model"]), variant.get("effort", step["effort"])
                run_id = f"{label}-{task['id']}-{name}-{rep}"
                outdir = RUNS / profile["name"] / "_eval" / label / task["id"] / f"{name}-{rep}"
                if (task["id"], name, str(rep)) in finished:
                    done += 1
                    continue
                work = make_workdir(profile, task, run_id)
                before = run_steps(variant["eval_before"], work, outdir, prefix="before")
                if any(not s["ok"] for s in before):
                    raise SystemExit(f"Meting gestopt voor {task['id']} / {name} / {rep}: de omgeving is niet vrij.\n"
                                     f"{before[-1]['excerpt']}\n{again}")
                clear_session_traces(profile, work, RUNS / profile["name"] / "_eval" / "_los")
                ticket = parse_ticket(task["dir"] / "ticket.md")
                env = {"HARNESS_RUN_DIR": str(outdir), "HARNESS_WORKDIR": str(work)}
                res = call_claude(build_prompt(ticket, variant), work, variant, outdir, "run", model, effort,
                                  RESULT_SCHEMA, env=env)
                if res.get("subtype") == "no_json" or res.get("api_error_status"):
                    # de sessie zelf is niet tot stand gekomen of afgebroken door de dienst (limiet, storing)
                    raise SystemExit(f"Meting gestopt bij {task['id']} / {name} / {rep}: de sessie is mislukt buiten "
                                     f"het model om.\n{str(res.get('result'))[:600]}\n{again}")
                answer, use = structured(res), usage_of(res)
                save_changes(variant, work, outdir)
                steps = check(task, work, outdir, variant)
                keep_output(variant, work, outdir)
                passed = all(s["ok"] for s in steps) and len(steps) == len(task["check"])
                clear_session_traces(profile, work, outdir / "transcript")
                drop_workdir(profile, work)
                broken = invalid_run(variant, outdir)
                if broken:
                    raise SystemExit(f"Meting gestopt bij {task['id']} / {name} / {rep}: de run telt niet mee, de "
                                     f"omgeving stoorde.\n{broken}\n{again}")
                ledger("evals.csv", EVAL_COLUMNS, {
                    "time": stamp(), "label": label, "project": profile["name"], "task": task["id"],
                    "split": task["split"], "variant": name, "repeat": rep, "model": model, "effort": effort,
                    "passed": int(passed), "agent_status": answer["status"],
                    "failed_step": next((s["name"] for s in steps if not s["ok"]), ""), **use,
                })
                done += 1
                print(f"[{done}/{total}] {task['id']} / {name} / {rep}: {'geslaagd' if passed else 'gezakt'}, "
                      f"{use['turns']} beurten, ${use['cost_usd']}")
    return report(profile, label)


def _num(value) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def report(profile: dict, label: str | None = None) -> int:
    rows = [r for r in read_ledger("evals.csv") if r["project"] == profile["name"]]
    if not rows:
        print("Nog geen metingen.")
        return 2
    label = label or rows[-1]["label"]
    rows = [r for r in rows if r["label"] == label]
    variants = sorted({r["variant"] for r in rows})
    print(f"\nMeting '{label}' ({len(rows)} runs)\n")
    print(f"{'variant':<14}{'runs':>5}{'geslaagd':>10}{'$ per run':>11}{'$ per geslaagde':>17}{'beurten':>9}{'sec':>7}")
    per_task = {}
    for name in variants:
        mine = [r for r in rows if r["variant"] == name]
        passed = sum(int(r["passed"]) for r in mine)
        cost = sum(_num(r["cost_usd"]) for r in mine)
        per_solved = f"{cost / passed:.3f}" if passed else "-"
        print(f"{name:<14}{len(mine):>5}{passed / len(mine):>9.0%} {cost / len(mine):>10.3f}{per_solved:>17}"
              f"{statistics.mean(_num(r['turns']) for r in mine):>9.1f}"
              f"{statistics.mean(_num(r['seconds']) for r in mine):>7.0f}")
        for task in {r["task"] for r in mine}:
            runs = [r for r in mine if r["task"] == task]
            per_task[(name, task)] = (statistics.mean(int(r["passed"]) for r in runs),
                                      statistics.mean(_num(r["cost_usd"]) for r in runs))
    base = variants[0] if "basis" not in variants else "basis"
    for name in variants:
        if name == base:
            continue
        tasks = sorted({t for (v, t) in per_task if v == name} & {t for (v, t) in per_task if v == base})
        if len(tasks) < 2:
            continue
        d_pass = [per_task[(name, t)][0] - per_task[(base, t)][0] for t in tasks]
        d_cost = [per_task[(name, t)][1] - per_task[(base, t)][1] for t in tasks]

        def spread(diffs):
            return 1.96 * statistics.stdev(diffs) / len(diffs) ** 0.5

        print(f"\n{name} tegenover {base}, gepaard over {len(tasks)} taken:")
        print(f"  slagingskans: {statistics.mean(d_pass):+.0%} (95%-marge ±{spread(d_pass):.0%}); "
              f"beter op {sum(d > 0 for d in d_pass)}, slechter op {sum(d < 0 for d in d_pass)} taken")
        print(f"  kosten per run: {statistics.mean(d_cost):+.3f} $ (95%-marge ±{spread(d_cost):.3f})")
    print("\nEen verschil telt pas als het buiten de marge valt. Met minder dan ongeveer 30 taken is de marge op de "
          "slagingskans groot; kijk dan vooral naar kosten per geslaagde taak.")
    return 0
