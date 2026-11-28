"""Les notes de Chronicart (sur 5, 1997-2018), lues dans l'API WordPress du site, arrêté mais
toujours en ligne, puis rapprochées des films du catalogue comme les critiques de Télérama (voir
telerama.rapprocher). Le site ne bouge plus : les pages lues restent dans le cache."""

import html
import json
import re
import time
from datetime import datetime, timedelta, timezone

from .reseau import ErreurReseau

API = ("https://www.chronicart.com/wp-json/wp/v2/posts?categories={categorie}&per_page=100&page={page}"
       "&_fields=date,title,acf.noterate,acf.infoData")
CINEMA = 2              # catégorie « Cinéma »
PAGES_MAX = 80
PAUSE = 1.0
GARDER_JOURS = 3650
AJOUTER_DES = 4         # les films notés au moins 4/5 absents du catalogue y sont cherchés (TMDB)


def sur_10(note):
    return 2 + 1.5 * note   # 5/5 → 9,5 ; 1/5 → 3,5


def _texte(fragment):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", fragment or ""))).strip()


def _fiche(info):
    """{libellé: valeur} de la fiche : « <p><b>Réalisateur</b> Paul Thomas Anderson</p> »…"""
    return {_texte(l).rstrip(" :"): _texte(v)
            for l, v in re.findall(r"<b>(.*?)</b>(.*?)</p>", info or "", re.S)}


def lire_critique(article):
    """(titre, réalisateur, année, note de 1 à 5) d'un article de l'API, ou None sans note. Le 0
    est la valeur par défaut des articles sans note (festivals, entretiens) : il n'en est pas une."""
    acf = article.get("acf") or {}
    note = acf.get("noterate")
    if note in ("", None) or int(note) == 0:
        return None
    fiche = _fiche(acf.get("infoData"))
    annee = re.search(r"\b(19|20)\d{2}\b", fiche.get("Date de sortie", "")) or re.match(r"\d{4}", article.get("date") or "")
    if not annee:
        return None
    titre = re.sub(r"\s*\([^)]*\)$", "", _texte((article.get("title") or {}).get("rendered")))  # « (Frequency) »
    return (titre, fiche.get("Réalisateur", ""),
            int(annee.group(0)), int(note))


def notes(tmdb, lire, attente=time.sleep, journal=print):
    """[(titre, réalisateur, année, note sur 5)] des critiques notées, page par page (cache)."""
    limite = (datetime.now(timezone.utc) - timedelta(days=GARDER_JOURS)).isoformat()
    critiques = []
    for page in range(1, PAGES_MAX + 1):
        cle = f"chronicart:{page}"
        ligne = tmdb.con.execute("SELECT corps FROM cache WHERE cle = ? AND date >= ?", (cle, limite)).fetchone()
        articles = json.loads(ligne["corps"]) if ligne else None
        if not ligne:
            try:
                articles = lire(API.format(categorie=CINEMA, page=page))
            except ErreurReseau as erreur:
                if "HTTP 400" not in str(erreur):   # au-delà de la dernière page
                    journal(f"Chronicart injoignable : {erreur}")
                break
            attente(PAUSE)
            tmdb._ranger(cle, articles)
            tmdb.con.commit()
        if not articles:
            break
        critiques += [c for a in articles if (c := lire_critique(a))]
    return critiques
