"""Génération du rapport PDF de validation (dossier de preuve IVVQ).

Construit avec reportlab/Platypus : en-tête d'identification (environnement,
opérateur, date), bandeau de verdict coloré, tableau récapitulatif, tableau
détaillé des contrôles avec statuts colorés, et disclaimer de sécurité en pied.
"""

from __future__ import annotations

from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from .checks import Criticality, Status
from .runner import RunSummary, Verdict

# Palette sobre, accents bleu marine.
NAVY = colors.HexColor("#1B2A5A")
NAVY_LIGHT = colors.HexColor("#E8ECF5")
GREEN = colors.HexColor("#1E7B3C")
GREEN_LIGHT = colors.HexColor("#E3F2E7")
RED = colors.HexColor("#B3261E")
RED_DARK = colors.HexColor("#7A1410")
RED_LIGHT = colors.HexColor("#FBEAE9")
AMBER = colors.HexColor("#9A6A00")
AMBER_LIGHT = colors.HexColor("#FFF4DC")
GREY = colors.HexColor("#5F6368")

_STATUS_COLORS: dict[Status, tuple[colors.Color, colors.Color]] = {
    Status.PASS: (GREEN, GREEN_LIGHT),
    Status.FAIL: (RED, RED_LIGHT),
    Status.ERROR: (AMBER, AMBER_LIGHT),
}

_VERDICT_COLORS: dict[Verdict, colors.Color] = {
    Verdict.PASS: GREEN,
    Verdict.FAIL: RED,
    Verdict.REJECTED: RED_DARK,
}

DISCLAIMER = (
    "Outil de vérification 100 % passif : seules les cibles explicitement déclarées dans la "
    "spécification d'état attendu (environnement à valider, machines possédées ou administrées "
    "par l'opérateur) ont été contrôlées. Aucun scan de tiers, aucune action intrusive."
)


def _styles() -> dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()
    return {
        "title": ParagraphStyle("nv_title", parent=base["Title"], fontSize=18, textColor=NAVY, spaceAfter=2 * mm),
        "subtitle": ParagraphStyle("nv_subtitle", parent=base["Normal"], fontSize=10, textColor=GREY, spaceAfter=4 * mm),
        "h2": ParagraphStyle("nv_h2", parent=base["Heading2"], fontSize=12, textColor=NAVY, spaceBefore=6 * mm),
        "cell": ParagraphStyle("nv_cell", parent=base["Normal"], fontSize=7.5, leading=9.5),
        "cell_bold": ParagraphStyle("nv_cell_b", parent=base["Normal"], fontSize=7.5, leading=9.5, fontName="Helvetica-Bold"),
        "verdict": ParagraphStyle(
            "nv_verdict", parent=base["Normal"], fontSize=15, leading=19, alignment=TA_CENTER,
            textColor=colors.white, fontName="Helvetica-Bold",
        ),
        "verdict_sub": ParagraphStyle(
            "nv_verdict_sub", parent=base["Normal"], fontSize=9, alignment=TA_CENTER, textColor=colors.white,
        ),
        "footer": ParagraphStyle("nv_footer", parent=base["Normal"], fontSize=7, textColor=GREY, leading=9),
    }


def _meta_table(summary: RunSummary, styles: dict[str, ParagraphStyle]) -> Table:
    spec = summary.spec
    rows = [
        ("Spécification", f"{spec.name} — v{spec.version}"),
        ("Fichier de spec", str(spec.source_path)),
        ("Environnement", spec.environment),
        ("Opérateur", summary.operator),
        ("Machine d'exécution", summary.hostname),
        ("Date d'exécution", summary.started_at.strftime("%d/%m/%Y %H:%M:%S")),
        ("Durée de la campagne", f"{summary.duration_s:.2f} s"),
    ]
    data = [[Paragraph(label, styles["cell_bold"]), Paragraph(value, styles["cell"])] for label, value in rows]
    table = Table(data, colWidths=[45 * mm, 125 * mm])
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, -1), NAVY_LIGHT),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#C6CEDF")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
    ]))
    return table


def _verdict_banner(summary: RunSummary, styles: dict[str, ParagraphStyle]) -> Table:
    counts = summary.counts
    detail = (
        f"{counts[Status.PASS]}/{len(summary.results)} contrôles conformes "
        f"({summary.compliance_rate:.1f} %) — {counts[Status.FAIL]} écart(s), {counts[Status.ERROR]} erreur(s)"
    )
    if summary.verdict is Verdict.REJECTED:
        detail += " — exigence BLOCKING non satisfaite : déploiement rejeté"
    banner = Table(
        [[Paragraph(f"VERDICT : {summary.verdict.value}", styles["verdict"])],
         [Paragraph(detail, styles["verdict_sub"])]],
        colWidths=[170 * mm],
    )
    banner.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), _VERDICT_COLORS[summary.verdict]),
        ("TOPPADDING", (0, 0), (-1, 0), 6),
        ("BOTTOMPADDING", (0, -1), (-1, -1), 6),
    ]))
    return banner


def _criticality_summary_table(summary: RunSummary, styles: dict[str, ParagraphStyle]) -> Table:
    header = ["Criticité", "Contrôles", "PASS", "FAIL", "ERROR"]
    head_style = ParagraphStyle("nv_head", parent=styles["cell_bold"], textColor=colors.white)
    data: list[list[Paragraph]] = [[Paragraph(h, head_style) for h in header]]
    for criticality in Criticality:
        subset = [r for r in summary.results if r.criticality is criticality]
        if not subset:
            continue
        row = [
            criticality.value,
            str(len(subset)),
            str(sum(1 for r in subset if r.status is Status.PASS)),
            str(sum(1 for r in subset if r.status is Status.FAIL)),
            str(sum(1 for r in subset if r.status is Status.ERROR)),
        ]
        data.append([Paragraph(cell, styles["cell"]) for cell in row])
    table = Table(data, colWidths=[40 * mm, 32 * mm, 32 * mm, 32 * mm, 32 * mm])
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#C6CEDF")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, NAVY_LIGHT]),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
    ]))
    return table


def _details_table(summary: RunSummary, styles: dict[str, ParagraphStyle]) -> Table:
    header = ["ID", "Type", "Criticité", "Cible", "Attendu", "Réel", "Statut", "Durée"]
    head_style = ParagraphStyle("nv_head2", parent=styles["cell_bold"], textColor=colors.white)
    data: list[list[Paragraph]] = [[Paragraph(h, head_style) for h in header]]
    style_cmds: list[tuple] = [
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#C6CEDF")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
    ]

    for row_index, result in enumerate(summary.results, start=1):
        status_fg, status_bg = _STATUS_COLORS[result.status]
        status_style = ParagraphStyle(
            f"nv_status_{row_index}", parent=styles["cell_bold"], textColor=status_fg, alignment=TA_CENTER,
        )
        data.append([
            Paragraph(result.check_id, styles["cell_bold"]),
            Paragraph(result.category, styles["cell"]),
            Paragraph(result.criticality.value, styles["cell"]),
            Paragraph(result.target, styles["cell"]),
            Paragraph(result.expected, styles["cell"]),
            Paragraph(result.actual, styles["cell"]),
            Paragraph(result.status.value, status_style),
            Paragraph(f"{result.duration_s * 1000:.0f} ms", styles["cell"]),
        ])
        style_cmds.append(("BACKGROUND", (6, row_index), (6, row_index), status_bg))
        if result.status is not Status.PASS:
            style_cmds.append(("BACKGROUND", (0, row_index), (5, row_index), colors.HexColor("#FDF6F5")))

    table = Table(
        data,
        colWidths=[22 * mm, 18 * mm, 17 * mm, 26 * mm, 34 * mm, 34 * mm, 12 * mm, 10 * mm],
        repeatRows=1,
    )
    table.setStyle(TableStyle(style_cmds))
    return table


def generate_pdf_report(summary: RunSummary, output_path: str | Path) -> Path:
    """Génère le rapport PDF de validation et retourne son chemin."""
    path = Path(output_path)
    styles = _styles()

    document = SimpleDocTemplate(
        str(path),
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title=f"Rapport de validation — {summary.spec.name}",
        author="netvalidate",
    )

    story = [
        Paragraph("Rapport de validation de déploiement", styles["title"]),
        Paragraph(
            "netvalidate — vérification automatique de conformité d'état (démarche IVVQ)",
            styles["subtitle"],
        ),
        _meta_table(summary, styles),
        Spacer(0, 5 * mm),
        _verdict_banner(summary, styles),
        Paragraph("Synthèse par criticité", styles["h2"]),
        _criticality_summary_table(summary, styles),
        Paragraph("Détail des contrôles", styles["h2"]),
        _details_table(summary, styles),
        Spacer(0, 8 * mm),
        Paragraph(DISCLAIMER, styles["footer"]),
    ]
    document.build(story)
    return path
