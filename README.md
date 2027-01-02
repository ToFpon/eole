# Éole

Your Xiaomi robot vacuum, controlled on your local network, with its map — in GTK4 / libadwaita.

![Éole](site/img/dark.png)

- **Control, locally** (miIO protocol, with the vacuum's token — no cloud for the commands): state, battery, clean,
  pause or stop, back to the dock, locate; suction, mop water flow, child lock, voice volume; the dock (empty the dust bin,
  wash and dry the mop, and stop them); upkeep of brushes, filter and mop.
- **Map and rooms**: the vacuum only hands its map to your Xiaomi account, so Éole fetches it on request and keeps
  every map on your computer (the password is never kept). Clean chosen rooms or drawn zones; per-room settings
  saved in the vacuum; live position and cleaning path while it cleans; zoom and move around.
- **Map editor**: rename, merge and split rooms; virtual walls, no-go zones, no-mop zones.
- **When it gets stuck**, Éole tells you why, what to do, in which room and since when — even once the vacuum itself has
  given up and forgotten about it.
- **In the background** with an icon in the top bar, notifications (cleaning finished, help needed), and voice commands
  with [Mentor](https://github.com/ToFpon/mentor).

**Supported:** Xiaomi Robot Vacuum X20+ (`xiaomi.vacuum.c102gl`). Other models are added one by one, with their
owners: [open an issue](https://github.com/ToFpon/Eole/issues) with your model.

Website: https://tofmicro.pages-perso.free.fr/Eole/

## Install

> [!IMPORTANT]
> **Éole needs your vacuum's token** (32 characters): get it once with
> [Xiaomi Cloud Tokens Extractor](https://github.com/PiotrMachowski/Xiaomi-cloud-tokens-extractor), then paste its
> output in Éole — name, address, token and model are filled in.

Ubuntu 24.04 / 26.04 / 26.10, Zorin OS 18, Linux Mint 22:

```sh
sudo add-apt-repository ppa:nourpon/eole
sudo apt update && sudo apt install eole
```

Other Debian-based distributions (Debian 13…): the .deb of the GitHub Releases, `sudo apt install ./eole_*_all.deb`.

From the sources: `bin/eole` (needs python3-gi, GTK 4.14, libadwaita 1.5, python3-cryptography).

Coming from Euryclée (up to 0.10, where the vacuum used to live): at its first start, Éole takes over your vacuum,
your Xiaomi session and your saved maps.

## Credits

Xiaomi account login, map format and map edits adapted from
[dreame-vacuum](https://github.com/Tasshack/dreame-vacuum) (Tasshack, MIT), rewritten. The name: Aeolus, keeper of
the winds, on whose floating island Odysseus lands.

## License

GPL-3.0-or-later.

---

# Éole (français)

Votre aspirateur robot Xiaomi piloté sur votre réseau local, avec sa carte — en GTK4 / libadwaita.

![Éole](docs/captures/aspirateur.png)

- **Pilotage en local** (protocole miIO, avec le token de l'aspirateur — aucun cloud pour les commandes) : état,
  batterie, nettoyer, pause ou arrêt, retour à la base, localiser ; aspiration, débit d'eau, verrouillage enfant, volume de la
  voix ; la station (vider le bac, laver et sécher la serpillière, et les arrêter) ; entretien des brosses, du filtre
  et de la serpillière.
- **Carte et pièces** : l'aspirateur ne donne sa carte qu'à votre compte Xiaomi ; Éole la demande quand vous le voulez
  et garde chaque carte sur votre ordinateur (le mot de passe n'est jamais gardé). Nettoyer les pièces choisies ou des
  zones tracées ; réglages par pièce enregistrés dans l'aspirateur ; position et tracé en direct pendant le
  nettoyage ; zoom et déplacement.

![Carte](docs/captures/carte.png)

- **Éditeur de carte** : renommer, fusionner et diviser les pièces ; murs virtuels, zones interdites, zones sans
  lavage.

![Éditeur](docs/captures/editeur.png)

- **Quand il se coince**, Éole dit pourquoi, quoi faire, dans quelle pièce et depuis quand — même quand l'aspirateur, lui,
  a renoncé et l'a oublié.
- **En arrière-plan** avec son icône dans la barre du haut, des notifications (nettoyage terminé, besoin d'aide), et les
  commandes vocales de [Mentor](https://github.com/ToFpon/mentor).

**Pris en charge :** Xiaomi Robot Vacuum X20+ (`xiaomi.vacuum.c102gl`). Les autres modèles s'ajoutent un par un, avec
leurs propriétaires : [ouvrez une demande](https://github.com/ToFpon/Eole/issues) avec votre modèle.

## Installation

> [!IMPORTANT]
> **Éole a besoin du token de votre aspirateur** (32 caractères) : récupérez-le une fois avec
> [Xiaomi Cloud Tokens Extractor](https://github.com/PiotrMachowski/Xiaomi-cloud-tokens-extractor), puis collez sa
> sortie dans Éole — nom, adresse, token et modèle sont remplis tout seuls.

Ubuntu 24.04 / 26.04 / 26.10, Zorin OS 18, Linux Mint 22 :

```sh
sudo add-apt-repository ppa:nourpon/eole
sudo apt update && sudo apt install eole
```

Autres distributions basées sur Debian (Debian 13…) : le .deb des Releases de GitHub,
`sudo apt install ./eole_*_all.deb`.

Depuis les sources : `bin/eole` (python3-gi, GTK 4.14, libadwaita 1.5, python3-cryptography).

Vous venez d'Euryclée (jusqu'à la 0.10, où vivait l'aspirateur) : au premier lancement, Éole reprend votre
aspirateur, votre session Xiaomi et vos cartes sauvegardées.

## Remerciements

Connexion au compte Xiaomi, format et modifications de la carte adaptés de
[dreame-vacuum](https://github.com/Tasshack/dreame-vacuum) (Tasshack, MIT), réécrits. Le nom : Éole, le maître des
vents, sur l'île flottante duquel aborde Ulysse.

## Licence

GPL-3.0 ou plus récente.
