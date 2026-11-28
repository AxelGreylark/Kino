"""Les notes de Télérama, lues dans ses listes de critiques par note (« Bravo » = 4 T, « Très bien »
= 3 T…), puis rapprochées des films du catalogue par titre, année et réalisateur. Chaque page lue
est rangée dans le cache, déjà découpée ; seules les premières pages de chaque liste, où arrivent
les nouvelles critiques, sont relues chaque semaine."""

import html
import json
import re
import time
import unicodedata
import urllib.error
import urllib.request
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from .reseau import ErreurReseau
from .tmdb import _sans_accents as _normaliser

LISTE = "https://www.telerama.fr/liste/films/{niveau}/"
# Les listes, de la meilleure note à la pire : (adresse, T). « Bof » et « Hélas » valent 0 et −1.
NIVEAUX = [("4t", 4), ("3t", 3), ("2t", 2), ("1t", 1), ("bof", 0), ("helas", -1)]
LIBELLES = {4: "Bravo", 3: "Très bien", 2: "Bien", 1: "Pas mal", 0: "Bof", -1: "Hélas"}
SUR_10 = {4: 9.0, 3: 7.5, 2: 6.0, 1: 4.5, 0: 3.0, -1: 1.5}
PAGES_FRAICHES = 3      # relues après FRAICHES_JOURS ; les autres après ANCIENNES_JOURS
FRAICHES_JOURS = 7
ANCIENNES_JOURS = 90
PAUSE = 2.0             # secondes entre deux pages téléchargées : on lit lentement
ECART_ANNEES = 2        # l'année de Télérama est souvent celle de la sortie en France
AJOUTER_DES = 3         # les films notés au moins 3 T absents du catalogue y sont cherchés (TMDB)
NAVIGATEUR = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko)"

_CARTE = re.compile(
    r'search__card-content-title-link"[^>]*>\s*(.*?)\s*</a>\s*</h2>\s*'
    r'<span class="search__card-author">(.*?)</span>\s*<span class="search__card-author">\s*(.*?)<img.*?</img>\s*(\d{4})',
    re.S)


def lire_page(texte):
    """[(titre, réalisateur, année)] des films d'une page de liste, et le nombre de pages."""
    films = [(html.unescape(t).strip(), html.unescape(r).strip(), int(a)) for t, r, _, a in _CARTE.findall(texte)]
    pages = [int(n) for n in re.findall(r'/liste/films/[a-z0-9]+/(\d+)/"', texte)]
    return films, max(pages, default=1)


def telecharger(url):
    """La page, ou None si elle n'existe pas (404)."""
    demande = urllib.request.Request(url, headers={"User-Agent": NAVIGATEUR, "Accept": "text/html"})
    try:
        with urllib.request.urlopen(demande, timeout=30) as reponse:
            return reponse.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as erreur:
        if erreur.code == 404:
            return None
        raise ErreurReseau(f"HTTP {erreur.code} sur {url}") from None
    except (urllib.error.URLError, TimeoutError) as erreur:
        raise ErreurReseau(f"{getattr(erreur, 'reason', erreur)} sur {url}") from None


def _page(tmdb, niveau, n, lire, attente):
    """(films, nombre de pages) d'une page, depuis le cache s'il est assez frais."""
    cle = f"telerama:{niveau}:{n}"
    jours = FRAICHES_JOURS if n <= PAGES_FRAICHES else ANCIENNES_JOURS
    limite = (datetime.now(timezone.utc) - timedelta(days=jours)).isoformat()
    ligne = tmdb.con.execute("SELECT corps FROM cache WHERE cle = ? AND date >= ?", (cle, limite)).fetchone()
    if ligne:
        films, pages = json.loads(ligne["corps"])
        return [tuple(f) for f in films], pages
    texte = lire(LISTE.format(niveau=niveau) + (f"{n}/" if n > 1 else ""))
    attente(PAUSE)
    films, pages = lire_page(texte) if texte else ([], 0)
    tmdb._ranger(cle, [films, pages])
    tmdb.con.commit()
    return films, pages


def notes(tmdb, lire=telecharger, attente=time.sleep, journal=print):
    """[(titre, réalisateur, année, T)] de toutes les listes ; un film en double garde sa
    meilleure note (la liste la plus haute qui le cite)."""
    vus, resultat = set(), []
    for niveau, t in NIVEAUX:
        try:
            films, pages = _page(tmdb, niveau, 1, lire, attente)
            for n in range(2, pages + 1):
                films += _page(tmdb, niveau, n, lire, attente)[0]
        except ErreurReseau as erreur:
            journal(f"Télérama injoignable ({LIBELLES[t]}) : {erreur}")
            continue
        if not films:
            journal(f"Télérama : pas de liste « {LIBELLES[t]} » ({niveau})")
        for titre, realisateur, annee in films:
            if (titre, annee) not in vus:
                vus.add((titre, annee))
                resultat.append((titre, realisateur, annee, t))
    return resultat


def _sans_accents(texte):
    return _normaliser(unicodedata.normalize("NFKC", texte or ""))  # « 2ᵉ » comme « 2e »


def _noms(texte):
    return {_sans_accents(n) for n in re.split(r",| et | & ", texte or "") if n.strip()}


def rapprocher(con, critiques, reprises=True):
    """{film: T} : chaque critique rapprochée d'un film du catalogue au même titre (français ou
    original) à ECART_ANNEES près ; s'il y en a plusieurs, celui du même réalisateur ; sinon le même
    titre et le même réalisateur à toute date (reprises, si `reprises`). Jamais sur le seul réalisateur : deux de
    ses films sortis la même année se confondraient. Les autres :
    [(titre, réalisateur, année, T)] pas trouvés."""
    par_titre, realisateurs = defaultdict(list), defaultdict(set)
    for l in con.execute("SELECT tmdb_id, titre, titre_original, annee FROM film WHERE annee IS NOT NULL"):
        for t in {_sans_accents(l["titre"]), _sans_accents(l["titre_original"])} - {""}:
            par_titre[t].append((l["tmdb_id"], l["annee"]))
    for l in con.execute("""SELECT c.film_id, p.nom FROM credit c JOIN personne p ON p.tmdb_id = c.personne_id
                            WHERE c.poste = 'Director'"""):
        realisateurs[l["film_id"]].add(_sans_accents(l["nom"]))

    trouves, manques = {}, []
    for titre, realisateur, annee, t in critiques:
        noms = _noms(realisateur)
        meme_titre = par_titre.get(_sans_accents(titre), [])
        candidats = [i for i, a in meme_titre if abs(a - annee) <= ECART_ANNEES]
        if len(candidats) > 1:
            candidats = [i for i in candidats if realisateurs[i] & noms] or candidats
        if not candidats and reprises:  # ressorti en salle des années plus tard : le même titre, le même réalisateur
            candidats = [i for i, _ in meme_titre if realisateurs[i] & noms]
        if len(set(candidats)) == 1:
            i = candidats[0]
            trouves[i] = max(trouves[i], t) if i in trouves else t
        else:
            manques.append((titre, realisateur, annee, t))
    return trouves, manques


def _recherche(tmdb, titre):
    return "/search/movie", {"query": titre, "language": tmdb.config.langue or "fr-FR"}


def _resultats(tmdb, critique):
    titre, _, annee, _ = critique
    chemin, params = _recherche(tmdb, titre)
    resultats = (tmdb.obtenir(chemin, **params) or {}).get("results") or []
    return resultats, [f["id"] for f in resultats
                       if abs(int((f.get("release_date") or "0")[:4] or 0) - annee) <= ECART_ANNEES][:3]


def chercher_tous(tmdb, critiques):
    """{critique: identifiant TMDB} des critiques retrouvées par chercher ; recherches et fiches
    téléchargées en parallèle d'abord."""
    tmdb.precharger([_recherche(tmdb, c[0]) for c in critiques])
    tmdb.precharger([tmdb.demande_film(i) for c in critiques for i in _resultats(tmdb, c)[1]])
    return {c: i for c in critiques if (i := chercher(tmdb, c))}


def chercher(tmdb, critique):
    """L'identifiant TMDB d'un film noté absent du catalogue : recherche par titre, puis le
    réalisateur de la fiche doit être le bon. None dans le doute."""
    titre, realisateur, annee, _ = critique
    noms = _noms(realisateur)
    resultats, proches = _resultats(tmdb, critique)
    for i in proches:
        fiche = tmdb.film(i) or {}
        equipe = (fiche.get("credits") or {}).get("crew") or []
        if any(c.get("job") == "Director" and _sans_accents(c.get("name")) in noms for c in equipe):
            return i
    # Nom du réalisateur écrit autrement (Zvyagintsev, Zviaguintsev) : un seul film au titre exact.
    exacts = [f["id"] for f in resultats if _sans_accents(titre) in (_sans_accents(f.get("title")),
              _sans_accents(f.get("original_title"))) and abs(int((f.get("release_date") or "0")[:4] or 0) - annee) <= 1]
    return exacts[0] if len(exacts) == 1 else None
