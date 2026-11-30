"""Site statique, brouillon de l'interface : le fil du jour, une page par film et par
personne, à voir, et un index pour la recherche. Régénéré à chaque sync."""

import functools
import hashlib
import json
import math
import random
import re
import shutil
import unicodedata
from collections import Counter, defaultdict
from datetime import date, datetime
from html import escape
from pathlib import Path
from urllib.parse import quote, quote_plus

from . import cahiers, critiques as critiques_chronicart, interets, requetes, telerama, wikidata
from .requetes import LONG_METRAGE, POIDS_POSTES, poste_fr

IMAGES = "https://image.tmdb.org/t/p/"
STATIQUE = Path(__file__).with_name("statique")


@functools.cache
def _version(nom):
    """Empreinte du fichier, ajoutée à son adresse : une nouvelle version n'est jamais
    servie depuis le cache du navigateur."""
    return hashlib.sha1((STATIQUE / nom).read_bytes()).hexdigest()[:10]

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

    def __init__(self, con, aujourdhui, momo=None, notes=None, pas_vus=None, refuses=None, lus=None, interesses=None,
                 critiques=None):
        self.aujourdhui = aujourdhui
        self.critiques = critiques or {}  # {film: critiques Chronic'art archivées} (voir critiques.py)
        self.lus = lus or {}  # {film: articles de Momo qui le recommandent}
        # « Pas pour moi » : jamais recommandés, et leurs traits comptent dans le profil comme
        # un film mal noté (NOTE_REFUS).
        self.refuses = refuses or set()
        self.pas_vus = pas_vus or set()  # écartés de la page Compléter (pas_vus.tsv)
        # « M'intéresse » : comptent dans le profil comme un film bien noté (NOTE_INTERET), et
        # poussent le film et les films de ses personnes clés (bonus_interet).
        self.interesses = list(interesses or [])  # dans l'ordre du fichier : les derniers marqués à la fin
        self.notes = notes or {}  # {film: note sur 5}, lue dans notes.tsv (jamais dans la base)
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
        # Ce que l'algorithme croit de mes notes : un film revu sans note compte comme un bon
        # film (NOTE_REVU) ; les notes données ne changent pas. Les pages montrent self.notes.
        self.notes_algo = {**{i: interets.NOTE_REVU for i, dates in self.visionnages.items() if len(dates) >= 2},
                           **self.notes}
        # Combien de mes films chaque personne a faits, tous postes confondus.
        self.nb_vus = {p: len({c["film_id"] for c in cs if c["film_id"] in self.vus})
                       for p, cs in self.credits_personne.items()}
        self.sagas = defaultdict(set)
        for l in con.execute("SELECT film_a, film_b FROM lien_film WHERE type = 'saga'"):
            self.sagas[l["film_a"]].add(l["film_b"])
            self.sagas[l["film_b"]].add(l["film_a"])
        films, self.liens, self.noms = requetes.liens_a_voir(con, votes_min=0, aujourdhui=aujourdhui, notes=self.notes_algo)
        # Centres d'intérêt : affinités tirées de mes notes, et ce que Momo signale.
        self.profil = interets.profil(self.films, {**{i: interets.NOTE_REFUS for i in self.refuses},
                                                   **{i: interets.NOTE_INTERET for i in self.interesses}, **self.notes_algo})
        # Le public et la critique pèsent dans q selon que mes notes les suivent.
        self.poids_qualite = interets.poids_qualite(self.films, self.notes)
        self.personnes_interet = {c["personne_id"] for i in self.interesses for c in self.credits_film[i] if c["cle"]}
        self.interets = {}
        for i in films:
            points, trait = interets.affinite(self.films[i], self.profil)
            personnes = [p for *_, p in requetes._principaux(self.liens[i])]
            momo_pts = interets.bonus_momo(i, personnes, self.momo_films, self.momo_personnes)
            prix = _poids_prix(self.films[i])
            q = interets.qualite(self.films[i], prix, self.poids_qualite)
            self.interets[i] = (points + momo_pts + prix + interets.bonus_qualite(q) + self.bonus_interet(i)
                                + self.bonus_realisatrice(i) + self.bonus_studio(i),
                                trait, momo_pts > 0)
        # Reliés : au moins une personne qui mène au film ; les autres n'ont qu'un malus (L < 0).
        self.scores = {i: requetes.score(self.liens[i]) + self.interets[i][0] for i in films
                       if i not in self.refuses and requetes._principaux(self.liens[i])}
        self.malus = {i: requetes.score(self.liens[i]) for i in films if i not in self.scores}
        # Mes œuvres de chaque personne à un poste clé (une saga compte pour une).
        self.oeuvres_vues = requetes.oeuvres_vues(con, self.notes_algo)
        self.a_voir = requetes.a_voir(con, limite=50, aujourdhui=aujourdhui, notes=self.notes_algo,
                                      bonus={i: v[0] for i, v in self.interets.items()})
        self.a_voir = [l for l in self.a_voir if l["id"] not in self.refuses]
        self.familles = familles(self)
        self.cultes = requetes.films_cultes(con)
        # Une page pour qui compte : une filmographie, plusieurs films, ou un poste clé sur un film
        # vu, en salle, sur iTunes ou lu dans Momo. Pas pour l'équipe d'un seul film venu d'une
        # recherche (cinémas d'ailleurs, classiques) : des milliers de pages pour rien.
        suivis = self.vus | set(self.lus) | {i for i, f in self.films.items() if f.get("a_l_affiche") or f.get("itunes")}
        self.avec_page = {
            p for p, cs in self.credits_personne.items()
            if self.personnes.get(p, {}).get("filmographie") or len({c["film_id"] for c in cs}) >= 2
            or any(c["cle"] and c["film_id"] in suivis for c in cs)
        }

    def bonus_interet(self, i):
        return interets.bonus_interet(i, [c["personne_id"] for c in self.credits_film[i] if c["cle"]],
                                      self.interesses, self.personnes_interet)

    def par_une_femme(self, i):
        """Réalisé ou coréalisé par une femme (genre renseigné sur TMDB)."""
        return any(c["poste"] == "Director" and (self.personnes.get(c["personne_id"]) or {}).get("genre") == 1
                   for c in self.credits_film[i])

    def bonus_realisatrice(self, i):
        return interets.BONUS_REALISATRICE if self.par_une_femme(i) else 0.0

    def bonus_studio(self, i):
        return interets.bonus_studio(self.films[i])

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
    vu = " <span class=vu>· vu</span>" if i in d.vus else ""
    return f'<a href="{_url_film(i)}">{escape(d.titre(i))}</a>{annee}{vu}'


def _compteur(d, p):
    n = d.nb_vus.get(p, 0)
    return f' <span class=compteur>{n} de mes films</span>' if n >= 2 else ""


NAVIGATION = [("/", "Sur Plex"), ("/a-decouvrir.html", "À découvrir"), ("/a-propos.html", "À propos")]


def page(titre, corps, accueil=False):
    nav = " ".join(f'<a href="{url}"{" aria-current=page" if nom == titre else ""}>{nom}</a>' for url, nom in NAVIGATION)
    return f"""<!doctype html>
<html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(titre)} · Kino</title>
<link rel="stylesheet" href="/kino.css?v={_version('kino.css')}">
</head><body data-titre="{escape(titre)}"{' data-accueil' if accueil else ''}>
<header>
  <a class="marque" href="/">Kino</a>
  <nav>{nav}</nav>
  <div class="recherche"><input type="search" placeholder="Film, personne…" aria-label="Rechercher">
  <ul class="resultats"></ul></div>
  <a class=profil href="/profil.html" title="Mon profil" aria-label="Mon profil"><svg viewBox="0 0 24 24" aria-hidden=true>
  <circle cx="12" cy="8.5" r="4"/><path d="M4.5 20.5c1.2-4 4-6 7.5-6s6.3 2 7.5 6"/></svg></a>
</header>
<nav class="ariane" aria-label="Parcours"></nav>
<main>
{corps}
</main>
<footer>Données de films et de personnes : TMDB. Ce projet n'est ni approuvé ni certifié par TMDB.</footer>
<script src="/kino.js?v={_version('kino.js')}"></script>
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
    les mieux notés d'abord, puis les derniers vus."""
    films = {c["film_id"] for c in d.credits_personne[p] if c["cle"] and c["film_id"] in d.vus
             and (poste is None or METIER.get(c["poste"], c["poste"]) == METIER.get(poste, poste))} - {sauf}
    return sorted(films, key=lambda i: (d.notes.get(i, 0), max(d.visionnages[i]), d.films[i].get("date_sortie") or ""),
                  reverse=True)


def _titre_et_autres(d, films, de="de mes films"):
    """« Belle et 4 autres de mes films »."""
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
    """« , comme Belle et 4 autres de mes films » quand la personne tenait déjà ce poste
    dans mes films ; sinon ce qu'on connaît d'elle, sans laisser croire au même poste."""
    memes = _relies(d, p, _films_cles_vus(d, p, film, poste), poste, film)
    if memes:
        return ", comme " + _titre_et_autres(d, memes)
    autres = _relies(d, p, _films_cles_vus(d, p, film), poste, film)
    if not autres:
        return ""
    postes = sorted({poste_fr(c["poste"]) for c in d.credits_personne[p] if c["film_id"] in autres and c["cle"]})
    return f" ; j’ai déjà vu {_titre_et_autres(d, autres, 'de ses films')} ({', '.join(postes)})"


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


def _carte(url, image, infos, titre, annee, phrase, plex=False, film=None, d=None, garder_infos=False):
    """infos : ce qui distingue le film (date, durée, note), sous le titre ; film : l'identifiant
    d'un film recommandé, pour le bouton « Pas pour moi ». Avec `d`, la carte d'un film recommandé
    reprend le début de sa fiche (entete_film) au lieu d'infos et de phrase ; la ligne d'infos ne
    garde que l'étiquette « Pépite » ou « Hors de mes habitudes » (voir _marquer), ou `infos` si
    `garder_infos` (la date de sortie d'un film en salle ou à venir)."""
    if film and d:
        return f"""<article class="carte">
  <a class=visuel href="{url}">{image}</a><button class=pas-pour-moi data-film="{film}" title="Pas pour moi : ne plus le proposer" aria-label="Pas pour moi">{CROIX}</button>
  <h2><a href="{url}">{escape(titre)}</a></h2>
  <p class=infos>{infos if garder_infos else ""}</p>
  <div class=fiche-courte>{entete_film(d, film, plex=False)}</div></article>"""
    # plex : ignoré, chaque page d'accueil ne montre que des films de Plex ou que des films hors de Plex.
    refus = (f'<button class=pas-pour-moi data-film="{film}" title="Pas pour moi : ne plus le proposer" aria-label="Pas pour moi">{CROIX}</button>'
             if film else "")
    return f"""<article class="carte">
  <a class=visuel href="{url}">{image}</a>{refus}
  <h2><a href="{url}">{escape(titre)}</a> <span class=annee>{annee or ''}</span></h2>
  <p class=infos>{infos}</p>
  <p class=phrase>{phrase}</p></article>"""


def _carte_film_vu(d, film_id, infos):
    f = d.films[film_id]
    liens = [(p, poste) for p, poste, _ in _liens_film_vu(d, film_id, 2)]
    return _carte(_url_film(film_id), _image(f.get("affiche"), "w342", "affiche", f["titre"]),
                  infos, f["titre"], f.get("annee"), phrase_liens(d, liens, film=film_id))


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
             else f"{len(vus)} de mes films")
    url = _url_personne(p)
    return f"""<article class="carte personne">
  <a class=visuel href="{url}">{image}</a>
  <h2><a href="{url}">{escape(pers["nom"])}</a></h2>
  <p class=infos>{escape(metier[:1].upper() + metier[1:])}<br>{total}</p></article>"""


GENERIQUE_COURT = [("Réalisé par", ("Director",), 2), ("Photographie par", ("Director of Photography",), 2),
                   ("Musique par", ("Original Music Composer",), 2), ("Avec", ("Actor",), 3)]


def generique_court(d, i, liens=None):
    """« Réalisé par… · Photographie par… · Musique par… · Avec… » : une ligne par poste ; en gras,
    avec le nombre de mes films qu'elles ont faits, les (au plus trois) personnes qui relient le film
    à mes goûts, d'après `liens` ou ceux du film ; à défaut, celles qui ont fait le plus de mes films."""
    credits = sorted(d.credits_film[i], key=lambda c: c["ordre"] if c["ordre"] is not None else 99)
    liens = liens or d.liens.get(i)
    if liens:
        gras = {p: n for _, n, _, p in requetes._principaux(liens)}
    else:
        connus = {c["personne_id"] for c in credits if c["personne_id"] in d.oeuvres_vues}
        gras = {p: len(d.oeuvres_vues[p]) for p in sorted(connus, key=lambda p: -len(d.oeuvres_vues[p]))[:requetes.LIENS_MAX]}
    lignes = []
    for libelle, postes, nombre in GENERIQUE_COURT:
        gens = list(dict.fromkeys(c["personne_id"] for c in credits if c["poste"] in postes
                                  and (c["poste"] != "Actor" or c["cle"])))[:nombre]
        if gens:
            noms = ", ".join(f"<b>{_lien_personne(d, p)}</b> <span class=nb title=\"{gras[p]} de mes films\">{gras[p]}</span>" if p in gras else _lien_personne(d, p)
                             for p in gens)
            lignes.append(f"<span class=credit>{libelle} {noms}</span>")
    return "".join(lignes)


def _carte_recommande(d, i):
    f = d.films[i]
    liens = [(p, poste) for *_, poste, p in requetes._principaux(d.liens[i])]
    return _carte(_url_film(i), _image(f.get("affiche"), "w342", "affiche", f["titre"]),
                  "", f["titre"], f.get("annee"), generique_court(d, i),
                  plex=f.get("dans_plex"), film=i, d=d)


def _proposable(d, i):
    """Un film qu'on peut proposer : relié à mes goûts, sorti, assez connu pour ne pas
    être un court-métrage confidentiel (a-voir écarte déjà documentaires et téléfilms)."""
    return i in d.scores and (d.films[i].get("votes") or 0) >= requetes.VOTES_MIN


def premiers_films(d):
    """Le premier long-métrage (durée connue grâce au sync) des réalisateurs dont j’ai vu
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
                  "", f["titre"], f.get("annee"), phrase, plex=f.get("dans_plex"), film=i, d=d)


# Langue originale → cinéma d'un pays. Les filmographies de TMDB ne donnent que la langue.
CINEMAS = {
    "fr": "français", "ja": "japonais", "ko": "coréen", "it": "italien", "es": "hispanophone",
    "de": "allemand", "zh": "chinois", "cn": "hongkongais", "pt": "lusophone", "sv": "suédois",
    "da": "danois", "no": "norvégien", "fi": "finlandais", "ru": "russe", "pl": "polonais",
    "fa": "iranien", "hi": "indien", "th": "thaïlandais", "tr": "turc", "el": "grec",
    "ro": "roumain", "hu": "hongrois", "cs": "tchèque", "nl": "néerlandais", "ar": "arabe",
}
MIN_PAR_PAYS = 6


def cinema_du_jour(d, hasard, garde=lambda i: True):
    """(nom du cinéma, films à proposer) : chaque jour un pays tiré parmi ceux qui ont assez
    de films reliés à mes goûts ; (None, []) s'il n'y en a aucun."""
    par_langue = defaultdict(list)
    for i in d.scores:
        langue = d.films[i].get("langue")
        if langue in CINEMAS and _proposable(d, i) and garde(i):
            par_langue[langue].append(i)
    possibles = sorted(l for l, fs in par_langue.items() if len(fs) >= MIN_PAR_PAYS)
    if not possibles:
        return None, []
    langue = hasard.choice(possibles)
    films = sorted(par_langue[langue], key=lambda i: -d.scores[i])
    return CINEMAS[langue], films


def a_l_affiche(d, champ="a_l_affiche"):
    """Films en salle (ou tout juste sortis sur iTunes, champ="itunes" ; ou à venir, champ est
    alors une fonction qui choisit les films) reliés à mes films : [(film, liens)], les plus
    reliés d'abord. Un film nouveau n'a pas d'historique : un seul de mes films en commun
    suffit à créer un lien."""
    garder = champ if callable(champ) else (lambda f: f.get(champ))
    resultat = []
    for i, f in d.films.items():
        if not garder(f) or i in d.vus or i in d.refuses:
            continue
        postes = defaultdict(list)
        for c in d.credits_film[i]:
            if c["cle"] and c["personne_id"] in d.oeuvres_vues:
                postes[c["personne_id"]].append(c["poste"])
        anime = requetes.est_anime(f.get("genres"))
        liens = [(requetes.compter(d.oeuvres_vues[p], poste, anime), poste, p,
                  requetes.compter_pondere(d.oeuvres_vues[p], poste, anime))
                 for p, poste in ((p, requetes.poids_poste(ps)) for p, ps in postes.items())]
        if requetes.score(liens) > 0:
            resultat.append((i, liens))
    return sorted(resultat, key=lambda e: -requetes.score(e[1]))


# Code AlloCiné de Paris : la page des séances liste les cinémas de Paris et des environs.
ALLOCINE_PARIS = "115755"


def _url_seances(f):
    """Les séances près de Paris sur AlloCiné ; à défaut d'identifiant, sa recherche sur le titre."""
    return (f"https://www.allocine.fr/seance/film-{quote(f['allocine'])}/pres-de-{ALLOCINE_PARIS}/" if f.get("allocine")
            else f"https://www.allocine.fr/rechercher/?q={quote_plus(f['titre'])}")


def _seances(f):
    return f'<a class=seances href="{escape(_url_seances(f))}" target=_blank rel=noopener>Séances</a>'


def _carte_itunes(d, i, liens):
    f = d.films[i]
    principaux = [(p, poste) for *_, poste, p in requetes._principaux(liens)]
    lien = f'<a class=seances href="{escape(f["itunes"])}" target=_blank rel=noopener>iTunes</a>'
    return _carte(_url_film(i), _image(f.get("affiche"), "w342", "affiche", f["titre"]),
                  "", f["titre"], f.get("annee"),
                  generique_court(d, i, liens) + f"<span class=suite>{lien}</span>", plex=f.get("dans_plex"), film=i, d=d)


RESSORTIE = 730  # jours : en salle mais sorti il y a plus longtemps, c'est une ressortie


SORTIE_FR_ECART = 730   # jours : au-delà, la date française est celle d'une reprise, pas de la sortie


def _sortie(f):
    """La date de sortie en France si TMDB la donne, sinon la première sortie mondiale. Une date
    française trop tardive (SORTIE_FR_ECART) est celle d'une reprise : on garde la première."""
    fr, monde = f.get("sortie_fr"), f.get("date_sortie")
    if fr and (not monde or (date.fromisoformat(fr[:10]) - date.fromisoformat(monde[:10])).days <= SORTIE_FR_ECART):
        return fr
    return monde


def nouveaute_en_salle(d, f):
    """En salle, ni ressortie ni avant-première : sorti depuis moins de RESSORTIE jours (un film
    étranger arrive souvent en France un an après sa première en festival), et déjà sorti."""
    if not f.get("a_l_affiche") or not _sortie(f):
        return False
    jours = (date.fromisoformat(d.aujourdhui) - date.fromisoformat(_sortie(f)[:10])).days
    return 0 <= jours <= RESSORTIE  # ni ressortie, ni avant-première


EN_SALLE_LIEN_MIN = 2.0               # L minimal pour être proposé…
AUTEURS = {"Director", "Screenplay", "Writer", "Story"}  # … sauf si le lien passe par l'auteur du film
POSTES_IGNORES_EN_SALLE = {"Original Music Composer"}  # un compositeur ne suffit pas à aller en salle
AFFINITE_MIN = -1.0          # et jamais un film franchement loin de mes goûts
FRAICHEUR = 3.0                       # points pour un film sorti cette semaine…
FRAICHEUR_JOURS = 60                  # … qui s'effacent en deux mois


def en_salle(d):
    """[(film, liens)] des nouveautés en salle vraiment reliées à moi : un lien solide
    (L ≥ EN_SALLE_LIEN_MIN), ou un réalisateur ou scénariste que je connais sur un film qui
    correspond à mes goûts (A ≥ 0) ; jamais un film que mes goûts écartent nettement
    (A < AFFINITE_MIN). Classées par score complet (liens, affinités, qualité, prix), plus
    une prime de fraîcheur : FRAICHEUR points le jour de la sortie, effacés en FRAICHEUR_JOURS jours."""
    def garder(i, liens):
        if interets.affinite(d.films[i], d.profil)[0] < AFFINITE_MIN:
            return False
        if requetes.score(liens) >= EN_SALLE_LIEN_MIN:
            return True
        auteur = any(poste in AUTEURS for *_, poste, _p in requetes._principaux(liens))
        return auteur and interets.affinite(d.films[i], d.profil)[0] >= 0

    def score(i, liens):
        f = d.films[i]
        prix = _poids_prix(f)
        jours = (date.fromisoformat(d.aujourdhui) - date.fromisoformat(f["date_sortie"][:10])).days
        fraicheur = FRAICHEUR * max(0.0, 1 - max(jours, 0) / FRAICHEUR_JOURS)
        return (requetes.score(liens) + interets.affinite(f, d.profil)[0] + prix
                + interets.bonus_qualite(interets.qualite(f, prix, d.poids_qualite)) + fraicheur + d.bonus_interet(i) + d.bonus_realisatrice(i) + d.bonus_studio(i))
    films = []
    for i, liens in a_l_affiche(d, lambda f: nouveaute_en_salle(d, f)):
        liens = [l for l in liens if l[1] not in POSTES_IGNORES_EN_SALLE]
        if liens and garder(i, liens):
            films.append((i, liens))
    return sorted(films, key=lambda e: -score(*e))


CE_SOIR_DUREE = 105  # minutes au plus pour « Ce soir »


def score_complet(d, i):
    """S d'un film : son score s'il est relié à mes films, sinon ce que valent ses affinités, sa
    qualité et ses prix seuls."""
    if i in d.scores:
        return d.scores[i]
    f = d.films[i]
    prix = _poids_prix(f)
    return (d.malus.get(i, 0) + interets.affinite(f, d.profil)[0] + prix
            + interets.bonus_qualite(interets.qualite(f, prix, d.poids_qualite))
            + d.bonus_interet(i) + d.bonus_realisatrice(i) + d.bonus_studio(i))


def ce_soir(d, duree_max=CE_SOIR_DUREE):
    """Films de mon Plex pas encore vus, de moins de duree_max minutes (None : toutes durées), les
    mieux notés par l'algorithme d'abord."""
    films = [i for i, f in d.films.items() if f.get("dans_plex") and i not in d.vus and i not in d.refuses
             and f.get("duree") and LONG_METRAGE <= f["duree"] <= (duree_max or 10_000)]
    return sorted(films, key=lambda i: -score_complet(d, i))


# « Ce soir » se filtre dans la page (kino.js) : toutes les vues candidates sont écrites, seules les
# RUBRIQUE premières qui passent les filtres s'affichent.
CE_SOIR_CANDIDATS = 120
# Plages de durée (minutes, bornes comprises) ; la deuxième est le choix par défaut.
CE_SOIR_DUREES = [((0, 90), "moins de 1 h 30"), ((0, CE_SOIR_DUREE), "moins de 1 h 45"), ((90, 105), "1 h 30 à 1 h 45"),
                  ((105, 120), "1 h 45 à 2 h"), ((120, 150), "2 h à 2 h 30"), ((150, 9999), "plus de 2 h 30"),
                  ((0, 9999), "peu importe")]


def _genre_court(code):
    return re.sub(r"^(le |la |l')", "", interets.GENRES[code])


def filtres_ce_soir(d, films):
    """Le formulaire de « Ce soir » : durée maximale, genre (parmi ceux de ces films) et époque (les
    cinq dernières années, ou une décennie où ces films sont sortis)."""
    genres = Counter(g for i in films for g in (d.films[i].get("genres") or "").split(",") if g in interets.GENRES)
    duree = "".join(f'<option value="{de}-{a}"{" selected" if (de, a) == (0, CE_SOIR_DUREE) else ""}>{libelle}</option>'
                    for (de, a), libelle in CE_SOIR_DUREES)
    genre = '<option value="">tous les genres</option>' + "".join(
        f'<option value="{g}">{escape(_genre_court(g))}</option>' for g, _ in genres.most_common())
    annee = int(d.aujourdhui[:4])
    decennies = sorted({d.films[i]["annee"] // 10 * 10 for i in films if d.films[i].get("annee")}, reverse=True)
    epoque = (f'<option value="">toutes les époques</option><option value="{annee - 4}-{annee}">les 5 dernières années</option>'
              + "".join(f'<option value="{x}-{x + 9}">années {str(x)[2:] if x < 2000 else x}</option>' for x in decennies))
    return (f'<form class=filtres-ce-soir><label>Durée <select name=duree>{duree}</select></label>'
            f'<label>Genre <select name=genre>{genre}</select></label>'
            f'<label>Époque <select name=epoque>{epoque}</select></label></form>'
            '<p class=ce-soir-vide hidden>Aucun film de mon Plex ne correspond. Allonger la durée, ou changer de genre ou d\'époque.</p>')


def chefs_d_oeuvre(d, garde=lambda i: True):
    """[(réalisateur, film)] : pour chaque réalisateur dont j’ai vu au moins deux films, son film
    non vu de meilleure qualité (note corrigée, critiques, prix) ; les cinéastes que je connais le
    mieux d'abord, à qualité voisine."""
    paires = []
    for p, pers in d.personnes.items():
        realises = {c["film_id"] for c in d.credits_personne[p] if c["poste"] == "Director"}
        vus = realises & d.vus
        if len(vus) < 2:
            continue
        candidats = [i for i in realises - d.vus if garde(i) and _decouvrable(d, d.films[i], 200) and _qualite(d, i)
                     and d.films[i].get("duree")]  # durée connue : pas de court métrage déguisé
        if candidats:
            meilleur = max(candidats, key=lambda i: _qualite(d, i))
            paires.append((p, meilleur, len(vus)))
    paires.sort(key=lambda e: -(_qualite(d, e[1]) + 0.3 * math.sqrt(e[2])))
    vus_films, resultat = set(), []
    for p, i, _ in paires:  # un film coréalisé ne vient qu'une fois
        if i not in vus_films:
            vus_films.add(i)
            resultat.append((p, i))
    return resultat


def _carte_chef_d_oeuvre(d, p, i):
    f = d.films[i]
    return _carte(_url_film(i), _image(f.get("affiche"), "w342", "affiche", f["titre"]),
                  _note_qualite(d, i), f["titre"], f.get("annee"),
                  generique_court(d, i), plex=f.get("dans_plex"), film=i, d=d)


# Crayon gras : la croix « Pas pour moi » et le trait qui barre un film vu.
CROIX = '<svg class=croix viewBox="0 0 16 16" aria-hidden=true><path d="M3.5 3.5 12.5 12.5M12.5 3.5 3.5 12.5"/></svg>'
# Un film vu porte une pastille « ✓ Vu » dans le coin de l'affiche (fiche, mosaïque Compléter).
MARQUE_VU = ('<span class=pastille-vu aria-hidden=true><svg viewBox="0 0 16 16"><path d="M3 8.5l3.2 3L13 4.5"/></svg>'
             'Vu</span>')

# La boucle de crayon gras autour de la vue choisie (la CSS ne la montre que sur la première de la bande).
CRAYON = ('<svg class=crayon viewBox="0 0 100 150" preserveAspectRatio="none" aria-hidden=true>'
          '<path pathLength=1 d="M55 5C86 3 98 32 97 76C96 121 79 147 48 146'
          'C17 145 3 117 4 71C5 31 21 6 61 9"/></svg>')


def _carte_ce_soir(d, i, visible=True, elu=False):
    """Une vue de la bande « Ce soir » : son numéro et sa durée en marge, comme le bord d'une
    pellicule, puis l'affiche, le titre, une barre aussi longue que le film et le générique court."""
    f, url = d.films[i], _url_film(i)
    duree = f"{f['duree'] // 60} h {f['duree'] % 60:02d}"
    genres = ",".join(g for g in (f.get("genres") or "").split(",") if g)
    return f"""<article class="carte vue-film{' elu' if elu else ''}" data-duree="{f['duree']}" data-genres="{genres}" data-annee="{f.get('annee') or ''}"{'' if visible else ' hidden'}>
  <span class=bord>{duree}</span>
  <a class=visuel href="{url}">{_image(f.get("affiche"), "w342", "affiche", f["titre"])}{CRAYON}</a>
  <button class=pas-pour-moi data-film="{i}" title="Pas pour moi : ne plus le proposer" aria-label="Pas pour moi">{CROIX}</button>
  <h2><a href="{url}">{escape(f["titre"])}</a> <span class=annee>{f.get("annee") or ""}</span></h2>
  <span class=longueur style="--duree:{f['duree']}" title="{duree}"></span>
  <p class=infos></p><div class=fiche-courte>{entete_film(d, i, plex=False)}</div></article>"""


RUBRIQUE = 5        # cartes par rubrique : 3 recommandations, 1 pépite, 1 hors de mes habitudes
RECOS = 3


def est_pepite(d, i):
    """Peu vu mais de qualité : voir PEPITE_VOTES et PEPITE_QUALITE."""
    votes = d.films[i].get("votes") or 0
    return PEPITE_VOTES[0] <= votes <= PEPITE_VOTES[1] and (_qualite(d, i) or 0) >= PEPITE_QUALITE


def composer(d, elements, film=lambda e: e, deja=(), ailleurs=True, pepite=True):
    """[(élément, nature)] d'une rubrique, dans l'ordre : RECOS meilleurs (« reco »), puis une pépite
    (« pepite »), puis un film hors de mes habitudes (« ailleurs »), pris parmi les éléments suivants
    (déjà triés) ; une place sans candidat revient au meilleur suivant. Jamais un film franchement
    loin de mes goûts, ni déjà montré (`deja`)."""
    ok = [e for e in elements if film(e) not in deja
          and interets.affinite(d.films[film(e)], d.profil)[0] >= AFFINITE_MIN]
    choix = [(e, "reco") for e in ok[:RECOS]]
    reste = ok[RECOS:]
    une = next((e for e in reste if est_pepite(d, film(e))), None) if pepite else None
    if une is not None:
        choix.append((une, "pepite"))
        reste = [e for e in reste if e is not une]
    if ailleurs:
        autre = next((e for e in reste if trait_peu_explore(d, d.films[film(e)])), None)
        if autre is not None:
            choix.append((autre, "ailleurs"))
            reste = [e for e in reste if e is not autre]
    choix += [(e, "reco") for e in reste[:RUBRIQUE - len(choix)]]
    ordre = {"reco": 0, "pepite": 1, "ailleurs": 2}
    return sorted(choix, key=lambda c: ordre[c[1]])


ETIQUETTES = {"pepite": "Pépite", "ailleurs": "Hors de mes habitudes"}


def _marquer(carte, nature):
    """Ajoute « Pépite » ou « Hors de mes habitudes » en tête de la ligne d'infos d'une carte."""
    if nature not in ETIQUETTES:
        return carte
    signe = f"<span class=signe>{ETIQUETTES[nature]}</span>"
    if "<p class=infos></p>" in carte:
        return carte.replace("<p class=infos></p>", f"<p class=infos>{signe}</p>", 1)
    return carte.replace("<p class=infos>", f"<p class=infos>{signe} · ", 1)


def _rubrique(d, elements, carte, film=lambda e: e, montres=None, pepite=True):
    """Les cartes d'une rubrique de films (voir composer) ; `montres` : les films déjà sur la page,
    complété au passage (un film, une rubrique)."""
    montres = set() if montres is None else montres
    choix = composer(d, elements, film, deja=montres, pepite=pepite)
    montres.update(film(e) for e, _ in choix)
    return [_marquer(carte(e), nature) for e, nature in choix]


def _hors_zone_page(d, montres, garde=lambda i: True):
    """La rubrique « Hors de mes habitudes » : 5 films, ni loin de mes goûts ni déjà montrés."""
    choisis = [e for e in hors_zone(d, garde) if e[0] not in montres
               and interets.affinite(d.films[e[0]], d.profil)[0] >= AFFINITE_MIN][:RUBRIQUE]
    montres.update(e[0] for e in choisis)
    return [_carte_hors_zone(d, *e) for e in choisis]


def en_salle_ailleurs(d, deja):
    """Une nouveauté en salle hors de mes habitudes (langue ou genre peu vu sans l'avoir mal noté),
    pas déjà proposée ni loin de mes goûts : la mieux notée, un lien avec mes films en prime ;
    None s'il n'y en a pas."""
    candidats = []
    for i, f in d.films.items():
        if (i in deja or i in d.vus or i in d.refuses or not nouveaute_en_salle(d, f)
                or interets.affinite(f, d.profil)[0] < AFFINITE_MIN):
            continue
        peu = trait_peu_explore(d, f)
        if peu:
            candidats.append(((_qualite(d, i) or interets.QUALITE_NEUTRE) + (1.5 if i in d.scores else 0), i, *peu))
    return max(candidats, default=None, key=lambda e: e[0])


def _carte_en_salle_ailleurs(d, i, trait, vus):
    f = d.films[i]
    nature, valeur = trait
    nom = interets.LANGUES.get(valeur) if nature == "langue" else interets.GENRES.get(valeur)
    deja = "je n'en ai jamais vu" if not vus else f"j’en ai vu {vus}"
    sortie = f"Sorti le {_date_courte(_sortie(f))}" if _sortie(f) else ""
    return _marquer(_carte(_url_film(i), _image(f.get("affiche"), "w342", "affiche", f["titre"]),
                  sortie, f["titre"], f.get("annee"),
                  f"{nom[0].upper()}{nom[1:]} : {deja}.<br>{_seances(f)}", film=i, d=d, garder_infos=True), "ailleurs")


def _carte_en_salle(d, i, liens):
    f = d.films[i]
    principaux = [(p, poste) for *_, poste, p in requetes._principaux(liens)]
    sortie = f"Sorti le {_date_courte(_sortie(f))}" if _sortie(f) else ""
    return _carte(_url_film(i), _image(f.get("affiche"), "w342", "affiche", f["titre"]),
                  sortie, f["titre"], f.get("annee"),
                  generique_court(d, i, liens) + f"<span class=suite>{_seances(f)}</span>", film=i, d=d,
                  garder_infos=True)


# Pépites et films hors de mes habitudes : la qualité d'abord, la notoriété ne compte plus.
PEPITE_VOTES = (100, 2000)   # assez de votes pour croire la note, assez peu pour être méconnu
PEPITE_QUALITE = 7.2
HORS_ZONE_QUALITE = 7.0
HORS_ZONE_PAR_TRAIT = 2      # films au plus par langue ou genre peu exploré, pour varier


def _decouvrable(d, f, votes_min, ecartes=None):
    """Un film à voir qu'on peut proposer à la découverte : sorti, long métrage, ni
    documentaire ni téléfilm, pas refusé, assez de votes pour que sa note compte. Les films
    écartés de Compléter restent proposables : je ne les ai pas vus, je n'ai pas dit non."""
    return (f["tmdb_id"] not in d.vus and f["tmdb_id"] not in d.refuses
            and (f.get("votes") or 0) >= votes_min
            and (f.get("date_sortie") or "9") <= d.aujourdhui and (f.get("duree") or LONG_METRAGE) >= LONG_METRAGE
            and not set((f.get("genres") or "").split(",")) & (GENRES_A_COMPLETER_ECARTES if ecartes is None else ecartes))


def _qualite(d, i):
    return interets.qualite(d.films[i], _poids_prix(d.films[i]), d.poids_qualite)


def pepites(d):
    """Films peu connus mais très bien notés, reliés à mes goûts : la qualité d'abord."""
    bas, haut = PEPITE_VOTES
    films = [i for i in d.scores if _decouvrable(d, d.films[i], bas) and (d.films[i].get("votes") or 0) <= haut
             and (_qualite(d, i) or 0) >= PEPITE_QUALITE]
    return sorted(films, key=lambda i: (-_qualite(d, i), -d.scores[i]))


def _vus_par_trait(d):
    """{(langue|genre, valeur): nombre de mes films vus}, calculé une fois."""
    if not hasattr(d, "_vus_par_trait"):
        compte = defaultdict(int)
        for i in d.vus:
            for trait in set(interets.caracteristiques(d.films.get(i) or {})):
                if trait[0] in ("langue", "genre"):
                    compte[trait] += 1
        d._vus_par_trait = compte
    return d._vus_par_trait


def trait_peu_explore(d, f):
    """(trait, films vus) : la première langue ou le premier genre du film que j’ai peu vu (langue
    moins de 3 fois, genre moins de 5) sans l'avoir mal noté ; None s'il n'y en a pas."""
    vus = _vus_par_trait(d)
    for t in interets.caracteristiques(f):
        if (t[0] in ("langue", "genre") and (t[0] != "langue" or t[1] in interets.LANGUES)
                and interets.peu_explore(t, d.profil, vus, 3 if t[0] == "langue" else 5)):
            return t, vus.get(t, 0)
    return None


def hors_zone(d, garde=lambda i: True):
    """[(film, trait peu exploré, films vus de ce trait)] : de très bons films dans une langue ou un
    genre que j’ai peu vu sans l'avoir mal noté ; ceux qu'une personne connue relie à mes films
    d'abord (un pont)."""
    candidats = []
    for i, f in d.films.items():
        if not garde(i) or not _decouvrable(d, f, 150) or (_qualite(d, i) or 0) < HORS_ZONE_QUALITE:
            continue
        peu = trait_peu_explore(d, f)
        if peu:
            candidats.append((i, *peu))
    candidats.sort(key=lambda e: (-(_qualite(d, e[0]) + (1.5 if e[0] in d.scores else 0))))
    gardes, par_trait = [], defaultdict(int)
    for i, trait, vus in candidats:
        if par_trait[trait] < HORS_ZONE_PAR_TRAIT:
            par_trait[trait] += 1
            gardes.append((i, trait, vus))
    return gardes


def _n_votes(f):
    return f"{f.get('votes') or 0:,}".replace(",", " ")


def _note_qualite(d, i):
    q = _qualite(d, i)
    return f"{q:.1f}/10".replace(".", ",") if q else ""


def _carte_pepite(d, i):
    f = d.films[i]
    liens = [(p, poste) for *_, poste, p in requetes._principaux(d.liens[i])]
    return _carte(_url_film(i), _image(f.get("affiche"), "w342", "affiche", f["titre"]),
                  _note_qualite(d, i), f["titre"], f.get("annee"),
                  generique_court(d, i) + f"<span class=\"suite discret\">{_n_votes(f)} votes seulement</span>",
                  plex=f.get("dans_plex"), film=i, d=d)


def _carte_hors_zone(d, i, trait, vus):
    f = d.films[i]
    nature, valeur = trait
    nom = interets.LANGUES.get(valeur) if nature == "langue" else interets.GENRES.get(valeur)
    deja = "je n'en ai jamais vu" if not vus else f"j’en ai vu {vus}"
    phrase = generique_court(d, i) + f"<span class=\"suite discret\">{nom[0].upper()}{nom[1:]} : {deja}</span>"
    return _carte(_url_film(i), _image(f.get("affiche"), "w342", "affiche", f["titre"]),
                  _note_qualite(d, i), f["titre"], f.get("annee"), phrase,
                  plex=f.get("dans_plex"), film=i, d=d)


REALISATRICES_VOTES = 50
REALISATRICES_QUALITE = 6.5


def realises_par_femmes(d, garde=lambda i: True):
    """Films à voir réalisés ou coréalisés par une femme (genre renseigné sur TMDB), assez bien
    notés, les mieux notés par l'algorithme d'abord."""
    films = [i for i, f in d.films.items() if garde(i) and _decouvrable(d, f, REALISATRICES_VOTES)
             and (_qualite(d, i) or 0) >= REALISATRICES_QUALITE and d.par_une_femme(i)]
    return sorted(films, key=lambda i: -score_complet(d, i))


NOUVEAUX_VOTES = 50
NOUVEAUX_QUALITE = 6.8


def nouveaux_cineastes(d, garde=lambda i: True):
    """Premiers longs métrages récents (catalogue : premier_film), assez bien notés et pas
    contraires à mes goûts ; les mieux notés par l'algorithme d'abord. Sans l'animation, qui a
    sa rubrique."""
    films = [i for i, f in d.films.items() if f.get("premier_film") and garde(i)
             and _decouvrable(d, f, NOUVEAUX_VOTES) and not requetes.est_anime(f.get("genres"))
             and (_qualite(d, i) or 0) >= NOUVEAUX_QUALITE and interets.affinite(f, d.profil)[0] >= 0]
    return sorted(films, key=lambda i: -score_complet(d, i))


GRANDS_VOTES = 300
GRANDS_QUALITE = 7.4
GRANDS_FILMS = 2            # films très bien notés au moins, pour parler d'un grand cinéaste


def grands_cineastes(d, garde=lambda i: True):
    """Réalisateurs dont je n'ai vu aucun film et qui en ont au moins GRANDS_FILMS très bien notés
    et pas contraires à mes goûts : de chacun, celui que l'algorithme préfère. Renvoie
    {film: nombre de ses films très bien notés}, les mieux notés par l'algorithme d'abord. Sans
    l'animation ni les premiers films, qui ont leur rubrique."""
    connus = {p for p, oeuvres in d.oeuvres_vues.items() if any(poste == "Director" for _, poste, _, _ in oeuvres)}
    par_cineaste = defaultdict(list)
    for i, f in d.films.items():
        if (not _decouvrable(d, f, GRANDS_VOTES) or requetes.est_anime(f.get("genres")) or f.get("premier_film")
                or (_qualite(d, i) or 0) < GRANDS_QUALITE or interets.affinite(f, d.profil)[0] < 0):
            continue
        cineastes = {c["personne_id"] for c in d.credits_film[i] if c["poste"] == "Director"}
        if cineastes and not cineastes & connus:
            for p in cineastes:
                par_cineaste[p].append(i)
    choix = {}
    for films in par_cineaste.values():
        proposables = [i for i in films if garde(i)]
        if len(films) >= GRANDS_FILMS and proposables:
            i = max(proposables, key=lambda i: score_complet(d, i))
            choix[i] = max(choix.get(i, 0), len(films))
    return dict(sorted(choix.items(), key=lambda c: -score_complet(d, c[0])))


def _carte_grand(d, i, n):
    f = d.films[i]
    phrase = generique_court(d, i) + f"<span class=\"suite discret\">{n} films très bien notés à découvrir</span>"
    return _carte(_url_film(i), _image(f.get("affiche"), "w342", "affiche", f["titre"]),
                  _note_qualite(d, i), f["titre"], f.get("annee"), phrase, plex=f.get("dans_plex"), film=i, d=d)


ANIMATION_VOTES = 100
ANIMATION_QUALITE = 7.0


def animation(d, garde=lambda i: True):
    """Films d'animation à voir, très bien notés, reliés à mes films ou non : les mieux notés
    par l'algorithme d'abord."""
    films = [i for i, f in d.films.items() if garde(i) and requetes.est_anime(f.get("genres"))
             and _decouvrable(d, f, ANIMATION_VOTES) and (_qualite(d, i) or 0) >= ANIMATION_QUALITE]
    return sorted(films, key=lambda i: -score_complet(d, i))


TELERAMA_VOTES = 20


def telerama_a_adore(d, garde=lambda i: True):
    """Films à voir que Télérama a notés « Bravo » (4 T), les mieux notés par l'algorithme d'abord."""
    films = [i for i, f in d.films.items() if f.get("telerama") == 4 and garde(i)
             and _decouvrable(d, f, TELERAMA_VOTES)]
    return sorted(films, key=lambda i: -score_complet(d, i))


CONSENSUS_SIGNAUX = 3
CONSENSUS_METACRITIC = 85


def signaux_critiques(f):
    """Les signaux forts d'un film : Télérama 4 T, top 10 des Cahiers, top 100 du NYTimes, Chronicart
    5/5, Metacritic d'au moins CONSENSUS_METACRITIC, prix en festival."""
    return [nom for nom, oui in (("Télérama", f.get("telerama") == 4), ("Cahiers", f.get("cahiers_rang")),
                                 ("NYTimes", f.get("nyt_rang")), ("Chronicart", (f.get("chronicart") or 0) >= 5),
                                 ("Metacritic", (f.get("metacritic") or 0) >= CONSENSUS_METACRITIC),
                                 ("festival", f.get("recompense"))) if oui]


def consensus_critique(d, garde=lambda i: True):
    """Films à voir qui cumulent au moins CONSENSUS_SIGNAUX signaux forts : les plus consacrés
    d'abord, puis les mieux notés par l'algorithme."""
    films = [i for i, f in d.films.items() if garde(i) and len(signaux_critiques(f)) >= CONSENSUS_SIGNAUX
             and _decouvrable(d, f, 0)]
    return sorted(films, key=lambda i: (-len(signaux_critiques(d.films[i])), -score_complet(d, i)))


def top_nyt(d, garde=lambda i: True):
    """Films à voir parmi les 100 meilleurs du siècle du NYT, les mieux notés par l'algorithme d'abord."""
    films = [i for i, f in d.films.items() if f.get("nyt_rang") and garde(i) and _decouvrable(d, f, 0)]
    return sorted(films, key=lambda i: -score_complet(d, i))


def chronicart_a_adore(d, garde=lambda i: True):
    """Films à voir notés 5/5 par Chronicart, les mieux notés par l'algorithme d'abord."""
    films = [i for i, f in d.films.items() if f.get("chronicart") == 5 and garde(i)
             and _decouvrable(d, f, TELERAMA_VOTES)]
    return sorted(films, key=lambda i: -score_complet(d, i))


# Une palme stylisée : deux branches de laurier, à la couleur du texte (voir p.prix).
LAURIER = ('<svg class=picto viewBox="0 0 24 24" role=img aria-label="Primé en festival"><title>Primé en festival</title>'
           '<g fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round">'
           '<path d="M12 21c-4.5-1.5-7.5-5.5-7.5-10.5"/><path d="M12 21c4.5-1.5 7.5-5.5 7.5-10.5"/></g>'
           '<g fill="currentColor"><ellipse cx="4.2" cy="7.5" rx="1.3" ry="2.3" transform="rotate(-15 4.2 7.5)"/>'
           '<ellipse cx="5.6" cy="12.6" rx="1.3" ry="2.3" transform="rotate(-50 5.6 12.6)"/>'
           '<ellipse cx="8.6" cy="16.9" rx="1.3" ry="2.3" transform="rotate(-70 8.6 16.9)"/>'
           '<ellipse cx="19.8" cy="7.5" rx="1.3" ry="2.3" transform="rotate(15 19.8 7.5)"/>'
           '<ellipse cx="18.4" cy="12.6" rx="1.3" ry="2.3" transform="rotate(50 18.4 12.6)"/>'
           '<ellipse cx="15.4" cy="16.9" rx="1.3" ry="2.3" transform="rotate(70 15.4 16.9)"/></g></svg>')


def _distinctions(f):
    """Prix et sélections en festival, puis les revues : Cahiers, NYT, Télérama, Chronicart."""
    festival = (f"<p class=prix>{LAURIER} {escape(f['recompense'])}</p>" if f.get("recompense") else
                f"<p class=prix>Sélectionné à {escape(f['selection'].replace(' · ', ', '))}</p>" if f.get("selection") else "")
    return festival + _mention_telerama(f)


def _duree(minutes):
    return f"{minutes // 60} h {minutes % 60:02d}" if minutes >= 60 else f"{minutes} min"


def _mention_telerama(f):
    t = f.get("telerama")
    top = (f"<p class=prix>Top 10 des Cahiers {f['cahiers_annee']} · {f['cahiers_rang']}"
           f"{'ᵉʳ' if f['cahiers_rang'] == 1 else 'ᵉ'}</p>") if f.get("cahiers_rang") else ""
    chronicart = f"<p class=prix>Chronicart : {f['chronicart']}/5</p>" if f.get("chronicart") is not None else ""
    if f.get("nyt_rang"):
        top += f"<p class=prix>NYTimes · 100 Films, nᵒ {f['nyt_rang']}</p>"
    if t is None:
        return top + chronicart
    # Les T suffisent ; le nom et le libellé restent en info-bulle. Bof et Hélas n'ont pas de T.
    note = "T" * t if t > 0 else f"Télérama : {telerama.LIBELLES[t]}"
    return top + f'<p class=prix title="Télérama : {telerama.LIBELLES[t]}">{note}</p>' + chronicart


def top_cahiers(d, garde=lambda i: True):
    """Films à voir des top 10 des Cahiers du cinéma, les mieux notés par l'algorithme d'abord."""
    films = [i for i, f in d.films.items() if f.get("cahiers_rang") and garde(i) and _decouvrable(d, f, 0)]
    return sorted(films, key=lambda i: -score_complet(d, i))


COURTS_DUREE = 105      # minutes : 1 h 45 au plus
COURTS_VOTES = 100
COURTS_QUALITE = 7.0


def films_courts(d, garde=lambda i: True):
    """Films à voir d'1 h 45 au plus (durée connue, long métrage), très bien notés et pas contraires
    à mes goûts : les mieux notés par l'algorithme d'abord."""
    films = [i for i, f in d.films.items() if garde(i) and f.get("duree") and f["duree"] <= COURTS_DUREE
             and _decouvrable(d, f, COURTS_VOTES) and (_qualite(d, i) or 0) >= COURTS_QUALITE
             and interets.affinite(f, d.profil)[0] >= 0]
    return sorted(films, key=lambda i: -score_complet(d, i))


DOCUMENTAIRE = "99"
DOCUMENTAIRES_VOTES = 100
DOCUMENTAIRES_QUALITE = 7.2


def documentaires(d, garde=lambda i: True):
    """Documentaires à voir, très bien notés, reliés à mes films ou non (ailleurs, on les écarte) :
    les mieux notés par l'algorithme d'abord."""
    films = [i for i, f in d.films.items() if garde(i) and DOCUMENTAIRE in (f.get("genres") or "").split(",")
             and _decouvrable(d, f, DOCUMENTAIRES_VOTES, ecartes={"10770"})
             and (_qualite(d, i) or 0) >= DOCUMENTAIRES_QUALITE]
    return sorted(films, key=lambda i: -score_complet(d, i))


def _carte_nouveau(d, i):
    f = d.films[i]
    festival = (f"<span class=signe>{escape(f['recompense'].split(' · ')[0])}</span>" if f.get("recompense")
                else f"Sélection : {escape(f['selection'].split(' · ')[0])}" if f.get("selection") else "")
    if f.get("premier_film"):
        festival = "Premier film" + (f" · {festival}" if festival else "")
    phrase = generique_court(d, i) + (f"<span class=\"suite discret\">{festival}</span>" if festival else "")
    return _carte(_url_film(i), _image(f.get("affiche"), "w342", "affiche", f["titre"]),
                  _note_qualite(d, i), f["titre"], f.get("annee"), phrase, plex=f.get("dans_plex"), film=i, d=d)


def _a_venir(d, f):
    return (_sortie(f) or "") > d.aujourdhui


def lus_dans_momo(d):
    """Films sortis, pas vus, que mes articles de cinéma recommandent ou citent, les lectures
    récentes d'abord (ceux à venir vont dans « Films à venir »)."""
    films = [i for i in d.lus if i in d.films and i not in d.vus and i not in d.refuses
             and d.films[i].get("date_sortie") and not _a_venir(d, d.films[i])]
    recent = lambda i: max(a.get("date") or "" for a in d.lus[i])
    return sorted(films, key=lambda i: (recent(i), d.scores.get(i, 0)), reverse=True)


def _carte_lu(d, i):
    f, a = d.films[i], sorted(d.lus[i], key=lambda a: a.get("date") or "", reverse=True)[0]
    citation = f"« {escape(a['phrase'])} » — " if a.get("phrase") else ""
    autres = f" (et {len(d.lus[i]) - 1} autre{'s' if len(d.lus[i]) > 2 else ''})" if len(d.lus[i]) > 1 else ""
    phrase = (f'{citation}<a href="feuillet://read/{quote(str(a["id"]), safe="")}">{escape(a["titre"] or "un article")}</a>'
              f'{", " + escape(a["site"]) if a.get("site") else ""}{autres}')
    return _carte(_url_film(i), _image(f.get("affiche"), "w342", "affiche", f["titre"]),
                  "", f["titre"], f.get("annee"), phrase, plex=f.get("dans_plex"), film=i, d=d)


def films_a_venir(d):
    """[(film, liens)] : les films annoncés que mes réalisateurs et mes équipes préparent, et ceux
    dont parlent mes lectures, les plus proches de leur sortie (en France) d'abord."""
    relies = dict(a_l_affiche(d, lambda f: _a_venir(d, f)))
    lus = [i for i in d.lus if i in d.films and _a_venir(d, d.films[i]) and i not in d.refuses]
    films = {i for i in set(relies) | set(lus)
             if not set((d.films[i].get("genres") or "").split(",")) & GENRES_A_COMPLETER_ECARTES}
    cle = lambda i: (_sortie(d.films[i]), -(requetes.score(relies.get(i, [])) + (2 if i in d.lus else 0)))
    return [(i, relies.get(i, [])) for i in sorted(films, key=cle)]


def _carte_a_venir(d, i, liens):
    f = d.films[i]
    phrase = generique_court(d, i, liens)
    if d.lus.get(i):
        a = d.lus[i][0]
        phrase += (f'<span class=suite>Lu dans <a href="feuillet://read/{quote(str(a["id"]), safe="")}">'
                   f'{escape(a["titre"] or "un article")}</a></span>')
    return _carte(_url_film(i), _image(f.get("affiche"), "w342", "affiche", f["titre"]),
                  f"Sortie le {_date_courte(_sortie(f))}", f["titre"], f.get("annee"), phrase, film=i, d=d,
                  garder_infos=True)


# Les rubriques de personnes, qui ont leur propre forme de carte.
PERSONNALITES = {"Réalisateurs à suivre", "Artisans à suivre"}
PERSONNES_A_SUIVRE = False  # rubriques masquées pour l'instant ; True pour les remettre sur « À découvrir »
REALISATION = {"Director"}
ARTISANS = {"Director of Photography", "Editor", "Production Design", "Costume Design",
            "Original Music Composer", "Screenplay", "Writer", "Story"}


PAGE_RUBRIQUE = 100   # cartes au plus sur la page dédiée d'une rubrique


def fil(d, jour, plex=False):
    """Une page d'accueil, en rubriques : [(titre, sous-titre, cartes, forme, complet)], les mêmes
    toute la journée ; forme vaut "films", "bande" ou "personnes" ; complet() donne les cartes de sa
    page dédiée (toute la liste, jusqu'à PAGE_RUBRIQUE). plex=True : « Sur Plex », seulement les
    films de mon Plex ; plex=False : « À découvrir », seulement les autres. Une rubrique vide n'est
    pas affichée ; celles qui n'ont pas de sens d'un côté (Ce soir, À l'affiche…) n'y sont pas."""
    hasard = random.Random(jour)
    rubriques, montres = [], set()  # un film n'apparaît qu'une fois sur la page
    garde = lambda i: bool(d.films[i].get("dans_plex")) == plex
    seuls = lambda elements, film=lambda e: e: [e for e in elements if garde(film(e))]

    def ajouter(titre, sous_titre, elements, carte, film=lambda e: e, pepite=True, dans_l_ordre=False):
        """Une rubrique : ses cartes sur l'accueil (voir _rubrique ; `dans_l_ordre`, les premiers
        éléments tels quels, sans pépite ni film hors de mes habitudes), et toute sa liste pour sa page."""
        elements = list(elements)
        if dans_l_ordre:
            cartes = [e for e in elements if film(e) not in montres][:RUBRIQUE]
            montres.update(film(e) for e in cartes)
            cartes = [carte(e) for e in cartes]
        else:
            cartes = _rubrique(d, elements, carte, film, montres, pepite)
        rubriques.append((titre, sous_titre, cartes, lambda: [carte(e) for e in elements[:PAGE_RUBRIQUE]]))

    if plex:
        candidats = ce_soir(d, None)[:CE_SOIR_CANDIDATS]
        visibles = [i for i in candidats if d.films[i]["duree"] <= CE_SOIR_DUREE][:RUBRIQUE]
        montres.update(visibles)
        rubriques.append(("Ce soir", "",
                          [_marquer(_carte_ce_soir(d, i, visible=i in visibles, elu=visibles[:1] == [i]),
                                    "pepite" if est_pepite(d, i) else "reco") for i in candidats],
                          lambda: [_carte_recommande(d, i) for i in ce_soir(d, None)[:PAGE_RUBRIQUE]]))
    else:
        # À l'affiche : le film hors de mes habitudes peut venir de toutes les nouveautés en salle.
        salle = en_salle(d)
        affiche = composer(d, salle, film=lambda e: e[0], ailleurs=False)[:RUBRIQUE - 1]
        ailleurs = en_salle_ailleurs(d, {e[0] for e, _ in affiche})
        montres.update([e[0] for e, _ in affiche] + ([ailleurs[1]] if ailleurs else []))
        rubriques.append(("À l'affiche", "Les nouveautés en salle qui me correspondent le mieux, et une pour sortir "
                          "de mes habitudes.",
                          [_marquer(_carte_en_salle(d, *e), nature) for e, nature in affiche]
                          + ([_carte_en_salle_ailleurs(d, *ailleurs[1:])] if ailleurs else []),
                          lambda: [_carte_en_salle(d, *e) for e in salle[:PAGE_RUBRIQUE]]))

    # Les franchises après le reste : une suite se trouve toute seule.
    sorties = sorted(seuls(a_l_affiche(d, "itunes"), lambda e: e[0]),
                     key=lambda e: (bool(d.films[e[0]].get("saga_id")), -requetes.score(e[1])))
    ajouter("Nouveautés VOD", "", sorties, lambda e: _carte_itunes(d, *e), film=lambda e: e[0])
    ajouter("Leur chef-d'œuvre qui me manque", "Le meilleur film, pas encore vu, des cinéastes que je suis.",
            chefs_d_oeuvre(d, garde), lambda e: _carte_chef_d_oeuvre(d, *e), film=lambda e: e[1])
    recommande = lambda i: _carte_recommande(d, i)
    if not plex:  # sur Plex, « Ce soir » propose déjà les films les mieux reliés
        ajouter("Films qui pourraient me plaire", "Reliés à mes films par ceux qui les ont faits.",
                varier(d, seuls(l["id"] for l in d.a_voir)), recommande)
        ajouter("Films courts", "Une heure quarante-cinq au plus : de très bons films pour un soir où le temps manque.",
                varier(d, films_courts(d, garde)), recommande)
    ajouter("Consensus critique", "Les films qui cumulent les honneurs : Télérama, Cahiers, NYTimes, Chronicart, "
            "Metacritic, festivals ; au moins trois.", consensus_critique(d, garde), recommande, pepite=False)
    ajouter("Télérama a adoré", "Les films « Bravo » de Télérama qu'il me reste à voir, les plus proches de mes goûts d'abord.",
            varier(d, telerama_a_adore(d, garde)), recommande)
    ajouter("Top 10 des Cahiers", "Les films des top 10 annuels des Cahiers du cinéma qu'il me reste à voir.",
            varier(d, top_cahiers(d, garde)), recommande)
    ajouter("Top 100 du NYTimes", "Les meilleurs films du siècle selon 500 cinéastes et acteurs, ceux qu'il me reste à voir.",
            varier(d, top_nyt(d, garde)), recommande)
    ajouter("Chronicart a adoré", "Les 5/5 de Chronicart (1997-2018) qu'il me reste à voir.",
            varier(d, chronicart_a_adore(d, garde)), recommande)
    ajouter("Le web en parle", "Des films que mes lectures recommandent ou citent.",
            varier(d, seuls(lus_dans_momo(d))), lambda i: _carte_lu(d, i))
    if not plex:
        ajouter("Films à venir", "Annoncés, et déjà reliés à mes films ou à mes lectures ; les prochaines sorties d'abord.",
                films_a_venir(d), lambda e: _carte_a_venir(d, *e), film=lambda e: e[0], dans_l_ordre=True)
        rubriques[-1] = (*rubriques[-1][:3], lambda: a_venir_par_date(d))  # sa page : par date de sortie
    ajouter("Réalisés par des femmes", "Des films de réalisatrices, les plus proches de mes goûts d'abord.",
            varier(d, realises_par_femmes(d, garde)), recommande)
    ajouter("Pépites", "Peu vus, très bien notés, et reliés à mes films.",
            varier(d, seuls(pepites(d))), lambda i: _carte_pepite(d, i), pepite=False)
    tous_hors_zone = hors_zone(d, garde)
    rubriques.append(("Hors de mes habitudes", "D'autres cinémas, d'autres genres : de très bons films loin de ce que je regarde.",
                      _hors_zone_page(d, montres, garde),
                      lambda: [_carte_hors_zone(d, *e) for e in tous_hors_zone[:PAGE_RUBRIQUE]]))
    if not plex:
        ajouter("Nouveaux cinéastes", "Des premiers films de ces dix dernières années, parmi les mieux notés.",
                varier(d, nouveaux_cineastes(d, garde)), lambda i: _carte_nouveau(d, i), pepite=False)
        grands = grands_cineastes(d, garde)
        ajouter("Grands cinéastes à découvrir", "Des réalisateurs dont je n'ai encore rien vu, et "
                "plusieurs films très bien notés : par lequel commencer.",
                varier(d, list(grands)), lambda i: _carte_grand(d, i, grands[i]), pepite=False)
        ajouter("Animation", "Les meilleurs films d'animation qu'il me reste à voir, d'ici et d'ailleurs.",
                varier(d, animation(d, garde)), lambda i: _carte_nouveau(d, i), pepite=False)
        ajouter("Documentaires", "Les documentaires les mieux notés qu'il me reste à voir.",
                varier(d, documentaires(d, garde)), lambda i: _carte_nouveau(d, i), pepite=False)

    # Seulement les cultes reliés à mes films, les mieux reliés d'abord.
    cultes = sorted((l["tmdb_id"] for l in d.cultes if l["tmdb_id"] in d.scores), key=lambda i: -d.scores[i])
    ajouter("Films cultes", "Boudés en salle, aimés des critiques et du public, et reliés à mes films.",
            varier(d, seuls(cultes)), recommande)

    if PERSONNES_A_SUIVRE and not plex:  # ce qu'il reste à voir d'eux est surtout hors de Plex
        realisateurs = a_suivre(d, REALISATION)
        artisans = a_suivre(d, ARTISANS, sauf={p for p, *_ in realisateurs})
        for titre, sous_titre, gens, postes in (
                ("Réalisateurs à suivre", "J’ai vu au moins deux de leurs films ; il en reste.", realisateurs, REALISATION),
                ("Artisans à suivre", "Image, montage, décors, costumes, musique, scénario.", artisans, ARTISANS)):
            rubriques.append((titre, sous_titre, [_carte_a_suivre(d, p, v, m, postes) for p, v, m in gens[:RUBRIQUE]],
                              lambda gens=gens, postes=postes: [_carte_a_suivre(d, p, v, m, postes) for p, v, m in gens]))

    ajouter("Premiers films", "Là où ont commencé les réalisateurs que je connais.",
            seuls(premiers_films(d), lambda e: e[1]), lambda e: _carte_premier_film(d, *e), film=lambda e: e[1])

    cinema, films = cinema_du_jour(d, hasard, garde)
    if cinema:
        ajouter(f"Cinéma {cinema}", "Chaque jour un autre pays, d'après la langue originale.", varier(d, films), recommande)
    forme = lambda titre: "personnes" if titre in PERSONNALITES else "bande" if titre == "Ce soir" else "films"
    return [(titre, sous_titre, cartes, forme(titre), complet) for titre, sous_titre, cartes, complet in rubriques if cartes]


MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
        "septembre", "octobre", "novembre", "décembre"]


def _date_fr(iso):
    a, m, j = iso[:10].split("-")
    return f"{int(j)} {MOIS[int(m) - 1]} {a}"


def _date_courte(iso, annee=False):
    """« 12 nov. », « 3 mai 2026 » avec l'année."""
    a, m, j = iso[:10].split("-")
    mois = MOIS[int(m) - 1]
    mois = mois if len(mois) <= 4 else ("juil." if mois == "juillet" else mois[:4 if mois[3] not in "aeiouéû" else 3] + ".")
    return f"{int(j)} {mois}" + (f" {a}" if annee else "")


# --- Pages ---------------------------------------------------------------------------

# Rubriques d'appoint : en fin d'accueil, sous « Pour flâner », et en plus petit (avec le cinéma du jour).
FLANER = ["Films à venir", "Films cultes", "Réalisateurs à suivre", "Artisans à suivre", "Premiers films"]


def _ancre(titre):
    titre = titre.lower().replace("œ", "oe").replace("æ", "ae")
    return re.sub(r"[^a-z0-9]+", "-", unicodedata.normalize("NFKD", titre).encode("ascii", "ignore").decode()).strip("-")


def _url_rubrique(titre, plex):
    return f"/rubrique/{'plex' if plex else 'decouvrir'}-{_ancre(titre)}.html"


JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
A_VENIR_PAR_JOUR = 92   # jours : les sorties des trois prochains mois par date, les suivantes par mois


def _quand(d, iso):
    """L'intertitre d'une sortie : « Mercredi 25 novembre », ou « Mars 2027 » au-delà de A_VENIR_PAR_JOUR."""
    jour, aujourdhui = date.fromisoformat(iso[:10]), date.fromisoformat(d.aujourdhui)
    if (jour - aujourdhui).days > A_VENIR_PAR_JOUR:
        return f"{MOIS[jour.month - 1].capitalize()} {jour.year}"
    return (f"{JOURS[jour.weekday()].capitalize()} {jour.day}{'ᵉʳ' if jour.day == 1 else ''} {MOIS[jour.month - 1]}"
            + (f" {jour.year}" if jour.year != aujourdhui.year else ""))


def a_venir_par_date(d):
    """Les cartes de la page « Films à venir », en groupes : [(intertitre, cartes)] dans l'ordre des sorties."""
    groupes = []
    for i, liens in films_a_venir(d)[:PAGE_RUBRIQUE]:
        quand = _quand(d, _sortie(d.films[i]))
        if not groupes or groupes[-1][0] != quand:
            groupes.append((quand, []))
        groupes[-1][1].append(_carte_a_venir(d, i, liens))
    return groupes


def page_rubrique(d, titre, sous_titre, forme, complet, plex):
    """La page dédiée d'une rubrique : toute sa liste, en grille ; si complet() donne des groupes
    [(intertitre, cartes)], une grille par groupe sous son intertitre."""
    contenu = complet()
    groupes = contenu if contenu and isinstance(contenu[0], tuple) else [(None, contenu)]
    n = sum(len(cartes) for _, cartes in groupes)
    retour = (f'<a href="{"/" if plex else "/a-decouvrir.html"}#{_ancre(titre)}">'
              f'{"Sur Plex" if plex else "À découvrir"}</a>')
    grilles = "".join((f"<h2 class=groupe-date>{escape(intertitre)}</h2>" if intertitre else "")
                      + f'<div class="grille {forme}">{"".join(cartes)}</div>' for intertitre, cartes in groupes)
    return page(titre, f"""<p class=fil-ariane>{retour}</p>
<h1>{escape(titre)}</h1>
{f'<p class=sous-titre>{escape(sous_titre)}</p>' if sous_titre else ''}
<p class=sous-titre>{n} film{"s" if n > 1 else ""}{" (les " + str(PAGE_RUBRIQUE) + " premiers)" if n == PAGE_RUBRIQUE else ""}.</p>
{grilles}""")


def page_accueil(d, jour, plex=False, rubriques=None):
    """« Sur Plex » (plex=True, la page d'accueil) ou « À découvrir » ; chaque titre de rubrique mène à
    sa page dédiée (page_rubrique)."""
    rubriques = fil(d, jour, plex) if rubriques is None else rubriques
    flaner = lambda r: r[0] in FLANER or r[0].startswith("Cinéma ")
    essentiel = [r for r in rubriques if not flaner(r)]
    appoint = [r for r in rubriques if flaner(r)]

    def section(titre, sous_titre, cartes, forme, complet, classe=""):
        filtres = filtres_ce_soir(d, ce_soir(d, None)[:CE_SOIR_CANDIDATS]) if titre == "Ce soir" else ""
        return (f"<section class=\"rubrique{classe}\" id={_ancre(titre)}>"
                f"<h2><a class=vers-rubrique href=\"{_url_rubrique(titre, plex)}\">{escape(titre)}</a></h2>"
                f"{f'<p class=sous-titre>{escape(sous_titre)}</p>' if sous_titre else ''}{filtres}"
                f"<div class=\"rangee {forme}\">{''.join(cartes)}</div></section>")
    sections = [section(*r, classe=" une" if r[0] == "Ce soir" else "") for r in essentiel]
    sections = "\n".join(sections)
    if appoint:
        sections += ('\n<div class=groupe id=pour-flaner><h2>Pour flâner</h2><p class=sous-titre>'
                     + escape(", ".join(r[0] for r in appoint)) + ".</p></div>\n"
                     + "\n".join(section(*r, classe=" compacte") for r in appoint))
    return page("Sur Plex" if plex else "À découvrir",
                sections, accueil=True)


COMPLETER = 300  # films proposés sur la page Compléter
GENRES_A_COMPLETER_ECARTES = {"99", "10770"}  # documentaires, téléfilms


# Page Compléter : ce qui pèse, en plus de la notoriété (log10 des votes TMDB).
POIDS_GOUTS = 0.5         # par point de score (lien avec mes films)
POIDS_NOTORIETE = 0.6     # par puissance de dix de votes : la notoriété compte, sans écraser le reste
BONUS_FRANCAIS = 1.2      # langue originale française
BONUS_AUTEUR = 0.6        # cinéma indépendant (mot-clé ou distributeur)
MALUS_FRANCHISE = 1.0     # film d'une saga…
BONUS_VOLET_VU = 0.6      # … atténué si j’en ai vu un autre volet
MALUS_BLOCKBUSTER = 1.0   # budget d'au moins 80 M$ (Wikidata)
BLOCKBUSTER = interets.BLOCKBUSTER


POIDS_NYT = 1.0   # dans les 100 meilleurs films du siècle du NYT : un vote de professionnels, plus consensuel


def _poids_prix(f):
    """P : le poids des prix de festival ; à défaut, celui de la meilleure sélection ; plus
    cahiers.POIDS pour un film du top 10 des Cahiers du cinéma, POIDS_NYT pour un des 100 du NYT."""
    top = (cahiers.POIDS if f.get("cahiers_rang") else 0) + (POIDS_NYT if f.get("nyt_rang") else 0)
    if f.get("recompense"):
        return wikidata.poids_prix(f["recompense"].split(" · ")) + top
    return (wikidata.poids_selection(f["selection"].split(" · ")) if f.get("selection") else 0) + top


POIDS_FESTIVAL = 3.0      # × P (prix, sinon sélection) : le critère principal de Compléter
FESTIVALS_PAR_AUTRE = 2   # affiches de festival pour une autre, dans la mosaïque
COMPLETER_VOTES_MIN = 50


def probablement_vus(d, nombre=COMPLETER):
    """Films pas encore notés vus, les plus susceptibles de l'avoir été, l'accent mis sur les
    films primés ou sélectionnés en festival : deux files entremêlées, les films de festival
    (deux affiches sur trois) et les autres. Dans chacune, le prix ou la sélection pèse le
    plus ; notoriété, goûts, cinéma français et indépendant départagent ; franchises et
    blockbusters reculent. Ni courts métrages, ni documentaires, ni téléfilms, ni films à venir."""
    def vraisemblance(f):
        i = f["tmdb_id"]
        franchise = -MALUS_FRANCHISE + (BONUS_VOLET_VU if d.sagas[i] & d.vus else 0) if d.sagas.get(i) else 0
        return (POIDS_FESTIVAL * _poids_prix(f)
                + POIDS_NOTORIETE * math.log10(f["votes"]) + POIDS_GOUTS * d.scores.get(i, 0) + franchise
                + (BONUS_FRANCAIS if f.get("langue") == "fr" else 0)
                + (BONUS_AUTEUR if interets.independant(f) else 0)
                - (MALUS_BLOCKBUSTER if (f.get("budget") or 0) >= BLOCKBUSTER else 0))

    films = [f for i, f in d.films.items() if i not in d.vus and i not in d.pas_vus and i not in d.refuses
             and i not in d.interesses and (f.get("votes") or 0) >= COMPLETER_VOTES_MIN and (f.get("date_sortie") or "9") <= d.aujourdhui
             and (f.get("duree") or LONG_METRAGE) >= LONG_METRAGE
             and not set((f.get("genres") or "").split(",")) & GENRES_A_COMPLETER_ECARTES]
    films.sort(key=vraisemblance, reverse=True)
    festival = [f["tmdb_id"] for f in films if _poids_prix(f) > 0]
    autres = [f["tmdb_id"] for f in films if _poids_prix(f) == 0]
    melange = []
    while (festival or autres) and len(melange) < nombre:
        melange += festival[:FESTIVALS_PAR_AUTRE] + autres[:1]
        festival, autres = festival[FESTIVALS_PAR_AUTRE:], autres[1:]
    return melange[:nombre]


def page_completer(d):
    tuiles = "".join(
        f'<li class=tuile data-film="{i}" data-titre="{escape(d.titre(i))}">'
        f'<button class=cocher aria-pressed=false>{_image(d.films[i].get("affiche"), "w185", "affiche", d.titre(i))}'
        f'<span class=coche>{MARQUE_VU}</span></button>'
        f'<a href="{_url_film(i)}">{escape(d.titre(i))}</a> <span class=annee>{d.films[i].get("annee") or ""}</span>'
        f'{"<span class=prix>" + escape(d.films[i]["recompense"]) + "</span>" if d.films[i].get("recompense") else ""}</li>'
        for i in probablement_vus(d))
    return page("Compléter", f"""<h1>Compléter mon historique</h1>
<p class=sous-titre>Des films que j’ai peut-être vus, d'abord des films primés ou sélectionnés en festival
(deux affiches sur trois), puis d'après leur notoriété et mes goûts. Toucher une affiche
la coche « vu, date inconnue », puis je peux la noter ; la toucher encore la décoche.</p>
<ul class=mosaique>{tuiles}</ul>
<p class=renouveler><button>Aucun des autres : en proposer d'autres</button>
<span class=etat>Les films non cochés ne seront plus proposés ; d'autres les remplacent au prochain sync.</span></p>""")


ENVIES_PROPOSEES = 60   # affiches sur la page Envies
ENVIES_VIVIER = 240     # tirées chaque jour parmi les films les mieux classés
ENVIES_VOTES_MIN = 50


def a_trier(d, nombre=ENVIES_PROPOSEES):
    """Films à voir à trier en « m'intéresse » : ENVIES_PROPOSEES tirés au sort chaque jour parmi
    les ENVIES_VIVIER mieux classés par l'algorithme (S), dans l'ordre de ce classement."""
    films = [i for i in d.films if i not in d.interesses and _decouvrable(d, d.films[i], ENVIES_VOTES_MIN)]
    vivier = sorted(films, key=lambda i: -score_complet(d, i))[:ENVIES_VIVIER]
    tires = set(random.Random(d.aujourdhui).sample(vivier, min(nombre, len(vivier))))
    return [i for i in vivier if i in tires]


def page_envies(d):
    tuiles = "".join(
        f'<li class="tuile envie" data-film="{i}"><button class=interesser aria-pressed=false>'
        f'{_image(d.films[i].get("affiche"), "w185", "affiche", d.titre(i))}{CRAYON}</button>'
        f'<a href="{_url_film(i)}">{escape(d.titre(i))}</a> <span class=annee>{d.films[i].get("annee") or ""}</span>'
        f'{"<span class=prix>" + escape(d.films[i]["recompense"]) + "</span>" if d.films[i].get("recompense") else ""}</li>'
        for i in a_trier(d))
    return page("Envies", f"""<h1>Ça m'intéresse ?</h1>
<p class=sous-titre>Des films que je n'ai pas vus, choisis par l'algorithme et renouvelés chaque jour. Toucher une
affiche l'entoure : elle rejoint mes envies, sans rien demander à Seerr, et pèse dans mes recommandations.
La toucher encore l’en retire.</p>
<ul class=mosaique>{tuiles}</ul>""")


def a_noter(d):
    """Mes films vus sans note : les derniers vus d'abord, puis les films sans date, les plus
    connus d'abord (les plus faciles à noter de mémoire)."""
    films = [i for i in d.vus if i not in d.notes]
    return sorted(films, key=lambda i: (max(d.visionnages[i]), d.films[i].get("votes") or 0), reverse=True)


def page_a_noter(d):
    zones = "".join(f'<button data-note="{n / 2:g}" aria-label="{n / 2:g} sur 5"></button>' for n in range(1, 11))
    tuiles = "".join(
        f'<li class=tuile><a class=visuel href="{_url_film(i)}">{_image(d.films[i].get("affiche"), "w185", "affiche", d.titre(i))}</a>'
        f'<a href="{_url_film(i)}">{escape(d.titre(i))}</a> <span class=annee>{d.films[i].get("annee") or ""}</span>'
        f'<div class="noter mosaique-note" data-film="{i}" data-titre="{escape(d.titre(i))}" data-note="">'
        f'<span class=etoiles><span class=zones>{zones}</span></span> <span class=etat></span></div></li>'
        for i in a_noter(d))
    return page("À noter", f"""<h1>À noter</h1>
<p class=sous-titre>Mes films vus sans note, les derniers vus d'abord. Une note s'enregistre au toucher et part
aussi dans Plex ; elle pèse dans les recommandations (un film adoré relie plus, un film raté moins).</p>
<ul class=mosaique>{tuiles}</ul>""")


# Codes ISO des pays de production (TMDB) ; un code absent s'affiche tel quel.
PAYS = {
    "US": "États-Unis", "FR": "France", "GB": "Royaume-Uni", "JP": "Japon", "DE": "Allemagne", "BE": "Belgique",
    "CA": "Canada", "ES": "Espagne", "IT": "Italie", "AU": "Australie", "CN": "Chine", "NZ": "Nouvelle-Zélande",
    "HK": "Hong Kong", "MX": "Mexique", "DK": "Danemark", "CH": "Suisse", "SE": "Suède", "LU": "Luxembourg",
    "KR": "Corée du Sud", "IE": "Irlande", "GR": "Grèce", "NL": "Pays-Bas", "IN": "Inde", "PT": "Portugal",
    "PL": "Pologne", "TH": "Thaïlande", "IR": "Iran", "FI": "Finlande", "BR": "Brésil", "AE": "Émirats arabes unis",
    "ZA": "Afrique du Sud", "TW": "Taïwan", "TR": "Turquie", "SG": "Singapour", "RO": "Roumanie", "NO": "Norvège",
    "MT": "Malte", "MA": "Maroc", "LV": "Lettonie", "LI": "Liechtenstein", "HU": "Hongrie", "CZ": "Tchéquie",
    "CL": "Chili", "AT": "Autriche", "AR": "Argentine", "AN": "Antilles néerlandaises", "RU": "Russie",
    "SU": "URSS", "IL": "Israël", "IS": "Islande", "EE": "Estonie", "GE": "Géorgie", "UA": "Ukraine",
    "RS": "Serbie", "HR": "Croatie", "BG": "Bulgarie", "SK": "Slovaquie", "SI": "Slovénie", "LT": "Lituanie",
    "EG": "Égypte", "TN": "Tunisie", "DZ": "Algérie", "LB": "Liban", "SN": "Sénégal", "NG": "Nigeria",
    "CO": "Colombie", "PE": "Pérou", "CU": "Cuba", "UY": "Uruguay", "PH": "Philippines", "ID": "Indonésie",
    "VN": "Viêt Nam", "MY": "Malaisie", "PK": "Pakistan", "BD": "Bangladesh", "QA": "Qatar", "SA": "Arabie saoudite",
}


def _pays(f):
    return [p for p in (f.get("pays") or "").split(", ") if p]


HISTORIQUE_NOTES = [("5", "5/5"), ("4-5", "4/5 et plus"), ("3-5", "3/5 et plus"), ("0-2.5", "moins de 3/5"),
                    ("aucune", "pas notés")]


def historique(d):
    """Tous mes films vus : les derniers vus d'abord, puis les films sans date, les plus connus d'abord."""
    return sorted(d.vus, key=lambda i: (max(d.visionnages[i]), d.films.get(i, {}).get("votes") or 0), reverse=True)


def page_historique(d):
    films = [i for i in historique(d) if i in d.films]
    tuiles = "".join(
        f'<li class="tuile vu-historique" data-film="{i}" data-genres="{escape(d.films[i].get("genres") or "")}" '
        f'data-annee="{d.films[i].get("annee") or 0}" data-pays="{",".join(_pays(d.films[i]))}" data-note="{d.notes.get(i, "")}">'
        f'<a class=visuel href="{_url_film(i)}">{_image(d.films[i].get("affiche"), "w185", "affiche", d.titre(i))}</a>'
        f'<a href="{_url_film(i)}">{escape(d.titre(i))}</a> <span class=annee>{d.films[i].get("annee") or ""}</span>'
        f'<span class=quand>{"Vu le " + _date_courte(max(d.visionnages[i]), annee=True) if max(d.visionnages[i]) else "Date inconnue"}'
        f'<span class=note-vue>{" · " + f"{d.notes[i]:g}/5".replace(".", ",") if i in d.notes else ""}</span></span></li>'
        for i in films)
    genres = Counter(g for i in films for g in (d.films[i].get("genres") or "").split(",") if g in interets.GENRES)
    decennies = sorted({d.films[i]["annee"] // 10 * 10 for i in films if d.films[i].get("annee")}, reverse=True)
    pays = Counter(p for i in films for p in _pays(d.films[i]))
    choix = lambda nom, tous, options: (f'<label>{nom} <select name={nom.lower().replace("é", "e")}>'
                                        f'<option value="">{tous}</option>{options}</select></label>')
    filtres = (choix("Genre", "tous les genres", "".join(f'<option value="{g}">{escape(_genre_court(g))}</option>'
                                                         for g, _ in genres.most_common()))
               + choix("Époque", "toutes les époques", "".join(
                   f'<option value="{x}-{x + 9}">années {str(x)[2:] if x < 2000 else x}</option>' for x in decennies))
               + choix("Pays", "tous les pays", "".join(f'<option value="{p}">{escape(PAYS.get(p, p))}</option>'
                                                        for p, _ in pays.most_common()))
               + choix("Note", "toutes les notes", "".join(f'<option value="{v}">{l}</option>' for v, l in HISTORIQUE_NOTES)))
    return page("Historique", f"""<h1>Mon historique</h1>
<p class=sous-titre><span class=compte>{len(films)} films</span> vus, les derniers d'abord ; ceux sans date ensuite.</p>
<form class="filtres-ce-soir filtres-historique">{filtres}</form>
<p class=ce-soir-vide hidden>Aucun film vu ne correspond.</p>
<ul class=mosaique>{tuiles}</ul>""")


PROFIL_DERNIERS = 10   # derniers films vus sur le profil
PROFIL_APERCU = 8      # affiches en aperçu de Compléter et À noter


def statistiques(d):
    """[(chiffre, libellé)] de mon historique : films vus, heures, réalisateurs, notes, cinémas."""
    durees = [d.films[i]["duree"] for i in d.vus if d.films.get(i, {}).get("duree")]
    heures = sum(durees) / 60
    realisateurs = Counter(c["personne_id"] for i in d.vus for c in d.credits_film[i] if c["poste"] == "Director")
    langues = {d.films[i].get("langue") for i in d.vus if d.films.get(i, {}).get("langue")}
    moyenne = sum(d.notes[i] for i in d.vus if i in d.notes) / max(1, sum(1 for i in d.vus if i in d.notes))
    nombre = lambda n: f"{n:,.0f}".replace(",", "\u202f")
    stats = [(nombre(len(d.vus)), "films vus"),
             (nombre(heures), f"heures de cinéma, soit {heures / 24:.0f} jours".replace(".", ",")),
             (nombre(len(realisateurs)), "réalisateurs différents"),
             (nombre(len(langues)), "langues originales"),
             (f"{moyenne:.1f}".replace(".", ","), f"sur 5 en moyenne, pour {nombre(sum(1 for i in d.vus if i in d.notes))} films notés")]
    if realisateurs:
        p, n = realisateurs.most_common(1)[0]
        stats.append((nombre(n), f"films de {_lien_personne(d, p)}, mon réalisateur le plus vu"))
    return stats


PROFIL_MOMO = 15       # films vus avec des articles Momo, sur le profil
PROFIL_PLUMES = 8      # critiques de Chronic'art les plus présents dans mes films vus


def articles_momo(d, i):
    """Les articles de Momo sur un film : ceux qui le recommandent ou le citent (avec une phrase et
    une date), puis ceux qui lui sont consacrés, sans doublon."""
    articles = sorted(d.lus.get(i) or [], key=lambda a: a.get("date") or "", reverse=True)
    deja = {a["id"] for a in articles}
    return articles + [a for a in d.momo_films.get(i) or [] if a["id"] not in deja]


def vus_dans_momo(d):
    """Mes films vus dont parlent des articles de Momo : les lectures datées les plus récentes
    d'abord, puis les derniers vus."""
    films = [i for i in d.vus if articles_momo(d, i)]
    lecture = lambda i: max((a.get("date") or "" for a in d.lus.get(i) or []), default="")
    vu = lambda i: max(x or "" for x in d.visionnages[i])
    return sorted(films, key=lambda i: (lecture(i), vu(i)), reverse=True)


def _carte_vu_dans_momo(d, i):
    f, articles = d.films[i], articles_momo(d, i)
    a = articles[0]
    citation = f"« {escape(a['phrase'])} » — " if a.get("phrase") else ""
    autres = f" (et {len(articles) - 1} autre{'s' if len(articles) > 2 else ''})" if len(articles) > 1 else ""
    phrase = (f'{citation}<a href="feuillet://read/{quote(str(a["id"]), safe="")}">{escape(a["titre"] or "un article")}</a>'
              f'{", " + escape(a["site"]) if a.get("site") else ""}{autres}')
    note = f"{d.notes[i]:g}/5".replace(".", ",") if i in d.notes else ""
    return _carte(_url_film(i), _image(f.get("affiche"), "w342", "affiche", f["titre"]), note, f["titre"],
                  f.get("annee"), phrase)


def _apercu(d, films, lien):
    return "".join(f'<li class=tuile><a class=visuel href="{lien}">{_image(d.films[i].get("affiche"), "w185", "affiche", d.titre(i))}</a>'
                   f'<a href="{_url_film(i)}">{escape(d.titre(i))}</a> <span class=annee>{d.films[i].get("annee") or ""}</span></li>'
                   for i in films[:PROFIL_APERCU])


def page_profil(d):
    stats = "".join(f"<div><dt>{chiffre}</dt><dd>{libelle}</dd></div>" for chiffre, libelle in statistiques(d))
    dates = {i: max(ds) for i, ds in d.visionnages.items() if any(ds)}
    recents = sorted(dates, key=lambda i: dates[i], reverse=True)[:PROFIL_DERNIERS]
    derniers = "".join(_carte_film_vu(d, i, f"Vu le {_date_courte(dates[i], annee=True)}") for i in recents)
    sans_note = a_noter(d)
    momo = "".join(_carte_vu_dans_momo(d, i) for i in vus_dans_momo(d)[:PROFIL_MOMO])
    envies = [i for i in reversed(d.interesses) if i in d.films and i not in d.vus]
    cartes_envies = "".join(_carte(_url_film(i), _image(d.films[i].get("affiche"), "w342", "affiche", d.titre(i)),
                                   "Sur mon Plex" if d.films[i].get("dans_plex") else "", d.titre(i),
                                   d.films[i].get("annee"), generique_court(d, i)) for i in envies)
    return page("Profil", f"""<h1>Mon profil</h1>
<dl class=stats>{stats}</dl>
<p class=sous-titre><a href="/gouts.html">Mes goûts en graphiques</a> · <a href="/historique.html">Tout mon historique</a></p>
<section class=rubrique><h2>Mes derniers films</h2><p class=sous-titre><a href="/historique.html">Tout mon historique</a></p>
<div class="rangee films">{derniers}</div></section>
<section class=rubrique><h2>Mes envies</h2><p class=sous-titre>{f"{len(envies)} films qui m'intéressent, les derniers marqués d'abord."
  if envies else "Aucun film pour l'instant."} <a href="/envies.html">En trier d'autres</a></p>
{f'<div class="rangee films">{cartes_envies}</div>' if envies else f'<ul class="mosaique apercu">{_apercu(d, a_trier(d, PROFIL_APERCU), "/envies.html")}</ul>'}</section>
{f"""<section class=rubrique><h2>Le web en parle</h2><p class=sous-titre>Mes films vus dont parlent mes articles.</p>
<div class="rangee films">{momo}</div></section>""" if momo else ""}
{_bloc_plumes(d)}
<section><h2>À noter</h2>{f"""<p class=sous-titre>{len(sans_note)} films vus sans note. <a href="/a-noter.html">Les noter</a></p>
<ul class="mosaique apercu">{_apercu(d, sans_note, "/a-noter.html")}</ul>""" if sans_note else
  "<p class=sous-titre>Tous mes films vus sont notés.</p>"}</section>
<section><h2>À compléter</h2><p class=sous-titre>Des films que j’ai peut-être vus, à cocher. <a href="/completer.html">Compléter mon historique</a></p>
<ul class="mosaique apercu">{_apercu(d, probablement_vus(d, PROFIL_APERCU), "/completer.html")}</ul></section>""")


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


GRAPHE_PERSONNES = 10   # personnes au plus autour du film
GRAPHE_FILMS = 6        # films vus au plus par personne


def graphe(d, i):
    """Le film, les personnes qui le relient à mes films (postes clés), et ces films vus :
    {"noeuds": [...], "liens": [...]} pour le schéma de la fiche, ou None s'il n'y a rien."""
    postes = defaultdict(set)
    for c in d.credits_film[i]:
        if c["cle"]:
            postes[c["personne_id"]].add(poste_fr(c["poste"]))
    autour = []
    for p in postes:
        films = _films_cles_vus(d, p, sauf=i)[:GRAPHE_FILMS]
        if films:
            autour.append((p, films))
    if not autour:
        return None
    autour = sorted(autour, key=lambda e: -len(e[1]))[:GRAPHE_PERSONNES]
    noeuds = {f"f{i}": {"id": f"f{i}", "type": "centre", "nom": d.titre(i), "url": _url_film(i)}}
    liens = []
    for p, films in autour:
        noeuds[f"p{p}"] = {"id": f"p{p}", "type": "personne", "nom": d.personnes.get(p, {}).get("nom") or "?",
                          "url": _url_personne(p) if p in d.avec_page else None}
        liens.append({"de": f"p{p}", "a": f"f{i}", "poste": ", ".join(sorted(postes[p]))})
        for v in films:
            noeuds.setdefault(f"f{v}", {"id": f"f{v}", "type": "vu", "nom": d.titre(v), "url": _url_film(v),
                                        "note": d.notes.get(v)})
            liens.append({"de": f"p{p}", "a": f"f{v}"})
    return {"noeuds": list(noeuds.values()), "liens": liens}


def _bloc_graphe(d, i):
    donnees = graphe(d, i) if (i in d.vus or i in d.scores) else None
    if not donnees:
        return ""
    texte = json.dumps(donnees, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    noms = {n["id"]: n["nom"] for n in donnees["noeuds"]}
    films = defaultdict(list)
    for l in donnees["liens"]:
        if not l.get("poste"):
            films[l["de"]].append(noms[l["a"]])
    # Pour les lecteurs d'écran : le schéma dit en phrases.
    liste = "".join(f"<li>{escape(noms[l['de']])} ({escape(l['poste'])}) : {escape(', '.join(films[l['de']]))}</li>"
                    for l in donnees["liens"] if l.get("poste"))
    return (f'<section><h2>Liens avec mes films</h2><div class=graphe><svg aria-hidden=true></svg></div>'
            f'<ul class=lecteur>{liste}</ul>'
            f'<script type="application/json" class=graphe-donnees>{texte}</script></section>')


CARTE_RECOMMANDES = 300  # films à voir ajoutés à la carte, les mieux reliés
CARTE_VOISINS = 5        # liens gardés par film : ses voisins les plus forts


def _liens_films(d, films):
    """({(a, b): poids}, {(a, b): [personnes]}) : deux films sont liés par les personnes qu'ils
    partagent à des postes clés ; une personne de beaucoup de films relie moins, un acteur
    moitié moins qu'un membre de l'équipe."""
    par_personne, acteurs = defaultdict(set), set()
    for i in films:
        for c in d.credits_film[i]:
            if c["cle"]:
                par_personne[c["personne_id"]].add(i)
                if c["poste"] == "Actor":
                    acteurs.add(c["personne_id"])
    poids, communs = defaultdict(float), defaultdict(list)
    for p, fs in par_personne.items():
        if len(fs) < 2 or len(fs) > 60:  # au-delà, un lien qui ne dit plus rien
            continue
        valeur = 1 / math.log2(len(fs) + 1)  # une personne de 40 films relie moins qu'une de 2
        if p in acteurs:
            valeur /= 2  # les familles de films se font surtout derrière la caméra
        fs = sorted(fs)
        for k, a in enumerate(fs):
            for b in fs[k + 1:]:
                poids[a, b] += valeur
                communs[a, b].append(p)
    return poids, communs


def familles(d, voisins_gardes=5, tours=30):
    """{film vu: famille} : propagation d'étiquettes sur le graphe de mes films (chacun garde
    ses voisins les plus forts) ; un film prend l'étiquette qui pèse le plus autour de lui."""
    poids, _ = _liens_films(d, d.vus)
    voisins = defaultdict(list)
    for (a, b), w in poids.items():
        voisins[a].append((w, b))
        voisins[b].append((w, a))
    garde = defaultdict(dict)
    for a, vs in voisins.items():
        for w, b in sorted(vs, reverse=True)[:voisins_gardes]:
            garde[a][b] = garde[b][a] = w
    etiquette = {i: i for i in d.vus}
    for _ in range(tours):
        change = False
        for i in sorted(garde):
            somme = defaultdict(float)
            for j, w in garde[i].items():
                somme[etiquette[j]] += w
            meilleure = max(sorted(somme), key=lambda e: somme[e])
            if somme[meilleure] > somme.get(etiquette[i], 0):
                etiquette[i], change = meilleure, True
        if not change:
            break
    return etiquette


def famille(d, i):
    """La famille d'un film : la sienne s'il est vu, sinon celle qui domine parmi mes films vus
    auxquels ses personnes le relient (None s'il n'est relié à rien)."""
    if i in d.familles:
        return d.familles[i]
    compte = defaultdict(int)
    for *_, p in requetes._principaux(d.liens.get(i, [])):
        for v in _films_cles_vus(d, p)[:GRAPHE_FILMS]:
            compte[d.familles.get(v)] += 1
    compte.pop(None, None)
    return max(sorted(compte), key=lambda f: compte[f]) if compte else None


PAR_FAMILLE = 2  # films au plus par famille dans une rubrique


def varier(d, films, par_famille=PAR_FAMILLE):
    """Garde l'ordre, mais pas plus de par_famille films d'une même famille."""
    vus, garde = defaultdict(int), []
    for i in films:
        f = famille(d, i)
        if f is None or vus[f] < par_famille:
            vus[f] += 1
            garde.append(i)
    return garde


def carte(d):
    """La cartographie de mes films (et des mieux reliés parmi les films à voir) : deux films
    sont liés quand ils partagent des personnes à des postes clés, d'autant plus qu'ils en
    partagent. Chaque film ne garde que ses CARTE_VOISINS liens les plus forts, pour que les
    familles se dessinent au lieu d'une pelote."""
    recommandes = [i for i in sorted(d.scores, key=lambda i: -d.scores[i])
                   if _proposable(d, i)][:CARTE_RECOMMANDES]
    films = list(d.vus) + recommandes
    dans_carte = set(films)
    poids, communs = _liens_films(d, films)
    voisins = defaultdict(list)
    for (a, b), w in poids.items():
        voisins[a].append((w, b))
        voisins[b].append((w, a))
    gardes = set()
    for a, vs in voisins.items():
        for w, b in sorted(vs, reverse=True)[:CARTE_VOISINS]:
            gardes.add((min(a, b), max(a, b)))
    personnes = {}
    def indice(p):
        return personnes.setdefault(p, len(personnes))
    liens = []
    for a, b in sorted(gardes):
        gens = sorted(communs[a, b], key=lambda p: -d.nb_vus.get(p, 0))[:3]
        liens.append([a, b, round(poids[a, b], 2), [indice(p) for p in gens]])
    noeuds = []
    for i in films:
        f = d.films[i]
        noeuds.append({"id": i, "t": d.titre(i), "a": f.get("annee"), "l": f.get("langue"),
                       "g": (f.get("genres") or "").split(",")[0] or None,
                       "n": d.notes.get(i), "v": i in d.vus})
    return {"noeuds": noeuds, "liens": liens,
            "personnes": [d.personnes.get(p, {}).get("nom") or "?" for p in sorted(personnes, key=personnes.get)]}


def page_carte(d):
    return page("Carte", """<h1>La carte de mes films</h1>
<p class=sous-titre>Deux films sont proches quand ils partagent des personnes à des postes clés. La taille suit
ma note ; survoler un film montre ses voisins, le toucher ouvre sa fiche.</p>
<div class=carte-outils>
  <label><input type=checkbox class=carte-reco> Avec les films recommandés</label>
  <label>Couleur <select class=carte-couleur><option value=famille>par famille</option><option value=decennie>par décennie</option>
    <option value=langue>par langue</option><option value=genre>par genre</option></select></label>
  <input type=search class=carte-cherche placeholder="Trouver un film…">
</div>
<div class=carte-zone><div class=carte-etat>Calcul de la carte…</div><div class=carte-info hidden></div></div>
<div class=carte-legende></div>
<script src="/graphology.umd.min.js"></script><script src="/graphology-library.min.js"></script>
<script src="/sigma.min.js"></script><script src="/carte.js?v=""" + _version("carte.js") + """"></script>""")


PROCHES = 5
PROCHES_EN_COMMUN = 2  # personnes en commun au moins : une seule ne fait pas une veine


def _proximites(d):
    """{personne: (poids, [films où elle tient un poste clé])} : de quoi mesurer la proximité de
    deux films par les personnes qu'ils partagent ; calculé une fois."""
    if not hasattr(d, "_par_personne"):
        par = defaultdict(set)
        acteurs = set()
        for p, cs in d.credits_personne.items():
            for c in cs:
                if c["cle"]:
                    par[p].add(c["film_id"])
                    if c["poste"] == "Actor":
                        acteurs.add(p)
        d._par_personne = {p: ((0.5 if p in acteurs else 1) / math.log2(len(fs) + 1), fs) for p, fs in par.items()
                           if len(fs) >= 2}
    return d._par_personne


def films_proches(d, i, nombre=PROCHES):
    """Les films non vus les plus proches de celui-ci : ceux qui partagent le plus de personnes à
    des postes clés (au moins PROCHES_EN_COMMUN ; une personne aux nombreux films relie moins, un
    acteur moitié moins) ; à proximité voisine, mon score départage. Les places restantes vont aux
    films du même auteur (réalisation ou scénario aux deux films). [(film, [personnes en commun])]."""
    par = _proximites(d)
    proximite, communs = defaultdict(float), defaultdict(list)
    for p in {c["personne_id"] for c in d.credits_film[i] if c["cle"]}:
        if p in par:
            poids, films = par[p]
            for j in films:
                if j != i:
                    proximite[j] += poids
                    communs[j].append(p)
    possibles = [j for j in proximite if j not in d.vus and j not in d.refuses
                 and _decouvrable(d, d.films[j], requetes.VOTES_MIN)]
    rang = lambda j: proximite[j] + 0.05 * d.scores.get(j, 0)
    forts = sorted((j for j in possibles if len(communs[j]) >= PROCHES_EN_COMMUN), key=rang, reverse=True)
    # Places restantes : une seule personne en commun, mais l'auteur du film (réalisation, scénario).
    auteurs = {c["personne_id"] for c in d.credits_film[i] if c["poste"] in AUTEURS}
    par_auteur = sorted((j for j in possibles if len(communs[j]) == 1 and communs[j][0] in auteurs
                         and any(c["personne_id"] == communs[j][0] and c["poste"] in AUTEURS for c in d.credits_film[j])),
                        key=rang, reverse=True)
    return [(j, communs[j]) for j in (forts + par_auteur)[:nombre]]


def _bloc_proches(d, i):
    proches = films_proches(d, i)
    if not proches:
        return ""
    tuiles = "".join(
        f'<li class=tuile><a class=visuel href="{_url_film(j)}">{_image(d.films[j].get("affiche"), "w185", "affiche", d.titre(j))}</a>'
        f'<a href="{_url_film(j)}">{escape(d.titre(j))}</a> <span class=annee>{d.films[j].get("annee") or ""}</span>'
        f'<br><span class=poste>avec {", ".join(_lien_personne(d, p) for p in gens[:2])}</span></li>'
        for j, gens in proches)
    return f"<section><h2>Dans la même veine</h2><ul class=\"mosaique proches\">{tuiles}</ul></section>"


def _bloc_momo(articles):
    if not articles:
        return ""
    return ("<section><h2>Dans mes articles</h2><ul class=liste>" + "".join(
        f'<li><a href="feuillet://read/{quote(str(a["id"]), safe="")}">{escape(a["titre"] or "Article")}</a>'
        f'{" <span class=poste>" + escape(a["site"]) + "</span>" if a.get("site") else ""}</li>'
        for a in articles) + "</ul></section>")


def _bloc_chronicart(d, i):
    """La critique de Chronic'art : auteur, date, extrait, et le lien (la page d'origine, et sa
    copie dans la Wayback Machine pour le jour où le site aura disparu)."""
    liste = d.critiques.get(i)
    if not liste:
        return ""
    def une(c):
        signe = " · ".join(escape(x) for x in (c.get("auteur"), _date_fr(c["date"]) if c.get("date") else None) if x)
        liens = (f'<a href="{escape(c["lien"])}" target=_blank rel=noopener>Lire sur Chronic’art</a>'
                 f' · <a href="{escape(c["archive"])}" target=_blank rel=noopener>archive</a>') if c.get("lien") else ""
        return (f'<li><p class=extrait>« {escape(c["extrait"])} »</p>'
                f'<p class=discret>{signe}{" — " + liens if liens else ""}</p></li>')
    titre = "La critique de Chronic’art" if len(liste) == 1 else f"{len(liste)} critiques de Chronic’art"
    return f"<section class=chronicart><h2>{titre}</h2><ul class=liste>{''.join(une(c) for c in liste)}</ul></section>"


def _bloc_plumes(d):
    """Les critiques de Chronic'art qui ont écrit sur le plus de mes films vus."""
    gens = critiques_chronicart.plumes(d.critiques, d.vus)[:PROFIL_PLUMES]
    if not gens:
        return ""
    lignes = "".join(
        f"<li><b>{escape(auteur)}</b> · {len(films)} de mes films · "
        + ", ".join(_lien_film(d, i) for i in films[:4]) + ("…" if len(films) > 4 else "") + "</li>"
        for auteur, films in gens)
    total = sum(1 for i in d.vus if d.critiques.get(i))
    return (f"<section><h2>Les plumes de Chronic’art</h2><p class=sous-titre>{total} de mes films vus ont leur "
            f"critique dans l’archive de Chronic’art. Ceux qui en ont écrit le plus :</p>"
            f"<ul class=liste>{lignes}</ul></section>")


def _etoiles(d, i):
    """Note sur 5 par demi-étoiles : dix zones de clic sur une rangée d'étoiles (voir kino.js)."""
    note = d.notes.get(i)
    zones = "".join(f'<button data-note="{n / 2:g}" aria-label="{n / 2:g} sur 5"></button>' for n in range(1, 11))
    return (f'<div class=noter data-film="{i}" data-titre="{escape(d.titre(i))}" data-note="{note or ""}">'
            f'<span class=etoiles style="--note:{note or 0}"><span class=zones>{zones}</span></span>'
            f' <span class=etat>{f"{note:g}/5" if note else "Pas encore noté"}</span></div>')


def entete_film(d, i, plex=True):
    """Le début de la fiche, repris sous les affiches des rubriques : « Réalisé par… », année,
    durée et pays, où le voir (en salles, iTunes, Plex si `plex`), puis prix et revues."""
    f = d.films[i]
    infos = " · ".join(str(x) for x in (
        f.get("annee"), _duree(f["duree"]) if f.get("duree") else None, f.get("pays")) if x)
    realisateurs = [c["personne_id"] for c in sorted(d.credits_film[i], key=lambda c: c["ordre"] or 0)
                    if c["poste"] == "Director"]
    noms = [_lien_personne(d, p) for p in realisateurs]
    realise = (f"<p class=realise>Réalisé par {', '.join(noms[:-1]) + ' et ' if len(noms) > 1 else ''}{noms[-1]}</p>"
               if noms else "")
    ou = ""
    if f.get("a_l_affiche"):
        ou += f'<p class=en-salle><a class=seances href="{escape(_url_seances(f))}" target=_blank rel=noopener>En salles</a></p>'
    if f.get("itunes"):
        ou += (f'<p class=en-salle><a class=seances href="{escape(f["itunes"])}" target=_blank rel=noopener>'
               'Sur iTunes</a></p>')
    if f.get("dans_plex") and plex:
        ou += "<p class=plex>Disponible sur Plex</p>"
    distinctions = _distinctions(f)
    return (f"{realise}<p class=fiche-infos>{escape(infos)}</p>{ou}"
            + (f"<div class=distinctions>{distinctions}</div>" if distinctions else ""))


def page_film(d, i):
    f = d.films[i]
    original = (f"<p class=original>{escape(f['titre_original'])}</p>"
                if f.get("titre_original") and f["titre_original"] != f["titre"] else "")
    vu = ""
    if i in d.vus:
        dates = [_date_fr(x) for x in d.visionnages[i] if x]
        vu = f"<p class=vu-le>Vu{' le ' + ', '.join(dates) if dates else ', date inconnue'}</p>" + _etoiles(d, i)
    else:
        vu = (f'<div class=marquer data-film="{i}" data-titre="{escape(f["titre"])}">'
              '<button data-date=aujourdhui>Vu aujourd\'hui</button> <button>Vu, date inconnue</button>'
              '<span class=erreur hidden>Pas enregistré : le serveur ne répond pas.</span></div>')
    if i not in d.vus:
        vu += (f'<p class=refus><button class=interesse-fiche data-film="{i}" '
               f'data-marque="{"oui" if i in d.interesses else ""}">'
               f'{"Dans mes envies · retirer" if i in d.interesses else "M’intéresse"}</button> '
               f'<button class=pas-pour-moi-fiche data-film="{i}" '
               f'data-ecarte="{"oui" if i in d.refuses else ""}">'
               f'{"Écarté de mes recommandations · annuler" if i in d.refuses else "Pas pour moi"}</button></p>')
    # Vu ou pas : on peut vouloir le (re)voir. Caché tant que le serveur n'a pas dit à Seerr ce
    # qu'il en est (voir kino.js).
    seerr = ("" if f.get("dans_plex") else
             f'<div class=seerr data-film="{i}" hidden><button>Demander dans Seerr</button> <span class=etat></span></div>')
    saga = ""
    if d.sagas.get(i):
        volets = sorted(d.sagas[i] | {i}, key=lambda x: d.films.get(x, {}).get("date_sortie") or "")
        saga = (f"<p class=saga>{escape(f.get('saga') or 'Saga')} : "
                + " · ".join(_lien_film(d, v) if v != i else f"<b>{escape(d.titre(v))}</b>" for v in volets)
                + "</p>")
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
        replies.append(f"<h3 class=travail>{DEPARTEMENTS_FR.get(dep, dep)} ({len(gens)})</h3><ul class=colonnes>{noms}</ul>")
    if replies:
        total = sum(len(g) for g in reste.values())
        replies = [f"<details class=generique-complet><summary>Tout le générique ({total} personne{"s" if total > 1 else ""})</summary>"
                   + "".join(replies) + "</details>"]
    # Dans mes articles (Momo) : les articles qui recommandent ou citent le film (avec la phrase), puis ceux qui lui sont consacrés.
    articles = list(d.lus.get(i) or [])
    deja = {a["id"] for a in articles}
    articles += [a for a in d.momo_films.get(i) or [] if a["id"] not in deja]
    momo = ("<section><h2>Dans mes articles</h2><ul class=liste>" + "".join(
        f'<li><a href="feuillet://read/{quote(str(a["id"]), safe="")}">{escape(a["titre"] or "Article")}</a>'
        f'{" <span class=poste>" + escape(a["site"]) + "</span>" if a.get("site") else ""}'
        f'{"<br><span class=discret>« " + escape(a["phrase"]) + " »</span>" if a.get("phrase") else ""}</li>'
        for a in articles) + "</ul></section>") if articles else ""
    bande = ""
    if f.get("bande_annonce"):
        cle = escape(f["bande_annonce"])
        # Le lecteur ne se charge qu'au clic, dans une fenêtre (voir kino.js) : YouTube pèse lourd.
        bande = f'<button class=bouton-bande data-video="{cle}" data-titre="{escape(f["titre"])}">▶ Bande-annonce</button>'
    partiel = ("" if f.get("complet") else
               "<p class=discret>Générique partiel : seules figurent les personnes reliées à mes films.</p>")
    corps = f"""<section class=entete>
  <div class=colonne-affiche><div class="tirage{' vu' if i in d.vus else ''}">{_image(f.get('affiche'), 'w500', 'grande-affiche', f['titre'])}{MARQUE_VU}</div>{bande}</div>
  <div><h1>{escape(f['titre'])}</h1>{original}{entete_film(d, i)}
  <p class=synopsis>{escape(f.get('synopsis') or '')}</p>
  {saga}</div>
</section>
{momo}
{_bloc_chronicart(d, i)}
<section><h2>Générique</h2>{partiel}<div class=postes-cles>{''.join(blocs)}</div>{''.join(replies)}</section>
{_bloc_graphe(d, i)}
{_bloc_proches(d, i)}
<section class=actions>{vu}{seerr}</section>"""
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


BIO_PHRASES = 5
# Fin de phrase : un point (ou ! ? …) suivi d'une majuscule, sauf après une initiale (« J. R. R. »)
# ou une abréviation courante.
_FIN_PHRASE = re.compile(r"(?<![\s.][A-Z])(?<!\bM)(?<!\bSt)(?<!\bDr)(?<!\bJr)(?<!\bSr)(?<!\bMr)([.!?…»])\s+(?=[«\"A-ZÀ-ÖØ-Þ0-9])")


def _bio(texte, source):
    """Les BIO_PHRASES premières phrases, puis « Lire la suite » qui déploie le reste (voir kino.js)."""
    coupures = [m.end(1) for m in _FIN_PHRASE.finditer(texte)]  # les espaces et sauts de ligne vont à la suite
    if len(coupures) < BIO_PHRASES:
        return f"<div class=bio><p>{escape(texte)}</p>{source}</div>"
    k = coupures[BIO_PHRASES - 1]
    return (f"<div class=bio><p>{escape(texte[:k])}<span class=bio-suite hidden>{escape(texte[k:])}</span></p>"
            f"<button class=lire-suite aria-expanded=false>Lire la suite</button>{source}</div>")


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

    def tuile(i):
        f = d.films[i]
        return (f'<li class=tuile><a class=visuel href="{_url_film(i)}">{_image(f.get("affiche"), "w185", "affiche", d.titre(i))}</a>'
                f'<a href="{_url_film(i)}">{escape(d.titre(i))}</a> <span class=annee>{f.get("annee") or ""}</span>'
                f'<br><span class=poste>{escape(", ".join(sorted(par_film[i])))}</span>'
                f'{"<br><span class=plex>Disponible sur Plex</span>" if f.get("dans_plex") else ""}</li>')

    def liste(titre, films):
        if not films:
            return ""
        groupes = _par_travail(films, departements, pers.get("metier"))
        if len(groupes) == 1:
            return f"<section><h2>{titre}</h2><ul class=mosaique>{''.join(tuile(i) for i in films)}</ul></section>"
        return f"<section><h2>{titre}</h2>" + "".join(
            f"<h3 class=travail>{escape(DEPARTEMENTS_FR.get(dep, dep))} <span class=compteur>{len(fs)}</span></h3>"
            f"<ul class=mosaique>{''.join(tuile(i) for i in fs)}</ul>" for dep, fs in groupes) + "</section>"

    total = (f"Vus {len(vus)} sur {len(vus) + len(manquants)}" if pers.get("filmographie")
             else f"{len(vus)} de mes films (filmographie non chargée)")
    naissance = " · ".join(x for x in (pers.get("naissance"), pers.get("lieu")) if x)
    source = (f'<p class=discret>Source : <a href="{escape(pers["bio_source"])}">Wikipédia</a></p>'
              if pers.get("bio_source") else "")
    bio = _bio(pers["biographie"], source) if pers.get("biographie") else ""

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
{liste("Mes films", vus)}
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
                        f"{f' · {n} de mes films' if n else ''}", _sans_accents(pers.get("nom"))]))
    return [e for *_, e in sorted(entrees, key=lambda e: e[:2])]


# --- Génération ----------------------------------------------------------------------

def generer(con, dossier, jour=None, momo=None, notes=None, pas_vus=None, refuses=None, lus=None, interesses=None,
            critiques=None):
    """Écrit le site complet dans `dossier`, remplacé en entier. Renvoie le nombre de pages.
    `momo` : ({film: articles de Momo}, {personne: articles de Momo}) ; `notes` : {film: note sur 5} ;
    `critiques` : {film: critiques Chronic'art archivées}."""
    jour = jour or date.today().isoformat()
    d = Donnees(con, jour, momo, notes, pas_vus, refuses, lus, interesses, critiques)
    dossier = Path(dossier)
    provisoire = dossier.with_name(dossier.name + ".nouveau")
    shutil.rmtree(provisoire, ignore_errors=True)
    (provisoire / "film").mkdir(parents=True)
    (provisoire / "personne").mkdir()
    for fichier in STATIQUE.iterdir():
        shutil.copy(fichier, provisoire / fichier.name)
    (provisoire / "rubrique").mkdir()
    for plex, nom in ((True, "index.html"), (False, "a-decouvrir.html")):
        rubriques = fil(d, jour, plex)
        (provisoire / nom).write_text(page_accueil(d, jour, plex, rubriques), encoding="utf-8")
        for titre, sous_titre, _, forme, complet in rubriques:
            (provisoire / _url_rubrique(titre, plex).lstrip("/")).write_text(
                page_rubrique(d, titre, sous_titre, forme, complet, plex), encoding="utf-8")
    (provisoire / "a-voir.html").write_text(page_a_voir(d), encoding="utf-8")
    (provisoire / "completer.html").write_text(page_completer(d), encoding="utf-8")
    (provisoire / "envies.html").write_text(page_envies(d), encoding="utf-8")
    (provisoire / "historique.html").write_text(page_historique(d), encoding="utf-8")
    (provisoire / "a-noter.html").write_text(page_a_noter(d), encoding="utf-8")
    (provisoire / "profil.html").write_text(page_profil(d), encoding="utf-8")
    (provisoire / "carte.html").write_text(page_carte(d), encoding="utf-8")
    from . import apropos  # importe site : pas au niveau du module
    (provisoire / "a-propos.html").write_text(apropos.page(d), encoding="utf-8")
    from . import gouts
    (provisoire / "gouts.html").write_text(gouts.page(d), encoding="utf-8")
    (provisoire / "carte.json").write_text(json.dumps(carte(d), ensure_ascii=False, separators=(",", ":")),
                                           encoding="utf-8")
    for i in d.films:
        (provisoire / "film" / f"{i}.html").write_text(page_film(d, i), encoding="utf-8")
    for p in d.avec_page:
        (provisoire / "personne" / f"{p}.html").write_text(page_personne(d, p), encoding="utf-8")
    (provisoire / "recherche.json").write_text(
        json.dumps(index_recherche(d), ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    shutil.rmtree(dossier, ignore_errors=True)
    provisoire.rename(dossier)
    return 9 + len(d.films) + len(d.avec_page)
