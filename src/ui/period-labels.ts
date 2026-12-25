import type { Period } from '../data/types';

/**
 * The names of the windows a list or the detail dialog can be measured over, in one place.
 *
 * Two views speak the same names — the period selector and the heading over the list it drives
 * (`src/ui/place-list.ts`), and the detail dialog's "…기준" line — so the strings live in a module
 * of their own rather than in either of them, and the banned-phrase test still has a single place
 * to assert over.
 */

export const PERIOD_LABELS: Record<Period, string> = {
  '1m': '최근 1개월',
  '3m': '최근 3개월',
  '6m': '최근 6개월',
  '1y': '최근 1년',
};

