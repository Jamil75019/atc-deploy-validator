"""Contrôles de conformité : chaque type de contrôle est une fonction enregistrée.

Un contrôle reçoit ses paramètres (issus de la spec YAML) et un timeout, effectue
la mesure sur la cible déclarée, puis retourne un :class:`CheckOutcome` normalisé
(attendu, réel, conforme ou non).

Distinction fondamentale en vérification :
- le contrôle a mesuré un écart  -> résultat FAIL (via ``passed=False``) ;
- le contrôle n'a pas pu mesurer -> il lève :class:`CheckExecutionError`,
  traduit en statut ERROR par l'orchestrateur.

Extension : ajouter un type de contrôle = écrire une fonction décorée
``@register("mon_type", required={...})``. Aucun autre module à modifier.

SÉCURITÉ : tous les contrôles sont passifs et ne visent que les cibles
explicitement déclarées dans la spécification (environnement à valider).
"""

from __future__ import annotations

import enum
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# Taille maximale de corps HTTP lue par service_health (protection mémoire).
_MAX_HTTP_BODY_BYTES = 256 * 1024


class Criticality(enum.Enum):
    """Criticité d'un contrôle, au sens des systèmes de sûreté.

    Un seul contrôle BLOCKING en échec entraîne le rejet du déploiement,
    quel que soit le taux de réussite global.
    """

    BLOCKING = "BLOCKING"
    MAJOR = "MAJOR"
    MINOR = "MINOR"


class Status(enum.Enum):
    """Verdict individuel d'un contrôle."""

    PASS = "PASS"    # mesuré, conforme à l'attendu
    FAIL = "FAIL"    # mesuré, écart de conformité
    ERROR = "ERROR"  # non mesurable (la preuve n'a pas pu être établie)


@dataclass(frozen=True, slots=True)
class CheckOutcome:
    """Résultat brut d'une mesure : attendu, réel, conformité."""

    expected: str
    actual: str
    passed: bool


@dataclass(frozen=True, slots=True)
class CheckResult:
    """Résultat normalisé et horodaté d'un contrôle, tel que restitué au rapport."""

    check_id: str
    category: str
    criticality: Criticality
    target: str
    description: str
    expected: str
    actual: str
    status: Status
    duration_s: float


class CheckExecutionError(Exception):
    """Le contrôle n'a pas pu être exécuté (statut ERROR, distinct de FAIL)."""


# Signature commune : (paramètres de la spec, timeout en secondes) -> CheckOutcome
CheckFunc = Callable[[Mapping[str, Any], float], CheckOutcome]


@dataclass(frozen=True, slots=True)
class RegisteredCheck:
    """Entrée du registre : la fonction de mesure et son contrat de paramètres."""

    func: CheckFunc
    required_params: frozenset[str]
    target_of: Callable[[Mapping[str, Any]], str] = field(
        default=lambda p: str(p.get("host", p.get("url", p.get("file", p.get("name", "?")))))
    )


CHECK_REGISTRY: dict[str, RegisteredCheck] = {}


def register(
    name: str,
    *,
    required: set[str],
    target_of: Callable[[Mapping[str, Any]], str] | None = None,
) -> Callable[[CheckFunc], CheckFunc]:
    """Enregistre une fonction comme type de contrôle disponible dans les specs.

    Args:
        name: nom du type, tel qu'utilisé dans le champ ``type`` du YAML.
        required: paramètres obligatoires, vérifiés au chargement de la spec.
        target_of: fabrique la description humaine de la cible pour le rapport.
    """

    def decorator(func: CheckFunc) -> CheckFunc:
        if name in CHECK_REGISTRY:
            raise ValueError(f"Type de contrôle déjà enregistré : {name!r}")
        entry_kwargs: dict[str, Any] = {"func": func, "required_params": frozenset(required)}
        if target_of is not None:
            entry_kwargs["target_of"] = target_of
        CHECK_REGISTRY[name] = RegisteredCheck(**entry_kwargs)
        return func

    return decorator


def _tcp_connect_ms(host: str, port: int, timeout_s: float) -> float | None:
    """Tente un handshake TCP ; retourne la durée en ms, ou None si échec."""
    start = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=timeout_s):
            return (time.perf_counter() - start) * 1000.0
    except OSError:
        return None


def _host_port(params: Mapping[str, Any]) -> str:
    return f"{params['host']}:{params['port']}"


@register("connectivity", required={"host", "port"}, target_of=_host_port)
def check_connectivity(params: Mapping[str, Any], timeout_s: float) -> CheckOutcome:
    """L'hôte cible accepte un handshake TCP sur le port déclaré."""
    host, port = str(params["host"]), int(params["port"])
    elapsed_ms = _tcp_connect_ms(host, port, timeout_s)
    expected = f"handshake TCP réussi vers {host}:{port}"
    if elapsed_ms is None:
        return CheckOutcome(expected, f"injoignable (timeout {timeout_s:.1f} s ou connexion refusée)", False)
    return CheckOutcome(expected, f"joignable ({elapsed_ms:.0f} ms)", True)


@register("port", required={"host", "port", "expected"}, target_of=_host_port)
def check_port(params: Mapping[str, Any], timeout_s: float) -> CheckOutcome:
    """Un port TCP est dans l'état attendu : ``open`` ou ``closed``.

    Le cas ``closed`` sert à vérifier qu'un port sensible (management,
    maintenance) n'est PAS exposé — une exigence de durcissement classique.
    """
    host, port = str(params["host"]), int(params["port"])
    expected_state = str(params["expected"]).strip().lower()
    if expected_state not in ("open", "closed"):
        raise CheckExecutionError(
            f"paramètre 'expected' invalide : {expected_state!r} (valeurs admises : open, closed)"
        )
    actual_state = "open" if _tcp_connect_ms(host, port, timeout_s) is not None else "closed"
    labels = {"open": "ouvert", "closed": "fermé"}
    return CheckOutcome(
        f"port {port} {labels[expected_state]}",
        f"port {port} {labels[actual_state]}",
        actual_state == expected_state,
    )


@register("latency", required={"host", "port", "threshold_ms"}, target_of=_host_port)
def check_latency(params: Mapping[str, Any], timeout_s: float) -> CheckOutcome:
    """La latence TCP moyenne vers le service respecte le seuil SLA (en ms)."""
    host, port = str(params["host"]), int(params["port"])
    threshold_ms = float(params["threshold_ms"])
    samples = int(params.get("samples", 5))
    if samples < 1:
        raise CheckExecutionError(f"paramètre 'samples' invalide : {samples} (minimum 1)")

    measures = [m for _ in range(samples) if (m := _tcp_connect_ms(host, port, timeout_s)) is not None]
    if not measures:
        raise CheckExecutionError(
            f"hôte {host}:{port} injoignable sur {samples} tentatives, latence non mesurable"
        )
    mean_ms = sum(measures) / len(measures)
    return CheckOutcome(
        f"latence moyenne <= {threshold_ms:.1f} ms (SLA)",
        f"{mean_ms:.1f} ms (moyenne sur {len(measures)}/{samples} mesures)",
        mean_ms <= threshold_ms,
    )


@register("config", required={"file", "key", "expected"}, target_of=lambda p: str(p["file"]))
def check_config(params: Mapping[str, Any], timeout_s: float) -> CheckOutcome:
    """Une clé d'un fichier de configuration a la valeur attendue (MTU, VLAN...).

    Formats acceptés : lignes ``clé = valeur`` ou ``clé: valeur``, commentaires
    ``#`` et ``;`` ignorés. Fichier illisible = ERROR (preuve non établie).
    """
    path = Path(str(params["file"]))
    key = str(params["key"]).strip()
    expected_value = str(params["expected"]).strip()

    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise CheckExecutionError(f"fichier de configuration illisible : {path} ({exc})") from exc

    actual_value: str | None = None
    for raw_line in text.splitlines():
        line = raw_line.split("#", 1)[0].split(";", 1)[0].strip()
        if not line:
            continue
        for sep in ("=", ":"):
            if sep in line:
                candidate_key, _, candidate_value = line.partition(sep)
                if candidate_key.strip() == key:
                    actual_value = candidate_value.strip()
                break
        if actual_value is not None:
            break

    expected = f"{key} = {expected_value}"
    if actual_value is None:
        return CheckOutcome(expected, f"clé '{key}' absente du fichier", False)
    return CheckOutcome(expected, f"{key} = {actual_value}", actual_value == expected_value)


@register("service_health", required={"url"}, target_of=lambda p: str(p["url"]))
def check_service_health(params: Mapping[str, Any], timeout_s: float) -> CheckOutcome:
    """Un endpoint HTTP répond avec le code attendu et, si demandé, le contenu attendu."""
    url = str(params["url"])
    expected_status = int(params.get("expected_status", 200))
    contains = params.get("contains")

    expected_parts = [f"HTTP {expected_status}"]
    if contains is not None:
        expected_parts.append(f"corps contenant {str(contains)!r}")
    expected = " + ".join(expected_parts)

    request = urllib.request.Request(url, headers={"User-Agent": "netvalidate"})
    try:
        with urllib.request.urlopen(request, timeout=timeout_s) as response:
            status = int(response.status)
            body = response.read(_MAX_HTTP_BODY_BYTES).decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        status = int(exc.code)
        body = exc.read(_MAX_HTTP_BODY_BYTES).decode("utf-8", errors="replace")
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        reason = getattr(exc, "reason", exc)
        return CheckOutcome(expected, f"service injoignable ({reason})", False)

    if status != expected_status:
        return CheckOutcome(expected, f"HTTP {status}", False)
    if contains is not None and str(contains) not in body:
        return CheckOutcome(expected, f"HTTP {status}, mais contenu attendu absent du corps", False)
    detail = f"HTTP {status}" + (", contenu attendu présent" if contains is not None else "")
    return CheckOutcome(expected, detail, True)


@register("process", required={"name"}, target_of=lambda p: f"local:{p['name']}")
def check_process(params: Mapping[str, Any], timeout_s: float) -> CheckOutcome:
    """Un processus attendu tourne sur la machine locale (contrôle local passif).

    Windows : ``tasklist`` filtré sur le nom d'image. Linux/macOS : ``pgrep``.
    """
    name = str(params["name"]).strip()
    expected = f"processus '{name}' en cours d'exécution"

    try:
        if sys.platform == "win32":
            completed = subprocess.run(
                ["tasklist", "/FI", f"IMAGENAME eq {name}", "/NH", "/FO", "CSV"],
                capture_output=True,
                text=True,
                timeout=max(timeout_s, 5.0),
                check=False,
            )
            running = name.lower() in completed.stdout.lower()
        else:
            completed = subprocess.run(
                ["pgrep", "-f", name],
                capture_output=True,
                text=True,
                timeout=max(timeout_s, 5.0),
                check=False,
            )
            running = completed.returncode == 0
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise CheckExecutionError(f"impossible d'interroger la liste des processus ({exc})") from exc

    actual = "processus présent" if running else "processus absent"
    return CheckOutcome(expected, actual, running)
