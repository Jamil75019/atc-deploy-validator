"""Chargement et validation de la spécification d'état attendu (YAML).

La spec est le référentiel de vérification : elle décrit, sous forme versionnable,
l'état que le déploiement DOIT présenter. Ce module la charge, la valide
strictement (types de contrôles connus, paramètres obligatoires présents,
identifiants uniques) et produit des erreurs explicites qui pointent le contrôle
fautif — une spec ambiguë ne produit pas de preuve exploitable.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .checks import CHECK_REGISTRY, Criticality

DEFAULT_TIMEOUT_S = 3.0

# Clés réservées d'un contrôle ; tout le reste doit vivre sous `params`.
_CHECK_KEYS = {"id", "type", "criticality", "description", "params", "timeout_s"}


class SpecError(Exception):
    """Spécification introuvable, malformée ou incohérente (erreur d'entrée, pas de mesure)."""


@dataclass(frozen=True, slots=True)
class CheckSpec:
    """Un contrôle déclaré dans la spec : quoi vérifier, avec quels paramètres."""

    check_id: str
    check_type: str
    criticality: Criticality
    description: str
    params: dict[str, Any]
    timeout_s: float


@dataclass(frozen=True, slots=True)
class Spec:
    """Spécification complète d'état attendu : métadonnées + liste de contrôles."""

    name: str
    environment: str
    version: str
    source_path: Path
    checks: list[CheckSpec] = field(default_factory=list)


def _require_mapping(value: Any, context: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise SpecError(f"{context} : un bloc clé/valeur (mapping YAML) est attendu, reçu {type(value).__name__}")
    return value


def _parse_check(raw: Any, index: int, default_timeout_s: float) -> CheckSpec:
    """Valide et convertit une entrée de la liste `checks` en CheckSpec."""
    context = f"checks[{index}]"
    entry = _require_mapping(raw, context)

    check_id = str(entry.get("id", "")).strip()
    if not check_id:
        raise SpecError(f"{context} : champ 'id' manquant ou vide")
    context = f"contrôle '{check_id}'"

    unknown_keys = set(entry) - _CHECK_KEYS
    if unknown_keys:
        raise SpecError(
            f"{context} : clés inconnues {sorted(unknown_keys)} — les paramètres du contrôle vont sous 'params'"
        )

    check_type = str(entry.get("type", "")).strip()
    if check_type not in CHECK_REGISTRY:
        available = ", ".join(sorted(CHECK_REGISTRY))
        raise SpecError(f"{context} : type {check_type!r} inconnu (types disponibles : {available})")

    raw_criticality = str(entry.get("criticality", "")).strip().upper()
    try:
        criticality = Criticality(raw_criticality)
    except ValueError:
        valid = ", ".join(c.value for c in Criticality)
        raise SpecError(
            f"{context} : criticité {entry.get('criticality')!r} invalide (valeurs admises : {valid})"
        ) from None

    params = _require_mapping(entry.get("params", {}), f"{context} : 'params'")
    missing = CHECK_REGISTRY[check_type].required_params - set(params)
    if missing:
        raise SpecError(f"{context} : paramètres obligatoires manquants pour '{check_type}' : {sorted(missing)}")

    try:
        timeout_s = float(entry.get("timeout_s", default_timeout_s))
    except (TypeError, ValueError):
        raise SpecError(f"{context} : 'timeout_s' doit être un nombre, reçu {entry.get('timeout_s')!r}") from None
    if timeout_s <= 0:
        raise SpecError(f"{context} : 'timeout_s' doit être strictement positif, reçu {timeout_s}")

    return CheckSpec(
        check_id=check_id,
        check_type=check_type,
        criticality=criticality,
        description=str(entry.get("description", "")).strip(),
        params=dict(params),
        timeout_s=timeout_s,
    )


def load_spec(path: str | Path) -> Spec:
    """Charge et valide une spec YAML ; lève SpecError avec un message actionnable.

    Raises:
        SpecError: fichier introuvable, YAML invalide, schéma non respecté,
            type de contrôle inconnu, paramètre manquant ou id dupliqué.
    """
    spec_path = Path(path)
    try:
        text = spec_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise SpecError(f"spécification illisible : {spec_path} ({exc})") from exc

    try:
        document = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise SpecError(f"YAML invalide dans {spec_path} : {exc}") from exc

    root = _require_mapping(document, f"racine de {spec_path}")

    metadata = _require_mapping(root.get("metadata", {}), "'metadata'")
    defaults = _require_mapping(root.get("defaults", {}), "'defaults'")
    try:
        default_timeout_s = float(defaults.get("timeout_s", DEFAULT_TIMEOUT_S))
    except (TypeError, ValueError):
        raise SpecError(f"'defaults.timeout_s' doit être un nombre, reçu {defaults.get('timeout_s')!r}") from None

    raw_checks = root.get("checks")
    if not isinstance(raw_checks, list) or not raw_checks:
        raise SpecError("la spec doit contenir une liste 'checks' non vide")

    checks = [_parse_check(raw, index, default_timeout_s) for index, raw in enumerate(raw_checks)]

    seen: set[str] = set()
    for check in checks:
        if check.check_id in seen:
            raise SpecError(f"identifiant de contrôle dupliqué : '{check.check_id}' (les id doivent être uniques)")
        seen.add(check.check_id)

    return Spec(
        name=str(metadata.get("name", spec_path.stem)),
        environment=str(metadata.get("environment", "NON SPÉCIFIÉ")),
        version=str(metadata.get("version", "0.0.0")),
        source_path=spec_path,
        checks=checks,
    )
