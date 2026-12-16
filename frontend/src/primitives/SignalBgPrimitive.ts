import {
  IChartApi,
  ISeriesPrimitive,
  ISeriesPrimitivePaneRenderer,
  ISeriesPrimitivePaneView,
  SeriesAttachedParameter,
  SeriesPrimitivePaneViewZOrder,
  Time,
} from 'lightweight-charts';
import { BgSignal, SpreadConfig } from '../types';

interface BgBand {
  x: number;
  width: number;
  color: string;
}

function hexToRgba(hex: string, alpha: number): string {
  const clean = hex.replace('#', '').trim();
  if (clean.length === 6) {
    const r = parseInt(clean.slice(0, 2), 16);
    const g = parseInt(clean.slice(2, 4), 16);
    const b = parseInt(clean.slice(4, 6), 16);
    return `rgba(${r}, ${g}, ${b}, ${Math.max(0, Math.min(1, alpha))})`;
  }
  return hex;
}

interface PrecomputedSignal {
  time: number;
  color: string;
}

class SignalBgRenderer implements ISeriesPrimitivePaneRenderer {
  private _bands: BgBand[] = [];

  setBands(bands: BgBand[]) {
    this._bands = bands;
  }

  draw(target: Parameters<ISeriesPrimitivePaneRenderer['draw']>[0]) {
    target.useBitmapCoordinateSpace((scope) => {
      const ctx = scope.context;
      const hRatio = scope.horizontalPixelRatio;
      const height = scope.bitmapSize.height;

      ctx.save();
      for (const b of this._bands) {
        const x = Math.round((b.x - b.width / 2) * hRatio);
        const w = Math.max(1, Math.round(b.width * hRatio));
        ctx.fillStyle = b.color;
        ctx.fillRect(x, 0, w, height);
      }
      ctx.restore();
    });
  }
}

class SignalBgPaneView implements ISeriesPrimitivePaneView {
  private _source: SignalBgPrimitive;
  private _renderer = new SignalBgRenderer();

  constructor(source: SignalBgPrimitive) {
    this._source = source;
  }

  zOrder(): SeriesPrimitivePaneViewZOrder {
    return 'bottom';
  }

  update() {
    this._renderer.setBands(this._source.computeBands());
  }

  renderer(): ISeriesPrimitivePaneRenderer {
    return this._renderer;
  }
}

export class SignalBgPrimitive implements ISeriesPrimitive<Time> {
  private _chart: IChartApi | null = null;
  private _requestUpdate?: () => void;
  private _paneView = new SignalBgPaneView(this);
  private _precomputed: PrecomputedSignal[] = [];
  private _useBg = false;

  attached(param: SeriesAttachedParameter<Time>) {
    this._chart = param.chart;
    this._requestUpdate = param.requestUpdate;
  }

  detached() {
    this._chart = null;
    this._requestUpdate = undefined;
  }

  setData(signals: BgSignal[], config: SpreadConfig) {
    this._useBg = Boolean(config.use_bg);
    if (!this._useBg || signals.length === 0) {
      this._precomputed = [];
    } else {
      const pre: PrecomputedSignal[] = new Array(signals.length);
      for (let i = 0; i < signals.length; i++) {
        const sig = signals[i];
        const baseHex = sig.direction === 'up' ? config.up_col : config.dn_col;
        // Cap background fill alpha slightly so candles remain crisp, scaling proportionally with op1/op2/op3
        const alpha = Math.min(0.45, sig.opacity * 0.42);
        pre[i] = { time: sig.time, color: hexToRgba(baseHex, alpha) };
      }
      this._precomputed = pre;
    }
    this._requestUpdate?.();
  }

  updateAllViews() {
    this._paneView.update();
  }

  paneViews(): readonly ISeriesPrimitivePaneView[] {
    return [this._paneView];
  }

  computeBands(): BgBand[] {
    const items = this._precomputed;
    if (!this._chart || !this._useBg || items.length === 0) {
      return [];
    }
    const timeScale = this._chart.timeScale();
    const width = Math.max(3, timeScale.options().barSpacing || 6);
    const visRange = timeScale.getVisibleRange();
    const fromTime = visRange && typeof visRange.from === 'number' ? visRange.from : null;
    const toTime = visRange && typeof visRange.to === 'number' ? visRange.to : null;

    let startIdx = 0;
    if (fromTime !== null) {
      let lo = 0;
      let hi = items.length;
      while (lo < hi) {
        const mid = (lo + hi) >> 1;
        if (items[mid].time < fromTime) lo = mid + 1;
        else hi = mid;
      }
      startIdx = lo;
    }

    const bands: BgBand[] = [];
    for (let i = startIdx; i < items.length; i++) {
      const sig = items[i];
      if (toTime !== null && sig.time > toTime) break;
      const x = timeScale.timeToCoordinate(sig.time as Time);
      if (x === null) continue;
      bands.push({
        x,
        width,
        color: sig.color,
      });
    }
    return bands;
  }
}
