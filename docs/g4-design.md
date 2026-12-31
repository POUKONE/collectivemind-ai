# G4 — Conception du réemploi (validée le 31 décembre 2026, option A)

Lots 1 à 4 écrits, en simulation. G4 n'est pas passé : aucun appel réel, aucun gain mesuré au téléphone. Sources : passation §6-7, dossier V2 §12-13, laboratoire §9.

## 1. Le problème à résoudre d'abord
Aujourd'hui, `StockPack.plan()` sait déjà réserver puis commander. Une deuxième mission réussirait donc **sans rien avoir appris**.
Deux conséquences :
- le workflow doit venir de la trace, et A2 doit s'exécuter à partir de lui, pas de `plan()` ;
- le gain doit venir de quelque chose que la première mission a réellement établi.

## 2. Ce que la première mission apprend

| Observé dans la trace | Devient dans le workflow |
|---|---|
| 200 sacs, SKU-CIM-01, Lab A, 24 h | variables, jamais des valeurs |
| Sources lues et utiles | étapes de lecture |
| Étapes vérifiées et leur ordre | étapes, dépendances |
| 120 réservés, 80 commandés | règle de calcul : `min(reste, disponible)` |
| Chiffre du système confirmé par une personne | source jugée fiable |
| Chiffre du système démenti par une personne | vérification humaine obligatoire à chaque fois |
| Qui a approuvé, et pour quelle quantité | approbateur et limites |

Le workflow ne couvre que ce qui a été vécu. Une mission sans fournisseur donne un workflow sans commande. **Test clé : deux
expériences différentes doivent donner deux workflows différents.**

Une seule trace est ambiguë : 80 est à la fois le manque et tout le stock du fournisseur. Le code ne connaît
qu'une règle, la plus prudente : le plus petit des deux. Si elle ne redonne pas exactement les chiffres vus, rien n'est appris.

## 3. Cycle
1. **Extraire** — seulement après une mission `COMPLETED`, reçus relus. Jamais après `PARTIAL` ou `FAILED`.
2. **Valider** (L08) — schéma, cycles, références, types, outils connus, rôles, limites, approbation sur chaque écriture. Un chiffre
   d'A1 recopié dans une étape est refusé.
3. **Simuler** (L09) — rejouer A1 et retrouver exactement la trace, puis A2, surplus, pénurie, stock modifié, quantité nulle, fournisseur
   en retard, erreur du fournisseur, refus. Registre en mémoire, zéro document écrit dans la base. Contrôle croisé avec `plan()`.
4. **Publier** — l'agent résume le workflow et ses limites ; le responsable stock dit oui ou non. L'accord porte sur l'empreinte exacte.
   Version immuable ensuite.
5. **Réutiliser** (L10) — le code, pas le modèle, choisit la version active compatible. Valeurs relues, plan recalculé, même
   exécution vérifiée qu'en G3.
6. **Se replier** — condition non remplie : retour au parcours normal, avec le motif annoncé et enregistré.

## 4. Forme du workflow (extrait)
```json
{
  "schema_version": 1,
  "workflow_type": "replenishment",
  "variables": {"sku": "text", "quantity": "positive_integer", "unit": "text", "site": "text", "deadline_hours": "positive_integer"},
  "conditions": [
    {"left": "$fact.stock.LAB-A", "op": "le", "right": 0},
    {"left": "$site", "op": "eq", "right": "LAB-A"}
  ],
  "steps": [
    {"id": "read", "tool_key": "stock.read", "deps": [],
     "facts": ["$fact.stock.LAB-A", "$fact.stock.LAB-B", "$fact.supplier.LAB-F01", "$fact.lead_time.LAB-F01"]},
    {"id": "reserve_LAB-B", "tool_key": "stock.reserve", "deps": ["read"], "requires_approval": true,
     "input_map": {"site": "LAB-B", "sku": "$sku", "quantity": {"min": ["$remaining", "$fact.stock.LAB-B"]}}},
    {"id": "order", "tool_key": "purchase.create_test_order", "deps": ["read", "reserve_LAB-B"], "requires_approval": true,
     "when": [{"left": "$fact.lead_time.LAB-F01", "op": "le", "right": "$deadline_hours"}],
     "input_map": {"supplier": "LAB-F01", "sku": "$sku", "quantity": {"min": ["$remaining", "$fact.supplier.LAB-F01"]}}},
    {"id": "verify", "tool_key": "action.verify", "deps": ["reserve_LAB-B", "order"]}
  ],
  "human_checks": [],
  "approver": "stock manager",
  "limits": {"max_quantity": 200, "valid_days": 30, "max_runs_per_day": 5},
  "postcondition": "verified_total == $quantity"
}
```
Pas de boucle, de code, d'URL ni d'expression libre. Une étape à quantité nulle est ignorée.

Précisé en écrivant le lot 1 :
- `conditions` : hors de ce qui a été vécu, le workflow ne s'applique pas. Ici, il ne vaut que pour une livraison à Lab A quand Lab A
  n'a plus rien. Sinon : retour au parcours normal.
- Le seul nombre permis hors des limites est zéro.
- Toutes les sources connues sont lues, et un stock ne peut pas être ignoré en silence.

## 5. Décision principale : qui donne l'accord pour la deuxième mission ?

| | A — délégation limitée (recommandée) | B — responsable à chaque mission |
|---|---|---|
| Accord | le responsable l'autorise en publiant ; le demandeur dit oui au plan exact | le responsable dit oui à chaque plan |
| Appels pour A2, estimation | 1 au lieu de 3 | 3, comme A1 |
| Prises de parole, estimation | environ 4 au lieu de 8 | environ 7 au lieu de 8 |
| Risque | un appelant quelconque peut engager du stock, dans les limites | plus faible |
| À changer | ADR-13 et ADR-16 | rien |

Avec B, le workflow n'évite presque rien : la cible de 50 % serait peu crédible.

**Garde-fous de A.** Quantité au plus égale à celle vérifiée en A1, durée et nombre d'exécutions par jour limités, stocks relus juste avant
l'accord, plan entièrement couvert. Retour au responsable si une vérification humaine a été apprise, s'il manque du stock ou si une
limite est dépassée. Suspension automatique après un échec, un doute ou une contradiction. Le responsable peut révoquer.

## 6. Autres choix proposés
- **Extraction par le code, pas par le LLM.** Le dossier V2 prévoit une DSL générée par le LLM. Le code est gratuit, reproductible et ne
  peut rien inventer. Un candidat du LLM pourrait s'ajouter plus tard, soumis aux mêmes contrôles. **C'est un écart au dossier.**
- **Publication à la voix**, juste après le résultat d'A1, dans le même appel. Désactivation et retour arrière en ligne de commande.
- **Consentement.** Aucune parole, preuve libre, nom ni quantité d'A1 dans le workflow, hormis le plafond. La question de publication dit
  que l'expérience sera réutilisée.
- **Deux articles dans un même stock fictif.** A2 porte sur SKU-CIM-02, absent du catalogue et du fichier d'A1 : à ajouter.

## 7. Scénario de démonstration
Avec les chiffres actuels, une contradiction résolue à 80 sacs finit en `PARTIAL` : aucun workflow n'en sortirait. Proposition :
le responsable dit 80, recompte, puis confirme 120. On montre la contradiction, A1 aboutit (120 + 80) et le système est jugé fiable.
A2 : 160 sacs de SKU-CIM-02, en un appel, donnent 100 + 60.

## 8. Mesure honnête
Comparer A1 à A2 ne suffit pas : A1 contient une contradiction, A2 non. On joue donc **A2 deux fois, sans puis avec le workflow**,
stock remis à zéro, en alternant l'ordre.
- Mesurés : appels, prises de parole, outils, erreurs, documents écrits. Durée sur vrais appels seulement ; attente entre appels à part.
- Publier n, médiane, dispersion et échecs. En simulation, on compte des échanges, jamais du temps gagné.
- À ajouter : un compteur de prises de parole par appel, sans leur contenu.

## 9. Découpage, un arrêt possible après chaque lot
| Lot | Contenu | Preuve |
|---|---|---|
| 1 (**fait**) | Forme, validation, calcul du plan | L08, égalité avec `plan()` sur des cas variés |
| 2 (**fait**) | Extraction et simulation | A1 rejoué à l'identique, deux expériences → deux workflows, L09 sans écriture |
| 3 (**fait**) | Tables, publication à la voix, versions, révocation | refus, empreinte modifiée, mauvais rôle : rien de publié |
| 4 (**fait**) | Réemploi, repli, délégation, mesures | L10, surplus, pénurie, limites, coupure, zéro doublon |

Précisé en écrivant le lot 2 :
- La simulation rejoue des missions entières avec le vrai code d'approbation et d'exécution, sur une base et un registre en mémoire. La
  vraie base ne lui est même pas transmise. Douze essais pour A1, environ 0,6 s sur le PC.
- Les variantes sont calculées à partir de la mission vécue, donc chaque workflow est essayé sur ce qu'il prétend savoir.
- Si le stock du site de destination suffisait, le workflow ne vaut que quand il suffit encore.

Précisé en écrivant le lot 3 :
- Trois réponses distinctes du responsable dans le même appel : approuver le plan, accepter la réutilisation, publier. L'agent ne peut pas
  en enchaîner deux sans que la personne ait repris la parole.
- La phrase d'engagement est écrite par le code. Elle dit que les demandeurs pourront approuver **sans le responsable**, pour tout
  article, avec les limites.
- Une seule version active. Une nouvelle remplace l'ancienne ; une version remplacée peut revenir, une version révoquée jamais.
- La définition est revérifiée à chaque lecture. Modifiée, expirée ou devenue invalide, elle n'est pas utilisée.
- Révoquer est possible dans tous les modes ; revenir à une version exige le droit d'écriture.
- Si le responsable raccroche avant de répondre, la mission n'est plus proposée : son code n'est plus accepté une fois la mission finie.

Précisé en écrivant le lot 4 :
- Le plan de la deuxième mission vient du workflow, pas de `plan()` : un test échoue si le calcul intégré est appelé.
- La limite par jour compte 24 heures glissantes, toutes versions confondues. Elle est recomptée au moment de l'accord.
- Un plan en attente tombe si le workflow est révoqué, remplacé, suspendu, expiré ou épuisé.
- Un manque annoncé n'est pas un échec : retour au responsable, sans suspension.
- Stock de démonstration `lab/fixtures/demo.json` : les deux articles, avec les chiffres d'A1 et A2. SKU-CIM-02 est du ciment blanc.
- Compteurs : un événement « heard » par prise de parole et un « tool » par outil, sans contenu. On compte jusqu'au résultat.

Comparaison **simulée**, même mission sans puis avec workflow (`python -m collectivemind.workflows.measure`) :

| Deuxième mission | Appels | Prises de parole | Outils | Chemin |
|---|---|---|---|---|
| A2, moins de sacs, ou même article | 2 → 1 | 7 → 3 | 6 → 3 | workflow |
| Pénurie, trop de sacs, délai trop court, autre site | 2 → 2 | 7 → 7 | 6 → 6 | parcours normal |

Taper le code compte pour une prise de parole. Il a allongé le parcours normal de 6 à 7 : l'écart supplémentaire vient de là, pas du
réemploi. Les demandeurs sont supposés reconnus (ADR-18).

Agent parfait et réponses immédiates des deux côtés : c'est un minimum d'échanges, pas un temps gagné ni un résultat d'appel. Le calcul
est déterministe : le répéter n'apporterait rien, donc ni médiane ni dispersion. Les estimations du §5 (3 appels, 8 prises de parole)
comptaient le rappel du demandeur et l'arbitrage d'une contradiction.

Commandes : `python -m collectivemind.workflows.library --list`, `--revoke N`, `--rollback N`.

Tables : `workflow_versions` (définition, empreinte, tests, état, approbation), créée au lot 3, et `workflow_runs` (mission, version, mode,
raison du repli, début), au lot 4.

**Hors G4 :** boucles, deuxième domaine, amélioration automatique (F19), console web, essai payant, déploiement.

**G4 ne sera pas franchie en simulation** : la passation demande un nouvel appel A2 réel.
