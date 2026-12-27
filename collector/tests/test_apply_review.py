"""``apply_review.py`` — transcribing the reviewer's verdicts, and nothing else.

The queue exists so that no agent decides a venue's status. That guarantee is
only as good as the write: a script that rewrites the whole file is one bad
index away from approving a place the reviewer never saw, which is exactly what
Golden Principle 2 forbids. So the load-bearing test here is the *negative* one
— every row not named on the command line must come back byte-for-byte, status
and reviewer-added columns included.

The operator-error cases matter for the same reason from the other side. A
mistyped name that silently writes nothing looks identical to a verdict that
landed, and the reviewer would only find out a month later when the place is
missing from the map. Both slips must exit non-zero with the name in the
message, before anything is written.
"""

from __future__ import annotations

import csv
import unicodedata

import pytest

from collector.tests.skill_scripts import load_skill_script

ar = load_skill_script("apply_review")

COLUMNS = [
    "status", "canonical_name", "display_name", "raw_names", "months", "visits",
    "naver_title", "category", "address", "road_address", "lat", "lng",
    "candidate_count", "region_ok", "category_ok", "query", "note",
]


def _row(name, status="pending", **extra):
    row = {key: "" for key in COLUMNS}
    row.update(status=status, canonical_name=name, display_name=name, note=f"note for {name}")
    row.update(extra)
    return row


def _write_csv(path, rows, columns=COLUMNS):
    with open(path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key, "") for key in columns})


def _read_csv(path):
    with open(path, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def _run(monkeypatch, csv_path, *argv):
    monkeypatch.setattr("sys.argv", ["apply_review.py", "--csv", str(csv_path), *argv])
    return ar.main()


def test_only_named_rows_change_status(tmp_path, monkeypatch):
    """The one assertion the script exists for: an unnamed row is not decided."""
    path = tmp_path / "queue.csv"
    _write_csv(path, [
        _row("까망염소"),
        _row("봉땅", status="rejected"),
        _row("금관유통"),
        _row("오송송파스타", status="approved"),
    ])

    assert _run(monkeypatch, path, "--approve", "까망염소", "봉땅", "--reject", "금관유통") == 0

    after = {row["canonical_name"]: row for row in _read_csv(path)}
    assert after["까망염소"]["status"] == "approved"
    assert after["봉땅"]["status"] == "approved"
    assert after["금관유통"]["status"] == "rejected"
    # Named nowhere on the command line, so its verdict is still the reviewer's.
    assert after["오송송파스타"]["status"] == "approved"


def test_unnamed_rows_round_trip_untouched(tmp_path, monkeypatch):
    """Every column of an unnamed row survives, including one stage 4 never wrote."""
    columns = COLUMNS + ["reviewer_note"]
    path = tmp_path / "queue.csv"
    untouched = _row("행포케오송점", status="rejected", note="회식; 2026-08", reviewer_note="확인함")
    _write_csv(path, [_row("까망염소"), untouched], columns=columns)
    before = _read_csv(path)[1]

    assert _run(monkeypatch, path, "--approve", "까망염소") == 0

    assert _read_csv(path)[1] == before


def test_unknown_name_writes_nothing(tmp_path, monkeypatch):
    path = tmp_path / "queue.csv"
    _write_csv(path, [_row("까망염소")])
    before = path.read_bytes()

    with pytest.raises(SystemExit) as excinfo:
        _run(monkeypatch, path, "--approve", "까망염소", "없는가게")

    assert "없는가게" in str(excinfo.value)
    # The valid half of the verdict must not land either: a partial write leaves
    # the reviewer guessing which names took.
    assert path.read_bytes() == before


def test_same_name_approved_and_rejected_is_an_error(tmp_path, monkeypatch):
    path = tmp_path / "queue.csv"
    _write_csv(path, [_row("까망염소")])
    before = path.read_bytes()

    with pytest.raises(SystemExit) as excinfo:
        _run(monkeypatch, path, "--approve", "까망염소", "--reject", "까망염소")

    assert "까망염소" in str(excinfo.value)
    assert path.read_bytes() == before


def test_ambiguous_canonical_name_is_an_error(tmp_path, monkeypatch):
    """One name on two rows: writing both would pick which one the reviewer meant."""
    path = tmp_path / "queue.csv"
    _write_csv(path, [_row("본도시락"), _row("본도시락", status="rejected")])
    before = path.read_bytes()

    with pytest.raises(SystemExit) as excinfo:
        _run(monkeypatch, path, "--approve", "본도시락")

    assert "본도시락" in str(excinfo.value)
    assert path.read_bytes() == before


def test_no_names_is_an_error(tmp_path, monkeypatch):
    path = tmp_path / "queue.csv"
    _write_csv(path, [_row("까망염소")])

    with pytest.raises(SystemExit):
        _run(monkeypatch, path)


def test_already_carrying_the_verdict_leaves_the_file_alone(tmp_path, monkeypatch):
    path = tmp_path / "queue.csv"
    _write_csv(path, [_row("까망염소", status="approved")])
    before = path.read_bytes()

    assert _run(monkeypatch, path, "--approve", "까망염소") == 0

    assert path.read_bytes() == before


def test_a_queue_saved_with_a_bom_keeps_every_other_verdict(tmp_path, monkeypatch):
    """Excel's "CSV UTF-8" adds a BOM, which must not turn ``status`` into an unknown column."""
    path = tmp_path / "queue.csv"
    _write_csv(path, [_row("오송송파스타", status="approved"), _row("까망염소")])
    path.write_bytes(b"\xef\xbb\xbf" + path.read_bytes())

    assert _run(monkeypatch, path, "--approve", "까망염소") == 0

    after = _read_csv(path)
    assert [row["status"] for row in after] == ["approved", "approved"]
    assert list(after[0]) == COLUMNS


def test_a_queue_saved_as_cp949_stops_the_run(tmp_path, monkeypatch, capsys):
    """Excel on a Korean Windows PC saves plain "CSV" as CP949."""
    path = tmp_path / "queue.csv"
    _write_csv(path, [_row("까망염소"), _row("봉땅", status="approved")])
    path.write_bytes(path.read_bytes().decode("utf-8").encode("cp949"))
    before = path.read_bytes()

    with pytest.raises(SystemExit) as excinfo:
        _run(monkeypatch, path, "--approve", "까망염소")

    assert excinfo.value.code == 2
    err = capsys.readouterr().err
    assert str(path) in err
    assert "CSV UTF-8" in err
    assert path.read_bytes() == before


def test_a_row_with_more_cells_than_the_header_stops_the_run(tmp_path, monkeypatch, capsys):
    """An unquoted comma in a note: rewriting the file would cut the note off there."""
    path = tmp_path / "queue.csv"
    _write_csv(path, [_row("까망염소"), _row("봉땅", note="first| second")])
    path.write_bytes(path.read_bytes().replace(b"first| second", b"first, second"))
    before = path.read_bytes()

    with pytest.raises(SystemExit) as excinfo:
        _run(monkeypatch, path, "--approve", "까망염소")

    assert excinfo.value.code == 2
    assert "line 3" in capsys.readouterr().err
    assert path.read_bytes() == before


def test_a_row_with_fewer_cells_than_the_header_stops_the_run(tmp_path, monkeypatch, capsys):
    """A rewrite would pad the shifted row to full width, and no later reader could tell."""
    path = tmp_path / "queue.csv"
    _write_csv(path, [_row("까망염소"), _row("봉땅", status="approved")])
    path.write_bytes(path.read_bytes().replace("approved,봉땅".encode(), "봉땅".encode(), 1))
    before = path.read_bytes()

    with pytest.raises(SystemExit) as excinfo:
        _run(monkeypatch, path, "--approve", "까망염소")

    assert excinfo.value.code == 2
    assert "line 3: fewer cells" in capsys.readouterr().err
    assert path.read_bytes() == before


def test_a_repeated_column_name_stops_the_run(tmp_path, monkeypatch, capsys):
    """DictReader keeps the last of two same-named columns, so a rewrite would drop the first."""
    path = tmp_path / "queue.csv"
    _write_csv(path, [_row("까망염소"), _row("봉땅", note="first", second="second")],
               columns=COLUMNS + ["second"])
    path.write_bytes(path.read_bytes().replace(b"note,second\r\n", b"note,note\r\n"))
    before = path.read_bytes()
    assert b"note,note\r\n" in before

    with pytest.raises(SystemExit) as excinfo:
        _run(monkeypatch, path, "--approve", "까망염소")

    assert excinfo.value.code == 2
    assert "'note'" in capsys.readouterr().err
    assert path.read_bytes() == before


def test_an_unclosed_quote_stops_the_run(tmp_path, monkeypatch, capsys):
    """The open quote takes in every later row, so a rewrite would lose them as rows.

    The quote sits in the last column and nothing after it holds a quote, so the merged row has
    exactly as many cells as the header: only the reader's strict mode can tell.
    """
    path = tmp_path / "queue.csv"
    _write_csv(path, [_row("까망염소"), _row("봉땅", note="open| note"), _row("금관유통"),
                      _row("오송송파스타", status="approved")])
    path.write_bytes(path.read_bytes().replace(b"open| note", b'"open, note'))
    before = path.read_bytes()

    with pytest.raises(SystemExit) as excinfo:
        _run(monkeypatch, path, "--approve", "까망염소")

    assert excinfo.value.code == 2
    assert "after line 2" in capsys.readouterr().err
    assert path.read_bytes() == before


@pytest.mark.parametrize("column", ["status", "canonical_name", "months"])
def test_a_missing_or_misspelled_column_stops_the_run(tmp_path, monkeypatch, capsys, column):
    """A misspelled header reads as a reviewer's column, so a rewrite would blank the real one."""
    path = tmp_path / "queue.csv"
    misspelled = [f"{name} " if name == column else name for name in COLUMNS]
    _write_csv(path, [_row("오송송파스타", status="approved"), _row("까망염소")])
    path.write_bytes(path.read_bytes().replace(
        ",".join(COLUMNS).encode(), ",".join(misspelled).encode(), 1))
    before = path.read_bytes()
    assert f"{column} ,".encode() in before

    with pytest.raises(SystemExit) as excinfo:
        _run(monkeypatch, path, "--approve", "까망염소")

    assert excinfo.value.code == 2
    assert f"no column named {column!r}" in capsys.readouterr().err
    assert path.read_bytes() == before


def test_review_name_forms(tmp_path, monkeypatch):
    path = tmp_path / "queue.csv"
    variant = unicodedata.normalize("NFD", "가")
    _write_csv(path, [_row(f" {variant} ")])
    before = path.read_bytes()
    with pytest.raises(SystemExit, match="both approved and rejected"):
        _run(monkeypatch, path, "--approve", "가", "--reject", variant)
    assert path.read_bytes() == before

    assert _run(monkeypatch, path, "--approve", "가") == 0
    assert _read_csv(path) == [_row(f" {variant} ", status="approved")]

    _write_csv(path, [_row(variant), _row("가")])
    before = path.read_bytes()
    with pytest.raises(SystemExit, match="matches 2 rows"):
        _run(monkeypatch, path, "--approve", "가")
    assert path.read_bytes() == before


def test_concurrent_review_keeps_other_writers_temp_file(tmp_path, monkeypatch):
    path = tmp_path / "queue.csv"
    _write_csv(path, [_row("A")])
    temp = tmp_path / "queue.csv.tmp"
    temp.write_bytes(b"another writer")
    with pytest.raises(SystemExit, match="queue.csv.tmp"):
        _run(monkeypatch, path, "--approve", "A")
    assert temp.read_bytes() == b"another writer"
    assert _read_csv(path) == [_row("A")]


def test_repeated_verdict_flags_keep_every_name(tmp_path, monkeypatch):
    path = tmp_path / "queue.csv"
    _write_csv(path, [_row(name) for name in "ABCD"])
    assert _run(monkeypatch, path, "--approve", "A", "--reject", "B",
                "--approve", "C", "--reject", "D") == 0
    assert [r["status"] for r in _read_csv(path)] == [
        "approved", "rejected", "approved", "rejected"]

    before = path.read_bytes()
    with pytest.raises(SystemExit, match="both approved and rejected"):
        _run(monkeypatch, path, "--approve", "B", "--approve", "D", "--reject", "B")
    assert path.read_bytes() == before
