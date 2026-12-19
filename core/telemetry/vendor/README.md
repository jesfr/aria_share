# Protocole de télémétrie Star Citizen (CIG)

Ces fichiers viennent du SDK officiel Star Citizen 5.0.4
(https://github.com/cig-oss/starcitizen-sdk). Ils restent couverts par la
« Star Citizen Developer Terms and Licence » (`LICENSE`, `NOTICE` ci-contre),
et non par la licence du reste de ce dépôt.

- `sc/game/telemetry/v1/*.proto` : copies des fichiers du SDK ; seul ajout,
  les deux lignes SPDX en tête.
- `../gen/` : code Python **généré** à partir de ces fichiers, ne pas éditer.

Régénérer (dans un environnement isolé, avec `grpcio-tools==1.80.0`) :

    python -m grpc_tools.protoc -I core/telemetry/vendor \
        --python_out=core/telemetry/gen --grpc_python_out=core/telemetry/gen \
        sc/game/telemetry/v1/types.proto sc/game/telemetry/v1/api.proto

ARIA est un projet non officiel et indépendant. Il n'est ni approuvé ni
soutenu par Roberts Space Industries ou Cloud Imperium Games.

Règle de la licence (section 5) appliquée par ARIA : les données de
télémétrie restent sur le PC du joueur.
