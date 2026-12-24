import { createFavourites } from './favourites-store';
import { renderFavourites, renderFavouriteToggle } from './favourites';
import { loadPlacesDataset } from '../data/load';
import type { Period, PlacesDataset } from '../data/types';
import { computeMonthlyHistogram } from '../stats/histogram';
import { filterByKind } from '../stats/search';
import { computeWindowOverview } from '../stats/window-summary';
import { computePlaceStats } from '../stats/place-stats';
import { resolvePeriodWindow } from '../stats/period';
import { renderPageMap } from '../map/place-map';
import type { PlaceDetail } from './place-detail';
import { renderLoadFailure, renderLoading } from './data-state';
import { createDetailPanel, type DetailPanelHandle } from './detail-panel';
import {
  renderKindFilter,
  markActiveKind,
  setKindCounts,
  type KindSelection,
} from './kind-filter';
import { DEFAULT_PERIOD, renderPlaceList } from './place-list';
import { renderPlaceSearch } from './search';
import { createPageMapView } from './page-map-view';
import { renderShell, setShellUpdatedAt } from './shell';
import { renderSummaryLine, summaryLabel } from './summary-line';
import { setTopPlaceHighlight, type VisibleRankedPlace } from './top-places';

/**
 * Wires the page frame to the dataset: shell first, then the load, then whichever state the load
 * ended in. A successful load renders search, the ranked list with its period selector and the
 * responsive detail view into `#content`, and the page map behind the desktop panel or mobile sheet.
 *
 * `load` and `renderMap` are injectable because jsdom cannot fetch the dataset or run the Naver
 * script. Layout changes belong to CSS; the map and selection persist across them.
 */
export interface BootstrapOptions {
  load?: () => Promise<PlacesDataset>;
  /** Mounts the page map. Injectable for the same reason the map API is. */
  renderMap?: typeof renderPageMap;
}

/**
 * The window a place selected from search is shown under.
 *
 * Search spans the whole dataset rather than the selected window, so there is no period it was
 * picked from;
 * `1y` is the only one that covers everything the file retains, which makes it the honest default
 * for a place the reader found by name.
 */
const SEARCH_PERIOD: Period = '1y';

export async function bootstrap(root: HTMLElement, options: BootstrapOptions = {}): Promise<void> {
  const {
    load = () => loadPlacesDataset(),
    renderMap = renderPageMap,
  } = options;

  let selectFromMap: (placeId: string) => void = () => {};
  // Before the frame, whose `학교로` control presses it; the map itself mounts with the first set.
  const pageMap = createPageMapView(root, {
    renderMap,
    onSelect: (placeId) => { selectFromMap(placeId); },
    // A reader who touched a pin has no row in hand, so the panel lights the row behind it. The slot
    // is looked up here rather than captured: a hover can land at any point in the page's life, and
    // the only thing a reader must never see is a stale row still lit.
    onPinHover: (placeId) => {
      const rows = root.querySelector<HTMLElement>('.place-list-slot');
      if (rows) setTopPlaceHighlight(rows, placeId);
    },
  });

  // Rendered once. A retry re-renders `#content` alone: re-rendering the shell would destroy the
  // button the user just pressed and drop keyboard focus to the top of the document.
  const content = renderFrame();
  let retriedByUser = false;

  /**
   * Held here rather than in the views because both are rebuilt from it: the kind decides what the
   * list and the search are computed over, and the period decides which window the list ranks. A
   * view that owned either would lose it on the next re-render — changing 업종 would silently throw
   * the reader back to the default window.
   */
  let activeKind: KindSelection = null;
  /** The window the page opens on; `place-list.ts` states why it is 최근 3개월 and not another. */
  let activePeriod: Period = DEFAULT_PERIOD;

  let detailView: DetailPanelHandle | null = null;
  let stopFavouritesSync: () => void = () => {};
  let selectedPlaceId: string | null = null;

  function onRetry(): void {
    retriedByUser = true;
    void attempt();
  }

  async function attempt(): Promise<void> {
    renderLoading(content);

    try {
      const dataset = await load();
      renderDataset(dataset);
      // The retry button lived in `#content` and the successful render replaced it, so the focus
      // the user was holding has nowhere to return to. Moving it to the content region — the
      // failure branch's `retry.focus()` in the other direction — announces the loaded page
      // instead of silently dropping the caret to the top of the document.
      if (retriedByUser) content.focus();
    } catch {
      // The reason is deliberately dropped: every failure reads the same to the user, and
      // `data-state.ts` owns the wording. Retry re-runs the whole attempt, so a transient
      // network failure is recoverable without a reload.
      const retry = renderLoadFailure(content, onRetry);
      if (retriedByUser) retry.focus();
    }
  }

  /**
   * Each view owns its own container. Selecting a place rebuilds the detail alone, which is what
   * keeps the row the reader pressed alive to hand focus back to on close; selecting a period
   * rebuilds the list alone, inside `place-list.ts`, leaving the pressed button holding focus.
   *
   * Source order — the list, then search — follows `docs/conventions.md` → Accessibility &
   * Responsive. `.detail-slot` replaces the list inside the panel at every width.
   */
  function renderDataset(dataset: PlacesDataset): void {
    detailView?.release();
    stopFavouritesSync();
    // The frame is never rebuilt here: `renderShell` would replace `root` and detach the `content`
    // node captured above, taking whatever held focus with it. Only the provenance date changes,
    // and `setShellUpdatedAt` writes it in place.
    setShellUpdatedAt(root, dataset.updatedAt);

    const summary = document.createElement('div');
    summary.className = 'summary-slot';
    const kinds = document.createElement('div');
    kinds.className = 'kind-filter-slot';
    const search = document.createElement('div');
    search.className = 'search-slot';
    const list = document.createElement('div');
    list.className = 'place-list-slot';
    const favourites = document.createElement('div');
    favourites.className = 'favourites-slot';
    const store = createFavourites(dataset.places.map((place) => place.id));
    const refreshFavourites = renderFavourites(favourites, dataset.places, store, (id) => {
      selectPlace(id, SEARCH_PERIOD);
    });
    // Bookmarks changed in another tab show here without a reload.
    stopFavouritesSync = store.subscribe(refreshFavourites);
    const detail = document.createElement('div');
    detail.className = 'detail-slot';
    // Personal bookmarks precede discovery. The ranked list remains before search; the
    // collapsed favourites summary keeps saved places reachable without repeating a search.
    // The summary above the filters, grouped with them: it states what they currently select, so
    // it reads as their caption rather than as a section of its own.
    const filters = document.createElement('div');
    filters.className = 'filter-head';
    filters.append(summary, kinds);
    content.replaceChildren(filters, favourites, list, search, detail);

    detailView = createDetailPanel(detail, [filters, favourites, list, search], {
      fallbackFocus: (opener) => opener?.classList.contains('favourite-open')
        ? favourites.querySelector('summary') : null,
      renderActions: (container, selection) => {
        renderFavouriteToggle(container, selection.place.id, store, refreshFavourites);
      },
      resolve: (placeId, basis) => currentDetail(placeId, basis ?? activePeriod),
      onSelection: (selection) => {
        selectedPlaceId = selection?.place.id ?? null;
        pageMap.select(selection?.place ?? null);
      },
    });
    selectFromMap = (placeId) => { selectPlace(placeId, activePeriod); };

    /** `null` when the selection is not in the dataset. */
    function currentDetail(placeId: string, basis: Period): PlaceDetail | null {
      const place = dataset.places.find((candidate) => candidate.id === placeId);
      if (!place) return null;

      return {
        place,
        basis,
        stats: computePlaceStats(place, resolvePeriodWindow(basis, dataset.updatedAt)),
        histogram: computeMonthlyHistogram(place, dataset.updatedAt),
      };
    }

    /**
     * Opens the responsive detail view for the place the reader selected.
     *
     * `basis` is the window the place was picked from — the selected period, or `SEARCH_PERIOD` for
     * a search hit — so the figures answer the list the reader was reading rather than a window they
     * never chose. The detail view moves focus to the card and restores it on return.
     */
    function selectPlace(placeId: string, basis: Period): void {
      const next = currentDetail(placeId, basis);
      if (!next) return;
      detailView?.open(next);
    }

    // Narrowed even on the first render: `renderDataset` runs again after a failed load's retry,
    // and a selection made before that would otherwise come back silently cleared on the lists
    // while the control still showed it as pressed.
    const initial = filterByKind(dataset, activeKind);

    /**
     * The summary counts under both filters; the chips count under the period alone, since each
     * chip states what pressing it would show. Both are rewritten in place, never rebuilt.
     */
    function refreshCounts(): void {
      const { summary: totals, kindCounts, places } = computeWindowOverview(
        dataset,
        activePeriod,
        activeKind,
      );
      renderSummaryLine(summary, summaryLabel(dataset.updatedAt, totals));
      setKindCounts(kinds, kindCounts);
      pageMap.setPlaces(places);
    }

    /**
     * The rows on screen, as the map's pins. `refreshCounts` follows, so the labels are on the map by
     * the time the reader sees the list.
     */
    function onVisibleChange(visible: VisibleRankedPlace[]): void {
      pageMap.setVisibleRows(visible);
    }

    /** The row the reader arrived at — or left, as `null`. The map decides what lit looks like. */
    function onHighlight(placeId: string | null): void {
      pageMap.highlight(placeId);
    }

    function onActiveChange(period: Period): void {
      activePeriod = period;
      refreshCounts();
    }

    const searchView = renderPlaceSearch(search, initial, (placeId) => {
      selectPlace(placeId, SEARCH_PERIOD);
    });
    renderPlaceList(list, initial, selectPlace, {
      active: activePeriod,
      onActiveChange,
      onVisibleChange,
      onHighlight,
      selection: () => selectedPlaceId,
    });
    renderKindFilter(kinds, activeKind, selectKind);
    refreshCounts();
    detailView.syncHash();

    /**
     * One narrowed dataset feeds both views, so the list and the search can never disagree about
     * what is being shown. The search is updated through its handle rather than re-rendered — a
     * rebuild would discard whatever the reader had typed — while the list is recomputed, since its
     * ranking is derived from the set that just changed.
     *
     * `selectPlace` deliberately keeps reading the *unfiltered* dataset: the detail is opened from a
     * row that was on screen, and looking the place up in the narrowed set would make a selection
     * fail silently the moment the two got out of step.
     */
    function selectKind(kind: KindSelection): void {
      activeKind = kind;
      markActiveKind(kinds, kind);

      const narrowed = filterByKind(dataset, kind);
      searchView.setDataset(narrowed);
      renderPlaceList(list, narrowed, selectPlace, {
        active: activePeriod,
        onActiveChange,
        onVisibleChange,
        onHighlight,
        selection: () => selectedPlaceId,
      });
      refreshCounts();
    }
  }

  function renderFrame(): HTMLElement {
    renderShell(root, {
      // The shell holds no map, so the press travels: before the script has loaded there is nothing
      // to move; a failed map removes the control with its region.
      onRecentre: () => {
        pageMap.recenter();
      },
    });

    const slot = root.querySelector<HTMLElement>('#content');
    if (!slot) {
      throw new Error('renderShell did not produce a #content slot');
    }
    // `-1` so only script can move focus here: the region is a landing spot after a retry, never
    // an extra tab stop on the way through the page.
    slot.tabIndex = -1;
    return slot;
  }

  await attempt();
}
