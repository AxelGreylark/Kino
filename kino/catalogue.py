"""Reconstruit le catalogue : films vus → génériques → filmographies → sagas."""

from datetime import date

from . import requetes, wikidata, wikipedia
from .sources import lire_notes
from .base import POSTES_CLES, ROLES_CLES, vider_catalogue
from .requetes import GENRES_ECARTES, LONG_METRAGE

# Films à voir qui reçoivent une bande-annonce, en plus des films vus et en salle.
A_VOIR_AVEC_BANDE_ANNONCE = 300
# Cinéma indépendant, pour la page Compléter : le mot-clé TMDB « independent film », et les
# distributeurs A24, NEON, Annapurna, Searchlight (et Fox Searchlight), IFC Films, Magnolia,
# MUBI, Sony Pictures Classics, Killer Films. Pas Focus Features : trop de films grand public.
MOT_CLE_INDEPENDANT = "281237"
DISTRIBUTEURS_INDEPENDANTS = "41077|90733|13184|127929|43|307|1030|204957|58|1422"
PAGES_INDEPENDANTS = 15  # 20 films par page, les plus votés d'abord

# Films à voir dont on lit la fiche pour connaître la durée, et écarter les courts métrages.
A_VOIR_AVEC_DUREE = 500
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
        "INSERT OR IGNORE INTO personne (tmdb_id, nom, metier, photo) VALUES (?, ?, ?, ?)",
        (p["id"], p.get("name") or f"Personne {p['id']}", p.get("known_for_department"), p.get("profile_path")),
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
               biographie=?, photo=?, wikidata=?, filmographie=1 WHERE tmdb_id=?""",
        (
            p.get("imdb_id"), p.get("name"), p.get("known_for_department"), p.get("birthday"),
            p.get("deathday"), p.get("place_of_birth"), p.get("biography") or None,
            p.get("profile_path"), (p.get("external_ids") or {}).get("wikidata_id"), p["id"],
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
    officielle, puis la plus récente."""
    candidates = [v for v in videos or [] if v.get("site") == "YouTube" and v.get("key")
                  and v.get("type") in ("Trailer", "Teaser")]
    candidates.sort(key=lambda v: v.get("published_at") or "", reverse=True)
    ordre = list(dict.fromkeys(x for x in (langue_originale, "en", "fr") if x))
    candidates.sort(key=lambda v: (v.get("type") != "Trailer",
                                   ordre.index(v.get("iso_639_1")) if v.get("iso_639_1") in ordre else len(ordre),
                                   not v.get("official")))
    return candidates[0]["key"] if candidates else None


def construire(con, config, tmdb, visionnages, notes=(), plex=(), seuil=2, a_l_affiche=(), itunes=(),
               lus_momo=(), journal=print):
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
    for filtre in ({"with_keywords": MOT_CLE_INDEPENDANT}, {"with_companies": DISTRIBUTEURS_INDEPENDANTS}):
        demandes = [("/discover/movie", {**filtre, "sort_by": "vote_count.desc", "vote_count.gte": 100,
                                         "language": config.langue or "fr-FR", "page": page})
                    for page in range(1, PAGES_INDEPENDANTS + 1)]
        tmdb.precharger(demandes)
        for chemin, params in demandes:
            for f in (tmdb.obtenir(chemin, **params) or {}).get("results") or []:
                _film(con, f, complet=False)
                con.execute("UPDATE film SET independant = 1 WHERE tmdb_id = ?", (f["id"],))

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
    # Sélections en festival : seulement pour les films déjà au catalogue.
    con.executemany("UPDATE film SET selection = ? WHERE tmdb_id = ?",
                    [(" · ".join(f), i) for i, f in wikidata.selections(tmdb, journal=journal).items()])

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

    # Les films très bien notés aussi : pépites et films hors de mes habitudes en viennent.
    bien_notes = [i for (i,) in con.execute(
        "SELECT tmdb_id FROM film WHERE duree IS NULL AND votes >= 100 AND note >= ? AND tmdb_id NOT IN"
        " (SELECT film_id FROM visionnage)", (BIEN_NOTE,))]
    for tour in range(2):
        sans_duree = [f["id"] for f in requetes.a_voir(con, limite=A_VOIR_AVEC_DUREE, notes=lire_notes(config.notes))
                      if con.execute("SELECT duree IS NULL FROM film WHERE tmdb_id = ?", (f["id"],)).fetchone()[0]]
        sans_duree += bien_notes if tour == 0 else []
        sans_duree += [i for i in dans_plex if tour == 0 and con.execute(  # pour « Ce soir »
            "SELECT duree IS NULL FROM film WHERE tmdb_id = ?", (i,)).fetchone() == (1,)]
        if tour == 0:  # les films de mes réalisateurs suivis, pour « Leur chef-d'œuvre qui te manque »
            sans_duree += [i for (i,) in con.execute("""
                SELECT DISTINCT c.film_id FROM credit c JOIN film f ON f.tmdb_id = c.film_id
                WHERE c.poste = 'Director' AND f.duree IS NULL AND f.votes >= 200 AND c.personne_id IN (
                    SELECT c2.personne_id FROM credit c2 JOIN visionnage v ON v.film_id = c2.film_id
                    WHERE c2.poste = 'Director' GROUP BY c2.personne_id HAVING COUNT(DISTINCT c2.film_id) >= 2)""")]
        tmdb.precharger([tmdb.demande_film(i) for i in sans_duree])
        for i in sans_duree:
            con.execute("UPDATE film SET duree = ? WHERE tmdb_id = ?", ((tmdb.film(i) or {}).get("runtime"), i))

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
