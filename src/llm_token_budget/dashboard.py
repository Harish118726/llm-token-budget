"""Self-contained offline HTML LLM cost & anomaly dashboard (zero CDN, zero deps, $0 cost)."""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

from llm_token_budget.estimator import sanitize_cell
from llm_token_budget.usage import analyze_usage, detect_usage_anomalies


def _safe_json(obj: Any) -> str:
    return (
        json.dumps(obj, separators=(",", ":"))
        .replace("<", r"\u003c")
        .replace(">", r"\u003e")
        .replace("&", r"\u0026")
    )


def build_dashboard_html(
    path: str | Path,
    budget_usd: float | None = None,
    required_tags: tuple[str, ...] = ("team", "feature", "env"),
    policy_path: str | Path | None = None,
    pricing_path: str | Path | None = None,
) -> str:
    summary = analyze_usage(
        path=path,
        group_by=("provider", "model", "team", "feature"),
        pricing_path=pricing_path,
        required_tags=required_tags,
    )
    anoms = detect_usage_anomalies(
        path=path,
        policy_path=policy_path,
        pricing_path=pricing_path,
    )
    days = max(summary["observed_days"], 1)
    projected = summary["total_cost_usd"] / days * 30.0
    bud = budget_usd

    payload = {
        "file": sanitize_cell(Path(path).name),
        "rows": summary["rows"],
        "unknownModels": summary["unknown_model_rows"],
        "totalCost": summary["total_cost_usd"],
        "projected": round(projected, 2),
        "budget": bud,
        "inputTokens": summary["total_input_tokens"],
        "cachedTokens": summary["total_cached_tokens"],
        "outputTokens": summary["total_output_tokens"],
        "reasoningTokens": summary["total_reasoning_tokens"],
        "cacheHitPct": summary["cache_hit_pct"],
        "untaggedSpend": summary["untagged_spend_usd"],
        "tagCoverage": summary["tag_coverage_pct"],
        "daily": [{"d": d, "v": v, "t": summary["daily_tokens"].get(d, 0)} for d, v in summary["daily_cost"].items()],
        "providers": summary["groups"].get("provider", {}),
        "models": summary["groups"].get("model", {}),
        "teams": summary["groups"].get("team", {}),
        "anomalies": [
            {
                **a,
                "model": sanitize_cell(a["model"]),
                "feature": sanitize_cell(a["feature"]),
            }
            for a in anoms["anomalies"]
        ],
        "suppressed": anoms["suppressed_count"],
    }

    return (
        _TEMPLATE
        .replace("__FILE__", html.escape(Path(path).name))
        .replace("__DATA__", _safe_json(payload))
    )


def write_dashboard(
    input_path: str | Path,
    output_path: str | Path,
    budget_usd: float | None = None,
    required_tags: tuple[str, ...] = ("team", "feature", "env"),
    policy_path: str | Path | None = None,
    pricing_path: str | Path | None = None,
) -> Path:
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        build_dashboard_html(
            path=input_path,
            budget_usd=budget_usd,
            required_tags=required_tags,
            policy_path=policy_path,
            pricing_path=pricing_path,
        ),
        encoding="utf-8",
    )
    return out


_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline';">
<title>llm-token-budget Dashboard — __FILE__</title>
<style>
:root{--bg:#09090b;--surf:#111113;--surf2:#18181b;--line:#27272a;--tx:#f4f4f5;--mut:#a1a1aa;--ac:#38bdf8;--ok:#34d399;--warn:#fbbf24;--bad:#f87171}
html[data-theme="light"]{--bg:#f8fafc;--surf:#fff;--surf2:#f1f5f9;--line:#e2e8f0;--tx:#0f172a;--mut:#475569;--ac:#0284c7;--ok:#059669;--warn:#d97706;--bad:#dc2626}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--tx);font:13px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",Inter,sans-serif}
.num{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-variant-numeric:tabular-nums}
.wrap{max-width:1240px;margin:0 auto;padding:18px 20px 44px}
header{display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;border-bottom:1px solid var(--line);padding-bottom:12px;margin-bottom:14px}
h1{font-size:17px;margin:0}h2{font-size:12px;text-transform:uppercase;letter-spacing:.03em;color:var(--mut);margin:0 0 10px}
button{background:var(--surf2);color:var(--tx);border:1px solid var(--line);border-radius:6px;padding:5px 10px;font:12px inherit;cursor:pointer}
.g4{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin-bottom:12px}
.g2{display:grid;grid-template-columns:minmax(0,1.5fr) minmax(0,1fr);gap:12px;margin-bottom:12px}
.card{background:var(--surf);border:1px solid var(--line);border-radius:8px;padding:13px 14px}
.kv{font-size:21px;font-weight:600;margin:4px 0}.mut{color:var(--mut);font-size:11.5px}
.bar{height:6px;background:var(--surf2);border-radius:999px;overflow:hidden;margin-top:6px}.bar i{display:block;height:100%}
.row{margin-bottom:8px}.row-top{display:flex;justify-content:space-between;font-size:11.5px}
table{width:100%;border-collapse:collapse;font-size:12px}th,td{padding:7px 8px;border-bottom:1px solid var(--line);text-align:left}th{color:var(--mut);font-size:10.5px;text-transform:uppercase}
.r{text-align:right}.sev{font-size:10px;font-weight:700;padding:2px 6px;border-radius:4px;background:var(--surf2)}
.sev.CRITICAL,.sev.HIGH{color:var(--bad)}.sev.MEDIUM{color:var(--warn)}
@media(max-width:760px){.g4,.g2{grid-template-columns:1fr}}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div><h1>llm-token-budget FinOps Dashboard</h1><div class="mut num">__FILE__ · v0.2.0 · Offline air-gapped</div></div>
    <div style="display:flex;gap:6px">
      <button type="button" onclick="toggleTheme()">Theme</button>
      <button type="button" onclick="exportCSV()">Export CSV</button>
      <button type="button" onclick="copyBrief()">Copy Brief</button>
      <button type="button" onclick="window.print()">Print</button>
    </div>
  </header>
  <div class="g4" id="kpis"></div>
  <div class="g2">
    <div class="card"><h2>Daily LLM Spend Trend</h2><div id="chart"></div></div>
    <div class="card"><h2>Budget Burn &amp; Spend by Model</h2><div id="models"></div></div>
  </div>
  <div class="g2">
    <div class="card"><h2>Spend by Team</h2><div id="teams"></div></div>
    <div class="card"><h2>Tag Allocation Coverage</h2><div id="tags"></div></div>
  </div>
  <div class="card"><h2>Anomaly Triage Queue</h2><div id="anoms"></div></div>
</div>
<script id="rawData" type="application/json">__DATA__</script>
<script>
const D = JSON.parse(document.getElementById('rawData').textContent);
const esc = s => String(s??'').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt = n => '$' + Number(n||0).toLocaleString(undefined,{minimumFractionDigits:2,maximumFractionDigits:2});
function toggleTheme(){const h=document.documentElement;h.dataset.theme=h.dataset.theme==='dark'?'light':'dark';}
function csvSafe(v){let s=String(v??'');if(/^[=+\-@\t\r]/.test(s))s="'"+s;return '"'+s.replace(/"/g,'""')+'"';}
function exportCSV(){const h=['Severity','Date','Model','Feature','Actual','Baseline','Delta'];const r=D.anomalies.map(a=>[a.severity,a.date,a.model,a.feature,a.actual_usd,a.baseline_usd,a.delta_usd].map(csvSafe).join(','));const b=new Blob([[h.join(','),...r].join('\n')],{type:'text/csv'});const u=URL.createObjectURL(b),a=document.createElement('a');a.href=u;a.download='llm-anomalies.csv';a.click();URL.revokeObjectURL(u);}
function copyBrief(){const t=`# LLM FinOps Brief (${D.file})\n- Spend: ${fmt(D.totalCost)} | 30d Run Rate: ${fmt(D.projected)} / Budget ${D.budget === null ? 'not set' : fmt(D.budget)}\n- Cache Hit: ${D.cacheHitPct}% | Anomalies: ${D.anomalies.length} | Untagged: ${fmt(D.untaggedSpend)}`;if(navigator.clipboard)navigator.clipboard.writeText(t);}

const hasBudget = D.budget !== null;
const burn = hasBudget ? Math.min(100, D.projected / Math.max(D.budget, 1) * 100) : 0;
const bCol = hasBudget && D.projected > D.budget ? 'var(--bad)' : (burn > 85 ? 'var(--warn)' : 'var(--ok)');
document.getElementById('kpis').innerHTML = `
  <div class="card"><div class="mut">Total LLM Spend</div><div class="kv num">${fmt(D.totalCost)}</div><div class="mut num">${D.rows.toLocaleString()} API logs</div></div>
  <div class="card"><div class="mut">30-Day Run Rate</div><div class="kv num">${fmt(D.projected)}</div><div class="bar"><i style="width:${burn.toFixed(1)}%;background:${bCol}"></i></div><div class="mut num">${hasBudget ? burn.toFixed(0) + '% of ' + fmt(D.budget) + ' budget' : 'No budget set'}</div></div>
  <div class="card"><div class="mut">Prompt Cache Hit Rate</div><div class="kv num">${D.cacheHitPct}%</div><div class="mut num">${D.cachedTokens.toLocaleString()} / ${D.inputTokens.toLocaleString()} in tok</div></div>
  <div class="card"><div class="mut">Active Anomalies</div><div class="kv num">${D.anomalies.length}</div><div class="mut num">${D.suppressed} suppressed · ${D.unknownModels} unknown model rows</div></div>`;

const daily = D.daily || [];
if (daily.length) {
  const W=660,H=190,pl=50,pr=12,pt=12,pb=24,pw=W-pl-pr,ph=H-pt-pb,mx=Math.max(...daily.map(x=>x.v),1)*1.12;
  const xs=i=>pl+(daily.length<=1?pw/2:i/(daily.length-1)*pw), ys=v=>pt+ph-(v/mx)*ph;
  const pts=daily.map((x,i)=>`${xs(i).toFixed(1)},${ys(x.v).toFixed(1)}`).join(' ');
  document.getElementById('chart').innerHTML = `<svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto"><polygon points="${xs(0).toFixed(1)},${ys(0)} ${pts} ${xs(daily.length-1).toFixed(1)},${ys(0)}" fill="var(--ac)" fill-opacity=".16"/><polyline points="${pts}" fill="none" stroke="var(--ac)" stroke-width="2"/><text x="${pl-6}" y="${pt+8}" text-anchor="end" fill="var(--mut)" font-size="10" class="num">${fmt(mx)}</text><text x="${pl-6}" y="${pt+ph}" text-anchor="end" fill="var(--mut)" font-size="10" class="num">$0</text></svg>`;
} else {
  document.getElementById('chart').innerHTML = '<div class="mut">No dated usage records found.</div>';
}

function bars(id, map, col){
  const ent=Object.entries(map||{}).slice(0,8), tot=ent.reduce((s,[,v])=>s+Math.max(0,v),0)||1;
  document.getElementById(id).innerHTML = ent.length ? ent.map(([k,v])=>`<div class="row"><div class="row-top"><span>${esc(k)}</span><span class="num">${fmt(v)} (${(v/tot*100).toFixed(1)}%)</span></div><div class="bar"><i style="width:${Math.min(100,Math.max(0,v)/tot*100).toFixed(1)}%;background:${col}"></i></div></div>`).join('') : '<div class="mut">No data.</div>';
}
bars('models', D.models, 'var(--ac)');
bars('teams', D.teams, 'var(--ok)');
document.getElementById('tags').innerHTML = Object.entries(D.tagCoverage||{}).map(([k,p])=>`<div class="row"><div class="row-top"><span>${esc(k)}</span><span class="num">${p}%</span></div><div class="bar"><i style="width:${Math.min(100,p)}%;background:${p>=90?'var(--ok)':'var(--warn)'}"></i></div></div>`).join('') + `<div class="mut num" style="margin-top:6px">Untagged spend: ${fmt(D.untaggedSpend)}</div>`;

document.getElementById('anoms').innerHTML = D.anomalies.length
  ? `<table><thead><tr><th>Severity</th><th>Date</th><th>Model</th><th>Feature</th><th class="r">Actual</th><th class="r">Baseline</th><th class="r">Delta</th></tr></thead><tbody>${D.anomalies.map(a=>`<tr><td><span class="sev ${esc(a.severity)}">${esc(a.severity)}</span></td><td class="num">${esc(a.date)}</td><td>${esc(a.model)}</td><td>${esc(a.feature)}</td><td class="num r">${fmt(a.actual_usd)}</td><td class="num r mut">${fmt(a.baseline_usd)}</td><td class="num r" style="color:var(--bad)">+${fmt(a.delta_usd)}</td></tr>`).join('')}</tbody></table>`
  : '<div class="mut">Zero anomalies detected.</div>';
</script>
</body>
</html>
"""
