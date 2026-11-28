"""Rattacher chaque critique Chronic'art à son film dans TMDB.

Indices, par ordre de poids :
1. le titre de la critique (« Titre français (Titre original) ») face aux titres TMDB ;
2. le nom du réalisateur (et des premiers rôles) cité dans le texte de la critique ;
3. l'année : une critique paraît d'habitude l'année de la sortie française ou juste après.
Un film sorti nettement après la critique est écarté.
"""

import json
import re
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path

CANDIDATS_VERIFIES = 6


def normaliser(texte):
    texte = unicodedata.normalize("NFKD", texte or "")
    texte = "".join(c for c in texte if not unicodedata.combining(c)).lower()   # accents ôtés, apostrophes gardées
    texte = texte.replace("&", " et ")
    return re.sub(r"[^a-z0-9]+", " ", texte).strip()


def titres_de(titre):
    """« La Somme de toutes les peurs (The Sum of all fears) » → les deux titres."""
    titre = re.sub(r"\s*(…|\.\.\.)\s*$", "", titre).strip()
    titres = [titre]
    m = re.match(r"^(.*?)\s*\(([^()]+)\)\s*$", titre)
    if m and m.group(1):
        # « Titre (Original) », mais aussi « Louise (Take II) » : on garde le titre entier.
        titres = [m.group(1).strip(), m.group(2).strip(), titre]
    # « La Sentinelle / La Vie des morts » : plusieurs films dans un article.
    titres = [morceau.strip() for t in titres for morceau in ([t] + (t.split(" / ") if " / " in t else []))]
    # « Les Contes de l'âge d'or » que TMDB appelle « Contes de l'âge d'or ».
    # Seulement pour le titre principal, pour ne pas multiplier les recherches.
    if re.match(r"^(les|le|la|l['’]|the|a|an)\b\s*\S", titres[0], flags=re.I):
        titres.append(re.sub(r"^(les|le|la|l['’]|the|a|an)\s*", "", titres[0], flags=re.I))
    uniques = []
    for t in titres:
        if normaliser(t) and normaliser(t) not in [normaliser(u) for u in uniques]:
            uniques.append(t)
    return uniques


def recherches_de(critique):
    """(titre, année ou None) : sans année, puis l'année de la critique et la précédente,
    pour les titres courants dont le bon film n'est pas parmi les plus populaires."""
    annee = _annee(critique.get("date"))
    demandes = []
    for t in titres_de(critique["titre"]):
        demandes.append((t, None))
        if annee:
            demandes += [(t, annee), (t, annee - 1)]
    return demandes


def ressemblance(a, b):
    a, b = normaliser(a), normaliser(b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return SequenceMatcher(None, a, b).ratio()


def _annee(date):
    return int(date[:4]) if date and date[:4].isdigit() else None


def score_titre(titres, film):
    noms = [film.get("title"), film.get("original_title")]
    return max(ressemblance(t, n) for t in titres for n in noms if n)


def score_annee(annee_critique, annee_film):
    if not annee_critique or not annee_film:
        return -0.1
    ecart = annee_critique - annee_film
    if ecart < -1:
        return -1.0          # film sorti après la critique : impossible
    if ecart <= 1:
        return 0.3
    if ecart <= 3:
        return 0.1
    return 0.0               # ressortie, DVD, rétrospective : possible, sans bonus


def noms_cites(film, texte_normalise):
    """Réalisateurs et premiers rôles dont le nom de famille apparaît dans le texte."""
    credits = film.get("credits") or {}
    gens = [(c.get("name"), "réalisation") for c in credits.get("crew") or [] if c.get("job") == "Director"]
    gens += [(c.get("name"), "interprétation") for c in (credits.get("cast") or [])[:4]]
    trouves = []
    for nom, poste in gens:
        mots = normaliser(nom).split()
        if not mots:
            continue
        famille = mots[-1]
        if len(famille) >= 4 and re.search(rf"\b{re.escape(famille)}\b", texte_normalise):
            trouves.append((nom, poste))
    return trouves


def rattacher_une(critique, recherche, details):
    """recherche(titre, année) → résultats TMDB ; details(id) → film avec credits."""
    titres = titres_de(critique["titre"])
    annee = _annee(critique.get("date"))
    candidats = {}
    for t, a in recherches_de(critique):
        for f in recherche(t, a) or []:
            if not f.get("adult"):
                candidats.setdefault(f["id"], f)
    if not candidats:
        return {"id": critique["id"], "titre_critique": critique["titre"], "tmdb": None,
                "confiance": "aucun", "autres": []}

    def prescore(f):
        return score_titre(titres, f) + score_annee(annee, _annee(f.get("release_date")))
    classes = sorted(candidats.values(), key=prescore, reverse=True)[:CANDIDATS_VERIFIES]

    texte = normaliser(critique.get("texte", ""))
    notes = []
    for f in classes:
        complet = details(f["id"]) or f
        cites = noms_cites(complet, texte)
        realisateur = any(p == "réalisation" for _, p in cites)
        score = prescore(f) + (0.6 if realisateur else 0) + (0.15 if any(p == "interprétation" for _, p in cites) else 0)
        notes.append((score, f, cites, realisateur))
    notes.sort(key=lambda n: n[0], reverse=True)
    score, f, cites, realisateur = notes[0]
    ecart = score - notes[1][0] if len(notes) > 1 else 1.0
    titre_ok = score_titre(titres, f)
    titre_second = score_titre(titres, notes[1][1]) if len(notes) > 1 else 0.0
    annee_ok = score_annee(annee, _annee(f.get("release_date"))) > 0

    if score < 0.5 or titre_ok < 0.5:
        confiance = "à vérifier"
    elif realisateur and titre_ok >= 0.85:
        confiance = "sûr"
    elif titre_ok >= 0.85 and annee_ok and (ecart >= 0.3 or titre_ok - titre_second >= 0.15):
        confiance = "probable"
    elif realisateur or ecart >= 0.3:
        confiance = "probable"
    else:
        confiance = "à vérifier"
    return {
        "id": critique["id"], "titre_critique": critique["titre"],
        "tmdb": f["id"], "titre_tmdb": f.get("title"), "titre_original": f.get("original_title"),
        "annee_film": _annee(f.get("release_date")), "confiance": confiance,
        "score": round(score, 2), "ecart": round(ecart, 2),
        "indices": [f"{n} ({p})" for n, p in cites],
        "autres": [{"tmdb": n[1]["id"], "titre": n[1].get("title"),
                    "annee": _annee(n[1].get("release_date")), "score": round(n[0], 2)} for n in notes[1:3]],
    }


def lire_critiques(chemin):
    """Une critique par ligne. On coupe sur « \\n » seulement : splitlines() couperait
    aussi sur U+2028 et ses cousins, que les textes du site contiennent."""
    with open(chemin, encoding="utf-8", newline="") as f:
        return [json.loads(l) for l in f.read().split("\n") if l.strip()]


def rattacher(chemin_critiques, sortie, tmdb, journal=print):
    critiques = lire_critiques(chemin_critiques)
    langue = tmdb.config.langue

    def demande_recherche(titre, annee=None):
        params = {"query": titre, "language": langue, "include_adult": "false"}
        if annee:
            params["year"] = str(annee)
        return ("/search/movie", params)

    # Deux passes en parallèle pour remplir le cache, puis le calcul, sans réseau.
    tmdb.precharger([demande_recherche(t, a) for c in critiques for t, a in recherches_de(c)])
    journal(f"recherches faites ({tmdb.appels} appels)")

    def recherche(titre, annee=None):
        chemin, params = demande_recherche(titre, annee)
        return ((tmdb.obtenir(chemin, **params) or {}).get("results") or [])[:10]

    a_detailler = set()
    for c in critiques:
        rattacher_une(c, recherche, lambda i: a_detailler.add(i) or None)
    tmdb.precharger([tmdb.demande_film(i) for i in a_detailler])
    journal(f"fiches de films chargées ({tmdb.appels} appels)")

    resultats = [rattacher_une(c, recherche, tmdb.film) for c in critiques]
    with open(sortie, "w", encoding="utf-8") as f:
        for r in resultats:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    bilan = {}
    for r in resultats:
        bilan[r["confiance"]] = bilan.get(r["confiance"], 0) + 1
    return resultats, bilan
