# Architecture

Source of truth for the boundaries that the directory tree does not show. The rules below
describe the repo as it is implemented today; the layout block names the directories that carry a
boundary, not every file it contains. A change that departs from this doc must update it in the
same commit.

## Stack

| Layer | Technology |
|-------|-----------|
| Web app | TypeScript + Vite, static SPA (no framework mandated; add one only with a stated reason) |
| Map | Naver Maps JavaScript API (browser Client ID) |
| Data store | `data/places.json`, a committed static file — no DB, no server |
| Collector | Python, run locally by the operator once a month |
| Hosting | GitHub Pages, repo `kadragon/knue-pic`, published from `main` via GitHub Actions |
| CI | GitHub Actions: validate → build → deploy |

**No Backend. No Database. Static First.** This is a product constraint, not a current limitation —
see `AGENTS.md` → Golden Principles 1.

## Two Halves, One Repo

```
public disclosures ──▶ collector (Python, local only) ──▶ data/places.json ──▶ web app (browser)
                       secrets live here                  the only interface   no secrets here
```

The two halves share **nothing but `data/places.json`**. The collector never runs in CI or in the
browser; the web app never learns where the data came from. Any change that couples them (a shared
config the web app imports, a build step that calls the collector) breaks the constraint.

## Source Layout

```
index.html
src/                  # web app; browser-only code
  data/               # places.json loading + schema types
  stats/              # pure computation: per-period ranking, rank delta,
                      #   monthly histogram, text/category filtering,
                      #   straight-line distance from the campus (distance.ts),
                      #   the shortened address the list displays and search matches
                      #   (short-address.ts)
  map/                # loader.ts (script injection), naver-api.ts (hand-written API types),
                      #   place-map.ts (mounts the page map; §38 fallback),
                      #   page-markers.ts (what it draws: pins, dots, clusters, which one is lit),
                      #   camera.ts (where that map looks: framing, campus, focus, what is owed),
                      #   cluster.ts (pure: which dots one `N곳` marker stands in for),
                      #   wheel-zoom.ts (canvas-only wheel normalization and rate limiting)
  ui/                 # views, Korean strings
data/places.json      # published dataset (generated — see below); also Vite's publicDir
collector/            # Python; never imported by src/
  validate.py         # the publication gate (PRD §32)
  build_places.py     # approved rows + collected transactions -> data/places.json
  review_queue.py     # what counts as a damaged review_candidates.csv, for the build, the gate
                      #   and the skill's scripts that rewrite the queue
  id_map.json         # canonical ID map, committed — it must survive every run
  aliases.json        # spelling merge map, committed — optional, absent means no merges
  out/                # raw_transactions.json, normalized_places.json (intermediate, gitignored)
.claude/skills/knue-expense-collect/
                      # the collection half: download, extract, normalize, classify, geocode.
                      # Steps 1–5 of the data-update cycle live here, not under collector/
eslint-rules/         # repo-local lint guards (structural constraints, not style)
review_candidates.csv # manual location approval queue (committed)
.github/workflows/    # validate → build → deploy to Pages
```

## Selection and Detail

`src/ui/detail-panel.ts` owns the canonical `#place=<id>` selection and browser history. It
reuses `place-detail.ts` for every figure, chart and link: the card replaces the panel's
list/search/filter views at every width, without a modal or second map. `bottom-sheet.ts` owns
mobile peek / half / full height stops (default half), pointer capture and keyboard controls;
`shell.ts` wraps the header, provenance and content in its scroll region; at peek the provenance stays visible above the map. Hash navigation reads the unfiltered dataset; unknown
ids show the list silently, and resize preserves the current card, focus and URL.
Validated history metadata preserves the selected figures basis on Forward/reload without adding
fields to the shared URL. A list-origin detail is popped on dismissal; a direct shared URL is
cleared in place. Replacing the dataset view releases its hash subscription.
`bootstrap.ts` passes marker clicks into that same selection path and tells `page-map-view.ts` what
is selected, filtered and on screen. That module mounts the page map once, hands it the current state
when the script lands, and centres it on the selected place through `PageMapHandle.focusPlace`;
`src/map/` computes no stats.

## Layer Rules

- `src/stats/` is pure: it takes places + a period and returns numbers. No DOM, no map, no fetch.
  Every statistic in PRD §10–§13, §19, §22–§24 is computed here so it stays unit-testable.
  `distance.ts` is here for the same reason and not in `src/map/`: it is arithmetic over a place's
  own `lat`/`lng`, every ranked row carries it, and it must render whether or not the Naver script
  ever loads. `CAMPUS_ORIGIN` is the one coordinate in the repo that no file derives — it was read
  off the 한국교원대학교 pin by the operator, so it is stated once, with that provenance, and the
  figure is a straight line rather than a route, because the app knows nothing about roads — the
  label said so on screen until the operator shortened it to `거리 N.Nkm`, so the qualifier now
  lives in the code rather than on screen.
- `src/map/` reads a place record and nothing else; `src/stats/` must never import from `src/map/`
  or `src/ui/`. The page map *computes* no ranking: it marks a place the
  list is showing with a numbered pin and every other place that passes the period and 업종 filters
  with the same neutral dot. The pin's
  number is therefore not derived here — `src/ui/` hands the map a list of `{ place, label? }`,
  where `label` is the rank string that row already printed (`PageMapPlace` in
  `src/map/page-markers.ts`), and the module ranks nothing of its own: it has no window, no filter and
  no ranking to rank over. So there is nothing here for a statistic to answer, and `CAMPUS_ORIGIN`,
  the filtered set and the labels all cross from `src/ui/` as arguments rather than as imports.
- The map script is the app's only third-party runtime input, and it is optional: `loadNaverMaps`
  rejects (never throws) when the client ID is unset or the script is blocked, offline or unusable,
  and both renders turn that — and any throw from the API while mounting — into the
  PRD §38 fallback message. The page mounts one map fire-and-forget at every width, after the panel
  has painted, so the statistics never wait on a map or fail with it. An origin missing from the
  key's allowed-URL
  list takes a second route: the v3 script serves its full bundle regardless, so the load succeeds,
  a map mounts, and the API signals the rejection through a `window.navermap_authFailure` global.
  Both renders register that hook before awaiting the script and drop it when the map is released,
  so each catches the rejection on either side of the mount — the real API was
  observed calling it after the mount (`src/map/loader.ts` module comment). The global is one
  dispatching function shared by whoever is listening, not a single handler overwritten per render:
  the page map holds it for the life of the page; reusable location-map mounts
  can subscribe without overwriting it. Both routes end
  in the same single fallback, which is
  why the two degraded states are indistinguishable on screen — on the page map that is
  `src/ui/shell.ts` → `setShellMapUnavailable`, which gives the content column the whole width back
  and says the sentence once. Once the hook has fired, the
  rejection is remembered for the life of the page: later renders show the fallback without
  loading the script or installing the hook again. A load failure is not remembered.
- `src/data/` is the only module that knows the `places.json` wire format. Everything else uses its
  exported types.
- `collector/` is never imported by `src/`, and `src/` is never imported by `collector/`.

## Data Contract

`data/places.json` is the entire API of this product. Shape per PRD §29:

```json
{ "updatedAt": "2026-08-31",
  "places": [ { "id": "restaurant_000134", "name": "...", "category": "한식",
                "subcategory": "육류,고기요리", "kind": "restaurant",
                "address": "...", "lat": 36.6, "lng": 127.3, "naverUrl": "...",
                "transactions": [ { "date": "2026-07-18", "amount": 230000 } ] } ] }
```

`updatedAt` is the **coverage end** — the last day of the newest month directory under
`collector/out/` — not the build date (`collector/build_places.py` → `coverage_end`).
`--updated-at` moves it, and the build **refuses** an anchor that is not the last day of a month or
that runs past the newest collected month (`check_anchor`): the browser's windows are whole calendar
months, so a mid-month anchor would cut a month in half, and one past the data would reship the
undisclosed-month gap this value exists to close. A month is disclosed only after it ends, so a build-date anchor made
the newest chart bar and the back half of every period window a month no data could have reached,
drawn the same as a month with no visits. Every browser window (`src/stats/period.ts`), the
histogram's last bar (`src/stats/histogram.ts`), and the summary line's `{updatedAt} 기준` hang
off this one value.

Invariants the validator enforces before any deploy (PRD §32): unique `id`; `lat`/`lng` present and
in range; `amount >= 0`; ISO `date`; dates within the rolling window; non-empty `name` and
`address`; no place whose review status is anything other than `approved`.

`collector/validate.py` implements those nine as numbered checks and reports **every** violation in
one pass, so the operator fixes the month's data once instead of re-running per defect. Exit 1 means
the data is bad; exit 2 means the validator could not run (missing file, unreadable CSV, a review
queue whose header repeats a column name or whose row holds more or fewer cells than the header,
root not a JSON object, or a file carrying `NaN`/`Infinity` — Python's parser accepts those, RFC 8259 and the
browser's `Response.json()` do not). Both stop publication — a future CI step needs to tell the two
apart, nothing else does.

It also runs a tenth, `loader-parity` check, because the nine are not sufficient on their own:
`parsePlace` in `src/data/load.ts` rejects the *whole file* when `category` is empty, when an
optional `subcategory` is present but empty or not a string, when `kind`
is outside the closed set `restaurant | cafe | lunchbox | other` (`src/data/types.ts` →
`PLACE_KINDS`; membership, not non-emptiness, because a plausible unknown value belongs to no
filter option and makes its place unreachable through the control that exists to reach it), and when
`naverUrl` is anything other than an https URL on `naver.com`, one of its subdomains, or `naver.me`
— it is the only dataset string the page puts in an `href`, so the loader checks it rather than
leaving the scheme to the render site alone. A dataset passing only the nine could therefore still
leave every visitor on the load-error screen. A gate weaker than the loader it guards is not a
gate. On `naverUrl` the validator is deliberately *stricter*: it holds the host to plain ASCII
labels and rejects punycode outright, because no Python parser reproduces the browser's IDNA and
mirroring it approximately is what lets a divergence through. Stricter only ever stops publication,
which the operator sees; looser reaches a visitor.

An eleventh, `unique-name`, guards the same boundary from the other side: check 1 makes each `id`
unique, which one business published twice — under the composed and the decomposed spelling of its
name, or verbatim — satisfies with two ids for one restaurant. `build_places.py` refuses to emit
that (it keys every join on NFC), so the only remaining path to it is a hand edit of the generated
`data/places.json`, and this gate is the last thing between that edit and publication.

Two of the nine need a concrete value the invariant list does not carry:

- **In range** means the Korea bounding box — `lat` 33.0–39.0, `lng` 124.0–132.0 — not the global
  ±90/±180 that `src/data/load.ts` accepts. The loader is a wire-format parser and would wave a
  geocoding mis-hit in Tokyo straight through; the validator is the quality gate, so it uses the
  bounds that make `region_ok` in `review_candidates.csv` mean something. The constants live at the
  top of `collector/validate.py`.
- **The rolling window** is floored on the *calendar month*, not on `updatedAt`'s day: the oldest
  accepted date is the first day of the month `ROLLING_WINDOW_MONTHS - 1` — 14 — before
  `updatedAt`'s own month. It is wider than the span `src/stats/histogram.ts` renders — twelve
  months — and
  `src/stats/period.ts` -> `retainedWindow` derives the browser's floor with the same formula so
  the two cannot disagree. A day-anchored floor would cut the oldest month in half, and the
  histogram bars would sum to fewer visits than the count printed beside them, with nothing
  reporting the gap.
- **Review status** is joined on the canonical ID, in two hops: the place's `id` names a
  `collector/id_map.json` entry (read in reverse, id → `canonical_name`), and that name names the
  `review_candidates.csv` row whose `status` decides it. `display_name` is display text and is not
  a join key — a business that changes its sign keeps the approval a human gave it, and renaming a
  rejected row cannot hand it an approval that belongs to another place. The join fails closed in
  four directions: an `id` in no map entry, a canonical name with no row in the queue (an
  unapproved place is exactly what Golden Principle 2 forbids), a matched row that is not
  `approved`, and a canonical name on two rows, which is reported as ambiguous rather than
  resolved. Both files are hand-edited and both sides are keyed in NFC (`normalize_name`): a macOS
  paste carries the decomposed spelling of a Korean name, code-point-unequal to Naver's composed
  one and the same business. A name approved in both forms is therefore one *ambiguous* key rather
  than two rows, and `build_places.py` normalizes the same way, so the build cannot file a place
  under a key the gate then fails to find. A missing, unreadable or self-contradicting `id_map.json`
  (one `id` reached from two canonical names) is exit 2 — the validator could not run — never a
  pass; `--id-map` defaults to `collector/id_map.json`, so the CI invocation carries no flag.

**Serving.** `data/` is Vite's `publicDir` (`vite.config.ts`), so the file is copied verbatim into
`dist/` and the browser fetches it at `${BASE_URL}places.json` — `/knue-pic/places.json` in
production. The repo path stays `data/places.json`; only the URL drops the directory. Any other
static asset the site needs (favicon, `robots.txt`) therefore also belongs in `data/` — and the
converse is the constraint that matters: **everything in `data/` is published verbatim, unreviewed**.
A collector intermediate, a backup, or a CSV dropped there ships to the public site, which is how
the "unapproved places never publish" invariant would be lost without a single bad row ever entering
`places.json`. Collector intermediates belong in `collector/out/` (gitignored); `data/` holds the
published dataset and nothing else.
`src/data/load.ts` is the only module that fetches it, and it rejects the whole file rather than
dropping a row: `src/stats/` throws on a malformed transaction date, so validation has to happen
before places reach it.

**Rolling window.** The published file keeps the most recent 15 months
(`ROLLING_WINDOW_MONTHS` in `collector/validate.py`). Nothing bounds what `collector/out/` holds
locally — `build_places.py`'s `month_dirs()` reads whichever month directories happen to exist —
so this floor is the only retention rule in the pipeline. It is wider than the span
`src/stats/histogram.ts` charts: the extra months are what give the 최근 6개월 window a fully
covered prior period — that comparison reaches twelve months back, which a 12-month file could not
retain. 최근 1년 is never covered at any width the collector publishes (its prior period starts 24
months back), which is why its rows carry no movement glyph.

The window is a **ceiling on what may publish, not a claim that the months were collected.** The
browser states that claim separately in `RETAINED_MONTHS` (`src/stats/period.ts`), which
`isPriorWindowComplete` reads as "there is data this far back". It matches the collector's 15 only
because the 2025-06/07/08 backfill landed; the standing rule is that it moves in the same change
that lands the months, never ahead of them — raising it over uncollected months has every place
count zero visits there and renders invented rank drops. `src/stats/retention.test.ts` is the
mechanical guard: it reads the committed dataset and fails when the constant outruns it. Both
floors are anchored to the first day of a calendar month, because whole months are what the file
holds.

**Canonical ID.** `restaurant_%06d`, assigned once and never reused. A renamed business keeps its
ID; a different branch of the same brand is a different place with a different ID. The ID map is
`collector/id_map.json`, keyed on the normalizer's canonical name in NFC and **committed** — it
survives across runs because losing it silently resets every rank history. Keys are normalized on
read, so a hand-edited decomposed entry still names its place instead of handing it a second ID,
and equivalent entries with the same ID agree. Both the build and the validator reject
one name with different IDs (including repeated JSON keys) or one ID with different names.
`build_places.py` only ever
appends to it, and mints the next number from the highest ever assigned rather than from the entry
count, so an entry deleted by hand cannot hand its number to a different business.
A spelling merged away by `collector/aliases.json` publishes no place, so it is minted no ID; an ID
already minted for one before the merge stays in the map, unused and unreusable.

**Build.** `collector/build_places.py` (`python -m collector.build_places`) is step 7 of the
`data-update` cycle — the only thing that writes `data/places.json`. It joins `review_candidates.csv`
rows with `status=approved` against the transactions in `collector/out/<month>/`, via the raw venue
spellings the normalizer merged, and imports `window_floor` from `validate.py` so the build and the
gate cannot disagree about the window. Five fields are derived rather than copied:

- `category` is the first segment of the CSV's Naver taxonomy path (`한식>육류,고기요리` → `한식`),
  falling back to `기타` — the loader rejects the whole file on an empty category.
- `subcategory` is the path's second segment in NFC (`육류,고기요리`), published only when it is
  non-blank, differs from the first, and the first is non-blank; otherwise the key is **absent**,
  never empty. It is optional end to end — the loader, check 10 and every dataset built before it
  existed agree — and the 업종 badge shows it in place of `category` when present, so
  `src/stats/search.ts` matches it as a field. The 상세 분류 select still lists `category` values.
  The CSV already holds the full path, so the next `build_places` run publishes it on a machine
  that still holds `collector/out/`; where that gitignored directory is gone, collection stages
  1–3 have to regenerate the transactions first. The committed dataset predates the field.
- `kind` is the coarse venue bucket the global 업종 filter narrows by, derived by
  `collector/kinds.py` from the **whole** path rather than that first segment: `음식점>도시락,컵밥`,
  `음식점>카페,디저트` and `음식점>한식` share a first segment and are three different kinds, so a
  kind read off `category` could only ever say `restaurant`. Rules are ordered lunchbox → cafe →
  restaurant, and anything matching none of them (`술집`, `전통식품`, `제조업`) is `other`.
- `address` prefers `road_address`, falling back to the parcel `address`.
- `naverUrl` is a `https://map.naver.com/p/search/…` link on the place name. The collector never
  learns Naver's internal place ID, so composing one would be a fabrication; a search link is a
  claim the data supports, and the host satisfies both `requireNaverUrl` and check 10.
  The detail view does not link to it directly when it can do better: `naverLinkHref` in
  `src/ui/place-detail.ts` composes the same prefix over `{city} {narrowest unit} {name}` from the
  place's own `address` (`청주 강내면 신토불이`), because a bare trade name finds a same-named
  business elsewhere in the country, and a bare district name is shared by five or six cities. This field is the fallback for an address naming no administrative unit, and stays the
  field the loader and the validator police.
  The card carries a second link beside it, to Kakao Map (`https://map.kakao.com/?q=…`, the form
  `https://map.kakao.com/link/search/…` redirects to), over that same composed query, so the two
  services can never be sent to different places. There is no `kakaoUrl` in the dataset and no
  fallback for it: an address `addressRegion` refuses yields the Naver link alone, because the only
  query left — the bare trade name — is the nationwide collision the composed query exists to
  avoid. Both links carry the same class and weight; the service rides a `data-service` attribute.

**Spelling merges.** The disclosures spell one business several ways, and stage 3 merges only exact
normalised matches (see *Key Abstractions* below), so `신토불이교원대점` and `신토불이` arrive as two
approved rows and would publish as two places splitting one business's visits between them.
`collector/aliases.json` — `{alias canonical_name: representative canonical_name}`, NFC on both
sides, committed — is where the reviewer says they are one business; nothing merges that is not
written there, and an absent file means no merges. An aliased row publishes no place and is minted
no ID, and `collect_transactions` resolves the alias *before* testing approval, so the merged
spelling's visits land on the representative instead of being dropped as unapproved. The build fails
closed on a self-alias, on a chain (a target that is itself a key — resolving it would depend on
dict order), and on a target no approved row carries, which would silently discard every visit of
the merged spelling.

It fails closed with exit 2 — writing nothing — on a `canonical_name` or a `display_name` that
appears on more than one row **whatever the other row's status** (check 9 and check 11 count rows,
not approvals, so the build counts them the same way or it mints a permanent ID for a place the
gate then refuses), an approved row with no `display_name` or no address, coordinates that are
unparseable or non-finite, an `--out-dir` holding no month data at all, and a run where approved
rows *and* month data were both present yet no place survived. The last three are the ones worth
knowing about: `float("nan")` does not raise, so a bare parse would emit JSON no browser accepts,
and an empty `places` array passes the validator — it has no minimum-place check — so a gitignored
`collector/out/` on a fresh clone, or an upstream date-format change that drops every transaction,
would otherwise overwrite the dataset with `places: []`, exit 0, and publish an empty map with a
green gate. Zero approved rows is *not* one of these: an empty queue correctly builds an empty
dataset. A place with
no transaction inside the window is omitted rather than published empty; a transaction belonging to
an approved place that is dropped for a bad date or amount is counted and warned about on stderr,
because visits are the ranking signal and a silently absorbed one moves a place with nothing
saying so.

## Key Abstractions

1. **Transaction = visit.** One disclosed payment is one visit (PRD §22). Multiple payments in a
   single sitting are not merged.
2. **Period recomputation.** Every window is derived from `transactions` client-side, at render
   time. There are no precomputed per-period fields in the JSON. Each window covers whole calendar
   months — `N` months up to and including `updatedAt`'s month — so 최근 1개월 is exactly the month
   the newest histogram bar draws. The page shows one window at a
   time — 1m / 3m / 6m / 1y, chosen with the period selector — so `src/ui/place-list.ts` runs one
   aggregation on load and one more per switch, and a place selected from the list is shown the
   selected window's figures. Each aggregation ranks the *whole* window; the view pages through it
   as the reader scrolls, so no cap is applied at compute time. `computeTopPlaces` also attaches
   each visible row's monthly histogram, bucketed by *calendar* month rather than by the selected
   period: the selector's windows nest (1m inside 3m inside 6m inside 1y), so a series drawn from
   them would rise monotonically for every place, and a bar labelled 2026년 3월 has to mean March
   rather than "the month-long window ending at `updatedAt`", whose two ends move with the anchor
   instead of with the calendar. The chart's span is therefore independent of the selected period,
   which is why `chartedSpan` is named and rendered separately.
3. **Rank comparison window.** The prior period is the immediately preceding window of the same
   length. When that window's data is incomplete, the rank delta is omitted — never guessed.
4. **Approval queue.** `review_candidates.csv` is the human gate between geocoding and publication;
   only `approved` rows reach `places.json`.

## Personal Favourites

`src/ui/favourites-store.ts` persists only canonical IDs in the browser under
`knue-pick:favourites:v1`. It hides missing IDs but preserves them for returning places and ignores malformed entries.
Each write rereads stored IDs to preserve completed edits from other tabs. An open tab hears another
tab's change through the browser's `storage` event and redraws the personal list and the open detail's
save/remove control without a reload. Failed reads block writes, and failed writes leave the previous state intact. No dataset schema changes.
`favourites.ts` renders a collapsible personal list independent of period/kind filters and a
save/remove control in the existing detail panel. List selections use the same `1y` basis as
search; map destinations reuse `renderPlaceMapLinks`. Surviving list buttons retain identity
so closing detail restores focus; removing the opener falls back to the favourites summary. Storage deletion loses bookmarks; devices do not sync.
