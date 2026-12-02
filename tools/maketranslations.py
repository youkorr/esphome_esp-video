#!/usr/bin/env python3
"""Write the add-on's settings page in words a household can read.

WHY THIS EXISTS. The add-on's form showed its raw keys -- panels, links,
launcher, launchers, defaults, debug -- and was reported as not organised,
from somebody who finds Home Assistant hard: "je vois panel et launcher ce
n'est pas organise". Home Assistant's Supervisor reads translations/<lang>.yaml
beside config.yaml and its frontend shows each option's `name` and
`description` in place of the key, down into list entries and groups through
`fields` (supervisor/apps/validate.py SCHEMA_TRANSLATION_CONFIGURATION, and
the frontend's supervisor-app-config.ts, both read rather than remembered).

The keys do not change, so nothing stored has to move. Both languages come out
of the one table below, so a field cannot have a French name and no English
one; tools/checkaddon.py checks that every option has a name in both.
"""

import pathlib
import yaml

OUT = pathlib.Path(__file__).resolve().parent.parent / "portall" / "translations"
T = lambda fr, en, dfr=None, den=None, **fields: {"fr": (fr, dfr, fields), "en": (en, den, fields)}

def link_fields():
    return dict(
        name=T("Nom du bouton", "Button name", "Le texte écrit sur la tuile.", "The text written on the tile."),
        url=T("Adresse", "Address",
              "La page qui s'ouvre quand on touche la tuile. Pour Home Assistant : http://homeassistant:8123/lovelace/0. Ou une entité, par exemple light.salon : la tuile allume et éteint, et montre l'état.",
              "The page the tile opens. For Home Assistant: http://homeassistant:8123/lovelace/0. Or an entity, for example light.living_room: the tile switches it and shows its state."),
        icon=T("Icône", "Icon",
               "Un nom (jellyfin, youtube, cuisine, home-assistant…) ou un emoji. La liste est dans la documentation.",
               "A name (jellyfin, youtube, kitchen, home-assistant…) or an emoji. The list is in the documentation."),
        group=T("Groupe", "Group", "Les tuiles d'un même groupe sont rangées ensemble, sous ce titre.",
                "Tiles in the same group are shown together, under this heading."),
        description=T("Petit texte", "Small text", "Une ligne sous le nom, par exemple « Films et séries ».",
                      "One line under the name, for example \"Films and series\"."),
        token=T("🔑 Jeton Home Assistant", "🔑 Home Assistant token",
                "Seulement pour le lien Home Assistant : un jeton longue durée (votre profil > Sécurité). Il ouvre le tableau de bord déjà connecté.",
                "Only for the Home Assistant link: a long-lived token (your profile > Security). It opens the dashboard already logged in."),
        quality=T("✨ Qualité de l'image", "✨ Picture quality",
                  "Pour cette page seulement, de 1 à 95. Un film se contente de 40 ; vide = la qualité de l'écran.",
                  "For this page only, 1 to 95. A film is fine at 40; empty = the screen's own quality."),
        fps=T("🎬 Images par seconde", "🎬 Pictures per second",
              "Pour cette page seulement. Plus bas = plus régulier sur une vidéo ; vide = celui de l'écran.",
              "For this page only. Lower = steadier on video; empty = the screen's own."),
        max_rate=T("📶 Débit maximum (Ko/s)", "📶 Maximum rate (KiB/s)",
                   "Pour cette page seulement. Une scène chargée est envoyée un peu moins nette pour rester dessous ; 0 = sans limite, vide = celui de l'écran.",
                   "For this page only. A busy scene is sent a little softer to stay under it; 0 = no limit, empty = the screen's own."),
        user_agent=T("Se présenter comme…", "Present itself as…",
                     "Rarement utile. Pour YouTube en mode télévision, voir la documentation.",
                     "Rarely needed. For YouTube's television mode, see the documentation."),
        voice=T("🗣️ Autres noms à dire", "🗣️ Other names to say",
                "Pour l'ouvrir à la voix : ce que l'assistant vocal comprend quand vous dites le nom, séparé par des virgules. Par exemple « gelée fine, jelly fin » pour Jellyfin.",
                "To open it by voice: what the voice assistant writes when you say the name, separated by commas. For example \"jelly fin, jellyfish\" for Jellyfin."),
        keep_bar=T("🧭 Garder la barre pendant une vidéo", "🧭 Keep the bar during a video",
                   "Pour un lien de navigation, Google par exemple : la barre ← ⟳ ⌂ reste même quand une vidéo joue. Éteint : quelques secondes après le début d'une vidéo, l'écran passe en plein écran sans la barre ; elle revient à la pause.",
                   "For a link used for browsing, Google for instance: the ← ⟳ ⌂ bar stays even while a video plays. Off: a few seconds after a video starts, the screen goes full screen without the bar; it comes back on pause."),
    )

SIZES = ("Taille", "Size")
PLACES = ("top_left = en haut à gauche, top = en haut au centre, top_right, left = au milieu à gauche, center, right, bottom_left, bottom, bottom_right. "
          "Deux à la même place s'empilent : heure, date, météo, avatar.",
          "top_left, top, top_right, left, center, right, bottom_left, bottom or bottom_right. "
          "Two in the same place stack: time, date, weather, avatar.")


def saver_look(prefix=""):
    """The screen saver's places, sizes and colours, under a prefix or none."""
    out = {}
    for key, fr, en in (("clock", "🕒 Heure", "🕒 Time"), ("date", "📅 Date", "📅 Date"),
                        ("weather", "⛅ Météo", "⛅ Weather"), ("avatar", "😊 Avatar", "😊 Avatar")):
        out[prefix + key + "_position"] = T(f"{fr} : place sur l'écran de veille", f"{en}: place on the screen saver", *PLACES)
        out[prefix + key + "_size"] = T(f"{fr} : taille sur l'écran de veille", f"{en}: size on the screen saver")
        if key != "avatar":
            out[prefix + key + "_color"] = T(f"{fr} : couleur sur l'écran de veille", f"{en}: colour on the screen saver",
                                             "white = blanc, theme = la couleur du thème." if key != "weather"
                                             else "La température ; le ciel est un emoji et garde ses couleurs.",
                                             "white, or theme = the theme's own colour." if key != "weather"
                                             else "The temperature; the sky is an emoji and keeps its colours.")
    out[prefix + "shade"] = T("🌗 Voile sur l'écran de veille", "🌗 Veil on the screen saver",
                              "Assombrit seulement les coins où il y a quelque chose : none, light ou strong.",
                              "Darkens only the corners something sits in: none, light or strong.")
    return out

LOOK = dict(
    layout=T("Présentation", "Layout",
             "classic : la présentation habituelle. dashboard : heure, avatar et météo à gauche, applications à droite, icône au-dessus du nom. Pour l'essai Cinéma : thème dark, 3 colonnes, taille medium et avatar activé. light reste possible.",
             "classic: the existing layout. dashboard: time, avatar and weather on the left, apps on the right, with icons above names. For the Cinema trial: dark theme, 3 columns, medium tile size and avatar on. light also works."),
    theme=T("Thème", "Theme", "Sombre (dark) ou clair (light).", "Dark or light."),
    columns=T("Tuiles par ligne", "Tiles per row",
              "0 = automatique. 4 pour un grand écran 1280x800, 3 pour un 7 pouces 1024x600.",
              "0 = automatic. 4 for a large 1280x800 screen, 3 for a 7-inch 1024x600."),
    align=T("Position de l'horloge", "Clock position", "À gauche, au centre ou à droite.", "Left, centre or right."),
    tiles=T("Forme des liens", "Shape of the links",
            "En présentation classic : cards = grandes cartes, icône à côté du nom ; buttons = petits boutons, icône en haut. dashboard garde sa forme propre, icône au-dessus du nom : ce réglage y est sans effet.",
            "In the classic layout: cards are wide cards with the icon beside the name; buttons put the icon on top. dashboard keeps its own shape, with the icon above the name: this setting has no effect there."),
    focus_color=T("🎯 Couleur de la sélection", "🎯 Selection colour",
                  "Le cadre autour du lien choisi à la télécommande ou à la manette. Sur un fond clair, prenez black ou yellow.",
                  "The ring around the link chosen with a remote or a gamepad. On a light background, pick black or yellow."),
    tile_background=T("🪟 Fond des liens", "🪟 The links' ground",
                      "solid : le fond habituel. transparent : seulement l'icône, dans ses propres couleurs, et le nom -- le fond d'écran se voit derrière.",
                      "solid: the usual ground. transparent: only the icon, in its own colours, and the name -- the wallpaper shows behind."),
    tile_size=T("🔍 Taille des liens", "🔍 Size of the links",
                "medium : la taille habituelle. small : plus petits. tiny : bien plus petits. Les boutons et leur texte rétrécissent ensemble.",
                "medium: the usual size. small: smaller. tiny: much smaller. The buttons and their text shrink together."),
    tile_text_color=T("✏️ Couleur du texte des liens", "✏️ Colour of the links' text",
                      "theme = la couleur du thème. Sur un fond clair, prenez black par exemple.",
                      "theme = the theme's own colour. On a light wallpaper, pick black for example."),
    avatar=T("😊 Avatar", "😊 Avatar",
             "Le robot assistant, au visage d'écran et avec son casque. En dashboard, il occupe la colonne gauche. En classic, il apparaît en bas à droite ; glissez-le du doigt pour le placer, il y reste. Ses yeux suivent ses expressions.",
             "The assistant robot, with a screen for a face and headphones. In dashboard, it sits in the left column. In classic, it starts at the bottom right; drag it to place it and it stays there. Its eyes follow its expressions."),
    avatar_voice=T("🎙️ Assistant vocal de l'avatar", "🎙️ The avatar's voice assistant",
                   "Le visage écoute, réfléchit et répond avec lui. Vide : le seul assistant vocal de Home Assistant. S'il y en a plusieurs, mettez celui de cet écran (assist_satellite.guition par exemple). off : aucun.",
                   "The face listens, thinks and answers with it. Empty: Home Assistant's only voice assistant. With several, put this screen's (assist_satellite.guition, say). off: none."),
)

cfg = dict(
    defaults=T("⚙️ 1 · Réglages communs", "⚙️ 1 · Common settings",
               "Valent pour tous vos écrans : la langue, le clavier, la fluidité, la qualité, le port. Les valeurs proposées conviennent presque toujours.",
               "Apply to every screen: language, keyboard, smoothness, quality, the port. The values offered suit nearly everything.",
               port=T("Port réseau", "Network port", "5000, comme dans le YAML de l'écran.", "5000, as in the screen's YAML."),
               fps=T("🎬 Images par seconde", "🎬 Pictures per second", "25 convient à presque tout.", "25 suits nearly everything."),
               quality=T("✨ Qualité de l'image", "✨ Picture quality", "1 à 95. Plus bas = plus fluide, moins net.", "1 to 95. Lower = smoother, less sharp."),
               max_rate=T("📶 Débit maximum (Ko/s)", "📶 Maximum rate (KiB/s)",
                          "Ce que le Wi-Fi d'un écran reçoit sans décrocher. Une vidéo chargée est envoyée un peu moins nette pour rester dessous. 4500 par défaut ; baissez vers 3000 si une vidéo se fige par moments. 0 = sans limite.",
                          "What a screen's Wi-Fi takes without stalling. A busy video is sent a little softer to stay under it. 4500 by default; lower it towards 3000 if a video freezes now and then. 0 = no limit."),
               keyboard=T("⌨️ Clavier à l'écran", "⌨️ On-screen keyboard"),
               keep_profile=T("💾 Rester connecté aux sites", "💾 Stay signed in to sites"),
               locale=T("Langue des pages", "Language of the pages", "fr pour le français.", "en for English."),
               homekit=T("📱 Télécommande iPhone (HomeKit)", "📱 iPhone remote (HomeKit)",
                         "Chaque écran apparaît dans l'app Maison et dans la télécommande du Centre de contrôle.",
                         "Each screen appears in the Home app and in Control Centre's remote."),
               phone=T("📲 Téléphone", "📲 Telephone",
                       "Où « envoie ça sur mon téléphone » envoie la page : notify.mobile_app_… de l'app Home Assistant du téléphone, plusieurs séparés par des virgules. Vide = tous les téléphones qui ont l'app.",
                       "Where \"send this to my phone\" sends the page: notify.mobile_app_… of the phone's Home Assistant app, several separated by commas. Empty = every phone that has the app.")),
    panels=T("🖥️ 2 · Mes écrans", "🖥️ 2 · My screens",
             "Un élément par écran ESP32-P4. Nom, adresse IP, taille, et ce qu'il affiche.",
             "One entry per ESP32-P4 screen: name, IP address, size, and what it shows.",
             name=T("Nom de l'écran", "Screen name", "Un nom simple : salon, cuisine… Sert aussi dans « Page de liens propre à un écran ».",
                    "A simple name: living, kitchen… Also used in \"A screen's own link page\"."),
             enabled=T("✅ Écran actif", "✅ Screen in use",
                       "Décochez pour une maintenance ou un écran débranché : l'add-on ne le cherche plus et garde ses réglages.",
                       "Untick for maintenance or an unplugged screen: the add-on stops looking for it and keeps its settings."),
             host=T("Adresse IP de l'écran", "Screen IP address", "Par exemple 192.168.1.11. Elle est dans le journal de l'écran (ESPHome).",
                    "For example 192.168.1.11. It is in the screen's ESPHome log."),
             url=T("Ce qu'il affiche", "What it shows",
                   "Écrivez launcher pour la page de liens, ou l'adresse d'une page.",
                   "Write launcher for the page of links, or the address of a page."),
             width=T("Largeur (pixels)", "Width (pixels)", "La largeur de l'écran, par exemple 1024 ou 800.", "The screen's width, e.g. 1024 or 800."),
             height=T("Hauteur (pixels)", "Height (pixels)", "La hauteur de l'écran, par exemple 600 ou 1280.", "The screen's height, e.g. 600 or 1280."),
             rotate=T("Rotation de l'image", "Picture rotation", "0, 90, 180 ou 270 degrés, pour que l'image soit à l'endroit.",
                      "0, 90, 180 or 270 degrees, so the picture is the right way up."),
             touch=T("👆 Toucher", "👆 Touch", "Donné par la calibration (voir la documentation). Si l'image est tournée, tournez aussi le toucher.",
                     "Given by the calibration (see the documentation). If the picture is rotated, rotate the touch too.",
                     rotate=T("Rotation du toucher", "Touch rotation"),
                     mirror_x=T("Inverser gauche/droite", "Mirror left/right"),
                     mirror_y=T("Inverser haut/bas", "Mirror up/down")),
             advanced=T("🛠️ Avancé", "🛠️ Advanced",
                        "Rien d'obligatoire ici. Port, images par seconde, qualité, débit, clavier, connexion aux sites et langue se règlent une fois pour tous les écrans en 1 · Réglages communs ; le diagnostic, en 7.",
                        "Nothing required here. Port, pictures per second, quality, rate, keyboard, staying signed in and language are set once for every screen in 1 · Common settings; diagnostics in 7.",
                        token=T("🔑 Jeton pour cet écran seulement", "🔑 Token for this screen only",
                                "Laissez vide : le jeton se met sur le lien Home Assistant.", "Leave empty: the token goes on the Home Assistant link."),
                        home_assistant=T("Montre Home Assistant", "Shows Home Assistant",
                                         "Éteint = cet écran ne reçoit aucun jeton (un site ordinaire, un horaire de train…).",
                                         "Off = this screen gets no token (an ordinary site, a train board…)."),
                        esphome_device=T("📶 Nom ESPHome de l'écran (Wi-Fi, Bluetooth)", "📶 The screen's ESPHome name (Wi-Fi, Bluetooth)",
                                         "Seulement si le journal dit qu'aucun appareil n'a l'adresse de l'écran : le nom de son YAML (esphome: name:). Sinon l'écran est trouvé tout seul.",
                                         "Only if the log says no device has the screen's address: the name in its YAML (esphome: name:). Otherwise the screen is found by itself."),
                        blank_after=T("Libérer la page après (secondes)", "Release the page after (seconds)",
                                      "Quand l'écran dort depuis ce temps, le serveur arrête la page. 300 par défaut.",
                                      "Once the screen has slept this long, the server stops the page. 300 by default."),
                        user_agent=T("Se présenter comme…", "Present itself as…", "Rarement utile.", "Rarely needed."),
                        import_profile=T("Importer un profil de navigateur", "Import a browser profile", "Voir la documentation.", "See the documentation."),
                        glide=T("📱 Défilement comme une tablette", "📱 Scroll like a tablet",
                                "Une page lancée du doigt continue sur son élan puis ralentit. Un doigt posé l'arrête. À l'essai.",
                                "A page flicked with a finger carries on and slows down. A finger laid on it stops it. On trial."),
                        home_gesture=T("🏠 Geste pour revenir à l'accueil", "🏠 Gesture to go home",
                                       "Se règle aussi dans Réglages sur la page de liens. corner (si vide) : tenir le coin en haut à gauche. bottom_edge : glisser vers le haut depuis le bas, comme une tablette. left_edge, right_edge, top_edge : glisser depuis ce bord vers le milieu. both : le coin ou le bord droit.",
                                       "Also set in Settings on the page of links. corner (when empty): hold the top-left corner. bottom_edge: swipe up from the bottom, as on a tablet. left_edge, right_edge, top_edge: swipe from that edge towards the middle. both: the corner or the right edge."),
                        stereo=T("🔊 Son en stéréo", "🔊 Stereo sound",
                                 "Le double de données. Carte à jour obligatoire, et num_channels: 2 sur l'enceinte Bluetooth.",
                                 "Twice the data. Needs the board updated, and num_channels: 2 on the Bluetooth speaker."),
                        sharp=T("✨ Image nette à l'arrêt", "✨ Sharp picture when still",
                                "Activé si vide. Une demi-seconde après le dernier changement, l'écran reçoit une image sans perte, en couleurs pleines : icônes, texte et photos nets. Désactivez seulement si l'écran ne l'affiche pas.",
                                "On when empty. Half a second after the last change, the screen is sent a lossless picture in full colour: icons, text and photos sharp. Turn off only if the screen does not show it."),
                        jpeg_optimize=T("🗜️ Images allégées", "🗜️ Lighter pictures",
                                "Activé si vide. Chaque image porte des tables de compression faites pour elle : 8 à 15 % plus légère, jusqu'à 40 % sur un petit changement, même image. Désactivez seulement si l'écran n'affiche plus rien.",
                                "On when empty. Every picture carries compression tables made for it: 8 to 15% lighter, up to 40% on a small change, same picture. Turn off only if the screen stops showing anything."))),
    links=T("🔗 3 · Liens communs", "🔗 3 · Shared links",
            "Les tuiles de la page de liens, pour tous les écrans qui n'ont pas la leur (voir 5).",
            "The tiles of the page of links, for every screen without its own (see 5).",
            **link_fields()),
    launcher=T("🎨 4 · Apparence de la page de liens", "🎨 4 · Look of the page of links",
               "Couleurs, horloge, météo, fond d'écran. S'applique à tous les écrans ; un écran peut changer ce qu'il veut en 5.",
               "Colours, clock, weather, wallpaper. Applies to every screen; a screen can change any of it in 5.",
               **LOOK,
               voice_links=T("🗣️ Commander l'écran à la voix", "🗣️ Drive the screen by voice",
                             "Dites à l'assistant vocal de l'écran « ouvre Jellyfin », « retour à l'accueil », « écris recette de crêpes », « cherche Les Simpson » ou « envoie ça sur mon téléphone ». L'add-on écrit pour cela l'automatisation « Portall : ouvrir un lien à la voix » dans Home Assistant et la tient à jour avec vos liens.",
                             "Say to the screen's voice assistant \"open Jellyfin\", \"go home\", \"type pancake recipe\", \"search for The Simpsons\" or \"send this to my phone\". The add-on writes the automation \"Portall : ouvrir un lien à la voix\" into Home Assistant for it and keeps it in step with your links."),
               morning=T("☀️ Bonjour du matin", "☀️ Good morning",
                         "La première fois que l'écran s'allume entre 5 h et 12 h, son assistant vocal dit la météo et l'agenda du jour, et l'écran l'affiche. Une fois par jour.",
                         "The first time the screen lights up between 5 and 12, its voice assistant says the day's weather and calendar, and the screen shows it. Once a day.",
                         enabled=T("Activer", "On"),
                         calendar=T("Agendas", "Calendars",
                                    "calendar.famille, plusieurs séparés par des virgules. Vide = tous les agendas de Home Assistant.",
                                    "calendar.family, several separated by commas. Empty = every calendar Home Assistant has.")),
               clock=T("🕒 Horloge", "🕒 Clock", None, None,
                       show=T("Afficher l'horloge", "Show the clock"), size=T(*SIZES),
                       color=T("Couleur", "Colour", "theme = la couleur du thème.", "theme = the theme's own colour.")),
               date=T("📅 Date", "📅 Date", None, None, size=T(*SIZES), color=T("Couleur", "Colour")),
               weather=T("⛅ Météo", "⛅ Weather", None, None,
                         show=T("Afficher la météo", "Show weather"),
                         entity=T("Entité météo", "Weather entity", "Par exemple weather.forecast_maison. Vide = pas de météo.",
                                  "For example weather.forecast_home. Empty = no weather."),
                         size=T(*SIZES),
                         color=T("Couleur de la température", "Temperature colour",
                                 "theme = la couleur du thème. Le ciel est un emoji et garde ses couleurs.",
                                 "theme = the theme's own colour. The sky is an emoji and keeps its colours.")),
               background=T("🖼️ Fond d'écran", "🖼️ Wallpaper", None, None,
                            clear=T("Utiliser le fond du thème", "Use the theme background",
                                    "Affiche le fond du thème sans image sur la page de liens.",
                                    "Show the theme background without a picture on the link page."),
                            source=T("Image", "Picture", "Une adresse (http://…) ou un fichier / dossier dans /media.",
                                     "An address (http://…) or a file / folder in /media."),
                            motion=T("Animer (GIF, vidéo)", "Animate (GIF, video)", "Coûte des images sur le réseau.", "Costs pictures on the network."),
                            blur=T("Flou", "Blur"), dim=T("Assombrir (0 à 100)", "Darken (0 to 100)")),
               slideshow=T("🎞️ Diaporama et écran de veille", "🎞️ Slideshow and screen saver",
                           "Après quelques minutes sans toucher, les photos plein écran sans les liens, par-dessus ce que montre l'écran. Un toucher ramène là où il était.",
                           "After a few minutes without a touch, the pictures full screen with no links, over whatever the screen shows. A touch takes it back to where it was.",
                           enabled=T("Activer (photos du fond d'écran)", "On (the wallpaper's pictures)"),
                           urls=T("Adresses des images", "Picture addresses", "Une par ligne.", "One per line."),
                           seconds=T("Secondes par image", "Seconds per picture"),
                           fade=T("Fondu (secondes)", "Fade (seconds)", "0 = coupure nette, plus léger pour l'écran.", "0 = hard cut, lighter on the screen."),
                           rescan=T("Relire le dossier (minutes)", "Re-read the folder (minutes)"),
                           after=T("⏱️ Écran de veille après (minutes)", "⏱️ Screen saver after (minutes)",
                                   "Sans toucher. Réglez l'extinction de l'écran (son YAML) plus longue. 0 = les photos défilent derrière les liens, sans écran de veille.",
                                   "Without a touch. Set the screen's own backlight timeout (its YAML) longer. 0 = the pictures change behind the links, no screen saver."),
                           clock=T("🕒 Heure sur l'écran de veille", "🕒 Time on the screen saver"),
                           date=T("📅 Date sur l'écran de veille", "📅 Date on the screen saver"),
                           weather=T("⛅ Météo sur l'écran de veille", "⛅ Weather on the screen saver"),
                           avatar=T("😊 Avatar sur l'écran de veille", "😊 Avatar on the screen saver",
                                    "S'il est activé sur la page de liens.", "If it is on for the page of links."),
                           **saver_look())),
    launchers=T("🧩 5 · Page de liens propre à un écran", "🧩 5 · A screen's own page of links",
                "Pour qu'un écran ait SES boutons et SON apparence, indépendants des autres. Ajoutez un élément par écran concerné.",
                "To give a screen ITS own buttons and look, independent of the others. Add one entry per screen.",
                panel=T("Pour l'écran", "For the screen", "Le nom de l'écran, exactement comme en 2 (salon, cuisine…).",
                        "The screen's name, exactly as in 2 (living, kitchen…)."),
                links=T("🔗 Ses liens", "🔗 Its links", "Les tuiles de cet écran seulement.", "This screen's tiles only.", **link_fields()),
                **LOOK,
                morning=T("☀️ Bonjour du matin", "☀️ Good morning",
                          "La météo et l'agenda du jour, dits et affichés quand l'écran s'allume le matin.",
                          "The day's weather and calendar, said and shown when the screen lights up in the morning."),
                morning_calendar=T("☀️ Agendas du bonjour", "☀️ Calendars for the greeting",
                                   "calendar.famille, plusieurs séparés par des virgules. Vide = tous.",
                                   "calendar.family, several separated by commas. Empty = all of them."),
                clock=T("🕒 Afficher l'horloge", "🕒 Show the clock"),
                clock_size=T("🕒 Taille de l'horloge", "🕒 Clock size"),
                clock_color=T("🕒 Couleur de l'horloge", "🕒 Clock colour"),
                date_size=T("📅 Taille de la date", "📅 Date size"),
                date_color=T("📅 Couleur de la date", "📅 Date colour"),
                weather=T("⛅ Entité météo", "⛅ Weather entity", "Par exemple weather.forecast_maison.", "For example weather.forecast_home."),
                weather_visible=T("⛅ Afficher la météo", "⛅ Show weather"),
                weather_size=T("⛅ Taille de la météo", "⛅ Weather size"),
                weather_color=T("⛅ Couleur de la température", "⛅ Temperature colour"),
                background=T("🖼️ Fond d'écran", "🖼️ Wallpaper", "Une adresse (http://…) ou un fichier / dossier dans /media.",
                             "An address (http://…) or a file / folder in /media."),
                background_clear=T("Utiliser le fond du thème", "Use the theme background",
                                   "Affiche le fond du thème sur cet écran, même si un fond commun est configuré.",
                                   "Show the theme background on this screen even when a shared wallpaper is configured."),
                background_motion=T("🖼️ Animer le fond", "🖼️ Animate the wallpaper"),
                background_blur=T("🖼️ Flou du fond", "🖼️ Wallpaper blur"),
                background_dim=T("🖼️ Assombrir le fond (0 à 100)", "🖼️ Darken the wallpaper (0 to 100)"),
                slideshow=T("🎞️ Diaporama", "🎞️ Slideshow"),
                slideshow_urls=T("🎞️ Adresses des images", "🎞️ Picture addresses"),
                slideshow_seconds=T("🎞️ Secondes par image", "🎞️ Seconds per picture"),
                slideshow_fade=T("🎞️ Fondu (secondes)", "🎞️ Fade (seconds)"),
                slideshow_rescan=T("🎞️ Relire le dossier (minutes)", "🎞️ Re-read the folder (minutes)"),
                slideshow_after=T("⏱️ Écran de veille après (minutes)", "⏱️ Screen saver after (minutes)",
                                  "0 = les photos défilent derrière les liens.", "0 = the pictures change behind the links."),
                slideshow_clock=T("🕒 Heure sur l'écran de veille", "🕒 Time on the screen saver"),
                slideshow_date=T("📅 Date sur l'écran de veille", "📅 Date on the screen saver"),
                slideshow_weather=T("⛅ Météo sur l'écran de veille", "⛅ Weather on the screen saver"),
                slideshow_avatar=T("😊 Avatar sur l'écran de veille", "😊 Avatar on the screen saver"),
                **saver_look("slideshow_")),
    security_cameras=T("Caméras de sécurité", "Security cameras",
                       "Caméras de la page Sécurité du thème Prism.",
                       "Cameras for the Prism Security view.",
                       entity=T("Entité caméra", "Camera entity"),
                       name=T("Nom affiché", "Display name")),
    alerts=T("🚨 6 · Alertes caméra", "🚨 6 · Camera alerts",
             "Quand quelqu'un est à la porte, les écrans choisis montrent la caméra en direct, par-dessus ce qu'ils affichent, puis y reviennent. Un toucher ferme l'alerte. Pas de nouvelle alerte avant deux minutes.",
             "When somebody is at the door, the chosen screens show the camera live, over whatever they show, then go back to it. A touch closes the alert. No new alert for two minutes.",
             sensor=T("Capteur", "Sensor",
                      "Ce qui déclenche l'alerte : un détecteur de personne (binary_sensor.porche_personne) ou une sonnette (binary_sensor.sonnette_visiteur, event.sonnette).",
                      "What sets the alert off: a person detector (binary_sensor.porch_person) or a doorbell (binary_sensor.doorbell_visitor, event.doorbell)."),
             camera=T("Caméra", "Camera", "La caméra à montrer, par exemple camera.porche.",
                      "The camera to show, for example camera.porch."),
             seconds=T("⏱️ Durée (secondes)", "⏱️ How long (seconds)", "30 si vide.", "30 when empty."),
             panels=T("🖥️ Sur les écrans", "🖥️ On the screens",
                      "Leurs noms, séparés par des virgules (salon, cuisine). Vide = tous les écrans.",
                      "Their names, separated by commas (living, kitchen). Empty = every screen."),
             wake=T("💡 Allumer un écran éteint", "💡 Light a dark screen",
                    "À cocher pour une sonnette. L'écran s'allume pour l'alerte et se rééteint si personne ne l'a touché.",
                    "Tick it for a doorbell. The screen lights up for the alert and goes dark again if nobody touched it.")),
    debug=T("🐞 7 · Diagnostic", "🐞 7 · Diagnostics",
            "À laisser éteint. À allumer seulement pour chercher un problème : cela remplit le journal.",
            "Leave off. Only turn on to track down a problem: it fills the log.",
            stats=T("Statistiques toutes les 5 secondes", "Statistics every 5 seconds"),
            show_media=T("Suivre les vidéos", "Follow videos"),
            show_touches=T("Afficher chaque toucher", "Show every touch")),
)

def build(lang, node):
    name, desc, fields = node[lang]
    out = {"name": name}
    if desc:
        out["description"] = desc
    if fields:
        out["fields"] = {k: build(lang, v) for k, v in fields.items()}
    return out

for lang in ("fr", "en"):
    doc = {"configuration": {k: build(lang, v) for k, v in cfg.items()}}
    head = ("# The names and explanations the add-on's settings page shows, read by\n"
            "# Home Assistant's Supervisor. Generated by tools/maketranslations.py --\n"
            "# edit that, not this, so the two languages cannot drift apart.\n")
    (OUT / f"{lang}.yaml").write_text(
        head + yaml.safe_dump(doc, allow_unicode=True, sort_keys=False, width=100))
print("ok")

