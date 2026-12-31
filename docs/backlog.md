# Backlog — P0 obligatoire, P1 robustesse, P2 confort

Chaque ligne se termine par son test d'acceptation. `[x]` = fait et vérifié.

## S0 — 28-30 déc. → G0
- [x] P0 Dépôt isolé, configuration typée, `.env.example` → tests de configuration
- [x] P0 `/health` sans secret → test
- [x] P0 Webhook et WebSocket signés, interruption → tests simulés et serveur local
- [x] P0 Fixtures A1/A2 et index L01-L12 → oracle de cohérence
- [x] P0 ADR, backlog, écarts entre documents
- [x] P0 **Porteur** : inscription au concours (déclarée le 30 déc.)
- [ ] P0 **Porteur** : lecture du règlement, admissibilité
- [x] P0 **Porteur** : compte Twilio créé, crédits du hackathon demandés (en attente au 31 déc.)
- [ ] P0 **Porteur** : le 2 janv., payer ou attendre le crédit → `docs/twilio-decision.md`
- [ ] P0 **Porteur** : compte Twilio sorti du mode essai, addendum IA, numéro, plafond de dépense
- [x] P0 **Porteur** : LLM et hébergeur validés (ADR-08, ADR-09)
- [ ] P0 **Porteur** : créer les comptes console Claude et Render
- [ ] P0 Spike : appel réel → CallSid noté, interruption entendue
- [ ] P0 CI verte → premier push, après accord

## S1 — 31 déc.-4 janv. → G1 : appel réel, interruption, reprise
- [ ] P0 Déploiement HTTPS/WSS → `/health` public
- [x] P0 Adaptateur LLM en streaming + stub → tests avec faux serveur
- [ ] P0 Première réponse du vrai modèle au téléphone
- [x] P0 PostgreSQL, Alembic, journal d'événements → migration rejouable, événement unique
- [x] P0 `POST /voice/status` signé et dédupliqué → même événement deux fois = une ligne
- [x] P0 Silence, reprise après coupure → simulé, serveur tué en plein appel
- [ ] P0 Les mêmes cas sur un vrai appel → L02, L12 (partie voix)
- [x] P0 Plafond d'appels et de minutes par jour, avant exposition publique
- [ ] P0 Mesure de latence sur l'audio réel
- [x] P1 Accès par code et rôle (F02) → en simulation

## S2 — 5-9 janv. → G2 : mission, 2 sources, conflit traité
- [x] P0 Extraction typée par outils, confirmation contrôlée par le code (F03) → avec un faux modèle
- [x] P0 Relier le moteur de mission à la conversation → trois appels simulés
- [x] P0 Essai du vrai modèle préparé, plafonné → `docs/llm-trial.md`
- [x] P0 **Porteur** : clé Claude dans `.env`, accord pour lancer l'essai
- [ ] P0 Mêmes scénarios avec le vrai modèle : bons outils, codes dictés, délai de réponse → 22/30 au septième essai du 31 déc., 30/30 missions au bon état, défauts de forme dans `docs/llm-trial.md`
- [x] P0 Accepter « Lab A » comme site ; ne plus redemander l'unité ; corriger le contrôle des fausses promesses
- [x] P0 Réduire le délai du premier mot → réponse à 1,2 s en médiane depuis le PC, sans réflexion (ADR-08)
- [x] P1 L'agent ne propose que ce que ses outils permettent ; références dites en mots naturels
- [x] P1 Réponses plus courtes au téléphone ; article inconnu mieux expliqué
- [x] P0 Consentement toujours demandé en premier → imposé par le code, 6/6 avec le vrai modèle
- [x] P0 Annoncer le plan complet : phrase rédigée par le code → 14/14 avec le vrai modèle
- [x] P0 Ne promettre ni contact ni approbateur → aucun cas à l'essai 7
- [x] P0 Machine d'état durable et plan DAG (F07) → transitions interdites refusées
- [x] P0 `stock.read` sur données fictives ; contributions avec consentement (F05)
- [x] P0 `participant.request_input` : le responsable rejoint la mission par code (ADR-04) → en simulation
- [x] P0 Contradictions et lacunes avec provenance → L03, L04 en simulation
- [ ] P1 Appel sortant vers contact consentant (F06)
- [ ] P2 Conseiller OpenClaw en lecture seule, après G1 seulement (ADR-15)

## S3 — 10-14 janv. → G3 : A1 réel, écrit et relu
- [ ] P0 Connecteur du système métier de test (ADR-07)
- [x] P0 Registre d'outils, contrat `dry_run/execute/verify`, reçus → en simulation, `docs/sprint-3-report.md`
- [ ] P0 **Porteur** : confirmer le responsable stock comme approbateur (ADR-16)
- [x] P0 Approbation liée au hash du plan, expiration (F08) → L05 en simulation
- [x] P0 Idempotence et réconciliation après timeout (F09) → L06, L07, L12 en simulation
- [x] P0 Approbation et résultat avec le vrai modèle, par écrit → accord, refus, hésitation 3/3
- [ ] P1 Mesurer la première parole depuis que la première phrase est retenue
- [x] P0 Remise à zéro du stock fictif : commande `--reset`, ou retour automatique avec `LAB_REFILL_MINUTES`
- [ ] P0 A1 de bout en bout au téléphone → L01

## S4 — 15-19 janv. → G4 : cycle de capitalisation complet
- [x] P0 DSL typée, validation indépendante (F13-F14), calcul du plan → L08, lot 1 de `docs/g4-design.md`
- [x] P0 Trace d'une mission réussie → DSL (F11-F12) → en simulation, lot 2
- [x] P0 Dry-run sans mutation (F15) → L09, tout en mémoire
- [x] P0 Approbation, version immuable, publication, révocation (F16) → en simulation, lot 3
- [ ] P0 Publication à la voix essayée avec le vrai modèle, par écrit
- [x] P0 Réemploi en un appel, repli, délégation limitée, suspension (F17) → L10, surplus, pénurie en simulation, lot 4
- [x] P0 Compteurs et comparaison avec et sans workflow (F18) → en simulation
- [x] P0 Identification par numéro enregistré et code au clavier (ADR-18) → en simulation
- [ ] P0 Touches du clavier et numéro reçu vérifiés sur un vrai appel
- [ ] P0 Choisir `CALLER_CHECK` pour le jury et fournir le code dans les instructions de test
- [ ] P0 A2 au téléphone, valeurs recalculées, mesure T1/T2 (F17-F18) → L10, surplus, pénurie
- [ ] P2 Proposition d'amélioration (F19)

## S5 — 20-22 janv. → G5
- [ ] P0 DomainPack réservation laboratoire → L11
- [ ] P0 20 scénarios, 20 interruptions, T01-T15, limites documentées
- [ ] P1 Console minimale trace/approbation
- [ ] P2 ITSM, SimPy, français

## S6 — 23-25 janv. → G6
- [ ] P0 Accès juges gratuit et stable jusqu'au 17 février 02 h (Paris)
- [x] P0 Dépôt public et licence MIT
- [ ] P0 README EN, vidéo < 3 min, Devpost EN
- [ ] P0 Soumission avant le 25 janvier 20 h (Paris)
