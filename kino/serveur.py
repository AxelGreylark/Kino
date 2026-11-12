"""Sert le site et note dans vus.tsv les films marqués vus depuis leur fiche.
Tourne sur la mediabox, derrière tailscale serve :
python3 -m kino.serveur --site /opt/kino/site --vus /opt/kino/vus.tsv"""

import argparse
import json
import re
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

from .sources import noter_visionnages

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


def gestionnaire(site, vus):
    class Gestionnaire(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=site, **kwargs)

        def do_POST(self):
            if self.path != "/vu":
                return self.send_error(404)
            try:
                longueur = int(self.headers.get("Content-Length") or 0)
                ajoute = noter(vus, json.loads(self.rfile.read(min(longueur, 10_000))))
            except (ValueError, KeyError, TypeError):
                return self.send_error(400)
            corps = json.dumps({"ajoute": ajoute}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(corps)))
            self.end_headers()
            self.wfile.write(corps)

    return Gestionnaire


def main():
    args = argparse.ArgumentParser()
    args.add_argument("--site", required=True)
    args.add_argument("--vus", required=True)
    args.add_argument("--port", type=int, default=8098)
    args = args.parse_args()
    ThreadingHTTPServer(("127.0.0.1", args.port), gestionnaire(args.site, args.vus)).serve_forever()


if __name__ == "__main__":
    main()
