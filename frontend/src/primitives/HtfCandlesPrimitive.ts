import {
  IChartApi,
  ISeriesApi,
  ISeriesPrimitive,
  ISeriesPrimitivePaneRenderer,
  ISeriesPrimitivePaneView,
  SeriesAttachedParameter,
  SeriesPrimitivePaneViewZOrder,
  Time,
} from 'lightweight-charts';
import { HtfCandle, SpreadConfig } from '../types';

interface HtfDrawItem {
  x1: number;
  x2: number;
  xMid: number;
  yTop: number;
  yBottom: number;
  yHigh: number;
  yLow: number;
  color: string;
}

class HtfCandlesRenderer implements ISeriesPrimitivePaneRenderer {
  private _items: HtfDrawItem[] = [];

  setItems(items: HtfDrawItem[]) {
    this._items = items;
  }

  draw(target: Parameters<ISeriesPrimitivePaneRenderer['draw']>[0]) {
    target.useBitmapCoordinateSpace((scope) => {
      const ctx = scope.context;
      const hRatio = scope.horizontalPixelRatio;
      const vRatio = scope.verticalPixelRatio;

      ctx.save();
      for (const item of this._items) {
        const left = Math.round(Math.min(item.x1, item.x2) * hRatio);
        const right = Math.round(Math.max(item.x1, item.x2) * hRatio);
        const width = Math.max(2, right - left);
        const top = Math.round(item.yTop * vRatio);
        const bottom = Math.round(item.yBottom * vRatio);
        const height = Math.max(1, bottom - top);

        ctx.fillStyle = item.color;
        ctx.strokeStyle = item.color;
        ctx.lineWidth = Math.max(1, Math.round(hRatio));

        // Body
        ctx.fillRect(left, top, width, height);
        ctx.strokeRect(left, top, width, height);

        // Wick
        const midX = Math.round(item.xMid * hRatio);
        const yH = Math.round(item.yHigh * vRatio);
        const yL = Math.round(item.yLow * vRatio);
        ctx.beginPath();
        ctx.moveTo(midX, yH);
        ctx.lineTo(midX, yL);
        ctx.stroke();
      }
      ctx.restore();
    });
  }
}

class HtfCandlesPaneView implements ISeriesPrimitivePaneView {
  private _source: HtfCandlesPrimitive;
  private _renderer = new HtfCandlesRenderer();

  constructor(source: HtfCandlesPrimitive) {
    this._source = source;
  }

  zOrder(): SeriesPrimitivePaneViewZOrder {
    return 'bottom';
  }

  update() {
    this._renderer.setItems(this._source.computeDrawItems());
  }

  renderer(): ISeriesPrimitivePaneRenderer {
    return this._renderer;
  }
}

export class HtfCandlesPrimitive implements ISeriesPrimitive<Time> {
  private _chart: IChartApi | null = null;
  private _series: ISeriesApi<'Candlestick'> | null = null;
  private _requestUpdate?: () => void;
  private _paneView = new HtfCandlesPaneView(this);
  private _candles: HtfCandle[] = [];
  private _config: SpreadConfig | null = null;

  attached(param: SeriesAttachedParameter<Time>) {
    this._chart = param.chart;
    this._series = param.series as ISeriesApi<'Candlestick'>;
    this._requestUpdate = param.requestUpdate;
  }

  detached() {
    this._chart = null;
    this._series = null;
    this._requestUpdate = undefined;
  }

  setData(candles: HtfCandle[], config: SpreadConfig) {
    this._candles = candles;
    this._config = config;
    this._requestUpdate?.();
  }

  updateAllViews() {
    this._paneView.update();
  }

  paneViews(): readonly ISeriesPrimitivePaneView[] {
    return [this._paneView];
  }

  computeDrawItems(): HtfDrawItem[] {
    if (!this._chart || !this._series || !this._config || this._candles.length === 0) {
      return [];
    }
    const timeScale = this._chart.timeScale();
    const visRange = timeScale.getVisibleRange();
    const fromTime = visRange && typeof visRange.from === 'number' ? visRange.from : null;
    const toTime = visRange && typeof visRange.to === 'number' ? visRange.to : null;
    const barSpacing = timeScale.options().barSpacing || 6;
    const baseTf = Math.max(60, this._config.base_tf_sec);
    const items: HtfDrawItem[] = [];

    for (const c of this._candles) {
      if (fromTime !== null && toTime !== null && (c.tEnd < fromTime || c.tStart > toTime)) {
        continue;
      }
      let xStart = timeScale.timeToCoordinate(c.tStart as Time);
      let xEnd = timeScale.timeToCoordinate(c.tEnd as Time);
      if (xStart === null && xEnd === null) continue;
      if (xStart === null && xEnd !== null) {
        const barsCount = Math.max(1, Math.round((c.tEnd - c.tStart) / baseTf));
        xStart = (xEnd - barsCount * barSpacing) as typeof xEnd;
      } else if (xEnd === null && xStart !== null) {
        const barsCount = Math.max(1, Math.round((c.tEnd - c.tStart) / baseTf));
        xEnd = (xStart + barsCount * barSpacing) as typeof xStart;
      }
      if (xStart === null || xEnd === null) continue;

      const span = Math.max(4, xEnd - xStart);
      const pad = span * 0.1;
      const x1 = xStart + pad;
      const x2 = xEnd - pad;
      const xMid = (xStart + xEnd) / 2;

      const bodyTopPrice = Math.max(c.open, c.close);
      const bodyBotPrice = Math.min(c.open, c.close);
      const yTop = this._series.priceToCoordinate(bodyTopPrice);
      const yBottom = this._series.priceToCoordinate(bodyBotPrice);
      const yHigh = this._series.priceToCoordinate(c.high);
      const yLow = this._series.priceToCoordinate(c.low);

      if (yTop === null || yBottom === null || yHigh === null || yLow === null) {
        continue;
      }

      let color = 'rgba(156, 163, 175, 0.2)';
      if (c.tfIndex === 1) color = c.isUp ? this._config.up1 : this._config.dn1;
      else if (c.tfIndex === 2) color = c.isUp ? this._config.up2 : this._config.dn2;
      else if (c.tfIndex === 3) color = c.isUp ? this._config.up3 : this._config.dn3;

      items.push({ x1, x2, xMid, yTop, yBottom, yHigh, yLow, color });
    }
    return items;
  }
}
