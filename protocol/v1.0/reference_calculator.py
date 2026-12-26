#!/usr/bin/env python3
"""
Reference calculator for the ABPM-RAG study, Protocol v1.0.

It applies Steps 0-7 of the decision algorithm exactly as written in
01_system_prompt_EN.md and prints Items 1-16 as JSON. Item 17 (the Persian
summary) is left empty, and the citations are set to ["PROTOCOL"].

Uses:
  - checking the model's arithmetic report by report (means, dip%, wSD, surge);
  - building the expected output of the few-shot examples;
  - the pilot phase, for setting the BPV and surge cut-offs.

Run:
  python3 06_reference_calculator.py input.json --bpv-cutoff 15 --surge-cutoff 55
(The cut-off values above are only examples; use the numbers fixed after the pilot.)
"""
import argparse
import json
import statistics
import sys
from datetime import datetime, timedelta

TH = {  # ESH 2023, binding (Section 4)
    "24h": (130, 80), "awake": (135, 85), "asleep": (120, 70), "office": (140, 90),
}
MARGIN_BP = 2.0    # mmHg, certainty rule
MARGIN_DIP = 1.0   # percentage points, certainty rule


def r1(x):
    return None if x is None else round(x + 0.0, 1)


def parse_t(s, base_date):
    """Accepts 'HH:MM' or ISO 'YYYY-MM-DDTHH:MM'."""
    if "T" in s or "-" in s:
        return datetime.fromisoformat(s)
    h, m = map(int, s.split(":"))
    return base_date.replace(hour=h, minute=m)


def is_valid(rd):
    if rd.get("valid") is not None:
        return bool(rd["valid"])
    s, d = rd["sbp"], rd["dbp"]
    return not (s < 70 or s > 250 or d < 40 or d > 150 or s <= d)


def htn(pair, key):
    s, d = pair
    if s is None or d is None:
        return "not_determinable"
    ts, td = TH[key]
    return "yes" if (s >= ts or d >= td) else "no"


def near(pair, key):
    s, d = pair
    ts, td = TH[key]
    return (s is not None and abs(s - ts) <= MARGIN_BP) or (d is not None and abs(d - td) <= MARGIN_BP)


def dip_class(dip):
    if dip is None:
        return "not_determinable"
    if dip < 0:
        return "reverse_dipper"
    if dip < 10:
        return "non_dipper"
    if dip < 20:
        return "dipper"
    return "extreme_dipper"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("input")
    ap.add_argument("--bpv-cutoff", type=float, required=True)
    ap.add_argument("--surge-cutoff", type=float, required=True)
    a = ap.parse_args()

    data = json.load(open(a.input, encoding="utf-8"))
    P = ["PROTOCOL"]
    out = {"report_code": data["report_code"], "protocol_version": "1.0"}

    # ---- Step 1: sleep window (needed for Step 0 counts) ----
    sd = data.get("sleep_data", {})
    src = next((k for k in ("actigraphy", "position", "diary") if sd.get(k)), "none")
    readings = data.get("readings", [])
    first = readings[0]["time"] if readings else "00:00"
    base = datetime.fromisoformat(first) if ("T" in first) else datetime(2000, 1, 1)

    # place readings on a continuous timeline (handles crossing midnight)
    times, prev = [], None
    for rd in readings:
        t = parse_t(rd["time"], base)
        if prev and t < prev:
            t += timedelta(days=1) * ((prev - t).days + 1)
        times.append(t)
        prev = t

    ss = se = None
    if src != "none":
        s_start, s_end = sd[src]["sleep_start"], sd[src]["sleep_end"]
        # sleep start = first occurrence after recording start; end = next occurrence after start
        ss = parse_t(s_start, base)
        while times and ss < times[0]:
            ss += timedelta(days=1)
        se = parse_t(s_end, base)
        while se <= ss:
            se += timedelta(days=1)
        out["item02_sleep_window"] = {"source": src, "sleep_start": s_start[-5:], "sleep_end": s_end[-5:], "citations": P}
    else:
        out["item02_sleep_window"] = {"source": "none", "sleep_start": None, "sleep_end": None, "citations": P}

    valid = [(t, rd) for t, rd in zip(times, readings) if is_valid(rd)]
    asleep = [(t, rd) for t, rd in valid if ss and ss <= t < se]
    awake = [(t, rd) for t, rd in valid if not (ss and ss <= t < se)]

    # ---- Step 0: adequacy ----
    exp = data.get("expected_readings") or len(readings) or 1
    vp = 100 * len(valid) / exp
    artifact = bool(data.get("artifact_reported", False))
    adequate = vp >= 70 and len(awake) >= 20 and len(asleep) >= 7 and src != "none"
    reasons = []
    if vp < 70: reasons.append("valid readings < 70%")
    if len(awake) < 20: reasons.append("< 20 valid awake readings")
    if len(asleep) < 7: reasons.append("< 7 valid asleep readings")
    if src == "none": reasons.append("no sleep-timing source")
    out["item01_adequacy"] = {
        "valid_percent": r1(vp), "valid_awake": len(awake), "valid_asleep": len(asleep),
        "artifact": artifact, "sleep_source_available": src != "none",
        "result": "adequate" if adequate else "inadequate",
        "reason": "; ".join(reasons) or None, "citations": P,
    }

    nd = {"result": "not_determinable", "citations": P}
    if not adequate:
        for k in ("item03_mean_24h", "item04_mean_awake", "item05_mean_asleep"):
            out[k] = {"sbp": None, "dbp": None}
        out["item06_dip_percent_sbp"] = None
        for k in ("item07_htn_24h", "item08_htn_awake", "item09_htn_asleep", "item10_dipping"):
            out[k] = dict(nd)
        tl = bool(data["patient"].get("on_antihypertensive_treatment"))
        for k in ("item11_white_coat", "item12_masked"):
            out[k] = {"result": "not_determinable", "treated_label": tl, "citations": P}
        out["item13_bpv"] = {"sd_awake": None, "sd_asleep": None, "hours_awake": None, "hours_asleep": None,
                             "wsd_sbp": None, "category": "not_determinable", "citations": P}
        out["item14_morning_surge"] = {"post_wake_mean_sbp": None, "sleep_trough_sbp": None, "surge_mmhg": None,
                                       "category": "not_determinable", "citations": P}
        out["item15_high_risk_flags"] = {"flags": ["none"], "other_description": None, "citations": P}
        out["item16_certainty"] = {"level": "needs_further_review", "reason": "study inadequate: " + out["item01_adequacy"]["reason"]}
        out["item17_summary_fa"] = ["", "", ""]
        json.dump(out, sys.stdout, ensure_ascii=False, indent=2)
        return

    # ---- Step 2: means (unrounded for decisions; round only at output) ----
    m = lambda xs, k: statistics.fmean(rd[k] for _, rd in xs)
    m24 = (m(valid, "sbp"), m(valid, "dbp"))
    maw = (m(awake, "sbp"), m(awake, "dbp"))
    msl = (m(asleep, "sbp"), m(asleep, "dbp"))
    dip = 100 * (maw[0] - msl[0]) / maw[0]
    out["item03_mean_24h"] = {"sbp": r1(m24[0]), "dbp": r1(m24[1])}
    out["item04_mean_awake"] = {"sbp": r1(maw[0]), "dbp": r1(maw[1])}
    out["item05_mean_asleep"] = {"sbp": r1(msl[0]), "dbp": r1(msl[1])}
    out["item06_dip_percent_sbp"] = r1(dip)

    # ---- Step 3 ----
    h24, haw, hsl = htn(m24, "24h"), htn(maw, "awake"), htn(msl, "asleep")
    out["item07_htn_24h"] = {"result": h24, "citations": P}
    out["item08_htn_awake"] = {"result": haw, "citations": P}
    out["item09_htn_asleep"] = {"result": hsl, "citations": P}
    dc = dip_class(dip)
    out["item10_dipping"] = {"result": dc, "citations": P}

    # ---- Step 4 ----
    tl = bool(data["patient"].get("on_antihypertensive_treatment"))
    ob = data["patient"].get("office_bp")
    any_abpm = "yes" in (h24, haw, hsl)
    if not ob:
        wc = mh = "not_assessable"
        office_near = False
    else:
        office_high = htn((ob["sbp"], ob["dbp"]), "office") == "yes"
        wc = "yes" if (office_high and not any_abpm) else "no"
        mh = "yes" if (not office_high and any_abpm) else "no"
        office_near = near((ob["sbp"], ob["dbp"]), "office")
    out["item11_white_coat"] = {"result": wc, "treated_label": tl, "citations": P}
    out["item12_masked"] = {"result": mh, "treated_label": tl, "citations": P}

    # ---- Step 5: BPV ----
    h_sleep = (se - ss).total_seconds() / 3600
    h_total = (times[-1] - times[0]).total_seconds() / 3600 if times else 24
    h_total = max(h_total, h_sleep)  # recording span
    h_awake = h_total - h_sleep
    if len(awake) >= 3 and len(asleep) >= 3:
        sda = statistics.stdev(rd["sbp"] for _, rd in awake)
        sds = statistics.stdev(rd["sbp"] for _, rd in asleep)
        wsd = (sda * h_awake + sds * h_sleep) / (h_awake + h_sleep)
        cat = "high" if wsd >= a.bpv_cutoff else "normal"
    else:
        sda = sds = wsd = None
        cat = "not_determinable"
    out["item13_bpv"] = {"sd_awake": r1(sda), "sd_asleep": r1(sds), "hours_awake": r1(h_awake),
                         "hours_asleep": r1(h_sleep), "wsd_sbp": r1(wsd), "category": cat, "citations": P}

    # ---- Step 6: morning surge ----
    post = [rd["sbp"] for t, rd in valid if se <= t < se + timedelta(hours=2)]
    troughs = []
    for t0, _ in asleep:
        win = [rd["sbp"] for t, rd in asleep if t0 <= t < t0 + timedelta(minutes=60)]
        troughs.append(statistics.fmean(win))
    if len(post) >= 2 and troughs:
        pm, tr = statistics.fmean(post), min(troughs)
        surge = pm - tr
        scat = "high" if surge >= a.surge_cutoff else "normal"
    else:
        pm = tr = surge = None
        scat = "not_determinable"
    out["item14_morning_surge"] = {"post_wake_mean_sbp": r1(pm), "sleep_trough_sbp": r1(tr),
                                   "surge_mmhg": r1(surge), "category": scat, "citations": P}

    # ---- Step 7 ----
    flags = []
    if dc == "reverse_dipper": flags.append("reverse_dipper")
    if hsl == "yes": flags.append("nocturnal_hypertension")
    out["item15_high_risk_flags"] = {"flags": flags or ["none"], "other_description": None, "citations": P}

    rhythm = (data["patient"].get("rhythm") or "sinus").lower()
    reasons = []
    if vp < 75: reasons.append("valid readings < 75%")
    if len(asleep) < 10: reasons.append("< 10 valid asleep readings")
    if artifact: reasons.append("artifact reported")
    if rhythm not in ("sinus", "normal"): reasons.append("non-sinus rhythm")
    if reasons:
        lvl = "needs_further_review"
    else:
        borderline = [n for n, pair, key in (("24h", m24, "24h"), ("awake", maw, "awake"), ("asleep", msl, "asleep"))
                      if near(pair, key)]
        if office_near: borderline.append("office")
        if any(abs(dip - c) <= MARGIN_DIP for c in (0, 10, 20)): borderline.append("dip%")
        if borderline:
            lvl, reasons = "probable", ["value within margin of threshold: " + ", ".join(borderline)]
        else:
            lvl, reasons = "definite", ["all decisive values clear of thresholds"]
    out["item16_certainty"] = {"level": lvl, "reason": "; ".join(reasons)}
    out["item17_summary_fa"] = ["", "", ""]
    json.dump(out, sys.stdout, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
