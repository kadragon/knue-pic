"""Stage 2 as the operator runs it: a month's ``posts.json`` in, ``raw_transactions.json`` out.

``read_sheets`` and ``rows_from_pdf`` are replaced because they are the two file-format readers;
their libraries are not test dependencies. Everything after them runs as it does in a month run.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

from collector.tests.skill_scripts import load_skill_script

pd = load_skill_script("parse_disclosures")

HEADER = ["연번", "사용일자", "사용내역", "참석대상", "금액", "사용처", "집행방법"]


def line(date: Any, venue: str, amount: Any) -> list[Any]:
    return [1, date, "업무 협의", "3명", amount, venue, "법인카드"]


def run(monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
        posts: list[dict[str, Any]]) -> tuple[int, dict[str, Any]]:
    """Run the stage. Each post's ``files`` maps a file name to its sheets, PDF rows or an error."""
    contents: dict[str, Any] = {}
    manifest = []
    for post in posts:
        files = []
        for name, content in post["files"].items():
            path = f"raw/{post['nttNo']}_{name}"
            contents[str(tmp_path / "2026-07" / path)] = content
            files.append({"filename": name, "path": path})
        manifest.append({"nttNo": post["nttNo"], "department": post["department"], "files": files})

    def read(path: str, *_: Any) -> Any:
        if isinstance(contents[path], Exception):
            raise contents[path]
        return contents[path]

    monkeypatch.setattr(pd, "read_sheets", read)
    monkeypatch.setattr(pd, "rows_from_pdf", read)
    (tmp_path / "2026-07").mkdir()
    (tmp_path / "2026-07" / "posts.json").write_text(
        json.dumps({"posts": manifest}), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["parse", "--month", "2026-07", "--out-dir", str(tmp_path)])
    code = pd.main()
    written = (tmp_path / "2026-07" / "raw_transactions.json").read_text(encoding="utf-8")
    return code, json.loads(written)


def visits(payload: dict[str, Any]) -> list[tuple[str, str, int]]:
    return [(t["date"], t["venue"], t["amount"]) for t in payload["transactions"]]


def test_a_sheet_is_read_from_the_header_down_and_reported(monkeypatch, tmp_path):
    sheet = [["7월 업무추진비"], HEADER,
             line("2026.7.3.", "산하춘", "50,000"),
             line(None, "까망염소", 30000),  # merged date cell
             line("2026-06-30", "소복소복", 10000),
             line("", "합계", 90000)]
    code, payload = run(monkeypatch, tmp_path, [
        {"nttNo": "9", "department": "총무과",
         "files": {"a.xlsx": [("7월", sheet), ("상품권", [["구매 내역"]])]}}])

    assert code == 0
    assert visits(payload) == [("2026-07-03", "까망염소", 30000), ("2026-07-03", "산하춘", 50000)]
    assert payload["transactions"][1] == {
        "date": "2026-07-03", "amount": 50000, "venue": "산하춘", "purpose": "업무 협의",
        "attendees": "3명", "method": "법인카드", "address": "", "row": 3,
        "dateCarriedFromPreviousRow": False, "nttNo": "9", "department": "총무과",
        "file": "a.xlsx", "sheet": "7월"}
    source = {"nttNo": "9", "department": "총무과", "file": "a.xlsx"}
    assert payload["sheetReport"] == [
        {**source, "sheet": "7월", "rows": 2, "offMonthRows": 1, "carriedDates": 1,
         "undatedRows": [], "status": "ok"},
        {**source, "sheet": "상품권", "rows": 0, "status": "no 사용처 header — skipped"}]


def test_a_row_with_an_unreadable_date_is_named_and_left_out(monkeypatch, tmp_path, capsys):
    sheet = [HEADER,
             line("2026-07-03", "산하춘", 50000),
             line("  ", "까망염소", 30000),  # an empty cell takes the date above
             line("20206-07-23", "소복소복", 10000),
             line(None, "숲", 20000),  # merged with the unreadable cell, not with 07-03
             line("2026-07-24", "카페에바나나", 40000),
             line(None, "가온", 5000)]
    code, payload = run(monkeypatch, tmp_path, [
        {"nttNo": "9", "department": "총무과", "files": {"a.xlsx": [("7월", sheet)]}}])

    assert code == 0
    assert visits(payload) == [("2026-07-03", "까망염소", 30000), ("2026-07-03", "산하춘", 50000),
                               ("2026-07-24", "가온", 5000), ("2026-07-24", "카페에바나나", 40000)]
    assert payload["sheetReport"][0]["carriedDates"] == 2
    assert payload["sheetReport"][0]["undatedRows"] == [
        {"row": 4, "dateCell": "20206-07-23"}, {"row": 5, "dateCell": ""}]
    printed = capsys.readouterr().out
    assert "rows left out without a readable date: 2" in printed
    assert "post 9 총무과 / a.xlsx / 7월 row 4: '20206-07-23'" in printed
    assert "post 9 총무과 / a.xlsx / 7월 row 5: ''" in printed


@pytest.mark.parametrize(("skipped_row_date", "expected"), [
    ("20206-07-23", []),                           # merged with a cell nobody can read
    ("2026-07-23", [("2026-07-23", "숲", 20000)]),
    ("소계", [("2026-07-03", "숲", 20000)]),       # a label is not a date
])
def test_an_empty_date_below_a_row_without_a_venue(monkeypatch, tmp_path, capsys,
                                                   skipped_row_date, expected):
    sheet = [HEADER, line("2026-07-03", "산하춘", 50000), line(skipped_row_date, "", 10000),
             line(None, "숲", 20000)]
    _, payload = run(monkeypatch, tmp_path, [
        {"nttNo": "9", "department": "총무과", "files": {"a.xlsx": [("7월", sheet)]}}])

    assert visits(payload) == [("2026-07-03", "산하춘", 50000), *expected]
    assert ("7월 row 4: ''" in capsys.readouterr().out) == (not expected)


def test_a_table_attached_twice_counts_once_in_its_post_only(monkeypatch, tmp_path, capsys):
    row = {"date": "2026-07-03", "amount": 50000, "venue": "산하춘", "purpose": "", "attendees": "",
           "method": "법인카드", "address": "", "row": 0}
    sheet = [HEADER, line("2026-07-03", "산하춘", 50000)]
    _, payload = run(monkeypatch, tmp_path, [
        {"nttNo": "9", "department": "총무과",
         "files": {"a.xlsx": [("7월", sheet)], "a.pdf": ([row], ["1 읽지 못한 줄"])}},
        {"nttNo": "8", "department": "재무과", "files": {"b.xlsx": [("7월", sheet)]}}])

    assert [(t["department"], t["file"]) for t in payload["transactions"]] == [
        ("재무과", "b.xlsx"), ("총무과", "a.xlsx")]
    assert payload["sheetReport"][1] == {
        "nttNo": "9", "department": "총무과", "file": "a.pdf", "sheet": "(pdf)", "rows": 1,
        "unparsedLines": 1, "status": "ok"}
    printed = capsys.readouterr().out
    assert "총무과 / (pdf): 1 rows, 1 unparsed lines" in printed
    assert "dropped 1 rows duplicated" in printed


def test_a_shared_receipt_is_split_and_listed(monkeypatch, tmp_path):
    sheet = [HEADER, line("2026-07-03", "산하춘, 숲", 80000), line("2026-07-04", "외 2곳", 50000)]
    _, payload = run(monkeypatch, tmp_path, [
        {"nttNo": "9", "department": "총무과", "files": {"a.xls": [("7월", sheet)]}}])

    assert visits(payload) == [("2026-07-03", "산하춘", 40000), ("2026-07-03", "숲", 40000)]
    assert {t["sharedReceipt"] for t in payload["transactions"]} == {"산하춘, 숲"}
    assert payload["sharedReceiptRows"] == [
        {"date": "2026-07-03", "department": "총무과", "venue": "산하춘, 숲",
         "into": ["산하춘", "숲"]},
        {"date": "2026-07-04", "department": "총무과", "venue": "외 2곳", "into": []}]


def test_a_file_that_cannot_be_read_is_reported_and_the_run_goes_on(monkeypatch, tmp_path):
    sheet = [HEADER, line("2026-07-03", "산하춘", 50000)]
    code, payload = run(monkeypatch, tmp_path, [
        {"nttNo": "9", "department": "총무과",
         "files": {"a.xlsx": ValueError("broken"), "b.pdf": ValueError("no text"),
                   "c.xlsx": [("7월", sheet)]}}])

    assert code == 0
    assert visits(payload) == [("2026-07-03", "산하춘", 50000)]
    assert [(r["sheet"], r["status"]) for r in payload["sheetReport"]] == [
        ("(file)", "error: broken"), ("(pdf)", "error: no text"), ("7월", "ok")]


def test_a_month_with_no_rows_exits_one(monkeypatch, tmp_path):
    code, payload = run(monkeypatch, tmp_path, [
        {"nttNo": "9", "department": "총무과",
         "files": {"a.xlsx": [("6월", [HEADER, line("2026-06-03", "산하춘", 1)])],
                   "b.pdf": ([], [])}}])

    assert code == 1
    assert [r["status"] for r in payload["sheetReport"]] == ["no rows for target month", "no rows"]


@pytest.mark.parametrize("anchors, expected", [
    ([], None),
    (["2031-06-30"], None),
    (["2031-07-01", "2032-07-01"], None),
    (["2031-07-01"], 2031),
    (["32.7.2."], 2032),
])
def test_yearless_rows_follow_only_unambiguous_sheet_dates(monkeypatch, anchors, expected):
    sheet = [HEADER, line("7.13.", "Example", 100), line(None, "Second", 200),
             *(line(date, "Anchor", 300) for date in anchors)]
    monkeypatch.setattr(pd, "read_sheets", lambda path: [("Table", sheet)])
    post = {"nttNo": "1", "department": "Test", "title": "2032년 7월",
            "titleMonths": ["2032-07"], "files": [{"path": "test.xlsx", "filename": "test.xlsx"}]}
    for year in (2031, 2032):
        result = pd.read_post(post, ".", year, 7)
        assert [row["date"] for row in result.transactions if row["venue"] != "Anchor"] == (
            [f"{year}-07-13"] * 2 if year == expected else [])
        assert result.report[0]["undatedRows"] == ([
            {"row": 2, "dateCell": "7.13."}, {"row": 3, "dateCell": ""}
        ] if expected is None else [])


def test_time_is_not_part_of_a_yearless_date():
    assert pd.parse_date("10.11. 12:30") is None
    assert pd.parse_date("10.11. 12:30", {10: {2031}}).isoformat() == "2031-10-11"


def test_ranges_times_and_totals_do_not_establish_a_year(monkeypatch, tmp_path):
    assert pd.parse_date("7.7. 18시") is None
    assert pd.parse_date("7.7.~7.9.") is None
    sheet = [HEADER, line("7.7. 18시", "Example", 100), line("7.7.~7.9.", "Range", 200),
             line("7.13.", "Second", 300), line("2026-07-30", "합계", 600)]
    _, payload = run(monkeypatch, tmp_path, [
        {"nttNo": "1", "department": "Test", "files": {"test.xlsx": [("Table", sheet)]}}])
    assert visits(payload) == []
    assert [item["row"] for item in payload["sheetReport"][0]["undatedRows"]] == [2, 3, 4]


def test_date_range_keeps_the_start_date_and_its_explicit_year():
    assert pd.parse_date("2031.7.7.~7.9.").isoformat() == "2031-07-07"
    assert pd.parse_date("7월 7일18시") is None


def test_empty_rerun_keeps_previous_transactions(monkeypatch, tmp_path, capsys):
    sheet = [HEADER, line("2026-07-03", "Example", 100)]
    code, _ = run(monkeypatch, tmp_path, [
        {"nttNo": "1", "department": "Test", "files": {"a.xlsx": [("Table", sheet)]}}])
    assert code == 0
    path = tmp_path / "2026-07" / "raw_transactions.json"
    previous = path.read_bytes()

    def broken(path):
        raise ValueError("broken attachment")

    monkeypatch.setattr(pd, "read_sheets", broken)
    assert pd.main() == 1
    assert "broken attachment" in capsys.readouterr().out
    assert path.read_bytes() == previous


def test_xls_1904_date_system(monkeypatch):
    import datetime as dt
    from types import SimpleNamespace

    # xlrd returns serials even for date-formatted cells. This one also
    # establishes the year for the second visit.
    day = dt.datetime(2026, 7, 10)
    serial = (day - dt.datetime(1904, 1, 1)).days
    cells = [HEADER, line(serial, "A", 40000), line("7.11.", "B", 1000),
             line(20260712, "C", 2000)]
    sheet = SimpleNamespace(name="Table", nrows=len(cells), ncols=len(HEADER),
                            cell_value=lambda r, c: cells[r][c],
                            cell_type=lambda r, c: 3 if r in (1, 3) and c == 1 else 1)
    book = SimpleNamespace(datemode=1, sheets=lambda: [sheet])
    xlrd = SimpleNamespace(open_workbook=lambda path: book, XL_CELL_DATE=3,
                           xldate_as_datetime=lambda n, mode: day if (n, mode) == (serial, 1)
                           else pytest.fail("wrong serial or date system"))
    monkeypatch.setitem(sys.modules, "xlrd", xlrd)
    table, = pd.read_tables("dates.xls", 2026, 7)
    assert [(r["date"], r["amount"]) for r in table.rows] == [
        ("2026-07-10", 40000), ("2026-07-11", 1000), ("2026-07-12", 2000)]
