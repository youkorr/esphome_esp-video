# Essai facultatif du Wi-Fi du Guition

Le but est de vérifier que le C6 peut rester connecté au Wi-Fi de la maison pendant qu’un iPhone rejoint le point d’accès du Guition. Cette vérification est indépendante du Bluetooth et de l’authentification MFi. Elle ne lance pas CarPlay.

**Prévoir deux minutes d’essai, puis remettre le micrologiciel habituel.** Le point d’accès reste allumé après un redémarrage. Le Guition peut perdre sa connexion à Home Assistant pendant le test. Garder une sauvegarde du firmware et un moyen de le réinstaller par USB avant de commencer.

## Préparation

1. Laisser le fichier habituel `portall-guit-10-p4.yaml` intact. Placer [wifi-coexistence.yaml](wifi-coexistence.yaml) dans le même dossier. Si le nom du fichier habituel diffère, adapter seulement la ligne `!include` du fichier d’essai.
2. Ajouter dans `secrets.yaml` le champ `guition_trial_ap_password` avec une **nouvelle valeur aléatoire**, par exemple 32 lettres et chiffres générés par un gestionnaire de mots de passe, entre guillemets. Utiliser uniquement des lettres sans accent et des chiffres, de 20 à 63 caractères, avec au moins huit caractères distincts même en ignorant la casse. Ne réutiliser aucun mot de passe existant. Ne pas partager le secret, le fichier compilé ou les journaux complets. L’erreur `INVALID_AP_PASSWORD` indique un secret insuffisant ou inadapté.
3. Vérifier que le réseau de la maison est distinct de `192.168.4.0/24`, le réseau local de l’essai. En cas de chevauchement, reporter l’essai. Si le point d’accès de secours a une adresse manuelle, vérifier le sous-réseau correspondant.
4. Valider puis installer **uniquement** `wifi-coexistence.yaml` sur ce Guition. Les deux fichiers ciblent le même appareil. Ne pas les compiler en parallèle, ni utiliser « Tout mettre à jour » pendant le test.

Le fichier d’essai inclut le YAML habituel et surcharge son bloc `wifi.ap` avec un réseau protégé en mode `ALWAYS_ON`. Il conserve le Wi-Fi de la maison et la clé de l’API ESPHome. Ne pas ajouter le fichier d’essai à `packages` dans le YAML habituel, cela créerait une inclusion circulaire. Le portail captif, le serveur Web ESPHome et WebDAV sont désactivés pendant cet essai. L’avertissement ESPHome signalant l’absence de portail ou de serveur Web est attendu. Les autres services du panneau peuvent rester accessibles aux clients autorisés du réseau d’essai.

## Vérification physique

- Depuis un **autre appareil connecté au réseau de la maison**, ouvrir Home Assistant et la fiche du Guition. Le diagnostic **Guition - Wi-Fi simultané et API** doit passer à « Connecté ». Il vérifie toutes les cinq secondes que la station Wi-Fi et le point d’accès sont actifs et qu’un client de l’API reçoit les états. Il ne prouve pas que le téléphone est connecté.
- Avant de connecter l’iPhone, vérifier que **Guition - Client Wi-Fi associé** indique « Déconnecté ». Laisser les autres appareils sur le réseau de la maison. Ce deuxième diagnostic interroge le C6 toutes les cinq secondes. Il indique si au moins un appareil a rejoint le point d’accès, sans publier d’adresse ni reconnaître le modèle du téléphone. Un état inconnu signifie que le point d’accès est inactif ou que la mesure manque.
- Sur l’iPhone, ouvrir Réglages → Wi-Fi, rejoindre **Guition-Essai-WiFi** et vérifier la coche et l’adresse IP attribuée. Le réseau ne fournit pas Internet. Rester connecté manuellement pour le test. Le deuxième diagnostic devrait passer à « Connecté » en une dizaine de secondes.
- Pendant deux minutes, vérifier que l’iPhone garde son adresse, que les deux diagnostics restent connectés, que les capteurs habituels continuent à changer dans Home Assistant et que le tactile Portall répond. Si le panneau se déconnecte ou redémarre, arrêter l’essai.
- Sur l’iPhone, quitter le réseau d’essai. Vérifier que le diagnostic du client repasse à « Déconnecté » et que celui de l’API reste connecté.
- Relever seulement le résultat de ces vérifications, sans adresse réseau ni code. Un résultat positif confirme la coexistence en faible charge. Le débit vidéo reste à mesurer.

## Retour au fonctionnement normal

Sur l’iPhone, oublier le réseau d’essai. **Réinstaller le YAML habituel** par le réseau de la maison ou, si nécessaire, par USB. Vérifier que le réseau d’essai a disparu, que Home Assistant récupère les états et que le panneau fonctionne. Enlever ensuite le fichier d’essai et son secret. Supprimer le fichier seul ne coupe pas le point d’accès déjà installé.
