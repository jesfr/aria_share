"""
Envoie un message dans le chat in-game Star Citizen.
Séquence : Enter (ouvre le chat) → tape le message → Enter (envoie).
"""
import time
import pyautogui

pyautogui.FAILSAFE = False  # pas de failsafe coin écran


def send_chat_message(message: str, delay: float = 0.3):
    """
    Envoie un message dans le chat SC.
    delay : pause entre les étapes pour laisser SC réagir.
    """
    # Ouvre le chat
    pyautogui.press("enter")
    time.sleep(delay)

    # Tape le message caractère par caractère pour éviter les problèmes d'encodage
    pyautogui.typewrite(message, interval=0.03)
    time.sleep(0.1)

    # Envoie
    pyautogui.press("enter")


def extract_chat_command(text: str) -> str | None:
    """
    Détecte si le message utilisateur est une commande d'envoi de chat.
    Retourne le texte à envoyer, ou None si ce n'est pas une commande chat.
    """
    triggers = [
        "envoie en chat", "envoie au chat", "écris en chat", "tape en chat",
        "envoie le message", "dis en chat", "envoie dans le chat",
        "send chat", "chat message",
    ]
    lower = text.lower()
    for t in triggers:
        if t in lower:
            idx = lower.index(t) + len(t)
            msg = text[idx:].strip().lstrip(":").strip()
            if msg:
                return msg
    return None
