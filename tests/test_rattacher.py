import json
import tempfile
import unittest

from kino import rattacher

FILMS = {
    1: {"id": 1, "title": "Foxcatcher", "original_title": "Foxcatcher", "release_date": "2014-11-14",
        "credits": {"crew": [{"job": "Director", "name": "Bennett Miller"}],
                    "cast": [{"name": "Steve Carell"}, {"name": "Channing Tatum"}]}},
    2: {"id": 2, "title": "Team Foxcatcher", "original_title": "Team Foxcatcher", "release_date": "2016-04-29",
        "credits": {"crew": [{"job": "Director", "name": "Jon Greenhalgh"}], "cast": []}},
    3: {"id": 3, "title": "Breathless", "original_title": "Ddongpari", "release_date": "2009-04-16",
        "credits": {"crew": [{"job": "Director", "name": "Yang Ik-june"}], "cast": []}},
    4: {"id": 4, "title": "À bout de souffle made in USA", "original_title": "Breathless",
        "release_date": "1983-05-13", "credits": {"crew": [{"job": "Director", "name": "Jim McBride"}], "cast": []}},
    5: {"id": 5, "title": "Film futur", "original_title": "Foxcatcher", "release_date": "2030-01-01",
        "credits": {"crew": [], "cast": []}},
}
RECHERCHE = {"Foxcatcher": [1, 2, 5], "Breathless": [3, 4],
             "La Somme de toutes les peurs": [], "The Sum of all fears": []}


def recherche(titre, annee=None):
    return [dict(FILMS[i], credits=None) for i in RECHERCHE.get(titre, [])]


def critique(titre, annee, texte=""):
    return {"id": 9, "titre": titre, "date": f"{annee}-01-15T00:00:00", "texte": texte}


class Rattacher(unittest.TestCase):
    def test_titres(self):
        self.assertEqual(rattacher.titres_de("La Somme de toutes les peurs (The Sum of all fears)"),
                         ["La Somme de toutes les peurs", "The Sum of all fears",
                          "La Somme de toutes les peurs (The Sum of all fears)",
                          "Somme de toutes les peurs"])
        self.assertEqual(rattacher.recherches_de({"titre": "Lovers", "date": "1999-05-01"}),
                         [("Lovers", None), ("Lovers", 1999), ("Lovers", 1998)])
        self.assertEqual(rattacher.titres_de("Ce que je sais d’elle… d’un simple regard…"),
                         ["Ce que je sais d’elle… d’un simple regard"])
        self.assertEqual(rattacher.normaliser("L’Étoffe des héros"), "l etoffe des heros")
        self.assertEqual(rattacher.titres_de("Les Contes de l’âge d’or"),
                         ["Les Contes de l’âge d’or", "Contes de l’âge d’or"])
        self.assertEqual(rattacher.titres_de("La Sentinelle / La Vie des morts"),
                         ["La Sentinelle / La Vie des morts", "La Sentinelle", "La Vie des morts",
                          "Sentinelle / La Vie des morts"])
        self.assertEqual(rattacher.titres_de("Lovers"), ["Lovers"])
        self.assertEqual(rattacher.titres_de("Leon"), ["Leon"])

    def test_realisateur_cite(self):
        r = rattacher.rattacher_une(critique("Foxcatcher", 2015, "Le film de Bennett Miller, avec Carell."),
                                    recherche, FILMS.get)
        self.assertEqual((r["tmdb"], r["confiance"]), (1, "sûr"))
        self.assertEqual(r["indices"], ["Bennett Miller (réalisation)", "Steve Carell (interprétation)"])

    def test_sans_texte_titre_et_annee(self):
        r = rattacher.rattacher_une(critique("Foxcatcher", 2015), recherche, FILMS.get)
        self.assertEqual((r["tmdb"], r["confiance"]), (1, "probable"))

    def test_film_posterieur_ecarte(self):
        r = rattacher.rattacher_une(critique("Foxcatcher", 2015), recherche, FILMS.get)
        self.assertNotIn(5, [a["tmdb"] for a in r["autres"]][:1])

    def test_titre_original_homonyme(self):
        r = rattacher.rattacher_une(critique("Breathless", 2010), recherche, FILMS.get)
        self.assertEqual(r["tmdb"], 3)        # le film coréen, pas le remake de 1983

    def test_separateurs_unicode_dans_le_texte(self):
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".jsonl", delete=False) as f:
            for texte in ("une\u2028ligne\u2029puis\x85la suite\x1c", "normale"):
                f.write(json.dumps({"id": 1, "titre": "x", "texte": texte}, ensure_ascii=False) + "\n")
        critiques = rattacher.lire_critiques(f.name)
        self.assertEqual([c["texte"] for c in critiques], ["une\u2028ligne\u2029puis\x85la suite\x1c", "normale"])

    def test_aucun_resultat(self):
        r = rattacher.rattacher_une(critique("La Somme de toutes les peurs (The Sum of all fears)", 2002),
                                    recherche, FILMS.get)
        self.assertEqual((r["tmdb"], r["confiance"]), (None, "aucun"))
        self.assertEqual(r["titre_critique"], "La Somme de toutes les peurs (The Sum of all fears)")


if __name__ == "__main__":
    unittest.main()
