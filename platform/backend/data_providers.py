"""P3: Pluggable Market Data Provider abstraction & registry.

Allows QuantAI to run out-of-the-box on C-tier public interfaces (TDX + Tencent +
Eastmoney + CSI/SW) for personal/internal research while offering a clean, drop-in
adapter boundary for commercial B/S-tier providers (Tushare Pro, JoinQuant,
Exchange Level-1 direct feeds) without rewriting downstream quant/backtest engines.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import date, datetime, timezone
import json
import os
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

import pit_lake


class MarketDataProvider(ABC):
    provider_id: str = ""
    name: str = ""
    tier: str = "C"
    commercial_allowed: bool = False
    redistribution_allowed: bool = False
    description: str = ""
    required_env: tuple[str, ...] = ()
    capabilities: tuple[str, ...] = ()

    @abstractmethod
    def is_configured(self) -> tuple[bool, str]:
        """Return (ready, reason_message)."""

    def fetch_daily_bars(self, code: str, start_date: date, end_date: date) -> list[dict]:
        raise NotImplementedError(f"{self.provider_id} does not implement fetch_daily_bars")

    def fetch_realtime_quote(self, code: str) -> dict:
        raise NotImplementedError(f"{self.provider_id} does not implement fetch_realtime_quote")

    def describe(self, *, active_id: str) -> dict[str, Any]:
        ready, detail = self.is_configured()
        return dict(
            provider_id=self.provider_id,
            name=self.name,
            tier=self.tier,
            commercial_allowed=self.commercial_allowed,
            redistribution_allowed=self.redistribution_allowed,
            description=self.description,
            required_env=list(self.required_env),
            capabilities=list(self.capabilities),
            configured=ready,
            status_detail=detail,
            active=(self.provider_id == active_id),
        )


class PublicLakeProvider(MarketDataProvider):
    provider_id = "public_lake"
    name = "公开数据湖聚合（通达信日包 + 腾讯 + 东财 + 中证/申万）"
    tier = "C"
    commercial_allowed = False
    redistribution_allowed = False
    description = "默认开箱即用底座：全市场免费、免 Token，覆盖沪深京行情、实时快照、东财 PIT 季报、资金流与官方基准行业。仅限个人/内部研究。"
    required_env = ()
    capabilities = ("daily_bars", "realtime_quote", "fundamentals", "valuations", "money_flow", "benchmarks", "industries")

    def is_configured(self) -> tuple[bool, str]:
        return True, "已就绪（无需商业凭证）"

    def fetch_daily_bars(self, code: str, start_date: date, end_date: date) -> list[dict]:
        import astock_market
        return astock_market.tencent_daily(code, start_date, end_date, adjust="")

    def fetch_realtime_quote(self, code: str) -> dict:
        import astock_market
        return astock_market.tencent_realtime_quote(code)


class TushareProProvider(MarketDataProvider):
    provider_id = "tushare_pro"
    name = "Tushare Pro（商业授权 API）"
    tier = "B"
    commercial_allowed = True
    redistribution_allowed = False
    description = "支持 2005+ 全历史 A 股日线、复权因子、每日指标、财务三表及两融数据。配置 TUSHARE_TOKEN 环境变量后可一键切换。"
    required_env = ("TUSHARE_TOKEN",)
    capabilities = ("daily_bars", "fundamentals", "valuations", "money_flow", "benchmarks")

    def _token(self) -> str:
        return os.environ.get("TUSHARE_TOKEN", "").strip()

    def is_configured(self) -> tuple[bool, str]:
        if len(self._token()) >= 20:
            return True, "已检测到 TUSHARE_TOKEN"
        return False, "未配置环境变量 TUSHARE_TOKEN"

    def _post(self, api_name: str, params: dict[str, Any], fields: str = "") -> list[dict]:
        tok = self._token()
        if not tok:
            raise RuntimeError("TUSHARE_TOKEN_MISSING")
        body = json.dumps(dict(api_name=api_name, token=tok, params=params, fields=fields)).encode("utf-8")
        req = Request(
            "https://api.tushare.pro",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(req, timeout=20) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        if payload.get("code") != 0:
            raise RuntimeError(f"TUSHARE_ERROR:{payload.get('msg')}")
        data = payload.get("data") or {}
        cols = data.get("fields") or []
        items = data.get("items") or []
        return [dict(zip(cols, row)) for row in items]

    def fetch_daily_bars(self, code: str, start_date: date, end_date: date) -> list[dict]:
        canon = pit_lake.canonical_instrument_id(code)
        parts = canon.split(":")
        ts_code = f"{parts[2]}.{parts[1]}" if len(parts) == 3 else code
        rows = self._post(
            "daily",
            dict(
                ts_code=ts_code,
                start_date=start_date.strftime("%Y%m%d"),
                end_date=end_date.strftime("%Y%m%d"),
            ),
            fields="trade_date,open,high,low,close,vol,amount",
        )
        out: list[dict] = []
        for r in rows:
            td = str(r.get("trade_date") or "")
            if len(td) != 8:
                continue
            out.append(dict(
                date=f"{td[:4]}-{td[4:6]}-{td[6:]}",
                open=float(r["open"]),
                high=float(r["high"]),
                low=float(r["low"]),
                close=float(r["close"]),
                volume_shares=int(round(float(r["vol"]) * 100)),
                amount_cny=round(float(r["amount"]) * 1000.0, 2),
            ))
        out.sort(key=lambda x: x["date"])
        return out


class JoinQuantProvider(MarketDataProvider):
    provider_id = "jqdata"
    name = "聚宽 JQData（机构/商业数据接口）"
    tier = "B"
    commercial_allowed = True
    redistribution_allowed = False
    description = "商业级全历史 A 股日线/分钟线、PIT 财务与因子库适配槽位。配置 JQDATA_USER 与 JQDATA_PASSWORD 后启用。"
    required_env = ("JQDATA_USER", "JQDATA_PASSWORD")
    capabilities = ("daily_bars", "minute_bars", "fundamentals", "valuations", "money_flow", "industries")

    def is_configured(self) -> tuple[bool, str]:
        u = os.environ.get("JQDATA_USER", "").strip()
        p = os.environ.get("JQDATA_PASSWORD", "").strip()
        if u and p:
            return True, "已检测到 JQDATA 账号凭证"
        return False, "未配置环境变量 JQDATA_USER / JQDATA_PASSWORD"


class ExchangeDirectProvider(MarketDataProvider):
    provider_id = "exchange_direct"
    name = "交易所 Level-1 授权直连网关（S 级商用）"
    tier = "S"
    commercial_allowed = True
    redistribution_allowed = False
    description = "面向正式商业化/机构部署的上交所/深交所/北交所授权行情与官方公告直连适配槽位。配置 EXCHANGE_FEED_ENDPOINT 与 EXCHANGE_FEED_KEY 后启用。"
    required_env = ("EXCHANGE_FEED_ENDPOINT", "EXCHANGE_FEED_KEY")
    capabilities = ("daily_bars", "realtime_quote", "minute_bars", "fundamentals", "benchmarks", "industries")

    def is_configured(self) -> tuple[bool, str]:
        ep = os.environ.get("EXCHANGE_FEED_ENDPOINT", "").strip()
        key = os.environ.get("EXCHANGE_FEED_KEY", "").strip()
        if ep and key:
            return True, f"已配置网关 {ep}"
        return False, "未配置环境变量 EXCHANGE_FEED_ENDPOINT / EXCHANGE_FEED_KEY"


_PROVIDERS: dict[str, MarketDataProvider] = {
    p.provider_id: p
    for p in (
        PublicLakeProvider(),
        TushareProProvider(),
        JoinQuantProvider(),
        ExchangeDirectProvider(),
    )
}
DEFAULT_PROVIDER_ID = "public_lake"


def _config_path() -> Path:
    return pit_lake.lake_root() / "_provider_config.json"


def _read_config() -> dict[str, Any]:
    path = _config_path()
    if not path.exists():
        return dict(active_provider=DEFAULT_PROVIDER_ID, updated_at=None, updated_by=None)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("active_provider") in _PROVIDERS:
            return data
    except (ValueError, OSError):
        pass
    return dict(active_provider=DEFAULT_PROVIDER_ID, updated_at=None, updated_by=None)


def get_active_provider_id() -> str:
    cfg = _read_config()
    pid = str(cfg.get("active_provider") or DEFAULT_PROVIDER_ID)
    prov = _PROVIDERS.get(pid)
    if prov is None or not prov.is_configured()[0]:
        return DEFAULT_PROVIDER_ID
    return pid


def get_active_provider() -> MarketDataProvider:
    return _PROVIDERS[get_active_provider_id()]


def list_providers() -> dict[str, Any]:
    cfg = _read_config()
    active_id = get_active_provider_id()
    return dict(
        active_provider=active_id,
        updated_at=cfg.get("updated_at"),
        updated_by=cfg.get("updated_by"),
        items=[p.describe(active_id=active_id) for p in _PROVIDERS.values()],
    )


def set_active_provider(provider_id: str, *, updated_by: str | None = None) -> dict[str, Any]:
    pid = str(provider_id or "").strip()
    prov = _PROVIDERS.get(pid)
    if prov is None:
        raise ValueError("PROVIDER_UNKNOWN")
    ready, detail = prov.is_configured()
    if not ready:
        raise RuntimeError(f"PROVIDER_NOT_CONFIGURED:{detail}")
    cfg = dict(
        active_provider=pid,
        updated_at=datetime.now(timezone.utc).isoformat(),
        updated_by=updated_by,
    )
    pit_lake._atomic_write_bytes(
        _config_path(),
        json.dumps(cfg, ensure_ascii=False, indent=2).encode("utf-8"),
    )
    return list_providers()
