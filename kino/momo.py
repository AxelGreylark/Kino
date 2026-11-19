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
import unicodedata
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


def _demander(texte, modele, longueur=1500):
    """La réponse JSON du modèle, ou None si elle est illisible."""
    requete = urllib.request.Request(OLLAMA + "/api/generate", json.dumps({
        "model": modele, "prompt": texte, "think": False, "stream": False,
        "options": {"temperature": 0, "num_ctx": 8192, "num_predict": longueur},
    }).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(requete, timeout=300) as r:
        sortie = json.load(r)["response"]
    try:
        return json.loads(re.search(r"\{.*\}", sortie, re.S).group(0))
    except (AttributeError, ValueError):
        return None


# Tri « cinéma ou pas » : l'adresse suffit pour les rubriques cinéma des journaux, Gemma lit le
# titre et le résumé des autres articles.
RUBRIQUES_CINEMA = re.compile(r"lemonde\.fr/cinema/|nytimes\.com/\d{4}/\d\d/\d\d/movies/")

CONSIGNE_CINEMA = """Article : « {titre} » ({site}).
Résumé : {resume}

Cet article parle-t-il de cinéma (un film, un cinéaste, un acteur ou une actrice de cinéma, un festival
de cinéma, l'industrie du cinéma) ? Les séries télé, la musique, les livres, le théâtre, les arts
plastiques ne comptent pas, sauf si l'article porte surtout sur un film.
Réponds en JSON seulement : {{"cinema": true|false, "raison": "quelques mots"}}"""

CONSIGNE_RECOMMANDES = """Voici un article de presse sur le cinéma.

TITRE : « {titre} » ({site})
TEXTE :
{texte}

Relève les films (longs métrages de cinéma, pas les séries) que cet article RECOMMANDE ou ANALYSE
FAVORABLEMENT : le film critiqué positivement, les films que l'auteur conseille, admire ou présente
comme importants. Ne relève pas un film seulement cité en passant, ni un film critiqué négativement.
Pour chacun : son titre tel qu'écrit dans l'article, son année si elle est donnée ou évidente, son
réalisateur s'il est nommé, et une courte phrase de l'article (moins de 25 mots) qui montre l'avis.
Réponds en JSON seulement : {{"films": [{{"titre": "...", "annee": 2024, "realisateur": "...", "phrase": "..."}}]}}
Liste vide si aucun."""


def _normaliser(titre):
    """« L.A. Confidential » et « LA Confidential » se valent : sans accents, ponctuation ni casse."""
    titre = unicodedata.normalize("NFD", (titre or "").casefold())
    return re.sub(r"[^a-z0-9]", "", "".join(c for c in titre if unicodedata.category(c) != "Mn"))


def _retrouver(tmdb, titre, annee):
    """Identifiant TMDB d'un film cité par son titre (et son année), ou None en cas de doute :
    le titre (français ou original) doit correspondre, ponctuation à part ; l'année (à un an près)
    départage les homonymes, puis la notoriété, à condition qu'elle tranche nettement."""
    if not tmdb or not titre:
        return None
    resultats = (tmdb.obtenir("/search/movie", query=titre, language=tmdb.config.langue) or {}).get("results") or []
    cherche = _normaliser(titre)
    memes = [f for f in resultats if cherche and cherche in (_normaliser(f.get("title")), _normaliser(f.get("original_title")))]
    if not memes:
        return None
    # L'année donnée par le modèle est une estimation : elle départage, sans exclure un titre
    # sans concurrent (seul de ce nom, ou de loin le plus connu).
    if isinstance(annee, int):
        proches = [f for f in memes if abs(int((f.get("release_date") or "0")[:4] or 0) - annee) <= 1]
        if proches:
            memes = proches
    memes.sort(key=lambda f: -(f.get("vote_count") or 0))
    if len(memes) > 1 and (memes[1].get("vote_count") or 0) * 5 > (memes[0].get("vote_count") or 0):
        return None  # deux homonymes de notoriété voisine : on ne devine pas
    return memes[0]["id"]


def rapprocher(chemin, tmdb):
    """Refait le rapprochement TMDB des films relevés, sans relire les articles."""
    chemin = Path(chemin)
    avis = json.loads(chemin.read_text(encoding="utf-8"))
    for v in avis.get("lus", {}).values():
        for f in v["films"]:
            f["film"] = _retrouver(tmdb, f.get("titre"), f.get("annee"))
    chemin.write_text(json.dumps(avis, ensure_ascii=False, indent=1), encoding="utf-8")


def lire_le_cinema(index, resumes, avis, modele, tmdb, enregistrer):
    """Trie les articles (cinéma ou pas), puis relève dans les articles de cinéma les films qu'ils
    recommandent, retrouvés sur TMDB. Ne relit que les articles nouveaux."""
    metas = {str(json.loads(m)["id"]): json.loads(m) for (m,) in index.execute("SELECT meta FROM cards")}
    tri = avis.setdefault("cinema", {})
    a_trier = [a for a in metas if a not in tri]
    print(f"Momo, tri cinéma : {len(metas)} articles, {len(a_trier)} à trier")
    for n, a in enumerate(a_trier, 1):
        meta = metas[a]
        if RUBRIQUES_CINEMA.search(meta.get("url") or ""):
            tri[a] = True
        else:
            reponse = _demander(CONSIGNE_CINEMA.format(titre=meta.get("title"), site=meta.get("site"),
                                                       resume=(resumes.get(a) or "")[:700]), modele, 200)
            if reponse is None:
                continue
            tri[a] = bool(reponse.get("cinema"))
        if n % 25 == 0 or n == len(a_trier):
            print(f"  {n}/{len(a_trier)} triés, {sum(tri.values())} de cinéma")
            enregistrer()
    textes = {}
    for meta, texte in index.execute("SELECT meta, text FROM chunks ORDER BY rowid"):
        a = str(json.loads(meta)["id"])
        if tri.get(a):
            textes[a] = textes.get(a, "") + "\n" + texte.split("\n", 1)[-1]  # sans la ligne [titre · site]
    lus = avis.setdefault("lus", {})
    a_lire = [a for a in metas if tri.get(a) and a not in lus]
    print(f"Momo, films recommandés : {sum(tri.values())} articles de cinéma, {len(a_lire)} à lire")
    for n, a in enumerate(a_lire, 1):
        meta = metas[a]
        reponse = _demander(CONSIGNE_RECOMMANDES.format(titre=meta.get("title"), site=meta.get("site"),
                                                        texte=textes.get(a, "")[:9000]), modele)
        if reponse is None or not isinstance(reponse.get("films"), list):
            print(f"  {n}/{len(a_lire)} réponse illisible : {meta.get('title')}")
            continue
        films = [{"film": _retrouver(tmdb, f.get("titre"), f.get("annee")), "titre": f.get("titre"),
                  "annee": f.get("annee"), "phrase": f.get("phrase")}
                 for f in reponse["films"] if isinstance(f, dict) and f.get("titre")]
        lus[a] = {"titre": meta.get("title"), "site": meta.get("site"), "date": meta.get("saved"), "films": films}
        print(f"  {n}/{len(a_lire)} " + (", ".join(f["titre"] + ("" if f["film"] else " (?)") for f in films) or "—")
              + f" ← {meta.get('title')}")
        enregistrer()


def lus_dans_momo(chemin):
    """{film: [{id, titre, site, date, phrase}]} : les films que mes articles de cinéma recommandent."""
    chemin = Path(chemin)
    avis = json.loads(chemin.read_text(encoding="utf-8")) if chemin.is_file() else {}
    par = {}
    for a, v in avis.get("lus", {}).items():
        for f in v["films"]:
            if f.get("film"):
                par.setdefault(f["film"], []).append({"id": a, "titre": v["titre"], "site": v["site"],
                                                      "date": v.get("date"), "phrase": f.get("phrase")})
    return par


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


def relier(con, config, tmdb=None):
    """Met à jour momo.json : juge les articles nouveaux ou dont les candidats ont changé."""
    if not Path(config.momo_index).is_file():
        raise SystemExit(f"Index Momo introuvable : {config.momo_index} (MOMO_INDEX dans .env)")
    index = sqlite3.connect(f"file:{config.momo_index}?mode=ro", uri=True)
    resumes = {str(json.loads(meta)["id"]): carte for meta, carte in index.execute("SELECT meta, card FROM cards")}
    chemin = Path(config.momo)
    connus = json.loads(chemin.read_text(encoding="utf-8")) if chemin.is_file() else {}
    if connus.get("modele") != config.momo_modele:
        connus = {}
    avis = {"modele": config.momo_modele, "films": connus.get("films", {}), "personnes": connus.get("personnes", {}),
            "cinema": connus.get("cinema", {}), "lus": connus.get("lus", {})}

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
    lire_le_cinema(index, resumes, avis, config.momo_modele, tmdb,
                   lambda: chemin.write_text(json.dumps(avis, ensure_ascii=False, indent=1), encoding="utf-8"))
    chemin.write_text(json.dumps(avis, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Momo : {len(lus_dans_momo(chemin))} films recommandés par tes articles de cinéma")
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
