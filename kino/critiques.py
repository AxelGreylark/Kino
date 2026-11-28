"""Les critiques Chronic'art archivées, lues à la génération du site.

Elles viennent de deux fichiers produits hors du catalogue (commandes chronicart et
rattacher) : critiques.jsonl (le texte) et rattachements.jsonl (le film TMDB de chaque
critique). Le catalogue étant jetable, rien n'est copié dans la base : le site les relit.
Seuls les rattachements « sûr » et « probable » sont gardés.

Les textes appartiennent au magazine et à leurs auteurs : le site n'en montre qu'un extrait
et renvoie à la page d'origine, ou à sa copie dans la Wayback Machine.
"""

import json
import re
from pathlib import Path

CONFIANCES = ("sûr", "probable")
EXTRAIT = 320   # caractères, au plus


def _lignes(chemin):
    """Une entrée par ligne ; on ne coupe que sur « \\n » (les textes contiennent des U+2028)."""
    with open(chemin, encoding="utf-8", newline="") as f:
        return [json.loads(l) for l in f.read().split("\n") if l.strip()]


def extrait(critique, longueur=EXTRAIT):
    """Le chapeau s'il existe, sinon le début du texte, coupé à la fin d'une phrase."""
    texte = re.sub(r"\s+", " ", critique.get("chapeau") or critique.get("texte") or "").strip()
    if len(texte) <= longueur:
        return texte
    coupe = texte[:longueur]
    fin = max(coupe.rfind(". "), coupe.rfind("! "), coupe.rfind("? "), coupe.rfind("… "))
    if fin >= longueur // 2:
        return coupe[:fin + 1]
    return coupe[:coupe.rfind(" ")].rstrip(",;:") + "…"


def archive(lien):
    return f"https://web.archive.org/web/2024/{lien}" if lien else None


def charger(dossier):
    """{film TMDB: [critiques, de la plus ancienne à la plus récente]} ; {} sans archive."""
    dossier = Path(dossier).expanduser()
    textes, liens = dossier / "critiques.jsonl", dossier / "rattachements.jsonl"
    if not (textes.is_file() and liens.is_file()):
        return {}
    films = {r["id"]: r["tmdb"] for r in _lignes(liens) if r.get("tmdb") and r.get("confiance") in CONFIANCES}
    resultat = {}
    for c in _lignes(textes):
        film = films.get(c["id"])
        if not film:
            continue
        resultat.setdefault(film, []).append({
            "id": c["id"], "titre": c.get("titre"), "auteur": c.get("auteur"),
            "date": c.get("date"), "lien": c.get("lien"), "archive": archive(c.get("lien")),
            "extrait": extrait(c),
        })
    for liste in resultat.values():
        liste.sort(key=lambda c: c["date"] or "")
    return resultat


def plumes(critiques, vus):
    """[(auteur, [films vus qu'il a critiqués])], des plus présents aux moins présents."""
    par_auteur = {}
    for film in vus:
        for c in critiques.get(film) or []:
            if c["auteur"]:
                par_auteur.setdefault(c["auteur"], [])
                if film not in par_auteur[c["auteur"]]:
                    par_auteur[c["auteur"]].append(film)
    return sorted(par_auteur.items(), key=lambda e: (-len(e[1]), e[0]))
