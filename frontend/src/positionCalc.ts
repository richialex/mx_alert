export interface PositionCalcResult {
  lots1: number;
  lots2: number;
  cost1: number;
  cost2: number;
  diffRub: number;
  diffPct: number;
  withinOnePct: boolean;
}

export interface MinBalancedPosition extends PositionCalcResult {
  foundUnderOnePct: boolean;
}

/**
 * Compute balanced second-leg lot count and cash imbalance matching `Расчет позиции арбитража.xlsx`.
 */
export function calcPositionForLots1(
  lotValue1: number,
  lotValue2: number,
  lots1: number,
): PositionCalcResult | null {
  if (!(lotValue1 > 0 && lotValue2 > 0 && Number.isFinite(lots1) && lots1 >= 1)) {
    return null;
  }
  const l1 = Math.max(1, Math.round(lots1));
  const l2 = Math.max(1, Math.round((l1 * lotValue1) / lotValue2));
  const cost1 = l1 * lotValue1;
  const cost2 = l2 * lotValue2;
  const diffRub = cost2 - cost1;
  const diffPct = (diffRub / cost1) * 100;
  const withinOnePct = Math.abs(diffPct) <= 1.000001;
  return {
    lots1: l1,
    lots2: l2,
    cost1,
    cost2,
    diffRub,
    diffPct,
    withinOnePct,
  };
}

/**
 * Find the smallest lot size for leg 1 where money imbalance between legs is <= 1%.
 * Falls back to the closest balance within `maxSearchLots` if <= 1% is not reached.
 */
export function findMinBalancedPosition(
  lotValue1: number,
  lotValue2: number,
  maxSearchLots = 500,
): MinBalancedPosition | null {
  if (!(lotValue1 > 0 && lotValue2 > 0)) return null;
  let best: PositionCalcResult | null = null;
  for (let l1 = 1; l1 <= maxSearchLots; l1++) {
    const res = calcPositionForLots1(lotValue1, lotValue2, l1);
    if (!res) continue;
    if (res.withinOnePct) {
      return { ...res, foundUnderOnePct: true };
    }
    if (!best || Math.abs(res.diffPct) < Math.abs(best.diffPct)) {
      best = res;
    }
  }
  return best ? { ...best, foundUnderOnePct: false } : null;
}

const FMT_RU_INT = new Intl.NumberFormat('ru-RU', {
  minimumFractionDigits: 0,
  maximumFractionDigits: 0,
});
const FMT_RU_2 = new Intl.NumberFormat('ru-RU', {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});
const FMT_RU_1_2 = new Intl.NumberFormat('ru-RU', {
  minimumFractionDigits: 1,
  maximumFractionDigits: 2,
});

export function formatRub(val: number): string {
  const abs = Math.abs(val);
  const formatted = (abs >= 100 ? FMT_RU_INT : FMT_RU_2).format(abs);
  return `${val < 0 ? '-' : ''}${formatted} ₽`;
}

export function formatSignedRub(val: number): string {
  const abs = Math.abs(val);
  const formatted = (abs >= 100 ? FMT_RU_INT : FMT_RU_1_2).format(abs);
  const sign = val > 0 ? '+' : val < 0 ? '-' : '';
  return `${sign}${formatted} ₽`;
}

export function formatSignedPct(val: number): string {
  const sign = val > 0 ? '+' : val < 0 ? '-' : '';
  return `${sign}${Math.abs(val).toFixed(2)}%`;
}

export function formatSignedRubExact(val: number): string {
  const clean = Math.abs(val) < 1e-6 ? 0 : val;
  const abs = Math.abs(clean);
  const formatted = (abs >= 1000 ? FMT_RU_1_2 : FMT_RU_2).format(abs);
  const sign = clean > 0 ? '+' : clean < 0 ? '−' : '';
  return `${sign}${formatted} ₽`;
}
