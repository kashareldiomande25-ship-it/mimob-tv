#!/usr/bin/env python3
"""Mimob TV : chaînes et films gratuits et légaux pour la télévision.

Le script lit tv/chaines.json, récupère les adresses de flux publiques
recensées par le projet communautaire iptv-org (https://github.com/iptv-org/iptv),
garde uniquement les chaînes de la liste, choisit pour chacune le meilleur flux
qui répond, puis écrit une playlist M3U lisible par les applications IPTV.

Utilisation :
    python iptv.py construire            # écrit playlist.m3u
    python iptv.py construire --sans-verif
    python iptv.py site --sortie _site   # site statique complet (GitHub Pages)
    python iptv.py servir --port 8080    # serveur : /playlist.m3u, /films et le lecteur web

Aucune dépendance en dehors de Python 3.11 ou ultérieur.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import csv
import io
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import films  # noqa: E402

ICI = Path(__file__).resolve().parent
CONFIG = ICI / "chaines.json"
PLAYLIST = ICI / "playlist.m3u"
LECTEUR = ICI / "web" / "index.html"
PAGE_FILMS = ICI / "web" / "films.html"
PAGE_PARTAGE = ICI / "web" / "partager.html"
QRCODE_JS = ICI / "web" / "qrcode.js"
PAYS = ICI / "pays.json"  # résultat du « Test depuis chez moi »

SOURCE_FLUX = "https://raw.githubusercontent.com/iptv-org/iptv/master/streams/{pays}.m3u"
SOURCE_LOGOS = "https://raw.githubusercontent.com/iptv-org/database/master/data/logos.csv"
NAVIGATEUR = (
    "Mozilla/5.0 (Linux; Android 12; Smart TV) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)

_ATTR = re.compile(r'([\w-]+)="([^"]*)"')
_HAUTEUR = re.compile(r"\((\d{3,4})[pi]\)")


def journal(message: str) -> None:
    print(time.strftime("[%H:%M:%S]"), message, file=sys.stderr, flush=True)


# --------------------------------------------------------------------------
# Lecture et écriture M3U
# --------------------------------------------------------------------------

def lire_m3u(texte: str) -> list[dict]:
    """Découpe une playlist M3U en entrées {attrs, nom, url, options}."""
    entrees: list[dict] = []
    courant: dict | None = None
    for brute in texte.splitlines():
        ligne = brute.strip()
        if not ligne or ligne.startswith("#EXTM3U"):
            continue
        if ligne.startswith("#EXTINF"):
            tete, _, nom = ligne.partition(",")
            # Une virgule peut apparaître dans un attribut entre guillemets.
            if tete.count('"') % 2:
                fin = ligne.rfind('",')
                tete, nom = ligne[: fin + 1], ligne[fin + 2 :]
            courant = {"attrs": dict(_ATTR.findall(tete)), "nom": nom.strip(), "options": []}
        elif ligne.startswith("#EXTVLCOPT") or ligne.startswith("#KODIPROP"):
            if courant is not None:
                courant["options"].append(ligne)
        elif ligne.startswith("#"):
            continue
        elif courant is not None:
            courant["url"] = ligne
            entrees.append(courant)
            courant = None
    return entrees


def ecrire_m3u(chaines: list[dict], epg: str = "") -> str:
    tete = "#EXTM3U"
    if epg:
        tete += f' x-tvg-url="{epg}"'
    lignes = [tete]
    for c in chaines:
        attrs = {
            "tvg-id": c.get("tvg_id", ""),
            "tvg-name": c["nom"],
            "tvg-logo": c.get("logo", ""),
            "group-title": c["groupe"],
        }
        rendu = " ".join(f'{k}="{v.replace(chr(34), "")}"' for k, v in attrs.items() if v)
        lignes.append(f"#EXTINF:-1 {rendu},{c['nom']}")
        lignes.extend(c.get("options", []))
        lignes.append(c["url"])
    return "\n".join(lignes) + "\n"


def depuis_playlist(texte: str) -> list[dict]:
    """Relit une playlist produite par ce script (instantané de secours)."""
    return [
        {
            "nom": e["attrs"].get("tvg-name") or e["nom"],
            "groupe": e["attrs"].get("group-title", "Autres"),
            "tvg_id": e["attrs"].get("tvg-id", ""),
            "logo": e["attrs"].get("tvg-logo", ""),
            "url": e["url"],
            "options": e["options"],
        }
        for e in lire_m3u(texte)
    ]


# --------------------------------------------------------------------------
# Sélection des flux
# --------------------------------------------------------------------------

def decouper_id(ident: str) -> tuple[str, str]:
    base, _, version = ident.partition("@")
    return base.lower(), version.lower()


def pays_de(ident: str) -> str:
    return decouper_id(ident)[0].rsplit(".", 1)[-1]


def score(entree: dict) -> float:
    """Plus petit = meilleur flux."""
    nom = entree["nom"]
    valeur = 0.0
    if "[Geo-blocked]" in nom:
        valeur += 100
    if "[Not 24/7]" in nom:
        valeur += 10
    if not entree["url"].startswith("https://"):
        valeur += 1
    hauteur = _HAUTEUR.search(nom)
    valeur -= (int(hauteur.group(1)) if hauteur else 480) / 10000
    return valeur


_IP = re.compile(r"^\d{1,3}(\.\d{1,3}){3}$")


def hote_accepte(url: str, sources: list[str] | None = None, exclus: list[str] | None = None) -> bool:
    """Écarte les adresses IP nues et les relais tiers ; applique les domaines officiels."""
    hote = (urllib.parse.urlsplit(url).hostname or "").lower()
    if not hote or _IP.match(hote) or ":" in hote:
        return False
    if any(e.lower() in hote for e in exclus or []):
        return False
    if sources:
        return any(s.lower() in hote for s in sources)
    return True


def normaliser_nom(nom: str) -> str:
    """'Bob l'éponge (720p) [Not 24/7]' -> 'bob l'éponge'."""
    return re.sub(r"\s+", " ", re.sub(r"\([^)]*\)|\[[^\]]*\]", "", nom)).strip().casefold()


def correspond(cible: dict, entree: dict) -> bool:
    if cible.get("id"):
        base, version = decouper_id(cible["id"])
        b, v = decouper_id(entree["attrs"].get("tvg-id", ""))
        return b == base and (not version or v == version)
    return normaliser_nom(entree["nom"]) == normaliser_nom(cible.get("titre_source", cible.get("nom", "")))


def candidats(cible, flux: list[dict], sources: list[str] | None = None, exclus: list[str] | None = None) -> list[dict]:
    """Flux possibles pour une chaîne, du meilleur au moins bon.

    cible : identifiant iptv-org ('RTI1.ci') ou entrée de chaines.json
    ({'id': ...} ou {'titre_source': ...} pour les chaînes sans identifiant).
    """
    if isinstance(cible, str):
        cible = {"id": cible}
    sources = sources if sources is not None else cible.get("sources")
    trouves = [e for e in flux if correspond(cible, e) and hote_accepte(e["url"], sources, exclus)]
    trouves.sort(key=score)
    vus, uniques = set(), []
    for e in trouves:
        if e["url"] not in vus:
            vus.add(e["url"])
            uniques.append(e)
    return uniques


def listes_de(chaine: dict, groupe: dict) -> list[str]:
    """Fichiers iptv-org à lire : 'listes' du groupe ou de la chaîne, sinon le pays."""
    listes = chaine.get("listes") or groupe.get("listes")
    if listes:
        return list(listes)
    return [pays_de(chaine["id"])] if chaine.get("id") else []


def entetes_pour(entree: dict) -> dict:
    entetes = {"User-Agent": NAVIGATEUR}
    for opt in entree.get("options", []):
        cle, _, valeur = opt.partition(":")[2].partition("=")
        if cle == "http-user-agent":
            entetes["User-Agent"] = valeur
        elif cle == "http-referrer":
            entetes["Referer"] = valeur
    return entetes


OK, DOUTEUX, MORT = "ok", "douteux", "mort"


def etat_flux(entree: dict, delai: float = 10.0, profondeur: int = 0) -> str:
    """'ok' si le flux répond ; 'douteux' s'il est bloqué ou lent depuis le lieu du test
    (pays, robot, délai) mais peut marcher ailleurs ; 'mort' s'il est vraiment cassé."""
    url = entree["url"]
    try:
        req = urllib.request.Request(url, headers=entetes_pour(entree))
        with urllib.request.urlopen(req, timeout=delai) as rep:
            type_contenu = rep.headers.get("Content-Type", "").lower()
            debut = rep.read(65536)
    except urllib.error.HTTPError as exc:
        return MORT if exc.code in (404, 410) else DOUTEUX
    except urllib.error.URLError as exc:
        raison = exc.reason
        if isinstance(raison, (TimeoutError, ConnectionResetError)) or "timed out" in str(raison):
            return DOUTEUX
        return MORT  # nom de domaine inconnu, connexion refusée, certificat invalide…
    except (TimeoutError, ConnectionResetError):
        return DOUTEUX
    except (OSError, ValueError):
        return MORT
    if b"#EXTM3U" not in debut[:1024]:
        video = "video" in type_contenu or "mp2t" in type_contenu or "octet-stream" in type_contenu
        return OK if video else DOUTEUX  # souvent une page « non disponible dans votre pays »
    texte = debut.decode("utf-8", "replace")
    # Playlist maîtresse : on vérifie aussi la première variante.
    if "#EXT-X-STREAM-INF" in texte and profondeur == 0:
        for ligne in texte.splitlines():
            ligne = ligne.strip()
            if ligne and not ligne.startswith("#"):
                variante = dict(entree, url=urllib.parse.urljoin(url, ligne))
                return etat_flux(variante, delai, profondeur + 1)
        return MORT
    lisible = "#EXTINF" in texte or "#EXT-X-TARGETDURATION" in texte or "#EXT-X-STREAM-INF" in texte
    return OK if lisible else MORT


def flux_repond(entree: dict, delai: float = 10.0) -> bool:
    return etat_flux(entree, delai) == OK


def telecharger(url: str, delai: float = 30.0) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "mimob-tv/1.0"})
    with urllib.request.urlopen(req, timeout=delai) as rep:
        return rep.read().decode("utf-8", "replace")


def charger_logos(texte_csv: str) -> dict[tuple[str, str], str]:
    logos: dict[tuple[str, str], str] = {}
    for ligne in csv.DictReader(io.StringIO(texte_csv)):
        cle = (ligne.get("channel", "").lower(), ligne.get("feed", "").lower())
        url = ligne.get("url", "")
        if not url or cle in logos:
            continue
        if ligne.get("format", "").upper() == "SVG":  # peu d'applications TV lisent le SVG
            continue
        logos[cle] = url
    return logos


def logo_pour(config_id: str, tvg_id: str, logos: dict) -> str:
    base, version = decouper_id(config_id)
    _, version_flux = decouper_id(tvg_id)
    for cle in ((base, version), (base, version_flux), (base, "")):
        if cle in logos:
            return logos[cle]
    return ""


def construire(config: dict, verifier: bool = True, telecharge=telecharger, test=etat_flux) -> tuple[list[dict], list[str]]:
    """Renvoie (chaînes retenues, noms des chaînes introuvables)."""
    noms_listes = sorted({l for g in config["groupes"] for c in g["chaines"] for l in listes_de(c, g)})
    flux_par_liste: dict[str, list[dict]] = {}
    for liste in noms_listes:
        try:
            flux_par_liste[liste] = lire_m3u(telecharge(SOURCE_FLUX.format(pays=liste)))
        except (urllib.error.URLError, OSError) as exc:
            journal(f"Liste {liste} indisponible : {exc}")
    try:
        logos = charger_logos(telecharge(SOURCE_LOGOS))
    except (urllib.error.URLError, OSError) as exc:
        journal(f"Logos indisponibles : {exc}")
        logos = {}

    a_tester: list[tuple[dict, list[dict]]] = []
    absentes: list[str] = []
    for groupe in config["groupes"]:
        for chaine in groupe["chaines"]:
            flux = [e for l in listes_de(chaine, groupe) for e in flux_par_liste.get(l, [])]
            liste = candidats(chaine, flux, exclus=config.get("relais_exclus"))
            if not liste:
                absentes.append(chaine["nom"])
                continue
            a_tester.append(({**chaine, "groupe": groupe["nom"],
                              "_distance": groupe.get("tester_a_distance", True)}, liste))

    def choisir(paire):
        chaine, liste = paire
        if not verifier or not chaine["_distance"]:
            return chaine, liste[0]
        douteux = None
        for e in liste[:4]:
            resultat = test(e)
            if resultat is True or resultat == OK:
                return chaine, e
            if resultat == DOUTEUX and douteux is None:
                douteux = e
        # Bloqué ou lent depuis le lieu du test : gardé, il peut marcher chez l'utilisateur.
        return chaine, douteux

    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
        resultats = list(pool.map(choisir, a_tester))

    retenues = []
    for chaine, e in resultats:
        if e is None:
            absentes.append(chaine["nom"] + " (hors ligne)")
            continue
        tvg_id = e["attrs"].get("tvg-id", "")
        retenues.append({
            "nom": chaine["nom"],
            "groupe": chaine["groupe"],
            "tvg_id": tvg_id,
            "logo": chaine.get("logo") or logo_pour(chaine.get("id") or tvg_id, tvg_id, logos),
            "url": e["url"],
            "options": e["options"],
        })
    for m in config.get("manuelles", []):
        retenues.append({
            "nom": m["nom"], "groupe": m.get("groupe", "Autres"), "tvg_id": m.get("id", ""),
            "logo": m.get("logo", ""), "url": m["url"], "options": m.get("options", []),
        })
    return retenues, absentes


def lire_config(chemin: Path = CONFIG) -> dict:
    return json.loads(chemin.read_text(encoding="utf-8"))


# --------------------------------------------------------------------------
# Serveur : playlist + lecteur web
# --------------------------------------------------------------------------

class Etat:
    def __init__(self, config: dict, chaines: list[dict], telecharge=None):
        self.verrou = threading.Lock()
        self.config = config
        self.chaines = chaines
        self.maj = time.time()
        self.catalogue: dict = {"rayons": [], "films": {}}
        self.videos: dict[str, tuple[float, str]] = {}  # id -> (instant, adresse MP4)
        self.telecharge = telecharge or telecharger

    def remplacer_catalogue(self, catalogue: dict) -> None:
        with self.verrou:
            self.catalogue = catalogue
            self.videos.clear()

    def video(self, ident: str) -> str | None:
        """Adresse MP4 d'un film du catalogue (mise en cache 12 h)."""
        with self.verrou:
            if ident not in self.catalogue["films"]:
                return None
            connu = self.videos.get(ident)
        if connu and time.time() - connu[0] < 12 * 3600:
            return connu[1]
        url = films.url_video(ident, self.telecharge)
        if url:
            with self.verrou:
                self.videos[ident] = (time.time(), url)
        return url

    def remplacer(self, chaines: list[dict]) -> None:
        with self.verrou:
            self.chaines = chaines
            self.maj = time.time()

    def instantane(self) -> tuple[list[dict], float]:
        with self.verrou:
            return list(self.chaines), self.maj


def gestionnaire(etat: Etat):
    class Gestionnaire(BaseHTTPRequestHandler):
        server_version = "MimobTV/1.0"

        def log_message(self, fmt, *args):  # journal plus discret
            journal(f"{self.command} {self.path} -> {args[1] if len(args) > 1 else ''}")

        def envoyer(self, code: int, corps: bytes, type_contenu: str, cache: str = "no-cache"):
            self.send_response(code)
            self.send_header("Content-Type", type_contenu)
            self.send_header("Content-Length", str(len(corps)))
            self.send_header("Cache-Control", cache)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(corps)

        def do_HEAD(self):
            self.do_GET()

        def base(self) -> str:
            proto = self.headers.get("X-Forwarded-Proto", "http").split(",")[0].strip()
            hote = self.headers.get("Host") or f"{self.server.server_address[0]}:{self.server.server_address[1]}"
            if proto not in {"http", "https"} or not re.fullmatch(r"[A-Za-z0-9.:\[\]-]+", hote):
                proto, hote = "http", f"127.0.0.1:{self.server.server_address[1]}"
            return f"{proto}://{hote}"

        def do_GET(self):
            chemin = urllib.parse.urlsplit(self.path).path.rstrip("/") or "/"
            chaines, maj = etat.instantane()
            film = re.fullmatch(r"/film/([^/]+)/video", chemin)
            if film:
                try:
                    url = etat.video(film.group(1))
                except Exception as exc:
                    journal(f"Film {film.group(1)} : {exc!r}")
                    return self.envoyer(502, "Film momentanément indisponible".encode(), "text/plain; charset=utf-8")
                if not url:
                    return self.envoyer(404, "Film introuvable".encode(), "text/plain; charset=utf-8")
                self.send_response(302)
                self.send_header("Location", url)
                self.send_header("Content-Length", "0")
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                return
            if chemin in {"/playlist.m3u", "/playlist.m3u8", "/tv.m3u"}:
                corps = ecrire_m3u(chaines, etat.config.get("epg", "")).encode()
                self.envoyer(200, corps, "audio/x-mpegurl; charset=utf-8")
            elif chemin == "/chaines.json":
                corps = json.dumps({
                    "titre": etat.config.get("titre", "Mimob TV"),
                    "miseAJour": int(maj),
                    "chaines": [{k: c[k] for k in ("nom", "groupe", "logo", "url")} for c in chaines],
                }, ensure_ascii=False).encode()
                self.envoyer(200, corps, "application/json; charset=utf-8")
            elif chemin in {"/films.m3u", "/films.m3u8"}:
                corps = films.ecrire_m3u_films(etat.catalogue, self.base()).encode()
                self.envoyer(200, corps, "audio/x-mpegurl; charset=utf-8")
            elif chemin == "/films.json":
                self.envoyer(200, json.dumps(etat.catalogue, ensure_ascii=False).encode(), "application/json; charset=utf-8")
            elif chemin == "/sante":
                corps = {"ok": True, "chaines": len(chaines), "films": len(etat.catalogue["films"])}
                self.envoyer(200, json.dumps(corps).encode(), "application/json")
            elif chemin in {"/", "/index.html"}:
                self.envoyer(200, LECTEUR.read_bytes(), "text/html; charset=utf-8")
            elif chemin in {"/films", "/films.html"}:
                self.envoyer(200, PAGE_FILMS.read_bytes(), "text/html; charset=utf-8")
            elif chemin in {"/partager", "/partager.html"}:
                self.envoyer(200, PAGE_PARTAGE.read_bytes(), "text/html; charset=utf-8")
            elif chemin == "/qrcode.js":
                self.envoyer(200, QRCODE_JS.read_bytes(), "text/javascript; charset=utf-8")
            else:
                self.envoyer(404, "Page introuvable".encode(), "text/plain; charset=utf-8")

    return Gestionnaire


def boucle_actualisation(etat: Etat, heures: float, verifier: bool) -> None:
    while True:
        try:
            # Liste rapide d'abord, puis version vérifiée.
            if not verifier or not etat.chaines:
                rapides, _ = construire(etat.config, verifier=False)
                if rapides:
                    etat.remplacer(rapides)
            if verifier:
                verifiees, absentes = construire(etat.config, verifier=True)
                if verifiees:
                    etat.remplacer(verifiees)
                journal(f"{len(verifiees)} chaînes en ligne ; indisponibles : {', '.join(absentes) or 'aucune'}")
        except Exception as exc:  # le serveur doit continuer à répondre
            journal(f"Actualisation impossible : {exc!r}")
        time.sleep(max(heures, 0.25) * 3600)


def boucle_films(etat: Etat, heures: float = 24) -> None:
    while True:
        try:
            catalogue = films.charger_catalogue(films.lire_config_films(), etat.telecharge, journal)
            if catalogue["films"]:
                etat.remplacer_catalogue(catalogue)
            journal(f"{len(catalogue['films'])} films au catalogue")
        except Exception as exc:
            journal(f"Catalogue de films indisponible : {exc!r}")
        time.sleep(heures * 3600)


def servir(hote: str, port: int, heures: float, verifier: bool) -> None:
    config = lire_config()
    secours = depuis_playlist(PLAYLIST.read_text(encoding="utf-8")) if PLAYLIST.exists() else []
    etat = Etat(config, secours)
    threading.Thread(target=boucle_actualisation, args=(etat, heures, verifier), daemon=True).start()
    threading.Thread(target=boucle_films, args=(etat,), daemon=True).start()
    serveur = ThreadingHTTPServer((hote, port), gestionnaire(etat))
    journal(f"Mimob TV sur http://{hote}:{port}/  — chaînes : /playlist.m3u ; films : /films.m3u")
    serveur.serve_forever()


def lisible_en_navigateur(url, config):
    """Faux si le serveur du flux refuse les autres sites que le sien (CORS) :
    Chrome, TV Bro… ne peuvent pas le lire ; l'iPhone, VLC et les applis IPTV si."""
    hote = urllib.parse.urlsplit(url).hostname or ""
    return not any(hote == h or hote.endswith("." + h) for h in config.get("cors_bloque", []))


def slug(texte: str) -> str:
    """« Côte d'Ivoire » -> « cote-d-ivoire » (noms de fichiers sûrs)."""
    import unicodedata
    sans_accents = unicodedata.normalize("NFKD", texte).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", sans_accents.lower()).strip("-") or "rubrique"


def construire_site(sortie: Path, verifier: bool = True, telecharge=telecharger) -> dict:
    """Écrit un site statique : pages, playlists et catalogues JSON."""
    import shutil

    sortie.mkdir(parents=True, exist_ok=True)
    config = lire_config()
    chaines, absentes = construire(config, verifier=verifier, telecharge=telecharge)
    if not chaines and PLAYLIST.exists():
        journal("Aucune chaîne joignable : reprise de la playlist enregistrée.")
        chaines = depuis_playlist(PLAYLIST.read_text(encoding="utf-8"))
    # Chaînes qui ne passent pas chez l'utilisateur (test depuis son appareil) :
    # retirées des playlists, gardées dans chaines.json pour pouvoir les retester.
    pays = json.loads(PAYS.read_text(encoding="utf-8")) if PAYS.exists() else {"date": "", "ko": []}
    ko = set(pays.get("ko", []))
    gardees = [c for c in chaines if c["nom"] not in ko]
    if ko:
        journal(f"Test depuis chez vous du {pays.get('date')} : {len(chaines) - len(gardees)} chaînes retirées")
    m3u = ecrire_m3u(gardees, config.get("epg", ""))
    (sortie / "playlist.m3u").write_text(m3u, encoding="utf-8")
    (sortie / "tv.m3u").write_text(m3u, encoding="utf-8")          # adresse courte, à taper sur la télé
    # Une playlist par rubrique, pour ne partager que les dessins animés, le sport…
    (sortie / "listes").mkdir(exist_ok=True)
    listes = []
    for groupe in dict.fromkeys(c["groupe"] for c in gardees):
        du_groupe = [c for c in gardees if c["groupe"] == groupe]
        fichier = f"listes/{slug(groupe)}.m3u"
        (sortie / fichier).write_text(ecrire_m3u(du_groupe, config.get("epg", "")), encoding="utf-8")
        listes.append({"nom": groupe, "fichier": fichier, "nombre": len(du_groupe)})
    (sortie / "listes.json").write_text(json.dumps(listes, ensure_ascii=False), encoding="utf-8")
    (sortie / "chaines.json").write_text(json.dumps({
        "titre": config.get("titre", "Mimob TV"),
        "miseAJour": int(time.time()),
        "depot": os.environ.get("GITHUB_REPOSITORY", ""),
        "testPays": pays.get("date", ""),
        "liens": config.get("liens", []),
        "chaines": [{**{k: c[k] for k in ("nom", "groupe", "logo", "url")}, "horsPays": c["nom"] in ko,
                     "navigateur": lisible_en_navigateur(c["url"], config)} for c in chaines],
    }, ensure_ascii=False), encoding="utf-8")

    catalogue = films.charger_catalogue(films.lire_config_films(), telecharge, journal)
    catalogue = films.ajouter_videos(catalogue, telecharge, journal=journal)
    (sortie / "films.json").write_text(json.dumps(catalogue, ensure_ascii=False), encoding="utf-8")
    (sortie / "films.m3u").write_text(films.ecrire_m3u_films(catalogue, None), encoding="utf-8")

    shutil.copy(LECTEUR, sortie / "index.html")
    shutil.copy(PAGE_FILMS, sortie / "films.html")
    shutil.copy(PAGE_PARTAGE, sortie / "partager.html")
    shutil.copy(QRCODE_JS, sortie / "qrcode.js")
    (sortie / ".nojekyll").write_text("", encoding="utf-8")
    bilan = {"chaines": len(gardees), "films": len(catalogue["films"]), "indisponibles": absentes}
    journal(f"Site écrit dans {sortie} : {bilan['chaines']} chaînes, {bilan['films']} films")
    journal("Chaînes retirées : " + (", ".join(absentes) or "aucune"))
    return bilan


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Playlist IPTV de chaînes gratuites.")
    sous = p.add_subparsers(dest="action", required=True)
    c = sous.add_parser("construire", help="écrit la playlist M3U")
    c.add_argument("--sortie", type=Path, default=PLAYLIST)
    c.add_argument("--sans-verif", action="store_true", help="ne teste pas les flux")
    w = sous.add_parser("site", help="écrit le site statique complet")
    w.add_argument("--sortie", type=Path, default=ICI / "_site")
    w.add_argument("--sans-verif", action="store_true")
    s = sous.add_parser("servir", help="sert la playlist et le lecteur web")
    s.add_argument("--hote", default="0.0.0.0")
    s.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8080")))
    s.add_argument("--heures", type=float, default=float(os.environ.get("IPTV_ACTUALISATION_HEURES", "6")))
    s.add_argument("--sans-verif", action="store_true")
    args = p.parse_args(argv)

    if args.action == "construire":
        config = lire_config()
        chaines, absentes = construire(config, verifier=not args.sans_verif)
        if not chaines:
            journal("Aucune chaîne trouvée : playlist inchangée.")
            return 1
        args.sortie.write_text(ecrire_m3u(chaines, config.get("epg", "")), encoding="utf-8")
        journal(f"{len(chaines)} chaînes écrites dans {args.sortie}")
        if absentes:
            journal("Non disponibles : " + ", ".join(absentes))
        return 0
    if args.action == "site":
        bilan = construire_site(args.sortie, verifier=not args.sans_verif)
        return 0 if bilan["chaines"] else 1
    servir(args.hote, args.port, args.heures, not args.sans_verif)
    return 0


if __name__ == "__main__":
    sys.exit(main())
