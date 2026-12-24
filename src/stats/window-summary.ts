import { PLACE_KINDS, type Period, type PlaceKind, type PlaceRecord, type PlacesDataset } from '../data/types';
import { resolvePeriodWindow } from './period';
import { computePlaceStats } from './place-stats';

/**
 * Whole-window counts for the summary line and the 업종 chips. Pure — no DOM.
 *
 * A place counts when it has at least one in-window visit, the same predicate the ranked list
 * filters on (`./top-places.ts` → `rankWindow`), so the summary's N곳 and the list's own counter
 * can never name two different numbers for one window. Visits are transactions, as everywhere else
 * (`./place-stats.ts`).
 */
export interface WindowSummary {
  placeCount: number;
  visitCount: number;
}

/** Every kind is present, even at zero. `all` is the 전체 chip and equals the sum of `byKind`. */
export interface KindCounts {
  all: number;
  byKind: Record<PlaceKind, number>;
}

/**
 * Count each visited place before applying the kind filter. Each chip shows what selecting
 * it would yield. Only the summary and the map follow the current selection, in dataset order.
 */
export function computeWindowOverview(
  dataset: PlacesDataset,
  period: Period,
  kind: PlaceKind | null,
): { summary: WindowSummary; kindCounts: KindCounts; places: PlaceRecord[] } {
  const periodWindow = resolvePeriodWindow(period, dataset.updatedAt);
  const byKind = Object.fromEntries(PLACE_KINDS.map((key) => [key, 0])) as Record<
    PlaceKind,
    number
  >;
  const places: PlaceRecord[] = [];
  let all = 0;
  let visitCount = 0;
  for (const place of dataset.places) {
    const visits = computePlaceStats(place, periodWindow).visitCount;
    if (visits === 0) continue;
    byKind[place.kind] += 1;
    all += 1;
    if (kind !== null && place.kind !== kind) continue;
    places.push(place);
    visitCount += visits;
  }
  return {
    summary: { placeCount: places.length, visitCount },
    kindCounts: { all, byKind },
    places,
  };
}
