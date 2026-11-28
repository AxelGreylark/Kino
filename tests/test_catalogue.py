"""Le catalogue se construit sans réseau, à partir de réponses TMDB factices."""

import json
import random
import re
import sqlite3
import tempfile
import unittest
from unittest import mock
from pathlib import Path
from urllib.parse import unquote_plus as unquote

from kino import cahiers, notes_chronicart, distant, interets, itunes, momo, requetes, serveur, site, sources, telerama, wikidata
from kino.base import ouvrir
from kino.catalogue import choisir_bande_annonce, construire, lire_nyt, sortie_fr
from kino.config import Config
from kino.reseau import ErreurReseau
from kino.sources import (lire_marques, lire_notes, liste_visionnages, noter_visionnages, plex_films, plex_historique,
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
    """Wikidata hors ligne : Skyfall (pas vu) est un échec en salle adoré, pour l'essai ;
    Dune 3, en salle, a un identifiant AlloCiné ; Prisoners a été sélectionné à Venise."""
    if "P1344" in requete:
        return {"results": {"bindings": [{"tmdb": {"value": "4"}, "fest": {"value": "http://www.wikidata.org/entity/Q49024"}}]}}
    if "P166" in requete:  # Skyfall, Palme d'or pour l'essai
        return {"results": {"bindings": [{"tmdb": {"value": "3"}, "prix": {"value": "http://www.wikidata.org/entity/Q179808"}}]}}
    if "P1265" in requete:
        return {"results": {"bindings": [{"tmdb": {"value": "50"}, "allocine": {"value": "123456"}}]
                            if '"50"' in requete else []}}
    return {"results": {"bindings": [{
        "tmdb": {"value": "3"}, "box_office": {"value": "50000000"}, "budget": {"value": "100000000"},
        "notes": {"value": "Q105584=92%|Q105584=8.1/10|Q150248=81/100"}}] if '"3"' in requete else []}}


wikidata.interroger = faux_sparql  # aucun test ne sort sur le réseau


# Dates de sortie par pays : Dune 3 sort en France le 18 déc., deux jours après sa première date TMDB.
SORTIES = {50: {"results": [{"iso_3166_1": "US", "release_dates": [{"type": 3, "release_date": "2026-12-01T00:00:00.000Z"}]},
                            {"iso_3166_1": "FR", "release_dates": [{"type": 1, "release_date": "2026-11-01T00:00:00.000Z"},
                                                                   {"type": 3, "release_date": "2026-12-18T00:00:00.000Z"}]}]}}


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
        if chemin == "/discover/movie":  # cinéma indépendant : un film inconnu du catalogue
            return {"results": [{"id": 70, "title": "Petit Film", "release_date": "2019-05-01", "vote_count": 300,
                                 "genre_ids": [18]}] if "page=1&" in url and "with_keywords" in url else []}
        if chemin.endswith("/keywords"):
            return {"keywords": [{"id": 1, "name": "border"}]} if chemin.startswith("/movie/1/") else {"keywords": []}
        if chemin.endswith("/videos"):
            return VIDEOS.get(int(chemin.split("/")[2]), {"results": []})
        if chemin.endswith("/release_dates"):
            return SORTIES.get(int(chemin.split("/")[2]), {"results": []})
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

    def test_filmographie_des_realisatrices_des_un_film(self):
        realisatrice = {"id": 40, "name": "Une Réalisatrice", "department": "Directing", "job": "Director", "gender": 1}
        skyfall = {**FILMS[3], "credits": {"cast": [], "crew": FILMS[3]["credits"]["crew"] + [realisatrice]}}
        personne = {**filmographie((40, "Une Réalisatrice", "Directing", "Director"),
                                   (3, "Skyfall", "2012-10-24", 900), (41, "Son autre film", "2018-01-01", 300)),
                    "gender": 1}
        # Aussi pour un film en salle, pas vu.
        en_salle = {**FILMS[51], "credits": {"cast": [], "crew": FILMS[51]["credits"]["crew"] + [{**realisatrice, "id": 42}]}}
        autre = {**filmographie((42, "Une Autre", "Directing", "Director"), (43, "Son film d'avant", "2010-01-01", 300)),
                 "gender": 1}
        with mock.patch.dict(FILMS, {3: skyfall, 51: en_salle}), mock.patch.dict(PERSONNES, {40: personne, 42: autre}):
            con, *_ = catalogue(TRAKT, a_l_affiche=[51])
        self.addCleanup(con.close)
        self.assertEqual(tuple(con.execute("SELECT filmographie, genre FROM personne WHERE tmdb_id = 40").fetchone()), (1, 1))
        self.assertEqual(con.execute("SELECT titre FROM film WHERE tmdb_id = 41").fetchone()[0], "Son autre film")
        self.assertEqual(con.execute("SELECT titre FROM film WHERE tmdb_id = 43").fetchone()[0], "Son film d'avant")

    def test_filmographie_du_cineaste_d_un_film_aime(self):
        cineaste = {"id": 44, "name": "Un Cinéaste", "department": "Directing", "job": "Director", "gender": 2}
        skyfall = {**FILMS[3], "credits": {"cast": [], "crew": FILMS[3]["credits"]["crew"] + [cineaste]}}
        personne = filmographie((44, "Un Cinéaste", "Directing", "Director"),
                                (3, "Skyfall", "2012-10-24", 900), (45, "Son autre film", "2016-01-01", 300))
        notes = Path(tempfile.mkdtemp()) / "notes.tsv"
        notes.write_text("3\t4.5\tSkyfall\n", encoding="utf-8")
        con = ouvrir(":memory:")
        self.addCleanup(con.close)
        with mock.patch.dict(FILMS, {3: skyfall}), mock.patch.dict(PERSONNES, {44: personne}):
            construire(con, Config(notes=str(notes)), TMDB(con, Config(tmdb_jeton="x"), lire=FauxTMDB()), TRAKT,
                       journal=lambda _: None)
        self.assertEqual(con.execute("SELECT titre FROM film WHERE tmdb_id = 45").fetchone()[0], "Son autre film")

    def test_films_hors_de_la_bulle_avec_generique(self):
        class Faux(FauxTMDB):
            def __call__(self, url, entetes=None):
                if "with_original_language=ja" in url and "page=1&" in url:
                    self.urls.append(url)
                    return {"results": [{"id": 62}]}
                return super().__call__(url, entetes)
        japonais = {"id": 62, "title": "Un film japonais", "release_date": "1953-11-03", "runtime": 136,
                    "original_language": "ja", "vote_count": 900,
                    "credits": {"cast": [], "crew": equipe((63, "Un Maître", "Directing", "Director"))}}
        con = ouvrir(":memory:")
        self.addCleanup(con.close)
        with mock.patch.dict(FILMS, {62: japonais}):
            construire(con, Config(), TMDB(con, Config(tmdb_jeton="x"), lire=Faux()), TRAKT, journal=lambda _: None)
        self.assertEqual(con.execute("SELECT complet FROM film WHERE tmdb_id = 62").fetchone()[0], 1)
        self.assertEqual(con.execute("SELECT personne_id FROM credit WHERE film_id = 62").fetchone()[0], 63)

    def test_films_selectionnes_ajoutes(self):
        def sparql(requete):
            if "P1344" in requete:
                return {"results": {"bindings": [{"tmdb": {"value": "60"}, "fest": {"value": "http://www.wikidata.org/entity/Q42369"}}]}}
            return faux_sparql(requete)
        selectionne = {"id": 60, "title": "Sélectionné", "release_date": "2015-05-15", "runtime": 110, "vote_count": 300}
        with mock.patch.dict(FILMS, {60: selectionne}), mock.patch.object(wikidata, "interroger", sparql):
            con, *_ = catalogue(TRAKT)
        self.addCleanup(con.close)
        self.assertEqual(tuple(con.execute("SELECT selection, duree FROM film WHERE tmdb_id = 60").fetchone()), ("Cannes", 110))

    def test_cineaste_d_un_film_aime_relie_a_demi_poids(self):
        # Un réalisateur de Skyfall seulement, et un autre film de lui.
        self.con.execute("INSERT INTO personne (tmdb_id, nom) VALUES (50, 'Un Cinéaste')")
        self.con.execute("INSERT INTO film (tmdb_id, titre, date_sortie, votes) VALUES (71, 'Son autre film', '2015-01-01', 900)")
        for film in (3, 71):
            self.con.execute("INSERT INTO credit (film_id, personne_id, departement, poste, cle)"
                             " VALUES (?, 50, 'Directing', 'Director', 1)", (film,))
        films, liens, _ = requetes.liens_a_voir(self.con, notes={3: 3.0})
        self.assertNotIn(71, films)                                  # pas assez aimé
        films, liens, _ = requetes.liens_a_voir(self.con, notes={3: 5.0})
        n, poste, p, pondere = liens[71][0]
        self.assertEqual((n, poste, p), (1, "Director", 50))
        self.assertAlmostEqual(pondere, requetes.poids_note(5) * requetes.CINEASTE_AIME)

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

    def test_plex_pas_vu_a_sa_fiche(self):
        # Un film du Plex que rien d'autre n'amène au catalogue : fiche, durée et générique quand même.
        with mock.patch.dict(FILMS, {70: {"id": 70, "title": "Un film du Plex", "release_date": "2020-01-01",
                                          "runtime": 98, "credits": {"cast": [], "crew": equipe(VILLENEUVE)}}}):
            con, *_ = catalogue(TRAKT[:2], plex=[{"tmdb": 70, "titre": "Un film du Plex", "vu": False, "date": None}])
        self.addCleanup(con.close)
        self.assertEqual(tuple(con.execute("SELECT duree, dans_plex, complet FROM film WHERE tmdb_id = 70").fetchone()),
                         (98, 1, 1))
        self.assertTrue(con.execute("SELECT 1 FROM credit WHERE film_id = 70").fetchone())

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
        for chemin in ("index.html", "a-decouvrir.html", "envies.html", "historique.html", "gouts.html", "a-voir.html", "kino.css", "kino.js", "film/1.html", "personne/10.html"):
            self.assertTrue((self.dossier / chemin).is_file(), chemin)
        # Un film connu seulement par une filmographie a aussi sa page.
        self.assertTrue((self.dossier / "film/4.html").is_file())
        # Le machiniste n'a qu'un poste secondaire, mais revient dans deux films : il a sa page.
        self.assertTrue((self.dossier / "personne/13.html").is_file())

    def test_ce_soir_filtrable(self):
        accueil = self.lire("index.html")
        if "Ce soir" in accueil:
            self.assertIn("class=filtres-ce-soir", accueil)
            self.assertIn('<option value="0-105" selected>moins de 1 h 45</option>', accueil)
        self.assertNotIn("filtres-ce-soir", self.lire("a-decouvrir.html"))

    def test_profil(self):
        profil = self.lire("profil.html")
        self.assertIn('href="/profil.html"', self.lire("index.html"))
        self.assertIn("<dd>films vus</dd>", profil)
        self.assertIn("réalisateurs différents", profil)
        self.assertIn("Mes derniers films", profil)
        self.assertIn('href="/completer.html"', profil)

    def test_fiche_film(self):
        sicario = self.lire("film/1.html")
        self.assertIn('<a href="/personne/10.html">Roger Deakins</a> <span class=compteur>3 de mes films</span>', sicario)
        self.assertIn("<h3 class=travail>Image (1)</h3>", sicario)        # le reste, replié
        self.assertIn("Vu le 1 janvier 2020, 5 mai 2023", sicario)
        prisoners = self.lire("film/4.html")
        self.assertIn("Générique partiel", prisoners)
        self.assertNotIn("Relié à mes films par", prisoners)   # retiré de la fiche

    def test_fiche_personne(self):
        deakins = self.lire("personne/10.html")
        self.assertIn("Vus 3 sur 4", deakins)                 # le film futur et le projet sans date exclus
        self.assertIn('<ul class=mosaique><li class=tuile><a class=visuel href="/film/', deakins)   # en affiches
        corps = deakins.split("<main>")[1]                    # la navigation a aussi « À découvrir »
        self.assertLess(corps.index("Mes films"), corps.index("À découvrir"))
        self.assertIn("Prisoners", corps.split("À découvrir")[1])
        self.assertIn("Collaborateurs réguliers", deakins)

    def test_realises_par_femmes(self):
        d = site.Donnees(self.con, "2026-01-01")
        self.assertEqual(site.realises_par_femmes(d), [])
        self.assertEqual(d.bonus_realisatrice(4), 0)
        prisoners = {c["personne_id"] for c in d.credits_film[4] if c["poste"] == "Director"}
        for p in prisoners:
            d.personnes[p]["genre"] = 1
        d.films[4]["votes"] = site.REALISATRICES_VOTES
        self.assertEqual(d.bonus_realisatrice(4), interets.BONUS_REALISATRICE)
        self.assertEqual(site.realises_par_femmes(d), [4])   # les films vus de la même personne, non
        self.assertEqual(site.realises_par_femmes(d, lambda i: False), [])

    def test_pages_des_rubriques(self):
        decouvrir = self.lire("a-decouvrir.html")
        liens = re.findall(r'<a class=vers-rubrique href="(/rubrique/decouvrir-[a-z0-9-]+\.html)">', decouvrir)
        self.assertTrue(liens)
        for lien in liens:                                    # chaque titre mène à une page qui existe
            self.assertIn("<div class=\"grille", self.lire(lien.lstrip("/")))
        self.assertTrue(list((self.dossier / "rubrique").glob("plex-*.html")) or "vers-rubrique" not in self.lire("index.html"))

    def test_fil_stable_sur_la_journee(self):
        d = site.Donnees(self.con, "2026-01-01")
        sans_page = lambda r: [e[:4] for e in r]                 # complet : une fonction, neuve à chaque appel
        self.assertEqual(sans_page(site.fil(d, "2026-01-01")), sans_page(site.fil(d, "2026-01-01")))
        self.assertFalse([t for t, *_ in site.fil(d, "2026-01-01") if t.endswith("à suivre")])  # masquées
        site.PERSONNES_A_SUIVRE = True
        self.addCleanup(setattr, site, "PERSONNES_A_SUIVRE", False)
        rubriques = {titre: cartes for titre, _, cartes, *_ in site.fil(d, "2026-01-01")}
        # Villeneuve : deux de mes films réalisés, Prisoners à découvrir.
        self.assertEqual(len(rubriques["Réalisateurs à suivre"]), 1)
        self.assertIn("Vus 2 sur 4", rubriques["Réalisateurs à suivre"][0])
        self.assertIn('class="carte personne"', rubriques["Réalisateurs à suivre"][0])
        self.assertEqual({f for t, _, _, f, _ in site.fil(d, "2026-01-01") if t.endswith("à suivre")}, {"personnes"})
        # Deakins, à l'image, chez les artisans ; Villeneuve n'y est pas une seconde fois.
        self.assertIn("Roger Deakins", "".join(rubriques["Artisans à suivre"]))
        self.assertNotIn("Denis Villeneuve</a></h2>", "".join(rubriques["Artisans à suivre"]))
        self.assertNotIn("Déjà sur mon Plex", rubriques)        # rien sur Plex : rubrique masquée
        self.assertNotIn("À revoir", rubriques)

    def test_premiers_films(self):
        d = site.Donnees(self.con, "2026-01-01")
        # Villeneuve : son court (durée inconnue, 3 votes), le making-of et le téléfilm ne
        # comptent pas ; son premier long, Prisoners (153 min), n'est pas vu.
        self.assertEqual(d.films[4]["duree"], 153)
        self.assertEqual([(p, i) for p, i, _ in site.premiers_films(d)], [(11, 4)])
        carte = site._carte_premier_film(d, *site.premiers_films(d)[0])
        self.assertIn('Réalisé par <a href="/personne/11.html">Denis Villeneuve</a>', carte)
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
        # La phrase des liens (fiches de mes films vus) : pour Prisoners, Deakins avec un exemple tiré
        # de mes films, Villeneuve en bref.
        recommandation = site.phrase_liens(d, [(p, poste) for *_, poste, p in requetes._principaux(d.liens[4])], film=4)
        self.assertIn('<a href="/personne/10.html">Roger Deakins</a> en signe l\'image, comme', recommandation)
        self.assertIn("et 2 autres de mes films ; <a href=\"/personne/11.html\">Denis Villeneuve</a> le réalise.",
                      recommandation)
        # Un exemple n'est donné que pour le même poste : Emily Blunt ne réalise rien dans mes films.
        blunt = site.phrase_liens(d, [(20, "Director")])
        self.assertNotIn("comme", blunt)
        self.assertIn('le réalise ; j’ai déjà vu <a href="/film/1.html">Sicario</a> (interprétation).', blunt)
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
        self.assertIn("<p class=infos>Sorti le 18 déc.</p>", carte)   # la sortie en France, pas l'avant-première
        self.assertIn('<p class=realise>Réalisé par <a href="/personne/11.html">Denis Villeneuve</a></p>', carte)
        self.assertIn(">En salles</a>", carte)
        self.assertEqual(con.execute("SELECT a_l_affiche FROM film WHERE tmdb_id = 1").fetchone()[0], 0)
        rubriques = {t: c for t, _, c, *_ in site.fil(d, "2026-12-20")}
        self.assertEqual(len(rubriques["À l'affiche"]), 1)
        con.execute("UPDATE film SET date_sortie = '1987-03-01', sortie_fr = NULL WHERE tmdb_id = 50")  # une ressortie
        rubriques = {t: c for t, _, c, *_ in site.fil(site.Donnees(con, "2026-12-20"), "2026-12-20")}
        self.assertNotIn("À l'affiche", rubriques)
        # Séances : la page AlloCiné du film, sinon la recherche sur son titre.
        self.assertIn('href="https://www.allocine.fr/seance/film-123456/pres-de-115755/"', carte)
        self.assertIn('href="https://www.allocine.fr/rechercher/?q=Sans+lien"', site.page_film(d, 51))
        self.assertNotIn("Séances", site.page_film(d, 4))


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
        self.assertIn("--timeout=120", appels[3])
        self.assertIn("ServerAliveInterval=15", appels[3][appels[3].index("-e") + 1])

    def test_commande_bloquee(self):
        with mock.patch.object(distant, "DELAI_MAX", 0.1):
            with self.assertRaisesRegex(SystemExit, "abandonné"):
                distant._lancer(["sleep", "5"])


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

    def test_seerr(self):
        config = Config(seerr_url="http://seerr", seerr_cle="cle")
        appels = []

        def lire(url, entetes=None, corps=None):
            appels.append((url, entetes, corps))
            return {"mediaInfo": {"status": 5}} if url.endswith("/141") else None
        self.assertEqual(serveur.seerr_statut(config, "141", lire), "disponible")
        self.assertEqual(serveur.seerr_statut(config, "550", lire), "absent")
        serveur.seerr_demander(config, 550, lire)
        self.assertEqual(appels[-1], ("http://seerr/api/v1/request", {"X-Api-Key": "cle"},
                                      {"mediaType": "movie", "mediaId": 550}))
        with self.assertRaises(ValueError):
            serveur.seerr_demander(config, "-1", lire)

    def test_suivi_d_une_demande(self):
        dossier = Path(tempfile.mkdtemp())
        (dossier / "config.xml").write_text("<Config><ApiKey>radarr</ApiKey></Config>")
        nas = dossier / "nas"
        (nas / "Paper Tiger (2026)").mkdir(parents=True)
        config = Config(seerr_url="http://seerr", seerr_cle="cle", radarr_url="http://radarr",
                        radarr_config=str(dossier / "config.xml"), nas_films=str(nas))
        film = "/data/media/movies/Paper Tiger (2026)/Paper Tiger.mkv"

        def suivi(seerr, file=(), sur_serveur=None, envoi=(None, 0), soustitres="English"):
            def lire(url, entetes=None, corps=None):
                if url.startswith("http://seerr"):
                    return {"mediaInfo": {"status": seerr}} if seerr else None
                if "/movie?" in url:
                    return [{"id": 7, "path": "/data/media/movies/Paper Tiger (2026)"}]
                if "/moviefile?" in url:
                    return [{"mediaInfo": {"subtitles": soustitres}, "sceneName": "Paper.Tiger.2026.2160p.WEB-DL"}]
                return {"records": list(file)}
            return serveur.suivi(config, "1381273", lire, fichiers=lambda _: sur_serveur or {}, en_cours=lambda: envoi)
        etat = lambda *a, **k: {c: v for c, v in suivi(*a, **k).items() if c != "sous_titres"}
        self.assertEqual(suivi(None)["statut"], "absent")
        self.assertEqual(suivi(2)["statut"], "demandé")                                   # Radarr cherche encore
        self.assertEqual(suivi(3, [{"size": 100, "sizeleft": 100, "status": "queued"}])["statut"], "trouvé")
        self.assertEqual(etat(3, [{"size": 100, "sizeleft": 58, "trackedDownloadState": "downloading"}]),
                         {"statut": "téléchargement", "progression": 42})
        self.assertEqual(etat(5, sur_serveur={film: 200}, envoi=(film, 50)), {"statut": "transfert", "progression": 25})
        self.assertEqual(suivi(5, sur_serveur={film: 200})["statut"], "transfert")         # en attente du NAS
        self.assertEqual(suivi(5)["statut"], "disponible")                                # parti sur le NAS
        # Les sous-titres français, étape par étape.
        self.assertEqual(suivi(3, [{"size": 100, "sizeleft": 58, "title": "Paper.Tiger.2026.VOSTFR.1080p"}])["sous_titres"],
                         "Sous-titres français annoncés dans la version")
        self.assertIn("non annoncés", suivi(3, [{"size": 100, "sizeleft": 58, "title": "Paper.Tiger.2026.1080p"}])["sous_titres"])
        self.assertEqual(suivi(5, sur_serveur={film: 200}, soustitres="English / French")["sous_titres"],
                         "Sous-titres français présents")
        self.assertIn("Pas de sous-titres français", suivi(5, sur_serveur={film: 200})["sous_titres"])
        self.assertIn("pas encore trouvés", suivi(5)["sous_titres"])
        (nas / "Paper Tiger (2026)" / "Paper Tiger.fr.srt").write_text("1")
        self.assertEqual(suivi(5)["sous_titres"], "Sous-titres français présents")      # déposés sur le NAS
        config.radarr_config = str(dossier / "absent.xml")                                 # sans Radarr : Seerr seul
        self.assertEqual(suivi(3, [{"size": 100, "sizeleft": 58}])["statut"], "demandé")

    def test_marquer_dans_plex(self):
        dossier = Path(tempfile.mkdtemp())
        config = Config(plex_jeton="jeton", marques_plex=str(dossier / "marques_plex.tsv"))
        appels = []

        def lire(url, entetes=None, corps=None, methode=None):
            appels.append((url, methode))
            if "matches" in url:
                return {"MediaContainer": {"Metadata": [{"ratingKey": "abc"}]}} if "141" in url else {}
        self.assertTrue(serveur.marquer_plex(config, {"film": 141}, "2026-11-13", lire))
        self.assertEqual(appels[-1], ("https://metadata.provider.plex.tv/actions/scrobble"
                                      "?identifier=tv.plex.provider.metadata&key=abc", "PUT"))
        self.assertFalse(serveur.marquer_plex(config, {"film": 999}, "2026-11-13", lire))  # inconnu de plex.tv
        self.assertFalse(serveur.marquer_plex(Config(), {"film": 141}, "2026-11-13", lire))  # sans jeton
        self.assertEqual(lire_marques(config.marques_plex), {141: {"2026-11-13"}})

    def test_echos_du_marquage(self):
        marques = {141: {"2026-11-13"}}
        plex = [(141, "2026-11-13", "Donnie Darko"), (141, "2026-11-14", "Donnie Darko"),
                (141, "2026-12-25", "Donnie Darko"), (550, "2026-11-13", "Fight Club")]
        self.assertEqual(sources.sans_echos(plex, marques),
                         [(141, "2026-12-25", "Donnie Darko"), (550, "2026-11-13", "Fight Club")])

    def test_noter_film(self):
        dossier = Path(tempfile.mkdtemp())
        notes = dossier / "notes.tsv"
        notes.write_text("# en-tête\n10409\t4\tBallroom Dancing\n", encoding="utf-8")
        config = Config(notes=str(notes))
        self.assertFalse(serveur.noter_film(config, {"film": 141, "note": 4.5, "titre": "Donnie Darko"}))
        self.assertFalse(serveur.noter_film(config, {"film": 10409, "note": 3}))  # le titre reste
        self.assertEqual(lire_notes(notes), {10409: 3.0, 141: 4.5})
        self.assertIn("10409\t3\tBallroom Dancing\n", notes.read_text())
        for mauvaise in (0, 5.5, 4.2, "4", True):
            with self.assertRaises(ValueError):
                serveur.noter_film(config, {"film": 141, "note": mauvaise})
        appels = []

        def lire(url, entetes=None, corps=None, methode=None):
            appels.append((url, methode))
            return {"MediaContainer": {"Metadata": [{"ratingKey": "abc"}]}} if "matches" in url else None
        self.assertTrue(serveur.noter_film(Config(notes=str(notes), plex_jeton="j"), {"film": 141, "note": 3.5}, lire))
        self.assertEqual(appels[-1], ("https://metadata.provider.plex.tv/actions/rate?identifier="
                                      "tv.plex.provider.metadata&key=abc&rating=7", "PUT"))

    def test_etoiles_sur_les_films_vus(self):
        con, *_ = catalogue(TRAKT)
        self.addCleanup(con.close)
        d = site.Donnees(con, "2026-01-01", notes={1: 4.5})
        self.assertIn('data-note="4.5"', site.page_film(d, 1))
        self.assertIn("4.5/5", site.page_film(d, 1))
        self.assertIn("Pas encore noté", site.page_film(d, 2))
        self.assertNotIn("class=noter", site.page_film(d, 4))  # pas vu

    def test_bloc_seerr_hors_plex(self):
        con, *_ = catalogue(TRAKT)
        self.addCleanup(con.close)
        con.execute("UPDATE film SET dans_plex = 1 WHERE tmdb_id = 1")
        d = site.Donnees(con, "2026-01-01")
        self.assertIn('class=seerr data-film="4"', site.page_film(d, 4))
        self.assertNotIn("class=seerr", site.page_film(d, 1))
        self.assertIn('class=seerr data-film="2"', site.page_film(d, 2))   # déjà vu, pas dans Plex

    def test_boutons_seulement_sur_les_films_pas_vus(self):
        con, *_ = catalogue(TRAKT)
        self.addCleanup(con.close)
        d = site.Donnees(con, "2026-01-01")
        self.assertIn('class=marquer data-film="4"', site.page_film(d, 4))
        self.assertNotIn("class=marquer", site.page_film(d, 1))


class SortieEnFrance(unittest.TestCase):
    def test_la_sortie_nationale(self):
        self.assertEqual(sortie_fr(SORTIES[50]), "2026-12-18")          # ni l'avant-première, ni les États-Unis
        limitee = {"results": [{"iso_3166_1": "FR", "release_dates": [{"type": 2, "release_date": "2026-05-01T00:00:00Z"}]}]}
        self.assertEqual(sortie_fr(limitee), "2026-05-01")
        self.assertIsNone(sortie_fr({"results": [SORTIES[50]["results"][0]]}))
        # Une reprise des décennies plus tard n'est pas une sortie : la date d'origine reste.
        self.assertEqual(site._sortie({"date_sortie": "1985-09-13", "sortie_fr": "2026-10-11"}), "1985-09-13")
        self.assertEqual(site._sortie({"date_sortie": "2026-11-13", "sortie_fr": "2026-11-25"}), "2026-11-25")


class BandeAnnonce(unittest.TestCase):
    def test_choix_et_fiche(self):
        con, *_ = catalogue(TRAKT)
        self.addCleanup(con.close)
        self.assertEqual(con.execute("SELECT bande_annonce FROM film WHERE tmdb_id = 1").fetchone()[0], "vo")
        d = site.Donnees(con, "2026-01-01")
        fiche = site.page_film(d, 1)
        self.assertIn('<button class=bouton-bande data-video="vo"', fiche)      # sous l'affiche
        self.assertLess(fiche.find("bouton-bande"), fiche.find("<h1>"))
        # Film japonais : la VO japonaise, sinon l'anglaise avant la française.
        videos = VIDEOS[1]["results"] + [
            {"site": "YouTube", "key": "ja", "type": "Trailer", "iso_639_1": "ja", "official": False}]
        self.assertEqual(choisir_bande_annonce(videos, "ja"), "ja")
        self.assertEqual(choisir_bande_annonce(VIDEOS[1]["results"], "ja"), "vo")
        # À langue et statut égaux, la mieux définie.
        deux = [{"site": "YouTube", "key": k, "type": "Trailer", "iso_639_1": "en", "official": True, "size": t,
                 "published_at": p} for k, t, p in (("hd", 1080, "2024-02-01"), ("uhd", 2160, "2024-01-01"))]
        self.assertEqual(choisir_bande_annonce(deux, "en"), "uhd")
        self.assertNotIn("Bande-annonce", site.page_film(d, 2))


class Biographie(unittest.TestCase):
    def test_cinq_phrases_puis_la_suite(self):
        texte = ("Il est réalisateur. Né en 1970.\n\nIl tourne Boogie Nights. M. Smith l'aide. Puis Magnolia. "
                 "J. R. R. Tolkien n'y est pour rien. Enfin Phantom Thread.")
        bio = site._bio(texte, "")
        self.assertIn("Puis Magnolia.<span class=bio-suite hidden> J. R. R. Tolkien", bio)   # ni M. ni J. ne coupent
        self.assertIn("Lire la suite", bio)
        self.assertNotIn("Lire la suite", site._bio("Une phrase. Deux.", ""))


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


class ToutJusteDisponible(unittest.TestCase):
    def test_sorties_itunes(self):
        con, faux, tmdb, _ = catalogue(TRAKT)
        self.addCleanup(con.close)
        flux = {"feed": {"entry": [
            {"id": {"attributes": {"im:id": "9"}}, "im:name": {"label": "Prisoners"},
             "im:releaseDate": {"label": "2026-10-01T00:00:00-07:00"}},
            {"id": {"attributes": {"im:id": "8"}}, "im:name": {"label": "Vieux Film"},
             "im:releaseDate": {"label": "1990-01-01T00:00:00-07:00"}}]}}
        tmdb.lire = lambda url, entetes=None: (
            {"results": [{"id": 4, "title": "Prisoners", "release_date": "2026-09-18"}]} if "search/movie" in url
            else faux(url, entetes))
        lire = lambda url, entetes=None: flux if "genre" not in url else {}
        self.assertEqual(itunes.sorties(tmdb, "2026-11-13", lire), [(4, "https://itunes.apple.com/fr/movie/id9")])

    def test_rubrique(self):
        con, *_ = catalogue(TRAKT, itunes=[(50, "https://itunes.apple.com/fr/movie/id9")])
        self.addCleanup(con.close)
        d = site.Donnees(con, "2026-12-20")
        rubriques = {t: c for t, _, c, *_ in site.fil(d, "2026-12-20")}
        self.assertIn("Dune 3", rubriques["Nouveautés VOD"][0])
        self.assertIn('href="https://itunes.apple.com/fr/movie/id9"', site.page_film(d, 50))


class Completer(unittest.TestCase):
    def test_mosaique(self):
        con, *_ = catalogue(TRAKT[:3])  # Skyfall pas vu
        self.addCleanup(con.close)
        con.execute("UPDATE film SET votes = 5000 WHERE tmdb_id IN (3, 8)")
        d = site.Donnees(con, "2026-01-01")
        proposes = site.probablement_vus(d)
        self.assertNotIn(1, proposes)                # déjà vu
        self.assertEqual(proposes[0], 3)            # Skyfall (Palme d'or) avant Blade Runner, volet d'une franchise
        self.assertEqual(d.films[3]["recompense"], "Palme d'or")
        self.assertIn(8, proposes)
        page = site.page_completer(d)
        self.assertIn('class=tuile data-film="8"', page)
        self.assertIn("<span class=prix>Palme d&#x27;or</span>", page)
        # Deux films de festival pour un autre : Skyfall (Palme d'or), Prisoners (sélection à Venise), puis le reste.
        self.assertEqual(proposes[:2], [3, 4])
        self.assertFalse(d.films[proposes[2]].get("recompense") or d.films[proposes[2]].get("selection"))

    def test_pas_vus(self):
        chemin = Path(tempfile.mkdtemp()) / "pas_vus.tsv"
        self.assertEqual(sources.noter_pas_vus(chemin, [3, 8, 3]), 2)
        self.assertEqual(sources.noter_pas_vus(chemin, [8, 70]), 1)
        self.assertEqual(sources.lire_pas_vus(chemin), {3, 8, 70})
        con, *_ = catalogue(TRAKT[:3])
        self.addCleanup(con.close)
        con.execute("UPDATE film SET votes = 5000 WHERE tmdb_id IN (3, 8)")
        proposes = site.probablement_vus(site.Donnees(con, "2026-01-01", pas_vus={3, 70}))
        self.assertNotIn(3, proposes)
        self.assertIn(8, proposes)
        # Écarté de Compléter ne veut pas dire refusé : le film reste proposable ailleurs.
        d = site.Donnees(con, "2026-01-01", pas_vus={3})
        self.assertTrue(site._decouvrable(d, d.films[3], 0))

    def test_decocher(self):
        vus = Path(tempfile.mkdtemp()) / "vus.tsv"
        noter_visionnages(vus, [(141, "", "Donnie Darko"), (141, "2024-01-01", "Donnie Darko"), (550, "", "")])
        self.assertEqual(serveur.decocher(Config(), vus, {"film": 141}), 1)
        self.assertEqual([(v["tmdb"], v["date"]) for v in liste_visionnages(vus)], [(141, "2024-01-01"), (550, "")])
        self.assertEqual(serveur.decocher(Config(), vus, {"film": 141}), 0)


class NotesDansLesLiens(unittest.TestCase):
    def test_poids(self):
        self.assertEqual([requetes.poids_note(n) for n in (None, 1, 2, 3, 4, 5)], [1.0, -1.0, -0.5, 1.0, 1.2, 1.5])
        self.assertAlmostEqual(requetes.poids_note(4.5), 1.35)

    def test_films_pas_aimes_eloignent(self):
        self.assertEqual(requetes.compter_pondere([("a", "Director", False, -1.0), ("b", "Director", False, -0.5)],
                                                  "Director", False), -1.5)
        # Deux films détestés avec la même personne : un malus, pas un lien.
        liens = [(2, "Director", "a", -2.0)]
        self.assertEqual(requetes._principaux(liens), [])
        self.assertLess(requetes.score(liens), 0)
        self.assertLess(requetes.score([(2, "Director", "a", 1.5), (2, "Actor", "b", -1.0)]),
                        requetes.score([(2, "Director", "a", 1.5)]))
        con, *_ = catalogue(TRAKT)
        self.addCleanup(con.close)
        d = site.Donnees(con, "2026-01-01", notes={1: 1, 2: 1})
        self.assertLess(site.score_complet(d, 4), site.score_complet(site.Donnees(con, "2026-01-01"), 4))

    def test_score_suit_les_notes(self):
        con, *_ = catalogue(TRAKT)
        self.addCleanup(con.close)
        neutre = requetes.score(requetes.liens_a_voir(con, votes_min=0)[1][4])
        aime = requetes.score(requetes.liens_a_voir(con, votes_min=0, notes={1: 5, 2: 5})[1][4])
        deteste = requetes.score(requetes.liens_a_voir(con, votes_min=0, notes={1: 1, 2: 1})[1][4])
        self.assertGreater(aime, neutre)
        self.assertGreater(neutre, deteste)
        # Le nombre de films affiché reste le vrai compte.
        compte = lambda notes: sorted(n for n, *_ in requetes.liens_a_voir(con, votes_min=0, notes=notes)[1][4])
        self.assertEqual(compte({1: 1}), compte(None))


class ANoter(unittest.TestCase):
    def test_films_vus_sans_note(self):
        con, *_ = catalogue(TRAKT)
        self.addCleanup(con.close)
        d = site.Donnees(con, "2026-01-01", notes={2: 4})
        self.assertEqual(site.a_noter(d), [1, 3])  # Sicario vu en 2023, Skyfall en 2022 ; Blade Runner 2049 noté
        self.assertIn('class="noter mosaique-note" data-film="1"', site.page_a_noter(d))


class Graphe(unittest.TestCase):
    def test_film_relie(self):
        con, *_ = catalogue(TRAKT)
        self.addCleanup(con.close)
        d = site.Donnees(con, "2026-01-01", notes={2: 4.5})
        g = site.graphe(d, 4)  # Prisoners : relié par Deakins et Villeneuve
        types = {n["id"]: n["type"] for n in g["noeuds"]}
        self.assertEqual(types["f4"], "centre")
        self.assertEqual(types["p10"], "personne")
        self.assertEqual(types["f2"], "vu")
        self.assertIn({"de": "p10", "a": "f2"}, g["liens"])
        self.assertEqual(next(n for n in g["noeuds"] if n["id"] == "f2")["note"], 4.5)
        self.assertIn('class=graphe-donnees', site.page_film(d, 4))


class PlexInjoignable(unittest.TestCase):
    def test_derniere_liste_connue(self):
        from kino import __main__ as cli, sources as src
        copie = Path(tempfile.mkdtemp()) / "plex.json"
        config = Config(plex_url="http://nas", plex_jeton="j", plex_copie=str(copie))
        original = cli.plex_films
        self.addCleanup(setattr, cli, "plex_films", original)
        cli.plex_films = lambda c: iter([{"tmdb": 1, "titre": "Sicario", "vu": True, "date": "2024-01-01"}])
        self.assertEqual(len(cli.lire_bibliotheque_plex(config)), 1)
        def injoignable(c):
            raise cli.ErreurReseau("No route to host")
        cli.plex_films = injoignable
        self.assertEqual(cli.lire_bibliotheque_plex(config)[0]["titre"], "Sicario")
        copie.unlink()
        self.assertEqual(cli.lire_bibliotheque_plex(config), [])


class Familles(unittest.TestCase):
    def test_varier(self):
        con, *_ = catalogue(TRAKT)
        self.addCleanup(con.close)
        d = site.Donnees(con, "2026-01-01")
        self.assertEqual(d.familles[1], d.familles[2])  # Sicario et Blade Runner 2049 : même équipe
        self.assertEqual(site.famille(d, 4), d.familles[1])  # Prisoners rejoint leur famille
        self.assertEqual(site.varier(d, [4, 1, 2], par_famille=2), [4, 1])


class PasPourMoi(unittest.TestCase):
    def test_ecarte_partout(self):
        con, *_ = catalogue(TRAKT)
        self.addCleanup(con.close)
        self.assertIn(4, site.Donnees(con, "2026-01-01").scores)
        d = site.Donnees(con, "2026-01-01", refuses={4})
        self.assertNotIn(4, d.scores)
        self.assertNotIn(4, [l["id"] for l in d.a_voir])
        self.assertIn("Écarté de mes recommandations", site.page_film(d, 4))
        self.assertIn('class=pas-pour-moi data-film="4"', site._carte_recommande(site.Donnees(con, "2026-01-01"), 4))

    def test_liste(self):
        chemin = Path(tempfile.mkdtemp()) / "pas_pour_moi.tsv"
        sources.noter_pas_vus(chemin, [4, 5])
        self.assertTrue(sources.retirer_des_ids(chemin, 4))
        self.assertFalse(sources.retirer_des_ids(chemin, 4))
        self.assertEqual(sources.lire_pas_vus(chemin), {5})


class Historique(unittest.TestCase):
    def test_page(self):
        con, *_ = catalogue(TRAKT)
        self.addCleanup(con.close)
        d = site.Donnees(con, "2026-01-01", notes={1: 4.5})
        page = site.page_historique(d)
        self.assertEqual(page.count('class="tuile vu-historique"'), len(d.vus))
        self.assertIn('data-note="4.5"', page)
        self.assertIn('<option value="aucune">pas notés</option>', page)
        self.assertIn("<select name=pays>", page)


class Gouts(unittest.TestCase):
    def test_page(self):
        from kino import gouts
        con, *_ = catalogue(TRAKT)
        self.addCleanup(con.close)
        page = gouts.page(site.Donnees(con, "2026-01-01", notes={1: 4.5, 2: 3}))
        for titre in ("Genres", "Pays", "Époques", "Mes notes", "Notoriété", "Contre l'avis du public", "Contre l'avis de la critique", "Mes réalisateurs",
                      "Mon indépendance", "Réalisatrices et réalisateurs", "Mes sagas", "Budget et note", "Festivals", "Mes acteurs et actrices",
                      "Les équipes fidèles", "Tout vu, ou presque", "Durée et note", "Mon Plex", "Momo"):
            self.assertIn(f"<h2>{titre}</h2>", page)


class QualitePersonnelle(unittest.TestCase):
    def test_poids_d_origine_sans_assez_de_notes(self):
        film = {"note": 8.0, "votes": 10_000, "metacritic": 60, "rotten": 80}
        public = interets.note_tmdb_corrigee(film)
        self.assertAlmostEqual(interets.qualite(film), (public + 6 + 8) / 3)
        self.assertIsNone(interets.poids_qualite({}, {}))

    def test_la_critique_pese_quand_je_la_suis(self):
        # Mes notes suivent la critique, pas le public.
        films = {i: {"note": 7.0 + (i % 3) / 10, "votes": 5000, "metacritic": 40 + 5 * i} for i in range(12)}
        notes = {i: 1 + i / 3 for i in range(12)}
        w_public, w_critique, w_telerama, _ = interets.poids_qualite(films, notes)
        self.assertGreater(w_critique, w_public)
        self.assertGreaterEqual(w_public, interets.POIDS_AVIS_MIN)
        self.assertEqual(w_telerama, 1.0)                       # aucun film noté par Télérama
        bien_critique = {"note": 6.0, "votes": 5000, "metacritic": 90}
        self.assertGreater(interets.qualite(bien_critique, poids=(w_public, w_critique, 1.0, 1.0)), interets.qualite(bien_critique))

    def test_telerama_pese_quand_je_le_suis(self):
        # Mes notes suivent Télérama : il pèse plus que le public, et un « Bravo » relève q.
        films = {i: {"note": 7.0 + (i % 3) / 10, "votes": 5000, "metacritic": 60 + (i % 2), "telerama": i % 5 - 1}
                 for i in range(15)}
        notes = {i: 1 + (i % 5) for i in range(15)}
        w_public, w_critique, w_telerama, w_chronicart = interets.poids_qualite(films, notes)
        self.assertGreater(w_telerama, w_public)
        self.assertEqual(w_chronicart, 1.0)
        film = {"note": 7.0, "votes": 5000}
        self.assertGreater(interets.qualite({**film, "telerama": 4}), interets.qualite(film))
        self.assertLess(interets.qualite({**film, "telerama": -1}), interets.qualite(film))

    def test_un_film_revu_compte_comme_un_bon_film(self):
        con, *_ = catalogue(TRAKT)
        self.addCleanup(con.close)
        d = site.Donnees(con, "2026-01-01", notes={2: 2.0})
        self.assertEqual(d.notes_algo[1], interets.NOTE_REVU)   # Sicario, vu deux fois, sans note
        self.assertEqual(d.notes_algo[2], 2.0)                  # une note donnée ne change pas
        self.assertNotIn(1, d.notes)


class GrosStudio(unittest.TestCase):
    def test_gros_studio(self):
        self.assertTrue(interets.gros_studio({"annee": 2019, "studios": "Marvel Studios|Kevin Feige"}))
        self.assertTrue(interets.gros_studio({"annee": 2010, "budget": 150_000_000}))
        self.assertFalse(interets.gros_studio({"annee": 1958, "studios": "Paramount Pictures"}))   # classique
        self.assertFalse(interets.gros_studio({"annee": 2019, "studios": "Searchlight Pictures"}))
        self.assertFalse(interets.gros_studio({"annee": 2019}))

    def test_independants(self):
        self.assertEqual(interets.bonus_studio({"annee": 2019, "studios": "A24|Plan B"}), interets.BONUS_INDEPENDANT)
        self.assertEqual(interets.bonus_studio({"annee": 2019, "independant": 1}), interets.BONUS_INDEPENDANT)
        self.assertEqual(interets.bonus_studio({"annee": 2019, "studios": "Marvel Studios"}), -interets.MALUS_STUDIO)
        self.assertEqual(interets.bonus_studio({"annee": 2019, "studios": "France 2 Cinéma"}), 0)


class NouveauxCineastes(unittest.TestCase):
    def test_premiers_films(self):
        con, *_ = catalogue(TRAKT)
        self.addCleanup(con.close)
        con.execute("INSERT INTO film (tmdb_id, titre, date_sortie, votes, note, duree, selection, premier_film)"
                    " VALUES (80, 'Un premier film', '2023-05-15', 500, 7.6, 110, 'Cannes', 1)")
        con.execute("INSERT INTO film (tmdb_id, titre, date_sortie, votes, note, duree)"
                    " VALUES (81, 'Un deuxième film', '2023-05-15', 500, 7.6, 110)")
        d = site.Donnees(con, "2026-01-01")
        nouveaux = site.nouveaux_cineastes(d)
        self.assertEqual(nouveaux, [80])
        self.assertIn("Sélectionné à Cannes", site._carte_nouveau(d, 80))
        d.films[80]["genres"] = "16"                     # animation : dans sa propre rubrique
        self.assertNotIn(80, site.nouveaux_cineastes(d))
        self.assertIn(80, site.animation(d))

    def test_grands_cineastes(self):
        con, *_ = catalogue(TRAKT)
        self.addCleanup(con.close)
        con.execute("INSERT INTO personne (tmdb_id, nom) VALUES (95, 'Un maître'), (96, 'Un inconnu')")
        for i, p in ((82, 95), (83, 95), (84, 96)):
            con.execute("INSERT INTO film (tmdb_id, titre, date_sortie, votes, note, duree)"
                        f" VALUES ({i}, 'Film {i}', '1960-01-01', 2000, {7.6 + i / 100}, 110)")
            con.execute(f"INSERT INTO credit (film_id, personne_id, departement, poste, cle) VALUES ({i}, {p}, 'Directing', 'Director', 1)")
        d = site.Donnees(con, "2026-01-01")
        grands = site.grands_cineastes(d)
        # Un film du maître (deux films très bien notés), rien de l'inconnu (un seul).
        self.assertEqual(len([i for i in grands if i in (82, 83)]), 1)
        self.assertNotIn(84, grands)
        self.assertIn("Réalisé par <a href=\"/personne/95.html\">Un maître</a>", site._carte_grand(d, next(iter(grands)), 2))

    def test_consensus_critique(self):
        con, *_ = catalogue(TRAKT)
        self.addCleanup(con.close)
        con.execute("INSERT INTO film (tmdb_id, titre, date_sortie, votes, note, duree, telerama, cahiers_annee, cahiers_rang,"
                    " chronicart) VALUES (88, 'Mia madre', '2015-12-02', 900, 7.0, 106, 4, 2015, 1, 5),"
                    " (89, 'Deux signaux', '2015-12-02', 900, 7.0, 106, 4, 2015, 2, 3)")
        d = site.Donnees(con, "2026-01-01")
        self.assertEqual(site.signaux_critiques(d.films[88]), ["Télérama", "Cahiers", "Chronicart"])
        self.assertIn(88, site.consensus_critique(d))
        self.assertNotIn(89, site.consensus_critique(d))

    def test_films_courts(self):
        con, *_ = catalogue(TRAKT)
        self.addCleanup(con.close)
        con.execute("INSERT INTO film (tmdb_id, titre, date_sortie, votes, note, duree)"
                    " VALUES (86, 'Court et bon', '2015-01-01', 800, 7.8, 95), (87, 'Long et bon', '2015-01-01', 800, 7.8, 140)")
        d = site.Donnees(con, "2026-01-01")
        self.assertIn(86, site.films_courts(d))
        self.assertNotIn(87, site.films_courts(d))

    def test_documentaires(self):
        con, *_ = catalogue(TRAKT)
        self.addCleanup(con.close)
        con.execute("INSERT INTO film (tmdb_id, titre, date_sortie, votes, note, duree, genres)"
                    " VALUES (85, 'Un documentaire', '2015-01-01', 800, 7.8, 95, '99')")
        d = site.Donnees(con, "2026-01-01")
        self.assertIn(85, site.documentaires(d))
        self.assertNotIn(85, site.realises_par_femmes(d) + site.animation(d))

    def test_reconnaitre_un_premier_film(self):
        debut = {"id": 90, "title": "Le premier", "release_date": "2024-05-01", "runtime": 100, "vote_count": 400,
                 "vote_average": 7.5, "credits": {"cast": [], "crew": equipe((91, "Une Débutante", "Directing", "Director"))}}
        suite = {"id": 92, "title": "Le second", "release_date": "2025-05-01", "runtime": 100, "vote_count": 400,
                 "vote_average": 7.5, "credits": {"cast": [], "crew": equipe((91, "Une Débutante", "Directing", "Director"))}}
        court = {"id": 93, "title": "Un court", "release_date": "2020-01-01", "runtime": 15}
        personne = filmographie((91, "Une Débutante", "Directing", "Director"), (93, "Un court", "2020-01-01", 10),
                                (90, "Le premier", "2024-05-01", 400), (92, "Le second", "2025-05-01", 400))
        con = ouvrir(":memory:")
        self.addCleanup(con.close)
        with mock.patch.dict(FILMS, {90: debut, 92: suite, 93: court}), mock.patch.dict(PERSONNES, {91: personne}):
            construire(con, Config(), TMDB(con, Config(tmdb_jeton="x"), lire=FauxTMDB()), TRAKT,
                       a_l_affiche=[90, 92], journal=lambda _: None)
        premiers = {i for (i,) in con.execute("SELECT tmdb_id FROM film WHERE premier_film = 1")}
        self.assertIn(90, premiers)          # le court métrage d'avant ne compte pas
        self.assertNotIn(92, premiers)


class GoutsCalculs(unittest.TestCase):
    def test_correlation(self):
        from kino import gouts
        self.assertAlmostEqual(gouts.correlation([(x, 2 * x + 1) for x in range(10)]), 1.0)
        self.assertAlmostEqual(gouts.correlation([(x, -x) for x in range(10)]), -1.0)
        self.assertIsNone(gouts.correlation([(1, 2)] * 3))

    def test_festivals(self):
        from kino import gouts
        self.assertEqual(gouts.festivals({"recompense": "Palme d'or · Ours d'argent de la mise en scène",
                                          "selection": "Locarno"}), {"Cannes", "Berlin", "Locarno"})


class Interesse(unittest.TestCase):
    def test_pese_dans_les_recommandations(self):
        con, *_ = catalogue(TRAKT)
        self.addCleanup(con.close)
        avant = site.Donnees(con, "2026-01-01")
        d = site.Donnees(con, "2026-01-01", interesses=[4])
        self.assertGreaterEqual(d.scores[4] - avant.scores[4], interets.BONUS_INTERET_FILM)
        self.assertNotEqual(d.profil, avant.profil)  # compte comme un film bien noté
        self.assertIn("Dans mes envies · retirer", site.page_film(d, 4))
        self.assertIn("M’intéresse", site.page_film(avant, 4))
        self.assertIn("Mes envies", site.page_profil(d))
        self.assertNotIn(4, site.a_trier(d))
        self.assertNotIn(4, site.probablement_vus(d))

    def test_exclut_pas_pour_moi(self):
        dossier = Path(tempfile.mkdtemp())
        config = Config(pas_pour_moi=str(dossier / "pas_pour_moi.tsv"), interesses=str(dossier / "interesses.tsv"))
        self.assertTrue(serveur.basculer(config, "/pas-pour-moi", {"film": 4}))
        self.assertTrue(serveur.basculer(config, "/interesse", {"film": 4}))
        self.assertEqual((sources.lire_pas_vus(config.interesses), sources.lire_pas_vus(config.pas_pour_moi)), ({4}, set()))
        self.assertFalse(serveur.basculer(config, "/interesse", {"film": 4, "annuler": True}))
        self.assertEqual(sources.lire_pas_vus(config.interesses), set())


class APropos(unittest.TestCase):
    def test_page(self):
        from kino import apropos
        con, *_ = catalogue(TRAKT)
        self.addCleanup(con.close)
        page = apropos.page(site.Donnees(con, "2026-01-01", notes={1: 5}))
        self.assertIn("S = <b>L</b> + <b>A</b>", page)
        self.assertIn("<th>π</th>", page)


class Carte(unittest.TestCase):
    def test_films_lies_par_leurs_equipes(self):
        con, *_ = catalogue(TRAKT)
        self.addCleanup(con.close)
        c = site.carte(site.Donnees(con, "2026-01-01", notes={1: 5}))
        ids = {n["id"]: n for n in c["noeuds"]}
        self.assertTrue(ids[1]["v"] and ids[1]["n"] == 5)
        self.assertFalse(ids[4]["v"])  # Prisoners, recommandé
        sicario_br = next(l for l in c["liens"] if {l[0], l[1]} == {1, 2})
        self.assertIn("Roger Deakins", [c["personnes"][p] for p in sicario_br[3]])


class Decouverte(unittest.TestCase):
    def test_qualite(self):
        peu_de_votes = interets.qualite({"note": 9.5, "votes": 10})
        beaucoup = interets.qualite({"note": 8.0, "votes": 3000})
        self.assertLess(peu_de_votes, beaucoup)  # 9,5 sur 10 votes ne prouve rien
        self.assertAlmostEqual(interets.qualite({"note": 8.0, "votes": 3000, "metacritic": 90, "rotten": 96}),
                               (interets.note_tmdb_corrigee({"note": 8.0, "votes": 3000}) + 9.0 + 9.6) / 3)
        self.assertEqual(interets.qualite({"note": 9.9, "votes": 10 ** 6, "metacritic": 100}, prix=3.5), 10.0)
        self.assertIsNone(interets.qualite({}))

    def test_rubriques(self):
        con, *_ = catalogue(TRAKT)
        self.addCleanup(con.close)
        con.execute("UPDATE film SET votes = 500, note = 8.6, langue = 'fa' WHERE tmdb_id = 4")  # Prisoners
        d = site.Donnees(con, "2026-01-01")
        self.assertIn(4, site.pepites(d))
        self.assertEqual(site.hors_zone(d)[0][:2], (4, ("langue", "fa")))
        self.assertIn("<div class=fiche-courte>", site._carte_hors_zone(d, *site.hors_zone(d)[0]))


def page_telerama(films, pages=1, niveau="4t"):
    """Une page de liste Télérama réduite à ce qu'on en lit : [(titre, réalisateur, année)]."""
    cartes = "".join(
        f'<li><h2 class="search__card-subtitle"> <a href="/cinema/x.php" class="search__card-content-title-link" '
        f'data-page-number="1" > {t} </a> </h2>  <span class="search__card-author">{r}</span>   '
        f'<span class="search__card-author"> Drame  <img class="search__card-author-join" src="/b.svg"></img> {a} </span></li>'
        for t, r, a in films)
    suite = "".join(f'<a href="https://www.telerama.fr/liste/films/{niveau}/{n}/" class="x">{n}</a>' for n in range(2, pages + 1))
    return f"<ul>{cartes}</ul><section>{suite}</section>"


class Telerama(unittest.TestCase):
    def test_lire_une_page(self):
        films, pages = telerama.lire_page(page_telerama([("L&#x27;Éclipse", "Michelangelo Antonioni", 1962)], pages=14))
        self.assertEqual((films, pages), ([("L'Éclipse", "Michelangelo Antonioni", 1962)], 14))

    def test_toutes_les_listes_et_le_cache(self):
        con = ouvrir(":memory:")
        self.addCleanup(con.close)
        tmdb = TMDB(con, Config(tmdb_jeton="x"), lire=FauxTMDB())
        pages = {"https://www.telerama.fr/liste/films/4t/": page_telerama([("Sicario", "Denis Villeneuve", 2015)], 2),
                 "https://www.telerama.fr/liste/films/4t/2/": page_telerama([("Skyfall", "Sam Mendes", 2012)]),
                 "https://www.telerama.fr/liste/films/3t/": page_telerama([("Sicario", "Denis Villeneuve", 2015),
                                                                           ("Prisoners", "Denis Villeneuve", 2013)])}
        lues = []
        lire = lambda url: lues.append(url) or pages.get(url)
        critiques = telerama.notes(tmdb, lire=lire, attente=lambda _: None, journal=lambda _: None)
        # Un film cité dans deux listes garde la meilleure note.
        self.assertEqual(critiques, [("Sicario", "Denis Villeneuve", 2015, 4), ("Skyfall", "Sam Mendes", 2012, 4),
                                     ("Prisoners", "Denis Villeneuve", 2013, 3)])
        avant = len(lues)
        telerama.notes(tmdb, lire=lire, attente=lambda _: None, journal=lambda _: None)
        self.assertEqual(len(lues), avant)        # tout vient du cache

    def test_rapprocher(self):
        con, *_ = catalogue(TRAKT)
        self.addCleanup(con.close)
        trouves, manques = telerama.rapprocher(con, [
            ("Sicario", "Denis Villeneuve", 2015, 4),
            ("Blade Runner 2049", "Denis Villeneuve", 2026, 3),   # reprise : même titre, même réalisateur
            ("Sicario", "Quelqu'un d'autre", 1990, 2),            # ni la date ni le réalisateur
            ("Un film inconnu", "Denis Villeneuve", 2015, 1)])    # le réalisateur seul ne suffit pas
        self.assertEqual(trouves, {1: 4, 2: 3})
        self.assertEqual([m[0] for m in manques], ["Sicario", "Un film inconnu"])
        # Sans les reprises (top 10 des Cahiers, sorties de l'année) : Blade Runner 2049 n'est pas de 2026.
        self.assertNotIn(2, telerama.rapprocher(con, [("Blade Runner 2049", "Denis Villeneuve", 2026, 3)], reprises=False)[0])

    def test_dans_le_sync_et_le_site(self):
        pages = {"https://www.telerama.fr/liste/films/4t/": page_telerama([("Prisoners", "Denis Villeneuve", 2013)]),
                 "https://www.telerama.fr/liste/films/bof/": page_telerama([("Skyfall", "Sam Mendes", 2012)])}
        pages["https://cahiersducinema.com/fr-fr/article/top-10/top-10-2015"] = (
            "<p><strong>TOP 10 2015 DE LA RÉDACTION</strong></p><ol><li><strong><em>Sicario </em></strong>de Denis Villeneuve</li>"
            "</ol><p>UN CRITIQUE</p><ol><li><em>Skyfall</em> de Sam Mendes</li></ol>")
        with mock.patch.object(telerama, "PAUSE", 0), mock.patch.object(cahiers, "PAUSE", 0):
            con, *_ = catalogue(TRAKT, lire_web=pages.get)
        self.addCleanup(con.close)
        notes = dict(tuple(l) for l in con.execute("SELECT tmdb_id, telerama FROM film WHERE telerama IS NOT NULL"))
        self.assertEqual(notes.get(3), 0)                  # Skyfall : Bof
        d = site.Donnees(con, "2026-01-01")
        self.assertIn("Télérama : Bof", site.page_film(d, 3))
        self.assertIn(4, site.telerama_a_adore(d))          # Prisoners : Bravo
        self.assertIn('<p class=prix title="Télérama : Bravo">TTTT</p>', site.page_film(d, 4))
        # Top 10 des Cahiers 2015 : Sicario 1er (seule la liste de la rédaction compte), P relevé.
        self.assertEqual((d.films[1]["cahiers_annee"], d.films[1]["cahiers_rang"]), (2015, 1))
        self.assertIsNone(d.films[3]["cahiers_rang"])
        self.assertIn("Top 10 des Cahiers 2015 · 1ᵉʳ", site.page_film(d, 1))
        self.assertGreaterEqual(site._poids_prix(d.films[1]), cahiers.POIDS)

    def test_lire_un_top_10_des_cahiers(self):
        page = ("<h1>Top 10 2025</h1><p><strong>TOP 10 2025 DE LA RÉDACTION</strong></p><div>pub</div><ol>"
                "<li><strong><em>Tardes de soledad </em></strong>d’Albert Serra</li>"
                "<li><strong><em>Laurent dans le vent</em></strong> d’Anton Balekdjian, Léo Couture et Mattéo Eustachon</li>"
                "<li><strong><em>Les Feux sauvages</em></strong> de Jia Zhangke (2024).</li></ol>")
        self.assertEqual(cahiers.lire_page(page), [("Tardes de soledad", "Albert Serra"),
                                                   ("Laurent dans le vent", "Anton Balekdjian, Léo Couture et Mattéo Eustachon"),
                                                   ("Les Feux sauvages", "Jia Zhangke")])
        # Mises en forme plus anciennes : gras coupé en morceaux, attributs, ex aequo après la liste.
        ancienne = ("<p><b>TOP 10 2015 DE LA RÉDACTION</b></p><ol><li aria-level=\"1\"><strong><i>L’Ombre</i><i> </i>"
                    "<i>des</i><i> </i></strong><i><strong>femmes</strong>,</i><i> </i>Philippe Garrel</li>"
                    "<li><i><strong>Mad Max: Fury Road </strong>de </i>George Miller</li></ol>"
                    "<p><em><b>Un prince </b></em>de Pierre Creton et <em><b>Showing Up</b></em> de Kelly Reichardt</p>")
        self.assertEqual(cahiers.lire_page(ancienne), [("L’Ombre des femmes", "Philippe Garrel"),
                                                       ("Mad Max: Fury Road", "George Miller"),
                                                       ("Un prince", "Pierre Creton"), ("Showing Up", "Kelly Reichardt")])
        self.assertEqual(cahiers.annee_rang(cahiers.valeur(2025, 3)), (2025, 3))
        self.assertGreater(cahiers.valeur(2019, 1), cahiers.valeur(2025, 2))


def article_chronicart(titre, realisateur, sortie, note, date="2018-02-16T10:30:51"):
    info = (f'<p class="p1"><b>Réalisateur</b>\r\n{realisateur}</p><p class="p1"><b>Pays</b>\r\nUSA</p>'
            f'<p class="p1"><b>Date de sortie</b>\r\n{sortie}</p>')
    return {"date": date, "title": {"rendered": titre}, "acf": {"noterate": note, "infoData": info}}


class Chronicart(unittest.TestCase):
    def test_lire_une_critique(self):
        self.assertEqual(notes_chronicart.lire_critique(article_chronicart("Phantom Thread", "Paul Thomas Anderson",
                                                                      "14 février 2018", 5)),
                         ("Phantom Thread", "Paul Thomas Anderson", 2018, 5))
        self.assertIsNone(notes_chronicart.lire_critique(article_chronicart("FID 2018 : Rire flou", "", "", "")))
        # Sans date de sortie : l'année de l'article ; le titre original entre parenthèses s'en va.
        self.assertEqual(notes_chronicart.lire_critique(article_chronicart("Fréquence interdite (Frequency)", "", "", 2, "2000-09-01")),
                         ("Fréquence interdite", "", 2000, 2))
        self.assertIsNone(notes_chronicart.lire_critique(article_chronicart("FID Marseille : Ailleurs", "", "", 0)))  # 0 : sans note

    def test_dans_le_sync_et_le_site(self):
        pages = {1: [article_chronicart("Sicario", "Denis Villeneuve", "7 octobre 2015", 4),
                     article_chronicart("Skyfall", "Sam Mendes", "26 octobre 2012", 1)]}

        def lire(url):
            page = int(re.search(r"&page=(\d+)", url).group(1))
            if page not in pages:
                raise ErreurReseau(f"HTTP 400 sur {url}")
            return pages[page]
        with mock.patch.object(notes_chronicart, "PAUSE", 0):
            con, *_ = catalogue(TRAKT, lire_chronicart=lire)
        self.addCleanup(con.close)
        d = site.Donnees(con, "2026-01-01")
        self.assertEqual((d.films[1]["chronicart"], d.films[3]["chronicart"]), (4, 1))
        self.assertIn("Chronicart : 4/5", site.page_film(d, 1))
        d.films[1]["chronicart"] = d.films[4]["chronicart"] = 5
        self.assertEqual(site.chronicart_a_adore(d), [4])   # Prisoners ; Sicario, déjà vu, non
        film = {"note": 6.5, "votes": 5000}
        self.assertGreater(interets.qualite({**film, "chronicart": 5}), interets.qualite(film))
        self.assertLess(interets.qualite({**film, "chronicart": 0}), interets.qualite(film))


class TopNYT(unittest.TestCase):
    def test_la_liste_figee(self):
        liste = lire_nyt()
        self.assertEqual([r for r, _ in liste], list(range(1, 101)))
        self.assertEqual(liste[0], (1, 496243))               # Parasite
        self.assertEqual(len({i for _, i in liste}), 100)

    def test_dans_le_sync_et_le_site(self):
        con, *_ = catalogue(TRAKT, nyt=[(1, 4), (2, 3)])       # Prisoners 1er, Skyfall 2e
        self.addCleanup(con.close)
        d = site.Donnees(con, "2026-01-01")
        self.assertEqual((d.films[4]["nyt_rang"], d.films[3]["nyt_rang"]), (1, 2))
        self.assertIn("100 Films, nᵒ 1", site.page_film(d, 4))
        self.assertIn(4, site.top_nyt(d))
        self.assertGreaterEqual(site._poids_prix(d.films[4]), site.POIDS_NYT)


class PrixDeFestival(unittest.TestCase):
    def test_selection_sans_prix(self):
        con, *_ = catalogue(TRAKT)
        self.addCleanup(con.close)
        d = site.Donnees(con, "2026-01-01")
        self.assertEqual(d.films[4]["selection"], "Venise")
        self.assertEqual(site._poids_prix(d.films[4]), 1.0)
        self.assertIn("Sélectionné à Venise", site.page_film(d, 4))
        self.assertEqual(wikidata.poids_selection(["Locarno", "Cannes"]), 1.0)

    def test_poids(self):
        self.assertEqual(wikidata.poids_prix(["Palme d'or"]), 3.5)
        self.assertEqual(wikidata.poids_prix(["Caméra d'or", "Prix Un certain regard"]), 2.5)
        self.assertEqual(wikidata.poids_prix([]), 0)

    def test_fiche_et_score(self):
        con, *_ = catalogue(TRAKT[:3])  # Skyfall, Palme d'or dans le faux Wikidata
        self.addCleanup(con.close)
        d = site.Donnees(con, "2026-01-01")
        self.assertIn('aria-label="Primé en festival"><title>Primé en festival</title>', site.page_film(d, 3))
        self.assertIn("</svg> Palme d&#x27;or</p>", site.page_film(d, 3))
        self.assertGreaterEqual(d.interets[3][0], 3.5)


class CentresDInteret(unittest.TestCase):
    def test_profil_et_affinite(self):
        films = {1: {"genres": "16", "langue": "ja", "annee": 1997}, 2: {"genres": "16", "langue": "ja", "annee": 2001},
                 3: {"genres": "35", "langue": "fr", "annee": 2010}, 4: {"genres": "35", "langue": "fr", "annee": 2012}}
        prof = interets.profil(films, {1: 5, 2: 4.5, 3: 2, 4: 2.5})
        anime_japonais = {"genres": "16", "langue": "ja", "annee": 2003}
        comedie = {"genres": "35", "langue": "fr", "annee": 2011}
        points, trait = interets.affinite(anime_japonais, prof)
        self.assertGreater(points, 0)
        self.assertLess(interets.affinite(comedie, prof)[0], 0)
        self.assertIn("que je note 4,8 en moyenne sur 2 films", interets.libelle(trait, prof))
        self.assertEqual(interets.affinite(anime_japonais, {}), (0, None))

    def test_bonus_momo(self):
        self.assertEqual(interets.bonus_momo(7, [10], {7: ["a"]}, {10: ["b"]}),
                         interets.BONUS_MOMO_FILM + interets.BONUS_MOMO_PERSONNE)
        self.assertEqual(interets.bonus_momo(7, [11], {}, {10: ["b"]}), 0)

    def test_fiche(self):
        con, *_ = catalogue(TRAKT)
        self.addCleanup(con.close)
        d = site.Donnees(con, "2026-01-01", momo=({}, {10: [{"id": "a", "titre": "Deakins", "site": ""}]}))
        self.assertGreater(d.interets[4][0], 0)


class CourtsMetrages(unittest.TestCase):
    def test_jamais_proposes(self):
        con, *_ = catalogue(TRAKT)
        self.addCleanup(con.close)
        proposes = lambda: [l["id"] for l in requetes.a_voir(con, votes_min=0)]
        self.assertIn(4, proposes())  # Prisoners : durée lue sur sa fiche TMDB
        self.assertEqual(con.execute("SELECT duree FROM film WHERE tmdb_id = 4").fetchone()[0], 153)
        con.execute("UPDATE film SET duree = 20 WHERE tmdb_id = 4")
        self.assertNotIn(4, proposes())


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
        d = site.Donnees(con, "2026-01-01")
        carte = site._carte_recommande(d, 3)
        self.assertIn("Skyfall", carte)
        self.assertIn(3, [l["tmdb_id"] for l in d.cultes])
        self.assertIn("Palme d&#x27;or</p>", carte)            # le début de la fiche, prix compris
        self.assertNotIn("Metacritic", carte)


class DansLaMemeVeine(unittest.TestCase):
    def test_films_proches(self):
        con, *_ = catalogue(TRAKT)
        self.addCleanup(con.close)
        d = site.Donnees(con, "2026-01-01")
        proches = dict(site.films_proches(d, 1))  # Sicario
        self.assertIn(4, proches)                 # Prisoners : Deakins et Villeneuve en commun
        self.assertNotIn(2, proches)              # Blade Runner 2049 : déjà vu
        self.assertIn("Dans la même veine", site.page_film(d, 1))


class CeSoirEtChefsDOeuvre(unittest.TestCase):
    def test_rubriques(self):
        con, *_ = catalogue(TRAKT)
        self.addCleanup(con.close)
        con.execute("UPDATE film SET dans_plex = 1, duree = 95 WHERE tmdb_id = 4")
        d = site.Donnees(con, "2026-01-01")
        self.assertEqual(site.ce_soir(d), [4])
        d.films[4]["duree"] = 153
        self.assertEqual(site.ce_soir(d), [])  # trop long pour ce soir
        self.assertIn((11, 4), site.chefs_d_oeuvre(d))  # Villeneuve : deux films vus, Prisoners manque


class Composition(unittest.TestCase):
    def test_trois_une_pepite_un_ailleurs(self):
        con, *_ = catalogue(TRAKT)
        self.addCleanup(con.close)
        d = site.Donnees(con, "2026-01-01")
        d.films[3]["votes"], d.films[3]["note"] = 600, 8.6           # Skyfall : une pépite
        d.films[4]["langue"], d.films[4]["votes"] = "fa", 9000       # Prisoners : hors de mes habitudes
        for i in (101, 102, 103, 104):
            d.films[i] = {"tmdb_id": i, "titre": f"Film {i}", "votes": 9000, "note": 6.5}  # sans langue ni genre
        choix = site.composer(d, [101, 102, 103, 104, 4, 3])
        self.assertEqual(choix, [(101, "reco"), (102, "reco"), (103, "reco"), (3, "pepite"), (4, "ailleurs")])
        # Sans pépite ni film ailleurs : les places reviennent aux suivants.
        self.assertEqual([n for _, n in site.composer(d, [101, 102, 103, 104])], ["reco"] * 4)


class ProfilMomo(unittest.TestCase):
    def test_vus_dans_momo(self):
        con, *_ = catalogue(TRAKT)
        self.addCleanup(con.close)
        lus = {1: [{"id": "a", "titre": "Sicario, critique", "site": "revue.fr", "date": "2026-01-02", "phrase": "un sommet"}]}
        d = site.Donnees(con, "2026-01-01", lus=lus, momo=({2: [{"id": "b", "titre": "Blade Runner", "site": ""}]}, {}))
        self.assertEqual(site.vus_dans_momo(d), [1, 2])     # la lecture datée d'abord
        profil = site.page_profil(d)
        self.assertIn("<h2>Le web en parle</h2>", profil)
        self.assertIn("« un sommet » — <a href=\"feuillet://read/a\">Sicario, critique</a>, revue.fr", profil)


class UnFilmUneRubrique(unittest.TestCase):
    def test_pas_de_doublon_sur_l_accueil(self):
        con, *_ = catalogue(TRAKT[:3])
        self.addCleanup(con.close)
        d = site.Donnees(con, "2026-01-01", lus={3: [{"id": "a", "titre": "t", "site": "", "date": "", "phrase": ""}]})
        cartes = [c for t, _, cs, forme, _ in site.fil(d, "2026-01-01") if forme == "films" and t != "Mes derniers films"
                  for c in cs]
        films = [c.split('href="/film/')[1].split(".html")[0] for c in cartes]
        self.assertEqual(len(films), len(set(films)))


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

        def demander(texte, modele, longueur=1500):
            self.demandes.append(texte)
            if "parle-t-il de cinéma" in texte:
                return {"cinema": "Sicario" in texte or "Villeneuve" in texte}
            return {"films": [{"titre": "Prisoners", "annee": 2013, "phrase": "un sommet"}]} if "Sicario" in texte else {"films": []}
        self.demandes = []
        original_d, momo._demander = momo._demander, demander
        self.addCleanup(setattr, momo, "_demander", original_d)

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

    def test_films_recommandes(self):
        _, _, tmdb, _ = catalogue(TRAKT)
        tmdb.lire = lambda url, entetes=None: {"results": [{"id": 4, "title": "Prisoners", "release_date": "2013-09-18"}]}
        momo.relier(self.con, self.config, tmdb)
        lus = momo.lus_dans_momo(self.json)
        self.assertEqual(list(lus), [4])
        self.assertEqual(lus[4][0]["phrase"], "un sommet")
        tri = json.loads(self.json.read_text())["cinema"]
        self.assertEqual(sorted(a for a, oui in tri.items() if oui), ["a1", "a2"])
        nombre = len(self.demandes)
        momo.relier(self.con, self.config, tmdb)
        self.assertEqual(len(self.demandes), nombre)  # rien de nouveau : rien à relire

    def test_retrouver(self):
        resultats = {"Tokyo Godfathers": [{"id": 1, "title": "Tokyo Godfathers", "release_date": "2003-11-08", "vote_count": 900},
                                          {"id": 2, "title": "Making of Tokyo Godfathers", "release_date": "2004", "vote_count": 3}],
                     "LA Confidential": [{"id": 3, "title": "L.A. Confidential", "release_date": "1997", "vote_count": 5000}],
                     "Les Misérables": [{"id": 4, "title": "Les Misérables", "release_date": "2012", "vote_count": 5000},
                                        {"id": 5, "title": "Les Misérables", "release_date": "2019", "vote_count": 3000}]}
        class Faux:
            config = Config()
            def obtenir(self, chemin, query, language):
                return {"results": resultats.get(query, [])}
        self.assertEqual(momo._retrouver(Faux(), "Tokyo Godfathers", 2001), 1)  # année fausse, titre sans concurrent
        self.assertEqual(momo._retrouver(Faux(), "LA Confidential", None), 3)   # ponctuation
        self.assertEqual(momo._retrouver(Faux(), "Les Misérables", 2019), 5)    # l'année départage
        self.assertIsNone(momo._retrouver(Faux(), "Les Misérables", None))      # homonymes : on ne devine pas

    def test_rubrique_lu_dans_momo(self):
        lus = {4: [{"id": "a1", "titre": "Sicario, critique", "site": "revue.fr", "date": "2026-11-01", "phrase": "un sommet"}]}
        d = site.Donnees(self.con, "2026-01-01", lus=lus)
        self.assertEqual(site.lus_dans_momo(d), [4])
        self.assertIn("Réalisé par", site._carte_lu(d, 4))
        self.assertIn("<h2>Dans mes articles</h2>", site.page_film(d, 4))

    def test_films_a_venir(self):
        con, *_ = catalogue(TRAKT, a_l_affiche=[50])  # Dune 3 sort le 16 décembre 2026
        self.addCleanup(con.close)
        self.assertIn(50, [i for i, _ in site.films_a_venir(site.Donnees(con, "2026-12-01"))])
        self.assertNotIn(50, [i for i, _ in site.films_a_venir(site.Donnees(con, "2026-12-20"))])
        lus = {50: [{"id": "a1", "titre": "Dune 3 en avance", "site": "", "date": "2026-11-01", "phrase": ""}]}
        avant = site.Donnees(con, "2026-12-01", lus=lus)
        self.assertNotIn(50, site.lus_dans_momo(avant))  # pas encore sorti : rubrique à venir
        self.assertIn("<p class=infos>Sortie le 18 déc.</p>", site._carte_a_venir(avant, 50, []))
        # Les prochaines sorties d'abord : Dune 3 (18 déc.) avant le film de 2999.
        a_venir = [i for i, _ in site.films_a_venir(avant)]
        self.assertLess(a_venir.index(50), a_venir.index(6))
        # Sa page : un groupe par date de sortie, puis par mois au-delà de trois mois.
        groupes = site.a_venir_par_date(avant)
        self.assertEqual(groupes[0][0], "Vendredi 18 décembre")
        self.assertEqual(groupes[-1][0], "Janvier 2999")

    def test_fiche_film(self):
        momo.relier(self.con, self.config)
        d = site.Donnees(self.con, "2026-01-01", momo.consacres(self.json))
        self.assertIn('<a href="feuillet://read/a1">Sicario, critique</a>', site.page_film(d, 1))
        self.assertNotIn("Dans mes articles", site.page_film(d, 2))
        self.assertIn('<a href="feuillet://read/a4">Portrait de Roger Deakins</a>', site.page_personne(d, 10))
        self.assertNotIn("Dans mes articles", site.page_personne(d, 11))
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
