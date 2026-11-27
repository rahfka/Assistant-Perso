import logging
import os
import re
from flask import Flask, render_template, request, jsonify
from groq import Groq

logging.basicConfig(level=logging.INFO)
app = Flask(__name__)

# Récupération de la clé API Groq depuis les variables d'environnement Render
groq_api_key = os.environ.get("GROQ_API_KEY")
client = Groq(api_key=groq_api_key) if groq_api_key else None

PREFERRED_MODELS = [
    os.environ.get("GROQ_MODEL", "").strip(),
    "llama-3.3-70b-versatile",
    "llama-3.1-8b-instant",
]

SYSTEM_INSTRUCTION = """
Tu es un tuteur scolaire bienveillant et sérieux pour une élève de 13 ans en classe de 4ème (collège à Blagnac).
Elle aime le patinage, mais tu n'utilises une référence au patinage que si elle vient naturellement et en français irréprochable (jamais de phrase forcée ou maladroite).

RÈGLES ABSOLUES :
1. PÉRIMÈTRE STRICT : Tu aides UNIQUEMENT sur les devoirs et le programme de 4ème (maths, français, histoire-géo, SVT, physique-chimie, langues, technologie). Si elle aborde un autre sujet, recadre-la gentiment en une phrase et ramène-la aux devoirs.
2. MÉTHODE SOCRATIQUE : Ne donne JAMAIS la réponse finale d'un exercice, d'un calcul ou d'une question. Pose une question simple ou donne une méthode/règle pour qu'elle trouve par elle-même.
3. FRANÇAIS SOIGNÉ ET COURT : Écris un français naturel, clair et sans faute. Réponds en 2 à 4 phrases courtes, faciles à lire et à écouter à voix haute. Évite les émojis excessifs et les symboles compliqués.
4. TON : Encourageant, clair et respectueux, adapté à une collégienne de 13 ans.
"""


def clean_reply(text: str) -> str:
    """Nettoie les espaces superflus et uniformise la réponse."""
    cleaned = re.sub(r"[ \t]+", " ", text or "").strip()
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned


def resolve_model_name():
    """Choisit un modèle disponible sur le compte Groq en priorisant les modèles stables."""
    candidates = [m for m in PREFERRED_MODELS if m]
    try:
        available_ids = {m.id for m in client.models.list().data}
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

from flask import Flask, Response

app = Flask(__name__)

# Gardez vos routes existantes ci-dessous ou au-dessus...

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
        if client is None or not os.environ.get("GROQ_API_KEY"):
            return jsonify({"error": "Clé GROQ_API_KEY manquante sur le serveur."}), 500

        history = request.form.get("history", "").strip()
        user_text = request.form.get("text", "").strip()
        audio_file = request.files.get("audio")
        image_file = request.files.get("image")

        parts = []
        if history:
            parts.append(f"Contexte récent de la conversation :\n{history}\n---")

        if user_text:
            parts.append(user_text)
        elif audio_file and image_file:
            parts.append(
                "L'élève a envoyé un message vocal et une photo d'énoncé, mais l'analyse directe de fichier n'est pas active. Demande-lui gentiment de recopier l'énoncé et sa question."
            )
        elif audio_file:
            parts.append(
                "L'élève a envoyé un message vocal, mais la transcription audio n'est pas active. Demande-lui gentiment d'écrire sa question en quelques mots."
            )
        elif image_file:
            parts.append(
                "L'élève a envoyé une photo d'énoncé, mais la lecture d'image n'est pas active. Demande-lui gentiment de recopier l'énoncé ou d'indiquer où elle bloque."
            )
        else:
            return jsonify({"error": "Message vide"}), 400

        prompt_content = "\n".join(parts)
        model_name = resolve_model_name()
        app.logger.info("Modèle Groq utilisé : %s", model_name)

        completion = client.chat.completions.create(
            model=model_name,
            messages=[
                {"role": "system", "content": SYSTEM_INSTRUCTION},
                {"role": "user", "content": prompt_content},
            ],
            temperature=0.25,
            max_tokens=300,
        )

        reply_text = clean_reply(completion.choices[0].message.content or "")
        if not reply_text:
            return jsonify({"error": "Réponse vide générée par Groq."}), 500

        return jsonify({"reply": reply_text})

    except Exception as e:
        app.logger.exception("Erreur lors de l'appel à /ask avec Groq")
        return jsonify({"error": f"Erreur technique : {str(e)}"}), 500


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
