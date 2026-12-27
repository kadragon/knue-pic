"""Stage 4's ``--report`` — cluster proposal and the operator-error exits.

``--report`` reads the committed review queue only: no credentials, no month, no
network. So the whole flag is testable end to end from fixtures in ``tmp_path``,
which is what the rest of the geocoder is not.

Two directions matter here. A cluster the report *fails to open* is a merge the
reviewer never makes, so every skip rule is asserted from a row that must not be
grouped. And an operator's slip — a truncated alias map, a directory where a CSV
belongs — must land as a message and exit 2 like the missing-CSV case, never as a
traceback: the difference is whether the operator reads a fix or a stack.
"""

from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
import unicodedata
from urllib.error import HTTPError

import pytest

from collector.build_places import load_aliases, load_approved
from collector.tests.skill_scripts import load_skill_script, skill_script_path
from collector.validate import DatasetUnusable

gc = load_skill_script("geocode_candidates")


def _row(name, lat="36.6", lng="127.3", visits="1", status="approved", **extra):
    row = {
        "status": status,
        "canonical_name": name,
        "display_name": name,
        "naver_title": name,
        "lat": lat,
        "lng": lng,
        "visits": visits,
    }
    row.update(extra)
    return row


def _write_csv(path, rows):
    with open(path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(gc.FIELDS), extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


# --- region -----------------------------------------------------------------


@pytest.mark.parametrize(("address", "road_address", "region"), [
    ("충청북도 청주시 흥덕구 강내면 다락리 산 7", "충청북도 청주시 흥덕구 강내면 태성탑연로 250", "청주"),
    ("세종특별자치시 어진동 660", "세종특별자치시 도움8로 91", "세종"),
    ("세종특별자치시 조치원읍 원리 141", "", "세종"),
    ("충청남도 공주시 신관동 608", "충청남도 공주시 번영1로 85", "공주"),
    ("대전광역시 유성구 봉명동 536", "대전광역시 유성구 대학로 60", "대전"),
])
def test_an_address_in_an_agreed_region_is_in_region(address, road_address, region):
    item = {"address": address, "roadAddress": road_address}
    assert gc.region_of(item) == (True, region)
    assert gc.region_of(item, region) == (True, region)


SEJONG_DAERO = {"title": "가게", "address": "서울특별시 중구 태평로1가 84",
                "roadAddress": "서울특별시 중구 세종대로 136"}


def test_a_road_named_after_a_region_is_not_that_region():
    assert gc.region_of(SEJONG_DAERO) == (False, "")
    assert gc.region_of(SEJONG_DAERO, "세종") == (False, "")


def test_lookup_passes_over_a_venue_on_a_road_named_after_the_region(monkeypatch):
    in_region = {"title": "가게", "address": "대전광역시 서구 둔산동 1", "roadAddress": ""}
    hits = {"세종 가게": [SEJONG_DAERO], "대전 가게": [in_region]}
    monkeypatch.setattr(gc, "search", lambda query, *_: hits.get(query, []))

    assert gc.lookup("가게", "id", "secret") == ([in_region], "대전 가게")


# --- coordinate_clusters ----------------------------------------------------


def test_two_spellings_at_one_coordinate_are_a_cluster():
    clusters = gc.coordinate_clusters([_row("가게"), _row("가계")])
    assert len(clusters) == 1
    key, members = clusters[0]
    assert key == "36.6,127.3"
    assert {m["canonical_name"] for m in members} == {"가게", "가계"}


def test_one_name_repeated_at_a_coordinate_is_not_a_cluster():
    # Same business twice is already merged; only ≥2 *distinct* names is a decision.
    assert gc.coordinate_clusters([_row("가게"), _row("가게")]) == []


def test_one_name_in_composed_and_decomposed_hangul_is_not_a_cluster():
    # The build compares names in NFC, so it reads both rows as one name.
    assert gc.coordinate_clusters([_row("가게"), _row(unicodedata.normalize("NFD", "가게"))]) == []


def test_pending_and_rejected_rows_never_join_a_cluster():
    rows = [
        _row("가게"),
        _row("가계", status="pending"),
        _row("가개", status="rejected"),
    ]
    assert gc.coordinate_clusters(rows) == []


def test_a_row_without_coordinates_is_skipped():
    # Blank lat/lng would otherwise collide into one ","-keyed pseudo-cluster
    # holding every ungeocoded place.
    rows = [_row("가게", lat="", lng=""), _row("가계", lat="", lng="")]
    assert gc.coordinate_clusters(rows) == []


def test_clusters_are_ordered_by_visit_total():
    rows = [
        _row("작은가게", lat="36.1", visits="2"),
        _row("작은가계", lat="36.1", visits="1"),
        _row("큰가게", lat="36.2", visits="30"),
        _row("큰가계", lat="36.2", visits="5"),
    ]
    keys = [key for key, _ in gc.coordinate_clusters(rows)]
    assert keys == ["36.2,127.3", "36.1,127.3"]


def test_an_unparsable_visit_count_does_not_break_the_sort():
    rows = [_row("가게", visits="많음"), _row("가계", visits="3")]
    clusters = gc.coordinate_clusters(rows)
    assert len(clusters) == 1


# --- report: the decision it prints -----------------------------------------


def test_report_says_nothing_to_decide_when_no_coordinate_is_shared(tmp_path, capsys):
    csv_path = tmp_path / "review_candidates.csv"
    _write_csv(csv_path, [_row("가게"), _row("다른가게", lat="36.7")])
    aliases = tmp_path / "aliases.json"
    aliases.write_text("{}", encoding="utf-8")

    assert gc.report(str(csv_path), str(aliases)) == 0
    assert "No same-coordinate clusters" in capsys.readouterr().out


def test_a_fully_merged_cluster_is_not_re_proposed(tmp_path, capsys):
    csv_path = tmp_path / "review_candidates.csv"
    _write_csv(csv_path, [_row("가게"), _row("가계")])
    aliases = tmp_path / "aliases.json"
    aliases.write_text(json.dumps({"가계": "가게"}, ensure_ascii=False), encoding="utf-8")

    assert gc.report(str(csv_path), str(aliases)) == 0
    out = capsys.readouterr().out
    assert "nothing to decide" in out
    assert "awaiting a merge decision" not in out


@pytest.mark.parametrize(("map_form", "queue_form"), [("NFD", "NFC"), ("NFC", "NFD")])
def test_a_merge_written_in_the_other_hangul_form_is_not_re_proposed(
        tmp_path, capsys, map_form, queue_form):
    csv_path = tmp_path / "review_candidates.csv"
    _write_csv(csv_path, [_row(unicodedata.normalize(queue_form, name)) for name in ("가게", "가계")])
    aliases = tmp_path / "aliases.json"
    aliases.write_text(unicodedata.normalize(map_form, '{"가계": "가게"}'), encoding="utf-8")

    assert gc.report(str(csv_path), str(aliases)) == 0
    assert "nothing to decide" in capsys.readouterr().out


def test_a_partly_merged_cluster_still_opens(tmp_path, capsys):
    # {"A": "C", "X": "B"} leaves A and B publishing as two places at one point
    # with nothing unmapped — the case "every name is mapped" would miss.
    csv_path = tmp_path / "review_candidates.csv"
    _write_csv(csv_path, [_row("A", visits="4"), _row("X", visits="2")])
    aliases = tmp_path / "aliases.json"
    aliases.write_text(json.dumps({"A": "C", "X": "B"}), encoding="utf-8")

    assert gc.report(str(csv_path), str(aliases)) == 0
    out = capsys.readouterr().out
    assert "awaiting a merge decision" in out
    assert "36.6,127.3" in out
    assert "→ C" in out and "→ B" in out


def test_a_merge_into_an_unapproved_name_is_named_and_not_settled(tmp_path, capsys):
    # 가겨 is a slip for 가게; the build stops on it, so the merge is not done yet.
    csv_path = tmp_path / "review_candidates.csv"
    _write_csv(csv_path, [_row("가게"), _row("가계"), _row("가겨", lat="36.7", status="pending")])
    aliases = tmp_path / "aliases.json"
    aliases.write_text(json.dumps({"가게": "가겨", "가계": "가겨"}), encoding="utf-8")

    assert gc.report(str(csv_path), str(aliases)) == 0
    out = capsys.readouterr().out
    assert "merges into '가겨'" in out
    assert "awaiting a merge decision" in out
    assert "nothing to decide" not in out


def test_an_unapproved_target_outside_the_clusters_is_named_too(tmp_path, capsys):
    csv_path = tmp_path / "review_candidates.csv"
    _write_csv(csv_path, [_row("가게"), _row("가계"), _row("새집", lat="36.7")])
    aliases = tmp_path / "aliases.json"
    aliases.write_text(json.dumps({"가계": "가게", "새집": "새짐"}), encoding="utf-8")

    assert gc.report(str(csv_path), str(aliases)) == 0
    out = capsys.readouterr().out
    assert "merges into '새짐'" in out
    assert "all already merged" in out
    assert "nothing to decide" not in out


def test_a_missing_alias_file_is_not_an_error(tmp_path, capsys):
    # The map is optional: a repo that has merged nothing yet still gets a report.
    csv_path = tmp_path / "review_candidates.csv"
    _write_csv(csv_path, [_row("가게"), _row("가계")])

    assert gc.report(str(csv_path), str(tmp_path / "absent.json")) == 0
    assert "awaiting a merge decision" in capsys.readouterr().out


# --- report: operator error -------------------------------------------------


def test_a_missing_csv_exits_2_with_a_message(tmp_path, capsys):
    assert gc.report(str(tmp_path / "absent.csv"), str(tmp_path / "aliases.json")) == 2
    assert "does not exist" in capsys.readouterr().err


def test_a_directory_passed_as_the_csv_exits_2_with_a_message(tmp_path, capsys):
    target = tmp_path / "collector"
    target.mkdir()

    assert gc.report(str(target), str(tmp_path / "aliases.json")) == 2
    err = capsys.readouterr().err
    assert "is a directory" in err
    assert str(target) in err


def test_a_cp949_queue_exits_2_with_a_message(tmp_path, capsys):
    """Excel on a Korean Windows PC saves plain "CSV" as CP949."""
    path = tmp_path / "queue.csv"
    _write_csv(path, [_row("까망염소")])
    path.write_bytes(path.read_bytes().decode("utf-8").encode("cp949"))
    before = path.read_bytes()

    with pytest.raises(SystemExit) as excinfo:
        gc.report(str(path), str(tmp_path / "absent.json"))

    assert excinfo.value.code == 2
    err = capsys.readouterr().err
    assert str(path) in err
    assert "CSV UTF-8" in err
    assert path.read_bytes() == before


def test_a_malformed_alias_file_exits_2_with_a_message(tmp_path, capsys):
    csv_path = tmp_path / "review_candidates.csv"
    _write_csv(csv_path, [_row("가게"), _row("가계")])
    aliases = tmp_path / "aliases.json"
    aliases.write_text('{"가계": "가게"', encoding="utf-8")  # truncated

    assert gc.report(str(csv_path), str(aliases)) == 2
    captured = capsys.readouterr()
    assert str(aliases) in captured.err
    # Silently falling back to an empty map would re-propose settled clusters.
    assert "awaiting a merge decision" not in captured.out


def test_an_alias_file_that_is_not_an_object_exits_2(tmp_path, capsys):
    csv_path = tmp_path / "review_candidates.csv"
    _write_csv(csv_path, [_row("가게"), _row("가계")])
    aliases = tmp_path / "aliases.json"
    aliases.write_text('["가계", "가게"]', encoding="utf-8")

    assert gc.report(str(csv_path), str(aliases)) == 2
    assert str(aliases) in capsys.readouterr().err


def test_a_cp949_alias_file_exits_2_with_a_message(tmp_path, capsys):
    """A Korean Windows editor saves "ANSI" text as CP949."""
    csv_path = tmp_path / "review_candidates.csv"
    _write_csv(csv_path, [_row("가게"), _row("가계")])
    aliases = tmp_path / "aliases.json"
    aliases.write_bytes('{"가계": "가게"}'.encode("cp949"))

    assert gc.report(str(csv_path), str(aliases)) == 2
    captured = capsys.readouterr()
    assert str(aliases) in captured.err
    assert "UTF-8" in captured.err
    assert captured.out == ""


@pytest.mark.parametrize("value", [["가게"], None, "", "  "])
def test_an_alias_value_that_is_not_a_name_exits_2(tmp_path, capsys, value):
    csv_path = tmp_path / "review_candidates.csv"
    _write_csv(csv_path, [_row("가게"), _row("가계")])
    aliases = tmp_path / "aliases.json"
    aliases.write_text(json.dumps({"가개": "가게", "가계": value}), encoding="utf-8")

    assert gc.report(str(csv_path), str(aliases)) == 2
    captured = capsys.readouterr()
    assert str(aliases) in captured.err
    assert "'가계'" in captured.err
    assert "'가개'" not in captured.err
    assert captured.out == ""


@pytest.mark.parametrize("spelling", ["가게", " 가게 ", unicodedata.normalize("NFD", "가게")])
def test_a_self_alias_exits_2_with_a_message(tmp_path, capsys, spelling):
    csv_path = tmp_path / "review_candidates.csv"
    _write_csv(csv_path, [_row("가게"), _row("가계")])
    aliases = tmp_path / "aliases.json"
    aliases.write_text(json.dumps({spelling: "가게", "가계": "가게"}), encoding="utf-8")

    assert gc.report(str(csv_path), str(aliases)) == 2
    captured = capsys.readouterr()
    assert str(aliases) in captured.err
    assert "'가게'" in captured.err
    assert "'가계'" not in captured.err
    assert captured.out == ""


@pytest.mark.parametrize(("content", "named"), [
    pytest.param('{"가게": "나게", "가계": "나게", "나게": "다게"}', ["'가게'", "'나게'"], id="chain"),
    pytest.param('{"가게": "나게", "나게": "가게"}', ["'가게'", "'나게'"], id="cycle"),
    pytest.param('{"  ": "가게"}', ["'  '", "'가게'"], id="blank-spelling"),
    pytest.param('{"": "가게"}', ["''", "'가게'"], id="empty-spelling"),
    pytest.param('{"가계": "  "}', ["'가계'"], id="blank-target"),
    pytest.param('{"가계": null}', ["'가계'"], id="target-not-text"),
    pytest.param('{" 가게": "가게"}', ["'가게'"], id="self-alias"),
    pytest.param('["가계", "가게"]', [], id="not-an-object"),
    pytest.param('{"가계": "가게"', [], id="truncated"),
    pytest.param('{"가계": "가게"}'.encode("cp949"), ["UTF-8"], id="cp949"),
    pytest.param('{"가계": "가게"}'.encode("utf-8-sig"), [], id="byte-order-mark"),
])
def test_the_report_refuses_every_alias_file_the_build_refuses(tmp_path, capsys, content, named):
    csv_path = tmp_path / "review_candidates.csv"
    _write_csv(csv_path, [_row("가게"), _row("가계"), _row("나게", lat="36.7"),
                          _row("다게", lat="36.8")])
    aliases = tmp_path / "aliases.json"
    aliases.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))

    with pytest.raises(DatasetUnusable) as refusal:
        load_aliases(aliases)

    assert gc.report(str(csv_path), str(aliases)) == 2
    captured = capsys.readouterr()
    assert captured.err.strip() == str(refusal.value)
    for text in [str(aliases), *named]:
        assert text in captured.err
    assert captured.out == ""


def test_the_report_names_the_unapproved_target_the_build_refuses(tmp_path, capsys):
    # The one alias rule that needs the queue, so the build checks it in `load_approved`. The
    # report names the target and goes on: approving its row may be the next step of the review.
    csv_path = tmp_path / "review_candidates.csv"
    _write_csv(csv_path, [_row("가게", address="청주시"), _row("나게", status="pending")])
    aliases = tmp_path / "aliases.json"
    aliases.write_text('{"가게": "나게"}', encoding="utf-8")

    with pytest.raises(DatasetUnusable, match="'나게', which is on no approved row"):
        load_approved(csv_path, load_aliases(aliases))

    assert gc.report(str(csv_path), str(aliases)) == 0
    out = capsys.readouterr().out
    assert "merges into '나게'" in out
    assert "nothing to decide" not in out


def test_the_report_runs_as_a_script_outside_the_repository(tmp_path):
    # Under pytest `collector` is importable anyway; only a real run shows the script finds it.
    csv_path = tmp_path / "review_candidates.csv"
    _write_csv(csv_path, [_row("가게"), _row("가계")])

    run = subprocess.run(
        [sys.executable, str(skill_script_path("geocode_candidates")), "--report",
         "--csv", str(csv_path), "--aliases", str(tmp_path / "absent.json")],
        cwd=tmp_path, capture_output=True, encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"})

    assert run.returncode == 0, run.stderr
    assert "awaiting a merge decision" in run.stdout


# --- writing the queue ------------------------------------------------------


def test_a_month_run_appends_pending_rows_and_keeps_the_reviewers_work(tmp_path, monkeypatch):
    # The queue holds every human verdict, so the whole file is compared, not a few fields.
    queue = tmp_path / "queue.csv"
    header = ",".join([*gc.FIELDS, "memo"])
    blanks = "," * (len(gc.FIELDS) - 6)
    queue.write_text(
        f"{header}\r\napproved,가게,가게,가게,2026-06,3{blanks},단골\r\n",
        encoding="utf-8", newline="")
    month = tmp_path / "out" / "2026-07"
    month.mkdir(parents=True)
    (month / "normalized_places.json").write_text(json.dumps({"places": [
        {"canonicalName": "가게", "displayName": "가게", "rawNames": ["가게"],
         "visits": 2, "addresses": []},
        {"canonicalName": "새집", "displayName": "새 집", "rawNames": ["새 집", "새집"],
         "visits": 1, "addresses": ["청주시 강내면"]},
    ]}), encoding="utf-8")
    monkeypatch.setattr(gc, "credentials", lambda: ("id", "secret"))
    monkeypatch.setattr(gc, "lookup", lambda name, *_: ([], name))
    monkeypatch.setattr("sys.argv", ["geocode_candidates.py", "--month", "2026-07",
                                     "--out-dir", str(tmp_path / "out"), "--csv", str(queue)])

    assert gc.main() == 0

    assert queue.read_bytes().decode("utf-8") == (
        f"{header}\r\n"
        f"approved,가게,가게,가게,2026-06;2026-07,5{blanks},단골\r\n"
        "pending,새집,새 집,새 집 | 새집,2026-07,1,,,,,,,0,,,새집,"
        "no geocoding hit; disclosed 소재지: 청주시 강내면,\r\n")
    assert list(tmp_path.glob("*.tmp")) == []


def test_a_month_run_stops_before_any_lookup_when_a_row_has_extra_cells(
        tmp_path, monkeypatch, capsys):
    queue = tmp_path / "queue.csv"
    _write_csv(queue, [_row("가게", note="first| second")])
    queue.write_bytes(queue.read_bytes().replace(b"first| second", b"first, second"))
    before = queue.read_bytes()
    month = tmp_path / "out" / "2026-07"
    month.mkdir(parents=True)
    (month / "normalized_places.json").write_text(json.dumps({"places": [
        {"canonicalName": "새집", "displayName": "새집", "rawNames": ["새집"],
         "visits": 1, "addresses": []},
    ]}), encoding="utf-8")
    looked_up = []
    monkeypatch.setattr(gc, "credentials", lambda: ("id", "secret"))
    monkeypatch.setattr(gc, "lookup", lambda name, *_: (looked_up.append(name) or [], name))
    monkeypatch.setattr("sys.argv", ["geocode_candidates.py", "--month", "2026-07",
                                     "--out-dir", str(tmp_path / "out"), "--csv", str(queue)])

    with pytest.raises(SystemExit) as excinfo:
        gc.main()

    assert excinfo.value.code == 2
    assert "line 2" in capsys.readouterr().err
    assert looked_up == []
    assert queue.read_bytes() == before


@pytest.mark.parametrize("variant", [unicodedata.normalize("NFD", "가"), "\ufeff가", "가\ufeff"])
def test_monthly_name_forms(tmp_path, monkeypatch, variant):
    month = tmp_path / "2026-07"
    month.mkdir()
    rows = [{"venue": name, "amount": 1, "date": "2026-07-01"}
            for name in [variant, "가"]]
    (month / "raw_transactions.json").write_text(json.dumps({"transactions": rows}))
    args = ["--month", month.name, "--out-dir", str(tmp_path)]
    monkeypatch.setattr(sys, "argv", ["normalize_places.py", *args])
    assert load_skill_script("normalize_places").main() == 0
    places = json.loads((month / "normalized_places.json").read_text(encoding="utf-8"))["places"]
    assert [p["canonicalName"] for p in places] == ["가"]
    assert places[0]["rawNames"] == [variant, "가"]

    queue = tmp_path / "queue.csv"
    _write_csv(queue, [_row(f" {variant} ", months="2026-06", note="keep")])
    before = gc.load_existing(str(queue))[0][0]
    monkeypatch.setattr(gc, "credentials", lambda: ("id", "secret"))
    monkeypatch.setattr(gc, "lookup", lambda *_: pytest.fail("existing name looked up"))
    monkeypatch.setattr(sys, "argv", ["geocode_candidates.py", *args, "--csv", str(queue)])
    assert gc.main() == 0
    assert gc.main() == 0
    assert gc.load_existing(str(queue))[0] == [
        {**before, "months": "2026-06;2026-07", "visits": "3"}]

    _write_csv(queue, [before, _row("가")])
    original = queue.read_bytes()
    assert gc.main() == 2
    assert queue.read_bytes() == original

    # Older month files could carry both spellings as separate entries.
    _write_csv(queue, [before])
    original = queue.read_bytes()
    places.append({**places[0], "canonicalName": variant})
    (month / "normalized_places.json").write_text(json.dumps({"places": places}))
    assert gc.main() == 2
    assert queue.read_bytes() == original


@pytest.mark.parametrize("second", ["가", " 가 ", unicodedata.normalize("NFD", "가")])
def test_alias_name_forms(tmp_path, second, capsys):
    queue = tmp_path / "queue.csv"
    _write_csv(queue, [_row("나"), _row("다")])
    aliases = tmp_path / "aliases.json"
    aliases.write_text(f'{{"가":"나","{second}":"다"}}', encoding="utf-8")
    with pytest.raises(DatasetUnusable, match="가"):
        load_aliases(aliases)
    assert gc.report(str(queue), str(aliases)) == 2
    assert str(aliases) in capsys.readouterr().err

    aliases.write_text(f'{{"가":"나","{second}":" 나 "}}', encoding="utf-8")
    assert load_aliases(aliases) == {"가": "나"}
    assert gc.report(str(queue), str(aliases)) == 0


def test_concurrent_review_survives_month_run(tmp_path, monkeypatch):
    queue = tmp_path / "queue.csv"
    _write_csv(queue, [_row("A", status="pending")])
    month = tmp_path / "2026-07"
    month.mkdir()
    (month / "normalized_places.json").write_text(json.dumps({
        "month": month.name, "places": [
            {"canonicalName": "B", "displayName": "B", "rawNames": ["B"],
             "visits": 1, "addresses": []}]}), encoding="utf-8")

    def review_during_lookup(name, *_):
        with monkeypatch.context() as context:
            context.setattr(sys, "argv", ["apply_review.py", "--csv", str(queue), "--reject", "A"])
            assert load_skill_script("apply_review").main() == 0
        return [], name

    monkeypatch.setattr(gc, "credentials", lambda: ("id", "secret"))
    monkeypatch.setattr(gc, "lookup", review_during_lookup)
    monkeypatch.setattr(sys, "argv", ["geocode_candidates.py", "--month", month.name,
                                     "--out-dir", str(tmp_path), "--csv", str(queue)])
    with pytest.raises(SystemExit, match="changed"):
        gc.main()
    rows, _ = gc.load_existing(str(queue))
    assert [(r["canonical_name"], r["status"]) for r in rows] == [("A", "rejected")]
    assert not (tmp_path / "queue.csv.tmp").exists()


def test_mixed_month_cannot_add_visits_to_queue(tmp_path, monkeypatch):
    queue = tmp_path / "queue.csv"
    _write_csv(queue, [_row("A", months="2026-06")])
    before = queue.read_bytes()
    month = tmp_path / "2026-07"
    month.mkdir()
    (month / "normalized_places.json").write_text(json.dumps({
        "month": "2026-06", "places": [{"canonicalName": "A", "visits": 1}]}), encoding="utf-8")
    monkeypatch.setattr(gc, "credentials", lambda: ("id", "secret"))
    monkeypatch.setattr(sys, "argv", ["geocode_candidates.py", "--month", month.name,
                                     "--out-dir", str(tmp_path), "--csv", str(queue)])
    assert gc.main() == 2
    assert queue.read_bytes() == before


@pytest.mark.parametrize("active", [None, "ncp"])
def test_read_timeout_retries_the_query(monkeypatch, active):
    calls = []
    sleeps = []

    def reply(backend, *_):
        calls.append(backend)
        if len(calls) == 1:
            raise TimeoutError("read timed out")
        return [{"title": "A"}]

    monkeypatch.setattr(gc, "_active", active)
    monkeypatch.setattr(gc, "_call", reply)
    monkeypatch.setattr(gc.time, "sleep", sleeps.append)
    assert gc.search("A", "id", "secret") == [{"title": "A"}]
    assert calls == ["ncp", "ncp"]
    assert sleeps == [1.0]


def test_read_timeout_stops_after_network_budget(monkeypatch):
    sleeps = []

    def timeout(*_):
        raise TimeoutError("read timed out")

    monkeypatch.setattr(gc, "_active", "ncp")
    monkeypatch.setattr(gc, "_call", timeout)
    monkeypatch.setattr(gc.time, "sleep", sleeps.append)
    with pytest.raises(TimeoutError):
        gc.search("A", "id", "secret")
    assert sleeps == [1.0, 2.0]


def test_coordinate_precision_does_not_hide_merge_candidates():
    rows = [_row("A", lat="36.600", lng="127.30"), _row("B"),
            _row("C", lat="36.6000001")]
    assert gc.coordinate_clusters(rows) == [("36.6,127.3", rows[:2])]


def _collect(tmp_path, monkeypatch, month, visits):
    directory = tmp_path / month
    directory.mkdir(exist_ok=True)
    places = [{"canonicalName": name, "displayName": name, "rawNames": [name],
               "visits": count, "addresses": []} for name, count in visits.items()]
    (directory / "normalized_places.json").write_text(
        json.dumps({"month": month, "places": places}), encoding="utf-8")
    queue = tmp_path / "queue.csv"
    monkeypatch.setattr(gc, "credentials", lambda: ("id", "secret"))
    monkeypatch.setattr(sys, "argv", ["geocode_candidates.py", "--month", month,
                                     "--out-dir", str(tmp_path), "--csv", str(queue)])
    assert gc.main() == 0
    return gc.load_existing(str(queue))[0]


def test_corrected_month_replaces_visits(tmp_path, monkeypatch):
    queue = tmp_path / "queue.csv"
    _write_csv(queue, [_row("가", months="2026-06", visits="2", note="keep")])
    monkeypatch.setattr(gc, "lookup", lambda *_: pytest.fail("existing name looked up"))
    original, = _collect(tmp_path, monkeypatch, "2026-06", {"가": 2})
    row, = _collect(tmp_path, monkeypatch, "2026-07", {"가": 1})
    assert row["visits"] == "3"
    for _ in range(2):
        row, = _collect(tmp_path, monkeypatch, "2026-07", {"가": 3})
        assert row == {**original, "visits": "5", "months": "2026-06;2026-07"}
    for _ in range(2):
        assert _collect(tmp_path, monkeypatch, "2026-07", {}) == [original]
    assert _collect(tmp_path, monkeypatch, "2026-06", {}) == [
        {**original, "visits": "0", "months": ""}]


def test_missing_history_preserves_the_review_total(tmp_path, monkeypatch, capsys):
    queue = tmp_path / "queue.csv"
    _write_csv(queue, [_row("A", months="2026-06;2026-07", visits="5", status="rejected")])
    before = queue.read_bytes()
    for current in ({"A": 4}, {}):
        _collect(tmp_path, monkeypatch, "2026-07", current)
        assert queue.read_bytes() == before
        assert "2026-06" in capsys.readouterr().err


def test_single_local_match_still_needs_review(tmp_path, monkeypatch):
    match = {"title": "Shop", "category": "음식점", "address": "충북 청주시",
             "mapx": "1273000000", "mapy": "366000000"}
    monkeypatch.setattr(gc, "lookup", lambda name, *_: ([match], name))
    row, = _collect(tmp_path, monkeypatch, "2026-07", {"Shop": 1})
    assert (row["candidate_count"], row["status"]) == ("1", "pending")


@pytest.mark.parametrize("failure", [TimeoutError("read timed out"),
                                     HTTPError("", 429, "busy", {}, None)])
def test_retry_stays_on_fallback(monkeypatch, failure):
    calls = []

    def reply(backend, *_):
        calls.append(backend)
        if backend == "ncp":
            if len(calls) > 1:
                raise TimeoutError("unavailable")
            raise HTTPError("", 401, "wrong gateway", {}, None)
        if calls.count("legacy") == 1:
            raise failure
        return [{"title": "A"}]

    monkeypatch.setattr(gc, "_active", None)
    monkeypatch.setattr(gc, "_call", reply)
    monkeypatch.setattr(gc.time, "sleep", lambda _: None)
    assert gc.search("A", "id", "secret") == [{"title": "A"}]
    assert calls == ["ncp", "legacy", "legacy"]
    assert gc.active_backend() == "legacy"
