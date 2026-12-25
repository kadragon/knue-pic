import type { PlaceRecord } from '../data/types';
import type { FitBoundsOptions, NaverMap, NaverMapsApi } from './naver-api';

/**
 * Where the page map looks, and when it may move.
 *
 * The page map tells this module what happened — the set changed, a cluster was opened, `학교로` was
 * pressed, the detail opened or closed, the cover moved — and the camera decides whether the view
 * moves now, later or not at all. Every "later" is kept here, so neither `./place-map.ts` nor
 * `./page-markers.ts` ever has to know what an event leaves owed.
 */

/**
 * The frame stops zooming in here. A display choice, not a data claim: two places on one block
 * would otherwise fit to street level, and the reader loses where the block is.
 */
export const FIT_MAX_ZOOM = 16;

/** Clear space between the outermost dot and whatever covers the map's edge, in CSS pixels. */
const FRAME_GAP = 16;

/**
 * How much of the map, per edge, the page has drawn over — in CSS pixels.
 *
 * The map fills the viewport behind the desktop column and masthead, and behind the mobile sheet;
 * the page measures them (`src/ui/shell.ts` → `mapCoveredInsets`) and the camera frames inside
 * what is left. The page answers `null` instead when too little map shows to frame into — the sheet
 * fully open — and the frame waits for `coverChanged`.
 */
export interface PageMapInsets {
  top: number;
  right: number;
  bottom: number;
  left: number;
}

export const NO_INSETS: PageMapInsets = { top: 0, right: 0, bottom: 0, left: 0 };

/**
 * Which sides other than the top a cover takes from the map — the shape of the layout, not its size.
 *
 * The top is left out because both layouts may cover it (the masthead beside the column, the card a
 * peeking sheet floats), and scrolling the masthead away changes it inside one layout. What tells
 * the desktop column from the mobile sheet is the left edge against the bottom one.
 */
function coveredSides(insets: PageMapInsets): string {
  return [insets.right > 0 ? 'r' : '', insets.bottom > 0 ? 'b' : '', insets.left > 0 ? 'l' : ''].join('');
}

export interface MapCamera {
  /**
   * The drawn set, on every draw. Only a change of membership moves the frame: a relabel — `더 보기`,
   * a rank that moved — keeps the set, so paging through the list never yanks the map out from under
   * the reader. While a place is focused the frame is owed until the detail closes.
   */
  setPlaces(places: PlaceRecord[]): void;
  /** The reader opened a cluster: fits its members, and keeps that view through layout changes. */
  openCluster(members: PlaceRecord[]): void;
  /** `학교로`. `PageMapHandle.recenter` states what it drops and what stays owed. */
  showCampus(): void;
  /** The detail opened on a place, or closed (`null`). See `PageMapHandle.focusPlace`. */
  focus(place: PlaceRecord | null): void;
  /** What covers the map changed. See `PageMapHandle.coverChanged`. */
  coverChanged(): void;
}

export interface MapCameraOptions {
  /** Where the map opens, and what `학교로` returns to. */
  origin: { lat: number; lng: number };
  /** Read at each fit or centring, not once. `null` → too little map shows to frame into. */
  coveredInsets: () => PageMapInsets | null;
  /** The set the map opens with. It is not framed: the map opens on the campus. */
  places: PlaceRecord[];
}

/** Takes over `map`'s view and opens it on the campus. */
export function createMapCamera(
  api: NaverMapsApi,
  map: NaverMap,
  { origin, coveredInsets, places }: MapCameraOptions,
): MapCamera {
  /** The set last drawn. */
  let current = places;
  /** The place the detail is showing; it holds the frame until the detail closes. */
  let focused: PlaceRecord | null = null;
  /**
   * Whether the view follows `focused` through cover changes. `학교로` turns it off without letting
   * go of the place — the detail still shows it — and focusing a place turns it back on.
   */
  let following = false;
  /** Whether the set's frame is still owed — held by a focus, or by no room to frame into. */
  let frameOwed = false;
  /**
   * Whether `학교로` is still owed a centring in the uncovered part: pressed with no room to measure.
   * Separate from `frameOwed` because the two fall due at different moments — the campus at the
   * next measured cover, a held frame when the detail closes.
   */
  let campusOwed = false;
  /** The opening campus view survives a layout switch until a filter or selection replaces it. */
  let openingCampus = true;
  /** The reader opened a cluster. Keep its camera through layout changes until they choose another view. */
  let exploringCluster = false;
  /**
   * The `coveredSides` the view was last laid out inside — by a frame, or by `학교로`. `null` while
   * unknown (no frame yet, or `학교로` with no room to measure); the next measured cover adopts it.
   */
  let framedSides: string | null = null;

  /**
   * Whether the layout switched and the current view should be reframed for the new cover.
   * Read against the cover as it stands, so switching back before the detail closes owes nothing.
   */
  const needsLayoutReframe = (insets: PageMapInsets | null): boolean =>
    !exploringCluster && insets !== null && framedSides !== null && coveredSides(insets) !== framedSides;

  /**
   * Puts `lat`/`lng` in the middle of the uncovered part of the map rather than the middle of the
   * map. `panBy` moves the view by its offset (measured — `./naver-api.ts`), so the offset is the
   * uncovered centre's distance *from* the map centre, negated: half of what each opposite pair of
   * edges leaves unbalanced.
   */
  const centreInView = (lat: number, lng: number, insets: PageMapInsets): void => {
    map.setCenter(new api.LatLng(lat, lng));
    map.panBy(new api.Point((insets.right - insets.left) / 2, (insets.bottom - insets.top) / 2));
  };

  /**
   * Fits `targets` inside what `insets` leaves uncovered — the set's frame and a cluster click alike.
   * Distinct coordinates, not places: two places in one building give bounds with no area, and
   * `fitBounds` over those left the live map where it was, as it did for one place.
   */
  const fitInto = (targets: PlaceRecord[], insets: PageMapInsets): void => {
    if (new Set(targets.map((place) => `${place.lat},${place.lng}`)).size === 1) {
      // A lone place at the zoom a fit stops at, not at whatever region-wide zoom the last fit left.
      const [place] = targets as [PlaceRecord];
      map.setZoom(FIT_MAX_ZOOM);
      centreInView(place.lat, place.lng, insets);
      return;
    }
    // Doubled: the bundle widens the frame by half the margin it is handed (`./naver-api.ts`).
    const margin: FitBoundsOptions = {
      top: 2 * (insets.top + FRAME_GAP),
      right: 2 * (insets.right + FRAME_GAP),
      bottom: 2 * (insets.bottom + FRAME_GAP),
      left: 2 * (insets.left + FRAME_GAP),
      maxZoom: FIT_MAX_ZOOM,
    };
    map.fitBounds(
      targets.map((place) => new api.LatLng(place.lat, place.lng)),
      margin,
    );
  };

  /**
   * Frames the filtered set inside the uncovered part of the map. Every dot, the far ones
   * included: the summary's `N곳` counts all of them, and a frame that left some off-screen would
   * show fewer places than the line above it says.
   */
  const frameSet = (): void => {
    openingCampus = false;
    exploringCluster = false;
    const insets = coveredInsets();
    frameOwed = insets === null;
    // The set is newer than any `학교로` still waiting for room.
    campusOwed = false;
    if (insets === null || current.length === 0) return;
    framedSides = coveredSides(insets);
    fitInto(current, insets);
  };

  /** Centres the focused place, if the page leaves room to; otherwise `coverChanged` will. */
  const centreFocused = (): void => {
    const insets = coveredInsets();
    if (focused && insets) centreInView(focused.lat, focused.lng, insets);
  };

  /** Centres the campus in what the page leaves visible, and lays the view out for that cover. */
  const centreCampus = (insets: PageMapInsets): void => {
    campusOwed = false;
    framedSides = coveredSides(insets);
    centreInView(origin.lat, origin.lng, insets);
  };

  const openingInsets = coveredInsets();
  if (openingInsets) centreCampus(openingInsets);
  else campusOwed = true;

  return {
    setPlaces: (next) => {
      const before = new Set(current.map(({ id }) => id));
      const after = new Set(next.map(({ id }) => id));
      const reframe = after.size !== before.size || [...after].some((id) => !before.has(id));
      current = next;
      if (!reframe) return;
      // A focused place holds the frame; the change is owed, and paid when the detail closes.
      if (focused === null) frameSet();
      else frameOwed = true;
    },
    openCluster: (members) => {
      // The reader moved the view, as with `학교로`: nothing owed from before may pull it back,
      // and a held focus stops being followed. The place itself still holds the frame.
      exploringCluster = true;
      following = false;
      frameOwed = false;
      campusOwed = false;
      const insets = coveredInsets();
      framedSides = insets === null ? null : coveredSides(insets);
      fitInto(members, insets ?? NO_INSETS);
    },
    showCampus: () => {
      // `focused` stays: the detail still shows the place, so it still holds the frame. Only the
      // view lets go, and a later snap must not pull it back to the place the reader left.
      following = false;
      exploringCluster = false;
      // A frame owed so far is dropped — the reader asked for the campus. A filter change after the
      // press is a newer request, and is owed again until the detail closes.
      frameOwed = false;
      const insets = coveredInsets();
      // The campus is now what the view is laid out for: a layout switch made while a place was
      // focused must not read, at the next snap, as one still owed.
      if (insets) {
        centreCampus(insets);
        return;
      }
      // No room to measure: centre on the whole map now, and again above the sheet when it
      // comes down.
      campusOwed = true;
      framedSides = null;
      centreInView(origin.lat, origin.lng, NO_INSETS);
    },
    focus: (place) => {
      focused = place;
      following = place !== null;
      if (place) {
        openingCampus = false;
        exploringCluster = false;
        campusOwed = false;
        centreFocused();
      } else if (frameOwed || (!campusOwed && needsLayoutReframe(coveredInsets()))) {
        frameSet();
      }
    },
    coverChanged: () => {
      const insets = coveredInsets();
      // An explored cluster accepts the new cover without moving the camera or owing a reframe.
      if (insets && (framedSides === null || exploringCluster)) framedSides = coveredSides(insets);
      if (focused && following) centreFocused();
      // Pay an owed `학교로` press as soon as room appears. On a layout switch, re-centre the
      // opening campus view or the campus shown beneath a detail that still holds the frame.
      else if (campusOwed || ((focused || openingCampus) && needsLayoutReframe(insets))) {
        if (insets) centreCampus(insets);
      } else if (!focused && (frameOwed || needsLayoutReframe(insets))) {
        frameSet();
      }
    },
  };
}
