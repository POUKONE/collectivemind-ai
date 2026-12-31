# Décisions techniques (ADR) — mises à jour le 30 décembre 2026

États : **RETENU** (appliqué, réversible), **PROPOSÉ** (attend le porteur), **BLOQUÉ** (attend un accès).

## ADR-01 — Twilio Conversation Relay — PROPOSÉ, à figer au G0
Conversation Relay + Programmable Voice, comme prévu en V2. Protocole documenté : texte streamé, message `interrupt`.
Agent Connect est recommandé par le concours, mais sa doc impose en plus Conversation Orchestrator, un Memory Store et
une clé API, et les deux pages lues ne décrivent pas la gestion des interruptions. Le tester coûterait du temps sur le chemin critique.
Conséquence : pas de spike Agent Connect sauf demande du porteur.

## ADR-02 — Compte Twilio payant obligatoire — BLOQUÉ (porteur)
La doc Twilio liste `<ConversationRelay>` parmi les verbes **interdits en compte d'essai** ; l'essai n'offre pas non plus de
numéro dédié et n'accepte que 5 numéros vérifiés. Sans passage en compte payant, G0 (spike) et G1 sont impossibles.
Il faut aussi accepter l'addendum « Predictive and Generative AI/ML Features » dans la console.

## ADR-03 — Numéro américain — PROPOSÉ
Un numéro US local : 1,15 $/mois. Un numéro français local exige pour un particulier pièce d'identité et justificatif
d'adresse en France (délai non publié), et son usage exclut les appels sortants automatisés.
À vérifier : coût, pour le porteur, d'un appel vers les États-Unis depuis la France.

## ADR-04 — Contribution humaine par appel entrant — RÉALISÉ en simulation, à valider par le porteur
Le responsable stock appelle le même numéro et rejoint la mission par un code. F06 (appel sortant) reste au backlog S2, mais
n'est plus sur le chemin critique : coût vers mobile français, consentement et abus à maîtriser.

## ADR-05 — Orchestrateur : machine d'état Python — RETENU
États et transitions de la passation §6, persistés en base. LangGraph n'apporte rien de nécessaire au premier flux et ajoute
un second mécanisme de persistance à concilier avec l'idempotence.

## ADR-06 — Base de données : PostgreSQL — RETENU
Docker et PostgreSQL sont absents du poste. C: est presque plein (4,8 Go libres), D: a 60 Go libres. Proposition : PostgreSQL géré chez
l'hébergeur retenu (ADR-09). `compose.yaml` n'est pas livré, car il n'aurait pas pu être testé ici.

## ADR-07 — Système métier de test — PROPOSÉ, à décider avant le 10 janvier
Les documents prévoient ERPNext. En local, il faut Docker. Options :
(a) installer Docker avec ses données sur D: (60 Go libres), après avoir libéré de l'espace sur C: ; (b) instance ERPNext hébergée (coût à chiffrer) ;
(c) petit service de stock persistant écrit par nous, à présenter honnêtement comme système de test.
Proposition : (b), avec repli (c) si l'instance n'est pas prête le 9 janvier.

Le 31 décembre, (c) existe et suffit aux tests : `lab-ledger` (ADR-16). ERPNext reste à décider.

## ADR-08 — LLM : Claude Haiku 5.5, à confirmer par la mesure — RETENU (accord du porteur, 30 déc.)
Prix officiels par million de tokens, lus le 30/12/2026. Coût par appel de 3 min : hypothèse de 24 requêtes, 72 000 tokens
d'entrée et 3 600 de sortie, sans cache ni tokens de raisonnement.

| Modèle | Entrée / sortie | Par appel | À savoir |
|---|---|---|---|
| Claude Haiku 5.5 (`claude-haiku-5-5`) | 0,10 / 0,50 $ | ~0,01 $ | Annoncé pour les tâches sensibles à la latence ; raisonnement réglable |
| GPT-6 Luna (`gpt-6-luna`) | 0,10 / 0,50 $ | ~0,01 $ | Raisonnement désactivable ; outils, JSON et streaming ; pas d'offre gratuite |
| Gemini 3.5 Flash-Lite | 0,30 / 2,50 $ | ~0,03 $ | Offre gratuite, mais données utilisées pour améliorer les produits |
| Gemini 3.8 Flash | 1,50 / 7,50 $ dès le 1er janvier | ~0,14 $ | Même réserve sur l'offre gratuite |
| GPT-OSS 120B chez Groq | 0,33 / 0,71 $ | ~0,03 $ | Environ 500 tokens/s annoncés |

Haiku 5.5 et GPT-6 Luna sont à égalité de prix, et aucune source lue ne compare leur latence. Le choix de départ est donc réversible.

Mis à jour le 31 décembre 2026 : réflexion désactivée. À l'essai, réponse deux fois plus rapide, sans perte de qualité constatée
(`docs/llm-trial.md`).
Mesure en S1 : délai du premier token, JSON valide et choix d'outil sur les mêmes phrases. Si la cible n'est pas tenue, essayer
GPT-6 Luna ou Groq avant G1. Un modèle plus fort du même fournisseur pourra servir à l'extraction du workflow (S4), hors temps réel.

## ADR-09 — Hébergement : Render — RETENU (accord du porteur, 30 déc.)
Prix officiels lus le 30/12/2026 ; application 512 Mo toujours active + petite base PostgreSQL.

| Hébergeur | Coût mensuel | WebSocket | À savoir |
|---|---|---|---|
| Render | 13 $ (7 + 6), prix fixe | Aucune durée maximale | Un déploiement coupe les appels en cours |
| Railway | ~8-10 $ estimés, à l'usage (minimum 5 $) | Aucune durée maximale | Le plafond dur (10 $ min.) met le service hors ligne |
| Fly.io | ~8 $ (3,69 + 4) | Non vérifié | Pas de plafond trouvé ; base en pause sans connexion |
| Google Cloud Run | Non chiffré | 60 min maximum, 5 par défaut | Plus de configuration, base à part |

Exclus : Render gratuit (veille après 15 min, réveil d'environ une minute, donc appel raté) et sa base gratuite, qui expire
après 30 jours, avant la fin du jugement. Ne pas déployer pendant la période de jugement.

## Budget indicatif jusqu'au 17 février
Render 26 $ (2 mois) + numéro US 2,30 $ + 300 min d'appel 23,55 $ + LLM ~1 $ pour 100 appels = **environ 53 $**, hors crédits,
ERPNext, taxes et opérateur de l'appelant.

## ADR-10 — Sécurité par défaut — RETENU
`dry_run` par défaut, écriture limitée à une allowlist d'hôtes, signature Twilio obligatoire sur le webhook et la WebSocket,
durée d'appel plafonnée, transcriptions jamais journalisées. La signature WebSocket est calculée sur l'URL `wss://` exacte du TwiML ;
ce schéma vient d'un témoignage de développeur et non de la doc Twilio : **à confirmer au premier appel réel**.

## ADR-11 — Licence MIT et dépôt public — RETENU (accord du porteur, 30 déc.)
MIT pour le code original. Dépôt public dès le 30 décembre, documents de conception compris. Auteur des commits : adresse
anonyme de GitHub.

## ADR-12 — Données d'appel — RETENU
- Aucun numéro de téléphone n'est stocké. Le journal `events` ne contient ni parole ni numéro.
- Les paroles sont gardées en base **uniquement pendant l'appel**, pour reprendre après une coupure, puis effacées à la
  réception du statut final (ou après 24 h s'il n'arrive pas). La trace de mission, avec consentement, sera décidée au S2.
- Budget : 50 appels et 60 minutes par jour (UTC) par défaut. Un appel en cours compte pour sa durée maximale.
- Un appel refusé entend un message, ce qui coûte encore environ une minute entrante. Prévoir aussi une alerte côté Twilio.

## ADR-13 — Contradictions et plan — RETENU
- Chaque affirmation garde sa source : un système ou un rôle, jamais un nom. Seule la dernière affirmation d'une source compte.
- Deux sources en désaccord bloquent le plan. Le code ne choisit pas et ne fait pas de moyenne : une source se corrige, ou une
  personne retient **une des valeurs citées** en donnant une preuve. Une nouvelle valeur rouvre l'arbitrage.
- Pas de plan sans contribution humaine consentie, même si les systèmes suffisent : c'est l'exigence du produit.
- Les quantités sont recalculées par le code à partir des faits ; les étapes vides sont omises. Un fournisseur qui livre après
  l'échéance est écarté.
- Ajouts à la machine d'état de la passation : retour à `CLARIFY` si la demande change avant l'exécution, sortie de `BLOCKED`
  quand une information arrive.
- Limite : la preuve est un texte libre.

## ADR-14 — Le modèle demande, le code décide — RETENU
- À chaque réplique, le modèle reçoit l'état réel de la mission et seulement les outils du rôle de l'appelant. Le code revérifie
  le rôle, le format et la règle métier avant d'agir ; un refus est renvoyé au modèle, qui l'explique.
- **Le modèle ne peut pas dire oui à la place de l'appelant.** Confirmer la demande, donner son consentement ou trancher une
  contradiction exige que l'appelant ait repris la parole depuis le dernier changement.
- Une modification commencée se termine toujours avant la suivante, même si l'appelant interrompt.
- Codes à six chiffres, un par rôle, trois essais par appel. Ils sont en clair en base et absents des journaux.
- Quatre allers-retours d'outils au maximum, puis le modèle doit parler.
- Pas de mode `strict` pour les outils : la compilation du schéma peut ralentir la première réponse. Le code valide lui-même.
- Limites : qui connaît un code obtient le rôle, donc le demandeur pourrait se faire passer pour le responsable. Le code ne
  vérifie ni que la reformulation a été entendue en entier, ni ce que le modèle dit ensuite. Un appel = une mission.

## ADR-15 — Architecture hybride, OpenClaw facultatif — PRINCIPE VALIDÉ, intégration non validée
Source : note « POC d'architecture hybride » du porteur, 30 décembre. Elle propose le numéro ADR-12, déjà pris ici.
- Le produit reste natif : Conversation Relay, missions, contradictions, actions vérifiées et workflows vivent dans ce dépôt.
- OpenClaw pourrait devenir un **conseiller en lecture seule**, dans un service privé séparé : il propose une étape, il n'exécute
  rien. Données synthétiques seulement, délai borné, repli natif s'il est absent. Aucun tour de parole simple ne l'attend.
- Pas de Lobster pour les mutations du MVP, pas de deuxième pile vocale.
- Le module `desk.py` applique déjà cette frontière au LLM (ADR-14) : un conseiller passerait par les mêmes contrôles.
- Essai au plus tôt au S2, **seulement si G1 est franchi**, avec Node compatible et une version épinglée. Sans gain net mesuré,
  l'idée est abandonnée et le rejet documenté. Aucune dépendance ajoutée à partir du S5.
- Repris de la note sans revérification : version et prérequis d'OpenClaw, comportement de Lobster, 9 tests du POC. Le script
  compagnon n'a pas été fourni ; ces tests ne portent pas sur un OpenClaw réel.

## ADR-16 — Approbation et exécution vérifiée — RETENU, approbateur à confirmer
- **Approbateur : responsable stock**, d'après la passation (« responsable stock/approbateur »). Un seul réglage : `StockPack.approver`.
- Une approbation vaut pour un plan exact, 15 minutes. Le responsable doit avoir consenti et avoir repris la parole après que le
  plan a été présenté. Un refus bloque la mission jusqu'à une nouvelle information.
- Ordre : journaliser, écrire avec une clé unique, relire. Seule la relecture vaut succès.
- Sans réponse claire : chercher par clé avant de renvoyer la même clé, deux fois au plus. Le doute est annoncé comme un doute.
- Le premier échec arrête les étapes suivantes. Pas d'annulation automatique de ce qui est déjà fait : c'est annoncé.
- `lab_write` sans hôte autorisé empêche le démarrage. En `dry_run`, le moteur d'exécution n'est pas chargé.

## ADR-17 — Réemploi par délégation limitée — RETENU (accord du porteur, 31 déc.)
Conception : `docs/g4-design.md`.
- Le workflow vient de la trace d'une mission réussie. Il est extrait par le code et non par le LLM, contrairement au dossier V2 §12.
- En publiant, le responsable stock autorise les missions suivantes dans des limites de quantité, de durée et de fréquence. Le
  demandeur dit oui au plan exact. **Modifie ADR-13 et ADR-16 pour ces seules missions** : pas de contribution humaine, et approbation par le demandeur.
- Retour au responsable si une vérification humaine a été apprise, s'il manque du stock ou si une limite est dépassée.
- Suspension automatique après un échec, un doute, une contradiction, ou un chiffre du système démenti dans n'importe quelle mission.
  Un opérateur peut la lever en ligne de commande ; une révocation est définitive et arrête même une exécution en cours.
- Le gain se mesure en jouant la même mission avec et sans workflow.

## ADR-18 — Identification par numéro et code — RETENU (accord du porteur, 31 déc.)
- **Constat :** le code d'invitation du responsable passe par le demandeur. Un demandeur pouvait donc jouer les deux rôles.
- **Responsable :** téléphone enregistré **et** code secret tapé au clavier, avant toute information, question ou décision. Trois erreurs
  ferment l'appel à ce rôle. Un numéro se falsifie : il n'autorise jamais seul le responsable.
- **Demandeur :** téléphone enregistré pour utiliser seul une procédure. Sinon, parcours normal avec le responsable.
- **Données :** seule une empreinte HMAC des numéros enregistrés est gardée, avec l'accord des personnes. Rien n'est gardé des autres. Le code ne va ni
  au modèle, ni à la base, ni aux journaux. L'empreinte reste une donnée personnelle, à supprimer sur demande (`--remove`).
- Un numéro contesté par les opérateurs (`StirVerstat`) est traité comme inconnu. L'absence d'attestation est acceptée : elle est
  courante hors des États-Unis (à vérifier sur appel réel).
- `CALLER_CHECK=pin` garde le code mais laisse tout demandeur utiliser une procédure : pour le jury, dont les numéros sont inconnus.
- Limites : un seul code pour tous les responsables ; un demandeur peut usurper un numéro enregistré, dans les limites publiées ; un
  code dit à voix haute est masqué s'il est transcrit en chiffres, pas en lettres.

## Écarts entre documents
| Sujet | Écart | Résolution |
|---|---|---|
| Dépôt public | Gantt : public dès S0. Passation : pas sans accord. | Passation ; dépôt local uniquement. |
| Dépendances | Laboratoire : `requirements.txt`. Passation : `pyproject.toml`. | `pyproject.toml` + `constraints.txt`. |
| Résultats | `lab/reports` ou `lab/results` selon les pages. | `lab/results`, ignoré par Git. |
| Fixtures | En A1 et A2, stock + fournisseur = besoin exact : recopier « tout le disponible » suffirait à réussir. | Deux variantes ajoutées : surplus (commande à ignorer) et pénurie (résultat `PARTIAL`). |
