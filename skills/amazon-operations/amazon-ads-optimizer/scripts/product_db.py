#!/usr/bin/env python3
"""List, match, and upsert products in the Amazon Ads optimizer database."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any


SKILL_DIR = Path(__file__).resolve().parents[1]
LOCAL_DB = SKILL_DIR / "references" / "products.json"


def default_db() -> Path:
    override = os.environ.get("AMAZON_ADS_PRODUCT_DB")
    if override:
        return Path(override).expanduser()
    return LOCAL_DB


def load_db(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"products": []}
    return json.loads(path.read_text(encoding="utf-8"))


def save_db(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp_path.replace(path)
    save_yaml_mirror(path.with_suffix(".yaml"), data)


def yaml_scalar(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    return json.dumps(str(value), ensure_ascii=False)


def add_yaml_value(lines: list[str], value: Any, indent: int = 0, key: str | None = None) -> None:
    prefix = " " * indent
    if key is not None:
        if isinstance(value, dict):
            lines.append(f"{prefix}{key}:")
            for child_key, child_value in value.items():
                add_yaml_value(lines, child_value, indent + 2, str(child_key))
            return
        if isinstance(value, list):
            lines.append(f"{prefix}{key}:")
            add_yaml_value(lines, value, indent + 2)
            return
        if isinstance(value, str) and "\n" in value:
            lines.append(f"{prefix}{key}: |")
            for line in value.splitlines():
                lines.append(f"{prefix}  {line}")
            return
        lines.append(f"{prefix}{key}: {yaml_scalar(value)}")
        return

    if isinstance(value, list):
        if not value:
            lines.append(f"{prefix}[]")
            return
        for item in value:
            if isinstance(item, dict):
                lines.append(f"{prefix}-")
                for child_key, child_value in item.items():
                    add_yaml_value(lines, child_value, indent + 2, str(child_key))
            elif isinstance(item, list):
                lines.append(f"{prefix}-")
                add_yaml_value(lines, item, indent + 2)
            elif isinstance(item, str) and "\n" in item:
                lines.append(f"{prefix}- |")
                for line in item.splitlines():
                    lines.append(f"{prefix}  {line}")
            else:
                lines.append(f"{prefix}- {yaml_scalar(item)}")
        return

    if isinstance(value, dict):
        for child_key, child_value in value.items():
            add_yaml_value(lines, child_value, indent, str(child_key))
        return

    lines.append(f"{prefix}{yaml_scalar(value)}")


def save_yaml_mirror(path: Path, data: dict[str, Any]) -> None:
    lines: list[str] = []
    add_yaml_value(lines, data)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    tmp_path.replace(path)


def split_csv(value: str | None) -> list[str]:
    if not value:
        return []
    return [item.strip() for item in value.split(",") if item.strip()]


def product_identifiers(product: dict[str, Any]) -> list[str]:
    values = [
        product.get("key"),
        product.get("asin"),
        product.get("sku"),
        *product.get("aliases", []),
    ]
    return [str(value).lower() for value in values if value]


def cmd_list(args: argparse.Namespace) -> int:
    data = load_db(args.db)
    rows = [
        {
            "key": product.get("key"),
            "asin": product.get("asin"),
            "marketplace_default": product.get("marketplace_default"),
            "target_acos": product.get("target_acos"),
            "average_order_value": product.get("average_order_value"),
            "gross_margin_range": product.get("gross_margin_range"),
            "baseline_cvr": product.get("baseline_cvr"),
            "title": product.get("title"),
        }
        for product in data.get("products", [])
    ]
    print(json.dumps(rows, ensure_ascii=False, indent=2))
    return 0


def cmd_match(args: argparse.Namespace) -> int:
    data = load_db(args.db)
    haystack = " ".join(filter(None, [args.text, *(args.files or [])])).lower()
    asins = set(re.findall(r"b0[a-z0-9]{8}", haystack, flags=re.I))
    matches = []
    for product in data.get("products", []):
        identifiers = product_identifiers(product)
        asin = str(product.get("asin", "")).lower()
        if any(identifier and identifier in haystack for identifier in identifiers) or (asin and asin in asins):
            matches.append(product)
    print(json.dumps(matches, ensure_ascii=False, indent=2))
    return 0


def cmd_upsert(args: argparse.Namespace) -> int:
    data = load_db(args.db)
    products = data.setdefault("products", [])
    key = args.key or (args.asin.lower() if args.asin else None)
    if not key:
        raise SystemExit("--key or --asin is required for upsert")

    existing = None
    for product in products:
        if product.get("key") == key or (args.asin and product.get("asin") == args.asin):
            existing = product
            break
    if existing is None:
        existing = {"key": key}
        products.append(existing)

    assignments = {
        "asin": args.asin,
        "sku": args.sku,
        "marketplace_default": args.marketplace,
        "target_acos": args.target_acos,
        "average_order_value": args.average_order_value,
        "gross_margin_range": args.gross_margin_range,
        "baseline_cvr": args.baseline_cvr,
        "title": args.title,
        "core_category": args.core_category,
        "target_audience": args.target_audience,
        "description": args.description,
    }
    for field, value in assignments.items():
        if value is not None:
            existing[field] = value
    if args.alias:
        aliases = existing.setdefault("aliases", [])
        for alias in args.alias:
            if alias not in aliases:
                aliases.append(alias)
    if args.compatibility is not None:
        existing["compatibility"] = split_csv(args.compatibility)
    if args.attributes is not None:
        existing["key_attributes"] = split_csv(args.attributes)

    save_db(args.db, data)
    print(json.dumps(existing, ensure_ascii=False, indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=default_db())
    subparsers = parser.add_subparsers(required=True)

    list_parser = subparsers.add_parser("list")
    list_parser.set_defaults(func=cmd_list)

    match_parser = subparsers.add_parser("match")
    match_parser.add_argument("--text", default="")
    match_parser.add_argument("files", nargs="*")
    match_parser.set_defaults(func=cmd_match)

    upsert_parser = subparsers.add_parser("upsert")
    upsert_parser.add_argument("--key")
    upsert_parser.add_argument("--asin")
    upsert_parser.add_argument("--sku")
    upsert_parser.add_argument("--alias", action="append")
    upsert_parser.add_argument("--marketplace")
    upsert_parser.add_argument("--target-acos")
    upsert_parser.add_argument("--average-order-value")
    upsert_parser.add_argument("--gross-margin-range", help="Single percentage like 30%% or range like 20-30%%")
    upsert_parser.add_argument("--baseline-cvr", help="Baseline conversion rate from dashboard or historical data")
    upsert_parser.add_argument("--title")
    upsert_parser.add_argument("--core-category")
    upsert_parser.add_argument("--compatibility", help="Comma-separated compatibility values")
    upsert_parser.add_argument("--attributes", help="Comma-separated attribute values")
    upsert_parser.add_argument("--target-audience")
    upsert_parser.add_argument("--description")
    upsert_parser.set_defaults(func=cmd_upsert)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
