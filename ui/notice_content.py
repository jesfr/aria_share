"""
Contenu de la page « Notice » des Parametres (v2 : telemetrie officielle).

Donnees pures (aucun widget) : [(ancre, titre de section, intro, [(titre, texte), ...])].
Chaque texte decrit le comportement REEL du code (core/telemetry/, core/voice.py,
ui/settings_dialog.py) -- a mettre a jour si ce comportement change. Les seuils
par defaut sont lus dans core.telemetry.DEFAULT_THRESHOLDS.

Les exemples de questions (QUESTION_EXAMPLES) sont verifies par les tests contre
le reconnaisseur local.
"""
from core.telemetry import DEFAULT_PORT, DEFAULT_THRESHOLDS as _D

QUESTION_EXAMPLES = (
    ("Vaisseau", ("rapport", "état des boucliers", "état de la coque")),
    ("Carburant", ("combien de carburant il me reste", "niveau du carburant quantique")),
    ("Contre-mesures", ("il me reste combien de leurres", "combien de brouillage il me reste")),
    ("Navigation", ("dans combien on arrive", "quel mode de vol", "où suis-je")),
    ("Pilote et contrat", ("quelle est ma santé", "mon contrat")),
)

SECTIONS = [
    ("general", "Réglages généraux", "Les pages des Paramètres, en bref. Les réglages s'appliquent au clic sur "
     "« Enregistrer » ; les boutons d'action (Configurer…, Tester, Détecter…) et le panneau télémétrie agissent "
     "tout de suite.", [
        ("Contrôles", "Touche pour parler (à maintenir), touche de capture d'écran, bouton joystick pour parler. "
         "Clique sur une touche affichée puis appuie sur la nouvelle ; Échap annule. La touche pressée pendant "
         "la détection ne déclenche rien."),
        ("IA et clés", "Service d'IA qui répond aux questions, ta clé, le modèle, et la façon de comprendre ta "
         "voix (Groq ou ce PC). « Tester » envoie une courte phrase au service choisi."),
        ("Voix", "Moteur de voix d'ARIA : Auto (Edge quand Star Citizen tourne, Kokoro sinon), Kokoro, Edge ou "
         "Piper. « Écouter » teste le moteur choisi, « Enregistrer 3 s » teste le micro et la transcription. "
         "Le pré-filtre local transcrit aussi sur ton PC pour réagir plus vite aux commandes connues."),
        ("Overlay", "Taille du texte des réponses et délai avant qu'une réponse disparaisse (« Jamais » = reste "
         "affichée)."),
        ("Télémétrie / Alertes", "Connexion à la télémétrie officielle du jeu, et seuils des alertes vocales."),
        ("Commandes & profil", "Mots-clés vocaux liés aux actions Star Citizen, profil pilote (vaisseau, base, "
         "notes) envoyé à l'IA, et durée d'autodestruction par vaisseau."),
        ("Jeu", "Dossier des captures d'écran et chemin du Game.log (✓ / ✕ indique s'ils existent), moniteur de "
         "capture de secours (l'écran du jeu est d'abord reconnu par sa résolution)."),
        ("Intégrations", "StarHead (données en ligne, avec Claude seulement) et pont local pour "
         "l'écran Corsair Xeneon Edge (port et jeton à recopier dans le widget iCUE)."),
        ("Coût API", "Estimation de ce que coûtent Claude et Groq, par usage. La facture exacte est sur les "
         "consoles Anthropic et Groq."),
        ("Avancé", "Dossier des données (journal, bases, cache)."),
    ]),
    ("telemetrie", "Télémétrie officielle", "ARIA ne lit plus l'écran du HUD : le jeu lui donne directement les "
     "valeurs exactes par son service de télémétrie, en lecture seule. Aucune action n'est envoyée au jeu par ce "
     "canal.", [
        ("Activer dans le jeu", "Dans Star Citizen : Options > Comms, FOIP, VR & Head Tracking, puis mets "
         "« Game Telemetry » sur Yes."),
        ("Phrase de passe", "Recopie celle affichée dans ces options du jeu vers la page Télémétrie. Elle reste "
         "dans config.json sur ce PC, n'est pas écrite dans le journal et n'est jamais envoyée à l'écran Xeneon "
         "Edge : elle ne se modifie que sur le PC."),
        ("Port", f"{DEFAULT_PORT} par défaut. La connexion se fait uniquement sur ce PC (127.0.0.1)."),
        ("État et « Tester »", "« Connecté au jeu » : les valeurs arrivent. « En attente de données » : menu ou "
         "chargement. « Jeu injoignable » : jeu fermé ou télémétrie non activée. « Phrase de passe refusée » : "
         "recopie-la depuis le jeu puis enregistre. « Tester » essaie le port et la phrase saisis, sans les "
         "enregistrer."),
        ("Panneau télémétrie", "Petite fenêtre au-dessus du jeu qui affiche les valeurs en direct : boucliers, "
         "coque, carburants, contre-mesures, vitesse, destination, santé, oxygène, position, contrat. "
         "Déplaçable à la souris, lecture seule."),
        ("Tes données restent sur ton PC", "La licence du SDK l'exige : les valeurs de télémétrie ne sont pas "
         "envoyées à l'IA, ni à une voix en ligne, ni écrites dans le journal."),
    ]),
    ("alertes", "Alertes vocales", "Réglées dans la page Alertes. Un seuil à 0 coupe l'alerte.", [
        ("Boucliers", f"Alerte sous {_D['shields_warn']} % (faible) puis sous {_D['shields_crit']} % (critique), "
         "face par face quand le vaisseau les donne. Silencieuse en mode NAV et pendant un saut quantique "
         "(les boucliers y sont bas par conception), et quand les générateurs sont coupés."),
        ("Coque", f"Sous {_D['hull_warn']} % puis sous {_D['hull_crit']} %, pour le vaisseau entier."),
        ("Carburants", f"Hydrogène : sous {_D['h2_warn']} % puis {_D['h2_crit']} %. Quantique : sous "
         f"{_D['qt_warn']} % puis {_D['qt_crit']} %."),
        ("Contre-mesures", f"Quand il reste {_D['decoy_warn']} leurres ou moins, {_D['noise_warn']} brouillages "
         "ou moins, puis quand il n'y en a plus."),
        ("Pilote", f"Santé sous {_D['health_warn']} %, oxygène sous {_D['oxygen_warn']} %."),
        ("Missile", "Annoncée quand le voyant missile du vaisseau s'allume."),
        ("Répétition", "Une alerte n'est dite qu'une fois : elle se réarme quand la valeur est remontée. Les "
         "avertissements sont limités à 4 par minute ; les alertes critiques passent devant."),
        ("Voix locale uniquement", "Les alertes et les réponses sur ton vaisseau sont dites par Kokoro (ou Piper "
         "si tu l'as choisi), jamais par Edge qui est en ligne. Sans voix locale installée, elles ne sont pas "
         "prononcées."),
    ]),
    ("questions", "Questions à voix haute", "Les questions sur ton vaisseau et ton personnage sont reconnues et "
     "répondues sur ton PC, sans passer par l'IA. Sans connexion au jeu, ARIA dit que la télémétrie n'est pas "
     "connectée. Un ordre (« mets les boucliers à l'avant ») n'est pas pris pour une question.", [
        (theme, " · ".join(f"« {q} »" for q in examples)) for theme, examples in QUESTION_EXAMPLES
    ]),
    ("limites", "Ce que le jeu ne donne pas", "ARIA ne peut ni afficher ni annoncer ce que la télémétrie ne "
     "contient pas.", [
        ("Armes et cible", "Pas de munitions des armes, pas de coque de la cible."),
        ("Coque par face", "La coque est donnée pour le vaisseau entier, pas avant / arrière / côtés."),
        ("Kills et tchat", "Ni les victoires ni les messages du tchat."),
        ("L'IA ne voit pas ces valeurs", "L'IA ne reçoit jamais la télémétrie. Une question formulée autrement, "
         "non reconnue, part à l'IA, qui ne connaît pas l'état de ton vaisseau. Elle reçoit ta question, ton "
         "profil pilote et des informations du Game.log (lieu, destination…)."),
    ]),
    ("prix", "Prix lus sur captures d'écran", "Seule lecture d'image conservée : les prix des magasins et "
     "terminaux.", [
        ("Capturer", "Appuie sur la touche de capture, ou prends une capture dans le dossier surveillé."),
        ("Analyse", "Chaque image de ce dossier est envoyée au service d'IA choisi, qui en extrait les prix ; "
         "ils sont enregistrés sur ton PC et servent aux routes commerciales."),
    ]),
    ("projet", "Projet non officiel", "ARIA est un projet de fan.", [
        ("Aucune affiliation", "ARIA n'est ni affiliée à Cloud Imperium Games ni approuvée par elle. Star Citizen "
         "et les marques associées appartiennent à leurs propriétaires."),
    ]),
]
