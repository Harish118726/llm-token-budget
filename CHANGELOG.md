# Changelog

## 0.2.0 (2027-01-02)
### Fixed
- Current vendor list prices with cache read, cache write and long-prompt rates.
- Model IDs are matched exactly (a trailing release date is allowed), never by substring.
- Empty prompt folders exit 2. Forecast budget gates exit 2 when rows cannot be priced.
- Anthropic cache tokens and OpenAI reasoning tokens are counted correctly.
- GitHub annotation and composite action injection hardening.
- The dashboard no longer invents a budget.
- `gpt-6.3-astra` from 0.1.0 is replaced by `gpt-6.2-astra`, the ID on OpenAI's pricing page.

### Added
- Dockerfile, package build and release asset workflows, Dependabot, issue and PR templates, security policy.

- **Pricing & Estimation Upgrades:** Added `cached_input_per_1m`, `reasoning_per_1m`, `batch_discount_pct`, `context_window`, and `updated_at` metadata to `pricing.json`; added `--cached-ratio`, `--reasoning-tokens`, `--batch`, `compare`, and `validate-pricing` commands; added strict numeric rate validation, `sanitize_cell()`, and clean exit code `2` CLI error handling.
- **Multi-Provider Streaming Usage Engine (`usage.py`):** Constant-memory O(1) `iter_usage_records()` supporting **OpenAI**, **Anthropic**, **Google Gemini**, and generic **JSONL/CSV** logs; added `analyze` (multi-dimensional attribution & untagged spend), `forecast`, `diff`, and `anomalies` (Median/MAD spend spikes + new expensive model adoption + `--policy` suppressions + `--fail-on`).
- **CI/CD & Webhooks (`reporting.py`):** Added `init --tier individual|smb|enterprise` (`.llm-token-budget.json` auto-discovery), `--format github`, `--format sarif` (**SARIF v2.1.0**), `--format slack`, and `--format discord`.
- **Offline HTML Dashboard (`dashboard.py`):** Self-contained, air-gapped dark/light HTML report (`llm-dashboard.html`, ~10–11 KB) with strict CSP `<meta>` header, `_safe_json()` XSS protection, SVG trend chart, model/team/tag bars, anomaly triage table, and formula-safe CSV export.
- **Zero-Cost Automation:** Added `action.yml`, `.pre-commit-hooks.yaml`, `.github/workflows/example-weekly-llm-finops.yml`, `.github/workflows/example-dashboard-pages.yml`, `scripts/benchmark.py`, and `examples/sample_usage_45d.jsonl`.

## 0.1.0 (2026-12-31)
- Initial MIT release (`estimate` and `models` CLI commands).
