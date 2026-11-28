"""Réglages lus dans l'environnement, complétés par un fichier .env."""

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Config:
    tmdb_jeton: str = ""
    tmdb_cle: str = ""
    trakt_client_id: str = ""
    trakt_utilisateur: str = ""
    trakt_jeton: str = ""
    plex_url: str = ""
    plex_jeton: str = ""
    plex_depuis: str = ""
    langue: str = "fr-FR"
    base: str = "kino.sqlite"
    vus: str = "vus.tsv"
    notes: str = "notes.tsv"
    marques_plex: str = "marques_plex.tsv"
    pas_vus: str = "pas_vus.tsv"
    pas_pour_moi: str = "pas_pour_moi.tsv"
    interesses: str = "interesses.tsv"
    plex_copie: str = "plex.json"
    site: str = "site"
    distant: str = ""
    momo: str = "momo.json"
    chronicart: str = str(Path.home() / "Chronicart")   # critiques.jsonl et rattachements.jsonl
    momo_index: str = ""
    momo_modele: str = "gemma4:26b-mlx"
    seerr_url: str = "http://127.0.0.1:5055"
    seerr_cle: str = ""
    radarr_url: str = "http://127.0.0.1:7878"
    radarr_config: str = "/opt/mediabox/config/radarr/config.xml"   # sa clé d'API y est lue
    nas_films: str = "/mnt/nas-film"   # les films du NAS, vus depuis la mediabox


def lire_env(chemin):
    valeurs = {}
    fichier = Path(chemin)
    if not fichier.is_file():
        return valeurs
    for ligne in fichier.read_text(encoding="utf-8").splitlines():
        ligne = ligne.strip()
        if not ligne or ligne.startswith("#") or "=" not in ligne:
            continue
        nom, valeur = ligne.split("=", 1)
        valeurs[nom.strip()] = valeur.strip().strip("\"'")
    return valeurs


def charger(env=None, fichier=".env"):
    """L'environnement l'emporte sur le fichier .env."""
    v = {**lire_env(fichier), **(os.environ if env is None else env)}
    return Config(
        tmdb_jeton=v.get("TMDB_JETON", ""),
        tmdb_cle=v.get("TMDB_CLE", ""),
        trakt_client_id=v.get("TRAKT_CLIENT_ID", ""),
        trakt_utilisateur=v.get("TRAKT_UTILISATEUR", ""),
        trakt_jeton=v.get("TRAKT_JETON", ""),
        plex_url=v.get("PLEX_URL", "").rstrip("/"),
        plex_jeton=v.get("PLEX_JETON", ""),
        plex_depuis=v.get("PLEX_DEPUIS", ""),
        langue=v.get("KINO_LANGUE", "") or "fr-FR",
        base=v.get("KINO_BASE", "") or "kino.sqlite",
        vus=v.get("KINO_VUS", "") or "vus.tsv",
        notes=v.get("KINO_NOTES", "") or "notes.tsv",
        marques_plex=v.get("KINO_MARQUES_PLEX", "") or "marques_plex.tsv",
        pas_vus=v.get("KINO_PAS_VUS", "") or "pas_vus.tsv",
        pas_pour_moi=v.get("KINO_PAS_POUR_MOI", "") or "pas_pour_moi.tsv",
        interesses=v.get("KINO_INTERESSES", "") or "interesses.tsv",
        plex_copie=v.get("KINO_PLEX_COPIE", "") or "plex.json",
        site=v.get("KINO_SITE", "") or "site",
        distant=v.get("KINO_DISTANT", "").rstrip("/"),
        momo=v.get("KINO_MOMO", "") or "momo.json",
        chronicart=v.get("KINO_CHRONICART", "") or str(Path.home() / "Chronicart"),
        momo_index=v.get("MOMO_INDEX", "") or str(Path.home() / "momo-rag" / "index.sqlite"),
        momo_modele=v.get("MOMO_MODELE", "") or "gemma4:26b-mlx",
        seerr_url=(v.get("SEERR_URL", "") or "http://127.0.0.1:5055").rstrip("/"),
        seerr_cle=v.get("SEERR_CLE", ""),
        radarr_url=(v.get("RADARR_URL", "") or "http://127.0.0.1:7878").rstrip("/"),
        radarr_config=v.get("RADARR_CONFIG", "") or "/opt/mediabox/config/radarr/config.xml",
        nas_films=v.get("NAS_FILMS", "") or "/mnt/nas-film",
    )
