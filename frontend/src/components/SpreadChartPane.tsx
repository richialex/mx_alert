import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  CandlestickData,
  ColorType,
  createChart,
  IChartApi,
  IPriceLine,
  ISeriesApi,
  LineData,
  LineStyle,
  TickMarkType,
  Time,
} from 'lightweight-charts';
import {
  Bell,
  Check,
  ChevronDown,
  ChevronUp,
  Eye,
  EyeOff,
  GripVertical,
  Layers,
  Maximize2,
  Minimize2,
  Scale,
  Settings,
  Star,
  X,
} from 'lucide-react';
import {
  AlertInfo,
  AlertStyle,
  AlertTriggerSource,
  BgSignal,
  BidAskLiveInfo,
  DrawingData,
  DrawingInfo,
  DrawingKind,
  DrawingTool,
  FairValueInfo,
  FundingItem,
  HtfCandle,
  InfoTableData,
  OhlcPoint,
  PaneInfo,
  PaneTickPayload,
  SpreadConfig,
  SpreadLegsInfo,
  SpreadSnapshot,
  ThemeMode,
} from '../types';
import { DrawingsPrimitive } from '../primitives/DrawingsPrimitive';
import { HtfCandlesPrimitive } from '../primitives/HtfCandlesPrimitive';
import { SessionBreaksPrimitive } from '../primitives/SessionBreaksPrimitive';
import { SignalBgPrimitive } from '../primitives/SignalBgPrimitive';
import { AlertStyleModal } from './AlertStyleModal';
import { DrawingStyleModal } from './DrawingStyleModal';
import { INDICATOR_CATALOG } from '../indicators';
import { getAlertPreset, getDrawingPreset } from '../toolPresets';
import {
  calcPositionForLots1,
  findMinBalancedPosition,
  formatRub,
  formatSignedPct,
  formatSignedRub,
  formatSignedRubExact,
} from '../positionCalc';

interface Props {
  pane: PaneInfo;
  slotIndex: number;
  snapshot?: SpreadSnapshot;
  alerts: AlertInfo[];
  drawings: DrawingInfo[];
  theme: ThemeMode;
  activeTool: DrawingTool;
  magnetEnabled: boolean;
  drawingsLocked: boolean;
  isActivePane: boolean;
  hidden?: boolean;
  isMaximized?: boolean;
  canMaximize?: boolean;
  canDrag?: boolean;
  isDragging?: boolean;
  isDragOver?: boolean;
  onSelectTool: (tool: DrawingTool) => void;
  onActivatePane: (paneId: string) => void;
  onToggleMaximize?: (paneId: string) => void;
  onQuickEditPair: (pane: PaneInfo) => void;
  onOpenSettings: (pane: PaneInfo) => void;
  onOpenMtfSettings: (pane: PaneInfo) => void;
  onOpenFvSettings: (pane: PaneInfo) => void;
  onDeletePane: (paneId: string) => void;
  onChangeTf: (paneId: string, baseTfSec: number) => void;
  pinnedTfs: number[];
  onTogglePinTf: (sec: number) => void;
  onToggleMtf: (paneId: string, enabled: boolean) => void;
  onToggleMtfVisible: (paneId: string, visible: boolean) => void;
  onToggleFv: (paneId: string, enabled: boolean) => void;
  onToggleFvVisible: (paneId: string, visible: boolean) => void;
  onToggleBidAsk: (paneId: string, showBidAsk: boolean) => void;
  onToggleFundingAlert: (paneId: string, enabled: boolean) => void;
  onToggleFundingCbrfAlert: (paneId: string, enabled: boolean) => void;
  onLoadMoreHistory: (paneId: string, beforeTs: number) => Promise<boolean>;
  onCreateAlert: (paneId: string, price: number, style?: AlertStyle, triggerSource?: AlertTriggerSource) => void;
  onUpdateAlert: (
    alertId: string,
    update: { price?: number; style?: AlertStyle; trigger_source?: AlertTriggerSource },
  ) => void;
  onDeleteAlert: (alertId: string) => void;
  onCreateDrawing: (paneId: string, kind: DrawingKind, data: DrawingData) => void;
  onUpdateDrawing: (drawingId: string, data: DrawingData) => void;
  onDeleteDrawing: (drawingId: string) => void;
  onDragStartPane?: (paneId: string) => void;
  onDragOverSlot?: (slotIndex: number) => void;
  onDropOnSlot?: (slotIndex: number) => void;
  onDragEndPane?: () => void;
  subscribePaneTicks?: (paneId: string, cb: (tick: PaneTickPayload) => void) => () => void;
}

interface RulerState {
  startX: number;
  startY: number;
  currX: number;
  currY: number;
  startPrice: number;
  currPrice: number;
  startLogical: number | null;
  currLogical: number | null;
}

interface PendingTextState {
  x: number;
  y: number;
  t1: number;
  p1: number;
  value: string;
}

type ContextMenuState =
  | {
      x: number;
      y: number;
      target: 'alert';
      alert: AlertInfo;
      editingPrice: string | null;
    }
  | {
      x: number;
      y: number;
      target: 'drawing';
      drawing: DrawingInfo;
    };

const KIND_LABELS: Record<DrawingKind, string> = {
  hline: 'Уровень',
  ray: 'Луч',
  trendline: 'Линия тренда',
  rect: 'Область',
  price_range: 'Диапазон цен',
  text: 'Текст',
  marker_up: 'Значок ▲',
  marker_down: 'Значок ▼',
};

const TF_BUTTONS = [
  { label: '1m', sec: 60 },
  { label: '5m', sec: 300 },
  { label: '15m', sec: 900 },
  { label: '30m', sec: 1800 },
  { label: '1H', sec: 3600 },
  { label: '4H', sec: 14400 },
  { label: '1D', sec: 86400 },
];

function toChartLineStyle(style?: 'solid' | 'dashed' | 'dotted'): LineStyle {
  if (style === 'solid') return LineStyle.Solid;
  if (style === 'dotted') return LineStyle.Dotted;
  return LineStyle.Dashed;
}

const RU_MONTHS_SHORT = ['янв', 'фев', 'мар', 'апр', 'май', 'июн', 'июл', 'авг', 'сен', 'окт', 'ноя', 'дек'];
const pad2 = (n: number) => (n < 10 ? `0${n}` : `${n}`);

function formatLocalCrosshairTime(time: Time): string {
  if (typeof time !== 'number') return String(time);
  const d = new Date(time * 1000);
  return `${pad2(d.getDate())}.${pad2(d.getMonth() + 1)}.${String(d.getFullYear()).slice(-2)} ${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
}

function formatLocalTickMark(time: Time, tickMarkType: TickMarkType): string | null {
  if (typeof time !== 'number') return null;
  const d = new Date(time * 1000);
  switch (tickMarkType) {
    case TickMarkType.Year:
      return String(d.getFullYear());
    case TickMarkType.Month:
      return RU_MONTHS_SHORT[d.getMonth()];
    case TickMarkType.DayOfMonth:
      return `${pad2(d.getDate())} ${RU_MONTHS_SHORT[d.getMonth()]}`;
    case TickMarkType.Time:
      return `${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
    case TickMarkType.TimeWithSeconds:
      return `${pad2(d.getHours())}:${pad2(d.getMinutes())}:${pad2(d.getSeconds())}`;
    default:
      return `${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
  }
}

function formatLevel(
  show: boolean,
  active: boolean,
  up: number,
  down: number,
  isLight: boolean,
): { text: string; color: string } {
  if (!show) return { text: 'выкл', color: '#6b7280' };
  if (!active) return { text: 'н/д', color: '#6b7280' };
  if (up > 0) return { text: `▲ ур.${up}`, color: '#ef4444' };
  if (down > 0) return { text: `▼ ур.${down}`, color: '#16a34a' };
  return { text: '• норма', color: isLight ? '#1f2937' : '#e5e7eb' };
}

function formatZ(z: number | null): string {
  if (z === null || Number.isNaN(z)) return '';
  const sign = z >= 0 ? '+' : '';
  return `${sign}${z.toFixed(2)}σ`;
}

function findNearestCandle(candles: OhlcPoint[], targetTs: number): OhlcPoint | null {
  if (candles.length === 0) return null;
  let lo = 0;
  let hi = candles.length - 1;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (candles[mid].time < targetTs) lo = mid + 1;
    else hi = mid;
  }
  const cand = candles[lo];
  if (lo > 0) {
    const prev = candles[lo - 1];
    if (Math.abs(prev.time - targetTs) < Math.abs(cand.time - targetTs)) {
      return prev;
    }
  }
  return cand;
}

function toMainCandleData(c: OhlcPoint): CandlestickData<Time> {
  return c.isBidAsk
    ? {
        time: c.time as Time,
        open: c.open,
        high: c.high,
        low: c.low,
        close: c.close,
        color: c.close >= c.open ? 'rgba(20, 184, 166, 0.78)' : 'rgba(20, 184, 166, 0.22)',
        borderColor: '#14b8a6',
        wickColor: '#14b8a6',
      }
    : {
        time: c.time as Time,
        open: c.open,
        high: c.high,
        low: c.low,
        close: c.close,
      };
}

interface LiveOverlayState {
  lastPrice: number | null;
  table: InfoTableData | null;
  legs: SpreadLegsInfo | null;
  funding: FundingItem[] | undefined;
  fairValueInfo: FairValueInfo | null | undefined;
}

function sameFairValueInfo(
  a: FairValueInfo | null | undefined,
  b: FairValueInfo | null | undefined,
): boolean {
  if (a === b) return true;
  if (!a || !b) return false;
  return (
    a.hasExpiry === b.hasExpiry &&
    a.fairPrice === b.fairPrice &&
    a.diffPts === b.diffPts &&
    a.fairRatePct === b.fairRatePct &&
    a.impliedRatePct === b.impliedRatePct &&
    a.daysToExpiry === b.daysToExpiry &&
    a.expiryDate === b.expiryDate &&
    a.rateSource === b.rateSource
  );
}

function sameTable(a: InfoTableData | null, b: InfoTableData | null): boolean {
  if (a === b) return true;
  if (!a || !b) return false;
  if (a.allUp !== b.allUp || a.allDn !== b.allDn || a.rows.length !== b.rows.length) return false;
  for (let i = 0; i < a.rows.length; i++) {
    const ra = a.rows[i];
    const rb = b.rows[i];
    if (
      ra.up !== rb.up ||
      ra.down !== rb.down ||
      ra.active !== rb.active ||
      ra.show !== rb.show ||
      ra.z !== rb.z
    ) {
      return false;
    }
  }
  return true;
}

function sameLegs(a: SpreadLegsInfo | null, b: SpreadLegsInfo | null): boolean {
  if (a === b) return true;
  if (!a || !b) return false;
  return (
    a.price1 === b.price1 &&
    a.price2 === b.price2 &&
    a.lotValue1 === b.lotValue1 &&
    a.lotValue2 === b.lotValue2
  );
}

function sameFunding(a: FundingItem[] | undefined, b: FundingItem[] | undefined): boolean {
  if (a === b) return true;
  if (!a || !b || a.length !== b.length) return false;
  for (let i = 0; i < a.length; i++) {
    const fa = a[i];
    const fb = b[i];
    if (
      fa.symbol !== fb.symbol ||
      fa.primaryRubPerLot !== fb.primaryRubPerLot ||
      fa.primaryPct !== fb.primaryPct ||
      fa.forecastMinutes !== fb.forecastMinutes ||
      fa.statusPhase !== fb.statusPhase ||
      (fa.events?.length ?? 0) !== (fb.events?.length ?? 0)
    ) {
      return false;
    }
  }
  return true;
}

export const SpreadChartPane: React.FC<Props> = React.memo(({
  pane,
  slotIndex,
  snapshot,
  alerts,
  drawings,
  theme,
  activeTool,
  magnetEnabled,
  drawingsLocked,
  isActivePane,
  hidden = false,
  isMaximized = false,
  canMaximize = false,
  canDrag = false,
  isDragging = false,
  isDragOver = false,
  onSelectTool,
  onActivatePane,
  onToggleMaximize,
  onQuickEditPair,
  onOpenSettings,
  onOpenMtfSettings,
  onOpenFvSettings,
  onDeletePane,
  onChangeTf,
  pinnedTfs,
  onTogglePinTf,
  onToggleMtf,
  onToggleMtfVisible,
  onToggleFv,
  onToggleFvVisible,
  onToggleBidAsk,
  onToggleFundingAlert,
  onToggleFundingCbrfAlert,
  onLoadMoreHistory,
  onCreateAlert,
  onUpdateAlert,
  onDeleteAlert,
  onCreateDrawing,
  onUpdateDrawing,
  onDeleteDrawing,
  onDragStartPane,
  onDragOverSlot,
  onDropOnSlot,
  onDragEndPane,
  subscribePaneTicks,
}) => {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const candleSeriesRef = useRef<ISeriesApi<'Candlestick'> | null>(null);
  const exitSeriesRef = useRef<ISeriesApi<'Candlestick'> | null>(null);
  const entryPriceLineRef = useRef<IPriceLine | null>(null);
  const exitPriceLineRef = useRef<IPriceLine | null>(null);
  const lastExitTimeRef = useRef<number | null>(null);
  const bbRefs = useRef<Record<string, ISeriesApi<'Line'>>>({});
  const htfBasisRefs = useRef<Record<string, ISeriesApi<'Line'>>>({});
  const fvLineRef = useRef<ISeriesApi<'Line'> | null>(null);
  const fvUpperRef = useRef<ISeriesApi<'Line'> | null>(null);
  const fvLowerRef = useRef<ISeriesApi<'Line'> | null>(null);
  const htfPrimitiveRef = useRef<HtfCandlesPrimitive | null>(null);
  const sessionPrimitiveRef = useRef<SessionBreaksPrimitive | null>(null);
  const bgPrimitiveRef = useRef<SignalBgPrimitive | null>(null);
  const drawingsPrimitiveRef = useRef<DrawingsPrimitive | null>(null);
  const priceLinesRef = useRef<Map<string, IPriceLine>>(new Map());
  const alertsRef = useRef<AlertInfo[]>(alerts);
  const drawingsRef = useRef<DrawingInfo[]>(drawings);
  const candlesRef = useRef<OhlcPoint[]>([]);
  const bgSignalsRef = useRef<BgSignal[]>([]);
  const htfCandlesRef = useRef<HtfCandle[]>([]);
  const fundingRef = useRef<FundingItem[]>([]);
  const hasFittedRef = useRef<boolean>(false);
  const lastRenderedRef = useRef<{ sig: string; count: number; firstTime: number; lastTime: number } | null>(null);
  const lastBidAskVisibleRef = useRef<boolean | null>(null);
  const lastBidAskPricesRef = useRef<{ entry: number; exit: number } | null>(null);
  const lastExitWasEmptyRef = useRef<boolean>(true);
  const lastDrawingsCtxRef = useRef<{ count: number; lastTime: number; tf: number } | null>(null);
  const lastSessionCtxRef = useRef<string | null>(null);
  const lastBgSigRef = useRef<string | null>(null);
  const lastHtfSigRef = useRef<string | null>(null);
  const loadingMoreRef = useRef<boolean>(false);
  const hasMoreHistoryRef = useRef<boolean>(true);
  const onLoadMoreHistoryRef = useRef(onLoadMoreHistory);
  onLoadMoreHistoryRef.current = onLoadMoreHistory;

  const [isLoadingHistory, setIsLoadingHistory] = useState(false);
  const [showAlertList, setShowAlertList] = useState(false);
  const [tfMenuOpen, setTfMenuOpen] = useState(false);
  const [indMenuOpen, setIndMenuOpen] = useState(false);
  const [indicatorsExpanded, setIndicatorsExpanded] = useState(true);
  const tfMenuRef = useRef<HTMLDivElement | null>(null);
  const indMenuRef = useRef<HTMLDivElement | null>(null);
  const [ruler, setRuler] = useState<RulerState | null>(null);
  const posBarStorageKey = `spread_mtf_pos_bar_${pane.id}`;
  const [showPosBar, setShowPosBar] = useState<boolean>(() => {
    try {
      return window.localStorage.getItem(posBarStorageKey) !== '0';
    } catch {
      return true;
    }
  });
  const [customLots1Input, setCustomLots1Input] = useState<string | null>(null);
  const [lotInputFocused, setLotInputFocused] = useState(false);
  const [hoveredFundingSym, setHoveredFundingSym] = useState<string | null>(null);
  const [pinnedFundingSym, setPinnedFundingSym] = useState<string | null>(null);
  const [pendingText, setPendingText] = useState<PendingTextState | null>(null);
  const [contextMenu, setContextMenu] = useState<ContextMenuState | null>(null);
  const [stylingDrawing, setStylingDrawing] = useState<DrawingInfo | null>(null);
  const [stylingAlert, setStylingAlert] = useState<AlertInfo | null>(null);
  const [liveOverlay, setLiveOverlay] = useState<LiveOverlayState | null>(null);

  const activeToolRef = useRef<DrawingTool>(activeTool);
  const magnetRef = useRef<boolean>(magnetEnabled);
  const drawingsLockedRef = useRef<boolean>(drawingsLocked);
  const pendingAnchorRef = useRef<{ t1: number; p1: number } | null>(null);
  const clearHoverRef = useRef<(() => void) | null>(null);
  const cbRef = useRef({
    onCreateAlert,
    onUpdateAlert,
    onDeleteAlert,
    onCreateDrawing,
    onUpdateDrawing,
    onDeleteDrawing,
    onSelectTool,
    onActivatePane,
  });
  cbRef.current = {
    onCreateAlert,
    onUpdateAlert,
    onDeleteAlert,
    onCreateDrawing,
    onUpdateDrawing,
    onDeleteDrawing,
    onSelectTool,
    onActivatePane,
  };
  alertsRef.current = alerts;
  drawingsRef.current = drawings;
  activeToolRef.current = activeTool;
  magnetRef.current = magnetEnabled;
  drawingsLockedRef.current = drawingsLocked;

  useEffect(() => {
    try {
      window.localStorage.setItem(posBarStorageKey, showPosBar ? '1' : '0');
    } catch {
      // ignore storage quota errors
    }
  }, [posBarStorageKey, showPosBar]);

  const cfg: SpreadConfig = pane.config;
  const isSingle = cfg.mode === 'single';
  const isLight = theme === 'light';
  const mtfEnabled = !isSingle && (cfg.mtf_enabled ?? true);
  const showMtfVisuals = mtfEnabled && (cfg.mtf_visible ?? true);
  const fvEnabled = !isSingle && (cfg.fv_enabled ?? false);
  const showFvVisuals = fvEnabled && (cfg.fv_visible ?? true);
  const cfgRef = useRef<SpreadConfig>(cfg);
  cfgRef.current = cfg;

  useEffect(() => {
    if (!tfMenuOpen && !indMenuOpen) return;
    const onDown = (e: MouseEvent) => {
      const target = e.target as Node;
      if (tfMenuOpen && tfMenuRef.current && !tfMenuRef.current.contains(target)) {
        setTfMenuOpen(false);
      }
      if (indMenuOpen && indMenuRef.current && !indMenuRef.current.contains(target)) {
        setIndMenuOpen(false);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setTfMenuOpen(false);
        setIndMenuOpen(false);
      }
    };
    window.addEventListener('mousedown', onDown);
    window.addEventListener('keydown', onKey);
    return () => {
      window.removeEventListener('mousedown', onDown);
      window.removeEventListener('keydown', onKey);
    };
  }, [tfMenuOpen, indMenuOpen]);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    el.style.cursor = activeTool !== 'cursor' ? 'crosshair' : 'default';
  }, [activeTool]);

  useEffect(() => {
    setLiveOverlay(null);
  }, [snapshot]);

  useEffect(() => {
    setCustomLots1Input(null);
    setPinnedFundingSym(null);
    setHoveredFundingSym(null);
  }, [cfg.mode, cfg.instrument1, cfg.instrument2]);

  useEffect(() => {
    if (!pinnedFundingSym) return;
    const onDown = (e: MouseEvent) => {
      const target = e.target as HTMLElement | null;
      if (target && target.closest('.funding-overlay')) return;
      setPinnedFundingSym(null);
    };
    window.addEventListener('mousedown', onDown);
    return () => window.removeEventListener('mousedown', onDown);
  }, [pinnedFundingSym]);

  // Clear preview if tool is switched back to cursor or another pane became active
  useEffect(() => {
    if (activeTool === 'cursor' || !isActivePane) {
      pendingAnchorRef.current = null;
      drawingsPrimitiveRef.current?.setPreview(null);
      setPendingText(null);
    }
    if (!isActivePane || activeTool !== 'cursor') {
      clearHoverRef.current?.();
      drawingsPrimitiveRef.current?.setSelectedDrawingId(null);
    }
  }, [activeTool, isActivePane]);

  useEffect(() => {
    if (drawingsLocked) {
      clearHoverRef.current?.();
      drawingsPrimitiveRef.current?.setSelectedDrawingId(null);
    }
  }, [drawingsLocked]);

  // Escape cancels active drawing or context menu
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        pendingAnchorRef.current = null;
        drawingsPrimitiveRef.current?.setPreview(null);
        drawingsPrimitiveRef.current?.setSelectedDrawingId(null);
        clearHoverRef.current?.();
        setPendingText(null);
        setContextMenu(null);
        cbRef.current.onSelectTool('cursor');
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, []);

  // Dismiss context menu on outside click
  useEffect(() => {
    if (!contextMenu) return;
    const onMouseDown = (e: MouseEvent) => {
      const target = e.target as HTMLElement | null;
      if (target && target.closest('.chart-context-menu')) return;
      setContextMenu(null);
    };
    window.addEventListener('mousedown', onMouseDown);
    return () => window.removeEventListener('mousedown', onMouseDown);
  }, [contextMenu]);

  // Initialize Lightweight Charts instance once per pane
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;

    const chart = createChart(el, {
      layout: {
        background: { type: ColorType.Solid, color: '#0f141e' },
        textColor: '#9ca3af',
        fontSize: 11,
      },
      grid: {
        vertLines: { color: '#1b2230' },
        horzLines: { color: '#1b2230' },
      },
      crosshair: {
        mode: 0,
      },
      rightPriceScale: {
        borderColor: '#242d3d',
        scaleMargins: { top: 0.1, bottom: 0.1 },
      },
      timeScale: {
        borderColor: '#242d3d',
        timeVisible: true,
        secondsVisible: false,
        tickMarkFormatter: formatLocalTickMark,
      },
      localization: {
        locale: 'ru-RU',
        timeFormatter: formatLocalCrosshairTime,
      },
    });

    const candleSeries = chart.addCandlestickSeries({
      upColor: '#22c55e',
      downColor: '#ef4444',
      borderUpColor: '#9ca3af',
      borderDownColor: '#9ca3af',
      wickUpColor: '#9ca3af',
      wickDownColor: '#9ca3af',
      priceFormat: { type: 'price', precision: 3, minMove: 0.001 },
    });

    const exitSeries = chart.addCandlestickSeries({
      upColor: 'rgba(239, 83, 80, 0.62)',
      downColor: 'rgba(239, 83, 80, 0.26)',
      borderUpColor: '#ef5350',
      borderDownColor: '#ef5350',
      wickUpColor: '#ef5350',
      wickDownColor: '#ef5350',
      priceLineVisible: false,
      lastValueVisible: false,
      priceFormat: { type: 'price', precision: 3, minMove: 0.001 },
    });

    const bgPrimitive = new SignalBgPrimitive();
    const sessionPrimitive = new SessionBreaksPrimitive();
    const htfPrimitive = new HtfCandlesPrimitive();
    const drawingsPrimitive = new DrawingsPrimitive();
    candleSeries.attachPrimitive(bgPrimitive);
    candleSeries.attachPrimitive(sessionPrimitive);
    candleSeries.attachPrimitive(htfPrimitive);
    candleSeries.attachPrimitive(drawingsPrimitive);

    const makeLine = (color: string, width: 1 | 2 | 3 | 4 = 1, style: LineStyle = LineStyle.Solid) =>
      chart.addLineSeries({
        color,
        lineWidth: width,
        lineStyle: style,
        priceLineVisible: false,
        lastValueVisible: false,
        crosshairMarkerVisible: false,
      });

    bbRefs.current = {
      u1: makeLine('#14b8a6', 1),
      l1: makeLine('#14b8a6', 1),
      u2: makeLine('#14b8a6', 1),
      l2: makeLine('#14b8a6', 1),
      u3: makeLine('#14b8a6', 1),
      l3: makeLine('#14b8a6', 1),
      mid: makeLine('#6b7280', 2),
    };

    htfBasisRefs.current = {
      tf1: makeLine('#9ca3af', 2, LineStyle.Dotted),
      tf2: makeLine('#3b82f6', 2, LineStyle.Dotted),
      tf3: makeLine('#f97316', 2, LineStyle.Dotted),
    };

    fvLineRef.current = chart.addLineSeries({
      color: '#eab308',
      lineWidth: 2,
      lineStyle: LineStyle.Dashed,
      priceLineVisible: false,
      lastValueVisible: true,
      crosshairMarkerVisible: false,
      title: 'Fair',
    });
    fvUpperRef.current = makeLine('rgba(234, 179, 8, 0.55)', 1, LineStyle.Dotted);
    fvLowerRef.current = makeLine('rgba(234, 179, 8, 0.55)', 1, LineStyle.Dotted);

    chartRef.current = chart;
    candleSeriesRef.current = candleSeries;
    exitSeriesRef.current = exitSeries;
    bgPrimitiveRef.current = bgPrimitive;
    sessionPrimitiveRef.current = sessionPrimitive;
    htfPrimitiveRef.current = htfPrimitive;
    drawingsPrimitiveRef.current = drawingsPrimitive;

    const resizeObserver = new ResizeObserver((entries) => {
      for (const entry of entries) {
        const { width, height } = entry.contentRect;
        if (width > 0 && height > 0) {
          chart.applyOptions({ width: Math.floor(width), height: Math.floor(height) });
        }
      }
    });
    resizeObserver.observe(el);

    const handleVisibleRangeChange = (range: { from: number; to: number } | null) => {
      if (
        !range ||
        range.from >= 40 ||
        loadingMoreRef.current ||
        !hasMoreHistoryRef.current ||
        candlesRef.current.length === 0
      ) {
        return;
      }
      const oldestTs = candlesRef.current[0].time;
      loadingMoreRef.current = true;
      setIsLoadingHistory(true);
      onLoadMoreHistoryRef
        .current(pane.id, oldestTs)
        .then((hasMore) => {
          hasMoreHistoryRef.current = hasMore;
        })
        .catch(() => {})
        .finally(() => {
          loadingMoreRef.current = false;
          setIsLoadingHistory(false);
        });
    };
    chart.timeScale().subscribeVisibleLogicalRangeChange(handleVisibleRangeChange);

    const snapToOhlc = (y: number, rawTime: number | null, rawPrice: number): { time: number | null; price: number } => {
      if (!magnetRef.current || rawTime === null) {
        return { time: rawTime, price: rawPrice };
      }
      const candles = candlesRef.current;
      const candle = findNearestCandle(candles, rawTime);
      if (!candle) {
        return { time: rawTime, price: rawPrice };
      }
      const candidates = [candle.open, candle.high, candle.low, candle.close];
      let bestPrice = rawPrice;
      let bestDist = 60; // max snap distance in pixels
      for (const p of candidates) {
        const py = candleSeries.priceToCoordinate(p);
        if (py === null) continue;
        const dist = Math.abs(py - y);
        if (dist <= bestDist) {
          bestDist = dist;
          bestPrice = p;
        }
      }
      if (bestDist <= 60) {
        return { time: candle.time, price: Number(bestPrice.toFixed(4)) };
      }
      return { time: rawTime, price: rawPrice };
    };

    const getChartCoords = (clientX: number, clientY: number, applyMagnet: boolean) => {
      const series = candleSeriesRef.current;
      const dp = drawingsPrimitiveRef.current;
      if (!series || !dp) return null;
      const rect = el.getBoundingClientRect();
      const x = Math.max(0, Math.min(rect.width, clientX - rect.left));
      const y = Math.max(0, Math.min(rect.height, clientY - rect.top));
      const rawPrice = series.coordinateToPrice(y);
      const rawTime = dp.xToTime(x);
      if (rawPrice === null || !Number.isFinite(rawPrice)) return null;
      const roundedPrice = Number(rawPrice.toFixed(4));
      if (applyMagnet) {
        const snapped = snapToOhlc(y, rawTime, roundedPrice);
        return { x, y, price: snapped.price, time: snapped.time };
      }
      return { x, y, price: roundedPrice, time: rawTime };
    };

    const isInsidePlotArea = (clientX: number, clientY: number): boolean => {
      const rect = el.getBoundingClientRect();
      const x = clientX - rect.left;
      const y = clientY - rect.top;
      const priceScaleW = chart.priceScale('right').width();
      const timeScaleH = chart.timeScale().height();
      return x >= 0 && x < rect.width - priceScaleW && y >= 0 && y < rect.height - timeScaleH;
    };

    const handleDblClick = (e: MouseEvent) => {
      if (activeToolRef.current !== 'cursor') return;
      if (!isInsidePlotArea(e.clientX, e.clientY)) return;
      // Double-click alerts intentionally DO NOT use magnet
      const coords = getChartCoords(e.clientX, e.clientY, false);
      if (!coords) return;
      cbRef.current.onCreateAlert(pane.id, coords.price, getAlertPreset());
    };

    const handleClick = (e: MouseEvent) => {
      if (e.button !== 0) return;
      const tool = activeToolRef.current;
      if (tool === 'cursor') return;
      if (!isInsidePlotArea(e.clientX, e.clientY)) return;

      if (tool === 'alert') {
        const coords = getChartCoords(e.clientX, e.clientY, false);
        if (!coords) return;
        cbRef.current.onCreateAlert(pane.id, coords.price, getAlertPreset());
        cbRef.current.onSelectTool('cursor');
        return;
      }

      const coords = getChartCoords(e.clientX, e.clientY, true);
      if (!coords) return;

      const preset = getDrawingPreset(tool);

      if (tool === 'hline') {
        cbRef.current.onCreateDrawing(pane.id, 'hline', {
          ...preset,
          t1: coords.time ?? Math.floor(Date.now() / 1000),
          p1: coords.price,
        });
        cbRef.current.onSelectTool('cursor');
        return;
      }

      if (coords.time === null) return;

      if (tool === 'ray') {
        // Strictly horizontal ray starting at click (t1, p1)
        cbRef.current.onCreateDrawing(pane.id, 'ray', {
          ...preset,
          t1: coords.time,
          p1: coords.price,
        });
        cbRef.current.onSelectTool('cursor');
        return;
      }

      if (tool === 'marker_up' || tool === 'marker_down') {
        cbRef.current.onCreateDrawing(pane.id, tool, {
          ...preset,
          t1: coords.time,
          p1: coords.price,
        });
        cbRef.current.onSelectTool('cursor');
        return;
      }

      if (tool === 'text') {
        setPendingText({
          x: coords.x,
          y: coords.y,
          t1: coords.time,
          p1: coords.price,
          value: '',
        });
        return;
      }

      // Two-click tools: trendline, rect, price_range
      if (!pendingAnchorRef.current) {
        pendingAnchorRef.current = { t1: coords.time, p1: coords.price };
        drawingsPrimitiveRef.current?.setPreview({
          kind: tool,
          data: { ...preset, t1: coords.time, p1: coords.price, t2: coords.time, p2: coords.price },
        });
      } else {
        const anchor = pendingAnchorRef.current;
        pendingAnchorRef.current = null;
        drawingsPrimitiveRef.current?.setPreview(null);
        cbRef.current.onCreateDrawing(pane.id, tool, {
          ...preset,
          t1: anchor.t1,
          p1: anchor.p1,
          t2: coords.time,
          p2: coords.price,
        });
        cbRef.current.onSelectTool('cursor');
      }
    };

    let hoverTimer: number | null = null;
    let pendingHoverId: string | null = null;
    let shownHoverId: string | null = null;
    let currentCursor = 'default';
    let hoverRafId: number | null = null;
    let lastHoverX = 0;
    let lastHoverY = 0;

    const setCanvasCursor = (next: string) => {
      if (currentCursor !== next) {
        currentCursor = next;
        el.style.cursor = next;
      }
    };

    const setPriceRangeHoverTarget = (targetId: string | null) => {
      if (targetId === null) {
        if (hoverTimer !== null) {
          window.clearTimeout(hoverTimer);
          hoverTimer = null;
        }
        pendingHoverId = null;
        if (shownHoverId !== null) {
          shownHoverId = null;
          drawingsPrimitiveRef.current?.setHoveredDrawingId(null);
        }
        return;
      }
      if (targetId === shownHoverId || targetId === pendingHoverId) {
        return;
      }
      if (hoverTimer !== null) {
        window.clearTimeout(hoverTimer);
        hoverTimer = null;
      }
      if (shownHoverId !== null && shownHoverId !== targetId) {
        shownHoverId = null;
        drawingsPrimitiveRef.current?.setHoveredDrawingId(null);
      }
      pendingHoverId = targetId;
      hoverTimer = window.setTimeout(() => {
        hoverTimer = null;
        pendingHoverId = null;
        shownHoverId = targetId;
        drawingsPrimitiveRef.current?.setHoveredDrawingId(targetId);
      }, 100);
    };

    clearHoverRef.current = () => setPriceRangeHoverTarget(null);

    const handleMouseLeave = () => {
      if (hoverRafId !== null) {
        window.cancelAnimationFrame(hoverRafId);
        hoverRafId = null;
      }
      setPriceRangeHoverTarget(null);
      setCanvasCursor(activeToolRef.current !== 'cursor' ? 'crosshair' : 'default');
    };

    const handleMouseMoveHoverAndPreview = (e: MouseEvent) => {
      const tool = activeToolRef.current;
      const anchor = pendingAnchorRef.current;
      if (anchor && (tool === 'trendline' || tool === 'rect' || tool === 'price_range')) {
        setPriceRangeHoverTarget(null);
        const coords = getChartCoords(e.clientX, e.clientY, true);
        if (coords && coords.time !== null) {
          const preset = getDrawingPreset(tool);
          drawingsPrimitiveRef.current?.setPreview({
            kind: tool,
            data: {
              ...preset,
              t1: anchor.t1,
              p1: anchor.p1,
              t2: coords.time,
              p2: coords.price,
            },
          });
        }
        return;
      }

      if (tool !== 'cursor') {
        setPriceRangeHoverTarget(null);
        setCanvasCursor('crosshair');
        return;
      }

      if (e.buttons !== 0) {
        return;
      }

      if (drawingsLockedRef.current || (alertsRef.current.length === 0 && drawingsRef.current.length === 0)) {
        setPriceRangeHoverTarget(null);
        setCanvasCursor('default');
        return;
      }

      lastHoverX = e.clientX;
      lastHoverY = e.clientY;
      if (hoverRafId !== null) return;

      hoverRafId = window.requestAnimationFrame(() => {
        hoverRafId = null;
        if (activeToolRef.current !== 'cursor' || drawingsLockedRef.current) return;
        const rect = el.getBoundingClientRect();
        const x = lastHoverX - rect.left;
        const y = lastHoverY - rect.top;
        const priceScaleW = chart.priceScale('right').width();
        const timeScaleH = chart.timeScale().height();
        if (x < 0 || x >= rect.width - priceScaleW || y < 0 || y >= rect.height - timeScaleH) {
          setPriceRangeHoverTarget(null);
          setCanvasCursor('default');
          return;
        }
        for (const a of alertsRef.current) {
          const lineY = candleSeries.priceToCoordinate(a.price);
          if (lineY !== null && Math.abs(lineY - y) <= 6) {
            setPriceRangeHoverTarget(null);
            setCanvasCursor('ns-resize');
            return;
          }
        }
        const hit = drawingsPrimitiveRef.current?.hitTestDetailed(x, y, 7);
        if (hit) {
          setPriceRangeHoverTarget(hit.kind === 'price_range' ? hit.id : null);
          setCanvasCursor(hit.kind === 'hline' ? 'ns-resize' : 'move');
          return;
        }
        setPriceRangeHoverTarget(null);
        setCanvasCursor('default');
      });
    };

    const handleContextMenu = (e: MouseEvent) => {
      const series = candleSeriesRef.current;
      const rect = el.getBoundingClientRect();
      const clickX = e.clientX - rect.left;
      const clickY = e.clientY - rect.top;

      // Cancel in-progress drawing on right click
      if (pendingAnchorRef.current || activeToolRef.current !== 'cursor') {
        e.preventDefault();
        pendingAnchorRef.current = null;
        drawingsPrimitiveRef.current?.setPreview(null);
        setPendingText(null);
        cbRef.current.onSelectTool('cursor');
        return;
      }

      // 1. Check alerts near clickY -> open context menu
      const activeAlerts = alertsRef.current;
      if (series && activeAlerts.length > 0) {
        let closest: AlertInfo | null = null;
        let bestDist = 14;
        for (const a of activeAlerts) {
          const lineY = series.priceToCoordinate(a.price);
          if (lineY === null) continue;
          const dist = Math.abs(lineY - clickY);
          if (dist <= bestDist) {
            bestDist = dist;
            closest = a;
          }
        }
        if (closest) {
          e.preventDefault();
          setContextMenu({
            x: Math.max(6, Math.min(rect.width - 190, clickX)),
            y: Math.max(6, Math.min(rect.height - 105, clickY)),
            target: 'alert',
            alert: closest,
            editingPrice: null,
          });
          return;
        }
      }

      // 2. Check drawings near (clickX, clickY) -> open context menu
      const hitDrawingId = drawingsPrimitiveRef.current?.hitTestDrawing(clickX, clickY, 12);
      if (hitDrawingId) {
        const found = drawingsRef.current.find((d) => d.id === hitDrawingId);
        if (found) {
          e.preventDefault();
          setContextMenu({
            x: Math.max(6, Math.min(rect.width - 190, clickX)),
            y: Math.max(6, Math.min(rect.height - 105, clickY)),
            target: 'drawing',
            drawing: found,
          });
        }
      }
    };

    let activeMoveCleanup: (() => void) | null = null;

    // Capture-phase mousedown: handles LMB drag of alerts/drawings AND MMB percentage ruler
    const handleMouseDownCapture = (e: MouseEvent) => {
      cbRef.current.onActivatePane(pane.id);
      const series = candleSeriesRef.current;
      const chartInst = chartRef.current;
      if (!series || !chartInst) return;

      // Left Mouse Button drag for alerts & drawings in cursor mode
      if (e.button === 0 && activeToolRef.current === 'cursor') {
        if (!isInsidePlotArea(e.clientX, e.clientY)) return;
        const rect = el.getBoundingClientRect();
        const startX = e.clientX - rect.left;
        const startY = e.clientY - rect.top;

        if (drawingsLockedRef.current) {
          drawingsPrimitiveRef.current?.setSelectedDrawingId(null);
          return;
        }

        // 1. Check horizontal alerts first (within 6px vertically, NO magnet)
        let hitAlert: AlertInfo | null = null;
        let bestAlertDist = 6;
        for (const a of alertsRef.current) {
          const lineY = series.priceToCoordinate(a.price);
          if (lineY === null) continue;
          const d = Math.abs(lineY - startY);
          if (d <= bestAlertDist) {
            bestAlertDist = d;
            hitAlert = a;
          }
        }

        if (hitAlert) {
          drawingsPrimitiveRef.current?.setSelectedDrawingId(null);
          e.preventDefault();
          e.stopPropagation();
          chartInst.applyOptions({ handleScroll: { pressedMouseMove: false } });
          const alertId = hitAlert.id;
          let latestPrice = hitAlert.price;
          let moved = false;

          const onMove = (mv: MouseEvent) => {
            const coords = getChartCoords(mv.clientX, mv.clientY, false);
            if (!coords) return;
            moved = true;
            latestPrice = coords.price;
            priceLinesRef.current.get(alertId)?.applyOptions({ price: latestPrice });
          };

          const onStop = () => {
            chartInst.applyOptions({ handleScroll: { pressedMouseMove: true } });
            window.removeEventListener('mousemove', onMove);
            window.removeEventListener('mouseup', onStop);
            window.removeEventListener('blur', onStop);
            activeMoveCleanup = null;
            if (moved) {
              cbRef.current.onUpdateAlert(alertId, { price: latestPrice });
            }
          };

          activeMoveCleanup = onStop;
          window.addEventListener('mousemove', onMove);
          window.addEventListener('mouseup', onStop);
          window.addEventListener('blur', onStop);
          return;
        }

        // 2. Check drawings (only when drawings are unlocked; with magnet if enabled)
        if (!drawingsLockedRef.current) {
          const hit = drawingsPrimitiveRef.current?.hitTestDetailed(startX, startY, 7);
          if (!hit) {
            drawingsPrimitiveRef.current?.setSelectedDrawingId(null);
          } else if (hit.kind !== 'price_range') {
            drawingsPrimitiveRef.current?.setSelectedDrawingId(null);
          }
          if (hit) {
          const targetDrawing = drawingsRef.current.find((d) => d.id === hit.id);
          const startCoords = getChartCoords(e.clientX, e.clientY, false);
          if (targetDrawing && startCoords) {
            e.preventDefault();
            e.stopPropagation();
            chartInst.applyOptions({ handleScroll: { pressedMouseMove: false } });
            const orig = { ...targetDrawing.data };
            let nextData: DrawingData = { ...orig };
            let moved = false;

            const onMove = (mv: MouseEvent) => {
              const coords = getChartCoords(mv.clientX, mv.clientY, magnetRef.current);
              if (!coords) return;
              moved = true;
              if (hit.kind === 'hline') {
                nextData = { ...orig, p1: coords.price };
              } else if (hit.handle === 'p1') {
                nextData = {
                  ...orig,
                  t1: coords.time ?? orig.t1,
                  p1: coords.price,
                };
              } else if (hit.handle === 'p2') {
                nextData = {
                  ...orig,
                  t2: coords.time ?? orig.t2,
                  p2: coords.price,
                };
              } else {
                // Dragging entire drawing body
                if (magnetRef.current && (hit.kind === 'ray' || hit.kind === 'text' || hit.kind === 'marker_up' || hit.kind === 'marker_down')) {
                  nextData = {
                    ...orig,
                    t1: coords.time ?? orig.t1,
                    p1: coords.price,
                  };
                } else {
                  const dt =
                    coords.time !== null && startCoords.time !== null ? coords.time - startCoords.time : 0;
                  const dp = coords.price - startCoords.price;
                  nextData = {
                    ...orig,
                    t1: orig.t1 + dt,
                    p1: Number((orig.p1 + dp).toFixed(4)),
                    ...(orig.t2 !== undefined ? { t2: orig.t2 + dt } : {}),
                    ...(orig.p2 !== undefined ? { p2: Number((orig.p2 + dp).toFixed(4)) } : {}),
                  };
                }
              }
              drawingsPrimitiveRef.current?.setDragOverride(hit.id, nextData);
            };

            const onStop = () => {
              chartInst.applyOptions({ handleScroll: { pressedMouseMove: true } });
              drawingsPrimitiveRef.current?.setDragOverride(null, null);
              window.removeEventListener('mousemove', onMove);
              window.removeEventListener('mouseup', onStop);
              window.removeEventListener('blur', onStop);
              activeMoveCleanup = null;
              if (moved) {
                cbRef.current.onUpdateDrawing(hit.id, nextData);
              }
            };

            activeMoveCleanup = onStop;
              window.addEventListener('mousemove', onMove);
              window.addEventListener('mouseup', onStop);
              window.addEventListener('blur', onStop);
              return;
            }
          }
        }
      }

      // Middle Mouse Button (scroll wheel press) percentage ruler
      if (e.button !== 1) return;
      e.preventDefault();

      const rect = el.getBoundingClientRect();
      const startX = Math.max(0, Math.min(rect.width, e.clientX - rect.left));
      const startY = Math.max(0, Math.min(rect.height, e.clientY - rect.top));
      const startPrice = series.coordinateToPrice(startY);
      if (startPrice === null || !Number.isFinite(startPrice)) return;
      const startLogical = chartInst.timeScale().coordinateToLogical(startX);

      setRuler({
        startX,
        startY,
        currX: startX,
        currY: startY,
        startPrice,
        currPrice: startPrice,
        startLogical: startLogical !== null ? Number(startLogical) : null,
        currLogical: startLogical !== null ? Number(startLogical) : null,
      });

      let rulerRafId: number | null = null;
      let latestRulerX = e.clientX;
      let latestRulerY = e.clientY;

      const onMove = (mv: MouseEvent) => {
        latestRulerX = mv.clientX;
        latestRulerY = mv.clientY;
        if (rulerRafId !== null) return;
        rulerRafId = window.requestAnimationFrame(() => {
          rulerRafId = null;
          const r = el.getBoundingClientRect();
          const currX = Math.max(0, Math.min(r.width, latestRulerX - r.left));
          const currY = Math.max(0, Math.min(r.height, latestRulerY - r.top));
          const currPrice = series.coordinateToPrice(currY);
          if (currPrice === null || !Number.isFinite(currPrice)) return;
          const currLogical = chartInst.timeScale().coordinateToLogical(currX);
          setRuler((prev) =>
            prev
              ? {
                  ...prev,
                  currX,
                  currY,
                  currPrice,
                  currLogical: currLogical !== null ? Number(currLogical) : null,
                }
              : null,
          );
        });
      };

      const onStop = () => {
        if (rulerRafId !== null) {
          window.cancelAnimationFrame(rulerRafId);
          rulerRafId = null;
        }
        setRuler(null);
        window.removeEventListener('mousemove', onMove);
        window.removeEventListener('mouseup', onStop);
        window.removeEventListener('blur', onStop);
        activeMoveCleanup = null;
      };

      activeMoveCleanup = onStop;
      window.addEventListener('mousemove', onMove);
      window.addEventListener('mouseup', onStop);
      window.addEventListener('blur', onStop);
    };

    const handleAuxClick = (e: MouseEvent) => {
      if (e.button === 1) {
        e.preventDefault();
      }
    };

    const findAlertHit = (y: number, thresholdPx: number): AlertInfo | null => {
      let hitAlert: AlertInfo | null = null;
      let bestDist = thresholdPx;
      for (const a of alertsRef.current) {
        const lineY = candleSeries.priceToCoordinate(a.price);
        if (lineY === null) continue;
        const d = Math.abs(lineY - y);
        if (d <= bestDist) {
          bestDist = d;
          hitAlert = a;
        }
      }
      return hitAlert;
    };

    const openContextMenuAt = (clientX: number, clientY: number, hitThreshold: number): boolean => {
      const rect = el.getBoundingClientRect();
      const clickX = clientX - rect.left;
      const clickY = clientY - rect.top;

      const closestAlert = findAlertHit(clickY, hitThreshold);
      if (closestAlert) {
        setContextMenu({
          x: Math.max(6, Math.min(rect.width - 190, clickX)),
          y: Math.max(6, Math.min(rect.height - 105, clickY)),
          target: 'alert',
          alert: closestAlert,
          editingPrice: null,
        });
        return true;
      }

      const hitDrawingId = drawingsPrimitiveRef.current?.hitTestDrawing(clickX, clickY, hitThreshold);
      if (hitDrawingId) {
        const found = drawingsRef.current.find((d) => d.id === hitDrawingId);
        if (found) {
          setContextMenu({
            x: Math.max(6, Math.min(rect.width - 190, clickX)),
            y: Math.max(6, Math.min(rect.height - 105, clickY)),
            target: 'drawing',
            drawing: found,
          });
          return true;
        }
      }
      return false;
    };

    // Touch interaction support for mobile phones & tablets
    let touchDragArmTimer: number | null = null;
    let touchLongPressTimer: number | null = null;
    let lastEmptyTap: { time: number; x: number; y: number } | null = null;
    let activeTouchSession:
      | { kind: 'empty'; startX: number; startY: number; moved: boolean }
      | { kind: 'locked_drawing_press'; startX: number; startY: number }
      | {
          kind: 'alert_drag';
          alertId: string;
          startX: number;
          startY: number;
          lastPrice: number;
          armed: boolean;
          moved: boolean;
        }
      | {
          kind: 'drawing_drag';
          hitId: string;
          hitKind: DrawingKind;
          handle: 'p1' | 'p2' | 'body';
          startX: number;
          startY: number;
          startCoords: { x: number; y: number; price: number; time: number | null };
          orig: DrawingData;
          nextData: DrawingData;
          armed: boolean;
          moved: boolean;
        }
      | {
          kind: 'two_point_draw';
          tool: 'trendline' | 'rect' | 'price_range';
          anchor: { t1: number; p1: number };
          startX: number;
          startY: number;
          dragged: boolean;
        }
      | null = null;

    const clearLongPress = () => {
      if (touchLongPressTimer !== null) {
        window.clearTimeout(touchLongPressTimer);
        touchLongPressTimer = null;
      }
    };

    const clearTouchTimers = () => {
      if (touchDragArmTimer !== null) {
        window.clearTimeout(touchDragArmTimer);
        touchDragArmTimer = null;
      }
      clearLongPress();
    };

    const restoreTouchScroll = () => {
      chart.applyOptions({
        handleScroll: { horzTouchDrag: true, vertTouchDrag: true },
      });
    };

    const handleTouchStart = (e: TouchEvent) => {
      cbRef.current.onActivatePane(pane.id);
      if (e.touches.length !== 1) {
        clearTouchTimers();
        activeTouchSession = null;
        restoreTouchScroll();
        return;
      }
      const touch = e.touches[0];
      const tool = activeToolRef.current;

      if (tool !== 'cursor') {
        drawingsPrimitiveRef.current?.setSelectedDrawingId(null);
        e.preventDefault();
        e.stopPropagation();

        if (tool === 'alert') {
          const coords = getChartCoords(touch.clientX, touch.clientY, false);
          if (coords) {
            cbRef.current.onCreateAlert(pane.id, coords.price, getAlertPreset());
            cbRef.current.onSelectTool('cursor');
          }
          return;
        }

        const coords = getChartCoords(touch.clientX, touch.clientY, true);
        if (!coords) return;
        const preset = getDrawingPreset(tool);

        if (tool === 'hline') {
          cbRef.current.onCreateDrawing(pane.id, 'hline', {
            ...preset,
            t1: coords.time ?? Math.floor(Date.now() / 1000),
            p1: coords.price,
          });
          cbRef.current.onSelectTool('cursor');
          return;
        }

        if (coords.time === null) return;

        if (tool === 'ray' || tool === 'marker_up' || tool === 'marker_down') {
          cbRef.current.onCreateDrawing(pane.id, tool, {
            ...preset,
            t1: coords.time,
            p1: coords.price,
          });
          cbRef.current.onSelectTool('cursor');
          return;
        }

        if (tool === 'text') {
          setPendingText({
            x: coords.x,
            y: coords.y,
            t1: coords.time,
            p1: coords.price,
            value: '',
          });
          return;
        }

        // Two-point tools: tap-tap OR press-drag-release
        if (!pendingAnchorRef.current) {
          const anchor = { t1: coords.time, p1: coords.price };
          pendingAnchorRef.current = anchor;
          drawingsPrimitiveRef.current?.setPreview({
            kind: tool,
            data: { ...preset, t1: anchor.t1, p1: anchor.p1, t2: anchor.t1, p2: anchor.p1 },
          });
          activeTouchSession = {
            kind: 'two_point_draw',
            tool,
            anchor,
            startX: touch.clientX,
            startY: touch.clientY,
            dragged: false,
          };
        } else {
          const anchor = pendingAnchorRef.current;
          pendingAnchorRef.current = null;
          drawingsPrimitiveRef.current?.setPreview(null);
          cbRef.current.onCreateDrawing(pane.id, tool, {
            ...preset,
            t1: anchor.t1,
            p1: anchor.p1,
            t2: coords.time,
            p2: coords.price,
          });
          cbRef.current.onSelectTool('cursor');
          activeTouchSession = null;
        }
        return;
      }

      // Cursor mode: check alert or drawing hit first (16px forgiving touch target)
      // Touch drag arms only after holding 260ms so accidental taps/swipes pan naturally.
      if (!isInsidePlotArea(touch.clientX, touch.clientY)) return;
      const rect = el.getBoundingClientRect();
      const startX = touch.clientX - rect.left;
      const startY = touch.clientY - rect.top;

      const hitAlert = !drawingsLockedRef.current ? findAlertHit(startY, 16) : null;
      if (hitAlert) {
        drawingsPrimitiveRef.current?.setSelectedDrawingId(null);
        const session: Extract<NonNullable<typeof activeTouchSession>, { kind: 'alert_drag' }> = {
          kind: 'alert_drag',
          alertId: hitAlert.id,
          startX: touch.clientX,
          startY: touch.clientY,
          lastPrice: hitAlert.price,
          armed: false,
          moved: false,
        };
        activeTouchSession = session;
        clearTouchTimers();
        touchDragArmTimer = window.setTimeout(() => {
          touchDragArmTimer = null;
          if (activeTouchSession !== session) return;
          session.armed = true;
          chart.applyOptions({ handleScroll: { horzTouchDrag: false, vertTouchDrag: false } });
          navigator.vibrate?.(12);
        }, 260);
        touchLongPressTimer = window.setTimeout(() => {
          touchLongPressTimer = null;
          if (activeTouchSession !== session) return;
          clearTouchTimers();
          activeTouchSession = null;
          restoreTouchScroll();
          openContextMenuAt(touch.clientX, touch.clientY, 20);
        }, 650);
        return;
      }

      const hit = drawingsPrimitiveRef.current?.hitTestDetailed(startX, startY, 16);
      if (hit) {
        if (drawingsLockedRef.current) {
          const lockedSession = {
            kind: 'locked_drawing_press' as const,
            startX: touch.clientX,
            startY: touch.clientY,
          };
          activeTouchSession = lockedSession;
          clearTouchTimers();
          touchLongPressTimer = window.setTimeout(() => {
            touchLongPressTimer = null;
            if (activeTouchSession !== lockedSession) return;
            activeTouchSession = null;
            openContextMenuAt(touch.clientX, touch.clientY, 20);
          }, 650);
          return;
        }

        const targetDrawing = drawingsRef.current.find((d) => d.id === hit.id);
        const startCoords = getChartCoords(touch.clientX, touch.clientY, false);
        if (targetDrawing && startCoords) {
          const orig = { ...targetDrawing.data };
          const session: Extract<NonNullable<typeof activeTouchSession>, { kind: 'drawing_drag' }> = {
            kind: 'drawing_drag',
            hitId: hit.id,
            hitKind: hit.kind,
            handle: hit.handle,
            startX: touch.clientX,
            startY: touch.clientY,
            startCoords,
            orig,
            nextData: { ...orig },
            armed: false,
            moved: false,
          };
          activeTouchSession = session;
          clearTouchTimers();
          touchDragArmTimer = window.setTimeout(() => {
            touchDragArmTimer = null;
            if (activeTouchSession !== session) return;
            session.armed = true;
            chart.applyOptions({ handleScroll: { horzTouchDrag: false, vertTouchDrag: false } });
            navigator.vibrate?.(12);
          }, 260);
          touchLongPressTimer = window.setTimeout(() => {
            touchLongPressTimer = null;
            if (activeTouchSession !== session) return;
            clearTouchTimers();
            drawingsPrimitiveRef.current?.setDragOverride(null, null);
            activeTouchSession = null;
            restoreTouchScroll();
            openContextMenuAt(touch.clientX, touch.clientY, 20);
          }, 650);
          return;
        }
      }

      // Empty area touch: allow native chart pan & zoom, track double-tap for alert placement
      activeTouchSession = {
        kind: 'empty',
        startX: touch.clientX,
        startY: touch.clientY,
        moved: false,
      };
    };

    const handleTouchMove = (e: TouchEvent) => {
      if (!activeTouchSession || e.touches.length !== 1) return;
      const touch = e.touches[0];

      if (activeTouchSession.kind === 'empty') {
        if (Math.hypot(touch.clientX - activeTouchSession.startX, touch.clientY - activeTouchSession.startY) > 12) {
          activeTouchSession.moved = true;
        }
        return;
      }

      if (activeTouchSession.kind === 'locked_drawing_press') {
        if (Math.hypot(touch.clientX - activeTouchSession.startX, touch.clientY - activeTouchSession.startY) > 10) {
          clearTouchTimers();
          activeTouchSession = null;
        }
        return;
      }

      if (activeTouchSession.kind === 'two_point_draw') {
        e.preventDefault();
        if (Math.hypot(touch.clientX - activeTouchSession.startX, touch.clientY - activeTouchSession.startY) > 18) {
          activeTouchSession.dragged = true;
        }
        const coords = getChartCoords(touch.clientX, touch.clientY, true);
        if (coords && coords.time !== null) {
          const preset = getDrawingPreset(activeTouchSession.tool);
          drawingsPrimitiveRef.current?.setPreview({
            kind: activeTouchSession.tool,
            data: {
              ...preset,
              t1: activeTouchSession.anchor.t1,
              p1: activeTouchSession.anchor.p1,
              t2: coords.time,
              p2: coords.price,
            },
          });
        }
        return;
      }

      const dist = Math.hypot(touch.clientX - activeTouchSession.startX, touch.clientY - activeTouchSession.startY);
      if (!activeTouchSession.armed) {
        // Fast swipe before drag delay arms -> let chart pan normally
        if (dist > 10) {
          clearTouchTimers();
          activeTouchSession = null;
        }
        return;
      }

      if (dist > 6) {
        clearLongPress();
      }
      if (!activeTouchSession.moved && dist <= 6) return;

      e.preventDefault();
      activeTouchSession.moved = true;

      if (activeTouchSession.kind === 'alert_drag') {
        const coords = getChartCoords(touch.clientX, touch.clientY, false);
        if (!coords) return;
        activeTouchSession.lastPrice = coords.price;
        priceLinesRef.current.get(activeTouchSession.alertId)?.applyOptions({ price: coords.price });
        return;
      }

      if (activeTouchSession.kind === 'drawing_drag') {
        const coords = getChartCoords(touch.clientX, touch.clientY, magnetRef.current);
        if (!coords) return;
        const { hitKind, handle, orig, startCoords, hitId } = activeTouchSession;
        let nextData: DrawingData;
        if (hitKind === 'hline') {
          nextData = { ...orig, p1: coords.price };
        } else if (handle === 'p1') {
          nextData = { ...orig, t1: coords.time ?? orig.t1, p1: coords.price };
        } else if (handle === 'p2') {
          nextData = { ...orig, t2: coords.time ?? orig.t2, p2: coords.price };
        } else if (
          magnetRef.current &&
          (hitKind === 'ray' || hitKind === 'text' || hitKind === 'marker_up' || hitKind === 'marker_down')
        ) {
          nextData = { ...orig, t1: coords.time ?? orig.t1, p1: coords.price };
        } else {
          const dt = coords.time !== null && startCoords.time !== null ? coords.time - startCoords.time : 0;
          const dp = coords.price - startCoords.price;
          nextData = {
            ...orig,
            t1: orig.t1 + dt,
            p1: Number((orig.p1 + dp).toFixed(4)),
            ...(orig.t2 !== undefined ? { t2: orig.t2 + dt } : {}),
            ...(orig.p2 !== undefined ? { p2: Number((orig.p2 + dp).toFixed(4)) } : {}),
          };
        }
        activeTouchSession.nextData = nextData;
        drawingsPrimitiveRef.current?.setDragOverride(hitId, nextData);
      }
    };

    const handleTouchEnd = (e: TouchEvent) => {
      clearTouchTimers();
      restoreTouchScroll();
      const session = activeTouchSession;
      activeTouchSession = null;
      if (!session) return;

      if (session.kind === 'two_point_draw') {
        if (session.dragged && e.changedTouches.length > 0) {
          const touch = e.changedTouches[0];
          const coords = getChartCoords(touch.clientX, touch.clientY, true);
          if (coords && coords.time !== null) {
            const preset = getDrawingPreset(session.tool);
            pendingAnchorRef.current = null;
            drawingsPrimitiveRef.current?.setPreview(null);
            cbRef.current.onCreateDrawing(pane.id, session.tool, {
              ...preset,
              t1: session.anchor.t1,
              p1: session.anchor.p1,
              t2: coords.time,
              p2: coords.price,
            });
            cbRef.current.onSelectTool('cursor');
          }
        }
        return;
      }

      if (session.kind === 'alert_drag') {
        if (session.moved) {
          cbRef.current.onUpdateAlert(session.alertId, { price: session.lastPrice });
        }
        return;
      }

      if (session.kind === 'drawing_drag') {
        drawingsPrimitiveRef.current?.setDragOverride(null, null);
        if (session.hitKind === 'price_range') {
          drawingsPrimitiveRef.current?.setSelectedDrawingId(session.hitId);
        } else {
          drawingsPrimitiveRef.current?.setSelectedDrawingId(null);
        }
        if (session.moved) {
          cbRef.current.onUpdateDrawing(session.hitId, session.nextData);
        }
        return;
      }

      if (session.kind === 'empty' && !session.moved && e.changedTouches.length > 0) {
        drawingsPrimitiveRef.current?.setSelectedDrawingId(null);
        const touch = e.changedTouches[0];
        const now = Date.now();
        if (
          lastEmptyTap &&
          now - lastEmptyTap.time < 320 &&
          Math.hypot(touch.clientX - lastEmptyTap.x, touch.clientY - lastEmptyTap.y) < 28
        ) {
          lastEmptyTap = null;
          if (isInsidePlotArea(touch.clientX, touch.clientY)) {
            const coords = getChartCoords(touch.clientX, touch.clientY, false);
            if (coords) {
              cbRef.current.onCreateAlert(pane.id, coords.price, getAlertPreset());
            }
          }
        } else {
          lastEmptyTap = { time: now, x: touch.clientX, y: touch.clientY };
        }
      }
    };

    const handleTouchCancel = () => {
      clearTouchTimers();
      restoreTouchScroll();
      drawingsPrimitiveRef.current?.setDragOverride(null, null);
      activeTouchSession = null;
    };

    el.addEventListener('dblclick', handleDblClick);
    el.addEventListener('click', handleClick);
    el.addEventListener('mousemove', handleMouseMoveHoverAndPreview);
    el.addEventListener('mouseleave', handleMouseLeave);
    el.addEventListener('contextmenu', handleContextMenu);
    el.addEventListener('mousedown', handleMouseDownCapture, true);
    el.addEventListener('auxclick', handleAuxClick);
    el.addEventListener('touchstart', handleTouchStart, { passive: false, capture: true });
    el.addEventListener('touchmove', handleTouchMove, { passive: false, capture: true });
    el.addEventListener('touchend', handleTouchEnd, true);
    el.addEventListener('touchcancel', handleTouchCancel, true);

    return () => {
      if (hoverRafId !== null) {
        window.cancelAnimationFrame(hoverRafId);
        hoverRafId = null;
      }
      clearTouchTimers();
      setPriceRangeHoverTarget(null);
      clearHoverRef.current = null;
      restoreTouchScroll();
      activeMoveCleanup?.();
      el.removeEventListener('dblclick', handleDblClick);
      el.removeEventListener('click', handleClick);
      el.removeEventListener('mousemove', handleMouseMoveHoverAndPreview);
      el.removeEventListener('mouseleave', handleMouseLeave);
      el.removeEventListener('contextmenu', handleContextMenu);
      el.removeEventListener('mousedown', handleMouseDownCapture, true);
      el.removeEventListener('auxclick', handleAuxClick);
      el.removeEventListener('touchstart', handleTouchStart, true);
      el.removeEventListener('touchmove', handleTouchMove, true);
      el.removeEventListener('touchend', handleTouchEnd, true);
      el.removeEventListener('touchcancel', handleTouchCancel, true);
      resizeObserver.disconnect();
      chart.timeScale().unsubscribeVisibleLogicalRangeChange(handleVisibleRangeChange);
      priceLinesRef.current.clear();
      entryPriceLineRef.current = null;
      exitPriceLineRef.current = null;
      lastExitTimeRef.current = null;
      lastBidAskVisibleRef.current = null;
      lastBidAskPricesRef.current = null;
      lastExitWasEmptyRef.current = true;
      lastDrawingsCtxRef.current = null;
      chart.remove();
      chartRef.current = null;
      candleSeriesRef.current = null;
      exitSeriesRef.current = null;
    };
  }, [pane.id]);

  // Apply light/dark theme colors to Lightweight Charts
  useEffect(() => {
    const chart = chartRef.current;
    const series = candleSeriesRef.current;
    if (!chart || !series) return;

    if (isLight) {
      chart.applyOptions({
        layout: {
          background: { type: ColorType.Solid, color: '#ffffff' },
          textColor: '#475569',
        },
        grid: {
          vertLines: { color: '#eef2f6' },
          horzLines: { color: '#eef2f6' },
        },
        rightPriceScale: { borderColor: '#cbd5e1' },
        timeScale: { borderColor: '#cbd5e1' },
      });
      series.applyOptions({
        upColor: '#16a34a',
        downColor: '#dc2626',
        borderUpColor: '#16a34a',
        borderDownColor: '#dc2626',
        wickUpColor: '#64748b',
        wickDownColor: '#64748b',
      });
    } else {
      chart.applyOptions({
        layout: {
          background: { type: ColorType.Solid, color: '#0f141e' },
          textColor: '#9ca3af',
        },
        grid: {
          vertLines: { color: '#1b2230' },
          horzLines: { color: '#1b2230' },
        },
        rightPriceScale: { borderColor: '#242d3d' },
        timeScale: { borderColor: '#242d3d' },
      });
      series.applyOptions({
        upColor: '#22c55e',
        downColor: '#ef4444',
        borderUpColor: '#9ca3af',
        borderDownColor: '#9ca3af',
        wickUpColor: '#9ca3af',
        wickDownColor: '#9ca3af',
      });
    }
    drawingsPrimitiveRef.current?.setTheme(theme);
    sessionPrimitiveRef.current?.setTheme(theme);
  }, [theme, isLight]);

  // Reset initial viewport fit when pair or base TF changes
  useEffect(() => {
    hasFittedRef.current = false;
    lastRenderedRef.current = null;
    lastExitTimeRef.current = null;
    lastBidAskVisibleRef.current = null;
    lastBidAskPricesRef.current = null;
    lastExitWasEmptyRef.current = true;
    lastDrawingsCtxRef.current = null;
    hasMoreHistoryRef.current = true;
    loadingMoreRef.current = false;
    setIsLoadingHistory(false);
  }, [cfg.mode, cfg.instrument1, cfg.instrument2, cfg.base_tf_sec, cfg.spread_type, cfg.multiplier]);

  // Apply BB / HTF line visibility & colors only when config changes (avoid per-tick applyOptions churn)
  useEffect(() => {
    const showMtfLines = cfg.mode !== 'single' && (cfg.mtf_enabled ?? true) && (cfg.mtf_visible ?? true);
    const bb = bbRefs.current;
    bb.u1?.applyOptions({ color: cfg.main_col, visible: showMtfLines && cfg.show_main && cfg.line1 });
    bb.l1?.applyOptions({ color: cfg.main_col, visible: showMtfLines && cfg.show_main && cfg.line1 });
    bb.u2?.applyOptions({ color: cfg.main_col, visible: showMtfLines && cfg.show_main && cfg.line2 });
    bb.l2?.applyOptions({ color: cfg.main_col, visible: showMtfLines && cfg.show_main && cfg.line2 });
    bb.u3?.applyOptions({ color: cfg.main_col, visible: showMtfLines && cfg.show_main && cfg.line3 });
    bb.l3?.applyOptions({ color: cfg.main_col, visible: showMtfLines && cfg.show_main && cfg.line3 });
    bb.mid?.applyOptions({ visible: showMtfLines && cfg.show_main && cfg.show_mid });

    const hb = htfBasisRefs.current;
    hb.tf1?.applyOptions({ color: cfg.bcol1, visible: showMtfLines && cfg.bb_t1 && cfg.show_mid });
    hb.tf2?.applyOptions({ color: cfg.bcol2, visible: showMtfLines && cfg.bb_t2 && cfg.show_mid });
    hb.tf3?.applyOptions({ color: cfg.bcol3, visible: showMtfLines && cfg.bb_t3 && cfg.show_mid });

    const showFvLines = cfg.mode !== 'single' && (cfg.fv_enabled ?? false) && (cfg.fv_visible ?? true);
    const fvCol = cfg.fv_color || '#eab308';
    fvLineRef.current?.applyOptions({ color: fvCol, visible: showFvLines });
    fvUpperRef.current?.applyOptions({ color: fvCol, visible: showFvLines && (cfg.fv_show_band ?? false) });
    fvLowerRef.current?.applyOptions({ color: fvCol, visible: showFvLines && (cfg.fv_show_band ?? false) });
  }, [
    cfg.mode,
    cfg.mtf_enabled,
    cfg.mtf_visible,
    cfg.fv_enabled,
    cfg.fv_visible,
    cfg.fv_color,
    cfg.fv_show_band,
    cfg.main_col,
    cfg.show_main,
    cfg.line1,
    cfg.line2,
    cfg.line3,
    cfg.show_mid,
    cfg.bcol1,
    cfg.bcol2,
    cfg.bcol3,
    cfg.bb_t1,
    cfg.bb_t2,
    cfg.bb_t3,
  ]);

  const syncBidAskLines = useCallback((series: ISeriesApi<'Candlestick'>, ba: BidAskLiveInfo | null) => {
    if (ba) {
      if (lastBidAskVisibleRef.current !== true) {
        series.applyOptions({ priceLineVisible: false, lastValueVisible: false });
        lastBidAskVisibleRef.current = true;
      }
      const prevBa = lastBidAskPricesRef.current;
      if (entryPriceLineRef.current) {
        if (!prevBa || prevBa.entry !== ba.entry) {
          entryPriceLineRef.current.applyOptions({ price: ba.entry });
        }
      } else {
        entryPriceLineRef.current = series.createPriceLine({
          price: ba.entry,
          color: '#14b8a6',
          lineWidth: 1,
          lineStyle: LineStyle.Dashed,
          axisLabelVisible: true,
          title: 'Купить',
        });
      }
      if (exitPriceLineRef.current) {
        if (!prevBa || prevBa.exit !== ba.exit) {
          exitPriceLineRef.current.applyOptions({ price: ba.exit });
        }
      } else {
        exitPriceLineRef.current = series.createPriceLine({
          price: ba.exit,
          color: '#ef5350',
          lineWidth: 1,
          lineStyle: LineStyle.Dashed,
          axisLabelVisible: true,
          title: 'Продать',
        });
      }
      lastBidAskPricesRef.current = { entry: ba.entry, exit: ba.exit };
    } else {
      if (lastBidAskVisibleRef.current !== false) {
        series.applyOptions({ priceLineVisible: true, lastValueVisible: true });
        lastBidAskVisibleRef.current = false;
      }
      lastBidAskPricesRef.current = null;
      if (entryPriceLineRef.current) {
        series.removePriceLine(entryPriceLineRef.current);
        entryPriceLineRef.current = null;
      }
      if (exitPriceLineRef.current) {
        series.removePriceLine(exitPriceLineRef.current);
        exitPriceLineRef.current = null;
      }
    }
  }, []);

  // Update series data and colors on snapshot/config update (incremental when possible)
  useEffect(() => {
    const series = candleSeriesRef.current;
    const exitSeries = exitSeriesRef.current;
    const chart = chartRef.current;
    if (!series || !chart || !snapshot) return;

    candlesRef.current = snapshot.candles.slice();
    const showSpreadOverlays = cfg.mode !== 'single';
    const showMtf = showSpreadOverlays && (cfg.mtf_enabled ?? true) && (cfg.mtf_visible ?? true);
    const showFv = showSpreadOverlays && (cfg.fv_enabled ?? false) && (cfg.fv_visible ?? true);
    bgSignalsRef.current = showMtf ? snapshot.bgSignals.slice() : [];
    htfCandlesRef.current = showMtf ? snapshot.htfCandles.slice() : [];
    fundingRef.current = snapshot.funding ? snapshot.funding.slice() : [];
    const sig = `${cfg.mode}|${cfg.mtf_enabled ?? true}|${cfg.mtf_visible ?? true}|${cfg.fv_enabled ?? false}|${cfg.fv_visible ?? true}|${cfg.fv_rate_mode ?? 'auto'}|${cfg.fv_manual_rate ?? 14}|${cfg.fv_rate_adj ?? 0}|${cfg.fv_dividends ?? 0}|${cfg.fv_show_band ?? false}|${cfg.fv_band_pct ?? 1.5}|${cfg.instrument1}|${cfg.instrument2}|${cfg.base_tf_sec}|${cfg.spread_type}|${cfg.multiplier}|${cfg.show_bid_ask ?? true}|${cfg.len1}|${cfg.len2}|${cfg.len3}|${cfg.mult1}|${cfg.mult2}|${cfg.mult3}|${cfg.tf1_sec}|${cfg.tf2_sec}|${cfg.tf3_sec}|${cfg.show1}|${cfg.show2}|${cfg.show3}|${cfg.line1}|${cfg.line2}|${cfg.line3}|${cfg.show_main}|${cfg.show_mid}|${cfg.bb_t1}|${cfg.bb_t2}|${cfg.bb_t3}|${snapshot._syncSeq ?? 0}`;

    const bb = bbRefs.current;
    const hb = htfBasisRefs.current;

    const candles = snapshot.candles;
    const prev = lastRenderedRef.current;
    const firstCandle = candles.length > 0 ? candles[0] : null;
    const lastCandle = candles.length > 0 ? candles[candles.length - 1] : null;
    const canIncremental =
      prev !== null &&
      firstCandle !== null &&
      lastCandle !== null &&
      prev.sig === sig &&
      firstCandle.time === prev.firstTime &&
      lastCandle.time >= prev.lastTime &&
      candles.length - prev.count >= 0 &&
      candles.length - prev.count <= 1;

    if (canIncremental && lastCandle && firstCandle) {
      series.update(toMainCandleData(lastCandle));

      if (showMtf) {
        const updateLastLine = (line: ISeriesApi<'Line'> | undefined, pts: Array<{ time: number; value: number }>) => {
          if (!line || pts.length === 0) return;
          const pt = pts[pts.length - 1];
          line.update({ time: pt.time as Time, value: pt.value });
        };
        updateLastLine(bb.u1, snapshot.bbMain.u1);
        updateLastLine(bb.l1, snapshot.bbMain.l1);
        updateLastLine(bb.u2, snapshot.bbMain.u2);
        updateLastLine(bb.l2, snapshot.bbMain.l2);
        updateLastLine(bb.u3, snapshot.bbMain.u3);
        updateLastLine(bb.l3, snapshot.bbMain.l3);
        updateLastLine(bb.mid, snapshot.bbMain.mid);
        updateLastLine(hb.tf1, snapshot.htfBasis.tf1);
        updateLastLine(hb.tf2, snapshot.htfBasis.tf2);
        updateLastLine(hb.tf3, snapshot.htfBasis.tf3);
      }
      if (showFv && snapshot.fairValue) {
        const updateLastLine = (line: ISeriesApi<'Line'> | null, pts: Array<{ time: number; value: number }> | undefined) => {
          if (!line || !pts || pts.length === 0) return;
          const pt = pts[pts.length - 1];
          line.update({ time: pt.time as Time, value: pt.value });
        };
        updateLastLine(fvLineRef.current, snapshot.fairValue.mid);
        if (cfg.fv_show_band) {
          updateLastLine(fvUpperRef.current, snapshot.fairValue.upper);
          updateLastLine(fvLowerRef.current, snapshot.fairValue.lower);
        }
      }
      lastRenderedRef.current = {
        sig,
        count: candles.length,
        firstTime: firstCandle.time,
        lastTime: lastCandle.time,
      };
    } else {
      const isPrepend =
        prev !== null &&
        firstCandle !== null &&
        prev.sig === sig &&
        candles.length > prev.count &&
        firstCandle.time < prev.firstTime;
      const prevRange = isPrepend ? chart.timeScale().getVisibleLogicalRange() : null;

      const candleData: CandlestickData<Time>[] = candles.map(toMainCandleData);
      series.setData(candleData);

      const toLineData = (pts: Array<{ time: number; value: number }>): LineData<Time>[] =>
        pts.map((p) => ({ time: p.time as Time, value: p.value }));

      bb.u1?.setData(showMtf ? toLineData(snapshot.bbMain.u1) : []);
      bb.l1?.setData(showMtf ? toLineData(snapshot.bbMain.l1) : []);
      bb.u2?.setData(showMtf ? toLineData(snapshot.bbMain.u2) : []);
      bb.l2?.setData(showMtf ? toLineData(snapshot.bbMain.l2) : []);
      bb.u3?.setData(showMtf ? toLineData(snapshot.bbMain.u3) : []);
      bb.l3?.setData(showMtf ? toLineData(snapshot.bbMain.l3) : []);
      bb.mid?.setData(showMtf ? toLineData(snapshot.bbMain.mid) : []);

      hb.tf1?.setData(showMtf ? toLineData(snapshot.htfBasis.tf1) : []);
      hb.tf2?.setData(showMtf ? toLineData(snapshot.htfBasis.tf2) : []);
      hb.tf3?.setData(showMtf ? toLineData(snapshot.htfBasis.tf3) : []);

      fvLineRef.current?.setData(showFv && snapshot.fairValue ? toLineData(snapshot.fairValue.mid) : []);
      fvUpperRef.current?.setData(
        showFv && (cfg.fv_show_band ?? false) && snapshot.fairValue ? toLineData(snapshot.fairValue.upper) : [],
      );
      fvLowerRef.current?.setData(
        showFv && (cfg.fv_show_band ?? false) && snapshot.fairValue ? toLineData(snapshot.fairValue.lower) : [],
      );

      if (lastCandle && firstCandle) {
        lastRenderedRef.current = {
          sig,
          count: candles.length,
          firstTime: firstCandle.time,
          lastTime: lastCandle.time,
        };
      }
      if (isPrepend && prevRange && prev) {
        const added = candles.length - prev.count;
        chart.timeScale().setVisibleLogicalRange({
          from: prevRange.from + added,
          to: prevRange.to + added,
        });
      } else if (!hasFittedRef.current && candleData.length > 0) {
        const visibleCount = Math.min(140, candleData.length);
        chart.timeScale().setVisibleLogicalRange({
          from: candleData.length - visibleCount,
          to: candleData.length + 5,
        });
        hasFittedRef.current = true;
      }
    }

    const exitCandles = showSpreadOverlays ? snapshot.exitCandles ?? [] : [];
    if (exitSeries) {
      if (exitCandles.length === 0) {
        if (!lastExitWasEmptyRef.current) {
          exitSeries.setData([]);
          lastExitWasEmptyRef.current = true;
        }
        lastExitTimeRef.current = null;
      } else {
        const lastExit = exitCandles[exitCandles.length - 1];
        const prevExitTime = lastExitTimeRef.current;
        if (canIncremental && !lastExitWasEmptyRef.current && prevExitTime !== null && lastExit.time >= prevExitTime) {
          exitSeries.update({
            time: lastExit.time as Time,
            open: lastExit.open,
            high: lastExit.high,
            low: lastExit.low,
            close: lastExit.close,
          });
        } else {
          exitSeries.setData(
            exitCandles.map((c) => ({
              time: c.time as Time,
              open: c.open,
              high: c.high,
              low: c.low,
              close: c.close,
            })),
          );
        }
        lastExitWasEmptyRef.current = false;
        lastExitTimeRef.current = lastExit.time;
      }
    }

    const ba = showSpreadOverlays ? snapshot.bidAsk ?? null : null;
    syncBidAskLines(series, ba);

    const lastTs = lastCandle ? lastCandle.time : 0;
    const bgSignalsList = bgSignalsRef.current;
    const lastBg = bgSignalsList.length > 0 ? bgSignalsList[bgSignalsList.length - 1] : null;
    const bgSig = `${showMtf}|${bgSignalsList.length}|${lastBg ? `${lastBg.time}:${lastBg.direction}:${lastBg.level}:${lastBg.opacity}` : ''}|${cfg.use_bg}|${cfg.up_col}|${cfg.dn_col}|${cfg.op1}|${cfg.op2}|${cfg.op3}`;
    if (lastBgSigRef.current !== bgSig) {
      bgPrimitiveRef.current?.setData(bgSignalsList, cfg);
      lastBgSigRef.current = bgSig;
    }

    const fundingList = fundingRef.current;
    const fundingSig = fundingList.map((f) => `${f.symbol}:${f.events?.length ?? 0}`).join('|');
    const sessionSig = `${candles.length}|${lastTs}|${cfg.base_tf_sec}|${fundingSig}`;
    if (lastSessionCtxRef.current !== sessionSig) {
      sessionPrimitiveRef.current?.setContext(candlesRef.current, cfg.base_tf_sec, fundingList);
      lastSessionCtxRef.current = sessionSig;
    }

    const htfList = htfCandlesRef.current;
    const htfTail = htfList.slice(-3).map((h) => `${h.tfIndex}:${h.tStart}:${h.high}:${h.low}:${h.close}`).join('|');
    const htfSig = `${showMtf}|${htfList.length}|${htfTail}|${cfg.show1}|${cfg.show2}|${cfg.show3}|${cfg.up1}|${cfg.dn1}|${cfg.up2}|${cfg.dn2}|${cfg.up3}|${cfg.dn3}`;
    if (lastHtfSigRef.current !== htfSig) {
      htfPrimitiveRef.current?.setData(htfList, cfg);
      lastHtfSigRef.current = htfSig;
    }

    const dCtx = lastDrawingsCtxRef.current;
    if (!dCtx || dCtx.count !== candles.length || dCtx.lastTime !== lastTs || dCtx.tf !== cfg.base_tf_sec) {
      drawingsPrimitiveRef.current?.setContext(candlesRef.current, cfg.base_tf_sec);
      lastDrawingsCtxRef.current = { count: candles.length, lastTime: lastTs, tf: cfg.base_tf_sec };
    }
  }, [snapshot, cfg, syncBidAskLines]);

  // Imperative live tick subscription (bypasses top-level App state & full array copies)
  useEffect(() => {
    if (!subscribePaneTicks) return;
    return subscribePaneTicks(pane.id, (tick) => {
      const series = candleSeriesRef.current;
      const exitSeries = exitSeriesRef.current;
      const chart = chartRef.current;
      const prevRendered = lastRenderedRef.current;
      if (!series || !chart || !tick.candle || !prevRendered) return;

      const curCfg = cfgRef.current;
      const showSpreadOverlays = curCfg.mode !== 'single';
      const showMtf = showSpreadOverlays && (curCfg.mtf_enabled ?? true) && (curCfg.mtf_visible ?? true);
      const candles = candlesRef.current;
      const lastC = candles.length > 0 ? candles[candles.length - 1] : null;
      if (lastC && lastC.time === tick.candle.time) {
        candles[candles.length - 1] = tick.candle;
      } else if (!lastC || tick.candle.time > lastC.time) {
        candles.push(tick.candle);
        if (candles.length > 2600 && prevRendered.count <= 2100) {
          candles.splice(0, candles.length - 2000);
        }
      } else {
        return;
      }

      series.update(toMainCandleData(tick.candle));
      lastRenderedRef.current = {
        sig: prevRendered.sig,
        count: candles.length,
        firstTime: candles[0].time,
        lastTime: tick.candle.time,
      };

      if (showSpreadOverlays) {
        if (showMtf) {
          const bb = bbRefs.current;
          const hb = htfBasisRefs.current;
          const updateLinePt = (line: ISeriesApi<'Line'> | undefined, pt: { time: number; value: number } | undefined) => {
            if (line && pt) line.update({ time: pt.time as Time, value: pt.value });
          };
          updateLinePt(bb.u1, tick.bbMain.u1);
          updateLinePt(bb.l1, tick.bbMain.l1);
          updateLinePt(bb.u2, tick.bbMain.u2);
          updateLinePt(bb.l2, tick.bbMain.l2);
          updateLinePt(bb.u3, tick.bbMain.u3);
          updateLinePt(bb.l3, tick.bbMain.l3);
          updateLinePt(bb.mid, tick.bbMain.mid);
          updateLinePt(hb.tf1, tick.htfBasis.tf1);
          updateLinePt(hb.tf2, tick.htfBasis.tf2);
          updateLinePt(hb.tf3, tick.htfBasis.tf3);
        }

        if ((curCfg.fv_enabled ?? false) && (curCfg.fv_visible ?? true) && tick.fairValue) {
          const updateFvPt = (line: ISeriesApi<'Line'> | null, pt: { time: number; value: number } | undefined) => {
            if (line && pt) line.update({ time: pt.time as Time, value: pt.value });
          };
          updateFvPt(fvLineRef.current, tick.fairValue.mid);
          if (curCfg.fv_show_band) {
            updateFvPt(fvUpperRef.current, tick.fairValue.upper);
            updateFvPt(fvLowerRef.current, tick.fairValue.lower);
          }
        }

        if (exitSeries && tick.exitCandle) {
          const prevExitTime = lastExitTimeRef.current;
          if (!lastExitWasEmptyRef.current && prevExitTime !== null && tick.exitCandle.time >= prevExitTime) {
            exitSeries.update({
              time: tick.exitCandle.time as Time,
              open: tick.exitCandle.open,
              high: tick.exitCandle.high,
              low: tick.exitCandle.low,
              close: tick.exitCandle.close,
            });
          } else {
            exitSeries.setData([
              {
                time: tick.exitCandle.time as Time,
                open: tick.exitCandle.open,
                high: tick.exitCandle.high,
                low: tick.exitCandle.low,
                close: tick.exitCandle.close,
              },
            ]);
          }
          lastExitWasEmptyRef.current = false;
          lastExitTimeRef.current = tick.exitCandle.time;
        }

        if (tick.bidAsk !== undefined) {
          syncBidAskLines(series, tick.bidAsk ?? null);
        }

        if (showMtf) {
          const bgList = bgSignalsRef.current;
          if (tick.bgSignal) {
            const lastBg = bgList.length > 0 ? bgList[bgList.length - 1] : null;
            if (lastBg && lastBg.time === tick.bgSignal.time) {
              bgList[bgList.length - 1] = tick.bgSignal;
            } else if (!lastBg || tick.bgSignal.time > lastBg.time) {
              bgList.push(tick.bgSignal);
              if (bgList.length > 2600 && prevRendered.count <= 2100) {
                bgList.splice(0, bgList.length - 2000);
              }
            }
          } else if (bgList.length > 0 && bgList[bgList.length - 1].time === tick.candle.time) {
            bgList.pop();
          }
          const curLastBg = bgList.length > 0 ? bgList[bgList.length - 1] : null;
          const bgSig = `${showMtf}|${bgList.length}|${curLastBg ? `${curLastBg.time}:${curLastBg.direction}:${curLastBg.level}:${curLastBg.opacity}` : ''}|${curCfg.use_bg}|${curCfg.up_col}|${curCfg.dn_col}|${curCfg.op1}|${curCfg.op2}|${curCfg.op3}`;
          if (lastBgSigRef.current !== bgSig) {
            bgPrimitiveRef.current?.setData(bgList, curCfg);
            lastBgSigRef.current = bgSig;
          }

          const htfList = htfCandlesRef.current;
          for (const hc of tick.htfCandles) {
            let foundIdx = -1;
            for (let i = htfList.length - 1; i >= 0; i--) {
              if (htfList[i].tfIndex === hc.tfIndex && htfList[i].tStart === hc.tStart) {
                foundIdx = i;
                break;
              }
            }
            if (foundIdx >= 0) htfList[foundIdx] = hc;
            else htfList.push(hc);
          }
          if (htfList.length > 400 && candles.length > 0) {
            const minT = candles[0].time;
            htfCandlesRef.current = htfList.filter((h) => h.tEnd >= minT);
          }
          const curHtf = htfCandlesRef.current;
          const htfTail = curHtf.slice(-3).map((h) => `${h.tfIndex}:${h.tStart}:${h.high}:${h.low}:${h.close}`).join('|');
          const htfSig = `${showMtf}|${curHtf.length}|${htfTail}|${curCfg.show1}|${curCfg.show2}|${curCfg.show3}|${curCfg.up1}|${curCfg.dn1}|${curCfg.up2}|${curCfg.dn2}|${curCfg.up3}|${curCfg.dn3}`;
          if (lastHtfSigRef.current !== htfSig) {
            htfPrimitiveRef.current?.setData(curHtf, curCfg);
            lastHtfSigRef.current = htfSig;
          }
        }
      }

      if (tick.funding !== undefined) {
        fundingRef.current = tick.funding;
      }
      const fundingList = fundingRef.current;
      const fundingSig = fundingList.map((f) => `${f.symbol}:${f.events?.length ?? 0}`).join('|');
      const sessionSig = `${candles.length}|${tick.candle.time}|${curCfg.base_tf_sec}|${fundingSig}`;
      if (lastSessionCtxRef.current !== sessionSig) {
        sessionPrimitiveRef.current?.setContext(candles, curCfg.base_tf_sec, fundingList);
        lastSessionCtxRef.current = sessionSig;
      }

      const dCtx = lastDrawingsCtxRef.current;
      if (!dCtx || dCtx.count !== candles.length || dCtx.lastTime !== tick.candle.time || dCtx.tf !== curCfg.base_tf_sec) {
        drawingsPrimitiveRef.current?.setContext(candles, curCfg.base_tf_sec);
        lastDrawingsCtxRef.current = { count: candles.length, lastTime: tick.candle.time, tf: curCfg.base_tf_sec };
      }

      setLiveOverlay((prev) => {
        const nextLastPrice = tick.lastPrice !== undefined ? tick.lastPrice : (prev?.lastPrice ?? null);
        const nextTable = tick.table !== undefined ? tick.table : (prev?.table ?? null);
        const nextLegs = tick.legs !== undefined ? tick.legs : (prev?.legs ?? null);
        const nextFunding = tick.funding !== undefined ? tick.funding : prev?.funding;
        const nextFvInfo = tick.fairValueInfo !== undefined ? tick.fairValueInfo : prev?.fairValueInfo;
        if (
          prev &&
          prev.lastPrice === nextLastPrice &&
          sameTable(prev.table, nextTable) &&
          sameLegs(prev.legs, nextLegs) &&
          sameFunding(prev.funding, nextFunding) &&
          sameFairValueInfo(prev.fairValueInfo, nextFvInfo)
        ) {
          return prev;
        }
        return {
          lastPrice: nextLastPrice,
          table: nextTable,
          legs: nextLegs,
          funding: nextFunding,
          fairValueInfo: nextFvInfo,
        };
      });
    });
  }, [pane.id, subscribePaneTicks, syncBidAskLines]);

  // Sync persisted drawings
  useEffect(() => {
    drawingsPrimitiveRef.current?.setDrawings(drawings);
  }, [drawings]);

  // Sync horizontal alert PriceLines (create, update, remove)
  useEffect(() => {
    const series = candleSeriesRef.current;
    if (!series) return;

    const activeIds = new Set(alerts.map((a) => a.id));
    for (const [id, line] of priceLinesRef.current.entries()) {
      if (!activeIds.has(id)) {
        series.removePriceLine(line);
        priceLinesRef.current.delete(id);
      }
    }

    for (const a of alerts) {
      const existing = priceLinesRef.current.get(a.id);
      const srcTag =
        !isSingle && a.triggerSource === 'entry'
          ? 'Куп '
          : !isSingle && a.triggerSource === 'exit'
          ? 'Прод '
          : '';
      const title = `🔔 ${srcTag}${a.direction === 'above' ? '▲' : '▼'}`;
      const color = a.style?.color || (isLight ? '#ea580c' : '#f59e0b');
      const lineWidth = (a.style?.lineWidth ?? (isLight ? 2 : 1)) as 1 | 2 | 3 | 4;
      const lineStyle = toChartLineStyle(a.style?.lineStyle ?? 'dashed');
      if (existing) {
        existing.applyOptions({ price: a.price, title, color, lineWidth, lineStyle });
      } else {
        const line = series.createPriceLine({
          price: a.price,
          color,
          lineWidth,
          lineStyle,
          axisLabelVisible: true,
          title,
        });
        priceLinesRef.current.set(a.id, line);
      }
    }
  }, [alerts, isLight]);

  const effectiveLastPrice = liveOverlay?.lastPrice ?? snapshot?.lastPrice;
  const tbl = !isSingle ? (liveOverlay?.table ?? snapshot?.table ?? null) : null;
  const legs = !isSingle ? (liveOverlay?.legs ?? snapshot?.legs ?? null) : null;
  const effectiveFunding = liveOverlay?.funding ?? snapshot?.funding;
  const effectiveFvInfo = liveOverlay?.fairValueInfo !== undefined ? liveOverlay.fairValueInfo : (snapshot?.fairValueInfo ?? null);
  const lotValue1 = legs?.lotValue1;
  const lotValue2 = legs?.lotValue2;
  const minPos = useMemo(
    () => (lotValue1 !== undefined && lotValue2 !== undefined ? findMinBalancedPosition(lotValue1, lotValue2) : null),
    [lotValue1, lotValue2],
  );
  const parsedLots1 = customLots1Input === null ? minPos?.lots1 ?? 1 : Number(customLots1Input);
  const activeCalc = useMemo(
    () =>
      lotValue1 !== undefined &&
      lotValue2 !== undefined &&
      Number.isFinite(parsedLots1) &&
      parsedLots1 >= 1
        ? calcPositionForLots1(lotValue1, lotValue2, parsedLots1)
        : null,
    [lotValue1, lotValue2, parsedLots1],
  );

  const commitTextDrawing = () => {
    if (!pendingText) return;
    const label = pendingText.value.trim();
    if (label) {
      onCreateDrawing(pane.id, 'text', {
        ...getDrawingPreset('text'),
        t1: pendingText.t1,
        p1: pendingText.p1,
        text: label,
      });
    }
    setPendingText(null);
    onSelectTool('cursor');
  };

  const renderRuler = () => {
    if (!ruler) return null;
    const left = Math.min(ruler.startX, ruler.currX);
    const top = Math.min(ruler.startY, ruler.currY);
    const width = Math.max(2, Math.abs(ruler.currX - ruler.startX));
    const height = Math.max(2, Math.abs(ruler.currY - ruler.startY));
    const diff = ruler.currPrice - ruler.startPrice;
    const pct = ruler.startPrice !== 0 ? (diff / ruler.startPrice) * 100 : 0;
    const isUp = diff >= 0;
    const barsCount =
      ruler.startLogical !== null && ruler.currLogical !== null
        ? Math.abs(Math.round(ruler.currLogical - ruler.startLogical))
        : null;

    const labelLeft = Math.max(8, left + width / 2 - 65);
    const labelTop = isUp ? Math.max(8, top - 34) : top + height + 6;

    return (
      <div className="ruler-layer">
        <div
          className={`ruler-box ${isUp ? 'ruler-up' : 'ruler-down'}`}
          style={{ left, top, width, height }}
        />
        <div
          className={`ruler-label ${isUp ? 'ruler-up' : 'ruler-down'}`}
          style={{ left: labelLeft, top: labelTop }}
        >
          <span className="ruler-pct">
            {pct >= 0 ? '+' : ''}
            {pct.toFixed(2)}%
          </span>
          <span className="ruler-diff">
            ({diff >= 0 ? '+' : ''}
            {diff.toFixed(3)})
          </span>
          {barsCount !== null && <span className="ruler-bars">{barsCount} бар.</span>}
        </div>
      </div>
    );
  };

  return (
    <div
      className={`chart-pane${hidden ? ' pane-hidden' : ''}${isDragging ? ' pane-dragging' : ''}${isDragOver ? ' pane-drag-over' : ''}`}
      onMouseDown={() => onActivatePane(pane.id)}
      onDragOver={(e) => {
        if (!canDrag) return;
        e.preventDefault();
        e.dataTransfer.dropEffect = 'move';
        onDragOverSlot?.(slotIndex);
      }}
      onDrop={(e) => {
        if (!canDrag) return;
        e.preventDefault();
        onDropOnSlot?.(slotIndex);
      }}
    >
      <div
        className="pane-header"
        draggable={canDrag}
        onDragStart={(e) => {
          if (!canDrag) return;
          const target = e.target as HTMLElement | null;
          if (target?.closest('button, input, select')) {
            e.preventDefault();
            return;
          }
          e.dataTransfer.effectAllowed = 'move';
          e.dataTransfer.setData('text/plain', pane.id);
          onDragStartPane?.(pane.id);
        }}
        onDragEnd={() => onDragEndPane?.()}
      >
        <div className="pane-title-group">
          {canDrag && (
            <span
              className="pane-drag-handle"
              title="Перетащите за шапку, чтобы поменять окна местами"
            >
              <GripVertical size={13} />
            </span>
          )}
          <button
            type="button"
            className="pane-pair pane-pair-btn"
            onClick={() => onQuickEditPair(pane)}
            title={isSingle ? 'Сменить инструмент' : 'Сменить пару / спред'}
          >
            {isSingle ? cfg.instrument1 : `${cfg.instrument1}/${cfg.instrument2}`}
          </button>
          <span className="pane-meta">
            {isSingle ? '1 тикер' : `${cfg.spread_type === 'Divide' ? '÷' : '−'} ×${cfg.multiplier}`}
          </span>
          {effectiveLastPrice !== null && effectiveLastPrice !== undefined && (
            <span className="pane-price">{effectiveLastPrice.toFixed(3)}</span>
          )}
        </div>

        <div className="pane-actions">
          <div className="tf-selector" ref={tfMenuRef}>
            <div className="tf-group">
              {TF_BUTTONS.filter((b) => pinnedTfs.includes(b.sec) || b.sec === cfg.base_tf_sec).map((b) => (
                <button
                  key={b.sec}
                  type="button"
                  className={`tf-btn ${cfg.base_tf_sec === b.sec ? 'active' : ''}`}
                  onClick={() => onChangeTf(pane.id, b.sec)}
                >
                  {b.label}
                </button>
              ))}
              <button
                type="button"
                className={`tf-dropdown-trigger ${tfMenuOpen ? 'open' : ''}`}
                onClick={() => {
                  setTfMenuOpen((v) => !v);
                  setIndMenuOpen(false);
                }}
                title="Все таймфреймы (нажмите ★ чтобы закрепить)"
                aria-expanded={tfMenuOpen}
              >
                <ChevronDown size={12} />
              </button>
            </div>

            {tfMenuOpen && (
              <div className="tf-dropdown" role="menu">
                {TF_BUTTONS.map((b) => {
                  const isPinned = pinnedTfs.includes(b.sec);
                  const isActive = cfg.base_tf_sec === b.sec;
                  return (
                    <div
                      key={b.sec}
                      className={`tf-dropdown-item ${isActive ? 'active' : ''}`}
                      role="menuitem"
                      onClick={() => {
                        onChangeTf(pane.id, b.sec);
                        setTfMenuOpen(false);
                      }}
                    >
                      <span className="tf-dropdown-label">{b.label}</span>
                      <button
                        type="button"
                        className={`tf-star-btn ${isPinned ? 'pinned' : ''}`}
                        onClick={(e) => {
                          e.stopPropagation();
                          onTogglePinTf(b.sec);
                        }}
                        title={isPinned ? 'Открепить таймфрейм' : 'Закрепить таймфрейм'}
                        aria-label={isPinned ? `Открепить ${b.label}` : `Закрепить ${b.label}`}
                      >
                        <Star size={12} fill={isPinned ? 'currentColor' : 'none'} />
                      </button>
                    </div>
                  );
                })}
              </div>
            )}
          </div>

          {!isSingle && (
            <div className="ind-menu-wrap" ref={indMenuRef}>
              <button
                type="button"
                className={`pane-icon-btn ind-trigger-btn ${mtfEnabled || fvEnabled ? 'active' : ''}`}
                onClick={() => {
                  setIndMenuOpen((v) => !v);
                  setTfMenuOpen(false);
                }}
                title="Индикаторы"
                aria-expanded={indMenuOpen}
              >
                <Layers size={13} />
                <span className="ind-trigger-label">Индикаторы</span>
              </button>

              {indMenuOpen && (
                <div className="indicators-dropdown" role="menu">
                  <div className="indicators-dropdown-title">Индикаторы</div>
                  {INDICATOR_CATALOG.filter((item) => !item.spreadOnly || !isSingle).map((item) => {
                    const active = item.id === 'mtf' ? mtfEnabled : item.id === 'fair_value' ? fvEnabled : false;
                    return (
                      <button
                        key={item.id}
                        type="button"
                        className={`indicator-catalog-item ${active ? 'active' : ''}`}
                        onClick={() => {
                          if (item.id === 'mtf') {
                            onToggleMtf(pane.id, !mtfEnabled);
                          } else if (item.id === 'fair_value') {
                            onToggleFv(pane.id, !fvEnabled);
                          }
                          setIndMenuOpen(false);
                        }}
                      >
                        <span className="indicator-catalog-info">
                          <strong>{item.name}</strong>
                          <small>{item.description}</small>
                        </span>
                        <span className="indicator-catalog-check">
                          {active && <Check size={14} />}
                        </span>
                      </button>
                    );
                  })}
                </div>
              )}
            </div>
          )}

          {!isSingle && (
            <button
              type="button"
              className={`tf-btn ba-toggle-btn ${(cfg.show_bid_ask ?? true) ? 'active' : ''}`}
              onClick={() => onToggleBidAsk(pane.id, !(cfg.show_bid_ask ?? true))}
              title={
                (cfg.show_bid_ask ?? true)
                  ? 'Режим Bid/Ask (Купить/Продать) — нажмите для обычных свечей'
                  : 'Обычные свечи — нажмите для Bid/Ask (Купить/Продать)'
              }
            >
              B/A
            </button>
          )}

          {!isSingle && (
            <button
              type="button"
              className={`pane-icon-btn ${showPosBar ? 'pos-bar-active' : ''}`}
              onClick={() => setShowPosBar((v) => !v)}
              title={showPosBar ? 'Скрыть калькулятор позиции' : 'Показать калькулятор позиции'}
            >
              <Scale size={13} />
            </button>
          )}

          <div className="alert-pill-wrap">
            <button
              type="button"
              className={`pane-icon-btn ${alerts.length > 0 ? 'has-alerts' : ''}`}
              onClick={() => setShowAlertList((v) => !v)}
              title="Активные алерты"
            >
              <Bell size={13} />
              {alerts.length > 0 && <span>{alerts.length}</span>}
            </button>

            {showAlertList && alerts.length > 0 && (
              <div className="alert-popover">
                <div className="alert-popover-title">Алерты ({alerts.length})</div>
                {alerts.map((a) => (
                  <div key={a.id} className="alert-popover-row">
                    <span>
                      {a.direction === 'above' ? '▲' : '▼'} {a.price.toFixed(4)}
                      {!isSingle && a.triggerSource === 'entry' && ' · Купить'}
                      {!isSingle && a.triggerSource === 'exit' && ' · Продать'}
                    </span>
                    <button
                      type="button"
                      className="alert-del-btn"
                      onClick={() => onDeleteAlert(a.id)}
                      title="Удалить алерт"
                    >
                      <X size={12} />
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>

          {canMaximize && onToggleMaximize && (
            <button
              type="button"
              className="pane-icon-btn"
              onClick={() => onToggleMaximize(pane.id)}
              title={isMaximized ? 'Вернуть прежний вид' : 'Развернуть на весь экран'}
            >
              {isMaximized ? <Minimize2 size={13} /> : <Maximize2 size={13} />}
            </button>
          )}

          <button
            type="button"
            className="pane-icon-btn"
            onClick={() => onOpenSettings(pane)}
            title="Настройки окна"
          >
            <Settings size={13} />
          </button>

          <button
            type="button"
            className="pane-icon-btn pane-close-btn"
            onClick={() => onDeletePane(pane.id)}
            title="Закрыть окно"
          >
            <X size={13} />
          </button>
        </div>
      </div>

      {!isSingle && showPosBar && legs && minPos && (
        <div className="pos-calc-bar">
          <button
            type="button"
            className={`pos-min-chip ${minPos.foundUnderOnePct ? '' : 'warn'}`}
            onClick={() => setCustomLots1Input(null)}
            title={`Нажмите, чтобы подставить минимум (${minPos.lots1} лот ${cfg.instrument1} / ${minPos.lots2} лот ${cfg.instrument2}: ${formatRub(minPos.cost1)} vs ${formatRub(minPos.cost2)}, перекос ${formatSignedRub(minPos.diffRub)} / ${formatSignedPct(minPos.diffPct)})`}
          >
            <span>{minPos.foundUnderOnePct ? 'Мин <1%:' : 'Мин:'}</span>
            <strong>
              {minPos.lots1} / {minPos.lots2}
            </strong>
            <span>
              лот · {formatRub(minPos.cost1)} ({formatSignedPct(minPos.diffPct)})
            </span>
          </button>

          <span className="pos-calc-sep" />

          <div className="pos-calc-entry">
            <span
              className="pos-leg-label"
              title={
                legs.market1 === 'futures'
                  ? `${cfg.instrument1} (фьюч): котир. ${legs.price1} · контр. ≈ ${formatRub(legs.lotValue1)}`
                  : `${cfg.instrument1}: ${legs.price1} ₽ × ${legs.lotSize1} шт = ${legs.lotValue1} ₽/лот`
              }
            >
              {cfg.instrument1}
            </span>
            <span className="pos-lot-input-wrap">
              <input
                type="number"
                min={1}
                step={1}
                className="pos-lot-input"
                value={customLots1Input ?? String(minPos.lots1)}
                onFocus={() => setLotInputFocused(true)}
                onBlur={() => setLotInputFocused(false)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === 'Escape') {
                    e.currentTarget.blur();
                  }
                }}
                onChange={(e) => setCustomLots1Input(e.target.value)}
                aria-label={`Лоты ${cfg.instrument1}`}
              />
              {lotInputFocused && (
                <span className="pos-mult-popover">
                  <button
                    type="button"
                    className="pos-mult-btn"
                    onMouseDown={(e) => {
                      e.preventDefault();
                      const currentLots =
                        Number.isFinite(parsedLots1) && parsedLots1 >= 1 ? Math.round(parsedLots1) : minPos.lots1;
                      setCustomLots1Input(String(currentLots * 2));
                    }}
                    title="Умножить текущий лот на 2"
                  >
                    ×2
                  </button>
                  <button
                    type="button"
                    className="pos-mult-btn"
                    onMouseDown={(e) => {
                      e.preventDefault();
                      const currentLots =
                        Number.isFinite(parsedLots1) && parsedLots1 >= 1 ? Math.round(parsedLots1) : minPos.lots1;
                      setCustomLots1Input(String(currentLots * 5));
                    }}
                    title="Умножить текущий лот на 5"
                  >
                    ×5
                  </button>
                </span>
              )}
            </span>
            <span className="pos-arrow">→</span>
            <span
              className="pos-leg-label"
              title={
                legs.market2 === 'futures'
                  ? `${cfg.instrument2} (фьюч): котир. ${legs.price2} · контр. ≈ ${formatRub(legs.lotValue2)}`
                  : `${cfg.instrument2}: ${legs.price2} ₽ × ${legs.lotSize2} шт = ${legs.lotValue2} ₽/лот`
              }
            >
              {cfg.instrument2}:
            </span>
            <strong className="pos-lot-val2">{activeCalc ? activeCalc.lots2 : '—'}</strong>
            <span>лот</span>
            {activeCalc && (
              <span className="pos-money">
                · {formatRub(activeCalc.cost1)} / {formatRub(activeCalc.cost2)} ({formatSignedRub(activeCalc.diffRub)},{' '}
                {formatSignedPct(activeCalc.diffPct)})
              </span>
            )}
          </div>
        </div>
      )}

      <div className="pane-canvas-wrap">
        <div
          ref={containerRef}
          className="pane-canvas"
          style={{
            touchAction: activeTool !== 'cursor' ? 'none' : 'auto',
          }}
        />
          {renderRuler()}

          <div className="chart-top-left-stack">
            {effectiveFunding && effectiveFunding.length > 0 && (
              <div className="funding-overlay">
              {effectiveFunding.map((f) => {
                const primaryClean = Math.abs(f.primaryRubPerLot) < 1e-6 ? 0 : f.primaryRubPerLot;
                const longRub = Math.abs(primaryClean) < 1e-6 ? 0 : -primaryClean;
                const shortRub = primaryClean;
                const isCardOpen = hoveredFundingSym === f.symbol || pinnedFundingSym === f.symbol;
                const userLots = !isSingle
                  ? f.legIndex === 1
                    ? activeCalc?.lots1 ?? minPos?.lots1 ?? 1
                    : activeCalc?.lots2 ?? minPos?.lots2 ?? 1
                  : 1;

                let phaseTag = '18:50 мск';
                let phaseSub = '';
                switch (f.statusPhase) {
                  case 'intraday_forecast':
                    if (f.forecastSource === 'cbrf_exact') {
                      phaseTag = 'Прогноз ЦБ 18:50';
                      phaseSub = `(курс ЦБ зафиксирован)${
                        f.settledRubPerLot !== null ? ` · Вчера: ${formatSignedRubExact(f.settledRubPerLot)}` : ''
                      }`;
                    } else if (f.forecastSource === 'otc_est') {
                      phaseTag = 'Оценка 18:50';
                      phaseSub = `(внебирж. ${f.forecastMinutes}/330м)${
                        f.settledRubPerLot !== null ? ` · Вчера: ${formatSignedRubExact(f.settledRubPerLot)}` : ''
                      }`;
                    } else {
                      phaseTag = 'Прогноз 18:50';
                      phaseSub = `(${f.forecastMinutes}/520м)${
                        f.settledRubPerLot !== null ? ` · Вчера: ${formatSignedRubExact(f.settledRubPerLot)}` : ''
                      }`;
                    }
                    break;
                  case 'intraday_waiting':
                    if (f.forecastSource === 'cbrf_waiting') {
                      phaseTag = 'Вчера 18:50';
                      phaseSub = '· ждём курс ЦБ (~17:00)';
                    } else {
                      phaseTag = f.hasSpotForecast ? 'Вчера 18:50' : 'Факт 18:50';
                      phaseSub = f.hasSpotForecast ? '· ждём прогноз 10:00' : '· без онлайн-спота';
                    }
                    break;
                  case 'settled_today':
                    phaseTag = 'Факт сегодня 18:50';
                    phaseSub = '· След. завтра с 10:00';
                    break;
                  case 'settled_today_fri':
                    phaseTag = 'Факт сегодня 18:50';
                    phaseSub = '· След. в пн с 10:00';
                    break;
                  case 'overnight':
                    phaseTag = 'Вчера 18:50';
                    phaseSub = '· Прогноз с 10:00 мск';
                    break;
                  case 'overnight_mon':
                    phaseTag = 'Факт пт 18:50';
                    phaseSub = '· Прогноз с 10:00 мск';
                    break;
                  case 'weekend':
                    phaseTag = 'Факт пт 18:50';
                    phaseSub = '· Выходной, прогноз в пн 10:00';
                    break;
                }

                const isSettledToday =
                  f.statusPhase === 'settled_today' || f.statusPhase === 'settled_today_fri';

                let cardForecastText = 'сбор минутных данных (от 3 мин)';
                if (f.statusPhase === 'intraday_forecast' && f.forecastRubPerLot !== null) {
                  if (f.forecastSource === 'cbrf_exact') {
                    cardForecastText = `${formatSignedRubExact(f.forecastRubPerLot)}/лот (по курсу ЦБ ${f.forecastRefRate ?? '—'}, VWAP ${f.forecastVwap ?? '—'})`;
                  } else if (f.forecastSource === 'otc_est') {
                    cardForecastText = `${formatSignedRubExact(f.forecastRubPerLot)}/лот (ориентир внебирж. ${f.forecastRefRate ?? '—'}, VWAP ${f.forecastVwap ?? '—'}, ${f.forecastMinutes} из 330 мин)`;
                  } else {
                    cardForecastText = `${formatSignedRubExact(f.forecastRubPerLot)}/лот (${f.forecastMinutes} из 520 мин)`;
                  }
                } else if (f.statusPhase === 'intraday_waiting' && f.forecastSource === 'cbrf_waiting') {
                  cardForecastText = `ждём курс ЦБ РФ (~17:00 мск)${f.forecastVwap ? ` · VWAP ${f.forecastVwap}` : ''}`;
                } else if (f.statusPhase === 'settled_today') {
                  cardForecastText = 'клиринг завершён, новый с 10:00 завтра';
                } else if (f.statusPhase === 'settled_today_fri' || f.statusPhase === 'weekend') {
                  cardForecastText = 'следующий прогноз с 10:00 мск в пн';
                } else if (f.statusPhase === 'overnight' || f.statusPhase === 'overnight_mon') {
                  cardForecastText = 'начнётся в 10:00 мск';
                } else if (!f.hasSpotForecast) {
                  cardForecastText = 'нет прямого спот-индикатора на MOEX';
                }

                return (
                  <div
                    key={`${f.legIndex}-${f.symbol}`}
                    className="funding-item-wrap"
                    onMouseEnter={() => setHoveredFundingSym(f.symbol)}
                    onMouseLeave={() => setHoveredFundingSym((prev) => (prev === f.symbol ? null : prev))}
                  >
                    <div className="funding-pill-row">
                      <button
                        type="button"
                        className={`funding-pill ${isCardOpen ? 'open' : ''}`}
                        onClick={(e) => {
                          e.stopPropagation();
                          setPinnedFundingSym((prev) => (prev === f.symbol ? null : f.symbol));
                        }}
                      >
                        <span className="funding-pill-label">
                          Фандинг <strong>{f.symbol}</strong> ·{' '}
                          <span className={f.isForecastActive ? 'funding-phase-live' : ''}>{phaseTag}</span>:
                        </span>{' '}
                        <span className="funding-pill-val">
                          {formatSignedRubExact(primaryClean)}/лот ({formatSignedPct(f.primaryPct)})
                        </span>{' '}
                        ·{' '}
                        <span className={longRub > 0 ? 'fund-pos' : longRub < 0 ? 'fund-neg' : ''}>
                          Лонг {formatSignedRubExact(longRub)}
                        </span>{' '}
                        /{' '}
                        <span className={shortRub > 0 ? 'fund-pos' : shortRub < 0 ? 'fund-neg' : ''}>
                          Шорт {formatSignedRubExact(shortRub)}
                        </span>
                        {phaseSub && <span className="funding-pill-sub"> {phaseSub}</span>}
                      </button>
                      <button
                        type="button"
                        className={`funding-bell-btn ${cfg.funding_alerts_enabled ? 'active' : ''}`}
                        onClick={(e) => {
                          e.stopPropagation();
                          onToggleFundingAlert(pane.id, !cfg.funding_alerts_enabled);
                        }}
                        title={
                          cfg.funding_alerts_enabled
                            ? 'Алерт фандинга ВКЛ — пришлёт в Telegram при объявлении (18:50 мск)'
                            : 'Включить алерт в Telegram при объявлении фандинга'
                        }
                      >
                        <Bell size={12} />
                      </button>
                      {(f.symbol.toUpperCase() === 'USDRUBF' || f.symbol.toUpperCase() === 'EURRUBF') && (
                        <button
                          type="button"
                          className={`funding-bell-btn funding-cbrf-bell-btn ${cfg.funding_cbrf_alerts_enabled ? 'active' : ''}`}
                          onClick={(e) => {
                            e.stopPropagation();
                            onToggleFundingCbrfAlert(pane.id, !cfg.funding_cbrf_alerts_enabled);
                          }}
                          title={
                            cfg.funding_cbrf_alerts_enabled
                              ? 'Алерт прогноза по курсу ЦБ ВКЛ — пришлёт в Telegram после публикации ЦБ (~17:00 мск)'
                              : 'Включить алерт в Telegram с прогнозом после публикации курса ЦБ (~17:00 мск)'
                          }
                        >
                          <Bell size={11} />
                          <span>ЦБ</span>
                        </button>
                      )}
                    </div>

                    {isCardOpen && (
                      <div className="funding-card" onClick={(e) => e.stopPropagation()}>
                        <div className="funding-card-row funding-card-volume">
                          <span>На ваш объём ({userLots} лот):</span>
                          <span>
                            <strong className={longRub > 0 ? 'fund-pos' : longRub < 0 ? 'fund-neg' : ''}>
                              Лонг {formatSignedRubExact(longRub * userLots)}
                            </strong>{' '}
                            /{' '}
                            <strong className={shortRub > 0 ? 'fund-pos' : shortRub < 0 ? 'fund-neg' : ''}>
                              Шорт {formatSignedRubExact(shortRub * userLots)}
                            </strong>
                          </span>
                        </div>
                        <div className="funding-card-row">
                          <span>{isSettledToday ? 'Следующий прогноз (18:50):' : 'Прогноз сегодня (18:50):'}</span>
                          <span>{cardForecastText}</span>
                        </div>
                        <div className="funding-card-row">
                          <span>{isSettledToday ? 'Факт сегодня (18:50):' : 'Прошлый клиринг (18:50):'}</span>
                          <span>
                            {(f.settledRubPerLot ?? f.prevSettledRubPerLot) !== null
                              ? `${formatSignedRubExact((f.settledRubPerLot ?? f.prevSettledRubPerLot)!)}/лот${f.settledDate ? ` (${f.settledDate})` : ''}`
                              : 'н/д'}
                          </span>
                        </div>
                        {f.prevSettledRubPerLot !== null && (isSettledToday || f.settledRubPerLot !== null) && (
                          <div className="funding-card-row">
                            <span>Предыдущий клиринг:</span>
                            <span>{formatSignedRubExact(f.prevSettledRubPerLot)}/лот</span>
                          </div>
                        )}
                        {f.totalDays10d > 0 && f.avg10dRubPerLot !== null && (
                          <div className="funding-card-row">
                            <span>Средний за {f.totalDays10d} дн.:</span>
                            <span>
                              {formatSignedRubExact(f.avg10dRubPerLot)}/лот (+: {f.posDays10d} / −: {f.negDays10d} дн.)
                            </span>
                          </div>
                        )}
                        <div className="funding-card-hint">
                          Начисление/списание 1 раз в сутки в вечерний клиринг 18:50 мск
                        </div>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
            )}

            {(mtfEnabled || fvEnabled) && (
              <div className="chart-indicators-legend">
                {indicatorsExpanded && mtfEnabled && (
                  <div className={`indicator-legend-row${showMtfVisuals ? '' : ' is-hidden'}`}>
                    <span className="indicator-legend-name">
                      <strong>MTF BB</strong>
                      <span className="indicator-legend-params">
                        {cfg.len1} ·{' '}
                        {[
                          cfg.show1 ? TF_BUTTONS.find((b) => b.sec === cfg.tf1_sec)?.label : null,
                          cfg.show2 ? TF_BUTTONS.find((b) => b.sec === cfg.tf2_sec)?.label : null,
                          cfg.show3 ? TF_BUTTONS.find((b) => b.sec === cfg.tf3_sec)?.label : null,
                        ]
                          .filter(Boolean)
                          .join('/') || '—'}
                      </span>
                    </span>
                    <span className="indicator-legend-actions">
                      <button
                        type="button"
                        className="indicator-legend-btn"
                        onClick={(e) => {
                          e.stopPropagation();
                          onToggleMtfVisible(pane.id, !(cfg.mtf_visible ?? true));
                        }}
                        title={showMtfVisuals ? 'Скрыть индикатор' : 'Показать индикатор'}
                        aria-label={showMtfVisuals ? 'Скрыть индикатор MTF' : 'Показать индикатор MTF'}
                      >
                        {showMtfVisuals ? <Eye size={12} /> : <EyeOff size={12} />}
                      </button>
                      <button
                        type="button"
                        className="indicator-legend-btn"
                        onClick={(e) => {
                          e.stopPropagation();
                          onOpenMtfSettings(pane);
                        }}
                        title="Настройки индикатора MTF"
                        aria-label="Настройки индикатора MTF"
                      >
                        <Settings size={12} />
                      </button>
                      <button
                        type="button"
                        className="indicator-legend-btn indicator-legend-close"
                        onClick={(e) => {
                          e.stopPropagation();
                          onToggleMtf(pane.id, false);
                        }}
                        title="Удалить индикатор"
                        aria-label="Удалить индикатор MTF"
                      >
                        <X size={12} />
                      </button>
                    </span>
                  </div>
                )}
                {indicatorsExpanded && fvEnabled && (
                  <div className={`indicator-legend-row${showFvVisuals ? '' : ' is-hidden'}`}>
                    <span className="indicator-legend-name" title={effectiveFvInfo?.rateSource || undefined}>
                      <strong style={{ color: cfg.fv_color || '#eab308' }}>Fair Value</strong>
                      <span className="indicator-legend-params">
                        {effectiveFvInfo?.hasExpiry ? (
                          <>
                            {effectiveFvInfo.fairPrice !== null ? effectiveFvInfo.fairPrice.toFixed(3) : '—'}
                            {effectiveFvInfo.diffPts !== null && (
                              <> ({effectiveFvInfo.diffPts >= 0 ? '+' : ''}{effectiveFvInfo.diffPts.toFixed(3)})</>
                            )}
                            {effectiveFvInfo.daysToExpiry !== null && ` · ${Math.round(effectiveFvInfo.daysToExpiry)}д`}
                            {effectiveFvInfo.impliedRatePct !== null && effectiveFvInfo.fairRatePct !== null && (
                              ` · ${effectiveFvInfo.impliedRatePct.toFixed(1)}% / теор. ${effectiveFvInfo.fairRatePct.toFixed(1)}%`
                            )}
                          </>
                        ) : (
                          'нет срочного контракта'
                        )}
                      </span>
                    </span>
                    <span className="indicator-legend-actions">
                      <button
                        type="button"
                        className="indicator-legend-btn"
                        onClick={(e) => {
                          e.stopPropagation();
                          onToggleFvVisible(pane.id, !(cfg.fv_visible ?? true));
                        }}
                        title={showFvVisuals ? 'Скрыть индикатор' : 'Показать индикатор'}
                        aria-label={showFvVisuals ? 'Скрыть Fair Value' : 'Показать Fair Value'}
                      >
                        {showFvVisuals ? <Eye size={12} /> : <EyeOff size={12} />}
                      </button>
                      <button
                        type="button"
                        className="indicator-legend-btn"
                        onClick={(e) => {
                          e.stopPropagation();
                          onOpenFvSettings(pane);
                        }}
                        title="Настройки Fair Value"
                        aria-label="Настройки Fair Value"
                      >
                        <Settings size={12} />
                      </button>
                      <button
                        type="button"
                        className="indicator-legend-btn indicator-legend-close"
                        onClick={(e) => {
                          e.stopPropagation();
                          onToggleFv(pane.id, false);
                        }}
                        title="Удалить индикатор"
                        aria-label="Удалить Fair Value"
                      >
                        <X size={12} />
                      </button>
                    </span>
                  </div>
                )}
                <button
                  type="button"
                  className="indicator-legend-toggle"
                  onClick={(e) => {
                    e.stopPropagation();
                    setIndicatorsExpanded((v) => !v);
                  }}
                  title={indicatorsExpanded ? 'Свернуть список индикаторов' : 'Развернуть список индикаторов'}
                  aria-label={indicatorsExpanded ? 'Свернуть список индикаторов' : 'Развернуть список индикаторов'}
                >
                  {indicatorsExpanded ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
                </button>
              </div>
            )}
          </div>

          {pendingText && (
            <div
              className="inline-text-popover"
              style={{ left: Math.max(8, pendingText.x), top: Math.max(8, pendingText.y - 16) }}
            >
              <input
                autoFocus
                type="text"
                value={pendingText.value}
                onChange={(e) => setPendingText((p) => (p ? { ...p, value: e.target.value } : null))}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') {
                    e.preventDefault();
                    commitTextDrawing();
                  } else if (e.key === 'Escape') {
                    setPendingText(null);
                    onSelectTool('cursor');
                  }
                }}
                placeholder="Текст заметки + Enter"
              />
            </div>
          )}

          {contextMenu && (
            <div
              className="chart-context-menu"
              style={{ left: contextMenu.x, top: contextMenu.y }}
              onClick={(e) => e.stopPropagation()}
            >
              {contextMenu.target === 'alert' ? (
                <>
                  <div className="context-menu-header">
                    Алерт {contextMenu.alert.direction === 'above' ? '▲' : '▼'}{' '}
                    {contextMenu.alert.price.toFixed(4)}
                  </div>
                  {contextMenu.editingPrice !== null ? (
                    <form
                      className="context-price-form"
                      onSubmit={(e) => {
                        e.preventDefault();
                        const val = Number(contextMenu.editingPrice);
                        if (Number.isFinite(val)) {
                          onUpdateAlert(contextMenu.alert.id, { price: Number(val.toFixed(4)) });
                        }
                        setContextMenu(null);
                      }}
                    >
                      <input
                        autoFocus
                        type="number"
                        step="any"
                        value={contextMenu.editingPrice}
                        onChange={(e) =>
                          setContextMenu((cm) =>
                            cm && cm.target === 'alert' ? { ...cm, editingPrice: e.target.value } : cm,
                          )
                        }
                      />
                      <button type="submit" className="context-save-btn">
                        ОК
                      </button>
                    </form>
                  ) : (
                    <>
                      {!isSingle && (
                        <div className="context-source-row" title="Источник цены для срабатывания">
                          {(
                            [
                              ['mid', 'Mid'],
                              ['entry', 'Купить'],
                              ['exit', 'Продать'],
                            ] as const
                          ).map(([src, label]) => {
                            const currentSrc = contextMenu.alert.triggerSource ?? 'mid';
                            return (
                              <button
                                key={src}
                                type="button"
                                className={`context-source-btn ${currentSrc === src ? 'active' : ''}`}
                                onClick={() => {
                                  onUpdateAlert(contextMenu.alert.id, { trigger_source: src });
                                  setContextMenu(null);
                                }}
                              >
                                {label}
                              </button>
                            );
                          })}
                        </div>
                      )}
                      <button
                        type="button"
                        className="context-menu-item"
                        onClick={() =>
                          setContextMenu((cm) =>
                            cm && cm.target === 'alert'
                              ? { ...cm, editingPrice: String(cm.alert.price) }
                              : cm,
                          )
                        }
                      >
                        Изменить цену...
                      </button>
                      <button
                        type="button"
                        className="context-menu-item"
                        onClick={() => {
                          setStylingAlert(contextMenu.alert);
                          setContextMenu(null);
                        }}
                      >
                        Настройки стиля...
                      </button>
                    </>
                  )}
                  <button
                    type="button"
                    className="context-menu-item context-menu-danger"
                    onClick={() => {
                      onDeleteAlert(contextMenu.alert.id);
                      setContextMenu(null);
                    }}
                  >
                    Удалить алерт
                  </button>
                </>
              ) : (
                <>
                  <div className="context-menu-header">
                    {KIND_LABELS[contextMenu.drawing.kind]}
                  </div>
                  <button
                    type="button"
                    className="context-menu-item"
                    onClick={() => {
                      setStylingDrawing(contextMenu.drawing);
                      setContextMenu(null);
                    }}
                  >
                    Настройки стиля...
                  </button>
                  <button
                    type="button"
                    className="context-menu-item context-menu-danger"
                    onClick={() => {
                      onDeleteDrawing(contextMenu.drawing.id);
                      setContextMenu(null);
                    }}
                  >
                    Удалить
                  </button>
                </>
              )}
            </div>
          )}

          {!snapshot && <div className="pane-loading">Загрузка данных...</div>}
          {isLoadingHistory && <div className="pane-history-loading">Загрузка истории...</div>}

          {showMtfVisuals && tbl && (
            <table className="mtf-info-table">
              <thead>
                <tr>
                  <th>ТФ</th>
                  <th>Уровень</th>
                  <th>σ (BB 1)</th>
                </tr>
              </thead>
              <tbody>
                {tbl.rows.map((r, i) => {
                  const lv = formatLevel(r.show, r.active, r.up, r.down, isLight);
                  return (
                    <tr key={i}>
                      <td>{r.tf}</td>
                      <td style={{ color: lv.color }}>{lv.text}</td>
                      <td className="z-cell">{formatZ(r.z)}</td>
                    </tr>
                  );
                })}
                <tr className="summary-row">
                  <td>ВСЕ ТФ</td>
                  <td
                    style={{
                      color: tbl.allUp > 0 ? cfg.up_col : tbl.allDn > 0 ? cfg.dn_col : '#6b7280',
                    }}
                  >
                    {tbl.allUp > 0 ? `▲ ур.${tbl.allUp}` : tbl.allDn > 0 ? `▼ ур.${tbl.allDn}` : '—'}
                  </td>
                  <td />
                </tr>
                <tr className="footer-row">
                  <td style={{ color: isLight ? '#ca8a04' : '#eab308' }}>{tbl.spreadType}</td>
                  <td style={{ color: isLight ? '#0284c7' : '#22d3ee' }}>{tbl.instrument1}</td>
                  <td style={{ color: isLight ? '#ea580c' : '#fb923c' }}>{tbl.instrument2}</td>
                </tr>
              </tbody>
            </table>
          )}
      </div>

      {stylingDrawing && (
        <DrawingStyleModal
          drawing={stylingDrawing}
          onClose={() => setStylingDrawing(null)}
          onSave={onUpdateDrawing}
        />
      )}

      {stylingAlert && (
        <AlertStyleModal
          alert={stylingAlert}
          isLight={isLight}
          isSpread={!isSingle}
          onClose={() => setStylingAlert(null)}
          onSave={(alertId, update) => onUpdateAlert(alertId, update)}
        />
      )}
    </div>
  );
});
