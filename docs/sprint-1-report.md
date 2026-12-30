# Rapport Sprint 1 (partiel) — 30 décembre 2026

**G1 : non franchi.** La partie sans compte est terminée ; il manque l'appel réel. G0 reste ouvert pour la même raison.

## Livré
| Brique | Comportement |
|---|---|
| Base | Tables `calls`, `events`, `turns` ; migration réversible |
| Suivi d'appel | `/voice/status` et `/voice/ended` signés ; un même événement n'est appliqué qu'une fois |
| Reprise | Contexte rechargé après coupure ou redémarrage ; la question restée sans réponse est traitée |
| Interruption | L'agent ne retient que ce que l'appelant a réellement entendu |
| Silence | Une relance après 10 s, puis fin d'appel polie |
| Plafonds | 50 appels et 60 min par jour, 3 min par appel ; une reconnexion ne remet pas le temps à zéro |
| LLM | Interface commune, stub gratuit, adaptateur Claude Haiku 5.5 |

## Vérifié le 30 décembre
- 52 tests réussis sur PostgreSQL 16 ; 51 sur SQLite (le test de verrouillage concurrent demande PostgreSQL).
- Serveur local tué puis relancé en plein appel simulé : la conversation reprend.
- Aucun compte utilisé, aucune dépense.

## Non vérifié
- Tout ce qui dépend de Twilio réel : reconnexion automatique, signature `wss://`, interruption audio, latence.
- Claude réel : l'adaptateur n'a parlé qu'à un faux serveur. Qualité des réponses et délai inconnus.
- La CI GitHub n'a jamais tourné.
- Le délai de silence repose sur une estimation du temps de parole (150 mots/min), à régler sur de vrais appels.
