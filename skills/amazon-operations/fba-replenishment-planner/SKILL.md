---
name: fba-replenishment-planner
description: Analyze Amazon FBA replenishment exports, especially asin补货建议 Excel/CSV files, for restocking, purchase quantity, FBA shipment quantity, stockout risk, Prime Day or promotion preparation, and color/size or multi-variant inventory decisions.
---

# FBA Replenishment Planner

Use this skill when the user asks for FBA补货, 备货, 断货风险, 大促备货, Prime Day备货, 发FBA数量, 采购数量, or color/size variant replenishment. Prefer the user's exported `asin补货建议*.xlsx` or `.csv` as the default input.

## Core Workflow

1. Identify the input file and run `scripts/calculate_replenishment.py` on it.
2. Extract any user overrides from the message:
   - `备货时间 40 天`: treat as full lead time from purchase through FBA shelf availability.
   - `备 40 天库存`: treat as target stock coverage days.
   - `备 3 个月库存`: treat as 90 days of target stock coverage.
   - `美国空运`, `德国空运`, `卡航`: set transport/default lead time.
   - Unit weight and minimum shipment weight, for example `0.33kg 一件` and `凑够 23kg`.
3. Use the script JSON to write a Chinese table-led answer. Do not blindly copy the platform's suggested purchase or FBA shipment quantities.
4. Group conclusions into: `立即补`, `可补但控制量`, `只发 FBA 不采购`, `暂缓/清库不补`, and `需要人工核实断货原因`.

## Inventory Rules

- Treat `FBA库存` as `可售 + 预留转运 + 预留处理中`.
- Covered stock defaults to `FBA库存 + FBA在途 + AWD库存 + AWD在途`.
- `本地仓可用` is not covered stock by default. Use it to split the recommendation into:
  - 可立即发 FBA 数量
  - 还需采购/生产数量
- If the user says to include local warehouse stock in coverage, honor that override and say so.
- Ignore parent/aggregate rows when child rows are available. Use `MSKU` as the primary variant key, then `SKU`, then `ASIN`.

## Lead Time Defaults

If the user does not specify a lead time:

| Scenario | Default full lead time |
|---|---:|
| US air | 20 days |
| Germany air | 25 days |
| Card air / 卡航 | 40 days |
| Unknown | infer from site if possible; otherwise default to air and state the assumption |

Full lead time includes purchase, packing/quality check, handoff to logistics, transport, FBA receiving, and first shelf availability. Account for the reality that after arrival, only about 30%-50% may become available within 7 days.

## Replenishment Logic

The script calculates sales velocity, trend class, and three scenarios:

- Conservative: prevents near stockout while controlling inventory.
- Standard: default recommendation, balancing trend and lead time.
- Aggressive: for new products, promotion periods, clear acceleration, or long lead time risk.

Trend classes:

- 加速款: recent velocity is meaningfully above 7/14/30 day velocity.
- 稳定款: 7/14/30 day velocity is similar.
- 衰退款: recent velocity is meaningfully below 30 day velocity.
- 疑似断货款: FBA stock is 0 or very low, recent sales are suppressed, but 30/60/90 day sales exist.
- 清库款: product label contains 清库; do not recommend purchase by default unless the user explicitly asks.

When the user requests a special target such as `备 40 天库存` or `备 3 个月库存`, calculate:

`need = max(0, weighted_daily_sales * target_coverage_days - covered_stock)`

When the user requests lead time such as `备货时间 40 天`, set the lead time, then still add the scenario buffer days.

## Script Usage

Run from the skill directory:

```bash
python scripts/calculate_replenishment.py \
  --input "/path/to/asin补货建议.xlsx" \
  --format json
```

Optional arguments:

```bash
--lead-time-days 40
--target-coverage-days 90
--marketplace us|de
--transport air|card-air
--unit-weight-kg 0.33
--min-shipment-kg 23
--include-local-in-coverage
```

Use `--format table` for a quick terminal preview. Prefer JSON for final Codex answers.

## Output Expectations

Default final answer is a Chinese chat table, not an Excel file. Include:

- ASIN / MSKU / 产品标签
- 3天、7天、14天、30天销量
- FBA库存、FBA在途、AWD库存、AWD在途、本地仓可用
- 趋势判断
- 保守 / 标准 / 激进补货量
- 默认推荐补货量
- 可立即发 FBA 数量
- 还需采购/生产数量
- Key reason in plain Chinese

Call out execution contradictions, especially when platform suggested FBA shipment exceeds local warehouse availability. Treat platform suggestions as reference signals, not the final answer.
