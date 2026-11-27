from __future__ import annotations

import asyncio
import logging

import httpx

logger = logging.getLogger(__name__)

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


def _split_symbol(raw: str, default_board: str) -> tuple[str, str]:
    s = raw.strip().upper()
    if "." in s:
        board, code = s.split(".", 1)
        return code, board
    if ":" in s:
        _, code = s.split(":", 1)
        return code, default_board
    return s, default_board


class LotSizeRegistry:
    """Thread/async-safe registry of MOEX lot sizes with ISS fetch and offline fallback."""

    def __init__(self, enable_network: bool = True, default_board: str = "TQBR") -> None:
        self._enable_network = enable_network
        self._default_board = default_board.strip().upper() or "TQBR"
        self._lots: dict[str, int] = dict(DEFAULT_MOEX_LOT_SIZES)
        self._board_loaded: set[str] = set()
        self._checked_symbols: set[str] = set()
        self._lock = asyncio.Lock()

    def get_lot_size(self, symbol: str) -> int:
        code, board = _split_symbol(symbol, self._default_board)
        return self._lots.get(f"{board}.{code}") or self._lots.get(code) or 1

    async def refresh_board(self, board: str = "TQBR") -> None:
        if not self._enable_network:
            return
        clean_board = board.strip().upper() or self._default_board
        async with self._lock:
            if clean_board in self._board_loaded:
                return
            url = (
                f"https://iss.moex.com/iss/engines/stock/markets/shares/"
                f"boards/{clean_board}/securities.json"
            )
            try:
                async with httpx.AsyncClient(timeout=6.0) as client:
                    resp = await client.get(
                        url,
                        params={
                            "iss.meta": "off",
                            "iss.only": "securities",
                            "securities.columns": "SECID,LOTSIZE",
                        },
                    )
                    resp.raise_for_status()
                    payload = resp.json()
                sec = payload.get("securities", {})
                cols = sec.get("columns", [])
                rows = sec.get("data", [])
                if "SECID" in cols and "LOTSIZE" in cols:
                    i_id = cols.index("SECID")
                    i_lot = cols.index("LOTSIZE")
                    for row in rows:
                        secid = str(row[i_id] or "").strip().upper()
                        lot_raw = row[i_lot]
                        if secid and lot_raw is not None:
                            lot_val = int(lot_raw)
                            if lot_val > 0:
                                self._lots[secid] = lot_val
                                self._lots[f"{clean_board}.{secid}"] = lot_val
                self._board_loaded.add(clean_board)
            except Exception as exc:
                logger.debug("MOEX ISS lot sizes refresh skipped (%s): %s", clean_board, exc)

    async def ensure_symbol(self, symbol: str) -> int:
        if not self._enable_network:
            return self.get_lot_size(symbol)
        code, board = _split_symbol(symbol, self._default_board)
        if board not in self._board_loaded:
            await self.refresh_board(board)
        full_key = f"{board}.{code}"
        if full_key not in self._lots and code not in self._lots and full_key not in self._checked_symbols:
            self._checked_symbols.add(full_key)
            url = (
                f"https://iss.moex.com/iss/engines/stock/markets/shares/"
                f"boards/{board}/securities/{code}.json"
            )
            try:
                async with httpx.AsyncClient(timeout=5.0) as client:
                    resp = await client.get(
                        url,
                        params={
                            "iss.meta": "off",
                            "iss.only": "securities",
                            "securities.columns": "SECID,LOTSIZE",
                        },
                    )
                    resp.raise_for_status()
                    payload = resp.json()
                sec = payload.get("securities", {})
                cols = sec.get("columns", [])
                rows = sec.get("data", [])
                if "SECID" in cols and "LOTSIZE" in cols and rows:
                    i_lot = cols.index("LOTSIZE")
                    lot_raw = rows[0][i_lot]
                    if lot_raw is not None and int(lot_raw) > 0:
                        lot_val = int(lot_raw)
                        self._lots[code] = lot_val
                        self._lots[full_key] = lot_val
            except Exception as exc:
                logger.debug("MOEX ISS symbol lot lookup failed (%s): %s", full_key, exc)
        return self.get_lot_size(symbol)
