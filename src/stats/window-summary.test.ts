import { describe, expect, it } from 'vitest';
import { SAMPLE_DATASET } from '../data/fixtures/sample-dataset';
import { PLACE_KINDS } from '../data/types';
import { filterByKind } from './search';
import { computeTopPlaces } from './top-places';
import { computeWindowOverview } from './window-summary';

/*
 * Every expected value is counted by hand from the fixture's comment block. 1m runs after
 * 2026-07-01 through 2026-08-01: 000001 has 2 visits, 000002 1, 000003 none, 000004 2, 000005 2,
 * and 000006 2 (its 07-01 visit sits on the excluded start day).
 */
describe('computeWindowOverview', () => {
  it('counts places with an in-window visit and the visits themselves', () => {
    expect(computeWindowOverview(SAMPLE_DATASET, '1m', null).summary).toEqual({
      placeCount: 5,
      visitCount: 9,
    });
    // 6m adds 000001's 05-12 and 000006's 07-01; 000003 is still empty.
    expect(computeWindowOverview(SAMPLE_DATASET, '6m', null).summary).toEqual({
      placeCount: 5,
      visitCount: 11,
    });
    // 1y reaches 000003's two visits; 000006's 2025-08-01 is the excluded start day.
    expect(computeWindowOverview(SAMPLE_DATASET, '1y', null).summary).toEqual({
      placeCount: 6,
      visitCount: 14,
    });
  });

  it('counts only what the 업종 filter left', () => {
    expect(computeWindowOverview(SAMPLE_DATASET, '1m', 'cafe').summary).toEqual({
      placeCount: 1,
      visitCount: 1,
    });
    expect(computeWindowOverview(SAMPLE_DATASET, '1y', 'lunchbox').summary).toEqual({
      placeCount: 0,
      visitCount: 0,
    });
  });

  it('keeps visited places in dataset order and chip counts independent of the selection', () => {
    for (const period of ['1m', '3m', '6m', '1y'] as const) {
      const unfiltered = computeWindowOverview(SAMPLE_DATASET, period, null);
      expect(unfiltered.kindCounts.all).toBe(unfiltered.summary.placeCount);
      for (const kind of [null, ...PLACE_KINDS]) {
        const overview = computeWindowOverview(SAMPLE_DATASET, period, kind);
        const filtered = filterByKind(SAMPLE_DATASET, kind);
        const ranked = computeTopPlaces(filtered, period).entries;
        const ids = new Set(ranked.map(({ place }) => place.id));
        expect(overview.places).toEqual(filtered.places.filter((place) => ids.has(place.id)));
        expect(overview.summary.placeCount).toBe(ranked.length);
        expect(overview.summary.visitCount).toBe(
          ranked.reduce((total, entry) => total + entry.stats.visitCount, 0),
        );
        expect(overview.kindCounts).toEqual(unfiltered.kindCounts);
      }
    }
  });
});

describe('window kind counts', () => {
  it('counts in-window places per kind, zero included', () => {
    expect(computeWindowOverview(SAMPLE_DATASET, '1m', null).kindCounts.byKind).toEqual({
      restaurant: 4,
      cafe: 1,
      lunchbox: 0,
      other: 0,
    });
    expect(computeWindowOverview(SAMPLE_DATASET, '1y', null).kindCounts.byKind).toEqual({
      restaurant: 4,
      cafe: 1,
      lunchbox: 0,
      other: 1,
    });
  });

  it('sums to the unfiltered summary, so the 전체 chip and the kinds never disagree', () => {
    const { summary, kindCounts } = computeWindowOverview(SAMPLE_DATASET, '6m', null);
    const total = Object.values(kindCounts.byKind).reduce((sum, count) => sum + count, 0);
    expect(total).toBe(summary.placeCount);
  });
});
