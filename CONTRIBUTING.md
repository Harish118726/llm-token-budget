# Contributing to `llm-token-budget`

The easiest high-impact contribution is keeping `src/llm_token_budget/pricing.json` accurate and up to date.

## Updating Model Pricing
1. Edit `src/llm_token_budget/pricing.json` (rates are USD per **1,000,000 tokens**).
2. Cite the official vendor pricing URL in your PR description.
3. Run `pytest -v` and `ruff check src tests` before opening the PR.
