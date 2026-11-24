"""Les top 10 annuels de la rédaction des Cahiers du cinéma (depuis 2015), lus sur leur site et
rapprochés des films du catalogue comme les critiques de Télérama (voir telerama.rapprocher)."""

import html
import json
import re
import time
from datetime import date, datetime, timedelta, timezone

from . import telerama
from .reseau import ErreurReseau

PAGE = "https://cahiersducinema.com/fr-fr/article/top-10/top-10-{annee}"
DEPUIS = 2015
POIDS = 1.5              # s'ajoute à P, comme un prix de festival
RELIRE_JOURS = 30        # l'année en cours et la précédente ; les autres ne changent plus
PAUSE = 2.0

def valeur(annee, rang):
    return (11 - rang) * 10_000 + annee


def annee_rang(v):
    return v % 10_000, 11 - v // 10_000


_LI = re.compile(r"<li\b[^>]*>(.*?)</li>", re.S)
_GRAS = re.compile(r"<(strong|b)\b[^>]*>(.*?)</\1>", re.S)


def _texte(fragment):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", fragment))).strip()


def _realisateur(texte):
    texte = re.sub(r"^[,\s]*(de |d[’'])?", "", texte)
    return re.sub(r"\s*\(\d{4}\)\.?$|\s+et$", "", texte).strip()


def _entrees(fragment):
    """[(titre, réalisateur)] d'un morceau où chaque titre est en gras, suivi de « de Réalisateur »
    (la mise en forme varie selon les années : italique ou non, gras coupé en morceaux)."""
    morceaux = _GRAS.split(fragment)  # texte, balise, gras, balise, gras…, texte
    films, titre = [], []
    for k in range(0, len(morceaux), 3):
        reste = _texte(morceaux[k])
        if titre and reste.strip(" ,"):  # du texte après le gras : le réalisateur
            films.append((" ".join(titre), _realisateur(reste)))
            titre = []
        if k + 2 < len(morceaux):
            titre.append(_texte(morceaux[k + 2]))
    return films


def lire_page(texte):
    """[(titre, réalisateur)] du top 10 de la rédaction : la première liste après « de la
    rédaction » (à défaut, la première de l'article), et les ex aequo du dixième rang écrits
    juste après dans un paragraphe."""
    debut = texte.upper().find("DE LA RÉDACTION")
    debut = texte.find("<ol", debut if debut >= 0 else 0)
    fin = texte.find("</ol>", debut)
    if debut < 0 or fin < 0:
        return []
    films = [f for li in _LI.findall(texte[debut:fin]) for f in _entrees(li)[:1]]
    if len(films) < 10 and (m := re.match(r"\s*<p\b[^>]*>(.*?)</p>", texte[fin + 5:], re.S)) and _GRAS.search(m.group(1)):
        films += _entrees(m.group(1))
    return films[:11]


def classements(tmdb, lire=telerama.telecharger, attente=time.sleep, aujourdhui=None, journal=print):
    """[(titre, réalisateur, année, rang)] de tous les top 10, chaque page rangée dans le cache."""
    annee_courante = (aujourdhui or date.today()).year
    resultat = []
    for annee in range(DEPUIS, annee_courante + 1):
        cle = f"cahiers:{annee}"
        frais = RELIRE_JOURS if annee >= annee_courante - 1 else 3650
        limite = (datetime.now(timezone.utc) - timedelta(days=frais)).isoformat()
        ligne = tmdb.con.execute("SELECT corps FROM cache WHERE cle = ? AND date >= ?", (cle, limite)).fetchone()
        if ligne:
            films = [tuple(f) for f in json.loads(ligne["corps"])]
        else:
            try:
                texte = lire(PAGE.format(annee=annee))
            except ErreurReseau as erreur:
                journal(f"Cahiers du cinéma injoignables ({annee}) : {erreur}")
                continue
            attente(PAUSE)
            films = lire_page(texte) if texte else []
            tmdb._ranger(cle, films)
            tmdb.con.commit()
        resultat += [(t, r, annee, min(rang, 10)) for rang, (t, r) in enumerate(films, 1)]
        if not films and annee < annee_courante:
            journal(f"Cahiers du cinéma : top 10 {annee} illisible ou absent")
    return resultat
