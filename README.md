# Mimob TV

Chaînes en direct et films **gratuits et légaux** à regarder sur la télévision.

## Le lien à ouvrir sur la télé

**https://kashareldiomande25-ship-it.github.io/mimob-tv/**

1. Sur la TV, ouvrez le navigateur : application « Internet » (Samsung),
   « Navigateur Web » (LG), ou *TV Bro* depuis le Play Store (Android TV).
2. Tapez l'adresse ci-dessus, puis ajoutez-la aux favoris.
3. **Chaînes** : flèches haut/bas, OK pour lire. **Films** (menu en haut) :
   flèches dans les quatre sens, OK pour lancer, Retour pour revenir.

Avec une application IPTV (TiviMate, SS IPTV, VLC, Kodi…), utilisez plutôt :

- chaînes : `https://kashareldiomande25-ship-it.github.io/mimob-tv/playlist.m3u`
- films : `https://kashareldiomande25-ship-it.github.io/mimob-tv/films.m3u`

## Partager / mettre dans une appli IPTV

La page **📤 Partager** du site donne les adresses à copier, des QR codes, un bouton
d'envoi (WhatsApp…) et les étapes pour VLC, TiviMate, IPTV Smarters ou OTT Navigator.

- chaînes (adresse courte) : `https://kashareldiomande25-ship-it.github.io/mimob-tv/tv.m3u`
- une rubrique seulement : `…/mimob-tv/listes/dessins-animes.m3u`, `…/listes/sport.m3u`…

## Ne garder que les chaînes qui passent chez vous

Les tests automatiques tournent aux États-Unis. Pour savoir ce qui passe
**en Côte d'Ivoire**, testez depuis chez vous :

1. Sur l'iPhone, dans **Safari**, en Wi-Fi, ouvrez le lien du site.
2. Touchez **« 📍 Tester depuis chez moi »** et gardez la page ouverte
   (environ 5 minutes).
3. À la fin, touchez **« Enregistrer ce tri pour tous mes appareils »**,
   puis **« Create »** sur la page GitHub qui s'ouvre.

En 3 à 5 minutes, le site et les playlists ne contiennent plus que les chaînes
qui passent chez vous. Refaites le test de temps en temps : une chaîne qui
remarche revient. Un test où presque tout échoue (connexion coupée) est ignoré.

## Ce qu'il y a dedans

- **Chaînes en direct** : Côte d'Ivoire (RTI 1, 7 Info, NTV, Champion TV,
  Novela Channel, Serie Max…), sport (FIFA+, Red Bull TV, Real Madrid TV,
  Eurovision Sport, DAZN Combat, UFC…), infos en français
  (France 24, TV5Monde, Africanews, Euronews…), Arte, télévisions publiques
  d'Afrique francophone, et les chaînes gratuites de Pluto TV, Rakuten TV et
  Samsung TV Plus : dessins animés (Bob l'éponge, Schtroumpfs, Tortues
  Ninja…, TiVi5Monde, Pokémon, Caillou, Wasabi), musique (Trace Urban, Trace Sport Stars…),
  W9 (flux officiel, souvent réservé à la France), films 24h/24 et séries.
- **Documentaires et nature** (gratuits) : Nature Time, Pluto TV Animaux,
  Space Live, C'est pas sorcier, Échappées belles, Travelxp, InWonder…
  National Geographic, Nat Geo Wild et Discovery sont payantes : pas dedans.
- **Ados** : Pluto TV Teen, iCarly, Degrassi.
- **RTI Play** : en haut de la liste, des liens vers le site officiel gratuit
  de la RTI pour RTI 1, RTI 2 et La 3, et vers l'appli RTI Play (Play Store
  pour la télé, App Store pour l'iPhone).
- **Dessins animés sur YouTube** : raccourcis vers les chaînes officielles
  (Gulli, Okoo, Miraculous, Oggy, Zig & Sharko, Schtroumpfs, T'choupi…).
- **Pas dedans** : A+ Ivoire, Télétoon+, Canal J, Gulli, Boomerang… sont
  payantes (Canal+) ou n'existent en ligne que sur des sites pirates.
- **Films à la demande** : catalogue d'Internet Archive, des films libres de
  droits (classiques, dessins animés anciens, westerns, science-fiction…).

Aucune chaîne payante (Canal+, beIN, Boomerang…) ni film pirate.

## Mise à jour automatique

GitHub reconstruit le site **chaque jour** et à chaque modification
(onglet *Actions*, « Publier Mimob TV ») : les flux sont testés, les chaînes
hors ligne retirées, le catalogue de films renouvelé. Rien à faire.

## Modifier

- `chaines.json` : liste des chaînes (identifiants iptv-org).
- `films.json` : rayons du catalogue de films (recherches Internet Archive).

Sur un ordinateur avec Python 3.11 ou plus :

```
python iptv.py site --sortie _site     # génère le site complet
python iptv.py servir --port 8080      # serveur local : http://localhost:8080/
python -m unittest discover -s tests   # tests
```

## Une chaîne passe sur l'iPhone mais pas sur la télé ?

- La page choisit le meilleur lecteur selon l'appareil (lecteur d'Apple sur
  iPhone, hls.js sur la télé Android) et essaie l'autre en cas d'échec.
- Les chaînes **Pluto TV** (marquées « VLC / iPhone ») ne se lisent pas dans
  Chrome ni dans le navigateur de la télé : Pluto TV ne l'autorise que sur son
  propre site. Elles marchent sur iPhone, dans VLC et dans les applis IPTV.
  Sur la télé, le plus simple est d'ouvrir la playlist dans VLC (voir plus haut).
- Si une chaîne ne passe toujours pas, le bouton « ▶ Ouvrir dans un lecteur
  vidéo » l'envoie à VLC (à installer depuis le Play Store de la télé).
- Le test « 📍 Tester depuis chez moi » lancé sur la télé est retenu par la
  télé seule : il cache sur la télé les chaînes que la télé ne lit pas.

## Limites

- Pluto TV, Rakuten TV et Samsung TV Plus ne sont officiellement proposés que
  dans certains pays : leurs chaînes peuvent rester noires depuis la Côte
  d'Ivoire.
- Les films libres de droits sont surtout anciens, souvent en anglais ou muets.
- Les navigateurs des TV anciennes lisent mal certaines chaînes : une
  application IPTV est alors plus fiable.
