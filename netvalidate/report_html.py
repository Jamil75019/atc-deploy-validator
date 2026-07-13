"""Génération du dashboard HTML autonome (un seul fichier, aucun serveur).

Restitution visuelle du bilan de validation : jauge de conformité, bandeau de
verdict coloré, cartes de synthèse et tableau des contrôles filtrable par
criticité. CSS et JavaScript entièrement inline — le fichier s'ouvre tel quel
dans un navigateur, sans dépendance externe.
"""

from __future__ import annotations

import html
from pathlib import Path

from .checks import Status
from .runner import RunSummary, Verdict

from .report import DISCLAIMER

_VERDICT_CSS = {
    Verdict.PASS: ("verdict-pass", "✔"),
    Verdict.FAIL: ("verdict-fail", "✘"),
    Verdict.REJECTED: ("verdict-rejected", "⛔"),
}

_STATUS_BADGE = {
    Status.PASS: "badge-pass",
    Status.FAIL: "badge-fail",
    Status.ERROR: "badge-error",
}

_CSS = """
:root {
  --navy: #1B2A5A; --navy-dark: #121D40; --navy-soft: #E8ECF5;
  --green: #1E7B3C; --green-soft: #E3F2E7;
  --red: #B3261E; --red-dark: #7A1410; --red-soft: #FBEAE9;
  --amber: #9A6A00; --amber-soft: #FFF4DC;
  --grey: #5F6368; --border: #D6DCE8; --bg: #F4F6FA;
}
* { box-sizing: border-box; margin: 0; }
body { font-family: "Segoe UI", system-ui, sans-serif; background: var(--bg); color: #1C1F26; padding: 32px 16px; }
.wrap { max-width: 1080px; margin: 0 auto; }
header h1 { color: var(--navy); font-size: 1.5rem; }
header .sub { color: var(--grey); font-size: .85rem; margin: 4px 0 20px; }
.meta { background: #fff; border: 1px solid var(--border); border-radius: 10px; padding: 14px 18px;
        display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 10px 24px; margin-bottom: 20px; }
.meta div span { display: block; }
.meta .k { font-size: .7rem; text-transform: uppercase; letter-spacing: .05em; color: var(--grey); }
.meta .v { font-weight: 600; font-size: .9rem; word-break: break-all; }
.verdict { border-radius: 10px; color: #fff; padding: 16px 22px; display: flex; align-items: center; gap: 14px; margin-bottom: 20px; }
.verdict .mark { font-size: 1.6rem; }
.verdict .label { font-size: 1.35rem; font-weight: 700; letter-spacing: .03em; }
.verdict .detail { font-size: .85rem; opacity: .92; }
.verdict-pass { background: var(--green); }
.verdict-fail { background: var(--red); }
.verdict-rejected { background: var(--red-dark); }
.panels { display: grid; grid-template-columns: 240px 1fr; gap: 20px; margin-bottom: 20px; }
@media (max-width: 720px) { .panels { grid-template-columns: 1fr; } }
.card { background: #fff; border: 1px solid var(--border); border-radius: 10px; padding: 18px; }
.gauge-card { display: flex; flex-direction: column; align-items: center; justify-content: center; }
.gauge-card .caption { color: var(--grey); font-size: .8rem; margin-top: 8px; text-align: center; }
.gauge-num { font-size: 1.9rem; font-weight: 700; fill: var(--navy); }
.gauge-unit { font-size: .8rem; fill: var(--grey); }
.stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(130px, 1fr)); gap: 14px; align-content: center; }
.stat { border-radius: 8px; padding: 14px; text-align: center; }
.stat .n { font-size: 1.7rem; font-weight: 700; }
.stat .t { font-size: .75rem; text-transform: uppercase; letter-spacing: .05em; }
.stat-total { background: var(--navy-soft); color: var(--navy); }
.stat-pass { background: var(--green-soft); color: var(--green); }
.stat-fail { background: var(--red-soft); color: var(--red); }
.stat-error { background: var(--amber-soft); color: var(--amber); }
.filters { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 12px; }
.filters button { border: 1px solid var(--border); background: #fff; color: var(--navy); padding: 6px 14px;
                  border-radius: 999px; font-size: .8rem; font-weight: 600; cursor: pointer; }
.filters button.active { background: var(--navy); color: #fff; border-color: var(--navy); }
table { width: 100%; border-collapse: collapse; background: #fff; border: 1px solid var(--border);
        border-radius: 10px; overflow: hidden; font-size: .82rem; }
th { background: var(--navy); color: #fff; text-align: left; padding: 9px 10px; font-size: .72rem;
     text-transform: uppercase; letter-spacing: .04em; }
td { padding: 8px 10px; border-top: 1px solid var(--border); vertical-align: top; }
tr.row-nonpass td { background: #FDF9F8; }
.badge { display: inline-block; padding: 2px 10px; border-radius: 999px; font-weight: 700; font-size: .72rem; }
.badge-pass { background: var(--green-soft); color: var(--green); }
.badge-fail { background: var(--red-soft); color: var(--red); }
.badge-error { background: var(--amber-soft); color: var(--amber); }
.crit { font-size: .72rem; font-weight: 600; }
.crit-BLOCKING { color: var(--red-dark); }
.crit-MAJOR { color: var(--amber); }
.crit-MINOR { color: var(--grey); }
footer { color: var(--grey); font-size: .72rem; margin-top: 24px; line-height: 1.5; }
"""

_JS = """
function filterCrit(level, btn) {
  document.querySelectorAll('.filters button').forEach(b => b.classList.remove('active'));
  btn.classList.add('active');
  document.querySelectorAll('tbody tr').forEach(row => {
    row.style.display = (level === 'ALL' || row.dataset.crit === level) ? '' : 'none';
  });
}
"""


def _gauge_svg(rate: float, verdict: Verdict) -> str:
    """Jauge circulaire SVG : arc proportionnel au taux de conformité."""
    radius = 62
    circumference = 2 * 3.141592653589793 * radius
    dash = circumference * rate / 100.0
    color = {"CONFORME": "#1E7B3C"}.get(verdict.value, "#B3261E")
    return f"""
<svg width="160" height="160" viewBox="0 0 160 160" role="img" aria-label="Taux de conformité {rate:.1f}%">
  <circle cx="80" cy="80" r="{radius}" fill="none" stroke="#E8ECF5" stroke-width="14"/>
  <circle cx="80" cy="80" r="{radius}" fill="none" stroke="{color}" stroke-width="14"
          stroke-linecap="round" stroke-dasharray="{dash:.1f} {circumference:.1f}"
          transform="rotate(-90 80 80)"/>
  <text x="80" y="82" text-anchor="middle" class="gauge-num">{rate:.0f}<tspan class="gauge-unit"> %</tspan></text>
  <text x="80" y="102" text-anchor="middle" class="gauge-unit">conformité</text>
</svg>"""


def generate_html_report(summary: RunSummary, output_path: str | Path) -> Path:
    """Génère le dashboard HTML autonome et retourne son chemin."""
    path = Path(output_path)
    esc = html.escape
    spec = summary.spec
    counts = summary.counts
    verdict_class, verdict_mark = _VERDICT_CSS[summary.verdict]

    verdict_detail = (
        f"{counts[Status.PASS]}/{len(summary.results)} contrôles conformes — "
        f"{counts[Status.FAIL]} écart(s), {counts[Status.ERROR]} erreur(s)"
    )
    if summary.verdict is Verdict.REJECTED:
        verdict_detail += " — exigence BLOCKING non satisfaite : déploiement rejeté"

    rows: list[str] = []
    for result in summary.results:
        row_class = "" if result.status is Status.PASS else ' class="row-nonpass"'
        rows.append(f"""
      <tr data-crit="{result.criticality.value}"{row_class}>
        <td><strong>{esc(result.check_id)}</strong></td>
        <td>{esc(result.category)}</td>
        <td><span class="crit crit-{result.criticality.value}">{result.criticality.value}</span></td>
        <td>{esc(result.target)}</td>
        <td>{esc(result.description)}</td>
        <td>{esc(result.expected)}</td>
        <td>{esc(result.actual)}</td>
        <td><span class="badge {_STATUS_BADGE[result.status]}">{result.status.value}</span></td>
        <td>{result.duration_s * 1000:.0f} ms</td>
      </tr>""")

    page = f"""<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Rapport de validation — {esc(spec.name)}</title>
<style>{_CSS}</style>
</head>
<body>
<div class="wrap">
  <header>
    <h1>Rapport de validation de déploiement</h1>
    <p class="sub">netvalidate — vérification automatique de conformité d'état (démarche IVVQ)</p>
  </header>

  <section class="meta">
    <div><span class="k">Spécification</span><span class="v">{esc(spec.name)} — v{esc(spec.version)}</span></div>
    <div><span class="k">Environnement</span><span class="v">{esc(spec.environment)}</span></div>
    <div><span class="k">Opérateur</span><span class="v">{esc(summary.operator)}</span></div>
    <div><span class="k">Machine</span><span class="v">{esc(summary.hostname)}</span></div>
    <div><span class="k">Date d'exécution</span><span class="v">{summary.started_at.strftime("%d/%m/%Y %H:%M:%S")}</span></div>
    <div><span class="k">Durée</span><span class="v">{summary.duration_s:.2f} s</span></div>
  </section>

  <section class="verdict {verdict_class}">
    <span class="mark">{verdict_mark}</span>
    <div>
      <div class="label">VERDICT : {summary.verdict.value}</div>
      <div class="detail">{verdict_detail}</div>
    </div>
  </section>

  <section class="panels">
    <div class="card gauge-card">
      {_gauge_svg(summary.compliance_rate, summary.verdict)}
      <p class="caption">Taux de conformité de la campagne</p>
    </div>
    <div class="card stats">
      <div class="stat stat-total"><div class="n">{len(summary.results)}</div><div class="t">Contrôles</div></div>
      <div class="stat stat-pass"><div class="n">{counts[Status.PASS]}</div><div class="t">PASS</div></div>
      <div class="stat stat-fail"><div class="n">{counts[Status.FAIL]}</div><div class="t">FAIL</div></div>
      <div class="stat stat-error"><div class="n">{counts[Status.ERROR]}</div><div class="t">ERROR</div></div>
    </div>
  </section>

  <section>
    <div class="filters">
      <button class="active" onclick="filterCrit('ALL', this)">Tous</button>
      <button onclick="filterCrit('BLOCKING', this)">BLOCKING</button>
      <button onclick="filterCrit('MAJOR', this)">MAJOR</button>
      <button onclick="filterCrit('MINOR', this)">MINOR</button>
    </div>
    <table>
      <thead>
        <tr><th>ID</th><th>Type</th><th>Criticité</th><th>Cible</th><th>Description</th>
            <th>Attendu</th><th>Réel</th><th>Statut</th><th>Durée</th></tr>
      </thead>
      <tbody>{"".join(rows)}
      </tbody>
    </table>
  </section>

  <footer>{esc(DISCLAIMER)}<br>Généré par netvalidate.</footer>
</div>
<script>{_JS}</script>
</body>
</html>"""

    path.write_text(page, encoding="utf-8")
    return path
