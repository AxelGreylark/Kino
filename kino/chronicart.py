"""Archive Chronic'art : des fichiers de l'API WordPress aux critiques propres.

Entrée : le dossier où ont été rangés posts-001.json, posts-002.json… et
categories.json, tels que l'API du site les renvoie. Rien n'est lu sur le réseau.
Sortie : critiques.jsonl (une critique par ligne), un fichier Markdown par
critique, et la liste des images à télécharger.
"""

import html
import json
import re
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

BLOCS = {"p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "ul", "ol", "li",
         "figure", "figcaption", "table", "tr", "section", "article", "hr"}
IGNORES = {"script", "style", "noscript", "iframe", "svg"}


class _Texte(HTMLParser):
    """HTML → texte lisible : paragraphes séparés par une ligne vide."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.morceaux, self.images, self.ignore = [], [], 0

    def handle_starttag(self, balise, attributs):
        if balise in IGNORES:
            self.ignore += 1
        elif balise == "br":
            self.morceaux.append("\n")
        elif balise in BLOCS:
            self.morceaux.append("\n\n- " if balise == "li" else "\n\n")
        if balise == "img":
            src = dict(attributs).get("src")
            if src and src not in self.images:
                self.images.append(src)

    def handle_endtag(self, balise):
        if balise in IGNORES:
            self.ignore = max(0, self.ignore - 1)
        elif balise in BLOCS:
            self.morceaux.append("\n\n")

    def handle_data(self, donnees):
        if not self.ignore:
            self.morceaux.append(donnees)


def texte(contenu_html):
    lecteur = _Texte()
    lecteur.feed(contenu_html or "")
    brut = "".join(lecteur.morceaux).replace("\xa0", " ")
    brut = re.sub(r"[ \t]+", " ", brut)
    brut = re.sub(r" *\n *", "\n", brut)
    brut = re.sub(r"\n{3,}", "\n\n", brut).strip()
    # Les éléments d'une même liste se suivent sans ligne vide.
    brut = re.sub(r"(^|\n)(- [^\n]*)\n\n(?=- )", r"\1\2\n", brut)
    brut = re.sub(r"(\n- [^\n]*)\n\n(?=- )", r"\1\n", brut)
    return brut, lecteur.images


def _rendu(champ):
    return (champ or {}).get("rendered", "") if isinstance(champ, dict) else (champ or "")


def lire_dossier(dossier):
    dossier = Path(dossier)
    articles = []
    for fichier in sorted(dossier.glob("posts-*.json")):
        lot = json.loads(fichier.read_text(encoding="utf-8"))
        if isinstance(lot, list):
            articles.extend(lot)
    categories = []
    for fichier in sorted(dossier.glob("categories*.json")):
        categories.extend(json.loads(fichier.read_text(encoding="utf-8")))
    return articles, categories


def rubrique(categories, *noms):
    """Identifiants d'une rubrique (par slug ou par nom) et de toutes ses sous-rubriques."""
    voulus = {n.lower() for n in noms}
    ids = {c["id"] for c in categories
           if c.get("slug", "").lower() in voulus or html.unescape(c.get("name", "")).lower() in voulus}
    while True:
        enfants = {c["id"] for c in categories if c.get("parent") in ids} - ids
        if not enfants:
            return ids
        ids |= enfants


def _termes(article):
    """Catégories et mots-clés, depuis _embedded (si demandé à l'API)."""
    cats, tags = [], []
    for groupe in (article.get("_embedded") or {}).get("wp:term") or []:
        for terme in groupe or []:
            nom = html.unescape(terme.get("name", ""))
            (cats if terme.get("taxonomy") == "category" else tags).append(nom)
    return cats, tags


def lire_auteurs(dossier):
    """auteurs.tsv : « id<TAB>titre de la page auteur », construit à part.

    Le site ne livre pas les noms par l'API ; la page /?author=ID, elle, les
    affiche dans son titre (« Jean Dupont, auteur à Chronic'art » ou proche).
    On garde ce qui précède le premier séparateur."""
    fichier = Path(dossier) / "auteurs.tsv"
    noms = {}
    if not fichier.is_file():
        return noms
    for ligne in fichier.read_text(encoding="utf-8").splitlines():
        ident, _, titre = ligne.partition("\t")
        nom = re.split(r",| \| | [–—-] | :: ", html.unescape(titre).strip(), maxsplit=1)[0].strip()
        if ident.strip().isdigit() and nom and "chronic" not in nom.lower() and "introuvable" not in nom.lower():
            noms[int(ident)] = nom
    return noms


def critique(article, noms_categories=None, noms_auteurs=None):
    corps, images = texte(_rendu(article.get("content")))
    chapeau, _ = texte(_rendu(article.get("excerpt")))
    cats, tags = _termes(article)
    if not cats and noms_categories:
        cats = [noms_categories[i] for i in article.get("categories") or [] if i in noms_categories]
    auteurs = (article.get("_embedded") or {}).get("author") or []
    auteur = html.unescape(auteurs[0].get("name", "")) if auteurs and auteurs[0].get("name") else None
    auteur = auteur or (noms_auteurs or {}).get(article.get("author"))
    vignette = ((article.get("_embedded") or {}).get("wp:featuredmedia") or [{}])[0].get("source_url")
    return {
        "id": article["id"],
        "date": None if (article.get("date") or "-").startswith("-") else article.get("date"),
        "modifie": article.get("modified"),
        "titre": html.unescape(re.sub(r"<[^>]+>", "", _rendu(article.get("title")))).strip(),
        "slug": article.get("slug"),
        "lien": article.get("link"),
        "auteur": auteur,
        "auteur_id": article.get("author"),
        "categories": cats,
        "mots_cles": tags,
        "chapeau": chapeau or None,
        "texte": corps,
        "mots": len(corps.split()),
        "images": ([vignette] if vignette else []) + [i for i in images if i != vignette],
    }


def _markdown(c):
    def yaml(v):
        return json.dumps(v, ensure_ascii=False)
    lignes = ["---", f"titre: {yaml(c['titre'])}", f"date: {(c['date'] or '')[:10]}",
              f"auteur: {yaml(c['auteur'])}", f"source: {yaml(c['lien'])}",
              f"chronicart_id: {c['id']}", f"categories: {yaml(c['categories'])}",
              f"mots_cles: {yaml(c['mots_cles'])}", "---", "", f"# {c['titre']}", ""]
    if c["chapeau"]:
        lignes += [f"> {c['chapeau']}".replace("\n", "\n> "), ""]
    lignes += [c["texte"], "", f"Source : [Chronic'art]({c['lien']})", ""]
    return "\n".join(lignes)


def extraire(dossier, sortie, rubriques=("cinema", "cinéma"), tout=False):
    articles, categories = lire_dossier(dossier)
    if not articles:
        raise SystemExit(f"Aucun fichier posts-*.json lisible dans {dossier}")
    noms = {c["id"]: html.unescape(c.get("name", "")) for c in categories}
    auteurs = lire_auteurs(dossier)
    ids = None if tout else rubrique(categories, *rubriques)
    if ids is not None and not ids:
        raise SystemExit(f"Aucune rubrique « {', '.join(rubriques)} » dans categories.json")

    vus, critiques = set(), []
    for a in articles:
        if a.get("id") in vus or (ids is not None and not ids & set(a.get("categories") or [])):
            continue
        vus.add(a["id"])
        critiques.append(critique(a, noms, auteurs))
    critiques.sort(key=lambda c: (c["date"] or "", c["id"]))

    sortie = Path(sortie)
    (sortie / "critiques").mkdir(parents=True, exist_ok=True)
    with open(sortie / "critiques.jsonl", "w", encoding="utf-8") as f:
        for c in critiques:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")
    for c in critiques:
        annee = (c["date"] or "sans-date")[:4] if c["date"] else "sans-date"
        chemin = sortie / "critiques" / annee / f"{c['id']}-{c['slug'] or 'sans-titre'}.md"
        chemin.parent.mkdir(exist_ok=True)
        chemin.write_text(_markdown(c), encoding="utf-8")
    images = sorted({i for c in critiques for i in c["images"]})
    (sortie / "images.txt").write_text("\n".join(images) + ("\n" if images else ""), encoding="utf-8")

    return {
        "articles lus": len(articles),
        "critiques": len(critiques),
        "sans texte": sum(1 for c in critiques if c["mots"] < 50),
        "images": len(images),
        "par année": dict(sorted(Counter((c["date"] or "?")[:4] for c in critiques).items())),
        "auteurs": Counter(c["auteur"] or f"n°{c['auteur_id']}" for c in critiques).most_common(10),
    }


def principal(argv=None):
    """Lancement autonome : python3 chronicart.py ~/Chronicart/api --sortie ~/Chronicart"""
    import argparse
    parseur = argparse.ArgumentParser(description="Critiques Chronic'art depuis une copie de l'API.")
    parseur.add_argument("dossier", help="dossier contenant posts-*.json et categories.json")
    parseur.add_argument("--sortie", help="où écrire les résultats (par défaut : le dossier lui-même)")
    parseur.add_argument("--tout", action="store_true", help="toutes les rubriques, pas seulement le cinéma")
    args = parseur.parse_args(argv)
    bilan = extraire(Path(args.dossier).expanduser(), Path(args.sortie or args.dossier).expanduser(),
                     tout=args.tout)
    print(f"{bilan['critiques']} critiques sur {bilan['articles lus']} articles lus"
          f" ({bilan['sans texte']} de moins de 50 mots), {bilan['images']} images à télécharger")
    print("Par année : " + ", ".join(f"{a} {n}" for a, n in bilan["par année"].items()))
    print("Auteurs : " + ", ".join(f"{a} ({n})" for a, n in bilan["auteurs"]))


if __name__ == "__main__":
    principal()
