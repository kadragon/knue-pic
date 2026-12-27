"""Stage 3 produces the monthly inputs for review and publication."""

import json
import sys

from collector.tests.skill_scripts import load_skill_script


def normalize(tmp_path, monkeypatch, payments, **rules):
    month = tmp_path / "2026-07"
    month.mkdir()
    rows = [{"venue": venue, "date": "2026-07-01", "amount": amount, "department": "Test"}
            for venue, amount in payments]
    (month / "raw_transactions.json").write_text(json.dumps({"transactions": rows}))
    exclusions = tmp_path / "rules.json"
    exclusions.write_text(json.dumps(rules))
    monkeypatch.setattr(sys, "argv", ["normalize_places.py", "--month", month.name,
                                     "--out-dir", str(tmp_path), "--exclusions", str(exclusions)])
    assert load_skill_script("normalize_places").main() == 0
    return json.loads((month / "normalized_places.json").read_text(encoding="utf-8"))


def test_unsplit_receipt_is_not_a_single_venue(tmp_path, monkeypatch):
    result = normalize(tmp_path, monkeypatch, [("A / B", 3000)])
    assert result["places"] == []
    assert [r["venue"] for r in result["ambiguousRows"]] == ["A / B"]


def test_exact_exception_overrides_a_broad_exclusion(tmp_path, monkeypatch):
    result = normalize(tmp_path, monkeypatch, [("A마트", 1000), ("B마트", 2000)],
                       includeExact=["A마트"], excludeKeywords=["마트"])
    assert [p["canonicalName"] for p in result["places"]] == ["A마트"]
    assert [p["canonicalName"] for p in result["excluded"]] == ["B마트"]


def test_spelling_variants_contribute_both_payments(tmp_path, monkeypatch):
    result = normalize(tmp_path, monkeypatch, [("A 카페", 1000), ("A까페", 2000)])
    place, = result["places"]
    assert (place["canonicalName"], place["visits"], place["totalAmount"]) == ("A카페", 2, 3000)
