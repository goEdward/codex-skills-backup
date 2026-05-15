# Codex Skills Backup

Private backup repository for selected local Codex/Claude skills.

## Structure

- `skills/amazon-operations`
  - `amazon-ads-optimizer`
  - `fba-replenishment-planner`
  - `listing-generation`
- `skills/automation-and-integration`
  - `composio-cli`
- `skills/image-generation`
  - `bannan-2`
  - `bannan-pro`
  - `gpt-image-2`
- `skills/web-and-browser`
  - `web-access`

## Included Skills

| Skill | Category | Source |
|---|---|---|
| `amazon-ads-optimizer` | Amazon operations | `~/.codex/skills` |
| `fba-replenishment-planner` | Amazon operations | `~/.codex/skills` |
| `listing-generation` | Amazon operations | `~/.cc-switch/skills` |
| `composio-cli` | Automation and integration | `~/.agents/skills` |
| `bannan-2` | Image generation | `~/.codex/skills` |
| `bannan-pro` | Image generation | `~/.codex/skills` |
| `gpt-image-2` | Image generation | `~/.codex/skills` |
| `web-access` | Web and browser | `~/.codex/skills` |

## Notes

- This repository is organized for backup and reuse.
- Original skill folder contents are preserved as much as possible.
- Local macOS metadata, generated outputs, and Python caches are ignored.
- Image generation scripts in this backup expect `KUAI_API_KEY` from the environment; local hardcoded keys are intentionally not committed.
