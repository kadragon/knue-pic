"""Shared helpers for reading the KNUE 청렴정보 disclosure board.

Stdlib only on purpose: the operator's machine is not guaranteed to have
requests/bs4, and this collector must stay runnable from a clean checkout.
"""

from __future__ import annotations

import html
import re
import time
import urllib.parse
import urllib.request

BASE = "https://www.knue.ac.kr/www/"
BBS_NO = 18
KEY = 786
UA = "Mozilla/5.0 (compatible; knue-pick-collector/1.0)"

# The board renders detail links as ...nttNo=83626&pageIndex=2 from page 2 on,
# so anchoring the pattern on a closing quote silently loses every later page.
_ROW = re.compile(r'nttNo=(\d+)[^>]*>(.*?)</a>', re.S)
_TAG = re.compile(r"<[^>]+>")


def fetch(url: str, retries: int = 3, pause: float = 0.3) -> bytes:
    last: Exception | None = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = resp.read()
            time.sleep(pause)
            return data
        except Exception as exc:  # noqa: BLE001 - network flake, retry
            last = exc
            time.sleep(1.0 + attempt)
    raise RuntimeError(f"fetch failed after {retries} tries: {url}") from last


def fetch_text(url: str) -> str:
    return fetch(url).decode("utf-8", "replace")


def list_url(page: int, keyword: str | None = None) -> str:
    params: dict[str, object] = {"bbsNo": BBS_NO, "key": KEY, "pageIndex": page}
    if keyword:
        params["searchCnd"] = "SJ"
        params["searchKrwd"] = keyword
    return BASE + "selectBbsNttList.do?" + urllib.parse.urlencode(params)


def view_url(ntt_no: str) -> str:
    return BASE + f"selectBbsNttView.do?key={KEY}&bbsNo={BBS_NO}&nttNo={ntt_no}"


def download_url(atch_no: str) -> str:
    return BASE + f"downloadBbsFile.do?atchmnflNo={atch_no}"


def plain(fragment: str) -> str:
    text = html.unescape(_TAG.sub(" ", fragment))
    return " ".join(text.split()).replace("새글", "").strip()


def parse_rows(page_html: str) -> list[tuple[str, str]]:
    """Return (nttNo, title) for every row on a list/search page."""
    seen: dict[str, str] = {}
    for ntt_no, raw in _ROW.findall(page_html):
        title = plain(raw)
        if title:
            seen.setdefault(ntt_no, title)
    return list(seen.items())


def attachments(ntt_no: str) -> list[str]:
    page = fetch_text(view_url(ntt_no))
    found = re.findall(r"downloadBbsFile\.do\?atchmnflNo=(\d+)", page)
    return list(dict.fromkeys(found))


def _filename_from(disposition: str) -> str:
    """Read the filename from Content-Disposition, RFC 5987 form included.

    Government boards send either `filename=...` or `filename*=UTF-8''...`.
    Missing the starred form saves the file as .bin, and stage 2 then rejects a
    perfectly good spreadsheet as an unsupported type.
    """
    star = re.search(r"filename\*\s*=\s*([^']*)'[^']*'([^;]+)", disposition)
    if star:
        charset = star.group(1).strip() or "utf-8"
        return urllib.parse.unquote(star.group(2).strip().strip('"'), encoding=charset,
                                    errors="replace")
    plain = re.search(r"filename\s*=\s*([^;]+)", disposition)
    if plain:
        return urllib.parse.unquote(plain.group(1).strip().strip('"'))
    return ""


def download_attachment(atch_no: str, retries: int = 3) -> tuple[str, bytes]:
    """Return (original filename, bytes) for an attachment."""
    last: Exception | None = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(download_url(atch_no), headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=120) as resp:
                disposition = resp.headers.get("Content-Disposition", "")
                data = resp.read()
            time.sleep(0.3)
            return (_filename_from(disposition) or f"{atch_no}.bin"), data
        except Exception as exc:  # noqa: BLE001 - network flake, retry
            last = exc
            time.sleep(1.0 + attempt)
    raise RuntimeError(f"attachment download failed: {atch_no}") from last


# --- title parsing -----------------------------------------------------------

KEYWORD = "업무추진비"
DISCLOSURE = re.compile(r"\s*".join(KEYWORD))
_DEPT = re.compile(r"^\[\s*([^\]]+?)\s*\]")


# Remove standard wording as a phrase. A fund on either side of it is
# still part of the repost key, even when the department has no brackets.
_REPORT_WORDS = r"(?:\s*(?:집행|사용|내역|공개|수정|현황|구매))*"
_OTHER_REPORT = r"(?:상품권|수의계약)" + _REPORT_WORDS
_DISCLOSURE_PHRASE = re.compile(
    # A fiscal year can repeat the year inside the parenthesized month.
    r"(?:(?<!\d)20\d{2}\s*(?:학년도|년도?)?\s*)?"
    + rf"(?:(?<!\w){_OTHER_REPORT}\s*(?:및|[,·])\s*)*"
    + DISCLOSURE.pattern + _REPORT_WORDS
    + rf"(?:\s*(?:및|[,·])?\s*{_OTHER_REPORT})*"
    + r"(?=$|[\s()\[\]<>·,.-])"
)


def _disclosure_head(head: str) -> str:
    head = re.sub(r"\(\s*수정\s*\)|\[\s*수정\s*\]", " ", head)
    return " ".join(_DISCLOSURE_PHRASE.sub(" ", head).split()).strip(" []()<>·-,")


def department(title: str) -> str:
    hit = _DEPT.match(title)
    if hit:
        return hit.group(1).strip()
    # Unbracketed posts sometimes put the disclosure keyword before the year.
    month = _MONTH.search(title)
    head = title[:month.start()] if month else title.split("20", 1)[0]
    return _disclosure_head(head) or title.strip()


# The tail is greedy so that "2026년 2월~6월" yields the whole range rather than
# stopping at the first 월.
_MONTH = re.compile(r"(?:(\d{4})|'?(\d{2}))\s*(?:년|\.)\s*([0-9,~\-\s월및]*\d)\s*월")

def title_months(title: str) -> set[tuple[int, int]]:
    """Best-effort (year, month) set from a post title.

    Titles are unreliable — one 2026-07 post is titled "2025년 7월" — so this is
    only used to decide which posts are worth downloading. The authoritative
    month always comes from the date cells inside the attachment.
    """
    body = _DEPT.sub("", title)
    months: set[tuple[int, int]] = set()
    previous_end = 0
    previous_month = None
    for chunk in _MONTH.finditer(body):
        y4, y2, tail = chunk.groups()
        year = int(y4) if y4 else 2000 + int(y2)
        tokens = list(re.finditer(r"\d{1,2}", tail))
        nums = [int(token.group()) for token in tokens]
        # A list can contain ranges. Only fill the gap across an actual range separator.
        for left, right in zip(tokens, tokens[1:]):
            if re.fullmatch(r"\s*월?\s*[~-]\s*", tail[left.end():right.start()]):
                lo, hi = sorted((int(left.group()), int(right.group())))
                months.update((year, m) for m in range(lo + 1, hi) if 1 <= m <= 12)
        # Repeating the year starts a second regex match. Only a range
        # separator between matches implies the intervening months.
        separator = body[previous_end:chunk.start()].strip()
        if previous_month is not None and separator in {"~", "-"} and 1 <= nums[0] <= 12:
            for index in range(previous_month + 1, year * 12 + nums[0] - 1):
                months.add((index // 12, index % 12 + 1))
        months.update((year, m) for m in nums if 1 <= m <= 12)
        previous_end = chunk.end()
        previous_month = year * 12 + nums[-1] - 1 if 1 <= nums[-1] <= 12 else None
    return months


# Words that make a title's pre-month text ordinary boilerplate rather than a
# fund name. "[제3대학] 업무추진비 사용 내역 공개(2026. 6~7월 )" puts the whole
# standard phrase ahead of the month; reading that as a program would split a
# department from its own re-posts.
_BOILERPLATE = ("수의계약", "집행", "사용", "내역", "공개", "상품권", "수정")


def program(title: str) -> str:
    """The budget-program qualifier sitting between the department and the month.

    One department can publish two different funds for the same month —
    2026-08 has both "[기획평가과] 2026년 8월" and "[기획평가과] 국립대학육성사업
    2026년 8월", the same program that 2026-07 carried inside the bracket. Keyed
    on department and month alone they collide, and the general post is dropped
    as a re-post. Empty whenever the text is absent or is standard wording, so
    genuine re-posts still supersede each other.
    """
    if not _DEPT.match(title):
        # No bracket means department() already read this text as the department
        # itself ("재무과 2025년 8월 …"), so what is left is not a program.
        return ""
    body = _DEPT.sub("", title)
    hit = _MONTH.search(body)
    head = body[: hit.start()] if hit else ""
    # A correction label can precede the date even when the disclosure follows it.
    cleaned = _disclosure_head(head)
    if DISCLOSURE.search(head):
        return cleaned
    # Only the disclosure keyword tolerates internal spaces. Joining all words
    # would find 내역 across the word boundary in 교내 역량강화사업.
    if any(word in cleaned for word in _BOILERPLATE):
        return ""
    return cleaned
