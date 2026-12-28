#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""同花顺扶摇数据接口桥（CLI + MCP stdio / HTTP server）。

只依赖 Python 标准库。命令行示例：

    python ths_fuyao.py --compact search 主力资金
    python ths_fuyao.py --compact table --ids wc_e18a57bee52135c5bc93ec777fee6940 --codes 600519,000001
    python ths_fuyao.py --compact wencai "筹码低位密集" --num 20
    python ths_fuyao.py --compact events 600519
    python ths_fuyao.py mcp

Cookie 通过环境变量 THS_COOKIE 或 THS_COOKIE_FILE 提供。
"""

from __future__ import annotations

import argparse
import http.cookiejar
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

VERSION = "0.0.7"
SERVER_NAME = "ths-fuyao-bridge"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 HevoBridge/1.0"
CN_TZ = timezone(timedelta(hours=8))
HERE = Path(__file__).resolve().parent

ENDPOINTS = {
    "field_catalog": "https://apigate.10jqka.com.cn/d/platform/headerlist/new/v1/query",
    "dataquery": "http://dataq.10jqka.com.cn/header/v1/dataquery",
    "specific": "https://dataq.10jqka.com.cn/fetch-data-server/fetch/v1/specific_data",
    "interval": "https://dataq.10jqka.com.cn/fetch-data-server/fetch/v1/interval_data",
    "wencai_select": "http://apigate.10jqka.com.cn/d/platform/dynamicplate/stocks/self/v2/select",
    "babel": "https://dq.10jqka.com.cn/fuyao/header/babel/v1/get",
    "stock_courier": "http://eq.10jqka.com.cn/stockCourier/api/courier/eventData/{market}/{code}.txt",
    "docookie": "http://upass.10jqka.com.cn/docookie2.php",
}

# 应用里真实出现、且实测可匿名 GET 的扶摇业务接口。
ALLOWLIST = {
    "tradedate": "https://dq.10jqka.com.cn/fuyao/tradedate/default/v1/get-history-trade-date",
    "limit_strength": "https://dq.10jqka.com.cn/fuyao/pc_hevo_ztjj/focus_limit_up/v1/limit_strength",
    "change_table": "https://dq.10jqka.com.cn/fuyao/pc_hevo_ztjj/focus_limit_up/v1/change-table",
    "short_term_highlights": "https://dq.10jqka.com.cn/fuyao/pc_hevo_ztjj/focus_limit_up/v1/short-term-highlights",
    "single_stock_analysis": "https://dq.10jqka.com.cn/fuyao/pc_hevo_ztjj/focus_limit_up/v1/single_stock_analysis",
    "uplimit_distribution": "https://dq.10jqka.com.cn/fuyao/ext_quote_uplimit_down/extquote_updown/v1/distribution",
    "uplimit_query_data": "https://dq.10jqka.com.cn/fuyao/ext_quote_uplimit_down/extquote_updown/v1/query_data",
    "uplimit_interval_data": "https://dq.10jqka.com.cn/fuyao/ext_quote_uplimit_down/extquote_updown/v1/query_interval_data",
    "hsgt_time_share_minute": "https://dq.10jqka.com.cn/fuyao/hsgt/default/v1/time_share_minute",
    "hsgt_fund_flow_history": "https://dq.10jqka.com.cn/fuyao/hsgt/default/v1/fund_flow_history",
    "f10_mergers_acquisitions": "https://dq.10jqka.com.cn/fuyao/f10_operation_api/holder/v1/mergers_acquisitions",
}

MARKET_SUFFIX = {
    "16": "SH", "17": "SH", "22": "SH",
    "32": "SZ", "33": "SZ",
    "48": "THS",
    "151": "BJ",
}


class ThsError(Exception):
    pass


class ThsHttpError(ThsError):
    def __init__(self, status: int, body: str, url: str):
        self.status = status
        self.body = body
        self.url = url
        super().__init__(f"HTTP {status} from {url}: {body[:800]}")


def _split_list(values: list[str] | None) -> list[str]:
    out: list[str] = []
    for value in values or []:
        for part in str(value).replace("，", ",").split(","):
            part = part.strip()
            if part:
                out.append(part)
    return out


def _json_loads(text: str, url: str = "") -> Any:
    try:
        return json.loads(text)
    except Exception as exc:  # noqa: BLE001
        raise ThsError(f"响应不是 JSON（{url}）: {text[:300]!r}") from exc


def http_request(
    method: str,
    url: str,
    body: Any = None,
    headers: dict[str, str] | None = None,
    timeout: float = 30.0,
) -> tuple[int, str, dict[str, str]]:
    h = {"User-Agent": UA, "Accept": "application/json, text/plain, */*"}
    if headers:
        h.update({k: v for k, v in headers.items() if v is not None and v != ""})
    data: bytes | None = None
    if body is not None:
        if isinstance(body, (dict, list)):
            data = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        elif isinstance(body, bytes):
            data = body
        else:
            data = str(body).encode("utf-8")
        h.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            return resp.status, raw.decode("utf-8", "replace"), dict(resp.headers)
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        raise ThsHttpError(exc.code, raw.decode("utf-8", "replace"), url) from None
    except urllib.error.URLError as exc:
        raise ThsError(f"网络错误（{url}）: {exc.reason}") from exc


def get_cookie(explicit: str | None = None) -> str:
    cookie = explicit or os.environ.get("THS_COOKIE", "")
    if not cookie:
        cookie_file = os.environ.get("THS_COOKIE_FILE", "")
        if cookie_file and Path(cookie_file).exists():
            cookie = Path(cookie_file).read_text(encoding="utf-8").strip()
    if cookie.lower().startswith("cookie:"):
        cookie = cookie[7:]
    return " ".join(cookie.split())


def split_code(item: str) -> tuple[str, str]:
    """把 600519 / 600519.SH / 17:600519 统一成 (旧市场号, 代码)。"""
    item = str(item).strip()
    m = re.match(r"^(\d{1,4})\s*:\s*([0-9A-Za-z]+)$", item)
    if m:
        market = m.group(1)
        # 问财返回的科创板市场号是 22，但扶摇/速递网关按沪市 17 取数（实测 17 有值、22 为空）。
        if market == "22":
            market = "17"
        return market, m.group(2)
    m = re.match(r"^([0-9A-Za-z]+)\.(SH|SZ|BJ|THS|TI)$", item, re.I)
    if m:
        code, suffix = m.group(1), m.group(2).upper()
        if suffix == "SH":
            if code.startswith(("000", "880", "999")):
                market = "16"  # 上证系列指数
            else:
                market = "17"  # 沪市 A 股（含科创板 688/689，已在 dataquery/速递实测）
        elif suffix == "SZ":
            market = "32" if code.startswith("399") else "33"
        elif suffix == "BJ":
            market = "151"
        else:
            market = "48"
        return market, code
    if re.match(r"^\d{6}$", item):
        code = item
        if code.startswith(("920", "8", "4")):
            return "151", code
        if code.startswith(("0", "3")):
            return "33", code
        return "17", code
    raise ThsError(f"无法识别的证券代码: {item!r}（用 600519 / 600519.SH / 17:600519）")


def group_by_market(codes: list[str]) -> list[dict[str, Any]]:
    groups: dict[str, list[str]] = {}
    for item in codes:
        market, code = split_code(item)
        groups.setdefault(market, []).append(code)
    return [{"market": m, "codes": cs} for m, cs in groups.items()]


def old_market_for_code(code: str, market: str | None = None) -> tuple[str, str]:
    if market:
        market = str(market).strip()
        if market.upper() in ("SH", "SZ", "BJ"):
            return split_code(f"{code}.{market.upper()}")
        return split_code(f"{market}:{code}")
    return split_code(code)


def thscode_of(market: str, code: str) -> str:
    suffix = MARKET_SUFFIX.get(str(market))
    return f"{code}.{suffix}" if suffix else f"{market}:{code}"


def _check_status(js: dict[str, Any], url: str) -> dict[str, Any]:
    if not isinstance(js, dict):
        raise ThsError(f"响应格式异常（{url}）: {str(js)[:300]}")
    code = js.get("status_code")
    if code not in (0, "0", None):
        raise ThsError(f"接口返回 status_code={code}, status_msg={js.get('status_msg')!r}（{url}）")
    return js


# ---------------------------------------------------------------------------
# 1. 扶摇字段目录（匿名可用）
# ---------------------------------------------------------------------------

def field_search(keyword: str, limit: int | None = None) -> dict[str, Any]:
    url = ENDPOINTS["field_catalog"] + "?query=" + urllib.parse.quote(str(keyword))
    _, text, _ = http_request("GET", url)
    js = _json_loads(text, url)
    _check_status(js, url)
    details = (js.get("data") or {}).get("details") or []
    if limit is not None:
        details = details[: max(0, int(limit))]
    return {"keyword": keyword, "count": len(details), "fields": details}


# ---------------------------------------------------------------------------
# 2. dataquery：按 data_id 取数/排序/分页（匿名实测可用）
# ---------------------------------------------------------------------------

def table_query(
    data_ids: list[str],
    codes: list[str] | None = None,
    markets: list[str] | None = None,
    sort_id: str | None = None,
    sort_type: str = "desc",
    page_begin: int | None = None,
    page_size: int | None = None,
    exclude: dict[str, Any] | None = None,
    cookie: str | None = None,
    source: str | None = None,
    raw: bool = False,
) -> dict[str, Any]:
    if not data_ids:
        raise ThsError("data_ids 不能为空")
    if codes:
        include: dict[str, Any] = {"type": "codes", "codes": group_by_market(codes)}
    elif markets:
        include = {"type": "markets", "markets": [str(m) for m in markets]}
    else:
        raise ThsError("codes 与 markets 至少提供一个")
    payload: dict[str, Any] = {"data_ids": list(data_ids), "include": include}
    if exclude:
        payload["exclude"] = exclude
    if sort_id:
        payload["sort_id"] = sort_id
        payload["sort_type"] = sort_type.lower()
    if page_begin is not None:
        payload["page_begin"] = int(page_begin)
    if page_size is not None:
        payload["page_size"] = int(page_size)
    headers = {
        "source": source or os.environ.get("THS_SOURCE", "hevo"),
        "traceid": str(uuid.uuid4()),
    }
    ck = get_cookie(cookie)
    if ck:
        headers["Cookie"] = ck
    _, text, _ = http_request("POST", ENDPOINTS["dataquery"], payload, headers)
    js = _json_loads(text, ENDPOINTS["dataquery"])
    _check_status(js, ENDPOINTS["dataquery"])
    if raw:
        return js
    return _table_records(js)


def _table_records(js: dict[str, Any]) -> dict[str, Any]:
    data = js.get("data") or {}
    meta = data.get("meta_data") or []
    labels: list[str] = []
    meta_out: list[dict[str, Any]] = []
    for item in meta:
        mk = (item.get("markets") or [{}])[0]
        label = mk.get("index_name") or item.get("data_id") or ""
        # 同名时用 data_id 区分
        if label in labels:
            label = f"{label}#{item.get('data_id')}"
        labels.append(label)
        meta_out.append({
            "data_id": item.get("data_id"),
            "name": mk.get("index_name"),
            "status": item.get("status"),
            "unit": mk.get("unit"),
            "value_type": mk.get("value_type"),
            "timestamp": mk.get("timestamp"),
        })
    records: list[dict[str, Any]] = []
    for cv in data.get("code_values") or []:
        rec: dict[str, Any] = {
            "market": cv.get("market"),
            "code": cv.get("code"),
            "thscode": thscode_of(str(cv.get("market")), str(cv.get("code"))),
        }
        for i, label in enumerate(labels):
            vals = cv.get("values") or []
            rec[label] = vals[i] if i < len(vals) else None
        records.append(rec)
    return {
        "total": data.get("total", len(records)),
        "returned": len(records),
        "meta": meta_out,
        "records": records,
    }


# ---------------------------------------------------------------------------
# 3. fetch-data-server specific_data / interval_data（需要同花顺 Cookie）
# ---------------------------------------------------------------------------

def _build_indexes(
    index_ids: list[str],
    attributes: dict[str, Any] | None = None,
    time_type: str | None = None,
    timestamp: str | None = None,
) -> list[dict[str, Any]]:
    indexes: list[dict[str, Any]] = []
    for item in index_ids:
        sid = str(item).strip()
        if not sid:
            continue
        idx: dict[str, Any] = {"index_id": sid}
        if attributes:
            idx["attribute"] = attributes
        if time_type:
            idx["time_type"] = time_type
        if timestamp is not None and time_type != "SNAPSHOT" or (time_type == "SNAPSHOT" and timestamp is not None):
            idx["timestamp"] = str(timestamp)
        indexes.append(idx)
    if not indexes:
        raise ThsError("index_ids 不能为空")
    return indexes


def specific_query(
    index_ids: list[str],
    codes: list[str] | None = None,
    values: list[str] | None = None,
    selector_type: str = "stock_code",
    time_type: str | None = "SNAPSHOT",
    timestamp: str | None = "0",
    attributes: dict[str, Any] | None = None,
    page_begin: int | None = None,
    page_size: int | None = None,
    sort: list[dict[str, Any]] | None = None,
    filters: dict[str, Any] | None = None,
    source_id: str | None = None,
    cookie: str | None = None,
    raw: bool = False,
) -> dict[str, Any]:
    selector_values = list(values or [])
    if not selector_values:
        if not codes:
            raise ThsError("codes 或 values 至少提供一个")
        selector_values = [f"{m}:{c}" for m, c in (split_code(x) for x in codes)]
    payload: dict[str, Any] = {
        "code_selectors": {"include": [{"type": selector_type, "values": selector_values}]},
        "indexes": _build_indexes(index_ids, attributes, time_type, timestamp),
    }
    if page_begin is not None or page_size is not None:
        pinfo: dict[str, Any] = {}
        if page_begin is not None:
            pinfo["page_begin"] = int(page_begin)
        if page_size is not None:
            pinfo["page_size"] = int(page_size)
        payload["page_info"] = pinfo
    if sort:
        payload["sort"] = sort
    if filters:
        payload["filters"] = filters
    headers = {
        "Platform": os.environ.get("THS_PLATFORM", "hevo"),
        "Source-Id": source_id or os.environ.get("THS_SOURCE_ID", "PC"),
    }
    ck = get_cookie(cookie)
    if ck:
        headers["Cookie"] = ck
    _, text, _ = http_request("POST", ENDPOINTS["specific"], payload, headers)
    js = _json_loads(text, ENDPOINTS["specific"])
    _check_status(js, ENDPOINTS["specific"])
    if raw:
        return js
    data = js.get("data") or {}
    return {"indexes": data.get("indexes") or [], "data": data.get("data") or [], "status_code": js.get("status_code")}


def parse_datetime(value: str | int | None) -> str | None:
    if value is None or value == "":
        return None
    s = str(value).strip()
    if re.match(r"^\d{9,11}$", s):
        return s  # 已是 Unix 秒
    for fmt in ("%Y-%m-%d", "%Y%m%d", "%Y-%m-%d %H:%M:%S", "%Y/%m/%d"):
        try:
            dt = datetime.strptime(s, fmt).replace(tzinfo=CN_TZ)
            return str(int(dt.timestamp()))
        except ValueError:
            continue
    raise ThsError(f"无法解析时间: {value!r}（用 2026-12-01 / 20261201 / Unix 秒）")


def interval_query(
    index_ids: list[str],
    codes: list[str],
    time_type: str = "DAY_1",
    start: str | int | None = None,
    end: str | int | None = None,
    offset: int | str | None = None,
    attributes: dict[str, Any] | None = None,
    source_id: str | None = None,
    cookie: str | None = None,
    raw: bool = False,
) -> dict[str, Any]:
    if not index_ids:
        raise ThsError("index_ids 不能为空")
    if not codes:
        raise ThsError("codes 不能为空")
    tr: dict[str, Any] = {"time_type": time_type}
    s, e = parse_datetime(start), parse_datetime(end)
    if s:
        tr["start"] = s
    if e:
        tr["end"] = e
    if offset is not None:
        tr["offset"] = str(offset)
    if not s and not e and not tr.get("offset"):
        tr["offset"] = "-60"
    index_info: list[dict[str, Any]] = []
    for sid in index_ids:
        info: dict[str, Any] = {"index_id": str(sid).strip()}
        if attributes:
            info["attribute"] = attributes
        index_info.append(info)
    grouped = group_by_market(codes)
    indexes = [
        {"codes": [f"{g['market']}:{c}" for c in g["codes"]], "index_info": index_info}
        for g in grouped
    ]
    payload = {"time_range": tr, "indexes": indexes}
    headers = {
        "Platform": os.environ.get("THS_PLATFORM", "hevo"),
        "Source-Id": source_id or os.environ.get("THS_SOURCE_ID", "PC"),
    }
    ck = get_cookie(cookie)
    if ck:
        headers["Cookie"] = ck
    _, text, _ = http_request("POST", ENDPOINTS["interval"], payload, headers)
    js = _json_loads(text, ENDPOINTS["interval"])
    _check_status(js, ENDPOINTS["interval"])
    if raw:
        return js
    data = js.get("data") or {}
    return {
        "time_range": data.get("time_range") or [],
        "indexes": data.get("indexes") or [],
        "data": data.get("data") or [],
        "status_code": js.get("status_code"),
    }


# ---------------------------------------------------------------------------
# 4. 应用内问财自然语言选股（匿名实测可用）
# ---------------------------------------------------------------------------

def wencai_select(query: str, num: int = 20, cookie: str | None = None) -> dict[str, Any]:
    qs = urllib.parse.urlencode({"query": query, "num": int(num)})
    url = ENDPOINTS["wencai_select"] + "?" + qs
    headers: dict[str, str] = {}
    ck = get_cookie(cookie)
    if ck:
        headers["Cookie"] = ck
    _, text, _ = http_request("GET", url, headers=headers)
    js = _json_loads(text, url)
    _check_status(js, url)
    data = js.get("data") or {}
    records = []
    for item in data.get("codes") or []:
        market, code = str(item.get("market", "")), str(item.get("code", ""))
        records.append({"market": market, "code": code, "thscode": thscode_of(market, code)})
    return {
        "query": query,
        "total": data.get("total", len(records)),
        "chunks_info": data.get("chunks_info") or [],
        "records": records,
    }


# ---------------------------------------------------------------------------
# 5. 同花顺速递：个股事件（匿名实测可用）
# ---------------------------------------------------------------------------

def stock_events(code: str, market: str | None = None, cookie: str | None = None) -> dict[str, Any]:
    m, c = old_market_for_code(code, market)
    url = ENDPOINTS["stock_courier"].format(market=m, code=c)
    headers: dict[str, str] = {}
    ck = get_cookie(cookie)
    if ck:
        headers["Cookie"] = ck
    _, text, _ = http_request("GET", url, headers=headers)
    js = _json_loads(text, url)
    _check_status(js, url)
    data = js.get("data") or {}
    events = data.get("events") or []
    slim = []
    for ev in events:
        if isinstance(ev, dict):
            slim.append({
                "title": ev.get("title") or ev.get("content") or "",
                "content": ev.get("content") or "",
                "catename": ev.get("catename") or "",
                "date": ev.get("date") or "",
                "stime": ev.get("stime"),
                "url": ev.get("url") or "",
                "id": ev.get("id") or "",
            })
    return {
        "market": m,
        "code": c,
        "thscode": thscode_of(m, c),
        "count": len(slim),
        "events": slim,
        "settings": data.get("settings"),
        "raw_count": len(events),
    }


# ---------------------------------------------------------------------------
# 6. 其它扶摇 GET 接口（allowlist，匿名实测可用）
# ---------------------------------------------------------------------------

def fuyao_get(
    endpoint: str,
    params: dict[str, Any] | None = None,
    cookie: str | None = None,
    referer: str | None = None,
) -> dict[str, Any]:
    if endpoint not in ALLOWLIST:
        raise ThsError(f"未在白名单内的 endpoint: {endpoint!r}; 可选: {', '.join(ALLOWLIST)}")
    clean = {k: v for k, v in (params or {}).items() if v is not None and v != ""}
    url = ALLOWLIST[endpoint]
    if clean:
        url += "?" + urllib.parse.urlencode(clean, doseq=True)
    headers: dict[str, str] = {"Referer": referer or "PC_Hevo_FocusLimitUp_ChangeGridWidget"}
    ck = get_cookie(cookie)
    if ck:
        headers["Cookie"] = ck
    _, text, _ = http_request("GET", url, headers=headers)
    js = _json_loads(text, url)
    _check_status(js, url)
    return js


def babel_query(codes: list[str], header_list: list[str], cookie: str | None = None) -> dict[str, Any]:
    payload = {
        "code_list": [f"{m}:{c}" for m, c in (split_code(x) for x in codes)],
        "header_list": list(header_list),
    }
    ck = get_cookie(cookie)
    headers = {"Cookie": ck} if ck else {}
    _, text, _ = http_request("POST", ENDPOINTS["babel"], payload, headers)
    js = _json_loads(text, ENDPOINTS["babel"])
    _check_status(js, ENDPOINTS["babel"])
    return js


# ---------------------------------------------------------------------------
# 7. Cookie 辅助：用同花顺会话参数换官方站点 Cookie
# ---------------------------------------------------------------------------

def cookie_from_session(userid: str, sessionid: str, expires: str) -> str:
    """复刻 CookieManager.FetchCookie：expires 格式 yyyy-MM-dd HH:mm:ss。"""
    try:
        dt = datetime.strptime(expires.strip(), "%Y-%m-%d %H:%M:%S")
    except ValueError as exc:
        raise ThsError("expires 格式必须为 yyyy-MM-dd HH:mm:ss") from exc
    qs = urllib.parse.urlencode({
        "userid": userid,
        "sessionid": sessionid,
        "signvalid": dt.strftime("%Y%m%d%H"),
    })
    url = ENDPOINTS["docookie"] + "?" + qs
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    opener.addheaders = [("User-Agent", UA)]
    try:
        with opener.open(url, timeout=30) as resp:
            resp.read()
    except urllib.error.URLError as exc:
        raise ThsError(f"docookie 请求失败: {exc}") from exc
    parts = [f"{c.name}={c.value}" for c in jar]
    if not parts:
        raise ThsError("docookie 未返回任何 Cookie（会话可能已失效）")
    return "; ".join(parts) + ";"


# ---------------------------------------------------------------------------
# MCP stdio server
# ---------------------------------------------------------------------------

TOOLS: list[dict[str, Any]] = [
    {
        "name": "ths_field_search",
        "description": "搜索同花顺远航版扶摇字段目录（apigate headerlist），返回 data_id、show_name、timestamp、type、unit。匿名可用。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "keyword": {"type": "string", "description": "字段名关键词，如 主力资金、获利盘、负面资讯"},
                "limit": {"type": "integer", "description": "可选，限制返回条数"},
            },
            "required": ["keyword"],
        },
    },
    {
        "name": "ths_table_data",
        "description": "调用 dataquery：按 data_id 批量取数，可按字段排序/分页，支持个股代码、市场全市场（17 沪A、33 深A、22 科创、151 北交所）。匿名实测可用，是获取增强资金/筹码/事件字段的首选。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "data_ids": {"type": "array", "items": {"type": "string"}, "description": "扶摇 data_id 列表，如 wc_e18a57bee52135c5bc93ec777fee6940"},
                "codes": {"type": "array", "items": {"type": "string"}, "description": "代码列表，如 600519.SH、000001.SZ、17:600519"},
                "markets": {"type": "array", "items": {"type": "string"}, "description": "市场列表；与 codes 二选一，如 [\"17\",\"33\"] 表示沪深A全市场"},
                "sort_id": {"type": "string", "description": "排序字段 data_id"},
                "sort_type": {"type": "string", "enum": ["desc", "asc"]},
                "page_begin": {"type": "integer", "description": "从 0 开始"},
                "page_size": {"type": "integer"},
                "raw": {"type": "boolean", "description": "true 时返回原始 JSON"},
            },
            "required": ["data_ids"],
        },
    },
    {
        "name": "ths_wencai_select",
        "description": "调用问财自然语言选股（dynamicplate/stocks/self/v2/select）。匿名实测可用；可筛筹码形态（如 筹码低位密集）、获利盘、主力资金、涨停原因类别等，返回代码与 chunks_info。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "自然语言条件，如 筹码低位密集 / 主力资金净流入大于1亿的股票"},
                "num": {"type": "integer", "description": "返回数量，默认 20"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "ths_stock_events",
        "description": "调用同花顺速递个股事件接口（eq.10jqka.com.cn stockCourier），返回该股重大事件/业绩预告等时间线。匿名实测可用。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "code": {"type": "string", "description": "600519 / 600519.SH / 17:600519"},
                "market": {"type": "string", "description": "可选，旧市场号 17/22/33/151 或 SH/SZ/BJ"},
            },
            "required": ["code"],
        },
    },
    {
        "name": "ths_specific_data",
        "description": "调用同花顺 fetch-data-server/fetch/v1/specific_data（快照/横截面指标）。需要远航版同花顺 Cookie（THS_COOKIE），缺失会返回 401 cookie sess_tk missing。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "index_ids": {"type": "array", "items": {"type": "string"}},
                "codes": {"type": "array", "items": {"type": "string"}},
                "values": {"type": "array", "items": {"type": "string"}, "description": "直接传选择器 values（如 17:600519 或 tag 值），与 codes 二选一"},
                "selector_type": {"type": "string", "default": "stock_code", "description": "stock_code / tag / hq_block_code / sub_block_code / self_block_code"},
                "time_type": {"type": "string", "default": "SNAPSHOT"},
                "timestamp": {"type": "string", "default": "0"},
                "attributes": {"type": "object", "description": "可选，索引 attribute，如 {\"win_size\":5}"},
                "page_begin": {"type": "integer"},
                "page_size": {"type": "integer"},
                "sort": {"type": "array", "items": {"type": "object"}},
                "filters": {"type": "object"},
                "source_id": {"type": "string", "description": "可选，调用方 Source-Id"},
                "raw": {"type": "boolean"},
            },
            "required": ["index_ids"],
        },
    },
    {
        "name": "ths_interval_data",
        "description": "调用同花顺 fetch-data-server/fetch/v1/interval_data（历史序列/分时）。需要远航版同花顺 Cookie（THS_COOKIE）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "index_ids": {"type": "array", "items": {"type": "string"}},
                "codes": {"type": "array", "items": {"type": "string"}},
                "time_type": {"type": "string", "default": "DAY_1", "description": "DAY_1/TRADE_DAILY/QUARTER/QUARTER_1/YEAR_1/TREND/SNAPSHOT"},
                "start": {"type": "string", "description": "2026-12-01 / 20261201 / Unix 秒"},
                "end": {"type": "string"},
                "offset": {"type": "string", "description": "相对当前的天数偏移，如 -60；与 start/end 二选一"},
                "attributes": {"type": "object"},
                "source_id": {"type": "string"},
                "raw": {"type": "boolean"},
            },
            "required": ["index_ids", "codes"],
        },
    },
    {
        "name": "ths_fuyao_get",
        "description": "调用扶摇业务 GET 接口（涨停聚焦、交易日历、沪深港通分时/历史、涨跌停分布等）。匿名实测可用。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "endpoint": {"type": "string", "enum": sorted(ALLOWLIST)},
                "params": {"type": "object", "description": "查询参数键值对，如 {\"date\":\"20261225\",\"filter\":\"HS,GEM2STAR\"}"},
            },
            "required": ["endpoint"],
        },
    },
    {
        "name": "ths_restricted_catalog",
        "description": "返回增强能力目录（接口分组、data_id、index_id、实测状态）。",
        "inputSchema": {"type": "object", "properties": {}, "required": []},
    },
]


def _catalog() -> dict[str, Any]:
    candidates = [
        Path(os.environ["THS_FUYAO_CATALOG"]) if os.environ.get("THS_FUYAO_CATALOG") else None,
        HERE / "restricted_catalog.json",
        HERE.parent / "references" / "restricted_catalog.json",
        HERE / "api_resources.json",
        HERE.parent / "references" / "api_resources.json",
    ]
    for p in candidates:
        if p is not None and p.exists():
            return json.loads(p.read_text(encoding="utf-8"))
    return {"error": "未找到 restricted_catalog.json"}


def _call_tool(name: str, args: dict[str, Any]) -> Any:
    args = args or {}
    if name == "ths_field_search":
        return field_search(args["keyword"], args.get("limit"))
    if name == "ths_table_data":
        return table_query(
            data_ids=args.get("data_ids") or [],
            codes=args.get("codes"),
            markets=args.get("markets"),
            sort_id=args.get("sort_id"),
            sort_type=args.get("sort_type", "desc"),
            page_begin=args.get("page_begin"),
            page_size=args.get("page_size"),
            raw=bool(args.get("raw", False)),
        )
    if name == "ths_wencai_select":
        return wencai_select(args["query"], int(args.get("num", 20)))
    if name == "ths_stock_events":
        return stock_events(args["code"], args.get("market"))
    if name == "ths_specific_data":
        return specific_query(
            index_ids=args.get("index_ids") or [],
            codes=args.get("codes"),
            values=args.get("values"),
            selector_type=args.get("selector_type", "stock_code"),
            time_type=args.get("time_type", "SNAPSHOT"),
            timestamp=args.get("timestamp", "0"),
            attributes=args.get("attributes"),
            page_begin=args.get("page_begin"),
            page_size=args.get("page_size"),
            sort=args.get("sort"),
            filters=args.get("filters"),
            source_id=args.get("source_id"),
            raw=bool(args.get("raw", False)),
        )
    if name == "ths_interval_data":
        return interval_query(
            index_ids=args.get("index_ids") or [],
            codes=args.get("codes") or [],
            time_type=args.get("time_type", "DAY_1"),
            start=args.get("start"),
            end=args.get("end"),
            offset=args.get("offset"),
            attributes=args.get("attributes"),
            source_id=args.get("source_id"),
            raw=bool(args.get("raw", False)),
        )
    if name == "ths_fuyao_get":
        return fuyao_get(args["endpoint"], args.get("params"))
    if name == "ths_restricted_catalog":
        return _catalog()
    raise ThsError(f"未知工具: {name}")


def _rpc_result(msg_id: Any, result: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def _rpc_error(msg_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def process_rpc_message(msg: dict[str, Any]) -> dict[str, Any] | None:
    """处理一条 JSON-RPC 消息；通知返回 None。stdio 与 HTTP 两种传输共用。"""
    method = msg.get("method")
    msg_id = msg.get("id")
    is_notification = "id" not in msg
    params = msg.get("params") or {}
    try:
        if method == "initialize":
            protocol = params.get("protocolVersion") or "2025-03-26"
            return _rpc_result(msg_id, {
                "protocolVersion": protocol,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": SERVER_NAME, "version": VERSION},
            })
        if method == "notifications/initialized":
            return None if is_notification else _rpc_result(msg_id, {})
        if method == "ping":
            return _rpc_result(msg_id, {})
        if method == "tools/list":
            return _rpc_result(msg_id, {"tools": TOOLS})
        if method == "tools/call":
            tname = params.get("name")
            targs = params.get("arguments") or {}
            try:
                result = _call_tool(tname, targs)
                return _rpc_result(msg_id, {
                    "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}],
                    "isError": False,
                })
            except Exception as exc:  # noqa: BLE001
                return _rpc_result(msg_id, {
                    "content": [{"type": "text", "text": f"错误: {exc}"}],
                    "isError": True,
                })
        if method and str(method).startswith("notifications/"):
            return None
        return None if is_notification else _rpc_error(msg_id, -32601, f"Method not found: {method}")
    except Exception as exc:  # noqa: BLE001
        return None if is_notification else _rpc_error(msg_id, -32603, f"Internal error: {exc}")


def run_mcp_server() -> int:
    # 确保 stdio 使用 UTF-8，且 stdout 只输出 JSON-RPC。
    try:
        sys.stdin.reconfigure(encoding="utf-8")
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    def send(obj: dict[str, Any]) -> None:
        sys.stdout.write(json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n")
        sys.stdout.flush()

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except Exception as exc:  # noqa: BLE001
            send(_rpc_error(None, -32700, f"Parse error: {exc}"))
            continue
        if not isinstance(msg, dict):
            continue
        response = process_rpc_message(msg)
        if response is not None:
            send(response)
    return 0


def run_http_mcp(host: str = "127.0.0.1", port: int = 8765, token: str | None = None) -> int:
    """Streamable-HTTP 风格的 JSON-RPC MCP 服务，供云端 Agent 经隧道/公网访问。"""
    token = token if token is not None else os.environ.get("THS_MCP_TOKEN", "")
    session_id = uuid.uuid4().hex

    class Handler(BaseHTTPRequestHandler):
        server_version = "ths-fuyao-mcp-http/" + VERSION

        def log_message(self, fmt: str, *args: Any) -> None:  # 一律写 stderr
            sys.stderr.write("[mcp-http] " + (fmt % args) + "\n")

        def _cors(self) -> None:
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "POST, GET, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, Accept, Mcp-Session-Id")

        def _send(self, code: int, obj: Any = None, content_type: str = "application/json; charset=utf-8") -> None:
            body = b""
            if obj is not None:
                body = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            self.send_response(code)
            self._cors()
            if obj is not None:
                self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Mcp-Session-Id", session_id)
            self.end_headers()
            if body:
                self.wfile.write(body)

        def _authorized(self) -> bool:
            if not token:
                return True
            auth = self.headers.get("Authorization", "")
            if auth in (f"Bearer {token}", f"bearer {token}", token):
                return True
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            return (query.get("token") or [""])[0] == token

        def do_OPTIONS(self) -> None:  # noqa: N802
            self._send(204, None)

        def do_GET(self) -> None:  # noqa: N802
            path = urllib.parse.urlparse(self.path).path.rstrip("/") or "/"
            if path in ("/health", "/healthz"):
                self._send(200, {"status": "ok", "server": SERVER_NAME, "version": VERSION, "endpoint": "/mcp"})
                return
            self._send(405, {"error": "只支持 POST /mcp（以及 GET /health）"})

        def do_POST(self) -> None:  # noqa: N802
            path = urllib.parse.urlparse(self.path).path.rstrip("/") or "/"
            if path not in ("/mcp", "/messages"):
                self._send(404, {"error": "not found"})
                return
            if not self._authorized():
                self._send(401, {"error": "unauthorized"})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                length = 0
            raw = self.rfile.read(length) if length > 0 else b""
            try:
                msg = json.loads(raw.decode("utf-8"))
            except Exception as exc:  # noqa: BLE001
                self._send(400, _rpc_error(None, -32700, f"Parse error: {exc}"))
                return
            if isinstance(msg, list):
                responses = [r for r in (process_rpc_message(m) for m in msg if isinstance(m, dict)) if r is not None]
                if not responses:
                    self._send(202, None)
                else:
                    self._send(200, responses)
            elif isinstance(msg, dict):
                response = process_rpc_message(msg)
                if response is None:
                    self._send(202, None)
                else:
                    self._send(200, response)
            else:
                self._send(400, _rpc_error(None, -32600, "Invalid Request"))

    server = ThreadingHTTPServer((host, port), Handler)
    endpoint = f"http://{host}:{port}/mcp"
    sys.stderr.write(f"[mcp-http] listening on {endpoint} (token={'required' if token else 'disabled'})\n")
    sys.stderr.flush()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _add_common_cookie(p: argparse.ArgumentParser) -> None:
    p.add_argument("--cookie", help="同花顺 Cookie 字符串（默认读 THS_COOKIE / THS_COOKIE_FILE）")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ths_fuyao.py",
        description="同花顺远航版扶摇数据接口桥（CLI + MCP stdio server）",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {VERSION}")
    parser.add_argument("--compact", action="store_true", help="输出紧凑 JSON（便于 Agent 省 token，也可设 THS_COMPACT=1）")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("search", help="搜索扶摇字段目录")
    p.add_argument("keyword")
    p.add_argument("--limit", type=int)

    p = sub.add_parser("table", help="dataquery 取数/排序/分页")
    p.add_argument("--ids", action="append", required=True, help="data_id，可逗号分隔/重复")
    p.add_argument("--codes", action="append", help="代码，可逗号分隔/重复")
    p.add_argument("--markets", action="append", help="市场号，可逗号分隔/重复")
    p.add_argument("--sort", help="排序 data_id")
    p.add_argument("--asc", action="store_true")
    p.add_argument("--begin", type=int)
    p.add_argument("--size", type=int)
    p.add_argument("--raw", action="store_true")
    _add_common_cookie(p)

    p = sub.add_parser("wencai", help="应用内问财自然语言选股")
    p.add_argument("query")
    p.add_argument("--num", type=int, default=20)
    _add_common_cookie(p)

    p = sub.add_parser("events", help="同花顺速递个股事件")
    p.add_argument("code")
    p.add_argument("--market")
    _add_common_cookie(p)

    p = sub.add_parser("specific", help="fetch-data-server specific_data（需要 Cookie）")
    p.add_argument("--ids", action="append", required=True)
    p.add_argument("--codes", action="append")
    p.add_argument("--values", action="append", help="直接传选择器 values（如 17:600519 或 tag 值）")
    p.add_argument("--selector-type", default="stock_code")
    p.add_argument("--time-type", default="SNAPSHOT")
    p.add_argument("--timestamp", default="0")
    p.add_argument("--attr", help="索引 attribute 的 JSON，如 '{\"win_size\":5}'")
    p.add_argument("--begin", type=int)
    p.add_argument("--size", type=int)
    p.add_argument("--source-id")
    p.add_argument("--raw", action="store_true")
    _add_common_cookie(p)

    p = sub.add_parser("interval", help="fetch-data-server interval_data（需要 Cookie）")
    p.add_argument("--ids", action="append", required=True)
    p.add_argument("--codes", action="append", required=True)
    p.add_argument("--time-type", default="DAY_1")
    p.add_argument("--start")
    p.add_argument("--end")
    p.add_argument("--offset")
    p.add_argument("--attr", help="索引 attribute 的 JSON")
    p.add_argument("--source-id")
    p.add_argument("--raw", action="store_true")
    _add_common_cookie(p)

    p = sub.add_parser("get", help="调用白名单内的扶摇 GET 接口")
    p.add_argument("endpoint", choices=sorted(ALLOWLIST))
    p.add_argument("--param", action="append", default=[], metavar="K=V")
    _add_common_cookie(p)

    p = sub.add_parser("babel", help="POST dq.../fuyao/header/babel/v1/get")
    p.add_argument("--codes", action="append", required=True)
    p.add_argument("--headers", required=True, help="header_list，如 diff_value_1d,diff_value_3d")
    _add_common_cookie(p)

    p = sub.add_parser("cookie-from-session", help="用同花顺 userid/sessionid/expires 换官方站点 Cookie")
    p.add_argument("--userid", required=True)
    p.add_argument("--sessionid", required=True)
    p.add_argument("--expires", required=True, help="yyyy-MM-dd HH:mm:ss")
    p.add_argument("--save", help="写入指定文件（仅当前用户可读请自行控制权限）")

    sub.add_parser("catalog", help="打印增强能力目录")
    sub.add_parser("mcp", help="启动 MCP stdio server")
    p = sub.add_parser("mcp-http", help="启动 HTTP MCP server（供云端 Agent 通过隧道或公网访问）")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--token", default=None, help="访问令牌（默认读 THS_MCP_TOKEN；为空则不限）")
    return parser


def _parse_params(items: list[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for item in items:
        if "=" not in item:
            raise ThsError(f"--param 需为 K=V: {item!r}")
        k, v = item.split("=", 1)
        out[k] = v
    return out


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.cmd == "mcp":
        return run_mcp_server()
    if args.cmd == "mcp-http":
        return run_http_mcp(args.host, args.port, args.token)
    try:
        if args.cmd == "search":
            result = field_search(args.keyword, args.limit)
        elif args.cmd == "table":
            result = table_query(
                data_ids=_split_list(args.ids),
                codes=_split_list(args.codes),
                markets=_split_list(args.markets),
                sort_id=args.sort,
                sort_type="asc" if args.asc else "desc",
                page_begin=args.begin,
                page_size=args.size,
                cookie=args.cookie,
                raw=args.raw,
            )
        elif args.cmd == "wencai":
            result = wencai_select(args.query, args.num, args.cookie)
        elif args.cmd == "events":
            result = stock_events(args.code, args.market, args.cookie)
        elif args.cmd == "specific":
            result = specific_query(
                index_ids=_split_list(args.ids),
                codes=_split_list(args.codes),
                values=_split_list(args.values),
                selector_type=args.selector_type,
                time_type=args.time_type,
                timestamp=args.timestamp,
                attributes=json.loads(args.attr) if args.attr else None,
                page_begin=args.begin,
                page_size=args.size,
                source_id=args.source_id,
                cookie=args.cookie,
                raw=args.raw,
            )
        elif args.cmd == "interval":
            result = interval_query(
                index_ids=_split_list(args.ids),
                codes=_split_list(args.codes),
                time_type=args.time_type,
                start=args.start,
                end=args.end,
                offset=args.offset,
                attributes=json.loads(args.attr) if args.attr else None,
                source_id=args.source_id,
                cookie=args.cookie,
                raw=args.raw,
            )
        elif args.cmd == "get":
            result = fuyao_get(args.endpoint, _parse_params(args.param), args.cookie)
        elif args.cmd == "babel":
            result = babel_query(_split_list(args.codes), _split_list([args.headers]), args.cookie)
        elif args.cmd == "cookie-from-session":
            cookie = cookie_from_session(args.userid, args.sessionid, args.expires)
            if args.save:
                Path(args.save).write_text(cookie, encoding="utf-8")
                result = {"saved": str(Path(args.save).resolve()), "length": len(cookie), "cookie_preview": cookie[:12] + "..."}
            else:
                result = cookie
        elif args.cmd == "catalog":
            result = _catalog()
        else:  # pragma: no cover
            raise ThsError(f"未知命令: {args.cmd}")
        if isinstance(result, str):
            print(result)
        elif args.compact or os.environ.get("THS_COMPACT", "") in ("1", "true", "TRUE"):
            print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
        else:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except ThsHttpError as exc:
        print(f"HTTP {exc.status}: {exc.body[:1200]}", file=sys.stderr)
        return 2
    except (ThsError, KeyError, ValueError) as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
