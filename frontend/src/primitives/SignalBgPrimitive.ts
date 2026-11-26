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

class SignalBgRenderer implements ISeriesPrimitivePaneRenderer {
  private _bands: BgBand[];

  constructor(bands: BgBand[]) {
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
  private _bands: BgBand[] = [];

  constructor(source: SignalBgPrimitive) {
    this._source = source;
  }

  zOrder(): SeriesPrimitivePaneViewZOrder {
    return 'bottom';
  }

  update() {
    this._bands = this._source.computeBands();
  }

  renderer(): ISeriesPrimitivePaneRenderer {
    return new SignalBgRenderer(this._bands);
  }
}

export class SignalBgPrimitive implements ISeriesPrimitive<Time> {
  private _chart: IChartApi | null = null;
  private _requestUpdate?: () => void;
  private _paneView = new SignalBgPaneView(this);
  private _signals: BgSignal[] = [];
  private _config: SpreadConfig | null = null;

  attached(param: SeriesAttachedParameter<Time>) {
    this._chart = param.chart;
    this._requestUpdate = param.requestUpdate;
  }

  detached() {
    this._chart = null;
    this._requestUpdate = undefined;
  }

  setData(signals: BgSignal[], config: SpreadConfig) {
    this._signals = signals;
    this._config = config;
    this._requestUpdate?.();
  }

  updateAllViews() {
    this._paneView.update();
  }

  paneViews(): readonly ISeriesPrimitivePaneView[] {
    return [this._paneView];
  }

  computeBands(): BgBand[] {
    if (!this._chart || !this._config || !this._config.use_bg || this._signals.length === 0) {
      return [];
    }
    const timeScale = this._chart.timeScale();
    const width = Math.max(3, timeScale.options().barSpacing || 6);
    const bands: BgBand[] = [];

    for (const sig of this._signals) {
      const x = timeScale.timeToCoordinate(sig.time as Time);
      if (x === null) continue;
      const baseHex = sig.direction === 'up' ? this._config.up_col : this._config.dn_col;
      // Cap background fill alpha slightly so candles remain crisp, scaling proportionally with op1/op2/op3
      const alpha = Math.min(0.45, sig.opacity * 0.42);
      bands.push({
        x,
        width,
        color: hexToRgba(baseHex, alpha),
      });
    }
    return bands;
  }
}
