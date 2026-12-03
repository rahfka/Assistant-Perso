import os
import sys
from datetime import datetime, timezone
import requests

from app import SYSTEM_INSTRUCTION, clean_reply, get_groq_client, resolve_model_name

BRAINBOT_URL = os.environ.get("BRAINBOT_URL", "").strip().rstrip("/")
ORCHESTRATOR_SECRET = os.environ.get("ORCHESTRATOR_SECRET", "").strip()
BRAINBOT_BOT_KEY = os.environ.get("BRAINBOT_BOT_KEY", "assistant_perso").strip()


def _headers() -> dict[str, str]:
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if ORCHESTRATOR_SECRET:
        headers["Authorization"] = f"Bearer {ORCHESTRATOR_SECRET}"
        headers["X-Orchestrator-Secret"] = ORCHESTRATOR_SECRET
    return headers


def poll_commands() -> list[dict]:
    if not BRAINBOT_URL:
        return []
    try:
        resp = requests.get(
            f"{BRAINBOT_URL}/api/bots/{BRAINBOT_BOT_KEY}/commands",
            headers=_headers(),
            timeout=15,
        )
        if resp.status_code == 200:
            data = resp.json()
            if isinstance(data, dict):
                return data.get("commands") or []
    except Exception as exc:
        print(f"[Avertissement] Poll commandes échoué : {exc}")
    return []


def send_report(status: str, summary: str, details: dict | None = None) -> None:
    if not BRAINBOT_URL:
        print("[Info] BRAINBOT_URL non défini, rapport non envoyé.")
        return

    payload = {
        "bot": BRAINBOT_BOT_KEY,
        "status": status,
        "type": "ci_check",
        "summary": summary,
        "message": summary,
        "details": details or {},
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    try:
        resp = requests.post(
            f"{BRAINBOT_URL}/api/bots/{BRAINBOT_BOT_KEY}/event",
            json=payload,
            headers=_headers(),
            timeout=20,
        )
        print(f"[Orchestrateur] Rapport envoyé ({status}) -> HTTP {resp.status_code}")
    except Exception as exc:
        print(f"[Erreur] Échec envoi rapport vers BrainBot : {exc}")


def run_ci() -> int:
    commands = poll_commands()
    command_names = [str(c.get("command", "")).strip() for c in commands if isinstance(c, dict)]

    groq_client = get_groq_client()
    if groq_client is None:
        msg = "Clé Groq indisponible (ni via BrainBot ni via GROQ_API_KEY)."
        send_report("error", msg, {"executed_commands": command_names})
        print(f"[Erreur] {msg}")
        return 1

    model_name = resolve_model_name(groq_client)
    test_prompt = os.environ.get(
        "ASSISTANT_CI_PROMPT",
        "Donne un court exercice de méthode en mathématiques niveau 4ème (équations ou fractions) en appliquant tes règles.",
    ).strip()

    try:
        completion = groq_client.chat.completions.create(
            model=model_name,
            messages=[
                {"role": "system", "content": SYSTEM_INSTRUCTION},
                {"role": "user", "content": test_prompt},
            ],
            temperature=0.25,
            max_tokens=180,
        )
    except Exception as exc:
        msg = f"Erreur appel Groq ({model_name}) : {exc}"
        send_report("error", msg, {"model": model_name, "executed_commands": command_names})
        print(f"[Erreur] {msg}")
        return 1

    raw_content = completion.choices[0].message.content if completion.choices else ""
    reply = clean_reply(raw_content or "")
    if not reply:
        send_report("warning", "Réponse vide reçue de Groq lors du cycle CI.", {"model": model_name})
        return 1

    send_report(
        "ok",
        f"AssistantPerso CI OK (modèle {model_name}) : {reply[:140]}",
        {
            "model": model_name,
            "executed_commands": command_names,
            "sample_reply": reply,
        },
    )
    print(f"[Succès] Modèle : {model_name}\nRéponse : {reply}")
    return 0


if __name__ == "__main__":
    sys.exit(run_ci())
