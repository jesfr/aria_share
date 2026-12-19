"""Faux service de télémétrie (protocole officiel) pour les tests et les essais.

    python -m tests.fake_game            # écoute sur 127.0.0.1:2942, phrase « essai »
"""
import time
from concurrent import futures

import grpc

from core import telemetry  # noqa: F401  (ajoute le code généré au chemin)
from sc.game.telemetry.v1 import api_pb2, api_pb2_grpc, types_pb2

PASSPHRASE = "essai"


def frame(sequence=1, *, shields=(1.0, 1.0, 1.0, 1.0), hull=1.0, h2=0.9, qt=0.8,
          decoy=24, noise=4, master=2, misl=1, qd_state=2, game_state=3,
          vehicle=True, locomotion=3, class_name="ANVL_Hornet_F7A"):
    f = api_pb2.TelemetryStreamResponse()
    f.header.sequence = sequence
    f.game.state = game_state
    if vehicle:
        s = f.vehicle.state
        s.name, s.class_name = "F7A Hornet", class_name
        s.shields.level = sum(shields) / len(shields)
        s.shields.faces.extend(shields)
        s.power.shield_generators = True
        s.health = hull
        s.flight.instruments.hydrogen_fuel = h2
        s.flight.instruments.quantum_fuel = qt
        s.master_mode.mode = master
        s.quantum_travel.state = qd_state
        s.annunciators.misl = misl
        for kind, amount in ((1, decoy), (2, noise)):
            f.weapons.countermeasures.add(type=kind, amount=amount)
    f.actor.state.locomotion = locomotion
    f.actor.vitals.health.current, f.actor.vitals.health.max = 100, 100
    return f


class _Service(api_pb2_grpc.GameTelemetryServiceServicer):
    def __init__(self, game):
        self.game = game

    def TelemetryStream(self, request, context):
        metadata = dict(context.invocation_metadata())
        if metadata.get("authorization") != "Bearer " + self.game.passphrase:
            context.abort(grpc.StatusCode.UNAUTHENTICATED, "bad passphrase")
        self.game.streams += 1
        sequence = 0
        while context.is_active() and not self.game.closed:
            if self.game.kwargs is not None:
                sequence += 1
                yield frame(sequence, **self.game.kwargs)
            time.sleep(0.02)

    def ListTriggerableActions(self, request, context):
        return api_pb2.ListTriggerableActionsResponse(actions=[
            api_pb2.TriggerableAction(action_name=name, holdable=hold)
            for name, hold in self.game.triggerable])

    def TriggerGameAction(self, request, context):
        self.game.actions_called.append(request.action_name)
        return api_pb2.TriggerGameActionResponse(status=self.game.trigger_status)


class FakeGame:
    """`kwargs` pilote les trames envoyées ; None = silence (menu principal)."""

    def __init__(self, port=0, passphrase=PASSPHRASE):
        self.passphrase = passphrase
        self.kwargs = {}
        self.closed = False
        self.streams = 0
        self.actions_called = []
        self.trigger_status = 1
        self.triggerable = [("v_toggle_landing_system", False), ("v_eject", False),
                            ("v_invoke_ping", True)]
        self._server = grpc.server(futures.ThreadPoolExecutor(max_workers=4))
        api_pb2_grpc.add_GameTelemetryServiceServicer_to_server(_Service(self), self._server)
        self.port = self._server.add_insecure_port(f"127.0.0.1:{port}")
        self._server.start()

    def close(self):
        self.closed = True
        self._server.stop(0).wait(2)


if __name__ == "__main__":
    game = FakeGame(port=2942)
    print(f"Faux jeu sur 127.0.0.1:{game.port} (phrase de passe : {PASSPHRASE}). Ctrl+C pour arrêter.")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        game.close()
