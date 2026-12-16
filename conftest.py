"""Environnement de test : aucun secret réel, aucun appel réseau.

app.py lit ses variables d'environnement à l'import : on pose des valeurs
factices avant l'import. Les fournisseurs LLM sont mockés dans les tests.
"""

import os

os.environ.setdefault("BRAINBOT_URL", "")
os.environ.setdefault("ORCHESTRATOR_SECRET", "")
os.environ.setdefault("BRAINBOT_BOT_TOKEN", "")
os.environ.setdefault("SECRET_KEY", "cle-de-test-uniquement")
os.environ.setdefault("COOKIE_SECURE", "false")
