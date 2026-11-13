"""Le catalogue se construit sans réseau, à partir de réponses TMDB factices."""

import json
import random
import re
import sqlite3
import tempfile
import unittest
from pathlib import Path
from urllib.parse import unquote_plus as unquote

from kino import distant, momo, requetes, serveur, site, wikidata
from kino.base import ouvrir
from kino.catalogue import choisir_bande_annonce, construire
from kino.config import Config
from kino.sources import (liste_visionnages, noter_visionnages, plex_films, plex_historique,
                          trakt_visionnages)
from kino.tmdb import TMDB, choisir


def equipe(*membres):
    return [{"id": i, "name": n, "department": d, "job": j} for i, n, d, j in membres]


DEAKINS = (10, "Roger Deakins", "Camera", "Director of Photography")
VILLENEUVE = (11, "Denis Villeneuve", "Directing", "Director")
WALKER = (12, "Joe Walker", "Editing", "Editor")
GRIP = (13, "Un Machiniste", "Camera", "Grip")
MERCI = (14, "Un Ami", "Crew", "Thanks")

FILMS = {
    1: {"id": 1, "title": "Sicario", "release_date": "2015-09-17", "runtime": 121,
        "credits": {"cast": [{"id": 20, "name": "Emily Blunt", "character": "Kate", "order": 0}],
                    "crew": equipe(DEAKINS, VILLENEUVE, WALKER, GRIP, MERCI)}},
    2: {"id": 2, "title": "Blade Runner 2049", "release_date": "2017-10-04",
        "belongs_to_collection": {"id": 90, "name": "Blade Runner"},
        "credits": {"cast": [], "crew": equipe(DEAKINS, VILLENEUVE, WALKER)}},
    3: {"id": 3, "title": "Skyfall", "release_date": "2012-10-24",
        "credits": {"cast": [], "crew": equipe(DEAKINS, GRIP)}},
    # En salle : Villeneuve à la réalisation, un inconnu à l'image.
    50: {"id": 50, "title": "Dune 3", "release_date": "2026-12-16",
         "credits": {"cast": [], "crew": equipe(VILLENEUVE, (30, "Un Inconnu", "Camera", "Director of Photography"))}},
    # En salle, mais sans aucun lien avec mes films.
    51: {"id": 51, "title": "Sans lien", "release_date": "2026-11-01",
         "credits": {"cast": [], "crew": equipe((31, "Personne", "Directing", "Director"))}},
    # Pas vu : sa fiche n'est lue que pour sa durée (premiers films).
    4: {"id": 4, "title": "Prisoners", "release_date": "2013-09-18", "runtime": 153,
        "credits": {"cast": [], "crew": []}},
}


def filmographie(personne, *films):
    ident, nom, departement, poste = personne
    return {"id": ident, "name": nom, "known_for_department": departement, "biography": "",
            "movie_credits": {"cast": [], "crew": [
                {"id": i, "title": t, "release_date": d, "vote_count": v, "vote_average": 7.8,
                 "genre_ids": g[0] if g else [],
                 "department": departement, "job": poste} for i, t, d, v, *g in films]}}


VUS = [(1, "Sicario", "2015-09-17", 900), (2, "Blade Runner 2049", "2017-10-04", 900)]
PERSONNES = {
    10: filmographie(DEAKINS, *VUS, (3, "Skyfall", "2012-10-24", 900),
                     (4, "Prisoners", "2013-09-18", 900), (5, "Projet annoncé", "", 0),
                     (6, "Film futur", "2999-01-01", 900)),
    11: filmographie(VILLENEUVE, *VUS, (4, "Prisoners", "2013-09-18", 900),
                     (7, "Court confidentiel", "1994-01-01", 3),
                     (9, "Making-of", "2016-01-01", 900, [99]), (14, "Téléfilm", "1998-01-01", 900, [10770])),
    12: filmographie(WALKER, *VUS),
}
SAGAS = {90: {"id": 90, "parts": [
    {"id": 2, "title": "Blade Runner 2049", "release_date": "2017-10-04"},
    {"id": 8, "title": "Blade Runner", "release_date": "1982-06-25"}]}}


VIDEOS = {1: {"results": [
    {"site": "YouTube", "key": "teaser", "type": "Teaser", "iso_639_1": "fr", "official": True},
    {"site": "YouTube", "key": "vo", "type": "Trailer", "iso_639_1": "en", "official": True},
    {"site": "YouTube", "key": "vf", "type": "Trailer", "iso_639_1": "fr", "official": True},
    {"site": "Vimeo", "key": "ailleurs", "type": "Trailer", "iso_639_1": "fr", "official": True}]}}


def faux_sparql(requete):
    """Wikidata hors ligne : Skyfall (pas vu) est un échec en salle adoré, pour l'essai."""
    return {"results": {"bindings": [{
        "tmdb": {"value": "3"}, "box_office": {"value": "50000000"}, "budget": {"value": "100000000"},
        "notes": {"value": "Q105584=92%|Q105584=8.1/10|Q150248=81/100"}}] if '"3"' in requete else []}}


wikidata.interroger = faux_sparql  # aucun test ne sort sur le réseau


class FauxTMDB:
    def __init__(self):
        self.urls = []

    def __call__(self, url, entetes=None):
        self.urls.append(url)
        if "wikidata.org" in url:  # Deakins a un article en français, Villeneuve seulement en anglais
            ids, langue = re.search(r"ids=([^&]+).*sitefilter=(\w\w)wiki", unquote(url)).groups()
            liens = {("Q1", "fr"): "Roger Deakins", ("Q2", "en"): "Denis Villeneuve"}
            return {"entities": {q: {"sitelinks": {f"{langue}wiki": {"title": liens[q, langue]}}
                                     if (q, langue) in liens else {}} for q in ids.split("|")}}
        if "wikipedia.org" in url:  # le titre demandé est redirigé
            return {"query": {"redirects": [{"from": "Roger Deakins", "to": "Roger Alexander Deakins"}],
                              "pages": {"1": {"title": "Roger Alexander Deakins",
                                              "extract": "Roger Deakins ( ), né en 1949, est un directeur"
                                                         " de la photographie britannique.\n\nIl a éclairé Sicario."}}}}
        chemin = url.split("/3", 1)[1].split("?")[0]
        if chemin.endswith("/videos"):
            return VIDEOS.get(int(chemin.split("/")[2]), {"results": []})
        _, genre, ident = chemin.split("/")
        if genre == "find":
            return {"movie_results": [{"id": 3}] if ident == "tt1074638" else []}
        return {"movie": FILMS, "person": PERSONNES, "collection": SAGAS}[genre].get(int(ident))


def catalogue(visionnages, **options):
    con = ouvrir(":memory:")
    faux = FauxTMDB()
    tmdb = TMDB(con, Config(tmdb_jeton="x"), lire=faux)
    ignores = construire(con, Config(), tmdb, visionnages, journal=lambda _: None, **options)
    return con, faux, tmdb, ignores


TRAKT = [
    {"tmdb": 1, "titre": "Sicario", "date": "2020-01-01T20:00:00.000Z"},
    {"tmdb": 1, "titre": "Sicario", "date": "2023-05-05T20:00:00.000Z"},
    {"tmdb": 2, "titre": "Blade Runner 2049", "date": "2021-02-02T20:00:00.000Z"},
    {"tmdb": None, "imdb": "tt1074638", "titre": "Skyfall", "date": "2022-03-03T20:00:00.000Z"},
    {"tmdb": None, "imdb": None, "titre": "Inconnu", "date": "2022-03-04T20:00:00.000Z"},
]


class Catalogue(unittest.TestCase):
    def setUp(self):
        self.con, self.faux, self.tmdb, self.ignores = catalogue(TRAKT)
        self.addCleanup(self.con.close)

    def test_films_vus_et_visionnages(self):
        s = requetes.stats(self.con)
        self.assertEqual(s["films vus"], 3)          # Skyfall retrouvé par son identifiant IMDb
        self.assertEqual(s["visionnages"], 4)        # Sicario vu deux fois
        self.assertEqual(self.ignores, ["Inconnu"])

    def test_filmographies_seulement_pour_qui_revient(self):
        charges = {l["nom"] for l in self.con.execute("SELECT nom FROM personne WHERE filmographie = 1")}
        # Le machiniste revient deux fois mais pas à un poste clé ; Emily Blunt n'apparaît qu'une fois.
        self.assertEqual(charges, {"Roger Deakins", "Denis Villeneuve", "Joe Walker"})

    def test_techniciens(self):
        premier = requetes.techniciens(self.con)[0]
        self.assertEqual((premier["nom"], premier["films"], premier["postes"]), ("Roger Deakins", 3, "image"))
        self.assertEqual([l["nom"] for l in requetes.techniciens(self.con, poste="Editor")], ["Joe Walker"])
        # Le machiniste n'est pas à un poste clé : seulement avec tous=True.
        self.assertNotIn("Un Machiniste", [l["nom"] for l in requetes.techniciens(self.con)])
        self.assertIn("Un Machiniste", [l["nom"] for l in requetes.techniciens(self.con, tous=True)])

    def test_duos(self):
        duos = requetes.duos(self.con)
        self.assertEqual(len(duos), 3)
        paire = next(d for d in duos if {d["a"], d["b"]} == {"Roger Deakins", "Denis Villeneuve"})
        self.assertEqual((paire["vus"], paire["communs"]), (2, 3))   # Prisoners en commun, pas vu

    def test_score_a_rendement_decroissant(self):
        # Une équipe de quatre habitués ne pèse que par ses trois plus présents, chacun en racine.
        r = "Director"
        self.assertAlmostEqual(requetes.score([(13, r, "a"), (16, r, "b"), (14, r, "c"), (10, r, "d")]),
                               4 + 14 ** 0.5 + 13 ** 0.5)
        # 16 films avec une personne : moins de trois fois 2 films.
        self.assertLess(requetes.score([(16, r, "a")]), 3 * requetes.score([(2, r, "a")]))

    def test_poids_des_postes(self):
        # L'image avant la musique, la musique avant les interprètes ; le son ne compte pas.
        image = requetes.score([(4, "Director of Photography", "a")])
        musique = requetes.score([(4, "Original Music Composer", "a")])
        acteur = requetes.score([(4, "Actor", "a")])
        self.assertGreater(image, musique)
        self.assertGreater(musique, acteur)
        self.assertEqual(requetes.score([(4, "Sound Designer", "a")]), 0)
        self.assertEqual(requetes.poids_poste(["Actor", "Director"]), "Director")

    def test_trois_films_au_plus_par_personne(self):
        # Quatre films de plus avec Deakins : seuls trois d'entre eux entrent dans la liste.
        for i in range(30, 34):
            self.con.execute("INSERT INTO film (tmdb_id, titre, date_sortie, votes) VALUES (?, ?, '2000-01-01', 900)",
                             (i, f"Deakins {i}"))
            self.con.execute("INSERT INTO credit (film_id, personne_id, departement, poste, cle)"
                             " VALUES (?, 10, 'Camera', 'Director of Photography', 1)", (i,))
        titres = [l["titre"] for l in requetes.a_voir(self.con, aujourdhui="2026-01-01")]
        self.assertEqual(sum(1 for t in titres if "Deakins" in t or t == "Prisoners"), 3)

    def test_poste_principal(self):
        self.assertEqual(requetes._principal("Editor,Director,Screenplay"), "Director")

    def test_a_voir(self):
        resultat = requetes.a_voir(self.con, aujourdhui="2026-01-01")
        # Ni le projet sans date, ni le film futur, ni le court à trois votes, ni la saga seule,
        # ni le making-of, ni le téléfilm.
        self.assertEqual([l["titre"] for l in resultat], ["Prisoners"])
        self.assertEqual(resultat[0]["score"], 3.1)                     # √3 (Deakins) + √2 (Villeneuve)
        self.assertEqual(resultat[0]["raisons"],
                         ["Roger Deakins (image, 3 vus)", "Denis Villeneuve (réalisation, 2 vus)"])

    def test_personne_vus_sur_total(self):
        p = requetes.personne(self.con, "deakins")
        self.assertEqual((p["vus"], p["total"]), (3, 5))
        self.assertEqual([f["titre"] for f in p["films"] if f["vu"]],
                         ["Skyfall", "Sicario", "Blade Runner 2049"])
        self.assertIsNone(requetes.personne(self.con, "Blunt")["total"])

    def test_une_saga_compte_pour_un(self):
        # Sicario rangé dans la saga de Blade Runner 2049 : les deux ne font plus qu'une oeuvre.
        self.con.execute("UPDATE film SET saga_id = 90 WHERE tmdb_id = 1")
        deakins = next(l for l in requetes.techniciens(self.con) if l["nom"] == "Roger Deakins")
        self.assertEqual(deakins["films"], 2)
        # Deakins et Villeneuve ne se croisent plus que dans une oeuvre vue : plus un duo.
        self.assertFalse([d for d in requetes.duos(self.con) if "Denis Villeneuve" in (d["a"], d["b"])])
        prisoners = requetes.a_voir(self.con, aujourdhui="2026-01-01")[0]
        self.assertEqual((prisoners["score"], prisoners["raisons"]), (1.4, ["Roger Deakins (image, 2 vus)"]))
        self.assertEqual(requetes.personne(self.con, "deakins")["vus"], 3)   # la fiche compte les films

    def test_genres_et_catalogue_recree(self):
        self.assertEqual(self.con.execute("SELECT genres FROM film WHERE tmdb_id = 9").fetchone()[0], "99")
        # Une base au schéma ancien (sans genres) est remise à jour par la reconstruction.
        self.con.executescript("DROP VIEW vu; DROP TABLE film; CREATE TABLE film (tmdb_id INTEGER PRIMARY KEY);")
        construire(self.con, Config(), self.tmdb, TRAKT[:1], journal=lambda _: None)
        self.assertIn("genres", [c[1] for c in self.con.execute("PRAGMA table_info(film)")])

    def test_saga(self):
        liens = self.con.execute("SELECT film_a, film_b, type FROM lien_film").fetchall()
        self.assertEqual([tuple(l) for l in liens], [(2, 8, "saga")])

    def test_reconstruction_depuis_le_cache(self):
        avant = len(self.faux.urls)
        construire(self.con, Config(), self.tmdb, TRAKT[:1], journal=lambda _: None)
        self.assertEqual(len(self.faux.urls), avant)                 # aucun nouvel appel
        self.assertEqual(requetes.stats(self.con)["films vus"], 1)   # le catalogue suit la source

    def test_le_jeton_ne_va_pas_dans_le_cache(self):
        con = ouvrir(":memory:")
        self.addCleanup(con.close)
        TMDB(con, Config(tmdb_cle="SECRET"), lire=FauxTMDB()).film(1)
        self.assertNotIn("SECRET", con.execute("SELECT cle || corps FROM cache").fetchone()[0])


class Plex(unittest.TestCase):
    def test_plex_complete_trakt(self):
        plex = [
            {"tmdb": 1, "titre": "Sicario", "vu": True, "date": "2023-05-05T22:10:00Z"},   # déjà dans Trakt
            {"tmdb": 3, "titre": "Skyfall", "vu": True, "date": "2024-06-06T21:00:00Z"},   # Plex seul
            {"tmdb": 2, "titre": "Blade Runner 2049", "vu": False, "date": None},
        ]
        con, *_ = catalogue(TRAKT[:2], plex=plex)
        self.addCleanup(con.close)
        sources = [tuple(l) for l in con.execute(
            "SELECT film_id, source FROM visionnage ORDER BY film_id, date")]
        self.assertEqual(sources, [(1, "trakt"), (1, "trakt"), (3, "plex")])
        # Blade Runner 2049, pas vu, est connu par les filmographies : il est marqué disponible aussi.
        self.assertEqual(con.execute("SELECT COUNT(*) FROM film WHERE dans_plex = 1").fetchone()[0], 3)
        self.assertTrue(requetes.a_voir(con, votes_min=0)[0]["dans_plex"])

    def test_lecture_des_reponses(self):
        def lire(url, entetes=None):
            if url.endswith("/library/sections"):
                return {"MediaContainer": {"Directory": [{"type": "movie", "key": "1"},
                                                         {"type": "show", "key": "2"}]}}
            return {"MediaContainer": {"Metadata": [
                {"title": "Sicario", "viewCount": 1, "lastViewedAt": 1700000000,
                 "Guid": [{"id": "imdb://tt3397884"}, {"id": "tmdb://273481"}]},
                {"title": "Jamais vu", "Guid": []}]}}
        films = list(plex_films(Config(plex_url="http://plex", plex_jeton="x"), lire))
        self.assertEqual(films[0], {"tmdb": 273481, "imdb": "tt3397884", "titre": "Sicario",
                                    "vu": True, "date": "2023-11-14T22:13:20Z"})
        self.assertEqual((films[1]["tmdb"], films[1]["vu"]), (None, False))


class Site(unittest.TestCase):
    def setUp(self):
        self.con, *_ = catalogue(TRAKT)
        self.addCleanup(self.con.close)
        dossier = tempfile.TemporaryDirectory()
        self.addCleanup(dossier.cleanup)
        self.dossier = Path(dossier.name) / "site"
        self.pages = site.generer(self.con, self.dossier, jour="2026-01-01")

    def lire(self, chemin):
        return (self.dossier / chemin).read_text(encoding="utf-8")

    def test_pages(self):
        for chemin in ("index.html", "a-voir.html", "kino.css", "kino.js", "film/1.html", "personne/10.html"):
            self.assertTrue((self.dossier / chemin).is_file(), chemin)
        # Un film connu seulement par une filmographie a aussi sa page.
        self.assertTrue((self.dossier / "film/4.html").is_file())
        # Le machiniste n'a qu'un poste secondaire, mais revient dans deux films : il a sa page.
        self.assertTrue((self.dossier / "personne/13.html").is_file())

    def test_fiche_film(self):
        sicario = self.lire("film/1.html")
        self.assertIn('<a href="/personne/10.html">Roger Deakins</a> <span class=compteur>3 de tes films</span>', sicario)
        self.assertIn("<details><summary>Image (1)</summary>", sicario)        # le reste, replié
        self.assertIn("Vu le 1 janvier 2020, 5 mai 2023", sicario)
        prisoners = self.lire("film/4.html")
        self.assertIn("Générique partiel", prisoners)
        self.assertIn("Relié à tes films par", prisoners)

    def test_fiche_personne(self):
        deakins = self.lire("personne/10.html")
        self.assertIn("Vus 3 sur 4", deakins)                 # le film futur et le projet sans date exclus
        self.assertLess(deakins.index("Tes films"), deakins.index("À découvrir"))
        self.assertIn("Prisoners", deakins.split("À découvrir")[1])
        self.assertIn("Collaborateurs réguliers", deakins)

    def test_fil_stable_sur_la_journee(self):
        d = site.Donnees(self.con, "2026-01-01")
        self.assertEqual(site.fil(d, "2026-01-01"), site.fil(d, "2026-01-01"))
        rubriques = {titre: cartes for titre, _, cartes, _ in site.fil(d, "2026-01-01")}
        self.assertIn("Vu le 5 mai 2023", rubriques["Tes derniers films"][0])
        # Villeneuve : deux de mes films réalisés, Prisoners à découvrir.
        self.assertEqual(len(rubriques["Réalisateurs à suivre"]), 1)
        self.assertIn("Vus 2 sur 4", rubriques["Réalisateurs à suivre"][0])
        self.assertIn('class="carte personne"', rubriques["Réalisateurs à suivre"][0])
        self.assertEqual({f for t, *_, f in site.fil(d, "2026-01-01") if t.endswith("à suivre")}, {"personnes"})
        # Deakins, à l'image, chez les artisans ; Villeneuve n'y est pas une seconde fois.
        self.assertIn("Roger Deakins", "".join(rubriques["Artisans à suivre"]))
        self.assertNotIn("Denis Villeneuve</a></h2>", "".join(rubriques["Artisans à suivre"]))
        self.assertNotIn("Déjà sur ton Plex", rubriques)        # rien sur Plex : rubrique masquée
        self.assertNotIn("À revoir", rubriques)

    def test_premiers_films(self):
        d = site.Donnees(self.con, "2026-01-01")
        # Villeneuve : son court (durée inconnue, 3 votes), le making-of et le téléfilm ne
        # comptent pas ; son premier long, Prisoners (153 min), n'est pas vu.
        self.assertEqual(d.films[4]["duree"], 153)
        self.assertEqual([(p, i) for p, i, _ in site.premiers_films(d)], [(11, 4)])
        carte = site._carte_premier_film(d, *site.premiers_films(d)[0])
        self.assertIn('Le premier film de <a href="/personne/11.html">Denis Villeneuve</a>, avant', carte)
        # Premier film déjà vu : rien à proposer.
        self.con.execute("UPDATE film SET date_sortie = '2010-01-01' WHERE tmdb_id = 1")
        self.assertEqual(site.premiers_films(site.Donnees(self.con, "2026-01-01")), [])

    def test_cinema_du_jour(self):
        d = site.Donnees(self.con, "2026-01-01")
        self.assertEqual(site.cinema_du_jour(d, random.Random(1)), (None, []))   # langues inconnues
        self.con.execute("UPDATE film SET langue = 'ja' WHERE tmdb_id = 4")
        self.con.execute("UPDATE film SET langue = 'en' WHERE tmdb_id = 2")
        ancien, site.MIN_PAR_PAYS = site.MIN_PAR_PAYS, 1
        self.addCleanup(setattr, site, "MIN_PAR_PAYS", ancien)
        d = site.Donnees(self.con, "2026-01-01")
        self.assertEqual(site.cinema_du_jour(d, random.Random(1)), ("japonais", [4]))

    def test_phrases(self):
        d = site.Donnees(self.con, "2026-01-01")
        recommandation = next(c for _, _, cartes, _ in site.fil(d, "2026-01-01") for c in cartes
                              if "Recommandé car" in c)
        # Prisoners : Deakins avec un exemple tiré de mes films, Villeneuve en bref.
        self.assertIn('Recommandé car <a href="/personne/10.html">Roger Deakins</a> en signe l\'image, comme', recommandation)
        self.assertIn("et 2 autres de tes films ; <a href=\"/personne/11.html\">Denis Villeneuve</a> le réalise.",
                      recommandation)
        # Un exemple n'est donné que pour le même poste : Emily Blunt ne réalise rien dans mes films.
        blunt = site.phrase_liens(d, [(20, "Director")])
        self.assertNotIn("comme", blunt)
        self.assertIn('le réalise ; tu as déjà vu <a href="/film/1.html">Sicario</a> (interprétation).', blunt)
        # Scénario, écriture et histoire valent le même métier.
        self.assertEqual(site._films_cles_vus(d, 11, poste="Writer"), [])
        self.assertEqual(len(site._films_cles_vus(d, 11, poste="Director")), 2)
        # Sur un film vu, l'exemple n'est jamais le film lui-même.
        sicario = site._carte_film_vu(d, 1, "Vu")
        self.assertNotIn('comme <a href="/film/1.html">', sicario)

    def test_recherche(self):
        index = json.loads(self.lire("recherche.json"))
        adresses = [e[1] for e in index]
        self.assertLess(adresses.index("/film/1.html"), adresses.index("/film/4.html"))   # vus d'abord
        self.assertIn(["/film/1.html", "2015 · vu"], [e[1:3] for e in index])
        self.assertIn(["Roger Deakins", "/personne/10.html"], [e[:2] for e in index])
        self.assertIn("blade runner", next(e[3] for e in index if e[1] == "/film/2.html"))

    def test_regeneration_remplace_tout(self):
        (self.dossier / "film" / "orphelin.html").write_text("x", encoding="utf-8")
        site.generer(self.con, self.dossier, jour="2026-01-01")
        self.assertFalse((self.dossier / "film" / "orphelin.html").exists())


class EnSalle(unittest.TestCase):
    def test_a_l_affiche(self):
        # Sicario est vu : en salle ou non, il n'est pas proposé.
        con, *_ = catalogue(TRAKT, a_l_affiche=[50, 51, 1])
        self.addCleanup(con.close)
        d = site.Donnees(con, "2026-12-20")
        self.assertEqual([i for i, _ in site.a_l_affiche(d)], [50])
        carte = site._carte_en_salle(d, *site.a_l_affiche(d)[0])
        self.assertIn("En salle · sorti le 16 décembre 2026", carte)
        self.assertIn('Recommandé car <a href="/personne/11.html">Denis Villeneuve</a> le réalise, comme', carte)
        self.assertEqual(con.execute("SELECT a_l_affiche FROM film WHERE tmdb_id = 1").fetchone()[0], 0)
        rubriques = {t: c for t, _, c, _ in site.fil(d, "2026-12-20")}
        self.assertEqual(len(rubriques["À l'affiche"]), 1)


class Animation(unittest.TestCase):
    # Une même personne : voix dans deux films d'animation, réalisatrice d'un film en prises de vues réelles.
    VUES = [(1, "Actor", True), (2, "Actor", True), (3, "Director", False)]

    def test_voix_et_costumes_ne_relient_que_l_animation(self):
        self.assertEqual(requetes.compter(self.VUES, "Actor", True), 2)
        self.assertEqual(requetes.compter(self.VUES, "Actor", False), 1)
        self.assertEqual(requetes.compter(self.VUES, "Costume Design", False), 1)

    def test_les_autres_postes_traversent(self):
        # Ses voix ne comptent pas pour un film qu'elle réalise en prises de vues réelles…
        self.assertEqual(requetes.compter(self.VUES, "Director", False), 1)
        # …mais réaliser compte pour l'animation comme pour le reste.
        self.assertEqual(requetes.compter(self.VUES, "Director", True), 3)
        self.assertTrue(requetes.relie("Editor", True, "Editor", False))

    def test_genres(self):
        self.assertTrue(requetes.est_anime("12,16,35"))
        self.assertFalse(requetes.est_anime("161"))
        self.assertFalse(requetes.est_anime(None))


class Distant(unittest.TestCase):
    def test_sans_mediabox_rien_ne_part(self):
        appels = []
        distant.rapatrier(Config(), ["vus.tsv"], appels.append)
        distant.publier(Config(), "site", appels.append)
        self.assertEqual(appels, [])

    def test_commandes(self):
        appels = []
        config = Config(distant="root@mediabox:/opt/kino")
        distant.rapatrier(config, ["vus.tsv", "notes.tsv"], appels.append)
        distant.renvoyer(config, "vus.tsv", appels.append)
        distant.publier(config, "site", appels.append)
        self.assertEqual(appels[0][-2:], ["root@mediabox:/opt/kino/vus.tsv", "vus.tsv"])
        self.assertEqual(appels[2][-2:], ["vus.tsv", "root@mediabox:/opt/kino/vus.tsv"])
        self.assertEqual(appels[3][-2:], ["site/", "root@mediabox:/opt/kino/site/"])
        self.assertIn("--delete", appels[3])
        self.assertEqual(appels[4][-1], "root@mediabox:/opt/kino/kino/")
        self.assertEqual(appels[5][-2], "root@mediabox")
        self.assertIn("systemctl restart kino", appels[5][-1])


class Serveur(unittest.TestCase):
    def setUp(self):
        self.vus = Path(tempfile.mkdtemp()) / "vus.tsv"

    def test_noter(self):
        self.assertEqual(serveur.noter(self.vus, {"film": 27205, "date": "2026-11-12", "titre": "Inception"}), 1)
        self.assertEqual(serveur.noter(self.vus, {"film": 27205, "date": "2026-11-12", "titre": "Inception"}), 0)
        self.assertEqual(serveur.noter(self.vus, {"film": 603, "titre": "Matrix\tpiégé\n"}), 1)
        self.assertEqual([(v["tmdb"], v["date"], v["titre"]) for v in liste_visionnages(self.vus)],
                         [(27205, "2026-11-12", "Inception"), (603, "", "Matrix piégé")])

    def test_demandes_refusees(self):
        for demande in ({"film": "27205"}, {"film": -1}, {"film": 1, "date": "hier"}, {}):
            with self.assertRaises((ValueError, KeyError)):
                serveur.noter(self.vus, demande)
        self.assertFalse(self.vus.exists())

    def test_boutons_seulement_sur_les_films_pas_vus(self):
        con, *_ = catalogue(TRAKT)
        self.addCleanup(con.close)
        d = site.Donnees(con, "2026-01-01")
        self.assertIn('class=marquer data-film="4"', site.page_film(d, 4))
        self.assertNotIn("class=marquer", site.page_film(d, 1))


class BandeAnnonce(unittest.TestCase):
    def test_choix_et_fiche(self):
        con, *_ = catalogue(TRAKT)
        self.addCleanup(con.close)
        self.assertEqual(con.execute("SELECT bande_annonce FROM film WHERE tmdb_id = 1").fetchone()[0], "vo")
        d = site.Donnees(con, "2026-01-01")
        self.assertIn('data-video="vo"', site.page_film(d, 1))
        # Film japonais : la VO japonaise, sinon l'anglaise avant la française.
        videos = VIDEOS[1]["results"] + [
            {"site": "YouTube", "key": "ja", "type": "Trailer", "iso_639_1": "ja", "official": False}]
        self.assertEqual(choisir_bande_annonce(videos, "ja"), "ja")
        self.assertEqual(choisir_bande_annonce(VIDEOS[1]["results"], "ja"), "vo")
        self.assertNotIn("Bande-annonce", site.page_film(d, 2))


class ParTravail(unittest.TestCase):
    def test_groupes(self):
        departements = {1: {"Directing", "Production"}, 2: {"Production"}, 3: {"Acting"}, 4: {"Production"}}
        self.assertEqual(site._par_travail([1, 2, 3, 4], departements),
                         [("Production", [2, 4]), ("Directing", [1]), ("Acting", [3])])
        self.assertEqual(site._par_travail([1, 2, 3, 4], departements, "Acting")[0], ("Acting", [3]))

    def test_propre_role(self):
        for role in ("Self", "self", "Himself - Interviewee", "Self (archive footage)", "(archive footage)",
                     "Steven Spielberg / Famous Director"):
            self.assertTrue(site.dans_son_propre_role(role, "Steven Spielberg"), role)
        for role in ("Tourist at Airport (uncredited)", "", "Selfridge"):
            self.assertFalse(site.dans_son_propre_role(role, "Steven Spielberg"), role)


class Remerciements(unittest.TestCase):
    def test_pas_de_credit(self):
        con, *_ = catalogue(TRAKT)
        self.addCleanup(con.close)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM credit WHERE poste = 'Thanks'").fetchone()[0], 0)


class Cultes(unittest.TestCase):
    def test_notes(self):
        self.assertEqual(wikidata.lire_notes("Q105584=8.1/10|Q150248=71/100|Q105584=87%"), (87, 71))
        self.assertEqual(wikidata.lire_notes(""), (None, None))

    def test_films_cultes(self):
        con, *_ = catalogue(TRAKT[:3])  # Skyfall n'est pas vu
        self.addCleanup(con.close)
        self.assertEqual([(l["titre"], l["box_office"], l["rotten"], l["metacritic"])
                          for l in requetes.films_cultes(con)], [("Skyfall", 50000000, 92, 81)])
        con.execute("UPDATE film SET box_office = 300000000 WHERE tmdb_id = 3")  # rentable : pas culte
        self.assertEqual(requetes.films_cultes(con), [])
        con.execute("UPDATE film SET box_office = 1000000 WHERE tmdb_id = 3")  # sorti en streaming
        self.assertEqual(requetes.films_cultes(con), [])

    def test_carte(self):
        con, *_ = catalogue(TRAKT[:3])
        self.addCleanup(con.close)
        rubriques = {r[0]: r[2] for r in site.fil(site.Donnees(con, "2026-01-01"), "2026-01-01")}
        carte = rubriques["Films cultes"][0]
        self.assertIn("Skyfall", carte)
        self.assertIn("Recommandé car", carte)
        self.assertNotIn("Metacritic", carte)


class Wikipedia(unittest.TestCase):
    def test_biographies(self):
        PERSONNES[10]["external_ids"] = {"wikidata_id": "Q1"}
        PERSONNES[11]["external_ids"] = {"wikidata_id": "Q2"}
        PERSONNES[11]["biography"] = "Biographie TMDB en français."
        self.addCleanup(lambda: [PERSONNES[i].pop("external_ids") for i in (10, 11)])
        self.addCleanup(PERSONNES[11].pop, "biography")
        con, faux, *_ = catalogue(TRAKT)
        self.addCleanup(con.close)
        bios = {l["tmdb_id"]: (l["biographie"], l["bio_source"]) for l in con.execute(
            "SELECT tmdb_id, biographie, bio_source FROM personne WHERE tmdb_id IN (10, 11)")}
        self.assertEqual(bios[10], ("Roger Deakins, né en 1949, est un directeur de la photographie britannique."
                                    "\nIl a éclairé Sicario.", "https://fr.wikipedia.org/wiki/Roger_Deakins"))
        # TMDB en français passe avant Wikipédia en anglais.
        self.assertEqual(bios[11], ("Biographie TMDB en français.", None))
        self.assertIn("Source : <a href=\"https://fr.wikipedia.org/wiki/Roger_Deakins\">Wikipédia</a>",
                      site.page_personne(site.Donnees(con, "2026-01-01"), 10))


class Momo(unittest.TestCase):
    """Index Momo factice : mêmes tables que celui de momo-rag (chunks, words, cards)."""

    def setUp(self):
        self.con, *_ = catalogue(TRAKT)
        self.addCleanup(self.con.close)
        dossier = Path(tempfile.mkdtemp())
        self.index, self.json = dossier / "index.sqlite", dossier / "momo.json"
        i = sqlite3.connect(self.index)
        i.executescript("""CREATE TABLE chunks (path, meta, text, vector);
            CREATE VIRTUAL TABLE words USING fts5(text, tokenize='unicode61 remove_diacritics 2');
            CREATE TABLE cards (path, hash, meta, card, vector);""")
        for n, (ident, titre, texte) in enumerate([
                ("a1", "Sicario, critique", "Avec Sicario, Denis Villeneuve filme la frontière."),
                ("a2", "Villeneuve, une carrière", "De Sicario à Blade Runner 2049, Villeneuve…"),
                ("a3", "Sans rapport", "Un article sur la cuisine."),
                ("a4", "Portrait de Roger Deakins", "Roger Deakins éclaire Sicario.")], 1):
            meta = json.dumps({"id": ident, "title": titre, "site": "revue.fr"})
            i.execute("INSERT INTO chunks (rowid, path, meta, text) VALUES (?, '', ?, ?)", (n, meta, texte))
            i.execute("INSERT INTO words (rowid, text) VALUES (?, ?)", (n, texte))
            i.execute("INSERT INTO cards (path, meta, card) VALUES ('', ?, 'résumé')", (meta,))
        i.commit()
        i.close()
        self.config = Config(momo=str(self.json), momo_index=str(self.index), momo_modele="essai")
        self.lus = []

        def juger(texte, modele):
            self.lus.append(texte)
            return [1] if "Sicario, critique" in texte else [10] if "Portrait" in texte else []
        original, momo.juger = momo.juger, juger
        self.addCleanup(setattr, momo, "juger", original)

    def test_candidats(self):
        index = sqlite3.connect(self.index)
        self.addCleanup(index.close)
        articles, _ = momo.candidats(self.con, index)
        self.assertEqual(sorted(articles), ["a1", "a2"])  # a4 ne nomme pas le réalisateur
        self.assertEqual(sorted(articles["a2"][2]), [1, 2])
        articles, fiches = momo.candidats_personnes(self.con, index)
        self.assertEqual(sorted(fiches), [10, 11, 12])  # deux films vus à un poste important
        self.assertEqual({a: v[2] for a, v in articles.items()}, {"a1": [11], "a4": [10]})

    def test_relier_puis_ne_relire_que_le_nouveau(self):
        momo.relier(self.con, self.config)
        self.assertEqual(len(self.lus), 4)  # 2 articles pour les films, 2 pour les personnes
        films, personnes = momo.consacres(self.json)
        self.assertEqual(films, {1: [{"id": "a1", "titre": "Sicario, critique", "site": "revue.fr"}]})
        self.assertEqual(list(personnes), [10])
        momo.relier(self.con, self.config)
        self.assertEqual(len(self.lus), 4)  # rien de changé : rien à relire

    def test_fiche_film(self):
        momo.relier(self.con, self.config)
        d = site.Donnees(self.con, "2026-01-01", momo.consacres(self.json))
        self.assertIn('<a href="feuillet://read/a1">Sicario, critique</a>', site.page_film(d, 1))
        self.assertNotIn("Dans Momo", site.page_film(d, 2))
        self.assertIn('<a href="feuillet://read/a4">Portrait de Roger Deakins</a>', site.page_personne(d, 10))
        self.assertNotIn("Dans Momo", site.page_personne(d, 11))
        self.assertEqual(momo.consacres(Path(self.json).with_name("absent.json")), ({}, {}))


class Liste(unittest.TestCase):
    def ecrire(self, texte):
        dossier = tempfile.TemporaryDirectory()
        self.addCleanup(dossier.cleanup)
        chemin = Path(dossier.name) / "vus.tsv"
        chemin.write_text(texte, encoding="utf-8")
        return chemin

    def test_lecture(self):
        chemin = self.ecrire("# commentaire\n\n1\t2024-03-10\tSicario\n3\t\tSkyfall\n2\n")
        self.assertEqual(list(liste_visionnages(chemin)), [
            {"tmdb": 1, "titre": "Sicario", "date": "2024-03-10", "source": "liste"},
            {"tmdb": 3, "titre": "Skyfall", "date": "", "source": "liste"},
            {"tmdb": 2, "titre": "", "date": "", "source": "liste"},
        ])

    def test_fichier_absent_ou_mal_forme(self):
        self.assertEqual(list(liste_visionnages("nulle-part.tsv")), [])
        with self.assertRaises(SystemExit):
            list(liste_visionnages(self.ecrire("Sicario\t2024-03-10\n")))

    def test_vu_sans_date(self):
        con, *_ = catalogue(list(liste_visionnages(self.ecrire("1\t2024-03-10\tSicario\n3\t\tSkyfall\n"))))
        self.addCleanup(con.close)
        self.assertEqual([tuple(l) for l in con.execute(
            "SELECT film_id, date, source FROM visionnage ORDER BY film_id")],
            [(1, "2024-03-10", "liste"), (3, "", "liste")])
        self.assertEqual(requetes.stats(con)["films vus"], 2)


    def test_noter(self):
        dossier = tempfile.TemporaryDirectory()
        self.addCleanup(dossier.cleanup)
        chemin = Path(dossier.name) / "vus.tsv"
        self.assertEqual(noter_visionnages(chemin, [(1, "2024-03-10", "Sicario"), (3, "", "Skyfall")]), 2)
        self.assertTrue(chemin.read_text(encoding="utf-8").startswith("#"))
        # Déjà noté le même jour : rien ; autre jour : un nouveau visionnage.
        self.assertEqual(noter_visionnages(chemin, [(1, "2024-03-10", "Sicario"), (1, "2025-01-01", "Sicario")]), 1)
        self.assertEqual([(v["tmdb"], v["date"]) for v in liste_visionnages(chemin)],
                         [(1, "2024-03-10"), (3, ""), (1, "2025-01-01")])


class Choix(unittest.TestCase):
    RESULTATS = [
        {"id": 1, "title": "Ghost in the Shell", "original_title": "攻殻機動隊", "release_date": "1995-11-18"},
        {"id": 2, "title": "Ghost in the Shell", "original_title": "Ghost in the Shell", "release_date": "2017-03-29"},
        {"id": 3, "title": "Le Tombeau des lucioles", "original_title": "火垂るの墓", "release_date": "1988-04-16"},
    ]

    def test_titre_exact_et_unique(self):
        self.assertEqual(choisir(self.RESULTATS, "le tombeau des LUCIOLES")["id"], 3)
        self.assertEqual(choisir(self.RESULTATS, "火垂るの墓")["id"], 3)

    def test_homonymes_departages_par_l_annee(self):
        self.assertIsNone(choisir(self.RESULTATS, "Ghost in the Shell"))
        self.assertEqual(choisir(self.RESULTATS, "Ghost in the Shell", 1995)["id"], 1)

    def test_titre_approchant(self):
        self.assertIsNone(choisir(self.RESULTATS, "Tombeau"))


class PlexCompte(unittest.TestCase):
    def test_historique_en_ligne(self):
        pages = {
            None: {"nodes": [
                {"date": "2026-11-12T10:47:12Z", "metadataItem": {"id": "a", "title": "Raiders", "type": "MOVIE"}},
                {"date": "2026-11-11T21:03:00Z", "metadataItem": {"id": "e", "title": "Épisode", "type": "EPISODE"}},
            ], "pageInfo": {"hasNextPage": True, "endCursor": "p2"}},
            "p2": {"nodes": [
                {"date": "2026-11-10T09:00:00Z", "metadataItem": {"id": "b", "title": "Sans guid", "type": "MOVIE"}},
                {"date": "2024-05-18T14:56:00Z", "metadataItem": {"id": "c", "title": "Trop ancien", "type": "MOVIE"}},
            ], "pageInfo": {"hasNextPage": True, "endCursor": "p3"}},
        }
        demandes = []

        def lire(url, entetes=None, corps=None):
            demandes.append(url)
            if corps is not None:
                return {"data": {"activityFeed": pages[corps["variables"]["apres"]]}}
            guids = {"a": [{"id": "imdb://tt0082971"}, {"id": "tmdb://85"}], "b": []}[url.split("/")[-1].split("?")[0]]
            return {"MediaContainer": {"Metadata": [{"Guid": guids}]}}

        films = list(plex_historique(Config(plex_jeton="x"), "2026-11-01", lire))
        self.assertEqual([(f["tmdb"], f["titre"], f["date"]) for f in films],
                         [(85, "Raiders", "2026-11-12T10:47:12Z"), (None, "Sans guid", "2026-11-10T09:00:00Z")])
        # Arrêt au premier élément antérieur à la date : ni sa fiche ni la page suivante.
        self.assertFalse([u for u in demandes if u.endswith("/c?includeGuids=1")])
        self.assertEqual(sum(1 for u in demandes if "community" in u), 2)


class Trakt(unittest.TestCase):
    def test_pagination(self):
        pages = {1: [{"watched_at": "2020-01-01T00:00:00.000Z",
                      "movie": {"title": "Sicario", "ids": {"tmdb": 1, "imdb": "tt3397884"}}}], 2: []}
        appels = []

        def lire(url, entetes=None):
            appels.append((url, entetes))
            return pages[int(url.split("page=")[1].split("&")[0])]
        vus = list(trakt_visionnages(Config(trakt_client_id="id", trakt_utilisateur="moi"), lire))
        self.assertEqual(vus, [{"tmdb": 1, "imdb": "tt3397884", "titre": "Sicario",
                                "date": "2020-01-01T00:00:00.000Z"}])
        self.assertEqual(len(appels), 2)
        self.assertEqual(appels[0][1]["trakt-api-key"], "id")

    def test_nom_de_profil(self):
        appels = []
        list(trakt_visionnages(Config(trakt_client_id="id", trakt_utilisateur="Jean_Dupont.42"),
                               lambda url, entetes=None: appels.append(url) or []))
        self.assertIn("/users/jean-dupont-42/history", appels[0])


if __name__ == "__main__":
    unittest.main()
