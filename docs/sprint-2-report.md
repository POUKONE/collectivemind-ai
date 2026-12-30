# Rapport Sprint 2 (avance partielle) — 30 décembre 2026

**G2 : non franchi.** Travail pris en avance pendant l'attente de Twilio ; G0 et G1 restent prioritaires et ouverts.

## Livré, en simulation
- Mission enregistrée en base, avec transitions contrôlées et trace de chaque étape.
- Demande typée : article, quantité, unité, site, échéance ; l'agent sait ce qui manque.
- Lecture du stock et du fournisseur fictifs, contribution humaine avec consentement.
- Contradictions bloquantes, arbitrage avec preuve, plan recalculé si une donnée change.

| Cas | Résultat du plan |
|---|---|
| A1 : besoin 200 | réserver 120, commander 80 |
| A2 : besoin 160 | réserver 100, commander 60 |
| Surplus : besoin 90 | réserver 90, aucune commande |
| Pénurie : besoin 200 | réserver 100, commander 60, manque 40 annoncé |
| L03 : système 120, responsable 80 | plan bloqué, question posée |

## Non fait
- Le téléphone et le LLM ne pilotent pas encore les missions.
- Aucune réservation ni commande n'est exécutée : le plan s'arrête à « en attente d'approbation » (Sprint 3).
- Le rôle du participant n'est pas authentifié.
