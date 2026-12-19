import sys
from dotenv import load_dotenv
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication
from core import api_keys, config, game_folder
from ui.overlay import OverlayWindow

load_dotenv()

def main():
    # DirectWrite (moteur de police par defaut depuis Qt 6.8) plante en
    # STATUS_STACK_BUFFER_OVERRUN (0xc0000409) dans Qt6Core.dll sur cette
    # machine (WER confirme, 2026-09-06) -- probablement du a la grande
    # collection de polices custom installees (Orbitron, ROGFonts, etc.).
    # FreeType est le moteur de repli documente par Qt pour ce cas.
    app = QApplication(sys.argv + ["-platform", "windows:fontengine=freetype"])
    first_run = not config.CONFIG_FILE.exists()
    cfg = config.load()
    if game_folder.fill_game_paths(cfg, config.load_defaults()):
        config.save(cfg)
    window = OverlayWindow()
    window.show()
    if first_run:
        config.save(config.load())
        QTimer.singleShot(0, window.welcome)
    elif api_keys.missing():
        QTimer.singleShot(0, window.ask_for_keys)
    sys.exit(app.exec())

if __name__ == "__main__":
    main()
