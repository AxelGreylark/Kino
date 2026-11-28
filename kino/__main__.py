"""Ligne de commande : python3 -m kino <commande>."""

import argparse

from . import chronicart, rattacher, requetes
from .base import ouvrir
from .catalogue import construire
from .config import charger
from .sources import plex_films, trakt_notes, trakt_visionnages
from .tmdb import TMDB


def cmd_sync(con, config, args):
    avec_trakt = bool(config.trakt_client_id) and not args.sans_trakt
    avec_plex = bool(config.plex_url) and not args.sans_plex
    if not (avec_trakt or avec_plex):
        raise SystemExit("Aucune source : renseigner Trakt (TRAKT_CLIENT_ID, TRAKT_UTILISATEUR)"
                         " ou Plex (PLEX_URL, PLEX_JETON) dans .env")
    tmdb = TMDB(con, config, fraicheur_jours=args.fraicheur)
    plex = list(plex_films(config)) if avec_plex else []
    if plex:
        print(f"Plex : {len(plex)} films, dont {sum(p['vu'] for p in plex)} vus")
    visionnages = list(trakt_visionnages(config)) if avec_trakt else []
    if avec_trakt:
        print(f"Trakt : {len(visionnages)} visionnages")
    if not visionnages and not any(p["vu"] for p in plex):
        raise SystemExit("Aucun film vu dans les sources lues. Le catalogue n'a pas été modifié.")
    ignores = construire(
        con, config, tmdb,
        visionnages=visionnages,
        notes=list(trakt_notes(config)) if avec_trakt else [],
        plex=plex, seuil=args.seuil,
    )
    print(f"{tmdb.appels} appels à TMDB (le reste vient du cache)")
    if ignores:
        print(f"{len(ignores)} titres sans identifiant TMDB, laissés de côté : " + ", ".join(ignores[:20]))
    cmd_stats(con, config, args)


def cmd_stats(con, config, args):
    for nom, valeur in requetes.stats(con).items():
        print(f"{valeur:>8}  {nom}")


def cmd_techniciens(con, config, args):
    for l in requetes.techniciens(con, args.n, args.departement, args.poste):
        print(f"{l['films']:>4}  {l['nom']} — {l['postes']}")


def cmd_duos(con, config, args):
    for l in requetes.duos(con, args.n, args.minimum, args.distribution):
        total = f" sur {l['communs']} films en commun" if l["communs"] else ""
        print(f"{l['vus']:>4} vus{total}  {l['a']} ({l['postes_a']}) + {l['b']} ({l['postes_b']})")


def cmd_a_voir(con, config, args):
    for l in requetes.a_voir(con, args.n, args.votes):
        plex = "  [dans Plex]" if l["dans_plex"] else ""
        print(f"{l['score']:>4}  {l['titre']} ({l['annee']}){plex}\n        " + " · ".join(l["raisons"]))


def cmd_personne(con, config, args):
    p = requetes.personne(con, args.nom)
    if not p:
        raise SystemExit(f"Personne ne correspond à « {args.nom} »")
    total = f" sur {p['total']}" if p["total"] else " (filmographie non chargée)"
    print(f"{p['nom']} — {p['metier'] or '?'} — {p['vus']} vus{total}")
    for f in p["films"]:
        print(f"  {'✓' if f['vu'] else ' '} {f['annee'] or '    '}  {f['titre']} — {f['postes']}")


def cmd_chronicart(con, config, args):
    bilan = chronicart.extraire(args.dossier, args.sortie or args.dossier, tout=args.tout)
    print(f"{bilan['critiques']} critiques sur {bilan['articles lus']} articles lus"
          f" ({bilan['sans texte']} de moins de 50 mots), {bilan['images']} images à télécharger")
    print("Par année : " + ", ".join(f"{a} {n}" for a, n in bilan["par année"].items()))
    print("Auteurs : " + ", ".join(f"{a} ({n})" for a, n in bilan["auteurs"]))


def cmd_rattacher(con, config, args):
    from pathlib import Path
    critiques = Path(args.critiques).expanduser()
    sortie = Path(args.sortie).expanduser() if args.sortie else critiques.with_name("rattachements.jsonl")
    cache = ouvrir(str(sortie.with_name("tmdb-cache.sqlite")))
    try:
        _, bilan = rattacher.rattacher(critiques, sortie, TMDB(cache, config, fraicheur_jours=365))
    finally:
        cache.close()
    print(" · ".join(f"{n} {c}" for c, n in sorted(bilan.items(), key=lambda x: -x[1])) + f"  → {sortie}")


def main(argv=None):
    parseur = argparse.ArgumentParser(prog="kino", description=__doc__)
    sous = parseur.add_subparsers(dest="commande", required=True)

    s = sous.add_parser("sync", help="reconstruire le catalogue depuis Trakt, Plex et TMDB")
    s.add_argument("--seuil", type=int, default=2,
                   help="charger la filmographie de qui revient dans au moins N films vus (2)")
    s.add_argument("--fraicheur", type=int, default=30, help="durée de vie du cache TMDB, en jours (30)")
    s.add_argument("--sans-plex", action="store_true")
    s.add_argument("--sans-trakt", action="store_true")
    s.set_defaults(action=cmd_sync)

    sous.add_parser("stats", help="taille du catalogue").set_defaults(action=cmd_stats)

    s = sous.add_parser("techniciens", help="qui revient le plus derrière la caméra")
    s.add_argument("-n", type=int, default=30)
    s.add_argument("--departement", help="nom TMDB : Camera, Editing, Sound, Art…")
    s.add_argument("--poste", help="nom TMDB : « Director of Photography », Editor…")
    s.set_defaults(action=cmd_techniciens)

    s = sous.add_parser("duos", help="les couples qui reviennent")
    s.add_argument("-n", type=int, default=30)
    s.add_argument("--minimum", type=int, default=2, help="films vus en commun (2)")
    s.add_argument("--distribution", action="store_true", help="garder aussi les couples d'interprètes")
    s.set_defaults(action=cmd_duos)

    s = sous.add_parser("a-voir", help="films non vus les plus reliés aux films vus")
    s.add_argument("-n", type=int, default=30)
    s.add_argument("--votes", type=int, default=20, help="écarter les films à moins de N votes TMDB (20)")
    s.set_defaults(action=cmd_a_voir)

    s = sous.add_parser("personne", help="fiche d'une personne : vus sur total")
    s.add_argument("nom")
    s.set_defaults(action=cmd_personne)

    s = sous.add_parser("chronicart", help="extraire les critiques d'une copie de l'API Chronic'art")
    s.add_argument("dossier", help="dossier contenant posts-*.json et categories.json")
    s.add_argument("--sortie", help="où écrire critiques.jsonl, critiques/ et images.txt (le dossier lui-même)")
    s.add_argument("--tout", action="store_true", help="toutes les rubriques, pas seulement le cinéma")
    s.set_defaults(action=cmd_chronicart, sans_base=True)

    s = sous.add_parser("rattacher", help="relier chaque critique Chronic'art à son film TMDB")
    s.add_argument("critiques", help="critiques.jsonl produit par la commande chronicart")
    s.add_argument("--sortie", help="fichier de résultats (rattachements.jsonl à côté des critiques)")
    s.set_defaults(action=cmd_rattacher, sans_base=True)

    args = parseur.parse_args(argv)
    config = charger()
    if getattr(args, "sans_base", False):
        return args.action(None, config, args)
    con = ouvrir(config.base)
    try:
        args.action(con, config, args)
    finally:
        con.close()


if __name__ == "__main__":
    main()
