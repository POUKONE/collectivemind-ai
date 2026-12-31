# Décision Twilio du 2 janvier : payer ou attendre le crédit

Sources lues le 31 décembre 2026. Prix hors taxes. **[S]** : source secondaire, le règlement Devpost refuse la lecture automatisée.

## Ce qui change la décision
- **[S]** Les demandes de crédit ne seraient pas traitées du 23 décembre au 4 janvier. Aucune réponse n'est donc à attendre le 2.
- **[S]** Crédit : un code de 25 $ par personne, premier arrivé, premier servi, à demander avant le 22 janvier, 21 h (Paris).
  Il s'applique en passant le compte d'essai au payant.
- Conversation Relay est interdit en compte d'essai (ADR-02) : payer ou recevoir le code est obligatoire pour le premier appel.
- Après passage au payant, Twilio offre 30 min de Conversation Relay, 75 min d'appel et le premier mois du numéro US.

## Les deux options
| | A. Payer le 2 janvier | B. Attendre le crédit |
|---|---|---|
| À verser | 20 $ probablement ; minimum exact affiché par la console | 0 $ si le code suffit au passage au payant (non confirmé) |
| Premier appel (G1) | 4 janvier possible | Au mieux le 5 janvier, date inconnue |
| Risque | Perdre le code de 25 $ s'il est refusé sur un compte déjà payant (à demander) | Retarder G1, donc G2 (9 janvier) et la suite |

**Recommandation : A, avec 20 $ et sans recharge automatique.** La voix réelle est la première priorité du projet, et tout ce
qui reste à prouver en dépend.

## Coût Twilio jusqu'au 17 février
Conversation Relay 0,07 $/min + appel entrant 0,0085 $/min ; numéro 1,15 $/mois, premier mois offert.

| Usage total | Coût, minutes offertes déduites |
|---|---|
| 30 min (premiers essais) | 1,15 $ |
| 150 min | 10,19 $ |
| 300 min (hypothèse du budget) | 21,96 $ |

- 20 $ couvrent environ 275 minutes ; 20 $ et le code de 25 $, environ 590.
- Pire cas avec notre plafond de 60 min par jour : 4,71 $ par jour, soit environ 61 $ si les juges l'atteignaient chaque jour du
  4 au 16 février. À solde nul, Twilio suspend le compte : vérifier le solde avant et pendant le jugement.
- En plus : hébergement Render, 13 $ par mois, et le prix d'un appel vers les États-Unis chez votre opérateur.

## Marche à suivre le jour J (environ 20 minutes, porteur)
1. Chercher un e-mail de Twilio ou de Devpost contenant le code, courrier indésirable compris.
2. Console Twilio → « Upgrade ». Renseigner profil, adresse et paiement. Saisir le code s'il est arrivé.
3. Choisir le plus petit solde proposé. **Décocher la recharge automatique**, activée par défaut selon l'aide Twilio (sous 10 $).
4. Facturation → alerte de solde à 10 $ (Twilio prévient déjà à 5 $ et à 0 $).
5. Communications → Voice → Settings → Privacy & Security : accepter « Predictive and Generative AI/ML Features ».
6. Acheter un numéro **US local** avec la capacité Voice, à 1,15 $/mois. Si la console exige un document, s'arrêter et le signaler.
7. Mettre `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN` et `TWILIO_PHONE_NUMBER` dans `.env`, jamais dans une conversation.
8. Vérifier le prix d'un appel vers les États-Unis auprès de l'opérateur.

Suite commune : `docs/voice-spike.md`, à partir de l'étape 5.

## À vérifier par le porteur
- [ ] Règlement : dates de traitement du crédit et accès des juges → https://twilio.devpost.com/rules
- [ ] Le code reste-t-il utilisable sur un compte déjà payant ? À demander aux organisateurs.
- [ ] Solde inutilisé : à considérer comme perdu, les conditions Twilio déclarent les frais payés non remboursables.
- [ ] Compte d'essai : il expire 30 jours après l'inscription, soit fin janvier.

## Sources
- Tarifs : https://www.twilio.com/en-us/voice/pricing/us
- Essai et minutes offertes : https://www.twilio.com/docs/usage/trials
- Addendum : https://www.twilio.com/docs/voice/conversationrelay/onboarding
- Solde de départ et recharge, lus en extraits de recherche : https://help.twilio.com/articles/55716224815131,
  https://help.twilio.com/articles/360015760053-Manually-Add-Funds-and-Refill-your-Twilio-Project-Balance
- Crédit [S] : https://aicontest.info/contest/twilio-voice-ai-hackathon/, https://opportunitylab.net/twilio-voice-ai-hackathon-2027/
