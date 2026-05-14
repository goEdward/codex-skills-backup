---
name: listing-generation
description: Only use when the user manually selects this Amazon listing generation skill in the UI. Never auto-trigger from ASIN data, Amazon listing requests, titles, bullets, product descriptions, or keyword lists unless this skill is explicitly selected. When selected, generate policy-conscious Amazon listing content, especially titles and five bullet points, from competitor ASIN/product data and user-provided keywords.
metadata:
  short-description: 手动生成亚马逊标题、五点和详情描述
---

# listing 生成

Use this skill only after the user manually selects `listing-generation` in the UI. Do not activate it automatically from ordinary Amazon listing requests, ASIN examples, keyword lists, product titles, bullet points, pasted competitor listings, or product data.

When selected, use it to generate Amazon listing content from user-provided product/competitor data. The primary deliverables are:

- Amazon title generation.
- Five bullet point generation.
- Product description generation.
- Conflict detection and keyword/compliance analysis in Simplified Chinese.

## Manual Skill Invocation

If this skill was not manually selected, do not run this workflow for any reason. Answer normally, or ask the user to manually select this skill before using the specialized listing prompt.

If this skill was manually selected, treat the user's message as the raw listing context. The user may provide structured ASIN blocks, free-text competitor title/bullet data, specific child ASIN mode data, title keywords, bullet keywords, or partial product facts.

## Standard Workflow

1. Read [references/listing_generation_prompt.md](references/listing_generation_prompt.md).
2. Use the user's latest message as the `<context>` data for that prompt. Treat examples, labels, and bracketed placeholders inside the prompt as instructions, not product facts.
3. Preserve the prompt's conflict-detection, factual-basis, source-language, brand-exclusion, keyword-validation, anti-copy, character-count, and output-structure rules.
4. Generate the final output directly in chat. Do not create local files unless the user explicitly asks for an export.
5. If the prompt triggers Clarification Fallback, output only the conflict report and clarification questions requested by the prompt.

## Input Flexibility

Accept these common user input styles:

- Multiple competitor ASINs with titles and numbered selling points, usually five but sometimes more or fewer.
- A target child ASIN plus optional non-target ASINs for market observation.
- Product facts followed by "标题要保留的关键词" and "五点" keywords.
- Keyword-first input where bare "标题:" and "五点:" sections appear before the competitor/ASIN data.
- Unlabeled competitor blocks where a standalone product title line is followed by numbered bullets.
- Free-form product data that contains titles, bullets, descriptions, brand names, category, marketplace, or character limits.

Map obvious Chinese labels into the prompt fields where possible:

- `标题要保留的关键词` or `标题关键词` -> `Title Extra Keywords`.
- `五点`, `五点关键词`, `描述关键词` -> `Bullets & Description Extra Keywords`.
- `子 asin` or `指定子 asin` -> `Listing Scope Mode = specific-child-ASIN` and `Target Child ASIN`.
- `站点`, `站点 US`, `Marketplace`, or marketplace codes such as `US` -> `Marketplace`.

Specific-child shorthand: if the user writes `子 asin` without an ASIN value, then immediately provides exactly one labeled ASIN block before keyword sections or other competitor blocks, treat that first labeled ASIN as the target child ASIN. Later blocks are non-target market-observation blocks unless explicitly marked as the target.

When `子 asin` is followed by a section header such as `以下是 1 款...`, treat that first section as the target-child section if it contains exactly one labeled ASIN/product block. Later section headers such as `以下是 2 款...` are non-target reference sections unless explicitly marked as target.

If `子 asin` is followed directly by unlabeled product blocks, treat the first unlabeled product block as the target child factual basis and all later unlabeled/labeled blocks as non-target reference data unless explicitly marked otherwise. Separator lines such as `---` and one or more blank lines may divide unlabeled product blocks.

Position rule: before the first detected product/ASIN/competitor block, bare labels such as `标题:` and `五点:` mean keyword candidates. Inside a product/ASIN/competitor block, the same labels mean that block's title and bullet data.

Unlabeled block rule: a standalone line that looks like a product title followed by numbered lines (`1.`, `2.`, etc.) should be parsed as one competitor/product block even if no `产品`, `ASIN`, `标题`, or `五点描述` labels are present. Input selling-point counts may be 1-N items; do not assume exactly five source bullets. A new standalone title line after a completed numbered bullet list starts the next block, whether separated by `---`, one or more blank lines, or just a normal line break.

When the user gives ambiguous data but enough information exists to apply the prompt safely, proceed. Ask a short clarification only when the prompt requires Clarification Fallback or the active target ASIN cannot be identified.

## Notes

The bundled prompt is intentionally strict. Do not weaken its zero-hallucination, Amazon policy, competitor-brand masking, or conflict-detection rules unless the user explicitly asks to edit the skill itself.
