import type { PlaceRecord } from '../data/types';
import { FIT_MAX_ZOOM } from './camera';
import { clusterPoints } from './cluster';
import type { HtmlIcon, NaverMap, NaverMarker, NaverMapsApi } from './naver-api';

/**
 * Everything drawn on the page map: a numbered pin per row on screen, a neutral dot for every other
 * filtered place, and one `N곳` marker for each group of dots that would stack.
 *
 * The page map tells this module what happened — the set changed, a row was lit, the detail opened or
 * closed, the zoom moved — and it keeps every marker's icon, stacking order and visibility in step.
 * It moves no camera and knows nothing of the mount: `./place-map.ts` decides whether the map is
 * still live, both before it calls in and before it acts on what comes back.
 */

/**
 * What the marker says, and all it says: the place's own name.
 *
 * The page map is the one place on the page where colour is not allowed to carry a claim
 * (`docs/design/map-first-layout.md` → Implementation Decision 1), so nothing but the name goes into
 * a marker's title. On a pin the number is printed in the icon body rather than in the title: Naver
 * shows a `title` as a tooltip, and a tooltip that said `7` would be the rank with the place's name
 * gone.
 */
export function dotLabel(place: PlaceRecord): string {
  return place.name;
}

/**
 * Small enough to read as a dot rather than a pin, which is the point: a place with no row on screen
 * has no rank to print, so the marker that stands in for it must say nothing at all.
 */
const DOT_SIZE = 12;

/** A shade wider than the dot, because a pin carries a number and the number needs room. */
const PIN_SIZE = 26;

/**
 * Stacking order among the page markers: a dot under every cluster, a cluster under every pin — a
 * rank is never buried under a count — and the lit pin over the rest. At the
 * vendor's one default level a dense cluster draws in creation order, and dots built after a pin
 * covered its number (observed at 1440px around 오송, 2026-10-03). Only the order is a decision;
 * the values are arbitrary steps.
 */
const DOT_Z_INDEX = 1;
const CLUSTER_Z_INDEX = 2;
const PIN_Z_INDEX = 3;
const ACTIVE_PIN_Z_INDEX = 4;

/**
 * A cluster's whole text: how many places it stands for. `곳`, not a bare number, because a pin
 * prints a bare number and that number is a rank — a cluster reading `7` would read as seventh.
 */
export function clusterLabel(count: number): string {
  return `${count}곳`;
}

/** The cluster's body. Exported for the same reason as `pinLabelMarkup`. */
export function clusterMarkup(count: number): string {
  return `<span class="page-map-cluster">${clusterLabel(count)}</span>`;
}

/**
 * One box for every cluster, wide enough for `525곳`. A cluster that grew with its count would be the
 * density scale Implementation Decision 1 rules out.
 *
 * The box is also what `clusterPoints` groups by, so two clusters cannot stand on each other's
 * label: a 24px radius let `11곳` cover `25곳` on the real map, and a 40px radius around a mean
 * still overlapped four pairs (2026-10-05).
 */
const CLUSTER_WIDTH = 40;
const CLUSTER_HEIGHT = 24;

/**
 * The pin's body: the rank string the row printed, and nothing else.
 *
 * `active` is a class rather than a different icon so the two shapes stay one rule in the
 * stylesheet — the same discipline the 거리 밴드 palette is held to (`docs/conventions.md` →
 * Accessibility): this module decides *which* pin is lit, the stylesheet decides what lit looks like.
 *
 * Exported so a test can assert the pin's markup without restating it, which is what keeps a test
 * from passing on a pin that prints a plausible wrong number.
 */
export function pinLabelMarkup(label: string, active: boolean): string {
  return `<span class="page-map-pin${active ? ' is-active' : ''}">${escapeHtml(label)}</span>`;
}

/**
 * The label is the UI's value, and the pin body is injected as HTML into the map's own overlay
 * layer. Today the label is a rank — `String(entry.rank)` — and the reader cannot type it, but the
 * escaping is here so that changing where the label comes from cannot turn into an injection.
 */
function escapeHtml(text: string): string {
  return text.replace(
    /[&<>"']/g,
    (character) =>
      ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[character] ??
      character,
  );
}

/**
 * What the UI hands the map for one place: the record, and the rank string its row printed.
 *
 * A separate `label` rather than a `PlaceRecord` with a rank on it, because the rank is not the
 * place's: it is the place's position in *one window under one filter*, computed by
 * `src/stats/top-places.ts` and owned by the list. This module never ranks anything — Decision 2 —
 * so a place with no row on screen arrives with no label and is drawn as the dot it has always been.
 */
export interface PageMapPlace {
  place: PlaceRecord;
  /** The rank string the row printed, verbatim. Absent for a place the list is not showing. */
  label?: string;
}

/**
 * One drawn marker, and the two things about it that change while it stands.
 *
 * `label` is `null` rather than `''` so "no row on screen" and "a row that printed nothing" cannot be
 * confused; a rank is never the empty string, and an empty pin would be a pin asserting nothing.
 */
interface PlacedMarker {
  marker: NaverMarker;
  place: PlaceRecord;
  label: string | null;
  active: boolean;
  /** `false` while a cluster stands in for this dot. */
  shown: boolean;
}

function dotIcon(api: NaverMapsApi): HtmlIcon {
  return {
    content: '<span class="page-map-dot"></span>',
    size: new api.Size(DOT_SIZE, DOT_SIZE),
    anchor: new api.Point(DOT_SIZE / 2, DOT_SIZE / 2),
  };
}

function clusterIcon(api: NaverMapsApi, count: number): HtmlIcon {
  return {
    content: clusterMarkup(count),
    size: new api.Size(CLUSTER_WIDTH, CLUSTER_HEIGHT),
    anchor: new api.Point(CLUSTER_WIDTH / 2, CLUSTER_HEIGHT / 2),
  };
}

function pinIcon(api: NaverMapsApi, label: string, active: boolean): HtmlIcon {
  return {
    content: pinLabelMarkup(label, active),
    size: new api.Size(PIN_SIZE, PIN_SIZE),
    anchor: new api.Point(PIN_SIZE / 2, PIN_SIZE / 2),
  };
}

export interface PageMarkers {
  /** Replaces the drawn set. `PageMapHandle.setPlaces` states what a surviving marker keeps. */
  setPlaces(places: PageMapPlace[]): void;
  /** Lights the pin for `placeId` and no other. See `PageMapHandle.highlight`. */
  highlight(placeId: string | null): void;
  /** The place the detail shows, or `null`: it joins no cluster and stands with the pins. */
  focus(place: PlaceRecord | null): void;
  /** The map's zoom moved, so the dots that would stack are not the same ones. */
  zoomChanged(): void;
  /** Takes every marker off the map. */
  clear(): void;
}

export interface PageMarkersOptions {
  /** A pin or a dot was clicked. */
  onSelect: (placeId: string) => void;
  /** The reader touched a pin, or left it (`null`). Never a dot: it has no row to light. */
  onPinHover: (placeId: string | null) => void;
  /** A cluster was clicked: the places it stood for, in id order. */
  onOpenCluster: (members: PlaceRecord[]) => void;
}

function detachOnRelease(marker: NaverMarker): void {
  try {
    marker.setMap(null);
  } catch {
    // A failed map can reject SDK calls. Continue releasing the other markers and the map.
  }
}

/** Draws on `map`. Nothing stands until the first `setPlaces`. */
export function createPageMarkers(
  api: NaverMapsApi,
  map: NaverMap,
  { onSelect, onPinHover, onOpenCluster }: PageMarkersOptions,
): PageMarkers {
  const markers = new Map<string, PlacedMarker>();
  /** Cluster markers standing now, keyed by their member ids — an unchanged group keeps its marker. */
  const clusterMarkers = new Map<string, NaverMarker>();
  /** The place the detail is showing: its dot joins no cluster and stands with the pins. */
  let focused: PlaceRecord | null = null;
  let results: PageMapPlace[] = [];

  /**
   * Regroups the dots for the current zoom: hides each dot a cluster now stands in for, brings back
   * each one it no longer does, and keeps a cluster whose members did not change as the marker it
   * was. Pins and the focused place are left out — a rank is never hidden behind a count, and the
   * place the detail shows must stay where the reader can see it. Pins also keep clusters off
   * their own spot: they stack above a cluster, so one standing there would lose its count.
   */
  const recluster = (): void => {
    const dots = [...markers]
      .filter(([id, entry]) => entry.label === null && id !== focused?.id)
      .map(([id, { place }]) => ({ id, lat: place.lat, lng: place.lng }));
    // Every pin, shown or not: a pin never hides, so each one is standing on the map.
    const obstacles = [...markers.values()]
      .filter((entry) => entry.label !== null)
      .map(({ place }) => ({ lat: place.lat, lng: place.lng, width: PIN_SIZE, height: PIN_SIZE }));
    const { clusters } = clusterPoints(dots, map.getZoom(), {
      width: CLUSTER_WIDTH,
      height: CLUSTER_HEIGHT,
      stopZoom: FIT_MAX_ZOOM,
      obstacles,
    });
    const hidden = new Set(clusters.flatMap(({ ids }) => ids));
    for (const [id, entry] of markers) {
      const shown = !hidden.has(id);
      if (entry.shown === shown) continue;
      entry.shown = shown;
      entry.marker.setMap(shown ? map : null);
    }
    const standing = new Set<string>();
    for (const cluster of clusters) {
      // The seed is in the key: a pin can move the seed while the members stay, and a marker kept
      // by members alone would stay on the old spot, under that pin.
      const key = [`${cluster.lat},${cluster.lng}`, ...cluster.ids].join('\n');
      standing.add(key);
      if (clusterMarkers.has(key)) continue;
      const marker = new api.Marker({
        position: new api.LatLng(cluster.lat, cluster.lng),
        map,
        title: clusterLabel(cluster.ids.length),
        icon: clusterIcon(api, cluster.ids.length),
        zIndex: CLUSTER_Z_INDEX,
      });
      clusterMarkers.set(key, marker);
      api.Event.addListener(marker, 'click', () => {
        if (clusterMarkers.get(key) !== marker) return;
        const members = cluster.ids.flatMap((id) => {
          const entry = markers.get(id);
          return entry ? [entry.place] : [];
        });
        if (members.length === 0) return;
        onOpenCluster(members);
      });
    }
    for (const [key, marker] of clusterMarkers) {
      if (standing.has(key)) continue;
      marker.setMap(null);
      clusterMarkers.delete(key);
    }
  };

  /**
   * The icon a placed marker wears right now.
   *
   * Only the label and the lit state can vary: both come from the list, and neither is derived
   * here, so two places with different visit counts cannot end up with different icons beyond the
   * number each one prints.
   */
  const iconFor = (entry: PlacedMarker): HtmlIcon =>
    entry.label === null ? dotIcon(api) : pinIcon(api, entry.label, entry.active);

  /**
   * Follows the icon: every path that swaps one swaps the other through `restyle`. The focused
   * place's dot stands with the pins, over the clusters: it is left out of every cluster, but a
   * cluster of its neighbours can still stand on its coordinate.
   */
  const zIndexFor = (entry: PlacedMarker): number =>
    entry.label !== null
      ? entry.active
        ? ACTIVE_PIN_Z_INDEX
        : PIN_Z_INDEX
      : entry.place.id === focused?.id
        ? PIN_Z_INDEX
        : DOT_Z_INDEX;

  const restyle = (entry: PlacedMarker): void => {
    entry.marker.setIcon(iconFor(entry));
    entry.marker.setZIndex(zIndexFor(entry));
  };

  /**
   * The listeners every page marker gets, attached once at creation and guarded on the
   * marker's *current* state rather than removed later.
   *
   * Two things make the guard load-bearing, and the first is why the registration is unconditional.
   * A marker is built the moment its place passes the filters and may sit there as a dot for many
   * pages before a `더 보기` brings in its row, so attaching only to new pins left every paged-in
   * pin mute. And a pin demoted back to a dot by a window change keeps its listeners — a stale
   * `mouseout` firing `onPinHover(null)` would clear the highlight of whichever row the reader had
   * actually moved onto. The vendor surface has no per-marker listener removal this module needs
   * (`naver.maps.Event.clearInstanceListeners` exists and is deliberately not in `./naver-api.ts`:
   * a marker carries only this view's listeners, and the guard reaches the same behaviour without a new
   * claim about the API).
   */
  const listenToMarker = (entry: PlacedMarker, placeId: string): void => {
    api.Event.addListener(entry.marker, 'click', () => {
      if (markers.get(placeId) === entry) onSelect(placeId);
    });
    api.Event.addListener(entry.marker, 'mouseover', () => {
      if (entry.label !== null) onPinHover(placeId);
    });
    api.Event.addListener(entry.marker, 'mouseout', () => {
      if (entry.label !== null) onPinHover(null);
    });
  };

  const syncMarkers = (): void => {
    // Only the drawing includes an excluded selection. Reuse its marker when it gains a rank.
    const wanted = new Set(results.map(({ place }) => place.id));
    let next = results;
    if (focused && !wanted.has(focused.id)) {
      wanted.add(focused.id);
      next = [...results, { place: focused }];
    }
    for (const [id, entry] of markers) {
      if (wanted.has(id)) continue;
      // `marker.setMap(null)` is the documented removal (see `./naver-api.ts`).
      entry.marker.setMap(null);
      markers.delete(id);
    }
    for (const { place, label } of next) {
      // `null`, not `''`: "no row on screen" and "a row that printed nothing" are different
      // states, and an empty pin would be a pin asserting nothing.
      const nextLabel = label ?? null;
      const existing = markers.get(place.id);
      if (existing) {
        // The same place under a new label — the reader switched window and its rank moved, or a
        // `더 보기` brought its row in. The marker is kept, so the pin the reader was reading does
        // not blink out and back.
        if (nextLabel === existing.label) continue;
        existing.label = nextLabel;
        // Demotion clears the light. `highlight` skips unlabelled markers, so a marker demoted
        // while lit would keep the flag for good and `더 보기` would bring its row back as a pin
        // lit for a row the reader is not on.
        if (nextLabel === null) existing.active = false;
        restyle(existing);
        continue;
      }

      const marker = new api.Marker({
        position: new api.LatLng(place.lat, place.lng),
        map,
        title: dotLabel(place),
        icon: nextLabel === null ? dotIcon(api) : pinIcon(api, nextLabel, false),
        zIndex: nextLabel === null ? DOT_Z_INDEX : PIN_Z_INDEX,
      });
      const placed: PlacedMarker = { marker, place, label: nextLabel, active: false, shown: true };
      markers.set(place.id, placed);
      listenToMarker(placed, place.id);
    }
    recluster();
  };

  const highlight = (placeId: string | null): void => {
    for (const [id, entry] of markers) {
      // A dot has nothing to light: the highlight answers "the row you are on", and a place with
      // no row is not on one.
      if (entry.label === null) continue;
      const shouldBeActive = id === placeId;
      if (entry.active === shouldBeActive) continue;
      entry.active = shouldBeActive;
      restyle(entry);
    }
  };

  return {
    setPlaces: (places) => {
      results = places;
      syncMarkers();
    },
    highlight,
    focus: (place) => {
      const previous = focused;
      focused = place;
      syncMarkers();
      for (const selection of new Set([previous, focused])) {
        const entry = selection && markers.get(selection.id);
        if (entry) restyle(entry);
      }
    },
    zoomChanged: recluster,
    clear: () => {
      results = [];
      focused = null;
      for (const entry of markers.values()) detachOnRelease(entry.marker);
      markers.clear();
      for (const marker of clusterMarkers.values()) detachOnRelease(marker);
      clusterMarkers.clear();
    },
  };
}
