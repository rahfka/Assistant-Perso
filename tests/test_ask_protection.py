"""Tests PR2 : /ask fermé (session, limites, erreurs génériques, budget)."""

import time

import pytest

import app as perso


@pytest.fixture()
def client():
    perso.app.config["TESTING"] = True
    perso._rate_hits.clear()
    with perso.app.test_client() as c:
        yield c


@pytest.fixture()
def client_connecte(client):
    client.get("/")
    return client


def test_ask_sans_session_401(client):
    res = client.post("/ask", data={"text": "bonjour"})
    assert res.status_code == 401


def test_ask_avec_session_ok(client_connecte, monkeypatch):
    monkeypatch.setattr(
        perso, "generate_tutor_reply", lambda p: ("Bien reçu !", "mock", [])
    )
    res = client_connecte.post("/ask", data={"text": "bonjour"})
    assert res.status_code == 200


def test_rate_limit_429(client_connecte, monkeypatch):
    monkeypatch.setattr(perso, "ASK_RATE_LIMIT", 2)
    monkeypatch.setattr(
        perso, "generate_tutor_reply", lambda p: ("Bien reçu !", "mock", [])
    )
    assert client_connecte.post("/ask", data={"text": "a"}).status_code == 200
    assert client_connecte.post("/ask", data={"text": "b"}).status_code == 200
    assert client_connecte.post("/ask", data={"text": "c"}).status_code == 429


def test_texte_trop_long_413(client_connecte):
    res = client_connecte.post("/ask", data={"text": "x" * 5000})
    assert res.status_code == 413


def test_fichier_refuse_400(client_connecte):
    import io

    res = client_connecte.post(
        "/ask",
        data={"text": "voici", "image": (io.BytesIO(b"img"), "photo.png")},
        content_type="multipart/form-data",
    )
    assert res.status_code == 400


def test_erreur_generique_sans_detail(client_connecte, monkeypatch):
    def boom(prompt):
        raise RuntimeError("detail-secret-interne")

    monkeypatch.setattr(perso, "generate_tutor_reply", boom)
    res = client_connecte.post("/ask", data={"text": "bonjour"})
    assert res.status_code == 500
    assert "detail-secret-interne" not in res.get_data(as_text=True)


def test_gemini_cle_en_entete(monkeypatch):
    captured = {}

    class FakeResp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"candidates": [{"content": {"parts": [{"text": "Réponse"}]}}]}

    def fake_post(url, **kwargs):
        captured.update(kwargs)
        return FakeResp()

    monkeypatch.setattr(perso.requests, "post", fake_post)
    reply, _ = perso._call_gemini("cle-test", "prompt")
    assert reply == "Réponse"
    assert captured["headers"]["x-goog-api-key"] == "cle-test"
    assert "params" not in captured


def test_cle_perimee_oubliee(monkeypatch):
    monkeypatch.setattr(perso, "BRAINBOT_URL", "")
    perso._key_cache["groq"] = ("vieille-cle", time.monotonic() - 100_000)
    assert perso.fetch_provider_key("groq") == ""
    assert "groq" not in perso._key_cache


def test_cle_perimee_recente_toleree(monkeypatch):
    monkeypatch.setattr(perso, "BRAINBOT_URL", "")
    perso._key_cache["groq"] = ("cle-recente", time.monotonic() - 700)
    assert perso.fetch_provider_key("groq") == "cle-recente"
    perso._key_cache.pop("groq", None)


def test_sans_token_pas_dappel_brainbot(monkeypatch):
    monkeypatch.setattr(perso, "BRAINBOT_URL", "https://brainbot.example")
    monkeypatch.setattr(perso, "BRAINBOT_BOT_TOKEN", "")
    monkeypatch.setattr(perso, "ORCHESTRATOR_SECRET", "")
    perso._key_cache.pop("groq", None)

    def interdit(*args, **kwargs):
        raise AssertionError("brainbot ne doit pas être appelé sans token")

    monkeypatch.setattr(perso.requests, "get", interdit)
    assert perso.fetch_provider_key("groq") == ""


def test_budget_de_temps(monkeypatch):
    monkeypatch.setattr(perso, "ASK_TIME_BUDGET_SECONDS", 0)
    with pytest.raises(RuntimeError):
        perso.generate_tutor_reply("prompt")
