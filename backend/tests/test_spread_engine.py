from __future__ import annotations

import math
import time
from app.providers.base import Bar
from app.spread_engine import SpreadConfig, _RollingWindow, align_pair_bars, compute_spread_snapshot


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
