export type LayoutType =
  | '1x1'
  | '2x1'
  | '1x2'
  | '3x1'
  | '1x3'
  | '3-left'
  | '3-top'
  | '2x2'
  | '4x1'
  | '1x4'
  | '4-left'
  | '5-3top2bot'
  | '3x2'
  | '2x3';
export type PaneMode = 'single' | 'spread';
export type ThemeMode = 'dark' | 'light';
export type DrawingKind =
  | 'hline'
  | 'ray'
  | 'trendline'
  | 'rect'
  | 'price_range'
  | 'text'
  | 'marker_up'
  | 'marker_down';
export type DrawingTool = 'cursor' | 'alert' | DrawingKind;

export interface HealthInfo {
  ok: boolean;
  provider?: string;
  providerConnected?: boolean;
  telegramBotConfigured?: boolean;
  telegramBotUsername: string;
  passwordAuthEnabled?: boolean;
  devAuthBypass: boolean;
  buildVersion?: string;
}

export interface UserInfo {
  id: string;
  username: string;
  firstName: string;
  telegramId: number | null;
  layout: LayoutType;
}

export interface SpreadConfig {
  mode: PaneMode;
  instrument1: string;
  instrument2: string;
  multiplier: number;
  spread_type: 'Divide' | 'Subtract';
  base_tf_sec: number;

  len1: number;
  mult1: number;
  line1: boolean;
  len2: number;
  mult2: number;
  line2: boolean;
  len3: number;
  mult3: number;
  line3: boolean;

  show_main: boolean;
  main_col: string;
  show_mid: boolean;

  show1: boolean;
  tf1_sec: number;
  up1: string;
  dn1: string;

  show2: boolean;
  tf2_sec: number;
  up2: string;
  dn2: string;

  show3: boolean;
  tf3_sec: number;
  up3: string;
  dn3: string;

  bb_t1: boolean;
  bcol1: string;
  bb_t2: boolean;
  bcol2: string;
  bb_t3: boolean;
  bcol3: string;

  use_bg: boolean;
  up_col: string;
  dn_col: string;
  op1: number;
  op2: number;
  op3: number;

  mtf_enabled?: boolean;
  mtf_visible?: boolean;
  mtf_alerts_enabled: boolean;
  mtf_alert_lvl1?: boolean;
  mtf_alert_lvl2?: boolean;
  mtf_alert_lvl3?: boolean;
  show_bid_ask?: boolean;
  funding_alerts_enabled?: boolean;
  funding_cbrf_alerts_enabled?: boolean;

  fv_enabled?: boolean;
  fv_visible?: boolean;
  fv_rate_mode?: 'auto' | 'implied_hist' | 'funding' | 'rusfar' | 'manual';
  fv_manual_rate?: number;
  fv_rate_adj?: number;
  fv_dividends?: number;
  fv_show_band?: boolean;
  fv_band_pct?: number;
  fv_color?: string;
}

export interface TabInfo {
  id: string;
  tabIndex: number;
  name: string;
  layout: LayoutType;
}

export interface PaneInfo {
  id: string;
  tabId: string;
  slotIndex: number;
  config: SpreadConfig;
}

export interface AlertStyle {
  color?: string;
  lineWidth?: 1 | 2 | 3 | 4;
  lineStyle?: 'solid' | 'dashed' | 'dotted';
}

export type AlertTriggerSource = 'mid' | 'entry' | 'exit';

export interface AlertInfo {
  id: string;
  paneId: string;
  price: number;
  direction: 'above' | 'below';
  active: boolean;
  createdAt: number;
  style?: AlertStyle;
  triggerSource?: AlertTriggerSource;
}

export interface DrawingData {
  t1: number;
  p1: number;
  t2?: number;
  p2?: number;
  text?: string;
  color?: string;
  lineWidth?: number;
  lineStyle?: 'solid' | 'dashed' | 'dotted';
  fontSize?: number;
  size?: number;
  fillOpacity?: number;
}

export interface DrawingInfo {
  id: string;
  paneId: string;
  kind: DrawingKind;
  data: DrawingData;
  createdAt: number;
}

export interface OhlcPoint {
  time: number;
  open: number;
  high: number;
  low: number;
  close: number;
  isBidAsk?: boolean;
}

export interface BidAskLiveInfo {
  entry: number;
  exit: number;
  mid: number;
}

export interface LinePoint {
  time: number;
  value: number;
}

export interface HtfCandle {
  tfIndex: 1 | 2 | 3;
  tStart: number;
  tEnd: number;
  open: number;
  high: number;
  low: number;
  close: number;
  isUp: boolean;
}

export interface BgSignal {
  time: number;
  direction: 'up' | 'down';
  level: number;
  opacity: number;
}

export interface InfoTableRow {
  tf: string;
  show: boolean;
  active: boolean;
  up: number;
  down: number;
  z: number | null;
}

export interface InfoTableData {
  rows: InfoTableRow[];
  allUp: number;
  allDn: number;
  spreadType: string;
  instrument1: string;
  instrument2: string;
}

export interface SpreadLegsInfo {
  price1: number;
  lotSize1: number;
  lotValue1: number;
  market1?: 'stock' | 'futures';
  price2: number;
  lotSize2: number;
  lotValue2: number;
  market2?: 'stock' | 'futures';
}

export interface InstrumentOption {
  symbol: string;
  secid: string;
  board: string;
  marketType: 'stock' | 'futures';
  name: string;
  lotSize: number;
}

export type FundingStatusPhase =
  | 'intraday_forecast'
  | 'intraday_waiting'
  | 'settled_today'
  | 'settled_today_fri'
  | 'overnight'
  | 'overnight_mon'
  | 'weekend';

export interface FundingEvent {
  time: number;
  date: string;
  rubPerLot: number;
}

export interface FundingItem {
  symbol: string;
  legIndex: 1 | 2;
  lotSize: number;
  statusPhase: FundingStatusPhase;
  hasSpotForecast: boolean;
  isForecastActive: boolean;
  primaryRubPerLot: number;
  primaryPct: number;
  forecastRubPerLot: number | null;
  forecastMinutes: number;
  forecastSource?: 'spot' | 'cbrf_exact' | 'cbrf_waiting' | 'otc_est' | '';
  forecastRefRate?: number | null;
  forecastVwap?: number | null;
  settledRubPerLot: number | null;
  settledDate: string | null;
  prevSettledRubPerLot: number | null;
  avg10dRubPerLot: number | null;
  posDays10d: number;
  negDays10d: number;
  totalDays10d: number;
  events?: FundingEvent[];
}

export interface FairValueInfo {
  hasExpiry: boolean;
  fairPrice: number | null;
  diffPts: number | null;
  fairRatePct: number | null;
  impliedRatePct: number | null;
  daysToExpiry: number | null;
  expiryDate: string | null;
  rateSource: string;
}

export interface SpreadSnapshot {
  _syncSeq?: number;
  candles: OhlcPoint[];
  exitCandles?: OhlcPoint[];
  bidAsk?: BidAskLiveInfo | null;
  bbMain: {
    u1: LinePoint[];
    l1: LinePoint[];
    u2: LinePoint[];
    l2: LinePoint[];
    u3: LinePoint[];
    l3: LinePoint[];
    mid: LinePoint[];
  };
  htfBasis: {
    tf1: LinePoint[];
    tf2: LinePoint[];
    tf3: LinePoint[];
  };
  htfCandles: HtfCandle[];
  bgSignals: BgSignal[];
  table: InfoTableData | null;
  lastPrice: number | null;
  transitions: Array<{ direction: 'up' | 'down'; level: number }>;
  legs?: SpreadLegsInfo | null;
  funding?: FundingItem[];
  fairValue?: {
    mid: LinePoint[];
    upper: LinePoint[];
    lower: LinePoint[];
  };
  fairValueInfo?: FairValueInfo | null;
}

export interface PaneTickPayload {
  candle: OhlcPoint | null;
  exitCandle?: OhlcPoint | null;
  bidAsk?: BidAskLiveInfo | null;
  bbMain: Record<string, LinePoint>;
  htfBasis: Record<string, LinePoint>;
  htfCandles: HtfCandle[];
  bgSignal: BgSignal | null;
  table: InfoTableData | null;
  lastPrice: number | null;
  legs?: SpreadLegsInfo | null;
  funding?: FundingItem[];
  fairValue?: {
    mid?: LinePoint;
    upper?: LinePoint;
    lower?: LinePoint;
  } | null;
  fairValueInfo?: FairValueInfo | null;
}

export interface WorkspaceResponse {
  user: UserInfo;
  tabs?: TabInfo[];
  panes: PaneInfo[];
  alerts: AlertInfo[];
  drawings: DrawingInfo[];
}

export interface ToastItem {
  id: string;
  title: string;
  message: string;
  kind: 'alert' | 'signal' | 'info';
}
