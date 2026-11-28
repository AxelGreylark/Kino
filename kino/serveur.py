"""Sert le site, note dans vus.tsv les films marqués vus depuis leur fiche (et dans
pas_pour_moi.tsv, interesses.tsv ceux écartés ou qui m'intéressent), et transmet à
Seerr les films demandés (la clé SEERR_CLE reste ici, jamais dans les pages).
Tourne sur la mediabox, derrière tailscale serve :
python3 -m kino.serveur --site /opt/kino/site --vus /opt/kino/vus.tsv"""

import argparse
import json
import os
import re
import subprocess
import threading
from datetime import date
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .config import charger
from .reseau import ErreurReseau, lire_json
from .sources import (ecrire_note, liste_visionnages, lire_notes, lire_pas_vus, noter_pas_vus, retirer_des_ids, noter_visionnages, plex_demarquer, plex_marquer_vu,
                      plex_noter, retirer_visionnage)

DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
VERROU = threading.Lock()


def noter(vus, demande):
    """Ajoute à la liste un film {film, date, titre} marqué vu ; date vide si inconnue.
    Renvoie le nombre de lignes ajoutées (0 si déjà noté). ValueError si la demande est mal formée."""
    film, date = demande["film"], demande.get("date") or ""
    if not isinstance(film, int) or film <= 0 or not isinstance(date, str) or (date and not DATE.fullmatch(date)):
        raise ValueError(demande)
    titre = " ".join(str(demande.get("titre") or "").split())  # ni tabulation ni retour à la ligne
    with VERROU:
        return noter_visionnages(vus, [(film, date, titre)])


# mediaInfo.status de Seerr : 2 en attente, 3 en cours, 4 en partie disponible, 5 disponible.
STATUTS_SEERR = {2: "demandé", 3: "demandé", 4: "disponible", 5: "disponible"}


def _identifiant(film):
    film = int(film)
    if film <= 0:
        raise ValueError(film)
    return film


def seerr_statut(config, film, lire=lire_json):
    """« disponible », « demandé » ou « absent »."""
    fiche = lire(f"{config.seerr_url}/api/v1/movie/{_identifiant(film)}", {"X-Api-Key": config.seerr_cle})
    return STATUTS_SEERR.get(((fiche or {}).get("mediaInfo") or {}).get("status"), "absent")


MEDIA = "/data/media"   # où Radarr range les films sur la mediabox, avant que le NAS ne les tire
VIDEOS = (".mkv", ".mp4", ".m4v", ".avi", ".ts")


def _cle_radarr(config):
    try:
        return re.search(r"<ApiKey>([^<]+)", Path(config.radarr_config).read_text()).group(1)
    except (OSError, AttributeError):
        return None


def fichiers_serveur(dossier):
    """{chemin: taille} des vidéos de ce dossier encore sur la mediabox."""
    if not dossier or not str(dossier).startswith(MEDIA) or not os.path.isdir(dossier):
        return {}
    return {os.path.join(racine, f): os.path.getsize(os.path.join(racine, f))
            for racine, _, noms in os.walk(dossier) for f in noms if f.lower().endswith(VIDEOS)}


def transfert_en_cours():
    """(fichier, octets déjà envoyés) que le NAS tire en ce moment : le rsync qui envoie depuis la
    mediabox a le fichier ouvert, sa position est l'avancement. (None, 0) sinon."""
    pids = subprocess.run(["pgrep", "-f", "rsync --server --sender"], capture_output=True, text=True).stdout.split()
    for pid in pids:
        try:
            for fd in os.listdir(f"/proc/{pid}/fd"):
                chemin = os.readlink(f"/proc/{pid}/fd/{fd}")
                if chemin.startswith(MEDIA) and os.path.isfile(chemin):
                    return chemin, int(re.search(r"pos:\s+(\d+)", Path(f"/proc/{pid}/fdinfo/{fd}").read_text()).group(1))
        except (OSError, AttributeError):
            continue
    return None, 0


SRT_FR = re.compile(r"\.(fr|fre|fra|french)(\.[a-z]+)*\.srt$", re.I)
VERSION_SOUS_TITREE = re.compile(r"\b(VOSTFR|SUBFRENCH|SUBFR|VOST)\b", re.I)
VERSION_FRANCAISE = re.compile(r"\b(MULTI|FRENCH|TRUEFRENCH|VFF|VFQ|VF2|VFI)\b", re.I)


def _d_apres_le_nom(nom):
    """Ce qu'annonce le nom d'une version : sous-titres, ou audio français (souvent avec sous-titres)."""
    if VERSION_SOUS_TITREE.search(nom or ""):
        return "Sous-titres français annoncés dans la version"
    if VERSION_FRANCAISE.search(nom or ""):
        return "Version française annoncée (audio, souvent avec sous-titres)"
    return None


def srt_francais(dossier):
    """Les sous-titres français posés à côté du film (ajoutés par la recherche automatique ou livrés)."""
    if not dossier or not os.path.isdir(dossier):
        return []
    return [f for _, _, noms in os.walk(dossier) for f in noms if SRT_FR.search(f)]


def suivi(config, film, lire=lire_json, fichiers=fichiers_serveur, en_cours=transfert_en_cours, srt=srt_francais):
    """Où en est un film, de la demande à Plex : {"statut", "progression"} avec statut « absent »,
    « demandé », « trouvé » (Radarr a une version en file), « téléchargement », « transfert » (sur la
    mediabox, en attente ou en cours vers le NAS) ou « disponible » ; progression en %, ou None.
    Sans Radarr joignable, seulement ce qu'en dit Seerr. Et « sous_titres » : ce qu'on sait des
    sous-titres français à cette étape (le nom de la version, puis l'analyse du fichier par Radarr,
    puis les .srt à côté du film sur la mediabox ou le NAS), ou None."""
    etat = {"statut": seerr_statut(config, film, lire), "progression": None}
    cle = _cle_radarr(config)
    if not cle or etat["statut"] == "absent":
        return etat
    try:
        films = lire(f"{config.radarr_url}/api/v3/movie?tmdbId={_identifiant(film)}", {"X-Api-Key": cle}) or []
        if not films:
            return etat
        radarr = films[0]
        file = (lire(f"{config.radarr_url}/api/v3/queue?movieIds={radarr['id']}&pageSize=20", {"X-Api-Key": cle})
                or {}).get("records") or []
    except ErreurReseau:
        return etat
    if file:
        r = file[0]
        taille, reste = r.get("size") or 0, r.get("sizeleft") or 0
        annonce = _d_apres_le_nom(r.get("title")) or "Sous-titres français non annoncés : cherchés une fois le film sur le NAS"
        if r.get("trackedDownloadState") in ("importPending", "importing", "imported"):
            return {"statut": "téléchargement", "progression": 100, "sous_titres": annonce}
        if taille and reste < taille:
            return {"statut": "téléchargement", "progression": round(100 * (1 - reste / taille)), "sous_titres": annonce}
        return {"statut": "trouvé", "progression": None, "sous_titres": annonce}
    sur_serveur = fichiers(radarr.get("path"))
    if sur_serveur:
        chemin, envoye = en_cours()
        progression = round(100 * envoye / sur_serveur[chemin]) if chemin in sur_serveur and sur_serveur[chemin] else None
        try:
            fiches = lire(f"{config.radarr_url}/api/v3/moviefile?movieId={radarr['id']}", {"X-Api-Key": cle}) or []
        except ErreurReseau:
            fiches = []
        langues = " / ".join(((f.get("mediaInfo") or {}).get("subtitles") or "") for f in fiches)
        if re.search(r"\b(french|français|fre|fra)\b", langues, re.I) or srt(radarr.get("path")):
            sous_titres = "Sous-titres français présents"
        else:
            sous_titres = (_d_apres_le_nom(" ".join(f.get("sceneName") or f.get("relativePath") or "" for f in fiches))
                           or "Pas de sous-titres français dans le fichier : cherchés une fois sur le NAS")
        return {"statut": "transfert", "progression": progression, "sous_titres": sous_titres}
    if etat["statut"] == "disponible":
        sur_nas = os.path.join(config.nas_films, os.path.basename(radarr.get("path") or "")) if radarr.get("path") else None
        if sur_nas and os.path.isdir(sur_nas):
            nom = " ".join(os.listdir(sur_nas))
            etat["sous_titres"] = ("Sous-titres français présents" if srt(sur_nas)
                                   else _d_apres_le_nom(nom) or "Sous-titres français pas encore trouvés (recherche toutes les heures)")
    return etat


def seerr_demander(config, film, lire=lire_json):
    lire(f"{config.seerr_url}/api/v1/request", {"X-Api-Key": config.seerr_cle},
         corps={"mediaType": "movie", "mediaId": _identifiant(film)})


def marquer_plex(config, demande, aujourdhui, lire=lire_json):
    """Marque aussi le film vu dans Plex, et le note dans marques_plex.tsv pour que le sync
    ne réimporte pas ce marquage comme un nouveau visionnage. True si Plex a suivi."""
    if not (config and config.plex_jeton):
        return False
    try:
        if not plex_marquer_vu(config, demande["film"], lire):
            return False
    except ErreurReseau:
        return False
    with VERROU, open(config.marques_plex, "a", encoding="utf-8") as journal:
        journal.write(f"{int(demande['film'])}\t{aujourdhui}\n")
    return True


def decocher(config, vus, demande, lire=lire_json):
    """Retire un film coché « vu, date inconnue » par erreur, et le démarque dans Plex."""
    film = _identifiant(demande["film"])
    with VERROU:
        retire = retirer_visionnage(vus, film, "")
    if retire and config and config.plex_jeton:
        try:
            plex_demarquer(config, film, lire)
        except ErreurReseau:
            pass
    return retire


def basculer(config, chemin, demande):
    """« Pas pour moi » (écarté des recommandations) ou « M'intéresse » (pèse en leur faveur) :
    marque le film dans une liste et le retire de l'autre, ou l'en retire s'il faut annuler.
    Renvoie True si le film est marqué."""
    film = _identifiant(demande["film"])
    liste, autre = ((config.pas_pour_moi, config.interesses) if chemin == "/pas-pour-moi"
                    else (config.interesses, config.pas_pour_moi))
    with VERROU:
        if demande.get("annuler"):
            retirer_des_ids(liste, film)
            return False
        noter_pas_vus(liste, [film])
        retirer_des_ids(autre, film)
    return True


NOTES_PERMISES = {n / 2 for n in range(1, 11)}  # ½ à 5 étoiles


def noter_film(config, demande, lire=lire_json):
    """Écrit la note (sur 5, par demi-étoiles) dans notes.tsv, puis la transmet à Plex.
    Renvoie True si Plex a suivi. ValueError si la demande est mal formée."""
    film, note = _identifiant(demande["film"]), demande["note"]
    if isinstance(note, bool) or not isinstance(note, (int, float)) or note not in NOTES_PERMISES:
        raise ValueError(note)
    titre = " ".join(str(demande.get("titre") or "").split())
    with VERROU:
        ecrire_note(config.notes, film, note, titre)
    if not config.plex_jeton:
        return False
    try:
        return plex_noter(config, film, note, lire)
    except ErreurReseau:
        return False


def gestionnaire(site, vus, config=None):
    class Gestionnaire(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=site, **kwargs)

        def repondre(self, valeur):
            corps = json.dumps(valeur, ensure_ascii=False).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(corps)))
            self.end_headers()
            self.wfile.write(corps)

        def do_GET(self):
            adresse = urlsplit(self.path)
            if adresse.path == "/vus":  # ce qui est déjà coché, noté, écarté depuis la génération
                return self.repondre({"vus": sorted({v["tmdb"] for v in liste_visionnages(vus)}),
                                      "notes": lire_notes(config.notes) if config else {},
                                      "ecartes": sorted(lire_pas_vus(config.pas_pour_moi)) if config else [],
                                      "interesses": sorted(lire_pas_vus(config.interesses)) if config else []})
            if adresse.path == "/note" and config:
                try:
                    film = _identifiant(parse_qs(adresse.query)["film"][0])
                except (ValueError, KeyError):
                    return self.send_error(400)
                return self.repondre({"note": lire_notes(config.notes).get(film)})
            if adresse.path != "/seerr":
                return super().do_GET()
            if not (config and config.seerr_cle):
                return self.send_error(503)
            try:
                return self.repondre(suivi(config, parse_qs(adresse.query)["film"][0]))
            except (ValueError, KeyError):
                return self.send_error(400)
            except ErreurReseau:
                return self.send_error(502)

        def do_POST(self):
            if self.path not in ("/vu", "/pas-vu", "/pas-vus", "/pas-pour-moi", "/interesse", "/seerr", "/note"):
                return self.send_error(404)
            try:
                longueur = int(self.headers.get("Content-Length") or 0)
                demande = json.loads(self.rfile.read(min(longueur, 10_000)))
                if self.path in ("/pas-pour-moi", "/interesse"):  # {film, annuler?}
                    return self.repondre({"marque": basculer(config, self.path, demande)})
                if self.path == "/pas-vus":  # « aucun de ceux-là » sur la page Compléter
                    films = [_identifiant(i) for i in demande["films"]]
                    with VERROU:
                        return self.repondre({"ajoutes": noter_pas_vus(config.pas_vus, films)})
                if self.path == "/pas-vu":
                    return self.repondre({"retire": decocher(config, vus, demande)})
                if self.path == "/note":
                    if not config:
                        return self.send_error(503)
                    return self.repondre({"note": demande["note"], "plex": noter_film(config, demande)})
                if self.path == "/vu":
                    ajoute = noter(vus, demande)
                    return self.repondre({"ajoute": ajoute,
                                          "plex": marquer_plex(config, demande, date.today().isoformat())})
                if not (config and config.seerr_cle):
                    return self.send_error(503)
                seerr_demander(config, demande["film"])
                return self.repondre({"statut": "demandé", "progression": None})
            except (ValueError, KeyError, TypeError):
                return self.send_error(400)
            except ErreurReseau:
                return self.send_error(502)

    return Gestionnaire


def main():
    args = argparse.ArgumentParser()
    args.add_argument("--site", required=True)
    args.add_argument("--vus", required=True)
    args.add_argument("--port", type=int, default=8098)
    args = args.parse_args()
    # .env du dossier de travail (/opt/kino) : SEERR_CLE (et SEERR_URL si Seerr n'est pas sur :5055),
    # PLEX_JETON pour marquer vus et noter dans Plex les films marqués et notés ici.
    config = charger()
    config.notes = str(Path(args.vus).with_name("notes.tsv"))
    config.pas_vus = str(Path(args.vus).with_name("pas_vus.tsv"))
    config.pas_pour_moi = str(Path(args.vus).with_name("pas_pour_moi.tsv"))
    config.interesses = str(Path(args.vus).with_name("interesses.tsv"))
    if config.plex_jeton:
        open(config.marques_plex, "a").close()  # existe toujours : le sync le rapatrie
    ThreadingHTTPServer(("127.0.0.1", args.port), gestionnaire(args.site, args.vus, config)).serve_forever()


if __name__ == "__main__":
    main()
