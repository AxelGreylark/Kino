"""Site statique, brouillon de l'interface : le fil du jour, une page par film et par
personne, à voir, et un index pour la recherche. Régénéré à chaque sync."""

import json
import math
import random
import re
import shutil
import unicodedata
from collections import defaultdict
from datetime import date
from html import escape
from pathlib import Path
from urllib.parse import quote

from . import requetes
from .catalogue import LONG_METRAGE
from .requetes import POIDS_POSTES, poste_fr

IMAGES = "https://image.tmdb.org/t/p/"

DEPARTEMENTS_FR = {
    "Directing": "Réalisation",
    "Writing": "Scénario",
    "Camera": "Image",
    "Editing": "Montage",
    "Art": "Décors",
    "Costume & Make-Up": "Costumes et maquillage",
    "Sound": "Son",
    "Visual Effects": "Effets visuels",
    "Lighting": "Lumière",
    "Production": "Production",
    "Crew": "Équipe",
    "Acting": "Interprétation",
    "Self": "Dans son propre rôle",
}

# Ordre d'affichage des postes clés sur la fiche film.
ORDRE_CLES = ["Director", "Screenplay", "Writer", "Story", "Director of Photography", "Editor",
              "Production Design", "Costume Design", "Original Music Composer", "Actor"]



# --- Données -------------------------------------------------------------------------

class Donnees:
    """Tout le catalogue en mémoire : une passe de lecture, puis des milliers de pages."""

    def __init__(self, con, aujourdhui, momo=None):
        self.aujourdhui = aujourdhui
        # Articles de Momo consacrés à chaque film, à chaque personne.
        self.momo_films, self.momo_personnes = momo or ({}, {})
        self.films = {l["tmdb_id"]: dict(l) for l in con.execute("SELECT * FROM film")}
        self.personnes = {l["tmdb_id"]: dict(l) for l in con.execute("SELECT * FROM personne")}
        self.credits_film, self.credits_personne = defaultdict(list), defaultdict(list)
        for c in con.execute("SELECT * FROM credit"):
            c = dict(c)
            self.credits_film[c["film_id"]].append(c)
            self.credits_personne[c["personne_id"]].append(c)
        self.visionnages = defaultdict(list)
        for v in con.execute("SELECT film_id, date FROM visionnage ORDER BY date"):
            self.visionnages[v["film_id"]].append(v["date"])
        self.vus = set(self.visionnages)
        # Combien de mes films chaque personne a faits, tous postes confondus.
        self.nb_vus = {p: len({c["film_id"] for c in cs if c["film_id"] in self.vus})
                       for p, cs in self.credits_personne.items()}
        self.sagas = defaultdict(set)
        for l in con.execute("SELECT film_a, film_b FROM lien_film WHERE type = 'saga'"):
            self.sagas[l["film_a"]].add(l["film_b"])
            self.sagas[l["film_b"]].add(l["film_a"])
        films, self.liens, self.noms = requetes.liens_a_voir(con, votes_min=0, aujourdhui=aujourdhui)
        self.scores = {i: requetes.score(self.liens[i]) for i in films}
        # Mes œuvres de chaque personne à un poste clé (une saga compte pour une).
        self.oeuvres_vues = requetes.oeuvres_vues(con)
        self.a_voir = requetes.a_voir(con, limite=50, aujourdhui=aujourdhui)
        self.cultes = requetes.films_cultes(con)
        # Une page pour qui compte : un poste clé, une filmographie, ou plusieurs films.
        self.avec_page = {
            p for p, cs in self.credits_personne.items()
            if self.personnes.get(p, {}).get("filmographie") or any(c["cle"] for c in cs)
            or len({c["film_id"] for c in cs}) >= 2
        }

    def titre(self, film_id):
        f = self.films.get(film_id) or {}
        return f.get("titre") or f"Film {film_id}"


# --- Gabarits ------------------------------------------------------------------------

def _url_film(i):
    return f"/film/{i}.html"


def _url_personne(i):
    return f"/personne/{i}.html"


def _image(chemin, taille, classe, alt=""):
    if not chemin:
        return f'<div class="{classe} vide"></div>'
    return f'<img class="{classe}" loading="lazy" src="{IMAGES}{taille}{chemin}" alt="{escape(alt)}">'


def _lien_personne(d, p, texte=None):
    nom = escape(texte or d.personnes.get(p, {}).get("nom") or f"Personne {p}")
    return f'<a href="{_url_personne(p)}">{nom}</a>' if p in d.avec_page else nom


def _lien_film(d, i):
    f = d.films.get(i) or {}
    annee = f" <span class=annee>{f['annee']}</span>" if f.get("annee") else ""
    vu = " <span class=vu title=vu>✓</span>" if i in d.vus else ""
    return f'<a href="{_url_film(i)}">{escape(d.titre(i))}</a>{annee}{vu}'


def _compteur(d, p):
    n = d.nb_vus.get(p, 0)
    return f' <span class=compteur>{n} de tes films</span>' if n >= 2 else ""


def page(titre, corps, accueil=False):
    return f"""<!doctype html>
<html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(titre)} · Kino</title>
<link rel="stylesheet" href="/kino.css">
</head><body data-titre="{escape(titre)}"{' data-accueil' if accueil else ''}>
<header>
  <a class="marque" href="/">Kino</a>
  <nav><a href="/">Accueil</a> <a href="/a-voir.html">À voir</a></nav>
  <div class="recherche"><input type="search" placeholder="Film, personne…" aria-label="Rechercher">
  <ul class="resultats"></ul></div>
</header>
<nav class="ariane" aria-label="Parcours"></nav>
<main>
{corps}
</main>
<footer>Données de films et de personnes : TMDB. Ce projet n'est ni approuvé ni certifié par TMDB.</footer>
<script src="/kino.js"></script>
</body></html>
"""


# --- Fil du jour ---------------------------------------------------------------------

def _liens_film_vu(d, film_id, nombre=3):
    """Les personnes qui relient un film vu à mes autres films vus, les plus fortes d'abord :
    [(personne, poste, [autres films vus])]."""
    meilleurs, anime = {}, requetes.est_anime(d.films[film_id].get("genres"))
    for c in d.credits_film[film_id]:
        if not c["cle"]:
            continue
        autres = sorted({a["film_id"] for a in d.credits_personne[c["personne_id"]]
                         if a["film_id"] in d.vus and a["film_id"] != film_id and requetes.relie(
                             a["poste"], requetes.est_anime(d.films[a["film_id"]].get("genres")),
                             c["poste"], anime)})
        valeur = POIDS_POSTES.get(c["poste"], 0) * math.sqrt(len(autres) + 1)
        if autres and valeur > meilleurs.get(c["personne_id"], (0,))[0]:
            meilleurs[c["personne_id"]] = (valeur, c["poste"], autres)
    tries = sorted(meilleurs.items(), key=lambda e: -e[1][0])[:nombre]
    return [(p, poste, autres) for p, (_, poste, autres) in tries]


# Ce que fait une personne sur un film, en une proposition : « Hosoda le réalise ».
VERBES = {
    "Director": "le réalise",
    "Director of Photography": "en signe l'image",
    "Editor": "le monte",
    "Production Design": "en signe les décors",
    "Costume Design": "en signe les costumes",
    "Screenplay": "l'écrit",
    "Writer": "l'écrit",
    "Story": "en signe l'histoire",
    "Original Music Composer": "en compose la musique",
    "Actor": "y joue",
}


# Scénario, écriture et histoire : un même métier sous trois noms TMDB.
METIER = {"Writer": "Screenplay", "Story": "Screenplay"}


def _films_cles_vus(d, p, sauf=None, poste=None):
    """Mes films où la personne tient un poste clé (ce poste-là, si on le précise),
    les derniers vus d'abord."""
    films = {c["film_id"] for c in d.credits_personne[p] if c["cle"] and c["film_id"] in d.vus
             and (poste is None or METIER.get(c["poste"], c["poste"]) == METIER.get(poste, poste))} - {sauf}
    return sorted(films, key=lambda i: (max(d.visionnages[i]), d.films[i].get("date_sortie") or ""), reverse=True)


def _titre_et_autres(d, films, de="de tes films"):
    """« Belle et 4 autres de tes films »."""
    autres = f" et {len(films) - 1} autre{'s' if len(films) > 2 else ''} {de}" if len(films) > 1 else ""
    return f'<a href="{_url_film(films[0])}">{escape(d.titre(films[0]))}</a>{autres}'


def _relies(d, p, films, poste, film):
    """Ceux de ces films vus qui relient le film à la personne (voir requetes.relie)."""
    if film is None:
        return films
    anime = requetes.est_anime(d.films.get(film, {}).get("genres"))
    return [i for i in films if any(
        c["film_id"] == i and c["cle"] and requetes.relie(
            c["poste"], requetes.est_anime(d.films[i].get("genres")), poste, anime)
        for c in d.credits_personne[p])]


def _exemple(d, p, poste, film):
    """« , comme Belle et 4 autres de tes films » quand la personne tenait déjà ce poste
    dans mes films ; sinon ce qu'on connaît d'elle, sans laisser croire au même poste."""
    memes = _relies(d, p, _films_cles_vus(d, p, film, poste), poste, film)
    if memes:
        return ", comme " + _titre_et_autres(d, memes)
    autres = _relies(d, p, _films_cles_vus(d, p, film), poste, film)
    if not autres:
        return ""
    postes = sorted({poste_fr(c["poste"]) for c in d.credits_personne[p] if c["film_id"] in autres and c["cle"]})
    return f" ; tu as déjà vu {_titre_et_autres(d, autres, 'de ses films')} ({', '.join(postes)})"


def phrase_liens(d, liens, film=None):
    """Les liens d'un film en une phrase : le premier avec un exemple, les suivants en bref.
    liens : [(personne, poste)] ; film : celui dont on parle, jamais cité en exemple."""
    if not liens:
        return ""
    (p, poste), *suite = liens
    debut = f"{_lien_personne(d, p)} {VERBES.get(poste, 'y participe')}{_exemple(d, p, poste, film)}"
    if not suite:
        return debut + "."
    bref = [f"{_lien_personne(d, q)} {VERBES.get(r, 'y participe')}" for q, r in suite]
    return f"{debut} ; {' et '.join(bref)}."


def _carte(url, image, etiquette, titre, annee, phrase, plex=False):
    plex = " <span class=plex>dans Plex</span>" if plex else ""
    return f"""<article class="carte">
  <a class=visuel href="{url}">{image}</a>
  <p class=etiquette>{etiquette}{plex}</p>
  <h2><a href="{url}">{escape(titre)}</a> <span class=annee>{annee or ''}</span></h2>
  <p class=phrase>{phrase}</p></article>"""


def _carte_film_vu(d, film_id, etiquette):
    f = d.films[film_id]
    liens = [(p, poste) for p, poste, _ in _liens_film_vu(d, film_id, 2)]
    return _carte(_url_film(film_id), _image(f.get("affiche"), "w342", "affiche", f["titre"]),
                  etiquette, f["titre"], f.get("annee"), phrase_liens(d, liens, film=film_id))


def _a_decouvrir(d, p, postes):
    """Ses films sortis que je n'ai pas vus, à ces postes, les plus reliés à mes goûts d'abord."""
    films = {c["film_id"] for c in d.credits_personne[p] if c["poste"] in postes
             and c["film_id"] not in d.vus and c["film_id"] in d.scores}
    return sorted(films, key=lambda i: (-d.scores[i], -(d.films[i].get("votes") or 0)))


def a_suivre(d, postes, sauf=()):
    """Les personnes qui ont tenu l'un de ces postes dans au moins deux de mes films et ont
    d'autres films à découvrir : [(personne, films vus, à découvrir)], les plus suivies d'abord."""
    resultat = []
    for p in d.avec_page:
        if p in sauf:
            continue
        vus = [i for i in _films_cles_vus(d, p)
               if any(c["film_id"] == i and c["poste"] in postes for c in d.credits_personne[p])]
        manquants = _a_decouvrir(d, p, postes)
        if len(vus) >= 2 and manquants:
            resultat.append((p, vus, manquants))
    return sorted(resultat, key=lambda e: (-len(e[1]), -d.scores[e[2][0]]))


def _carte_a_suivre(d, p, vus, manquants, postes):
    """Une personne : petit portrait ovale, son nom, son métier et ce qu'il reste à voir d'elle."""
    pers = d.personnes[p]
    initiales = "".join(m[0] for m in pers["nom"].split()[:2])
    image = (_image(pers["photo"], "w185", "portrait-rond", pers["nom"]) if pers.get("photo")
             else f'<div class="portrait-rond vide">{escape(initiales)}</div>')
    metiers = sorted({poste_fr(METIER.get(c["poste"], c["poste"])) for c in d.credits_personne[p]
                      if c["film_id"] in vus and c["poste"] in postes})
    metier = ", ".join(metiers)
    total = (f"Vus {len(vus)} sur {len(vus) + len(manquants)}" if pers.get("filmographie")
             else f"{len(vus)} de tes films")
    url = _url_personne(p)
    return f"""<article class="carte personne">
  <a class=visuel href="{url}">{image}</a>
  <h2><a href="{url}">{escape(pers["nom"])}</a></h2>
  <p class=etiquette>{escape(metier[:1].upper() + metier[1:])}<br>{total}</p></article>"""


def _carte_recommande(d, i, etiquette="Recommandé"):
    f = d.films[i]
    liens = [(p, poste) for *_, poste, p in requetes._principaux(d.liens[i])]
    return _carte(_url_film(i), _image(f.get("affiche"), "w342", "affiche", f["titre"]),
                  etiquette, f["titre"], f.get("annee"), "Recommandé car " + phrase_liens(d, liens, film=i),
                  plex=f.get("dans_plex"))


def _carte_a_voir(d, l):
    return _carte_recommande(d, l["id"])


def _proposable(d, i):
    """Un film qu'on peut proposer : relié à mes goûts, sorti, assez connu pour ne pas
    être un court-métrage confidentiel (a-voir écarte déjà documentaires et téléfilms)."""
    return i in d.scores and (d.films[i].get("votes") or 0) >= requetes.VOTES_MIN


def premiers_films(d):
    """Le premier long-métrage (durée connue grâce au sync) des réalisateurs dont j'ai vu
    un film, s'il me manque :
    [(réalisateur, premier film, mes films de lui)], les plus suivis d'abord."""
    resultat = []
    for p, pers in d.personnes.items():
        if not pers.get("filmographie"):
            continue                    # sans filmographie, on ne sait pas quel est le premier
        realises = {c["film_id"] for c in d.credits_personne[p] if c["poste"] == "Director"}
        vus = _films_cles_vus(d, p, poste="Director")
        candidats = sorted((i for i in realises if (i in d.vus or _proposable(d, i))
                            and (d.films[i].get("duree") or 0) >= LONG_METRAGE),
                           key=lambda i: d.films[i].get("date_sortie") or "9")
        if vus and candidats and candidats[0] not in d.vus:
            resultat.append((p, candidats[0], vus))
    return sorted(resultat, key=lambda e: (-len(e[2]), -d.scores[e[1]]))


def _carte_premier_film(d, p, i, vus):
    f = d.films[i]
    phrase = (f"Le premier film de {_lien_personne(d, p)}, avant {_titre_et_autres(d, vus)}.")
    return _carte(_url_film(i), _image(f.get("affiche"), "w342", "affiche", f["titre"]),
                  "Premier film", f["titre"], f.get("annee"), phrase, plex=f.get("dans_plex"))


# Langue originale → cinéma d'un pays. Les filmographies de TMDB ne donnent que la langue.
CINEMAS = {
    "fr": "français", "ja": "japonais", "ko": "coréen", "it": "italien", "es": "hispanophone",
    "de": "allemand", "zh": "chinois", "cn": "hongkongais", "pt": "lusophone", "sv": "suédois",
    "da": "danois", "no": "norvégien", "fi": "finlandais", "ru": "russe", "pl": "polonais",
    "fa": "iranien", "hi": "indien", "th": "thaïlandais", "tr": "turc", "el": "grec",
    "ro": "roumain", "hu": "hongrois", "cs": "tchèque", "nl": "néerlandais", "ar": "arabe",
}
MIN_PAR_PAYS = 6


def cinema_du_jour(d, hasard):
    """(nom du cinéma, films à proposer) : chaque jour un pays tiré parmi ceux qui ont assez
    de films reliés à mes goûts ; (None, []) s'il n'y en a aucun."""
    par_langue = defaultdict(list)
    for i in d.scores:
        langue = d.films[i].get("langue")
        if langue in CINEMAS and _proposable(d, i):
            par_langue[langue].append(i)
    possibles = sorted(l for l, fs in par_langue.items() if len(fs) >= MIN_PAR_PAYS)
    if not possibles:
        return None, []
    langue = hasard.choice(possibles)
    films = sorted(par_langue[langue], key=lambda i: -d.scores[i])
    return CINEMAS[langue], films


def a_l_affiche(d):
    """Films en salle reliés à mes films : [(film, liens)], les plus reliés d'abord. Un film
    nouveau n'a pas d'historique : un seul de mes films en commun suffit à créer un lien."""
    resultat = []
    for i, f in d.films.items():
        if not f.get("a_l_affiche") or i in d.vus:
            continue
        postes = defaultdict(list)
        for c in d.credits_film[i]:
            if c["cle"] and c["personne_id"] in d.oeuvres_vues:
                postes[c["personne_id"]].append(c["poste"])
        anime = requetes.est_anime(f.get("genres"))
        liens = [(requetes.compter(d.oeuvres_vues[p], poste, anime), poste, p)
                 for p, poste in ((p, requetes.poids_poste(ps)) for p, ps in postes.items())]
        if requetes.score(liens) > 0:
            resultat.append((i, liens))
    return sorted(resultat, key=lambda e: -requetes.score(e[1]))


def _carte_en_salle(d, i, liens):
    f = d.films[i]
    principaux = [(p, poste) for *_, poste, p in requetes._principaux(liens)]
    sortie = f" · sorti le {_date_fr(f['date_sortie'])}" if f.get("date_sortie") else ""
    return _carte(_url_film(i), _image(f.get("affiche"), "w342", "affiche", f["titre"]),
                  f"En salle{sortie}", f["titre"], f.get("annee"),
                  "Recommandé car " + phrase_liens(d, principaux, film=i))


PAR_RUBRIQUE = 12
# Les rubriques de personnes, qui ont leur propre forme de carte.
PERSONNALITES = {"Réalisateurs à suivre", "Artisans à suivre"}
REALISATION = {"Director"}
ARTISANS = {"Director of Photography", "Editor", "Production Design", "Costume Design",
            "Original Music Composer", "Screenplay", "Writer", "Story"}


def _du_jour(hasard, elements, nombre=PAR_RUBRIQUE, parmi=30):
    """Un tirage parmi les meilleurs, dans leur ordre : la rangée change chaque jour
    sans perdre son classement."""
    tete = elements[:parmi]
    garde = set(hasard.sample(range(len(tete)), min(nombre, len(tete))))
    return [e for i, e in enumerate(tete) if i in garde]


def fil(d, jour):
    """L'accueil, en rubriques : [(titre, sous-titre, cartes, forme)], les mêmes toute la
    journée ; forme vaut "films" ou "personnes". Une rubrique vide n'est pas affichée."""
    hasard = random.Random(jour)
    rubriques = []

    rubriques.append(("À l'affiche", "En salle en France, et relié à tes films.",
                      [_carte_en_salle(d, i, liens) for i, liens in a_l_affiche(d)[:PAR_RUBRIQUE]]))

    plex = [l for l in d.a_voir if l["dans_plex"]]
    ailleurs = [l for l in d.a_voir if not l["dans_plex"]]
    rubriques.append(("Films qui pourraient te plaire",
                      "Reliés à tes films par ceux qui les ont faits.",
                      [_carte_a_voir(d, l) for l in _du_jour(hasard, ailleurs)]))
    rubriques.append(("Déjà sur ton Plex", "À voir ce soir, sans rien télécharger.",
                      [_carte_a_voir(d, l) for l in plex[:PAR_RUBRIQUE]]))

    # Seulement les cultes reliés à mes films, les mieux reliés d'abord.
    cultes = sorted((l["tmdb_id"] for l in d.cultes if l["tmdb_id"] in d.scores), key=lambda i: -d.scores[i])
    rubriques.append(("Films cultes", "Boudés en salle, aimés des critiques et du public, et reliés à tes films.",
                      [_carte_recommande(d, i, "Film culte") for i in _du_jour(hasard, cultes)]))

    realisateurs = a_suivre(d, REALISATION)
    rubriques.append(("Réalisateurs à suivre", "Tu as vu au moins deux de leurs films ; il en reste.",
                      [_carte_a_suivre(d, p, v, m, REALISATION) for p, v, m in _du_jour(hasard, realisateurs)]))
    artisans = a_suivre(d, ARTISANS, sauf={p for p, *_ in realisateurs})
    rubriques.append(("Artisans à suivre", "Image, montage, décors, costumes, musique, scénario.",
                      [_carte_a_suivre(d, p, v, m, ARTISANS) for p, v, m in _du_jour(hasard, artisans)]))

    rubriques.append(("Premiers films", "Là où ont commencé les réalisateurs que tu connais.",
                      [_carte_premier_film(d, p, i, v) for p, i, v in _du_jour(hasard, premiers_films(d))]))

    cinema, films = cinema_du_jour(d, hasard)
    if cinema:
        rubriques.append((f"Cinéma {cinema}", "Chaque jour un autre pays, d'après la langue originale.",
                          [_carte_recommande(d, i) for i in _du_jour(hasard, films)]))

    dates = {i: max(ds) for i, ds in d.visionnages.items() if any(ds)}
    recents = sorted(dates, key=lambda i: dates[i], reverse=True)[:PAR_RUBRIQUE]
    rubriques.append(("Tes derniers films", "Et ce qui les relie au reste.",
                      [_carte_film_vu(d, i, f"Vu le {_date_fr(dates[i])}") for i in recents]))
    return [(*r, "personnes" if r[0] in PERSONNALITES else "films") for r in rubriques if r[2]]


MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
        "septembre", "octobre", "novembre", "décembre"]


def _date_fr(iso):
    a, m, j = iso[:10].split("-")
    return f"{int(j)} {MOIS[int(m) - 1]} {a}"


# --- Pages ---------------------------------------------------------------------------

def page_accueil(d, jour):
    sections = "\n".join(
        f"<section class=rubrique><h2>{escape(titre)}</h2><p class=sous-titre>{escape(sous_titre)}</p>"
        f"<div class=\"rangee {forme}\">{''.join(cartes)}</div></section>"
        for titre, sous_titre, cartes, forme in fil(d, jour))
    return page("Accueil", sections, accueil=True)


def page_a_voir(d):
    lignes = []
    for l in d.a_voir:
        f = d.films[l["id"]]
        raisons = " · ".join(f"{_lien_personne(d, p, nom)} <span class=poste>{poste_fr(poste)}, {n} vus</span>"
                             for p, nom, poste, n in l["liens"])
        plex = " <span class=plex>dans Plex</span>" if l["dans_plex"] else ""
        lignes.append(f"""<li class=ligne>{_image(f.get('affiche'), 'w92', 'vignette', f['titre'])}
  <div><span class=score>{l['score']}</span> {_lien_film(d, l['id'])}{plex}<br>{raisons}</div></li>""")
    return page("À voir", f"<h1>À voir</h1>\n<ol class=liste>{''.join(lignes)}</ol>")


def _bloc_momo(articles):
    if not articles:
        return ""
    return ("<section><h2>Dans Momo</h2><ul class=liste>" + "".join(
        f'<li><a href="feuillet://read/{quote(str(a["id"]), safe="")}">{escape(a["titre"] or "Article")}</a>'
        f'{" <span class=poste>" + escape(a["site"]) + "</span>" if a.get("site") else ""}</li>'
        for a in articles) + "</ul></section>")


def page_film(d, i):
    f = d.films[i]
    original = (f"<p class=original>{escape(f['titre_original'])}</p>"
                if f.get("titre_original") and f["titre_original"] != f["titre"] else "")
    infos = " · ".join(str(x) for x in (
        f.get("annee"), f"{f['duree']} min" if f.get("duree") else None, f.get("pays")) if x)
    vu = ""
    if i in d.vus:
        dates = [_date_fr(x) for x in d.visionnages[i] if x]
        vu = f"<p class=vu-le>✓ Vu{' le ' + ', '.join(dates) if dates else ', date inconnue'}</p>"
    else:
        vu = (f'<div class=marquer data-film="{i}" data-titre="{escape(f["titre"])}">'
              '<button data-date=aujourdhui>Vu aujourd\'hui</button> <button>Vu, date inconnue</button>'
              '<span class=erreur hidden>Pas enregistré : le serveur ne répond pas.</span></div>')
    plex = "<p class=plex>Dans ton Plex</p>" if f.get("dans_plex") else ""
    saga = ""
    if d.sagas.get(i):
        volets = sorted(d.sagas[i] | {i}, key=lambda x: d.films.get(x, {}).get("date_sortie") or "")
        saga = (f"<p class=saga>{escape(f.get('saga') or 'Saga')} : "
                + " · ".join(_lien_film(d, v) if v != i else f"<b>{escape(d.titre(v))}</b>" for v in volets)
                + "</p>")
    raisons = ""
    if i not in d.vus and d.liens.get(i):
        raisons = ("<p class=raisons>Relié à tes films par "
                   + " · ".join(f"{_lien_personne(d, p)} <span class=poste>{poste_fr(poste)}, {n} vus</span>"
                                for _, n, poste, p in requetes._principaux(d.liens[i])) + "</p>")

    credits = d.credits_film[i]
    cles = [c for c in credits if c["cle"]]
    blocs = []
    for poste in ORDRE_CLES:
        gens = [c for c in cles if c["poste"] == poste]
        if poste == "Actor":
            gens.sort(key=lambda c: c["ordre"] if c["ordre"] is not None else 99)
        if gens:
            noms = "".join(
                f"<li>{_lien_personne(d, c['personne_id'])}"
                f"{' <span class=role>' + escape(c['role']) + '</span>' if c['role'] else ''}"
                f"{_compteur(d, c['personne_id'])}</li>" for c in gens)
            blocs.append(f"<div class=poste-bloc><h3>{poste_fr(poste)}</h3><ul>{noms}</ul></div>")
    reste = defaultdict(list)
    for c in credits:
        if not c["cle"]:
            reste[c["departement"]].append(c)
    replies = []
    for dep, gens in sorted(reste.items(), key=lambda e: -len(e[1])):
        noms = "".join(
            f"<li>{_lien_personne(d, c['personne_id'])} <span class=poste>"
            f"{escape(c['role'] or poste_fr(c['poste']))}</span>{_compteur(d, c['personne_id'])}</li>"
            for c in sorted(gens, key=lambda c: (-d.nb_vus.get(c["personne_id"], 0), c["ordre"] or 0)))
        replies.append(f"<details><summary>{DEPARTEMENTS_FR.get(dep, dep)} ({len(gens)})</summary>"
                       f"<ul class=colonnes>{noms}</ul></details>")
    momo = _bloc_momo(d.momo_films.get(i))
    bande = ""
    if f.get("bande_annonce"):
        cle = escape(f["bande_annonce"])
        # La vidéo ne se charge qu'au clic : YouTube pèse lourd sur chaque page sinon.
        bande = (f'<section><h2>Bande-annonce</h2><button class=bande-annonce data-video="{cle}" '
                 f'style="background-image:url(https://i.ytimg.com/vi/{cle}/hqdefault.jpg)">'
                 '<span>Lire</span></button></section>')
    partiel = ("" if f.get("complet") else
               "<p class=discret>Générique partiel : seules figurent les personnes reliées à tes films.</p>")
    corps = f"""<section class=entete>
  {_image(f.get('affiche'), 'w342', 'grande-affiche', f['titre'])}
  <div><h1>{escape(f['titre'])}</h1>{original}<p class=infos>{escape(infos)}</p>
  {vu}{plex}{saga}{raisons}
  <p class=synopsis>{escape(f.get('synopsis') or '')}</p></div>
</section>
{bande}
{momo}
<section><h2>Générique</h2>{partiel}<div class=postes-cles>{''.join(blocs)}</div>{''.join(replies)}</section>"""
    return page(f["titre"], corps)


# Quand une personne cumule les postes sur un film, il est rangé sous le plus marquant.
ORDRE_DEPARTEMENTS = ["Directing", "Writing", "Camera", "Editing", "Sound", "Art", "Costume & Make-Up",
                      "Visual Effects", "Lighting", "Acting", "Production", "Crew", "Self"]
# Rôles qui ne sont pas des rôles : « Self », « Himself – Interviewee », « (archive footage) »…
PROPRE_ROLE = re.compile(r"^\s*(self|himself|herself|themselves|lui-même|elle-même|soi-même)\b|^\s*\(archive footage\)\s*$",
                         re.IGNORECASE)


def dans_son_propre_role(role, nom):
    role = (role or "").strip()
    return bool(PROPRE_ROLE.search(role)) or bool(nom) and role.casefold().startswith(nom.casefold())


def _par_travail(films, departements, metier=None):
    """[(département, films)] : chaque film sous le département principal de la personne ;
    son métier d'abord, puis les groupes les plus fournis."""
    rang = lambda dep: ORDRE_DEPARTEMENTS.index(dep) if dep in ORDRE_DEPARTEMENTS else len(ORDRE_DEPARTEMENTS)
    groupes = defaultdict(list)
    for i in films:
        groupes[min(departements[i], key=rang)].append(i)
    return sorted(groupes.items(), key=lambda e: (e[0] != metier, -len(e[1]), rang(e[0])))


def page_personne(d, p):
    pers = d.personnes.get(p) or {"nom": f"Personne {p}"}
    par_film, departements = defaultdict(set), defaultdict(set)
    for c in d.credits_personne[p]:
        par_film[c["film_id"]].add(poste_fr(c["poste"]))
        propre = c["poste"] == "Actor" and dans_son_propre_role(c["role"], pers.get("nom"))
        departements[c["film_id"]].add("Self" if propre else c["departement"])
    vus = sorted((i for i in par_film if i in d.vus),
                 key=lambda i: d.films[i].get("date_sortie") or "", reverse=True)
    manquants = sorted(
        (i for i in par_film if i not in d.vus and (d.films[i].get("date_sortie") or "9") <= d.aujourdhui),
        key=lambda i: (-d.scores.get(i, 0), -(d.films[i].get("votes") or 0)))

    def ligne(i):
        f = d.films[i]
        return (f"<li class=ligne>{_image(f.get('affiche'), 'w92', 'vignette', f['titre'])}<div>"
                f"{_lien_film(d, i)}<br><span class=poste>{escape(', '.join(sorted(par_film[i])))}</span>"
                f"{' <span class=plex>dans Plex</span>' if f.get('dans_plex') else ''}</div></li>")

    def liste(titre, films):
        if not films:
            return ""
        groupes = _par_travail(films, departements, pers.get("metier"))
        if len(groupes) == 1:
            return f"<section><h2>{titre}</h2><ul class=liste>{''.join(ligne(i) for i in films)}</ul></section>"
        return f"<section><h2>{titre}</h2>" + "".join(
            f"<h3 class=travail>{escape(DEPARTEMENTS_FR.get(dep, dep))} <span class=compteur>{len(fs)}</span></h3>"
            f"<ul class=liste>{''.join(ligne(i) for i in fs)}</ul>" for dep, fs in groupes) + "</section>"

    total = (f"Vus {len(vus)} sur {len(vus) + len(manquants)}" if pers.get("filmographie")
             else f"{len(vus)} de tes films (filmographie non chargée)")
    naissance = " · ".join(x for x in (pers.get("naissance"), pers.get("lieu")) if x)
    source = (f'<p class=discret>Source : <a href="{escape(pers["bio_source"])}">Wikipédia</a></p>'
              if pers.get("bio_source") else "")
    bio = (f"<details class=bio><summary>Biographie</summary><p>{escape(pers['biographie'])}</p>{source}</details>"
           if pers.get("biographie") else "")

    # Collaborateurs réguliers : qui partage au moins deux de mes films, à des postes clés.
    communs = defaultdict(set)
    mes_cles = {c["film_id"] for c in d.credits_personne[p] if c["cle"] and c["film_id"] in d.vus}
    for i in mes_cles:
        for c in d.credits_film[i]:
            if c["cle"] and c["personne_id"] != p and not (c["poste"] == "Actor" and pers.get("metier") == "Acting"):
                communs[c["personne_id"]].add(i)
    collabs = sorted(((q, fs) for q, fs in communs.items() if len(fs) >= 2), key=lambda e: -len(e[1]))[:12]
    collab = ""
    if collabs:
        collab = "<section><h2>Collaborateurs réguliers</h2><ul>" + "".join(
            f"<li>{_lien_personne(d, q)} <span class=compteur>{len(fs)} films ensemble</span></li>"
            for q, fs in collabs) + "</ul></section>"

    corps = f"""<section class=entete>
  {_image(pers.get('photo'), 'w185', 'grand-portrait', pers['nom'])}
  <div><h1>{escape(pers['nom'])}</h1>
  <p class=infos>{escape(DEPARTEMENTS_FR.get(pers.get('metier'), pers.get('metier') or ''))}</p>
  <p class=infos>{escape(naissance)}</p><p class=total>{total}</p>{bio}</div>
</section>
{_bloc_momo(d.momo_personnes.get(p))}
{liste("Tes films", vus)}
{liste("À découvrir", manquants)}
{collab}"""
    return page(pers["nom"], corps)


def _sans_accents(texte):
    texte = unicodedata.normalize("NFD", (texte or "").casefold())
    return "".join(c for c in texte if unicodedata.category(c) != "Mn")


def index_recherche(d):
    """[libellé, adresse, détail, clé de recherche] : les films vus d'abord, puis les autres
    films et les personnes qui ont une page."""
    entrees = []
    for i, f in d.films.items():
        cle = _sans_accents(f"{f['titre']} {f.get('titre_original') or ''}")
        entrees.append((0 if i in d.vus else 1, -(f.get("votes") or 0),
                        [f["titre"], _url_film(i), f"{f.get('annee') or ''}{' · vu' if i in d.vus else ''}", cle]))
    for p in d.avec_page:
        pers = d.personnes.get(p) or {}
        n = d.nb_vus.get(p, 0)
        entrees.append((0 if n else 1, -n, [pers.get("nom") or "", _url_personne(p),
                        f"{DEPARTEMENTS_FR.get(pers.get('metier'), pers.get('metier') or '')}"
                        f"{f' · {n} de tes films' if n else ''}", _sans_accents(pers.get("nom"))]))
    return [e for *_, e in sorted(entrees, key=lambda e: e[:2])]


# --- Génération ----------------------------------------------------------------------

def generer(con, dossier, jour=None, momo=None):
    """Écrit le site complet dans `dossier`, remplacé en entier. Renvoie le nombre de pages.
    `momo` : ({film: articles de Momo}, {personne: articles de Momo})."""
    jour = jour or date.today().isoformat()
    d = Donnees(con, jour, momo)
    dossier = Path(dossier)
    provisoire = dossier.with_name(dossier.name + ".nouveau")
    shutil.rmtree(provisoire, ignore_errors=True)
    (provisoire / "film").mkdir(parents=True)
    (provisoire / "personne").mkdir()
    statique = Path(__file__).with_name("statique")
    for fichier in statique.iterdir():
        shutil.copy(fichier, provisoire / fichier.name)
    (provisoire / "index.html").write_text(page_accueil(d, jour), encoding="utf-8")
    (provisoire / "a-voir.html").write_text(page_a_voir(d), encoding="utf-8")
    for i in d.films:
        (provisoire / "film" / f"{i}.html").write_text(page_film(d, i), encoding="utf-8")
    for p in d.avec_page:
        (provisoire / "personne" / f"{p}.html").write_text(page_personne(d, p), encoding="utf-8")
    (provisoire / "recherche.json").write_text(
        json.dumps(index_recherche(d), ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    shutil.rmtree(dossier, ignore_errors=True)
    provisoire.rename(dossier)
    return 2 + len(d.films) + len(d.avec_page)
