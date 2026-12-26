"""Generate the synthetic test dataset (NOT real patients) and verify each case's intent.

Each case is designed to exercise one path of the protocol algorithm. After generating the
readings, the protocol's own reference calculator is run on the case and the intended
properties are asserted, so a case can never silently test something other than what its
label says. Deterministic: same seed -> byte-identical files.

    python scripts/make_synthetic_dataset.py            # writes datasets/synthetic_v1/
"""

from __future__ import annotations

import json
import random
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from abpm_rag import provenance as pv  # noqa: E402

DATASET_ID = "synthetic_v1"
SEED = 20261226
OUT = ROOT / "datasets" / DATASET_ID
CALC = ROOT / "protocol" / "v1.0" / "reference_calculator.py"


def times(start_h=8, n=48, step_min=30):
    out, m = [], start_h * 60
    for _ in range(n):
        out.append(f"{(m // 60) % 24:02d}:{m % 60:02d}")
        m += step_min
    return out


def in_window(t, start, end):
    """Is clock time t inside [start, end) where the window may cross midnight?"""
    f = lambda s: int(s[:2]) * 60 + int(s[3:])
    t, s, e = f(t), f(start), f(end)
    return s <= t < e if s < e else (t >= s or t < e)


def make_case(code, *, rng, age, sex, treated, rhythm, office, sleep, awake_bp, asleep_bp,
              surge=8, valid_flags=True, invalid_awake=(), invalid_asleep_count=0, extra=None):
    win = next(v for k, v in sleep.items() if v)           # highest-priority available source
    readings, asleep_idx = [], []
    for i, t in enumerate(times()):
        asleep = in_window(t, win["sleep_start"], win["sleep_end"])
        base = asleep_bp if asleep else awake_bp
        s = base[0] + rng.randint(-6, 6)
        d = base[1] + rng.randint(-4, 4)
        if not asleep and in_window(t, win["sleep_end"], f"{(int(win['sleep_end'][:2]) + 2) % 24:02d}{win['sleep_end'][2:]}"):
            s += surge
        hr = (60 if asleep else 72) + rng.randint(-5, 5)
        rd = {"time": t, "sbp": s, "dbp": d, "hr": hr}
        if valid_flags:
            rd["valid"] = i not in invalid_awake
        readings.append(rd)
        if asleep:
            asleep_idx.append(i)
    for i in asleep_idx[:invalid_asleep_count]:
        readings[i]["valid"] = False
    for i, patch in (extra or {}).items():
        readings[i].update(patch)
    return {
        "report_code": code,
        "patient": {"age": age, "sex": sex, "on_antihypertensive_treatment": treated, "rhythm": rhythm,
                    "office_bp": office},
        "sleep_data": {"actigraphy": sleep.get("actigraphy"), "position": sleep.get("position"),
                       "diary": sleep.get("diary")},
        "expected_readings": 48,
        "artifact_reported": False,
        "readings": readings,
        "device_summary": {"note": "not provided"},
    }


DIARY = {"diary": {"sleep_start": "23:00", "sleep_end": "06:30"}}

CASES = [
    ("SYN-01", "White-coat hypertension: dipper, normal ABPM, high office BP, untreated",
     dict(age=48, sex="female", treated=False, rhythm="sinus", office={"sbp": 154, "dbp": 95}, sleep=DIARY,
          awake_bp=(124, 77), asleep_bp=(107, 63)),
     lambda r: r["item11_white_coat"]["result"] == "yes" and r["item10_dipping"]["result"] == "dipper"
     and r["item16_certainty"]["level"] == "definite"),
    ("SYN-02", "Reverse dipper with nocturnal hypertension: both high-risk flags",
     dict(age=67, sex="male", treated=False, rhythm="sinus", office={"sbp": 152, "dbp": 92}, sleep=DIARY,
          awake_bp=(131, 80), asleep_bp=(139, 85), surge=0),
     lambda r: set(r["item15_high_risk_flags"]["flags"]) == {"reverse_dipper", "nocturnal_hypertension"}),
    ("SYN-03", "Masked uncontrolled hypertension: treated, office < 140/90, ABPM high",
     dict(age=59, sex="male", treated=True, rhythm="sinus", office={"sbp": 128, "dbp": 79}, sleep=DIARY,
          awake_bp=(143, 90), asleep_bp=(125, 75)),
     lambda r: r["item12_masked"]["result"] == "yes" and r["item12_masked"]["treated_label"] is True),
    ("SYN-04", "Borderline: awake mean within 2 mmHg of 135 -> certainty probable",
     dict(age=52, sex="female", treated=False, rhythm="sinus", office={"sbp": 147, "dbp": 86}, sleep=DIARY,
          awake_bp=(135, 80), asleep_bp=(112, 64)),
     lambda r: r["item16_certainty"]["level"] == "probable"),
    ("SYN-05", "Inadequate study: fewer than 7 valid asleep readings -> stop at Step 0",
     dict(age=61, sex="male", treated=False, rhythm="sinus", office={"sbp": 145, "dbp": 91}, sleep=DIARY,
          awake_bp=(138, 86), asleep_bp=(122, 72), invalid_asleep_count=9),
     lambda r: r["item01_adequacy"]["result"] == "inadequate"),
    ("SYN-06", "No device validity flags (plausibility rule, one implausible reading); actigraphy and diary "
               "disagree (actigraphy must win); no office BP -> phenotypes not assessable",
     dict(age=44, sex="female", treated=False, rhythm="sinus", office=None,
          sleep={"actigraphy": {"sleep_start": "00:00", "sleep_end": "07:00"},
                 "diary": {"sleep_start": "22:30", "sleep_end": "06:00"}},
          awake_bp=(137, 87), asleep_bp=(118, 69), valid_flags=False, extra={5: {"sbp": 262, "dbp": 120}}),
     lambda r: r["item02_sleep_window"]["source"] == "actigraphy" and r["item11_white_coat"]["result"] == "not_assessable"
     and r["item01_adequacy"]["valid_percent"] < 100),
    ("SYN-07", "Atrial fibrillation (non-sinus rhythm) -> certainty needs_further_review",
     dict(age=72, sex="male", treated=True, rhythm="atrial fibrillation", office={"sbp": 138, "dbp": 84}, sleep=DIARY,
          awake_bp=(129, 78), asleep_bp=(117, 68)),
     lambda r: r["item16_certainty"]["level"] == "needs_further_review"),
]


def reference(report: dict) -> dict:
    tmp = OUT / "_tmp_report.json"
    tmp.write_text(json.dumps(report), encoding="utf-8")
    try:
        p = subprocess.run([sys.executable, str(CALC), str(tmp), "--bpv-cutoff", "15", "--surge-cutoff", "55"],
                           capture_output=True, text=True, encoding="utf-8", check=True,
                           env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8"})
    finally:
        tmp.unlink(missing_ok=True)
    return json.loads(p.stdout)


def main():
    (OUT / "reports").mkdir(parents=True, exist_ok=True)
    rng = random.Random(SEED)
    manifest_cases = []
    for code, intent, kw, check in CASES:
        report = make_case(code, rng=rng, **kw)
        ref = reference(report)
        if not check(ref):
            raise SystemExit(f"{code} does not satisfy its intent ({intent}).\nReference: "
                             f"{json.dumps({k: ref[k] for k in ref if k.startswith('item')}, ensure_ascii=False)[:1500]}")
        path = OUT / "reports" / f"{code}.json"
        path.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        manifest_cases.append({"report_code": code, "intent": intent, "file": f"reports/{code}.json",
                               "sha256": pv.sha256_file(path)})
        print(f"OK {code}: {intent}")
    manifest = {
        "dataset_id": DATASET_ID,
        "kind": "SYNTHETIC — generated test cases, not patient data",
        "generator": pv.file_record(Path(__file__)),
        "seed": SEED,
        "intent_checked_with": pv.file_record(CALC),
        "cases": manifest_cases,
    }
    pv.write_json(OUT / "dataset.json", manifest)
    print(f"wrote {len(manifest_cases)} cases to {OUT}")


if __name__ == "__main__":
    main()
