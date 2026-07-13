# atc-deploy-validator (`netvalidate`)

**Framework de validation automatique de déploiement réseau/système — logique IVVQ appliquée aux systèmes critiques type TopSky ATC.**

---

## Pourquoi cet outil

Déployer un système de contrôle du trafic aérien comme **TopSky ATC** ne s'arrête pas à l'installation :
il faut **prouver** que l'environnement livré est conforme à ce qui a été spécifié. C'est le cœur du métier
**IVVQ** (Intégration, Vérification, Validation, Qualification) :

1. **Intégration** — assembler les briques (serveurs, réseau, services) dans l'environnement cible.
2. **Vérification** — contrôler que chaque exigence technique est respectée (« a-t-on bien construit le système ? »).
3. **Validation** — confirmer que l'ensemble se comporte comme attendu (« a-t-on construit le bon système ? »).
4. **Qualification** — produire les preuves formelles (dossier de validation) qui autorisent la mise en service.

`netvalidate` reproduit cette logique à petite échelle :

- **L'état attendu du déploiement est décrit comme du code** (fichier YAML versionné — approche *Config as Code*).
  La spécification devient un référentiel unique, relu, diffé et tracé dans Git, exactement comme un dossier
  d'exigences.
- **La vérification est exécutée automatiquement** : chaque contrôle compare le réel à l'attendu et rend un
  verdict normalisé (PASS / FAIL / ERROR), horodaté et mesuré.
- **Un dossier de validation est produit** : rapport PDF signé des métadonnées d'exécution (environnement,
  opérateur, date) + dashboard HTML, exploitables tels quels en revue de qualification.
- **L'outil s'intègre en CI/CD** : code retour `0` si conforme, non-zéro sinon — un pipeline de déploiement
  peut donc **refuser automatiquement** une livraison non conforme.

### La criticité, comme dans un système de sûreté

Dans un système temps réel critique, toutes les exigences ne se valent pas. Chaque contrôle porte une
criticité :

| Criticité | Sémantique | Effet sur le verdict |
|---|---|---|
| `BLOCKING` | Exigence de sûreté / fonction vitale (ex. flux radar) | **Un seul échec ⇒ déploiement REJETÉ**, même si tout le reste passe |
| `MAJOR` | Exigence fonctionnelle importante | Échec ⇒ verdict NON CONFORME |
| `MINOR` | Exigence de confort / recommandation | Échec ⇒ verdict NON CONFORME (signalé en ambre) |

C'est la transposition directe de la logique de sûreté aérienne : on ne met pas en service un système dont
une fonction vitale est défaillante, quel que soit le taux de réussite global.

---

## Contrainte de sécurité — outil 100 % passif

`netvalidate` ne teste **que** les cibles explicitement déclarées dans la spécification : les machines de
l'environnement à valider, que l'opérateur possède ou administre. **Aucun scan de tiers, aucune découverte
réseau, aucune action intrusive.** Les contrôles se limitent à des connexions TCP standard, des requêtes
HTTP en lecture et des lectures de fichiers locaux. Un disclaimer figure en pied de chaque rapport.

---

## Installation

Prérequis : Python ≥ 3.11.

```bash
git clone <repo>
cd atc-deploy-validator
pip install -r requirements.txt
```

Dépendances volontairement minimales : `pyyaml` (spec), `reportlab` (PDF), et la bibliothèque standard
pour tout le reste.

## Démo immédiate (aucune configuration requise)

```bash
python run_demo.py
```

La démo est **auto-contenue** : elle monte un mini-environnement local (un service TCP simulant un flux
radar, un endpoint HTTP de supervision, un fichier de configuration réseau), puis lance la validation et
génère `demo_report.pdf` + `demo_report.html`.

> **Important :** la démo contient **volontairement une non-conformité** (VLAN configuré à 110 au lieu
> de 120 attendu). L'objectif est de prouver que l'outil **détecte** les écarts — un outil de vérification
> qui dit toujours « tout va bien » ne prouve rien. Le code retour de la démo est donc non-zéro, et le
> rapport affiche le verdict NON CONFORME avec l'écart tracé.

## Usage

```bash
python -m netvalidate run --spec examples/expected_state.yaml --out rapport.pdf --html rapport.html
```

| Option | Rôle |
|---|---|
| `--spec` | Fichier YAML d'état attendu (obligatoire) |
| `--out` | Rapport PDF de validation |
| `--html` | Dashboard HTML autonome (un seul fichier, aucun serveur) |
| `--operator` | Nom de l'opérateur inscrit dans le rapport (défaut : utilisateur système) |
| `--verbose` | Détail de chaque contrôle sur la sortie standard |

Codes retour (intégration CI/CD) :

| Code | Signification |
|---|---|
| `0` | CONFORME — tous les contrôles passent |
| `1` | NON CONFORME ou REJETÉ — au moins un contrôle en échec |
| `2` | Erreur d'exécution (spec introuvable ou malformée) |

## La spécification d'état attendu

```yaml
metadata:
  name: "Déploiement TopSky ATC — salle de contrôle IFR"
  environment: "PRE-PRODUCTION"
  version: "2.4.1"

defaults:
  timeout_s: 3.0

checks:
  - id: RAD-CONN-001
    type: connectivity
    criticality: BLOCKING
    description: "Le serveur de traitement radar est joignable"
    params:
      host: 10.1.20.11
      port: 8600

  - id: NET-SEC-001
    type: port
    criticality: BLOCKING
    description: "Le port de management NE DOIT PAS être exposé"
    params:
      host: 10.1.20.11
      port: 23
      expected: closed
```

### Types de contrôles disponibles

| Type | Vérifie | Paramètres principaux |
|---|---|---|
| `connectivity` | Un hôte répond au handshake TCP | `host`, `port` |
| `port` | Un port TCP est `open` **ou** `closed` (exposition interdite) | `host`, `port`, `expected` |
| `latency` | La latence TCP moyenne respecte un SLA | `host`, `port`, `threshold_ms`, `samples` |
| `config` | Une clé de configuration a la valeur attendue (MTU, VLAN…) | `file`, `key`, `expected` |
| `service_health` | Un endpoint HTTP répond 200 + contenu attendu | `url`, `expected_status`, `contains` |
| `process` | Un processus attendu tourne sur la machine locale | `name` |

Le registre de contrôles est **extensible** : ajouter un type = écrire une fonction décorée
`@register("mon_type")` dans `netvalidate/checks.py`, sans toucher au reste du framework.

### PASS / FAIL / ERROR — une distinction qui compte

- **FAIL** : le contrôle a pu être exécuté et le réel **ne correspond pas** à l'attendu (écart de conformité).
- **ERROR** : le contrôle **n'a pas pu être exécuté** (fichier de config introuvable, paramètre invalide…).
  En vérification, « je n'ai pas pu mesurer » n'est pas la même preuve que « j'ai mesuré un écart » —
  les deux sont tracés distinctement et les deux invalident le verdict.

## Exemple de sortie console

```
netvalidate — validation de déploiement
Spec : examples/expected_state.yaml  |  Environnement : PRE-PRODUCTION

  [PASS ] RAD-CONN-001  connectivity    BLOCKING  Le serveur de traitement radar est joignable (12 ms)
  [PASS ] NET-SEC-001   port            BLOCKING  Le port de management NE DOIT PAS être exposé
  [FAIL ] NET-CFG-002   config          MAJOR     VLAN opérationnel correct — attendu: 120, réel: 110
  ...

Verdict : NON CONFORME — 11/12 contrôles conformes (91.7 %)
Rapport PDF  : rapport.pdf
Dashboard    : rapport.html
```

## Architecture

```
netvalidate/
├── checks.py       # Les contrôles : chaque type = une fonction → CheckResult normalisé
├── spec.py         # Chargement + validation stricte du YAML (erreurs explicites)
├── runner.py       # Orchestrateur : registre, exécution, agrégation, logique de criticité
├── report.py       # Rapport PDF (reportlab/Platypus) : dossier de validation
├── report_html.py  # Dashboard HTML autonome (jauge de conformité, filtres)
└── cli.py          # Interface ligne de commande (argparse)
```

Principes : dataclasses pour tous les modèles (`CheckSpec`, `CheckResult`, `RunSummary`), type hints
partout, aucun état global hormis le registre de contrôles, séparation stricte
mesure / orchestration / restitution.

## Licence

MIT — voir [LICENSE](LICENSE).
