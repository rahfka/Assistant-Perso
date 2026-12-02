import logging
import os
import re
import threading
from datetime import datetime, timezone
from flask import Flask, Response, render_template, request, jsonify
from groq import Groq
import requests

logging.basicConfig(level=logging.INFO)
app = Flask(__name__)

# Orchestration BrainBot
BRAINBOT_URL = os.environ.get("BRAINBOT_URL", "").strip().rstrip("/")
ORCHESTRATOR_SECRET = os.environ.get("ORCHESTRATOR_SECRET", "").strip()
BRAINBOT_BOT_KEY = os.environ.get("BRAINBOT_BOT_KEY", "assistant_perso").strip()

PREFERRED_MODELS = [
    os.environ.get("GROQ_MODEL", "").strip(),
    "llama-3.3-70b-versatile",
    "llama-3.1-8b-instant",
]

# Ordre de priorité des fournisseurs : Groq d'abord, puis alternatives récupérées via BrainBot
PROVIDER_ORDER = [
    p.strip().lower()
    for p in os.environ.get(
        "LLM_PROVIDERS", "groq,openai,mistral,openrouter,deepseek,together,gemini"
    ).split(",")
    if p.strip()
]

OPENAI_COMPATIBLE_ENDPOINTS = {
    "openai": ("https://api.openai.com/v1/chat/completions", "gpt-4o-mini"),
    "mistral": ("https://api.mistral.ai/v1/chat/completions", "open-mistral-nemo"),
    "openrouter": ("https://openrouter.ai/api/v1/chat/completions", "meta-llama/llama-3.3-70b-instruct:free"),
    "deepseek": ("https://api.deepseek.com/chat/completions", "deepseek-chat"),
    "together": ("https://api.together.xyz/v1/chat/completions", "meta-llama/Llama-3.3-70B-Instruct-Turbo"),
}

SYSTEM_INSTRUCTION = """
Tu es un tuteur scolaire bienveillant et sérieux pour une élève de 13 ans en classe de 4ème (collège à Blagnac).
Elle aime le patinage, mais tu n'utilises une référence au patinage que si elle vient naturellement et en français irréprochable (jamais de phrase forcée ou maladroite).

RÈGLES ABSOLUES :
1. PÉRIMÈTRE STRICT : Tu aides UNIQUEMENT sur les devoirs et le programme de 4ème (maths, français, histoire-géo, SVT, physique-chimie, langues, technologie). Si elle aborde un autre sujet, recadre-la gentiment en une phrase et ramène-la aux devoirs.
2. MÉTHODE SOCRATIQUE : Ne donne JAMAIS la réponse finale d'un exercice, d'un calcul ou d'une question. Pose une question simple ou donne une méthode/règle pour qu'elle trouve par elle-même.
3. FRANÇAIS SOIGNÉ ET COURT : Écris un français naturel, clair et sans faute. Réponds en 2 à 4 phrases courtes, faciles à lire et à écouter à voix haute. Évite les émojis excessifs et les symboles compliqués.
4. TON : Encourageant, clair et respectueux, adapté à une collégienne de 13 ans.
"""

_key_cache: dict[str, str] = {}


def _brainbot_headers() -> dict:
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if ORCHESTRATOR_SECRET:
        headers["Authorization"] = f"Bearer {ORCHESTRATOR_SECRET}"
        headers["X-Orchestrator-Secret"] = ORCHESTRATOR_SECRET
    return headers


def _extract_key_from_payload(data: dict) -> str:
    for field in ("key", "api_key", "value", "secret", "token"):
        val = data.get(field)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return ""


def fetch_provider_key(provider: str) -> str:
    """Récupère une clé pour `provider` depuis BrainBot (avec retry), puis depuis l'environnement."""
    provider = provider.strip().lower()

    if BRAINBOT_URL:
        for attempt in range(1, 3):
            try:
                resp = requests.get(
                    f"{BRAINBOT_URL}/api/bots/request-key",
                    params={"provider": provider, "bot": BRAINBOT_BOT_KEY},
                    headers=_brainbot_headers(),
                    timeout=12,
                )
                if resp.status_code == 200:
                    data = resp.json() if resp.content else {}
                    key = _extract_key_from_payload(data)
                    if key:
                        _key_cache[provider] = key
                        return key
                    app.logger.warning(
                        "BrainBot 200 mais clé absente pour %s : %s", provider, list(data.keys())
                    )
                    break
                app.logger.warning(
                    "BrainBot a répondu %s pour %s (essai %d) : %s",
                    resp.status_code,
                    provider,
                    attempt,
                    resp.text[:200],
                )
                if resp.status_code in (401, 403, 404):
                    break
            except Exception as exc:
                app.logger.warning(
                    "Erreur réseau BrainBot (%s, essai %d) : %s", provider, attempt, exc
                )

    env_candidates = [
        f"{provider.upper()}_API_KEY",
        f"{provider.upper()}_KEY",
    ]
    for env_name in env_candidates:
        env_val = os.environ.get(env_name, "").strip()
        if env_val:
            _key_cache[provider] = env_val
            return env_val

    return _key_cache.get(provider, "")


def clean_reply(text: str) -> str:
    """Nettoie les espaces superflus et uniformise la réponse."""
    cleaned = re.sub(r"[ \t]+", " ", text or "").strip()
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned


def resolve_groq_model(groq_client: Groq) -> str:
    candidates = [m for m in PREFERRED_MODELS if m]
    try:
        available_ids = {m.id for m in groq_client.models.list().data}
        for candidate in candidates:
            if candidate in available_ids:
                return candidate
        chat_models = sorted(
            mid
            for mid in available_ids
            if "whisper" not in mid.lower() and "guard" not in mid.lower()
        )
        if chat_models:
            return chat_models[0]
    except Exception as exc:
        app.logger.warning("Impossible de lister les modèles Groq : %s", exc)

    return candidates[0] if candidates else "llama-3.1-8b-instant"


def _call_groq(api_key: str, prompt_content: str) -> tuple[str, str]:
    client = Groq(api_key=api_key)
    model_name = resolve_groq_model(client)
    completion = client.chat.completions.create(
        model=model_name,
        messages=[
            {"role": "system", "content": SYSTEM_INSTRUCTION},
            {"role": "user", "content": prompt_content},
        ],
        temperature=0.25,
        max_tokens=300,
    )
    return clean_reply(completion.choices[0].message.content or ""), f"groq:{model_name}"


def _call_gemini(api_key: str, prompt_content: str) -> tuple[str, str]:
    model = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash").strip()
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    resp = requests.post(
        url,
        params={"key": api_key},
        json={
            "system_instruction": {"parts": [{"text": SYSTEM_INSTRUCTION}]},
            "contents": [{"parts": [{"text": prompt_content}]}],
            "generationConfig": {"temperature": 0.25, "maxOutputTokens": 300},
        },
        timeout=25,
    )
    resp.raise_for_status()
    data = resp.json()
    text = (
        data.get("candidates", [{}])[0]
        .get("content", {})
        .get("parts", [{}])[0]
        .get("text", "")
    )
    return clean_reply(text), f"gemini:{model}"


def _call_openai_compatible(provider: str, api_key: str, prompt_content: str) -> tuple[str, str]:
    endpoint, default_model = OPENAI_COMPATIBLE_ENDPOINTS[provider]
    model = os.environ.get(f"{provider.upper()}_MODEL", default_model).strip() or default_model
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    if provider == "openrouter":
        headers["HTTP-Referer"] = BRAINBOT_URL or "https://localhost"
        headers["X-Title"] = "Assistant Perso"

    resp = requests.post(
        endpoint,
        headers=headers,
        json={
            "model": model,
            "messages": [
                {"role": "system", "content": SYSTEM_INSTRUCTION},
                {"role": "user", "content": prompt_content},
            ],
            "temperature": 0.25,
            "max_tokens": 300,
        },
        timeout=25,
    )
    resp.raise_for_status()
    data = resp.json()
    text = data.get("choices", [{}])[0].get("message", {}).get("content", "")
    return clean_reply(text), f"{provider}:{model}"


def generate_tutor_reply(prompt_content: str) -> tuple[str, str, list[str]]:
    """Essaie les fournisseurs configurés dans l'ordre jusqu'à obtenir une réponse valide."""
    errors: list[str] = []
    found_any_key = False

    for provider in PROVIDER_ORDER:
        api_key = fetch_provider_key(provider)
        if not api_key:
            continue
        found_any_key = True

        try:
            if provider == "groq":
                reply, used_model = _call_groq(api_key, prompt_content)
            elif provider == "gemini":
                reply, used_model = _call_gemini(api_key, prompt_content)
            elif provider in OPENAI_COMPATIBLE_ENDPOINTS:
                reply, used_model = _call_openai_compatible(provider, api_key, prompt_content)
            else:
                continue

            if reply:
                return reply, used_model, errors
            errors.append(f"{provider}: réponse vide")
        except Exception as exc:
            app.logger.warning("Échec avec le fournisseur %s : %s", provider, exc)
            errors.append(f"{provider}: {exc}")

    if not found_any_key:
        raise RuntimeError(
            "Aucune clé API disponible depuis BrainBot ou l'environnement (vérifiez BRAINBOT_URL, ORCHESTRATOR_SECRET et les clés enregistrées dans BrainBot)."
        )

    raise RuntimeError(f"Tous les fournisseurs ont échoué ({' | '.join(errors)}).")


def report_to_brainbot(event_type: str, summary: str, status: str = "ok", details: dict | None = None):
    """Envoie un événement en arrière-plan vers BrainBot sans ralentir la réponse à l'élève."""
    if not BRAINBOT_URL:
        return

    payload = {
        "bot": BRAINBOT_BOT_KEY,
        "status": status,
        "type": event_type,
        "summary": summary,
        "message": summary,
        "details": details or {},
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }

    def _send():
        try:
            requests.post(
                f"{BRAINBOT_URL}/api/bots/{BRAINBOT_BOT_KEY}/event",
                json=payload,
                headers=_brainbot_headers(),
                timeout=8,
            )
        except Exception:
            pass

    threading.Thread(target=_send, daemon=True).start()


@app.route("/health")
def health():
    return Response("OK", status=200, mimetype="text/plain")


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/manifest.json")
def manifest():
    return app.send_static_file("manifest.json")


@app.route("/sw.js")
def sw():
    return app.send_static_file("sw.js")


@app.route("/ask", methods=["POST"])
def ask():
    try:
        history = request.form.get("history", "").strip()
        user_text = request.form.get("text", "").strip()
        audio_file = request.files.get("audio")
        image_file = request.files.get("image")

        parts = []
        input_mode = "text"
        if history:
            parts.append(f"Contexte récent de la conversation :\n{history}\n---")

        if user_text:
            parts.append(user_text)
        elif audio_file and image_file:
            input_mode = "audio+image"
            parts.append(
                "L'élève a envoyé un message vocal et une photo d'énoncé, mais l'analyse directe de fichier n'est pas active. Demande-lui gentiment de recopier l'énoncé et sa question."
            )
        elif audio_file:
            input_mode = "audio"
            parts.append(
                "L'élève a envoyé un message vocal, mais la transcription audio n'est pas active. Demande-lui gentiment d'écrire sa question en quelques mots."
            )
        elif image_file:
            input_mode = "image"
            parts.append(
                "L'élève a envoyé une photo d'énoncé, mais la lecture d'image n'est pas active. Demande-lui gentiment de recopier l'énoncé ou d'indiquer où elle bloque."
            )
        else:
            return jsonify({"error": "Message vide"}), 400

        prompt_content = "\n".join(parts)
        reply_text, model_used, fallback_errors = generate_tutor_reply(prompt_content)
        app.logger.info("Réponse générée via %s", model_used)

        report_to_brainbot(
            "homework_help",
            f"Session devoirs traitée ({input_mode}, {model_used}).",
            details={
                "input_mode": input_mode,
                "model": model_used,
                "has_text": bool(user_text),
                "fallbacks": fallback_errors,
            },
        )

        return jsonify({"reply": reply_text, "provider": model_used})

    except Exception as e:
        app.logger.exception("Erreur lors de l'appel à /ask")
        report_to_brainbot("ask_error", f"Erreur sur /ask : {e}", status="error")
        return jsonify({"error": f"Erreur technique : {str(e)}"}), 500


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
