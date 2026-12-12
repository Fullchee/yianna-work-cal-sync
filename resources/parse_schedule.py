#!/usr/bin/env python3
"""
Parse the Biochemistry Schedule workbook into a flat list of calendar events.

Input:  .xlsx (all tabs)  OR  .csv exports (one tab each)
Output: events.json

Stdlib only. No pip installs.
"""

import argparse
import csv
import json
import os
import re
import sys
import zipfile
from datetime import date, datetime, timedelta
from xml.etree import ElementTree as ET

M = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS = {"m": M, "r": R}

MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun",
     "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}

WEEKDAYS = {w: i for i, w in enumerate(
    ["mon", "tue", "wed", "thu", "fri", "sat", "sun"])}


# ---------------------------------------------------------------- xlsx reader

def _col_index(ref):
    """'AB12' -> 27 (0-based column index)."""
    letters = re.match(r"([A-Z]+)", ref).group(1)
    n = 0
    for ch in letters:
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def _serial_to_date(n):
    """Excel 1900 date serial -> date."""
    return date(1899, 12, 30) + timedelta(days=int(n))


def read_xlsx(path):
    """Return {sheet_name: [[cell, ...], ...]}."""
    zf = zipfile.ZipFile(path)

    shared = []
    if "xl/sharedStrings.xml" in zf.namelist():
        root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
        for si in root.findall("m:si", NS):
            shared.append("".join(t.text or "" for t in si.iter("{%s}t" % M)))

    # Which cell style indexes represent dates?
    date_styles = set()
    if "xl/styles.xml" in zf.namelist():
        sroot = ET.fromstring(zf.read("xl/styles.xml"))
        custom = {}
        for nf in sroot.iter("{%s}numFmt" % M):
            custom[int(nf.get("numFmtId"))] = nf.get("formatCode", "") or ""
        cellxfs = sroot.find("m:cellXfs", NS)
        if cellxfs is not None:
            for i, xf in enumerate(cellxfs.findall("m:xf", NS)):
                nid = int(xf.get("numFmtId", "0"))
                if 14 <= nid <= 22 or 45 <= nid <= 47:
                    date_styles.add(i)
                    continue
                fmt = custom.get(nid, "").lower()
                if fmt and re.search(r"[dy]", fmt) and re.search(r"[my]", fmt):
                    date_styles.add(i)

    # sheet name -> worksheet path
    wb = ET.fromstring(zf.read("xl/workbook.xml"))
    rels = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
    rid2target = {
        rel.get("Id"): rel.get("Target")
        for rel in rels if rel.get("Id")
    }
    sheets = {}
    for sh in wb.iter("{%s}sheet" % M):
        name = sh.get("name")
        rid = sh.get("{%s}id" % R)
        target = rid2target.get(rid, "")
        if target.startswith("/"):
            target = target.lstrip("/")
        elif not target.startswith("xl/"):
            target = "xl/" + target
        sheets[name] = target

    out = {}
    for name, target in sheets.items():
        if target not in zf.namelist():
            continue
        root = ET.fromstring(zf.read(target))
        rows = []
        for row in root.iter("{%s}row" % M):
            cells = []
            for c in row.findall("m:c", NS):
                idx = _col_index(c.get("r", "A1"))
                while len(cells) < idx:
                    cells.append("")
                t = c.get("t")
                val = ""
                if t == "inlineStr":
                    is_ = c.find("m:is", NS)
                    if is_ is not None:
                        val = "".join(x.text or "" for x in is_.iter("{%s}t" % M))
                elif t == "s":
                    v = c.find("m:v", NS)
                    if v is not None and v.text is not None:
                        si = int(v.text)
                        val = shared[si] if si < len(shared) else ""
                else:
                    v = c.find("m:v", NS)
                    if v is not None and v.text is not None:
                        s = c.get("s")
                        if s is not None and int(s) in date_styles:
                            try:
                                val = _serial_to_date(float(v.text))
                            except ValueError:
                                val = v.text
                        else:
                            val = v.text
                cells.append(val)
            rows.append(cells)
        out[name] = rows
    return out


def read_csv(path):
    with open(path, encoding="utf-8-sig", newline="") as fh:
        return [row for row in csv.reader(fh)]


# ------------------------------------------------------------ value detection

def norm(v):
    if isinstance(v, (date, datetime)):
        return v.date() if isinstance(v, datetime) else v
    if v is None:
        return ""
    return str(v).replace("\xa0", " ").strip()


def parse_day_header(v):
    """
    Recognise a single-day column header.
    Returns (date_obj_partial) as (month, day) or None.
    Accepts: '25-Jul', 'Jul 25', '25 Jul', '1-Sep', real dates, 'Sat'/'Sun'.
    """
    if isinstance(v, date):
        return ("abs", v)
    s = norm(v)
    if not s:
        return None
    m = re.fullmatch(r"(\d{1,2})[-/ ]([A-Za-z]{3,})\.?", s)
    if m and m.group(2)[:3].lower() in MONTHS:
        return ("md", MONTHS[m.group(2)[:3].lower()], int(m.group(1)))
    m = re.fullmatch(r"([A-Za-z]{3,})\.?\s+(\d{1,2})", s)
    if m and m.group(1)[:3].lower() in MONTHS:
        return ("md", MONTHS[m.group(1)[:3].lower()], int(m.group(2)))
    return None


def parse_weekend_header(v):
    """'Jan 9-10' -> (month, day_start, day_end)"""
    s = norm(v)
    if not s:
        return None
    m = re.fullmatch(r"([A-Za-z]{3,})\.?\s+(\d{1,2})\s*[-–]\s*(\d{1,2})", s)
    if m and m.group(1)[:3].lower() in MONTHS:
        return (MONTHS[m.group(1)[:3].lower()], int(m.group(2)), int(m.group(3)))
    return None


def weekday_of_header(v):
    s = norm(v).lower()[:3]
    return WEEKDAYS.get(s)


def find_header_row(rows):
    """Row with the most recognisable date headers."""
    best, best_row = 0, None
    for i, row in enumerate(rows):
        hits = sum(1 for c in row
                   if parse_day_header(c) or parse_weekend_header(c))
        if hits > best:
            best, best_row = hits, i
    return (best_row, best) if best >= 3 else (None, 0)


def find_person_row(rows, first, last):
    f, l = first.lower(), last.lower()
    for i, row in enumerate(rows):
        cells = [norm(c).lower() for c in row[:4]]
        if any(c == f or c.startswith(f) for c in cells) and any(
                c == l or c.startswith(l) for c in cells):
            return i
    return None


def infer_year(rows, header_row, sheet_name, fallback):
    """Best-guess the year for a sheet whose date headers carry no year."""
    m = re.search(r"(20\d\d)", sheet_name or "")
    if m:
        return int(m.group(1))

    # 'Posted Jul 24, 2026' style anchor anywhere in the sheet
    anchors = []
    for row in rows:
        for c in row:
            s = norm(c)
            m2 = re.search(r"(20\d\d)", s)
            if m2 and re.search(r"post|post(ed)?", s, re.I):
                anchors.append(int(m2.group(1)))
    if anchors:
        return max(anchors)

    # Weekday row above the dates gives a reliable check
    wd_row = None
    for i in range(max(0, header_row - 2), header_row):
        if sum(1 for c in rows[i] if weekday_of_header(c) is not None) >= 3:
            wd_row = i
            break

    if wd_row is not None:
        best_year, best_score = fallback, -1
        for year in range(fallback - 1, fallback + 4):
            score = 0
            for c, h in zip(rows[wd_row], rows[header_row]):
                wd = weekday_of_header(c)
                if wd is None:
                    continue
                p = parse_day_header(h)
                if not p or p[0] != "md":
                    continue
                _, mo, dy = p
                try:
                    if date(year, mo, dy).weekday() == wd:
                        score += 1
                except ValueError:
                    pass
            if score > best_score:
                best_year, best_score = year, score
        return best_year

    return fallback


# ---------------------------------------------------------------- code lookup

def load_codes(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def split_codes(cell):
    """'A1c+/ECC1' -> ['A1c+', 'ECC1']. 'CC2[t]/SER' -> ['CC2[t]', 'SER']."""
    s = norm(cell)
    if not s:
        return []
    parts = [p.strip() for p in s.split("/") if p.strip()]
    return parts or [s]


def resolve(code, codes):
    """Exact match, then strip [suffix], then case-insensitive. Returns (entry, how)."""
    table = codes["codes"]
    if code in table:
        return table[code], "exact"
    base = re.sub(r"\[[^\]]*\]$", "", code).strip()
    if base in table:
        return table[base], "base"
    low = {k.lower(): v for k, v in table.items()}
    if code.lower() in low:
        return low[code.lower()], "ci"
    if base.lower() in low:
        return low[base.lower()], "ci-base"
    return None, "unmapped"


# ------------------------------------------------------------------- building

def parse_hhmm(s):
    h, m = s.split(":")
    return int(h), int(m)


def build_events(rows, sheet_name, person, codes, fallback_year):
    header_row, hits = find_header_row(rows)
    if header_row is None:
        return [], f"{sheet_name}: no date header row found"

    prow = find_person_row(rows, person[0], person[1])
    if prow is None:
        return [], f"{sheet_name}: no row for {person[0]} {person[1]}"

    year = infer_year(rows, header_row, sheet_name, fallback_year)
    data = rows[prow]
    weekend_expand = codes.get("weekend_expands_to_both_days", True)

    events, notes = [], []
    for col, header in enumerate(rows[header_row]):
        if col >= len(data):
            break
        cell = data[col]
        parts = split_codes(cell)
        if not parts:
            continue

        wk = parse_weekend_header(header)
        if wk:
            month, d1, d2 = wk
            # 'Jan 9-10' -> 2 days, 'Mar 26-29' -> 4 days, 'Jan 31-Feb 1' -> 2 days
            days = []
            if d2 < d1:
                try:
                    end_date = date(year, month + 1, d2)
                except ValueError:
                    continue
            else:
                try:
                    end_date = date(year, month, d2)
                except ValueError:
                    continue
            try:
                cur = date(year, month, d1)
            except ValueError:
                continue
            while cur <= end_date:
                days.append(cur)
                cur += timedelta(days=1)
            if not days:
                continue
            for code in parts:
                entry, how = resolve(code, codes)
                if entry is None:
                    events.append(placeholder(code, days[0], sheet_name, "unmapped"))
                    notes.append(f"{code} (unmapped, {days[0]})")
                    continue
                if entry.get("skip"):
                    continue
                if entry.get("all_day") or not entry.get("start"):
                    events.append(all_day_event(code, days[0], entry, sheet_name))
                    continue
                use_days = days if weekend_expand else days[:1]
                for d in use_days:
                    events.append(timed_event(code, d, entry, sheet_name, how, codes))
            continue

        dh = parse_day_header(header)
        if not dh:
            continue
        if dh[0] == "abs":
            day = dh[1]
        else:
            _, month, dnum = dh
            try:
                day = date(year, month, dnum)
            except ValueError:
                continue

        for code in parts:
            entry, how = resolve(code, codes)
            if entry is None:
                events.append(placeholder(code, day, sheet_name, "unmapped"))
                notes.append(f"{code} (unmapped, {day})")
                continue
            if entry.get("skip"):
                continue
            if entry.get("all_day") or not entry.get("start"):
                events.append(all_day_event(code, day, entry, sheet_name))
            else:
                events.append(timed_event(code, day, entry, sheet_name, how, codes))

    return events, notes


def event_key(day, code):
    return f"{day.isoformat()}|{code}"


def timed_event(code, day, entry, sheet, how, codes):
    sh, sm = parse_hhmm(entry["start"])
    eh, em = parse_hhmm(entry["end"])
    start = datetime(day.year, day.month, day.day, sh, sm)
    end = datetime(day.year, day.month, day.day, eh, em)
    if end <= start:
        end += timedelta(days=1)

    duty = entry.get("duties", "")
    site = entry.get("site", "")
    body = [f"{start:%H:%M}–{end:%H:%M}  {site}".strip()]
    if duty:
        body.append(f"Duties: {duty}")
    if entry.get("confidence") not in (None, "legend", "exact"):
        body.append(f"⚑ mapping inferred ({entry.get('confidence')}) — check codes.json")
    if how not in ("exact", "ci"):
        body.append(f"(matched via {how})")
    body.append("")
    body.append(f"biochem-sync-id: {event_key(day, code)}")

    return {
        "key": event_key(day, code),
        "title": code,
        "start": start.strftime("%Y-%m-%dT%H:%M:%S"),
        "end": end.strftime("%Y-%m-%dT%H:%M:%S"),
        "allDay": False,
        "location": site,
        "notes": "\n".join(body),
        "sheet": sheet,
        "confidence": entry.get("confidence", "legend"),
    }


def all_day_event(code, day, entry, sheet):
    label = entry.get("duties") or entry.get("label") or ""
    body = [label] if label else []
    if entry.get("confidence") not in (None, "legend"):
        body.append(f"⚑ mapping inferred ({entry.get('confidence')}) — check codes.json")
    body.append("")
    body.append(f"biochem-sync-id: {event_key(day, code)}")
    return {
        "key": event_key(day, code),
        "title": code,
        "start": day.strftime("%Y-%m-%dT00:00:00"),
        "end": (day + timedelta(days=1)).strftime("%Y-%m-%dT00:00:00"),
        "allDay": True,
        "location": "",
        "notes": "\n".join(body),
        "sheet": sheet,
        "confidence": entry.get("confidence", "guessed"),
    }


def placeholder(code, day, sheet, kind):
    return {
        "key": event_key(day, code),
        "title": code,
        "start": day.strftime("%Y-%m-%dT00:00:00"),
        "end": (day + timedelta(days=1)).strftime("%Y-%m-%dT00:00:00"),
        "allDay": True,
        "location": "",
        "notes": f"⚠ {kind}: '{code}' has no entry in codes.json\n\n"
                 f"biochem-sync-id: {event_key(day, code)}",
        "sheet": sheet,
        "confidence": "unmapped",
    }


# ------------------------------------------------------------------------ main

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("input", nargs="+", help=".xlsx, or one or more .csv exports")
    ap.add_argument("--codes", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--person", default="Zhang,Yianna")
    ap.add_argument("--year", type=int, default=datetime.now().year)
    args = ap.parse_args()

    codes = load_codes(args.codes)
    person = tuple(p.strip() for p in args.person.split(","))

    sheets = {}
    for path in args.input:
        if path.lower().endswith(".xlsx"):
            for name, rows in read_xlsx(path).items():
                sheets[f"{name}"] = rows
        elif path.lower().endswith(".csv"):
            name = os.path.basename(path)
            name = re.sub(r"^Current Biochemistry Schedule\s*", "", name)
            name = re.sub(r"\.csv$", "", name).strip("() ")
            sheets[name] = read_csv(path)

    events, warnings = [], []
    found_any = False
    for name, rows in sheets.items():
        evs, notes = build_events(rows, name, person, codes, args.year)
        warnings.extend(notes)
        if evs:
            found_any = True
        events.extend(evs)

    # De-duplicate by key, keeping the first (xlsx preferred over csv)
    seen, deduped = set(), []
    for e in events:
        if e["key"] in seen:
            continue
        seen.add(e["key"])
        deduped.append(e)
    deduped.sort(key=lambda e: (e["start"], e["title"]))

    if not found_any:
        print(json.dumps({"error": "no events parsed — check the input files"}))
        return 2

    payload = {
        "generated": datetime.now().isoformat(timespec="seconds"),
        "person": args.person,
        "events": deduped,
        "warnings": warnings,
        "unmapped": sorted({e["title"] for e in deduped
                            if e["confidence"] == "unmapped"}),
        "guessed": sorted({e["title"] for e in deduped
                           if e["confidence"] not in ("legend", "exact", "unmapped")}),
    }
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2)

    print(json.dumps({
        "events": len(deduped),
        "sheets": {k: len(v) for k, v in sheets.items()},
        "unmapped": payload["unmapped"],
        "guessed": payload["guessed"],
        "warnings": warnings[:10],
    }))
    return 0


if __name__ == "__main__":
    sys.exit(main())
