# Skills Index

## Amazon Operations

### `amazon-ads-optimizer`
- Purpose: analyze Amazon Ads search-term reports and generate optimization recommendations.
- Key assets: `scripts/prepare_amazon_analysis.py`, product database, report contract.
- Source path: `~/.codex/skills/amazon-ads-optimizer`

### `fba-replenishment-planner`
- Purpose: analyze Amazon FBA replenishment exports and recommend restocking quantities.
- Key assets: `scripts/calculate_replenishment.py`
- Source path: `~/.codex/skills/fba-replenishment-planner`

### `listing-generation`
- Purpose: generate Amazon listing titles, bullets, and descriptions from structured context.
- Key assets: `references/listing_generation_prompt.md`
- Source path: `~/.cc-switch/skills/listing-generation`

## Automation And Integration

### `composio-cli`
- Purpose: operate Composio CLI for tool execution, linking accounts, proxy API access, and scripted workflows.
- Key assets: troubleshooting, power-user examples, and developer-project references.
- Source path: `~/.agents/skills/composio-cli`

## Image Generation

### `bannan-2`
- Purpose: generate or edit images with KUAI Bannan 2 / Nano Banana 2 using `gemini-3.1-flash-image-preview`.
- Key assets: `scripts/generate.py`, `scripts/generate.sh`, Codex agent metadata.
- Source path: `~/.codex/skills/bannan-2`
- Backup note: remote script reads `KUAI_API_KEY` from the environment.

### `bannan-pro`
- Purpose: generate or edit images with KUAI Bannan Pro / Nano Banana Pro using `gemini-3-pro-image-preview`.
- Key assets: `scripts/generate.py`, `scripts/generate.sh`, Codex agent metadata.
- Source path: `~/.codex/skills/bannan-pro`
- Backup note: remote script reads `KUAI_API_KEY` from the environment.

### `gpt-image-2`
- Purpose: generate, edit, and compose images with KUAI GPT-Image-2 using `gpt-image-2`.
- Key assets: `scripts/generate.py`, `scripts/generate.sh`, Codex agent metadata.
- Source path: `~/.codex/skills/gpt-image-2`
- Backup note: remote script reads `KUAI_API_KEY` from the environment.

## Web And Browser

### `web-access`
- Purpose: handle browser-based and network-based tasks with CDP-backed workflows.
- Key assets: `scripts/check-deps.mjs`, `scripts/cdp-proxy.mjs`, site pattern references.
- Source path: `~/.codex/skills/web-access`
