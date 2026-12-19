"""Point d'entrée P0 : capture RawInput + normalisation + logger console (§13).

Critère de sortie P0 (spec §13) : appuyer sur un bouton pendant qu'un jeu tourne en
borderless doit afficher `<device_key>:<code> <press|release>` en moins de 25 ms,
sans perte de focus.
"""

from __future__ import annotations

import argparse
import asyncio
import time

from clavis.core.capture import build_backend
from clavis.core.normalize import normalize
from clavis.core.state import Debouncer


async def run(backend_name: str, replay_file: str | None, replay_speed: float) -> None:
    backend = build_backend(backend_name, replay_file=replay_file, speed=replay_speed)
    debouncer = Debouncer()

    print(f"[clavis] backend={backend_name} — en écoute (Ctrl+C pour arrêter)")
    try:
        async for hid_event in backend.events():
            recv_ts = time.time()
            control_event = normalize(hid_event)
            if not debouncer.should_emit(control_event, value=hid_event.value):
                continue
            latency_ms = (recv_ts - hid_event.ts) * 1000
            state = "press" if control_event.pressed else "release"
            if control_event.kind == "axis":
                print(
                    f"{control_event.device_key}:{control_event.code} value={hid_event.value} "
                    f"({latency_ms:.1f} ms)"
                )
            else:
                print(f"{control_event.device_key}:{control_event.code} {state} ({latency_ms:.1f} ms)")
    except KeyboardInterrupt:
        pass
    finally:
        await backend.close()


def main() -> None:
    parser = argparse.ArgumentParser(prog="clavis", description="CLAVIS — socle P0")
    parser.add_argument(
        "--backend", choices=["rawinput", "sdl", "replay"], default="rawinput", help="Backend de capture"
    )
    parser.add_argument("--replay-file", help="Fichier .jsonl à rejouer (backend=replay)")
    parser.add_argument(
        "--replay-speed", type=float, default=1.0, help="Facteur de vitesse du rejeu (0 = instantané)"
    )
    args = parser.parse_args()

    try:
        asyncio.run(run(args.backend, args.replay_file, args.replay_speed))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
