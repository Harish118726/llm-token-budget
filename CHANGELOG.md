# Changelog

## 0.1.0 (2026-12-31)

- Initial MIT release.
- `estimate` and `models` commands with a `--max-monthly-usd` CI budget gate.
- Exit codes: 0 within budget, 1 over budget, 2 usage or input error.
- Editable JSON pricing catalog (list prices as of 2026-12-31) with long-context tiers and `--pricing` override.
- Zero runtime dependencies (Python 3.9+ standard library only).
