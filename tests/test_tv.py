"""Tests de la playlist IPTV (tv/iptv.py) sans accès réseau."""
import json
import sys
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import films  # noqa: E402
import iptv  # noqa: E402
import enregistrer_test  # noqa: E402

FLUX_CI = """#EXTM3U
#EXTINF:-1 tvg-id="RTI1.ci@SD",RTI 1 (720p) [Not 24/7]
http://69.64.57.208:8080/rti1/playlist.m3u8
#EXTINF:-1 tvg-id="RTI1.ci@SD",RTI 1 (720p) [Not 24/7]
https://lent.example.ci/rti1.m3u8
#EXTINF:-1 tvg-id="RTI1.ci@SD",RTI 1 (1080p)
https://rti.example.ci/live.m3u8
#EXTINF:-1 tvg-id="Serie.ci@SD",Serie, Max
https://serie.example.ci/live.m3u8
"""

FLUX_FR = """#EXTM3U
#EXTINF:-1 tvg-id="France24.fr@English",France 24 English (1080p)
https://live.france24.com/en.m3u8
#EXTINF:-1 tvg-id="France24.fr@French",France 24 (1080p)
https://freem3u.xyz/api/live/play.m3u8?vid=1
#EXTINF:-1 tvg-id="France24.fr@French",France 24 (720p)
#EXTVLCOPT:http-referrer=https://www.france24.com/
https://live.france24.com/fr.m3u8
#EXTINF:-1 tvg-id="Eurosport1.fr@France",Eurosport 1 (1080p)
https://pirate.example/eurosport.m3u8
"""

LOGOS = """channel,feed,in_use,tags,width,height,format,url
RTI1.ci,,TRUE,,1,1,SVG,https://logo.example/rti.svg
RTI1.ci,,TRUE,,1,1,PNG,https://logo.example/rti.png
France24.fr,French,TRUE,,1,1,PNG,https://logo.example/f24fr.png
"""

CONFIG = {
    "titre": "Test",
    "epg": "",
    "relais_exclus": ["freem3u.xyz"],
    "groupes": [
        {"nom": "Côte d'Ivoire", "chaines": [{"id": "RTI1.ci", "nom": "RTI 1"}, {"id": "NCI.ci", "nom": "NCI"}]},
        {"nom": "Infos", "chaines": [{"id": "France24.fr@French", "nom": "France 24", "sources": ["france24.com"]}]},
    ],
    "manuelles": [{"nom": "Ma chaîne", "groupe": "Perso", "url": "https://perso.example/live.m3u8"}],
}


def faux_telechargement(url):
    if url.endswith("/ci.m3u"):
        return FLUX_CI
    if url.endswith("/fr.m3u"):
        return FLUX_FR
    if url.endswith("logos.csv"):
        return LOGOS
    raise OSError("introuvable")


class LectureM3U(unittest.TestCase):
    def test_attributs_options_et_virgule_dans_le_nom(self):
        entrees = iptv.lire_m3u(FLUX_FR + FLUX_CI)
        self.assertEqual(len(entrees), 8)
        f24 = entrees[2]
        self.assertEqual(f24["attrs"]["tvg-id"], "France24.fr@French")
        self.assertEqual(f24["options"], ["#EXTVLCOPT:http-referrer=https://www.france24.com/"])
        self.assertEqual(entrees[-1]["nom"], "Serie, Max")

    def test_aller_retour(self):
        chaines = [{"nom": "RTI 1", "groupe": "Côte d'Ivoire", "tvg_id": "RTI1.ci@SD", "logo": "https://l/x.png",
                    "url": "https://rti/live.m3u8", "options": ["#EXTVLCOPT:http-user-agent=TV"]}]
        texte = iptv.ecrire_m3u(chaines, epg="https://epg.example/guide.xml")
        self.assertTrue(texte.startswith('#EXTM3U x-tvg-url="https://epg.example/guide.xml"'))
        self.assertEqual(iptv.depuis_playlist(texte), chaines)


class Selection(unittest.TestCase):
    def test_hotes_refuses(self):
        self.assertFalse(iptv.hote_accepte("http://69.64.57.208:8080/x.m3u8"))
        self.assertFalse(iptv.hote_accepte("https://freem3u.xyz/x", exclus=["freem3u.xyz"]))
        self.assertFalse(iptv.hote_accepte("https://autre.example/x", sources=["france24.com"]))
        self.assertTrue(iptv.hote_accepte("https://live.france24.com/x", sources=["france24.com"]))

    def test_meilleur_flux_en_premier(self):
        liste = iptv.candidats("RTI1.ci", iptv.lire_m3u(FLUX_CI))
        self.assertEqual([e["url"] for e in liste],
                         ["https://rti.example.ci/live.m3u8", "https://lent.example.ci/rti1.m3u8"])

    def test_version_demandee(self):
        flux = iptv.lire_m3u(FLUX_FR)
        liste = iptv.candidats("France24.fr@French", flux, ["france24.com"], ["freem3u.xyz"])
        self.assertEqual([e["url"] for e in liste], ["https://live.france24.com/fr.m3u8"])

    def test_construction_sans_verification(self):
        chaines, absentes = iptv.construire(CONFIG, verifier=False, telecharge=faux_telechargement)
        self.assertEqual([c["nom"] for c in chaines], ["RTI 1", "France 24", "Ma chaîne"])
        self.assertEqual(absentes, ["NCI"])
        self.assertEqual(chaines[0]["logo"], "https://logo.example/rti.png")
        self.assertEqual(chaines[1]["logo"], "https://logo.example/f24fr.png")
        self.assertEqual(chaines[1]["options"], ["#EXTVLCOPT:http-referrer=https://www.france24.com/"])
        self.assertNotIn("pirate", iptv.ecrire_m3u(chaines))

    def test_flux_douteux_garde(self):
        def test(e):
            if "rti.example" in e["url"]:
                return iptv.DOUTEUX
            return iptv.MORT
        chaines, absentes = iptv.construire(CONFIG, verifier=True, telecharge=faux_telechargement, test=test)
        self.assertEqual(chaines[0]["url"], "https://rti.example.ci/live.m3u8")
        self.assertIn("France 24 (hors ligne)", absentes)

    def test_groupe_sans_test_a_distance(self):
        config = json.loads(json.dumps(CONFIG))
        config["groupes"][0]["tester_a_distance"] = False
        chaines, absentes = iptv.construire(config, verifier=True, telecharge=faux_telechargement, test=lambda e: iptv.MORT)
        self.assertEqual([c["nom"] for c in chaines], ["RTI 1", "Ma chaîne"])
        self.assertIn("France 24 (hors ligne)", absentes)

    def test_verification_passe_au_flux_suivant(self):
        test = lambda e: "lent" in e["url"]  # noqa: E731
        chaines, absentes = iptv.construire(CONFIG, verifier=True, telecharge=faux_telechargement, test=test)
        self.assertEqual(chaines[0]["url"], "https://lent.example.ci/rti1.m3u8")
        self.assertIn("France 24 (hors ligne)", absentes)

    def test_entetes_du_flux(self):
        e = {"url": "x", "options": ["#EXTVLCOPT:http-user-agent=MaTV", "#EXTVLCOPT:http-referrer=https://r/"]}
        self.assertEqual(iptv.entetes_pour(e), {"User-Agent": "MaTV", "Referer": "https://r/"})


class Configuration(unittest.TestCase):
    def test_fichier_de_chaines_valide(self):
        config = iptv.lire_config()
        cles = []
        for g in config["groupes"]:
            for c in g["chaines"]:
                self.assertTrue(c.get("id") or c.get("titre_source"), c)
                self.assertTrue(iptv.listes_de(c, g), c)
                if c.get("id"):
                    self.assertRegex(c["id"], r"^[A-Za-z0-9]+\.[a-z]{2}(@\w+)?$")
                cles.append(c.get("id") or iptv.normaliser_nom(c["titre_source"]))
        self.assertEqual(len(cles), len(set(cles)), "chaîne en double")
        noms = [c["nom"] for g in config["groupes"] for c in g["chaines"]]
        self.assertFalse([n for n in noms if any(p in n.lower() for p in ("boomerang", "eurosport", "sky sports", "bein", "canal+", "a+ ivoire", "télétoon", "teletoon"))], "chaîne payante")
        for section in config["liens"]:
            for page in section["pages"]:
                self.assertRegex(page["url"], r"^https://(rtiplay\.ci|play\.google\.com|apps\.apple\.com|www\.youtube\.com)/", page)

    def test_correspondance_par_nom(self):
        flux = iptv.lire_m3u('#EXTM3U\n#EXTINF:-1 tvg-id="",Bob l\'éponge (720p)\nhttps://jmp2.uk/plu-1.m3u8\n')
        self.assertEqual(len(iptv.candidats({"titre_source": "Bob l'Éponge"}, flux)), 1)
        self.assertEqual(iptv.candidats({"titre_source": "Bob"}, flux), [])

    def test_playlist_fournie_lisible(self):
        chaines = iptv.depuis_playlist(iptv.PLAYLIST.read_text(encoding="utf-8"))
        self.assertGreater(len(chaines), 10)
        for c in chaines:
            self.assertTrue(iptv.hote_accepte(c["url"]), c["url"])


RECHERCHE = json.dumps({"response": {"docs": [
    {"identifier": "Nosferatu_1922", "title": "Nosferatu", "year": "1922",
     "description": ["<p>Un <b>classique</b> &amp; muet.</p>"]},
    {"identifier": "../piege", "title": "Mauvais identifiant"},
    {"identifier": "sans_titre"},
]}})

METADONNEES = json.dumps({"files": [
    {"name": "Nosferatu.ogv", "format": "Ogg Video"},
    {"name": "Nosferatu_512kb.mp4", "format": "512Kb MPEG4", "size": "100"},
    {"name": "Nosferatu (1922).mp4", "format": "h.264", "size": "900"},
]})


def faux_archive(url):
    if url.startswith(films.RECHERCHE):
        return RECHERCHE
    if url == films.METADONNEES.format(id="Nosferatu_1922"):
        return METADONNEES
    raise OSError("introuvable : " + url)


CONFIG_FILMS = {"exclure": "subject:adult", "rayons": [
    {"nom": "Classiques", "requete": "collection:feature_films", "nombre": 10},
    {"nom": "Muets", "requete": "collection:silent", "nombre": 10},
]}


class Films(unittest.TestCase):
    def test_requete(self):
        url = films.url_recherche("collection:feature_films", 5, "subject:adult")
        self.assertIn("q=%28collection%3Afeature_films%29+AND+NOT+subject%3Aadult", url)
        self.assertIn("rows=5", url)
        self.assertIn("output=json", url)

    def test_catalogue(self):
        cat = films.charger_catalogue(CONFIG_FILMS, faux_archive)
        self.assertEqual(list(cat["films"]), ["Nosferatu_1922"])
        self.assertEqual([r["nom"] for r in cat["rayons"]], ["Classiques", "Muets"])
        f = cat["films"]["Nosferatu_1922"]
        self.assertEqual((f["titre"], f["annee"], f["resume"]), ("Nosferatu", "1922", "Un classique & muet."))

    def test_rayon_en_panne(self):
        def panne(url):
            if "silent" in url:
                raise OSError("panne")
            return faux_archive(url)
        cat = films.charger_catalogue(CONFIG_FILMS, panne)
        self.assertEqual([r["nom"] for r in cat["rayons"]], ["Classiques"])

    def test_choix_de_la_video(self):
        self.assertEqual(films.choisir_video(json.loads(METADONNEES)), "Nosferatu (1922).mp4")
        self.assertIsNone(films.choisir_video({"files": [{"name": "a.ogv", "format": "Ogg Video"}]}))
        self.assertEqual(films.url_video("Nosferatu_1922", faux_archive),
                         "https://archive.org/download/Nosferatu_1922/Nosferatu%20%281922%29.mp4")
        self.assertIsNone(films.url_video("../x", faux_archive))

    def test_playlist_des_films(self):
        cat = films.charger_catalogue(CONFIG_FILMS, faux_archive)
        texte = films.ecrire_m3u_films(cat, "https://tv.example")
        self.assertIn('group-title="Films — Classiques",Nosferatu (1922)\nhttps://tv.example/film/Nosferatu_1922/video', texte)

    def test_videos_directes_pour_le_site(self):
        cat = films.charger_catalogue(CONFIG_FILMS, faux_archive)
        cat["films"]["sans_video"] = dict(cat["films"]["Nosferatu_1922"], id="sans_video")
        cat["rayons"][0]["films"].append("sans_video")
        cat = films.ajouter_videos(cat, faux_archive)
        self.assertEqual(list(cat["films"]), ["Nosferatu_1922"])
        texte = films.ecrire_m3u_films(cat, None)
        self.assertIn("\nhttps://archive.org/download/Nosferatu_1922/Nosferatu%20%281922%29.mp4", texte)

    def test_site_statique(self):
        import tempfile

        def tout(url):
            return faux_archive(url) if "archive.org" in url else faux_telechargement(url)

        with tempfile.TemporaryDirectory() as dossier:
            ancien = iptv.lire_config
            iptv.lire_config = lambda: CONFIG
            ancien_films = films.lire_config_films
            films.lire_config_films = lambda: CONFIG_FILMS
            try:
                bilan = iptv.construire_site(Path(dossier), verifier=False, telecharge=tout)
            finally:
                iptv.lire_config = ancien
                films.lire_config_films = ancien_films
            self.assertEqual((bilan["chaines"], bilan["films"]), (3, 1))
            noms = sorted(p.name for p in Path(dossier).iterdir())
            self.assertEqual(noms, [".nojekyll", "chaines.json", "films.html", "films.json", "films.m3u", "index.html",
                                    "listes", "listes.json", "partager.html", "playlist.m3u", "qrcode.js", "tv.m3u"])
            site = Path(dossier)
            self.assertEqual((site / "tv.m3u").read_text(encoding="utf-8"), (site / "playlist.m3u").read_text(encoding="utf-8"))
            listes = json.loads((site / "listes.json").read_text(encoding="utf-8"))
            self.assertEqual(sum(l["nombre"] for l in listes), 3)
            for l in listes:
                self.assertRegex(l["fichier"], r"^listes/[a-z0-9-]+\.m3u$")
                self.assertEqual((site / l["fichier"]).read_text(encoding="utf-8").count("#EXTINF"), l["nombre"])
            self.assertIn('fetch("listes.json")', (site / "partager.html").read_text(encoding="utf-8"))
            page = (Path(dossier) / "films.html").read_text(encoding="utf-8")
            self.assertIn('fetch("films.json")', page)
            self.assertIn("f.video ||", page)

    def test_fichier_des_rayons_valide(self):
        config = films.lire_config_films()
        self.assertTrue(config["rayons"])
        for r in config["rayons"]:
            self.assertIn("mediatype:movies", r["requete"])


class TestDepuisChezMoi(unittest.TestCase):
    def test_enregistrement(self):
        import datetime
        import tempfile
        corps = 'Résultat\n\n```json\n{"ko": ["NCI", "RTI 1", "Inconnue", 3], "ok": 10}\n```\n'
        with tempfile.TemporaryDirectory() as d:
            sortie = Path(d) / "pays.json"
            r = enregistrer_test.enregistrer(corps, CONFIG, sortie, datetime.datetime(2026, 12, 17, 9, 0))
            self.assertEqual(r["ko"], ["NCI", "RTI 1"])
            self.assertEqual(json.loads(sortie.read_text(encoding="utf-8"))["date"], "2026-12-17 09:00 UTC")

    def test_resultat_aberrant_refuse(self):
        import tempfile
        noms = [c["nom"] for g in CONFIG["groupes"] for c in g["chaines"]] + ["Ma chaîne"]
        corps = "```json\n" + json.dumps({"ko": noms, "ok": 0}) + "\n```"
        with tempfile.TemporaryDirectory() as d, self.assertRaises(ValueError):
            enregistrer_test.enregistrer(corps, CONFIG, Path(d) / "pays.json")

    def test_ticket_sans_resultat(self):
        with self.assertRaises(ValueError):
            enregistrer_test.lire_resultat("pas de bloc")

    def test_site_retire_les_chaines_hors_pays(self):
        import tempfile

        def tout(url):
            return faux_archive(url) if "archive.org" in url else faux_telechargement(url)

        with tempfile.TemporaryDirectory() as d:
            pays = Path(d) / "pays.json"
            pays.write_text(json.dumps({"date": "2026-12-17", "ko": ["RTI 1"]}), encoding="utf-8")
            anciens = (iptv.lire_config, films.lire_config_films, iptv.PAYS)
            iptv.lire_config, films.lire_config_films, iptv.PAYS = (lambda: CONFIG), (lambda: CONFIG_FILMS), pays
            try:
                iptv.construire_site(Path(d) / "site", verifier=False, telecharge=tout)
            finally:
                iptv.lire_config, films.lire_config_films, iptv.PAYS = anciens
            site = Path(d) / "site"
            self.assertNotIn("RTI 1", (site / "playlist.m3u").read_text(encoding="utf-8"))
            chaines = json.loads((site / "chaines.json").read_text(encoding="utf-8"))["chaines"]
            self.assertEqual({c["nom"]: c["horsPays"] for c in chaines}["RTI 1"], True)
            self.assertEqual({c["nom"]: c["horsPays"] for c in chaines}["France 24"], False)
            self.assertIn("liens", json.loads((site / "chaines.json").read_text(encoding="utf-8")))

    def test_nom_de_fichier_des_rubriques(self):
        self.assertEqual(iptv.slug("Côte d'Ivoire"), "cote-d-ivoire")
        self.assertEqual(iptv.slug("Films 24h/24"), "films-24h-24")

    def test_chaines_pluto_signalees_illisibles_en_navigateur(self):
        config = {"cors_bloque": ["jmp2.uk", "pluto.tv"]}
        self.assertFalse(iptv.lisible_en_navigateur("https://jmp2.uk/plu-1.m3u8", config))
        self.assertFalse(iptv.lisible_en_navigateur("https://ipv4.pluto.tv/x.m3u8", config))
        self.assertTrue(iptv.lisible_en_navigateur("https://a.amagi.tv/p.m3u8", config))
        self.assertTrue(iptv.lisible_en_navigateur("https://notpluto.tv/p.m3u8", config))


class Serveur(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        chaines = [{"nom": "RTI 1", "groupe": "Côte d'Ivoire", "tvg_id": "RTI1.ci@SD", "logo": "",
                    "url": "https://rti/live.m3u8", "options": []}]
        etat = iptv.Etat(CONFIG, chaines, telecharge=faux_archive)
        etat.remplacer_catalogue(films.charger_catalogue(CONFIG_FILMS, faux_archive))
        cls.serveur = ThreadingHTTPServer(("127.0.0.1", 0), iptv.gestionnaire(etat))
        threading.Thread(target=cls.serveur.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.serveur.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.serveur.shutdown()
        cls.serveur.server_close()

    def lire(self, chemin):
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(self.base + chemin, timeout=5) as rep:
            return rep.headers.get("Content-Type"), rep.read().decode()

    def statut(self, chemin):
        """Statut et en-tête Location, sans suivre les redirections."""
        import http.client
        conn = http.client.HTTPConnection("127.0.0.1", self.serveur.server_address[1], timeout=5)
        conn.request("GET", chemin, headers={"Host": "tv.example", "X-Forwarded-Proto": "https"})
        rep = conn.getresponse()
        rep.read()
        conn.close()
        return rep.status, rep.getheader("Location")

    def test_films(self):
        _, corps = self.lire("/films.json")
        self.assertEqual(json.loads(corps)["rayons"][0]["films"], ["Nosferatu_1922"])
        _, page = self.lire("/films")
        self.assertIn('"films.m3u"', page)
        conn_statut, _ = self.statut("/films.m3u")
        self.assertEqual(conn_statut, 200)
        self.assertEqual(self.statut("/film/Nosferatu_1922/video"),
                         (302, "https://archive.org/download/Nosferatu_1922/Nosferatu%20%281922%29.mp4"))
        self.assertEqual(self.statut("/film/inconnu/video")[0], 404)

    def test_adresse_publique_des_films(self):
        import http.client
        conn = http.client.HTTPConnection("127.0.0.1", self.serveur.server_address[1], timeout=5)
        conn.request("GET", "/films.m3u", headers={"Host": "tv.example", "X-Forwarded-Proto": "https"})
        texte = conn.getresponse().read().decode()
        conn.close()
        self.assertIn("https://tv.example/film/Nosferatu_1922/video", texte)

    def test_playlist(self):
        type_contenu, corps = self.lire("/playlist.m3u")
        self.assertIn("mpegurl", type_contenu)
        self.assertIn('group-title="Côte d\'Ivoire",RTI 1\nhttps://rti/live.m3u8', corps)

    def test_liste_json_et_lecteur(self):
        _, corps = self.lire("/chaines.json")
        self.assertEqual(json.loads(corps)["chaines"][0]["nom"], "RTI 1")
        type_contenu, page = self.lire("/")
        self.assertIn("text/html", type_contenu)
        self.assertIn('"tv.m3u"', page)
        self.assertIn("partager.html", page)
        type_contenu, page = self.lire("/partager.html")
        self.assertIn("text/html", type_contenu)
        type_contenu, _ = self.lire("/qrcode.js")
        self.assertIn("javascript", type_contenu)


class VerificationDesFlux(unittest.TestCase):
    """Faux serveur HLS local : maîtresse -> variante, et une adresse morte."""

    @classmethod
    def setUpClass(cls):
        from http.server import BaseHTTPRequestHandler

        pages = {
            "/maitre.m3u8": "#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1\nvariante.m3u8\n",
            "/variante.m3u8": "#EXTM3U\n#EXT-X-TARGETDURATION:6\n#EXTINF:6,\nseg1.ts\n",
            "/casse.m3u8": "#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1\nabsente.m3u8\n",
            "/bloque.m3u8": None,
        }

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                corps = pages.get(self.path)
                if self.path == "/bloque.m3u8":
                    self.send_response(403)
                    self.end_headers()
                    return
                self.send_response(200 if corps else 404)
                self.end_headers()
                if corps:
                    self.wfile.write(corps.encode())

        cls.serveur = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=cls.serveur.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.serveur.server_address[1]}"
        cls._ancien = urllib.request._opener
        urllib.request.install_opener(urllib.request.build_opener(urllib.request.ProxyHandler({})))

    @classmethod
    def tearDownClass(cls):
        urllib.request.install_opener(cls._ancien)
        cls.serveur.shutdown()
        cls.serveur.server_close()

    def test_flux(self):
        self.assertTrue(iptv.flux_repond({"url": self.base + "/maitre.m3u8", "options": []}, delai=3))
        self.assertFalse(iptv.flux_repond({"url": self.base + "/casse.m3u8", "options": []}, delai=3))
        self.assertFalse(iptv.flux_repond({"url": self.base + "/rien.m3u8", "options": []}, delai=3))
        self.assertEqual(iptv.etat_flux({"url": self.base + "/rien.m3u8", "options": []}, delai=3), iptv.MORT)
        self.assertEqual(iptv.etat_flux({"url": self.base + "/bloque.m3u8", "options": []}, delai=3), iptv.DOUTEUX)
        self.assertEqual(iptv.etat_flux({"url": "https://nexiste-pas.invalid/x.m3u8", "options": []}, delai=3), iptv.MORT)


if __name__ == "__main__":
    unittest.main()
