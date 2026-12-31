import { PERIODS, type Period, type PlacesDataset } from '../data/types';
import { computeTopPlaces } from '../stats/top-places';
import { PERIOD_LABELS } from './period-labels';
import { renderTopPlaces, type VisibleRankedPlace } from './top-places';

/**
 * One ranked list, and the period selector that decides which window it measures.
 *
 * This replaced a four-column grid that showed 최근 1개월 / 3개월 / 6개월 / 1년 side by side. Four
 * full rankings at once left every column too narrow to read and asked the reader to hold four
 * orderings in their head to get anything out of the comparison. The selector puts one list on
 * screen at full width, and the comparison the grid was reaching for now lives inside each row:
 * a monthly trend chart (`renderSparkline`) and the rank movement badge beside it.
 *
 * No statistic is computed here. `computeTopPlaces` owns the numbers and `renderTopPlaces` owns
 * the rows — this module owns the selector, the heading and nothing else.
 */

/**
 * The selector offers every window, shortest first, so the reader scans widening. It *is* the set of
 * windows the page measures: a period missing here is one the reader has no way to reach.
 */
export const PERIOD_TABS: readonly Period[] = PERIODS;

/**
 * The window the page opens on.
 *
 * 최근 1개월 ranks off too few visits for the order to mean much, and 최근 1년 buries whatever
 * changed recently under a year of history. 최근 3개월 is the one that is both current and
 * populated, which is what a reader landing on the page is trying to see.
 */
export const DEFAULT_PERIOD: Period = '3m';

export function periodLabel(period: Period): string {
  return PERIOD_LABELS[period];
}

export const TAB_GROUP_LABEL = '기간 선택';

/**
 * The list's heading: the window, then what the list is. The pressed tab above it already reads
 * `최근 3개월`, so a heading of the bare window name repeated it; this one names the list.
 * `자주 찾은 곳` is the sanctioned discovery phrasing (`docs/conventions.md` → Framing Vocabulary).
 */
export function listHeading(period: Period): string {
  return `${periodLabel(period)} 동안 자주 찾은 곳`;
}

/**
 * Flips `aria-pressed` in place rather than re-rendering the selector.
 *
 * Re-rendering would replace the button the reader just activated and drop keyboard focus to the
 * top of the document — the failure every module in `src/ui/` is written to avoid. Only the list
 * beneath it is rebuilt, and it never holds focus at the moment of a switch.
 */
export function markActivePeriod(container: HTMLElement, active: Period): void {
  for (const button of container.querySelectorAll<HTMLButtonElement>('.period-tab')) {
    button.setAttribute('aria-pressed', String(button.dataset['period'] === active));
  }
}

function renderTabs(active: Period, onSelect: (period: Period) => void): HTMLElement {
  const group = document.createElement('div');
  group.className = 'period-tabs';
  group.setAttribute('role', 'group');
  group.setAttribute('aria-label', TAB_GROUP_LABEL);

  for (const period of PERIOD_TABS) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'period-tab';
    button.dataset['period'] = period;
    button.textContent = periodLabel(period);
    button.setAttribute('aria-pressed', String(period === active));
    button.addEventListener('click', () => {
      onSelect(period);
    });
    group.append(button);
  }

  return group;
}

export interface PlaceListOptions {
  /** Reads the responsive detail view's live selection instead of retaining a pressed row. */
  selection?: () => string | null;
  /** The window to open on. */
  active?: Period;
  /** How the caller learns of a switch it did not make. */
  onActiveChange?: (period: Period) => void;
  /**
   * Passed straight to `renderTopPlaces`: the rows on screen, whole, every time the list pages in.
   *
   * Carried rather than recomputed here, because only the list knows which rows it has actually
   * drawn — a module that re-derived the visible set from the ranking would answer "the first ten"
   * whatever the reader had scrolled to.
   */
  onVisibleChange?: (visible: VisibleRankedPlace[]) => void;
  /** The row the reader is on, or `null`. Also passed straight through. */
  onHighlight?: (placeId: string | null) => void;
}

/** How the page-wide 업종 filter narrows the list, the same way it narrows the search. */
export interface PlaceListHandle {
  /**
   * Ranks `next` in the window the reader is on. The selector stands, and the list refills the same
   * container, which is what lets `renderTopPlaces` let go of the list it replaces.
   */
  setDataset: (next: PlacesDataset, emptyMessage?: string) => void;
}

/**
 * Renders the selector once, and the list once per selected period or narrowed dataset.
 *
 * The list is computed over the *whole* ranking rather than a visible cap: `renderTopPlaces` pages
 * through it as the reader scrolls, so a cap applied here would be a ceiling the reader could never
 * scroll past.
 */
export function renderPlaceList(
  container: HTMLElement,
  dataset: PlacesDataset,
  onSelect: (placeId: string, basis: Period) => void,
  options: PlaceListOptions = {},
): PlaceListHandle {
  const {
    active = DEFAULT_PERIOD,
    onActiveChange,
    onVisibleChange,
    onHighlight,
  } = options;
  const section = document.createElement('section');
  section.className = 'place-list';

  const cell = document.createElement('div');
  cell.className = 'place-list-body';

  let current = dataset;
  let emptyMessage: string | undefined;
  let period = active;

  function fill(): void {
    renderTopPlaces(
      cell,
      computeTopPlaces(current, period),
      (placeId) => {
        onSelect(placeId, period);
      },
      listHeading(period),
      { emptyMessage, onVisibleChange, onHighlight, selection: options.selection },
    );
  }

  const tabs = renderTabs(active, (next) => {
    period = next;
    markActivePeriod(section, next);
    fill();
    onActiveChange?.(next);
  });

  section.append(tabs, cell);
  container.replaceChildren(section);
  fill();

  return {
    setDataset(next: PlacesDataset, message?: string): void {
      emptyMessage = message;
      current = next;
      fill();
    },
  };
}
