"""Catalogue de films gratuits et légaux, tiré d'Internet Archive.

Internet Archive (archive.org) héberge des films du domaine public ou dont
les auteurs autorisent la diffusion. Le catalogue est rangé en rayons
(tv/films.json), actualisé chaque jour, et chaque film est lu directement
depuis archive.org.
"""
from __future__ import annotations

import concurrent.futures
import html
import json
import re
import urllib.parse
from pathlib import Path

ICI = Path(__file__).resolve().parent
CONFIG_FILMS = ICI / "films.json"

RECHERCHE = "https://archive.org/advancedsearch.php"
METADONNEES = "https://archive.org/metadata/{id}"
TELECHARGEMENT = "https://archive.org/download/{id}/{fichier}"
VIGNETTE = "https://archive.org/services/img/{id}"

ID_VALIDE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
# Formats vidéo lisibles partout, du meilleur au plus léger.
FORMATS = ("h.264", "h.264 ia", "mpeg4", "512kb mpeg4", "h.264 hd")


def lire_config_films(chemin: Path = CONFIG_FILMS) -> dict:
    return json.loads(chemin.read_text(encoding="utf-8"))


def url_recherche(requete: str, nombre: int, exclure: str = "") -> str:
    q = f"({requete})" + (f" AND NOT {exclure}" if exclure else "")
    params = [("q", q)]
    params += [("fl[]", champ) for champ in ("identifier", "title", "year", "description", "runtime")]
    params += [("sort[]", "downloads desc"), ("rows", str(nombre)), ("page", "1"), ("output", "json")]
    return RECHERCHE + "?" + urllib.parse.urlencode(params)


def premier(valeur) -> str:
    if isinstance(valeur, list):
        valeur = valeur[0] if valeur else ""
    return "" if valeur is None else str(valeur)


def texte_court(brut, limite: int = 320) -> str:
    texte = html.unescape(re.sub(r"<[^>]+>", " ", premier(brut)))
    texte = re.sub(r"\s+", " ", texte).strip()
    if len(texte) > limite:
        texte = texte[: limite - 1].rsplit(" ", 1)[0] + "…"
    return texte


def annee(valeur) -> str:
    trouve = re.search(r"\d{4}", premier(valeur))
    return trouve.group(0) if trouve else ""


def charger_catalogue(config: dict, telecharge, journal=lambda m: None) -> dict:
    """Renvoie {'rayons': [{'nom', 'films': [id…]}], 'films': {id: {...}}}."""
    films: dict[str, dict] = {}
    rayons = []
    for rayon in config.get("rayons", []):
        try:
            donnees = json.loads(telecharge(url_recherche(rayon["requete"], rayon.get("nombre", 50), config.get("exclure", ""))))
            docs = donnees["response"]["docs"]
        except Exception as exc:  # un rayon en panne ne bloque pas les autres
            journal(f"Rayon « {rayon['nom']} » indisponible : {exc!r}")
            continue
        ids = []
        for doc in docs:
            ident = premier(doc.get("identifier"))
            titre = texte_court(doc.get("title"), 120)
            if not ID_VALIDE.match(ident) or not titre:
                continue
            films.setdefault(ident, {
                "id": ident,
                "titre": titre,
                "annee": annee(doc.get("year")),
                "duree": premier(doc.get("runtime")),
                "resume": texte_court(doc.get("description")),
                "affiche": VIGNETTE.format(id=ident),
            })
            if ident not in ids:
                ids.append(ident)
        if ids:
            rayons.append({"nom": rayon["nom"], "films": ids})
    return {"rayons": rayons, "films": films}


def choisir_video(metadonnees: dict) -> str | None:
    """Nom du meilleur fichier MP4 d'un élément archive.org."""
    meilleurs = []
    for f in metadonnees.get("files", []):
        nom = f.get("name", "")
        fmt = str(f.get("format", "")).lower()
        if not nom.lower().endswith(".mp4") or fmt not in FORMATS:
            continue
        try:
            taille = int(f.get("size", 0))
        except (TypeError, ValueError):
            taille = 0
        meilleurs.append((FORMATS.index(fmt), -taille, nom))
    return min(meilleurs)[2] if meilleurs else None


def url_video(ident: str, telecharge) -> str | None:
    if not ID_VALIDE.match(ident):
        return None
    fichier = choisir_video(json.loads(telecharge(METADONNEES.format(id=ident))))
    if not fichier:
        return None
    return TELECHARGEMENT.format(id=ident, fichier=urllib.parse.quote(fichier))


def ajouter_videos(catalogue: dict, telecharge, travailleurs: int = 8, journal=lambda m: None) -> dict:
    """Ajoute l'adresse MP4 directe de chaque film (site statique) ; retire les films sans vidéo."""
    def resoudre(ident):
        try:
            return ident, url_video(ident, telecharge)
        except Exception as exc:
            journal(f"Film {ident} : {exc!r}")
            return ident, None

    with concurrent.futures.ThreadPoolExecutor(max_workers=travailleurs) as pool:
        videos = dict(pool.map(resoudre, list(catalogue["films"])))
    films = {i: {**f, "video": videos[i]} for i, f in catalogue["films"].items() if videos.get(i)}
    rayons = [{"nom": r["nom"], "films": [i for i in r["films"] if i in films]} for r in catalogue["rayons"]]
    return {"rayons": [r for r in rayons if r["films"]], "films": films}


def ecrire_m3u_films(catalogue: dict, base: str | None) -> str:
    """Playlist « à la demande ».

    Avec base : chaque film pointe vers /film/<id>/video du serveur.
    Sans base (site statique) : adresse MP4 directe calculée par ajouter_videos.
    """
    lignes = ["#EXTM3U"]
    for rayon in catalogue["rayons"]:
        for ident in rayon["films"]:
            f = catalogue["films"][ident]
            nom = f["titre"] + (f" ({f['annee']})" if f["annee"] else "")
            nom = nom.replace(",", " ").replace('"', "")
            lignes.append(
                f'#EXTINF:-1 tvg-id="" tvg-name="{nom}" tvg-logo="{f["affiche"]}" '
                f'group-title="Films — {rayon["nom"]}",{nom}'
            )
            lignes.append(f"{base}/film/{ident}/video" if base else f["video"])
    return "\n".join(lignes) + "\n"
