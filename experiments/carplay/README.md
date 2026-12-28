# Essai sans fil sur le Guition 10,1″

**Portall 4.72.25-beta.48 · Guition JC8012P4A1 · ESP32-P4 et C6 · clé USB Bluetooth Classic existante**

Cet essai vérifie le jumelage et l’identification du Guition par l’iPhone, sans câble. Le bouton principal utilise iAP2 avec une session de contrôle v2. Si l’iPhone demande une description, le Guition lui répond une fois et attend son verdict. Le test v1 s’arrête toujours au premier message.

**Si la branche d’essai est déjà installée** avec `refresh: 0s`, recompile et installe le micrologiciel avec ton YAML actuel. Utilise **CarPlay - rechercher un iPhone**. La nouvelle ligne `iAP2 Bluetooth description 0x1d01 submitted` indique que la pile Bluetooth a pris en charge la réponse.

La description mentionne le modèle JC8012P4A1 et la clé Bluetooth. L’adresse de cette clé, déjà connue de l’iPhone jumelé, sert aussi de numéro de série du test. Le micrologiciel ne fournit aucun certificat MFi ni identifiant réseau. Le C6 conserve son mode Wi-Fi et la connexion de Portall au réseau domestique. L’interface CarPlay, le son et la vidéo restent à développer.

## Installation sur un panneau qui fonctionne déjà

1. Garde une copie du YAML et du micrologiciel qui fonctionnent. Conserve la configuration Wi-Fi et la clé de chiffrement de l’API ESPHome. L’extension Home Assistant reste en beta.48. Ne change rien dans ses options.
2. Dans le YAML ESPHome du Guition, remplace **uniquement l’entrée du dépôt Portall** dans `external_components` par celle ci-dessous. Garde les entrées de l’écran, du tactile et des autres composants. Ajoute la ligne `carplay_guition` au bloc `packages` existant, ou crée ce bloc s’il est absent.

```yaml
external_components:
  - source:
      type: git
      url: https://github.com/youkorr/esphome_esp-video
      ref: codex/portall-guition-wireless-lab
    components: [portall, portall_bt, portall_carplay]
    refresh: 0s

packages:
  carplay_guition: github://youkorr/esphome_esp-video/experiments/carplay/guition-test.yaml@codex/portall-guition-wireless-lab
```

3. Vérifie que le bloc `portall:` existant a `usb: false` et que `portall_bt:` contient `id: dongle` et `host_stack: bluedroid`. Si l’identifiant est différent, adapte les deux références à `dongle` dans une copie locale du [paquet](guition-test.yaml) et utilise `!include guition-test.yaml`. Avec `panel_buffers: true`, utilise `ref: codex/portall-direct-buffers` pour l’entrée `mipi_dsi` de `https://github.com/youkorr/lvgl_9.5`, comme dans [l’exemple Guition](../../yaml/portall-guit-10-p4.yaml). La branche `main` de ce pilote impose une mire qui entre en conflit avec Portall, même si `show_test_card: false` est renseigné.
4. Dans ESPHome, valide et compile ta configuration avant installation. Utilise tes paramètres habituels. Les configurations de compilation automatique utilisent des identifiants jetables et ne sont pas destinées à l’installation.

## Essai à l’arrêt

- Laisse la clé Bluetooth sur le Guition. Sur l’iPhone, active Bluetooth et Wi-Fi. Ouvre la fiche ESPHome du **Guition** dans Home Assistant. Il n’y a pas de nouvelle tuile dans le lanceur Portall.
- Vérifie que **CarPlay - clé Bluetooth** indique `portall-hci:ready`. Arrête toute recherche de haut-parleur ou de manette. Appuie sur **CarPlay - rechercher un iPhone**. Le Guition se rend visible pendant trois minutes.
- Sur l'iPhone, ouvre **Réglages → Général → CarPlay → Voitures disponibles** ou **Réglages → Bluetooth**. Choisis le nom Bluetooth déjà configuré sur le Guition.
- Si l’iPhone affiche un code de jumelage, recopie ses six chiffres dans **CarPlay - code de l'iPhone** dans les 25 secondes, zéro initial compris. Le P4 vérifie la correspondance. Confirme sur cet iPhone uniquement. En cas de doute, appuie sur **CarPlay - arrêter**. Une liaison déjà enregistrée peut ne pas demander de code.
- Note **CarPlay - état iAP2** à la fin de l’essai. Pour comparer, attends la fin de la déconnexion puis utilise **CarPlay - comparer avec le test v1**. Le bouton principal propose la session de contrôle v2. Le protocole de liaison reste en version 1 dans les deux cas.

| État après le préfixe `portall-iap2:` | Ce que le panneau a observé |
|---|---|
| `waiting_hci` | La clé ou la pile Bluetooth n’est pas prête, ou un autre appairage est en cours. |
| `discoverable` / `confirm_pairing` | Le panneau attend un iPhone ou la saisie des chiffres. |
| `bt_authenticated` / `paired` | Le jumelage Bluetooth a progressé. L’authentification de l’accessoire reste à faire. |
| `link_timeout` | La détection iAP2 a répondu, mais la synchronisation reste incomplète. |
| `link_bad_frame` / `link_unsupported` | La trame ou la négociation sort des formats que le test accepte. Essaie le bouton v1. |
| `control_timeout` | La liaison est synchronisée. Aucun premier message complet n’a été reçu dans les dix secondes. |
| `auth_required` | L’iPhone a demandé un certificat d’accessoire (0xAA00). L’essai s’arrête ici. |
| `identification_requested` | L’iPhone a demandé la description de l’accessoire (0x1D00). |
| `identification_sent` | La réponse Bluetooth 0x1D01 a été confiée à la pile Bluetooth. L’iPhone dispose de dix secondes pour répondre. |
| `identification_accepted` | L’iPhone a accepté la description (0x1D02). Le Guition attend encore cinq secondes une éventuelle demande. L’authentification de l’accessoire reste distincte. |
| `identification_rejected` | L’iPhone a refusé la description (0x1D03). Les lignes `iAP2 rejected parameter=` indiquent jusqu’à huit numéros de champ, sans leurs valeurs. |
| `identification_timeout` / `identification_repeated` | L’iPhone n’a pas répondu dans le délai ou a renouvelé la demande. Le test n’envoie la description qu’une fois. |
| `identification_unavailable` | Adresse Bluetooth locale indisponible ou taille maximale annoncée par l’iPhone insuffisante. |
| `wifi_requested` / `availability_message` | Une demande Wi-Fi ou un message de disponibilité a été reçu. Aucune session média n'est établie. |
| `control_seen` | Un autre message de contrôle est arrivé. Son identifiant figure dans le journal. |
| `blocked` | L’arrêt de la pile n’a pas pu être confirmé. Redémarre le panneau avant un nouvel essai. |

Pour le diagnostic, partage seulement l’état final et, si disponibles, les lignes `iAP2 peer control version`, `iAP2 first control id`, `iAP2 next control id` et `iAP2 rejected parameter=`. Évite les journaux complets, les codes Bluetooth et les secrets du YAML.

**Retour à la configuration habituelle** — Remets l’entrée Portall d’origine, retire le paquet et recompile. Le test ne supprime pas les associations Bluetooth enregistrées.

## Ce qui a changé depuis la beta.44

[Le premier essai](https://github.com/youkorr/esphome_esp-video/blob/bf1733b3d57c588821caf46c8265d07c2a595e7c/experiments/carplay/IAP2-PROBE.md#L159-L173) avait établi une liaison RFCOMM chiffrée et obtenu une réponse de détection. La beta.44 exigeait un SYN-ACK combiné et un premier message de contrôle complet dans une seule trame. Cette branche accepte aussi les réponses séparées, une confirmation jointe aux données et les messages fragmentés. Les trames entrantes sont limitées à 512 octets et chaque message à 4 096 octets. Le réassemblage conserve uniquement les en-têtes et les numéros de paramètres refusés.

Le [projet ESP-CarPlay](https://github.com/Wireless-TAG-Maker/ESP-CarPlay/blob/v0.1.0/src/iap2_client.cpp#L162-L172) distingue l’identification de l’authentification. Le Guition déclare uniquement le [composant de transport Bluetooth 17](https://github.com/f-io/LIVI/blob/cd10cf07c8ee308870482b16681c5cc9abca4d10/native/crates/iap2-csm/src/messages/identification.rs#L204-L258). Les listes de fonctions optionnelles sont vides. L’acceptation de ce profil minimal dépend de l’iPhone.

- [ESP-CarPlay v0.1.0](https://github.com/Wireless-TAG-Maker/ESP-CarPlay/releases/tag/v0.1.0) a obtenu l’image et le tactile en USB. [Le mode téléphone requiert une identité logicielle](https://github.com/Wireless-TAG-Maker/ESP-CarPlay/blob/v0.1.0/src/CMakeLists.txt#L12-L21).
- [Le retour d’expérience CoreP4X](https://github.com/zhuzhe1983/carplay_esp32_p4x_s31/blob/19caeba41e55172568d0d82a085ba0e29686945f/docs/releases/corep4x-v1.1.0.md#english) concerne une autre carte avec un C6 et une clé CSR8510. [Le mode sans fil propose une session de contrôle v2](https://github.com/zhuzhe1983/carplay_esp32_p4x_s31/blob/19caeba41e55172568d0d82a085ba0e29686945f/main/vendor/iap2_core.c#L212-L233). Les essais sur cette carte ne valident pas le Guition.
- Pour poursuivre après cette mesure, il faudra une identité d’accessoire autorisée pour l’authentification, la négociation du point d’accès Wi-Fi, une session média et le raccordement vidéo, tactile et audio. Le C6 sert déjà à joindre Home Assistant. Le passage en point d’accès peut interrompre cette liaison. Aucun secret d’un autre projet n’a été repris.
