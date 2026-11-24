"""Les questions qu'on pose au catalogue."""

import math
from collections import defaultdict
from datetime import date

POSTES_FR = {
    "Director": "réalisation",
    "Director of Photography": "image",
    "Editor": "montage",
    "Original Music Composer": "musique",
    "Screenplay": "scénario",
    "Writer": "scénario",
    "Story": "histoire",
    "Production Design": "décors",
    "Costume Design": "costumes",
    "Sound Designer": "son",
    "Actor": "interprétation",
}


# Genres TMDB écartés de a-voir : making-of, documentaires promotionnels, téléfilms et épisodes.
GENRES_ECARTES = {99: "documentaire", 10770: "téléfilm"}


# a-voir : seules les personnes les plus présentes d'un film comptent, pour qu'une
# même équipe (réalisateur, compositeur, monteur, chef op…) ne s'additionne pas sans fin.
LIENS_MAX = 3
# Un réalisateur d'un seul de mes films relie quand même ses autres films, si je l'ai aimé (4★ au
# moins) : à demi-poids, son film comptant pour CINEASTE_AIME de film.
CINEASTE_AIME = 0.5
# Une même personne ne porte pas plus de PAR_PERSONNE films de la liste a-voir :
# le reste de sa filmographie est dans sa fiche (commande personne).
PAR_PERSONNE = 3
# En dessous, un film est trop confidentiel pour être proposé (courts, projets d'école…).
VOTES_MIN = 20
# En dessous, en minutes, c'est un court métrage : jamais proposé (durée connue seulement
# pour les films dont la fiche TMDB a été lue).
LONG_METRAGE = 60


# Ce qu'un lien vaut selon le poste tenu sur le film proposé : l'image d'abord,
# la musique moins, les interprètes à peine. Un poste absent ne crée pas de lien.
POIDS_POSTES = {
    "Director": 1.0,
    "Director of Photography": 1.0,
    "Editor": 0.8,
    "Production Design": 0.8,
    "Costume Design": 0.7,
    "Screenplay": 0.8,
    "Writer": 0.8,
    "Story": 0.8,
    "Original Music Composer": 0.5,
    "Actor": 0.2,
}


# Prêter sa voix à un personnage ou habiller un dessin n'est pas le même métier que jouer
# ou costumer devant la caméra : à ces postes, l'animation ne se relie qu'à l'animation.
ANIMATION = 16
POSTES_PAR_NATURE = {"Actor", "Costume Design"}


def est_anime(genres):
    return str(ANIMATION) in (genres or "").split(",")


def relie(poste_vu, anime_vu, poste, anime):
    """Un film vu où la personne tenait poste_vu compte-t-il pour un film où elle tient poste ?"""
    return anime_vu == anime or not ({poste_vu, poste} & POSTES_PAR_NATURE)


# Ce que pèse un film vu selon ma note sur 5 (notes.tsv) ; sans note, 1. Les demi-étoiles
# prennent la valeur du milieu. Un film pas aimé (2★ ou moins) pèse contre : il éloigne des
# autres films de ses personnes au lieu d'y mener.
POIDS_NOTES = {1: -1.0, 2: -0.5, 3: 1.0, 4: 1.2, 5: 1.5}


def poids_note(note):
    if note is None:
        return 1.0
    bas = max(1, min(5, int(note)))
    haut = min(5, bas + 1)
    return POIDS_NOTES[bas] + (POIDS_NOTES[haut] - POIDS_NOTES[bas]) * (min(note, 5) - bas)


def oeuvres_vues(con, notes=None):
    """Mes œuvres où chaque personne tient un poste clé : {personne: [(œuvre, poste, animé, poids)]},
    le poids venant de ma note du film (voir poids_note)."""
    notes = notes or {}
    vues = defaultdict(list)
    for l in con.execute(
            """SELECT c.personne_id, c.poste, vu.oeuvre, vu.film_id, f.genres
               FROM credit c JOIN vu USING (film_id) JOIN film f ON f.tmdb_id = c.film_id
               WHERE c.cle = 1"""):
        vues[l["personne_id"]].append((l["oeuvre"], l["poste"], est_anime(l["genres"]),
                                       poids_note(notes.get(l["film_id"]))))
    return vues


def compter(vues, poste, anime):
    """Combien de ces œuvres vues relient un film, animé ou non, où la personne tient ce poste."""
    return len({o for o, p, a, *_ in vues if relie(p, a, poste, anime)})


def compter_pondere(vues, poste, anime):
    """Comme compter, chaque œuvre pesant selon ma note (la meilleure de ses volets)."""
    poids = {}
    for o, p, a, *w in vues:
        if relie(p, a, poste, anime):
            w = w[0] if w else 1.0
            poids[o] = max(poids[o], w) if o in poids else w
    return sum(poids.values())


def poids_poste(postes):
    """Le poste qui compte le plus parmi ceux d'une personne sur un film."""
    return max(postes, key=lambda p: POIDS_POSTES.get(p, 0))


def _principaux(liens):
    """Les LIENS_MAX liens qui comptent pour un film, les plus forts d'abord.
    liens : [(n, poste, personne)] ou [(n, poste, personne, n pondéré par mes notes)] ;
    renvoie [(valeur, n, poste, personne)]. La valeur suit le compte pondéré quand il existe."""
    valeurs = [(POIDS_POSTES.get(poste, 0) * math.sqrt(m[0] if m else n), n, poste, p)
               for n, poste, p, *m in liens if (m[0] if m else n) > 0]
    return sorted((v for v in valeurs if v[0] > 0), reverse=True)[:LIENS_MAX]


def malus(liens):
    """Ce que retirent les personnes de films que je n'ai pas aimés (compte pondéré négatif),
    sur la même échelle que les liens : poids du poste × racine du compte."""
    return sum(POIDS_POSTES.get(poste, 0) * math.sqrt(-m[0]) for n, poste, p, *m in liens if m and m[0] < 0)


def score(liens):
    """Rendement décroissant : une personne pèse la racine du nombre d'œuvres vues
    avec elle (16 films ne pèsent que 2,8 fois plus que 2), multipliée par le poids
    de son poste ; trois personnes au plus. Moins le malus des personnes de films pas aimés."""
    return sum(v for v, *_ in _principaux(liens)) - malus(liens)


def poste_fr(poste):
    return POSTES_FR.get(poste, poste)


def _principal(texte):
    """Le poste le plus parlant quand une personne en cumule plusieurs sur un film."""
    postes = texte.split(",")
    return min(postes, key=lambda p: list(POSTES_FR).index(p) if p in POSTES_FR else len(POSTES_FR))


def _postes(texte):
    vus = []
    for poste in (texte or "").split(","):
        nom = poste_fr(poste)
        if nom not in vus:
            vus.append(nom)
    return ", ".join(vus)


def stats(con):
    un = lambda sql: con.execute(sql).fetchone()[0]
    return {
        "films vus": un("SELECT COUNT(*) FROM vu"),
        "visionnages": un("SELECT COUNT(*) FROM visionnage"),
        "films connus sans être vus": un(
            "SELECT COUNT(*) FROM film WHERE tmdb_id NOT IN (SELECT film_id FROM vu)"
        ),
        "personnes": un("SELECT COUNT(*) FROM personne"),
        "filmographies complètes": un("SELECT COUNT(*) FROM personne WHERE filmographie = 1"),
        "crédits": un("SELECT COUNT(*) FROM credit"),
    }


def techniciens(con, limite=30, departement=None, poste=None, tous=False):
    """Qui revient le plus derrière la caméra dans mes films vus (une saga compte pour un).
    Postes clés seulement, sauf avec tous=True."""
    filtres, params = ["c.departement != 'Acting'"], []
    if not tous:
        filtres.append("c.cle = 1")
    if departement:
        filtres.append("c.departement = ?")
        params.append(departement)
    if poste:
        filtres.append("c.poste = ?")
        params.append(poste)
    lignes = con.execute(
        f"""SELECT p.tmdb_id, p.nom, COUNT(DISTINCT vu.oeuvre) AS films,
                   GROUP_CONCAT(DISTINCT c.poste) AS postes
            FROM credit c JOIN vu ON vu.film_id = c.film_id JOIN personne p ON p.tmdb_id = c.personne_id
            WHERE {' AND '.join(filtres)}
            GROUP BY p.tmdb_id ORDER BY films DESC, p.nom LIMIT ?""",
        (*params, limite),
    ).fetchall()
    return [
        {"id": l["tmdb_id"], "nom": l["nom"], "films": l["films"],
         "postes": _postes(l["postes"])}
        for l in lignes
    ]


def duos(con, limite=30, minimum=2, avec_distribution=False):
    """Les couples qui reviennent, à des postes clés, dans mes films vus ; sans les
    interprètes, sauf avec avec_distribution=True."""
    acteurs = "" if avec_distribution else "AND a.departement != 'Acting' AND b.departement != 'Acting'"
    lignes = con.execute(
        f"""SELECT a.personne_id AS ida, b.personne_id AS idb, COUNT(DISTINCT vu.oeuvre) AS films,
                   GROUP_CONCAT(DISTINCT a.poste) AS pa, GROUP_CONCAT(DISTINCT b.poste) AS pb
            FROM credit a
            JOIN credit b ON b.film_id = a.film_id AND b.personne_id > a.personne_id
            JOIN vu ON vu.film_id = a.film_id
            WHERE a.cle = 1 AND b.cle = 1 {acteurs}
            GROUP BY ida, idb HAVING films >= ? ORDER BY films DESC LIMIT ?""",
        (minimum, limite),
    ).fetchall()
    resultat = []
    for l in lignes:
        noms = dict(con.execute(
            "SELECT tmdb_id, nom FROM personne WHERE tmdb_id IN (?, ?)", (l["ida"], l["idb"])
        ).fetchall())
        # Films en commun (aux postes clés) sur toute leur carrière, si on connaît les deux filmographies.
        completes = con.execute(
            "SELECT COUNT(*) FROM personne WHERE filmographie = 1 AND tmdb_id IN (?, ?)",
            (l["ida"], l["idb"]),
        ).fetchone()[0] == 2
        communs = con.execute(
            """SELECT COUNT(DISTINCT a.film_id) FROM credit a JOIN credit b USING (film_id)
               WHERE a.personne_id = ? AND b.personne_id = ? AND a.cle = 1 AND b.cle = 1""",
            (l["ida"], l["idb"]),
        ).fetchone()[0] if completes else None
        resultat.append({
            "a": noms[l["ida"]], "postes_a": _postes(l["pa"]),
            "b": noms[l["idb"]], "postes_b": _postes(l["pb"]),
            "vus": l["films"], "communs": communs,
        })
    return resultat


def liens_a_voir(con, votes_min=20, aujourdhui=None, notes=None):
    """Films non vus reliés à mes films vus : (films, liens, noms).
    films : {id: ligne} ; liens : {id: [(n, poste, personne)]} ; noms : {personne: nom}."""
    aujourdhui = aujourdhui or date.today().isoformat()
    ecartes = " AND ".join(
        f"',' || COALESCE(f.genres, '') || ',' NOT LIKE '%,{g},%'" for g in GENRES_ECARTES)
    vues = oeuvres_vues(con, notes)
    lignes = con.execute(
        f"""SELECT f.tmdb_id, f.titre, f.annee, f.dans_plex, f.genres, c.personne_id,
                  GROUP_CONCAT(DISTINCT c.poste) AS postes, p.nom
           FROM credit c JOIN film f ON f.tmdb_id = c.film_id JOIN personne p ON p.tmdb_id = c.personne_id
           WHERE c.cle = 1 AND c.film_id NOT IN (SELECT film_id FROM vu)
             AND f.date_sortie <= ? AND COALESCE(f.votes, 0) >= ? AND {ecartes}
             AND COALESCE(f.duree, ?) >= ?
           GROUP BY c.film_id, c.personne_id""",
        (aujourdhui, votes_min, LONG_METRAGE, LONG_METRAGE),
    ).fetchall()
    films, liens, noms = {}, defaultdict(list), {}
    for l in lignes:
        poste = poids_poste(l["postes"].split(","))
        vues_p, anime = vues.get(l["personne_id"], ()), est_anime(l["genres"])
        n, pondere = compter(vues_p, poste, anime), compter_pondere(vues_p, poste, anime)
        if n == 1 and poste == "Director" and (pondere >= poids_note(4) or pondere < 0):
            pondere *= CINEASTE_AIME
        elif n < 2:
            continue
        films[l["tmdb_id"]] = l
        liens[l["tmdb_id"]].append((n, poste, l["personne_id"], pondere))
        noms[l["personne_id"]] = l["nom"]
    return films, liens, noms


def raisons(liens, noms):
    return [f"{noms[p]} ({poste_fr(poste)}, {n} vus)" for _, n, poste, p in _principaux(liens)]


def a_voir(con, limite=30, votes_min=VOTES_MIN, aujourdhui=None, notes=None, bonus=None):
    """Films non vus les plus reliés à mes films vus (pondérés par mes notes), chacun avec ses
    raisons. bonus : {film: points} ajoutés au score pour le classement (centres d'intérêt)."""
    films, liens, noms = liens_a_voir(con, votes_min, aujourdhui, notes)
    bonus = bonus or {}
    classes, portes = [], defaultdict(int)
    for l in sorted(films.values(), key=lambda l: (
            -(score(liens[l["tmdb_id"]]) + bonus.get(l["tmdb_id"], 0)), -len(liens[l["tmdb_id"]]), l["titre"])):
        principaux = [p for *_, p in _principaux(liens[l["tmdb_id"]])]
        if not principaux or any(portes[p] >= PAR_PERSONNE for p in principaux):
            continue
        for p in principaux:
            portes[p] += 1
        classes.append(l)
        if len(classes) == limite:
            break
    resultat = []
    for l in classes:
        resultat.append({
            "id": l["tmdb_id"], "titre": l["titre"], "annee": l["annee"],
            "dans_plex": bool(l["dans_plex"]), "score": round(score(liens[l["tmdb_id"]]), 1),
            "raisons": raisons(liens[l["tmdb_id"]], noms),
            "liens": [(p, noms[p], poste, n) for _, n, poste, p in _principaux(liens[l["tmdb_id"]])],
        })
    return resultat


def personne(con, nom):
    """Fiche d'une personne : sa filmographie, mes films vus cochés."""
    p = con.execute(
        """SELECT p.*, (SELECT COUNT(DISTINCT film_id) FROM credit JOIN vu USING (film_id)
                        WHERE personne_id = p.tmdb_id) AS vus
           FROM personne p WHERE p.nom LIKE ? ORDER BY vus DESC LIMIT 1""",
        (f"%{nom}%",),
    ).fetchone()
    if not p:
        return None
    films = con.execute(
        """SELECT f.titre, f.annee, GROUP_CONCAT(DISTINCT c.poste) AS postes,
                  EXISTS (SELECT 1 FROM vu WHERE film_id = f.tmdb_id) AS vu
           FROM credit c JOIN film f ON f.tmdb_id = c.film_id WHERE c.personne_id = ?
           GROUP BY f.tmdb_id ORDER BY f.date_sortie""",
        (p["tmdb_id"],),
    ).fetchall()
    return {
        "nom": p["nom"], "metier": p["metier"], "naissance": p["naissance"],
        "biographie": p["biographie"], "vus": p["vus"],
        "total": len(films) if p["filmographie"] else None,
        "films": [
            {"titre": f["titre"], "annee": f["annee"], "vu": bool(f["vu"]),
             "postes": _postes(f["postes"])}
            for f in films
        ],
    }


# Film culte : boudé en salle, mais aimé des critiques et du public.
CULTE_NOTE = 7.2          # moyenne des spectateurs sur TMDB, sur 10…
CULTE_VOTES = 500         # … sur assez de votes pour compter
CULTE_ROTTEN = 80         # % de critiques positives sur Rotten Tomatoes…
CULTE_METACRITIC = 70     # … ou note Metacritic
CULTE_RENTABLE = 2        # en dessous de deux fois son budget, un film perd de l'argent
CULTE_PETIT = 15_000_000  # sans budget connu : recettes sous ce seuil, en dollars
CULTE_STREAMING = 20      # recettes 20 fois sous le budget : sorti en streaming, pas boudé en salle


def films_cultes(con):
    """Films pas encore vus, échecs en salle mais bien notés par la critique et le public,
    les mieux notés d'abord."""
    return [dict(l) for l in con.execute(
        """SELECT tmdb_id, titre, annee, note, box_office, budget, rotten, metacritic FROM film
           WHERE tmdb_id NOT IN (SELECT film_id FROM visionnage)
             AND votes >= ? AND note >= ? AND (rotten >= ? OR metacritic >= ?)
             AND box_office > 0
             AND (CASE WHEN budget > 0 THEN box_office < budget * ? AND box_office * ? > budget
                       ELSE box_office < ? END)
           ORDER BY note DESC""",
        (CULTE_VOTES, CULTE_NOTE, CULTE_ROTTEN, CULTE_METACRITIC, CULTE_RENTABLE, CULTE_STREAMING, CULTE_PETIT))]
