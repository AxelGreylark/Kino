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
