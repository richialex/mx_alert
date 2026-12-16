import {
  IChartApi,
  ISeriesPrimitive,
  ISeriesPrimitivePaneRenderer,
  ISeriesPrimitivePaneView,
  SeriesAttachedParameter,
  SeriesPrimitivePaneViewZOrder,
  Time,
} from 'lightweight-charts';
import { FundingItem, OhlcPoint, ThemeMode } from '../types';

interface DayBreakItem {
  x: number;
  label: string;
}

interface FundingBarItem {
  x: number;
  rubPerLot: number;
  heightRatio: number;
}

const MSK_OFFSET_SEC = 10800;
const RU_MONTHS_SHORT = ['янв', 'фев', 'мар', 'апр', 'май', 'июн', 'июл', 'авг', 'сен', 'окт', 'ноя', 'дек'];

function formatMskDayLabel(ts: number): string {
  const d = new Date((ts + MSK_OFFSET_SEC) * 1000);
  const dd = d.getUTCDate();
  const mm = RU_MONTHS_SHORT[d.getUTCMonth()];
  return `${dd < 10 ? `0${dd}` : dd} ${mm}`;
}

function findNearestCandleTime(candles: OhlcPoint[], targetTs: number, maxDiffSec: number): number | null {
  if (candles.length === 0) return null;
  let lo = 0;
  let hi = candles.length - 1;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (candles[mid].time < targetTs) lo = mid + 1;
    else hi = mid;
  }
  let best = candles[lo].time;
  let bestDiff = Math.abs(best - targetTs);
  if (lo > 0) {
    const prev = candles[lo - 1].time;
    const prevDiff = Math.abs(prev - targetTs);
    if (prevDiff < bestDiff) {
      best = prev;
      bestDiff = prevDiff;
    }
  }
  return bestDiff <= maxDiffSec ? best : null;
}

class SessionBreaksRenderer implements ISeriesPrimitivePaneRenderer {
  private _breaks: DayBreakItem[] = [];
  private _bars: FundingBarItem[] = [];
  private _barWidth = 6;
  private _theme: ThemeMode = 'dark';

  setData(breaks: DayBreakItem[], bars: FundingBarItem[], barWidth: number, theme: ThemeMode) {
    this._breaks = breaks;
    this._bars = bars;
    this._barWidth = barWidth;
    this._theme = theme;
  }

  draw(target: Parameters<ISeriesPrimitivePaneRenderer['draw']>[0]) {
    target.useBitmapCoordinateSpace((scope) => {
      const ctx = scope.context;
      const hR = scope.horizontalPixelRatio;
      const vR = scope.verticalPixelRatio;
      const height = scope.bitmapSize.height;
      const isLight = this._theme === 'light';

      ctx.save();

      if (this._breaks.length > 0) {
        ctx.strokeStyle = isLight ? 'rgba(100, 116, 139, 0.30)' : 'rgba(148, 163, 184, 0.22)';
        ctx.lineWidth = Math.max(1, hR);
        ctx.setLineDash([4 * hR, 4 * hR]);
        ctx.font = `500 ${Math.round(10 * vR)}px Inter, -apple-system, sans-serif`;
        ctx.fillStyle = isLight ? 'rgba(71, 85, 105, 0.72)' : 'rgba(148, 163, 184, 0.65)';
        ctx.textAlign = 'left';

        for (const br of this._breaks) {
          const x = Math.round(br.x * hR);
          ctx.beginPath();
          ctx.moveTo(x, 0);
          ctx.lineTo(x, height);
          ctx.stroke();
          ctx.fillText(br.label, x + 4 * hR, 13 * vR);
        }
        ctx.setLineDash([]);
      }

      if (this._bars.length > 0) {
        const bw = Math.max(4 * hR, Math.round(this._barWidth * hR));
        const minH = 12 * vR;
        const maxH = 38 * vR;
        ctx.font = `600 ${Math.round(9 * vR)}px Inter, -apple-system, sans-serif`;
        ctx.textAlign = 'center';

        for (const b of this._bars) {
          const cx = Math.round(b.x * hR);
          const bh = Math.round(minH + b.heightRatio * (maxH - minH));
          const topY = height - bh;
          const isPos = b.rubPerLot > 0;
          const isNeg = b.rubPerLot < 0;
          ctx.fillStyle = isPos
            ? 'rgba(34, 197, 94, 0.85)'
            : isNeg
            ? 'rgba(239, 68, 68, 0.85)'
            : 'rgba(148, 163, 184, 0.55)';
          ctx.fillRect(cx - bw / 2, topY, bw, bh);

          if (this._barWidth >= 5) {
            const sign = b.rubPerLot > 0 ? '+' : '';
            const label = `${sign}${b.rubPerLot.toFixed(2)}`;
            ctx.fillStyle = isPos
              ? isLight
                ? '#15803d'
                : '#4ade80'
              : isNeg
              ? isLight
                ? '#b91c1c'
                : '#f87171'
              : isLight
              ? '#475569'
              : '#94a3b8';
            ctx.fillText(label, cx, Math.max(10 * vR, topY - 3 * vR));
          }
        }
      }

      ctx.restore();
    });
  }
}

class SessionBreaksPaneView implements ISeriesPrimitivePaneView {
  private _source: SessionBreaksPrimitive;
  private _renderer = new SessionBreaksRenderer();

  constructor(source: SessionBreaksPrimitive) {
    this._source = source;
  }

  zOrder(): SeriesPrimitivePaneViewZOrder {
    return 'bottom';
  }

  update() {
    const res = this._source.computeRenderData();
    this._renderer.setData(res.breaks, res.bars, res.barWidth, this._source.theme);
  }

  renderer(): ISeriesPrimitivePaneRenderer {
    return this._renderer;
  }
}

export class SessionBreaksPrimitive implements ISeriesPrimitive<Time> {
  private _chart: IChartApi | null = null;
  private _requestUpdate?: () => void;
  private _paneView = new SessionBreaksPaneView(this);
  private _dayStartCandles: Array<{ time: number; label: string }> = [];
  private _fundingPoints: Array<{ time: number; rubPerLot: number; heightRatio: number }> = [];
  public theme: ThemeMode = 'dark';

  attached(param: SeriesAttachedParameter<Time>) {
    this._chart = param.chart;
    this._requestUpdate = param.requestUpdate;
  }

  detached() {
    this._chart = null;
    this._requestUpdate = undefined;
  }

  setTheme(theme: ThemeMode) {
    this.theme = theme;
    this._requestUpdate?.();
  }

  setContext(candles: OhlcPoint[], baseTfSec: number, fundingItems: FundingItem[]) {
    const dayStarts: Array<{ time: number; label: string }> = [];
    if (baseTfSec < 86400 && candles.length > 0) {
      let prevDay = Math.floor((candles[0].time + MSK_OFFSET_SEC) / 86400);
      for (let i = 1; i < candles.length; i++) {
        const dayIdx = Math.floor((candles[i].time + MSK_OFFSET_SEC) / 86400);
        if (dayIdx !== prevDay) {
          dayStarts.push({ time: candles[i].time, label: formatMskDayLabel(candles[i].time) });
          prevDay = dayIdx;
        }
      }
    }
    this._dayStartCandles = dayStarts;

    const byTime = new Map<number, number>();
    const maxDiff = Math.max(baseTfSec, 3600);
    for (const item of fundingItems) {
      for (const ev of item.events ?? []) {
        const matched = findNearestCandleTime(candles, ev.time, maxDiff);
        if (matched !== null && !byTime.has(matched)) {
          byTime.set(matched, ev.rubPerLot);
        }
      }
    }
    let maxAbs = 0;
    for (const val of byTime.values()) {
      maxAbs = Math.max(maxAbs, Math.abs(val));
    }
    const pts: Array<{ time: number; rubPerLot: number; heightRatio: number }> = [];
    for (const [t, val] of byTime.entries()) {
      pts.push({
        time: t,
        rubPerLot: val,
        heightRatio: maxAbs > 0 ? Math.min(1, Math.abs(val) / maxAbs) : 0.35,
      });
    }
    this._fundingPoints = pts;
    this._requestUpdate?.();
  }

  updateAllViews() {
    this._paneView.update();
  }

  paneViews(): readonly ISeriesPrimitivePaneView[] {
    return [this._paneView];
  }

  computeRenderData(): { breaks: DayBreakItem[]; bars: FundingBarItem[]; barWidth: number } {
    if (!this._chart) return { breaks: [], bars: [], barWidth: 6 };
    const ts = this._chart.timeScale();
    const spacing = ts.options().barSpacing || 6;
    const barWidth = Math.max(4, Math.min(14, spacing * 0.68));
    const visRange = ts.getVisibleRange();
    const fromTime = visRange && typeof visRange.from === 'number' ? visRange.from : null;
    const toTime = visRange && typeof visRange.to === 'number' ? visRange.to : null;

    const breaks: DayBreakItem[] = [];
    for (const d of this._dayStartCandles) {
      if (fromTime !== null && toTime !== null && (d.time < fromTime || d.time > toTime)) {
        continue;
      }
      const x = ts.timeToCoordinate(d.time as Time);
      if (x !== null) breaks.push({ x, label: d.label });
    }

    const bars: FundingBarItem[] = [];
    for (const p of this._fundingPoints) {
      if (fromTime !== null && toTime !== null && (p.time < fromTime || p.time > toTime)) {
        continue;
      }
      const x = ts.timeToCoordinate(p.time as Time);
      if (x !== null) {
        bars.push({ x, rubPerLot: p.rubPerLot, heightRatio: p.heightRatio });
      }
    }
    return { breaks, bars, barWidth };
  }
}
