# Éole — notes de travail

Aspirateurs robots Xiaomi pilotés EN LOCAL, avec leur carte, en GTK4 / libadwaita, en Python, dans la famille
d'Odysseus, Ithaca, Nausicaa, Calypso, Télémaque, Sirène, Argos, Éos, Phémios, Euryclée, Mentor et Moly (même
ossature : i18n, réglages, fonctionnalités, vrais dialogues, tests, paquet ; reprise de Moly). Né de l'onglet
« Aspirateur » d'Euryclée (jusqu'à Euryclée 0.10), détaché à la demande de Tof pour être publié à part. Nom (choix
de Tof) : Éole, le maître des vents, sur l'île flottante duquel abordent Ulysse et ses compagnons.

## Règles

- Répondre à Tof en français, tutoiement, avis francs. Messages de commit en français.
- Dossiers des dépôts chez Tof (la casse compte) : ~/argos, ~/Calypso, ~/Ithaca, ~/Nausicaa, ~/Odysseus, ~/Sirene,
  ~/Telemaque, ~/Eos, ~/Phemios, ~/tuya-dash, ~/mentor, ~/Moly, ~/eole (cloné par `git clone
  https://github.com/ToFpon/eole ~/eole`). Toujours donner les commandes complètes, `git pull` compris.
- Cible : Zorin OS 18.1 (Ubuntu 24.04, GNOME 46, X11, GTK 4.14, libadwaita 1.5, Python 3.12). Pas d'API plus
  récente (pas d'Adw.Dialog, Adw.AlertDialog, Adw.ButtonRow, Adw.Spinner…). Paquets apt seulement.
- Travail directement sur main. Publier seulement sur « on publie ».
- Le `python3` du bac à sable n'a pas `gi` : utiliser `python3.12`.
- Tout texte visible passe par `tr()` / `ntr()`. Après modification : `python3 tools/update-pot.py`, compléter
  `data/locale/en.po` et `de.po`, puis `msgfmt -c --statistics` et `msgcmp`.
- Dialogues : de vraies fenêtres (`common.AlertDialog`, `common.DialogWindow`, `Adw.PreferencesWindow`,
  `Adw.AboutWindow`). Thème du système : `data/base.css` ne fait que de la mise en page ; seules couleurs fixes, celles
  de la carte (pièces, tracé, zones, murs : cairo).
- Fonctionnalités dans `eole/features.py` (background, notify), consultées au moment de l'usage.
- Toute fonction passée à `idle_add` / `timeout_add` renvoie False (sauf répétition voulue).
- SECRETS : le token de l'aspirateur (xiaomi.json) et la session Xiaomi (xiaomi-cloud.json) : fichiers privés 0600,
  jamais dans le dépôt ni dans un test (fake_miio = faux token). Le mot de passe Xiaomi n'est JAMAIS gardé. Les
  cartes de Tof (uploads) ne vont dans aucun dépôt.
- Publié pour d'autres (choix de Tof) : un modèle de plus seulement avec son propriétaire (essais chez lui),
  marche à suivre en tête de `backend/models.py`.

## Architecture

- `app.py` : `EoleApp` (instance unique). Arrière-plan (fonctionnalité `background`) : icône de la barre
  (`tray.py`, repris d'Euryclée / Sirène : état du 1er aspirateur, Nettoyer, Retour à la base, Afficher, Quitter),
  fermer = CACHER s'il y a une barre (`window_closing`, `hold()`), `--background` (ouverture de session,
  `autostart.py`, PAS coché d'office). Reprise d'Euryclée au premier lancement (`settings["imported_euryclee"]`,
  une seule fois) : `backend/store.import_from_euryclee` COPIE xiaomi.json, xiaomi-cloud.json et les cartes
  (~/.config/euryclee, ~/.local/share/euryclee/maps) si Éole n'a encore aucun aspirateur ; toast « Aspirateur repris
  d'Euryclée ». Testé : `test_store`.
- `control.py` : D-Bus pour Mentor, MÊMES méthodes que celles d'Euryclée (Describe → {"vacuums": […]}, Vacuum,
  VacuumRooms, ShowWindow) sur `io.github.eole.Eole`, objet `/io/github/eole/Eole/Control`, interface
  `io.github.eole.Control`. Testé : `commandes_mentor` d'ui_smoke (vrai bus sous dbus-run-session).
- `ui/window.py` : en-tête (+ = ajouter un aspirateur, menu), Gtk.Stack « empty » (Adw.StatusPage « Aucun
  aspirateur », modèles pris en charge) / « vacuums » (`VacuumPage`) ; `vacuum_changed` (appelé par
  `VacuumPage._apply` à chaque lecture, avec l'événement de `Follow.feed`) : icône de la barre + notifications
  (`ui/notify.py` repris d'Euryclée, `test_notify`), fonctionnalité `notify` — « a besoin d'aide » / « est arrêté hors
  de sa base » TOUJOURS, urgente, 8 s après (`HELP_DELAY_MS` : il se dégage souvent seul, et la carte dit entre-temps
  où il est), une seule, retirée quand il repart ou rentre ; « Nettoyage terminé » / « est revenu sur sa base, le
  nettoyage avait été interrompu » seulement si la fenêtre n'est pas au premier plan.
- FINI, OU ARRÊTÉ EN ROUTE ? (`backend/follow.py`, sans GTK ; vu chez Tof le 24/12/2026 : robot coincé par un obstacle
  pendant son absence, Éole annonçait « Nettoyage terminé, revenu sur sa base », et Xiaomi Home « terminé » aussi).
  Cause (déduite du code et de la spécification, à confirmer par son journal) : coincé, le robot dit « Erreur » (4), puis
  RENONCE au bout de quelques minutes et se met « En attente » (2) là où il est, en oubliant sa panne ; Éole prenait 2
  pour un retour (rejoué ici contre le faux robot : la 1.1.2 l'annonce). C'est la CHARGE (3.2 : 1 en charge, 2 non, 5 y retourne ;
  3 chargé chez Dreame) qui dit s'il est chez lui : `on_base` → vrai, faux, ou None (inconnue, ou batterie ≥ 95 % : au
  repos sur sa base, il ne charge peut-être plus) ; dans le doute, rien n'est affirmé. `Follow` garde la raison et l'heure
  (`trouble`, 0 = heure inconnue : Éole fermé ou PC en veille, on n'en invente pas) jusqu'à ce qu'il reparte ou rentre ;
  `away` = 60 s en attente hors de sa base. Pièces choisies décochées seulement si c'est vraiment fini (« done »).
  Écran (`VacuumCard.show_state`) : panne en clair et en rouge, que faire, « Dans « Cuisine » · Depuis 15:42 » (pièce =
  dernière position reçue PENDANT cette sortie, `MapSection.located`), robot cerclé de rouge sur la carte.
  `ui/faults.py` : numéro (2.2) → texte ; numéros de dreame-vacuum (Tasshack), textes à nous.
  Même règle dans dreame-vacuum (`docked` : 3.2 = 1 ou 3), dont le robot se dit « Idle » aussi CHARGÉ SUR SA BASE.
  Pas d'aspirateur ici : À VALIDER CHEZ TOF. `~/.local/share/eole/journal.txt` note chaque changement d'état (sans
  secret) : le demander quand Éole raconte mal. PISTES, lues seulement pour lui, sens chez Dreame : 4.17 « resume »
  (batterie trop faible, il reprendra après recharge), 4.30 « cancel » (annulé), 4.18 « faults ».
  Testé : `test_follow`, `arrete_en_route` d'ui_smoke (échouent sur la 1.1.2) ; capture `--stuck[=PANNE] --map --live`.
- COHÉRENCE (cinq points de Tof, 29/12/2026 ; `coherence` d'ui_smoke, `test_follow`). Ses mots : une pause et un arrêt, « subtil mais
  important ». Tout repose sur la TÂCHE du robot (4.7, `follow.pending` ; None : il ne la dit pas), pas sur son seul état.
  - Rentré ≠ fini : tâche en cours sur la base (serpillière à laver, recharge) → pas d'événement, « Le nettoyage n'est pas fini ».
  - PAUSE = 2.2 (« Reprendre » continue) ; ARRÊTER = 4.2 stop-clean, la tâche est abandonnée (le « stop » de dreame-vacuum ; avant,
    Éole ne savait PAS arrêter, et « Arrêter » du lavage mettait en pause). `vacuum.main_action` (Nettoyer / Pause / Reprendre),
    `stop_action` (nettoyage, retour, lavage, séchage 2.9, vidage 2.2 ; l'infobulle dit lequel), aussi dans l'icône de la barre. Retour
    mis en pause (`Follow.returning`) : « Reprendre » le fait rentrer. Arrêté d'ici (`Follow.halt` / `go`) : ni « terminé »,
    ni « a besoin d'aide ». Mentor : « stop » reste une pause. VALIDÉ chez Tof sur son X20+ (« c'est nickel », 29/12/2026).
  - Nettoyage en cours (`vacuum.busy`) : pièces et zones refusées, ET DIT (`MapSection.locked`, `tell_locked`) ; permis en pause,
    et sur la base. VacuumRooms de Mentor refusé aussi (avant : il remplaçait le nettoyage en cours).
  - Tracé : montré pendant le nettoyage, puis seulement dans son mode (`path_kind`, réglage `path_kinds`).
  - Carte et réglages des pièces relus à l'ouverture et quand la fenêtre revient (`MapSection.opened`, 60 s au moins entre deux),
    sans message ; UNE sauvegarde « .auto » par robot. Zones tracées, ligne de division, changements en attente : gardés.
- DEUX COLONNES (demande de Tof, capture à l'appui) : fenêtre ≥ `window.WIDE_SP` (1000 sp, Adw.Breakpoint →
  `MainWindow._set_wide` → `VacuumPage.set_wide` → `VacuumCard.set_wide`) — état et commandes au-dessus (en-tête
  image À CÔTÉ du nom, les quatre boutons sur une ligne), puis `map_row` horizontal : la carte (`MapSection`) à gauche,
  `MapSection.side` à droite (440 px : liste du mode — pièces, zones, modifier, interdits — et son bouton), qui
  COMMENCE À LA HAUTEUR DE LA CARTE (retour de Tof : en haut de la fenêtre, elle flottait) : marge du haut =
  position du cadre de la carte dans `MapSection` (`VacuumCard.align_side`, refaite au « resize » de la vue et à
  `set_map`), carte plus haute (`MapView.set_tall` : 600 px au plus), Adw.Clamp à 1280 ; réglages, station, entretien
  dessous. Étroite : tout empilé comme avant (liste sous la carte). Liste dans un Adw.Clamp (`side_clamp`) de
  SIDE_WIDTH : retour de Tof, la carte rétrécissait en « Modifier » (un peu) et « Interdits » (beaucoup) — la liste
  imposait sa largeur MINIMALE : boutons Mur / Zone interdite / Sans lavage en bout de titre (maintenant sur une ligne
  « Tracer » de la liste) et « Annuler les changements » + « Enregistrer dans l'aspirateur » côte à côte (FlowBox :
  l'un sous l'autre si la place manque) ; « Fusionner avec » coupe les noms longs. Tout nouveau widget de la liste
  doit tenir dans 440 px. Testé : `deux_colonnes` d'ui_smoke (vrai point de rupture, liste alignée à 0 px, carte et
  liste de même largeur dans les quatre modes — boutons d'enregistrement affichés, nom de pièce très long —, retour
  en une colonne ; échoue sur l'ancien code : carte 609 au lieu de 645, liste 487).
  Titre « Carte et pièces » + actualiser / menu sur la LIGNE DES MODES en deux colonnes (demande de Tof : une ligne
  de gagnée) : `MapSection.header_row` (Gtk.CenterBox : titre | modes | `tools`), `_place_header` déplace `tools`
  entre l'en-tête du groupe et cette ligne et cache le groupe ; une colonne ou pas de carte : comme avant.
  RÈGLE (vu chez Tof : « AdwToolbarView exceeds MainWindow width: requested 1078 px, 1058 px available » en passant
  d'une disposition à l'autre) : en deux colonnes, la largeur MINIMALE de la page doit rester sous WIDE_SP, toutes
  langues et texte agrandi compris. D'où : `HeaderRow` (Gtk.Box, pas Gtk.CenterBox, qui réservait à droite la
  largeur du titre), liste sans largeur imposée (440 px AU PLUS par son Adw.Clamp), quatre boutons par ligne s'il y
  a la place mais pas imposés (allemand : 1024 px), et Adw.Clamp de la page avec seuil = maximum en deux colonnes
  (sinon sa largeur intermédiaire suivait le minimum du contenu, qui change d'un mode à l'autre). Testé dans
  `deux_colonnes` : largeur minimale mesurée à 100 % et 125 % (gtk-xft-dpi), fenêtre juste au-dessus du seuil sans
  avertissement (échoue sur l'ancien code : 1027 px en français, 1048 en allemand).
- `ui/preferences.py` : Général (style, langue, lancement à l'ouverture de session), Aspirateurs (liste, Ajouter…,
  Retirer), Fonctionnalités.
- `backend/models.py` : un dictionnaire par modèle (spécification MIoT, états, station, `map`, `map_iv`, `label`) —
  `MODELS`, `label`, `supported` ; `dreame_map.MODEL_IV` en est tiré. Ajouter un modèle : voir son docstring.
- `backend/store.py` : fichiers privés (`write_private` : nom caché, fsync, os.replace), `config_dir` ~/.config/eole,
  `data_dir` ~/.local/share/eole.

## L'aspirateur (repris d'Euryclée, avec ce qui y a été appris et validé chez Tof)

- Aspirateur robot Xiaomi EN LOCAL (demande de Tof : son X20+, `xiaomi.vacuum.c102gl`, idée venue de
  sergey-brutsky/mi-home, en C# : rien repris, protocole réécrit) : `backend/miio.py` = protocole miIO (UDP 54321,
  hello 0x2131 + 0xFF, AES-128-CBC clé MD5(token) / IV MD5(clé + token), somme MD5 ; MIoT get_properties par
  15 au plus, set_properties, action ; token faux = SILENCE, pas d'erreur → « Injoignable »). `backend/models.py` :
  spécification MIoT du X20+ (miot-spec.org, lue le 01/12/2026 : statut 2.1, défaut 2.2, aspiration 2.3, pile 3.1,
  durée 4.2, serpillière 4.5, verrouillage 4.27, brosses 9.2 / 10.2, filtre 11.1, mop 18.1, totaux 12.2 / 12.3 ;
  actions nettoyer 2.1 (reprend aussi), pause 2.2 (stop-sweeping = PAUSE, vu chez Tof), base 3.1, localiser 7.1, vider 2.4, laver 2.6, sécher 2.8).
  Station (demande de Tof) : le bouton « Lancer » devient « Arrêter » pendant l'action (`X20["station"]`,
  `station_button` / `station_action`, d'après le statut) — séchage (8) → stop-dry 2.9, seul arrêt propre de la
  spécification ; lavage (9 / 10, bouton « Pause ») et vidage (22) → stop-sweeping 2.2 (lavage : statut 21 « WashingMopPause »,
  bouton « Reprendre » = laver 2.6). Séchage VALIDÉ chez Tof ;
  lavage / vidage pas encore essayés (Xiaomi Home a un bouton « Arrêter le lavage de la serpillière »).
  Fichier `xiaomi.json` privé (0600, token = SECRET ; « Retirer » dans les Préférences), `VacuumLink` (fil : relecture 5 s en
  nettoyage, 20 s sinon, commandes une à une). `ui/vacuum.py` : page des aspirateurs (`VacuumPage`, une carte par aspirateur), Préférences →
  Aspirateurs (Ajouter… : sortie de « Xiaomi Cloud Tokens Extractor » collée, champs vérifiés ;
  Retirer). Carte et pièces : voir plus bas. Tests : `tests/fake_miio.py` (vrai
  protocole, faux token), `test_vacuum`, étape `aspirateur` d'ui_smoke ; captures `tools/screenshot.py` ; `EOLE_MIIO_PORT`.
  Pas d'aspirateur ici ; VALIDÉ chez Tof sur son vrai X20+ (0.3.0).
- CARTE de l'aspirateur et nettoyage par pièce (demande de Tof, « le beurre et l'argent du beurre » ; X20+ = un
  Dreame) : en local, `map-req` (6.1) renvoie des champs VIDES (vu chez Tof, `tools/vacuum_map.py`) — la carte passe
  par le cloud de XIAOMI, deuxième exception au « tout en local », seulement à la demande (bouton « Actualiser » /
  « Se connecter… »). Repris de dreame-vacuum (Tasshack, MIT : crédité À propos, README, debian/copyright), réécrit
  sans requests / pycryptodome : `backend/xiaomi_cloud.py` (connexion account.xiaomi.com en 3 étapes, code de
  vérification par SMS / courriel, captcha ; appels https://de.api.io.mi.com/app chiffrés en RC4 maison ; session
  gardée dans xiaomi-cloud.json 0600, JAMAIS le mot de passe), `backend/vacuum_maps.py` (l'aspirateur dépose sa carte
  sur demande locale, nom du fichier = propriété 6.3 lue au cloud, get_interim_file_url, téléchargement ; CHAQUE carte
  sauvegardée dans ~/.local/share/eole/maps/carte-*.json, 0600 ; la dernière est relue au démarrage : le nettoyage
  par pièce marche sans le cloud), `backend/dreame_map.py` (base64 « _ - », AES-256-CBC clé = sha256(clé du nom du
  fichier)[:32], IV = clé du MODÈLE tirée de la table DEVICE_INFO de dreame-vacuum, zlib ; en-tête 27 octets, cases,
  JSON). PIÈGE vu sur la vraie carte de Tof : robot sur sa base, image du moment TOUTE à 0 ; la carte enregistrée
  est dans « rism » (base64 + zlib, sans chiffrement) avec « seg_inf » (noms en base64 : C, WC, Ch1, Entrée, SDB…) ;
  réglages par pièce de l'appli dans « cleanset » ({id: [aspiration, eau, passages, ordre, mode, ?]}) — décodé
  grâce à une capture de Xiaomi Home chez Tof (pièce C = [2, 4, 2, 1, 2, 0] : Fort, eau « Niveau 3 », 2 passages,
  1re, « Aspiration et lavage ») : aspiration 0-3 = Silencieux / Standard / Fort / Turbo, eau 2-4 = Niveau 1-3 (à
  confirmer), mode 2 = aspiration et lavage ; X20+ : 2 PASSAGES AU PLUS (Xiaomi Home n'en propose pas 3).
  Réglages par pièce dans les DEUX SENS (demande de Tof) : dépliée, chaque pièce montre mode (Aspiration / Lavage /
  Aspiration et lavage), aspiration, « Sortie d'eau pour le lavage » Niveau 1-3 (cachée en aspiration seule),
  passages 1-2 ; un changement est ENREGISTRÉ dans l'aspirateur 1 s après le dernier (`MapSection._setting`), action
  locale 6.2 « update-map » + {"customeClean": [[pièce, aspiration, eau, passages, mode, …]]} — la forme envoyée n'a
  PAS l'ordre (dreame-vacuum MapEditor.cleanset), valeurs inconnues gardées (`dreame_map.room_settings` /
  `set_room_setting` / `cleanset_params`). Avec « customeClean » actif, le robot suit SES réglages même si le
  nettoyage par pièce en envoie d'autres : c'est pour ça qu'on les enregistre. La carte sauvegardée garde les anciens
  jusqu'à la prochaine actualisation (↻). Cases v1 : id de
  pièce = p & 0x3F, mur = p >> 7 ; retournées verticalement pour l'image (sens VALIDÉ chez Tof). Nettoyage par
  pièce LOCAL : action 4.1, [{piid 1: 18}, {piid 10: {"selects": [[pièce, passages, aspiration, eau, ordre]]}}].
  `ui/vacuum_map.py` : `MapView` (cairo, clic = pièce choisie), `MapSection` (pièces dans l'ordre de l'appli,
  aspiration / passages par pièce pour ce lancement, « Nettoyer N pièces », sauvegardes, déconnexion ; VALIDÉ chez
  Tof : le WC lancé comme depuis Xiaomi Home ; pièces lancées DÉCOCHÉES toutes seules quand le robot a fini et est
  rentré (`job_over`) ; choisies = couleur saturée et assombrie
  (`dreame_map.vivid`), les autres presque effacées (`faded`) — demande de Tof, l'écart doit sauter aux yeux),
  `LoginDialog`. ZONES (demande de Tof) : bouton Pièces / Zones au-dessus de la carte ; en mode Zones, glisser =
  rectangle (`MapView._drag_*`, 30 cm au moins : `dreame_map.MIN_ZONE_MM`, 10 au plus), liste « Zone N · l × h m » avec
  corbeille, aspiration, débit d'eau et passages communs — débit (demande de Tof) = ligne « Débit d'eau de la
  serpillière » (Faible / Moyen / Élevé) proposée d'après le réglage général tant qu'on n'y touche pas, envoyée +1
  comme le cleanset (`default_water` = choix + 2 ; avant : valeur la plus courante du cleanset, à défaut mop_mode SANS
  décalage, rien de montré), cachée sans serpillière ; action 4.1 statut 19 +
  {"areas": [[x1, y1, x2, y2 en mm, passages, aspiration, eau]]} (`zone_clean_params`, `image_to_mm` = inverse de
  `to_image`) ; zones effacées toutes seules à la fin comme les pièces ; zones oubliées si la carte change de cadre.
  VALIDÉ chez Tof (« plus précis qu'avec les doigts »). Réglages par pièce dans les deux sens VALIDÉS chez Tof (pris en compte par
  Xiaomi Home). ZOOM (demande de Tof) : molette sur la carte = zoom autour du pointeur (×1 à ×8, contrôleur en
  CAPTURE : la page ne défile pas), glisser = déplacer (bouton gauche en mode Pièces, milieu / droit dans les deux
  modes ; un glisser n'est pas un clic sur une pièce : `_moved`), boutons +, −, carte entière en surimpression ;
  `MapView.zoom` / `pan`, `_layout(raw=)`, `zoom_at`, `reset_view` ; capture `--mapzoom=2`. Capture `--map --zones`. Outil `tools/xiaomi_map.py` (même chaîne en ligne de commande, validée chez Tof).
  SUIVI EN DIRECT (demande de Tof, comme Xiaomi Home) : position du robot (en-tête ; 32767 = inconnue, `has_robot`)
  et TRACÉ du nettoyage (champ « tr » de la carte du moment, format de dreame-vacuum : lettre de mode S aspiration /
  W aspiration + lavage / M lavage = début d'un morceau en mm absolus, « L » = déplacement relatif, « l » = suite en
  absolu ; `dreame_map.parse_path`, repris par `decode` quand la carte enregistrée « rism » est rendue). Dessin
  (`MapView._draw_path`) : trait FIN ROUGE seul (`PATH_RGB`, chemin du centre du robot ; la bande blanche de la largeur
  du robot, essayée d'abord, brouillait la carte : Tof a préféré le trait seul), points décalés d'une demi-case comme
  dreame-vacuum (`MapView._point`, zones inchangées), robot orienté. Zones tracées en vert fluo (`ZONE_RGB`, liseré
  sombre ; demande de Tof). Pendant que le robot bouge (statuts `LIVE` 1 / 5 / 7 / 10 / 11 / 12 / 23) et
  carte affichée : carte du moment redemandée toutes les 8 s (`MapSection._sync_live` / `_live_tick`, fetch avec
  `save=False` : aucune sauvegarde, `wait` 2 s) → `set_live` (zoom, sélection, image gardés ; carte agrandie par le
  robot → reprise entière si pas de zones tracées) ; une dernière fois à l'arrêt ; arrêté avec la page. Erreurs
  muettes (réessai au tour suivant). PIÈGE vu chez Tof (sauvegarde prise pendant un nettoyage) : tracé décalé d'un
  demi-mètre vers le bas, pièces aux formes différentes de Xiaomi Home — la carte « rism » datait d'un ANCIEN relevé ;
  pendant un nettoyage la carte du moment a ses pièces À JOUR (« fsm » = 1, codage de dreame-vacuum frame_map : pièce =
  pixel >> 2, 63 mur, 62 / 61 sol ; sinon pixel & 0x3F, 2 mur, 1 / 3 sol) → c'est ELLE qui est rendue, noms et types
  repris de « rism » (mêmes numéros) ; « rism » seulement quand la carte du moment est vide (robot sur sa base). Testé :
  `test_frame_map_while_cleaning`. Capture `--map --live` (`demo_map.live_trace`).
  MODIFIER LA CARTE (demande de Tof, « Éditeur de zone » et « Mur virtuel & zone d'accès restreint » de Xiaomi Home) :
  modes « Modifier » et « Interdits » à côté de Pièces / Zones ; tout passe par l'action LOCALE 6.2 (paramètre 4, comme
  les réglages par pièce), formes de dreame-vacuum (device.py) — `dreame_map.rename_params` {"nsr": {pièce: {name
  base64, type 0, index 0, roomID}}, "mapid"}, `merge_params` {"msr": [a, b], "mapid"}, `split_params` {"dsrid":
  [x1, y1, x2, y2, pièce], "mapid"} (mm), `restricted_params` {"vw": {"line", "rect", "mop"}} (remplace TOUT
  l'ensemble ; valeurs en plus d'une zone gardées). « mapid » = numéro de la carte ENREGISTRÉE (`MapData.saved_id`,
  celui de « rism » ; carte du moment pendant un nettoyage : celui de rism quand même). Voisines (« nei_id ») =
  choix de « Fusionner avec » (inconnues : toutes les autres). Mode Modifier : clic = pièce, glisser = ligne de
  division (orange, pièce traversée choisie : `room_crossed`) ; confirmations avant fusion / division ; rien pendant
  que le robot bouge (`_busy_robot`). Mode Interdits : Mur / Zone interdite / Sans lavage puis glisser (murs rouges,
  zones rouges ou violettes, montrés dans TOUS les modes, lus dans « vw » de la carte), liste avec corbeille,
  « Enregistrer dans l'aspirateur » / « Annuler les changements » (`restrict_dirty`), 20 au plus. Accepté →
  `MapSection.edited` (nom changé tout de suite, carte redemandée 5 s après). Volume de la voix (7.1) : curseur des
  Réglages, envoyé 400 ms après le dernier mouvement. PAS ESSAYÉ sur un vrai X20+ ici : essais chez Tof (sauvegarde
  de la carte dans Xiaomi Home avant). Testé : `test_map_edits`, fin d'`aspirateur` d'ui_smoke ; captures
  `--map --edit` / `--restrict`.
  Tests : `test_dreame_map` (carte fabriquée au même format, RC4 contre un vecteur connu), étape `aspirateur` d'ui_smoke
  (faux compte avec code), `tests/demo_map.py` (faux appartement, capture `--map --rooms=1,3`).

## Tests

```sh
python3.12 -m unittest discover -s tests            # moteur : protocole miIO, suivi, carte, reprise d'Euryclée
dbus-run-session -- python3.12 -m unittest tests.test_notify   # notifications (faux serveur)
dbus-run-session -- xvfb-run -a python3.12 tests/ui_smoke.py   # doit finir par « Aucune erreur. »
LANGUAGE=en … ; LANGUAGE=de …
python3 -m pyflakes eole tests tools
```

`tests/fake_miio.py` : faux X20+ qui parle le VRAI protocole miIO (faux token). `tests/test_dreame_map.py` : carte
fabriquée au même format (chiffrée, rism, cleanset, vw, fsm). `tests/demo_map.py` : faux appartement (captures).
`tests/demo.py` : dossiers XDG jetables. Pas d'aspirateur ici : les essais réels sont faits par Tof.
Captures : `LANGUAGE=fr xvfb-run -a -s "-screen 0 1400x1100x24" python3.12 tools/screenshot.py SORTIE.png [--dark]
[--size=LxH] [--empty] [--map [--live]] [--rooms=1,3 | --zones | --edit | --restrict] [--mapzoom=2] [--scroll=PX]
[--stuck[=PANNE]] [--prefs=general|vacuums|features]`. Site `site/img/` en anglais, 560x790 : dark (`--dark --map`),
live (`--dark --map --live --scroll=380`), editor (`--dark --map --restrict --scroll=380 --delay=2500`), control (`--dark --map
--scroll=1500`), light (`--map --rooms=1,3 --scroll=380`) ; README `docs/captures/` en français (aspirateur, carte,
editeur).

## Chasse de décembre 2026 (tests `test_hunt`, `chasse_decembre` d'ui_smoke : ils échouent sur la 1.1.1)

- « vw » (murs, zones interdites) et « customeClean » (réglages par pièce) remplacent TOUT dans le robot : partis d'une
  vieille carte, ils effaçaient un mur ajouté ou un réglage changé entre-temps dans Xiaomi Home. Avant d'enregistrer, la
  carte du moment est redemandée (`MapSection._fresh`, sans sauvegarde) et seuls NOS changements y sont reportés
  (`dreame_map.merge_shapes`, `_with_changes`). Sans compte ou sans réponse : envoyé tel quel, comme avant. Champ « vw »
  absent de la carte reçue (`has_vw` faux) : pas pris pour « aucun mur ». PAS ESSAYÉ sur un vrai X20+.
- Mur tracé entre « Enregistrer » et la réponse du robot : reste à enregistrer (`_restrict_sent`).
- Quitter juste après un réglage : il part quand même (`flush`, `VacuumLink` vide sa file, `finish_links` 3 s au plus).
  PIÈGE : ne jamais nommer `_stop` un attribut d'un `threading.Thread` (join plantait).
- Plusieurs aspirateurs : chacun SA carte sauvegardée (`latest(ip, alone)`, champ « ip ») et son appareil du compte
  (`find_device` par token) ; avant, la dernière carte servait pour tous.
- Liste « Fusionner avec » refaite à chaque relecture : elle revenait à la première pièce (`_merge_choices`).
- Mentor : robot injoignable annoncé (avant : « nettoyage lancé ») ; mode « Pièces » montré.
- Suivi en direct : carte sans pièces ignorée ; session Xiaomi refusée → il s'arrête (`_live_refused`).
- Token ou sauvegarde abîmés dans un fichier : Éole ne s'ouvrait plus. Adresse changée (même token) : remplacé, pas en
  double. `autostart.enabled()` lit « Hidden=true ». « --background » avec Éole déjà là : la fenêtre ne surgit plus.

## Publication (comme Moly)

Paquet, commande et module : `eole` (nom libre chez Debian et Ubuntu, vérifié le 09/12/2026). PPA `ppa:nourpon/eole`
(créé par Tof) : `tools/ppa.sh` chez Tof (noble, resolute, stonking, garde-fou « à » en fin de ligne du changelog, puis le
site par `tools/site.sh`, dossier Eole des pages perso Free). Nouvelle version : version dans `eole/__init__.py`,
`debian/eole.1`, `<release>` de la fiche AppStream, entrée de `debian/changelog` (« X~noble1 », date RÉELLE —
`date -R`), commit « Version X » sur main : `.github/workflows/release-deb.yml` publie le .deb. Depends :
python3-gi, GTK, libadwaita, python3-gi-cairo, python3-cryptography ; Recommends : gnome-shell-extension-appindicator.
Site : `site/index.html` (anglais, tons « ciel » : bleu clair sur nuit ; Odysseus bleu, Ithaca violet, Nausicaa
orange, Calypso turquoise, Télémaque vert, Sirène corail, Argos doré, Éos aurore, Phémios bronze, Euryclée foyer,
Moly vert) ; version dans la pastille et l'accroche ; aucune ligne de plus de 512 caractères. Paquet vérifié ici :
dpkg-buildpackage, lintian sans remarque, appstreamcli validate (note pédante), desktop-file-validate.

## Feuille de route

1. FAIT et publié en 1.0.0 (1.0.0 d'emblée, choix de Tof : code mûri dans Euryclée 0.3 à 0.10) : l'aspirateur d'Euryclée en application à part — reprise des
   réglages d'Euryclée, arrière-plan, notifications, D-Bus pour Mentor, modèles extensibles, traductions, paquet,
   site, README.
2. FAIT et publié en 1.1.0 (validé par Tof : « nickel ») : deux colonnes en fenêtre large (carte | liste du mode).
   FAIT et publié en 1.2.0 (accord de Tof : « nickel ») : robot coincé, raison / pièce / heure au lieu de « terminé ».
   FAIT et publié en 1.3.0 (validé par Tof : « nickel ») : pause ou arrêt, rentré ou fini, tracé dans son mode.
3. Ensuite : d'autres modèles, un par un, avec leurs propriétaires.
