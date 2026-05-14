---
name: amazon-ads-optimizer
description: Analyze Amazon Advertising Excel/CSV search term reports for US or DE marketplaces using the shared ASIN/SKU product database.
metadata:
  short-description: 广告优化
---

# 广告优化

Use this skill only after the user explicitly asks Codex to use `amazon-ads-optimizer` or clearly requests the standard Amazon Ads optimizer workflow. Do not activate it automatically from file uploads or generic words such as `分析`; if the intent is ambiguous, ask whether to run this skill.

This skill analyzes uploaded Amazon Ads search-term `.xlsx`, `.xlsm`, `.csv`, or `.tsv` files. For legacy `.xls`, first convert it with a spreadsheet library, then run the workflow. It supports:

- Ad-data-only analysis.
- Ad data + product dashboard analysis for advertising, listing, and product operation recommendations.
- Single-period analysis when one ad report is supplied.
- Dual-period analysis when the user supplies a recent ad report and a longer baseline/historical ad report.
- Ad-group scoped analysis when the report contains `广告组`, `广告组名称`, or equivalent ad group columns.
- Matching ad files to the skill-local product database.

## Manual Skill Invocation

When the user manually invokes this skill in Codex, treat uploaded Amazon ad search-term files as an explicit request to run the full standard workflow. The user can upload one ad file for normal single-period analysis, or upload two ad files for recent-vs-baseline comparison. The user can optionally upload a product dashboard file and does not need to type the skill name again.

If this skill was not explicitly invoked and the user's intent is unclear, do not run it just because an Amazon Ads file is present. Ask whether they want the full `amazon-ads-optimizer` workflow.

## Core Files

- Product database: `references/products.json` in this skill directory. This is the default machine-readable source of truth.
- Human-readable product mirror: `references/products.yaml`. It mirrors `products.json` for inspection, but scripts read JSON by default.
- Report contract: `references/report_contract.md`.
- Data preparation script: `scripts/prepare_amazon_analysis.py`.
- Product DB helper: `scripts/product_db.py`.

Load `references/report_contract.md` when producing or auditing the final report. Otherwise prefer running the scripts.

## Product Matching

1. Match the product before analysis using this priority:
   - Product key, ASIN, SKU, or alias explicitly supplied by the user.
   - ASIN/SKU/product key/alias in the ad file name.
   - ASIN/SKU/product key/alias in the recent or baseline ad file names.
   - ASIN/SKU/product key/alias in the product dashboard file name.
   - Identifier columns inside the uploaded files, such as ASIN/SKU/product-key-like columns.
   - Strong product clues in `所在广告活动`, ad group names, and `用户搜索词`, especially user-defined Chinese campaign/ad group names that contain product aliases or product-category phrases.
2. Product facts must come from `references/products.json` or from the user's latest message. Do not invent missing title, bullets, materials, models, sizes, audience, or Target ACoS.
   If campaign/ad-group/search-term clues are weak or match multiple products, stop and ask the user to confirm the product instead of forcing a match.
3. If a product dashboard file contains operational metrics but not title/bullets, use it only for performance context; do not treat it as a source of listing facts.
4. If no product matches and the user did not provide product facts, **immediately stop and ask** for product title/bullets/compatibility before final analysis. Do not proceed to report generation — this is a hard stop to avoid wasting tokens.
5. If multiple products match, **immediately stop and ask** the user to choose one before continuing.
6. If exactly one product matches, briefly show the matched ASIN, product key, product title, Target ACoS, average order value/price, and gross margin as one standalone line before Section 1. Do not place this confirmation inside Section 3.
7. When the user provides reliable product facts for a new ASIN, update `references/products.json` through `scripts/product_db.py`; it will also refresh the `references/products.yaml` mirror.
8. Product database entries should include `average_order_value`, `gross_margin_range`, and `baseline_cvr` (from dashboard or historical data) whenever available. Accept AOV and gross margin as a single value or a range; ranges use the midpoint for profitability thresholds.

## Click and Spend Thresholds

Zero-order (no conversions) click-signal tiers:

- `0-2 clicks`: low signal. Observe only unless obvious semantic mismatch.
- `3-5 clicks`: weak signal. Review relevance and spend; avoid aggressive global negatives unless semantic mismatch is clear.
- `6-9 clicks`: medium signal. Review relevance and spend; consider negative exact when spend is meaningful and intent is weak.
- `10+ clicks`: strong signal. Prioritize review. `20+ clicks` is very strong waste — negative or bid down unless highly relevant.

Spend tolerance when AOV and gross margin are available (estimated gross profit = `AOV × gross_margin_midpoint`):

- Watch: zero-order spend >= `0.3 × gross profit per order`.
- Strong action: >= `0.6 × gross profit per order`.
- Critical waste: >= `1.0 × gross profit per order`.

If AOV or gross margin is missing, use relative spend/click ranking and note that tolerance is provisional.

## Bid Feasibility and CVR Health Check

For converting or high-click terms, evaluate economics and conversion health together.

**Bid feasibility** (requires AOV, CVR, Target ACoS — skip and note if any is missing):

- `Max CPC = Target ACoS × AOV × CVR`. CPC above this means the keyword cannot hit target ACoS — flag as economically unviable.
- `Min ACoS = CPC / (AOV × CVR)`. Show alongside actual ACoS for converting terms.
- If required CPC far exceeds Max CPC, suggest long-tail variants (lower CPC, often higher CVR) instead of forcing the root keyword.

**CVR health** — baseline CVR priority:

1. `baseline_cvr` from product database (from dashboard session CVR or long-term ad data — stable, high confidence).
2. Fallback: weighted average CVR from current ad data (total converting orders ÷ total converting clicks). Confidence depends on data volume: `≥ 100 converting clicks` = medium, `< 100` = low.

The script outputs `cvr_baseline` with `value`, `source`, and `confidence`. **When confidence is `low`, skip CVR health tier evaluation entirely** — do not flag keywords as "转化率风险" or "高风险" based on an unreliable baseline. Bid feasibility (Min ACoS, Max CPC) still applies since it uses each keyword's own CVR.

When confidence is `medium` or `high`, apply health tiers (compare each keyword's CVR to baseline):

- `CVR ≥ baseline`: healthy, keyword sustains traffic. Safe to scale.
- `CVR 50%-100% of baseline`: weak conversion. Flag as "转化率风险" — low ACoS may be unsustainable if CPC rises. Observe, don't increase budget.
- `CVR < 50% of baseline`: high risk. Current low ACoS is fragile. Control bid or find long-tail alternatives.

Conversely: high ACoS + CVR above baseline = keyword converts well but CPC is too expensive — optimize bid downward, don't negate.

**Efficient scale signal** — for converting terms, flag "放量机会/疑似预算或流量受限" when semantic fit is not `mismatch`, ACoS is materially below Target ACoS (about `≤ 80%` of target), and CVR is healthy or not high-risk. If spend/click volume is low (especially low daily spend/clicks when date range is known), recommend test-scale: Manual Exact isolation, modest bid/budget increase, and continued ACoS monitoring. Do not state "budget exhausted" unless actual budget status is available.

Apply in the report:
1. Section 1 (converting terms): show Min ACoS and CVR health flag.
2. Section 2 (click-only terms): show `Required CVR = CPC / (Target ACoS × AOV)` and compare to product average CVR to judge testing viability.
3. Section 3: follow `references/report_contract.md`; keep it campaign-first and table-led when campaign data exists.

## Standard Workflow

1. Prepare the structured input package.

Single-period mode, used when the user supplies one ad search-term report:

```bash
SKILL_DIR="$HOME/.codex/skills/amazon-ads-optimizer"
python "$SKILL_DIR/scripts/prepare_amazon_analysis.py" \
  --ad-file "/path/to/ad-search-term.xlsx" \
  --product-file "/path/to/product-dashboard.xlsx"
```

Dual-period mode, used when the user supplies a recent report and a longer baseline/historical report:

```bash
SKILL_DIR="$HOME/.codex/skills/amazon-ads-optimizer"
python "$SKILL_DIR/scripts/prepare_amazon_analysis.py" \
  --recent-ad-file "/path/to/recent-2026-04-01_2026-04-27.xlsx" \
  --baseline-ad-file "/path/to/baseline-2026-01-01_2026-04-27.xlsx" \
  --product-file "/path/to/product-dashboard.xlsx"
```

Resolve `SKILL_DIR` from the directory that contains this `SKILL.md`; do not hardcode a username-specific absolute path in reusable instructions. The script defaults to `references/products.json` in this skill directory. Omit `--product-file` for ad-data-only analysis. Add `--asin`, `--product-key`, `--marketplace`, `--target-acos`, `--average-order-value`, or `--gross-margin-range` when the user specifies them. Use `--product-db` or `AMAZON_ADS_PRODUCT_DB` only when the user explicitly asks to use another product database. The script extracts date ranges such as `2026-01-01_2026-04-27` from file names when present.

2. Inspect `analysis_package.json` for product match status, required column validation, account macro summary, aggregation counts, converting terms, click-only terms, candidate actions, ad group conflicts, period comparison status, and product dashboard summary.

**Hard stop**: If the script output contains `"action_required"`, do NOT proceed to step 3. Instead, immediately relay the `action_message` to the user and wait for them to provide the needed information. This prevents wasting tokens on a report that lacks semantic grounding. Specifically:
- `"fix_required_columns"`: One or both supplied ad files are missing `用户搜索词`, `广告订单量`, `广告花费`, or `广告点击量`. Ask the user to re-export the report or confirm the correct column mapping before continuing.
- `"ask_user_for_product_facts"`: No product matched. Ask the user for product title, bullets, compatibility, target ACoS, and other relevant facts before continuing.
- `"ask_user_to_choose_product"`: Multiple products matched. Show the candidate keys and ask the user to pick one.
If product matching succeeds, show `product_match_message` once before Section 1.

The generated `analysis_package.json` must stay compact enough for Claude file-read limits. Full aggregated search-term data is written separately as `search_terms_aggregated.csv` and `search_terms_aggregated.jsonl` in the same output directory. If baseline data is supplied, baseline sidecar files are also created. If ad group columns are present, `search_terms_by_ad_group.csv` and `.jsonl` are created. Do not read sidecar files by default; open them only when the compact package does not answer the question, when the same term needs ad-group or campaign verification, when you need to inspect a period-comparison edge case, or when the user explicitly asks for a deeper long-tail review.

3. Build an internal structured decision plan before writing the report. This is especially important for GPT-family models.
   - Start from `account_macro_summary`, candidate guardrails, manual keyword seeds, diagnostics, `campaign_action_candidates`, and scoped conflict actions.
   - For every term that becomes an action, verify: exact source keyword, orders/spend/clicks/CPC/ACoS/CVR, semantic fit to product facts, performance signal, recommended action, scope, and confidence.
   - Mark low-ACoS, healthy-CVR converting terms with low volume as scale opportunities, not negatives; phrase budget language as "疑似预算或流量受限" unless budget status is present.
   - If `campaign_action_candidates` has rows, render them as the Section 3 campaign suggestion table.
   - Do not output the internal decision plan unless the user explicitly asks for it.

4. Read `references/report_contract.md` and the generated `analysis_prompt.md`, then produce the required five-section report directly in the final response. Chinese-first; preserve source-language keywords exactly in keyword tables.

5. Before finalizing, self-audit:
   - Metrics recalculated from totals, not row averages.
   - No translated keywords in keyword/copy tables.
   - No converting term in negatives unless clear semantic mismatch.
   - Negative Exact vs Phrase scope is appropriate (phrase only for category/compatibility roots).
   - Ad-group conflicts scoped to the weak ad group, not global negatives.
   - Period comparison: historically good terms get diagnostic treatment before negatives.
   - Bid feasibility check applied where data allows.
   - Low-ACoS/high-CVR converting terms with low volume are surfaced as scale opportunities when supported.
   - Section 5 excludes protected terms, ad-group-scoped conflict terms, historically good terms, and low-confidence semantic guesses.
   - Root-protected terms are never added as Negative Phrase; exact negatives for them include explicit caution.

## Required Ad Column Mapping

Normalize headers by trimming spaces.

| Chinese Column | Meaning |
|---|---|
| `用户搜索词` | Customer Search Term |
| `广告订单量` | Ad Orders |
| `广告花费` | Ad Spend |
| `广告点击量` | Ad Clicks |
| `广告转化率` | Conversion Rate / CVR |
| `ACoS` | ACoS |
| `CPC` | Cost Per Click |
| `匹配类型` | Match Type |
| `所在广告活动` | Campaign Name |
| `广告组` / `广告组名称` / `广告组名` | Ad Group |
| `活动类型` | Campaign Type |
| `日期` | Date if exported |
| `广告曝光量` | Impressions |
| `广告销售额` | Ad Sales Revenue |
| `广告笔单价` | Average Order Value / Ad Sales per Order |
| `ROAS` | Return on Ad Spend |
| `用户搜索词翻译` | Reference only; never output it as a keyword |

Required columns: `用户搜索词`, `广告订单量`, `广告花费`, `广告点击量`.

For ACoS/ROAS, use `广告销售额` if present. If absent, estimate sales by summing row-level `广告笔单价 × 广告订单量`. If both sales and average order value are missing, mark ACoS/ROAS as `N/A`.

## Aggregation and Metrics

Aggregate by exact source-language `用户搜索词` (trimmed). Sum orders, spend, clicks, impressions, and ad sales. Recalculate CVR, CPC, ACoS, ROAS from totals — never average row-level rates.

- Converting / 出单词: aggregated orders > 0.
- Click-only / 只点击不出单: orders = 0, clicks > 0.

For ACoS/ROAS, use `广告销售额` if present; otherwise estimate from `广告笔单价 × 广告订单量`. If both are missing, mark as `N/A`.

## Semantic and Targeting Rules

Negative: different product type, attribute conflicts, compatibility mismatch, wrong audience/size/use case. Use Negative Phrase for wrong category/compatibility roots; Negative Exact for broad/generic budget drains where phrase would block useful traffic.

Retain: valid synonyms, same-product-type competitor brands, compatible model terms, converting traits backed by product facts.

When a term performs well in one ad group but poorly in another, scope the action to the weak ad group. In dual-period mode, treat historically good but recently weak terms as diagnostic/bid candidates before negatives.

Manual Exact: converting terms, high-intent long tails, viable competitor terms. Manual Phrase: mid-length phrase patterns (product + attribute, model/use-case phrases). Manual Broad: core category roots, attributes, use cases, exploratory terms.

## Output Expectations

Follow the five-section format in `references/report_contract.md`. Keep Section 3 table-led and airy; the contract is the source of truth for exact output placement.

Spend and CPC: two decimals. ACoS and CVR: percentages with two decimals when calculable. Keyword copy tables must contain source-language keywords only.
