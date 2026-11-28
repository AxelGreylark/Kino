import json
import tempfile
import unittest
from pathlib import Path

from kino import chronicart

CATEGORIES = [
    {"id": 1, "name": "Cinéma", "slug": "cinema", "parent": 0},
    {"id": 2, "name": "Critiques", "slug": "critiques-cinema", "parent": 1},
    {"id": 3, "name": "Musique", "slug": "musique", "parent": 0},
]


def article(ident, categories, contenu, titre="Heat", embed=True):
    a = {"id": ident, "date": f"2003-0{ident}-01T10:00:00", "modified": "2004-01-01T00:00:00",
         "slug": f"article-{ident}", "link": f"https://www.chronicart.com/a-{ident}/",
         "title": {"rendered": titre}, "author": 7, "categories": categories,
         "excerpt": {"rendered": "<p>Le chapeau&nbsp;!</p>"}, "content": {"rendered": contenu}}
    if embed:
        a["_embedded"] = {"author": [{"name": "Jean Dupont"}],
                          "wp:term": [[{"taxonomy": "category", "name": "Cin&eacute;ma"}],
                                      [{"taxonomy": "post_tag", "name": "Michael Mann"}]]}
    return a


class Texte(unittest.TestCase):
    def test_html_en_texte(self):
        brut, images = chronicart.texte(
            "<p>Un <em>polar</em>&nbsp;:<br>deux lignes.</p><script>x()</script>"
            "<ul><li>un</li><li>deux</li></ul><p><img src='a.jpg'>Fin &amp; suite</p>")
        self.assertEqual(brut, "Un polar :\ndeux lignes.\n\n- un\n- deux\n\nFin & suite")
        self.assertEqual(images, ["a.jpg"])


class Extraction(unittest.TestCase):
    def setUp(self):
        self.dossier = Path(tempfile.mkdtemp())
        lot1 = [article(1, [2], "<p>" + "mot " * 60 + "</p>", "L&rsquo;Heure d&#8217;été"),
                article(2, [3], "<p>Un disque.</p>")]
        lot2 = [article(3, [1], "<p>Court.</p>", embed=False), lot1[0]]   # doublon entre deux pages
        (self.dossier / "posts-001.json").write_text(json.dumps(lot1), encoding="utf-8")
        (self.dossier / "posts-002.json").write_text(json.dumps(lot2), encoding="utf-8")
        (self.dossier / "categories.json").write_text(json.dumps(CATEGORIES), encoding="utf-8")

    def test_rubrique_et_sous_rubriques(self):
        self.assertEqual(chronicart.rubrique(CATEGORIES, "cinema"), {1, 2})

    def test_extraction(self):
        bilan = chronicart.extraire(self.dossier, self.dossier)
        self.assertEqual((bilan["articles lus"], bilan["critiques"], bilan["sans texte"]), (4, 2, 1))
        lignes = [json.loads(l) for l in (self.dossier / "critiques.jsonl").read_text().splitlines()]
        premiere, seconde = lignes
        self.assertEqual(premiere["titre"], "L’Heure d’été")
        self.assertEqual((premiere["auteur"], premiere["mots_cles"]), ("Jean Dupont", ["Michael Mann"]))
        self.assertEqual(premiere["chapeau"], "Le chapeau !")
        self.assertEqual(seconde["categories"], ["Cinéma"])       # sans _embedded : depuis categories.json
        self.assertIsNone(seconde["auteur"])
        md = (self.dossier / "critiques" / "2003" / "1-article-1.md").read_text()
        self.assertIn('source: "https://www.chronicart.com/a-1/"', md)
        self.assertIn("# L’Heure d’été", md)

    def test_auteurs_depuis_les_pages_auteur(self):
        (self.dossier / "auteurs.tsv").write_text(
            "7\tMarie Curie, auteur sur Chronic&#039;art\n8\tPage introuvable - Chronic'art\n",
            encoding="utf-8")
        self.assertEqual(chronicart.lire_auteurs(self.dossier), {7: "Marie Curie"})
        chronicart.extraire(self.dossier, self.dossier)
        seconde = [json.loads(l) for l in (self.dossier / "critiques.jsonl").read_text().splitlines()][1]
        self.assertEqual(seconde["auteur"], "Marie Curie")

    def test_date_nulle(self):
        a = article(4, [1], "<p>x</p>")
        a["date"] = "-0001-11-30T00:00:00"
        self.assertIsNone(chronicart.critique(a)["date"])

    def test_tout(self):
        self.assertEqual(chronicart.extraire(self.dossier, self.dossier, tout=True)["critiques"], 3)


if __name__ == "__main__":
    unittest.main()
