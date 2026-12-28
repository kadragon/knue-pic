import { describe, expect, it, vi } from 'vitest';
import STYLESHEET from '../styles.css?raw';
import { SAMPLE_DATASET } from '../data/fixtures/sample-dataset';
import { monthKey } from '../data/iso-date';
import type { PlacesDataset } from '../data/types';
import { HISTOGRAM_MONTHS, histogramSpan, type MonthlyHistogram } from '../stats/histogram';
import { computeTopPlaces, type TopPlacesResult } from '../stats/top-places';
import { PERIOD_LABELS } from './period-labels';
import {
  campusDistanceLabel,
  histogramSpanLabel,
  monthLabel,
  shortAddress,
} from './place-labels';
import { distanceBand, distanceFromCampusKm } from '../stats/distance';
import {
  allRenderedLabel,
  EMPTY_MESSAGE,
  LIST_PAGE_SIZE,
  moreLabel,
  rankDeltaLabel,
  renderedCountLabel,
  renderSparkline,
  renderTopPlaces,
  setTopPlaceHighlight,
  sparklineLabel,
  trendSpanNote,
} from './top-places';

const HEADING = '최근 1년 동안 자주 찾은 곳';

function render(result: TopPlacesResult): HTMLElement {
  const container = document.createElement('div');
  renderTopPlaces(container, result, vi.fn(), HEADING);
  return container;
}

const EMPTY_DATASET: PlacesDataset = { updatedAt: '2026-07-31', places: [] };

describe('renderTopPlaces', () => {
  it('pins where the metadata line may break and where it may not', () => {
    const result = computeTopPlaces(SAMPLE_DATASET, '1y');
    const container = render(result);
    const entry = result.entries[0]!;

    const district = container.querySelector('.top-place-district');
    const distance = container.querySelector('.top-place-distance');

    // The separator trails the token it follows, behind a NON-BREAKING space: a dot at the head of
    // a wrapped line reads as a bullet, and an ordinary space here would let the line break between
    // the token and its dot, producing exactly that.
    expect(district?.textContent).toBe(`${shortAddress(entry.place.address)}\u00A0\u00b7`);

    // The distance holds its own text and nothing else. A leading space here would be swallowed by
    // `white-space: nowrap` and the line would lose its only break opportunity.
    expect(distance?.textContent).toBe(campusDistanceLabel(distanceFromCampusKm(entry.place)));

    // The separating space belongs to the parent, which has default `white-space` — that is what
    // keeps it a break opportunity.
    expect(container.querySelector('.top-place-location')?.textContent).toBe(
      `${district?.textContent} ${distance?.textContent}`,
    );
  });

  it('prints the in-window count on the row and leaves the date to the detail card', () => {
    const result = computeTopPlaces(SAMPLE_DATASET, '1y');
    const container = render(result);
    const entry = result.entries[0]!;

    // The count is the number the row is ranked by, so it sits in the row's figures column, as a
    // sibling of the button rather than inside it (the chart's label would otherwise join the
    // button's accessible name). The most recent date belongs to the card the row opens.
    const row = container.querySelector('.top-place')!;
    const figures = row.querySelector('.top-place-figures')!;
    expect(figures.parentElement).toBe(row);
    expect(figures.querySelector('.top-place-count')?.textContent).toBe(`${entry.stats.visitCount}회`);
    expect(row.querySelector('.top-place-body .top-place-count')).toBeNull();
    expect(row.textContent).not.toContain('최근 이용');
  });

  it('bands every distance badge without letting the colour replace the figure', () => {
    const result = computeTopPlaces(SAMPLE_DATASET, '1y');
    const container = render(result);
    const badges = [...container.querySelectorAll<HTMLElement>('.top-place-distance')];

    expect(badges).toHaveLength(Math.min(LIST_PAGE_SIZE, result.entries.length));
    badges.forEach((badge, index) => {
      const km = distanceFromCampusKm(result.entries[index]!.place);
      expect(badge.dataset['band']).toBe(distanceBand(km));
      // The figure is untouched by the banding: colour is the scanning aid, the text is the fact.
      expect(badge.textContent).toBe(campusDistanceLabel(km));
    });
  });

  it('states where each place is and how far the campus is from it', () => {
    const result = computeTopPlaces(SAMPLE_DATASET, '1y');
    const container = render(result);
    const top = result.entries[0]!.place;

    const meta = container.querySelector('.top-place-location');
    expect(meta?.textContent).toContain(shortAddress(top.address));
    expect(meta?.textContent).toContain(campusDistanceLabel(distanceFromCampusKm(top)));
    // The full address belongs to the dialog, not to the row.
    expect(meta?.textContent).not.toContain(top.address);
  });

  it('renders one ordered list item per ranked place', () => {
    const container = render(computeTopPlaces(SAMPLE_DATASET, '1y'));

    // The fixture's 1y window ranks six places — fewer than one page, so all six are on screen.
    expect(container.querySelector('h2')?.textContent).toBe(HEADING);
    expect(container.querySelectorAll('ol.top-places-list > li')).toHaveLength(6);
  });

  it('counts under the list rather than in the heading, which cannot stay true as it grows', () => {
    const container = render(computeTopPlaces(SAMPLE_DATASET, '1y'));

    expect(container.querySelector('h2')?.textContent).toBe(HEADING);
    expect(container.querySelector('.top-places-count')?.textContent).toBe(allRenderedLabel(6));
  });

  it('shows the rank as a number, not by colour alone', () => {
    const container = render(computeTopPlaces(SAMPLE_DATASET, '1y'));

    const badges = [...container.querySelectorAll('.top-place-rank')].map((el) => el.textContent);
    expect(badges).toEqual(['1', '2', '3', '4', '5', '6']);
  });

  it('names the place, where it is, and the count it is ranked by', () => {
    const container = render(computeTopPlaces(SAMPLE_DATASET, '1y'));
    const first = container.querySelector('.top-place');

    // 000001 over 1y: 4 visits, most recent 2026-07-20 (hand-checked against the fixture). The
    // count is the number the ranking is by, so the row prints it; the date belongs to the card.
    expect(first?.textContent).toContain('한밭식당');
    expect(first?.querySelector('.top-place-count')?.textContent).toBe('4회');
    expect(first?.textContent).not.toContain('07-20');
    expect(first?.textContent).not.toContain('2026년 7월 20일');
  });

  it('carries the 업종 badge on every row, with the category as text', () => {
    const container = render(computeTopPlaces(SAMPLE_DATASET, '1y'));
    const badge = container.querySelector<HTMLElement>('.top-place .place-kind-badge');

    expect(badge?.textContent).toBe('한식');
    expect(badge?.dataset['kind']).toBe('restaurant');
  });

  it('pages the list instead of capping it, and says what is held back', () => {
    const placeCount = LIST_PAGE_SIZE * 2 + 3;
    const dataset: PlacesDataset = {
      updatedAt: '2026-07-31',
      places: Array.from({ length: placeCount }, (_, index) => ({
        id: `restaurant_${String(index + 1).padStart(6, '0')}`,
        name: `가게 ${index + 1}`,
        category: '기타',
        kind: 'other',
        address: '충북 청주시 흥덕구 강내면',
        lat: 36.6,
        lng: 127.3,
        naverUrl: 'https://map.naver.com/p/search/x',
        transactions: Array.from({ length: placeCount - index }, (__, visit) => ({
          date: `2026-07-${String(visit + 2).padStart(2, '0')}`,
          amount: 1000,
        })),
      })),
    };

    const container = render(computeTopPlaces(dataset, '1m'));
    // Scoped to the ranked list: a bare 'li' selector would count any other list on the page.
    const rowsAfter = (): number => container.querySelectorAll('ol.top-places-list > li').length;
    const button = (): HTMLButtonElement | null =>
      container.querySelector<HTMLButtonElement>('.top-places-more-button');

    expect(rowsAfter()).toBe(LIST_PAGE_SIZE);
    expect(container.querySelector('.top-places-count')?.textContent).toBe(
      renderedCountLabel(LIST_PAGE_SIZE, placeCount),
    );
    expect(button()?.textContent).toBe(moreLabel(placeCount - LIST_PAGE_SIZE));

    // The button is the sentinel as well as the control: jsdom has no `IntersectionObserver`, so
    // this is the path a reader who cannot generate a scroll takes.
    button()?.dispatchEvent(new MouseEvent('click'));
    expect(rowsAfter()).toBe(LIST_PAGE_SIZE * 2);

    button()?.dispatchEvent(new MouseEvent('click'));
    expect(rowsAfter()).toBe(placeCount);
    // Nothing left to load: the control goes rather than sitting there inert.
    expect(button()).toBeNull();
    expect(container.querySelector('.top-places-count')?.textContent).toBe(
      allRenderedLabel(placeCount),
    );
  });

  it('watches the button even while the list is still detached from the document', () => {
    // A caller is free to build its subtree and attach it afterwards, so a "is this in the
    // document yet?" guard here would leave such a list with the observer uncreated and no
    // auto-paging at all.
    const observed: Element[] = [];
    class FakeObserver {
      observe(target: Element): void {
        observed.push(target);
      }
      disconnect(): void {}
    }
    vi.stubGlobal('IntersectionObserver', FakeObserver);

    try {
      const container = document.createElement('div');
      expect(container.isConnected).toBe(false);

      renderTopPlaces(container, computeTopPlaces(SAMPLE_DATASET, '1y'), vi.fn(), HEADING, {
        pageSize: 2,
      });

      expect(observed).toEqual([container.querySelector('.top-places-more-button')]);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('never watches a list that has nothing left to load', () => {
    const observed: Element[] = [];
    class FakeObserver {
      observe(target: Element): void {
        observed.push(target);
      }
      disconnect(): void {}
    }
    vi.stubGlobal('IntersectionObserver', FakeObserver);

    try {
      // Six ranked places, one page of ten: the button is already gone, so there is nothing to
      // watch and no detached node left behind holding a live observer.
      render(computeTopPlaces(SAMPLE_DATASET, '1y'));

      expect(observed).toEqual([]);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('lets Tab pass the paging button without the observer moving it out of view', () => {
    let intersect: () => void;
    class FakeObserver {
      constructor(callback: (entries: { isIntersecting: boolean }[]) => void) {
        intersect = () => { callback([{ isIntersecting: true }]); };
      }
      observe(): void {}
      unobserve(): void {}
      disconnect(): void {}
    }
    vi.stubGlobal('IntersectionObserver', FakeObserver);
    const container = document.createElement('div');
    document.body.append(container);
    try {
      renderTopPlaces(container, computeTopPlaces(SAMPLE_DATASET, '1y'), vi.fn(), HEADING, {
        pageSize: 2,
      });
      const more = container.querySelector<HTMLButtonElement>('.top-places-more-button')!;
      more.focus();
      intersect!();
      expect(document.activeElement).toBe(more);
      expect(container.querySelectorAll('.top-place-body')).toHaveLength(2);

      more.blur();
      intersect!();
      expect(container.querySelectorAll('.top-place-body')).toHaveLength(4);
    } finally {
      container.remove();
      vi.unstubAllGlobals();
    }
  });

  it('moves focus to the first new row even when another page remains', () => {
    const container = document.createElement('div');
    document.body.append(container);
    try {
      renderTopPlaces(container, computeTopPlaces(SAMPLE_DATASET, '1y'), vi.fn(), HEADING, {
        pageSize: 2,
      });
      const more = container.querySelector<HTMLButtonElement>('.top-places-more-button')!;
      more.focus();
      more.click();

      expect(more.isConnected).toBe(true);
      expect(document.activeElement).toBe(container.querySelectorAll('.top-place-body')[2]);
    } finally {
      container.remove();
    }
  });

  it('keeps focus in the list when the last page removes the button under it', () => {
    // Activating 더 보기 on the final page destroys the focused element; a detached activeElement
    // drops the caret to the top of the document, throwing the reader to the page header the
    // moment they asked for the rest of the list.
    const container = document.createElement('div');
    document.body.append(container);

    try {
      renderTopPlaces(container, computeTopPlaces(SAMPLE_DATASET, '1y'), vi.fn(), HEADING, {
        pageSize: 4,
      });
      const button = container.querySelector<HTMLButtonElement>('.top-places-more-button');
      button?.focus();
      expect(document.activeElement).toBe(button);
      button?.dispatchEvent(new MouseEvent('click'));

      // The first row of the page that just arrived — where the reader was reading.
      expect(container.querySelector('.top-places-more-button')).toBeNull();
      expect(document.activeElement).toBe(
        container.querySelectorAll('.top-place')[4]?.querySelector('button.top-place-body'),
      );
    } finally {
      container.remove();
    }
  });

  it.each([
    ['an intermediate', 2, true],
    ['the final', 4, false],
  ])('ignores a held Enter on the row focused after %s page', (_page, pageSize, moreRemains) => {
    const container = document.createElement('div');
    document.body.append(container);
    try {
      renderTopPlaces(container, computeTopPlaces(SAMPLE_DATASET, '1y'), vi.fn(), HEADING, {
        pageSize,
      });
      const more = container.querySelector<HTMLButtonElement>('.top-places-more-button')!;
      more.focus();
      more.click();
      expect(more.isConnected).toBe(moreRemains);
      const row = container.querySelectorAll('.top-place-body')[pageSize]!;
      expect(document.activeElement).toBe(row);

      // jsdom does not turn Enter into a click, so the test reads whether the browser's default
      // activation was cancelled. `dispatchEvent` returns false when it was.
      const press = (key: string, repeat: boolean): boolean => row.dispatchEvent(
        new KeyboardEvent('keydown', { key, repeat, bubbles: true, cancelable: true }),
      );
      expect(press('Enter', true)).toBe(false);
      expect(press('Enter', false)).toBe(true);
      // Holding an arrow key still scrolls the list.
      expect(press('ArrowDown', true)).toBe(true);
    } finally {
      container.remove();
    }
  });

  it('leaves focus alone when the last page was not requested from the button', () => {
    const container = document.createElement('div');
    document.body.append(container);
    const elsewhere = document.createElement('button');
    document.body.append(elsewhere);

    try {
      renderTopPlaces(container, computeTopPlaces(SAMPLE_DATASET, '1y'), vi.fn(), HEADING, {
        pageSize: 4,
      });
      elsewhere.focus();
      container.querySelector<HTMLButtonElement>('.top-places-more-button')?.click();

      // A scroll-driven page must not steal the caret from whatever the reader was using.
      expect(document.activeElement).toBe(elsewhere);
    } finally {
      container.remove();
      elsewhere.remove();
    }
  });

  it('re-arms the observer after a page, and drops it when the container is re-rendered', () => {
    // `IntersectionObserver` reports a transition, so a sentinel still on screen after a page was
    // appended emits nothing and auto-paging stalls; and a container rebuilt by the 업종 filter
    // would otherwise leave its observer watching a detached button, holding the old list alive.
    const calls: string[] = [];
    class FakeObserver {
      observe(): void {
        calls.push('observe');
      }
      unobserve(): void {
        calls.push('unobserve');
      }
      disconnect(): void {
        calls.push('disconnect');
      }
    }
    vi.stubGlobal('IntersectionObserver', FakeObserver);

    try {
      const container = document.createElement('div');
      const result = computeTopPlaces(SAMPLE_DATASET, '1y');

      renderTopPlaces(container, result, vi.fn(), HEADING, { pageSize: 2 });
      expect(calls).toEqual(['observe']);

      container.querySelector<HTMLButtonElement>('.top-places-more-button')?.click();
      expect(calls).toEqual(['observe', 'unobserve', 'observe']);

      // Same container, fresh render — what `renderPlaceList` does on every period or 업종 change.
      calls.length = 0;
      renderTopPlaces(container, result, vi.fn(), HEADING, { pageSize: 2 });
      expect(calls).toEqual(['disconnect', 'observe']);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('disposes the previous observer when the same container renders an empty window', () => {
    // The switch a period selector makes: a paged window, then one with no visits at all. The
    // empty branch returns before the paging machinery is built, so unless the teardown runs
    // ahead of both branches the old observer keeps watching a `더 보기` button that this render
    // just detached — and it retains the whole previous list with it.
    const calls: string[] = [];
    class FakeObserver {
      observe(): void {
        calls.push('observe');
      }
      unobserve(): void {
        calls.push('unobserve');
      }
      disconnect(): void {
        calls.push('disconnect');
      }
    }
    vi.stubGlobal('IntersectionObserver', FakeObserver);

    try {
      const container = document.createElement('div');

      renderTopPlaces(container, computeTopPlaces(SAMPLE_DATASET, '1y'), vi.fn(), HEADING, {
        pageSize: 2,
      });
      expect(calls).toEqual(['observe']);

      calls.length = 0;
      renderTopPlaces(container, computeTopPlaces(EMPTY_DATASET, '1y'), vi.fn(), HEADING, {
        pageSize: 2,
      });

      expect(container.textContent).toContain(EMPTY_MESSAGE);
      expect(calls).toEqual(['disconnect']);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('announces an empty window in an existing status and clears it on recovery', () => {
    const populated = computeTopPlaces(SAMPLE_DATASET, '1y');
    const container = render(populated);
    const status = container.querySelector('[role="status"]');
    expect(status?.textContent).toBe('');

    renderTopPlaces(container, computeTopPlaces(EMPTY_DATASET, '1y'), vi.fn(), HEADING);
    expect(container.querySelector('[role="status"]')).toBe(status);
    expect(status?.textContent).toBe(EMPTY_MESSAGE);

    renderTopPlaces(container, populated, vi.fn(), HEADING);
    expect(container.querySelector('[role="status"]')).toBe(status);
    expect(status?.textContent).toBe('');
  });

  it('shows the empty message instead of a bare list when nothing was used', () => {
    const container = render(computeTopPlaces(EMPTY_DATASET, '1y'));

    expect(container.textContent).toContain(EMPTY_MESSAGE);
    expect(container.querySelector('ol')).toBeNull();
    // No bars were drawn, so there is no span to name. Stating one would claim a charted range
    // that does not exist.
    expect(container.querySelector('.top-places-trend-note')).toBeNull();
  });

  it('names the charted span once for the list, not once per row', () => {
    const result = computeTopPlaces(SAMPLE_DATASET, '1y');
    const container = render(result);

    const notes = [...container.querySelectorAll('.top-places-trend-note')];
    expect(result.entries.length).toBeGreaterThan(1);
    expect(notes).toHaveLength(1);
    expect(notes[0]?.textContent).toBe(trendSpanNote(result.chartedSpan));
  });

  it('reads the caption from the result span rather than from the first row', () => {
    // The invariant that every entry is charted together belongs to `computeTopPlaces`, not to
    // `TopPlacesResult`. A caller that merged or partially recomputed entries would otherwise have
    // the whole list labelled with whatever the top row happens to cover — the wrong-period claim
    // the span exists to remove. Row 0 is given a span nothing else shares, so the assertion fails
    // if the caption is ever inferred from it again.
    const result = computeTopPlaces(SAMPLE_DATASET, '1y');
    const stale: MonthlyHistogram = [{ month: monthKey(2019, 1), visitCount: 7 }];
    const container = render({ ...result, entries: [{ ...result.entries[0]!, histogram: stale }] });

    const note = container.querySelector('.top-places-trend-note');
    expect(note?.textContent).toBe(trendSpanNote(result.chartedSpan));
    expect(note?.textContent).not.toContain(monthLabel(monthKey(2019, 1)));
  });
});

describe('rank delta rendering', () => {
  it('renders no indicator when the delta is omitted', () => {
    // 1y: the prior window predates the retained range, so every delta is null.
    const container = render(computeTopPlaces(SAMPLE_DATASET, '1y'));

    expect(container.querySelectorAll('.top-place-delta')).toHaveLength(0);
  });

  it('marks the movement direction for styling as well as text', () => {
    const dataset: PlacesDataset = {
      updatedAt: '2026-07-31',
      places: [
        // 000001 leads the prior window, 000002 overtakes it in the current one.
        {
          id: 'restaurant_000001',
          name: '가나',
          category: '기타',
          kind: 'other',
          address: '충북 청주시',
          lat: 36.6,
          lng: 127.3,
          naverUrl: 'https://map.naver.com/p/search/x',
          transactions: [
            { date: '2026-06-10', amount: 1000 },
            { date: '2026-06-11', amount: 1000 },
            { date: '2026-07-10', amount: 1000 },
          ],
        },
        {
          id: 'restaurant_000002',
          name: '다라',
          category: '기타',
          kind: 'other',
          address: '충북 청주시',
          lat: 36.6,
          lng: 127.3,
          naverUrl: 'https://map.naver.com/p/search/y',
          transactions: [
            { date: '2026-06-12', amount: 1000 },
            { date: '2026-07-11', amount: 1000 },
            { date: '2026-07-12', amount: 1000 },
          ],
        },
      ],
    };

    const container = render(computeTopPlaces(dataset, '1m'));
    const directions = [...container.querySelectorAll('.top-place-delta')].map((el) =>
      el.getAttribute('data-direction'),
    );

    expect(directions).toEqual(['up', 'down']);
  });

  it('renders a direction glyph plus a spoken label when the delta is known', () => {
    // 1m: only 000006 was in the prior window, unchanged at rank 1.
    const container = render(computeTopPlaces(SAMPLE_DATASET, '1m'));
    const deltas = [...container.querySelectorAll('.top-place-delta')];

    expect(deltas).toHaveLength(1);
    expect(deltas[0]?.textContent).toBe('–');
    expect(deltas[0]?.getAttribute('aria-label')).toBe(rankDeltaLabel(0));
    expect(deltas[0]?.getAttribute('data-direction')).toBe('same');
    // Without a role that permits name-from-author, the aria-label above is name-prohibited on a
    // bare span and may never be announced.
    expect(deltas[0]?.getAttribute('role')).toBe('img');
  });

  it('labels movement in both directions', () => {
    expect(rankDeltaLabel(3)).toBe('직전 기간보다 3계단 상승');
    expect(rankDeltaLabel(-2)).toBe('직전 기간보다 2계단 하락');
    expect(rankDeltaLabel(0)).toBe('직전 기간과 같은 자리');
  });
});

describe('framing', () => {
  const BANNED = ['추천', '맛집', '베스트', '평점', '별점', '감시', '추적'];

  it('keeps recommendation and surveillance wording out of the rendered list', () => {
    // `docs/conventions.md` → Framing Vocabulary. The repo-wide banned-phrase test is its own
    // backlog item; this guards the strings these modules introduce.
    const text = render(computeTopPlaces(SAMPLE_DATASET, '1y')).textContent ?? '';

    for (const banned of BANNED) {
      expect(text).not.toContain(banned);
    }
  });

  it('covers the strings no rendered list happens to contain', () => {
    // The empty state, the delta labels and the period labels never all appear in one render, so
    // scanning rendered output alone would leave them unguarded.
    const strings = [
      EMPTY_MESSAGE,
      allRenderedLabel(6),
      renderedCountLabel(10, 47),
      moreLabel(37),
      ...Object.values(PERIOD_LABELS),
      ...[3, 0, -2].map(rankDeltaLabel),
    ];

    for (const value of strings) {
      for (const banned of BANNED) {
        expect(value).not.toContain(banned);
      }
    }
  });
});

describe('renderTopPlaces selection', () => {
  it('makes each entry a button whose children are phrasing content', () => {
    const container = document.createElement('div');
    const selected: string[] = [];

    renderTopPlaces(container, computeTopPlaces(SAMPLE_DATASET, '1y'), (id) => selected.push(id), HEADING);
    const body = container.querySelector('.top-place-body');
    body?.dispatchEvent(new MouseEvent('click'));

    expect(body).toBeInstanceOf(HTMLButtonElement);
    // `<button>` admits phrasing content only — a `<p>` child would be an invalid content model.
    expect([...(body?.children ?? [])].map((child) => child.tagName)).toEqual(['SPAN', 'SPAN']);
    expect(selected).toEqual(['restaurant_000001']);
  });
});

/**
 * What the map draws from: the rows that are on screen, and the row the reader is on.
 *
 * Two reports, not one. `onVisibleChange` is a *replacement* — the whole visible set, every time —
 * because a rank moves when the window changes, and merging would leave a stale number standing on
 * a pin for a place the reader has never seen at that rank. `onHighlight` is a single place id, or
 * `null`; the list reports the row the reader arrived at and the row they left, and the map decides
 * what that looks like.
 */
describe('renderTopPlaces → page map', () => {
  /** Long enough to page, so the `더 보기` path is a real one rather than a single-page list. */
  function pagedDataset(placeCount: number): PlacesDataset {
    return {
      updatedAt: '2026-07-31',
      places: Array.from({ length: placeCount }, (_, index) => ({
        id: `restaurant_${String(index + 1).padStart(6, '0')}`,
        name: `가게 ${index + 1}`,
        category: '기타',
        kind: 'other',
        address: '충북 청주시 흥덕구 강내면',
        lat: 36.6,
        lng: 127.3,
        naverUrl: 'https://map.naver.com/p/search/x',
        transactions: Array.from({ length: placeCount - index }, (__, visit) => ({
          date: `2026-07-${String(visit + 2).padStart(2, '0')}`,
          amount: 1000,
        })),
      })),
    };
  }

  function withCallbacks(
    options: Partial<Parameters<typeof renderTopPlaces>[4]> = {},
  ): {
    container: HTMLElement;
    onVisibleChange: ReturnType<typeof vi.fn>;
    onHighlight: ReturnType<typeof vi.fn>;
  } {
    const container = document.createElement('div');
    const onVisibleChange = vi.fn();
    const onHighlight = vi.fn();
    // The selection is the page's: pressing a row hands it over, and the list asks for it back.
    let selected: string | null = null;
    renderTopPlaces(
      container,
      computeTopPlaces(SAMPLE_DATASET, '1y'),
      (placeId) => {
        selected = placeId;
      },
      HEADING,
      { onVisibleChange, onHighlight, selection: () => selected, ...options },
    );
    return { container, onVisibleChange, onHighlight };
  }

  it('reports the rows on screen with the rank label each one printed', () => {
    const { onVisibleChange } = withCallbacks();
    const result = computeTopPlaces(SAMPLE_DATASET, '1y');

    // The label is the row's own badge text, not a number this module recomputed — the map draws
    // what the reader is looking at, so a second definition of the rank could not drift from it.
    const badge = result.entries[0]!.rank;
    expect(onVisibleChange).toHaveBeenCalledTimes(1);
    expect(onVisibleChange.mock.calls[0]![0]).toEqual(
      result.entries.slice(0, LIST_PAGE_SIZE).map((entry) => ({
        place: entry.place,
        label: String(entry.rank),
      })),
    );
    expect(badge).toBe(1);
  });

  it('reports an empty visible set when the window ranks nothing', () => {
    const container = document.createElement('div');
    const onVisibleChange = vi.fn();

    renderTopPlaces(container, computeTopPlaces(EMPTY_DATASET, '1y'), vi.fn(), HEADING, {
      onVisibleChange,
    });

    // The map draws its pins from this, so a list with no rows has to say so rather than leaving the
    // pins of a window the reader has already left standing on the map.
    expect(onVisibleChange).toHaveBeenCalledWith([]);
  });

  it('더 보기 extends the visible set with the page it just added', () => {
    const container = document.createElement('div');
    const onVisibleChange = vi.fn();
    const placeCount = LIST_PAGE_SIZE * 2 + 3;
    renderTopPlaces(container, computeTopPlaces(pagedDataset(placeCount), '1m'), vi.fn(), HEADING, {
      onVisibleChange,
    });

    expect(onVisibleChange.mock.calls.at(-1)![0]).toHaveLength(LIST_PAGE_SIZE);

    container.querySelector<HTMLButtonElement>('.top-places-more-button')?.click();

    // The whole set again, not just the new rows: the map keys its markers by place, and a report of
    // only the delta would make it read the pins of rows it no longer has.
    expect(onVisibleChange.mock.calls.at(-1)![0]).toHaveLength(LIST_PAGE_SIZE * 2);
    expect(onVisibleChange.mock.calls.at(-1)![0].map((entry: { label: string }) => entry.label)).toEqual(
      Array.from({ length: LIST_PAGE_SIZE * 2 }, (_, index) => String(index + 1)),
    );
  });

  it('reports the row the reader hovered, and again when they leave it', () => {
    const { container, onHighlight } = withCallbacks();
    const row = container.querySelector('li.top-place')!;

    row.dispatchEvent(new MouseEvent('mouseenter'));
    row.dispatchEvent(new MouseEvent('mouseleave'));

    // The `null` is the half that matters: a pin left lit would claim a row the reader has left.
    expect(onHighlight).toHaveBeenNthCalledWith(1, 'restaurant_000001');
    expect(onHighlight).toHaveBeenNthCalledWith(2, null);
  });

  it('reports a row that took keyboard focus, and again when the focus leaves', () => {
    const { container, onHighlight } = withCallbacks();
    const body = container.querySelector('.top-place-body')!;

    // Keyboard readers never hover, so focus is a highlight of its own rather than a second name
    // for the same event.
    body.dispatchEvent(new FocusEvent('focusin', { bubbles: true }));
    body.dispatchEvent(new FocusEvent('focusout', { bubbles: true }));

    expect(onHighlight).toHaveBeenNthCalledWith(1, 'restaurant_000001');
    expect(onHighlight).toHaveBeenNthCalledWith(2, null);
  });

  it('reports the row the reader selected, which is what a pin click will mean next', () => {
    const { container, onHighlight } = withCallbacks();
    const second = container.querySelectorAll('li.top-place')[1]!;

    second.querySelector('.top-place-body')!.dispatchEvent(new MouseEvent('click'));

    // Selecting is a highlight the reader made on purpose, and it lasts: the pointer that took it
    // has not left, so nothing here reports `null`.
    expect(onHighlight).toHaveBeenCalledWith(second.getAttribute('data-place-id'));
    expect(onHighlight).not.toHaveBeenCalledWith(null);
  });

  it('keeps a selected row lit when the detail dialog takes the focus off it', () => {
    const { container, onHighlight } = withCallbacks();
    const second = container.querySelectorAll('li.top-place')[1]!;
    const id = second.getAttribute('data-place-id');

    second.querySelector('.top-place-body')!.dispatchEvent(new MouseEvent('click'));
    // What the detail panel does the instant the row is pressed (`src/ui/detail-panel.ts` →
    // `body.querySelector('.place-detail')?.focus()`): the focus leaves the row, and an unconditional `focusout` would un-light the
    // pin in the same paint that opens the card — the opposite of what selecting it meant.
    second.dispatchEvent(new FocusEvent('focusout', { bubbles: true }));

    // Re-asserting the selection beats staying silent: it leaves the map in the right state even if
    // the highlight had already moved somewhere else while the dialog was open.
    expect(onHighlight.mock.calls.flat()).not.toContain(null);
    expect(onHighlight.mock.calls.at(-1)).toEqual([id]);
  });

  it('still follows the pointer away from a selected row', () => {
    const { container, onHighlight } = withCallbacks();
    const [first, second] = container.querySelectorAll('li.top-place');
    second!.querySelector('.top-place-body')!.dispatchEvent(new MouseEvent('click'));
    onHighlight.mockClear();

    // Selection pins the highlight against focus moving away; it does not freeze it against the
    // reader deliberately pointing at a different row.
    first!.dispatchEvent(new MouseEvent('mouseenter'));
    first!.dispatchEvent(new MouseEvent('mouseleave'));

    expect(onHighlight.mock.calls).toEqual([
      [first!.getAttribute('data-place-id')],
      [second!.getAttribute('data-place-id')],
    ]);
  });

  it('reports nothing when the list is not wired to a map at all', () => {
    const container = document.createElement('div');
    renderTopPlaces(container, computeTopPlaces(SAMPLE_DATASET, '1y'), vi.fn(), HEADING);

    container.querySelector('li.top-place')!.dispatchEvent(new MouseEvent('mouseenter'));

    // The page map mounts on a wide viewport only, and the list is built either way; a listener that
    // called into a `null` handle would throw on a phone for no reader to see.
    expect(container.querySelector('li.top-place')?.hasAttribute('data-active')).toBe(false);
  });
});

describe('setTopPlaceHighlight', () => {
  it('lights the row the map highlighted, and takes the light off when it is told to', () => {
    const container = document.createElement('div');
    renderTopPlaces(container, computeTopPlaces(SAMPLE_DATASET, '1y'), vi.fn(), HEADING);

    setTopPlaceHighlight(container, 'restaurant_000002');

    // Only the one row: two lit rows would name two answers to "which row is this pin?".
    const lit = container.querySelectorAll('li.top-place[data-active]');
    expect(lit).toHaveLength(1);
    expect(lit[0]?.getAttribute('data-place-id')).toBe('restaurant_000002');

    setTopPlaceHighlight(container, null);
    expect(container.querySelectorAll('li.top-place[data-active]')).toHaveLength(0);
  });

  it('moves the light rather than adding to it', () => {
    const container = document.createElement('div');
    renderTopPlaces(container, computeTopPlaces(SAMPLE_DATASET, '1y'), vi.fn(), HEADING);

    setTopPlaceHighlight(container, 'restaurant_000001');
    setTopPlaceHighlight(container, 'restaurant_000003');

    const lit = container.querySelectorAll('li.top-place[data-active]');
    expect(lit).toHaveLength(1);
    expect(lit[0]?.getAttribute('data-place-id')).toBe('restaurant_000003');
  });

  it('clears the light rather than throwing on a place with no row', () => {
    const container = document.createElement('div');
    renderTopPlaces(container, computeTopPlaces(SAMPLE_DATASET, '1y'), vi.fn(), HEADING);
    setTopPlaceHighlight(container, 'restaurant_000001');

    // A pin whose row is not on screen — a row that scrolled out by paging, or a place the filter
    // has since excluded. Lighting nothing is right; leaving the old row lit is not.
    setTopPlaceHighlight(container, 'restaurant_999999');

    expect(container.querySelectorAll('li.top-place[data-active]')).toHaveLength(0);
  });
});

describe('sparklineLabel', () => {
  it('names every charted month, including the empty ones', () => {
    const label = sparklineLabel([
      { month: monthKey(2026, 6), visitCount: 2 },
      { month: monthKey(2026, 7), visitCount: 0 },
      { month: monthKey(2026, 8), visitCount: 1 },
    ]);

    // The quiet month is the whole reason the label exists: bars convey a gap by height alone, and
    // dropping it here would leave a screen reader hearing an uninterrupted run.
    expect(label).toBe(
      '2026년 6월~2026년 8월 월별 이용: 2026년 6월 2회, 2026년 7월 0회, 2026년 8월 1회',
    );
  });

  it('names the charted months rather than counting them, so it cannot be read as the period', () => {
    const buckets: MonthlyHistogram = [
      { month: monthKey(2025, 9), visitCount: 1 },
      { month: monthKey(2026, 8), visitCount: 2 },
    ];

    // A count — `최근 12개월` — spells the same thing as the 최근 1년 period button, whose window
    // opens mid-month and covers a different span than these whole calendar months.
    expect(sparklineLabel(buckets)).toContain(histogramSpanLabel(histogramSpan(buckets)));
    expect(sparklineLabel(buckets)).not.toContain(`최근 ${buckets.length}개월`);
  });
});

describe('trendSpanNote', () => {
  it('states the same span the spoken label states', () => {
    const buckets: MonthlyHistogram = [
      { month: monthKey(2025, 9), visitCount: 1 },
      { month: monthKey(2026, 8), visitCount: 2 },
    ];
    const span = histogramSpan(buckets);

    expect(trendSpanNote(span)).toContain(histogramSpanLabel(span));
    expect(sparklineLabel(buckets)).toContain(histogramSpanLabel(span));
    // The frame is pinned too, not just the span: a note reduced to the bare range would still
    // satisfy the assertion above while losing the words that say what the range belongs to.
    expect(trendSpanNote(span)).toBe(`월별 막대는 ${histogramSpanLabel(span)} 기준`);
  });
});

describe('renderSparkline', () => {
  it('draws one bar per bucket, scaled against the place\'s own busiest month', () => {
    const buckets: MonthlyHistogram = [
      { month: monthKey(2026, 6), visitCount: 2 },
      { month: monthKey(2026, 7), visitCount: 0 },
      { month: monthKey(2026, 8), visitCount: 4 },
    ];
    const chart = renderSparkline(buckets);

    const bars = [...chart.querySelectorAll<HTMLElement>('.top-place-trend-bar')];
    expect(bars).toHaveLength(3);
    expect(bars.map((bar) => bar.style.height)).toEqual(['50%', '0%', '100%']);
    expect(bars.map((bar) => bar.dataset['empty'])).toEqual(['false', 'true', 'false']);
  });

  it('carries the series as text a screen reader can reach', () => {
    const buckets: MonthlyHistogram = [{ month: monthKey(2026, 8), visitCount: 3 }];
    const chart = renderSparkline(buckets);

    // `role="img"` is load-bearing: WAI-ARIA prohibits naming a bare span, so without it the
    // label is dropped and the chart exists for sighted readers only.
    expect(chart.getAttribute('role')).toBe('img');
    expect(chart.getAttribute('aria-label')).toBe(sparklineLabel(buckets));
  });

  it('writes no NaN width when nothing was charted', () => {
    const quiet: MonthlyHistogram = [
      { month: monthKey(2026, 7), visitCount: 0 },
      { month: monthKey(2026, 8), visitCount: 0 },
    ];
    const chart = renderSparkline(quiet);

    expect(
      [...chart.querySelectorAll<HTMLElement>('.top-place-trend-bar')].map((bar) => bar.style.height),
    ).toEqual(['0%', '0%']);
  });

  it('gives every rendered row a full-span trend chart', () => {
    const container = render(computeTopPlaces(SAMPLE_DATASET, '1y'));

    const rows = [...container.querySelectorAll('.top-place')];
    expect(rows.length).toBeGreaterThan(0);
    for (const row of rows) {
      // The bar count, not merely the chart's presence: a row handed a truncated slice would
      // still carry a `.top-place-trend`, and the span the chart covers is the thing the label
      // beside it claims.
      expect(row.querySelectorAll('.top-place-trend-bar')).toHaveLength(HISTOGRAM_MONTHS);
    }
  });
});

describe('rank movement colours', () => {
  const CSS = STYLESHEET;

  // Sliced rather than matched with a regular expression: the selector is dense in characters a
  // pattern would have to escape, and one missed escape reads as a passing test over ''.
  const declaration = (direction: string): string => {
    const marker = `.top-place-delta[data-direction='${direction}'] {`;
    const start = CSS.indexOf(marker);
    if (start < 0) return '';
    return CSS.slice(start + marker.length, CSS.indexOf('}', start));
  };

  it('colours all three directions, so none of them falls back to an unstated default', () => {
    // A stylesheet that failed to load would make every `not.toContain` below pass on ''.
    expect(CSS).toContain('.top-place-delta {');

    expect(declaration('up')).toContain('var(--accent)');
    expect(declaration('down')).toContain('var(--muted)');
    expect(declaration('same')).toContain('var(--muted)');
  });

  it('never draws a decline in the system error colour', () => {
    // The banned-phrase test cannot see this one: a judgement about a business rendered as a hue
    // is not a string. `--error` on `▼` would say the place did something wrong by being visited
    // less, which `docs/conventions.md` → Framing Vocabulary forbids in words.
    // Asserted before the two negatives: `declaration` returns '' for a selector it cannot find,
    // and '' contains neither token. Without this line the guard passes on a renamed selector.
    expect(declaration('down')).not.toBe('');

    expect(declaration('down')).not.toContain('--error');
    // Nor the accent: a fall in the rise's own colour would pair the two as good and bad.
    expect(declaration('down')).not.toContain('--accent');
  });
});
