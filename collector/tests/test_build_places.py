"""What the build must never do, one test per way it could.

The interesting direction is the one that publishes something it should not: a pending row that
reaches the dataset, an ID handed to a second business, a transaction outside the window that the
1y view will then ignore. Each test seeds the smallest fixture that could produce that outcome and
asserts it does not. Fixtures live in ``tmp_path``; nothing here reads or writes ``data/``,
``collector/out/`` or the real ``review_candidates.csv``.

The last test is the end-to-end one: a built dataset is fed to ``collector.validate``, so the two
modules are checked against each other rather than each against its own idea of the contract.
"""

from __future__ import annotations

import csv
import json
import os
import shutil
import unicodedata
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from collector.build_places import (
    EXIT_OK,
    EXIT_UNUSABLE,
    UNCLASSIFIED_CATEGORY,
    load_approved,
    load_id_map,
    main,
    naver_search_url,
    next_index,
)
from collector.validate import DatasetUnusable, naver_url_or_none, window_floor
from collector.validate import main as validate_main

UPDATED_AT = date(2026, 7, 31)  # the fixture's newest month ends here, so the flag may name it
WINDOW_START = window_floor(UPDATED_AT)  # 2025-05-01

CSV_COLUMNS = [
    "status", "canonical_name", "display_name", "raw_names", "months", "visits",
    "naver_title", "category", "address", "road_address", "lat", "lng",
    "candidate_count", "region_ok", "category_ok", "query", "note",
]


def row(**overrides: Any) -> dict[str, Any]:
    """An approved review row that publishes cleanly. Each test overrides one field."""
    base = {column: "" for column in CSV_COLUMNS}
    base.update({
        "status": "approved",
        "canonical_name": "까망염소",
        "display_name": "까망염소",
        "category": "한식>육류,고기요리",
        "address": "충청북도 청주시 흥덕구 지동동 692-1",
        "road_address": "충청북도 청주시 흥덕구 고락로40번길 19",
        "lat": "36.6429826",
        "lng": "127.4010072",
    })
    base.update(overrides)
    return base


def write_csv(path: Path, rows: list[dict[str, Any]]) -> Path:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    return path


def write_month(
    out_dir: Path,
    month: str,
    places: list[dict[str, Any]],
    transactions: list[dict[str, Any]],
) -> None:
    directory = out_dir / month
    directory.mkdir(parents=True)
    (directory / "normalized_places.json").write_text(
        json.dumps({"month": month, "places": places}, ensure_ascii=False), encoding="utf-8")
    (directory / "raw_transactions.json").write_text(
        json.dumps({"month": month, "transactions": transactions}, ensure_ascii=False),
        encoding="utf-8")


def normalized(canonical: str = "까망염소", raw_names: list[str] | None = None) -> dict[str, Any]:
    return {"canonicalName": canonical, "displayName": canonical,
            "rawNames": raw_names if raw_names is not None else [canonical]}


def transaction(venue: str = "까망염소", when: str = "2026-07-13",
                amount: int = 230000) -> dict[str, Any]:
    return {"date": when, "amount": amount, "venue": venue}


class Fixture:
    """Paths for one build, so a test states only what it changes."""

    def __init__(self, tmp_path: Path) -> None:
        self.candidates = tmp_path / "review_candidates.csv"
        self.out_dir = tmp_path / "out"
        self.id_map = tmp_path / "id_map.json"
        # Pointed at `tmp_path` even though most tests never write it: the default is the repo's
        # own `collector/aliases.json`, and a fixture that fell back to it would merge this test's
        # names according to the operator's real merge decisions.
        self.aliases = tmp_path / "aliases.json"
        self.output = tmp_path / "places.json"

    def write_aliases(self, aliases: dict[str, str]) -> None:
        self.aliases.write_text(json.dumps(aliases, ensure_ascii=False), encoding="utf-8")

    def run(self, updated_at: date | None = UPDATED_AT) -> int:
        """``updated_at=None`` omits the flag, so the build derives its own anchor."""
        anchor = [] if updated_at is None else ["--updated-at", updated_at.isoformat()]
        return main([
            "--candidates", str(self.candidates),
            "--out-dir", str(self.out_dir),
            "--id-map", str(self.id_map),
            "--aliases", str(self.aliases),
            "--output", str(self.output),
            *anchor,
        ])

    def dataset(self) -> dict[str, Any]:
        return json.loads(self.output.read_text(encoding="utf-8"))

    def places(self) -> list[dict[str, Any]]:
        return self.dataset()["places"]


@pytest.fixture()
def fixture(tmp_path: Path) -> Fixture:
    """One approved place with one in-window visit — the clean case every test starts from."""
    built = Fixture(tmp_path)
    write_csv(built.candidates, [row()])
    write_month(built.out_dir, "2026-07", [normalized()], [transaction()])
    return built


@pytest.mark.parametrize("payload", [
    '{"A":"restaurant_000002","A":"restaurant_000001"}',
    '{"A":"restaurant_000001","B":"restaurant_000001"}',
], ids=["repeated-name", "shared-id"])
def test_conflicting_id_map_preserves_outputs(fixture: Fixture, payload: str) -> None:
    fixture.id_map.write_text(payload, encoding="utf-8")
    fixture.output.write_bytes(b"previous dataset")
    assert fixture.run() == EXIT_UNUSABLE
    assert fixture.id_map.read_text(encoding="utf-8") == payload
    assert fixture.output.read_bytes() == b"previous dataset"


@pytest.mark.parametrize("target", ["id_map", "output"])
@pytest.mark.parametrize("existing", [True, False])
def test_replace_failure_preserves_pair(
        fixture: Fixture, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
        target: str, existing: bool) -> None:
    previous = b'{"A":"restaurant_000001"}\r\n'
    if existing:
        fixture.id_map.write_bytes(previous)
        fixture.output.write_bytes(b"previous dataset")
    before = set(fixture.output.parent.iterdir())
    replace = os.replace

    def fail_replace(src: Path, dst: Path) -> None:
        if dst == getattr(fixture, target):
            raise OSError("injected replacement failure")
        replace(src, dst)

    monkeypatch.setattr(os, "replace", fail_replace)
    assert fixture.run() == EXIT_UNUSABLE
    assert "injected replacement failure" in capsys.readouterr().err
    assert set(fixture.output.parent.iterdir()) == before
    if existing:
        assert fixture.id_map.read_bytes() == previous
        assert fixture.output.read_bytes() == b"previous dataset"


def test_rollback_failure_reports_both_errors(
        fixture: Fixture, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    fixture.id_map.write_bytes(b"{}")
    replace = os.replace

    def fail_after_id_install(src: Path, dst: Path) -> None:
        if dst == fixture.output:
            raise OSError("dataset locked")
        if fixture.id_map.read_bytes() != b"{}":
            raise OSError("restore denied")
        replace(src, dst)

    monkeypatch.setattr(os, "replace", fail_after_id_install)
    assert fixture.run() == EXIT_UNUSABLE
    error = capsys.readouterr().err
    assert "dataset locked" in error and "restore denied" in error
    assert "rollback failed" in error
    backup, = fixture.id_map.parent.glob("*/previous")
    assert str(backup) in error
    assert backup.read_bytes() == b"{}"
    assert not fixture.output.exists()


def test_cleanup_error_does_not_change_success(
        fixture: Fixture, monkeypatch: pytest.MonkeyPatch) -> None:
    def busy_directory(path: Path, *, ignore_errors: bool = False, **kwargs: Any) -> None:
        if not ignore_errors:
            raise OSError("directory busy")

    monkeypatch.setattr(shutil, "rmtree", busy_directory)
    assert fixture.run() == EXIT_OK
    assert fixture.places()[0]["id"] in load_id_map(fixture.id_map).values()


def test_clean_build_publishes_the_approved_place(fixture: Fixture) -> None:
    assert fixture.run() == EXIT_OK
    places = fixture.places()
    assert len(places) == 1
    assert places[0]["name"] == "까망염소"
    assert places[0]["category"] == "한식"  # first segment of the Naver taxonomy path
    assert places[0]["kind"] == "restaurant"  # derived from the whole path
    assert places[0]["address"] == "충청북도 청주시 흥덕구 고락로40번길 19"  # road address wins
    assert places[0]["transactions"] == [{"date": "2026-07-13", "amount": 230000}]
    assert fixture.dataset()["updatedAt"] == "2026-07-31"


@pytest.mark.parametrize("status", ["pending", "rejected", "", "APPROVED", "approve"])
def test_only_exactly_approved_rows_publish(fixture: Fixture, status: str) -> None:
    """Golden Principle 2. Anything that is not the token publishes nothing — case included."""
    write_csv(fixture.candidates, [row(status=status)])
    assert fixture.run() == EXIT_OK
    assert fixture.places() == []


def test_an_unclosed_quote_in_the_queue_is_refused(tmp_path: Path) -> None:
    """The open quote takes in every later row, so those approved places would vanish unreported."""
    path = write_csv(tmp_path / "review_candidates.csv", [
        row(note="open note"), row(canonical_name="만리장성", display_name="만리장성")])
    path.write_bytes(path.read_bytes().replace(b"open note", b'"open note'))
    with pytest.raises(DatasetUnusable):
        load_approved(path, {})


def test_a_repeated_column_name_in_the_queue_is_refused(tmp_path: Path) -> None:
    """DictReader keeps the last `status`, so a rejected place would publish on the second one."""
    path = write_csv(tmp_path / "review_candidates.csv", [row(status="rejected", note="approved")])
    path.write_bytes(path.read_bytes().replace(b",note\r\n", b",status\r\n", 1))
    with pytest.raises(DatasetUnusable, match="repeats column.*'status'"):
        load_approved(path, {})


def test_a_queue_row_with_more_cells_than_the_header_is_refused(tmp_path: Path) -> None:
    """A stray leading comma blanks the row's `status`, so an approved place would drop out."""
    path = write_csv(tmp_path / "review_candidates.csv", [
        row(), row(canonical_name="만리장성", display_name="만리장성")])
    path.write_bytes(path.read_bytes().replace(
        "approved,만리장성".encode(), ",approved,만리장성".encode(), 1))
    with pytest.raises(DatasetUnusable, match="line 3: more cells"):
        load_approved(path, {})


def test_a_queue_row_with_fewer_cells_than_the_header_is_refused(tmp_path: Path) -> None:
    """A deleted first cell puts the name in `status`, so an approved place would drop out."""
    path = write_csv(tmp_path / "review_candidates.csv", [
        row(), row(canonical_name="만리장성", display_name="만리장성")])
    path.write_bytes(path.read_bytes().replace(
        "approved,만리장성".encode(), "만리장성".encode(), 1))
    with pytest.raises(DatasetUnusable, match="line 3: fewer cells"):
        load_approved(path, {})


def test_a_queue_error_names_the_file_line_after_a_blank_line(tmp_path: Path) -> None:
    """Counting rows instead of lines would send the operator to the blank line 2."""
    path = write_csv(tmp_path / "review_candidates.csv", [row(address="", road_address="")])
    path.write_bytes(path.read_bytes().replace(b"\r\n", b"\r\n\r\n", 1))
    with pytest.raises(DatasetUnusable, match="line 3: .* has no address"):
        load_approved(path, {})


def test_a_queue_error_names_file_lines_after_a_line_break_in_a_cell(tmp_path: Path) -> None:
    """The first row ends on line 3, so the pair sharing a name is on lines 4 and 5, not 3 and 4."""
    path = write_csv(tmp_path / "review_candidates.csv", [
        row(note="first\nsecond"),
        row(canonical_name="만리장성", display_name="만리장성"),
        row(canonical_name="만리장성", display_name="만리장성 2호")])
    with pytest.raises(DatasetUnusable, match=r"line 4: .*also line 5"):
        load_approved(path, {})


def test_surrounding_whitespace_on_the_status_is_ignored_as_the_gate_ignores_it(
        fixture: Fixture) -> None:
    """`load_approvals` in `collector/validate.py` strips the status before comparing it.

    Trimming here is not leniency, it is agreement: a build that dropped `"approved "` while
    check 9 read it as approved would silently omit a place a human did approve, and nothing
    would report the gap.
    """
    write_csv(fixture.candidates, [row(status=" approved ")])
    assert fixture.run() == EXIT_OK
    assert len(fixture.places()) == 1


def test_a_pending_row_does_not_ride_along_with_an_approved_one(fixture: Fixture) -> None:
    write_csv(fixture.candidates, [row(), row(status="pending", canonical_name="만리장성",
                                             display_name="만리장성")])
    write_month(fixture.out_dir, "2026-06",
                [normalized(), normalized("만리장성")],
                [transaction(), transaction("만리장성", "2026-06-10")])
    assert fixture.run() == EXIT_OK
    assert [place["name"] for place in fixture.places()] == ["까망염소"]


def test_duplicate_approved_canonical_name_stops_the_build(fixture: Fixture) -> None:
    """Two approved rows for one name have no defensible answer, so nothing is written."""
    write_csv(fixture.candidates, [row(), row(lat="0", lng="0")])
    assert fixture.run() == EXIT_UNUSABLE
    assert not fixture.output.exists()


def test_duplicate_approved_display_name_stops_the_build(fixture: Fixture) -> None:
    """`display_name` is the column check 9 joins on, so a repeat is the same ambiguity.

    Guarding only the canonical name let two rows with distinct canonical names and one display
    name build cleanly — two places sharing a `name`, two IDs already minted, and check 9 then
    reporting both as ambiguous. The refusal belongs here, one operator edit earlier.
    """
    write_csv(fixture.candidates, [
        row(canonical_name="까망염소", display_name="같은이름"),
        row(canonical_name="만리장성", display_name="같은이름"),
    ])
    assert fixture.run() == EXIT_UNUSABLE
    assert not fixture.output.exists()


@pytest.mark.parametrize("status", ["pending", "rejected"])
def test_an_approved_display_name_repeated_on_an_unapproved_row_stops_the_build(
        fixture: Fixture, status: str) -> None:
    """A pending row is one operator edit from being approved into a check 11 collision.

    Comparing approved rows only let this pair build cleanly and mint an ID, and the gate then
    refused the dataset — the build and the gate disagreeing about one name, one step later and one
    deploy more expensive.
    """
    write_csv(fixture.candidates, [
        row(),
        row(status=status, canonical_name="만리장성", display_name="까망염소"),
    ])
    assert fixture.run() == EXIT_UNUSABLE
    assert not fixture.output.exists()


@pytest.mark.parametrize("status", ["pending", "rejected"])
def test_an_approved_canonical_name_repeated_on_an_unapproved_row_stops_the_build(
        fixture: Fixture, status: str) -> None:
    """Check 9 counts canonical *rows*, not approvals, so the build has to count them the same way.

    The display names differ here, so the guard above stays silent and only the canonical one can
    catch it. Comparing approved rows only built this pair cleanly, minted a permanent ID, and left
    check 9 reporting the published place as ambiguous — a blocked deploy for a dataset the build
    had already called good.
    """
    write_csv(fixture.candidates, [
        row(),
        row(status=status, canonical_name="까망염소", display_name="까망염소 복대점"),
    ])
    assert fixture.run() == EXIT_UNUSABLE
    assert not fixture.output.exists()


def test_blank_display_name_on_an_approved_row_stops_the_build(fixture: Fixture) -> None:
    """Falling back to the canonical name would publish a place check 9 sees as unapproved."""
    write_csv(fixture.candidates, [row(display_name="")])
    assert fixture.run() == EXIT_UNUSABLE
    assert not fixture.output.exists()


@pytest.mark.parametrize("bad", ["", "nan", "inf", "-Infinity", "1e400"])
def test_unparseable_or_non_finite_coordinates_stop_the_build(fixture: Fixture, bad: str) -> None:
    """`float("nan")` does not raise; writing it would emit JSON no browser parser accepts."""
    write_csv(fixture.candidates, [row(lat=bad, lng=bad)])
    assert fixture.run() == EXIT_UNUSABLE
    assert not fixture.output.exists()


def test_an_out_dir_with_no_month_data_stops_the_build(tmp_path: Path) -> None:
    """The dangerous case is not "no places" — it is "no inputs", published as an empty map.

    `collector/out/` is gitignored, so a fresh clone or a mistyped `--out-dir` has no months in
    it. Building on regardless overwrote the dataset with `places: []` and exited 0, and nothing
    downstream reports the loss: the validator has no minimum-place check, so CI would mark the
    empty file validated and publish a map with nothing on it.
    """
    built = Fixture(tmp_path)
    write_csv(built.candidates, [row()])
    built.out_dir.mkdir()
    assert built.run() == EXIT_UNUSABLE
    assert not built.output.exists()


def test_missing_candidates_file_is_unusable(fixture: Fixture) -> None:
    fixture.candidates.unlink()
    assert fixture.run() == EXIT_UNUSABLE


def test_ids_are_stable_across_runs(fixture: Fixture) -> None:
    """A place already in the map keeps its ID, even as other places arrive before it."""
    assert fixture.run() == EXIT_OK
    first_id = fixture.places()[0]["id"]
    assert first_id == "restaurant_000001"

    # `가나다` sorts before `까망염소`, so a naive re-numbering would hand it 000001.
    write_csv(fixture.candidates, [row(), row(canonical_name="가나다", display_name="가나다")])
    write_month(fixture.out_dir, "2026-06",
                [normalized(), normalized("가나다")],
                [transaction(), transaction("가나다", "2026-06-10")])
    assert fixture.run() == EXIT_OK

    by_name = {place["name"]: place["id"] for place in fixture.places()}
    assert by_name["까망염소"] == first_id
    assert by_name["가나다"] == "restaurant_000002"


def test_ids_are_never_reused(fixture: Fixture) -> None:
    """A number retired by hand does not come back on a different business."""
    fixture.id_map.write_text(json.dumps({"사라진집": "restaurant_000007"}), encoding="utf-8")
    assert fixture.run() == EXIT_OK
    assert fixture.places()[0]["id"] == "restaurant_000008"
    # The retired entry survives the write-back; the map is appended to, never rebuilt.
    assert load_id_map(fixture.id_map)["사라진집"] == "restaurant_000007"


def test_next_index_reads_the_highest_number_not_the_entry_count() -> None:
    assert next_index({}) == 1
    assert next_index({"a": "restaurant_000004"}) == 5
    assert next_index({"a": "restaurant_000004", "b": "restaurant_000002"}) == 5


def test_window_boundary_keeps_the_floor_date_and_drops_the_day_before(fixture: Fixture) -> None:
    """The rolling window is the span the 1y view renders; a day earlier is invisible there."""
    kept = WINDOW_START.isoformat()
    dropped = date(WINDOW_START.year, WINDOW_START.month - 1, 30).isoformat()
    write_month(fixture.out_dir, kept[:7], [normalized()], [transaction(when=kept)])
    write_month(fixture.out_dir, dropped[:7], [normalized()], [transaction(when=dropped)])
    assert fixture.run() == EXIT_OK
    dates = [item["date"] for place in fixture.places() for item in place["transactions"]]
    assert kept in dates
    assert dropped not in dates


def test_transactions_after_the_anchor_are_dropped(fixture: Fixture) -> None:
    write_month(fixture.out_dir, "2026-08", [normalized()],
                [transaction(when="2026-08-02")])
    assert fixture.run() == EXIT_OK
    dates = [item["date"] for place in fixture.places() for item in place["transactions"]]
    assert "2026-08-02" not in dates


@pytest.mark.parametrize("when", ["2026-08-01", "2026-06-30"])
def test_a_transaction_outside_its_directory_month_is_dropped_and_reported(
        fixture: Fixture, capsys: Any, when: str) -> None:
    """A straggler inside ``2026-07/`` is an extraction defect, not a trim: counted, never silent.

    The explicit anchor puts both dates inside the window, so only the directory rule drops them.
    """
    write_month(fixture.out_dir, "2026-08", [normalized()], [transaction(when="2026-08-10")])
    (fixture.out_dir / "2026-07" / "raw_transactions.json").write_text(json.dumps(
        {"month": "2026-07", "transactions": [transaction(), transaction(when=when)]},
        ensure_ascii=False), encoding="utf-8")
    assert fixture.run(updated_at=date(2026, 8, 31)) == EXIT_OK
    dates = [item["date"] for place in fixture.places() for item in place["transactions"]]
    assert when not in dates
    assert "2026-07-13" in dates
    assert "dropped 1 transaction(s)" in capsys.readouterr().err


@pytest.mark.parametrize("payload_month", ["2026-08", "2026-7", None])
def test_a_payload_month_that_disagrees_with_its_directory_stops_the_build(
        fixture: Fixture, payload_month: str | None) -> None:
    payload: dict[str, Any] = {"transactions": [transaction()]}
    if payload_month is not None:
        payload["month"] = payload_month
    (fixture.out_dir / "2026-07" / "raw_transactions.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    assert fixture.run() == EXIT_UNUSABLE
    assert not fixture.output.exists()


@pytest.mark.parametrize("updated_at", [date(2026, 7, 20), date(2026, 7, 1), date(2026, 6, 29)])
def test_an_anchor_that_is_not_a_month_end_stops_the_build(
        fixture: Fixture, capsys: Any, updated_at: date) -> None:
    """Windows cover whole months, so a mid-month anchor publishes the rest of its month as zero."""
    assert fixture.run(updated_at=updated_at) == EXIT_UNUSABLE
    assert "month end" in capsys.readouterr().err
    assert not fixture.output.exists()


def test_an_anchor_past_the_newest_collected_month_stops_the_build(
        fixture: Fixture, capsys: Any) -> None:
    """``--updated-at`` naming an uncollected month would chart it as a month with no visits."""
    assert fixture.run(updated_at=date(2026, 8, 31)) == EXIT_UNUSABLE
    assert "2026-07-31" in capsys.readouterr().err
    assert not fixture.output.exists()


@pytest.mark.parametrize(("newest", "expected"), [
    ("2026-08", "2026-08-31"),
    ("2025-12", "2025-12-31"),
    ("2024-02", "2024-02-29"),
])
def test_the_default_anchor_is_the_last_day_of_the_newest_collected_month(
        tmp_path: Path, newest: str, expected: str) -> None:
    """Not the build date: a month is disclosed only after it ends, so a build run mid-month would
    otherwise anchor every chart and window on a month no data can have reached yet, and draw it
    the same as a month with no visits."""
    built = Fixture(tmp_path)
    write_csv(built.candidates, [row()])
    # An older month beside it, so taking the first or the oldest directory fails too.
    write_month(built.out_dir, "2023-11", [normalized()], [transaction(when="2023-11-02")])
    write_month(built.out_dir, newest, [normalized()], [transaction(when=f"{newest}-01")])
    assert built.run(updated_at=None) == EXIT_OK
    assert built.dataset()["updatedAt"] == expected


def test_an_explicit_anchor_overrides_the_derived_one(fixture: Fixture) -> None:
    write_month(fixture.out_dir, "2026-08", [normalized()], [transaction(when="2026-08-10")])
    assert fixture.run(updated_at=date(2026, 7, 31)) == EXIT_OK
    assert fixture.dataset()["updatedAt"] == "2026-07-31"


@pytest.mark.parametrize("name", ["2026-13", "2026-7", "latest"])
@pytest.mark.parametrize("updated_at", [None, UPDATED_AT])
def test_a_month_directory_that_names_no_month_stops_the_build(
        fixture: Fixture, name: str, updated_at: date | None) -> None:
    """With or without ``--updated-at``: the same inputs must not pass on one path only."""
    write_month(fixture.out_dir, name, [normalized()], [transaction()])
    assert fixture.run(updated_at=updated_at) == EXIT_UNUSABLE
    assert not fixture.output.exists()


def test_a_place_with_no_surviving_transaction_is_not_published(tmp_path: Path) -> None:
    """One place drops out; another still publishes, so the run is a real dataset."""
    built = Fixture(tmp_path)
    write_csv(built.candidates, [row(), row(canonical_name="만리장성", display_name="만리장성")])
    write_month(built.out_dir, "2024-01", [normalized()], [transaction(when="2024-01-05")])
    write_month(built.out_dir, "2026-07", [normalized("만리장성")],
                [transaction("만리장성", "2026-07-02")])
    assert built.run() == EXIT_OK
    assert [place["name"] for place in built.places()] == ["만리장성"]


def test_approved_rows_and_month_data_that_yield_no_place_stop_the_build(
        tmp_path: Path) -> None:
    """Inputs present, output empty — the case the no-month-data guard does not cover.

    Every transaction dropped upstream (here, a date format the gate rejects) would otherwise
    write `places: []` and exit 0. The validator has no minimum-place check, so that empty file
    passes the gate and CI publishes a map with nothing on it.
    """
    built = Fixture(tmp_path)
    write_csv(built.candidates, [row()])
    write_month(built.out_dir, "2026-06", [normalized()], [transaction(when="20260603")])
    assert built.run() == EXIT_UNUSABLE
    assert not built.output.exists()


def test_no_approved_rows_is_not_an_error(fixture: Fixture) -> None:
    """The repo's actual state: every row still pending. An empty dataset is correct there."""
    write_csv(fixture.candidates, [row(status="pending")])
    assert fixture.run() == EXIT_OK
    assert fixture.places() == []


def test_visits_join_through_every_raw_spelling(fixture: Fixture) -> None:
    """The normalizer's merged spellings all count as the same place."""
    write_month(fixture.out_dir, "2026-06",
                [normalized(raw_names=["까망염소", "채순자의 까망염소"])],
                [transaction("까망염소", "2026-06-01"),
                 transaction("채순자의 까망염소", "2026-06-02")])
    assert fixture.run() == EXIT_OK
    assert len(fixture.places()[0]["transactions"]) == 3


def merged(fixture: Fixture) -> None:
    """Two approved rows for one business, plus a month of visits under the second spelling."""
    write_csv(fixture.candidates, [
        row(),
        row(canonical_name="까망염소 본점", display_name="까망염소 본점"),
    ])
    write_month(fixture.out_dir, "2026-06",
                [normalized(), normalized("까망염소 본점")],
                [transaction("까망염소 본점", "2026-06-02")])


def test_an_aliased_spelling_publishes_its_visits_under_the_representative(
    fixture: Fixture,
) -> None:
    """The point of the map: one place, both spellings' visits."""
    merged(fixture)
    fixture.write_aliases({"까망염소 본점": "까망염소"})
    assert fixture.run() == EXIT_OK
    places = fixture.places()
    assert [place["name"] for place in places] == ["까망염소"]
    assert len(places[0]["transactions"]) == 2


def test_without_the_alias_the_same_fixture_publishes_two_places(fixture: Fixture) -> None:
    """The control: the split is what the operator is merging away, not a fixture accident."""
    merged(fixture)
    assert fixture.run() == EXIT_OK
    assert sorted(place["name"] for place in fixture.places()) == ["까망염소", "까망염소 본점"]


def test_an_aliased_row_is_never_published_and_never_minted_an_id(fixture: Fixture) -> None:
    """A merged spelling is not a place, so it must not consume a canonical ID either."""
    merged(fixture)
    fixture.write_aliases({"까망염소 본점": "까망염소"})
    assert fixture.run() == EXIT_OK
    assert list(load_id_map(fixture.id_map)) == ["까망염소"]


def test_an_alias_pointing_at_an_unapproved_name_stops_the_build(fixture: Fixture) -> None:
    """Otherwise the merged spelling's visits are dropped silently — the failure this prevents."""
    merged(fixture)
    fixture.write_aliases({"까망염소 본점": "있지도 않은 집"})
    assert fixture.run() == EXIT_UNUSABLE
    assert not fixture.output.exists()


def test_a_chained_alias_stops_the_build(fixture: Fixture) -> None:
    """Resolving a chain would depend on dict order, so it is refused rather than resolved."""
    merged(fixture)
    fixture.write_aliases({"까망염소 본점": "까망염소 2호점", "까망염소 2호점": "까망염소"})
    assert fixture.run() == EXIT_UNUSABLE
    assert not fixture.output.exists()


def test_a_self_alias_stops_the_build(fixture: Fixture) -> None:
    """A name merged into itself is a typo; obeying it would delete the place."""
    merged(fixture)
    fixture.write_aliases({"까망염소": "까망염소"})
    assert fixture.run() == EXIT_UNUSABLE
    assert not fixture.output.exists()


def test_a_decomposed_alias_key_still_names_its_row(fixture: Fixture) -> None:
    """The map is hand-edited like the queue, so both sides are NFC — same as every other key."""
    merged(fixture)
    fixture.write_aliases({
        unicodedata.normalize("NFD", "까망염소 본점"): unicodedata.normalize("NFD", "까망염소"),
    })
    assert fixture.run() == EXIT_OK
    assert len(fixture.places()) == 1


def test_a_missing_alias_file_is_not_an_error(fixture: Fixture) -> None:
    """A repo that has never needed a merge carries no map."""
    assert not fixture.aliases.exists()
    assert fixture.run() == EXIT_OK
    assert len(fixture.places()) == 1


def test_an_excluded_venue_contributes_nothing(fixture: Fixture) -> None:
    """A venue the classifier excluded is absent from `places`, so its rows find no home."""
    write_month(fixture.out_dir, "2026-06", [normalized()],
                [transaction("㈜금관유통", "2026-06-01")])
    assert fixture.run() == EXIT_OK
    assert len(fixture.places()[0]["transactions"]) == 1


def test_transactions_are_sorted_by_date(fixture: Fixture) -> None:
    write_month(fixture.out_dir, "2026-06", [normalized()],
                [transaction(when="2026-06-20"), transaction(when="2026-06-02")])
    assert fixture.run() == EXIT_OK
    dates = [item["date"] for item in fixture.places()[0]["transactions"]]
    assert dates == sorted(dates)


def test_a_month_directory_missing_a_file_is_skipped_not_fatal(fixture: Fixture) -> None:
    partial = fixture.out_dir / "2026-06"
    partial.mkdir(parents=True)
    (partial / "normalized_places.json").write_text("{}", encoding="utf-8")
    assert fixture.run() == EXIT_OK
    assert len(fixture.places()[0]["transactions"]) == 1


def test_kind_is_derived_from_the_path_the_published_category_truncates(
    fixture: Fixture,
) -> None:
    """`음식점>도시락,컵밥` publishes `category` `음식점` — the segment shared with every restaurant.
    A kind read off that value could only ever say `restaurant`, which is the defect `kind` exists
    to fix, so the build must read the row's whole path."""
    write_csv(fixture.candidates, [row(category="음식점>도시락,컵밥")])
    assert fixture.run() == EXIT_OK
    published = fixture.places()[0]
    assert published["category"] == "음식점"
    assert published["kind"] == "lunchbox"


@pytest.mark.parametrize("path, expected", [
    ("한식>육류,고기요리", "육류,고기요리"),
    ("음식점>한식", "한식"),
    ("음식점>일식>초밥,롤", "일식"),  # the second segment, not the leaf
    ("음식점> 카페,디저트 ", "카페,디저트"),
    (unicodedata.normalize("NFD", "음식점>한식"), "한식"),  # NFC like `category`
])
def test_the_second_taxonomy_segment_publishes_as_subcategory(
        fixture: Fixture, path: str, expected: str) -> None:
    write_csv(fixture.candidates, [row(category=path)])
    assert fixture.run() == EXIT_OK
    assert fixture.places()[0]["subcategory"] == expected


@pytest.mark.parametrize("path", ["한식", "", "  ", "음식점>", "음식점> ", "한식>한식", ">한식"])
def test_a_path_with_no_distinct_second_segment_publishes_no_subcategory_key(
        fixture: Fixture, path: str) -> None:
    """Absent, never empty — `parsePlace` rejects a blank one, and `>한식` publishes `기타`, under
    which a second segment would describe a parent nobody sees."""
    write_csv(fixture.candidates, [row(category=path)])
    assert fixture.run() == EXIT_OK
    assert "subcategory" not in fixture.places()[0]


def test_a_built_subcategory_passes_the_validator(fixture: Fixture, capsys: Any) -> None:
    write_csv(fixture.candidates, [row(category="음식점>카페,디저트")])
    assert fixture.run() == EXIT_OK
    capsys.readouterr()
    assert validate_main([str(fixture.output), "--candidates", str(fixture.candidates),
                          "--id-map", str(fixture.id_map)]) == 0


def test_a_row_with_no_category_publishes_as_기타(fixture: Fixture) -> None:
    """The loader rejects the whole file on an empty category, so it is never emitted empty."""
    write_csv(fixture.candidates, [row(category="")])
    assert fixture.run() == EXIT_OK
    assert fixture.places()[0]["category"] == UNCLASSIFIED_CATEGORY
    assert fixture.places()[0]["kind"] == "other"  # unclassifiable, but still published


@pytest.mark.parametrize("when", ["20260713", "2026-W28-1", "2026-07-13T00:00:00", "nonsense"])
def test_a_date_the_gate_would_reject_is_never_written(fixture: Fixture, when: str) -> None:
    """`date.fromisoformat` accepts more shapes than the wire format does, on 3.11+.

    The raw string is what reaches the dataset, so parsing with anything looser than the gate's
    own `parse_iso_date` would emit a date check 5 then rejects — the build and the gate
    disagreeing about what a date is.
    """
    write_month(fixture.out_dir, "2026-06", [normalized()], [transaction(when=when)])
    assert fixture.run() == EXIT_OK
    dates = [item["date"] for place in fixture.places() for item in place["transactions"]]
    assert when not in dates


def test_dropped_transactions_of_approved_places_are_reported(
        fixture: Fixture, capsys: Any) -> None:
    """Visits are the ranking signal; a silently absorbed one moves a place with nothing saying so."""
    write_month(fixture.out_dir, "2026-06", [normalized()],
                [transaction(when="20260601"), transaction(when="2026-06-02", amount=-500)])
    assert fixture.run() == EXIT_OK
    assert "dropped 2 transaction(s)" in capsys.readouterr().err


def test_an_out_of_window_transaction_is_not_reported_as_dropped(
        fixture: Fixture, capsys: Any) -> None:
    """Trimming is the job, not a defect — counting it would cry wolf on every run."""
    write_month(fixture.out_dir, "2024-01", [normalized()], [transaction(when="2024-01-05")])
    assert fixture.run() == EXIT_OK
    assert "dropped" not in capsys.readouterr().err


def test_naver_url_is_accepted_by_the_gate_that_guards_the_loader() -> None:
    url = naver_search_url("까망염소 / 본점?")
    assert naver_url_or_none(url) == url


def test_the_built_dataset_passes_the_validator(fixture: Fixture, capsys: Any) -> None:
    """End to end: the build's output is judged by the module that gates publication."""
    assert fixture.run() == EXIT_OK
    capsys.readouterr()
    assert validate_main([str(fixture.output), "--candidates", str(fixture.candidates),
                          "--id-map", str(fixture.id_map)]) == 0


# --- Unicode normalization ---------------------------------------------------------------------

# The same Korean name reaches the CSV from two hands: a macOS paste carries the decomposed form,
# Naver's API the composed one. They are code-point-unequal and the same business, so every join
# below is keyed on NFC — otherwise one restaurant builds as two places with two IDs, and check 9
# reads a name the build wrote as having no review row.
NFD = unicodedata.normalize("NFD", "까망염소")


def test_a_decomposed_csv_name_publishes_one_place_the_gate_accepts(
        fixture: Fixture, capsys: Any) -> None:
    """The CSV in NFD, the normalizer's output in NFC — one place the gate agrees on."""
    write_csv(fixture.candidates, [row(canonical_name=NFD, display_name=NFD)])
    assert fixture.run() == EXIT_OK
    places = fixture.places()
    assert len(places) == 1
    assert places[0]["name"] == "까망염소"
    capsys.readouterr()
    assert validate_main([str(fixture.output), "--candidates", str(fixture.candidates),
                          "--id-map", str(fixture.id_map)]) == 0


def test_a_decomposed_category_publishes_composed(fixture: Fixture) -> None:
    """`src/stats/search.ts` groups filter options by exact `category`, so the build must not
    publish two spellings of one cuisine — they would render as two identical-looking options."""
    write_csv(fixture.candidates,
              [row(category=unicodedata.normalize("NFD", "한식") + ">육류,고기요리")])
    assert fixture.run() == EXIT_OK
    assert fixture.places()[0]["category"] == "한식"


def test_a_blank_category_still_publishes_the_unclassified_default(fixture: Fixture) -> None:
    """Normalizing the segment must not turn an empty category into an empty published one —
    `parsePlace` in `src/data/load.ts` rejects the whole file on it."""
    write_csv(fixture.candidates, [row(category="  ")])
    assert fixture.run() == EXIT_OK
    assert fixture.places()[0]["category"] == UNCLASSIFIED_CATEGORY


def test_one_name_approved_in_both_forms_stops_the_build(fixture: Fixture) -> None:
    """Two spellings of one business is the ambiguity Golden Principle 2 refuses to resolve."""
    write_csv(fixture.candidates, [row(), row(canonical_name=NFD, display_name=NFD)])
    assert fixture.run() == EXIT_UNUSABLE
    assert not fixture.output.exists()


def test_an_approved_name_repeated_in_the_other_form_on_an_unapproved_row_stops_the_build(
        fixture: Fixture) -> None:
    """The same row-counting rule, reached through normalization rather than a literal repeat."""
    write_csv(fixture.candidates, [
        row(),
        row(status="rejected", canonical_name="만리장성", display_name=NFD),
    ])
    assert fixture.run() == EXIT_UNUSABLE
    assert not fixture.output.exists()


def test_visits_join_across_a_normalization_mismatch(fixture: Fixture) -> None:
    """A decomposed `normalized_places.json` against a composed CSV still attributes its visits."""
    write_month(fixture.out_dir, "2026-06",
                [normalized(NFD, raw_names=[NFD])],
                [transaction(NFD, "2026-06-01")])
    assert fixture.run() == EXIT_OK
    assert len(fixture.places()[0]["transactions"]) == 2


def test_the_two_forms_share_one_id(fixture: Fixture) -> None:
    """A re-approval typed in the other form must not mint a second ID for the same place."""
    assert fixture.run() == EXIT_OK
    first_id = fixture.places()[0]["id"]

    write_csv(fixture.candidates, [row(canonical_name=NFD, display_name=NFD)])
    assert fixture.run() == EXIT_OK
    assert fixture.places()[0]["id"] == first_id


def test_a_decomposed_id_map_entry_is_not_minted_a_second_id(fixture: Fixture) -> None:
    """The map is committed and hand-edited; a decomposed key still names the place it names."""
    fixture.id_map.write_text(json.dumps({NFD: "restaurant_000007"}, ensure_ascii=False),
                              encoding="utf-8")
    assert fixture.run() == EXIT_OK
    assert fixture.places()[0]["id"] == "restaurant_000007"


@pytest.mark.parametrize("fields", [
    {"display_name": " \ufeff "},
    {"road_address": "\ufeff \ufeff", "address": ""},
])
def test_browser_blank_fields_stop_build(fixture: Fixture, fields: dict[str, str]) -> None:
    write_csv(fixture.candidates, [row(**fields)])
    assert fixture.run() == EXIT_UNUSABLE
    assert not fixture.output.exists()
    assert not fixture.id_map.exists()


def test_mixed_month_stops_before_assigning_ids(fixture: Fixture, capsys) -> None:
    path = fixture.out_dir / "2026-07" / "normalized_places.json"
    path.write_text(json.dumps({"month": "2026-06", "places": [normalized()]}), encoding="utf-8")
    assert fixture.run() == EXIT_UNUSABLE
    assert "normalized_places.json" in capsys.readouterr().err
    assert not fixture.output.exists()
    assert not fixture.id_map.exists()
