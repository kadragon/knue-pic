"""Every reader of the review queue refuses the same files.

The build and the gate use ``read_queue``; the scripts that rewrite the queue use
``load_existing``. A file only one of them refuses is one the operator repairs, or publishes from,
on the word of the other. What each says is asserted beside each reader's own tests.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from collector.review_queue import scan_queue
from collector.tests.skill_scripts import load_skill_script
from collector.validate import DatasetUnusable, read_queue

gc = load_skill_script("geocode_candidates")

HEADER = ",".join(gc.FIELDS)
ROW = "approved,가게" + "," * (len(gc.FIELDS) - 2)


def test_a_sound_queue_reads_the_same_everywhere(tmp_path: Path) -> None:
    path = tmp_path / "queue.csv"
    path.write_text(f"{HEADER},memo\n\n{ROW},단골\n", encoding="utf-8-sig")

    [(line, row)] = read_queue(path, gc.FIELDS)
    assert line == 3
    assert (row["status"], row["canonical_name"], row["memo"]) == ("approved", "가게", "단골")
    assert gc.load_existing(str(path)) == ([row], [*gc.FIELDS, "memo"])


@pytest.mark.parametrize(("kind", "content"), [
    ("empty", ""),
    ("repeated", f"{HEADER},note\n{ROW},\n"),
    ("missing", f"{HEADER.replace('status', 'status ')}\n{ROW}\n"),
    ("not-csv", f'{HEADER}\n{ROW}"open\n{ROW}\n'),
    ("not-utf8", f"{HEADER}\n{ROW}\n".encode("cp949")),
    ("overlong", f"{HEADER}\n{ROW},\n"),
    ("short", f"{HEADER}\n{ROW[:-1]}\n"),
])
def test_a_damaged_queue_is_refused_everywhere(
        tmp_path: Path, capsys: pytest.CaptureFixture[str], kind: str,
        content: str | bytes) -> None:
    path = tmp_path / "queue.csv"
    path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
    before = path.read_bytes()

    assert [damage.kind for damage in scan_queue(path, gc.FIELDS).damage] == [kind]
    with pytest.raises(DatasetUnusable, match="queue.csv"):
        read_queue(path, gc.FIELDS)
    with pytest.raises(SystemExit) as refusal:
        gc.load_existing(str(path))
    assert refusal.value.code == 2
    assert str(path) in capsys.readouterr().err
    assert path.read_bytes() == before
