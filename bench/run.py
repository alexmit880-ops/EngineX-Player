"""bench run: реестр проверок, results.json + report.md, код выхода.

Использование:
    python -m bench run --suite audio|video|subs|reliability|perf|all
        [--quick] [--only A1,A2] [--hw]
Код возврата не ноль при любом FAIL.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime

from bench.context import Ctx, REPORTS, ROOT
from bench.gen.materials import ensure


def _git_commit() -> str:
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            cwd=str(ROOT),
            timeout=30,
        )
        return (proc.stdout or "").strip()
    except Exception:
        return "unknown"


def _env_header(ctx: Ctx) -> dict:
    def first_line(cmd: list[str]) -> str:
        try:
            proc = ctx.run(cmd, timeout=60)
            out = (proc.stdout or proc.stderr or "").strip().splitlines()
            return out[0] if out else ""
        except Exception as exc:  # noqa: BLE001
            return f"n/a ({exc})"

    return {
        "commit": _git_commit(),
        "python": sys.version.split()[0],
        "mpv": first_line([ctx.mpv, "--version"]),
        "ffmpeg": first_line([ctx.ffmpeg, "-version"]),
        "ffprobe": first_line([ctx.ffprobe, "-version"]),
        "generated_at": datetime.now().isoformat(timespec="seconds"),
    }


def _load_checks(suite: str):
    from bench.suites import (
        audio,
        dub,
        loudness,
        perf,
        reliability,
        subs,
        video,
        videoenh,
    )

    modules = {
        "audio": audio,
        "dub": dub,
        "loudness": loudness,
        "videoenh": videoenh,
        "video": video,
        "subs": subs,
        "reliability": reliability,
        "perf": perf,
    }
    if suite == "all":
        out = []
        for mod in modules.values():
            out.extend(mod.CHECKS)
        return out
    return list(modules[suite].CHECKS)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m bench")
    sub = parser.add_subparsers(dest="cmd")
    runp = sub.add_parser("run")
    runp.add_argument(
        "--suite",
        default="all",
        choices=[
            "audio",
            "video",
            "subs",
            "reliability",
            "perf",
            "dub",
            "loudness",
            "videoenh",
            "all",
        ],
    )
    runp.add_argument("--quick", action="store_true")
    runp.add_argument("--only", default="")
    runp.add_argument("--hw", action="store_true")
    soakp = sub.add_parser("soak")
    soakp.add_argument("--minutes", type=float, default=60.0)
    p1p = sub.add_parser("p1")
    p1p.add_argument("--hours", type=float, default=2.0)
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])
    if args.cmd == "soak":
        from bench.suites.perf import app_soak

        ctx = Ctx()
        ensure(ctx)
        record = app_soak(ctx, minutes=args.minutes)
        print(f"{record['status']} SOAK {record['measured']}")
        return 1 if record["status"] == "FAIL" else 0
    if args.cmd == "p1":
        from bench.suites.perf import p1_long

        ctx = Ctx()
        ensure(ctx)
        record = p1_long(ctx, hours=args.hours)
        print(f"{record['status']} P1 {record['measured']}")
        return 1 if record["status"] == "FAIL" else 0
    if args.cmd != "run":
        parser.print_help()
        return 2

    only = {x.strip().upper() for x in args.only.split(",") if x.strip()}
    ctx = Ctx(quick=args.quick, hw=args.hw)
    ensure(ctx)

    checks = [
        (cid, title, fn)
        for cid, title, fn in _load_checks(args.suite)
        if not only or cid.upper() in only
    ]
    results: list[dict] = []
    for cid, _title, fn in checks:
        try:
            record = fn(ctx)
        except Exception as exc:  # noqa: BLE001 - проверка обязана дать статус, не падать молча
            import traceback

            record = {
                "id": cid,
                "title": _title,
                "status": "INCONCLUSIVE",
                "level": "MEASURED",
                "measured": f"{type(exc).__name__}: {exc}",
                "threshold": "",
                "unit": "",
                "command": "",
                "artifacts": [],
                "notes": traceback.format_exc(limit=3),
                "classification": "UNKNOWN",
            }
        results.append(record)
        print(f"{record['status']:13s} {record['id']:4s} {record['title']}")

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    outdir = REPORTS / stamp
    outdir.mkdir(parents=True, exist_ok=True)
    payload = {"environment": _env_header(ctx), "results": results}
    (outdir / "results.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    counts: dict[str, int] = {}
    for r in results:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    lines = [
        f"# EngineX Player bench report {stamp}",
        "",
        f"Коммит приложения: `{payload['environment']['commit']}`",
        f"mpv: {payload['environment']['mpv']}",
        f"ffmpeg: {payload['environment']['ffmpeg']}",
        "",
        "## Сводка",
        "",
        f"Всего проверок: {len(results)}; "
        + ", ".join(f"{k}: {v}" for k, v in sorted(counts.items())),
        "",
        "## Результаты",
        "",
        "| ID | Проверка | Статус | Уровень | Измерение | Порог |",
        "|---|---|---|---|---|---|",
    ]
    for r in results:
        measured = str(r.get("measured", "")).replace("|", "/")
        lines.append(
            f"| {r['id']} | {r['title']} | {r['status']} | {r.get('level', '')} | {measured} | {r.get('threshold', '')} |"
        )
    lines += ["", "## Заметки по проверкам", ""]
    for r in results:
        if r.get("notes"):
            lines.append(f"### {r['id']} {r['title']} — {r['status']}")
            lines.append("")
            lines.append(str(r["notes"]))
            lines.append("")
    lines += [
        "## Реестр находок",
        "",
        "(заполняется по итогам прогона - см. bench/report/NOTES.md)",
        "",
        "## Топ-10 улучшений",
        "",
        "(см. bench/report/NOTES.md)",
        "",
    ]
    (outdir / "report.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"\nОтчёт: {outdir}")
    print("Сводка: " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    return 1 if counts.get("FAIL") else 0


if __name__ == "__main__":
    raise SystemExit(main())
