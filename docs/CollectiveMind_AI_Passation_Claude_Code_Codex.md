# CollectiveMind AI — dossier de passation technique

**Version :** 2.1 / 28 décembre 2026  
**Porteur :** Ibrahima Poukone Yogne  
**Concours :** Twilio Voice AI Hackathon, piste 1 (agent vocal IA)  
**Clôture :** 25 janvier 2027, 17 h PT / 26 janvier, 02 h Paris. Soumission interne visée le 25 janvier avant 20 h Paris.  
**Statut :** cahier de démarrage proposé, pas de code ni d'accès externe validés à ce stade. Les choix marqués PROPOSÉ sont des décisions à confirmer, non des décisions déjà prises par le porteur.

## 1. Documents de référence à transmettre à l'agent de développement

- `CollectiveMind_AI_Dossier_Conception_V2.pdf` : spécifications fonctionnelles et architecture.
- `CollectiveMind_AI_Planning_Gantt_Sprints.pdf` : planning S0–S6.
- `CollectiveMind_AI_Laboratoire_Simulation.pdf` : configuration du laboratoire et tests.
- Le présent fichier : décisions restantes, contrats complémentaires et premier plan d'implémentation.

Déposer les quatre fichiers dans `docs/` du futur dépôt. Les PDF sont des références ; ce fichier précise la première tranche technique. Si deux documents diffèrent, demander une décision seulement si elle remet en cause une exigence P0 ; sinon privilégier la version la plus récente, documenter l'écart et ne pas modifier silencieusement le périmètre.

## 2. Contrat produit non négociable

**Résoudre une première mission grâce à l'intelligence collective, générer une automatisation à partir de cette expérience, puis résoudre une deuxième mission plus efficacement grâce à cette automatisation.**

Le produit livré est un **agent téléphonique IA interactif en temps réel**, pas la console web ni le laboratoire. Le téléphone constitue le premier canal. Une mission doit déboucher sur une action effectivement exécutée et vérifiée dans un système métier contrôlé. Annoncer une commande n'est pas la créer ; créer une réservation n'est pas réaliser une intervention physique.

L'intelligence collective est concrète : l'agent sollicite au moins deux sources distinctes et complémentaires, dont une contribution humaine consentante dans la démonstration principale, rapproche leurs faits et leurs contradictions, puis adapte son plan. Plusieurs modèles IA qui répondent au même prompt ne suffisent pas à démontrer ce mécanisme.

L'apprentissage est opérationnel : extraction de règles et de variables à partir d'une trace de réussite, compilation d'un workflow structuré, validation indépendante, simulation, approbation humaine et réemploi contrôlé. Il ne s'agit pas de réentraîner le LLM ni de lui permettre de modifier son propre code.

Un cœur commun est partagé par les secteurs. Un DomainPack apporte uniquement règles, lexique, outil(s), schémas, scénarios et oracles spécifiques. Aucun fork du moteur par domaine.

## 3. Obligations du hackathon et définition du livrable

- Une technologie obligatoire : Twilio Conversation Relay, Agent Connect (recommandé par le concours), Media Streams ou Elastic SIP Trunking. Twilio doit gérer un véritable appel téléphonique interactif en temps réel dans le projet final.
- Piste 1 : accomplir une tâche concrète avec des outils ; gérer interruptions, changements d'avis et erreurs de manière naturelle.
- Projet original ou significativement modifié pendant la période ; utilisation de librairies, données et API tierces selon leurs licences et conditions.
- Dépôt public GitHub/GitLab/Bitbucket, licence open source visible, ensemble du code nécessaire et instructions reproductibles. Ne jamais publier de clés ni données personnelles.
- Numéro/lien d'appel sortant fonctionnel et accès gratuits aux juges jusqu'à la fin du jugement (16 février 2027, 17 h PT / 17 février, 02 h Paris). Fournir des identifiants de test si nécessaire.
- Description, instructions et vidéo en anglais ou avec traduction anglaise ; vidéo YouTube publique de moins de 3 minutes, appel réel dans les 10–15 premières secondes conseillé. Expliciter public cible, Twilio, action et réemploi.
- S'inscrire au concours, accepter les conditions et vérifier individuellement l'admissibilité. Aucun budget de crédits ou éligibilité à un prix n'est présumé.
- Les cinq critères ont un poids égal : mise en œuvre technologique, conception, impact, innovation, présentation.

Sources officielles : https://twilio.devpost.com/rules ; https://twilio.devpost.com/ ; https://www.twilio.com/docs/voice/conversationrelay ; https://www.twilio.com/docs/conversations/agent-connect. Avant toute intégration, vérifier la documentation actuelle du SDK choisi, notamment les événements/enveloppes WebSocket et la configuration du numéro.

## 4. Informations encore manquantes et qui doit décider

| Décision | État | Proposition pour ne pas bloquer |
|---|---|---|
| Dépôt / emplacement | À fournir par Ibrahima | Créer un dépôt isolé `collectivemind-ai`, sans modifier d'autres projets. Ne pas publier sans accord. |
| Compte Twilio, numéro Voice et restrictions | À fournir/vérifier | Essayer un compte actif et un numéro Voice accessible depuis la France ou via trigger hébergé. Les identifiants de test seuls ne prouvent pas un appel réel. |
| Intégration Twilio | PROPOSÉ | Conversation Relay + Programmable Voice, car déjà décrit dans V2. Spike Agent Connect en S0 si accès compatible ; figer un seul chemin au G0, pas deux implémentations. |
| LLM / API | À fournir | Interface fournisseur neutre ; un adaptateur factice déterministe pour tests et un seul adaptateur réel en P0. Claude, OpenAI ou Gemini selon accès, coût, latence. L'outil Claude Code n'impose pas de choisir le LLM Claude pour le produit. |
| Orchestration | PROPOSÉ | Machine d'état Python durable (FastAPI) pour le premier flux vertical ; adopter LangGraph si le spike démontre un bénéfice sans compromettre l'idempotence/persistance. Motiver dans ADR. |
| Python / dépendances | PROPOSÉ | Python 3.11 ou 3.12 selon compatibilité, FastAPI + Pydantic 2 + SQLAlchemy + Alembic + pytest, httpx, SDK Twilio. Figer les versions réellement testées. |
| Hébergement HTTPS/WSS | À fournir | Hébergement compatible WebSocket long et callbacks publics (à choisir au spike). Pas de service de démo dormant ou tunnel éphémère pour les juges. |
| Budget total | À fournir | Fixer plafond appels Twilio, LLM et hébergement jusqu'au jugement ; confirmer calendrier de crédits, paiement et quotas. Aucune dépense automatique. |
| Licence | PROPOSÉ | MIT pour le code original, à valider avec les licences des dépendances ; ne pas relicencier ERPNext. |
| Domaine principal | PROPOSÉ | Réapprovisionnement BTP : action vérifiée dans ERPNext de test. Commerce sur le même pack stock ; réservation scientifique en deuxième domaine. |
| Participants / numéros de test | À fournir | Demandeur + responsable stock/approbateur consentants ; pas de vrais contacts dans les fixtures ni appels aux tiers inconnus. |
| Langues | PROPOSÉ | Anglais en priorité pour la recette et la soumission ; français additionnel si le socle est stable. |
| Politique de rétention | PROPOSÉ | Pas d'enregistrement audio par défaut ; traces textuelles expurgées et durée de rétention explicite (ex. 30 jours pour démo à valider). |

Les clés privées ne doivent pas être envoyées dans un prompt ou incluses dans ce document. Saisir localement les secrets dans `.env` ignoré par Git ou dans le coffre de l'hébergeur. Un agent de code ne doit ni acheter un numéro, ni engager des frais, ni déclencher d'appels vers des tiers, ni rendre un repo public sans validation humaine.

## 5. Périmètre technique cible

| Couche | Choix de départ |
|---|---|
| Voice Gateway | FastAPI HTTP + WSS, SDK Twilio, session CallSid / mission_id, validation des signatures des requêtes Twilio selon la documentation. |
| Intelligence | Adaptateur `LLMProvider`: extraction JSON typée et streaming ; mock déterministe pour tests. |
| Orchestrateur | États durables, plan DAG, registre d'outils, politique indépendante du LLM. |
| Persistance | PostgreSQL, migrations Alembic, transaction + version optimiste et clé d'idempotence. |
| Domaine | DomainPack stock (ERPNext en test), DomainPack planning laboratoire (API contrôlée réellement persistante). |
| Lab | Docker Compose, Mockoon, fixtures JSON, oracle de lecture ; SimPy en option, Mesa/Coval seulement après les gates P0. |
| Console | Vue opérationnelle minimale de trace/approbation si nécessaire ; pas de frontend riche avant le cycle vocal complet. |
| CI | pytest, tests avec mocks par défaut et intégrations isolées ; appels réels déclenchés explicitement par un testeur. |

Structure de départ proposée (pas encore installée) :

```text
collectivemind-ai/
  README.md                 # anglais, installation, architecture, testeurs
  LICENSE                   # après validation
  AGENTS.md                 # règles Codex si utilisé
  CLAUDE.md                 # règles Claude Code si utilisé
  docs/                     # trois PDF + ce guide + ADR/
  pyproject.toml
  .env.example
  .gitignore
  compose.yaml
  src/collectivemind/
    api/                    # FastAPI, webhooks, WSS, health
    voice/                  # adapter Twilio, session, interruptions
    llm/                    # provider, faux modèle, streaming
    domain/                 # Mission, Claim, PlanStep, Approval...
    orchestration/          # état, événements, plan adaptatif
    tools/                  # contrats, registre, policies, receipts
    workflows/              # DSL, validation, simulation, versionnage
    adapters/               # ERPNext, mocks, calendrier
    storage/                # DB, migrations, repositories
    observability/          # traces et métriques
    packs/stock/           # DomainPack A
    packs/lab_booking/     # DomainPack B
  lab/fixtures/
  lab/scenarios/
  lab/mocks/
  lab/results/              # résultats expurgés ; artefacts bruts ignorés
  tests/unit/
  tests/integration/
  tests/e2e/
```

### Configuration minimale (`.env.example`, sans valeurs secrètes)

```dotenv
APP_ENV=lab
LAB_MODE=dry_run
DATABASE_URL=
PUBLIC_BASE_URL=
TWILIO_ACCOUNT_SID=
TWILIO_AUTH_TOKEN=
TWILIO_PHONE_NUMBER=
LLM_PROVIDER=stub
LLM_MODEL=
LLM_API_KEY=
ERP_BASE_URL=
ERP_API_KEY=
ERP_API_SECRET=
MOCK_BASE_URL=
LAB_SEED=42
MAX_CALL_SECONDS=180
MAX_TOOL_RETRIES=2
```

Ne pas activer les écritures ni le réseau externe par défaut. `LAB_MODE=lab_write` uniquement après validation de l'environnement de test et allowlist des hôtes. `dry_run` ne déclenche jamais une mutation. Le test de voix réelle est indépendant d'un mock d'appel.

## 6. Contrats de départ à implémenter et tester

### API et états

- `GET /health` : status de la gateway et dépendances essentielles, sans fuite de secrets.
- `POST /voice` (webhook) : réponse TwiML ou autre protocole correspondant à la technologie Twilio réellement choisie.
- `WS /voice/ws` : établir session autorisée, traiter messages vocaux, streamer réponse, interruption et déconnexion conformément au protocole choisi.
- `POST /voice/status` : événements signés, persistés et dédupliqués ; rattachement du CallSid.
- `POST /missions`, `GET /missions/{id}`, `POST /approvals/{id}/decision` : authentification/rôle et politique par mission.
- `POST /workflows/{id}/simulate`, `/publish`, `/run`, `GET /metrics` : contrôle de version et audit. N'exposer publiquement que ce qui est nécessaire, accès de test autorisé.

Mission : `NEW → CLARIFY → PLANNING → COLLECTING → PLANNING → WAIT_APPROVAL → EXECUTING → VERIFYING → COMPLETED`. Branches `BLOCKED`, `PARTIAL`, `FAILED`. L'orchestrateur valide chaque transition ; état critique persisté avant réponse. En cas d'interruption, annuler la sortie vocale en cours, pas les transactions déjà commencées.

Exemple de mission canonique (schéma interne proposé, données fictives) :

```json
{
  "domain": "stock",
  "goal": "Obtenir 200 sacs de SKU-CIM-01 pour LAB-A",
  "parameters": {"sku": "SKU-CIM-01", "quantity": 200, "unit": "sac", "site": "LAB-A"},
  "constraints": {"deadline_hours": 24, "test_environment_only": true},
  "success_predicate": {"verified_total_quantity": 200, "unauthorized_effects": 0},
  "status": "CLARIFY"
}
```

### Contrat commun des outils

Chaque outil : `tool_key`, version, `input_schema`, `output_schema`, risque, rôle(s) autorisés, `dry_run`, `execute`, `verify`. Entrées contrôlées par Pydantic. Appel : `mission_id`, `step_id`, `idempotency_key`, paramètres validés, preuve d'approbation si nécessaire. Reçu : `status`, `external_ref`, `verified_at`, `evidence_refs`, `error_code`. Ne jamais permettre au LLM d'accéder à une URL ou une commande shell arbitraire.

Catalogue initial : `stock.read`, `participant.request_input`, `stock.reserve`, `purchase.create_test_order`, `action.verify`. Les mutations exactes ERPNext, les DocTypes et leur statut doivent être vérifiés au spike de connecteur ; utiliser une demande ou commande en brouillon test si le processus complet est trop lourd, en annonçant exactement son statut. Aucun achat réel ni commande envoyée à un fournisseur réel.

### Workflow DSL minimal proposé

```json
{
  "schema_version": 1,
  "workflow_type": "replenishment",
  "variables": {"sku": "string", "quantity": "positive_integer", "site": "string"},
  "steps": [
    {"id": "read", "tool_key": "stock.read", "deps": [], "requires_approval": false},
    {"id": "reserve", "tool_key": "stock.reserve", "deps": ["read"], "requires_approval": true},
    {"id": "order", "tool_key": "purchase.create_test_order", "deps": ["read", "reserve"], "requires_approval": true},
    {"id": "verify", "tool_key": "action.verify", "deps": ["reserve", "order"], "requires_approval": false}
  ]
}
```

Cet exemple explique la forme, il n'est pas exécutable ni complet. Avant exécution, ajouter `input_map`, préconditions et postconditions, règle de répartition de quantité, politique d'erreur, timeouts, hash canonique et validations référentielles. Règle : qualifier `0 ≤ quantité réservée ≤ besoin`, commander uniquement déficit calculé, ignorer étapes à quantité nulle, vérifier total, ne jamais recopier les chiffres A1 dans A2. Tout changement invalidant une approbation doit déclencher nouvelle revue. Aucune exécution dynamique de code produit par le LLM.

## 7. Scénario vertical à construire en premier

**A1 :** un opérateur appelle depuis un vrai téléphone et demande 200 sacs. L'agent reformule, interroge le stock (LAB-A=0, LAB-B=120) et recueille la disponibilité/délai du fournisseur test (80) ainsi qu'une contribution autorisée du responsable stock. Il détecte une éventuelle contradiction, demande confirmation, crée une réservation et une commande test pour le déficit, puis relit leur état et annonce le résultat de manière exacte. Au minimum une action métier persistante doit être vérifiée par lecture ; idéalement les deux. Trace : `CallSid`, mission, contributions, décisions, reçus.

**Génération :** le système extrait le workflow paramétré issu de la trace A1, valide, teste refus et stock modifié, effectue un dry-run sans mutation, puis demande une approbation explicite liée à la version et publie le workflow.

**A2 :** deuxième appel, SKU et quantité inédits (160, stock B=100, fournisseur=60), même moteur et workflow. Les valeurs sont recalculées depuis les systèmes de test. Vérifier les effets et comparer temps total et nombre d'échanges. Ne pas prétendre avoir gagné 50 % tant que les mesures ne le démontrent pas.

**B :** appel de réservation d'instrument et technicien ; même orchestrateur et Action Engine, DomainPack différent ; réservation persistante et contrôlée contre chevauchement. Seulement après le cycle A1→workflow→A2 fonctionnel.

## 8. Priorité réelle des tests

| Gate | Test d'acceptation bloquant |
|---|---|
| G0 — 30 déc. | Choix Twilio et LLM documentés ; accès/numéro vérifiés ou blocage clairement recensé ; squelette repo, environnement lab et fixtures ; spike vocal dès que credentials autorisés. |
| G1 — 4 janv. | Vrai appel entrant, accueil, échange, interruption/changement d'avis, fin propre ; CallSid et preuves. |
| G2 — 9 janv. | Mission canonique, sources et contribution humaine consentante, conflit/lacune traités, plan adapté. |
| G3 — 14 janv. | A1 réel, approbation, écriture métier autorisée et vérification, zéro doublon en timeout. |
| G4 — 19 janv. | Trace A1→workflow validé→dry-run→approbation→nouvel appel A2 avec paramètres inédits, reçus et métriques. |
| G5 — 22 janv. | Domaine B, tests sécurité, reprise, 20 scénarios contrôlés et 20 interruptions si possible ; documenter limites/résultats. |
| G6 — 25 janv. | Déploiement accessible, numéro/lien, vidéo < 3 min, dépôt public licence après accord, description et recette EN. |

Cibles proposées : réussite ≥90 % sur ≥20 scénarios ; interruption correcte ≥95 % sur 20 essais ; latence médiane fin parole→premier audio ≤1,5 s et P95 ≤3,5 s hors longue attente d'outil ; gain de temps apparié A1/A2 ≥50 % ; 0 effet interdit, 0 doublon, 0 mutation en dry-run. Mesurer sur vrai audio et système testé ; séparer temps simulé et temps réel. Reporter échantillon, dispersion, coût et échecs.

## 9. Discipline du développeur IA (commune à Claude Code et Codex)

1. Lire les références, inspecter le dépôt existant et présenter un inventaire : ce qui existe, ce qui manque, ce qui est proposé. Ne pas supposer que le code ou les comptes sont configurés.
2. Créer un backlog P0/P1/P2 par sprint et les ADR de décisions techniques. En cas de conflit, prioriser voix réelle, action vérifiée, réemploi. Ne pas lancer le développement d'une console complète ou de quatre domaines.
3. Implémenter par tranches verticales, avec tests et preuves. Au premier sprint, un vrai appel simple prime sur une architecture sophistiquée. Utiliser des stubs pour les tests, le fournisseur réel seulement après configuration autorisée.
4. Chaque tâche livrée : code, tests exécutés et statut exact, documentation minimale, gestion d'erreur, trace exploitable, commit si Git autorisé. Aucun résultat fictif présenté comme réel.
5. Ne pas committer secrets, données de participants, logs sensibles. Ne pas appeler des tiers ni engager de dépenses sans accord. Ne pas modifier un autre dépôt ou un service de production.
6. Après chaque gate : rapport de recette, risques, TODO et proposition de prochaine tâche. Ne pas poursuivre les éléments P2 si une obligation P0 est en échec.

## 10. Première mission à donner à Claude Code ou Codex

> Tu es mon partenaire de développement pour CollectiveMind AI. Lis les trois PDF V2 et ce dossier de passation placés dans `docs/`. Notre produit est un agent vocal IA Twilio en temps réel, orienté action, qui résout une première mission avec l'intelligence collective puis génère et réutilise un workflow validé lors d'une seconde mission. Respecte la piste 1, le délai et les gates du hackathon. Commence exclusivement par le Sprint 0 : inspecter le répertoire, signaler ce qui existe réellement, établir backlog et ADR, proposer l'arborescence et préparer les fondations reproductibles (config d'exemple sans secrets, health check, tests de base, fixtures de stock, règles de sécurité). Prépare un spike de véritable appel Twilio ; demande mes choix ou accès indispensables avant toute dépense, appel sortant ou déploiement. À la fin du Sprint 0, fournir le rapport de tests/état et les blocages, puis proposer le Sprint 1. Ne pas inventer de résultats ni développer la console ou les extensions avant la voix réelle. Ne pas activer le mode d'écriture métier hors bac à sable.

## 11. Informations que le porteur peut préparer immédiatement

- URL ou dossier du dépôt (ou décision de le créer), compte GitHub et autorisation de publier plus tard.
- Compte Twilio actif et accès à un numéro Voice, destination de test consentante, restrictions géographiques et crédits vérifiés.
- Fournisseur LLM et clé API enregistrée localement, modèle de départ choisi ; budget maximum global et par appel.
- Hébergeur envisagé compatible WSS, accès local Docker et Python, disponibilité réelle des participants.
- Confirmation du domaine A (BTP/stock), domaine B (réservation scientifique), langue et licence proposée.

**Point de contrôle avant le développement complet :** la documentation permet de commencer les fondations sans secrets. Les accès réels et choix ci-dessus conditionnent le spike téléphonique et les écritures ERPNext ; aucun agent de développement ne peut les considérer comme acquis.
