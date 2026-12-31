# Rapport Sprint 2 (avance partielle) — 30 décembre 2026

**G2 : non franchi.** Travail pris en avance pendant l'attente de Twilio ; G0 et G1 restent prioritaires et ouverts.

## Livré, en simulation
- Mission enregistrée en base, avec transitions contrôlées et trace de chaque étape.
- Demande typée, lecture du stock et du fournisseur fictifs, contribution humaine avec consentement.
- Contradictions bloquantes, arbitrage avec preuve, plan recalculé si une donnée change.
- Conversation reliée aux missions : le modèle demande une action par un outil, le code l'accepte ou la refuse (ADR-14).
- Codes à six chiffres : le responsable stock rejoint la mission, le demandeur peut rappeler.

| Cas | Résultat du plan |
|---|---|
| A1 : besoin 200 | réserver 120, commander 80 |
| A2 : besoin 160 | réserver 100, commander 60 |
| Surplus : besoin 90 | réserver 90, aucune commande |
| Pénurie : besoin 200 | réserver 100, commander 60, manque 40 annoncé |
| L03 : système 120, responsable 80 | plan bloqué, question posée |

## Scénario simulé de bout en bout
Trois appels passent par la vraie boucle vocale et le vrai adaptateur Claude, face à un **faux serveur Claude dont les réponses
sont écrites d'avance** : demande, avis contraire du responsable, puis rappel du demandeur, qui obtient le plan (80 réservés,
80 commandés, 40 manquants).

## Vérifié le 30 décembre
- 104 tests réussis sur PostgreSQL 16 ; 102 sur SQLite (2 demandent PostgreSQL).
- Trois garde-fous retirés tour à tour dans une copie : à chaque fois, des tests échouent.

## Non vérifié, non fait
- Vrai modèle essayé par écrit seulement, le 31 décembre : 16 scénarios sur 21 au dernier essai, surtout des réponses trop longues. Consentement demandé 6 fois sur 6. Détails : `docs/llm-trial.md`.
- Aucun appel réel.
- Aucune réservation ni commande n'est exécutée : le plan s'arrête à « en attente d'approbation » (Sprint 3).
