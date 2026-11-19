"""Sorties récentes sur iTunes France : les classements de films (général et par genre),
dont on garde les films sortis en salle depuis peu, retrouvés sur TMDB par titre et année."""

from datetime import date, timedelta

from .reseau import ErreurReseau, lire_json
from .tmdb import choisir

CLASSEMENT = "https://itunes.apple.com/fr/rss/topmovies/limit=200/{genre}json"
GENRES = [None, *range(4401, 4433)]  # le classement général, puis chaque genre iTunes
RECENT = 270                         # jours depuis la sortie en salle


def _entrees(lire, journal):
    for genre in GENRES:
        try:
            flux = lire(CLASSEMENT.format(genre=f"genre={genre}/" if genre else ""), {}) or {}
        except ErreurReseau as erreur:
            journal(f"iTunes : classement {genre or 'général'} injoignable ({erreur})")
            continue
        entrees = (flux.get("feed") or {}).get("entry") or []
        yield from [entrees] if isinstance(entrees, dict) else entrees  # une entrée seule n'est pas en liste


def sorties(tmdb, aujourdhui=None, lire=lire_json, journal=print):
    """[(identifiant TMDB, page iTunes)] des films du classement iTunes sortis en salle depuis
    RECENT jours. Les classements changent chaque jour : jamais en cache ; la recherche TMDB, si."""
    depuis = (date.fromisoformat(aujourdhui) if aujourdhui else date.today()) - timedelta(days=RECENT)
    vus, trouves = set(), []
    for e in _entrees(lire, journal):
        ident = ((e.get("id") or {}).get("attributes") or {}).get("im:id")
        sortie = ((e.get("im:releaseDate") or {}).get("label") or "")[:10]
        if not ident or ident in vus or not sortie or sortie < depuis.isoformat():
            continue
        vus.add(ident)
        titre, annee = (e.get("im:name") or {}).get("label") or "", int(sortie[:4])
        lien = ((e.get("link") or {}).get("attributes") or {}).get("href") if isinstance(e.get("link"), dict) else None
        resultats = (tmdb.obtenir("/search/movie", query=titre, language=tmdb.config.langue) or {}).get("results") or []
        film = choisir(resultats, titre, annee) or choisir(resultats, titre, annee - 1)
        if film:
            trouves.append((film["id"], lien or f"https://itunes.apple.com/fr/movie/id{ident}"))
    return trouves
