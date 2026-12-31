# Rapport Sprint 3 (avance partielle) — 31 décembre 2026

**G3 : non franchi.** G3 demande A1 au téléphone. Tout ce qui suit est **simulé** : registre fictif, modèle scripté, aucun appel.

## Livré
- **Approbation** par le responsable stock, liée à l'empreinte exacte du plan et valable 15 minutes. Les stocks sont relus juste
  avant : s'ils ont changé, il faut réentendre et réapprouver le nouveau plan.
- **Registre d'outils** fermé : `stock.reserve` et `purchase.create_test_order`, avec `dry_run`, `execute`, `verify`.
- **Registre fictif** (`lab-ledger`) persistant en base. Rien ne sort de l'application.
- **Exécution** journalisée avant chaque écriture, une clé unique par étape, relecture obligatoire avant d'annoncer un succès.
- **Reprise** au redémarrage. Le demandeur peut rappeler et entendre le résultat réel.
- En `dry_run`, réglage par défaut, le moteur d'exécution n'est pas chargé et aucune approbation n'est proposée.

## Vérifié
- 189 tests. SQLite : 185 réussis, 4 réservés à PostgreSQL. PostgreSQL 16 : 159 réussis, sans les 30 de l'outil d'essai du modèle.
- 11 garde-fous retirés tour à tour dans une copie : chaque fois, au moins un test échoue.
- Un vrai processus tué juste après une écriture : au redémarrage, une réservation et une commande, sans doublon.

| Cas | Résultat |
|---|---|
| L01 normal, A2, surplus, pénurie | quantités exactes, relues ; pénurie annoncée comme partielle |
| L05 plan refusé ou approbation expirée | aucune écriture |
| L06 écriture puis délai dépassé | un seul document |
| L07 outil inconnu, donnée invalide | rejeté, aucune écriture |
| L12 coupure pendant l'exécution | reprise sans doublon ; si l'approbation a expiré, rien de nouveau n'est lancé |
| Aucune réponse du système | « could not be confirmed », jamais « réservé » |

## Non vérifié, limites
- Vrai modèle, par écrit : accord exécuté 3/3, refus et hésitation 3/3 sans écriture (`docs/llm-trial.md`, essai 7). Jamais au téléphone.
- Le code sait que le plan a été transmis au modèle au tour précédent, pas que l'appelant l'a entendu jusqu'au bout.
- Qui connaît le code du responsable peut approuver (limite déjà notée en ADR-14).
- Le registre fictif reconnaît les clés déjà reçues. Avec ERPNext, il faudra vérifier qu'une recherche par clé est possible.
- **Le stock fictif s'épuise.** Pour la démo : `python -m collectivemind.adapters.ledger --reset`, refusé si une mission est en cours,
  ou `LAB_REFILL_MINUTES=30` pour que le stock revienne seul. Les documents restent alors consultables.
