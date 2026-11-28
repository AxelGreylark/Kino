import json
import tempfile
import unittest
from pathlib import Path

from kino import critiques, site
from test_catalogue import TRAKT, catalogue


def ecrire(dossier, nom, lignes):
    (dossier / nom).write_text("".join(json.dumps(l, ensure_ascii=False) + "\n" for l in lignes), encoding="utf-8")


class Charger(unittest.TestCase):
    def setUp(self):
        self.dossier = Path(tempfile.mkdtemp())
        ecrire(self.dossier, "critiques.jsonl", [
            {"id": 10, "titre": "Sicario", "auteur": "Yal Sadat", "date": "2015-10-07T00:00:00",
             "lien": "https://www.chronicart.com/cinema/sicario/", "chapeau": None,
             "texte": "Première phrase sur la frontière. " * 20 + " fin"},
            {"id": 11, "titre": "Sicario (bis)", "auteur": "Jean Dupont", "date": "2015-09-01T00:00:00",
             "lien": "https://www.chronicart.com/cinema/sicario-cannes/", "chapeau": "Vu à Cannes.", "texte": "…"},
            {"id": 12, "titre": "Douteux", "auteur": "X", "date": None, "lien": None, "texte": "x"},
            {"id": 13, "titre": "Cannes 2015 #1", "auteur": "X", "date": None, "lien": None, "texte": "x"},
        ])
        ecrire(self.dossier, "rattachements.jsonl", [
            {"id": 10, "tmdb": 1, "confiance": "sûr"},
            {"id": 11, "tmdb": 1, "confiance": "probable"},
            {"id": 12, "tmdb": 2, "confiance": "à vérifier"},
            {"id": 13, "tmdb": None, "confiance": "aucun"},
        ])

    def test_seuls_les_rattachements_fiables(self):
        resultat = critiques.charger(self.dossier)
        self.assertEqual(list(resultat), [1])
        self.assertEqual([c["id"] for c in resultat[1]], [11, 10])          # par date
        self.assertEqual(resultat[1][0]["extrait"], "Vu à Cannes.")         # le chapeau d'abord
        self.assertEqual(resultat[1][1]["archive"],
                         "https://web.archive.org/web/2024/https://www.chronicart.com/cinema/sicario/")

    def test_extrait_coupe_a_la_phrase(self):
        e = critiques.extrait({"texte": "Première phrase sur la frontière. " * 20})
        self.assertLessEqual(len(e), critiques.EXTRAIT)
        self.assertTrue(e.endswith("frontière."))
        self.assertTrue(critiques.extrait({"texte": "mot " * 200}).endswith("…"))

    def test_sans_archive(self):
        self.assertEqual(critiques.charger(Path(tempfile.mkdtemp())), {})

    def test_plumes(self):
        par_film = {1: [{"auteur": "A"}, {"auteur": "B"}], 2: [{"auteur": "A"}], 3: [{"auteur": None}], 9: [{"auteur": "C"}]}
        self.assertEqual(critiques.plumes(par_film, {1, 2, 3}), [("A", [1, 2]), ("B", [1])])


class Site(unittest.TestCase):
    def test_fiche_et_profil(self):
        con, *_ = catalogue(TRAKT)
        self.addCleanup(con.close)
        dossier = Path(tempfile.mkdtemp()) / "site"
        par_film = {1: [{"id": 10, "titre": "Sicario", "auteur": "Yal Sadat", "date": "2015-10-07T00:00:00",
                         "lien": "https://www.chronicart.com/cinema/sicario/",
                         "archive": "https://web.archive.org/web/2024/https://www.chronicart.com/cinema/sicario/",
                         "extrait": "Villeneuve <filme> la frontière."}]}
        site.generer(con, dossier, jour="2026-01-01", critiques=par_film)
        fiche = (dossier / "film/1.html").read_text(encoding="utf-8")
        self.assertIn("La critique de Chronic’art", fiche)
        self.assertIn("« Villeneuve &lt;filme&gt; la frontière. »", fiche)
        self.assertIn('href="https://www.chronicart.com/cinema/sicario/"', fiche)
        self.assertIn("Yal Sadat", fiche)
        self.assertNotIn("Chronic’art", (dossier / "film/2.html").read_text(encoding="utf-8"))
        profil = (dossier / "profil.html").read_text(encoding="utf-8")
        self.assertIn("Les plumes de Chronic’art", profil)
        self.assertIn("<b>Yal Sadat</b> · 1 de mes films", profil)

    def test_sans_critiques_rien_ne_change(self):
        con, *_ = catalogue(TRAKT)
        self.addCleanup(con.close)
        dossier = Path(tempfile.mkdtemp()) / "site"
        site.generer(con, dossier, jour="2026-01-01")
        self.assertNotIn("Chronic’art", (dossier / "profil.html").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
