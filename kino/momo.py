"""Articles de Momo consacrés aux films et aux personnes du catalogue, jugés par un modèle
local (Ollama).

La recherche plein texte de l'index Momo propose des articles : pour les films, ceux dont un
passage cite le titre d'un film vu et le nom de son réalisateur ; pour les personnes, ceux
qui citent en entier le nom de quelqu'un qui revient dans mes films à un poste important.
Gemma lit chaque article avec la liste de ce qu'il pourrait traiter (pour un film, aussi les
autres volets de sa saga) et dit seul ce qui en est le sujet. Aucune règle ne corrige son avis.

Les avis sont gardés dans momo.json (personnel, hors catalogue) : un article n'est relu
que si sa liste de candidats change."""

import json
import re
import sqlite3
import time
import urllib.request
from pathlib import Path

from .requetes import poste_fr

OLLAMA = "http://localhost:11434"
# Postes qui valent une rubrique Momo sur la fiche d'une personne (pas les interprètes).
POSTES_MOMO = ("Director", "Screenplay", "Writer", "Story", "Director of Photography", "Editor",
               "Original Music Composer", "Costume Design", "Producer")


def _phrase(texte):
    return '"' + texte.replace('"', " ") + '"'


def _fiches(con):
    """{film: (titre, titre original, année, saga, réalisateurs)} pour tout le catalogue."""
    return {l["tmdb_id"]: (l["titre"], l["titre_original"], l["annee"], l["saga_id"], l["reals"] or "")
            for l in con.execute("""
        SELECT f.tmdb_id, f.titre, f.titre_original, f.annee, f.saga_id, group_concat(p.nom, ', ') reals
        FROM film f LEFT JOIN credit c ON c.film_id = f.tmdb_id AND c.poste = 'Director'
        LEFT JOIN personne p ON p.tmdb_id = c.personne_id GROUP BY f.tmdb_id""")}


def candidats(con, index):
    """{article: (meta, [passages], [films possibles])} : articles dont un passage cite un film vu
    et son réalisateur ; les films possibles sont ceux-là plus les autres volets de leur saga."""
    fiches = _fiches(con)
    sagas = {}
    for i, (*_, saga, _r) in fiches.items():
        if saga:
            sagas.setdefault(saga, []).append(i)
    articles = {}
    for (i,) in con.execute("SELECT DISTINCT film_id FROM visionnage"):
        if i not in fiches:
            continue
        titre, original, _, saga, reals = fiches[i]
        noms = [n.split()[-1] for n in reals.split(", ") if n]
        if not noms:
            continue
        titres = [t for t in dict.fromkeys((titre, original)) if t]
        requete = f"({' OR '.join(map(_phrase, titres))}) AND ({' OR '.join(map(_phrase, noms))})"
        for meta, texte in index.execute(
                "SELECT c.meta, c.text FROM words w JOIN chunks c ON c.rowid = w.rowid WHERE words MATCH ?",
                (requete,)):
            meta = json.loads(meta)
            _, passages, films = articles.setdefault(str(meta["id"]), (meta, [], []))
            if texte not in passages:
                passages.append(texte)
            for j in [i] + sorted(sagas.get(saga, []), key=lambda j: fiches[j][2] or 0):
                if j not in films:
                    films.append(j)
    return articles, fiches


def candidats_personnes(con, index):
    """{article: (meta, [passages], [personnes citées])} pour qui revient dans au moins deux
    films vus à un poste de POSTES_MOMO, cité par son nom complet ; et leurs fiches
    {personne: (nom, postes, quelques films vus)}."""
    trous = ",".join("?" * len(POSTES_MOMO))
    postes, films, noms = {}, {}, {}
    for l in con.execute(f"""
            SELECT p.tmdb_id, p.nom, c.poste, f.tmdb_id film, f.titre, f.annee
            FROM personne p JOIN credit c ON c.personne_id = p.tmdb_id JOIN film f ON f.tmdb_id = c.film_id
            WHERE c.poste IN ({trous}) AND c.film_id IN (SELECT film_id FROM visionnage)
            ORDER BY f.votes DESC""", POSTES_MOMO):
        noms[l["tmdb_id"]] = l["nom"]
        postes.setdefault(l["tmdb_id"], {})[poste_fr(l["poste"])] = None
        films.setdefault(l["tmdb_id"], {})[l["film"]] = f"« {l['titre']} » ({l['annee']})"
    fiches = {i: (noms[i], ", ".join(postes[i]), ", ".join(list(films[i].values())[:3]))
              for i in noms if len(films[i]) >= 2
              and len(noms[i].split()) >= 2}  # un nom seul (« Prince ») ramènerait n'importe quoi
    articles = {}
    for i, (nom, *_) in fiches.items():
        for meta, texte in index.execute(
                "SELECT c.meta, c.text FROM words w JOIN chunks c ON c.rowid = w.rowid WHERE words MATCH ?",
                (_phrase(nom),)):
            meta = json.loads(meta)
            _, passages, gens = articles.setdefault(str(meta["id"]), (meta, [], []))
            if texte not in passages:
                passages.append(texte)
            if i not in gens:
                gens.append(i)
    return articles, fiches


def _entete(meta, resume, passages):
    extraits = "\n---\n".join(p[-1000:] for p in passages[:4])
    return f"""Tu relies les articles d'une bibliothèque de lecture à ce qu'ils traitent.

ARTICLE : « {meta.get('title')} » ({meta.get('site')}, {meta.get('type')}).
Résumé de l'article :
{(resume or '')[:900]}
Passages de l'article :
{extraits}"""


def consigne_personnes(meta, resume, passages, gens, fiches):
    liste = "\n".join(f"- [{i}] {fiches[i][0]} : {fiches[i][1]} ; a fait notamment {fiches[i][2]}" for i in gens)
    return _entete(meta, resume, passages) + f"""

PERSONNES CITÉES (gens de cinéma ; attention aux homonymes qui ne font pas ce métier) :
{liste}

Pour CHACUNE de ces personnes, dis comment l'article la traite :
- "consacré" : cette personne précise est le sujet principal de l'article (portrait, entretien avec elle,
  rétrospective de sa carrière, nécrologie, analyse de son travail).
- "non" : elle n'est que citée, même longuement, dans un article dont le sujet est un film, un autre
  sujet ou une autre personne ; ou bien c'est un homonyme.
Réponds en JSON seulement : {{"personnes": [{{"id": 123, "niveau": "consacré|non", "raison": "une phrase en français"}}]}}"""


def consigne(meta, resume, passages, films, fiches):
    liste = "\n".join(f"- [{i}] « {fiches[i][0]} » ({fiches[i][2]}), titre original « {fiches[i][1]} »,"
                      f" de {fiches[i][4] or '?'}" for i in films)
    return _entete(meta, resume, passages) + f"""

FILMS POSSIBLES (des films distincts, même quand ils portent un nom proche) :
{liste}

Pour CHACUN de ces films, dis comment l'article le traite :
- "consacré" : ce film précis est le sujet principal de l'article (critique, entretien, analyse, making-of de ce film-là).
- "parle" : l'article n'est pas sur ce film, mais lui consacre au moins un vrai paragraphe.
- "non" : ce film n'est que cité en passant, ou pas du tout.
Un article sur toute une saga, sur la carrière d'un cinéaste ou une liste de films n'est consacré à aucun film en particulier.
Réponds en JSON seulement : {{"films": [{{"id": 123, "niveau": "consacré|parle|non", "raison": "une phrase en français"}}]}}"""


def juger(texte, modele):
    """Films que le modèle dit consacrés par l'article, ou None si sa réponse est illisible."""
    requete = urllib.request.Request(OLLAMA + "/api/generate", json.dumps({
        "model": modele, "prompt": texte, "think": False, "stream": False,
        # Plafond de longueur : sans lui, le modèle part parfois en boucle.
        "options": {"temperature": 0, "num_ctx": 8192, "num_predict": 1500},
    }).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(requete, timeout=300) as r:
        sortie = json.load(r)["response"]
    try:
        avis = json.loads(re.search(r"\{.*\}", sortie, re.S).group(0))
        avis = avis.get("films") or avis.get("personnes") or []
    except (AttributeError, ValueError, KeyError, TypeError):
        return None
    return [a["id"] for a in avis if isinstance(a, dict) and a.get("niveau") == "consacré"]


def _lire(nom, articles, decrire, connus, resumes, modele, enregistrer):
    """Garde les avis encore valables de `connus`, fait lire les autres articles ; renvoie les avis."""
    gardes = {a: v for a, v in connus.items() if a in articles and v["candidats"] == articles[a][2]}
    a_lire = [a for a in articles if a not in gardes]
    print(f"Momo, {nom} : {len(articles)} articles, {len(a_lire)} à faire lire par {modele}")
    for n, a in enumerate(a_lire, 1):
        meta, passages, candidats_ = articles[a]
        debut = time.time()
        consacres = juger(decrire(meta, resumes.get(a), passages, candidats_), modele)
        if consacres is None:
            print(f"  {n}/{len(a_lire)} réponse illisible, article laissé pour la prochaine fois : {meta.get('title')}")
            continue
        gardes[a] = {"titre": meta.get("title"), "site": meta.get("site"), "candidats": candidats_,
                     "consacre": [i for i in consacres if i in candidats_]}
        print(f"  {n}/{len(a_lire)} {time.time() - debut:4.1f}s "
              + (", ".join(map(str, gardes[a]["consacre"])) or "—") + f" ← {meta.get('title')}")
        enregistrer(gardes)
    return gardes


def relier(con, config):
    """Met à jour momo.json : juge les articles nouveaux ou dont les candidats ont changé."""
    if not Path(config.momo_index).is_file():
        raise SystemExit(f"Index Momo introuvable : {config.momo_index} (MOMO_INDEX dans .env)")
    index = sqlite3.connect(f"file:{config.momo_index}?mode=ro", uri=True)
    resumes = {str(json.loads(meta)["id"]): carte for meta, carte in index.execute("SELECT meta, card FROM cards")}
    chemin = Path(config.momo)
    connus = json.loads(chemin.read_text(encoding="utf-8")) if chemin.is_file() else {}
    if connus.get("modele") != config.momo_modele:
        connus = {}
    avis = {"modele": config.momo_modele, "films": connus.get("films", {}), "personnes": connus.get("personnes", {})}

    def enregistrer(genre):
        def ecrire(gardes):
            avis[genre] = gardes
            chemin.write_text(json.dumps(avis, ensure_ascii=False, indent=1), encoding="utf-8")
        return ecrire

    articles, fiches = candidats(con, index)
    ecrire = enregistrer("films")
    ecrire(_lire("films", articles, lambda *a: consigne(*a, fiches), avis["films"], resumes,
                 config.momo_modele, ecrire))
    articles, fiches = candidats_personnes(con, index)
    ecrire = enregistrer("personnes")
    ecrire(_lire("personnes", articles, lambda *a: consigne_personnes(*a, fiches), avis["personnes"], resumes,
                 config.momo_modele, ecrire))
    films, personnes = consacres(chemin)
    print(f"Momo : {sum(map(len, films.values()))} articles sur {len(films)} films,"
          f" {sum(map(len, personnes.values()))} sur {len(personnes)} personnes")


def consacres(chemin):
    """({film: articles}, {personne: articles}) d'après momo.json, chaque article {id, titre, site} ;
    vides s'il n'existe pas."""
    chemin = Path(chemin)
    avis = json.loads(chemin.read_text(encoding="utf-8")) if chemin.is_file() else {}
    resultat = []
    for genre in ("films", "personnes"):
        par = {}
        for a, v in avis.get(genre, {}).items():
            for i in v["consacre"]:
                par.setdefault(i, []).append({"id": a, "titre": v["titre"], "site": v["site"]})
        resultat.append(par)
    return tuple(resultat)
