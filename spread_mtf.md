//@version=5
indicator("Spread MTF", shorttitle="Spread", overlay=false, max_boxes_count=500, max_lines_count=500)

// ═════ 1. Инструменты и спред ═════
g1 = "1. Инструменты и спред"
instrument1 = input.symbol("XAUUSD", "Instrument 1", group=g1)
instrument2 = input.symbol("XAUEUR", "Instrument 2", group=g1)
multiplier  = input.float(100.0, "Multiplier", group=g1)
spreadType  = input.string("Divide", "Spread Calculation", options=["Divide", "Subtract"], group=g1)

// ═════ 2. Полосы Боллинджера (общие для всех ТФ) ═════
g2 = "2. Полосы Боллинджера (для всех ТФ)"
len1  = input.int(50,    "BB 1:  период", minval=2, group=g2, inline="b1")
mult1 = input.float(2.0, "откл. σ", minval=0.1, step=0.1, group=g2, inline="b1")
line1 = input.bool(true, "линии", group=g2, inline="b1")

len2  = input.int(50,    "BB 2:  период", minval=2, group=g2, inline="b2")
mult2 = input.float(3.0, "откл. σ", minval=0.1, step=0.1, group=g2, inline="b2")
line2 = input.bool(true, "линии", group=g2, inline="b2")

len3  = input.int(50,    "BB 3:  период", minval=2, group=g2, inline="b3")
mult3 = input.float(4.0, "откл. σ", minval=0.1, step=0.1, group=g2, inline="b3")
line3 = input.bool(true, "линии", group=g2, inline="b3")

showMain = input.bool(true, "Полосы текущего графика", group=g2, inline="m")
mainCol  = input.color(color.teal, "", group=g2, inline="m")
showMid  = input.bool(true, "Средние линии (по BB 1)", group=g2)

// ═════ 3. Таймфреймы (свечи и сигнал) ═════
g3 = "3. Таймфреймы"
show1 = input.bool(true,  "ТФ 1", group=g3, inline="t1")
tf1   = input.timeframe("5",  "", group=g3, inline="t1")
up1   = input.color(color.new(color.gray, 75), "", group=g3, inline="t1")
dn1   = input.color(color.new(color.gray, 85), "", group=g3, inline="t1")

show2 = input.bool(true,  "ТФ 2", group=g3, inline="t2")
tf2   = input.timeframe("15", "", group=g3, inline="t2")
up2   = input.color(color.new(color.blue, 80), "", group=g3, inline="t2")
dn2   = input.color(color.new(color.blue, 90), "", group=g3, inline="t2")

show3 = input.bool(true,  "ТФ 3", group=g3, inline="t3")
tf3   = input.timeframe("60", "", group=g3, inline="t3")
up3   = input.color(color.new(color.orange, 80), "", group=g3, inline="t3")
dn3   = input.color(color.new(color.orange, 90), "", group=g3, inline="t3")

// ═════ 4. Средние линии других ТФ ═════
g4 = "4. Средние линии других ТФ на графике"
bbT1  = input.bool(false, "Средняя ТФ 1", group=g4, inline="p1")
bcol1 = input.color(color.gray, "", group=g4, inline="p1")
bbT2  = input.bool(true,  "Средняя ТФ 2", group=g4, inline="p2")
bcol2 = input.color(color.blue, "", group=g4, inline="p2")
bbT3  = input.bool(true,  "Средняя ТФ 3", group=g4, inline="p3")
bcol3 = input.color(color.orange, "", group=g4, inline="p3")

// ═════ 5. Сигнал (заливка фона) ═════
g5 = "5. Сигнал (заливка фона)"
useBg = input.bool(true, "Заливать фон", group=g5)
upCol = input.color(color.red,   "Все ТФ ВЫШЕ полос", group=g5)
dnCol = input.color(color.green, "Все ТФ НИЖЕ полос", group=g5)
op1   = input.int(25,  "Заливка уровня 1 (BB 1), %", minval=0, maxval=100, group=g5)
op2   = input.int(50,  "Заливка уровня 2 (BB 2), %", minval=0, maxval=100, group=g5)
op3   = input.int(100, "Заливка уровня 3 (BB 3), %", minval=0, maxval=100, group=g5)

// ───── OHLC ─────
[o1, h1, l1, c1] = request.security(instrument1, timeframe.period, [open, high, low, close])
[o2, h2, l2, c2] = request.security(instrument2, timeframe.period, [open, high, low, close])

spreadOpen  = (spreadType == "Divide" ? o1 / o2 : o1 - o2) * multiplier
spreadHigh  = (spreadType == "Divide" ? h1 / h2 : h1 - h2) * multiplier
spreadLow   = (spreadType == "Divide" ? l1 / l2 : l1 - l2) * multiplier
spreadClose = (spreadType == "Divide" ? c1 / c2 : c1 - c2) * multiplier

// ───── Среднее и σ для ТФ и периода (по закрытиям этого ТФ) ─────
f_stats(string tf, int len, bool need) =>
    var array<float> closes = array.new_float()
    var float sm = 0.0
    var float sq = 0.0
    tStart = time(tf)
    isNew  = not na(tStart) and (na(tStart[1]) or tStart != tStart[1])
    ok     = need and not na(tStart) and timeframe.in_seconds(tf) >= timeframe.in_seconds(timeframe.period)
    float mean = na
    float sd   = na
    if ok
        if isNew and bar_index > 0
            p = spreadClose[1]
            if not na(p)
                array.push(closes, p)
                sm += p
                sq += p * p
                if array.size(closes) > len - 1
                    r = array.shift(closes)
                    sm -= r
                    sq -= r * r
        n = array.size(closes) + 1
        m = (sm + spreadClose) / n
        v = (sq + spreadClose * spreadClose) / n - m * m
        s = math.sqrt(math.max(v, 0.0))
        if n >= len
            mean := m
            sd   := s
    [mean, sd]

// m{ТФ}{BB}, s{ТФ}{BB}
[m11, s11] = f_stats(tf1, len1, show1)
[m12, s12] = f_stats(tf1, len2, show1)
[m13, s13] = f_stats(tf1, len3, show1)

[m21, s21] = f_stats(tf2, len1, show2)
[m22, s22] = f_stats(tf2, len2, show2)
[m23, s23] = f_stats(tf2, len3, show2)

[m31, s31] = f_stats(tf3, len1, show3)
[m32, s32] = f_stats(tf3, len2, show3)
[m33, s33] = f_stats(tf3, len3, show3)

// ───── Уровень отклонения ТФ: 0..3 вверх и вниз ─────
f_levels(float ma, float sa, float mb, float sb, float mc, float sc, bool show) =>
    bool act = show and (not na(sa) or not na(sb) or not na(sc))
    int u = 0
    int d = 0
    if act
        u := spreadClose >= mc + mult3 * sc ? 3 : spreadClose >= mb + mult2 * sb ? 2 : spreadClose >= ma + mult1 * sa ? 1 : 0
        d := spreadClose <= mc - mult3 * sc ? 3 : spreadClose <= mb - mult2 * sb ? 2 : spreadClose <= ma - mult1 * sa ? 1 : 0
    [act, u, d]

[a1, lu1, ld1] = f_levels(m11, s11, m12, s12, m13, s13, show1)
[a2, lu2, ld2] = f_levels(m21, s21, m22, s22, m23, s23, show2)
[a3, lu3, ld3] = f_levels(m31, s31, m32, s32, m33, s33, show3)

// отклонение в σ относительно BB 1 (для таблицы)
z1 = a1 and s11 > 0 ? (spreadClose - m11) / s11 : na
z2 = a2 and s21 > 0 ? (spreadClose - m21) / s21 : na
z3 = a3 and s31 > 0 ? (spreadClose - m31) / s31 : na

// ───── Общий уровень: по самому слабому из активных ТФ ─────
actCnt = (a1 ? 1 : 0) + (a2 ? 1 : 0) + (a3 ? 1 : 0)
allUp  = actCnt > 0 ? math.min(a1 ? lu1 : 3, a2 ? lu2 : 3, a3 ? lu3 : 3) : 0
allDn  = actCnt > 0 ? math.min(a1 ? ld1 : 3, a2 ? ld2 : 3, a3 ? ld3 : 3) : 0

// ───── Свечи старших ТФ ─────
f_htf(string tf, bool show, color cUp, color cDn) =>
    var float o = na
    var float h = na
    var float l = na
    var box   b = na
    var line  w = na

    tStart = time(tf)
    tEnd   = time_close(tf)
    isNew  = na(tStart[1]) or tStart != tStart[1]
    valid  = show and not na(tStart) and timeframe.in_seconds(tf) > timeframe.in_seconds(timeframe.period)

    if valid
        if isNew
            o := spreadOpen
            h := spreadHigh
            l := spreadLow
        else
            h := math.max(h, spreadHigh)
            l := math.min(l, spreadLow)

        col = spreadClose >= o ? cUp : cDn
        pad = int((tEnd - tStart) * 0.1)
        mid = int((tStart + tEnd) / 2)

        if isNew
            b := box.new(tStart + pad, math.max(o, spreadClose), tEnd - pad, math.min(o, spreadClose), xloc=xloc.bar_time, border_color=col, bgcolor=col)
            w := line.new(mid, h, mid, l, xloc=xloc.bar_time, color=col)

        box.set_top(b, math.max(o, spreadClose))
        box.set_bottom(b, math.min(o, spreadClose))
        box.set_bgcolor(b, col)
        box.set_border_color(b, col)
        line.set_y1(w, h)
        line.set_y2(w, l)
        line.set_color(w, col)
    0

f_htf(tf3, show3, up3, dn3)
f_htf(tf2, show2, up2, dn2)
f_htf(tf1, show1, up1, dn1)

// ───── Основные свечи спреда ─────
plotcandle(spreadOpen, spreadHigh, spreadLow, spreadClose, title="Spread Candles",
     color = spreadClose >= spreadOpen ? color.green : color.red,
     wickcolor = color.gray, bordercolor = color.gray)

// ───── Полосы текущего графика (BB 1/2/3) ─────
mA = ta.sma(spreadClose, len1)
mB = ta.sma(spreadClose, len2)
mC = ta.sma(spreadClose, len3)
sA = ta.stdev(spreadClose, len1)
sB = ta.stdev(spreadClose, len2)
sC = ta.stdev(spreadClose, len3)

plot(showMain and line1 ? mA + mult1 * sA : na, "Main BB1 Upper", color=color.new(mainCol, 60))
plot(showMain and line1 ? mA - mult1 * sA : na, "Main BB1 Lower", color=color.new(mainCol, 60))
plot(showMain and line2 ? mB + mult2 * sB : na, "Main BB2 Upper", color=color.new(mainCol, 40))
plot(showMain and line2 ? mB - mult2 * sB : na, "Main BB2 Lower", color=color.new(mainCol, 40))
plot(showMain and line3 ? mC + mult3 * sC : na, "Main BB3 Upper", color=color.new(mainCol, 15))
plot(showMain and line3 ? mC - mult3 * sC : na, "Main BB3 Lower", color=color.new(mainCol, 15))

// ───── Средние линии ─────
plot(showMain and showMid ? mA : na, "Main Basis", color=color.new(color.gray, 20), linewidth=2)
plot(bbT1 and showMid ? m11 : na, "TF1 Basis", color=bcol1, linewidth=2, style=plot.style_circles)
plot(bbT2 and showMid ? m21 : na, "TF2 Basis", color=bcol2, linewidth=2, style=plot.style_circles)
plot(bbT3 and showMid ? m31 : na, "TF3 Basis", color=bcol3, linewidth=2, style=plot.style_circles)

// ───── Заливка фона по уровню ─────
f_tr(int l) => 100 - (l >= 3 ? op3 : l == 2 ? op2 : op1)

bgcolor(useBg ? (allUp > 0 ? color.new(upCol, f_tr(allUp)) : allDn > 0 ? color.new(dnCol, f_tr(allDn)) : na) : na, title="Signal fill")

// ───── Алерты ─────
alertcondition(allUp >= 1 and allUp[1] < 1, "ВВЕРХ: уровень 1", "Spread: все ТФ выше BB 1")
alertcondition(allUp >= 2 and allUp[1] < 2, "ВВЕРХ: уровень 2", "Spread: все ТФ выше BB 2")
alertcondition(allUp >= 3 and allUp[1] < 3, "ВВЕРХ: уровень 3", "Spread: все ТФ выше BB 3")
alertcondition(allDn >= 1 and allDn[1] < 1, "ВНИЗ: уровень 1", "Spread: все ТФ ниже BB 1")
alertcondition(allDn >= 2 and allDn[1] < 2, "ВНИЗ: уровень 2", "Spread: все ТФ ниже BB 2")
alertcondition(allDn >= 3 and allDn[1] < 3, "ВНИЗ: уровень 3", "Spread: все ТФ ниже BB 3")

// ───── Таблица ─────
f_txt(bool show, bool act, int u, int d) =>
    not show ? "выкл" : not act ? "н/д" : u > 0 ? "▲ ур." + str.tostring(u) : d > 0 ? "▼ ур." + str.tostring(d) : "• норма"

f_col(bool act, int u, int d) =>
    not act ? color.gray : u > 0 ? upCol : d > 0 ? dnCol : color.white

f_z(float z) => na(z) ? "" : str.tostring(z, "+0.00;-0.00") + "σ"

var table infoTable = table.new(position.bottom_right, 3, 6,
     bgcolor=color.new(color.black, 85), border_width=1, border_color=color.new(color.gray, 50))

if barstate.islast
    table.cell(infoTable, 0, 0, "ТФ", text_color=color.silver)
    table.cell(infoTable, 1, 0, "Уровень", text_color=color.silver)
    table.cell(infoTable, 2, 0, "σ (BB 1)", text_color=color.silver)

    table.cell(infoTable, 0, 1, tf1, text_color=color.white)
    table.cell(infoTable, 1, 1, f_txt(show1, a1, lu1, ld1), text_color=f_col(a1, lu1, ld1))
    table.cell(infoTable, 2, 1, f_z(z1), text_color=color.silver)

    table.cell(infoTable, 0, 2, tf2, text_color=color.white)
    table.cell(infoTable, 1, 2, f_txt(show2, a2, lu2, ld2), text_color=f_col(a2, lu2, ld2))
    table.cell(infoTable, 2, 2, f_z(z2), text_color=color.silver)

    table.cell(infoTable, 0, 3, tf3, text_color=color.white)
    table.cell(infoTable, 1, 3, f_txt(show3, a3, lu3, ld3), text_color=f_col(a3, lu3, ld3))
    table.cell(infoTable, 2, 3, f_z(z3), text_color=color.silver)

    table.cell(infoTable, 0, 4, "ВСЕ ТФ", text_color=color.white)
    table.cell(infoTable, 1, 4, allUp > 0 ? "▲ ур." + str.tostring(allUp) : allDn > 0 ? "▼ ур." + str.tostring(allDn) : "—",
         text_color = allUp > 0 ? upCol : allDn > 0 ? dnCol : color.gray)
    table.cell(infoTable, 2, 4, "", text_color=color.white)

    table.cell(infoTable, 0, 5, spreadType, text_color=color.yellow)
    table.cell(infoTable, 1, 5, instrument1, text_color=color.aqua)
    table.cell(infoTable, 2, 5, instrument2, text_color=color.orange)