"""Self-contained HTML dashboard generator.

Renders a single dark-themed HTML file (KPI cards + cumulative/daily PnL charts
+ per-symbol table) from a Report. The live runner rewrites this file every tick;
the page auto-refreshes via a meta tag, so an open browser tab keeps updating.

Chart.js is loaded from a CDN (the only external dependency). Everything else is
inline, so the file works by double-clicking it.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from string import Template

from bot.analytics.report import Report

_TEMPLATE = Template(
    """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta http-equiv="refresh" content="$refresh">
<title>Trading Analytics - $account</title>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.1/dist/chart.umd.min.js"></script>
<style>
  :root{--bg:#0a0e17;--card:#111827;--bd:#1f2937;--tx:#e5e7eb;--mut:#9ca3af;
        --grn:#22c55e;--red:#ef4444;--blu:#3b82f6;--pur:#a855f7;--org:#f59e0b;}
  *{box-sizing:border-box;}
  body{margin:0;background:var(--bg);color:var(--tx);
       font-family:ui-sans-serif,system-ui,Segoe UI,Roboto,Arial;padding:24px;}
  .top{display:flex;align-items:center;gap:14px;margin-bottom:20px;}
  h1{font-size:30px;margin:0;font-weight:800;}
  .pill{background:var(--card);border:1px solid var(--bd);border-radius:8px;
        padding:6px 12px;color:var(--mut);font-size:13px;}
  .dot{color:var(--grn);} .status{margin-left:auto;color:var(--mut);font-size:13px;}
  .grid{display:grid;grid-template-columns:repeat(4,1fr);gap:16px;margin-bottom:16px;}
  .card{background:var(--card);border:1px solid var(--bd);border-radius:12px;padding:18px;}
  .label{color:var(--mut);font-size:13px;margin-bottom:8px;}
  .val{font-size:26px;font-weight:700;}
  .sub{color:var(--mut);font-size:12px;margin-top:6px;}
  .charts{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin-bottom:16px;}
  .chartbox{background:var(--card);border:1px solid var(--bd);border-radius:12px;padding:18px;height:340px;}
  .chartbox h3{margin:0 0 12px;font-size:18px;}
  canvas{max-height:270px;}
  table{width:100%;border-collapse:collapse;font-size:14px;}
  th{text-align:right;color:var(--mut);font-weight:500;padding:10px;border-bottom:1px solid var(--bd);}
  th:first-child,td:first-child{text-align:left;}
  td{text-align:right;padding:10px;border-bottom:1px solid var(--bd);}
  .grn{color:var(--grn);} .red{color:var(--red);} .blu{color:var(--blu);}
  .pur{color:var(--pur);} .org{color:var(--org);}
</style>
</head>
<body>
  <div class="top">
    <h1>Analytics</h1>
    <span class="pill"><span class="dot">&#9679;</span> $account</span>
    <span class="pill">PAPER</span>
    <span class="status">$status &middot; updated $generated UTC &middot; auto-refresh ${refresh}s</span>
  </div>

  <div class="grid">
    <div class="card"><div class="label">Net Realized PnL (after fees)</div>
      <div class="val $pnl_color">$pnl</div><div class="sub">equity $equity</div></div>
    <div class="card"><div class="label">Win Rate</div>
      <div class="val grn">$winrate%</div><div class="sub">winning trades</div></div>
    <div class="card"><div class="label">Profit Factor</div>
      <div class="val grn">$pf</div><div class="sub">gross profit / gross loss</div></div>
    <div class="card"><div class="label">Avg Win / Loss</div>
      <div class="val"><span class="grn">$avgwin</span> / <span class="red">$avgloss</span></div>
      <div class="sub">avg PnL per trade</div></div>
    <div class="card"><div class="label">Total Volume</div>
      <div class="val blu">$volume</div><div class="sub">total traded volume</div></div>
    <div class="card"><div class="label">Total Fees</div>
      <div class="val org">$fees</div><div class="sub">total trading fees</div></div>
    <div class="card"><div class="label">Total Trades</div>
      <div class="val pur">$trades</div><div class="sub">Wins $wins | Losses $losses</div></div>
    <div class="card"><div class="label">Prompts Processed</div>
      <div class="val blu">$prompts</div><div class="sub">decision cycles logged</div></div>
  </div>

  <div class="charts">
    <div class="chartbox"><h3>Cumulative PnL</h3><canvas id="cum"></canvas></div>
    <div class="chartbox"><h3>Daily PnL</h3><canvas id="daily"></canvas></div>
  </div>

  <div class="card">
    <h3 style="margin-top:0">Performance by Symbol</h3>
    <table>
      <thead><tr><th>Symbol</th><th>Win Rate</th><th>PnL</th><th>Fees</th>
        <th>Volume</th><th>Wins</th><th>Losses</th><th>Trades</th></tr></thead>
      <tbody>$symbol_rows</tbody>
    </table>
  </div>

<script>
const cum = $cum_json, daily = $daily_json;
const gridc = "rgba(255,255,255,0.05)", muted = "#9ca3af";
new Chart(document.getElementById("cum"), {
  type: "line",
  data: {labels: cum.labels, datasets: [{data: cum.data, borderColor: "#22c55e",
    backgroundColor: "rgba(34,197,94,0.12)", fill: true, tension: 0.25,
    pointRadius: 0, borderWidth: 2}]},
  options: {plugins:{legend:{display:false}},
    scales:{x:{ticks:{color:muted,maxTicksLimit:8},grid:{color:gridc}},
            y:{ticks:{color:muted},grid:{color:gridc}}}}
});
new Chart(document.getElementById("daily"), {
  type: "bar",
  data: {labels: daily.labels, datasets: [{data: daily.data,
    backgroundColor: daily.data.map(v => v >= 0 ? "#22c55e" : "#ef4444")}]},
  options: {plugins:{legend:{display:false}},
    scales:{x:{ticks:{color:muted,maxTicksLimit:10},grid:{color:gridc}},
            y:{ticks:{color:muted},grid:{color:gridc}}}}
});
</script>
</body>
</html>
"""
)


def _money(v: float) -> str:
    return f"${v:,.2f}"


def render(report: Report, out_path: str | Path, account: str = "paper-bot",
           status: str = "running", refresh_s: int = 30) -> None:
    cum = {"labels": [r["t"][:16] for r in report.cumulative],
           "data": [round(r["v"], 2) for r in report.cumulative]}
    daily = {"labels": [r["d"] for r in report.daily],
             "data": [round(r["v"], 2) for r in report.daily]}

    rows = ""
    for s in report.symbols:
        pnl_cls = "grn" if s["pnl"] >= 0 else "red"
        sign = "+" if s["pnl"] >= 0 else ""
        rows += (
            f"<tr><td>{s['symbol']}</td><td>{s['win_rate']:.1f}%</td>"
            f"<td class='{pnl_cls}'>{sign}{_money(s['pnl'])}</td>"
            f"<td class='org'>{_money(s['fees'])}</td>"
            f"<td class='blu'>{_money(s['volume'])}</td>"
            f"<td class='grn'>{s['wins']}</td><td class='red'>{s['losses']}</td>"
            f"<td class='pur'>{s['trades']}</td></tr>"
        )
    if not rows:
        rows = "<tr><td colspan='8' style='color:#9ca3af'>no trades yet</td></tr>"

    pnl_sign = "+" if report.net_realized_pnl >= 0 else ""
    html = _TEMPLATE.substitute(
        refresh=refresh_s,
        account=account,
        status=status,
        generated=datetime.now(tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
        pnl=f"{pnl_sign}{_money(report.net_realized_pnl)}",
        pnl_color="grn" if report.net_realized_pnl >= 0 else "red",
        equity=_money(report.last_equity),
        winrate=f"{report.win_rate:.2f}",
        pf=f"{report.profit_factor:.2f}" if report.profit_factor is not None else "N/A",
        avgwin=_money(report.avg_win),
        avgloss=_money(report.avg_loss),
        volume=_money(report.total_volume),
        fees=_money(report.total_fees),
        trades=report.total_trades,
        wins=report.wins,
        losses=report.losses,
        prompts=f"{report.prompts_processed:,}",
        cum_json=json.dumps(cum),
        daily_json=json.dumps(daily),
        symbol_rows=rows,
    )
    Path(out_path).write_text(html, encoding="utf-8")
