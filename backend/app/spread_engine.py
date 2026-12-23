from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal
from zoneinfo import ZoneInfo

from .providers.base import Bar, SpreadQuoteBar

MSK = ZoneInfo("Europe/Moscow")
MSK_OFFSET_SEC = 10800  # Europe/Moscow is permanently UTC+3 (no DST)


def is_moex_trading_time(ts: float | int) -> bool:
    """Return True during MOEX trading window (06:50:00..23:49:59 MSK), filtering post-close teardown spikes."""
    sec_of_day = (int(ts) + MSK_OFFSET_SEC) % 86400
    return 24600 <= sec_of_day < 85800


@dataclass
class SpreadConfig:
    mode: Literal["single", "spread"] = "spread"
    instrument1: str = "TATN"
    instrument2: str = "TATNP"
    multiplier: float = 100.0
    spread_type: Literal["Divide", "Subtract"] = "Divide"
    base_tf_sec: int = 60

    len1: int = 50
    mult1: float = 2.0
    line1: bool = True

    len2: int = 50
    mult2: float = 3.0
    line2: bool = True

    len3: int = 50
    mult3: float = 4.0
    line3: bool = True

    show_main: bool = True
    main_col: str = "#14b8a6"
    show_mid: bool = True

    show1: bool = True
    tf1_sec: int = 300
    up1: str = "rgba(156, 163, 175, 0.25)"
    dn1: str = "rgba(156, 163, 175, 0.15)"

    show2: bool = True
    tf2_sec: int = 900
    up2: str = "rgba(59, 130, 246, 0.20)"
    dn2: str = "rgba(59, 130, 246, 0.10)"

    show3: bool = True
    tf3_sec: int = 3600
    up3: str = "rgba(249, 115, 22, 0.20)"
    dn3: str = "rgba(249, 115, 22, 0.10)"

    bb_t1: bool = False
    bcol1: str = "#9ca3af"
    bb_t2: bool = True
    bcol2: str = "#3b82f6"
    bb_t3: bool = True
    bcol3: str = "#f97316"

    use_bg: bool = True
    up_col: str = "#ef4444"
    dn_col: str = "#22c55e"
    op1: int = 25
    op2: int = 50
    op3: int = 100

    mtf_enabled: bool = True
    mtf_visible: bool = True
    mtf_alerts_enabled: bool = False
    mtf_alert_lvl1: bool = True
    mtf_alert_lvl2: bool = True
    mtf_alert_lvl3: bool = True
    show_bid_ask: bool = True
    funding_alerts_enabled: bool = False
    funding_cbrf_alerts_enabled: bool = False

    fv_enabled: bool = False
    fv_visible: bool = True
    fv_rate_mode: Literal["auto", "implied_hist", "funding", "rusfar", "manual"] = "auto"
    fv_manual_rate: float = 14.0
    fv_rate_adj: float = 0.0
    fv_dividends: float = 0.0
    fv_show_band: bool = False
    fv_band_pct: float = 1.5
    fv_color: str = "#eab308"

    def is_mtf_level_enabled(self, level: int) -> bool:
        if not self.mtf_enabled or not self.mtf_alerts_enabled:
            return False
        if level == 1:
            return bool(self.mtf_alert_lvl1)
        if level == 2:
            return bool(self.mtf_alert_lvl2)
        if level == 3:
            return bool(self.mtf_alert_lvl3)
        return False

    @property
    def has_any_mtf_alert_enabled(self) -> bool:
        return bool(
            self.mtf_enabled
            and self.mtf_alerts_enabled
            and (self.mtf_alert_lvl1 or self.mtf_alert_lvl2 or self.mtf_alert_lvl3)
        )

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SpreadConfig:
        valid_fields = cls.__dataclass_fields__.keys()
        filtered = {k: v for k, v in data.items() if k in valid_fields}
        cfg = cls(**filtered)
        cfg.len1 = max(2, int(cfg.len1))
        cfg.len2 = max(2, int(cfg.len2))
        cfg.len3 = max(2, int(cfg.len3))
        cfg.base_tf_sec = max(60, int(cfg.base_tf_sec))
        cfg.tf1_sec = max(60, int(cfg.tf1_sec))
        cfg.tf2_sec = max(60, int(cfg.tf2_sec))
        cfg.tf3_sec = max(60, int(cfg.tf3_sec))
        cfg.op1 = max(0, min(100, int(cfg.op1)))
        cfg.op2 = max(0, min(100, int(cfg.op2)))
        cfg.op3 = max(0, min(100, int(cfg.op3)))
        if cfg.spread_type not in ("Divide", "Subtract"):
            cfg.spread_type = "Divide"
        if cfg.mode not in ("single", "spread"):
            cfg.mode = "spread"
        if cfg.fv_rate_mode not in ("auto", "implied_hist", "funding", "rusfar", "manual"):
            cfg.fv_rate_mode = "auto"
        cfg.fv_manual_rate = float(cfg.fv_manual_rate)
        cfg.fv_rate_adj = float(cfg.fv_rate_adj)
        cfg.fv_dividends = max(0.0, float(cfg.fv_dividends))
        cfg.fv_band_pct = max(0.1, min(50.0, float(cfg.fv_band_pct)))
        return cfg

    def to_dict(self) -> dict[str, Any]:
        return {k: getattr(self, k) for k in self.__dataclass_fields__}


def moscow_bucket_start(ts: int, tf_sec: int) -> int:
    """Equivalent of Pine `time(tf)` aligned to Europe/Moscow trading day."""
    if tf_sec > 0 and 86400 % tf_sec == 0:
        return ((ts + MSK_OFFSET_SEC) // tf_sec) * tf_sec - MSK_OFFSET_SEC
    dt = datetime.fromtimestamp(ts, tz=MSK)
    midnight = dt.replace(hour=0, minute=0, second=0, microsecond=0)
    if tf_sec >= 86400:
        return int(midnight.timestamp())
    sec_of_day = int((dt - midnight).total_seconds())
    return int(midnight.timestamp()) + (sec_of_day // tf_sec) * tf_sec


def spread_pair_key(cfg: SpreadConfig) -> str:
    return f"{cfg.instrument1.strip().upper()}|{cfg.instrument2.strip().upper()}|{cfg.spread_type}|{float(cfg.multiplier):g}"


def compute_bid_ask_spread(
    cfg: SpreadConfig,
    bid1: float,
    ask1: float,
    bid2: float,
    ask2: float,
) -> tuple[float, float, float]:
    """Return (entry, exit, mid) where Entry = ask1/bid2 (or ask1-bid2) and Exit = bid1/ask2 (or bid1-ask2)."""
    if cfg.spread_type == "Divide":
        b2 = bid2 if bid2 > 0 else 1e-9
        a2 = ask2 if ask2 > 0 else 1e-9
        entry = (ask1 / b2) * cfg.multiplier
        exit_ = (bid1 / a2) * cfg.multiplier
    else:
        entry = (ask1 - bid2) * cfg.multiplier
        exit_ = (bid1 - ask2) * cfg.multiplier
    mid = (entry + exit_) / 2.0
    return round(entry, 5), round(exit_, 5), round(mid, 5)


def aggregate_spread_quote_bars(bars_1m: list[SpreadQuoteBar], tf_sec: int) -> list[SpreadQuoteBar]:
    """Aggregate 1-minute Bid/Ask spread bars into `tf_sec` Moscow-aligned buckets."""
    if tf_sec <= 60 or not bars_1m:
        return list(bars_1m)
    buckets: dict[int, SpreadQuoteBar] = {}
    for b in bars_1m:
        t_start = moscow_bucket_start(b.time, tf_sec)
        existing = buckets.get(t_start)
        if existing is None:
            buckets[t_start] = SpreadQuoteBar(
                time=t_start,
                entry_open=b.entry_open,
                entry_high=b.entry_high,
                entry_low=b.entry_low,
                entry_close=b.entry_close,
                exit_open=b.exit_open,
                exit_high=b.exit_high,
                exit_low=b.exit_low,
                exit_close=b.exit_close,
            )
        else:
            existing.entry_high = max(existing.entry_high, b.entry_high)
            existing.entry_low = min(existing.entry_low, b.entry_low)
            existing.entry_close = b.entry_close
            existing.exit_high = max(existing.exit_high, b.exit_high)
            existing.exit_low = min(existing.exit_low, b.exit_low)
            existing.exit_close = b.exit_close
    return [buckets[t] for t in sorted(buckets)]


def align_pair_bars(bars1: list[Bar], bars2: list[Bar]) -> list[tuple[int, Bar, Bar]]:
    """Merge two bar streams on sorted union of timestamps with forward-fill (like TradingView request.security)."""
    map1 = {b.time: b for b in bars1}
    map2 = {b.time: b for b in bars2}
    all_times = sorted(set(map1.keys()) | set(map2.keys()))

    last1: Bar | None = None
    last2: Bar | None = None
    aligned: list[tuple[int, Bar, Bar]] = []
    for ts in all_times:
        if ts in map1:
            last1 = map1[ts]
        else:
            if last1 is not None:
                last1 = Bar(ts, last1.close, last1.close, last1.close, last1.close, 0.0)
        if ts in map2:
            last2 = map2[ts]
        else:
            if last2 is not None:
                last2 = Bar(ts, last2.close, last2.close, last2.close, last2.close, 0.0)
        if last1 is not None and last2 is not None:
            aligned.append((ts, last1, last2))
    return aligned


@dataclass
class _TfStatsState:
    tf_sec: int
    length: int
    closes: deque[float] = field(default_factory=deque)
    last_t_start: int | None = None
    ref: float | None = None
    sum_d: float = 0.0
    sum_d2: float = 0.0

    def step(
        self,
        bar_index: int,
        ts: int,
        spread_close: float,
        prev_close: float | None,
        need: bool,
        base_tf_sec: int,
    ) -> tuple[float | None, float | None]:
        t_start = moscow_bucket_start(ts, self.tf_sec)
        is_new = self.last_t_start is None or t_start != self.last_t_start
        ok = need and self.tf_sec >= base_tf_sec

        mean: float | None = None
        sd: float | None = None
        if ok:
            if is_new and bar_index > 0 and prev_close is not None:
                if self.ref is None:
                    self.ref = prev_close
                if len(self.closes) >= self.length - 1:
                    old = self.closes.popleft()
                    d_old = old - self.ref
                    self.sum_d -= d_old
                    self.sum_d2 -= d_old * d_old
                self.closes.append(prev_close)
                d_new = prev_close - self.ref
                self.sum_d += d_new
                self.sum_d2 += d_new * d_new

            n = len(self.closes) + 1
            if n >= self.length:
                ref = spread_close if self.ref is None else self.ref
                d_cur = spread_close - ref
                m_d = (self.sum_d + d_cur) / n
                var = (self.sum_d2 + d_cur * d_cur) / n - m_d * m_d
                mean = ref + m_d
                sd = math.sqrt(max(var, 0.0))

        self.last_t_start = t_start
        return mean, sd


class _RollingWindow:
    def __init__(self, length: int) -> None:
        self.length = length
        self.values: deque[float] = deque()
        self.ref: float | None = None
        self.sum_d: float = 0.0
        self.sum_d2: float = 0.0

    def push_and_stats(self, val: float) -> tuple[float | None, float | None]:
        if self.ref is None:
            self.ref = val
        if len(self.values) >= self.length:
            old = self.values.popleft()
            d_old = old - self.ref
            self.sum_d -= d_old
            self.sum_d2 -= d_old * d_old
        self.values.append(val)
        d_new = val - self.ref
        self.sum_d += d_new
        self.sum_d2 += d_new * d_new

        n = len(self.values)
        if n < self.length:
            return None, None
        m_d = self.sum_d / n
        var = self.sum_d2 / n - m_d * m_d
        return self.ref + m_d, math.sqrt(max(var, 0.0))


def _f_levels(
    spread_close: float,
    ma: float | None,
    sa: float | None,
    mb: float | None,
    sb: float | None,
    mc: float | None,
    sc: float | None,
    mult1: float,
    mult2: float,
    mult3: float,
    show: bool,
) -> tuple[bool, int, int]:
    act = show and (sa is not None or sb is not None or sc is not None)
    u = 0
    d = 0
    if act:
        if mc is not None and sc is not None and spread_close >= mc + mult3 * sc:
            u = 3
        elif mb is not None and sb is not None and spread_close >= mb + mult2 * sb:
            u = 2
        elif ma is not None and sa is not None and spread_close >= ma + mult1 * sa:
            u = 1

        if mc is not None and sc is not None and spread_close <= mc - mult3 * sc:
            d = 3
        elif mb is not None and sb is not None and spread_close <= mb - mult2 * sb:
            d = 2
        elif ma is not None and sa is not None and spread_close <= ma - mult1 * sa:
            d = 1
    return act, u, d


def _tf_label(tf_sec: int) -> str:
    if tf_sec % 86400 == 0:
        return f"{tf_sec // 86400}D"
    if tf_sec % 3600 == 0:
        return f"{tf_sec // 3600}H"
    return f"{tf_sec // 60}m"


def compute_single_snapshot(
    bars: list[Bar],
    cfg: SpreadConfig,
    max_output_bars: int = 2000,
    funding: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Snapshot for a single ticker OHLC chart (no spread math or MTF overlays)."""
    ordered = sorted(bars, key=lambda b: b.time)
    if len(ordered) > max_output_bars:
        ordered = ordered[-max_output_bars:]

    candles_out = [
        {
            "time": b.time,
            "open": round(b.open, 5),
            "high": round(max(b.high, b.open, b.close), 5),
            "low": round(min(b.low, b.open, b.close), 5),
            "close": round(b.close, 5),
        }
        for b in ordered
    ]
    last_candle = candles_out[-1] if candles_out else None
    return {
        "candles": candles_out,
        "bbMain": {"u1": [], "l1": [], "u2": [], "l2": [], "u3": [], "l3": [], "mid": []},
        "htfBasis": {"tf1": [], "tf2": [], "tf3": []},
        "htfCandles": [],
        "bgSignals": [],
        "table": None,
        "lastPrice": last_candle["close"] if last_candle else None,
        "lastBarLow": last_candle["low"] if last_candle else None,
        "lastBarHigh": last_candle["high"] if last_candle else None,
        "transitions": [],
        "closedTransitions": [],
        "closedBarTime": None,
        "closedPrice": None,
        "exitCandles": [],
        "bidAsk": None,
        "legs": None,
        "funding": funding or [],
    }


def _parse_expiry_ts(expiry_date: str | None) -> int | None:
    if not expiry_date:
        return None
    try:
        dt = datetime.strptime(f"{expiry_date.strip()} 18:50:00", "%Y-%m-%d %H:%M:%S").replace(tzinfo=MSK)
        return int(dt.timestamp())
    except ValueError:
        return None


def _quote_units(market_type: str, lot_size: int, value_mult: float) -> float:
    """Return how many units of the underlying asset 1 quoted price point represents."""
    if market_type == "stock":
        return 1.0
    if value_mult > 0:
        return float(lot_size) / float(value_mult)
    return 1.0


def _calc_implied_rate_pct(
    spread_px: float,
    p1: float,
    p2: float,
    t_sec: int,
    exp1_ts: int | None,
    exp2_ts: int | None,
    spread_type: str,
    mult: float,
    parity_ratio: float = 1.0,
) -> float | None:
    dt1 = max(0.0, (exp1_ts - t_sec) / 86400.0) if exp1_ts is not None else 0.0
    dt2 = max(0.0, (exp2_ts - t_sec) / 86400.0) if exp2_ts is not None else 0.0
    net_days = dt1 - dt2
    if abs(net_days) < 1.0 or mult == 0:
        return None
    if spread_type == "Divide":
        if parity_ratio == 0:
            return None
        ratio_mkt = (spread_px / mult) / parity_ratio
        if exp1_ts is not None and exp2_ts is None:
            return ((ratio_mkt - 1.0) * (365.0 / dt1)) * 100.0
        if exp2_ts is not None and exp1_ts is None:
            if ratio_mkt == 0:
                return None
            return (((1.0 / ratio_mkt) - 1.0) * (365.0 / dt2)) * 100.0
        return ((ratio_mkt - 1.0) * (365.0 / net_days)) * 100.0
    ref_spot = p2 if (exp1_ts is not None and exp2_ts is None) else p1
    if ref_spot == 0:
        return None
    return (((spread_px / mult) / ref_spot) * (365.0 / net_days)) * 100.0


def compute_spread_snapshot(
    bars1: list[Bar],
    bars2: list[Bar],
    cfg: SpreadConfig,
    max_output_bars: int = 2000,
    lot_size1: int = 1,
    lot_size2: int = 1,
    value_mult1: float | None = None,
    value_mult2: float | None = None,
    market1: str = "stock",
    market2: str = "stock",
    funding: list[dict[str, Any]] | None = None,
    quote_bars: list[SpreadQuoteBar] | None = None,
    live_bid_ask: dict[str, float] | None = None,
    expiry1: str | None = None,
    expiry2: str | None = None,
    mm_rates: dict[str, float] | None = None,
    is_perp1: bool = False,
    is_perp2: bool = False,
    perp_funding_ann_pct: float | None = None,
    daily_bars1: list[Bar] | None = None,
    daily_bars2: list[Bar] | None = None,
) -> dict[str, Any]:
    """Exact 1-to-1 Python port of spread_mtf.md."""
    use_bid_ask = bool(cfg.show_bid_ask)
    effective_live_ba = live_bid_ask if use_bid_ask else None
    aligned = align_pair_bars(bars1, bars2)
    if not aligned:
        return {
            "candles": [],
            "exitCandles": [],
            "bidAsk": effective_live_ba,
            "bbMain": {"u1": [], "l1": [], "u2": [], "l2": [], "u3": [], "l3": [], "mid": []},
            "htfBasis": {"tf1": [], "tf2": [], "tf3": []},
            "htfCandles": [],
            "bgSignals": [],
            "table": None,
            "lastPrice": effective_live_ba["mid"] if effective_live_ba else None,
            "lastBarLow": None,
            "lastBarHigh": None,
            "transitions": [],
            "closedTransitions": [],
            "closedBarTime": None,
            "closedPrice": None,
            "legs": None,
            "funding": funding or [],
        }

    qmap: dict[int, SpreadQuoteBar] = {}
    if use_bid_ask and quote_bars:
        agg_q = aggregate_spread_quote_bars(quote_bars, cfg.base_tf_sec)
        qmap = {qb.time: qb for qb in agg_q}
        last_aligned_ts, last_b1, last_b2 = aligned[-1]
        for qb in agg_q:
            if qb.time > last_aligned_ts:
                b1_ff = Bar(qb.time, last_b1.close, last_b1.close, last_b1.close, last_b1.close, 0.0)
                b2_ff = Bar(qb.time, last_b2.close, last_b2.close, last_b2.close, last_b2.close, 0.0)
                aligned.append((qb.time, b1_ff, b2_ff))

    st11 = _TfStatsState(cfg.tf1_sec, cfg.len1)
    st12 = _TfStatsState(cfg.tf1_sec, cfg.len2)
    st13 = _TfStatsState(cfg.tf1_sec, cfg.len3)

    st21 = _TfStatsState(cfg.tf2_sec, cfg.len1)
    st22 = _TfStatsState(cfg.tf2_sec, cfg.len2)
    st23 = _TfStatsState(cfg.tf2_sec, cfg.len3)

    st31 = _TfStatsState(cfg.tf3_sec, cfg.len1)
    st32 = _TfStatsState(cfg.tf3_sec, cfg.len2)
    st33 = _TfStatsState(cfg.tf3_sec, cfg.len3)

    main_w1 = _RollingWindow(cfg.len1)
    main_w2 = _RollingWindow(cfg.len2)
    main_w3 = _RollingWindow(cfg.len3)

    htf_buckets: dict[tuple[int, int], dict[str, Any]] = {}

    candles_out: list[dict[str, Any]] = []
    exit_candles_out: list[dict[str, Any]] = []
    bb_u1: list[dict[str, Any]] = []
    bb_l1: list[dict[str, Any]] = []
    bb_u2: list[dict[str, Any]] = []
    bb_l2: list[dict[str, Any]] = []
    bb_u3: list[dict[str, Any]] = []
    bb_l3: list[dict[str, Any]] = []
    bb_mid: list[dict[str, Any]] = []

    htf_b1: list[dict[str, Any]] = []
    htf_b2: list[dict[str, Any]] = []
    htf_b3: list[dict[str, Any]] = []
    bg_signals: list[dict[str, Any]] = []

    prev_close: float | None = None
    prev_all_up = 0
    prev_all_dn = 0
    last_transitions: list[dict[str, Any]] = []
    closed_transitions: list[dict[str, Any]] = []
    closed_bar_time: int | None = None
    closed_price: float | None = None
    last_table: dict[str, Any] | None = None
    last_candle: dict[str, Any] | None = None

    htf_specs = [
        (3, cfg.tf3_sec, cfg.show3),
        (2, cfg.tf2_sec, cfg.show2),
        (1, cfg.tf1_sec, cfg.show1),
    ]

    for idx, (ts, b1, b2) in enumerate(aligned):
        if cfg.spread_type == "Divide":
            o2 = b2.open if b2.open != 0 else 1e-9
            h2 = b2.high if b2.high != 0 else 1e-9
            l2 = b2.low if b2.low != 0 else 1e-9
            c2 = b2.close if b2.close != 0 else 1e-9
            s_open = (b1.open / o2) * cfg.multiplier
            s_high = (b1.high / h2) * cfg.multiplier
            s_low = (b1.low / l2) * cfg.multiplier
            s_close = (b1.close / c2) * cfg.multiplier
        else:
            s_open = (b1.open - b2.open) * cfg.multiplier
            s_high = (b1.high - b2.high) * cfg.multiplier
            s_low = (b1.low - b2.low) * cfg.multiplier
            s_close = (b1.close - b2.close) * cfg.multiplier

        # Ensure candle OHLC consistency
        s_high = max(s_high, s_open, s_close)
        s_low = min(s_low, s_open, s_close)

        qb = qmap.get(ts)
        if qb is not None:
            s_close = round((qb.entry_close + qb.exit_close) / 2.0, 5)
            s_open = round((qb.entry_open + qb.exit_open) / 2.0, 5)
            s_high = max(qb.entry_high, qb.exit_high, s_open, s_close)
            s_low = min(qb.entry_low, qb.exit_low, s_open, s_close)

        if cfg.mtf_enabled:
            m11, s11 = st11.step(idx, ts, s_close, prev_close, cfg.show1, cfg.base_tf_sec)
            m12, s12 = st12.step(idx, ts, s_close, prev_close, cfg.show1, cfg.base_tf_sec)
            m13, s13 = st13.step(idx, ts, s_close, prev_close, cfg.show1, cfg.base_tf_sec)

            m21, s21 = st21.step(idx, ts, s_close, prev_close, cfg.show2, cfg.base_tf_sec)
            m22, s22 = st22.step(idx, ts, s_close, prev_close, cfg.show2, cfg.base_tf_sec)
            m23, s23 = st23.step(idx, ts, s_close, prev_close, cfg.show2, cfg.base_tf_sec)

            m31, s31 = st31.step(idx, ts, s_close, prev_close, cfg.show3, cfg.base_tf_sec)
            m32, s32 = st32.step(idx, ts, s_close, prev_close, cfg.show3, cfg.base_tf_sec)
            m33, s33 = st33.step(idx, ts, s_close, prev_close, cfg.show3, cfg.base_tf_sec)

            a1, lu1, ld1 = _f_levels(s_close, m11, s11, m12, s12, m13, s13, cfg.mult1, cfg.mult2, cfg.mult3, cfg.show1)
            a2, lu2, ld2 = _f_levels(s_close, m21, s21, m22, s22, m23, s23, cfg.mult1, cfg.mult2, cfg.mult3, cfg.show2)
            a3, lu3, ld3 = _f_levels(s_close, m31, s31, m32, s32, m33, s33, cfg.mult1, cfg.mult2, cfg.mult3, cfg.show3)

            z1 = (s_close - m11) / s11 if (a1 and m11 is not None and s11 and s11 > 0) else None
            z2 = (s_close - m21) / s21 if (a2 and m21 is not None and s21 and s21 > 0) else None
            z3 = (s_close - m31) / s31 if (a3 and m31 is not None and s31 and s31 > 0) else None

            act_cnt = (1 if a1 else 0) + (1 if a2 else 0) + (1 if a3 else 0)
            all_up = min(lu1 if a1 else 3, lu2 if a2 else 3, lu3 if a3 else 3) if act_cnt > 0 else 0
            all_dn = min(ld1 if a1 else 3, ld2 if a2 else 3, ld3 if a3 else 3) if act_cnt > 0 else 0

            # Alert condition transitions (lines 215-220)
            bar_transitions: list[dict[str, Any]] = []
            for lvl in (1, 2, 3):
                if all_up >= lvl and prev_all_up < lvl:
                    bar_transitions.append({"direction": "up", "level": lvl})
                if all_dn >= lvl and prev_all_dn < lvl:
                    bar_transitions.append({"direction": "down", "level": lvl})
            if idx == len(aligned) - 1:
                last_transitions = bar_transitions
            if idx == len(aligned) - 2:
                closed_transitions = bar_transitions
                closed_bar_time = ts
                closed_price = round(s_close, 5)

            prev_all_up = all_up
            prev_all_dn = all_dn

            # HTF candle aggregation (lines 141-177)
            for tf_idx, tf_sec, tf_show in htf_specs:
                if tf_show and tf_sec > cfg.base_tf_sec:
                    t_start = moscow_bucket_start(ts, tf_sec)
                    t_end = t_start + tf_sec - cfg.base_tf_sec
                    b_key = (tf_idx, t_start)
                    existing = htf_buckets.get(b_key)
                    if existing is None:
                        htf_buckets[b_key] = {
                            "tfIndex": tf_idx,
                            "tStart": t_start,
                            "tEnd": max(t_start, t_end),
                            "open": round(s_open, 5),
                            "high": round(s_high, 5),
                            "low": round(s_low, 5),
                            "close": round(s_close, 5),
                            "isUp": s_close >= s_open,
                        }
                    else:
                        existing["high"] = round(max(existing["high"], s_high), 5)
                        existing["low"] = round(min(existing["low"], s_low), 5)
                        existing["close"] = round(s_close, 5)
                        existing["isUp"] = existing["close"] >= existing["open"]

            m_a, s_a = main_w1.push_and_stats(s_close)
            m_b, s_b = main_w2.push_and_stats(s_close)
            m_c, s_c = main_w3.push_and_stats(s_close)
        else:
            m11 = m21 = m31 = m_a = s_a = m_b = s_b = m_c = s_c = None
            a1 = a2 = a3 = False
            lu1 = ld1 = lu2 = ld2 = lu3 = ld3 = 0
            z1 = z2 = z3 = None
            all_up = all_dn = 0

        prev_close = s_close

        if qb is not None:
            candle_item: dict[str, Any] = {
                "time": ts,
                "open": round(qb.entry_open, 5),
                "high": round(max(qb.entry_high, qb.entry_open, qb.entry_close), 5),
                "low": round(min(qb.entry_low, qb.entry_open, qb.entry_close), 5),
                "close": round(qb.entry_close, 5),
                "isBidAsk": True,
            }
            exit_candles_out.append(
                {
                    "time": ts,
                    "open": round(qb.exit_open, 5),
                    "high": round(max(qb.exit_high, qb.exit_open, qb.exit_close), 5),
                    "low": round(min(qb.exit_low, qb.exit_open, qb.exit_close), 5),
                    "close": round(qb.exit_close, 5),
                    "isBidAsk": True,
                }
            )
        else:
            candle_item = {
                "time": ts,
                "open": round(s_open, 5),
                "high": round(s_high, 5),
                "low": round(s_low, 5),
                "close": round(s_close, 5),
            }
        candles_out.append(candle_item)
        last_candle = candle_item

        if cfg.mtf_enabled:
            if cfg.show_main and cfg.line1 and m_a is not None and s_a is not None:
                bb_u1.append({"time": ts, "value": round(m_a + cfg.mult1 * s_a, 5)})
                bb_l1.append({"time": ts, "value": round(m_a - cfg.mult1 * s_a, 5)})
            if cfg.show_main and cfg.line2 and m_b is not None and s_b is not None:
                bb_u2.append({"time": ts, "value": round(m_b + cfg.mult2 * s_b, 5)})
                bb_l2.append({"time": ts, "value": round(m_b - cfg.mult2 * s_b, 5)})
            if cfg.show_main and cfg.line3 and m_c is not None and s_c is not None:
                bb_u3.append({"time": ts, "value": round(m_c + cfg.mult3 * s_c, 5)})
                bb_l3.append({"time": ts, "value": round(m_c - cfg.mult3 * s_c, 5)})
            if cfg.show_main and cfg.show_mid and m_a is not None:
                bb_mid.append({"time": ts, "value": round(m_a, 5)})

            if cfg.bb_t1 and cfg.show_mid and m11 is not None:
                htf_b1.append({"time": ts, "value": round(m11, 5)})
            if cfg.bb_t2 and cfg.show_mid and m21 is not None:
                htf_b2.append({"time": ts, "value": round(m21, 5)})
            if cfg.bb_t3 and cfg.show_mid and m31 is not None:
                htf_b3.append({"time": ts, "value": round(m31, 5)})

            if cfg.use_bg and (all_up > 0 or all_dn > 0):
                lvl = all_up if all_up > 0 else all_dn
                opacity_pct = cfg.op3 if lvl >= 3 else (cfg.op2 if lvl == 2 else cfg.op1)
                if opacity_pct > 0:
                    bg_signals.append(
                        {
                            "time": ts,
                            "direction": "up" if all_up > 0 else "down",
                            "level": lvl,
                            "opacity": round(opacity_pct / 100.0, 2),
                        }
                    )

            if idx == len(aligned) - 1:
                last_table = {
                    "rows": [
                        {"tf": _tf_label(cfg.tf1_sec), "show": cfg.show1, "active": a1, "up": lu1, "down": ld1, "z": round(z1, 2) if z1 is not None else None},
                        {"tf": _tf_label(cfg.tf2_sec), "show": cfg.show2, "active": a2, "up": lu2, "down": ld2, "z": round(z2, 2) if z2 is not None else None},
                        {"tf": _tf_label(cfg.tf3_sec), "show": cfg.show3, "active": a3, "up": lu3, "down": ld3, "z": round(z3, 2) if z3 is not None else None},
                    ],
                    "allUp": all_up,
                    "allDn": all_dn,
                    "spreadType": cfg.spread_type,
                    "instrument1": cfg.instrument1,
                    "instrument2": cfg.instrument2,
                }

    if len(candles_out) > max_output_bars:
        min_ts = candles_out[-max_output_bars]["time"]
        candles_out = candles_out[-max_output_bars:]
        exit_candles_out = [c for c in exit_candles_out if c["time"] >= min_ts]
        bb_u1 = [p for p in bb_u1 if p["time"] >= min_ts]
        bb_l1 = [p for p in bb_l1 if p["time"] >= min_ts]
        bb_u2 = [p for p in bb_u2 if p["time"] >= min_ts]
        bb_l2 = [p for p in bb_l2 if p["time"] >= min_ts]
        bb_u3 = [p for p in bb_u3 if p["time"] >= min_ts]
        bb_l3 = [p for p in bb_l3 if p["time"] >= min_ts]
        bb_mid = [p for p in bb_mid if p["time"] >= min_ts]
        htf_b1 = [p for p in htf_b1 if p["time"] >= min_ts]
        htf_b2 = [p for p in htf_b2 if p["time"] >= min_ts]
        htf_b3 = [p for p in htf_b3 if p["time"] >= min_ts]
        bg_signals = [p for p in bg_signals if p["time"] >= min_ts]
        htf_list = [b for b in htf_buckets.values() if b["tEnd"] >= min_ts]
    else:
        htf_list = list(htf_buckets.values())

    # Sort TF3 -> TF2 -> TF1 just like Pine f_htf draw order
    htf_list.sort(key=lambda b: (-b["tfIndex"], b["tStart"]))

    _, final_b1, final_b2 = aligned[-1]
    ls1 = max(1, int(lot_size1))
    ls2 = max(1, int(lot_size2))
    vm1 = float(value_mult1) if value_mult1 is not None and value_mult1 > 0 else float(ls1)
    vm2 = float(value_mult2) if value_mult2 is not None and value_mult2 > 0 else float(ls2)
    p1 = round(float(final_b1.close), 6)
    p2 = round(float(final_b2.close), 6)
    legs_info = {
        "price1": p1,
        "lotSize1": ls1,
        "lotValue1": round(p1 * vm1, 4),
        "market1": market1,
        "price2": p2,
        "lotSize2": ls2,
        "lotValue2": round(p2 * vm2, 4),
        "market2": market2,
    }

    last_price_val = effective_live_ba["mid"] if effective_live_ba else (last_candle["close"] if last_candle else None)

    fair_value_out: dict[str, list[dict[str, Any]]] = {"mid": [], "upper": [], "lower": []}
    fair_value_info: dict[str, Any] | None = None
    if cfg.fv_enabled:
        exp1_ts = _parse_expiry_ts(expiry1)
        exp2_ts = _parse_expiry_ts(expiry2)
        if exp1_ts is None and exp2_ts is None:
            fair_value_info = {
                "hasExpiry": False,
                "fairPrice": None,
                "diffPts": None,
                "fairRatePct": None,
                "impliedRatePct": None,
                "daysToExpiry": None,
                "expiryDate": None,
                "rateSource": "",
            }
        else:
            from .funding import resolve_auto_carry_rate

            out_aligned = aligned[-len(candles_out):] if candles_out else []
            latest_ts = out_aligned[-1][0] if out_aligned else aligned[-1][0]
            t1_last = max(0.0, (exp1_ts - latest_ts) / 86400.0) if exp1_ts is not None else 0.0
            t2_last = max(0.0, (exp2_ts - latest_ts) / 86400.0) if exp2_ts is not None else 0.0
            net_days_last = t1_last - t2_last
            primary_exp_date = expiry1 if (exp1_ts is not None and (exp2_ts is None or t1_last >= t2_last)) else expiry2

            mult = float(cfg.multiplier)
            q1 = _quote_units(market1, ls1, vm1)
            q2 = _quote_units(market2, ls2, vm2)
            parity_ratio = (q1 / q2) if q2 > 0 else 1.0

            # Compute historical median implied rate from fixed 30-day window
            # (daily bars preferred so Fair Value never shifts on scroll-back, TF switch, or reload)
            hist_implied_median: float | None = None
            sample_bars: list[tuple[int, Bar, Bar]] = []
            if daily_bars1 and daily_bars2:
                daily_aligned = align_pair_bars(daily_bars1, daily_bars2)
                sample_bars = daily_aligned[-30:]
            else:
                cutoff_ts = latest_ts - 30 * 86400
                window_30d = [x for x in aligned if x[0] >= cutoff_ts]
                if len(window_30d) > 400:
                    step = max(1, len(window_30d) // 400)
                    sample_bars = window_30d[::step]
                else:
                    sample_bars = window_30d
            implied_samples: list[float] = []
            for ts_s, b1_s, b2_s in sample_bars:
                if cfg.spread_type == "Divide":
                    s_px = (b1_s.close / (b2_s.close if b2_s.close != 0 else 1e-9)) * mult
                else:
                    s_px = (b1_s.close - b2_s.close) * mult
                ir = _calc_implied_rate_pct(
                    s_px, b1_s.close, b2_s.close, ts_s, exp1_ts, exp2_ts, cfg.spread_type, mult, parity_ratio=parity_ratio
                )
                if ir is not None and math.isfinite(ir) and abs(ir) <= 100.0:
                    implied_samples.append(ir)
            if len(implied_samples) >= 5:
                implied_samples.sort()
                mid_i = len(implied_samples) // 2
                hist_implied_median = round(
                    implied_samples[mid_i]
                    if len(implied_samples) % 2 == 1
                    else (implied_samples[mid_i - 1] + implied_samples[mid_i]) / 2.0,
                    2,
                )

            auto_rate_pct, auto_src = resolve_auto_carry_rate(
                cfg.instrument1, cfg.instrument2, abs(net_days_last), mm_rates
            )
            s1_up = cfg.instrument1.strip().upper()
            s2_up = cfg.instrument2.strip().upper()
            is_calendar = exp1_ts is not None and exp2_ts is not None
            has_perp = is_perp1 or is_perp2
            is_usd_metal = any(x.startswith(("GOLD", "SILV", "GD", "SV")) for x in (s1_up, s2_up))

            if cfg.fv_rate_mode == "manual":
                base_rate_pct = float(cfg.fv_manual_rate)
                rate_src = f"Вручную {base_rate_pct:.2f}%"
            elif cfg.fv_rate_mode == "rusfar":
                base_rate_pct = auto_rate_pct
                rate_src = auto_src
            elif cfg.fv_rate_mode == "funding":
                if perp_funding_ann_pct is not None:
                    base_rate_pct = float(perp_funding_ann_pct)
                    rate_src = f"Фандинг 30д {base_rate_pct:.2f}%"
                else:
                    base_rate_pct = auto_rate_pct
                    rate_src = auto_src
            elif cfg.fv_rate_mode == "implied_hist":
                if hist_implied_median is not None:
                    base_rate_pct = hist_implied_median
                    rate_src = f"История (медиана) {base_rate_pct:.2f}%"
                else:
                    base_rate_pct = auto_rate_pct
                    rate_src = auto_src
            else:
                # Smart auto mode
                if (has_perp or is_calendar or is_usd_metal) and hist_implied_median is not None:
                    base_rate_pct = hist_implied_median
                    rate_src = f"Авто (история) {base_rate_pct:.2f}%"
                elif has_perp and perp_funding_ann_pct is not None:
                    base_rate_pct = float(perp_funding_ann_pct)
                    rate_src = f"Авто (фандинг 30д) {base_rate_pct:.2f}%"
                else:
                    base_rate_pct = auto_rate_pct
                    rate_src = f"Авто ({auto_src})"

            eff_rate_pct = base_rate_pct + float(cfg.fv_rate_adj)
            if cfg.fv_rate_adj != 0:
                rate_src = f"{rate_src} ({cfg.fv_rate_adj:+.2f}%)"

            div = float(cfg.fv_dividends)

            def _calc_fv_at(t_sec: int, px1: float, px2: float, rate_pct: float) -> float:
                r = rate_pct / 100.0
                dt1 = max(0.0, (exp1_ts - t_sec) / 86400.0) if exp1_ts is not None else 0.0
                dt2 = max(0.0, (exp2_ts - t_sec) / 86400.0) if exp2_ts is not None else 0.0
                if cfg.spread_type == "Divide":
                    if exp1_ts is not None and exp2_ts is None:
                        div_scaled = div * q2
                        spot_adj = (px2 - div_scaled / max(1e-9, 1.0 + r * dt1 / 365.0)) if div_scaled > 0 else px2
                        ratio = (1.0 + r * dt1 / 365.0) * (spot_adj / px2 if px2 != 0 else 1.0)
                    elif exp2_ts is not None and exp1_ts is None:
                        div_scaled = div * q1
                        spot_adj = (px1 - div_scaled / max(1e-9, 1.0 + r * dt2 / 365.0)) if div_scaled > 0 else px1
                        denom = (1.0 + r * dt2 / 365.0) * (spot_adj / px1 if px1 != 0 else 1.0)
                        ratio = 1.0 / denom if denom != 0 else 1.0
                    else:
                        f1 = 1.0 + r * dt1 / 365.0
                        f2 = 1.0 + r * dt2 / 365.0
                        ratio = (f1 / f2) if f2 != 0 else 1.0
                    return round(ratio * parity_ratio * mult, 5)
                else:
                    if exp1_ts is not None and exp2_ts is None:
                        diff = px2 * r * (dt1 / 365.0) - div
                    elif exp2_ts is not None and exp1_ts is None:
                        diff = -(px1 * r * (dt2 / 365.0) - div)
                    else:
                        ref_spot = px2 if px2 != 0 else px1
                        diff = ref_spot * r * ((dt1 - dt2) / 365.0)
                    return round(diff * mult, 5)

            mid_pts: list[dict[str, Any]] = []
            up_pts: list[dict[str, Any]] = []
            lo_pts: list[dict[str, Any]] = []
            band = float(cfg.fv_band_pct)
            for ts_i, b1_i, b2_i in out_aligned:
                m_val = _calc_fv_at(ts_i, b1_i.close, b2_i.close, eff_rate_pct)
                mid_pts.append({"time": ts_i, "value": m_val})
                if cfg.fv_show_band:
                    b_a = _calc_fv_at(ts_i, b1_i.close, b2_i.close, eff_rate_pct + band)
                    b_b = _calc_fv_at(ts_i, b1_i.close, b2_i.close, eff_rate_pct - band)
                    up_pts.append({"time": ts_i, "value": max(b_a, b_b)})
                    lo_pts.append({"time": ts_i, "value": min(b_a, b_b)})

            fair_value_out = {"mid": mid_pts, "upper": up_pts, "lower": lo_pts}
            fair_px_last = mid_pts[-1]["value"] if mid_pts else None
            diff_pts = (
                round(last_price_val - fair_px_last, 5)
                if (last_price_val is not None and fair_px_last is not None)
                else None
            )

            implied_pct: float | None = None
            if last_price_val is not None and abs(net_days_last) >= 0.5:
                ir_last = _calc_implied_rate_pct(
                    last_price_val, p1, p2, latest_ts, exp1_ts, exp2_ts, cfg.spread_type, mult, parity_ratio=parity_ratio
                )
                implied_pct = round(ir_last, 2) if (ir_last is not None and math.isfinite(ir_last)) else None

            fair_value_info = {
                "hasExpiry": True,
                "fairPrice": fair_px_last,
                "diffPts": diff_pts,
                "fairRatePct": round(eff_rate_pct, 2),
                "impliedRatePct": implied_pct,
                "daysToExpiry": round(abs(net_days_last), 1),
                "expiryDate": primary_exp_date,
                "rateSource": rate_src,
            }

    return {
        "candles": candles_out,
        "exitCandles": exit_candles_out if use_bid_ask else [],
        "bidAsk": effective_live_ba,
        "bbMain": {
            "u1": bb_u1,
            "l1": bb_l1,
            "u2": bb_u2,
            "l2": bb_l2,
            "u3": bb_u3,
            "l3": bb_l3,
            "mid": bb_mid,
        },
        "htfBasis": {
            "tf1": htf_b1,
            "tf2": htf_b2,
            "tf3": htf_b3,
        },
        "htfCandles": htf_list,
        "bgSignals": bg_signals,
        "table": last_table,
        "lastPrice": last_price_val,
        "lastBarLow": last_candle["low"] if last_candle else None,
        "lastBarHigh": last_candle["high"] if last_candle else None,
        "transitions": last_transitions,
        "closedTransitions": closed_transitions,
        "closedBarTime": closed_bar_time,
        "closedPrice": closed_price,
        "legs": legs_info,
        "funding": funding or [],
        "fairValue": fair_value_out,
        "fairValueInfo": fair_value_info,
    }


def extract_pane_tick(snapshot: dict[str, Any]) -> dict[str, Any]:
    """Return compact (~1 KB) latest-bar payload for incremental WebSocket updates."""
    candles = snapshot.get("candles") or []
    last_candle = candles[-1] if candles else None
    last_ts = last_candle["time"] if last_candle else None
    exit_candles = snapshot.get("exitCandles") or []
    last_exit_candle = (
        exit_candles[-1]
        if (exit_candles and last_ts is not None and exit_candles[-1]["time"] == last_ts)
        else None
    )

    bb_main: dict[str, Any] = {}
    for k, pts in (snapshot.get("bbMain") or {}).items():
        if pts and (last_ts is None or pts[-1]["time"] == last_ts):
            bb_main[k] = pts[-1]

    htf_basis: dict[str, Any] = {}
    for k, pts in (snapshot.get("htfBasis") or {}).items():
        if pts and (last_ts is None or pts[-1]["time"] == last_ts):
            htf_basis[k] = pts[-1]

    latest_htf: dict[int, dict[str, Any]] = {}
    for hc in snapshot.get("htfCandles") or []:
        idx = int(hc["tfIndex"])
        prev = latest_htf.get(idx)
        if prev is None or hc["tStart"] >= prev["tStart"]:
            latest_htf[idx] = hc

    bg_signals = snapshot.get("bgSignals") or []
    last_bg = bg_signals[-1] if (bg_signals and last_ts is not None and bg_signals[-1]["time"] == last_ts) else None

    fv_tick: dict[str, Any] = {}
    for k, pts in (snapshot.get("fairValue") or {}).items():
        if pts and (last_ts is None or pts[-1]["time"] == last_ts):
            fv_tick[k] = pts[-1]

    return {
        "candle": last_candle,
        "exitCandle": last_exit_candle,
        "bidAsk": snapshot.get("bidAsk"),
        "bbMain": bb_main,
        "htfBasis": htf_basis,
        "htfCandles": list(latest_htf.values()),
        "bgSignal": last_bg,
        "table": snapshot.get("table"),
        "lastPrice": snapshot.get("lastPrice"),
        "legs": snapshot.get("legs"),
        "funding": snapshot.get("funding") or [],
        "fairValue": fv_tick if fv_tick else None,
        "fairValueInfo": snapshot.get("fairValueInfo"),
    }
