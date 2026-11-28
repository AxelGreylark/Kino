"""Reconstruit le catalogue : films vus → génériques → filmographies → sagas."""

from datetime import date, timedelta
from pathlib import Path

from . import cahiers, notes_chronicart, requetes, telerama, wikidata, wikipedia
from .sources import lire_notes
from .base import POSTES_CLES, ROLES_CLES, vider_catalogue
from .requetes import ANIMATION, GENRES_ECARTES, LONG_METRAGE

# Films à voir qui reçoivent une bande-annonce, en plus des films vus et en salle.
A_VOIR_AVEC_BANDE_ANNONCE = 300
# Cinéma indépendant (bonus G, page Compléter) : le mot-clé TMDB « independent film », et les
# maisons d'interets.INDEPENDANTS, par familles (chacune a ses PAGES_INDEPENDANTS pages, sinon
# les plus votées couvriraient les autres). Pas Focus Features : trop de films grand public.
MOT_CLE_INDEPENDANT = "281237"
DISTRIBUTEURS_INDEPENDANTS = (
    # A24, NEON, Annapurna, Searchlight, Fox Searchlight, IFC Films, Magnolia, MUBI, Sony Pictures Classics, Killer Films
    "41077|90733|13184|127929|43|307|1030|204957|58|1422",
    # Kino Lorber, Janus, Oscilloscope, Strand, Bleecker Street, Roadside, Film Movement, Music Box, Cinereach, Utopia, Curzon
    "39134|533|4748|3923|167986|911|6685|258623|12219|149330|182698",
    # Les Films du Losange, Why Not, Haut et Court, Pelléas, CG Cinéma, Memento, Le Pacte, Pyramide, Diaphana, MK2,
    # Rectangle, Chi-Fou-Mi, Worso, Tessalit, Celluloid Dreams, Komplizen, Lucky Red, El Deseo, Zentropa, Element,
    # Film4, Bitters End
    "223|729|726|12389|51696|10949|5125|2652|744|187078|2700|34780|7395|858|860|1618|779|49|76|3353|6705|4667",
)
# Hors de ma bulle : les films les mieux notés de chaque cinéma non anglophone et de chaque décennie
# d'avant 1980, avec leur générique complet (« Réalisé par… » sur les cartes).
LANGUES_DECOUVERTE = ("fr", "ja", "ko", "it", "es", "de", "zh", "cn", "pt", "sv", "da", "no", "fi", "ru", "pl",
                      "fa", "hi", "th", "tr", "el", "ro", "hu", "cs", "nl", "ar")
PAGES_PAR_LANGUE = 2
DECENNIES_DECOUVERTE = range(1920, 1980, 10)
PAGES_PAR_DECENNIE = 3
DECOUVERTE_VOTES = 300  # assez de votes pour qu'une poignée de fans ne fasse pas la note
DECOUVERTE_VOTES_LANGUE = {"hi": 1000, "tr": 1000}  # langues où les fans gonflent les notes TMDB
# Premiers films (rubrique « Nouveaux cinéastes ») : parmi les films récents assez bien notés, ceux
# dont aucun réalisateur n'avait signé de long métrage avant.
PREMIERS_ANS = 10
PREMIERS_VOTES = 50
PREMIERS_NOTE = 6.5
PREMIERS_CANDIDATS = 800
PAGES_INDEPENDANTS = 15  # 20 films par page, les plus votés d'abord

# Films à voir dont on lit la fiche pour connaître la durée, et écarter les courts métrages.
A_VOIR_AVEC_DUREE = 500
NOTE_AIMEE = 4  # sur 5 : un film aimé, dont on charge la filmographie du réalisateur
BIEN_NOTE = 6.8  # note TMDB au-dessus de laquelle on lit aussi la durée (pépites, découvertes)


def _annee(date):
    return int(date[:4]) if date and date[:4].isdigit() else None


def _film(con, f, complet):
    """Ajoute un film, ou complète une ligne connue seulement par une filmographie."""
    saga = f.get("belongs_to_collection") or {}
    genres = [g["id"] for g in f.get("genres") or []] or f.get("genre_ids") or []
    valeurs = {
        "tmdb_id": f["id"],
        "imdb_id": f.get("imdb_id"),
        "titre": f.get("title") or f.get("original_title") or f"Film {f['id']}",
        "titre_original": f.get("original_title"),
        "date_sortie": f.get("release_date") or None,
        "annee": _annee(f.get("release_date")),
        "duree": f.get("runtime"),
        "pays": ", ".join(p["iso_3166_1"] for p in f.get("production_countries") or []) or None,
        "langue": f.get("original_language"),
        "synopsis": f.get("overview") or None,
        "affiche": f.get("poster_path"),
        "votes": f.get("vote_count"),
        "note": f.get("vote_average"),
        "saga_id": saga.get("id"),
        "saga": saga.get("name"),
        "genres": ",".join(map(str, genres)) or None,
        "complet": int(complet),
    }
    if complet:
        con.execute(
            """INSERT INTO film (tmdb_id, imdb_id, titre, titre_original, date_sortie, annee, duree,
                   pays, langue, synopsis, affiche, votes, note, saga_id, saga, genres, complet)
               VALUES (:tmdb_id, :imdb_id, :titre, :titre_original, :date_sortie, :annee, :duree,
                   :pays, :langue, :synopsis, :affiche, :votes, :note, :saga_id, :saga, :genres, :complet)
               ON CONFLICT(tmdb_id) DO UPDATE SET imdb_id=excluded.imdb_id, titre=excluded.titre,
                   titre_original=excluded.titre_original, date_sortie=excluded.date_sortie,
                   annee=excluded.annee, duree=excluded.duree, pays=excluded.pays,
                   langue=excluded.langue, synopsis=excluded.synopsis, affiche=excluded.affiche,
                   votes=excluded.votes, note=excluded.note, saga_id=excluded.saga_id, saga=excluded.saga,
                   genres=excluded.genres, complet=1""",
            valeurs,
        )
    else:
        con.execute(
            """INSERT OR IGNORE INTO film (tmdb_id, titre, titre_original, date_sortie, annee,
                   langue, synopsis, affiche, votes, note, genres, complet)
               VALUES (:tmdb_id, :titre, :titre_original, :date_sortie, :annee,
                   :langue, :synopsis, :affiche, :votes, :note, :genres, 0)""",
            valeurs,
        )


def _personne(con, p):
    con.execute(
        "INSERT OR IGNORE INTO personne (tmdb_id, nom, metier, photo, genre) VALUES (?, ?, ?, ?, ?)",
        (p["id"], p.get("name") or f"Personne {p['id']}", p.get("known_for_department"), p.get("profile_path"),
         p.get("gender")),
    )


# Pas une participation au film : ni lien, ni ligne sur les fiches.
POSTES_IGNORES = {"Thanks"}


def _credit(con, film_id, personne_id, c, distribution):
    if not distribution and c.get("job") in POSTES_IGNORES:
        return
    if distribution:
        departement, poste = "Acting", "Actor"
        role, ordre = c.get("character") or "", c.get("order")
        cle = ordre is not None and ordre < ROLES_CLES
    else:
        departement, poste = c.get("department") or "?", c.get("job") or "?"
        role, ordre = "", None
        cle = poste in POSTES_CLES
    con.execute(
        "INSERT OR IGNORE INTO credit (film_id, personne_id, departement, poste, role, ordre, cle)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (film_id, personne_id, departement, poste, role, ordre, int(cle)),
    )


def _generique(con, f):
    credits = f.get("credits") or {}
    for distribution, liste in ((True, credits.get("cast")), (False, credits.get("crew"))):
        for c in liste or []:
            _personne(con, c)
            _credit(con, f["id"], c["id"], c, distribution)


def _filmographie(con, p):
    con.execute(
        """UPDATE personne SET imdb_id=?, nom=?, metier=?, naissance=?, deces=?, lieu=?,
               biographie=?, photo=?, wikidata=?, genre=COALESCE(?, genre), filmographie=1 WHERE tmdb_id=?""",
        (
            p.get("imdb_id"), p.get("name"), p.get("known_for_department"), p.get("birthday"),
            p.get("deathday"), p.get("place_of_birth"), p.get("biography") or None,
            p.get("profile_path"), (p.get("external_ids") or {}).get("wikidata_id"), p.get("gender"), p["id"],
        ),
    )
    films = p.get("movie_credits") or {}
    for distribution, liste in ((True, films.get("cast")), (False, films.get("crew"))):
        for c in liste or []:
            if not c.get("release_date") or c.get("adult"):
                continue  # projets sans date de sortie : annoncés, abandonnés
            _film(con, c, complet=False)
            _credit(con, c["id"], p["id"], c, distribution)


def choisir_bande_annonce(videos, langue_originale=None):
    """Clé YouTube de la meilleure bande-annonce : en VO d'abord, puis en anglais, puis en français ;
    officielle, puis la mieux définie (4K avant 1080p…), puis la plus récente."""
    candidates = [v for v in videos or [] if v.get("site") == "YouTube" and v.get("key")
                  and v.get("type") in ("Trailer", "Teaser")]
    candidates.sort(key=lambda v: v.get("published_at") or "", reverse=True)
    ordre = list(dict.fromkeys(x for x in (langue_originale, "en", "fr") if x))
    candidates.sort(key=lambda v: (v.get("type") != "Trailer",
                                   ordre.index(v.get("iso_639_1")) if v.get("iso_639_1") in ordre else len(ordre),
                                   not v.get("official"), -(v.get("size") or 0)))
    return candidates[0]["key"] if candidates else None


SORTIE_FR_JOURS = 730   # films sortis depuis moins de deux ans (comme site.SORTIE_FR_ECART), à venir, en salle, sur iTunes


def sortie_fr(corps):
    """La date de sortie en salle en France d'après /movie/{id}/release_dates : la première sortie
    nationale (type 3), à défaut la première sortie limitée (type 2) ; None si la France n'y est pas."""
    for pays in (corps or {}).get("results") or []:
        if pays.get("iso_3166_1") == "FR":
            for genre in (3, 2):
                dates = sorted(r["release_date"][:10] for r in pays.get("release_dates") or []
                               if r.get("type") == genre and r.get("release_date"))
                if dates:
                    return dates[0]
    return None


NYT_100 = Path(__file__).parent / "donnees" / "nyt_100.tsv"


def lire_nyt(chemin=NYT_100):
    """[(rang, identifiant TMDB)] de la liste figée du NYT."""
    lignes = (l.split("\t") for l in Path(chemin).read_text().splitlines() if l and not l.startswith("#"))
    return [(int(l[0]), int(l[1])) for l in lignes]


def construire(con, config, tmdb, visionnages, notes=(), plex=(), seuil=2, a_l_affiche=(), itunes=(),
               lus_momo=(), journal=print, lire_web=None, lire_chronicart=None, nyt=()):
    """Vide puis remplit le catalogue. Renvoie les titres laissés de côté."""
    ignores = []
    vus = {}      # tmdb_id -> {(date, source)}
    dans_plex = set()

    def identifiant(element):
        tmdb_id = element.get("tmdb")
        if not tmdb_id and element.get("imdb"):
            tmdb_id = tmdb.trouver_par_imdb(element["imdb"])
        if not tmdb_id:
            ignores.append(element.get("titre") or "?")
        return tmdb_id

    for v in visionnages:
        tmdb_id = identifiant(v)
        # Une date vide (liste saisie à la main) compte : vu, sans savoir quand.
        if tmdb_id and v.get("date") is not None:
            vus.setdefault(tmdb_id, set()).add((v["date"], v.get("source", "trakt")))
    for p in plex:
        tmdb_id = identifiant(p)
        if not tmdb_id:
            continue
        dans_plex.add(tmdb_id)
        # Plex ne garde que la dernière lecture ; inutile si Trakt l'a déjà ce jour-là.
        jours = {date[:10] for date, _ in vus.get(tmdb_id, ())}
        if p.get("vu") and p["date"][:10] not in jours:
            vus.setdefault(tmdb_id, set()).add((p["date"], "plex"))

    journal(f"{len(vus)} films vus, {sum(len(d) for d in vus.values())} visionnages")
    tmdb.precharger([tmdb.demande_film(i) for i in vus])

    vider_catalogue(con)
    for tmdb_id, dates in vus.items():
        f = tmdb.film(tmdb_id)
        if not f:
            ignores.append(f"TMDB {tmdb_id}")
            continue
        _film(con, f, complet=True)
        _generique(con, f)
        con.executemany(
            "INSERT OR IGNORE INTO visionnage (film_id, date, source) VALUES (?, ?, ?)",
            [(tmdb_id, date, source) for date, source in dates],
        )
    # Tout juste sortis sur iTunes : générique complet aussi, pour les relier à mes films.
    sur_itunes = [(i, lien) for i, lien in itunes if i not in vus]
    tmdb.precharger([tmdb.demande_film(i) for i, _ in sur_itunes])
    for tmdb_id, lien in sur_itunes:
        f = tmdb.film(tmdb_id)
        if f:
            _film(con, f, complet=True)
            _generique(con, f)
            con.execute("UPDATE film SET itunes = ? WHERE tmdb_id = ?", (lien, tmdb_id))

    # Films de mon Plex pas encore vus : fiche et générique complets, pour « Ce soir » (durée,
    # liens avec mes films, studios) comme pour le reste.
    plex_a_voir = [i for i in dans_plex if i not in vus]
    tmdb.precharger([tmdb.demande_film(i) for i in plex_a_voir])
    for tmdb_id in plex_a_voir:
        f = tmdb.film(tmdb_id)
        if f:
            _film(con, f, complet=True)
            _generique(con, f)

    # Films recommandés par mes articles de cinéma (Momo) : générique complet aussi.
    lus = [i for i in lus_momo if i not in vus]
    tmdb.precharger([tmdb.demande_film(i) for i in lus])
    for tmdb_id in lus:
        f = tmdb.film(tmdb_id)
        if f:
            _film(con, f, complet=True)
            _generique(con, f)

    # Films en salle : générique complet, pour les relier à mes films.
    en_salle = [i for i in a_l_affiche if i not in vus]
    tmdb.precharger([tmdb.demande_film(i) for i in en_salle])
    for tmdb_id in en_salle:
        f = tmdb.film(tmdb_id)
        if f:
            _film(con, f, complet=True)
            _generique(con, f)
            con.execute("UPDATE film SET a_l_affiche = 1 WHERE tmdb_id = ?", (tmdb_id,))

    for n in notes:
        con.execute(
            "INSERT OR REPLACE INTO note (film_id, note, date) SELECT ?, ?, ? WHERE EXISTS"
            " (SELECT 1 FROM film WHERE tmdb_id = ?)",
            (n["tmdb"], n["note"], n.get("date"), n["tmdb"]),
        )

    # Filmographies : seulement pour qui revient dans mes films à un poste clé.
    recurrents = [
        ligne["personne_id"]
        for ligne in con.execute(
            """SELECT personne_id FROM credit JOIN vu USING (film_id) WHERE cle = 1
               GROUP BY personne_id HAVING COUNT(DISTINCT film_id) >= ?""",
            (seuil,),
        )
    ]
    journal(f"{len(recurrents)} personnes reviennent dans au moins {seuil} films : filmographies")
    # Et les réalisatrices des films au générique complet (vus, en salle, nouveautés iTunes, lus
    # dans Momo) : sans leurs filmographies, trop peu de films de femmes à proposer (rubrique
    # « Réalisés par des femmes »).
    deja = set(recurrents)
    realisatrices = [l["personne_id"] for l in con.execute(
        """SELECT DISTINCT c.personne_id FROM credit c JOIN film f ON f.tmdb_id = c.film_id AND f.complet = 1
           JOIN personne p ON p.tmdb_id = c.personne_id WHERE c.poste = 'Director' AND p.genre = 1""")
        if l["personne_id"] not in deja]
    journal(f"{len(realisatrices)} réalisatrices de plus : filmographies")
    recurrents += realisatrices
    # Et les cinéastes d'un seul de mes films, si je l'ai aimé (NOTE_AIMEE) : leurs autres films.
    deja = set(recurrents)
    aimes = [i for i, note in lire_notes(config.notes).items() if note >= NOTE_AIMEE]
    cineastes = list(dict.fromkeys(l["personne_id"] for l in con.execute(
        f"""SELECT DISTINCT c.personne_id FROM credit c JOIN vu USING (film_id) WHERE c.poste = 'Director'
            AND c.film_id IN ({",".join("?" * len(aimes))})""", aimes) if l["personne_id"] not in deja))
    journal(f"{len(cineastes)} cinéastes d'un film aimé de plus : filmographies")
    recurrents += cineastes
    tmdb.precharger([tmdb.demande_personne(i) for i in recurrents])
    for personne_id in recurrents:
        p = tmdb.personne(personne_id)
        if p:
            _filmographie(con, p)

    # Premiers films : seule la durée distingue un long-métrage d'un court, et les
    # filmographies ne la donnent pas. Pour chaque réalisateur suivi, on lit ses films dans
    # l'ordre jusqu'au premier long qui ne soit ni documentaire ni téléfilm.
    realisateurs = [l["personne_id"] for l in con.execute(
        """SELECT DISTINCT c.personne_id FROM credit c JOIN vu USING (film_id)
           JOIN personne p ON p.tmdb_id = c.personne_id WHERE c.poste = 'Director' AND p.filmographie = 1""")]
    for personne_id in realisateurs:
        for f in con.execute(
                """SELECT f.tmdb_id, f.duree, f.genres FROM credit c JOIN film f ON f.tmdb_id = c.film_id
                   WHERE c.personne_id = ? AND c.poste = 'Director' AND f.date_sortie <= ?
                   ORDER BY f.date_sortie""", (personne_id, date.today().isoformat())).fetchall():
            if set((f["genres"] or "").split(",")) & {str(g) for g in GENRES_ECARTES}:
                continue
            duree = f["duree"]
            if duree is None:
                duree = (tmdb.film(f["tmdb_id"]) or {}).get("runtime")
                con.execute("UPDATE film SET duree = ? WHERE tmdb_id = ?", (duree, f["tmdb_id"]))
            if duree and duree >= LONG_METRAGE:
                break
    journal(f"Premiers films cherchés pour {len(realisateurs)} réalisateurs")

    # Biographies : Wikipédia en français d'abord, puis TMDB en français, Wikipédia en
    # anglais, enfin TMDB en anglais.
    wikipedia.biographies(con, tmdb, "fr", journal=journal)
    wikipedia.biographies(con, tmdb, "en", seulement_sans_bio=True, journal=journal)
    sans_bio = [l["tmdb_id"] for l in con.execute(
        "SELECT tmdb_id FROM personne WHERE filmographie = 1 AND COALESCE(biographie, '') = ''")]
    tmdb.precharger([(f"/person/{i}", {"language": "en-US"}) for i in sans_bio])
    for i in sans_bio:
        bio = (tmdb.obtenir(f"/person/{i}", language="en-US") or {}).get("biography")
        if bio:
            con.execute("UPDATE personne SET biographie = ? WHERE tmdb_id = ?", (bio, i))

    # Sagas des films vus.
    sagas = [l["saga_id"] for l in con.execute(
        "SELECT DISTINCT saga_id FROM film JOIN vu ON film_id = tmdb_id WHERE saga_id IS NOT NULL"
    )]
    tmdb.precharger([tmdb.demande_saga(i) for i in sagas])
    for saga_id in sagas:
        saga = tmdb.saga(saga_id) or {}
        volets = [v for v in saga.get("parts") or [] if v.get("release_date")]
        for v in volets:
            _film(con, v, complet=False)
        for a in volets:
            for b in volets:
                if a["id"] < b["id"]:
                    con.execute(
                        "INSERT OR IGNORE INTO lien_film (film_a, film_b, type, source)"
                        " VALUES (?, ?, 'saga', 'tmdb')",
                        (a["id"], b["id"]),
                    )

    # Cinéma indépendant : ajouté au catalogue s'il n'y est pas, sans générique (non complet).
    for filtre in ({"with_keywords": MOT_CLE_INDEPENDANT}, *({"with_companies": d} for d in DISTRIBUTEURS_INDEPENDANTS)):
        demandes = [("/discover/movie", {**filtre, "sort_by": "vote_count.desc", "vote_count.gte": 100,
                                         "language": config.langue or "fr-FR", "page": page})
                    for page in range(1, PAGES_INDEPENDANTS + 1)]
        tmdb.precharger(demandes)
        for chemin, params in demandes:
            for f in (tmdb.obtenir(chemin, **params) or {}).get("results") or []:
                _film(con, f, complet=False)
                con.execute("UPDATE film SET independant = 1 WHERE tmdb_id = ?", (f["id"],))

    # Hors de ma bulle : les mieux notés par langue et par décennie, fiche et générique complets.
    filtres = ([{"with_original_language": l, "page": page, "vote_count.gte": DECOUVERTE_VOTES_LANGUE.get(l, DECOUVERTE_VOTES)}
                for l in LANGUES_DECOUVERTE for page in range(1, PAGES_PAR_LANGUE + 1)]
               + [{"primary_release_date.gte": f"{a}-01-01", "primary_release_date.lte": f"{a + 9}-12-31", "page": page,
                   "vote_count.gte": DECOUVERTE_VOTES}
                  for a in DECENNIES_DECOUVERTE for page in range(1, PAGES_PAR_DECENNIE + 1)])
    demandes = [("/discover/movie", {**filtre, "sort_by": "vote_average.desc", "language": config.langue or "fr-FR"})
                for filtre in filtres]
    tmdb.precharger(demandes)
    complets = {i for (i,) in con.execute("SELECT tmdb_id FROM film WHERE complet = 1")}
    decouvertes = list(dict.fromkeys(f["id"] for chemin, params in demandes
                                     for f in (tmdb.obtenir(chemin, **params) or {}).get("results") or []
                                     if f["id"] not in complets))
    journal(f"{len(decouvertes)} films hors de ta bulle (cinémas non anglophones, classiques)")
    tmdb.precharger([tmdb.demande_film(i) for i in decouvertes])
    for i in decouvertes:
        if f := tmdb.film(i):
            _film(con, f, complet=True)
            _generique(con, f)

    # Films primés en festival : ajoutés au catalogue s'ils n'y sont pas (fiche TMDB, sans générique).
    primes = wikidata.primes(tmdb, journal=journal)
    connus = {i for (i,) in con.execute("SELECT tmdb_id FROM film")}
    tmdb.precharger([tmdb.demande_film(i) for i in primes if i not in connus])
    for i, prix in primes.items():
        if i not in connus:
            f = tmdb.film(i)
            if not f:
                continue
            _film(con, f, complet=False)
            con.execute("UPDATE film SET duree = ? WHERE tmdb_id = ?", (f.get("runtime"), i))
        con.execute("UPDATE film SET recompense = ? WHERE tmdb_id = ?", (" · ".join(prix), i))
    # Films sélectionnés en festival : ajoutés de même (pépites, films hors de mes habitudes).
    selections = wikidata.selections(tmdb, journal=journal)
    connus = {i for (i,) in con.execute("SELECT tmdb_id FROM film")}
    tmdb.precharger([tmdb.demande_film(i) for i in selections if i not in connus])
    for i in selections:
        if i not in connus and (f := tmdb.film(i)):
            _film(con, f, complet=False)
            con.execute("UPDATE film SET duree = ? WHERE tmdb_id = ?", (f.get("runtime"), i))
    con.executemany("UPDATE film SET selection = ? WHERE tmdb_id = ?",
                    [(" · ".join(f), i) for i, f in selections.items()])

    # Notes de Télérama et top 10 des Cahiers (lire_web : None, on s'en passe). Les films notés au moins
    # telerama.AJOUTER_DES absents du catalogue y entrent, fiche et générique complets.
    if lire_web:
        critiques = telerama.notes(tmdb, lire=lire_web, journal=journal)
        notes_t, manques = telerama.rapprocher(con, critiques)
        ajoutes = 0
        for critique, i in telerama.chercher_tous(tmdb, [m for m in manques if m[3] >= telerama.AJOUTER_DES]).items():
            if f := tmdb.film(i):
                if i not in notes_t:
                    _film(con, f, complet=True)
                    _generique(con, f)
                    ajoutes += 1
                notes_t[i] = max(notes_t.get(i, -2), critique[3])
        con.executemany("UPDATE film SET telerama = ? WHERE tmdb_id = ?", [(t, i) for i, t in notes_t.items()])
        journal(f"Télérama : {len(critiques)} critiques, {len(notes_t)} films notés dont {ajoutes} ajoutés")

        # Top 10 des Cahiers du cinéma : même rapprochement, les films absents cherchés de même.
        # Rang et année tiennent dans une valeur (cahiers.valeur) dont la plus haute est le
        # meilleur rang, pour qu'un film cité deux fois garde le meilleur.
        tops = [(t, r, annee, cahiers.valeur(annee, rang))
                for t, r, annee, rang in cahiers.classements(tmdb, lire=lire_web, journal=journal)]
        places, manques = telerama.rapprocher(con, tops, reprises=False)  # les sorties de l'année seulement
        for critique, i in telerama.chercher_tous(tmdb, manques).items():
            if (f := tmdb.film(i)) and i not in places:
                _film(con, f, complet=True)
                _generique(con, f)
            places[i] = max(places.get(i, 0), critique[3])
        con.executemany("UPDATE film SET cahiers_annee = ?, cahiers_rang = ? WHERE tmdb_id = ?",
                        [(*cahiers.annee_rang(v), i) for i, v in places.items()])
        journal(f"Cahiers du cinéma : {len(tops)} films dans les top 10, {len(places)} retrouvés")

    # Les 100 meilleurs films du siècle du NYT (nyt : [(rang, identifiant TMDB)], voir lire_nyt) :
    # au catalogue s'ils n'y sont pas, fiche et générique complets.
    connus = {i for (i,) in con.execute("SELECT tmdb_id FROM film")}
    tmdb.precharger([tmdb.demande_film(i) for _, i in nyt if i not in connus])
    for rang, i in nyt:
        if i not in connus and (f := tmdb.film(i)):
            _film(con, f, complet=True)
            _generique(con, f)
        con.execute("UPDATE film SET nyt_rang = ? WHERE tmdb_id = ?", (rang, i))

    # Notes de Chronicart (lire_chronicart : None, on s'en passe), de même.
    if lire_chronicart:
        critiques = notes_chronicart.notes(tmdb, lire=lire_chronicart, journal=journal)
        notes_c, manques = telerama.rapprocher(con, critiques)
        for critique, i in telerama.chercher_tous(tmdb, [m for m in manques if m[3] >= notes_chronicart.AJOUTER_DES]).items():
            if (f := tmdb.film(i)) and i not in notes_c:
                _film(con, f, complet=True)
                _generique(con, f)
            notes_c[i] = max(notes_c.get(i, -1), critique[3])
        con.executemany("UPDATE film SET chronicart = ? WHERE tmdb_id = ?", [(n, i) for i, n in notes_c.items()])
        journal(f"Chronicart : {len(critiques)} critiques notées, {len(notes_c)} films retrouvés")

    # Durée des films les mieux reliés : les filmographies ne la donnent pas, et sans elle un
    # court métrage passerait pour un film à voir. Deux tours, les courts écartés laissant
    # monter d'autres films.
    # Films à venir : leur fiche dit s'ils appartiennent à une saga (une suite de franchise passe
    # après le reste dans « Films à venir »).
    a_venir = [i for (i,) in con.execute(
        "SELECT tmdb_id FROM film WHERE date_sortie > ? AND complet = 0", (date.today().isoformat(),))]
    tmdb.precharger([tmdb.demande_film(i) for i in a_venir])
    for i in a_venir:
        f = tmdb.film(i) or {}
        saga = f.get("belongs_to_collection") or {}
        con.execute("UPDATE film SET saga_id = ?, saga = ?, duree = COALESCE(duree, ?) WHERE tmdb_id = ?",
                    (saga.get("id"), saga.get("name"), f.get("runtime"), i))

    # Dates de sortie en France : TMDB donne la première sortie mondiale (festival, États-Unis),
    # souvent bien avant la sortie française. Pour les films récents, à l'affiche, sur iTunes ou à venir.
    recents = [i for (i,) in con.execute(
        "SELECT tmdb_id FROM film WHERE a_l_affiche = 1 OR itunes IS NOT NULL OR date_sortie >= ?",
        ((date.today() - timedelta(days=SORTIE_FR_JOURS)).isoformat(),))]
    tmdb.precharger([(f"/movie/{i}/release_dates", {}) for i in recents])
    con.executemany("UPDATE film SET sortie_fr = ? WHERE tmdb_id = ?",
                    [(jour, i) for i in recents if (jour := sortie_fr(tmdb.obtenir(f"/movie/{i}/release_dates")))])

    # Les films très bien notés aussi : pépites et films hors de mes habitudes en viennent.
    bien_notes = [i for (i,) in con.execute(
        "SELECT tmdb_id FROM film WHERE duree IS NULL AND votes >= 100 AND note >= ? AND tmdb_id NOT IN"
        " (SELECT film_id FROM visionnage)", (BIEN_NOTE,))]
    for tour in range(2):
        sans_duree = [f["id"] for f in requetes.a_voir(con, limite=A_VOIR_AVEC_DUREE, notes=lire_notes(config.notes))
                      if con.execute("SELECT duree IS NULL FROM film WHERE tmdb_id = ?", (f["id"],)).fetchone()[0]]
        sans_duree += bien_notes if tour == 0 else []
        sans_duree += [i for i in dans_plex if tour == 0 and tuple(con.execute(  # pour « Ce soir »
            "SELECT duree IS NULL FROM film WHERE tmdb_id = ?", (i,)).fetchone() or (0,)) == (1,)]
        if tour == 0:  # les films de mes réalisateurs suivis, pour « Leur chef-d'œuvre qui te manque »
            sans_duree += [i for (i,) in con.execute("""
                SELECT DISTINCT c.film_id FROM credit c JOIN film f ON f.tmdb_id = c.film_id
                WHERE c.poste = 'Director' AND f.duree IS NULL AND f.votes >= 200 AND c.personne_id IN (
                    SELECT c2.personne_id FROM credit c2 JOIN visionnage v ON v.film_id = c2.film_id
                    WHERE c2.poste = 'Director' GROUP BY c2.personne_id HAVING COUNT(DISTINCT c2.film_id) >= 2)""")]
        tmdb.precharger([tmdb.demande_film(i) for i in sans_duree])
        for i in sans_duree:
            con.execute("UPDATE film SET duree = ? WHERE tmdb_id = ?", ((tmdb.film(i) or {}).get("runtime"), i))

    # Sociétés de production, pour reconnaître les gros studios : de tous les films dont on a lu
    # la fiche (une durée connue le dit), sans nouvel appel, la fiche étant dans le cache.
    lus = [i for (i,) in con.execute("SELECT tmdb_id FROM film WHERE duree IS NOT NULL OR complet = 1")]
    con.executemany("UPDATE film SET studios = ? WHERE tmdb_id = ?",
                    [("|".join(s["name"] for s in (tmdb.film(i) or {}).get("production_companies") or []) or None, i)
                     for i in lus])

    # Premiers films : fiche et générique complets, puis la filmographie de chaque réalisateur
    # (cache) ; un film d'avant de plus de LONG_METRAGE minutes, et ce n'est pas un premier film.
    aujourdhui = date.today()
    depuis = aujourdhui.replace(year=aujourdhui.year - PREMIERS_ANS).isoformat()
    ecartes = " AND ".join(f"',' || COALESCE(genres, '') || ',' NOT LIKE '%,{g},%'" for g in (*GENRES_ECARTES, ANIMATION))
    candidats = [i for (i,) in con.execute(
        f"""SELECT tmdb_id FROM film WHERE date_sortie BETWEEN ? AND ? AND votes >= ? AND note >= ?
            AND COALESCE(duree, ?) >= ? AND {ecartes} AND tmdb_id NOT IN (SELECT film_id FROM visionnage)
            ORDER BY votes DESC LIMIT ?""",
        (depuis, aujourdhui.isoformat(), PREMIERS_VOTES, PREMIERS_NOTE, LONG_METRAGE, LONG_METRAGE, PREMIERS_CANDIDATS))]
    tmdb.precharger([tmdb.demande_film(i) for i in candidats])
    fiches = {i: f for i in candidats if (f := tmdb.film(i))}
    realisateurs = {i: [c["id"] for c in (f.get("credits") or {}).get("crew") or [] if c.get("job") == "Director"]
                    for i, f in fiches.items()}
    tmdb.precharger([tmdb.demande_personne(p) for ps in realisateurs.values() for p in ps])

    def long_avant(p, sortie):
        avant = sorted((c for c in ((tmdb.personne(p) or {}).get("movie_credits") or {}).get("crew") or []
                        if c.get("job") == "Director" and (c.get("release_date") or "9") < sortie
                        and not set(c.get("genre_ids") or []) & set(GENRES_ECARTES)), key=lambda c: c["release_date"])
        return any(((tmdb.film(c["id"]) or {}).get("runtime") or 0) >= LONG_METRAGE for c in avant)

    premiers = 0
    for i, f in fiches.items():
        if realisateurs[i] and not any(long_avant(p, f.get("release_date") or "") for p in realisateurs[i]):
            _film(con, f, complet=True)
            _generique(con, f)
            con.execute("UPDATE film SET premier_film = 1 WHERE tmdb_id = ?", (i,))
            premiers += 1
    journal(f"{premiers} premiers films parmi {len(fiches)} films récents")

    # Mots-clés TMDB des films vus et des mieux reliés : ils servent au profil de mes goûts
    # (voir interets.py).
    avec_mots = [i for (i,) in con.execute("SELECT film_id FROM visionnage")]
    avec_mots += [f["id"] for f in requetes.a_voir(con, limite=A_VOIR_AVEC_DUREE, notes=lire_notes(config.notes))]
    avec_mots = list(dict.fromkeys(avec_mots))
    tmdb.precharger([(f"/movie/{i}/keywords", {}) for i in avec_mots])
    for i in avec_mots:
        mots = [m["name"] for m in (tmdb.obtenir(f"/movie/{i}/keywords") or {}).get("keywords") or []]
        con.execute("UPDATE film SET mots_cles = ? WHERE tmdb_id = ?", ("|".join(mots) or None, i))

    # Box-office, budget et notes des critiques, pour les films assez vus (films cultes).
    wikidata.chiffres(con, tmdb, journal=journal)
    wikidata.allocine(con, tmdb, journal=journal)

    # Bandes-annonces en VO : films vus, en salle, et les mieux reliés parmi les films à voir.
    films = [l["tmdb_id"] for l in con.execute("SELECT tmdb_id FROM film WHERE complet = 1")]
    films += [f["id"] for f in requetes.a_voir(con, limite=A_VOIR_AVEC_BANDE_ANNONCE, notes=lire_notes(config.notes))]
    langues = {l["tmdb_id"]: l["langue"] for l in con.execute("SELECT tmdb_id, langue FROM film")}
    tmdb.precharger([tmdb.demande_videos(i, langues.get(i)) for i in films])
    for i in films:
        chemin, params = tmdb.demande_videos(i, langues.get(i))
        cle = choisir_bande_annonce((tmdb.obtenir(chemin, **params) or {}).get("results"), langues.get(i))
        if cle:
            con.execute("UPDATE film SET bande_annonce = ? WHERE tmdb_id = ?", (cle, i))

    if dans_plex:
        con.executemany("UPDATE film SET dans_plex = 1 WHERE tmdb_id = ?", [(i,) for i in dans_plex])
    con.commit()
    return ignores
