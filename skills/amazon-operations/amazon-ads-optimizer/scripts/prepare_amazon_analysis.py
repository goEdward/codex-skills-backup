#!/usr/bin/env python3
"""Prepare Amazon Ads Excel data for Codex/GPT optimization review."""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import re
import sys
import tempfile
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterable

from openpyxl import load_workbook


SKILL_DIR = Path(__file__).resolve().parents[1]
LOCAL_PRODUCT_DB = SKILL_DIR / "references" / "products.json"
REPORT_CONTRACT = SKILL_DIR / "references" / "report_contract.md"

REQUIRED_AD_COLUMNS = ["用户搜索词", "广告订单量", "广告花费", "广告点击量"]
AD_GROUP_COLUMNS = ["广告组", "广告组名称", "广告组名", "Ad Group", "Ad group", "Ad Group Name"]
CAMPAIGN_COLUMNS = ["所在广告活动", "Campaign", "Campaign Name", "Campaign name"]
MATCH_TYPE_COLUMNS = ["匹配类型", "Match Type", "Match type"]
DATE_COLUMNS = ["日期", "开始日期", "结束日期", "日期/合计", "Date", "Start Date", "End Date"]
PRODUCT_IDENTIFIER_COLUMN_HINTS = [
    "asin",
    "sku",
    "fnsku",
    "msku",
    "product key",
    "产品key",
    "商品编码",
    "商品asin",
    "广告商品asin",
    "父asin",
    "子asin",
]
PRODUCT_CONTEXT_COLUMNS = [
    *CAMPAIGN_COLUMNS,
    *AD_GROUP_COLUMNS,
    "用户搜索词",
    "Search Term",
    "Customer Search Term",
    "搜索词",
    "关键词",
    "Keyword",
]
KNOWN_AD_COLUMNS = {
    "用户搜索词",
    "广告订单量",
    "广告花费",
    "广告点击量",
    "广告转化率",
    "ACoS",
    "CPC",
    "匹配类型",
    "所在广告活动",
    "广告组",
    "广告组名称",
    "广告组名",
    "活动类型",
    "日期",
    "广告曝光量",
    "广告销售额",
    "广告笔单价",
    "ROAS",
    "用户搜索词翻译",
}

PRODUCT_IMPORTANT_COLUMNS = [
    "日期/合计",
    "销量",
    "销售额",
    "净销售额",
    "订单量",
    "退款量",
    "退款率",
    "退货量",
    "退货率",
    "价格",
    "平均售价",
    "Sessions",
    "PV",
    "BuyBox赢得率",
    "转化率",
    "大类目排名",
    "小类目排名",
    "评分数",
    "星级评分",
    "广告点击量",
    "广告销售额",
    "广告花费",
    "广告订单量",
    "ACoS",
    "广告曝光量",
    "CPC",
    "广告点击率",
    "ROAS",
    "ACoAS",
    "ASoAS",
    "广告订单量占比",
    "广告转化率",
    "本产品广告销售额",
    "本产品广告订单量",
    "总收入",
    "总支出",
    "毛利润",
    "毛利率",
    "ROI",
    "FBA可售",
]

PRODUCT_ADDITIVE_COLUMNS = {
    "销量",
    "销售额",
    "净销售额",
    "订单量",
    "销量-B2B",
    "订单量-B2B",
    "销售额-B2B",
    "退款量",
    "退货量",
    "换货量",
    "测评订单量",
    "测评销售额",
    "促销销量",
    "促销订单量",
    "促销销售额",
    "Sessions",
    "PV",
    "Sessions-B2B",
    "PV-B2B",
    "UnitOrdered-B2B",
    "广告点击量",
    "广告销售额",
    "广告花费",
    "广告订单量",
    "广告曝光量",
    "本产品广告销售额",
    "本产品广告订单量",
    "总收入",
    "总支出",
    "毛利润",
    "累计好评数",
    "累计中查评数",
    "新增好评数",
    "新增中查评数",
}


def normalize_header(value: Any) -> str:
    return "" if value is None else str(value).strip()


def default_product_db() -> Path:
    override = os.environ.get("AMAZON_ADS_PRODUCT_DB")
    if override:
        return Path(override).expanduser()
    return LOCAL_PRODUCT_DB


def json_default(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def clean_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value).strip()


def first_text(record: dict[str, Any], columns: list[str]) -> str:
    for column in columns:
        value = clean_text(record.get(column))
        if value:
            return value
    return ""


def columns_present(headers: list[str], candidates: list[str]) -> list[str]:
    header_set = set(headers)
    return [column for column in candidates if column in header_set]


def extract_filename_date_range(path: Path | None) -> dict[str, Any] | None:
    if path is None:
        return None
    date_pattern = r"20\d{2}[-_]\d{2}[-_]\d{2}"
    match = re.search(rf"({date_pattern}).*?({date_pattern})", path.name)
    if not match:
        return None
    start, end = (item.replace("_", "-") for item in match.groups())
    return {"start": start, "end": end, "source": "filename", "file": path.name}


def parse_number(value: Any) -> float:
    if value is None:
        return 0.0
    if isinstance(value, bool):
        return float(value)
    if isinstance(value, (int, float)):
        if isinstance(value, float) and math.isnan(value):
            return 0.0
        return float(value)
    text = str(value).strip()
    if not text or text in {"-", "--", "N/A", "NA", "None", "null"}:
        return 0.0
    text = text.replace(",", "")
    text = re.sub(r"(?i)(US\$|USD|EUR|€|\$|￥|¥|%)", "", text)
    match = re.search(r"-?\d+(?:\.\d+)?", text)
    return float(match.group(0)) if match else 0.0


def parse_number_midpoint(value: Any) -> float:
    if value is None:
        return 0.0
    if isinstance(value, bool):
        return float(value)
    if isinstance(value, (int, float)):
        if isinstance(value, float) and math.isnan(value):
            return 0.0
        return float(value)
    text = str(value).strip()
    if not text or text in {"-", "--", "N/A", "NA", "None", "null"}:
        return 0.0
    text = text.replace(",", "")
    text = re.sub(r"(?i)(US\$|USD|EUR|€|\$|￥|¥|%)", "", text)
    numbers = [float(item) for item in re.findall(r"\d+(?:\.\d+)?", text)]
    if not numbers:
        return 0.0
    if len(numbers) == 1:
        return numbers[0]
    return sum(numbers[:2]) / 2


def maybe_int(value: float) -> int | float:
    return int(value) if abs(value - int(value)) < 1e-9 else round(value, 4)


def parse_margin_range(value: Any) -> dict[str, Any] | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    numbers = [float(item) for item in re.findall(r"\d+(?:\.\d+)?", text)]
    if not numbers:
        return {"raw": text, "min": None, "max": None, "midpoint": None}
    if len(numbers) == 1:
        minimum = maximum = numbers[0] / 100 if numbers[0] > 1 else numbers[0]
    else:
        minimum = numbers[0] / 100 if numbers[0] > 1 else numbers[0]
        maximum = numbers[1] / 100 if numbers[1] > 1 else numbers[1]
        if minimum > maximum:
            minimum, maximum = maximum, minimum
    return {
        "raw": text,
        "min": minimum,
        "max": maximum,
        "midpoint": (minimum + maximum) / 2,
    }


def profitability_context(product: dict[str, Any], args: argparse.Namespace) -> dict[str, Any]:
    aov_source = args.average_order_value if args.average_order_value is not None else product.get("average_order_value")
    margin_source = args.gross_margin_range if args.gross_margin_range is not None else product.get("gross_margin_range")
    aov = parse_number_midpoint(aov_source) if aov_source is not None else None
    margin = parse_margin_range(margin_source)
    gross_profit = None
    thresholds = None
    if aov and margin and margin.get("midpoint") is not None:
        gross_profit = aov * margin["midpoint"]
        thresholds = {
            "watch_spend": round(gross_profit * 0.3, 4),
            "strong_action_spend": round(gross_profit * 0.6, 4),
            "critical_waste_spend": round(gross_profit, 4),
        }
    return {
        "average_order_value": aov,
        "gross_margin_range": margin,
        "estimated_gross_profit_per_order": round(gross_profit, 4) if gross_profit is not None else None,
        "zero_order_spend_thresholds": thresholds,
        "note": "If AOV or gross margin is missing, spend tolerance is provisional and should use relative spend/click ranking.",
    }


def effective_target_acos(product: dict[str, Any]) -> float | None:
    source = product.get("target_acos")
    if source is None:
        return None
    value = parse_number(source)
    if value <= 0:
        return None
    return value / 100 if value > 1 else value


def compute_cvr_baseline(product: dict[str, Any], ad_data: dict[str, Any]) -> dict[str, Any]:
    db_cvr = product.get("baseline_cvr")
    if db_cvr is not None:
        value = parse_number(db_cvr)
        if value > 0:
            return {"value": value, "source": "product_db", "confidence": "high"}

    if ad_data.get("status") != "ok":
        return {"value": None, "source": "none", "confidence": "low"}

    converting_orders = 0.0
    converting_clicks = 0.0
    for term in ad_data.get("all_terms", []):
        if float(term.get("orders", 0)) > 0:
            converting_orders += float(term.get("orders", 0))
            converting_clicks += float(term.get("clicks", 0))

    if converting_clicks <= 0:
        return {"value": None, "source": "none", "confidence": "low"}

    value = converting_orders / converting_clicks
    confidence = "medium" if converting_clicks >= 100 else "low"
    return {"value": round(value, 6), "source": "ad_data_weighted_average", "confidence": confidence}


def bid_economics_for_term(
    term: dict[str, Any],
    target_acos: float | None,
    aov: float | None,
    cvr_baseline: dict[str, Any],
) -> dict[str, Any]:
    clicks = metric_float(term.get("clicks"))
    cvr = term.get("cvr")
    cpc = term.get("cpc")
    cvr_value = metric_float(cvr) if cvr is not None else None
    cpc_value = metric_float(cpc) if cpc is not None else None
    baseline_value = cvr_baseline.get("value")
    baseline_confidence = cvr_baseline.get("confidence")
    output: dict[str, Any] = {
        "max_cpc": None,
        "min_acos": None,
        "required_cvr": None,
        "cvr_health": "not_available",
        "bid_feasibility_note": "AOV, Target ACoS, CPC, or CVR missing.",
    }
    if aov and target_acos and cvr_value and clicks > 0:
        output["max_cpc"] = target_acos * aov * cvr_value
        if cpc_value is not None:
            output["min_acos"] = safe_ratio(cpc_value, aov * cvr_value)
    if aov and target_acos and cpc_value is not None:
        output["required_cvr"] = safe_ratio(cpc_value, target_acos * aov)

    if output["max_cpc"] is not None and cpc_value is not None:
        output["bid_feasibility_note"] = (
            "cpc_above_max_cpc" if cpc_value > output["max_cpc"] else "cpc_within_max_cpc"
        )

    if baseline_confidence in {"medium", "high"} and baseline_value and cvr_value is not None:
        baseline = metric_float(baseline_value)
        if baseline > 0:
            if cvr_value >= baseline:
                output["cvr_health"] = "healthy"
            elif cvr_value >= baseline * 0.5:
                output["cvr_health"] = "conversion_risk"
            else:
                output["cvr_health"] = "high_conversion_risk"
    elif baseline_confidence == "low":
        output["cvr_health"] = "skipped_low_baseline_confidence"

    return output


def pct(numerator: float, denominator: float) -> float | None:
    return numerator / denominator if denominator else None


def load_table(path: Path) -> list[dict[str, Any]]:
    suffix = path.suffix.lower()
    if suffix in {".csv", ".tsv"}:
        delimiter = "\t" if suffix == ".tsv" else ","
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.reader(handle, delimiter=delimiter)
            rows = list(reader)
        return rows_to_tables(path.name, rows)
    if suffix in {".xlsx", ".xlsm", ".xltx", ".xltm"}:
        workbook = load_workbook(path, read_only=True, data_only=True)
        tables: list[dict[str, Any]] = []
        for ws in workbook.worksheets:
            try:
                ws.reset_dimensions()
            except Exception:
                pass
            rows = [tuple(row) for row in ws.iter_rows(values_only=True)]
            tables.extend(rows_to_tables(ws.title, rows))
        return tables
    raise ValueError(f"Unsupported file type: {path}")


def rows_to_tables(sheet_name: str, rows: list[Iterable[Any]]) -> list[dict[str, Any]]:
    materialized = [tuple(row) for row in rows if any(cell is not None and str(cell).strip() for cell in row)]
    if not materialized:
        return []
    header_index = detect_header_row(materialized)
    headers = [normalize_header(cell) for cell in materialized[header_index]]
    records = []
    for row in materialized[header_index + 1 :]:
        padded = list(row) + [None] * max(0, len(headers) - len(row))
        record = {headers[i]: padded[i] for i in range(len(headers)) if headers[i]}
        if any(value is not None and str(value).strip() for value in record.values()):
            records.append(record)
    return [
        {
            "sheet": sheet_name,
            "header_row": header_index + 1,
            "headers": headers,
            "records": records,
        }
    ]


def detect_header_row(rows: list[tuple[Any, ...]]) -> int:
    best_index = 0
    best_score = -1
    for index, row in enumerate(rows[:30]):
        headers = {normalize_header(cell) for cell in row}
        required_score = sum(1 for col in REQUIRED_AD_COLUMNS if col in headers) * 10
        known_score = sum(1 for col in PRODUCT_IMPORTANT_COLUMNS if col in headers)
        ad_score = sum(1 for col in KNOWN_AD_COLUMNS if col in headers)
        score = required_score + known_score + ad_score
        if score > best_score:
            best_index = index
            best_score = score
    return best_index


def load_product_db(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    return data.get("products", [])


def text_tokens_from_files(paths: list[Path]) -> str:
    return " ".join(path.name.lower() for path in paths if path)


def text_tokens_from_identifier_columns(tables: list[dict[str, Any]]) -> str:
    tokens: list[str] = []
    for table in tables:
        for record in table.get("records", [])[:200]:
            for column, value in record.items():
                header = clean_text(column).lower()
                if any(hint in header for hint in PRODUCT_IDENTIFIER_COLUMN_HINTS):
                    text = clean_text(value)
                    if text:
                        tokens.append(text.lower())
    return " ".join(tokens)


def text_tokens_from_product_context(tables: list[dict[str, Any]]) -> str:
    tokens: list[str] = []
    context_columns = {column.lower() for column in PRODUCT_CONTEXT_COLUMNS}
    for table in tables:
        for record in table.get("records", [])[:1000]:
            for column in PRODUCT_CONTEXT_COLUMNS:
                text = clean_text(record.get(column))
                if text:
                    tokens.append(text.lower())
            for column, value in record.items():
                if clean_text(column).lower() in context_columns:
                    continue
                header = clean_text(column).lower()
                if "campaign" in header or "广告活动" in header or "广告组" in header:
                    text = clean_text(value)
                    if text:
                        tokens.append(text.lower())
    return " ".join(tokens)


def product_match_terms(product: dict[str, Any]) -> list[tuple[str, int]]:
    weighted_terms: list[tuple[str, int]] = []
    strong_values = [
        product.get("key"),
        product.get("asin"),
        product.get("sku"),
        *product.get("aliases", []),
    ]
    for value in strong_values:
        text = clean_text(value).lower()
        if text:
            weighted_terms.append((text, 6))

    for value in [product.get("core_category"), product.get("title")]:
        text = clean_text(value).lower()
        if text and len(text) >= 8:
            weighted_terms.append((text, 3))

    for value in product.get("key_attributes", [])[:12]:
        text = clean_text(value).lower()
        if len(text) >= 5 and not re.fullmatch(r"\d+(?:\.\d+)?", text):
            weighted_terms.append((text, 2))

    compacted: dict[str, int] = {}
    for term, weight in weighted_terms:
        compacted[term] = max(compacted.get(term, 0), weight)
    return sorted(compacted.items(), key=lambda item: (-item[1], -len(item[0]), item[0]))


def score_product_context_match(product: dict[str, Any], context_text: str) -> dict[str, Any]:
    if not context_text:
        return {"score": 0, "matched_terms": []}
    matched_terms = []
    score = 0
    for term, weight in product_match_terms(product):
        if term and term in context_text:
            score += weight
            matched_terms.append({"term": term, "weight": weight})
    return {"score": score, "matched_terms": matched_terms[:8]}


def match_products(
    products: list[dict[str, Any]],
    file_paths: list[Path],
    explicit_key: str | None = None,
    explicit_asin: str | None = None,
    table_identifier_text: str = "",
    product_context_text: str = "",
) -> dict[str, Any]:
    if explicit_key or explicit_asin:
        wanted = (explicit_key or explicit_asin or "").lower()
        matches = [
            product
            for product in products
            if wanted
            in [
                str(product.get("key", "")).lower(),
                str(product.get("asin", "")).lower(),
                str(product.get("sku", "")).lower(),
            ]
            or wanted in [str(alias).lower() for alias in product.get("aliases", [])]
        ]
    else:
        filename_text = text_tokens_from_files(file_paths)
        identifier_text = table_identifier_text.lower()
        context_text = product_context_text.lower()
        haystack = " ".join([filename_text, identifier_text, context_text]).strip()
        asins = set(re.findall(r"b0[a-z0-9]{8}", haystack, flags=re.I))
        matches = []
        scored_context_matches: list[tuple[int, dict[str, Any], list[dict[str, Any]]]] = []
        for product in products:
            identifiers = [
                product.get("key"),
                product.get("asin"),
                product.get("sku"),
                *product.get("aliases", []),
            ]
            identifiers = [str(item).lower() for item in identifiers if item]
            if any(identifier and identifier in f"{filename_text} {identifier_text}" for identifier in identifiers):
                matches.append(product)
                continue
            asin = str(product.get("asin", "")).lower()
            if asin and asin in asins:
                matches.append(product)
                continue
            context_match = score_product_context_match(product, context_text)
            if context_match["score"] >= 6:
                scored_context_matches.append((context_match["score"], product, context_match["matched_terms"]))
        if not matches and scored_context_matches:
            top_score = max(score for score, _product, _terms in scored_context_matches)
            matches = [
                product
                for score, product, _terms in scored_context_matches
                if score == top_score
            ]
    unique = []
    seen = set()
    for product in matches:
        key = product.get("key") or product.get("asin")
        if key not in seen:
            seen.add(key)
            unique.append(product)
    status = "none"
    if len(unique) == 1:
        status = "matched"
    elif len(unique) > 1:
        status = "multiple"
    matched_product = unique[0] if len(unique) == 1 else None
    matched_identity = product_identity(matched_product) if matched_product else None
    candidate_identities = [product_identity(product) for product in unique]
    return {
        "status": status,
        "matched_product": matched_product,
        "matched_identity": matched_identity,
        "candidate_keys": [product.get("key") for product in unique],
        "candidate_identities": candidate_identities,
        "confirmation_required": status != "matched",
        "confirmation_message": product_match_message(status, matched_identity, candidate_identities),
    }


def apply_product_overrides(product: dict[str, Any], args: argparse.Namespace) -> dict[str, Any]:
    effective = dict(product)
    if args.marketplace is not None:
        effective["marketplace_default"] = args.marketplace
    if args.target_acos is not None:
        effective["target_acos"] = args.target_acos
    if args.average_order_value is not None:
        effective["average_order_value"] = args.average_order_value
    if args.gross_margin_range is not None:
        effective["gross_margin_range"] = args.gross_margin_range
    return effective


def product_identity(product: dict[str, Any] | None) -> dict[str, Any]:
    if not product:
        return {}
    return {
        "key": product.get("key"),
        "asin": product.get("asin"),
        "sku": product.get("sku"),
        "marketplace": product.get("marketplace_default"),
        "target_acos": product.get("target_acos"),
        "average_order_value": product.get("average_order_value"),
        "gross_margin_range": product.get("gross_margin_range"),
        "baseline_cvr": product.get("baseline_cvr"),
        "title": product.get("title"),
        "core_category": product.get("core_category"),
        "aliases": product.get("aliases", [])[:8],
    }


def product_match_message(
    status: str,
    matched_identity: dict[str, Any] | None,
    candidate_identities: list[dict[str, Any]],
) -> str:
    if status == "matched" and matched_identity:
        return (
            "已匹配产品，请先向用户展示确认："
            f"ASIN={matched_identity.get('asin') or 'N/A'}；"
            f"产品key={matched_identity.get('key') or 'N/A'}；"
            f"中文/原文名称={matched_identity.get('title') or 'N/A'}；"
            f"目标ACoS={matched_identity.get('target_acos') or 'N/A'}；"
            f"售价/AOV={matched_identity.get('average_order_value') or 'N/A'}；"
            f"毛利率={matched_identity.get('gross_margin_range') or 'N/A'}。"
        )
    if status == "multiple":
        compact = [
            {
                "asin": item.get("asin"),
                "key": item.get("key"),
                "title": item.get("title"),
                "target_acos": item.get("target_acos"),
                "average_order_value": item.get("average_order_value"),
                "gross_margin_range": item.get("gross_margin_range"),
            }
            for item in candidate_identities
        ]
        return f"匹配到多个可能产品，请立即停止并让用户选择后再继续：{compact}"
    return "未匹配到产品，请立即停止并让用户提供产品ASIN、标题、卖点、兼容性、Target ACoS等信息后再继续。"


def missing_required_columns_message(file_label: str, ad_data: dict[str, Any]) -> str:
    required = ad_data.get("required_columns") or REQUIRED_AD_COLUMNS
    available_headers = ad_data.get("available_headers") or []
    preview_chunks: list[str] = []
    for headers in available_headers[:3]:
        if isinstance(headers, list) and headers:
            preview_chunks.append("、".join(str(column) for column in headers[:12]))
        else:
            preview_chunks.append("N/A")
    preview = "；".join(preview_chunks) if preview_chunks else "N/A"
    return (
        f"{file_label}缺少必要列：{'、'.join(required)}。"
        f"已识别表头：{preview}。"
        "请先重新导出或修正列映射后再继续。"
    )


def new_metric_bucket(search_term: str = "") -> dict[str, Any]:
    return {
        "search_term": search_term,
        "orders": 0.0,
        "spend": 0.0,
        "clicks": 0.0,
        "impressions": 0.0,
        "ad_sales": 0.0,
        "sales_available": False,
        "rows": 0,
        "campaigns": set(),
        "ad_groups": set(),
        "match_types": set(),
        "campaign_types": set(),
        "date_values": set(),
        "translations_seen": set(),
    }


def add_record_to_bucket(bucket: dict[str, Any], record: dict[str, Any]) -> None:
    orders = parse_number(record.get("广告订单量"))
    spend = parse_number(record.get("广告花费"))
    clicks = parse_number(record.get("广告点击量"))
    impressions = parse_number(record.get("广告曝光量"))
    bucket["orders"] += orders
    bucket["spend"] += spend
    bucket["clicks"] += clicks
    bucket["impressions"] += impressions
    if "广告销售额" in record:
        bucket["ad_sales"] += parse_number(record.get("广告销售额"))
        bucket["sales_available"] = True
    elif "广告笔单价" in record:
        bucket["ad_sales"] += parse_number(record.get("广告笔单价")) * orders
        bucket["sales_available"] = True
    for source, key in [
        ("所在广告活动", "campaigns"),
        ("匹配类型", "match_types"),
        ("活动类型", "campaign_types"),
        ("用户搜索词翻译", "translations_seen"),
    ]:
        value = clean_text(record.get(source))
        if value:
            bucket[key].add(value)
    ad_group = first_text(record, AD_GROUP_COLUMNS)
    if ad_group:
        bucket["ad_groups"].add(ad_group)
    date_value = first_text(record, DATE_COLUMNS)
    if date_value:
        bucket["date_values"].add(date_value)
    bucket["rows"] += 1


def metrics_from_bucket(bucket: dict[str, Any], extra: dict[str, Any] | None = None) -> dict[str, Any]:
    sales = bucket["ad_sales"] if bucket["sales_available"] else None
    cvr = pct(bucket["orders"], bucket["clicks"])
    cpc = pct(bucket["spend"], bucket["clicks"])
    acos = pct(bucket["spend"], sales) if sales is not None else None
    roas = pct(sales, bucket["spend"]) if sales is not None else None
    item = {
        "search_term": bucket["search_term"],
        "orders": maybe_int(bucket["orders"]),
        "spend": round(bucket["spend"], 4),
        "clicks": maybe_int(bucket["clicks"]),
        "impressions": maybe_int(bucket["impressions"]),
        "ad_sales": round(sales, 4) if sales is not None else None,
        "cvr": cvr,
        "cpc": cpc,
        "acos": acos,
        "roas": roas,
        "classification": "converting"
        if bucket["orders"] > 0
        else "click_only"
        if bucket["clicks"] > 0
        else "no_click",
        "rows_aggregated": bucket["rows"],
        "campaigns": sorted(bucket["campaigns"]),
        "ad_groups": sorted(bucket["ad_groups"]),
        "match_types": sorted(bucket["match_types"]),
        "campaign_types": sorted(bucket["campaign_types"]),
        "date_values_seen": sorted(bucket["date_values"])[:5],
        "translations_seen_reference_only": sorted(bucket["translations_seen"])[:3],
    }
    if extra:
        item.update(extra)
    return item


def sort_terms(terms: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(terms, key=lambda term: (-float(term["orders"]), -float(term["spend"]), term["search_term"]))


def aggregate_ad_data(tables: list[dict[str, Any]]) -> dict[str, Any]:
    ad_tables = [
        table
        for table in tables
        if all(col in table["headers"] for col in REQUIRED_AD_COLUMNS)
    ]
    if not ad_tables:
        return {
            "status": "missing_required_columns",
            "required_columns": REQUIRED_AD_COLUMNS,
            "available_headers": [table["headers"] for table in tables],
        }

    grouped: dict[str, dict[str, Any]] = defaultdict(new_metric_bucket)
    ad_group_columns = sorted({column for table in ad_tables for column in columns_present(table["headers"], AD_GROUP_COLUMNS)})
    date_columns = sorted({column for table in ad_tables for column in columns_present(table["headers"], DATE_COLUMNS)})

    total_rows = 0
    for table in ad_tables:
        for record in table["records"]:
            term = clean_text(record.get("用户搜索词"))
            if not term:
                continue
            total_rows += 1
            bucket = grouped[term]
            bucket["search_term"] = term
            add_record_to_bucket(bucket, record)

    terms = [metrics_from_bucket(bucket) for bucket in grouped.values()]

    converting = sorted(
        [term for term in terms if term["classification"] == "converting"],
        key=lambda term: (-float(term["orders"]), -float(term["spend"]), term["search_term"]),
    )
    click_only = sorted(
        [term for term in terms if term["classification"] == "click_only"],
        key=lambda term: (-float(term["spend"]), -float(term["clicks"]), term["search_term"]),
    )

    return {
        "status": "ok",
        "source_rows": total_rows,
        "unique_search_terms": len(terms),
        "ad_group_columns_found": ad_group_columns,
        "date_columns_found": date_columns,
        "converting_count": len(converting),
        "click_only_count": len(click_only),
        "top_converting_terms": converting[:50],
        "top_click_only_terms": click_only[:50],
        "all_terms": sort_terms(terms),
    }


def aggregate_terms_by_dimension(
    tables: list[dict[str, Any]],
    dimension_columns: list[str],
    dimension_name: str,
) -> dict[str, Any]:
    ad_tables = [
        table
        for table in tables
        if all(col in table["headers"] for col in REQUIRED_AD_COLUMNS)
    ]
    found_columns = sorted({column for table in ad_tables for column in columns_present(table["headers"], dimension_columns)})
    if not ad_tables:
        return {"status": "missing_required_columns", "required_columns": REQUIRED_AD_COLUMNS}
    if not found_columns:
        return {"status": "not_available", "dimension": dimension_name, "columns_found": []}

    grouped: dict[tuple[str, str], dict[str, Any]] = defaultdict(new_metric_bucket)
    for table in ad_tables:
        for record in table["records"]:
            term = clean_text(record.get("用户搜索词"))
            dimension = first_text(record, dimension_columns)
            if not term or not dimension:
                continue
            bucket = grouped[(term, dimension)]
            bucket["search_term"] = term
            add_record_to_bucket(bucket, record)

    terms = []
    for (term, dimension), bucket in grouped.items():
        terms.append(metrics_from_bucket(bucket, {dimension_name: dimension}))
    return {
        "status": "ok",
        "dimension": dimension_name,
        "columns_found": found_columns,
        "unique_pairs": len(terms),
        "top_pairs": sort_terms(terms)[:80],
        "all_pairs": sort_terms(terms),
    }


def find_ad_group_conflicts(ad_group_data: dict[str, Any]) -> list[dict[str, Any]]:
    if ad_group_data.get("status") != "ok":
        return []
    by_term: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in ad_group_data.get("all_pairs", []):
        by_term[item["search_term"]].append(item)

    conflicts = []
    for term, items in by_term.items():
        good = [
            item for item in items
            if float(item.get("orders") or 0) > 0
        ]
        weak = [
            item for item in items
            if float(item.get("orders") or 0) == 0
            and float(item.get("clicks") or 0) > 0
            and float(item.get("spend") or 0) > 0
        ]
        if not good or not weak:
            continue
        weak_sorted = sorted(weak, key=lambda item: (-float(item.get("spend") or 0), -float(item.get("clicks") or 0)))[:5]
        good_sorted = sorted(good, key=lambda item: (-float(item.get("orders") or 0), float(item.get("acos") or 999)))[:5]
        conflicts.append(
            {
                "search_term": term,
                "good_ad_groups": [
                    {
                        "ad_group": item.get("ad_group"),
                        "orders": item.get("orders"),
                        "spend": item.get("spend"),
                        "acos": item.get("acos"),
                        "cvr": item.get("cvr"),
                    }
                    for item in good_sorted
                ],
                "weak_ad_groups": [
                    {
                        "ad_group": item.get("ad_group"),
                        "spend": item.get("spend"),
                        "clicks": item.get("clicks"),
                        "cpc": item.get("cpc"),
                    }
                    for item in weak_sorted
                ],
                "recommendation_hint": "Do not make a broad/global negative from this term; keep or scale the good ad group and review bid or negative exact only in weak ad groups.",
                "weak_spend": round(sum(float(item.get("spend") or 0) for item in weak), 4),
                "good_orders": sum(float(item.get("orders") or 0) for item in good),
            }
        )
    return sorted(conflicts, key=lambda item: (-item["weak_spend"], -item["good_orders"], item["search_term"]))[:30]


def term_map(ad_data: dict[str, Any]) -> dict[str, dict[str, Any]]:
    if ad_data.get("status") != "ok":
        return {}
    return {item["search_term"]: item for item in ad_data.get("all_terms", [])}


def compare_periods(baseline_data: dict[str, Any], recent_data: dict[str, Any]) -> dict[str, Any]:
    baseline = term_map(baseline_data)
    recent = term_map(recent_data)
    if not baseline or not recent:
        return {"status": "not_available", "reason": "One or both periods have no usable ad data."}

    rows = []
    for term in sorted(set(baseline) | set(recent)):
        old = baseline.get(term, {})
        new = recent.get(term, {})
        old_orders = float(old.get("orders") or 0)
        new_orders = float(new.get("orders") or 0)
        old_clicks = float(old.get("clicks") or 0)
        new_clicks = float(new.get("clicks") or 0)
        old_spend = float(old.get("spend") or 0)
        new_spend = float(new.get("spend") or 0)
        old_acos = old.get("acos")
        new_acos = new.get("acos")
        old_cvr = old.get("cvr")
        new_cvr = new.get("cvr")
        category = "mixed_or_low_signal"
        if old_orders > 0 and new_orders > 0:
            category = "consistently_converting"
            if old_acos is not None and new_acos is not None and float(new_acos) > float(old_acos) * 1.5:
                category = "recent_efficiency_decline"
        elif old_orders > 0 and new_orders == 0 and (new_clicks >= 3 or new_spend > 0):
            category = "historically_good_recently_weak"
        elif old_orders == 0 and new_orders > 0:
            category = "recently_improved"
        elif old_orders == 0 and new_orders == 0 and (old_clicks + new_clicks) > 0:
            category = "consistently_click_only"
        rows.append(
            {
                "search_term": term,
                "category": category,
                "baseline": {
                    "orders": old.get("orders", 0),
                    "spend": old.get("spend", 0),
                    "clicks": old.get("clicks", 0),
                    "acos": old_acos,
                    "cvr": old_cvr,
                },
                "recent": {
                    "orders": new.get("orders", 0),
                    "spend": new.get("spend", 0),
                    "clicks": new.get("clicks", 0),
                    "acos": new_acos,
                    "cvr": new_cvr,
                },
                "recent_spend": new_spend,
                "recent_clicks": new_clicks,
                "baseline_orders": old_orders,
                "recent_orders": new_orders,
            }
        )

    def top(category: str, limit: int = 20) -> list[dict[str, Any]]:
        candidates = [row for row in rows if row["category"] == category]
        return sorted(candidates, key=lambda row: (-row["recent_spend"], -row["recent_clicks"], row["search_term"]))[:limit]

    return {
        "status": "ok",
        "terms_compared": len(rows),
        "categories": {
            "historically_good_recently_weak": top("historically_good_recently_weak"),
            "recent_efficiency_decline": top("recent_efficiency_decline"),
            "recently_improved": top("recently_improved"),
            "consistently_converting": top("consistently_converting"),
            "consistently_click_only": top("consistently_click_only"),
        },
        "decision_rule": "When a term was historically good but recently weak, prefer bid/budget/listing diagnostics before adding negatives. Use negatives more confidently when both periods are consistently click-only or semantically mismatched.",
    }


def summarize_product_dashboard(tables: list[dict[str, Any]]) -> dict[str, Any]:
    if not tables:
        return {"status": "not_supplied"}

    summaries = []
    for table in tables:
        records = table["records"]
        headers = set(table["headers"])
        important = [column for column in PRODUCT_IMPORTANT_COLUMNS if column in headers]
        totals: dict[str, float] = {}
        latest: dict[str, Any] = {}
        recent_rows = []
        date_values = []

        for record in records:
            label = clean_text(record.get("日期/合计"))
            if label:
                date_values.append(label)
            for column in PRODUCT_ADDITIVE_COLUMNS:
                if column in record:
                    totals[column] = totals.get(column, 0.0) + parse_number(record.get(column))
            compact = {column: record.get(column) for column in important if column in record}
            if any(value not in (None, "") for value in compact.values()):
                latest = compact
                recent_rows.append(compact)

        derived = {}
        if totals.get("Sessions"):
            derived["period_order_conversion_rate"] = pct(totals.get("订单量", 0.0), totals["Sessions"])
        if totals.get("广告点击量"):
            derived["period_ad_conversion_rate"] = pct(totals.get("广告订单量", 0.0), totals["广告点击量"])
            derived["period_cpc"] = pct(totals.get("广告花费", 0.0), totals["广告点击量"])
        if totals.get("广告销售额"):
            derived["period_acos"] = pct(totals.get("广告花费", 0.0), totals["广告销售额"])
        if totals.get("广告花费"):
            derived["period_roas"] = pct(totals.get("广告销售额", 0.0), totals["广告花费"])
        if totals.get("销售额"):
            derived["period_acoas_ad_spend_to_total_sales"] = pct(totals.get("广告花费", 0.0), totals["销售额"])
            derived["period_ad_sales_share"] = pct(totals.get("广告销售额", 0.0), totals["销售额"])

        summaries.append(
            {
                "sheet": table["sheet"],
                "headers_found": table["headers"],
                "row_count": len(records),
                "important_columns_found": important,
                "date_range_observed": [date_values[0], date_values[-1]] if date_values else None,
                "period_totals_for_additive_columns": {k: round(v, 4) for k, v in sorted(totals.items())},
                "derived_period_metrics": derived,
                "latest_observed_row": latest,
                "recent_rows": recent_rows[-7:],
            }
        )
    return {"status": "ok", "sheets": summaries}


def build_prompt(output_dir: Path, package_path: Path) -> None:
    contract = REPORT_CONTRACT.read_text(encoding="utf-8")
    package = json.loads(package_path.read_text(encoding="utf-8"))
    product_match = package.get("product_match", {})
    matched_identity = product_match.get("matched_identity") or {}
    campaign_candidates = package.get("candidate_actions", {}).get("campaign_action_candidates", []) or []
    campaign_table = ""
    if campaign_candidates:
        def fmt_value(value: Any, kind: str = "text") -> str:
            if value is None or value == "":
                return "N/A"
            if kind == "money":
                try:
                    return f"{float(value):.2f}"
                except (TypeError, ValueError):
                    return str(value)
            if kind == "percent":
                try:
                    number = float(value)
                    return f"{number * 100:.2f}%" if number <= 1 else f"{number:.2f}%"
                except (TypeError, ValueError):
                    return str(value)
            try:
                if isinstance(value, float):
                    return f"{value:.2f}"
            except Exception:
                pass
            return str(value)

        table_lines = [
            "### Prebuilt Campaign Suggestion Table",
            "| 广告活动 | 广告组范围 | Search Term | Spend | Clicks | Orders | ACoS | CVR | 建议动作 | 建议幅度 | 置信度 |",
            "|---|---|---:|---:|---:|---:|---:|---:|---|---|---|",
        ]
        for row in campaign_candidates[:10]:
            table_lines.append(
                "| "
                + " | ".join(
                    [
                        str(row.get("campaign") or "N/A"),
                        str(row.get("ad_group_scope") or "广告活动级"),
                        str(row.get("search_term") or "N/A"),
                        fmt_value(row.get("spend"), "money"),
                        fmt_value(row.get("clicks")),
                        fmt_value(row.get("orders")),
                        fmt_value(row.get("acos"), "percent"),
                        fmt_value(row.get("cvr"), "percent"),
                        str(row.get("recommended_action") or "N/A"),
                        str(row.get("suggested_bid_change") or "N/A"),
                        str(row.get("confidence") or "N/A"),
                    ]
                )
                + " |"
            )
        campaign_table = "\n" + "\n".join(table_lines) + "\n"
    opening_confirmation = ""
    if product_match.get("status") == "matched" and matched_identity:
        opening_confirmation = (
            "\n- Start the final response with exactly this standalone line before Section 1, "
            "and do not repeat this confirmation in Section 3:\n"
            f"  `产品匹配确认：ASIN {matched_identity.get('asin') or 'N/A'}；"
            f"产品key {matched_identity.get('key') or 'N/A'}；"
            f"产品标题 {matched_identity.get('title') or 'N/A'}；"
            f"目标 ACoS {matched_identity.get('target_acos') or 'N/A'}；"
            f"AOV {matched_identity.get('average_order_value') or 'N/A'}；"
            f"毛利率 {matched_identity.get('gross_margin_range') or 'N/A'}。`\n"
        )
    stop_checks = [
        (
            '- **STOP CHECK**: If `ad_data.status` is `"missing_required_columns"`, '
            "do NOT generate the report. Stop and ask the user to re-export the ad report "
            "or map the required columns first."
        ),
    ]
    if package.get("baseline_ad_data") is not None:
        stop_checks.append(
            (
                '- **STOP CHECK**: If `baseline_ad_data.status` is `"missing_required_columns"`, '
                "do NOT silently fall back to single-period analysis. Stop and ask the user to fix "
                "the baseline report before continuing."
            )
        )
    if product_match.get("status") == "none":
        stop_checks.append(
            (
                '- **STOP CHECK**: If `product_match.status` is `"none"` and no product facts were '
                "provided by the user, do NOT generate the report. Stop and ask for product title, "
                "bullets, compatibility, and other relevant product facts."
            )
        )
    elif product_match.get("status") == "multiple":
        stop_checks.append(
            (
                '- **STOP CHECK**: If `product_match.status` is `"multiple"`, do NOT generate the '
                "report. Stop and ask the user to choose one product candidate."
            )
        )
    stop_checks_text = "\n".join(stop_checks)
    prompt = f"""{contract}

## Task

Read `{package_path.name}` from this analysis directory and produce the required five-section Amazon Ads optimization report.

Important:
{stop_checks_text}
{opening_confirmation.rstrip()}
- Follow the contract above; treat `analysis_package.json` as the source of truth.
- If `candidate_actions.campaign_action_candidates` has rows, Section 3 must copy the prebuilt campaign table below before its short bullets. Do not omit or move this block.
{campaign_table.rstrip()}
"""
    (output_dir / "analysis_prompt.md").write_text(prompt, encoding="utf-8")


def write_search_term_files(output_dir: Path, ad_data: dict[str, Any], prefix: str = "search_terms_aggregated") -> dict[str, str] | None:
    if ad_data.get("status") != "ok":
        return None
    all_terms = ad_data.get("all_terms", [])
    if not all_terms:
        return None

    jsonl_path = output_dir / f"{prefix}.jsonl"
    csv_path = output_dir / f"{prefix}.csv"
    csv_fields = [
        "search_term",
        "classification",
        "orders",
        "spend",
        "clicks",
        "impressions",
        "ad_sales",
        "cvr",
        "cpc",
        "acos",
        "roas",
        "max_cpc",
        "min_acos",
        "required_cvr",
        "cvr_health",
        "bid_feasibility_note",
        "rows_aggregated",
        "campaigns",
        "ad_groups",
        "match_types",
        "campaign_types",
    ]

    with jsonl_path.open("w", encoding="utf-8") as handle:
        for term in all_terms:
            handle.write(json.dumps(term, ensure_ascii=False, default=json_default) + "\n")

    with csv_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=csv_fields)
        writer.writeheader()
        for term in all_terms:
            row = {}
            for field in csv_fields:
                value = term.get(field)
                if value is None and field in {
                    "max_cpc",
                    "min_acos",
                    "required_cvr",
                    "cvr_health",
                    "bid_feasibility_note",
                }:
                    value = (term.get("bid_economics") or {}).get(field)
                if isinstance(value, list):
                    value = "; ".join(str(item) for item in value)
                row[field] = value
            writer.writerow(row)

    return {
        "jsonl": str(jsonl_path),
        "csv": str(csv_path),
    }


def write_dimension_files(
    output_dir: Path,
    dimension_data: dict[str, Any],
    prefix: str,
    dimension_name: str,
) -> dict[str, str] | None:
    if dimension_data.get("status") != "ok":
        return None
    all_pairs = dimension_data.get("all_pairs", [])
    if not all_pairs:
        return None

    jsonl_path = output_dir / f"{prefix}.jsonl"
    csv_path = output_dir / f"{prefix}.csv"
    csv_fields = [
        "search_term",
        dimension_name,
        "classification",
        "orders",
        "spend",
        "clicks",
        "impressions",
        "ad_sales",
        "cvr",
        "cpc",
        "acos",
        "roas",
        "rows_aggregated",
        "campaigns",
        "match_types",
        "campaign_types",
    ]

    with jsonl_path.open("w", encoding="utf-8") as handle:
        for item in all_pairs:
            handle.write(json.dumps(item, ensure_ascii=False, default=json_default) + "\n")

    with csv_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=csv_fields)
        writer.writeheader()
        for item in all_pairs:
            row = {}
            for field in csv_fields:
                value = item.get(field)
                if isinstance(value, list):
                    value = "; ".join(str(part) for part in value)
                row[field] = value
            writer.writerow(row)

    return {
        "jsonl": str(jsonl_path),
        "csv": str(csv_path),
    }


def enrich_ad_data_with_bid_economics(
    ad_data: dict[str, Any] | None,
    target_acos: float | None,
    aov: float | None,
    cvr_baseline: dict[str, Any],
) -> None:
    if not ad_data or ad_data.get("status") != "ok":
        return
    for term in ad_data.get("all_terms", []):
        term["bid_economics"] = bid_economics_for_term(term, target_acos, aov, cvr_baseline)
    ad_data["top_converting_terms"] = [
        term for term in ad_data.get("all_terms", []) if term.get("classification") == "converting"
    ][:50]
    ad_data["top_click_only_terms"] = [
        term for term in ad_data.get("all_terms", []) if term.get("classification") == "click_only"
    ][:50]


def compact_ad_data_for_package(ad_data: dict[str, Any]) -> dict[str, Any]:
    if ad_data.get("status") != "ok":
        return ad_data
    return {
        key: value
        for key, value in ad_data.items()
        if key != "all_terms"
    } | {
        "top_converting_terms": ad_data.get("top_converting_terms", [])[:30],
        "top_click_only_terms": ad_data.get("top_click_only_terms", [])[:60],
        "full_terms_note": "Full aggregated search terms are stored outside this compact JSON in search_terms_aggregated.csv and search_terms_aggregated.jsonl.",
    }


def compact_dimension_for_package(dimension_data: dict[str, Any], conflict_terms: list[dict[str, Any]]) -> dict[str, Any]:
    if dimension_data.get("status") != "ok":
        return dimension_data
    return {
        key: value
        for key, value in dimension_data.items()
        if key != "all_pairs"
    } | {
        "top_pairs": dimension_data.get("top_pairs", [])[:50],
        "conflict_terms": conflict_terms,
        "full_pairs_note": "Full dimension-level search terms are stored in the sidecar CSV/JSONL files.",
    }


def metric_float(value: Any) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def click_signal_label(clicks: Any) -> str:
    count = metric_float(clicks)
    if count >= 20:
        return "very_strong_zero_order_signal"
    if count >= 10:
        return "strong_zero_order_signal"
    if count >= 6:
        return "medium_zero_order_signal"
    if count >= 3:
        return "weak_zero_order_signal"
    if count > 0:
        return "low_zero_order_signal"
    return "no_click_signal"


def compact_term_evidence(term: dict[str, Any], reason: str, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    evidence = {
        "search_term": term.get("search_term"),
        "orders": term.get("orders", 0),
        "spend": term.get("spend", 0),
        "clicks": term.get("clicks", 0),
        "cpc": term.get("cpc"),
        "acos": term.get("acos"),
        "cvr": term.get("cvr"),
        "classification": term.get("classification"),
        "campaigns": term.get("campaigns", [])[:5],
        "ad_groups": term.get("ad_groups", [])[:5],
        "match_types": term.get("match_types", [])[:5],
        "reason": reason,
    }
    if extra:
        evidence.update(extra)
    return evidence


def period_rows(period_comparison: dict[str, Any], category: str, limit: int = 20) -> list[dict[str, Any]]:
    if period_comparison.get("status") != "ok":
        return []
    rows = period_comparison.get("categories", {}).get(category, [])
    return rows[:limit]


def period_term_names(period_comparison: dict[str, Any], categories: list[str]) -> set[str]:
    names: set[str] = set()
    if period_comparison.get("status") != "ok":
        return names
    for category in categories:
        for row in period_comparison.get("categories", {}).get(category, []):
            term = row.get("search_term")
            if term:
                names.add(term)
    return names


def term_lookup(ad_data: dict[str, Any]) -> dict[str, dict[str, Any]]:
    if ad_data.get("status") != "ok":
        return {}
    return {term.get("search_term"): term for term in ad_data.get("all_terms", []) if term.get("search_term")}


def safe_ratio(numerator: float | None, denominator: float | None) -> float | None:
    if numerator is None or denominator in (None, 0):
        return None
    return numerator / denominator


def account_metrics(ad_data: dict[str, Any]) -> dict[str, Any]:
    if ad_data.get("status") != "ok":
        return {"status": ad_data.get("status", "not_available")}

    terms = ad_data.get("all_terms", [])
    spend = sum(metric_float(term.get("spend")) for term in terms)
    clicks = sum(metric_float(term.get("clicks")) for term in terms)
    orders = sum(metric_float(term.get("orders")) for term in terms)
    impressions = sum(metric_float(term.get("impressions")) for term in terms)
    sales_terms = [term for term in terms if term.get("ad_sales") is not None]
    ad_sales = sum(metric_float(term.get("ad_sales")) for term in sales_terms) if sales_terms else None
    zero_order_spend = sum(metric_float(term.get("spend")) for term in terms if metric_float(term.get("orders")) == 0)
    click_only_spend = sum(
        metric_float(term.get("spend"))
        for term in terms
        if metric_float(term.get("orders")) == 0 and metric_float(term.get("clicks")) > 0
    )
    converting_spend = sum(metric_float(term.get("spend")) for term in terms if metric_float(term.get("orders")) > 0)

    return {
        "status": "ok",
        "unique_search_terms": len(terms),
        "spend": round(spend, 4),
        "ad_sales": round(ad_sales, 4) if ad_sales is not None else None,
        "orders": maybe_int(orders),
        "clicks": maybe_int(clicks),
        "impressions": maybe_int(impressions),
        "cpc": safe_ratio(spend, clicks),
        "cvr": safe_ratio(orders, clicks),
        "acos": safe_ratio(spend, ad_sales),
        "roas": safe_ratio(ad_sales, spend),
        "zero_order_spend": round(zero_order_spend, 4),
        "click_only_spend": round(click_only_spend, 4),
        "converting_spend": round(converting_spend, 4),
        "zero_order_spend_share": safe_ratio(zero_order_spend, spend),
        "converting_spend_share": safe_ratio(converting_spend, spend),
        "converting_terms": ad_data.get("converting_count"),
        "click_only_terms": ad_data.get("click_only_count"),
    }


def scaled_weekly_metrics(metrics: dict[str, Any], days: int | None) -> dict[str, Any] | None:
    if metrics.get("status") != "ok" or not days:
        return None
    factor = 7 / days
    spend = metric_float(metrics.get("spend")) * factor
    ad_sales = metric_float(metrics.get("ad_sales")) * factor if metrics.get("ad_sales") is not None else None
    orders = metric_float(metrics.get("orders")) * factor
    clicks = metric_float(metrics.get("clicks")) * factor
    impressions = metric_float(metrics.get("impressions")) * factor
    zero_order_spend = metric_float(metrics.get("zero_order_spend")) * factor
    click_only_spend = metric_float(metrics.get("click_only_spend")) * factor
    converting_spend = metric_float(metrics.get("converting_spend")) * factor
    return {
        "period_days": days,
        "spend": round(spend, 4),
        "ad_sales": round(ad_sales, 4) if ad_sales is not None else None,
        "orders": round(orders, 4),
        "clicks": round(clicks, 4),
        "impressions": round(impressions, 4),
        "cpc": safe_ratio(spend, clicks),
        "cvr": safe_ratio(orders, clicks),
        "acos": safe_ratio(spend, ad_sales),
        "roas": safe_ratio(ad_sales, spend),
        "zero_order_spend": round(zero_order_spend, 4),
        "click_only_spend": round(click_only_spend, 4),
        "converting_spend": round(converting_spend, 4),
        "zero_order_spend_share": safe_ratio(zero_order_spend, spend),
        "converting_spend_share": safe_ratio(converting_spend, spend),
    }


def date_range_days(date_range: dict[str, Any] | None) -> int | None:
    if not date_range:
        return None
    try:
        start = datetime.fromisoformat(str(date_range.get("start"))).date()
        end = datetime.fromisoformat(str(date_range.get("end"))).date()
    except (TypeError, ValueError):
        return None
    days = (end - start).days + 1
    return days if days > 0 else None


def dimension_rollup(dimension_data: dict[str, Any], dimension_name: str, limit: int = 8) -> list[dict[str, Any]]:
    if dimension_data.get("status") != "ok":
        return []
    grouped: dict[str, dict[str, float]] = defaultdict(lambda: {"spend": 0.0, "orders": 0.0, "clicks": 0.0, "ad_sales": 0.0, "zero_order_spend": 0.0})
    sales_available: dict[str, bool] = defaultdict(bool)
    for item in dimension_data.get("all_pairs", []):
        dimension = clean_text(item.get(dimension_name))
        if not dimension:
            continue
        row = grouped[dimension]
        orders = metric_float(item.get("orders"))
        spend = metric_float(item.get("spend"))
        clicks = metric_float(item.get("clicks"))
        row["orders"] += orders
        row["spend"] += spend
        row["clicks"] += clicks
        if item.get("ad_sales") is not None:
            row["ad_sales"] += metric_float(item.get("ad_sales"))
            sales_available[dimension] = True
        if orders == 0:
            row["zero_order_spend"] += spend

    output = []
    for dimension, row in grouped.items():
        ad_sales = row["ad_sales"] if sales_available[dimension] else None
        output.append(
            {
                dimension_name: dimension,
                "spend": round(row["spend"], 4),
                "orders": maybe_int(row["orders"]),
                "clicks": maybe_int(row["clicks"]),
                "ad_sales": round(ad_sales, 4) if ad_sales is not None else None,
                "acos": safe_ratio(row["spend"], ad_sales),
                "cvr": safe_ratio(row["orders"], row["clicks"]),
                "zero_order_spend": round(row["zero_order_spend"], 4),
                "zero_order_spend_share": safe_ratio(row["zero_order_spend"], row["spend"]),
            }
        )
    return sorted(output, key=lambda item: (-metric_float(item.get("spend")), str(item.get(dimension_name))))[:limit]


def build_account_macro_summary(
    recent_ad_data: dict[str, Any],
    baseline_ad_data: dict[str, Any] | None,
    recent_date_range: dict[str, Any] | None,
    baseline_date_range: dict[str, Any] | None,
    match_type_data: dict[str, Any],
    campaign_data: dict[str, Any],
    ad_group_data: dict[str, Any],
) -> dict[str, Any]:
    recent = account_metrics(recent_ad_data)
    baseline = account_metrics(baseline_ad_data or {})
    baseline_days = date_range_days(baseline_date_range)
    baseline_weekly_avg = scaled_weekly_metrics(baseline, baseline_days)

    comparisons = {}
    flags = []
    if recent.get("status") == "ok" and baseline_weekly_avg:
        spend_ratio = safe_ratio(metric_float(recent.get("spend")), metric_float(baseline_weekly_avg.get("spend")))
        sales_ratio = safe_ratio(metric_float(recent.get("ad_sales")), metric_float(baseline_weekly_avg.get("ad_sales")))
        order_ratio = safe_ratio(metric_float(recent.get("orders")), metric_float(baseline_weekly_avg.get("orders")))
        comparisons = {
            "recent_vs_baseline_weekly_spend_ratio": spend_ratio,
            "recent_vs_baseline_weekly_sales_ratio": sales_ratio,
            "recent_vs_baseline_weekly_order_ratio": order_ratio,
        }
        if spend_ratio is not None and spend_ratio >= 2:
            flags.append("spend_spike")
        if recent.get("acos") is not None and baseline.get("acos") is not None and recent["acos"] > baseline["acos"] * 1.2:
            flags.append("acos_worse")
        if recent.get("cvr") is not None and baseline.get("cvr") is not None and recent["cvr"] < baseline["cvr"] * 0.75:
            flags.append("conversion_drop")
        if spend_ratio is not None and spend_ratio >= 2 and (sales_ratio is None or sales_ratio < spend_ratio * 0.7):
            flags.append("spend_growth_outpaced_sales")
    if recent.get("zero_order_spend_share") is not None and recent["zero_order_spend_share"] >= 0.5:
        flags.append("zero_order_waste_high")

    return {
        "status": "ok" if recent.get("status") == "ok" else "not_available",
        "recent_date_range": recent_date_range,
        "baseline_date_range": baseline_date_range,
        "recent": recent,
        "baseline": baseline if baseline.get("status") == "ok" else None,
        "baseline_weekly_avg": baseline_weekly_avg,
        "comparisons": comparisons,
        "flags": flags,
        "top_spend_by_match_type": dimension_rollup(match_type_data, "match_type"),
        "top_spend_by_campaign": dimension_rollup(campaign_data, "campaign"),
        "top_spend_by_ad_group": dimension_rollup(ad_group_data, "ad_group"),
        "model_instruction": "Use these account-level metrics for macro diagnosis in Section 3; keep keyword actions grounded in candidate_actions.",
    }


def text_words(value: str) -> list[str]:
    return re.findall(r"[A-Za-z0-9]+", value.lower())


def phrase_in_text(phrase: str, text: str) -> bool:
    return f" {phrase.lower()} " in f" {text.lower()} "


def build_root_protected_terms(
    product: dict[str, Any],
    ad_data: dict[str, Any],
    period_comparison: dict[str, Any],
) -> list[dict[str, Any]]:
    if ad_data.get("status") != "ok":
        return []
    all_terms = ad_data.get("all_terms", [])
    converting_names = [
        str(term.get("search_term"))
        for term in all_terms
        if term.get("search_term") and metric_float(term.get("orders")) > 0
    ]
    protected_names = converting_names + sorted(period_term_names(period_comparison, ["historically_good_recently_weak", "consistently_converting", "recently_improved"]))
    click_only_names = [
        str(term.get("search_term"))
        for term in all_terms
        if term.get("search_term") and metric_float(term.get("orders")) == 0 and metric_float(term.get("clicks")) > 0
    ]

    roots: dict[str, dict[str, Any]] = {}

    def add_root(root: str, reason: str, source_term: str | None = None) -> None:
        root = " ".join(root.split()).strip()
        if len(text_words(root)) < 2:
            return
        item = roots.setdefault(root, {"term": root, "reasons": set(), "source_terms": set()})
        item["reasons"].add(reason)
        if source_term:
            item["source_terms"].add(source_term)

    for field in ["core_category", "title", "description"]:
        value = clean_text(product.get(field))
        words = text_words(value)
        if 2 <= len(words) <= 6:
            add_root(value, f"product_{field}")
    for value in product.get("key_attributes", []) + product.get("compatibility", []):
        text = clean_text(value)
        if 2 <= len(text_words(text)) <= 6:
            add_root(text, "product_fact")

    for candidate in click_only_names:
        if len(text_words(candidate)) < 2:
            continue
        for protected in protected_names:
            if phrase_in_text(candidate, protected):
                add_root(candidate, "appears_inside_converting_or_historically_protected_term", protected)
                break

    for protected in protected_names:
        words = protected.split()
        if 2 <= len(words) <= 6:
            add_root(protected, "converting_or_historically_protected_full_term", protected)

    output = []
    for item in roots.values():
        output.append(
            {
                "term": item["term"],
                "reasons": sorted(item["reasons"]),
                "source_terms": sorted(item["source_terms"])[:5],
                "negative_phrase_allowed": False,
                "exact_negative_requires_explicit_evidence": True,
            }
        )
    return sorted(output, key=lambda item: (len(item["term"].split()), item["term"]))[:40]


def build_candidate_actions(
    ad_data: dict[str, Any],
    period_comparison: dict[str, Any],
    campaign_data: dict[str, Any],
    ad_group_conflicts: list[dict[str, Any]],
    product: dict[str, Any],
) -> dict[str, Any]:
    if ad_data.get("status") != "ok":
        return {
            "status": "not_available",
            "reason": "Ad data was not parsed successfully; fix required columns before building candidate actions.",
        }

    all_terms = ad_data.get("all_terms", [])
    lookup = term_lookup(ad_data)
    converting = sorted(
        [term for term in all_terms if metric_float(term.get("orders")) > 0],
        key=lambda term: (-metric_float(term.get("orders")), -metric_float(term.get("spend")), str(term.get("search_term"))),
    )
    click_only = sorted(
        [term for term in all_terms if metric_float(term.get("orders")) == 0 and metric_float(term.get("clicks")) > 0],
        key=lambda term: (-metric_float(term.get("spend")), -metric_float(term.get("clicks")), str(term.get("search_term"))),
    )
    root_protected_terms = build_root_protected_terms(product, ad_data, period_comparison)
    root_protected_names = {item["term"].lower() for item in root_protected_terms}

    conflict_terms = {item.get("search_term") for item in ad_group_conflicts if item.get("search_term")}
    historically_protected = period_term_names(
        period_comparison,
        ["historically_good_recently_weak", "consistently_converting", "recently_improved"],
    )
    protected_names = {term.get("search_term") for term in converting[:80] if term.get("search_term")}
    protected_names |= conflict_terms
    protected_names |= historically_protected

    protected_terms = []
    for name in sorted(protected_names):
        term = lookup.get(name, {"search_term": name})
        reasons = []
        if metric_float(term.get("orders")) > 0:
            reasons.append("has_orders")
        if name in conflict_terms:
            reasons.append("ad_group_conflict")
        if name in historically_protected:
            reasons.append("period_protected")
        protected_terms.append(compact_term_evidence(term, ",".join(reasons) or "protected"))

    negative_exact_review_candidates = []
    for term in click_only:
        name = term.get("search_term")
        if name in protected_names or metric_float(term.get("clicks")) < 3:
            continue
        root_protected = str(name).lower() in root_protected_names
        negative_exact_review_candidates.append(
            compact_term_evidence(
                term,
                "zero_orders_review_semantic_fit_before_negative",
                {
                    "click_signal": click_signal_label(term.get("clicks")),
                    "required_human_or_model_check": "Only recommend a global negative if product facts prove mismatch or intent is too broad to keep.",
                    "default_scope": "exact_review_only_if_root_protected" if root_protected else "global_negative_exact_review",
                    "root_protected": root_protected,
                },
            )
        )
        if len(negative_exact_review_candidates) >= 40:
            break

    diagnostic_candidates = []
    for category, reason in [
        ("historically_good_recently_weak", "diagnose_before_negative"),
        ("recent_efficiency_decline", "bid_or_listing_diagnostic"),
    ]:
        for row in period_rows(period_comparison, category, 20):
            name = row.get("search_term")
            if not name:
                continue
            term = lookup.get(name, {"search_term": name})
            diagnostic_candidates.append(
                compact_term_evidence(
                    term,
                    reason,
                    {
                        "period_category": category,
                        "baseline": row.get("baseline"),
                        "recent": row.get("recent"),
                    },
                )
            )

    manual_exact_candidates = [
        compact_term_evidence(term, "converting_or_high_intent_manual_exact_candidate")
        for term in converting[:25]
    ]
    for row in period_rows(period_comparison, "recently_improved", 10):
        name = row.get("search_term")
        if name and name in lookup and all(item["search_term"] != name for item in manual_exact_candidates):
            manual_exact_candidates.append(
                compact_term_evidence(
                    lookup[name],
                    "recently_improved_manual_exact_candidate",
                    {"period_category": "recently_improved"},
                )
            )

    manual_phrase_seed_candidates = [
        compact_term_evidence(
            term,
            "derive_phrase_root_from_this_converting_term_do_not_blindly_copy_if_too_long",
        )
        for term in converting
        if 2 <= len(str(term.get("search_term", "")).split()) <= 6
    ][:20]

    manual_broad_seed_candidates = [
        compact_term_evidence(
            term,
            "derive_broad_root_or_attribute_from_this_relevant_converting_term",
        )
        for term in converting
        if len(str(term.get("search_term", "")).split()) <= 4
    ][:15]

    ad_group_scoped_actions = []
    for conflict in ad_group_conflicts[:30]:
        ad_group_scoped_actions.append(
            {
                "search_term": conflict.get("search_term"),
                "reason": "term_converts_in_some_ad_groups_but_wastes_spend_in_others",
                "recommended_scope": "weak_ad_group_only",
                "good_ad_groups": conflict.get("good_ad_groups", []),
                "weak_ad_groups": conflict.get("weak_ad_groups", []),
                "do_not_put_in_global_negative_tables": True,
            }
        )

    target_acos = parse_number(product.get("target_acos")) if product.get("target_acos") is not None else None
    if target_acos and target_acos > 1:
        target_acos /= 100

    campaign_action_candidates: list[dict[str, Any]] = []
    seen_campaign_terms: set[tuple[str, str]] = set()

    def append_campaign_candidate(
        *,
        campaign: str,
        search_term: str,
        orders: Any = 0,
        spend: Any = 0,
        clicks: Any = 0,
        acos: Any = None,
        cvr: Any = None,
        ad_groups: list[str] | None = None,
        recommended_action: str,
        suggested_bid_change: str,
        confidence: str,
        reason: str,
    ) -> None:
        campaign = clean_text(campaign)
        search_term = clean_text(search_term)
        if not campaign or not search_term or len(campaign_action_candidates) >= 10:
            return
        groups = [clean_text(item) for item in (ad_groups or []) if clean_text(item)]
        if len(groups) > 1:
            scope_detail = "多个广告组：" + "；".join(groups[:3])
        elif groups:
            scope_detail = "广告组：" + groups[0]
        else:
            scope_detail = "广告活动级"
        campaign_action_candidates.append(
            {
                "campaign": campaign,
                "ad_group_scope": scope_detail,
                "search_term": search_term,
                "orders": orders,
                "spend": spend,
                "clicks": clicks,
                "cpc": safe_ratio(metric_float(spend), metric_float(clicks)),
                "acos": acos,
                "cvr": cvr,
                "recommended_action": recommended_action,
                "suggested_bid_change": suggested_bid_change,
                "scope": "campaign",
                "confidence": confidence,
                "reason": reason,
            }
        )

    def action_from_metrics(orders: Any, spend: Any, clicks: Any, acos: Any, ad_group_count: int) -> tuple[str, str, str, str] | None:
        order_count = metric_float(orders)
        spend_value = metric_float(spend)
        click_count = metric_float(clicks)
        acos_value = metric_float(acos) if acos is not None else None
        if order_count > 0:
            if target_acos and acos_value is not None:
                if acos_value <= target_acos * 0.8:
                    return ("test-scale", "+5%到+10%", "efficient_campaign_pair", "medium")
                if acos_value <= target_acos:
                    return ("keep/scale", "保持", "within_target_acos", "medium")
                if acos_value <= target_acos * 1.2:
                    return ("bid_down", "-5%", "slightly_above_target_acos", "medium")
                return ("bid_down", "-10%", "above_target_acos", "high")
            return ("keep/scale", "保持", "converting_without_target_acos", "medium")
        if click_count >= 10:
            return ("bid_down", "-10%", "strong_zero_order_campaign_signal", "medium")
        if click_count >= 3 or spend_value > 0:
            return ("observe", "保持", "low_or_medium_zero_order_campaign_signal", "low")
        return None

    campaign_pairs = campaign_data.get("all_pairs", []) if campaign_data.get("status") == "ok" else []
    if campaign_pairs:
        scored_pairs = []
        for item in campaign_pairs:
            orders = metric_float(item.get("orders"))
            spend = metric_float(item.get("spend"))
            clicks = metric_float(item.get("clicks"))
            acos_value = metric_float(item.get("acos")) if item.get("acos") is not None else None
            ad_groups = item.get("ad_groups", []) or []
            ad_group_count = len([group for group in ad_groups if clean_text(group)])
            score = spend
            if orders > 0:
                if target_acos and acos_value is not None:
                    if acos_value <= target_acos * 0.8:
                        score += 500
                    elif acos_value <= target_acos:
                        score += 400
                    elif acos_value <= target_acos * 1.2:
                        score += 300
                    else:
                        score += 200
                else:
                    score += 250
            elif clicks >= 20:
                score += 280
            elif clicks >= 10:
                score += 260
            elif clicks >= 3:
                score += 120
            if ad_group_count > 1:
                score += 40
            scored_pairs.append((score, item))

        for _score, item in sorted(scored_pairs, key=lambda pair: (-pair[0], str(pair[1].get("campaign") or ""), str(pair[1].get("search_term") or "")))[:10]:
            campaign = clean_text(item.get("campaign"))
            search_term = clean_text(item.get("search_term"))
            if not campaign or not search_term or (campaign, search_term) in seen_campaign_terms:
                continue
            action = action_from_metrics(item.get("orders"), item.get("spend"), item.get("clicks"), item.get("acos"), len(item.get("ad_groups", []) or []))
            if action is None:
                continue
            recommended_action, suggested_bid_change, reason, confidence = action
            append_campaign_candidate(
                campaign=campaign,
                search_term=search_term,
                orders=item.get("orders", 0),
                spend=item.get("spend", 0),
                clicks=item.get("clicks", 0),
                acos=item.get("acos"),
                cvr=item.get("cvr"),
                ad_groups=item.get("ad_groups", []),
                recommended_action=recommended_action,
                suggested_bid_change=suggested_bid_change,
                confidence=confidence,
                reason=reason,
            )
            seen_campaign_terms.add((campaign, search_term))
            if len(campaign_action_candidates) >= 10:
                break

    return {
        "status": "ok",
        "decision_plan_schema": {
            "required_fields": [
                "search_term",
                "evidence",
                "semantic_fit",
                "performance_signal",
                "recommended_action",
                "scope",
                "confidence",
            ],
            "semantic_fit_values": ["relevant", "mismatch", "uncertain", "not_enough_product_facts"],
            "confidence_rule": "Low-confidence semantic guesses must not become global negatives.",
        },
        "protected_terms": protected_terms[:80],
        "root_protected_terms": root_protected_terms,
        "negative_exact_review_candidates": negative_exact_review_candidates,
        "negative_phrase_rule": "The script does not preselect phrase negatives. Use Negative Phrase only after product facts prove a wrong category, compatibility root, audience root, or opposite attribute root, and only if the phrase will not block relevant traffic.",
        "manual_exact_candidates": manual_exact_candidates[:35],
        "manual_phrase_seed_candidates": manual_phrase_seed_candidates,
        "manual_broad_seed_candidates": manual_broad_seed_candidates,
        "diagnostic_candidates": diagnostic_candidates[:40],
        "campaign_action_candidates": campaign_action_candidates[:10],
        "ad_group_scoped_actions": ad_group_scoped_actions,
        "model_instructions": [
            "Start the report from these candidates, then verify semantic fit using product_facts.",
            "If campaign_action_candidates has rows, copy the prebuilt Section 3 campaign suggestion table exactly.",
            "Never place protected_terms or ad_group_scoped_actions into global Section 5 negatives.",
            "Never put root_protected_terms into Negative Phrase; exact negatives for these terms need explicit evidence and caution.",
            "Use the sidecar search-term files only when these candidate lists are insufficient.",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ad-file", type=Path, help="Single-period ad search-term report, or current report when not using dual-period mode.")
    parser.add_argument("--recent-ad-file", type=Path, help="Recent-period ad search-term report for dual-period comparison.")
    parser.add_argument("--baseline-ad-file", type=Path, help="Longer/historical baseline ad search-term report for dual-period comparison.")
    parser.add_argument("--product-file", type=Path)
    parser.add_argument("--product-db", type=Path, default=default_product_db())
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--product-key")
    parser.add_argument("--asin")
    parser.add_argument("--marketplace")
    parser.add_argument("--target-acos")
    parser.add_argument("--average-order-value")
    parser.add_argument("--gross-margin-range")
    args = parser.parse_args()

    dual_period = bool(args.recent_ad_file or args.baseline_ad_file)
    if dual_period and not (args.recent_ad_file and args.baseline_ad_file):
        raise SystemExit("--recent-ad-file and --baseline-ad-file must be supplied together.")
    if not dual_period and not args.ad_file:
        raise SystemExit("Supply --ad-file for single-period mode, or --recent-ad-file plus --baseline-ad-file for dual-period mode.")

    current_ad_file = args.recent_ad_file if dual_period else args.ad_file
    assert current_ad_file is not None

    ad_files_to_check = [current_ad_file] + ([args.baseline_ad_file] if args.baseline_ad_file else [])
    for ad_file in ad_files_to_check:
        if not ad_file.exists():
            raise FileNotFoundError(ad_file)
    if args.product_file and not args.product_file.exists():
        raise FileNotFoundError(args.product_file)

    if args.output_dir is None:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        args.output_dir = Path(tempfile.gettempdir()) / f"amazon-ad-analysis-{stamp}"

    args.output_dir.mkdir(parents=True, exist_ok=False)

    products = load_product_db(args.product_db)
    ad_tables = load_table(current_ad_file)
    product_tables = load_table(args.product_file) if args.product_file else []
    baseline_tables = load_table(args.baseline_ad_file) if args.baseline_ad_file else []
    file_paths = ad_files_to_check + ([args.product_file] if args.product_file else [])
    identifier_text = " ".join(
        [
            text_tokens_from_identifier_columns(ad_tables),
            text_tokens_from_identifier_columns(baseline_tables),
            text_tokens_from_identifier_columns(product_tables),
        ]
    )
    product_context_text = " ".join(
        [
            text_tokens_from_product_context(ad_tables),
            text_tokens_from_product_context(baseline_tables),
            text_tokens_from_product_context(product_tables),
        ]
    )
    product_match = match_products(products, file_paths, args.product_key, args.asin, identifier_text, product_context_text)

    ad_data = aggregate_ad_data(ad_tables)
    ad_group_data = aggregate_terms_by_dimension(ad_tables, AD_GROUP_COLUMNS, "ad_group")
    match_type_data = aggregate_terms_by_dimension(ad_tables, MATCH_TYPE_COLUMNS, "match_type")
    campaign_data = aggregate_terms_by_dimension(ad_tables, CAMPAIGN_COLUMNS, "campaign")
    ad_group_conflicts = find_ad_group_conflicts(ad_group_data)

    baseline_ad_data = None
    period_comparison = {
        "status": "single_period",
        "note": "Only one ad report was supplied; analyze the supplied period without historical trend conclusions.",
    }
    if dual_period and args.baseline_ad_file:
        baseline_ad_data = aggregate_ad_data(baseline_tables)
        period_comparison = compare_periods(baseline_ad_data, ad_data)

    product_dashboard = {"status": "not_supplied"}
    if args.product_file:
        product_dashboard = summarize_product_dashboard(product_tables)

    matched_product_raw = product_match.get("matched_product") or {}
    matched_product = apply_product_overrides(matched_product_raw, args)
    matched_identity = product_identity(matched_product) if matched_product else None
    product_match["matched_product"] = matched_product if product_match.get("status") == "matched" else None
    product_match["matched_identity"] = matched_identity
    product_match["confirmation_message"] = product_match_message(
        product_match.get("status", "none"),
        matched_identity,
        product_match.get("candidate_identities", []),
    )
    profit_context = profitability_context(matched_product, args)
    cvr_baseline = compute_cvr_baseline(matched_product, ad_data)
    target_acos_value = effective_target_acos(matched_product)
    aov_value = profit_context.get("average_order_value")
    enrich_ad_data_with_bid_economics(ad_data, target_acos_value, aov_value, cvr_baseline)
    enrich_ad_data_with_bid_economics(baseline_ad_data, target_acos_value, aov_value, cvr_baseline)
    current_date_range = extract_filename_date_range(current_ad_file)
    recent_date_range = extract_filename_date_range(args.recent_ad_file)
    baseline_date_range = extract_filename_date_range(args.baseline_ad_file)
    account_macro_summary = build_account_macro_summary(
        ad_data,
        baseline_ad_data,
        current_date_range if not dual_period else recent_date_range,
        baseline_date_range,
        match_type_data,
        campaign_data,
        ad_group_data,
    )
    candidate_actions = build_candidate_actions(ad_data, period_comparison, campaign_data, ad_group_conflicts, matched_product)
    term_files = write_search_term_files(args.output_dir, ad_data)
    baseline_term_files = write_search_term_files(args.output_dir, baseline_ad_data, "baseline_search_terms_aggregated") if baseline_ad_data else None
    ad_group_files = write_dimension_files(args.output_dir, ad_group_data, "search_terms_by_ad_group", "ad_group")

    package = {
        "prepared_at": datetime.now().isoformat(timespec="seconds"),
        "files": {
            "ad_file": str(current_ad_file),
            "recent_ad_file": str(args.recent_ad_file) if args.recent_ad_file else None,
            "baseline_ad_file": str(args.baseline_ad_file) if args.baseline_ad_file else None,
            "product_file": str(args.product_file) if args.product_file else None,
            "product_db": str(args.product_db),
            "aggregated_search_terms": term_files,
            "baseline_aggregated_search_terms": baseline_term_files,
            "search_terms_by_ad_group": ad_group_files,
        },
        "user_overrides": {
            "marketplace": args.marketplace,
            "target_acos": args.target_acos,
            "average_order_value": args.average_order_value,
            "gross_margin_range": args.gross_margin_range,
            "asin": args.asin,
            "product_key": args.product_key,
        },
        "analysis_context": {
            "analysis_mode": "dual_period_comparison" if dual_period else "single_period",
            "ad_file_date_range": current_date_range,
            "recent_file_date_range": recent_date_range,
            "baseline_file_date_range": baseline_date_range,
            "period_note": "If only one ad report is supplied, do not make trend claims. If recent and baseline reports are supplied, compare recent performance against baseline before deciding negatives or bid changes.",
            "marketplace": args.marketplace or matched_product.get("marketplace_default"),
            "target_acos": args.target_acos if args.target_acos is not None else matched_product.get("target_acos"),
            "target_acos_note": "If null, evaluate ACoS relatively rather than labeling objectively good/bad.",
            "profitability": profit_context,
            "cvr_baseline": cvr_baseline,
            "zero_order_click_signal_tiers": {
                "0-2": "low_signal_observe",
                "3-5": "weak_signal_review_relevance_and_spend",
                "6-9": "medium_signal_review_relevance_and_spend",
                "10+": "strong_signal_prioritize_review",
                "20+": "very_strong_waste_signal",
            },
        },
        "product_match": product_match,
        "product_facts": matched_product,
        "account_macro_summary": account_macro_summary,
        "candidate_actions": candidate_actions,
        "ad_data": compact_ad_data_for_package(ad_data),
        "baseline_ad_data": compact_ad_data_for_package(baseline_ad_data) if baseline_ad_data else None,
        "period_comparison": period_comparison,
        "campaign_analysis": compact_dimension_for_package(campaign_data, []),
        "ad_group_analysis": compact_dimension_for_package(ad_group_data, ad_group_conflicts),
        "product_dashboard": product_dashboard,
    }

    package_path = args.output_dir / "analysis_package.json"
    package_path.write_text(
        json.dumps(package, ensure_ascii=False, indent=2, default=json_default),
        encoding="utf-8",
    )
    build_prompt(args.output_dir, package_path)

    summary = {
        "output_dir": str(args.output_dir),
        "analysis_package": str(package_path),
        "analysis_prompt": str(args.output_dir / "analysis_prompt.md"),
        "analysis_mode": package["analysis_context"]["analysis_mode"],
        "ad_file_date_range": package["analysis_context"]["ad_file_date_range"],
        "recent_file_date_range": package["analysis_context"]["recent_file_date_range"],
        "baseline_file_date_range": package["analysis_context"]["baseline_file_date_range"],
        "product_match_status": product_match["status"],
        "product_match_identity": product_match.get("matched_identity"),
        "product_match_message": product_match.get("confirmation_message"),
        "ad_data_status": ad_data["status"],
        "baseline_ad_data_status": baseline_ad_data["status"] if baseline_ad_data else "not_supplied",
        "campaign_analysis_status": campaign_data["status"],
        "ad_group_analysis_status": ad_group_data["status"],
        "period_comparison_status": period_comparison["status"],
        "unique_search_terms": ad_data.get("unique_search_terms"),
        "converting_count": ad_data.get("converting_count"),
        "click_only_count": ad_data.get("click_only_count"),
    }
    missing_required_column_messages = []
    if ad_data["status"] == "missing_required_columns":
        missing_required_column_messages.append(missing_required_columns_message("当前广告文件", ad_data))
    if baseline_ad_data and baseline_ad_data["status"] == "missing_required_columns":
        missing_required_column_messages.append(missing_required_columns_message("基准广告文件", baseline_ad_data))
    if missing_required_column_messages:
        summary["action_required"] = "fix_required_columns"
        summary["action_message"] = "；".join(missing_required_column_messages)
    elif product_match["status"] == "none":
        summary["action_required"] = "ask_user_for_product_facts"
        summary["action_message"] = product_match.get("confirmation_message")
    elif product_match["status"] == "multiple":
        summary["action_required"] = "ask_user_to_choose_product"
        summary["action_message"] = product_match.get("confirmation_message")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
