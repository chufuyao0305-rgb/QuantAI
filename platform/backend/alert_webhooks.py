"""External alert webhook channels (WeCom, Feishu, Generic JSON) with strict SSRF protection."""
from datetime import datetime, timezone
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import socket
from typing import Literal
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request as UrlRequest, urlopen

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import text

UTC = timezone.utc
LOG = logging.getLogger(__name__)
TIMEOUT_SECONDS = 5.0
MAX_WEBHOOKS_PER_WORKSPACE = 10


class CreateWebhook(BaseModel, extra="forbid"):
    name: str = Field(min_length=1, max_length=80)
    channel: Literal["wecom", "feishu", "generic"]
    url: str = Field(min_length=10, max_length=500)
    secret: str | None = Field(default=None, max_length=200)
    enabled: bool = Field(default=True, strict=True)

    @field_validator("name")
    @classmethod
    def clean_name(cls, v: str) -> str:
        s = v.strip()
        if not s or any(ord(c) < 32 for c in s):
            raise ValueError("invalid name")
        return s

    @field_validator("url")
    @classmethod
    def clean_url(cls, v: str) -> str:
        return v.strip()


class ToggleWebhook(BaseModel, extra="forbid"):
    enabled: bool = Field(strict=True)


def _allow_local() -> bool:
    return os.environ.get("QUANTAI_ALLOW_LOCAL_WEBHOOKS") == "1"


def _is_forbidden_ip(ip_str: str) -> bool:
    ip = ipaddress.ip_address(ip_str)
    return bool(
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def validate_webhook_url(url: str, *, allow_local: bool | None = None) -> str:
    """Validate webhook URL scheme and block private/loopback SSRF targets."""
    local_ok = _allow_local() if allow_local is None else allow_local
    parsed = urlparse(url)
    allowed_schemes = ("https", "http") if local_ok else ("https",)
    if parsed.scheme not in allowed_schemes or not parsed.hostname:
        raise ValueError("WEBHOOK_URL_INVALID")
    if parsed.username or parsed.password:
        raise ValueError("WEBHOOK_URL_INVALID")
    host = parsed.hostname.lower()
    if not local_ok:
        if host in ("localhost", "localhost.localdomain") or host.endswith(".local") or host.endswith(".internal"):
            raise ValueError("WEBHOOK_SSRF_BLOCKED")
        try:
            if _is_forbidden_ip(host):
                raise ValueError("WEBHOOK_SSRF_BLOCKED")
        except ValueError as err:
            if str(err) == "WEBHOOK_SSRF_BLOCKED":
                raise
            # Hostname (not IP literal): resolve DNS and verify every returned IP is public.
            try:
                infos = socket.getaddrinfo(host, parsed.port or 443, type=socket.SOCK_STREAM)
            except OSError:
                infos = []
            for info in infos:
                addr = info[4][0]
                if _is_forbidden_ip(addr):
                    raise ValueError("WEBHOOK_SSRF_BLOCKED")
    return url


def mask_url(url: str) -> str:
    """Mask query string and secret token suffix while keeping host visible."""
    parsed = urlparse(url)
    parts = [p for p in parsed.path.split("/") if p]
    if parts:
        last = parts[-1]
        masked_last = (last[:4] + "****") if len(last) > 4 else "****"
        path = "/" + "/".join(parts[:-1] + [masked_last])
    else:
        path = "/"
    suffix = "?***" if parsed.query else ""
    return f"{parsed.scheme}://{parsed.netloc}{path}{suffix}"


def _serialize(row) -> dict:
    return dict(
        id=str(row.id),
        name=row.name,
        channel=row.channel,
        url_masked=mask_url(row.url),
        has_secret=bool(row.secret),
        enabled=bool(row.enabled),
        last_status=row.last_status,
        last_error=row.last_error,
        last_sent_at=row.last_sent_at.isoformat() if row.last_sent_at else None,
        created_at=row.created_at.isoformat(),
    )


def list_webhooks(db, space) -> list[dict]:
    rows = db.execute(
        text("SELECT * FROM alert_webhooks WHERE workspace_id=:s ORDER BY created_at DESC, id"),
        dict(s=space),
    ).all()
    return [_serialize(r) for r in rows]


def create_webhook(db, space, user, body: CreateWebhook) -> dict:
    validate_webhook_url(body.url)
    count = db.scalar(text("SELECT count(*) FROM alert_webhooks WHERE workspace_id=:s"), dict(s=space))
    if count >= MAX_WEBHOOKS_PER_WORKSPACE:
        raise ValueError("WEBHOOK_LIMIT_EXCEEDED")
    row = db.execute(
        text("""
            INSERT INTO alert_webhooks (workspace_id, created_by, name, channel, url, secret, enabled)
            VALUES (:s, :u, :name, :channel, :url, :secret, :enabled)
            RETURNING *
        """),
        dict(
            s=space,
            u=user,
            name=body.name,
            channel=body.channel,
            url=body.url,
            secret=(body.secret.strip() if body.secret and body.secret.strip() else None),
            enabled=body.enabled,
        ),
    ).one()
    return _serialize(row)


def toggle_webhook(db, space, webhook_id, body: ToggleWebhook) -> dict:
    row = db.execute(
        text("""
            UPDATE alert_webhooks SET enabled=:e
            WHERE id=:id AND workspace_id=:s
            RETURNING *
        """),
        dict(e=body.enabled, id=webhook_id, s=space),
    ).first()
    if row is None:
        raise ValueError("WEBHOOK_MISSING")
    return _serialize(row)


def delete_webhook(db, space, webhook_id) -> None:
    deleted = db.scalar(
        text("DELETE FROM alert_webhooks WHERE id=:id AND workspace_id=:s RETURNING id"),
        dict(id=webhook_id, s=space),
    )
    if deleted is None:
        raise ValueError("WEBHOOK_MISSING")


_METRIC_LABELS_ZH = {
    "price_close": "收盘价",
    "position_weight": "持仓占比",
    "cash_available": "可用现金",
    "account_drawdown": "账户最大回撤",
    "daily_loss": "账户单日亏损",
    "news_label": "资讯情绪计数",
}
_RATIO_METRICS = frozenset({"position_weight", "account_drawdown", "daily_loss"})


def _fmt_metric_val(metric: str, val) -> str:
    if metric in _RATIO_METRICS:
        try:
            return f"{float(val) * 100:.2f}%"
        except (TypeError, ValueError):
            return str(val)
    return str(val)


def format_payload(channel: str, event: dict) -> dict:
    """Format an alert event for WeCom, Feishu, or Generic JSON webhook."""
    rule_name = event.get("rule_name", "Alert")
    inst_raw = event.get("instrument")
    inst = _short_code(inst_raw) if inst_raw else "模拟盘账户"
    metric = str(event.get("metric", ""))
    metric_zh = _METRIC_LABELS_ZH.get(metric, metric)
    val_str = _fmt_metric_val(metric, event.get("value", ""))
    thresh_str = _fmt_metric_val(metric, event.get("threshold", ""))
    comp = "≥" if event.get("comparator") == "gte" else "≤"
    observed = str(event.get("observed_at", ""))[:19].replace("T", " ")
    mode = "合成演示" if event.get("synthetic") else "真实 A 股"
    if channel == "wecom":
        content = "\n\n".join([
            f"### QuantAI 风控预警 · {rule_name}",
            "\n".join([
                f"> **监控对象**：{inst}（{mode}）",
                f"> **触发指标**：<font color=\"warning\">{metric_zh} {val_str}</font>（阈值 {comp} {thresh_str}）",
                f"> **观测时点**：{observed}",
            ]),
            "<font color=\"comment\">注：来源于模拟盘规则预警引擎自动评估。</font>",
        ])
        return {"msgtype": "markdown", "markdown": {"content": content}}
    title = f"[QuantAI 预警] {rule_name}"
    lines = [
        title,
        f"监控对象: {inst} ({mode})",
        f"触发指标: {metric_zh} = {val_str} (阈值 {comp} {thresh_str})",
        f"观测时点: {observed}",
    ]
    if channel == "feishu":
        return {"msgtype": "text", "content": {"text": "\n".join(lines)}}
    return {"event": "quantai.alert.triggered", **event}


def _post_json(url: str, payload: dict, secret: str | None = None, *, opener=None) -> tuple[bool, str]:
    validate_webhook_url(url)
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    headers = {"Content-Type": "application/json; charset=utf-8", "User-Agent": "QuantAI-AlertWebhook/1.0"}
    if secret:
        sig = hmac.new(secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()
        headers["X-QuantAI-Signature"] = f"sha256={sig}"
    req = UrlRequest(url, data=raw, headers=headers, method="POST")
    http_open = opener or urlopen
    try:
        with http_open(req, timeout=TIMEOUT_SECONDS) as resp:
            status = getattr(resp, "status", 200)
            return (200 <= status < 300), f"HTTP {status}"
    except HTTPError as err:
        return False, f"HTTP {err.code}"
    except (URLError, TimeoutError, OSError) as err:
        return False, str(err)[:180]


def send_test(db, space, webhook_id, *, opener=None) -> dict:
    row = db.execute(
        text("SELECT * FROM alert_webhooks WHERE id=:id AND workspace_id=:s"),
        dict(id=webhook_id, s=space),
    ).first()
    if row is None:
        raise ValueError("WEBHOOK_MISSING")
    sample = dict(
        alert_id="test-notification",
        rule_name=f"测试推送 ({row.name})",
        metric="price_close",
        instrument="CN:SZ:000001",
        value="12.34",
        comparator="gte",
        threshold="10.00",
        observed_at=datetime.now(UTC).isoformat(),
        synthetic=False,
    )
    ok, detail = _post_json(row.url, format_payload(row.channel, sample), row.secret, opener=opener)
    updated = db.execute(
        text("""
            UPDATE alert_webhooks
            SET last_status=:st, last_error=:err, last_sent_at=now()
            WHERE id=:id
            RETURNING *
        """),
        dict(st="ok" if ok else "failed", err=None if ok else detail, id=row.id),
    ).one()
    return dict(ok=ok, detail=detail, webhook=_serialize(updated))


def dispatch_for_alert(db, space, alert: dict, *, opener=None) -> list[dict]:
    """Best-effort fan-out to enabled workspace webhooks; never raises into in-app delivery."""
    rows = db.execute(
        text("SELECT * FROM alert_webhooks WHERE workspace_id=:s AND enabled=true ORDER BY created_at"),
        dict(s=space),
    ).all()
    if not rows:
        return []
    p = alert["payload"]
    v = p["rule_version"]
    o = p["observation"]
    event = dict(
        alert_id=alert["id"],
        rule_name=v["name"],
        rule_version_id=v["id"],
        metric=o["kind"],
        instrument=o["instrument"],
        value=o["value"],
        comparator=o["comparator"],
        threshold=o["threshold"],
        observed_at=p["observed_at"],
        synthetic=bool(p.get("synthetic", True)),
    )
    outcomes = []
    for row in rows:
        try:
            ok, detail = _post_json(row.url, format_payload(row.channel, event), row.secret, opener=opener)
        except Exception as exc:  # noqa: BLE001
            ok, detail = False, str(exc)[:180]
            LOG.warning("Webhook %s dispatch failed: %s", row.id, detail)
        db.execute(
            text("""
                UPDATE alert_webhooks
                SET last_status=:st, last_error=:err, last_sent_at=now()
                WHERE id=:id
            """),
            dict(st="ok" if ok else "failed", err=None if ok else detail, id=row.id),
        )
        outcomes.append(dict(webhook_id=str(row.id), channel=row.channel, ok=ok, detail=detail))
    return outcomes


def _short_code(instrument_id: str | None) -> str:
    raw = str(instrument_id or "").strip()
    if raw.startswith(("CN:SH:", "CN:SZ:", "CN:BJ:")):
        return raw.split(":", 2)[2]
    if "." in raw:
        head, tail = raw.rsplit(".", 1)
        if len(head) == 6 and head.isdigit() and tail.upper() in ("SH", "SZ", "BJ"):
            return head
    return raw


def _clean_industry(value: str | None) -> str:
    ind = str(value or "").strip()
    if not ind or ind.upper() in ("UNKNOWN", "N/A", "NONE", "NULL", "未知", "-"):
        return ""
    return ind


def format_digest_payload(channel: str, digest: dict) -> dict:
    """Format a daily post-close strategy signal digest for WeCom, Feishu, or Generic JSON."""
    strategy_name = digest.get("strategy_name", "Strategy")
    as_of = digest.get("as_of", "")
    universe_size = digest.get("universe_size", 0)
    signals = digest.get("signals") or []
    added = digest.get("added") or []
    dropped = digest.get("dropped") or []
    deps = digest.get("deployments_triggered") or []
    name_by_id: dict[str, str] = {}
    for inst_id, nm in (digest.get("dropped_names") or {}).items():
        clean_nm = str(nm or "").strip()
        if inst_id and clean_nm:
            name_by_id[str(inst_id)] = clean_nm
    for o in ((digest.get("rebalance_plan") or {}).get("orders") or []):
        inst_id = o.get("instrument_id")
        clean_nm = str(o.get("name") or "").strip()
        if inst_id and clean_nm and str(inst_id) not in name_by_id:
            name_by_id[str(inst_id)] = clean_nm
    for s in signals:
        inst_id = s.get("instrument_id")
        clean_nm = str(s.get("name") or "").strip()
        if inst_id and clean_nm:
            name_by_id[str(inst_id)] = clean_nm

    def _fmt_item(inst_id: str) -> str:
        code = _short_code(inst_id)
        nm = name_by_id.get(str(inst_id), "")
        return f"{code} {nm}".strip()

    if channel == "wecom":
        parts = [
            f"### QuantAI 盘后策略信号 · {as_of}",
            f"**策略**：{strategy_name}",
            f"<font color=\"comment\">样本池 {universe_size} 只 · 入选 {len(signals)} 只</font>",
        ]
        regime = digest.get("market_regime") or (digest.get("rebalance_plan") or {}).get("market_regime")
        if regime and isinstance(regime, dict):
            rb_b = regime.get("breadth") or {}
            r_key = str(regime.get("regime") or "neutral")
            r_color = "info" if r_key == "bull" else ("warning" if r_key in ("cautious", "bear") else "comment")
            top_secs = "、".join(
                f"{s.get('industry')}({float(s.get('avg_return_1_pct') or 0):+.1f}%)"
                for s in (regime.get("top_sectors") or [])[:3]
            )
            bot_secs = "、".join(
                f"{s.get('industry')}({float(s.get('avg_return_1_pct') or 0):+.1f}%)"
                for s in (regime.get("bottom_sectors") or [])[:2]
            )
            timing = regime.get("timing") if isinstance(regime.get("timing"), dict) else None
            reg_lines = [
                f"**大盘风向标**：<font color=\"{r_color}\">{regime.get('label', '')}（{float(regime.get('score') or 0):.0f}/100）</font> · 景气度仅作行情描述",
                f"> 涨 {rb_b.get('advancers', 0)} / 跌 {rb_b.get('decliners', 0)}（涨比 {float(rb_b.get('adv_ratio_pct') or 0):.1f}%）· 成交 ¥{float(rb_b.get('turnover_yi') or 0):,.0f}亿",
            ]
            if timing and timing.get("target_position_pct") is not None:
                t_pos = float(timing["target_position_pct"])
                t_color = "info" if t_pos >= 70 else ("warning" if t_pos <= 35 else "comment")
                reg_lines.append(
                    f"> **慢变量择时（周频）**：执行总仓位 <font color=\"{t_color}\">**{t_pos:.0f}%**</font> · {timing.get('rationale') or ''}"
                )
            if top_secs:
                reg_lines.append(f"> 领涨：{top_secs}" + (f"　|　领跌：{bot_secs}" if bot_secs else ""))
            parts.append("\n".join(reg_lines))
        if signals:
            rows = []
            for idx, s in enumerate(signals[:10], 1):
                code = _short_code(s.get("instrument_id"))
                name = str(s.get("name") or "").strip()
                ind = _clean_industry(s.get("industry"))
                ind_tag = f" `{ind}`" if ind else ""
                metrics = []
                if s.get("close") is not None:
                    metrics.append(f"收 ¥{float(s['close']):.2f}")
                if s.get("pe_ttm") is not None:
                    metrics.append(f"PE {float(s['pe_ttm']):.1f}")
                if s.get("roe") is not None:
                    metrics.append(f"ROE {float(s['roe']) * 100:.1f}%")
                score = s.get("score")
                roe_val = s.get("roe")
                if score is not None and (roe_val is None or abs(float(score) - float(roe_val)) > 1e-3):
                    metrics.append(f"评分 {float(score):.2f}")
                rf = s.get("risk_flags") or {}
                rf_tags = rf.get("tags") or []
                rf_str = f" <font color=\"warning\">⚠{'/'.join(rf_tags[:2])}</font>" if rf_tags else ""
                rows.append(f"> {idx}. **{code} {name}**{ind_tag}　{' · '.join(metrics)}{rf_str}")
            parts.append("\n".join(rows))
        else:
            parts.append("> 当日无满足入场条件的候选标的。")

        changes = []
        if added:
            changes.append(f"<font color=\"info\">+ 新入选</font>：{'、'.join(_fmt_item(x) for x in added)}")
        if dropped:
            changes.append(f"<font color=\"warning\">- 移出</font>：{'、'.join(_fmt_item(x) for x in dropped)}")
        if changes:
            parts.append("\n".join(changes))

        tail_parts = []
        if deps:
            dep_summary = "、".join(f"{d.get('name')}({d.get('status')}/{d.get('orders', 0)}单)" for d in deps[:5])
            tail_parts.append(f"**自动模拟盘**：{dep_summary}")
        tail_parts.append("<font color=\"comment\">注：仅作量化引擎自动化研究信号参考，不构成投资建议。</font>")

        rb = digest.get("rebalance_plan") or {}
        rb_orders = rb.get("orders") or []
        if rb_orders:
            eq_wan = float(rb.get("reference_equity") or 0.0) / 10000.0
            ref_label = rb.get("account_name") or f"参考资金 ¥{eq_wan:.1f}万"
            rb_head = (
                f"**调仓执行清单**（{ref_label} · 单票目标 {float(rb.get('target_weight_pct') or 0):.1f}% · "
                f"预估换手 {float(rb.get('turnover_pct') or 0):.1f}% · 预估费用 ¥{float(rb.get('est_total_cost') or 0):.0f}）"
            )
            rb_lines = [rb_head]
            # WeCom markdown limit is 4096 UTF-8 bytes; render every order unless approaching the protocol ceiling.
            base_bytes = len("\n\n".join(parts + [rb_head] + tail_parts).encode("utf-8"))
            budget = 3980 - base_bytes
            used = 0
            shown = 0
            for idx, o in enumerate(rb_orders):
                code = _short_code(o.get("instrument_id"))
                nm = str(o.get("name") or "").strip()
                qty = abs(int(o.get("delta_qty") or 0))
                amt_wan = float(o.get("notional") or 0.0) / 10000.0
                rf = o.get("risk_flags") or {}
                rf_tags = rf.get("tags") or []
                rf_tag = f" <font color=\"warning\">⚠{'/'.join(rf_tags[:2])}</font>" if rf_tags else ""
                if o.get("side") == "SELL":
                    line = f"> <font color=\"warning\">卖</font> **{code} {nm}**　{qty:,}股（≈¥{amt_wan:.2f}万）{rf_tag}"
                else:
                    line = f"> <font color=\"info\">买</font> **{code} {nm}**　{qty:,}股（≈¥{amt_wan:.2f}万）{rf_tag}"
                line_bytes = len(("\n" + line).encode("utf-8"))
                remaining_after = len(rb_orders) - idx - 1
                reserve = 72 if remaining_after > 0 else 0
                if used + line_bytes + reserve > budget:
                    break
                rb_lines.append(line)
                used += line_bytes
                shown += 1
            if shown < len(rb_orders):
                rb_lines.append(f"> <font color=\"comment\">… 另有 {len(rb_orders) - shown} 笔调仓明细见平台</font>")
            parts.append("\n".join(rb_lines))

        ai_brief = digest.get("ai_brief") or (digest.get("rebalance_plan") or {}).get("ai_brief")
        if isinstance(ai_brief, dict) and ai_brief.get("summary"):
            ai_tag = "DeepSeek AI" if ai_brief.get("mode") == "deepseek_live" else "规则摘要"
            ai_block = [f"**AI 盘后简评（{ai_tag}）**：{ai_brief['summary']}"]
            if ai_brief.get("action_note"):
                ai_block.append(f"> 执行：{ai_brief['action_note']}")
            if ai_brief.get("risk_note"):
                ai_block.append(f"> 风控：{ai_brief['risk_note']}")
            candidate = "\n\n".join([*parts, "\n".join(ai_block), *tail_parts])
            if len(candidate.encode("utf-8")) <= 3980:
                parts.append("\n".join(ai_block))
            else:
                compact_ai = f"**AI 盘后简评（{ai_tag}）**：{ai_brief['summary']}"
                if len("\n\n".join([*parts, compact_ai, *tail_parts]).encode("utf-8")) <= 3980:
                    parts.append(compact_ai)

        parts.extend(tail_parts)
        return {"msgtype": "markdown", "markdown": {"content": "\n\n".join(parts)}}

    title = f"[QuantAI 盘后策略信号] {strategy_name} ({as_of})"
    lines = [
        title,
        f"基准收盘日: {as_of} | 样本池: {universe_size} 只 | 入选: {len(signals)} 只",
    ]
    for idx, s in enumerate(signals[:10], 1):
        code = _short_code(s.get("instrument_id"))
        name = str(s.get("name") or "").strip()
        ind = _clean_industry(s.get("industry"))
        ind_tag = f" [{ind}]" if ind else ""
        metrics = []
        if s.get("close") is not None:
            metrics.append(f"收 ¥{float(s['close']):.2f}")
        if s.get("pe_ttm") is not None:
            metrics.append(f"PE {float(s['pe_ttm']):.1f}")
        if s.get("roe") is not None:
            metrics.append(f"ROE {float(s['roe']) * 100:.1f}%")
        lines.append(f"{idx}. {code} {name}{ind_tag} | {' | '.join(metrics)}")
    if not signals:
        lines.append("当日无满足入场条件的候选标的。")
    if added:
        lines.append(f"新入选: {', '.join(_fmt_item(x) for x in added)}")
    if dropped:
        lines.append(f"移出: {', '.join(_fmt_item(x) for x in dropped)}")
    rb = digest.get("rebalance_plan") or {}
    rb_orders = rb.get("orders") or []
    if rb_orders:
        lines.append(
            f"调仓清单(换手 {float(rb.get('turnover_pct') or 0):.1f}% | 预估费 ¥{float(rb.get('est_total_cost') or 0):.0f}): "
            + "; ".join(
                f"{'卖' if o.get('side') == 'SELL' else '买'}{_short_code(o.get('instrument_id'))} {abs(int(o.get('delta_qty') or 0))}股"
                for o in rb_orders
            )
        )
    if deps:
        dep_summary = ", ".join(f"{d.get('name')}:{d.get('status')}({d.get('orders', 0)}单)" for d in deps[:5])
        lines.append(f"自动模拟盘: {dep_summary}")
    ai_brief = digest.get("ai_brief") or (digest.get("rebalance_plan") or {}).get("ai_brief")
    if isinstance(ai_brief, dict) and ai_brief.get("summary"):
        lines.append(f"AI简评: {ai_brief['summary']}")
        if ai_brief.get("action_note"):
            lines.append(f"  执行: {ai_brief['action_note']}")
    lines.append("注: 仅作量化引擎自动化研究信号参考，不构成投资建议。")
    if channel == "feishu":
        return {"msgtype": "text", "content": {"text": "\n".join(lines)}}
    return {"event": "quantai.daily_signal.digest", **digest}


def dispatch_digest(db, space, digest: dict, *, opener=None) -> list[dict]:
    """Best-effort fan-out of a post-close daily strategy signal digest to enabled webhooks."""
    rows = db.execute(
        text("SELECT * FROM alert_webhooks WHERE workspace_id=:s AND enabled=true ORDER BY created_at"),
        dict(s=space),
    ).all()
    if not rows:
        return []
    outcomes = []
    for row in rows:
        try:
            ok, detail = _post_json(
                row.url, format_digest_payload(row.channel, digest), row.secret, opener=opener
            )
        except Exception as exc:  # noqa: BLE001
            ok, detail = False, str(exc)[:180]
            LOG.warning("Digest webhook %s failed: %s", row.id, detail)
        db.execute(
            text("""
                UPDATE alert_webhooks
                SET last_status=:st, last_error=:err, last_sent_at=now()
                WHERE id=:id
            """),
            dict(st="ok" if ok else "failed", err=None if ok else detail, id=row.id),
        )
        outcomes.append(dict(webhook_id=str(row.id), name=row.name, channel=row.channel, ok=ok, detail=detail))
    return outcomes


def format_schedule_alert_payload(channel: str, kind: str, outcome: str) -> dict:
    title = f"[QuantAI 调度健康告警] {kind} 执行异常"
    now_iso = datetime.now(UTC).isoformat()
    lines = [
        f"**{title}**" if channel == "wecom" else title,
        f"任务类型: {kind}",
        f"结果详情: {outcome}",
        f"时间(UTC): {now_iso}",
    ]
    if channel == "wecom":
        return {"msgtype": "markdown", "markdown": {"content": "\n> ".join(lines)}}
    if channel == "feishu":
        return {"msgtype": "text", "content": {"text": "\n".join(lines)}}
    return {"event": "quantai.schedule.failed", "kind": kind, "outcome": outcome, "observed_at": now_iso}


def dispatch_schedule_alert(db, space, kind: str, outcome: str, *, opener=None) -> list[dict]:
    """Notify enabled workspace webhooks when a production scheduled sync fails."""
    rows = db.execute(
        text("SELECT * FROM alert_webhooks WHERE workspace_id=:s AND enabled=true ORDER BY created_at"),
        dict(s=space),
    ).all()
    if not rows:
        return []
    outcomes = []
    for row in rows:
        try:
            ok, detail = _post_json(
                row.url, format_schedule_alert_payload(row.channel, kind, outcome), row.secret, opener=opener
            )
        except Exception as exc:  # noqa: BLE001
            ok, detail = False, str(exc)[:180]
            LOG.warning("Schedule alert webhook %s failed: %s", row.id, detail)
        db.execute(
            text("""
                UPDATE alert_webhooks
                SET last_status=:st, last_error=:err, last_sent_at=now()
                WHERE id=:id
            """),
            dict(st="ok" if ok else "failed", err=None if ok else detail, id=row.id),
        )
        outcomes.append(dict(webhook_id=str(row.id), channel=row.channel, ok=ok, detail=detail))
    return outcomes


def format_news_events_payload(channel: str, events: list[dict], source_label: str = "焦点股巨潮公告") -> dict:
    """Format high-impact focus-stock announcements for WeCom, Feishu, or Generic JSON."""
    items = events[:8]
    if channel == "wecom":
        parts = [
            f"### QuantAI {source_label} · 重大事件速递",
            f"<font color=\"comment\">新发现 {len(events)} 条高优先级公告（展示前 {len(items)} 条）</font>",
        ]
        rows = []
        for idx, ev in enumerate(items, 1):
            codes = "、".join(_short_code(c) for c in (ev.get("instruments") or [])[:3]) or "全市场"
            label = ev.get("event_label_zh") or ev.get("event_type") or "公告"
            color = "warning" if ev.get("event_type") == "risk_regulatory" else "info"
            title = str(ev.get("title") or "")[:64]
            url = ev.get("url") or ""
            link = f"[{title}]({url})" if url else title
            rows.append(f"> {idx}. <font color=\"{color}\">[{label}]</font> **{codes}** · {link}")
        parts.append("\n".join(rows))
        parts.append("<font color=\"comment\">注：来源于公开信息披露，仅作量化风控研究参考。</font>")
        return {"msgtype": "markdown", "markdown": {"content": "\n\n".join(parts)}}

    lines = [f"[QuantAI {source_label}] 新发现 {len(events)} 条高优先级公告"]
    for idx, ev in enumerate(items, 1):
        codes = ",".join(_short_code(c) for c in (ev.get("instruments") or [])[:3]) or "全市场"
        label = ev.get("event_label_zh") or ev.get("event_type") or "公告"
        lines.append(f"{idx}. [{label}] {codes} {str(ev.get('title') or '')[:64]} {ev.get('url') or ''}".strip())
    if channel == "feishu":
        return {"msgtype": "text", "content": {"text": "\n".join(lines)}}
    return {"event": "quantai.news.high_impact", "source": source_label, "items": items}


def dispatch_news_events(db, space, events: list[dict], *, source_label: str = "焦点股巨潮公告", opener=None) -> list[dict]:
    """Best-effort push of newly ingested high-impact focus-stock announcements."""
    if not events:
        return []
    rows = db.execute(
        text("SELECT * FROM alert_webhooks WHERE workspace_id=:s AND enabled=true ORDER BY created_at"),
        dict(s=space),
    ).all()
    if not rows:
        return []
    outcomes = []
    for row in rows:
        try:
            ok, detail = _post_json(
                row.url,
                format_news_events_payload(row.channel, events, source_label=source_label),
                row.secret,
                opener=opener,
            )
        except Exception as exc:  # noqa: BLE001
            ok, detail = False, str(exc)[:180]
            LOG.warning("News event webhook %s failed: %s", row.id, detail)
        db.execute(
            text("""
                UPDATE alert_webhooks
                SET last_status=:st, last_error=:err, last_sent_at=now()
                WHERE id=:id
            """),
            dict(st="ok" if ok else "failed", err=None if ok else detail, id=row.id),
        )
        outcomes.append(dict(webhook_id=str(row.id), name=row.name, channel=row.channel, ok=ok, detail=detail))
    return outcomes


def format_intraday_payload(channel: str, alerts: list[dict], scanned_at: str = "") -> dict:
    """Format A-share intraday anomaly alerts (drop / surge / stop-loss / take-profit) for WeCom, Feishu, or Generic JSON."""
    items = alerts[:10]
    kind_labels = {"stop_loss": "触及止损", "take_profit": "触及止盈", "drop": "大幅下跌", "surge": "强势拉升"}
    if channel == "wecom":
        parts = [
            f"### QuantAI 盘中异动监控 · {scanned_at or '实时'}",
            f"<font color=\"comment\">本次新触发 {len(alerts)} 条焦点股异动（当日同类异动仅提醒一次）</font>",
        ]
        rows = []
        for idx, a in enumerate(items, 1):
            code = _short_code(a.get("instrument_id"))
            name = str(a.get("name") or "").strip()
            ind = _clean_industry(a.get("industry"))
            ind_tag = f" `{ind}`" if ind else ""
            ek = str(a.get("event_kind") or "drop")
            color = "warning" if ek in ("stop_loss", "drop") else "info"
            lbl = kind_labels.get(ek, ek)
            price = float(a.get("price") or 0.0)
            chg = float(a.get("change_pct") or 0.0)
            sign = "+" if chg > 0 else ""
            if ek == "stop_loss":
                extra = f" · 止损 ¥{float(a['threshold']):.2f}"
            elif ek == "take_profit":
                extra = f" · 止盈 ¥{float(a['threshold']):.2f}"
            else:
                extra = ""
            amt = a.get("amount_wan")
            amt_str = f" · 成交 ¥{float(amt) / 10000:.2f}亿" if amt and float(amt) >= 1000 else ""
            rows.append(
                f"> {idx}. <font color=\"{color}\">[{lbl}]</font> **{code} {name}**{ind_tag}　现价 ¥{price:.2f} ({sign}{chg:.2f}%){extra}{amt_str}"
            )
        parts.append("\n".join(rows))
        parts.append("<font color=\"comment\">注：来源于公开实时盘口快照，仅作量化风控盯盘参考，不构成投资建议。</font>")
        return {"msgtype": "markdown", "markdown": {"content": "\n\n".join(parts)}}

    lines = [f"[QuantAI 盘中异动] {scanned_at} 新触发 {len(alerts)} 条异动"]
    for idx, a in enumerate(items, 1):
        code = _short_code(a.get("instrument_id"))
        name = str(a.get("name") or "").strip()
        lbl = kind_labels.get(str(a.get("event_kind") or ""), "")
        chg = float(a.get("change_pct") or 0.0)
        lines.append(f"{idx}. [{lbl}] {code} {name} ¥{float(a.get('price') or 0):.2f} ({chg:+.2f}%)")
    if channel == "feishu":
        return {"msgtype": "text", "content": {"text": "\n".join(lines)}}
    return {"event": "quantai.intraday.anomaly", "scanned_at": scanned_at, "items": items}


def dispatch_intraday_alerts(db, space, alerts: list[dict], *, scanned_at: str = "", opener=None) -> list[dict]:
    """Best-effort push of deduplicated intraday anomaly alerts to enabled workspace webhooks."""
    if not alerts:
        return []
    rows = db.execute(
        text("SELECT * FROM alert_webhooks WHERE workspace_id=:s AND enabled=true ORDER BY created_at"),
        dict(s=space),
    ).all()
    if not rows:
        return []
    outcomes = []
    for row in rows:
        try:
            ok, detail = _post_json(
                row.url,
                format_intraday_payload(row.channel, alerts, scanned_at=scanned_at),
                row.secret,
                opener=opener,
            )
        except Exception as exc:  # noqa: BLE001
            ok, detail = False, str(exc)[:180]
            LOG.warning("Intraday webhook %s failed: %s", row.id, detail)
        db.execute(
            text("""
                UPDATE alert_webhooks
                SET last_status=:st, last_error=:err, last_sent_at=now()
                WHERE id=:id
            """),
            dict(st="ok" if ok else "failed", err=None if ok else detail, id=row.id),
        )
        outcomes.append(dict(webhook_id=str(row.id), name=row.name, channel=row.channel, ok=ok, detail=detail))
    return outcomes


def format_weekly_review_payload(channel: str, report: dict) -> dict:
    """Format weekly paper-trading performance & attribution review card."""
    gen_at = str(report.get("generated_at") or "")
    accts = report.get("accounts") or []
    regime = report.get("market_regime") or {}
    bench_names = {"000300": "沪深300", "000905": "中证500", "000016": "上证50", "000852": "中证1000"}
    bench_lbl = bench_names.get(str(report.get("benchmark_code") or "000300"), "基准")

    if channel == "wecom":
        parts = [
            f"### QuantAI 模拟盘周度复盘与归因 · {gen_at[:10]}",
            f"<font color=\"comment\">覆盖 {len(accts)} 个模拟盘账户 · 对比基准 {bench_lbl}（近 {report.get('lookback_sessions', 5)} 交易日）</font>",
        ]
        if regime and isinstance(regime, dict):
            timing = regime.get("timing") if isinstance(regime.get("timing"), dict) else None
            t_txt = (
                f" · 慢变量择时仓位 **{float(timing['target_position_pct']):.0f}%**（PE5Y {float(timing.get('pe_5y_pct') or 0):.0f}% / 慢趋势 {float(timing.get('slow_trend_pct') or 0):.0f}%）"
                if timing and timing.get("target_position_pct") is not None
                else " · 仅作行情描述"
            )
            parts.append(
                f"**大盘风向**：{regime.get('label', '')}（{float(regime.get('score') or 0):.0f}/100）{t_txt}"
            )
        for a in accts[:5]:
            wk = float(a.get("week_return_pct") or 0.0)
            cum = float(a.get("cum_return_pct") or 0.0)
            dd = float(a.get("drawdown_pct") or 0.0)
            eq_wan = float(a.get("equity") or 0.0) / 10000.0
            wk_col = "info" if wk >= 0 else "warning"
            alpha = a.get("alpha_pct")
            alpha_str = f" · 超额 {alpha:+.2f}%" if alpha is not None else ""
            block = [
                f"**{a.get('account_name')}**（{a.get('period_start', '')} ~ {a.get('period_end', '')}）",
                f"> 净值 **¥{eq_wan:.2f}万** · 本周 <font color=\"{wk_col}\">{wk:+.2f}%</font>{alpha_str} · 累计 {cum:+.2f}% · 回撤 {dd:.2f}% · 仓位 {float(a.get('position_ratio_pct') or 0):.0f}%",
            ]
            tops = a.get("top_contributors") or []
            if tops:
                t_str = "、".join(f"{_short_code(x['instrument_id'])}{x.get('name','')}({x['period_return_pct']:+.1f}%)" for x in tops[:3])
                block.append(f"> <font color=\"info\">+ 贡献 Top</font>：{t_str}")
            bots = a.get("bottom_contributors") or []
            if bots:
                b_str = "、".join(f"{_short_code(x['instrument_id'])}{x.get('name','')}({x['period_return_pct']:+.1f}%)" for x in bots[:3])
                block.append(f"> <font color=\"warning\">- 拖累 Bottom</font>：{b_str}")
            secs = a.get("sector_exposure") or []
            if secs:
                s_str = "、".join(f"{s['industry']} {s['weight_pct']:.0f}%" for s in secs[:3])
                block.append(f"> 行业暴露：{s_str}")
            parts.append("\n".join(block))
        ai_c = report.get("ai_commentary")
        if isinstance(ai_c, dict) and ai_c.get("headline"):
            ai_tag = "DeepSeek AI" if ai_c.get("mode") == "deepseek_live" else "规则摘要"
            ai_lines = [f"**AI 周度复盘点评（{ai_tag}）**：{ai_c['headline']}"]
            for h in (ai_c.get("highlights") or [])[:3]:
                ai_lines.append(f"> · {h}")
            for nf in (ai_c.get("next_week_focus") or [])[:2]:
                ai_lines.append(f"> → {nf}")
            parts.append("\n".join(ai_lines))
        parts.append("<font color=\"comment\">注：基于模拟盘不可篡改账本自动复盘，仅作策略研究评估参考。</font>")
        return {"msgtype": "markdown", "markdown": {"content": "\n\n".join(parts)}}

    lines = [f"[QuantAI 周度复盘] {gen_at} · 覆盖 {len(accts)} 个账户"]
    for a in accts[:5]:
        alpha = a.get("alpha_pct")
        alpha_str = f" 超额{alpha:+.2f}%" if alpha is not None else ""
        lines.append(
            f"- {a.get('account_name')}: 本周{float(a.get('week_return_pct') or 0):+.2f}%{alpha_str} 累计{float(a.get('cum_return_pct') or 0):+.2f}% 回撤{float(a.get('drawdown_pct') or 0):.2f}%"
        )
    ai_c = report.get("ai_commentary")
    if isinstance(ai_c, dict) and ai_c.get("headline"):
        lines.append(f"AI点评: {ai_c['headline']}")
        for h in (ai_c.get("highlights") or [])[:2]:
            lines.append(f"  * {h}")
    if channel == "feishu":
        return {"msgtype": "text", "content": {"text": "\n".join(lines)}}
    return {"event": "quantai.weekly.review", "report": report}


def dispatch_weekly_review(db, space, report: dict, *, opener=None) -> list[dict]:
    """Push weekly review report to enabled workspace webhooks."""
    rows = db.execute(
        text("SELECT * FROM alert_webhooks WHERE workspace_id=:s AND enabled=true ORDER BY created_at"),
        dict(s=space),
    ).all()
    if not rows:
        return []
    outcomes = []
    for row in rows:
        try:
            ok, detail = _post_json(
                row.url,
                format_weekly_review_payload(row.channel, report),
                row.secret,
                opener=opener,
            )
        except Exception as exc:  # noqa: BLE001
            ok, detail = False, str(exc)[:180]
            LOG.warning("Weekly review webhook %s failed: %s", row.id, detail)
        db.execute(
            text("""
                UPDATE alert_webhooks
                SET last_status=:st, last_error=:err, last_sent_at=now()
                WHERE id=:id
            """),
            dict(st="ok" if ok else "failed", err=None if ok else detail, id=row.id),
        )
        outcomes.append(dict(webhook_id=str(row.id), name=row.name, channel=row.channel, ok=ok, detail=detail))
    return outcomes


def format_factor_decay_payload(channel: str, report: dict) -> dict:
    """Format rolling factor Rank IC decay alert for WeCom / Feishu / Generic webhooks."""
    as_of = str(report.get("as_of") or "—")
    summary = report.get("summary") or {}
    decayed = int(summary.get("decayed") or 0)
    warning = int(summary.get("warning") or 0)
    healthy = int(summary.get("healthy") or 0)
    factors = [
        f for f in (report.get("factors") or [])
        if f.get("status") in ("decayed", "warning")
    ]
    cat_label = lambda c: "基本面PIT" if c == "fundamental_pit" else "量价"

    if channel == "wecom":
        parts = [
            f"### QuantAI 因子衰减监控预警（{as_of}）",
            f"> 池规模 **{report.get('securities', 0)} 股 / {report.get('sessions', 0)} 日** · 持有 {report.get('horizon', 5)} 日 · 近期窗口 {report.get('recent_window', 20)} 日",
            f"> 统计：<font color=\"warning\">反转/失效 {decayed}</font> · 预警 {warning} · <font color=\"info\">健康 {healthy}</font>",
        ]
        if factors:
            lines = ["**需关注因子明细**："]
            for f in factors[:8]:
                tag = "反转/失效" if f.get("status") == "decayed" else "预警衰减"
                flip = " [方向反转]" if f.get("sign_flipped") else ""
                b_ic = f.get("baseline_rank_ic")
                r_ic = f.get("recent_rank_ic")
                b_s = f"{float(b_ic):+.4f}" if b_ic is not None else "—"
                r_s = f"{float(r_ic):+.4f}" if r_ic is not None else "—"
                lines.append(
                    f"> · **{f.get('name')}**（{cat_label(f.get('category'))}）<font color=\"warning\">{tag}{flip}</font>：基线IC `{b_s}` → 近期 `{r_s}`"
                )
            parts.append("\n".join(lines))
        else:
            parts.append("> 当前所有监控因子均处于健康状态，无衰减或方向反转。")
        parts.append("<font color=\"comment\">注：严格基于 PIT 数据湖零前瞻计算，仅作因子权重调整与量化研究参考。</font>")
        content = "\n\n".join(parts)
        if len(content.encode("utf-8")) > 3950:
            content = content[:1200] + "\n\n..."
        return {"msgtype": "markdown", "markdown": {"content": content}}

    lines = [
        f"[QuantAI 因子衰减预警] {as_of} · 反转/失效 {decayed} · 预警 {warning} · 健康 {healthy}",
    ]
    for f in factors[:8]:
        b_ic = f.get("baseline_rank_ic")
        r_ic = f.get("recent_rank_ic")
        lines.append(
            f"- {f.get('name')} ({cat_label(f.get('category'))}) [{f.get('status')}]: 基线IC {b_ic} -> 近期IC {r_ic}"
        )
    if channel == "feishu":
        return {"msgtype": "text", "content": {"text": "\n".join(lines)}}
    return {"event": "quantai.factor.decay_alert", "report": report}


def dispatch_factor_decay_alert(db, space, report: dict, *, force: bool = False, opener=None) -> list[dict]:
    """Push factor decay alert to enabled workspace webhooks when decayed/warning > 0 (or force=True)."""
    summary = report.get("summary") or {}
    if not force and int(summary.get("decayed") or 0) == 0 and int(summary.get("warning") or 0) == 0:
        return []
    rows = db.execute(
        text("SELECT * FROM alert_webhooks WHERE workspace_id=:s AND enabled=true ORDER BY created_at"),
        dict(s=space),
    ).all()
    if not rows:
        return []
    outcomes = []
    for row in rows:
        try:
            ok, detail = _post_json(
                row.url,
                format_factor_decay_payload(row.channel, report),
                row.secret,
                opener=opener,
            )
        except Exception as exc:  # noqa: BLE001
            ok, detail = False, str(exc)[:180]
            LOG.warning("Factor decay webhook %s failed: %s", row.id, detail)
        db.execute(
            text("UPDATE alert_webhooks SET last_status=:st, last_error=:err, last_sent_at=now() WHERE id=:id"),
            dict(st="ok" if ok else "failed", err=None if ok else detail, id=row.id),
        )
        outcomes.append(dict(webhook_id=str(row.id), name=row.name, channel=row.channel, ok=ok, detail=detail))
    return outcomes


def format_combo_rebalance_payload(channel: str, plan: dict) -> dict:
    """Format synthesized multi-strategy portfolio rebalance checklist for WeCom / Feishu / Generic webhooks."""
    as_of = str(plan.get("as_of") or "—")
    scheme = str(plan.get("scheme_label") or "多策略配权")
    eq_wan = float(plan.get("reference_equity") or 0.0) / 10000.0
    sw_list = plan.get("strategy_weights") or []
    sw_txt = " / ".join(f"{s.get('name')} {float(s.get('weight_pct') or 0):.1f}%" for s in sw_list[:5])
    orders = plan.get("orders") or []
    consensus = plan.get("consensus_picks") or []

    if channel == "wecom":
        parts = [
            f"### QuantAI 多策略组合调仓清单（{as_of}）",
            f"> 方案：**{scheme}** · 参考资金 **¥{eq_wan:.1f}万** · 目标持股 {plan.get('target_count', 0)} 只（多策略共识 {plan.get('consensus_count', 0)} 只）",
            f"> 策略权重：{sw_txt or '—'}",
            f"> 调仓统计：卖 **{plan.get('sell_orders', 0)}** 笔 / 买 **{plan.get('buy_orders', 0)}** 笔 · 换手 **{float(plan.get('turnover_pct') or 0):.1f}%** · 预估费用 ¥{float(plan.get('est_total_cost') or 0):.0f}",
        ]
        if consensus:
            c_txt = "、".join(
                f"{_short_code(c['instrument_id'])}{c.get('name', '')}({float(c.get('target_weight_pct') or 0):.1f}%/{c.get('consensus_count', 2)}策略)"
                for c in consensus[:5]
            )
            parts.append(f"**多策略共识重点**：\n> {c_txt}")
        if orders:
            ol = ["**调仓指令（卖先买后，前 10 笔）**："]
            for o in orders[:10]:
                side_s = "<font color=\"warning\">卖出</font>" if o.get("side") == "SELL" else "<font color=\"info\">买入</font>"
                ol.append(
                    f"> · {side_s} **{_short_code(o.get('instrument_id'))}** {o.get('name', '')} "
                    f"{abs(int(o.get('delta_qty') or 0))}股 @¥{float(o.get('close') or 0):.2f}（目标 {float(o.get('target_weight_pct') or 0):.1f}%）"
                )
            parts.append("\n".join(ol))
        parts.append("<font color=\"comment\">注：由 QuantAI 多策略风险配权合成，仅作量化研究与模拟执行参考，不构成投资建议。</font>")
        content = "\n\n".join(parts)
        if len(content.encode("utf-8")) > 3950:
            content = content[:1200] + "\n\n..."
        return {"msgtype": "markdown", "markdown": {"content": content}}

    lines = [
        f"[QuantAI 多策略组合调仓] {as_of} · {scheme} · 卖{plan.get('sell_orders', 0)}/买{plan.get('buy_orders', 0)} · 换手{float(plan.get('turnover_pct') or 0):.1f}%",
        f"权重: {sw_txt}",
    ]
    for o in orders[:8]:
        lines.append(
            f"- {o.get('side')} {_short_code(o.get('instrument_id'))} {o.get('name', '')} {abs(int(o.get('delta_qty') or 0))}股 (目标{float(o.get('target_weight_pct') or 0):.1f}%)"
        )
    if channel == "feishu":
        return {"msgtype": "text", "content": {"text": "\n".join(lines)}}
    return {"event": "quantai.portfolio.rebalance", "plan": plan}


def dispatch_combo_rebalance(db, space, plan: dict, *, opener=None) -> list[dict]:
    """Push synthesized multi-strategy portfolio rebalance checklist to enabled workspace webhooks."""
    rows = db.execute(
        text("SELECT * FROM alert_webhooks WHERE workspace_id=:s AND enabled=true ORDER BY created_at"),
        dict(s=space),
    ).all()
    if not rows:
        return []
    outcomes = []
    for row in rows:
        try:
            ok, detail = _post_json(
                row.url,
                format_combo_rebalance_payload(row.channel, plan),
                row.secret,
                opener=opener,
            )
        except Exception as exc:  # noqa: BLE001
            ok, detail = False, str(exc)[:180]
            LOG.warning("Combo rebalance webhook %s failed: %s", row.id, detail)
        db.execute(
            text("UPDATE alert_webhooks SET last_status=:st, last_error=:err, last_sent_at=now() WHERE id=:id"),
            dict(st="ok" if ok else "failed", err=None if ok else detail, id=row.id),
        )
        outcomes.append(dict(webhook_id=str(row.id), name=row.name, channel=row.channel, ok=ok, detail=detail))
    return outcomes

