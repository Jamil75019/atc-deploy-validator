"""Orchestrateur : exécute les contrôles de la spec et agrège le verdict.

Applique la logique de criticité d'un système de sûreté :
- un seul contrôle BLOCKING en échec (FAIL ou ERROR) => déploiement REJETÉ,
  quel que soit le taux de réussite des autres contrôles ;
- tout autre écart => NON CONFORME ;
- aucun écart => CONFORME.
"""

from __future__ import annotations

import enum
import getpass
import platform
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

from .checks import (
    CHECK_REGISTRY,
    CheckExecutionError,
    CheckResult,
    Criticality,
    Status,
)
from .spec import CheckSpec, Spec


class Verdict(enum.Enum):
    """Verdict global de la campagne de validation."""

    PASS = "CONFORME"
    FAIL = "NON CONFORME"
    REJECTED = "REJETÉ"  # au moins une exigence BLOCKING non satisfaite


@dataclass(frozen=True, slots=True)
class RunSummary:
    """Bilan complet d'une campagne : résultats, verdict, contexte d'exécution."""

    spec: Spec
    results: list[CheckResult]
    verdict: Verdict
    operator: str
    hostname: str
    started_at: datetime
    duration_s: float

    @property
    def counts(self) -> dict[Status, int]:
        """Effectifs par statut (PASS/FAIL/ERROR)."""
        counts = {status: 0 for status in Status}
        for result in self.results:
            counts[result.status] += 1
        return counts

    @property
    def compliance_rate(self) -> float:
        """Taux de conformité en pourcentage (contrôles PASS / total)."""
        if not self.results:
            return 0.0
        return 100.0 * self.counts[Status.PASS] / len(self.results)

    @property
    def is_pass(self) -> bool:
        return self.verdict is Verdict.PASS


def run_check(check: CheckSpec) -> CheckResult:
    """Exécute un contrôle et normalise son résultat (y compris en cas d'ERROR)."""
    entry = CHECK_REGISTRY[check.check_type]
    target = entry.target_of(check.params)
    start = time.perf_counter()
    try:
        outcome = entry.func(check.params, check.timeout_s)
        status = Status.PASS if outcome.passed else Status.FAIL
        expected, actual = outcome.expected, outcome.actual
    except CheckExecutionError as exc:
        status = Status.ERROR
        expected, actual = "contrôle exécutable", f"non mesurable : {exc}"
    duration_s = time.perf_counter() - start

    return CheckResult(
        check_id=check.check_id,
        category=check.check_type,
        criticality=check.criticality,
        target=target,
        description=check.description,
        expected=expected,
        actual=actual,
        status=status,
        duration_s=duration_s,
    )


def compute_verdict(results: list[CheckResult]) -> Verdict:
    """Agrège les résultats individuels en verdict global (logique de criticité)."""
    has_blocking_failure = any(
        r.status is not Status.PASS and r.criticality is Criticality.BLOCKING for r in results
    )
    if has_blocking_failure:
        return Verdict.REJECTED
    if any(r.status is not Status.PASS for r in results):
        return Verdict.FAIL
    return Verdict.PASS


def run_validation(
    spec: Spec,
    operator: str | None = None,
    on_result: Callable[[CheckResult], None] | None = None,
) -> RunSummary:
    """Déroule la campagne de validation complète décrite par la spec.

    Args:
        spec: spécification d'état attendu, déjà validée.
        operator: nom de l'opérateur inscrit au rapport (défaut : utilisateur système).
        on_result: callback appelé après chaque contrôle (affichage temps réel).
    """
    started_at = datetime.now()
    start = time.perf_counter()

    results: list[CheckResult] = []
    for check in spec.checks:
        result = run_check(check)
        results.append(result)
        if on_result is not None:
            on_result(result)

    return RunSummary(
        spec=spec,
        results=results,
        verdict=compute_verdict(results),
        operator=operator or _safe_username(),
        hostname=platform.node() or "inconnu",
        started_at=started_at,
        duration_s=time.perf_counter() - start,
    )


def _safe_username() -> str:
    try:
        return getpass.getuser()
    except OSError:
        return "inconnu"
