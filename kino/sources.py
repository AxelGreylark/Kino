"""Films vus : Trakt (fait foi), Plex (complément) et liste saisie à la main."""

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

from .reseau import lire_json

TRAKT = "https://api.trakt.tv"
PLEX_COMMUNAUTE = "https://community.plex.tv/api"
PLEX_METADONNEES = "https://metadata.provider.plex.tv/library/metadata"
FIL_PLEX = """query ($apres: String) {
  activityFeed(first: 100, after: $apres, types: [WATCH_HISTORY]) {
    nodes { date ... on ActivityWatchHistory { metadataItem { id title type } } }
    pageInfo { hasNextPage endCursor } } }"""


def _entetes_trakt(config):
    entetes = {
        "Content-Type": "application/json",
        "trakt-api-version": "2",
        "trakt-api-key": config.trakt_client_id,
    }
    if config.trakt_jeton:
        entetes["Authorization"] = f"Bearer {config.trakt_jeton}"
    return entetes


def _profil(config):
    """L'API attend l'identifiant du profil tel qu'il figure dans son adresse :
    en minuscules, tout autre signe (« _ », « . ») remplacé par un tiret."""
    if not config.trakt_utilisateur:
        return "me"
    return quote(re.sub(r"[^a-z0-9]+", "-", config.trakt_utilisateur.lower()).strip("-"))


def trakt_visionnages(config, lire=lire_json):
    """Chaque lecture d'un film : {tmdb, imdb, titre, date}."""
    utilisateur = _profil(config)
    page = 1
    while True:
        lot = lire(
            f"{TRAKT}/users/{utilisateur}/history/movies?page={page}&limit=1000",
            _entetes_trakt(config),
        )
        if lot is None:
            raise SystemExit(f"Trakt : profil « {config.trakt_utilisateur} » introuvable ou privé")
        if not lot:
            return
        for element in lot:
            film = element.get("movie") or {}
            ids = film.get("ids") or {}
            yield {
                "tmdb": ids.get("tmdb"),
                "imdb": ids.get("imdb"),
                "titre": film.get("title"),
                "date": element.get("watched_at"),
            }
        page += 1


def trakt_notes(config, lire=lire_json):
    utilisateur = _profil(config)
    lot = lire(f"{TRAKT}/users/{utilisateur}/ratings/movies", _entetes_trakt(config)) or []
    for element in lot:
        ids = (element.get("movie") or {}).get("ids") or {}
        if ids.get("tmdb") and element.get("rating"):
            yield {"tmdb": ids["tmdb"], "note": element["rating"], "date": element.get("rated_at")}


def liste_visionnages(chemin):
    """Films vus saisis à la main, un par ligne : identifiant TMDB, date, titre,
    séparés par des tabulations. La date peut rester vide : vu, sans savoir quand."""
    fichier = Path(chemin)
    if not fichier.is_file():
        return
    for numero, ligne in enumerate(fichier.read_text(encoding="utf-8").splitlines(), 1):
        if not ligne.strip() or ligne.startswith("#"):
            continue
        ident, date, titre = (ligne.split("\t") + ["", ""])[:3]
        if not ident.strip().isdigit():
            raise SystemExit(f"{chemin}, ligne {numero} : identifiant TMDB attendu, « {ident} » trouvé")
        yield {"tmdb": int(ident), "titre": titre.strip(), "date": date.strip(), "source": "liste"}


ENTETE_LISTE = ("# Films vus saisis à la main : identifiant TMDB, date (vide si inconnue),"
                " titre (pour mémoire), séparés par des tabulations.\n")


def noter_visionnages(chemin, lignes):
    """Ajoute à la liste les visionnages (tmdb, date, titre) qu'elle n'a pas encore.
    Renvoie le nombre de lignes ajoutées."""
    connus = {(v["tmdb"], v["date"]) for v in liste_visionnages(chemin)}
    nouvelles = []
    for tmdb_id, date, titre in lignes:
        if (tmdb_id, date) not in connus:
            connus.add((tmdb_id, date))
            nouvelles.append(f"{tmdb_id}\t{date}\t{titre}\n")
    if nouvelles:
        fichier = Path(chemin)
        neuf = not fichier.is_file()
        with fichier.open("a", encoding="utf-8") as sortie:
            sortie.write((ENTETE_LISTE if neuf else "") + "".join(nouvelles))
    return len(nouvelles)


def _ids_plex(film):
    ids = {}
    for guid in film.get("Guid") or []:
        nom, _, valeur = (guid.get("id") or "").partition("://")
        ids[nom] = valeur
    return ids


def plex_films(config, lire=lire_json):
    """Tous les films de Plex : {tmdb, imdb, titre, vu, date}."""
    entetes = {"X-Plex-Token": config.plex_jeton}
    sections = lire(f"{config.plex_url}/library/sections", entetes) or {}
    for section in (sections.get("MediaContainer") or {}).get("Directory") or []:
        if section.get("type") != "movie":
            continue
        contenu = lire(
            f"{config.plex_url}/library/sections/{section['key']}/all?type=1&includeGuids=1",
            entetes,
        ) or {}
        for film in (contenu.get("MediaContainer") or {}).get("Metadata") or []:
            ids = _ids_plex(film)
            vu = (film.get("viewCount") or 0) > 0 and film.get("lastViewedAt")
            yield {
                "tmdb": int(ids["tmdb"]) if ids.get("tmdb", "").isdigit() else None,
                "imdb": ids.get("imdb"),
                "titre": film.get("title"),
                "vu": bool(vu),
                "date": datetime.fromtimestamp(film["lastViewedAt"], timezone.utc)
                .isoformat(timespec="seconds")
                .replace("+00:00", "Z")
                if vu
                else None,
            }


def plex_historique(config, depuis, lire=lire_json):
    """Films marqués vus dans le compte plex.tv à partir de la date « depuis » (AAAA-MM-JJ),
    y compris ceux qui ne sont pas sur le serveur : {tmdb, imdb, titre, date}.
    Le fil d'activité va du plus récent au plus ancien."""
    entetes = {"X-Plex-Token": config.plex_jeton}
    apres = None
    while True:
        reponse = lire(PLEX_COMMUNAUTE, entetes, corps={"query": FIL_PLEX, "variables": {"apres": apres}})
        fil = ((reponse or {}).get("data") or {}).get("activityFeed") or {}
        for element in fil.get("nodes") or []:
            if element["date"][:10] < depuis:
                return
            item = element.get("metadataItem") or {}
            if item.get("type") != "MOVIE":
                continue
            fiche = lire(f"{PLEX_METADONNEES}/{item['id']}?includeGuids=1", entetes) or {}
            ids = _ids_plex(((fiche.get("MediaContainer") or {}).get("Metadata") or [{}])[0])
            yield {
                "tmdb": int(ids["tmdb"]) if ids.get("tmdb", "").isdigit() else None,
                "imdb": ids.get("imdb"),
                "titre": item.get("title"),
                "date": element["date"],
            }
        page = fil.get("pageInfo") or {}
        if not page.get("hasNextPage"):
            return
        apres = page["endCursor"]


def plex_marquer_vu(config, tmdb_id, lire=lire_json):
    """Marque le film vu dans le compte plex.tv (qu'il soit sur le serveur ou non).
    Renvoie False si plex.tv ne le connaît pas."""
    cle = _cle_plex(config, tmdb_id, lire)
    if not cle:
        return False
    lire(f"https://metadata.provider.plex.tv/actions/scrobble?identifier=tv.plex.provider.metadata"
         f"&key={cle}", {"X-Plex-Token": config.plex_jeton}, methode="PUT")
    return True


def retirer_visionnage(chemin, tmdb_id, date=""):
    """Retire de la liste la ligne (film, date) : une case cochée par erreur.
    Renvoie le nombre de lignes retirées."""
    fichier = Path(chemin)
    if not fichier.is_file():
        return 0
    lignes = fichier.read_text(encoding="utf-8").splitlines(keepends=True)
    def visee(ligne):
        ident, quand = (ligne.rstrip("\n").split("\t") + ["", ""])[:2]
        return not ligne.startswith("#") and ident.strip() == str(tmdb_id) and quand.strip() == date
    gardees = [l for l in lignes if not visee(l)]
    if len(gardees) != len(lignes):
        fichier.write_text("".join(gardees), encoding="utf-8")
    return len(lignes) - len(gardees)


def plex_demarquer(config, tmdb_id, lire=lire_json):
    """Défait plex_marquer_vu. False si plex.tv ne connaît pas le film."""
    cle = _cle_plex(config, tmdb_id, lire)
    if not cle:
        return False
    lire(f"https://metadata.provider.plex.tv/actions/unscrobble?identifier=tv.plex.provider.metadata"
         f"&key={cle}", {"X-Plex-Token": config.plex_jeton}, methode="PUT")
    return True


def lire_marques(chemin):
    """{tmdb: {dates}} des films que Kino a marqués vus dans Plex (marques_plex.tsv)."""
    marques = {}
    fichier = Path(chemin)
    if fichier.is_file():
        for ligne in fichier.read_text(encoding="utf-8").splitlines():
            ident, _, date = ligne.partition("\t")
            if ident.strip().isdigit():
                marques.setdefault(int(ident), set()).add(date.strip()[:10])
    return marques


def sans_echos(visionnages, marques):
    """Écarte les visionnages Plex qui ne sont que l'écho d'un marquage fait par Kino : même
    film, daté du jour du marquage ou du lendemain (fuseau). Visionnages (tmdb, date, titre)."""
    def echo(tmdb_id, date):
        jours = marques.get(tmdb_id) or ()
        return any(date[:10] in (j, (datetime.fromisoformat(j) + timedelta(days=1)).date().isoformat())
                   for j in jours if j)
    return [v for v in visionnages if not (v[1] and echo(v[0], v[1]))]


ENTETE_NOTES = "# Notes personnelles sur 5 : identifiant TMDB, note, titre. Jamais versionné.\n"


def lire_notes(chemin):
    """{tmdb: note sur 5} de notes.tsv (identifiant, note, titre, séparés par des tabulations)."""
    notes = {}
    fichier = Path(chemin)
    if fichier.is_file():
        for ligne in fichier.read_text(encoding="utf-8").splitlines():
            ident, note, *_ = ligne.split("\t") + [""]
            try:
                notes[int(ident)] = float(note)
            except ValueError:
                continue  # en-tête ou ligne incomplète
    return notes


def ecrire_note(chemin, tmdb_id, note, titre=""):
    """Remplace (ou ajoute) la note d'un film dans notes.tsv, sans toucher aux autres lignes."""
    fichier = Path(chemin)
    lignes = fichier.read_text(encoding="utf-8").splitlines(keepends=True) if fichier.is_file() else [ENTETE_NOTES]
    texte = f"{note:g}"
    nouvelle = f"{tmdb_id}\t{texte}\t{titre}\n"
    for i, ligne in enumerate(lignes):
        if ligne.split("\t", 1)[0] == str(tmdb_id):
            ancien_titre = ligne.rstrip("\n").split("\t")[2:3]
            lignes[i] = f"{tmdb_id}\t{texte}\t{titre or (ancien_titre or [''])[0]}\n"
            break
    else:
        lignes.append(nouvelle)
    fichier.write_text("".join(lignes), encoding="utf-8")


def _cle_plex(config, tmdb_id, lire):
    """ratingKey du film dans le catalogue de plex.tv, ou None."""
    trouves = lire(f"{PLEX_METADONNEES}/matches?type=1&guid=tmdb%3A%2F%2F{int(tmdb_id)}",
                   {"X-Plex-Token": config.plex_jeton}) or {}
    films = (trouves.get("MediaContainer") or {}).get("Metadata") or []
    return films[0]["ratingKey"] if films else None


def plex_noter(config, tmdb_id, note, lire=lire_json):
    """Donne au film la note (sur 5) dans le compte plex.tv, qui note sur 10. False si plex.tv
    ne le connaît pas."""
    cle = _cle_plex(config, tmdb_id, lire)
    if not cle:
        return False
    lire(f"https://metadata.provider.plex.tv/actions/rate?identifier=tv.plex.provider.metadata"
         f"&key={cle}&rating={round(note * 2)}", {"X-Plex-Token": config.plex_jeton}, methode="PUT")
    return True


def lire_pas_vus(chemin):
    """Films écartés de la page Compléter : jamais vus (un identifiant TMDB par ligne)."""
    fichier = Path(chemin)
    if not fichier.is_file():
        return set()
    return {int(l.split("\t")[0]) for l in fichier.read_text(encoding="utf-8").splitlines()
            if l.split("\t")[0].strip().isdigit()}


def noter_pas_vus(chemin, films):
    """Ajoute des films à la liste des jamais vus ; renvoie le nombre d'ajouts."""
    nouveaux = sorted(set(films) - lire_pas_vus(chemin))
    if nouveaux:
        with Path(chemin).open("a", encoding="utf-8") as sortie:
            sortie.write("".join(f"{i}\n" for i in nouveaux))
    return len(nouveaux)


def retirer_des_ids(chemin, film):
    """Retire un identifiant d'une liste (pas_vus.tsv, pas_pour_moi.tsv) ; renvoie True s'il y était."""
    fichier = Path(chemin)
    if not fichier.is_file():
        return False
    lignes = fichier.read_text(encoding="utf-8").splitlines(keepends=True)
    gardees = [l for l in lignes if l.split("\t")[0].strip() != str(film)]
    fichier.write_text("".join(gardees), encoding="utf-8")
    return len(gardees) != len(lignes)
