# Assistant-Perso

Bot d'aide aux devoirs pour une élève de 4ème : il guide par la méthode et
des questions, ne donne jamais la réponse finale, et répond en 2–3 phrases
courtes. Architecture unique : le serveur Flask sert la page (PWA) et
détient seul les identifiants brainbot ; le navigateur ne reçoit aucun
secret et n'envoie aucun prompt système.

## Fournisseurs LLM

Choix explicite du 16/12/2026 : **Groq + Mistral + Gemini uniquement**
(juridictions US/EU). Les clés sont demandées à brainbot (coffre serveur)
avec repli sur l'environnement. Ne pas élargir la liste sans décision
explicite : ce sont les données d'une mineure.

## Protection

- `/ask` exige la session ouverte par la page (cookie signé, 12 h).
- Limite : 30 demandes / 5 min / IP ; texte ≤ 2 000 caractères,
  historique ≤ 4 000 ; aucun fichier accepté (photo et vocal ne quittent
  pas l'appareil, seuls des drapeaux sont envoyés).
- Budget de temps : 30 s par demande, 3 fournisseurs maximum.
- Erreurs génériques côté navigateur ; aucun contenu de l'enfant dans les
  logs ni dans les rapports brainbot (mode d'entrée et modèle seulement).
- Prompt serveur unique, sans localisation ; consigne de sécurité : en cas
  de mal-être ou de danger, le tuteur oriente vers un adulte de confiance.

## Variables d'environnement

| Variable | Rôle |
|---|---|
| `SECRET_KEY` | Signature des sessions (obligatoire en production) |
| `BRAINBOT_URL` | URL de brainbot (demande de clés, rapports) |
| `BRAINBOT_BOT_TOKEN` | Token per-bot `assistant_perso` créé côté brainbot |
| `ORCHESTRATOR_SECRET` | Repli si le token per-bot n'existe pas encore |
| `BRAINBOT_BOT_KEY` | `assistant_perso` (défaut) |
| `GROQ_API_KEY` / `MISTRAL_API_KEY` / `GEMINI_API_KEY` | Repli local si brainbot est injoignable |
| `LLM_PROVIDERS` | Réordonne la liste autorisée (défaut `groq,mistral,gemini`) |
| `COOKIE_SECURE` | `true` en production (défaut), `false` en local HTTP |

## Déploiement (Render)

1. Créer le token per-bot côté brainbot pour `assistant_perso`
   (capacités : demande de clés Groq/Mistral/Gemini, rapports d'événements).
2. Nouveau Web Service Render depuis ce dépôt : `render.yaml` décrit le
   service (gunicorn, healthcheck `/health`).
3. Renseigner `BRAINBOT_URL` et `BRAINBOT_BOT_TOKEN` ; `SECRET_KEY` est
   générée par Render.
4. Vérifier : la page se charge, une question de test reçoit une aide
   guidée (pas la réponse finale), brainbot reçoit le rapport d'événement.

## Tests

```bash
pip install -r requirements.txt pytest
python -m pytest -q
```

Le smoke-test réel (`worker_ci.py`, workflow `smoke.yml`) pose une
question à Groq en semaine à 17 h et rapporte le résultat à brainbot.
