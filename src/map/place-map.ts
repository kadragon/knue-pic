import type { PlaceRecord } from '../data/types';
import { createMapCamera, NO_INSETS, type PageMapInsets } from './camera';
import { loadNaverMaps } from './loader';
import type { NaverMap, NaverMapsApi } from './naver-api';
import { createPageMarkers, type PageMapPlace } from './page-markers';
import { bindWheelZoom } from './wheel-zoom';

// The cover and the places are what the page hands `renderPageMap`; the camera and the markers
// behind them are not.
export { NO_INSETS, type PageMapInsets, type PageMapPlace };

/**
 * The page map fills the viewport behind a desktop panel or mobile sheet.
 *
 * What came back, and what it carries: a numbered pin for every row the list currently shows, and a
 * neutral dot for every other place that passes the period and 업종 filters. No size, shade or hue
 * from the visit count (Implementation Decision 1) — the only thing that varies between one pin and
 * another is the rank string the row already printed, and the UI hands it in rather than this module
 * ranking anything. The marker set is id-keyed, so a row appearing, re-ranking or leaving costs a
 * `setIcon` rather than a second marker. Dots that would stack at the current zoom stand down behind
 * one `N곳` marker (`./cluster.ts`); pins never do — a rank is never hidden behind a count.
 *
 * What is drawn lives in `./page-markers.ts` and where the map looks in `./camera.ts`. This module
 * mounts the map, passes what the page says to both, and is the one that knows whether it is live.
 *
 * This module still derives no statistic of its own (`docs/architecture.md` → Layers): the campus
 * origin, the filtered set and the labels all arrive as arguments, and nothing here imports
 * `src/stats/`. Every user-facing string is exported so the banned-phrase test can assert over it.
 */

/**
 * Verbatim from `docs/runbook.md` → Failure modes, which names this exact sentence as the intended
 * degraded state (PRD §38). The cause is deliberately unsaid: a missing client ID and an origin
 * outside the key's allowed-URL list read identically to the user, and neither is actionable from
 * the page. No retry control either — unlike the data load, nothing about this failure changes on a
 * second attempt.
 */
export const MAP_ERROR_MESSAGE = '지도를 불러오지 못했습니다.';

/**
 * The one failure the loader cannot see. An origin outside the key's allowed-URL list still gets the
 * full v3 bundle, so the script loads, `naver.maps` is there and a map mounts; the API nulls the
 * global and calls this hook. Reacting to it belongs to the render that owns the map, not to
 * `src/map/loader.ts` — see its module comment — and the render listens for its whole life, so it
 * does not depend on when the hook fires relative to the mount.
 */
interface AuthFailureGlobal {
  navermap_authFailure?: () => void;
}

/**
 * Every render that is listening, not one.
 *
 * Each mounted page map owns a listener and removes it when released. The dispatcher fans one
 * auth rejection out to every live subscriber.
 *
 * A copy is taken before iterating: a listener that releases the page (which is what the page's own
 * fallback does) mutates the set underneath the loop.
 */
const authFailureListeners = new Set<() => void>();

function dispatchAuthFailure(): void {
  for (const listener of [...authFailureListeners]) listener();
}

/**
 * Registers `listener` and returns the call that takes it back off.
 *
 * The global is installed only while something is listening and deleted when the last render lets
 * go: the API reads the property to decide whether anyone is there, so an installed do-nothing
 * function is not the same as no handler, and a page that had released everything must not look
 * like it is still waiting on the key.
 */
function listenForAuthFailure(listener: () => void): () => void {
  authFailureListeners.add(listener);
  // Assigned on every registration rather than only on the first: the set is the record of who is
  // listening, and anything that deletes the global behind this module's back — a test cleaning up
  // after itself, a third party — would otherwise leave the next render listening on nothing.
  (globalThis as AuthFailureGlobal).navermap_authFailure = dispatchAuthFailure;
  return () => {
    authFailureListeners.delete(listener);
    if (authFailureListeners.size === 0) {
      delete (globalThis as AuthFailureGlobal).navermap_authFailure;
    }
  };
}

/**
 * Set once the API has called the auth-failure hook, and never cleared by the page.
 *
 * The one cause this repo has observed for the hook is a rejected origin (2026-10-03,
 * `localhost:5179`, Chromium — `./loader.ts` module comment), which is a property of the page, not
 * of one render: every later render would ask `/v3/auth` again, mount a map and lose it ~1.1 s
 * later. Remembering it sends those renders straight to the fallback. Whether the API also calls
 * the hook on a transient `/v3/auth` failure (network, 5xx) is unverified; if it does, the map
 * stays off until the page is reloaded. A *load* failure is deliberately not remembered: a blocked
 * or timed-out script can come back, and the loader already drops its tag so a later call can
 * retry.
 */
let authRejected = false;

/**
 * Test-only: forgets a rejected key *and* drops the listeners earlier cases left behind.
 *
 * Two pieces of state, because "the hook is installed" was one thing and now is two: the rejected
 * memo, and the set of renders currently listening. A case that mounts without releasing would
 * otherwise leave a live entry, and the next case's assertion that nothing is installed would be
 * reading that entry rather than its own render.
 */
export function resetAuthFailureState(): void {
  authRejected = false;
  authFailureListeners.clear();
  delete (globalThis as AuthFailureGlobal).navermap_authFailure;
}

/**
 * Drops a mounted map, if the object it returned knows how.
 *
 * Feature-detected rather than assumed: `docs/architecture.md` treats the map script as the app's
 * only third-party runtime input, and this repo has verified nothing about `destroy` against the
 * live v3 bundle. Calling it when available releases the mounted map; calling it blindly would
 * be a claim about an API nobody here has read.
 *
 * A throw is swallowed. On a rejected origin, once the auth-failure hook has fired, the real
 * `destroy` throws `TypeError: Cannot read properties of null (reading 'isArray')` (observed
 * 2026-10-03, `localhost:5179`, Chromium). Whether that map's resources were freed is unverified;
 * the map is unusable either way. Letting the throw escape would break the caller's release and every
 * later paint.
 */
function releaseMap(map: NaverMap): void {
  try {
    map.destroy?.();
  } catch {
    // Nothing to recover, and release must not throw.
  }
}

/* ── The page map ───────────────────────────────────────────────────────────────────────────── */


/**
 * Opens on the campus neighbourhood; distant places remain available by panning or filtering.
 */
const PAGE_ZOOM = 14;


export interface PageMapHandle {
  /**
   * Replaces the marker set with the places that pass the current filters, labelled where the list
   * is showing the place.
   *
   * Keyed by place id: a filter change adds and removes, it never redraws what survived, so
   * widening a filter or reordering it costs no marker and no flicker. A place that survives with a
   * *different* label — the reader switched window and its rank moved — keeps its marker and takes
   * the new number, which is why the label lives beside the marker rather than in the key.
   */
  setPlaces(places: PageMapPlace[]): void;
  /**
   * Lights the pin for `placeId`, or every pin off when handed `null`.
   *
   * Driven by the list: the row a reader is hovering or has focused is the one whose pin should
   * stand out. `null` is a real state rather than "no argument" because leaving a row is an event
   * the list reports like any other, and a pin left lit would claim a row the reader has left.
   */
  highlight(placeId: string | null): void;
  /**
   * Returns the map to the campus origin, centred in the part of the map the page leaves visible.
   *
   * Stops following a focused place and drops any frame it held: the reader asked for the campus,
   * and a later snap or resize must not pull the map back to the place they left. The place itself
   * still holds the frame while the detail shows it, so a filter change after the press stays owed
   * until it closes.
   * With no room to measure, the campus is re-centred at the next `coverChanged` that has some.
   */
  recenter(): void;
  /**
   * Centres the page map on a selected place, including one outside the filtered marker set, and
   * holds it there: while a place is focused a filter change does not re-frame the map. `null` lets
   * go — the detail closed — and does not re-centre; it only makes the frame a held change owed.
   */
  focusPlace(place: PlaceRecord | null): void;
  /**
   * What covers the map changed — the sheet snapped, the window resized. Re-centres the focused
   * place against the new cover, or makes the frame that was waiting for room — or the one a
   * layout switch owes, since a fit made beside the desktop column can leave dots under the mobile
   * sheet. Otherwise nothing moves: the reader may have panned the map themselves.
   */
  coverChanged(): void;
  /** Releases the map and this render's auth-failure listener. Everything after it is inert. */
  release(): void;
}

export interface RenderPageMapOptions {
  /** Injectable so tests can supply a fake API; production loads the real script. */
  loadApi?: () => Promise<NaverMapsApi>;
  /**
   * Where the map opens, and what `학교로` returns to — `CAMPUS_ORIGIN`, handed in by the caller.
   *
   * A parameter rather than an import: `src/map/` computes no statistic and reads nothing from
   * `src/stats/` (`docs/architecture.md` → Layer Rules), so the coordinate crosses as data.
   */
  origin: { lat: number; lng: number };
  /**
   * Called once, on either failure route, so the page can give the panel the whole width back.
   *
   * The page map paints no fallback message of its own: what a reader sees when the map is gone is a
   * layout, and the layout is the shell's (`src/ui/shell.ts` → `setShellMapUnavailable`).
   */
  onUnavailable?: () => void;
  /**
   * Which pin a reader touched, and `null` when they left it — so the panel can highlight that row.
   *
   * The other half of the sync: a row handing its place to `highlight` answers "where is this row?",
   * and this answers "which row is this pin?" — a question a reader who has touched the map and has
   * no row in hand can only ask in this direction. Pins only; a dot has no row to light, and
   * reporting one would clear the row the reader was actually on.
   */
  onPinHover?: (placeId: string | null) => void;
  /** A click on either a numbered pin or a neutral dot selects its canonical place id. */
  onSelect?: (placeId: string) => void;
  /**
   * What the page has drawn over the map, read at the moment of each fit or centring rather than
   * once: the sheet snaps and the window resizes while the map stands. Absent → nothing covers it;
   * `null` → too little map shows to frame into, so the frame waits for `coverChanged`.
   */
  coveredInsets?: () => PageMapInsets | null;
}


/**
 * A handle whose every method does nothing.
 *
 * Handed back when nothing mounted, so the caller never has to branch on whether the map came up —
 * the caller can use the same handle whether or not a map mounted.
 */
const INERT_PAGE_MAP: PageMapHandle = {
  setPlaces: () => {},
  highlight: () => {},
  recenter: () => {},
  focusPlace: () => {},
  coverChanged: () => {},
  release: () => {},
};

/**
 * Mounts the page map: an empty canvas immediately, the API's map and one dot per place once the
 * script resolves.
 *
 * Always resolves, and never rejects. Both ways this can fail — the script never usable, and the
 * key rejecting the origin — end in `onUnavailable` exactly once, whichever side of the mount they
 * land on, because the page has one fallback state and one sentence for it. The list in the panel
 * has already painted by the time this runs: the panel never waits on a third-party script, which
 * is the whole reason the map is fire-and-forget from the UI.
 */
export async function renderPageMap(
  container: HTMLElement,
  places: PageMapPlace[],
  options: RenderPageMapOptions,
): Promise<PageMapHandle> {
  const {
    loadApi = () => loadNaverMaps(),
    origin,
    onUnavailable,
    onPinHover,
    onSelect,
    coveredInsets = () => NO_INSETS,
  } = options;

  const canvas = document.createElement('div');
  canvas.className = 'page-map-canvas';
  // Appended, never a wholesale replacement: the region is the shell's, and it already holds the
  // `학교로` control — `replaceChildren` here would take the reader's way back to the campus away
  // in the same paint that gives them the map.
  container.querySelector('.page-map-canvas')?.remove();
  container.append(canvas);

  // `live` is the single gate both the failure path and the release share, which is what makes
  // "exactly once" true without counting calls: a second failure, or a call that arrives after the
  // page released the map, finds it false and does nothing.
  let live = true;
  // What the mounted map needs released — set once it exists, and callable from either the failure
  // path or the caller's release. A rejection arriving after the mount still leaves a live map
  // instance, its markers and its auth-failure listener behind, and this page map is the one that
  // would stay mounted for the life of the page.
  let mounted: (() => void) | null = null;
  const fail = (): void => {
    if (!live) return;
    live = false;
    canvas.remove();
    mounted?.();
    mounted = null;
    onUnavailable?.();
  };

  if (authRejected) {
    fail();
    return INERT_PAGE_MAP;
  }

  const onAuthFailure = (): void => {
    authRejected = true;
    fail();
  };
  const stopListening = listenForAuthFailure(onAuthFailure);

  try {
    const api = await loadApi();
    // The key was rejected while the script was still arriving: the page has already fallen back,
    // so mount nothing behind it.
    if (!live) {
      stopListening();
      return INERT_PAGE_MAP;
    }

    const map: NaverMap = new api.Map(canvas, {
      center: new api.LatLng(origin.lat, origin.lng),
      zoom: PAGE_ZOOM,
      scrollWheel: false,
    });
    const markers = createPageMarkers(api, map, {
      onSelect: (placeId) => {
        if (live) onSelect?.(placeId);
      },
      onPinHover: (placeId) => {
        if (live) onPinHover?.(placeId);
      },
      // Opens the cluster up: fitting its members lands at most at `FIT_MAX_ZOOM`, where nothing
      // clusters, so a click always leaves fewer dots behind one marker than before.
      onOpenCluster: (members) => {
        if (live) camera.openCluster(members);
      },
    });
    // Register cleanup before the first SDK calls that can fail during setup.
    const stopWheelZoom = bindWheelZoom(canvas, (delta, x, y) => {
      const origin = map.getProjection().fromOffsetToCoord(new api.Point(x, y));
      map.zoomBy(delta, origin, !globalThis.matchMedia?.('(prefers-reduced-motion: reduce)').matches);
    });
    mounted = () => {
      stopWheelZoom();
      stopListening();
      markers.clear();
      releaseMap(map);
    };
    api.Event.addListener(map, 'zoom_changed', () => {
      if (live) markers.zoomChanged();
    });

    markers.setPlaces(places);
    const camera = createMapCamera(api, map, {
      origin,
      coveredInsets,
      places: places.map(({ place }) => place),
    });
    return {
      setPlaces: (next) => {
        if (!live) return;
        markers.setPlaces(next);
        camera.setPlaces(next.map(({ place }) => place));
      },
      highlight: (placeId) => {
        if (live) markers.highlight(placeId);
      },
      recenter: () => {
        if (live) camera.showCampus();
      },
      focusPlace: (place) => {
        if (!live) return;
        markers.focus(place?.id ?? null);
        camera.focus(place);
      },
      coverChanged: () => {
        if (live) camera.coverChanged();
      },
      release: () => {
        // `live` gates this as well as `fail`, so a release that arrives after the failure path
        // already released the map does not destroy the same instance a second time.
        if (!live) return;
        live = false;
        mounted?.();
        mounted = null;
      },
    };
  } catch {
    // The reason is dropped on purpose — see MAP_ERROR_MESSAGE.
    fail();
    stopListening();
    return INERT_PAGE_MAP;
  }
}
