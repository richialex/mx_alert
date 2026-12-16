import {
  IChartApi,
  ISeriesApi,
  ISeriesPrimitive,
  ISeriesPrimitiveAxisView,
  ISeriesPrimitivePaneRenderer,
  ISeriesPrimitivePaneView,
  Logical,
  SeriesAttachedParameter,
  SeriesPrimitivePaneViewZOrder,
  Time,
} from 'lightweight-charts';
import { DrawingData, DrawingInfo, DrawingKind, OhlcPoint, ThemeMode } from '../types';

export interface DrawingHit {
  id: string;
  kind: DrawingKind;
  handle: 'p1' | 'p2' | 'body';
}

interface RenderDrawing {
  id: string;
  kind: DrawingKind;
  x1: number;
  y1: number;
  x2: number;
  y2: number;
  price1: number;
  price2: number;
  data: DrawingData;
  isPreview?: boolean;
  showHandles?: boolean;
}

function pointToSegmentDist(px: number, py: number, x1: number, y1: number, x2: number, y2: number): number {
  const dx = x2 - x1;
  const dy = y2 - y1;
  const lenSq = dx * dx + dy * dy;
  if (lenSq === 0) return Math.hypot(px - x1, py - y1);
  const t = Math.max(0, Math.min(1, ((px - x1) * dx + (py - y1) * dy) / lenSq));
  return Math.hypot(px - (x1 + t * dx), py - (y1 + t * dy));
}

function colorToRgba(color: string, alpha: number): string {
  const clean = color.replace('#', '').trim();
  if (/^[0-9a-fA-F]{6}$/.test(clean)) {
    const r = parseInt(clean.slice(0, 2), 16);
    const g = parseInt(clean.slice(2, 4), 16);
    const b = parseInt(clean.slice(4, 6), 16);
    return `rgba(${r}, ${g}, ${b}, ${Math.max(0, Math.min(1, alpha))})`;
  }
  return color;
}

function applyDash(ctx: CanvasRenderingContext2D, style: DrawingData['lineStyle'], hR: number) {
  if (style === 'dashed') ctx.setLineDash([6 * hR, 4 * hR]);
  else if (style === 'dotted') ctx.setLineDash([2 * hR, 3 * hR]);
  else ctx.setLineDash([]);
}

function drawRoundedRect(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  w: number,
  h: number,
  r: number,
) {
  const radius = Math.min(r, w / 2, h / 2);
  ctx.beginPath();
  ctx.moveTo(x + radius, y);
  ctx.lineTo(x + w - radius, y);
  ctx.quadraticCurveTo(x + w, y, x + w, y + radius);
  ctx.lineTo(x + w, y + h - radius);
  ctx.quadraticCurveTo(x + w, y + h, x + w - radius, y + h);
  ctx.lineTo(x + radius, y + h);
  ctx.quadraticCurveTo(x, y + h, x, y + h - radius);
  ctx.lineTo(x, y + radius);
  ctx.quadraticCurveTo(x, y, x + radius, y);
  ctx.closePath();
}

function formatRangeDiff(diff: number, basePrice: number): string {
  const decimals = Math.abs(diff) >= 10 || Math.abs(basePrice) >= 100 ? 2 : 3;
  const sign = diff > 0 ? '+' : '';
  return `${sign}${diff.toFixed(decimals)}`;
}

function getRayColor(d: DrawingData, isLight: boolean): string {
  return d.color || (isLight ? '#7c3aed' : '#a78bfa');
}

class RayPriceAxisView implements ISeriesPrimitiveAxisView {
  private _price: number;
  private _color: string;
  private _coord: number | null = null;

  constructor(price: number, color: string) {
    this._price = price;
    this._color = color;
  }

  update(series: ISeriesApi<'Candlestick'> | null) {
    this._coord = series ? series.priceToCoordinate(this._price) : null;
  }

  coordinate(): number {
    return this._coord ?? -1000;
  }

  visible(): boolean {
    return this._coord !== null;
  }

  tickVisible(): boolean {
    return false;
  }

  text(): string {
    return this._price.toFixed(3);
  }

  backColor(): string {
    return this._color;
  }

  textColor(): string {
    return this._color.toLowerCase() === '#ffffff' ? '#0f172a' : '#ffffff';
  }
}

class DrawingsRenderer implements ISeriesPrimitivePaneRenderer {
  private _items: RenderDrawing[] = [];
  private _theme: ThemeMode = 'dark';

  setData(items: RenderDrawing[], theme: ThemeMode) {
    this._items = items;
    this._theme = theme;
  }

  draw(target: Parameters<ISeriesPrimitivePaneRenderer['draw']>[0]) {
    target.useBitmapCoordinateSpace((scope) => {
      const ctx = scope.context;
      const hR = scope.horizontalPixelRatio;
      const vR = scope.verticalPixelRatio;
      const w = scope.bitmapSize.width;
      const isLight = this._theme === 'light';

      ctx.save();
      for (const item of this._items) {
        const x1 = item.x1 * hR;
        const y1 = item.y1 * vR;
        const x2 = item.x2 * hR;
        const y2 = item.y2 * vR;
        const d = item.data;
        const lw = Math.max(1, (d.lineWidth ?? 1.75) * hR);

        if (item.kind === 'hline') {
          const col = d.color || (isLight ? '#0284c7' : '#38bdf8');
          const dashStyle = d.lineStyle ?? 'dashed';
          ctx.strokeStyle = col;
          ctx.lineWidth = lw;
          applyDash(ctx, dashStyle, hR);
          ctx.beginPath();
          ctx.moveTo(0, y1);
          ctx.lineTo(w, y1);
          ctx.stroke();
          ctx.setLineDash([]);

          const label = item.price1.toFixed(3);
          ctx.font = `${Math.round(10 * vR)}px sans-serif`;
          const tw = ctx.measureText(label).width;
          ctx.fillStyle = colorToRgba(col, 0.9);
          ctx.fillRect(6 * hR, y1 - 16 * vR, tw + 10 * hR, 14 * vR);
          ctx.fillStyle = '#f8fafc';
          ctx.fillText(label, 11 * hR, y1 - 5 * vR);
        } else if (item.kind === 'ray') {
          const col = getRayColor(d, isLight);
          if (x1 <= w) {
            ctx.strokeStyle = item.isPreview ? colorToRgba(col, 0.7) : col;
            ctx.lineWidth = lw;
            applyDash(ctx, d.lineStyle ?? 'solid', hR);
            ctx.beginPath();
            ctx.moveTo(Math.max(0, x1), y1);
            ctx.lineTo(w, y1);
            ctx.stroke();
            ctx.setLineDash([]);

            if (x1 >= -8 * hR) {
              ctx.fillStyle = col;
              ctx.beginPath();
              ctx.arc(x1, y1, 3.5 * hR, 0, Math.PI * 2);
              ctx.fill();
            }

            const rayText = d.text?.trim();
            if (rayText) {
              const fontSize = d.fontSize ?? 12;
              ctx.font = `600 ${Math.round(fontSize * vR)}px Inter, -apple-system, sans-serif`;
              ctx.fillStyle = isLight ? '#0f172a' : '#f1f5f9';
              ctx.textAlign = 'right';
              ctx.fillText(rayText, w - 6 * hR, y1 - Math.max(5 * vR, lw / 2 + 4 * vR));
              ctx.textAlign = 'left';
            }
          }
        } else if (item.kind === 'trendline') {
          const col = d.color || (isLight ? '#2563eb' : '#60a5fa');
          ctx.strokeStyle = item.isPreview ? colorToRgba(col, 0.7) : col;
          ctx.lineWidth = lw;
          applyDash(ctx, d.lineStyle ?? 'solid', hR);
          ctx.beginPath();
          ctx.moveTo(x1, y1);
          ctx.lineTo(x2, y2);
          ctx.stroke();
          ctx.setLineDash([]);

          ctx.fillStyle = col;
          for (const [cx, cy] of [
            [x1, y1],
            [x2, y2],
          ]) {
            ctx.beginPath();
            ctx.arc(cx, cy, 3.5 * hR, 0, Math.PI * 2);
            ctx.fill();
          }
        } else if (item.kind === 'rect') {
          const col = d.color || (isLight ? '#0284c7' : '#38bdf8');
          const fillAlpha = item.isPreview ? 0.1 : d.fillOpacity ?? 0.14;
          const rx = Math.min(x1, x2);
          const ry = Math.min(y1, y2);
          const rw = Math.abs(x2 - x1);
          const rh = Math.abs(y2 - y1);
          ctx.fillStyle = colorToRgba(col, fillAlpha);
          ctx.strokeStyle = col;
          ctx.lineWidth = lw;
          applyDash(ctx, d.lineStyle ?? 'solid', hR);
          ctx.fillRect(rx, ry, rw, rh);
          ctx.strokeRect(rx, ry, rw, rh);
          ctx.setLineDash([]);

          if (!item.isPreview) {
            ctx.fillStyle = col;
            for (const [cx, cy] of [
              [x1, y1],
              [x2, y2],
            ]) {
              ctx.beginPath();
              ctx.arc(cx, cy, 3 * hR, 0, Math.PI * 2);
              ctx.fill();
            }
          }
        } else if (item.kind === 'price_range') {
          const badgeCol = d.color || '#2962ff';
          const isDefaultBlue = !d.color || d.color.toLowerCase() === '#2962ff';
          const lineCol = isDefaultBlue ? (isLight ? '#1e293b' : '#f1f5f9') : badgeCol;
          const fillAlpha = item.isPreview ? 0.08 : d.fillOpacity ?? 0.06;

          let xLeft = Math.min(x1, x2);
          let xRight = Math.max(x1, x2);
          if (xRight - xLeft < 16 * hR) {
            const xCenter = (x1 + x2) / 2;
            xLeft = xCenter - 16 * hR;
            xRight = xCenter + 16 * hR;
          }
          const xMid = (xLeft + xRight) / 2;
          const yTop = Math.min(y1, y2);
          const yBot = Math.max(y1, y2);

          if (fillAlpha > 0 && yBot > yTop) {
            ctx.fillStyle = colorToRgba(badgeCol, fillAlpha);
            ctx.fillRect(xLeft, yTop, xRight - xLeft, yBot - yTop);
          }

          ctx.strokeStyle = item.isPreview ? colorToRgba(lineCol, 0.85) : lineCol;
          ctx.lineWidth = lw;
          applyDash(ctx, d.lineStyle ?? 'solid', hR);
          ctx.beginPath();
          ctx.moveTo(xLeft, y1);
          ctx.lineTo(xRight, y1);
          ctx.moveTo(xLeft, y2);
          ctx.lineTo(xRight, y2);
          ctx.stroke();

          ctx.setLineDash([]);
          ctx.beginPath();
          ctx.moveTo(xMid, y1);
          ctx.lineTo(xMid, y2);
          ctx.stroke();

          if (Math.abs(y2 - y1) >= 6 * vR) {
            const dir = y2 < y1 ? -1 : 1;
            const headLen = Math.min(9 * hR, Math.abs(y2 - y1) * 0.45);
            const headHalfW = headLen * 0.72;
            ctx.beginPath();
            ctx.moveTo(xMid - headHalfW, y2 - dir * headLen);
            ctx.lineTo(xMid, y2);
            ctx.lineTo(xMid + headHalfW, y2 - dir * headLen);
            ctx.stroke();
          }

          if (item.showHandles) {
            ctx.fillStyle = isLight ? '#ffffff' : '#0f141e';
            ctx.strokeStyle = badgeCol;
            ctx.lineWidth = 1.8 * hR;
            for (const [cx, cy] of [
              [x1, y1],
              [x2, y2],
            ]) {
              ctx.beginPath();
              ctx.arc(cx, cy, 4 * hR, 0, Math.PI * 2);
              ctx.fill();
              ctx.stroke();
            }
          }

          const diff = item.price2 - item.price1;
          const pct = item.price1 !== 0 ? (diff / item.price1) * 100 : 0;
          const label = `${formatRangeDiff(diff, item.price1)} (${pct > 0 ? '+' : ''}${pct.toFixed(2)}%)`;
          const fontSize = d.fontSize ?? 12;
          ctx.font = `600 ${Math.round(fontSize * vR)}px Inter, -apple-system, sans-serif`;
          const tw = ctx.measureText(label).width;
          const padX = 10 * hR;
          const boxW = tw + padX * 2;
          const boxH = Math.round((fontSize + 10) * vR);
          const boxX = Math.max(4 * hR, Math.min(w - boxW - 4 * hR, xMid - boxW / 2));
          const placeAbove = y2 <= y1;
          const boxY = placeAbove ? Math.max(4 * vR, y2 - boxH - 8 * vR) : y2 + 8 * vR;

          ctx.fillStyle = badgeCol;
          drawRoundedRect(ctx, boxX, boxY, boxW, boxH, 4 * hR);
          ctx.fill();

          ctx.fillStyle = badgeCol.toLowerCase() === '#ffffff' ? '#0f172a' : '#ffffff';
          ctx.fillText(label, boxX + padX, boxY + boxH / 2 + Math.round(fontSize * 0.35 * vR));
        } else if (item.kind === 'text') {
          const label = d.text || 'Заметка';
          const fontSize = d.fontSize ?? 11;
          const col = d.color || (isLight ? '#0f172a' : '#f8fafc');
          ctx.font = `600 ${Math.round(fontSize * vR)}px sans-serif`;
          const padX = 7 * hR;
          const boxH = Math.round((fontSize + 7) * vR);
          const tw = ctx.measureText(label).width;
          ctx.fillStyle = isLight ? 'rgba(255, 255, 255, 0.94)' : 'rgba(15, 23, 42, 0.92)';
          ctx.strokeStyle = d.color || (isLight ? '#94a3b8' : '#64748b');
          ctx.lineWidth = Math.max(1, hR);
          ctx.fillRect(x1, y1 - boxH / 2, tw + padX * 2, boxH);
          ctx.strokeRect(x1, y1 - boxH / 2, tw + padX * 2, boxH);
          ctx.fillStyle = col;
          ctx.fillText(label, x1 + padX, y1 + Math.round((fontSize * 0.36) * vR));
        } else if (item.kind === 'marker_up' || item.kind === 'marker_down') {
          const isUp = item.kind === 'marker_up';
          const sz = (d.size ?? 7) * hR;
          const col = d.color || (isUp ? '#22c55e' : '#ef4444');
          ctx.fillStyle = col;
          ctx.strokeStyle = isLight ? '#ffffff' : '#0f172a';
          ctx.lineWidth = Math.max(1, hR);
          ctx.beginPath();
          if (isUp) {
            ctx.moveTo(x1, y1 - sz);
            ctx.lineTo(x1 + sz, y1 + sz * 0.7);
            ctx.lineTo(x1 - sz, y1 + sz * 0.7);
          } else {
            ctx.moveTo(x1, y1 + sz);
            ctx.lineTo(x1 + sz, y1 - sz * 0.7);
            ctx.lineTo(x1 - sz, y1 - sz * 0.7);
          }
          ctx.closePath();
          ctx.fill();
          ctx.stroke();
        }
      }
      ctx.restore();
    });
  }
}

class DrawingsPaneView implements ISeriesPrimitivePaneView {
  private _source: DrawingsPrimitive;
  private _renderer = new DrawingsRenderer();

  constructor(source: DrawingsPrimitive) {
    this._source = source;
  }

  zOrder(): SeriesPrimitivePaneViewZOrder {
    return 'top';
  }

  update() {
    this._renderer.setData(this._source.computeRenderItems(), this._source.theme);
  }

  renderer(): ISeriesPrimitivePaneRenderer {
    return this._renderer;
  }
}

export class DrawingsPrimitive implements ISeriesPrimitive<Time> {
  private _chart: IChartApi | null = null;
  private _series: ISeriesApi<'Candlestick'> | null = null;
  private _requestUpdate?: () => void;
  private _paneView = new DrawingsPaneView(this);
  private _priceAxisViews: RayPriceAxisView[] = [];
  private _drawings: DrawingInfo[] = [];
  private _preview: { kind: DrawingKind; data: DrawingData } | null = null;
  private _dragOverride: { id: string; data: DrawingData } | null = null;
  private _candles: OhlcPoint[] = [];
  private _baseTfSec = 60;
  private _hoveredId: string | null = null;
  private _selectedId: string | null = null;
  private _cachedRenderItems: RenderDrawing[] | null = null;
  public theme: ThemeMode = 'dark';

  private _rebuildPriceAxisViews() {
    const isLight = this.theme === 'light';
    const nextViews: RayPriceAxisView[] = [];
    for (const d of this._drawings) {
      if (d.kind !== 'ray') continue;
      const effectiveData =
        this._dragOverride && this._dragOverride.id === d.id ? this._dragOverride.data : d.data;
      const view = new RayPriceAxisView(effectiveData.p1, getRayColor(effectiveData, isLight));
      view.update(this._series);
      nextViews.push(view);
    }
    this._priceAxisViews = nextViews;
  }

  attached(param: SeriesAttachedParameter<Time>) {
    this._chart = param.chart;
    this._series = param.series as ISeriesApi<'Candlestick'>;
    this._requestUpdate = param.requestUpdate;
    this._rebuildPriceAxisViews();
  }

  detached() {
    this._chart = null;
    this._series = null;
    this._requestUpdate = undefined;
    this._priceAxisViews = [];
    this._cachedRenderItems = null;
  }

  setTheme(theme: ThemeMode) {
    this.theme = theme;
    this._rebuildPriceAxisViews();
    this._requestUpdate?.();
  }

  setContext(candles: OhlcPoint[], baseTfSec: number) {
    this._candles = candles;
    this._baseTfSec = Math.max(60, baseTfSec);
    this._cachedRenderItems = null;
    this._requestUpdate?.();
  }

  setDrawings(drawings: DrawingInfo[]) {
    this._drawings = drawings;
    this._cachedRenderItems = null;
    this._rebuildPriceAxisViews();
    this._requestUpdate?.();
  }

  setPreview(preview: { kind: DrawingKind; data: DrawingData } | null) {
    this._preview = preview;
    this._cachedRenderItems = null;
    this._requestUpdate?.();
  }

  setDragOverride(id: string | null, data: DrawingData | null) {
    this._dragOverride = id && data ? { id, data } : null;
    this._cachedRenderItems = null;
    this._rebuildPriceAxisViews();
    this._requestUpdate?.();
  }

  setHoveredDrawingId(id: string | null) {
    if (this._hoveredId === id) return;
    this._hoveredId = id;
    this._requestUpdate?.();
  }

  setSelectedDrawingId(id: string | null) {
    if (this._selectedId === id) return;
    this._selectedId = id;
    this._requestUpdate?.();
  }

  updateAllViews() {
    this._paneView.update();
    for (const v of this._priceAxisViews) {
      v.update(this._series);
    }
  }

  paneViews(): readonly ISeriesPrimitivePaneView[] {
    return [this._paneView];
  }

  priceAxisViews(): readonly ISeriesPrimitiveAxisView[] {
    return this._priceAxisViews;
  }

  public timeToX(ts: number): number | null {
    if (!this._chart) return null;
    const tsApi = this._chart.timeScale();
    const direct = tsApi.timeToCoordinate(ts as Time);
    if (direct !== null) return direct;

    const candles = this._candles;
    if (candles.length === 0) return null;
    const spacing = tsApi.options().barSpacing || 6;

    if (ts < candles[0].time) {
      const x0 = tsApi.logicalToCoordinate(0 as Logical);
      if (x0 === null) return null;
      return x0 - ((candles[0].time - ts) / this._baseTfSec) * spacing;
    }

    const lastIdx = candles.length - 1;
    if (ts > candles[lastIdx].time) {
      const xLast = tsApi.logicalToCoordinate(lastIdx as Logical);
      if (xLast === null) return null;
      return xLast + ((ts - candles[lastIdx].time) / this._baseTfSec) * spacing;
    }

    let lo = 0;
    let hi = lastIdx;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (candles[mid].time < ts) lo = mid + 1;
      else hi = mid;
    }
    return tsApi.logicalToCoordinate(lo as Logical);
  }

  public xToTime(x: number): number | null {
    if (!this._chart) return null;
    const tsApi = this._chart.timeScale();
    const direct = tsApi.coordinateToTime(x);
    if (typeof direct === 'number') return direct;

    const logical = tsApi.coordinateToLogical(x);
    if (logical === null || this._candles.length === 0) return null;
    const idx = Number(logical);
    const candles = this._candles;
    if (idx <= 0) {
      return Math.round(candles[0].time + idx * this._baseTfSec);
    }
    if (idx >= candles.length - 1) {
      const last = candles[candles.length - 1].time;
      return Math.round(last + (idx - (candles.length - 1)) * this._baseTfSec);
    }
    return candles[Math.round(idx)].time;
  }

  private _toRenderItem(
    id: string,
    kind: DrawingKind,
    d: DrawingData,
    isPreview = false,
    showHandles = false,
  ): RenderDrawing | null {
    if (!this._series) return null;
    const y1 = this._series.priceToCoordinate(d.p1);
    if (y1 === null) return null;

    if (kind === 'hline') {
      return { id, kind, x1: 0, y1, x2: 0, y2: y1, price1: d.p1, price2: d.p1, data: d, isPreview, showHandles };
    }

    const x1 = this.timeToX(d.t1);
    if (x1 === null) return null;

    if (kind === 'ray' || kind === 'text' || kind === 'marker_up' || kind === 'marker_down') {
      return { id, kind, x1, y1, x2: x1, y2: y1, price1: d.p1, price2: d.p1, data: d, isPreview, showHandles };
    }

    const t2 = d.t2 ?? d.t1;
    const p2 = d.p2 ?? d.p1;
    const x2 = this.timeToX(t2);
    const y2 = this._series.priceToCoordinate(p2);
    if (x2 === null || y2 === null) return null;

    return { id, kind, x1, y1, x2, y2, price1: d.p1, price2: p2, data: d, isPreview, showHandles };
  }

  computeRenderItems(): RenderDrawing[] {
    const items: RenderDrawing[] = [];
    for (const d of this._drawings) {
      const effectiveData =
        this._dragOverride && this._dragOverride.id === d.id ? this._dragOverride.data : d.data;
      const showHandles =
        d.id === this._hoveredId ||
        d.id === this._selectedId ||
        (this._dragOverride !== null && this._dragOverride.id === d.id);
      const item = this._toRenderItem(d.id, d.kind, effectiveData, false, showHandles);
      if (item) items.push(item);
    }
    if (this._preview) {
      const pItem = this._toRenderItem('__preview__', this._preview.kind, this._preview.data, true, false);
      if (pItem) items.push(pItem);
    }
    this._cachedRenderItems = items;
    return items;
  }

  hitTestDetailed(x: number, y: number, thresholdPx = 10): DrawingHit | null {
    if (this._drawings.length === 0) return null;
    const items = this._cachedRenderItems ?? this.computeRenderItems();
    for (let i = items.length - 1; i >= 0; i--) {
      const it = items[i];
      if (it.isPreview) continue;
      const hitPad = Math.max(thresholdPx, (it.data.lineWidth ?? 2) + 6);
      if (it.kind === 'hline') {
        if (Math.abs(y - it.y1) <= hitPad) {
          return { id: it.id, kind: it.kind, handle: 'body' };
        }
      } else if (it.kind === 'ray') {
        if (Math.hypot(x - it.x1, y - it.y1) <= 10) {
          return { id: it.id, kind: it.kind, handle: 'p1' };
        }
        if (x >= it.x1 - 4 && Math.abs(y - it.y1) <= hitPad) {
          return { id: it.id, kind: it.kind, handle: 'body' };
        }
        if (it.data.text?.trim()) {
          const textTop = it.y1 - (it.data.fontSize ?? 12) - 10;
          if (x >= it.x1 - 4 && y >= textTop && y <= it.y1 + hitPad) {
            return { id: it.id, kind: it.kind, handle: 'body' };
          }
        }
      } else if (it.kind === 'marker_up' || it.kind === 'marker_down') {
        const radius = Math.max(14, (it.data.size ?? 7) + 8);
        if (Math.hypot(x - it.x1, y - it.y1) <= radius) {
          return { id: it.id, kind: it.kind, handle: 'body' };
        }
      } else if (it.kind === 'text') {
        const fh = (it.data.fontSize ?? 11) + 10;
        const estW = Math.max(80, (it.data.text?.length ?? 6) * ((it.data.fontSize ?? 11) * 0.7) + 20);
        if (x >= it.x1 - 6 && x <= it.x1 + estW && Math.abs(y - it.y1) <= fh / 2 + 4) {
          return { id: it.id, kind: it.kind, handle: 'body' };
        }
      } else if (it.kind === 'trendline') {
        if (Math.hypot(x - it.x1, y - it.y1) <= 10) {
          return { id: it.id, kind: it.kind, handle: 'p1' };
        }
        if (Math.hypot(x - it.x2, y - it.y2) <= 10) {
          return { id: it.id, kind: it.kind, handle: 'p2' };
        }
        if (pointToSegmentDist(x, y, it.x1, it.y1, it.x2, it.y2) <= hitPad) {
          return { id: it.id, kind: it.kind, handle: 'body' };
        }
      } else if (it.kind === 'rect') {
        if (Math.hypot(x - it.x1, y - it.y1) <= 10) {
          return { id: it.id, kind: it.kind, handle: 'p1' };
        }
        if (Math.hypot(x - it.x2, y - it.y2) <= 10) {
          return { id: it.id, kind: it.kind, handle: 'p2' };
        }
        const minX = Math.min(it.x1, it.x2) - 6;
        const maxX = Math.max(it.x1, it.x2) + 6;
        const minY = Math.min(it.y1, it.y2) - 6;
        const maxY = Math.max(it.y1, it.y2) + 6;
        if (x >= minX && x <= maxX && y >= minY && y <= maxY) {
          return { id: it.id, kind: it.kind, handle: 'body' };
        }
      } else if (it.kind === 'price_range') {
        const handleRadius = Math.max(10, thresholdPx);
        if (Math.hypot(x - it.x1, y - it.y1) <= handleRadius) {
          return { id: it.id, kind: it.kind, handle: 'p1' };
        }
        if (Math.hypot(x - it.x2, y - it.y2) <= handleRadius) {
          return { id: it.id, kind: it.kind, handle: 'p2' };
        }
        let minX = Math.min(it.x1, it.x2);
        let maxX = Math.max(it.x1, it.x2);
        if (maxX - minX < 16) {
          const midX = (it.x1 + it.x2) / 2;
          minX = midX - 16;
          maxX = midX + 16;
        }
        const xMid = (minX + maxX) / 2;
        const minY = Math.min(it.y1, it.y2) - 6;
        const maxY = Math.max(it.y1, it.y2) + 6;
        const badgeCenterY = it.y2 <= it.y1 ? it.y2 - 18 : it.y2 + 18;
        const inBadge = Math.abs(x - xMid) <= 85 && Math.abs(y - badgeCenterY) <= 16;
        if ((x >= minX - 6 && x <= maxX + 6 && y >= minY && y <= maxY) || inBadge) {
          return { id: it.id, kind: it.kind, handle: 'body' };
        }
      }
    }
    return null;
  }

  hitTestDrawing(x: number, y: number, thresholdPx = 12): string | null {
    return this.hitTestDetailed(x, y, thresholdPx)?.id ?? null;
  }
}
