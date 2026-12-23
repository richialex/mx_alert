from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal
from zoneinfo import ZoneInfo

import httpx

logger = logging.getLogger(__name__)
MSK = ZoneInfo("Europe/Moscow")

# Offline fallback lot sizes for MOEX TQBR equities (sourced from Расчет позиции арбитража.xlsx)
DEFAULT_MOEX_LOT_SIZES: dict[str, int] = {
    "AFKS": 100, "AFLT": 10, "ALRS": 10, "AQUA": 1, "ASTR": 1,
    "BANE": 1, "BANEP": 1, "BAZA": 10, "BELU": 1, "BSPB": 10,
    "CBOM": 100, "CHGZ": 10, "CHMF": 1, "DATA": 1, "DIAS": 1,
    "DOMRF": 1, "ENPG": 1, "ETLN": 1, "EUTR": 1, "FEES": 10000,
    "FESH": 1, "FIXR": 1000, "FLOT": 10, "GAZP": 10, "GLRX": 1,
    "GMKN": 10, "HEAD": 1, "HYDR": 1000, "IRAO": 100, "IVAT": 1,
    "LENT": 1, "LKOH": 1, "LSNG": 100, "LSNGP": 10, "LSRG": 1,
    "MAGN": 10, "MBNK": 1, "MDMG": 1, "MGNT": 1, "MOEX": 10,
    "MRKC": 1000, "MRKP": 10000, "MRKU": 10000, "MRKV": 10000, "MRKZ": 10000,
    "MSNG": 1000, "MSRS": 1000, "MTLR": 1, "MTLRP": 10, "MTSS": 10,
    "MVID": 1, "NKHP": 10, "NLMK": 10, "NMTP": 100, "NVTK": 1,
    "OGKB": 1000, "OKEY": 10, "OZON": 1, "OZPH": 10, "PHOR": 1,
    "PIKK": 1, "PLZL": 1, "PMSB": 10, "PMSBP": 10, "POSI": 1,
    "PRMD": 1, "RAGR": 1, "RASP": 10, "RENI": 10, "RNFT": 1,
    "ROLO": 1000, "ROSN": 1, "RTKM": 10, "RTKMP": 10, "RUAL": 10,
    "SBER": 1, "SBERP": 1, "SELG": 10, "SFIN": 1, "SGZH": 100,
    "SIBN": 1, "SMLT": 1, "SNGS": 100, "SNGSP": 10, "SOFL": 10,
    "SPBE": 1, "SVAV": 1, "SVCB": 100, "T": 1, "TATN": 1,
    "TATNP": 1, "TGKA": 100000, "TGKN": 100000, "TRMK": 10, "TRNFP": 1,
    "TTLK": 1000, "UGLD": 1000, "UNAC": 1000, "UPRO": 1000, "UWGN": 1,
    "VKCO": 1, "VSEH": 1, "VSMO": 1, "VTBR": 1, "WUSH": 1,
    "X5": 1, "YDEX": 1,
}

DEFAULT_STOCK_NAMES: dict[str, str] = {
    "TATN": "Татнефть ао",
    "TATNP": "Татнефть ап",
    "SBER": "Сбербанк ао",
    "SBERP": "Сбербанк ап",
    "GAZP": "Газпром",
    "LKOH": "ЛУКОЙЛ",
    "IRAO": "Интер РАО",
    "FEES": "ФСК Россети",
    "SNGS": "Сургутнефтегаз ао",
    "SNGSP": "Сургутнефтегаз ап",
    "RTKM": "Ростелеком ао",
    "RTKMP": "Ростелеком ап",
    "MTLR": "Мечел ао",
    "MTLRP": "Мечел ап",
    "YDEX": "Яндекс",
    "T": "Т-Технологии",
    "ROSN": "Роснефть",
    "NVTK": "НОВАТЭК",
    "GMKN": "Норникель",
    "PLZL": "Полюс",
    "VTBR": "ВТБ",
    "MOEX": "Московская Биржа",
    "MGNT": "Магнит",
    "OZON": "Озон",
    "CHMF": "Северсталь",
    "NLMK": "НЛМК",
    "MAGN": "ММК",
    "ALRS": "АЛРОСА",
    "AFLT": "Аэрофлот",
    "AFKS": "Система",
    "PIKK": "ПИК",
    "PHOR": "ФосАгро",
    "TRNFP": "Транснефть ап",
    "HYDR": "РусГидро",
    "MTSS": "МТС",
    "VKCO": "VK",
    "HEAD": "Хэдхантер",
    "X5": "ИКС 5",
    "BANE": "Башнефть ао",
    "BANEP": "Башнефть ап",
    "SIBN": "Газпром нефть",
    "RUAL": "РУСАЛ",
    "BSPB": "Банк Санкт-Петербург",
    "SVCB": "Совкомбанк",
    "POS": "Группа Позитив",
    "POSI": "Группа Позитив",
}

# Offline seed for popular perpetual & quarterly MOEX FORTS (RFUD) futures
DEFAULT_FUTURES_SEED: list[tuple[str, str, int, float, str, float]] = [
    ("CNYRUBF", "CNYRUBF", 1000, 1000.0, "Вечный фьючерс CNY/RUB", 16000000.0),
    ("USDRUBF", "USDRUBF", 1000, 1000.0, "Вечный фьючерс USD/RUB", 850000.0),
    ("EURRUBF", "EURRUBF", 1000, 1000.0, "Вечный фьючерс EUR/RUB", 250000.0),
    ("IMOEXF", "IMOEXF", 10, 10.0, "Вечный фьючерс Индекс МосБиржи", 500000.0),
    ("GLDRUBF", "GLDRUBF", 1, 1.0, "Вечный фьючерс Золото", 400000.0),
    ("SLVRUBF", "SLVRUBF", 100, 100.0, "Вечный фьючерс Серебро", 200000.0),
    ("SBERF", "SBERF", 100, 100.0, "Вечный фьючерс Сбербанк", 300000.0),
    ("GAZPF", "GAZPF", 100, 100.0, "Вечный фьючерс Газпром", 250000.0),
    ("RGBIF", "RGBIF", 100, 100.0, "Вечный фьючерс RGBI", 150000.0),
    ("CNY-12.26", "CRZ6", 1000, 1000.0, "Фьючерсный контракт CNY-12.26", 30000000.0),
    ("CNY-3.27", "CRH7", 1000, 1000.0, "Фьючерсный контракт CNY-3.27", 500000.0),
    ("SI-12.26", "SiZ6", 1000, 1.0, "Фьючерсный контракт Si-12.26", 8700000.0),
    ("SI-3.27", "SiH7", 1000, 1.0, "Фьючерсный контракт Si-3.27", 400000.0),
    ("EU-12.26", "EuZ6", 1000, 1.0, "Фьючерсный контракт Eu-12.26", 450000.0),
    ("SBRF-12.26", "SRZ6", 100, 1.0, "Фьючерсный контракт SBRF-12.26", 514000.0),
    ("GAZR-12.26", "GZZ6", 100, 1.0, "Фьючерсный контракт GAZR-12.26", 350000.0),
    ("TATN-12.26", "TTZ6", 100, 1.0, "Фьючерсный контракт TATN-12.26", 120000.0),
    ("BR-12.26", "BRZ6", 10, 820.0, "Фьючерсный контракт BR-12.26", 200000.0),
    ("BR-1.27", "BRF7", 10, 820.0, "Фьючерсный контракт BR-1.27", 204000.0),
    ("MXI-12.26", "MMZ6", 1, 1.0, "Фьючерсный контракт MXI-12.26", 150000.0),
    ("RTS-12.26", "RIZ6", 1, 16.4, "Фьючерсный контракт RTS-12.26", 180000.0),
]

POPULAR_PRIORITY = {
    "TATN": 100, "TATNP": 99, "SBER": 98, "SBERP": 97, "GAZP": 96, "LKOH": 95,
    "IRAO": 94, "FEES": 93, "SNGS": 92, "SNGSP": 91, "RTKM": 90, "RTKMP": 89,
    "MTLR": 88, "MTLRP": 87, "YDEX": 86, "T": 85, "ROSN": 84, "NVTK": 83,
    "CNY-12.26": 105, "CNYRUBF": 104, "SI-12.26": 103, "USDRUBF": 102,
    "IMOEXF": 101, "BR-1.27": 96, "SBRF-12.26": 95,
}

_FUTURES_DOT_RE = re.compile(r"^[A-Z0-9]+-\d{1,2}\.\d{2}$")


@dataclass(frozen=True, slots=True)
class InstrumentMeta:
    symbol: str
    secid: str
    alor_code: str
    board: str
    market_type: Literal["stock", "futures"]
    name: str
    lot_size: int
    value_multiplier: float
    open_interest: float = 0.0
    is_perpetual: bool = False
    last_trade_date: str | None = None


def _estimate_expiry_from_symbol(sym_up: str) -> str | None:
    """Estimate MOEX FORTS expiry date (3rd Thursday of M.YY) when network metadata is unavailable."""
    m = _FUTURES_DOT_RE.match(sym_up)
    if not m:
        return None
    try:
        # Match trailing -M.YY
        parts = sym_up.rsplit("-", 1)
        if len(parts) != 2:
            return None
        mm_str, yy_str = parts[1].split(".")
        month = int(mm_str)
        year = 2000 + int(yy_str)
        if not (1 <= month <= 12):
            return None
        d = datetime(year, month, 1)
        # First Thursday (weekday 3)
        days_to_thu = (3 - d.weekday()) % 7
        third_thu = 1 + days_to_thu + 14
        return f"{year:04d}-{month:02d}-{third_thu:02d}"
    except Exception:
        return None


def _split_board_prefix(raw: str) -> tuple[str | None, str]:
    s = raw.strip()
    if ":" in s:
        _, s = s.split(":", 1)
    if "." in s:
        prefix, rest = s.split(".", 1)
        if prefix.isascii() and prefix.isalpha() and 3 <= len(prefix) <= 4 and rest:
            return prefix.upper(), rest.strip()
    return None, s


def _looks_like_futures(code_up: str) -> bool:
    if code_up.endswith(("RUBF", "IMOEXF", "GLDRUBF", "SBERF", "GAZPF", "RGBIF", "USDF")):
        return True
    if _FUTURES_DOT_RE.match(code_up):
        return True
    return False


def _is_perpetual_future(secid_up: str, short_up: str, last_trade: str = "") -> bool:
    if last_trade >= "2090-01-01":
        return True
    return (secid_up == short_up and secid_up.endswith("F") and "-" not in secid_up) or secid_up.endswith(
        ("RUBF", "IMOEXF", "GLDRUBF", "SBERF", "GAZPF", "RGBIF", "USDF")
    )


class InstrumentRegistry:
    """Thread/async-safe registry of MOEX equities (TQBR) and FORTS futures (RFUD)."""

    def __init__(self, enable_network: bool = True, default_board: str = "TQBR") -> None:
        self._enable_network = enable_network
        self._default_board = default_board.strip().upper() or "TQBR"
        self._by_key: dict[str, InstrumentMeta] = {}
        self._canonical: dict[tuple[str, str], InstrumentMeta] = {}
        self._board_loaded: set[str] = set()
        self._checked_symbols: set[str] = set()
        self._lock = asyncio.Lock()
        self._seed_defaults()

    def _register(self, meta: InstrumentMeta, extra_keys: tuple[str, ...] = ()) -> None:
        canon_key = (meta.board, meta.secid.upper())
        self._canonical[canon_key] = meta
        keys = {
            meta.symbol.upper(),
            meta.secid.upper(),
            meta.alor_code.upper(),
            f"{meta.board}.{meta.symbol.upper()}",
            f"{meta.board}.{meta.secid.upper()}",
            *(k.upper() for k in extra_keys if k),
        }
        for k in keys:
            self._by_key[k] = meta

    def _seed_defaults(self) -> None:
        for sym, lot in DEFAULT_MOEX_LOT_SIZES.items():
            sym_up = sym.upper()
            meta = InstrumentMeta(
                symbol=sym_up,
                secid=sym_up,
                alor_code=sym_up,
                board=self._default_board,
                market_type="stock",
                name=DEFAULT_STOCK_NAMES.get(sym_up, sym_up),
                lot_size=lot,
                value_multiplier=float(lot),
                open_interest=0.0,
            )
            self._register(meta)

        for sym, secid, lot_vol, val_mult, name, oi in DEFAULT_FUTURES_SEED:
            sym_up = sym.upper()
            secid_up = secid.upper()
            is_perp = _is_perpetual_future(secid_up, sym_up)
            meta = InstrumentMeta(
                symbol=sym_up,
                secid=secid,
                alor_code=sym_up,
                board="RFUD",
                market_type="futures",
                name=name,
                lot_size=lot_vol,
                value_multiplier=val_mult,
                open_interest=oi,
                is_perpetual=is_perp,
                last_trade_date=None if is_perp else _estimate_expiry_from_symbol(sym_up),
            )
            self._register(meta)

    def resolve(self, symbol: str) -> InstrumentMeta:
        explicit_board, code = _split_board_prefix(symbol)
        code_up = code.strip().upper()
        if explicit_board:
            found = self._by_key.get(f"{explicit_board}.{code_up}") or self._by_key.get(code_up)
            if found is not None and found.board == explicit_board:
                return found
        else:
            found = self._by_key.get(code_up)
            if found is not None:
                return found

        if explicit_board == "RFUD" or (explicit_board is None and _looks_like_futures(code_up)):
            is_perp = _is_perpetual_future(code_up, code_up)
            return InstrumentMeta(
                symbol=code_up,
                secid=code.strip(),
                alor_code=code_up,
                board="RFUD",
                market_type="futures",
                name=code.strip(),
                lot_size=1,
                value_multiplier=1.0,
                open_interest=0.0,
                is_perpetual=is_perp,
                last_trade_date=None if is_perp else _estimate_expiry_from_symbol(code_up),
            )

        board = explicit_board or self._default_board
        return InstrumentMeta(
            symbol=code_up,
            secid=code_up,
            alor_code=code_up,
            board=board,
            market_type="stock",
            name=code_up,
            lot_size=1,
            value_multiplier=1.0,
            open_interest=0.0,
        )

    def get_lot_size(self, symbol: str) -> int:
        return self.resolve(symbol).lot_size

    async def refresh_board(self, board: str = "TQBR") -> None:
        if not self._enable_network:
            return
        clean_board = board.strip().upper() or self._default_board
        async with self._lock:
            if clean_board in self._board_loaded:
                return
            url = (
                f"http://iss.moex.com/iss/engines/stock/markets/shares/"
                f"boards/{clean_board}/securities.json"
            )
            try:
                async with httpx.AsyncClient(timeout=8.0) as client:
                    resp = await client.get(
                        url,
                        params={
                            "iss.meta": "off",
                            "iss.only": "securities",
                            "securities.columns": "SECID,SHORTNAME,SECNAME,LOTSIZE,STATUS",
                        },
                    )
                    resp.raise_for_status()
                    payload = resp.json()
                sec = payload.get("securities", {})
                cols: list[str] = sec.get("columns", [])
                rows: list[list[Any]] = sec.get("data", [])
                if "SECID" in cols and "LOTSIZE" in cols:
                    i_id = cols.index("SECID")
                    i_lot = cols.index("LOTSIZE")
                    i_sn = cols.index("SHORTNAME") if "SHORTNAME" in cols else -1
                    i_full = cols.index("SECNAME") if "SECNAME" in cols else -1
                    i_st = cols.index("STATUS") if "STATUS" in cols else -1
                    for row in rows:
                        secid = str(row[i_id] or "").strip().upper()
                        if not secid:
                            continue
                        status_val = str(row[i_st] or "").strip().upper() if i_st >= 0 else ""
                        if status_val == "N":
                            continue
                        lot_raw = row[i_lot]
                        lot_val = int(lot_raw) if lot_raw is not None and int(lot_raw) > 0 else 1
                        short_name = str(row[i_sn] or "").strip() if i_sn >= 0 else ""
                        full_name = str(row[i_full] or "").strip() if i_full >= 0 else ""
                        display_name = short_name or full_name or DEFAULT_STOCK_NAMES.get(secid, secid)
                        self._register(
                            InstrumentMeta(
                                symbol=secid,
                                secid=secid,
                                alor_code=secid,
                                board=clean_board,
                                market_type="stock",
                                name=display_name,
                                lot_size=lot_val,
                                value_multiplier=float(lot_val),
                                open_interest=0.0,
                            ),
                            extra_keys=(full_name,) if False else (),
                        )
                self._board_loaded.add(clean_board)
            except Exception as exc:
                logger.debug("MOEX ISS stock board refresh skipped (%s): %s", clean_board, exc)

    async def refresh_futures(self, board: str = "RFUD") -> None:
        if not self._enable_network:
            return
        clean_board = board.strip().upper() or "RFUD"
        async with self._lock:
            if clean_board in self._board_loaded:
                return
            url = (
                f"http://iss.moex.com/iss/engines/futures/markets/forts/"
                f"boards/{clean_board}/securities.json"
            )
            try:
                async with httpx.AsyncClient(timeout=8.0) as client:
                    resp = await client.get(
                        url,
                        params={
                            "iss.meta": "off",
                            "iss.only": "securities",
                            "securities.columns": "SECID,SHORTNAME,SECNAME,MINSTEP,STEPPRICE,LOTVOLUME,LASTTRADEDATE,PREVOPENPOSITION",
                        },
                    )
                    resp.raise_for_status()
                    payload = resp.json()
                sec = payload.get("securities", {})
                cols: list[str] = sec.get("columns", [])
                rows: list[list[Any]] = sec.get("data", [])
                if "SECID" in cols and "SHORTNAME" in cols:
                    i_id = cols.index("SECID")
                    i_sn = cols.index("SHORTNAME")
                    i_full = cols.index("SECNAME") if "SECNAME" in cols else -1
                    i_ms = cols.index("MINSTEP") if "MINSTEP" in cols else -1
                    i_sp = cols.index("STEPPRICE") if "STEPPRICE" in cols else -1
                    i_lv = cols.index("LOTVOLUME") if "LOTVOLUME" in cols else -1
                    i_ltd = cols.index("LASTTRADEDATE") if "LASTTRADEDATE" in cols else -1
                    i_oi = cols.index("PREVOPENPOSITION") if "PREVOPENPOSITION" in cols else -1

                    today_msk = datetime.now(MSK).strftime("%Y-%m-%d")
                    for row in rows:
                        secid_exact = str(row[i_id] or "").strip()
                        shortname = str(row[i_sn] or "").strip()
                        if not secid_exact or not shortname:
                            continue
                        last_trade = str(row[i_ltd] or "").strip() if i_ltd >= 0 else ""
                        if last_trade and last_trade < today_msk:
                            continue
                        short_up = shortname.upper()
                        lot_vol_raw = row[i_lv] if i_lv >= 0 else None
                        lot_vol = max(1, int(lot_vol_raw)) if lot_vol_raw is not None and int(lot_vol_raw) > 0 else 1
                        minstep = float(row[i_ms]) if (i_ms >= 0 and row[i_ms] is not None) else 0.0
                        stepprice = float(row[i_sp]) if (i_sp >= 0 and row[i_sp] is not None) else 0.0
                        val_mult = (stepprice / minstep) if (minstep > 0 and stepprice > 0) else float(lot_vol)
                        oi = float(row[i_oi] or 0.0) if (i_oi >= 0 and row[i_oi] is not None) else 0.0
                        secname = str(row[i_full] or "").strip() if i_full >= 0 else shortname
                        is_perp = _is_perpetual_future(secid_exact.upper(), short_up, last_trade)
                        self._register(
                            InstrumentMeta(
                                symbol=short_up,
                                secid=secid_exact,
                                alor_code=short_up,
                                board=clean_board,
                                market_type="futures",
                                name=secname or shortname,
                                lot_size=lot_vol,
                                value_multiplier=val_mult,
                                open_interest=oi,
                                is_perpetual=is_perp,
                                last_trade_date=None if is_perp else (last_trade or _estimate_expiry_from_symbol(short_up)),
                            )
                        )
                self._board_loaded.add(clean_board)
            except Exception as exc:
                logger.debug("MOEX ISS futures refresh skipped (%s): %s", clean_board, exc)

    async def refresh_all(self) -> None:
        if not self._enable_network:
            return
        await asyncio.gather(
            self.refresh_board(self._default_board),
            self.refresh_futures("RFUD"),
        )

    async def ensure_symbol(self, symbol: str) -> int:
        if not self._enable_network:
            return self.get_lot_size(symbol)
        explicit_board, code = _split_board_prefix(symbol)
        code_up = code.strip().upper()
        if explicit_board == "RFUD" or (explicit_board is None and _looks_like_futures(code_up)):
            if "RFUD" not in self._board_loaded:
                await self.refresh_futures("RFUD")
        else:
            target_board = explicit_board or self._default_board
            if target_board not in self._board_loaded:
                await self.refresh_board(target_board)
            if code_up not in self._by_key and "RFUD" not in self._board_loaded:
                await self.refresh_futures("RFUD")

        if code_up not in self._by_key and not _looks_like_futures(code_up):
            board = explicit_board or self._default_board
            full_key = f"{board}.{code_up}"
            if full_key not in self._checked_symbols:
                self._checked_symbols.add(full_key)
                url = (
                    f"http://iss.moex.com/iss/engines/stock/markets/shares/"
                    f"boards/{board}/securities/{code_up}.json"
                )
                try:
                    async with httpx.AsyncClient(timeout=5.0) as client:
                        resp = await client.get(
                            url,
                            params={
                                "iss.meta": "off",
                                "iss.only": "securities",
                                "securities.columns": "SECID,SHORTNAME,SECNAME,LOTSIZE",
                            },
                        )
                        resp.raise_for_status()
                        payload = resp.json()
                    sec = payload.get("securities", {})
                    cols = sec.get("columns", [])
                    rows = sec.get("data", [])
                    if "SECID" in cols and "LOTSIZE" in cols and rows:
                        i_lot = cols.index("LOTSIZE")
                        i_sn = cols.index("SHORTNAME") if "SHORTNAME" in cols else -1
                        lot_raw = rows[0][i_lot]
                        if lot_raw is not None and int(lot_raw) > 0:
                            lot_val = int(lot_raw)
                            sn = str(rows[0][i_sn] or "").strip() if i_sn >= 0 else code_up
                            self._register(
                                InstrumentMeta(
                                    symbol=code_up,
                                    secid=code_up,
                                    alor_code=code_up,
                                    board=board,
                                    market_type="stock",
                                    name=sn or code_up,
                                    lot_size=lot_val,
                                    value_multiplier=float(lot_val),
                                )
                            )
                except Exception as exc:
                    logger.debug("MOEX ISS symbol lot lookup failed (%s): %s", full_key, exc)
        return self.get_lot_size(symbol)

    def search(
        self,
        query: str = "",
        market: Literal["all", "stock", "futures"] = "all",
        limit: int = 40,
    ) -> list[dict[str, Any]]:
        q = query.strip().upper()
        candidates: list[tuple[tuple[int, int, float, str], InstrumentMeta]] = []
        for meta in self._canonical.values():
            if market != "all" and meta.market_type != market:
                continue
            # Hide multi-leg calendar spreads like SI-12.26-3.27 unless explicitly searched
            if meta.market_type == "futures" and meta.symbol.count("-") > 1:
                if q.count("-") < 2 and q != meta.secid.upper():
                    continue

            sym_up = meta.symbol.upper()
            secid_up = meta.secid.upper()
            name_up = meta.name.upper()
            prio = POPULAR_PRIORITY.get(sym_up, 0)

            if not q:
                rank = 0 if prio > 0 else 1
                candidates.append(((rank, -prio, -meta.open_interest, sym_up), meta))
                continue

            if sym_up == q or secid_up == q:
                tier = 0
            elif sym_up.startswith(q):
                tier = 1
            elif secid_up.startswith(q):
                tier = 2
            elif f" {q}" in f" {name_up}":
                tier = 3
            elif q in sym_up or q in secid_up or q in name_up:
                tier = 4
            else:
                continue

            candidates.append(((tier, -prio, -meta.open_interest, sym_up), meta))

        candidates.sort(key=lambda item: item[0])
        return [
            {
                "symbol": m.symbol,
                "secid": m.secid,
                "board": m.board,
                "marketType": m.market_type,
                "name": m.name,
                "lotSize": m.lot_size,
            }
            for _, m in candidates[:limit]
        ]


LotSizeRegistry = InstrumentRegistry
