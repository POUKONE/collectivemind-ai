# CollectiveMind AI — règles de développement

Lire `docs/CollectiveMind_AI_Passation_Claude_Code_Codex.md` (référence prioritaire), `docs/decisions.md` et `docs/backlog.md`.

- Priorité : voix réelle > action vérifiée > réemploi du workflow > tout le reste. Pas de P1/P2 si un P0 du gate échoue.
- Avancer sprint par sprint ; s'arrêter à chaque gate pour validation par le porteur.
- Sans accord explicite : aucune dépense, appel sortant, déploiement, publication ou achat de numéro.
- Toute mutation métier passe par `Settings.check_write`. `dry_run` ne mute jamais.
- Le LLM propose, le code déterministe décide. Jamais d'exécution de code, d'URL ou de shell produits par le LLM.
- Ne jamais journaliser transcriptions, numéros ou secrets. Fixtures synthétiques uniquement.
- Ne jamais présenter un test simulé comme un appel réel, ni une cible comme un résultat.
- Code, README et voix en anglais ; documents de pilotage en français.
- Tests : `.venv\Scripts\python -m pytest -q`
