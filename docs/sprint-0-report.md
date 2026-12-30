# Rapport Sprint 0 — 29 décembre 2026

**G0 : non franchi.** Les fondations sont prêtes ; l'appel réel attend les accès Twilio.

## Vérifié
- 22 tests automatisés réussis (Python 3.12.8, Windows).
- Serveur uvicorn local : `/health` répond, WebSocket non signée refusée, WebSocket signée servie.
- Ce sont des tests **simulés** : aucun appel téléphonique, aucun LLM, aucune dépense.

## Non vérifié
- Signature WebSocket par Twilio, qualité vocale, latence, interruption audio : appel réel nécessaire.
- CI GitHub : fichier écrit, jamais exécuté.
- Règlement Devpost : le site refuse la lecture automatisée. Dates et obligations viennent des quatre documents ;
  une recherche web les recoupe en partie. Le porteur doit lire le règlement.

## Poste de développement
| Élément | État |
|---|---|
| Python 3.12.8, Node 24, Git, GitHub CLI connecté | présents |
| Docker, PostgreSQL, tunnel HTTPS | absents |
| Disque C: | 4,8 Go libres (99 % utilisé) : à libérer |
| Disque D: (projet) | 60 Go libres |
| Compte Twilio, clé LLM, hébergeur | non fournis |

## Risques
1. Compte Twilio payant : bloque G0 et G1.
2. ERPNext local suppose Docker, avec ses données sur D: (ADR-07).
3. C: saturé : risque d'échecs d'installation et d'instabilité Windows.
4. Numéro public : prévoir un plafond de minutes avant diffusion.
