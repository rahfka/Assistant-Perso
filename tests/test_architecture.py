"""Tests PR1 : une seule architecture, aucun secret côté client."""

import pytest

import app as perso


@pytest.fixture()
def client():
    perso.app.config["TESTING"] = True
    perso._rate_hits.clear()
    with perso.app.test_client() as c:
        c.get("/")  # ouvre la session d'accès exigée par /ask (PR 2)
        yield c


def test_page_accueil_servie_par_flask(client):
    res = client.get("/")
    assert res.status_code == 200
    assert "chat-box" in res.get_data(as_text=True)


def test_aucun_secret_cote_client(client):
    html = client.get("/").get_data(as_text=True)
    assert "brainbot_secret" not in html
    assert "X-Orchestrator-Secret" not in html
    assert "system_instruction" not in html
    assert "api/assistant-perso/ask" not in html
    # Le front ne parle qu'au serveur, en relatif.
    assert "fetch('/ask'" in html


def test_manifest_et_service_worker(client):
    res = client.get("/manifest.json")
    assert res.status_code == 200
    data = res.get_json()
    assert data["start_url"] == "/"
    assert data["scope"] == "/"

    res = client.get("/sw.js")
    assert res.status_code == 200
    assert "/Assistant-Perso/" not in res.get_data(as_text=True)


def test_health(client):
    res = client.get("/health")
    assert res.status_code == 200


def test_ask_repond_avec_fournisseur_mocke(client, monkeypatch):
    monkeypatch.setattr(
        perso,
        "generate_tutor_reply",
        lambda prompt: ("Regarde la première étape, qu'obtiens-tu ?", "mock", []),
    )
    res = client.post("/ask", data={"text": "Je bloque sur les fractions", "history": ""})
    assert res.status_code == 200
    assert "première étape" in res.get_json()["reply"]


def test_ask_message_vide_400(client):
    res = client.post("/ask", data={"text": "", "history": ""})
    assert res.status_code == 400


def test_ask_drapeau_photo_sans_fichier(client, monkeypatch):
    captured = {}

    def fake_reply(prompt):
        captured["prompt"] = prompt
        return ("Recopie l'énoncé, s'il te plaît.", "mock", [])

    monkeypatch.setattr(perso, "generate_tutor_reply", fake_reply)
    res = client.post("/ask", data={"text": "", "has_image": "1"})
    assert res.status_code == 200
    assert "photo" in captured["prompt"].lower()


def test_headers_brainbot_token_per_bot(monkeypatch):
    monkeypatch.setattr(perso, "BRAINBOT_BOT_TOKEN", "token-per-bot-test")
    monkeypatch.setattr(perso, "ORCHESTRATOR_SECRET", "secret-global-test")
    headers = perso._brainbot_headers()
    assert headers["Authorization"] == "Bearer token-per-bot-test"
