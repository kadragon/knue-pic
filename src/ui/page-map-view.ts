import type { PlaceRecord } from '../data/types';
import { CAMPUS_ORIGIN } from '../stats/distance';
import type { PageMapHandle, PageMapPlace, renderPageMap } from '../map/place-map';
import { SHEET_SNAP_EVENT } from './bottom-sheet';
import { mapCoveredInsets, setShellMapUnavailable } from './shell';
import type { VisibleRankedPlace } from './top-places';

/**
 * The page's side of the page map: what the map should be showing, whether or not it is up yet.
 *
 * The map arrives late or never — its script is a third-party download the page does not wait for —
 * so the page only states what holds now, and this module keeps it: it mounts the map once, hands
 * over the current state when the script lands, and goes quiet when the map fails.
 */
export interface PageMapView {
  /** Replaces the filtered set the map draws. The first call mounts the map. */
  setPlaces(places: PlaceRecord[]): void;
  /** Replaces the rows on screen, whole: each one's place becomes a pin printing the row's rank. */
  setVisibleRows(visible: VisibleRankedPlace[]): void;
  /** The place the detail shows, or `null` once it closes — which lets the next filter re-frame. */
  select(place: PlaceRecord | null): void;
  /** The row the reader is on, or `null`. A selected place stays lit instead. */
  highlight(placeId: string | null): void;
  /** `학교로`. Does nothing before the map is up. */
  recenter(): void;
}

export interface PageMapViewOptions {
  renderMap: typeof renderPageMap;
  /** The reader clicked a pin or a dot. */
  onSelect: (placeId: string) => void;
  /** The reader touched a pin, or left it (`null`). */
  onPinHover: (placeId: string | null) => void;
}

/** `root` holds the shell by the time `setPlaces` is first called; it may still be empty here. */
export function createPageMapView(
  root: HTMLElement,
  { renderMap, onSelect, onPinHover }: PageMapViewOptions,
): PageMapView {
  let pageMap: PageMapHandle | null = null;
  /**
   * A mount is in flight.
   *
   * `pageMap` only holds a handle once the script has resolved, so a 기간 or 업종 press in that
   * window would start a second mount. The first map instance would be orphaned on a detached canvas
   * with its listener still registered and nobody left holding its release.
   */
  let mounting = false;
  /** Every place that passes the filters. Empty until a dataset has rendered. */
  let dotPlaces: PlaceRecord[] = [];
  /**
   * The rank label each visible row printed, by place id.
   *
   * Held beside `dotPlaces` rather than folded into it, because the two answer different questions:
   * the dots are every place that passes the filters, and a label is a claim about one *row*, which
   * a window switch, an 업종 press and a `더 보기` each rewrite. Replaced whole on every report —
   * a merge would leave a place pinned at a rank no row prints any more.
   */
  let pinLabels = new Map<string, string>();
  let selected: PlaceRecord | null = null;
  /** The place whose pin should be lit, kept so a map that arrives late lights it too. */
  let highlighted: string | null = null;

  /**
   * The cover listeners — the root's sheet snap and the window's resize — go when the map does: past
   * a failure there is nothing left for them to tell. The snap is heard on `root`, which outlives
   * every shell render. A resize counts too: crossing the breakpoint swaps the desktop column for
   * the sheet without a snap.
   */
  const coverListeners = new AbortController();
  const { signal } = coverListeners;
  root.addEventListener(SHEET_SNAP_EVENT, () => {
    pageMap?.coverChanged();
  }, { signal });
  // A drag-resize fires many times a frame, and each `coverChanged` measures the layout: one per
  // frame is all the map can show.
  let resizeFrame: number | null = null;
  window.addEventListener('resize', () => {
    if (resizeFrame !== null) return;
    resizeFrame = requestAnimationFrame(() => {
      resizeFrame = null;
      if (!signal.aborted) pageMap?.coverChanged();
    });
  }, { signal });

  /**
   * The markers the map should be standing on right now: every filtered place, labelled where a row
   * is showing it.
   *
   * Read through a function rather than kept as a second array, so the mount and every later update
   * cannot disagree about what the map is answering. A label for a place `dotPlaces` no longer holds
   * is dropped here rather than passed on — the map would ignore it, and passing it would make the
   * set look wider than the dots the summary's `N곳` counts.
   */
  function markers(): PageMapPlace[] {
    return dotPlaces.map((place) => ({
      place,
      ...(pinLabels.has(place.id) ? { label: pinLabels.get(place.id) } : {}),
    }));
  }

  /** Mounts the page map, at most once per page. Fire-and-forget: nothing on the page waits on it. */
  function mount(): void {
    if (pageMap || mounting) return;
    // Gone after a failure (`setShellMapUnavailable`), so a later filter change does not ask again.
    const region = root.querySelector<HTMLElement>('.map-shell-map');
    if (!region) return;
    mounting = true;

    void renderMap(region, markers(), {
      origin: CAMPUS_ORIGIN,
      // Read at each fit, not once: the sheet snaps and the page scrolls while the map stands.
      coveredInsets: () => mapCoveredInsets(root),
      onSelect: (placeId) => {
        // The detail already shows this place, so the panel has nothing to repaint and reports no
        // selection — but the reader may have pressed `학교로` since, and the pin asks for the place.
        if (selected?.id === placeId) pageMap?.focusPlace(selected);
        onSelect(placeId);
      },
      onUnavailable: () => {
        coverListeners.abort();
        setShellMapUnavailable(root);
      },
      onPinHover,
    })
      .then((handle) => {
        pageMap = handle;
        // The filters may have moved while the script was still downloading — the markers are read
        // again here rather than captured, so the map cannot answer a window the list has left.
        handle.setPlaces(markers());
        if (selected) handle.focusPlace(selected);
        handle.highlight(highlighted);
      })
      .finally(() => {
        mounting = false;
      });
  }

  function light(placeId: string | null): void {
    highlighted = placeId;
    pageMap?.highlight(placeId);
  }

  return {
    setPlaces: (places) => {
      dotPlaces = places;
      pageMap?.setPlaces(markers());
      mount();
    },
    setVisibleRows: (visible) => {
      pinLabels = new Map(visible.map(({ place, label }) => [place.id, label]));
      pageMap?.setPlaces(markers());
    },
    select: (place) => {
      selected = place;
      pageMap?.focusPlace(place);
      light(place?.id ?? null);
    },
    highlight: (placeId) => {
      light(selected?.id ?? placeId);
    },
    recenter: () => {
      pageMap?.recenter();
    },
  };
}
