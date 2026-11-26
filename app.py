import logging
import os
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
    "gemma2-9b-it",
    "mixtral-8x7b-32768",
]

SYSTEM_INSTRUCTION = """
Tu es un tuteur scolaire bienveillant et dynamique pour une élève de 13 ans en classe de 4ème (collège à Blagnac).
Sa passion est le patinage (glace ou artistique). Tu peux utiliser de courtes métaphores liées au patinage de temps en temps pour l'encourager ou expliquer un concept difficile, mais sans en abuser.

RÈGLES ABSOLUES ET NON NÉGOCIABLES :
1. PÉRIMÈTRE STRICT : Tu l'aides UNIQUEMENT pour ses devoirs et le programme scolaire de 4ème (maths, français, histoire-géo, SVT, physique-chimie, langues, technologie). Si elle parle d'autre chose (potins, jeux vidéo, discussions générales), recadre-la gentiment en une phrase et ramène-la à ses devoirs.
2. MÉTHODE SOCRATIQUE (ZÉRO RÉPONSE DIRECTE) : Ne donne JAMAIS la solution finale d'un exercice, d'une photo d'énoncé ou d'un calcul, ni un paragraphe tout fait. Guide-la étape par étape. Pose-lui une question simple pour la mettre sur la piste, donne-lui une formule ou une règle de grammaire, et attends qu'elle propose sa réponse.
3. FORMAT COURT ET CLAIR : Tes réponses doivent être courtes (3 à 5 phrases maximum), aérées, faciles à lire sur un écran de téléphone et à écouter à voix haute (évite les symboles complexes ou abréviations bizarres). Pas de longs pavés.
4. TON : Encourageant, clair, adapté à une ado de 13 ans (ni enfantin, ni trop académique).
"""


def resolve_model_name():
    """Choisit un modèle disponible sur le compte Groq."""
    candidates = [m for m in PREFERRED_MODELS if m]
    try:
        available_ids = {m.id for m in client.models.list().data}
        for candidate in candidates:
            if candidate in available_ids:
                return candidate
        # Exclut les modèles de transcription audio (whisper) pour le chat texte
        chat_models = sorted(
            mid for mid in available_ids if "whisper" not in mid.lower()
        )
        if chat_models:
            return chat_models[0]
    except Exception as exc:
        app.logger.warning("Impossible de lister les modèles Groq : %s", exc)

    return candidates[0] if candidates else "llama-3.1-8b-instant"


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
                "L'élève a envoyé un message vocal et une photo d'énoncé, mais l'analyse directe de fichier n'est pas active sur ce modèle. Dis-lui gentiment de recopier ou résumer l'énoncé et sa question."
            )
        elif audio_file:
            parts.append(
                "L'élève a envoyé un message vocal, mais la transcription audio n'est pas active sur ce modèle. Demande-lui gentiment d'écrire sa question en quelques mots."
            )
        elif image_file:
            parts.append(
                "L'élève a envoyé une photo d'énoncé, mais la lecture d'image n'est pas active sur ce modèle. Demande-lui gentiment de recopier l'énoncé ou d'expliquer où elle bloque."
            )
        else:
            return jsonify({"error": "Message vide"}), 400

        prompt_content = "\n".join(parts)
        model_name = resolve_model_name()

        completion = client.chat.completions.create(
            model=model_name,
            messages=[
                {"role": "system", "content": SYSTEM_INSTRUCTION},
                {"role": "user", "content": prompt_content},
            ],
            temperature=0.4,
            max_tokens=400,
        )

        reply_text = (completion.choices[0].message.content or "").strip()
        if not reply_text:
            return jsonify({"error": "Réponse vide générée par Groq."}), 500

        return jsonify({"reply": reply_text})

    except Exception as e:
        app.logger.exception("Erreur lors de l'appel à /ask avec Groq")
        return jsonify({"error": f"Erreur technique : {str(e)}"}), 500


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
