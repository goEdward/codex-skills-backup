#!/usr/bin/env python3
"""Calculate Amazon FBA replenishment recommendations from asin补货建议 exports."""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any


REQUIRED_COLUMNS = [
    "ASIN",
    "父ASIN",
    "MSKU",
    "SKU",
    "3天销量",
    "7天销量",
    "14天销量",
    "30天销量",
    "FBA库存",
    "FBA在途",
    "AWD库存",
    "AWD在途",
    "本地仓可用",
]

OPTIONAL_COLUMNS = [
    "产品标签",
    "上架时间",
    "60天销量",
    "90天销量",
    "日均销量（动态）",
    "预估断货前可售天数(FBA)",
    "在库在途库存可售天数(FBA)",
    "断货日期（FBA）",
    "备货周期",
    "建议采购量（第1批）",
    "本地仓发FBA量（第1批-FBA 美国空运)",
    "本地仓发FBA量（第1批-FBA海运（默认）-30)",
    "本地仓发FBA量（第1批-FBA空运（默认）-15)",
    "站点",
]


@dataclass
class Scenario:
    coverage_days: int
    target_stock: int
    need: int


def clean_header(value: Any) -> str:
    return str(value or "").strip()


def to_float(value: Any, default: float = 0.0) -> float:
    if value is None or value == "":
        return default
    if isinstance(value, (int, float)):
        if math.isnan(value):
            return default
        return float(value)
    text = str(value).strip().replace(",", "")
    if not text:
        return default
    match = re.search(r"-?\d+(?:\.\d+)?", text)
    if not match:
        return default
    return float(match.group())


def to_int_ceil(value: float) -> int:
    return max(0, int(math.ceil(value - 1e-9)))


def read_xlsx(path: Path) -> list[dict[str, Any]]:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise SystemExit("openpyxl is required for .xlsx input") from exc

    workbook = load_workbook(path, data_only=True)
    sheet = workbook[workbook.sheetnames[0]]
    headers = [clean_header(cell.value) for cell in sheet[1]]
    rows: list[dict[str, Any]] = []
    for row in sheet.iter_rows(min_row=2, values_only=True):
        record = {headers[i]: row[i] if i < len(row) else None for i in range(len(headers)) if headers[i]}
        if any(record.get(key) not in (None, "") for key in ("ASIN", "MSKU", "SKU")):
            rows.append(record)
    return rows


def read_csv(path: Path) -> list[dict[str, Any]]:
    encodings = ["utf-8-sig", "utf-8", "gb18030"]
    last_error: Exception | None = None
    for encoding in encodings:
        try:
            with path.open("r", encoding=encoding, newline="") as handle:
                return [{clean_header(k): v for k, v in row.items()} for row in csv.DictReader(handle)]
        except UnicodeDecodeError as exc:
            last_error = exc
    raise SystemExit(f"Could not decode CSV file: {last_error}")


def read_input(path: Path) -> list[dict[str, Any]]:
    suffix = path.suffix.lower()
    if suffix in {".xlsx", ".xlsm"}:
        return read_xlsx(path)
    if suffix in {".csv", ".tsv"}:
        if suffix == ".tsv":
            with path.open("r", encoding="utf-8-sig", newline="") as handle:
                return [{clean_header(k): v for k, v in row.items()} for row in csv.DictReader(handle, delimiter="\t")]
        return read_csv(path)
    raise SystemExit(f"Unsupported file type: {suffix}")


def validate_columns(rows: list[dict[str, Any]]) -> list[str]:
    if not rows:
        return REQUIRED_COLUMNS
    available = set(rows[0].keys())
    return [col for col in REQUIRED_COLUMNS if col not in available]


def is_parent_or_summary(row: dict[str, Any], child_parent_asins: set[str], child_mskus: set[str]) -> bool:
    asin = str(row.get("ASIN") or "").strip()
    parent_asin = str(row.get("父ASIN") or "").strip()
    msku = str(row.get("MSKU") or "").strip()
    if not msku:
        return True
    if asin and asin == parent_asin and parent_asin in child_parent_asins and len(child_mskus) > 1:
        return True
    return False


def infer_marketplace(row: dict[str, Any], explicit: str | None) -> str:
    if explicit:
        return explicit
    text = " ".join(str(row.get(key) or "") for key in ("站点", "店铺", "MSKU", "SKU", "标题"))
    lower = text.lower()
    if "美国" in text or "-us" in lower or " us" in lower:
        return "us"
    if "德国" in text or "-de" in lower or " de" in lower:
        return "de"
    return "unknown"


def default_lead_time(marketplace: str, transport: str | None) -> tuple[int, str]:
    if transport == "card-air":
        return 40, "卡航默认40天"
    if marketplace == "us":
        return 20, "美国空运默认20天"
    if marketplace == "de":
        return 25, "德国空运默认25天"
    return 25, "未识别站点，默认按空运25天估算"


def classify_trend(row: dict[str, Any], fba_stock: float, label: str) -> tuple[str, str]:
    sales3 = to_float(row.get("3天销量"))
    sales7 = to_float(row.get("7天销量"))
    sales14 = to_float(row.get("14天销量"))
    sales30 = to_float(row.get("30天销量"))
    sales60 = to_float(row.get("60天销量"))
    sales90 = to_float(row.get("90天销量"))

    d3 = sales3 / 3 if sales3 else 0
    d7 = sales7 / 7 if sales7 else 0
    d14 = sales14 / 14 if sales14 else 0
    d30 = sales30 / 30 if sales30 else 0
    long_signal = max(d30, sales60 / 60 if sales60 else 0, sales90 / 90 if sales90 else 0)

    if "清库" in label:
        return "清库款", "标签含清库，默认不建议新增采购"
    if fba_stock <= 0 and sales30 > 0 and sales7 <= max(1, sales30 * 0.15):
        return "疑似断货款", "FBA库存为0且长期有销量，近期销量可能被断货压低"
    if d3 > 0 and d7 > 0 and d3 >= d7 * 1.45 and d3 >= max(d14, d30) * 1.25:
        return "加速款", "近3天日均明显高于7/14/30天"
    if d7 > 0 and d30 > 0 and d7 <= d30 * 0.55 and d3 <= d30 * 0.55:
        return "衰退款", "近3/7天明显低于30天"
    if d7 > 0 and d30 > 0 and abs(d7 - d30) / max(d30, 0.01) <= 0.35:
        return "稳定款", "7天与30天日均接近"
    if long_signal > 0 and d7 == 0:
        return "长尾低动销", "近期无销量但长期仍有少量销量"
    return "观察款", "销量信号不足或波动较大"


def weighted_daily_sales(row: dict[str, Any], trend: str) -> float:
    s3 = to_float(row.get("3天销量")) / 3
    s7 = to_float(row.get("7天销量")) / 7
    s14 = to_float(row.get("14天销量")) / 14
    s30 = to_float(row.get("30天销量")) / 30
    s60 = to_float(row.get("60天销量")) / 60
    s90 = to_float(row.get("90天销量")) / 90
    dynamic = to_float(row.get("日均销量（动态）"))

    if trend == "加速款":
        return max(dynamic, s3 * 0.50 + s7 * 0.30 + max(s14, s30) * 0.20)
    if trend == "稳定款":
        return max(dynamic, s7 * 0.35 + s14 * 0.30 + s30 * 0.35)
    if trend == "衰退款":
        return max(dynamic, s7 * 0.20 + s14 * 0.35 + s30 * 0.45)
    if trend == "疑似断货款":
        return max(dynamic, s30, s60, s90, s14)
    if trend == "清库款":
        return min(max(dynamic, s7, s30), max(s7, 0.05))
    return max(dynamic, s7 * 0.40 + s14 * 0.25 + s30 * 0.35, s3 * 0.35 + s7 * 0.35 + s14 * 0.30)


def scenario_days(lead_time_days: int, trend: str, target_coverage_days: int | None) -> dict[str, int]:
    if target_coverage_days is not None:
        return {
            "conservative": target_coverage_days,
            "standard": target_coverage_days,
            "aggressive": max(target_coverage_days, int(math.ceil(target_coverage_days * 1.25))),
        }

    if trend == "加速款":
        buffers = (10, 25, 45)
    elif trend == "疑似断货款":
        buffers = (7, 20, 35)
    elif trend == "稳定款":
        buffers = (7, 15, 30)
    elif trend == "衰退款":
        buffers = (0, 7, 15)
    elif trend == "清库款":
        buffers = (0, 0, 7)
    else:
        buffers = (5, 12, 25)
    return {
        "conservative": max(7, lead_time_days + buffers[0]),
        "standard": max(14, lead_time_days + buffers[1]),
        "aggressive": max(21, lead_time_days + buffers[2]),
    }


def build_scenario(daily_sales: float, days: int, covered_stock: float, trend: str) -> Scenario:
    target = to_int_ceil(daily_sales * days)
    need = max(0, target - int(math.floor(covered_stock)))
    if trend == "清库款":
        need = 0
    return Scenario(days, target, need)


def recommendation_bucket(trend: str, standard_need: int, fba_stock: float, fba_days: float) -> str:
    if trend == "清库款":
        return "暂缓/清库不补"
    if trend == "疑似断货款":
        return "需要人工核实断货原因"
    if standard_need > 0 and (fba_stock <= 0 or fba_days <= 20):
        return "立即补"
    if standard_need > 0:
        return "可补但控制量"
    if fba_stock <= 0:
        return "只发 FBA 不采购"
    return "暂缓/清库不补"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, help="asin补货建议 Excel/CSV file")
    parser.add_argument("--format", choices=["json", "table"], default="json")
    parser.add_argument("--lead-time-days", type=int)
    parser.add_argument("--target-coverage-days", type=int)
    parser.add_argument("--marketplace", choices=["us", "de", "unknown"])
    parser.add_argument("--transport", choices=["air", "card-air"])
    parser.add_argument("--unit-weight-kg", type=float)
    parser.add_argument("--min-shipment-kg", type=float)
    parser.add_argument("--include-local-in-coverage", action="store_true")
    parser.add_argument("--include-parent-rows", action="store_true")
    return parser.parse_args()


def analyze(args: argparse.Namespace) -> dict[str, Any]:
    path = Path(args.input).expanduser()
    rows = read_input(path)
    missing = validate_columns(rows)
    if missing:
        return {"action_required": "fix_required_columns", "missing_columns": missing, "source": str(path)}

    child_parent_asins = {
        str(row.get("父ASIN") or "").strip()
        for row in rows
        if str(row.get("ASIN") or "").strip() != str(row.get("父ASIN") or "").strip()
    }
    child_mskus = {str(row.get("MSKU") or "").strip() for row in rows if row.get("MSKU")}

    results = []
    for row in rows:
        if not args.include_parent_rows and is_parent_or_summary(row, child_parent_asins, child_mskus):
            continue

        label = str(row.get("产品标签") or "").strip()
        fba_stock = to_float(row.get("FBA库存"))
        fba_inbound = to_float(row.get("FBA在途"))
        awd_stock = to_float(row.get("AWD库存"))
        awd_inbound = to_float(row.get("AWD在途"))
        local_stock = to_float(row.get("本地仓可用"))
        covered_stock = fba_stock + fba_inbound + awd_stock + awd_inbound
        if args.include_local_in_coverage:
            covered_stock += local_stock

        marketplace = infer_marketplace(row, args.marketplace)
        default_days, lead_time_note = default_lead_time(marketplace, args.transport)
        lead_time_days = args.lead_time_days or default_days
        if args.lead_time_days:
            lead_time_note = f"用户指定完整备货时效{lead_time_days}天"

        trend, trend_reason = classify_trend(row, fba_stock, label)
        daily_sales = weighted_daily_sales(row, trend)
        days = scenario_days(lead_time_days, trend, args.target_coverage_days)
        scenarios = {
            name: build_scenario(daily_sales, scenario_days_value, covered_stock, trend)
            for name, scenario_days_value in days.items()
        }
        recommended_need = scenarios["standard"].need
        immediate_fba = min(recommended_need, int(math.floor(local_stock)))
        purchase_need = max(0, recommended_need - immediate_fba)
        fba_days = to_float(row.get("预估断货前可售天数(FBA)") or row.get("在库在途库存可售天数(FBA)"))
        bucket = recommendation_bucket(trend, recommended_need, fba_stock, fba_days)

        platform_purchase = to_float(row.get("建议采购量（第1批）"))
        platform_shipments = {
            key: to_float(row.get(key))
            for key in OPTIONAL_COLUMNS
            if key.startswith("本地仓发FBA量")
        }
        platform_max_shipment = max(platform_shipments.values()) if platform_shipments else 0
        warnings = []
        if platform_max_shipment > local_stock:
            warnings.append("系统建议发FBA量超过本地仓可用，执行前需核实库存来源")
        if trend == "清库款" and (platform_purchase > 0 or platform_max_shipment > 0):
            warnings.append("清库标签与系统补货建议冲突，默认不新增采购")
        if trend == "疑似断货款":
            warnings.append("近期销量可能被断货压低，建议核实是否缺货导致")

        result = {
            "asin": row.get("ASIN"),
            "parent_asin": row.get("父ASIN"),
            "msku": row.get("MSKU"),
            "sku": row.get("SKU"),
            "label": label,
            "sales": {
                "3d": to_float(row.get("3天销量")),
                "7d": to_float(row.get("7天销量")),
                "14d": to_float(row.get("14天销量")),
                "30d": to_float(row.get("30天销量")),
                "60d": to_float(row.get("60天销量")),
                "90d": to_float(row.get("90天销量")),
            },
            "inventory": {
                "fba_stock": fba_stock,
                "fba_inbound": fba_inbound,
                "awd_stock": awd_stock,
                "awd_inbound": awd_inbound,
                "local_available": local_stock,
                "covered_stock": covered_stock,
            },
            "marketplace": marketplace,
            "lead_time_days": lead_time_days,
            "lead_time_note": lead_time_note,
            "trend": trend,
            "trend_reason": trend_reason,
            "weighted_daily_sales": round(daily_sales, 3),
            "scenarios": {
                name: {
                    "coverage_days": scenario.coverage_days,
                    "target_stock": scenario.target_stock,
                    "need": scenario.need,
                }
                for name, scenario in scenarios.items()
            },
            "recommended_need": recommended_need,
            "immediate_fba_qty": immediate_fba,
            "purchase_or_production_qty": purchase_need,
            "bucket": bucket,
            "platform_reference": {
                "purchase_qty": platform_purchase,
                "max_fba_shipment_qty": platform_max_shipment,
            },
            "warnings": warnings,
        }
        if args.unit_weight_kg:
            result["weight_kg"] = round(recommended_need * args.unit_weight_kg, 3)
        results.append(result)

    results.sort(
        key=lambda item: (
            ["立即补", "需要人工核实断货原因", "可补但控制量", "只发 FBA 不采购", "暂缓/清库不补"].index(item["bucket"])
            if item["bucket"] in ["立即补", "需要人工核实断货原因", "可补但控制量", "只发 FBA 不采购", "暂缓/清库不补"]
            else 99,
            -item["recommended_need"],
            -item["weighted_daily_sales"],
        )
    )

    summary = {
        "source": str(path),
        "row_count": len(results),
        "total_recommended_need": sum(item["recommended_need"] for item in results),
        "total_immediate_fba_qty": sum(item["immediate_fba_qty"] for item in results),
        "total_purchase_or_production_qty": sum(item["purchase_or_production_qty"] for item in results),
    }
    if args.unit_weight_kg:
        summary["total_weight_kg"] = round(summary["total_recommended_need"] * args.unit_weight_kg, 3)
    if args.unit_weight_kg and args.min_shipment_kg:
        minimum_units = int(math.ceil(args.min_shipment_kg / args.unit_weight_kg))
        summary["minimum_shipment_units"] = minimum_units
        summary["minimum_shipment_kg"] = args.min_shipment_kg
        summary["units_to_minimum_shipment"] = max(0, minimum_units - summary["total_recommended_need"])

    return {"summary": summary, "results": results}


def print_table(payload: dict[str, Any]) -> None:
    if payload.get("action_required"):
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    headers = ["分组", "ASIN", "MSKU", "趋势", "3天", "7天", "30天", "FBA", "在途", "本地", "标准补货", "发FBA", "采购", "说明"]
    print("\t".join(headers))
    for item in payload["results"]:
        inv = item["inventory"]
        sales = item["sales"]
        note = "；".join([item["trend_reason"], *item["warnings"]])
        print(
            "\t".join(
                str(v)
                for v in [
                    item["bucket"],
                    item["asin"],
                    item["msku"],
                    item["trend"],
                    sales["3d"],
                    sales["7d"],
                    sales["30d"],
                    inv["fba_stock"],
                    inv["fba_inbound"] + inv["awd_inbound"],
                    inv["local_available"],
                    item["recommended_need"],
                    item["immediate_fba_qty"],
                    item["purchase_or_production_qty"],
                    note,
                ]
            )
        )


def main() -> int:
    args = parse_args()
    payload = analyze(args)
    if args.format == "json":
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print_table(payload)
    return 0 if not payload.get("action_required") else 2


if __name__ == "__main__":
    sys.exit(main())
