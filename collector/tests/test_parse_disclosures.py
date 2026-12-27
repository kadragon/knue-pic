"""Stage 2's shared receipts and repeated tables.

A 사용처 cell naming two shops used to be dropped whole, one visit at a time.
It is split here rather than in stage 3 because ``build_places.py`` joins a
transaction to a place through that raw string: once it is a join key, only one
of the two shops can ever be reached.

The direction that matters is *not inflating*. A split that hands each named
venue the full receipt would make a shared bill look like two full visits worth
of money, and money is the rank tiebreaker — so the unnamed "외 N곳" venues keep
counting toward the divisor even though they publish nothing.
"""

from __future__ import annotations

import pytest

from collector.tests.skill_scripts import load_skill_script

pd = load_skill_script("parse_disclosures")


def test_single_venue_is_returned_untouched():
    assert pd.split_venues("까망염소", 12000) == [("까망염소", 12000)]


def test_comma_row_becomes_one_visit_per_named_venue():
    assert pd.split_venues("산하춘, 카페에바나나", 80000) == [
        ("산하춘", 40000), ("카페에바나나", 40000)]


def test_slash_and_및_separate_venues_too():
    assert pd.split_venues("소복소복 / 산하춘 및 숲", 90000) == [
        ("소복소복", 30000), ("산하춘", 30000), ("숲", 30000)]


def test_unnamed_venues_take_their_share_out_with_them():
    # "외 1곳" is a second venue nothing names: 소복소복 gets half, not all of it.
    assert pd.split_venues("소복소복 외 1곳", 60000) == [("소복소복", 30000)]
    assert pd.split_venues("소복소복 외 3곳", 60000) == [("소복소복", 15000)]


def test_row_naming_no_venue_at_all_is_dropped():
    assert pd.split_venues("외 2곳", 50000) == []


def test_remainder_is_dropped_rather_than_handed_to_a_venue():
    # Both one and two leftover won belong to no venue.
    for amount in (100, 101):
        assert pd.split_venues("가, 나, 다", amount) == [("가", 33), ("나", 33), ("다", 33)]


@pytest.mark.parametrize(("venue", "share"), [("Shop", 1000), ("Shop, Shop", 500)])
@pytest.mark.parametrize(("attachments", "kept", "dropped"), [
    ([(1,)], 1, 0),       # One visit per venue in a single row.
    ([(2,)], 2, 0),       # Two identical payments in one sheet.
    ([(1,), (1,)], 1, 1),  # One table attached twice.
    ([(2,), (2,)], 2, 2),  # Both attachments contain both payments.
    ([(1, 2)], 2, 1),      # A second sheet adds one more payment.
])
def test_equal_visits_per_table(monkeypatch, attachments, kept, dropped, venue, share):
    row = {"date": "2026-01-01", "venue": venue, "amount": 1000, "purpose": "Lunch"}

    def read_tables(path, year, month):
        return [pd.Table(str(i), [row] * count, {})
                for i, count in enumerate(attachments[int(path)])]

    monkeypatch.setattr(pd, "read_tables", read_tables)
    files = [{"filename": str(i), "path": str(i)} for i in range(len(attachments))]
    post = {"nttNo": 1, "department": "Test", "files": files}
    reading = pd.read_post(post, "", 2026, 1)
    assert [(t["venue"], t["amount"]) for t in reading.transactions] == [("Shop", share)] * kept
    assert reading.duplicates == dropped


def test_second_table_adds_a_different_payment_at_the_same_venue(monkeypatch):
    row = {"date": "2026-07-01", "venue": "Shop", "amount": 1000}
    tables = [pd.Table("first", [row], {}),
              pd.Table("second", [{**row, "amount": 2000}], {})]
    monkeypatch.setattr(pd, "read_tables", lambda *_: tables)
    post = {"nttNo": 1, "department": "Test", "files": [{"filename": "a", "path": "a"}]}
    reading = pd.read_post(post, "", 2026, 7)
    assert sorted(t["amount"] for t in reading.transactions) == [1000, 2000]
