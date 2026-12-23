from __future__ import annotations

import math
import time
from app.providers.base import Bar, SpreadQuoteBar
from app.spread_engine import (
    SpreadConfig,
    _RollingWindow,
    aggregate_spread_quote_bars,
    align_pair_bars,
    compute_bid_ask_spread,
    compute_spread_snapshot,
    is_moex_trading_time,
)


def _make_bars(prices: list[float], start_ts: int = 1_700_000_000, step_sec: int = 60) -> list[Bar]:
    bars: list[Bar] = []
    for i, px in enumerate(prices):
        bars.append(
            Bar(
                time=start_ts + i * step_sec,
                open=px,
                high=px + 0.5,
                low=px - 0.5,
                close=px,
                volume=100.0,
            )
        )
    return bars


def test_align_pair_bars_forward_fills_missing_timestamps():
    b1 = _make_bars([100.0, 102.0], start_ts=1_700_000_000, step_sec=120)
    b2 = _make_bars([50.0, 51.0, 52.0], start_ts=1_700_000_000, step_sec=60)
    aligned = align_pair_bars(b1, b2)
    assert [t for t, _, _ in aligned] == [1_700_000_000, 1_700_000_060, 1_700_000_120]
    # Timestamp +60 forward-fills b1 close=100.0
    assert aligned[1][1].close == 100.0
    assert aligned[1][2].close == 51.0


def test_spread_divide_and_subtract_math():
    # Align start_ts to exact Moscow hour boundary (2023-11-14 10:00:00 MSK = 1699945200)
    start_ts = 1_699_945_200
    b1 = _make_bars([200.0 + i * 0.5 for i in range(60)], start_ts=start_ts, step_sec=60)
    b2 = _make_bars([100.0] * 60, start_ts=start_ts, step_sec=60)

    cfg_div = SpreadConfig(
        instrument1="TATN",
        instrument2="TATNP",
        multiplier=100.0,
        spread_type="Divide",
        len1=10,
        len2=20,
        len3=30,
        tf1_sec=300,
        tf2_sec=900,
        tf3_sec=3600,
    )
    snap = compute_spread_snapshot(b1, b2, cfg_div)
    assert len(snap["candles"]) == 60
    assert snap["candles"][0]["close"] == 200.0
    assert math.isclose(snap["lastPrice"], (200.0 + 59 * 0.5) / 100.0 * 100.0, rel_tol=1e-6)
    assert len(snap["bbMain"]["u1"]) == 60 - 10 + 1
    assert len(snap["htfCandles"]) > 0
    assert snap["table"] is not None
    assert snap["table"]["rows"][0]["tf"] == "5m"

    cfg_sub = SpreadConfig(
        instrument1="TATN",
        instrument2="TATNP",
        multiplier=1.0,
        spread_type="Subtract",
        len1=10,
        len2=20,
        len3=30,
    )
    snap_sub = compute_spread_snapshot(b1, b2, cfg_sub)
    assert math.isclose(snap_sub["candles"][0]["close"], 100.0, rel_tol=1e-6)


def test_mtf_all_up_signal_and_transitions():
    # Build oscillating baseline across 120 minutes so stdev > 0 and allUp == 0 before final spike
    start_ts = 1_699_945_200
    prices1 = [100.0 + ((-1) ** (i // 5)) * 1.0 for i in range(120)] + [120.0]
    prices2 = [100.0] * 121
    b1 = _make_bars(prices1, start_ts=start_ts, step_sec=60)
    b2 = _make_bars(prices2, start_ts=start_ts, step_sec=60)

    cfg = SpreadConfig(
        multiplier=100.0,
        spread_type="Divide",
        len1=5,
        mult1=1.2,
        len2=5,
        mult2=1.8,
        len3=5,
        mult3=2.5,
        show1=True,
        tf1_sec=300,
        show2=True,
        tf2_sec=900,
        show3=False,
    )
    snap = compute_spread_snapshot(b1, b2, cfg)
    assert snap["table"]["allUp"] >= 2
    assert any(t["direction"] == "up" and t["level"] == 2 for t in snap["transitions"])


def test_o1_rolling_stats_accuracy_and_speed():
    vals = [100.0 + math.sin(i * 0.17) * 2.5 + (i % 7) * 0.1 for i in range(200)]
    rw = _RollingWindow(50)
    for idx, v in enumerate(vals):
        mean, sd = rw.push_and_stats(v)
        if idx >= 49:
            window = vals[idx - 49 : idx + 1]
            exact_m = sum(window) / 50.0
            exact_s = math.sqrt(sum((x - exact_m) ** 2 for x in window) / 50.0)
            assert mean is not None and sd is not None
            assert math.isclose(mean, exact_m, rel_tol=1e-9)
            assert math.isclose(sd, exact_s, rel_tol=1e-9)

    start_ts = 1_699_945_200
    b1 = _make_bars([550.0 + math.sin(i * 0.05) * 3.0 for i in range(3300)], start_ts=start_ts, step_sec=60)
    b2 = _make_bars([545.0 + math.cos(i * 0.05) * 2.5 for i in range(3300)], start_ts=start_ts, step_sec=60)
    cfg = SpreadConfig()
    t0 = time.perf_counter()
    snap = compute_spread_snapshot(b1, b2, cfg)
    elapsed = time.perf_counter() - t0
    assert len(snap["candles"]) == 2000
    assert elapsed < 0.25


def test_bid_ask_spread_math_aggregation_and_snapshot():
    cfg_div = SpreadConfig(instrument1="TATN", instrument2="TATNP", multiplier=100.0, spread_type="Divide")
    entry_d, exit_d, mid_d = compute_bid_ask_spread(cfg_div, bid1=200.0, ask1=202.0, bid2=100.0, ask2=101.0)
    assert math.isclose(entry_d, (202.0 / 100.0) * 100.0, rel_tol=1e-6)
    assert math.isclose(exit_d, (200.0 / 101.0) * 100.0, rel_tol=1e-6)
    assert entry_d > exit_d
    assert math.isclose(mid_d, (entry_d + exit_d) / 2.0, rel_tol=1e-5)

    cfg_sub = SpreadConfig(instrument1="A", instrument2="B", multiplier=1.0, spread_type="Subtract")
    entry_s, exit_s, mid_s = compute_bid_ask_spread(cfg_sub, bid1=10.0, ask1=10.5, bid2=9.0, ask2=9.5)
    assert math.isclose(entry_s, 1.5, rel_tol=1e-6)
    assert math.isclose(exit_s, 0.5, rel_tol=1e-6)
    assert math.isclose(mid_s, 1.0, rel_tol=1e-6)

    start_ts = 1_699_945_200
    qbars = [
        SpreadQuoteBar(start_ts, 201.0, 202.0, 200.5, 201.5, 198.0, 198.5, 197.5, 198.2),
        SpreadQuoteBar(start_ts + 60, 201.5, 203.0, 201.0, 202.5, 198.2, 199.0, 198.0, 198.8),
    ]
    agg_5m = aggregate_spread_quote_bars(qbars, 300)
    assert len(agg_5m) == 1
    assert agg_5m[0].entry_open == 201.0
    assert agg_5m[0].entry_high == 203.0
    assert agg_5m[0].entry_low == 200.5
    assert agg_5m[0].entry_close == 202.5
    assert agg_5m[0].exit_close == 198.8

    b1 = _make_bars([200.0, 200.0, 200.0], start_ts=start_ts, step_sec=60)
    b2 = _make_bars([100.0, 100.0, 100.0], start_ts=start_ts, step_sec=60)
    snap = compute_spread_snapshot(
        b1,
        b2,
        cfg_div,
        quote_bars=qbars,
        live_bid_ask={"entry": 202.0, "exit": 198.0, "mid": 200.0},
    )
    assert snap["candles"][0].get("isBidAsk") is True
    assert snap["candles"][0]["close"] == 201.5
    assert snap["candles"][2].get("isBidAsk") is None  # fallback to Last bar
    assert len(snap["exitCandles"]) == 2
    assert snap["exitCandles"][1]["close"] == 198.8
    assert snap["lastPrice"] == 200.0


def test_is_moex_trading_time_boundaries():
    from datetime import datetime
    from zoneinfo import ZoneInfo

    msk = ZoneInfo("Europe/Moscow")
    assert is_moex_trading_time(datetime(2026, 12, 4, 6, 49, 59, tzinfo=msk).timestamp()) is False
    assert is_moex_trading_time(datetime(2026, 12, 4, 6, 50, 0, tzinfo=msk).timestamp()) is True
    assert is_moex_trading_time(datetime(2026, 12, 4, 23, 49, 59, tzinfo=msk).timestamp()) is True
    assert is_moex_trading_time(datetime(2026, 12, 4, 23, 50, 0, tzinfo=msk).timestamp()) is False
    assert is_moex_trading_time(datetime(2026, 12, 5, 0, 5, 0, tzinfo=msk).timestamp()) is False


def test_fair_value_cny_and_stock_dividends():
    from datetime import datetime
    from zoneinfo import ZoneInfo

    msk = ZoneInfo("Europe/Moscow")
    start_ts = int(datetime(2026, 12, 23, 18, 50, 0, tzinfo=msk).timestamp())
    b1 = _make_bars([12.62, 12.63], start_ts=start_ts, step_sec=60)
    b2 = _make_bars([12.28, 12.28], start_ts=start_ts, step_sec=60)
    mm = {"RUSFAR": 13.75, "RUSFAR1M": 14.04, "RUSFAR3M": 14.27, "RUSFARCNY": 2.16, "RUSFARUSD": 1.86}

    # 1. Explicit RUSFAR mode for spot-based carry (CNY-3.27 / CNYRUB_TOM)
    cfg = SpreadConfig(
        mode="spread",
        instrument1="CNY-3.27",
        instrument2="CNYRUB_TOM",
        multiplier=100.0,
        spread_type="Divide",
        mtf_enabled=False,
        fv_enabled=True,
        fv_rate_mode="rusfar",
        fv_show_band=True,
        fv_band_pct=1.5,
    )
    snap = compute_spread_snapshot(b1, b2, cfg, expiry1="2027-03-18", expiry2=None, mm_rates=mm)
    info = snap["fairValueInfo"]
    assert info is not None and info["hasExpiry"] is True
    assert info["daysToExpiry"] == 85.0
    assert info["fairRatePct"] == 12.11
    assert abs(info["fairPrice"] - round(100.0 * (1.0 + 0.1211 * 85.0 / 365.0), 5)) < 1e-4
    assert info["impliedRatePct"] is not None
    fv = snap["fairValue"]
    assert len(fv["mid"]) == 2
    assert fv["upper"][-1]["value"] > fv["mid"][-1]["value"] > fv["lower"][-1]["value"]

    # 2. Smart auto mode for futures vs perpetual calibrates to historical median implied rate
    p1_hist = [12.505, 12.508, 12.506, 12.507, 12.508, 12.509]
    p2_hist = [12.280, 12.280, 12.280, 12.280, 12.280, 12.280]
    cfg_auto_perp = SpreadConfig(
        mode="spread",
        instrument1="CNY-3.27",
        instrument2="CNYRUBF",
        multiplier=1000.0,
        spread_type="Divide",
        mtf_enabled=False,
        fv_enabled=True,
        fv_rate_mode="auto",
    )
    snap_auto = compute_spread_snapshot(
        _make_bars(p1_hist, start_ts=start_ts, step_sec=60),
        _make_bars(p2_hist, start_ts=start_ts, step_sec=60),
        cfg_auto_perp,
        expiry1="2027-03-18",
        expiry2=None,
        mm_rates=mm,
        is_perp2=True,
    )
    auto_info = snap_auto["fairValueInfo"]
    assert auto_info is not None
    assert "история" in auto_info["rateSource"]
    assert 7.0 < auto_info["fairRatePct"] < 9.0

    # 3. Funding 30d mode uses perpetual annualized SWAPRATE
    cfg_fund = SpreadConfig(
        mode="spread",
        instrument1="CNY-3.27",
        instrument2="CNYRUBF",
        multiplier=1000.0,
        spread_type="Divide",
        mtf_enabled=False,
        fv_enabled=True,
        fv_rate_mode="funding",
    )
    snap_fund = compute_spread_snapshot(
        b1, b2, cfg_fund, expiry1="2027-03-18", expiry2=None, mm_rates=mm, is_perp2=True, perp_funding_ann_pct=10.87
    )
    assert snap_fund["fairValueInfo"]["fairRatePct"] == 10.87

    # 4. Gold and Silver USD carry defaults in rusfar mode
    cfg_gold = SpreadConfig(mode="spread", instrument1="GOLD-6.27", instrument2="GOLD-3.27", mtf_enabled=False, fv_enabled=True, fv_rate_mode="rusfar")
    cfg_silv = SpreadConfig(mode="spread", instrument1="SILV-6.27", instrument2="SILV-3.27", mtf_enabled=False, fv_enabled=True, fv_rate_mode="rusfar")
    assert compute_spread_snapshot(b1, b2, cfg_gold, expiry1="2027-06-18", expiry2="2027-03-19")["fairValueInfo"]["fairRatePct"] == 7.5
    assert compute_spread_snapshot(b1, b2, cfg_silv, expiry1="2027-06-18", expiry2="2027-03-19")["fairValueInfo"]["fairRatePct"] == 9.7

    # 5. Stock future with dividends reduces fair spread price
    sb1 = _make_bars([290.0], start_ts=start_ts, step_sec=60)
    sb2 = _make_bars([280.0], start_ts=start_ts, step_sec=60)
    cfg_nodiv = SpreadConfig(
        mode="spread",
        instrument1="SBRF-3.27",
        instrument2="SBER",
        multiplier=100.0,
        spread_type="Divide",
        mtf_enabled=False,
        fv_enabled=True,
        fv_rate_mode="manual",
        fv_manual_rate=14.0,
        fv_dividends=0.0,
    )
    cfg_div = SpreadConfig(
        mode="spread",
        instrument1="SBRF-3.27",
        instrument2="SBER",
        multiplier=100.0,
        spread_type="Divide",
        mtf_enabled=False,
        fv_enabled=True,
        fv_rate_mode="manual",
        fv_manual_rate=14.0,
        fv_dividends=10.0,
    )
    s_nodiv = compute_spread_snapshot(sb1, sb2, cfg_nodiv, expiry1="2027-03-18", expiry2=None)
    s_div = compute_spread_snapshot(sb1, sb2, cfg_div, expiry1="2027-03-18", expiry2=None)
    assert s_div["fairValueInfo"]["fairPrice"] < s_nodiv["fairValueInfo"]["fairPrice"]


def test_fair_value_quote_unit_parity_si_usdrubf_and_sbrf_sber():
    from datetime import datetime
    from zoneinfo import ZoneInfo

    msk = ZoneInfo("Europe/Moscow")
    start_ts = int(datetime(2026, 12, 23, 18, 50, 0, tzinfo=msk).timestamp())
    mm = {"RUSFAR": 13.75, "RUSFAR1M": 14.04, "RUSFAR3M": 14.27, "RUSFARCNY": 2.16, "RUSFARUSD": 1.86}

    # SI-3.27 (quoted per 1000 USD: lot=1000, vm=1.0) vs USDRUBF (quoted per 1 USD: lot=1000, vm=1000.0)
    si_bars = _make_bars([83550.0] * 6, start_ts=start_ts, step_sec=60)
    usd_bars = _make_bars([82.54] * 6, start_ts=start_ts, step_sec=60)

    cfg_m1 = SpreadConfig(
        mode="spread",
        instrument1="SI-3.27",
        instrument2="USDRUBF",
        multiplier=1.0,
        spread_type="Divide",
        mtf_enabled=False,
        fv_enabled=True,
        fv_rate_mode="auto",
    )
    snap_m1 = compute_spread_snapshot(
        si_bars,
        usd_bars,
        cfg_m1,
        lot_size1=1000,
        value_mult1=1.0,
        market1="futures",
        lot_size2=1000,
        value_mult2=1000.0,
        market2="futures",
        expiry1="2027-03-18",
        expiry2=None,
        mm_rates=mm,
        is_perp2=True,
    )
    info1 = snap_m1["fairValueInfo"]
    assert info1 is not None and info1["hasExpiry"] is True
    assert 1010.0 < info1["fairPrice"] < 1015.0
    assert 4.5 < info1["impliedRatePct"] < 6.0

    # With multiplier=1000, fairPrice scales by 1000x to match market 1,012,236
    cfg_m1000 = SpreadConfig(
        mode="spread",
        instrument1="SI-3.27",
        instrument2="USDRUBF",
        multiplier=1000.0,
        spread_type="Divide",
        mtf_enabled=False,
        fv_enabled=True,
        fv_rate_mode="rusfar",
    )
    snap_m1000 = compute_spread_snapshot(
        si_bars,
        usd_bars,
        cfg_m1000,
        lot_size1=1000,
        value_mult1=1.0,
        market1="futures",
        lot_size2=1000,
        value_mult2=1000.0,
        market2="futures",
        expiry1="2027-03-18",
        expiry2=None,
        mm_rates=mm,
        is_perp2=True,
    )
    info1000 = snap_m1000["fairValueInfo"]
    assert info1000 is not None
    assert 1_020_000.0 < info1000["fairPrice"] < 1_035_000.0
    assert 4.5 < info1000["impliedRatePct"] < 6.0

    # SBRF-3.27 (quoted per 100 shares) vs SBER (stock, quoted per 1 share)
    sbrf_bars = _make_bars([28000.0], start_ts=start_ts, step_sec=60)
    sber_bars = _make_bars([273.0], start_ts=start_ts, step_sec=60)
    cfg_sber = SpreadConfig(
        mode="spread",
        instrument1="SBRF-3.27",
        instrument2="SBER",
        multiplier=1.0,
        spread_type="Divide",
        mtf_enabled=False,
        fv_enabled=True,
        fv_rate_mode="rusfar",
    )
    snap_sber = compute_spread_snapshot(
        sbrf_bars,
        sber_bars,
        cfg_sber,
        lot_size1=100,
        value_mult1=1.0,
        market1="futures",
        lot_size2=10,
        value_mult2=10.0,
        market2="stock",
        expiry1="2027-03-18",
        expiry2=None,
        mm_rates=mm,
    )
    info_sber = snap_sber["fairValueInfo"]
    assert info_sber is not None
    assert 102.0 < info_sber["fairPrice"] < 104.5

    # MXI-3.27 (MOEX reports lot=1, vm=10.0) vs IMOEXF (lot=10, vm=10.0), both quoted in index points
    mxi_bars = _make_bars([2240.0], start_ts=start_ts, step_sec=60)
    imoex_bars = _make_bars([2185.0], start_ts=start_ts, step_sec=60)
    cfg_mxi = SpreadConfig(
        mode="spread",
        instrument1="MXI-3.27",
        instrument2="IMOEXF",
        multiplier=100.0,
        spread_type="Divide",
        mtf_enabled=False,
        fv_enabled=True,
        fv_rate_mode="rusfar",
    )
    snap_mxi = compute_spread_snapshot(
        mxi_bars,
        imoex_bars,
        cfg_mxi,
        lot_size1=1,
        value_mult1=10.0,
        market1="futures",
        lot_size2=10,
        value_mult2=10.0,
        market2="futures",
        expiry1="2027-03-18",
        expiry2=None,
        mm_rates=mm,
        is_perp2=True,
    )
    info_mxi = snap_mxi["fairValueInfo"]
    assert info_mxi is not None
    assert 102.0 < info_mxi["fairPrice"] < 104.5


def test_fair_value_scroll_invariance_with_daily_bars():
    from datetime import datetime
    from zoneinfo import ZoneInfo

    msk = ZoneInfo("Europe/Moscow")
    end_ts = int(datetime(2026, 12, 23, 18, 50, 0, tzinfo=msk).timestamp())
    daily_start = end_ts - 29 * 86400
    d1 = _make_bars([12.50 + i * 0.002 for i in range(30)], start_ts=daily_start, step_sec=86400)
    d2 = _make_bars([12.28] * 30, start_ts=daily_start, step_sec=86400)

    cfg = SpreadConfig(
        mode="spread",
        instrument1="CNY-3.27",
        instrument2="CNYRUBF",
        multiplier=1000.0,
        spread_type="Divide",
        mtf_enabled=False,
        fv_enabled=True,
        fv_rate_mode="auto",
    )

    short_b1 = _make_bars([12.51] * 10, start_ts=end_ts - 9 * 60, step_sec=60)
    short_b2 = _make_bars([12.28] * 10, start_ts=end_ts - 9 * 60, step_sec=60)

    long_b1 = _make_bars([12.51 + (i % 5) * 0.01 for i in range(500)], start_ts=end_ts - 499 * 60, step_sec=60)
    long_b2 = _make_bars([12.28] * 500, start_ts=end_ts - 499 * 60, step_sec=60)

    snap_short = compute_spread_snapshot(
        short_b1, short_b2, cfg, expiry1="2027-03-18", is_perp2=True, daily_bars1=d1, daily_bars2=d2
    )
    snap_long = compute_spread_snapshot(
        long_b1, long_b2, cfg, expiry1="2027-03-18", is_perp2=True, daily_bars1=d1, daily_bars2=d2
    )
    assert snap_short["fairValueInfo"]["fairRatePct"] == snap_long["fairValueInfo"]["fairRatePct"]
    assert snap_short["fairValueInfo"]["fairPrice"] == snap_long["fairValueInfo"]["fairPrice"]
