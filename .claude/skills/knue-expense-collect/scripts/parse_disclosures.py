#!/usr/bin/env python3
"""Stage 2 — turn the downloaded attachments into dated transaction rows.

Usage:
    python3 parse_disclosures.py --month 2026-07 [--out-dir collector/out]

Reads <out-dir>/<month>/posts.json, writes raw_transactions.json next to it,
and prints a per-sheet accounting so that a sheet silently yielding zero rows
is visible rather than invisible.

Nothing in here decides whether a venue is a restaurant or where it is — that
is stage 3's job. This stage only has to be faithful to the published file.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
from collections import Counter
from typing import NamedTuple

# --- column synonyms ---------------------------------------------------------
# Every published sheet uses the same seven columns, but three departments
# rename them, so match on a synonym set instead of a fixed header string.
DATE_COLS = ("사용일자", "집행일자", "일자", "사용일")
AMOUNT_COLS = ("금액", "지출액", "집행액", "사용금액")
VENUE_COLS = ("사용처", "상호", "상호명")
PURPOSE_COLS = ("사용내역", "집행내역", "내역", "내용")
ATTENDEE_COLS = ("참석대상", "참석인원", "참석", "대상")
METHOD_COLS = ("집행방법", "결제방법", "지출방법")
ADDRESS_COLS = ("소재지", "주소")

NON_ROWS = {"", "none", "합계", "계", "소계", "총계", "합 계", "총 계", "-"}

# A 사용처 cell naming several venues is one receipt shared between them. The
# named ones are recoverable as their own visits; "외 N곳" hides the rest.
MULTI_VENUE_SEP = re.compile(r"\s*(?:,|/|\s및\s)\s*")
UNNAMED_VENUES = re.compile(r"외\s*(\d+)\s*곳")

EXCEL_EPOCH = dt.date(1899, 12, 30)  # Excel's day 1 is 1900-01-01, with the 1900 leap bug


def _clean(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return " ".join(str(value).split()).strip()


def parse_amount(value) -> int | None:
    text = _clean(value)
    if not text:
        return None
    text = re.sub(r"[^\d.\-]", "", text)
    if not text or text in {"-", "."}:
        return None
    try:
        return int(round(float(text)))
    except ValueError:
        return None


def parse_date(value, years: dict[int, set[int]] | None = None) -> dt.date | None:
    """Normalise the twelve-plus date spellings the departments publish.

    Only complete a month/day from explicit dates for that month in this sheet.
    """
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value

    if isinstance(value, (int, float)) and not isinstance(value, bool):
        number = float(value)
        if number.is_integer() and 10_000_000 <= number <= 99_999_999:
            value = str(int(number))  # YYYYMMDD stored as a number
        elif 20_000 <= number <= 80_000:
            return EXCEL_EPOCH + dt.timedelta(days=int(number))  # Excel serial
        else:
            return None

    text = _clean(value)
    if not text:
        return None
    text = re.sub(r"\([^)]*\)", " ", text)  # drop the weekday marker
    text = re.sub(r"(?<!\d)\d{1,2}(?::\d{2}|시).*$", "", text)
    text = re.split("[~～]", text, maxsplit=1)[0]  # use the start of a date range
    digits = [int(n) for n in re.findall(r"\d+", text)]

    if len(digits) == 1 and len(str(digits[0])) == 8:
        raw = str(digits[0])
        digits = [int(raw[:4]), int(raw[4:6]), int(raw[6:])]
    if len(digits) == 2:
        candidates = (years or {}).get(digits[0], set())
        if len(candidates) != 1:
            return None
        digits = [*candidates, *digits]
    if len(digits) < 3:
        return None

    y, m, d = digits[0], digits[1], digits[2]
    if y < 100:
        y += 2000
    try:
        return dt.date(y, m, d)
    except ValueError:
        return None


# --- sheet reading -----------------------------------------------------------

def read_sheets(path: str) -> list[tuple[str, list[list]]]:
    ext = os.path.splitext(path)[1].lower()
    if ext == ".xlsx":
        import openpyxl

        # read_only avoids the styles.xml IndexError that at least one
        # department's export triggers in openpyxl's normal reader.
        book = openpyxl.load_workbook(path, data_only=True, read_only=True)
        return [(ws.title, [list(r) for r in ws.iter_rows(values_only=True)])
                for ws in book.worksheets]
    if ext == ".xls":
        import xlrd

        book = xlrd.open_workbook(path)

        def cell_value(ws, r, c):
            value = ws.cell_value(r, c)
            # xlrd leaves dates as serial numbers even in 1904-based workbooks.
            # A date style can also cover a numeric YYYYMMDD or a time.
            if book.datemode and ws.cell_type(r, c) == xlrd.XL_CELL_DATE and 20_000 <= value <= 80_000:
                return xlrd.xldate_as_datetime(value, book.datemode)
            return value

        return [(ws.name, [[cell_value(ws, r, c) for c in range(ws.ncols)]
                           for r in range(ws.nrows)])
                for ws in book.sheets()]
    raise ValueError(f"unsupported spreadsheet: {path}")


def find_header(rows: list[list], scan: int = 20) -> tuple[int, dict[str, int]] | None:
    """Locate the header row; it sits anywhere from row 2 to row 8 in practice."""
    for index, row in enumerate(rows[:scan]):
        cells = [_clean(c) for c in row]
        mapping: dict[str, int] = {}
        for name, options in (("date", DATE_COLS), ("amount", AMOUNT_COLS),
                              ("venue", VENUE_COLS), ("purpose", PURPOSE_COLS),
                              ("attendees", ATTENDEE_COLS), ("method", METHOD_COLS),
                              ("address", ADDRESS_COLS)):
            for pos, cell in enumerate(cells):
                if cell in options:
                    mapping[name] = pos
                    break
        if "venue" in mapping and "amount" in mapping and "date" in mapping:
            return index, mapping
    return None


def split_venues(venue: str, amount: int) -> list[tuple[str, int]]:
    """One row naming several venues -> one ``(venue, amount)`` pair per named venue.

    ``build_places.py`` joins a transaction to a place through its raw 사용처
    string, so a row naming two shops can only ever reach one of them: splitting
    has to happen here, before that string becomes the join key, or one of the
    two visits is simply lost.

    The amount divides evenly over every venue the row accounts for, *including*
    the ones ``외 N곳`` leaves unnamed — their shares leave with them, so a shared
    receipt can never inflate the venues it does name. Integer division drops the
    remainder for the same reason. A row that names no venue at all ("외 2곳")
    returns nothing: there is no place to attribute it to.
    """
    hidden = UNNAMED_VENUES.search(venue)
    unnamed = int(hidden.group(1)) if hidden else 0
    named = [part.strip(" .-·")
             for part in MULTI_VENUE_SEP.split(UNNAMED_VENUES.sub(" ", venue))]
    named = [part for part in named if part and part.lower() not in NON_ROWS]
    if not named:
        return []
    share = amount // (len(named) + unnamed)
    # Repeated names still divide the receipt, but each venue keeps only one share.
    return [(name, share) for name in dict.fromkeys(named)]


def rows_from_sheet(rows: list[list], mapping: dict[str, int], header_row: int,
                    year: int, month: int) -> tuple[list[dict], int, int, list[dict]]:
    out: list[dict] = []
    off_month = 0
    carried = 0
    undated: list[dict] = []
    previous: dt.date | None = None
    # Gather evidence before filtering by target month, independent of row order.
    body = rows[header_row + 1:]
    years: dict[int, set[int]] = {}

    def cell(row: list, field: str):
        pos = mapping.get(field)
        return row[pos] if pos is not None and pos < len(row) else None

    for row in body:
        if _clean(cell(row, "venue")).lower() in NON_ROWS or parse_amount(cell(row, "amount")) is None:
            continue
        if explicit := parse_date(cell(row, "date")):
            years.setdefault(explicit.month, set()).add(explicit.year)

    for offset, row in enumerate(body, start=header_row + 2):
        venue = _clean(cell(row, "venue"))
        no_visit = venue.lower() in NON_ROWS
        date_cell = _clean(cell(row, "date"))
        stated = parse_date(cell(row, "date"), years)
        # A cell that cannot be read ends the carry: the empty cells below are merged
        # with it, not with the older date above. A subtotal row's label is no date cell.
        if date_cell and not (no_visit and date_cell.lower() in NON_ROWS):
            previous = stated
        if no_visit:
            continue
        date = stated
        amount = parse_amount(cell(row, "amount"))
        if not date_cell and previous is not None and amount is not None:
            # A blank 사용일자 above a filled venue/amount is a merged cell:
            # one event paid in two tranches. Dropping it loses a real visit.
            date = previous
            carried += 1
        if date is None and (date_cell or amount is not None):
            undated.append({"row": offset, "dateCell": date_cell})
        if date is None or amount is None:
            continue
        if (date.year, date.month) != (year, month):
            off_month += 1
            continue
        out.append({
            "date": date.isoformat(),
            "amount": amount,
            "venue": venue,
            "purpose": _clean(cell(row, "purpose")),
            "attendees": _clean(cell(row, "attendees")),
            "method": _clean(cell(row, "method")),
            "address": _clean(cell(row, "address")),
            "row": offset,
            # True only for a blank date cell (a merged cell).
            "dateCarriedFromPreviousRow": stated is None,
        })
    return out, off_month, carried, undated


# --- PDF reading -------------------------------------------------------------

_PDF_ROW = re.compile(
    r"^\s*\d+\s+"                       # 연번
    r"(?P<date>\d{2,4}[.\-/]\s?\d{1,2}[.\-/]\s?\d{1,2}\.?)\s+"
    r"(?P<middle>.+?)\s+"               # 사용내역 + 참석대상
    r"(?P<amount>[\d,]{3,})\s+"
    r"(?P<venue>.+?)\s+"
    r"(?P<method>법인카드|개인카드|현금|계좌이체|카드|클린카드)\s*$"
)


def rows_from_pdf(path: str, year: int, month: int) -> tuple[list[dict], list[str]]:
    import pypdf

    reader = pypdf.PdfReader(path)
    text = "\n".join(page.extract_text() or "" for page in reader.pages)
    out: list[dict] = []
    unparsed: list[str] = []
    for line in text.splitlines():
        line = line.strip()
        if not line or not line[0].isdigit():
            continue
        hit = _PDF_ROW.match(line)
        if not hit:
            unparsed.append(line)
            continue
        date = parse_date(hit.group("date"))
        amount = parse_amount(hit.group("amount"))
        if date is None or amount is None or (date.year, date.month) != (year, month):
            unparsed.append(line)
            continue
        out.append({
            "date": date.isoformat(),
            "amount": amount,
            "venue": _clean(hit.group("venue")),
            "purpose": _clean(hit.group("middle")),
            "attendees": "",
            "method": _clean(hit.group("method")),
            "address": "",
            "row": 0,
        })
    return out, unparsed


# --- one post ----------------------------------------------------------------

class Table(NamedTuple):
    """One sheet of an attachment, or a whole PDF."""

    sheet: str
    rows: list[dict]
    # What the month's sheetReport says about it, after the source fields.
    report: dict


def read_tables(path: str, year: int, month: int) -> list[Table]:
    """The target month's rows in one attachment, whatever its format.

    A file that cannot be read is one table without rows whose report carries the
    error, so one broken attachment does not abort the month.
    """
    if os.path.splitext(path)[1].lower() == ".pdf":
        try:
            rows, unparsed = rows_from_pdf(path, year, month)
        except Exception as exc:  # noqa: BLE001 - report, do not abort the run
            return [Table("(pdf)", [], {"status": f"error: {exc}"})]
        return [Table("(pdf)", rows, {"rows": len(rows), "unparsedLines": len(unparsed),
                                      "status": "ok" if rows else "no rows"})]
    try:
        sheets = read_sheets(path)
    except Exception as exc:  # noqa: BLE001
        return [Table("(file)", [], {"status": f"error: {exc}"})]
    tables = []
    for name, cells in sheets:
        header = find_header(cells)
        if header is None:
            # 상품권 구매 내역 / 수의계약 sheets legitimately land here.
            tables.append(Table(name, [], {"rows": 0, "status": "no 사용처 header — skipped"}))
            continue
        header_row, mapping = header
        rows, off_month, carried, undated = rows_from_sheet(
            cells, mapping, header_row, year, month)
        tables.append(Table(name, rows, {
            "rows": len(rows), "offMonthRows": off_month, "carriedDates": carried,
            "undatedRows": undated, "status": "ok" if rows else "no rows for target month"}))
    return tables


class PostReading(NamedTuple):
    """What one post contributes to the month."""

    transactions: list[dict]
    report: list[dict]
    shared_rows: list[dict]
    duplicates: int


def read_post(post: dict, root: str, year: int, month: int) -> PostReading:
    """Read a post's attachments into visits: shared receipts split, copied tables counted once.

    A department that attaches the same table twice (an .xlsx and a .pdf of it, or
    a workbook repeating a month in two sheets) would otherwise double every visit.
    Keep every payment within a sheet, even with identical purpose text. Across
    tables, match the nth occurrence of each date, venue and amount only once.
    """
    transactions: list[dict] = []
    report: list[dict] = []
    shared_rows: list[dict] = []
    duplicates = 0
    kept: Counter[tuple] = Counter()

    for entry in post["files"]:
        source = {"nttNo": post["nttNo"], "department": post["department"],
                  "file": entry["filename"]}
        for table in read_tables(os.path.join(root, entry["path"]), year, month):
            report.append({**source, "sheet": table.sheet, **table.report})
            occurrences: Counter[tuple] = Counter()
            for row in table.rows:
                parts = split_venues(row["venue"], row["amount"])
                if len(parts) == 1 and parts[0][0] == row["venue"]:
                    visits = [row]
                else:
                    shared_rows.append({"date": row["date"], "department": post["department"],
                                        "venue": row["venue"], "into": [name for name, _ in parts]})
                    # `sharedReceipt` keeps the published cell this visit came out of,
                    # so a split can be traced back to the row that produced it.
                    visits = [{**row, "venue": name, "amount": amount,
                               "sharedReceipt": row["venue"]} for name, amount in parts]
                for visit in visits:
                    key = (visit["date"], visit["venue"], visit["amount"])
                    occurrences[key] += 1
                    if occurrences[key] <= kept[key]:
                        duplicates += 1
                        continue
                    kept[key] += 1
                    transactions.append({**visit, **source, "sheet": table.sheet})
    return PostReading(transactions, report, shared_rows, duplicates)


# --- driver ------------------------------------------------------------------

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--month", required=True, help="target month, YYYY-MM")
    ap.add_argument("--out-dir", default="collector/out")
    args = ap.parse_args()

    if not re.fullmatch(r"\d{4}-\d{2}", args.month):
        print(f"--month must be YYYY-MM, got {args.month!r}", file=sys.stderr)
        return 2
    year, month = (int(x) for x in args.month.split("-"))

    root = os.path.join(args.out_dir, args.month)
    with open(os.path.join(root, "posts.json"), encoding="utf-8") as fh:
        manifest = json.load(fh)

    readings = [read_post(post, root, year, month) for post in manifest["posts"]]
    transactions = [item for reading in readings for item in reading.transactions]
    report = [item for reading in readings for item in reading.report]
    shared_rows = [item for reading in readings for item in reading.shared_rows]
    duplicates = sum(reading.duplicates for reading in readings)

    transactions.sort(key=lambda t: (t["date"], t["department"], t["venue"]))
    payload = {"month": args.month, "transactions": transactions, "sheetReport": report,
               "sharedReceiptRows": shared_rows}
    out_path = os.path.join(root, "raw_transactions.json")
    # A first empty run still needs its sheet report. A failed retry must not
    # replace the transactions used by the build with an empty month.
    if not transactions and os.path.exists(out_path):
        print(f"No transactions found — kept the previous {out_path}", file=sys.stderr)
    else:
        with open(out_path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=1)

    departments = {t["department"] for t in transactions}
    print(f"{args.month}: {len(transactions)} transactions from {len(departments)} departments"
          f" -> {out_path}")
    for item in report:
        if item.get("unparsedLines"):
            # Regex PDF parsing is where silent partial loss is most likely, so
            # say so even when the sheet did produce rows.
            print(f"  {item['department']} / {item['sheet']}: {item['rows']} rows,"
                  f" {item['unparsedLines']} unparsed lines")
            continue
        if item.get("rows"):
            continue
        print(f"  {item['department']} / {item['sheet']}: {item['status']}")
    undated = [(item, row) for item in report for row in item.get("undatedRows", ())]
    if undated:
        print(f"  rows left out without a readable date: {len(undated)}")
        for item, row in undated:
            print(f"      post {item['nttNo']} {item['department']} / {item['file']}"
                  f" / {item['sheet']} row {row['row']}: {row['dateCell']!r}")
    if shared_rows:
        print(f"  shared-receipt rows split: {len(shared_rows)}")
        for item in shared_rows:
            into = ", ".join(item["into"]) or "(no venue named — dropped)"
            print(f"      {item['date']} {item['department']}: {item['venue']} -> {into}")
    if duplicates:
        print(f"  dropped {duplicates} rows duplicated across a post's attachments/sheets")
    return 0 if transactions else 1


if __name__ == "__main__":
    raise SystemExit(main())
