"""Point d'entrée lancé par StreamDock."""
import argparse
import json
import logging
import os
import sys
import threading
import time
from logging.handlers import RotatingFileHandler

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import websocket  # noqa: E402

import render  # noqa: E402
from deck import Deck  # noqa: E402
from game import Game  # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("-port", type=int, required=True)
    parser.add_argument("-pluginUUID", required=True)
    parser.add_argument("-registerEvent", required=True)
    parser.add_argument("-info", default="")
    args, _ = parser.parse_known_args()

    # Ni valeur de télémétrie ni phrase de passe dans ce journal
    handler = RotatingFileHandler(os.path.join(HERE, "plugin.log"), maxBytes=500_000,
                                  backupCount=1, encoding="utf-8")
    logging.basicConfig(level=logging.INFO, handlers=[handler],
                        format="%(asctime)s %(levelname)s %(name)s %(message)s")

    try:
        with open(os.path.join(HERE, "local.json"), encoding="utf-8") as f:
            local = json.load(f)
    except (OSError, ValueError):
        local = {}

    closed = threading.Event()
    send_lock = threading.Lock()

    def send(message):
        try:
            with send_lock:
                ws.send(json.dumps(message))
        except websocket.WebSocketException:
            closed.set()

    game = Game(local.get("aria_config", ""))
    deck = Deck(send, game, render.Icons(os.path.join(HERE, "icons")), args.pluginUUID)

    def on_open(_ws):
        send({"event": args.registerEvent, "uuid": args.pluginUUID})
        send({"event": "getGlobalSettings", "context": args.pluginUUID})

    def on_message(_ws, raw):
        try:
            deck.handle(json.loads(raw))
        except Exception:
            logging.getLogger("stardeck").exception("Evenement non traite")

    ws = websocket.WebSocketApp(f"ws://127.0.0.1:{args.port}", on_open=on_open, on_message=on_message)

    def serve():
        ws.run_forever()
        closed.set()

    threading.Thread(target=serve, daemon=True).start()
    while not closed.wait(0.25):
        now = time.time()
        game.tick(now)
        deck.refresh(now)
    game.close()


if __name__ == "__main__":
    main()
