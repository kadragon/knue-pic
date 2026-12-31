"""Build ``data/places.json`` from approved review rows and the collected transactions.

This is step 7 of ``docs/workflows.md`` -> ``data-update``, the hole between the collector (which
fills ``review_candidates.csv``; implemented as the ``knue-expense-collect`` skill) and
``collector/validate.py`` (which gates publication). It reads only files the operator already has
and writes exactly two: the dataset and the canonical ID map.

Two invariants shape everything below.

**Only approved rows publish** (``AGENTS.md`` Golden Principle 2). A row is copied into the dataset
when its ``status`` is exactly ``approved``; anything else -- pending, rejected, blank, a second row
sharing the same ``canonical_name`` -- yields no place. Ambiguity is never resolved in favour of
publishing: two approved rows for one canonical name stop the run.

**Canonical IDs survive across runs** (``docs/architecture.md`` -> Canonical ID). The map in
``collector/id_map.json`` is the memory; losing it silently resets every rank history, so it is
committed, appended to and never rewritten. An ID is assigned once and never reused, including
after the place leaves the queue.

The rolling-window bounds and the month end that anchors them are imported from
``collector.validate`` rather than restated, so the build and the gate that judges it cannot drift
apart.

``collector/`` is never imported by ``src/`` and never imports it; this module is standard library
only.
"""

from __future__ import annotations

# `docs/runbook.md` -> Prerequisites declares Python 3.11+ for the collector; nothing here may use
# a newer stdlib name.
import argparse
import json
import os
import shutil
import sys
import tempfile
import urllib.parse
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Iterable

from collector.kinds import derive_kind
from collector.validate import (DatasetUnusable, as_number, month_end, normalize_name,
                                parse_iso_date, read_id_map, read_queue, text_or_none, window_floor)

# `restaurant_%06d`, assigned once and never reused (`docs/architecture.md` -> Canonical ID).
ID_FORMAT = "restaurant_%06d"

# The loader rejects a place whose `category` is empty (`src/data/load.ts` -> `requireText`), and
# the CSV's category is a Naver taxonomy path (`한식>육류,고기요리`) whose first segment is the
# cuisine the UI shows. A row that was classified but carries no category is published as `기타`
# rather than dropped: it is approved, so a human already decided it belongs on the map.
UNCLASSIFIED_CATEGORY = "기타"

# A search link, not an invented place ID. The collector never learns Naver's internal place id, so
# composing one would be a fabrication; a search URL is a claim the data supports. `map.naver.com`
# is a `naver.com` host, so `requireNaverUrl` in `src/data/load.ts` and check 10 both accept it.
NAVER_SEARCH_PREFIX = "https://map.naver.com/p/search/"

DEFAULT_CANDIDATES = Path("review_candidates.csv")
DEFAULT_OUT_DIR = Path("collector/out")
DEFAULT_ID_MAP = Path("collector/id_map.json")
DEFAULT_ALIASES = Path("collector/aliases.json")
DEFAULT_OUTPUT = Path("data/places.json")

APPROVED = "approved"

EXIT_OK = 0
# Mirrors `collector/validate.py`: 2 means the run itself could not proceed. There is no exit 1
# here -- this module either produces a dataset or refuses to.
EXIT_UNUSABLE = 2

REQUIRED_CSV_COLUMNS = ("status", "canonical_name", "display_name", "category",
                        "address", "road_address", "lat", "lng")


@dataclass(frozen=True)
class Approved:
    """One approved review row, with the fields the dataset needs already parsed."""

    canonical_name: str
    display_name: str
    category: str
    kind: str
    address: str
    lat: float
    lng: float
    # `None` when the path has no distinct second segment; the key is then left out of the place.
    subcategory: str | None = None


def text(value: Any) -> str:
    """Trim a CSV field before parsing it."""
    return value.strip() if isinstance(value, str) else ""


def parse_float(value: str) -> float | None:
    """The number the text denotes, or ``None``. Finiteness is ``as_number``'s job, not this."""
    try:
        return float(value)
    except ValueError:
        return None


def derive_subcategory(category_path: str) -> str | None:
    """The second segment of the Naver taxonomy path, in NFC, or ``None``.

    ``category`` keeps only the first segment, and the roots are inconsistent: one kind of
    restaurant arrives as `음식점>한식` or as `한식>육류,고기요리`, so the first segment alone
    says `음식점` for one and `한식` for the other. The second is the finer label the 업종 badge
    can show. Published only when it says something the first does not — a blank segment, a path
    with one segment, a segment repeating the first, or a path with no first segment (published
    as `기타`, under which a second segment would describe a parent nobody sees) yields ``None``,
    and the place carries no ``subcategory`` key at all.
    """
    segments = category_path.split(">")
    if len(segments) < 2:
        return None
    first = normalize_name(segments[0])
    second = normalize_name(segments[1])
    if first is None or second is None or second == first:
        return None
    return second


def load_aliases(path: Path) -> dict[str, str]:
    """``alias canonical_name`` -> ``representative canonical_name``, the operator's merge map.

    The disclosures spell one business several ways -- `신토불이교원대점` and `신토불이`,
    four spellings of `본도시락 오송점` -- and stage 3 of the collector merges only exact
    normalised matches on purpose (`docs/architecture.md` -> Build), so those arrive as separate
    approved rows and publish as separate places with their visits split between them. This file is
    where the reviewer says they are one business; nothing merges that is not written here.

    Keys and values are NFC (``normalize_name``) like every other join key in this module: the
    operator edits this file and the queue by hand, and a decomposed spelling in one of them would
    otherwise name a place the other does not have.

    A missing file is an empty map, not an error -- a repo that has never needed a merge has no
    reason to carry one.

    Fails closed on a self-alias and on a chain (a target that is itself a key). A chain has no
    defensible single answer -- resolving it would depend on dict order -- and both are far more
    likely to be a typo than an intent.
    """
    if not path.exists():
        return {}
    # Preserve repeated keys until both targets have been checked. Arrays stay lists.
    payload = read_json(path, object_pairs_hook=tuple)
    if not isinstance(payload, tuple):
        raise DatasetUnusable(f"{path} must be a JSON object of alias -> canonical name")

    aliases: dict[str, str] = {}
    for key, value in payload:
        alias = normalize_name(key) or ""
        target = normalize_name(value) if isinstance(value, str) else None
        if not alias or not target:
            raise DatasetUnusable(
                f"{path}: {key!r} -> {value!r} is not a usable canonical name pair")
        if alias == target:
            raise DatasetUnusable(f"{path}: {alias!r} is aliased to itself")
        if alias in aliases and aliases[alias] != target:
            raise DatasetUnusable(
                f"{path}: {alias!r} points at both {aliases[alias]!r} and {target!r} — "
                "choose one representative")
        aliases[alias] = target

    for alias, target in aliases.items():
        if target in aliases:
            raise DatasetUnusable(
                f"{path}: {alias!r} points at {target!r}, which is itself an alias for "
                f"{aliases[target]!r} — resolve the chain to a single representative")
    return aliases


def load_approved(path: Path, aliases: dict[str, str]) -> dict[str, Approved]:
    """Approved rows keyed by ``canonical_name``, minus the ones ``aliases`` merges away.

    The key is the canonical name because that is what the normalizer writes into
    ``normalized_places.json`` and therefore the only join available to the transaction pass. It is
    also the key ``collector/validate.py`` check 9 joins approvals on, through the ID map this
    module writes — so the build and the gate file a place under the same name or neither does.

    Both names are keyed in NFC (``normalize_name``). The operator edits this file by hand, so one
    business can arrive composed on one row and decomposed on another; keying on the raw code
    points would build it as two places with two IDs, and would write a ``name`` that check 9 —
    which normalizes too — then reads as belonging to a different row.

    Fails closed. A duplicated canonical name, a missing coordinate or an unparseable one on an
    *approved* row raises: with no defensible answer to "which row was approved?", publishing
    either is exactly what Golden Principle 2 forbids.
    """
    rows = read_queue(path, REQUIRED_CSV_COLUMNS)

    # Every row's display name, not just the approved ones. The published `name` is this column,
    # and check 11 (`unique-name`) calls one business published twice a defect, so two rows carrying
    # one display name are two places the gate then rejects — whatever their statuses, since a
    # pending row is one operator edit away from being approved into that collision.
    display_rows: dict[str, list[int]] = {}
    canonical_rows: dict[str, list[int]] = {}
    for number, row in rows:
        name = normalize_name(row.get("display_name"))
        if name is not None:
            display_rows.setdefault(name, []).append(number)
        # The canonical name is indexed on the same any-status terms, because it is the key check 9
        # joins approvals on: `load_approvals` in `validate.py` calls a canonical name ambiguous the
        # moment a *second* row carries it, whatever that row's status. An approved-rows-only guard
        # here would build a place, mint it a permanent ID, and hand the gate a dataset it can only
        # refuse — the build and the gate disagreeing about what one name is.
        canonical = normalize_name(row.get("canonical_name"))
        if canonical is not None:
            canonical_rows.setdefault(canonical, []).append(number)

    approved: dict[str, Approved] = {}
    for number, row in rows:
        if text(row.get("status")) != APPROVED:
            continue
        canonical = normalize_name(row.get("canonical_name")) or ""
        if not canonical:
            raise DatasetUnusable(f"{path} line {number}: approved row has no canonical_name")
        others = [line for line in canonical_rows.get(canonical, ()) if line != number]
        if others:
            raise DatasetUnusable(
                f"{path} line {number}: canonical_name {canonical!r} is on more than one row "
                f"(also line {others[0]}) — check 9 reads that as ambiguous whatever the other "
                "row's status; resolve the duplicate before building")

        # A merged spelling publishes no place of its own: `collect_transactions` sends its visits
        # to the representative instead. Skipping here rather than after the field checks is
        # deliberate — a row that publishes nothing must not be held to what a published row needs,
        # and the canonical-name guard above still ran, which is the one check 9 mirrors.
        if canonical in aliases:
            continue

        # `display_name` is what gets published as the place's `name`, so it carries two
        # obligations of its own. A blank one must not fall back to the canonical name: the queue
        # is what the operator reads, and a place named by a string that appears nowhere in it is
        # unreviewable — check 7 would reject the blank anyway, one deploy later. A repeated one is
        # the collision check 11 refuses to publish, on *any* row, approved or not; refusing it here
        # costs an operator one edit instead of a minted ID and a blocked deploy.
        display = normalize_name(row.get("display_name")) or ""
        if not display:
            raise DatasetUnusable(
                f"{path} line {number}: approved row {canonical!r} has no display_name — "
                "that column is the place's published name")
        others = [line for line in display_rows.get(display, ()) if line != number]
        if others:
            raise DatasetUnusable(
                f"{path} line {number}: display_name {display!r} is on more than one row "
                f"(also line {others[0]}) — resolve the duplicate before building")

        # The road address is what a visitor would type into a map; the parcel address is the
        # fallback for the rows Naver returned without one.
        address = text_or_none(row.get("road_address")) or text_or_none(row.get("address"))
        if not address:
            raise DatasetUnusable(f"{path} line {number}: approved row {display!r} has no address")

        # NFC like every other join key: `src/stats/search.ts` groups the filter options by
        # exact `category` string, so a decomposed spelling would render a second, visually
        # identical option hiding the composed one's places.
        category_path = text(row.get("category"))
        category = normalize_name(category_path.split(">")[0]) or UNCLASSIFIED_CATEGORY
        subcategory = derive_subcategory(category_path)
        # From the whole path, not the truncated `category` above: the segment that separates a
        # café from a lunchbox shop is usually not the first one (`collector/kinds.py`).
        kind = derive_kind(category_path)

        # `float` parses "nan" and "inf" without complaint, and `json.dumps` then writes bare
        # `NaN`/`Infinity` — tokens no browser JSON parser accepts, which turns a data defect into
        # a whole dataset the site cannot load. `as_number` is the same finiteness test the gate
        # applies, so the build cannot emit a coordinate the gate would call unusable.
        lat = as_number(parse_float(text(row.get("lat"))))
        lng = as_number(parse_float(text(row.get("lng"))))
        if lat is None or lng is None:
            raise DatasetUnusable(
                f"{path} line {number}: approved row {display!r} has unusable coordinates "
                f"({row.get('lat')!r}, {row.get('lng')!r})")

        approved[canonical] = Approved(canonical, display, category, kind, address, lat, lng,
                                       subcategory)

    # An alias pointing at a name no approved row carries is the silent-loss case this whole
    # mechanism exists to prevent: `collect_transactions` would resolve the merged spelling to that
    # name, find it unapproved, and drop every one of its visits with nothing said.
    for alias, target in sorted(aliases.items()):
        if target not in approved:
            raise DatasetUnusable(
                f"alias {alias!r} points at {target!r}, which is on no approved row — "
                "its visits would be dropped rather than merged")
    return approved


def read_json(path: Path, *, object_pairs_hook=None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=object_pairs_hook)
    except UnicodeDecodeError as cause:
        # A Korean Windows editor saves "ANSI" text as CP949.
        raise DatasetUnusable(
            f"{path} is not UTF-8 text ({cause}) — save the file as UTF-8") from cause
    except (OSError, ValueError) as cause:
        raise DatasetUnusable(f"{path} could not be read as JSON: {cause}") from cause


def month_dirs(out_dir: Path) -> list[Path]:
    """Every ``collector/out/<month>/`` holding both files this build needs, oldest first.

    A month directory missing one of the two files is skipped rather than fatal: an interrupted
    collection leaves a partial directory behind, and the months that did complete are still
    publishable. The summary reports how many months were read so a silent skip is visible.

    A directory that does hold both files must be named ``YYYY-MM``. The name is what anchors
    ``updatedAt`` (``coverage_end``), so it is checked here, where every build reads it, rather than
    only on the path that derives the anchor: the same ``collector/out/`` must not pass or fail
    depending on whether ``--updated-at`` was given.
    """
    if not out_dir.is_dir():
        return []
    found = [child for child in sorted(out_dir.iterdir())
             if (child / "normalized_places.json").is_file()
             and (child / "raw_transactions.json").is_file()]
    for month in found:
        if parse_iso_date(f"{month.name}-01") is None:
            raise DatasetUnusable(f"{month} holds month data but is not named YYYY-MM; rename it")
    return found


def no_month_data(out_dir: Path) -> DatasetUnusable:
    return DatasetUnusable(
        f"{out_dir} holds no month directory with both normalized_places.json and "
        "raw_transactions.json — nothing to build from. Run the collection skill first")


def coverage_end(out_dir: Path, months: list[Path]) -> date:
    """The last day of the newest collected month — the default ``updatedAt``.

    Not the build date. A month is disclosed only after it ends, so a build run on any day of month
    M+1 has no data for M+1 yet; anchoring there would make the newest bar of every chart, and the
    back half of every period window, a month nothing could have reached, drawn the same as a month
    with no visits. The collected months are what the file actually covers, so they set the anchor,
    which also keeps a build that runs before the latest month is collected honest about it.

    ``month_dirs`` has already refused any directory not named ``YYYY-MM``, so its sorted order is
    chronological and the last entry is the newest month.
    """
    if not months:
        raise no_month_data(out_dir)
    year, month = (int(part) for part in months[-1].name.split("-"))
    return month_end(date(year, month, 1))


def check_anchor(updated_at: date, newest_end: date) -> None:
    """Refuse an ``--updated-at`` the browser would misread.

    Every browser window covers whole calendar months up to the anchor's month
    (``src/stats/period.ts``), so a mid-month anchor -- ``--updated-at`` typed as today's date out
    of habit -- publishes the rest of that month as a month with no visits. An anchor past the
    newest collected month does the same for whole months nothing could have reached. The gate
    checks the month-end half too (check 6); only the build can see ``collector/out/``.
    """
    if updated_at != month_end(updated_at):
        raise DatasetUnusable(
            f"--updated-at {updated_at} is not a month end; windows cover whole months, so name "
            "the last day of the newest collected month or omit the flag")
    if updated_at > newest_end:
        raise DatasetUnusable(
            f"--updated-at {updated_at} is past the newest collected month, which ends "
            f"{newest_end}; the months after it would publish as months with no visits")


def read_normalized(path: Path) -> dict[str, Any]:
    payload = read_json(path)
    if not isinstance(payload, dict) or not isinstance(payload.get("places"), list):
        raise DatasetUnusable(f"{path} has no 'places' list")
    if payload.get("month", path.parent.name) != path.parent.name:
        raise DatasetUnusable(
            f"{path} says month {payload['month']!r}, but its directory is {path.parent.name}")
    return payload


def raw_name_index(normalized: dict[str, Any]) -> dict[str, str]:
    """``raw venue name`` -> ``canonicalName``, for one month.

    Both sides of the key are NFC (``normalize_name``): the normalizer's output and the review
    queue are separate files that need not agree on a spelling, and a mismatch here drops every
    visit of an approved place rather than reporting anything.

    Only ``places`` is indexed. ``excluded`` holds the venues a classification rule rejected
    (a wholesaler, a print shop); their transactions must not reach the dataset, and leaving them
    out of the index is what drops them.
    """
    index: dict[str, str] = {}
    for place in normalized["places"]:
        if not isinstance(place, dict):
            continue
        canonical = normalize_name(place.get("canonicalName")) or ""
        if not canonical:
            continue
        raw_names = place.get("rawNames")
        for raw in raw_names if isinstance(raw_names, list) else []:
            name = normalize_name(raw) or ""
            if name:
                index[name] = canonical
    return index


def collect_transactions(
    out_dir: Path,
    approved: dict[str, Approved],
    aliases: dict[str, str],
    window_start: date,
    window_end: date,
) -> tuple[dict[str, list[dict[str, Any]]], int, int]:
    """Per-canonical-name transactions inside the window, the month count, and the unusable count.

    A transaction is kept only when its venue maps to an *approved* place. Every other outcome --
    a pending row, a rejected one, an excluded venue, a shared-receipt line the normalizer could
    not attribute -- is a venue this pass simply does not find, which is the correct result for all
    four, and is not counted as unusable.

    A row belonging to an approved place that is dropped anyway -- an unparseable date, a date
    outside its directory's month, a negative or non-numeric amount -- *is* counted and reported. Visits are the product's whole
    ranking signal, so an extraction regression that quietly halves a place's count would move it
    down the list with nothing saying so. Being outside the window is not a defect and is not
    counted; that is the trim doing its job.
    """
    by_place: dict[str, list[dict[str, Any]]] = {}
    unusable = 0
    months = month_dirs(out_dir)
    if not months:
        raise no_month_data(out_dir)
    for month in months:
        index = raw_name_index(read_normalized(month / "normalized_places.json"))
        payload = read_json(month / "raw_transactions.json")
        rows = payload.get("transactions") if isinstance(payload, dict) else None
        if not isinstance(rows, list):
            raise DatasetUnusable(f"{month / 'raw_transactions.json'} has no 'transactions' list")
        # The directory name is what anchors `updatedAt` and what the per-row month test below
        # reads, so a payload claiming another month means the two were mixed up on disk.
        if payload.get("month") != month.name:
            raise DatasetUnusable(
                f"{month / 'raw_transactions.json'} says month {payload.get('month')!r}, but its "
                f"directory is {month.name}; move it to the directory of the month it holds")

        for row in rows:
            if not isinstance(row, dict):
                continue
            canonical = index.get(normalize_name(row.get("venue")) or "")
            # The merge happens here, before the approval test: a spelling the operator merged away
            # is not approved under its own name, so resolving it afterwards would drop the visits
            # this map exists to keep. `load_approved` has already refused any alias whose target is
            # unapproved, so the lookup cannot land on a name that then fails the test below.
            if canonical is not None:
                canonical = aliases.get(canonical, canonical)
            if canonical is None or canonical not in approved:
                continue
            when = row.get("date")
            # `parse_iso_date`, not `date.fromisoformat`: on 3.11+ the latter also accepts
            # `20260703` and `2026-W28-1`, and the raw string is what gets written, so the build
            # would emit a date its own gate rejects at check 5. The gate's parser is the one that
            # decides what a date is.
            parsed = parse_iso_date(when)
            if parsed is None:
                unusable += 1
                continue
            # The collection skill keeps only the target month's rows, so a straggler here is an
            # extraction defect. Left to the window trim, one dated after the newest directory
            # would fall past the derived anchor and vanish uncounted.
            if f"{parsed:%Y-%m}" != month.name:
                unusable += 1
                continue
            if parsed < window_start or parsed > window_end:
                continue
            amount = as_number(row.get("amount"))
            if amount is None or amount < 0:
                unusable += 1
                continue
            # `json` round-trips an integral float as `230000.0`; the wire format and every
            # disclosed figure are whole won, so the integral case is normalised back to `int`.
            amount = int(amount) if amount.is_integer() else amount
            by_place.setdefault(canonical, []).append({"date": when, "amount": amount})

    for transactions in by_place.values():
        transactions.sort(key=lambda item: (item["date"], item["amount"]))
    return by_place, len(months), unusable


def load_id_map(path: Path) -> dict[str, str]:
    """Only a first build starts without a persisted canonical name -> ID map."""
    if not path.exists():
        return {}
    by_name, _ = read_id_map(path)
    return by_name


def next_index(id_map: dict[str, str]) -> int:
    """One past the highest number ever assigned.

    Derived from the map's own values rather than from its size, so an entry removed by hand does
    not hand its number to a different business. IDs are never reused
    (``docs/architecture.md`` -> Canonical ID).
    """
    highest = 0
    for value in id_map.values():
        _, _, digits = value.rpartition("_")
        if digits.isdigit():
            highest = max(highest, int(digits))
    return highest + 1


def assign_ids(id_map: dict[str, str], names: Iterable[str]) -> dict[str, str]:
    """Extend the map with any unseen name, in a stable order. Existing entries never move."""
    counter = next_index(id_map)
    for name in sorted(names):
        if name not in id_map:
            id_map[name] = ID_FORMAT % counter
            counter += 1
    return id_map


def naver_search_url(name: str) -> str:
    """A Naver Map search link for the place name."""
    return NAVER_SEARCH_PREFIX + urllib.parse.quote(name, safe="")


def build(
    approved: dict[str, Approved],
    transactions: dict[str, list[dict[str, Any]]],
    id_map: dict[str, str],
    updated_at: date,
) -> dict[str, Any]:
    """Assemble the dataset. A place with no transaction in the window is not published."""
    with_visits = {name: rows for name, rows in transactions.items() if rows}
    assign_ids(id_map, with_visits)

    places = [
        {
            "id": id_map[name],
            "name": approved[name].display_name,
            "category": approved[name].category,
            # Absent rather than empty: the loader rejects a blank one, and a dataset built before
            # the field existed must keep loading, so "no finer label" is spelled by omission.
            **({"subcategory": approved[name].subcategory}
               if approved[name].subcategory is not None else {}),
            "kind": approved[name].kind,
            "address": approved[name].address,
            "lat": approved[name].lat,
            "lng": approved[name].lng,
            "naverUrl": naver_search_url(approved[name].display_name),
            "transactions": rows,
        }
        for name, rows in with_visits.items()
    ]
    places.sort(key=lambda place: place["id"])
    return {"updatedAt": updated_at.isoformat(), "places": places}


def write_outputs(id_path: Path, id_map: dict[str, str], output: Path,
                  dataset: dict[str, Any]) -> None:
    """Stage on each target filesystem and undo the first rename if the second fails."""
    cleanup: list[Path] = []
    try:
        id_path.parent.mkdir(parents=True, exist_ok=True)
        output.parent.mkdir(parents=True, exist_ok=True)
        ids = Path(tempfile.mkdtemp(dir=id_path.parent))
        cleanup.append(ids)
        data = Path(tempfile.mkdtemp(dir=output.parent))
        cleanup.append(data)
        new_ids = ids / "new"
        new_data = data / "new"
        for path, payload in ((new_ids, dict(sorted(id_map.items()))), (new_data, dataset)):
            path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                            encoding="utf-8")

        backup = ids / "previous" if id_path.exists() else None
        if backup is not None:
            shutil.copy2(id_path, backup)
        os.replace(new_ids, id_path)
        try:
            os.replace(new_data, output)
        except OSError as failure:
            try:
                if backup is None:
                    id_path.unlink()
                else:
                    os.replace(backup, id_path)
            except OSError as rollback:
                recovery = ""
                if backup is not None:
                    cleanup.remove(ids)
                    recovery = f" Previous ID map saved at {backup}."
                raise DatasetUnusable(
                    f"cannot replace {output}: {failure}; rollback failed for {id_path}: "
                    f"{rollback}.{recovery} Restore both files before publishing") from rollback
            raise
    except OSError as cause:
        raise DatasetUnusable(f"cannot write {id_path} and {output}: {cause}") from cause
    finally:
        # Cleanup must not mask a rollback error or report a committed pair as failed.
        for directory in cleanup:
            shutil.rmtree(directory, ignore_errors=True)


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build data/places.json from approved review rows.")
    parser.add_argument("--candidates", type=Path, default=DEFAULT_CANDIDATES,
                        help="review queue CSV (default: review_candidates.csv)")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR,
                        help="collector intermediates root (default: collector/out)")
    parser.add_argument("--id-map", type=Path, default=DEFAULT_ID_MAP,
                        help="persistent canonical ID map (default: collector/id_map.json)")
    parser.add_argument("--aliases", type=Path, default=DEFAULT_ALIASES,
                        help="spelling merge map (default: collector/aliases.json)")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT,
                        help="dataset to write (default: data/places.json)")
    parser.add_argument("--updated-at", type=date.fromisoformat, default=None,
                        help="ISO date anchoring the rolling window "
                             "(default: last day of the newest collected month)")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    # The writes are inside the `try` with everything else: an unwritable target or a full disk is
    # a run that could not proceed, and exit 2 is what says so. Escaping as a traceback would look
    # like a crash to the operator and to any script reading the exit code.
    try:
        newest_end = coverage_end(args.out_dir, month_dirs(args.out_dir))
        updated_at = args.updated_at or newest_end
        check_anchor(updated_at, newest_end)
        window_start = window_floor(updated_at)
        aliases = load_aliases(args.aliases)
        approved = load_approved(args.candidates, aliases)
        transactions, months, unusable = collect_transactions(
            args.out_dir, approved, aliases, window_start, updated_at)
        id_map = load_id_map(args.id_map)
        dataset = build(approved, transactions, id_map, updated_at)
        if approved and months and not dataset["places"]:
            # Inputs were present and approvals existed, yet nothing survived — every transaction
            # was dropped or trimmed. The no-month-data guard does not cover this: the months are
            # there, so the build would write `places: []` and exit 0, and the gate passes an empty
            # dataset (it has no minimum-place check), so CI would publish a map with nothing on
            # it. An upstream date-format change is enough to trigger it.
            raise DatasetUnusable(
                f"{len(approved)} approved row(s) and {months} month(s) of data produced no "
                "publishable place — every transaction was dropped or fell outside the window; "
                "check the collector's output before publishing")
        write_outputs(args.id_map, id_map, args.output, dataset)
    except DatasetUnusable as cause:
        print(f"cannot build: {cause}", file=sys.stderr)
        return EXIT_UNUSABLE

    visits = sum(len(place["transactions"]) for place in dataset["places"])
    print(f"{args.output}: {len(dataset['places'])} place(s), {visits} transaction(s) "
          f"from {months} month(s), window {window_start} to {updated_at} "
          f"({len(approved)} approved row(s) in {args.candidates})")
    if unusable:
        # Not fatal, but never silent: these rows belong to approved places and were dropped for a
        # defect, so an extraction regression shows up here instead of as an unexplained rank move.
        print(f"warning: dropped {unusable} transaction(s) of approved places with an unusable "
              f"date or amount", file=sys.stderr)
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
