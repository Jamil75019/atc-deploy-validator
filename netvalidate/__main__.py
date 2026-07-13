"""Permet l'exécution du paquet : ``python -m netvalidate run --spec ...``."""

import sys

from .cli import main

sys.exit(main())
