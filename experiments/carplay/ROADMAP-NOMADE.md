# Portall CarPlay — pistes à reprendre (8 décembre 2026)

Projet suspendu. Ne pas réintégrer CarPlay dans main sans décision explicite.
La beta.45 de production restaure la base AirPlay beta.30. Le firmware et
les expériences CarPlay beta.44 restent dans cette branche.

## Objectif utilisateur

Guition JC8012P4A1 10,1 pouces, ESP32-P4, écran 800 × 1280, utilisable
chez soi avec Portall et dans la voiture sur un support. Un seul port USB-C
hôte est actuellement utilisé pour la clé Bluetooth (audio A2DP, HID,
commandes multimédias). L'iPhone doit pouvoir utiliser CarPlay à proximité.
Le serveur Unraid/Home Assistant doit rester accessible à distance via
Tailscale, mais la connexion depuis le partage de connexion iPhone n'a
pas encore été testée. Ne pas supposer que le VPN de l'iPhone est partagé
avec ses clients Wi-Fi.

## Pistes conservées, non validées

- Récepteur logiciel natif : reprendre la négociation iAP2 beta.44 si une
  solution d'authentification MFi autorisée est accessible. Demander à Apple
  si l'authentification logicielle est disponible pour CarPlay open source.
  Étudier AllPlay comme référence architecturale, sans importer d'identités,
  clés ou certificats tiers.
- Candidat USB : Carlinkit CPC200-CCPA / AutoKit, qui ajoute une réception
  CarPlay et expose un protocole USB exploitable (référence node-CarPlay).
  Ne pas confondre avec un convertisseur de CarPlay filaire vers sans-fil.
  Aucun achat ni compatibilité ESP32-P4 validée.
- Branchement local de la clé au Guition : développer un pilote USB pour
  la vidéo H.264, audio PCM, commandes tactiles et état de session. La clé
  CarPlay ne remplace pas nécessairement les fonctions HCI/A2DP/HID du
  dongle Bluetooth actuel. Étudier un hub OTG alimenté et le support USB
  host/hub ESP-IDF, la coexistence des pilotes, le courant disponible et
  le fonctionnement sur batterie. Ne pas supposer que le port fournit
  le courant requis.
- Décodage H.264 local : benchmark sur le Guition avec un fichier local,
  sans acheter de matériel. Commencer à 640 × 480 ou 800 × 480, mesurer FPS,
  CPU, SRAM/PSRAM, audio et latence. L'ESP32-P4 dispose d'un encodeur H.264
  matériel, pas d'un décodeur H.264 matériel; Ortho/PPA peut aider à la
  conversion et à l'affichage, pas remplacer le décodage.
- Décodage distant optionnel : relayer H.264 du Guition vers Unraid
  (i5-12500T), puis réutiliser le flux JPEG Portall vers le panneau. Garder
  audio/tactile local si possible. Mesurer latence aller-retour et volume
  de données mobiles; prévoir un repli local. Le lien radio CarPlay reste
  local entre iPhone et clé.
- Mode nomade Portall : établir une connexion sortante authentifiée et
  chiffrée depuis le panneau vers le serveur, avec reconnexion, contrôle
  d'accès et débit adaptatif. Étudier un routeur de sous-réseau Tailscale
  ou une passerelle autorisée; ne pas exposer les ports Portall bruts à
  Internet. Aucun client Tailscale natif P4 présumé.

## Ordre des essais avant tout achat

1. Tester à l'arrêt le Guition sur le partage Wi-Fi 4G/5G de l'iPhone,
   séparé du LAN domestique; vérifier accès IP au serveur et chemin
   bidirectionnel Portall, sans présumer le partage du tunnel Tailscale.
2. Tester vidéo YouTube, audio, tactile, latence, débit, reconnexion
   après coupure et consommation de données; valider un accès distant
   sécurisé si le routage actuel ne suffit pas.
3. Vérifier la coexistence du partage de connexion iPhone avec CarPlay
   sans fil sur le modèle d'iPhone concerné, et la compatibilité exacte
   du candidat CPC200-CCPA. Tester alimentation et hub avant intégration.
4. Benchmark H.264 local, puis décision local/distant/hybride selon
   mesures. Tester d'abord à l'arrêt; aucune validation automobile ni
   autorisation d'usage conducteur en mouvement n'est revendiquée.

## Références à réexaminer

- https://github.com/rhysmorgan134/node-CarPlay
- https://github.com/UnmetDecade/AllPlay
- https://mfi.apple.com/faqs/
- https://components.espressif.com/components/espressif/esp_h264
- https://tailscale.com/kb/1019/subnets

Ces pistes sont des idées de conception, pas des fonctionnalités livrées.
