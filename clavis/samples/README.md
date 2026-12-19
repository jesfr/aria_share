# Corpus de bindings réels

Méthode imposée par la spec (§5.1) : **ne pas écrire de parser depuis des
suppositions**.

1. Déposez vos vrais fichiers de bindings dans le sous-dossier du jeu concerné
   (`star_citizen/`, `elite/`, `dcs/`, `assetto/`, `acc/`, `iracing/`).
2. Créez un `expected.json` à côté, avec le nombre de bindings attendu et 3
   bindings connus vérifiés à la main.
3. Le test de non-régression correspondant (`tests/test_parsers_<game>.py`) charge
   l'échantillon et vérifie ces attentes avant que le parser ne soit écrit.

Ces fichiers contiennent votre configuration personnelle : `.gitignore` exclut les
formats de bindings bruts (`*.xml`, `*.lua`, `*.ini`, `*.json`, `*.cfg`, `*.binds`)
de ce dossier, seuls les `expected.json` sont versionnés.
