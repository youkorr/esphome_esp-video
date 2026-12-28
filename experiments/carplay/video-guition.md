# Vérifier la vidéo H.264 et le tactile sur le Guition

Cette étape vérifie la partie locale de l’affichage. La vidéo est incluse dans le micrologiciel. Le Guition la décode et dessine le point touché. L’iPhone n’envoie aucune image. Le test fonctionne indépendamment du certificat MFi, du jumelage et du point d’accès facultatif.

## Sur le Guition déjà équipé du test Bluetooth

1. Sauvegarder le YAML qui fonctionne. Vérifier que le Guition utilise la branche `codex/portall-guition-wireless-lab` pour `portall`, `portall_bt` et `portall_carplay`, avec `refresh: 0s`. Le test existant doit déclarer `id: carplay_lab`. L’écran doit être le Guition 800 × 1280 en RGB565, avec `panel_buffers: true`, trois tampons MIPI, le tactile et `usb: false`.
2. Dans le bloc `packages:` existant, ajouter cette seule ligne avec deux espaces devant `carplay_video`. Garder toutes les autres lignes, y compris `carplay_guition`. Ne pas créer un deuxième bloc `packages:`.

```yaml
  carplay_video: github://youkorr/esphome_esp-video/experiments/carplay/video-guition.yaml@codex/portall-guition-wireless-lab
```

3. Valider, compiler puis installer depuis ESPHome. L’extension Portall ne change pas. Le test ne crée aucun réseau et n’ouvre aucun port supplémentaire.
4. Laisser Portall afficher le tableau de bord. Sur un autre écran, ouvrir la fiche ESPHome du Guition dans Home Assistant et appuyer sur **Guition - tester la vidéo H264**. Éviter les essais Bluetooth pendant la lecture. Si une recherche est en cours, utiliser d’abord **CarPlay - arrêter**.
5. Pendant les douze secondes de lecture, toucher les rectangles colorés au centre du Guition. Un cercle blanc doit suivre le doigt. La barre du bas devient verte. Le tableau de bord doit revenir seul. **CarPlay - arrêter** peut interrompre ce test à tout moment.
6. Relever **Guition - résultat vidéo** et préciser si le repère bougeait, si le cercle suivait le doigt et si le tableau de bord est revenu. Aucun code ni journal complet n’est nécessaire.

| Résultat | Interprétation |
| --- | --- |
| `video_et_tactile` | Le décodeur a fourni au moins une boucle et le pilote a accepté une image avec le repère tactile. Vérifier visuellement l’écran. |
| `video_sans_appui` | La boucle a été présentée sans appui détecté dans le cadre. |
| `attente_portall` | Vérifier l’affichage Portall, le rétroéclairage et le pilote MIPI à trois tampons. Relâcher le doigt avant de lancer le test. |
| `bluetooth_occupe` | Une opération iAP2 est en cours. |
| `retour_portall` | Le tactile reste isolé jusqu’au premier affichage complet de Portall. Si cet état persiste, vérifier la liaison du panneau avec l’extension et relancer l’envoi du tableau de bord. |
| `interrompu` | Arrêt demandé, mise en veille ou perte de la connexion à Portall. |
| Autre erreur | Relever la valeur exacte du diagnostic. |

**Retour à la configuration précédente** — Retirer la ligne `carplay_video`, recompiler et réinstaller. Le simple retrait de la ligne ne change pas le micrologiciel déjà installé.

## Développement

Le test est désactivé par défaut. Il ajoute le décodeur logiciel Espressif `esp_h264` 1.5.2 et augmente de 12 Kio la pile de la tâche de décodage de Portall. La mire originale contient 16 images H.264 Baseline à 8 images/s en 320 × 192, dont une image clé. Le décodeur restitue du I420. Le P4 convertit les couleurs en RGB565, agrandit l’image à 640 × 384 et dessine dans les tampons synchronisés du pilote MIPI. La cadence est une cible, pas une mesure de performance du Guition.

Le test suspend l’envoi normal de Portall avec le signal de veille du protocole existant, sans modifier l’état physique du rétroéclairage. La reprise demande une image complète. Le tactile garde la fin d’un geste commencé pendant la mire. Aucun décodeur n’est exposé au réseau. La projection CarPlay demande encore une authentification d’accessoire autorisée et une session réseau avec le téléphone.

Depuis la racine du dépôt, ces commandes vérifient la géométrie, les couleurs, la gestion des gestes et la reprise sur ordinateur.

```sh
g++ -std=c++17 -Wall -Wextra -Werror experiments/carplay/test_video.cpp -o /tmp/guition-video
/tmp/guition-video
```

La commande `python3 experiments/carplay/make_video_fixture.py` permet de régénérer la mire avec FFmpeg, libx264 et DejaVu Sans. Ces outils ne sont pas nécessaires pour compiler le micrologiciel.
