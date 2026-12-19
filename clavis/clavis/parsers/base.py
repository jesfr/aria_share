"""Interface commune des parsers de bindings (§5).

Méthode imposée par la spec : ne pas écrire de parser depuis des suppositions.
1. L'utilisateur dépose ses vrais fichiers dans `samples/<game>/`.
2. Un test charge l'échantillon et vérifie le nombre de bindings + 3 bindings
   connus vérifiés à la main.
3. Le parser est alors écrit pour faire passer ce test.

Chaque parser doit dégrader proprement : un binding non compris produit un warning
structuré dans `Profile.warnings`, jamais une exception.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from clavis.core.models import Profile


@dataclass
class ProfileRef:
    game_id: str
    path: Path
    name: str


class BindingParser(Protocol):
    game_id: str

    def detect_profiles(self) -> list[ProfileRef]:
        """Découverte automatique des fichiers de profil du jeu."""
        ...

    def parse(self, ref: ProfileRef) -> Profile:
        """Charge un profil et le convertit vers le modèle canonique (§6)."""
        ...

    def watch(self, ref: ProfileRef) -> AsyncIterator[None]:
        """Émet un signal à chaque modification du fichier (rechargement à chaud)."""
        ...
