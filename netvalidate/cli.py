"""Interface en ligne de commande de netvalidate.

Usage :
    python -m netvalidate run --spec examples/expected_state.yaml \\
        --out rapport.pdf --html rapport.html

Codes retour (intégration CI/CD) :
    0  CONFORME — tous les contrôles passent
    1  NON CONFORME ou REJETÉ — au moins un écart de conformité
    2  erreur d'exécution (spec introuvable ou malformée, arguments invalides)
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from . import __version__
from .checks import CheckResult, Status
from .report import generate_pdf_report
from .report_html import generate_html_report
from .runner import run_validation
from .spec import SpecError, load_spec

EXIT_PASS = 0
EXIT_FAIL = 1
EXIT_USAGE = 2


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="netvalidate",
        description=(
            "Validation automatique de conformité d'un déploiement réseau/système "
            "par rapport à une spécification d'état attendu (YAML)."
        ),
    )
    parser.add_argument("--version", action="version", version=f"netvalidate {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_parser = subparsers.add_parser(
        "run", help="Exécute la campagne de validation décrite par une spec YAML."
    )
    run_parser.add_argument("--spec", required=True, help="Fichier YAML d'état attendu.")
    run_parser.add_argument("--out", help="Chemin du rapport PDF à générer.")
    run_parser.add_argument("--html", help="Chemin du dashboard HTML autonome à générer.")
    run_parser.add_argument("--operator", help="Nom de l'opérateur inscrit au rapport.")
    run_parser.add_argument(
        "--verbose", action="store_true", help="Affiche le détail attendu/réel de chaque contrôle."
    )
    return parser


def _print_result_line(result: CheckResult, verbose: bool) -> None:
    marker = {Status.PASS: "PASS ", Status.FAIL: "FAIL ", Status.ERROR: "ERROR"}[result.status]
    line = (
        f"  [{marker}] {result.check_id:<14} {result.category:<15} "
        f"{result.criticality.value:<9} {result.description}"
    )
    print(line)
    if verbose or result.status is not Status.PASS:
        print(f"          attendu : {result.expected}")
        print(f"          réel    : {result.actual}")


def _command_run(args: argparse.Namespace) -> int:
    try:
        spec = load_spec(args.spec)
    except SpecError as exc:
        print(f"Erreur de spécification : {exc}", file=sys.stderr)
        return EXIT_USAGE

    print("netvalidate — validation de déploiement")
    print(f"Spec : {spec.source_path}  |  Environnement : {spec.environment}")
    print()

    summary = run_validation(
        spec,
        operator=args.operator,
        on_result=lambda result: _print_result_line(result, args.verbose),
    )

    print()
    print(
        f"Verdict : {summary.verdict.value} — {summary.counts[Status.PASS]}/{len(summary.results)} "
        f"contrôles conformes ({summary.compliance_rate:.1f} %)"
    )

    if args.out:
        pdf_path = generate_pdf_report(summary, args.out)
        print(f"Rapport PDF  : {pdf_path}")
    if args.html:
        html_path = generate_html_report(summary, args.html)
        print(f"Dashboard    : {html_path}")

    return EXIT_PASS if summary.is_pass else EXIT_FAIL


def main(argv: Sequence[str] | None = None) -> int:
    """Point d'entrée CLI ; retourne le code de sortie."""
    args = _build_parser().parse_args(argv)
    if args.command == "run":
        return _command_run(args)
    return EXIT_USAGE  # inatteignable : argparse impose une sous-commande valide


if __name__ == "__main__":
    sys.exit(main())
