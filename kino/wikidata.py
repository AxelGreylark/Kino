"""Box-office, budget et notes des critiques (Rotten Tomatoes, Metacritic) tirés de Wikidata,
retrouvés par l'identifiant TMDB des films (propriété P4947). Gratuit et sans jeton."""

import json
import re
import time
import urllib.error
import urllib.request
from urllib.parse import urlencode

from .reseau import AGENT, ErreurReseau
from .wikipedia import par_lots

SPARQL = "https://query.wikidata.org/sparql?"
# Films assez vus pour qu'on s'intéresse à leurs chiffres.
VOTES_MIN = 500
ROTTEN, METACRITIC, DOLLAR = "Q105584", "Q150248", "Q4917"

REQUETE = """SELECT ?tmdb (MAX(?bo) AS ?box_office) (MAX(?bu) AS ?budget)
  (GROUP_CONCAT(DISTINCT CONCAT(STRAFTER(STR(?par), "entity/"), "=", ?note); separator="|") AS ?notes) WHERE {
  VALUES ?tmdb { %s }
  ?film wdt:P4947 ?tmdb .
  OPTIONAL { ?film p:P2142/psv:P2142 [ wikibase:quantityAmount ?bo ; wikibase:quantityUnit wd:%s ] }
  OPTIONAL { ?film p:P2130/psv:P2130 [ wikibase:quantityAmount ?bu ; wikibase:quantityUnit wd:%s ] }
  OPTIONAL { ?film p:P444 ?st . ?st ps:P444 ?note ; pq:P447 ?par . FILTER(?par IN (wd:%s, wd:%s)) }
} GROUP BY ?tmdb"""


def _entier(valeur):
    try:
        return int(float(valeur))
    except (TypeError, ValueError):
        return None


def lire_notes(texte):
    """« Q105584=87%|Q105584=8.1/10|Q150248=71/100 » → (87, 71) ; None quand absent."""
    rotten = metacritic = None
    for morceau in (texte or "").split("|"):
        par, _, note = morceau.partition("=")
        if par == ROTTEN and (m := re.fullmatch(r"\s*(\d+)\s*%\s*", note)):
            rotten = int(m.group(1))
        elif par == METACRITIC and (m := re.fullmatch(r"\s*(\d+)\s*/\s*100\s*", note)):
            metacritic = int(m.group(1))
    return rotten, metacritic


def interroger(requete, essais=4, attente=time.sleep):
    """Une requête SPARQL, en POST. Le service limite le temps de calcul par client : on
    respecte le délai qu'il demande (Retry-After), même long, et on souffle entre deux lots."""
    demande = urllib.request.Request(SPARQL.rstrip("?"), urlencode({"query": requete}).encode(), {
        "User-Agent": AGENT, "Accept": "application/sparql-results+json",
        "Content-Type": "application/x-www-form-urlencoded"})
    for essai in range(essais):
        try:
            with urllib.request.urlopen(demande, timeout=90) as reponse:
                corps = json.load(reponse)
            attente(1)
            return corps
        except urllib.error.HTTPError as erreur:
            if erreur.code != 429 and erreur.code < 500:
                raise ErreurReseau(f"Wikidata : HTTP {erreur.code}") from None
            try:
                pause = float(erreur.headers.get("Retry-After") or 30)
            except ValueError:
                pause = 30
        except (urllib.error.URLError, TimeoutError):
            pause = 30
        attente(min(pause, 300))
    raise ErreurReseau(f"Wikidata ne répond pas après {essais} essais")


def chiffres(con, tmdb, journal=print):
    """Remplit box_office, budget, rotten et metacritic des films à au moins VOTES_MIN votes."""
    films = [str(i) for (i,) in con.execute("SELECT tmdb_id FROM film WHERE votes >= ?", (VOTES_MIN,))]

    def telecharger(lot):
        valeurs = " ".join(f'"{i}"' for i in lot)
        corps = interroger(REQUETE % (valeurs, DOLLAR, DOLLAR, ROTTEN, METACRITIC)) or {}
        trouves = {}
        for b in (corps.get("results") or {}).get("bindings") or []:
            v = {k: x.get("value") for k, x in b.items()}
            trouves[v["tmdb"]] = [_entier(v.get("box_office")), _entier(v.get("budget")), *lire_notes(v.get("notes"))]
        return trouves
    try:
        resultats = par_lots(tmdb, {i: f"wikidata-film:{i}" for i in films}, 50, telecharger)
    except ErreurReseau as erreur:
        journal(f"Wikidata injoignable, box-office et critiques laissés de côté : {erreur}")
        return
    con.executemany("UPDATE film SET box_office = ?, budget = ?, rotten = ?, metacritic = ? WHERE tmdb_id = ?",
                    [(*v, int(i)) for i, v in resultats.items() if v])


ALLOCINE = """SELECT ?tmdb ?allocine WHERE {
  VALUES ?tmdb { %s }
  ?film wdt:P4947 ?tmdb ; wdt:P1265 ?allocine .
}"""


def allocine(con, tmdb, journal=print):
    """Identifiant AlloCiné des films en salle, pour le lien vers leurs séances."""
    films = [str(i) for (i,) in con.execute("SELECT tmdb_id FROM film WHERE a_l_affiche = 1")]

    def telecharger(lot):
        corps = interroger(ALLOCINE % " ".join(f'"{i}"' for i in lot)) or {}
        return {b["tmdb"]["value"]: b["allocine"]["value"] for b in (corps.get("results") or {}).get("bindings") or []}
    try:
        identifiants = par_lots(tmdb, {i: f"allocine:{i}" for i in films}, 100, telecharger)
    except ErreurReseau as erreur:
        journal(f"Wikidata injoignable, séances sans identifiant AlloCiné : {erreur}")
        return
    con.executemany("UPDATE film SET allocine = ? WHERE tmdb_id = ?",
                    [(a, int(i)) for i, a in identifiants.items() if a])


# Prix de festival retenus (pas les Oscars ni les prix de la critique), identifiants Wikidata
# vérifiés sur les lauréats : {Q: (libellé, poids)}. Le poids s'ajoute au score des films.
PRIX = {
    "Q179808": ("Palme d'or", 3.5), "Q209459": ("Lion d'or", 3.5), "Q154590": ("Ours d'or", 3.5),
    "Q844804": ("Grand Prix de Cannes", 2.5), "Q944480": ("Grand Prix du jury de Venise", 2.5),
    "Q664212": ("Grand Prix du jury de Berlin", 2.5),
    "Q164200": ("Prix du jury de Cannes", 2.0), "Q510175": ("Prix de la mise en scène de Cannes", 2.0),
    "Q775091": ("Caméra d'or", 2.0), "Q1337827": ("Lion d'argent", 2.0),
    "Q706031": ("Ours d'argent de la mise en scène", 2.0), "Q1700510": ("Léopard d'or", 2.0),
    "Q775086": ("Coquille d'or", 2.0), "Q30327044": ("Cristal d'Annecy", 2.0),
    "Q17354954": ("Prix Un certain regard", 1.5), "Q321207": ("Prix Alfred-Bauer", 1.5),
    "Q2366088": ("Grand prix du jury de Sundance", 1.5), "Q39087364": ("Prix du public de Toronto", 1.0),
}
POIDS_PRIX = dict(PRIX.values())
PRIMES = """SELECT ?tmdb ?prix WHERE { VALUES ?prix { %s } ?film wdt:P166 ?prix ; wdt:P4947 ?tmdb . }"""


def poids_prix(recompenses):
    """Le prix le plus fort compte en entier, chaque prix de plus pour un demi-point."""
    poids = sorted((POIDS_PRIX.get(r, 0) for r in recompenses), reverse=True)
    return poids[0] + 0.5 * (len(poids) - 1) if poids else 0


def primes(tmdb, journal=print):
    """{tmdb: [prix, du plus fort au plus faible]} des films qui ont reçu un des PRIX.
    Une seule requête, gardée en cache."""
    cle = "wikidata-prix-festivals"
    trouve, corps = tmdb._en_cache(cle)
    if not trouve:
        try:
            reponse = interroger(PRIMES % " ".join(f"wd:{q}" for q in PRIX)) or {}
        except ErreurReseau as erreur:
            journal(f"Wikidata injoignable, prix de festival laissés de côté : {erreur}")
            return {}
        corps = {}
        for b in (reponse.get("results") or {}).get("bindings") or []:
            prix = PRIX[b["prix"]["value"].rsplit("/", 1)[-1]][0]
            corps.setdefault(b["tmdb"]["value"], [])
            if prix not in corps[b["tmdb"]["value"]]:
                corps[b["tmdb"]["value"]].append(prix)
        tmdb._ranger(cle, corps)
    return {int(i): sorted(prix, key=lambda p: -POIDS_PRIX[p]) for i, prix in corps.items() if i.isdigit()}


# Sélections en festival (sans prix) : « participant à » ou « présenté dans » une édition du
# festival, ou « nommé pour » son grand prix. {festival: (nom, poids)}.
FESTIVALS = {
    "Q42369": ("Cannes", 1.0), "Q49024": ("Venise", 1.0), "Q130871": ("Berlin", 1.0),
    "Q502053": ("Locarno", 0.5), "Q622423": ("San Sebastián", 0.5), "Q189887": ("Sundance", 0.5),
    "Q390018": ("Toronto", 0.5), "Q1408677": ("Annecy", 0.5),
}
GRANDS_PRIX = {"Q179808": "Q42369", "Q209459": "Q49024", "Q154590": "Q130871", "Q1700510": "Q502053",
               "Q775086": "Q622423", "Q2366088": "Q189887", "Q30327044": "Q1408677",
               "Q17354954": "Q42369", "Q775091": "Q42369"}
POIDS_SELECTION = dict(FESTIVALS.values())
SELECTIONS = """SELECTION ?tmdb ?fest WHERE {
  { VALUES ?fest { %s } ?ed wdt:P179 ?fest . ?film wdt:P1344|wdt:P5072 ?ed ; wdt:P4947 ?tmdb . }
  UNION
  { VALUES (?prix ?fest) { %s } ?film wdt:P1411 ?prix ; wdt:P4947 ?tmdb . }
}""".replace("SELECTION ", "SELECT ")


def selections(tmdb, journal=print):
    """{tmdb: [festivals où le film a été sélectionné]}. Une seule requête, gardée en cache."""
    cle = "wikidata-selections"
    trouve, corps = tmdb._en_cache(cle)
    if not trouve:
        try:
            reponse = interroger(SELECTIONS % (" ".join(f"wd:{q}" for q in FESTIVALS),
                                               " ".join(f"(wd:{p} wd:{f})" for p, f in GRANDS_PRIX.items()))) or {}
        except ErreurReseau as erreur:
            journal(f"Wikidata injoignable, sélections en festival laissées de côté : {erreur}")
            return {}
        corps = {}
        for b in (reponse.get("results") or {}).get("bindings") or []:
            nom = FESTIVALS[b["fest"]["value"].rsplit("/", 1)[-1]][0]
            noms = corps.setdefault(b["tmdb"]["value"], [])
            if nom not in noms:
                noms.append(nom)
        tmdb._ranger(cle, corps)
    return {int(i): sorted(n, key=lambda f: -POIDS_SELECTION[f]) for i, n in corps.items() if i.isdigit()}


def poids_selection(festivals):
    """La sélection la plus prestigieuse compte, sans cumul."""
    return max((POIDS_SELECTION.get(f, 0) for f in festivals), default=0)
