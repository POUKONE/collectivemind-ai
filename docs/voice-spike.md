# Premier appel réel — procédure

Coût indicatif : Conversation Relay 0,07 $/min + entrant US 0,0085 $/min, soit environ 0,24 $ pour un appel de 3 min,
plus 1,15 $/mois pour le numéro. Hors LLM, hébergement et opérateur de l'appelant.
Source : page de tarifs Twilio US, lue le 29/12/2026.

Payer ou attendre le crédit, et détail des étapes 1 à 4 : `docs/twilio-decision.md`.

## Porteur (console Twilio)
1. Passer le compte en payant et fixer une alerte de consommation.
2. Accepter l'addendum « Predictive and Generative AI/ML Features » (réglages Voice).
3. Obtenir un numéro US local avec la capacité Voice.
4. Renseigner `TWILIO_AUTH_TOKEN` chez l'hébergeur ou dans `.env`, jamais dans une conversation.

## Ensemble
5. Rendre l'application joignable en HTTPS ; renseigner `PUBLIC_BASE_URL` et `DATABASE_URL`, puis lancer `alembic upgrade head`.
6. Numéro → Voice → « A call comes in » : webhook `https://<hôte>/voice`, méthode POST.
   « Call status changes » : `https://<hôte>/voice/status`, POST. **Indispensable** : sans lui, chaque appel compte 3 min dans le plafond.
7. Appeler, puis relever :

| Vérification | Résultat |
|---|---|
| L'accueil annonce une IA | |
| La phrase est comprise et répétée | |
| Parler par-dessus l'agent l'arrête, la nouvelle phrase est traitée | |
| Se taire : « Are you still there? » puis fin d'appel | |
| Raccrocher ferme la session (`disconnected` dans les logs) | |
| CallSid, date, latence ressentie | |

Erreur 64102 ou WebSocket en 403 : vérifier d'abord la signature sur l'URL `wss://` (ADR-10).
