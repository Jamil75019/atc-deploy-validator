"""Démo auto-contenue de netvalidate : aucun réseau externe, aucune configuration.

Ce script monte un mini-environnement local simulant quelques briques d'un
déploiement type ATC :
  - un service TCP sur 127.0.0.1 simulant le flux radar (RDPS) ;
  - un endpoint HTTP de supervision répondant {"status": "ok"} ;
  - un fichier de configuration réseau (MTU, VLAN).

Il génère ensuite la spec d'état attendu correspondante, lance la campagne de
validation et produit `demo_report.pdf` + `demo_report.html`.

NON-CONFORMITÉ VOLONTAIRE : le fichier de configuration porte VLAN_ID=110
alors que la spec exige 120. Un outil de vérification doit prouver qu'il
DÉTECTE les écarts — pas seulement qu'il sait dire « tout va bien ». Le
verdict attendu est donc NON CONFORME et le code retour est non-zéro.
"""

from __future__ import annotations

import json
import socket
import socketserver
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import yaml

from netvalidate.cli import main as netvalidate_main

DEMO_DIR = Path(__file__).parent / "demo_env"
LOCALHOST = "127.0.0.1"


class _SilentTCPHandler(socketserver.BaseRequestHandler):
    """Accepte le handshake TCP puis ferme : suffisant pour connectivity/latency."""

    def handle(self) -> None:
        pass


class _HealthHandler(BaseHTTPRequestHandler):
    """Endpoint de supervision minimal : GET /health -> 200 {"status": "ok"}."""

    def do_GET(self) -> None:
        if self.path == "/health":
            body = json.dumps({"status": "ok", "component": "hmi-supervision"}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_error(404)

    def log_message(self, *args: object) -> None:
        pass  # pas de bruit sur la console de démo


def _free_port() -> int:
    """Réserve un port TCP libre auprès de l'OS puis le libère."""
    with socket.socket() as sock:
        sock.bind((LOCALHOST, 0))
        return sock.getsockname()[1]


def _write_demo_config(path: Path) -> None:
    """Configuration réseau simulée — VLAN_ID volontairement non conforme (110 != 120)."""
    path.write_text(
        "# Configuration réseau de la position de contrôle (démo)\n"
        "MTU = 1500\n"
        "VLAN_ID = 110\n"  # <-- écart volontaire : la spec exige 120
        "DUPLEX = full\n",
        encoding="utf-8",
    )


def _build_demo_spec(radar_port: int, http_port: int, closed_port: int, config_path: Path) -> dict:
    """Spec d'état attendu pointant sur le mini-environnement local."""
    process_name = "python.exe" if sys.platform == "win32" else "python"
    return {
        "metadata": {
            "name": "Déploiement TopSky ATC — démo locale auto-contenue",
            "environment": "DEMO-LOCALE",
            "version": "1.0.0",
        },
        "defaults": {"timeout_s": 2.0},
        "checks": [
            {
                "id": "RAD-CONN-001",
                "type": "connectivity",
                "criticality": "BLOCKING",
                "description": "Le serveur de traitement radar (simulé) est joignable",
                "params": {"host": LOCALHOST, "port": radar_port},
            },
            {
                "id": "RAD-LAT-001",
                "type": "latency",
                "criticality": "BLOCKING",
                "description": "Latence vers le flux radar sous le SLA temps réel",
                "params": {"host": LOCALHOST, "port": radar_port, "threshold_ms": 50, "samples": 5},
            },
            {
                "id": "NET-SEC-001",
                "type": "port",
                "criticality": "BLOCKING",
                "description": "Le port de management NE DOIT PAS être exposé",
                "params": {"host": LOCALHOST, "port": closed_port, "expected": "closed"},
            },
            {
                "id": "NET-CFG-001",
                "type": "config",
                "criticality": "MAJOR",
                "description": "MTU conforme sur l'interface opérationnelle",
                "params": {"file": str(config_path), "key": "MTU", "expected": "1500"},
            },
            {
                "id": "NET-CFG-002",
                "type": "config",
                "criticality": "MAJOR",
                "description": "VLAN opérationnel correct pour la position de contrôle",
                "params": {"file": str(config_path), "key": "VLAN_ID", "expected": "120"},
            },
            {
                "id": "SVC-HMI-001",
                "type": "service_health",
                "criticality": "MAJOR",
                "description": "Le service de supervision IHM répond et se déclare opérationnel",
                "params": {
                    "url": f"http://{LOCALHOST}:{http_port}/health",
                    "expected_status": 200,
                    "contains": '"status": "ok"',
                },
            },
            {
                "id": "SVC-PROC-001",
                "type": "process",
                "criticality": "MINOR",
                "description": "L'interpréteur Python (processus hôte de la démo) tourne",
                "params": {"name": process_name},
            },
        ],
    }


def main() -> int:
    DEMO_DIR.mkdir(exist_ok=True)

    # 1. Mini-environnement local : service TCP "radar" + endpoint HTTP de santé.
    radar_server = socketserver.ThreadingTCPServer((LOCALHOST, 0), _SilentTCPHandler)
    http_server = ThreadingHTTPServer((LOCALHOST, 0), _HealthHandler)
    radar_port = radar_server.server_address[1]
    http_port = http_server.server_address[1]
    threading.Thread(target=radar_server.serve_forever, daemon=True).start()
    threading.Thread(target=http_server.serve_forever, daemon=True).start()

    # 2. Configuration simulée (avec l'écart volontaire) et spec correspondante.
    config_path = DEMO_DIR / "network.conf"
    _write_demo_config(config_path)

    spec_path = DEMO_DIR / "expected_state_demo.yaml"
    spec_document = _build_demo_spec(radar_port, http_port, _free_port(), config_path)
    spec_path.write_text(yaml.safe_dump(spec_document, allow_unicode=True, sort_keys=False), encoding="utf-8")

    print("Mini-environnement de démo démarré :")
    print(f"  - flux radar simulé   : tcp://{LOCALHOST}:{radar_port}")
    print(f"  - supervision HTTP    : http://{LOCALHOST}:{http_port}/health")
    print(f"  - configuration       : {config_path}  (VLAN_ID=110, écart volontaire)")
    print(f"  - spec générée        : {spec_path}")
    print()

    # 3. Campagne de validation + rapports, via la CLI standard.
    try:
        exit_code = netvalidate_main([
            "run",
            "--spec", str(spec_path),
            "--out", "demo_report.pdf",
            "--html", "demo_report.html",
            "--operator", "Démo netvalidate",
        ])
    finally:
        radar_server.shutdown()
        http_server.shutdown()
        radar_server.server_close()
        http_server.server_close()

    print()
    if exit_code != 0:
        print("Code retour non-zéro : comportement ATTENDU, la démo contient une")
        print("non-conformité volontaire (VLAN_ID=110 au lieu de 120) pour prouver")
        print("que l'outil détecte les écarts. Voir NET-CFG-002 dans les rapports.")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
