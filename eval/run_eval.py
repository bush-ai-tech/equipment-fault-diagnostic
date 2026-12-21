"""Evaluate detection and diagnosis on simulated faults.

Thresholds were tuned on seeds 0-19 only. This script runs held-out seeds
(default 1000+) that were never used during development.

    python eval/run_eval.py --runs 10 --out eval/results
"""

from __future__ import annotations

import argparse
import json
import statistics
from collections import defaultdict
from pathlib import Path

from faultdiag.detector import MachineDetector
from faultdiag.machines import MACHINE_TYPES, all_fault_codes
from faultdiag.offline import run_scenario
from faultdiag.simulator import random_scenario


def pct(a: int, b: int) -> str:
    return f"{a}/{b} ({100 * a / b:.0f}%)" if b else "n/a"


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--runs", type=int, default=10, help="runs per fault type and per normal machine")
    p.add_argument("--seed0", type=int, default=1000)
    p.add_argument("--out", default="eval/results")
    args = p.parse_args()

    rows, per_fault = [], defaultdict(lambda: defaultdict(int))
    for kind in MACHINE_TYPES:
        for fault in all_fault_codes(kind) + [None]:
            n = args.runs * (3 if fault is None else 1)
            for i in range(n):
                sc = random_scenario(f"{kind}-{i}", kind, args.seed0 + i, fault)
                res = run_scenario(sc)
                rows.append({
                    "kind": kind, "fault": fault, "seed": sc.seed, "severity": sc.severity,
                    "onset": sc.onset, "ramp": sc.ramp, "stuck_sensor": sc.stuck_sensor,
                    "detected": res.detected, "opened_seq": res.incident.opened_seq if res.incident else None,
                    "delay_s": res.delay, "top1": res.top,
                    "top3": [c.code for c in res.candidates[:3]],
                    "confidence": res.candidates[0].confidence if res.candidates else None,
                    "trigger": res.incident.trigger if res.incident else None,
                })

    faults = [r for r in rows if r["fault"]]
    normal = [r for r in rows if not r["fault"]]
    caught = [r for r in faults if r["detected"] and r["delay_s"] >= 0]
    early = [r for r in faults if r["detected"] and r["delay_s"] < 0]
    top1 = [r for r in caught if r["top1"] == r["fault"]]
    top3 = [r for r in caught if r["fault"] in r["top3"]]
    false_alarms = [r for r in normal if r["detected"]]
    delays = sorted(r["delay_s"] for r in caught)
    mild = [r for r in faults if r["severity"] < 0.7]
    mild_ok = [r for r in mild if r in top1]

    summary = {
        "fault_runs": len(faults),
        "normal_runs": len(normal),
        "detected_after_onset": len(caught),
        "correct_top1": len(top1),
        "correct_in_top3": len(top3),
        "alarm_before_onset": len(early),
        "false_alarms_on_normal_runs": len(false_alarms),
        "median_detection_delay_s": statistics.median(delays) if delays else None,
        "p90_detection_delay_s": delays[int(0.9 * (len(delays) - 1))] if delays else None,
        "mild_faults": len(mild),
        "mild_faults_correct_top1": len(mild_ok),
    }
    for r in faults:
        f = per_fault[r["fault"] if r["fault"] != "sensor_stuck" else f"sensor_stuck ({r['kind']})"]
        f["runs"] += 1
        f["detected"] += r["detected"] and r["delay_s"] >= 0
        f["top1"] += r["detected"] and r["delay_s"] >= 0 and r["top1"] == r["fault"]

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "runs.json").write_text(json.dumps(rows, indent=1))
    (out / "summary.json").write_text(json.dumps(summary, indent=2))

    lines = [
        "# Evaluation results", "",
        f"Held-out seeds {args.seed0}+ ({args.runs} runs per fault type; thresholds tuned on seeds 0-19 only).",
        "Each run: 600 s of 1 Hz telemetry, fault onset at a random time between 200 s and 330 s,",
        "ramp 60-200 s, severity 0.4-1.0 of full effect. Normal runs include ambient drift and load changes.", "",
        "| Metric | Result |", "|---|---|",
        f"| Faults detected (after onset) | {pct(len(caught), len(faults))} |",
        f"| Correct fault ranked first | {pct(len(top1), len(faults))} |",
        f"| Correct fault in top 3 | {pct(len(top3), len(faults))} |",
        f"| Mild faults (severity < 0.7) ranked first | {pct(len(mild_ok), len(mild))} |",
        f"| False alarms on normal runs | {pct(len(false_alarms), len(normal))} |",
        f"| Alarms raised before the fault started | {len(early)} |",
        f"| Detection delay after onset, median / p90 | {summary['median_detection_delay_s']} s / {summary['p90_detection_delay_s']} s |",
        f"| Onset to diagnosis shown to operator, median | {summary['median_detection_delay_s'] + MachineDetector.EVIDENCE_WINDOW} s "
        f"(detection + {MachineDetector.EVIDENCE_WINDOW} s evidence window) |",
        "", "## Per fault", "", "| Fault | Runs | Detected | Ranked first |", "|---|---|---|---|",
    ]
    for code, f in sorted(per_fault.items()):
        lines.append(f"| {code} | {f['runs']} | {f['detected']} | {f['top1']} |")
    misses = [r for r in faults if r not in top1]
    if misses:
        lines += ["", "## Misses and misdiagnoses", "", "| Fault | Seed | Severity | Detected | Ranked first |",
                  "|---|---|---|---|---|"]
        for r in misses:
            lines.append(f"| {r['fault']} ({r['kind']}) | {r['seed']} | {r['severity']} | "
                         f"{'yes' if r['detected'] else 'no'} | {r['top1'] or '-'} |")
    (out / "RESULTS.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
