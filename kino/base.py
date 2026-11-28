"""Schéma de la base. Le catalogue se reconstruit ; seul le cache persiste."""

import sqlite3

# Postes retenus pour relier les films entre eux (noms de TMDB).
POSTES_CLES = {
    "Director",
    "Director of Photography",
    "Editor",
    "Original Music Composer",
    "Screenplay",
    "Writer",
    "Story",
    "Production Design",
    "Costume Design",
}
# Dans la distribution, seuls les premiers rôles comptent comme liens.
ROLES_CLES = 5

SCHEMA = """
CREATE TABLE IF NOT EXISTS cache (
    cle   TEXT PRIMARY KEY,
    corps TEXT NOT NULL,
    date  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS film (
    tmdb_id        INTEGER PRIMARY KEY,
    imdb_id        TEXT,
    titre          TEXT NOT NULL,
    titre_original TEXT,
    date_sortie    TEXT,
    annee          INTEGER,
    duree          INTEGER,
    pays           TEXT,
    langue         TEXT,
    synopsis       TEXT,
    affiche        TEXT,
    votes          INTEGER,
    saga_id        INTEGER,
    saga           TEXT,
    bande_annonce  TEXT,                       -- clé de la vidéo YouTube
    note           REAL,                       -- moyenne des spectateurs sur TMDB, sur 10
    box_office     INTEGER,                    -- recettes mondiales en dollars (Wikidata)
    budget         INTEGER,                    -- en dollars (Wikidata)
    rotten         INTEGER,                    -- Rotten Tomatoes, % de critiques positives (Wikidata)
    metacritic     INTEGER,                    -- sur 100 (Wikidata)
    independant    INTEGER NOT NULL DEFAULT 0,
    premier_film   INTEGER NOT NULL DEFAULT 0,  -- 1 : premier long métrage de son réalisateur
    studios        TEXT,                       -- sociétés de production TMDB, séparées par |
    telerama       INTEGER,                    -- note Télérama en T (4 Bravo … 0 Bof, −1 Hélas)
    cahiers_annee  INTEGER,                    -- dans le top 10 des Cahiers du cinéma de cette année
    cahiers_rang   INTEGER,                    -- à ce rang (1 à 10)
    chronicart     INTEGER,                    -- note de Chronicart sur 5
    nyt_rang       INTEGER,
    sortie_fr      TEXT,                       -- sortie en salle en France (TMDB release_dates), si connue                    -- rang dans les 100 meilleurs films du siècle du NYT
    mots_cles      TEXT,                       -- mots-clés TMDB (en anglais), séparés par |
    recompense     TEXT,
    selection      TEXT,                       -- festivals où le film a été sélectionné, séparés par « · »                       -- prix de festival, séparés par « · » (Wikidata)  -- cinéma indépendant (mot-clé ou distributeur TMDB)
    itunes         TEXT,                       -- page iTunes, si sorti depuis peu en vidéo
    allocine       TEXT,                       -- identifiant AlloCiné, pour les séances (Wikidata)
    genres         TEXT,                       -- identifiants de genres TMDB, séparés par des virgules
    dans_plex      INTEGER NOT NULL DEFAULT 0,
    a_l_affiche    INTEGER NOT NULL DEFAULT 0,  -- en salle en France en ce moment
    complet        INTEGER NOT NULL DEFAULT 0  -- 1 : générique entier ; 0 : connu par une filmographie
);
CREATE TABLE IF NOT EXISTS personne (
    tmdb_id       INTEGER PRIMARY KEY,
    imdb_id       TEXT,
    nom           TEXT NOT NULL,
    metier        TEXT,
    naissance     TEXT,
    deces         TEXT,
    lieu          TEXT,
    biographie    TEXT,
    bio_source    TEXT,                    -- page Wikipédia d'où vient la biographie
    wikidata      TEXT,
    photo         TEXT,
    genre         INTEGER,                 -- TMDB : 0 inconnu, 1 femme, 2 homme, 3 non binaire
    filmographie  INTEGER NOT NULL DEFAULT 0  -- 1 : toute sa filmographie est dans la base
);
CREATE TABLE IF NOT EXISTS credit (
    film_id     INTEGER NOT NULL REFERENCES film(tmdb_id),
    personne_id INTEGER NOT NULL REFERENCES personne(tmdb_id),
    departement TEXT NOT NULL,
    poste       TEXT NOT NULL,
    role        TEXT NOT NULL DEFAULT '',
    ordre       INTEGER,
    cle         INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (film_id, personne_id, departement, poste, role)
);
CREATE INDEX IF NOT EXISTS credit_personne ON credit(personne_id);
CREATE TABLE IF NOT EXISTS visionnage (
    film_id INTEGER NOT NULL REFERENCES film(tmdb_id),
    date    TEXT NOT NULL,
    source  TEXT NOT NULL,
    PRIMARY KEY (film_id, date, source)
);
CREATE TABLE IF NOT EXISTS note (
    film_id INTEGER PRIMARY KEY REFERENCES film(tmdb_id),
    note    INTEGER NOT NULL,
    date    TEXT
);
CREATE TABLE IF NOT EXISTS lien_film (
    film_a INTEGER NOT NULL REFERENCES film(tmdb_id),
    film_b INTEGER NOT NULL REFERENCES film(tmdb_id),
    type   TEXT NOT NULL,
    source TEXT NOT NULL,
    PRIMARY KEY (film_a, film_b, type)
);
-- oeuvre : une saga compte pour une seule oeuvre (identifiant négatif, pour ne pas croiser
-- ceux des films), afin que neuf volets d'une même équipe ne fassent pas neuf liens.
DROP VIEW IF EXISTS vu;
CREATE VIEW vu AS
    SELECT v.film_id, COUNT(*) AS fois, MAX(v.date) AS dernier,
           COALESCE(-f.saga_id, v.film_id) AS oeuvre
    FROM visionnage v LEFT JOIN film f ON f.tmdb_id = v.film_id GROUP BY v.film_id;
"""

TABLES_CATALOGUE = ("lien_film", "note", "visionnage", "credit", "personne", "film")


def ouvrir(chemin):
    con = sqlite3.connect(chemin)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    return con


def vider_catalogue(con):
    """Supprime puis recrée les tables du catalogue : elles suivent ainsi le schéma
    courant. Le cache, lui, est gardé."""
    for table in TABLES_CATALOGUE:
        con.execute(f"DROP TABLE IF EXISTS {table}")
    con.executescript(SCHEMA)
