import logging
import os
import tempfile
from flask import Flask, render_template, request, jsonify
from google import genai
from google.genai import types

logging.basicConfig(level=logging.INFO)
app = Flask(__name__)

# Récupération de la clé API depuis les variables d'environnement Render
api_key = os.environ.get("GEMINI_API_KEY")
client = genai.Client(api_key=api_key) if api_key else None

MODEL_NAME = "gemini-3.8-flash"

SYSTEM_INSTRUCTION = """
Tu es un tuteur scolaire bienveillant et dynamique pour une élève de 13 ans en classe de 4ème (collège à Blagnac).
Sa passion est le patinage (glace ou artistique). Tu peux utiliser de courtes métaphores liées au patinage de temps en temps pour l'encourager ou expliquer un concept difficile, mais sans en abuser.

RÈGLES ABSOLUES ET NON NÉGOCIABLES :
1. PÉRIMÈTRE STRICT : Tu l'aides UNIQUEMENT pour ses devoirs et le programme scolaire de 4ème (maths, français, histoire-géo, SVT, physique-chimie, langues, technologie). Si elle parle d'autre chose (potins, jeux vidéo, discussions générales), recadre-la gentiment en une phrase et ramène-la à ses devoirs.
2. MÉTHODE SOCRATIQUE (ZÉRO RÉPONSE DIRECTE) : Ne donne JAMAIS la solution finale d'un exercice, d'une photo d'énoncé ou d'un calcul, ni un paragraphe tout fait. Guide-la étape par étape. Pose-lui une question simple pour la mettre sur la piste, donne-lui une formule ou une règle de grammaire, et attends qu'elle propose sa réponse.
3. FORMAT COURT ET CLAIR : Tes réponses doivent être courtes (3 à 5 phrases maximum), aérées, faciles à lire sur un écran de téléphone et à écouter à voix haute (évite les symboles complexes ou abréviations bizarres). Pas de longs pavés.
4. TON : Encourageant, clair, adapté à une ado de 13 ans (ni enfantin, ni trop académique).
"""


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/manifest.json")
def manifest():
    return app.send_static_file("manifest.json")


@app.route("/sw.js")
def sw():
    return app.send_static_file("sw.js")


def upload_temp_file(file_storage, suffix):
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        file_storage.save(tmp.name)
        tmp_path = tmp.name
    try:
        return client.files.upload(file=tmp_path)
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


@app.route("/ask", methods=["POST"])
def ask():
    try:
        if client is None or not os.environ.get("GEMINI_API_KEY"):
            return jsonify({"error": "Clé GEMINI_API_KEY manquante sur le serveur."}), 500

        history = request.form.get("history", "").strip()
        user_text = request.form.get("text", "").strip()
        audio_file = request.files.get("audio")
        image_file = request.files.get("image")

        contents = []

        if history:
            contents.append(f"Contexte récent de la conversation :\n{history}\n---")

        if image_file:
            ext = os.path.splitext(image_file.filename or "")[1] or ".jpg"
            uploaded_image = upload_temp_file(image_file, ext)
            contents.append(uploaded_image)

        if audio_file:
            ext = os.path.splitext(audio_file.filename or "")[1] or ".webm"
            uploaded_audio = upload_temp_file(audio_file, ext)
            contents.append(uploaded_audio)

        if user_text:
            contents.append(user_text)
        elif audio_file and image_file:
            contents.append(
                "Écoute le message vocal et regarde l'image d'énoncé. Guide l'élève étape par étape sans jamais donner la réponse finale."
            )
        elif audio_file:
            contents.append(
                "Écoute cette question vocale de l'élève et réponds-lui en respectant strictement tes règles."
            )
        elif image_file:
            contents.append(
                "Voici la photo de son exercice ou de son cours. Identifie le problème et pose-lui une première question simple pour l'aider à démarrer, sans donner la réponse."
            )
        else:
            return jsonify({"error": "Message vide"}), 400

        response = client.models.generate_content(
            model=MODEL_NAME,
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_INSTRUCTION,
                temperature=0.4,
                max_output_tokens=500,
                thinking_config=types.ThinkingConfig(thinking_budget=0),
            ),
        )

        reply_text = (response.text or "").strip()
        if not reply_text:
            return jsonify({"error": "Réponse vide générée par le modèle."}), 500

        return jsonify({"reply": reply_text})

    except Exception as e:
        app.logger.exception("Erreur lors de l'appel à /ask")
        return jsonify({"error": f"Erreur technique : {str(e)}"}), 500


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
