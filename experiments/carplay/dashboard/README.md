# CarPlay sur le Guition · Page de contrôle Portall

Cette carte Home Assistant permet de piloter le test Bluetooth et iAP2 depuis le Guition. L’extension Portall affiche la page et transmet les touches. **Elle ne projette pas l’interface de l’iPhone.** Si le dernier état est `auth_required`, le Guition a terminé son test. Une nouvelle saisie ne fournira pas le certificat MFi demandé par l’iPhone.

## Avant de commencer

Le panneau doit déjà disposer des deux modes de jumelage de la branche `codex/portall-guition-wireless-lab`. Vérifiez que sa fiche ESPHome dans Home Assistant affiche les boutons « CarPlay - rechercher un iPhone », « CarPlay - jumelage par saisie » et « CarPlay - arrêter », le champ « CarPlay - code de l’iPhone », ainsi que les deux capteurs iAP2 et Bluetooth HCI.

Si ces entités sont présentes, **gardez le YAML ESPHome et le micrologiciel actuels**. La carte fonctionne avec des composants Home Assistant standard et un module JavaScript local, sans HACS. Elle nécessite la connexion de Portall à Home Assistant.

## 1. Charger la carte dans Home Assistant

1. Copiez [portall-carplay.js](www/portall-carplay.js) dans le dossier `/config/www/` de Home Assistant. Créez ce dossier si nécessaire. Si vous venez de créer `www` pour la première fois, redémarrez Home Assistant pour activer `/local/`.
2. Dans votre profil Home Assistant, activez le mode avancé si les ressources ne sont pas visibles. Avec un compte administrateur, allez dans **Paramètres → Tableaux de bord → ⋮ → Ressources → Ajouter une ressource**.
3. Choisissez **Module JavaScript** et indiquez `/local/portall-carplay.js?v=1`. Enregistrez puis rechargez le navigateur. Si vos ressources sont gérées en YAML, ajoutez cette URL avec le type `module` dans les ressources Lovelace existantes.

## 2. Ajouter la vue CarPlay

Ouvrez le tableau de bord déjà utilisé sur le Guition. Passez en modification, ajoutez une **nouvelle vue**, donnez-lui le titre **CarPlay**, le chemin **carplay** et choisissez **Panneau (1 carte)**. Dans cette vue, ajoutez une carte **Manuelle** avec ces deux lignes.

```yaml
type: custom:portall-carplay
device: portall_guit_10_p4
```

Enregistrez. Si votre tableau de bord est géré en YAML, vous pouvez plutôt ajouter la vue suivante comme nouvel élément dans sa liste `views`. Le fichier `vue-carplay.yaml` de l’archive contient la vue seule. Ne remplacez pas tout le tableau de bord.

```yaml
- title: CarPlay
  path: carplay
  icon: mdi:car-connected
  type: panel
  cards:
    - type: custom:portall-carplay
      device: portall_guit_10_p4
```

Ouvrez la nouvelle vue et vérifiez que le dernier état en bas de page correspond à celui du capteur « CarPlay - état iAP2 ». L’ouverture seule ne lance aucun jumelage.

## 3. Afficher la page sur le Guition

Si le Guition ouvre déjà ce tableau de bord, touchez l’onglet CarPlay. Pour une tuile dans le lanceur Portall, ajoutez l’élément suivant à la liste `links` du lanceur dédié au Guition, ou à la liste partagée si tous les panneaux doivent y avoir accès.

```yaml
- name: CarPlay
  url: http://homeassistant:8123/lovelace/carplay
  icon: "🚗"
  description: Jumelage iPhone
```

**Adaptez l’adresse.** Conservez le protocole, l’hôte et le port utilisés par le lien Home Assistant qui fonctionne dans Portall. Utilisez ensuite le chemin exact de la nouvelle vue. Par exemple, si le lien actuel se termine par `/dashboard-maison/0`, la nouvelle adresse doit se terminer par `/dashboard-maison/carplay`. Gardez le jeton sur le lien Home Assistant existant. Ne placez aucun jeton dans le JavaScript, l’URL ou les fichiers de la carte.

Enregistrez les options et redémarrez l’extension Portall si nécessaire. Utilisez le geste habituel pour revenir au lanceur, par défaut un appui long dans le coin supérieur gauche. En mode kiosque, gardez la vue dans le tableau de bord autorisé et utilisez la navigation déjà configurée.

## 4. Utiliser l’écran à l’arrêt

- **Jumeler** lance la demande de saisie. Choisissez le Guition sur l’iPhone dans Réglages → Bluetooth. Si les six chiffres apparaissent, saisissez-les sur le pavé du Guition, zéro initial compris, puis touchez **Valider**. La limite du micrologiciel est de 25 secondes. Le compteur à l’écran est indicatif, car le capteur remonte environ une fois par seconde.
- **Rechercher** utilise la méthode habituelle pour un appareil déjà associé. Si une comparaison est demandée, vérifiez le code sur votre iPhone et suivez les instructions du Guition.
- **Arrêter** interrompt la recherche en cours. Aucun bouton de cette page n’efface les appareils associés.
- **Certificat MFi requis** indique que le test s’est arrêté à la demande d’authentification de l’accessoire. Le Guition ne transmet aucun mot de passe Wi-Fi et ne démarre pas de session CarPlay multimédia.

Le pavé masque les chiffres et ne les envoie à Home Assistant qu’après validation explicite. La carte ne les enregistre pas dans le stockage du navigateur. Les permissions et journaux de Home Assistant restent ceux de votre installation. Utilisez un réseau de confiance et n’envoyez jamais de code dans un journal partagé.

## Si une entité manque

La carte recherche les entités ESPHome de l’appareil indiqué. Avec un seul Guition, vous pouvez retirer la ligne `device` pour une recherche automatique. Si plusieurs panneaux correspondent, la carte bloque les commandes. Dans **Paramètres → Appareils et services → ESPHome**, ouvrez le Guition et vérifiez les identifiants des entités et les droits du compte utilisé par Portall. Si vous avez renommé des entités, vous pouvez fournir leurs identifiants exacts dans la carte manuelle. Les noms ci-dessous sont des exemples.

```yaml
type: custom:portall-carplay
device: portall_guit_10_p4
entities:
  etat: sensor.portall_guit_10_p4_carplay_etat_iap2
  bluetooth: sensor.portall_guit_10_p4_portall_bluetooth_hci
  jumeler: button.portall_guit_10_p4_carplay_jumelage_par_saisie
  rechercher: button.portall_guit_10_p4_carplay_rechercher_un_iphone
  arreter: button.portall_guit_10_p4_carplay_arreter
  code: text.portall_guit_10_p4_carplay_code_de_l_iphone
```

Si Home Assistant affiche « Custom element doesn't exist », vérifiez que le navigateur ouvre bien `/local/portall-carplay.js?v=1` depuis la même adresse Home Assistant et que le type de ressource est correct. Rechargez la page du Guition.

Pour retirer la page, supprimez uniquement sa tuile, sa vue, sa ressource et le fichier JavaScript. Le micrologiciel et les appareils jumelés restent intacts.
