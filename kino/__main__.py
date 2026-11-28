"""Ligne de commande : python3 -m kino <commande>."""

import argparse
import json
from datetime import date
from pathlib import Path

from . import chronicart, critiques, distant, itunes, momo, rattacher, requetes, site, telerama
from .base import ouvrir
from .catalogue import construire, lire_nyt
from .config import charger
from .reseau import ErreurReseau, lire_json
from .sources import (lire_marques, lire_notes, lire_pas_vus, liste_visionnages, noter_visionnages, plex_films, plex_historique,
                      sans_echos, trakt_notes, trakt_visionnages)
from .tmdb import TMDB, choisir


def lire_bibliotheque_plex(config):
    """Les films du serveur Plex ; s'il ne répond pas (Mac hors de la maison, ou sync lancé par
    launchd sans l'accès au réseau local), la dernière liste lue, gardée dans plex.json."""
    copie = Path(config.plex_copie)
    try:
        films = list(plex_films(config))
    except ErreurReseau as erreur:
        if not copie.is_file():
            print(f"Plex injoignable ({erreur}) et pas de copie : bibliothèque laissée de côté")
            return []
        print(f"Plex injoignable ({erreur}) : dernière liste connue ({copie})")
        return json.loads(copie.read_text(encoding="utf-8"))
    copie.write_text(json.dumps(films, ensure_ascii=False), encoding="utf-8")
    return films


def cmd_sync(con, config, args):
    avec_trakt = bool(config.trakt_client_id) and not args.sans_trakt
    avec_plex = bool(config.plex_url) and not args.sans_plex
    distant.rapatrier(config, [config.vus, config.notes])
    try:
        distant.rapatrier(config, [config.marques_plex])
    except SystemExit:
        pass  # pas encore de marquage depuis le site
    # Un film marqué vu depuis le site l'est aussi dans Plex : ce n'est pas un second visionnage.
    marques = lire_marques(config.marques_plex)
    vus_avant = Path(config.vus).read_bytes() if Path(config.vus).is_file() else b""
    if not (avec_trakt or avec_plex or Path(config.vus).is_file()):
        raise SystemExit("Aucune source : renseigner Trakt (TRAKT_CLIENT_ID, TRAKT_UTILISATEUR)"
                         f" ou Plex (PLEX_URL, PLEX_JETON) dans .env, ou remplir {config.vus}")
    tmdb = TMDB(con, config, fraicheur_jours=args.fraicheur)
    plex = lire_bibliotheque_plex(config) if avec_plex else []
    if plex:
        print(f"Plex : {len(plex)} films, dont {sum(p['vu'] for p in plex)} vus")
        # Plex oublie un film vu dès qu'il quitte le serveur : la liste, elle, le garde.
        notes = noter_visionnages(config.vus, sans_echos([
            (p["tmdb"], p["date"][:10], p["titre"]) for p in plex if p["vu"] and p["tmdb"]], marques))
        if notes:
            print(f"{notes} films vus sur Plex notés dans {config.vus}")
    if avec_plex and config.plex_depuis:
        compte = list(plex_historique(config, config.plex_depuis))
        notes = noter_visionnages(config.vus, sans_echos([
            (v["tmdb"], v["date"][:10], v["titre"]) for v in compte if v["tmdb"]], marques))
        print(f"Compte Plex : {len(compte)} films marqués vus depuis le {config.plex_depuis},"
              f" {notes} nouveaux notés dans {config.vus}")
        sans = [v["titre"] for v in compte if not v["tmdb"]]
        if sans:
            print("  sans identifiant TMDB, laissés de côté : " + ", ".join(sans))
    if Path(config.vus).is_file() and Path(config.vus).read_bytes() != vus_avant:
        distant.renvoyer(config, config.vus)
    liste = list(liste_visionnages(config.vus))
    visionnages = list(trakt_visionnages(config)) if avec_trakt else []
    if avec_trakt:
        print(f"Trakt : {len(visionnages)} visionnages")
    if liste:
        print(f"{config.vus} : {len(liste)} visionnages")
    visionnages += liste
    if not visionnages and not any(p["vu"] for p in plex):
        raise SystemExit("Aucun film vu dans les sources lues. Le catalogue n'a pas été modifié.")
    ignores = construire(
        con, config, tmdb,
        visionnages=visionnages,
        notes=list(trakt_notes(config)) if avec_trakt else [],
        plex=plex, seuil=args.seuil, a_l_affiche=tmdb.a_l_affiche(), itunes=itunes.sorties(tmdb),
        lus_momo=list(momo.lus_dans_momo(config.momo)), lire_web=telerama.telecharger,
        lire_chronicart=lire_json, nyt=lire_nyt(),
    )
    print(f"{tmdb.appels} appels à TMDB (le reste vient du cache)")
    if ignores:
        print(f"{len(ignores)} titres sans identifiant TMDB, laissés de côté : " + ", ".join(ignores[:20]))
    cmd_stats(con, config, args)
    cmd_site(con, config, args)


def cmd_site(con, config, args):
    distant.rapatrier(config, [config.notes])  # notées depuis le site depuis le dernier sync
    for liste in (config.pas_vus, config.pas_pour_moi, config.interesses):
        try:
            distant.rapatrier(config, [liste])
        except SystemExit:
            pass  # rien d'écarté encore
    pages = site.generer(con, config.site, momo=momo.consacres(config.momo), lus=momo.lus_dans_momo(config.momo),
                         notes=lire_notes(config.notes),
                         pas_vus=lire_pas_vus(config.pas_vus), refuses=lire_pas_vus(config.pas_pour_moi),
                         interesses=lire_pas_vus(config.interesses),
                         critiques=critiques.charger(config.chronicart))
    distant.publier(config, config.site)
    print(f"Site : {pages} pages dans {config.site}/" + (f", publiées sur {config.distant}" if config.distant else ""))


def cmd_momo(con, config, args):
    momo.relier(con, config, TMDB(con, config))
    con.commit()  # les recherches TMDB vont au cache
    cmd_site(con, config, args)


def cmd_ajouter(con, config, args):
    distant.rapatrier(config, [config.vus])
    tmdb = TMDB(con, config)
    if args.titre.isdigit():
        film = tmdb.film(int(args.titre))
        candidats = [film] if film else []
    else:
        # Les plus connus d'abord : le film de 1988 avant ses remakes télévisés.
        candidats = sorted(tmdb.chercher(args.titre, args.annee),
                           key=lambda f: -(f.get("vote_count") or 0))[:8]
        film = choisir(candidats, args.titre, args.annee)
    if not candidats:
        raise SystemExit(f"Rien trouvé sur TMDB pour « {args.titre} »")
    if not film:
        for i, f in enumerate(candidats, 1):
            original = f" / {f['original_title']}" if f.get("original_title") != f.get("title") else ""
            print(f"{i}. {f.get('title')}{original} ({(f.get('release_date') or '????')[:4]})")
        try:
            reponse = input("Numéro (Entrée pour annuler) : ").strip()
        except EOFError:
            reponse = ""
        if not (reponse.isdigit() and 1 <= int(reponse) <= len(candidats)):
            raise SystemExit("Rien ajouté.")
        film = candidats[int(reponse) - 1]
    quand = "" if args.sans_date else (args.date or date.today()).isoformat()
    libelle = f"{film.get('title')} ({(film.get('release_date') or '????')[:4]})"
    if noter_visionnages(config.vus, [(film["id"], quand, film.get("title"))]):
        distant.renvoyer(config, config.vus)
        print(f"Ajouté à {config.vus} : {libelle}, " + (f"vu le {quand}" if quand else "sans date")
              + ". Le catalogue suivra au prochain sync.")
    else:
        print(f"Déjà dans {config.vus} : {libelle}" + (f" le {quand}" if quand else ""))


def cmd_stats(con, config, args):
    for nom, valeur in requetes.stats(con).items():
        print(f"{valeur:>8}  {nom}")


def cmd_techniciens(con, config, args):
    for l in requetes.techniciens(con, args.n, args.departement, args.poste, args.tout):
        print(f"{l['films']:>4}  {l['nom']} — {l['postes']}")


def cmd_duos(con, config, args):
    for l in requetes.duos(con, args.n, args.minimum, args.distribution):
        total = f" sur {l['communs']} films en commun" if l["communs"] else ""
        print(f"{l['vus']:>4} vus{total}  {l['a']} ({l['postes_a']}) + {l['b']} ({l['postes_b']})")


def cmd_a_voir(con, config, args):
    for l in requetes.a_voir(con, args.n, args.votes, notes=lire_notes(config.notes)):
        plex = "  [dans Plex]" if l["dans_plex"] else ""
        print(f"{l['score']:>5}  {l['titre']} ({l['annee']}){plex}\n        " + " · ".join(l["raisons"]))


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

    s = sous.add_parser("ajouter", help="noter un film vu dans la liste (vus.tsv)")
    s.add_argument("titre", help="titre, ou identifiant TMDB")
    s.add_argument("--annee", type=int, help="année de sortie, pour départager")
    quand = s.add_mutually_exclusive_group()
    quand.add_argument("--date", type=date.fromisoformat, help="date du visionnage, AAAA-MM-JJ (aujourd'hui)")
    quand.add_argument("--sans-date", action="store_true", help="vu, sans savoir quand")
    s.set_defaults(action=cmd_ajouter)

    sous.add_parser("momo", help="relier les articles de Momo aux films et aux personnes (modèle local, Ollama),"
                    " puis régénérer le site").set_defaults(action=cmd_momo)
    sous.add_parser("stats", help="taille du catalogue").set_defaults(action=cmd_stats)
    sous.add_parser("site", help="régénérer le site (et le publier si KINO_DISTANT)").set_defaults(action=cmd_site)

    s = sous.add_parser("techniciens", help="qui revient le plus derrière la caméra")
    s.add_argument("-n", type=int, default=30)
    s.add_argument("--departement", help="nom TMDB : Camera, Editing, Sound, Art…")
    s.add_argument("--poste", help="nom TMDB : « Director of Photography », Editor…")
    s.add_argument("--tout", action="store_true", help="tous les postes, pas seulement les postes clés")
    s.set_defaults(action=cmd_techniciens)

    s = sous.add_parser("duos", help="les couples qui reviennent")
    s.add_argument("-n", type=int, default=30)
    s.add_argument("--minimum", type=int, default=2, help="films vus en commun (2)")
    s.add_argument("--distribution", action="store_true", help="garder aussi les interprètes")
    s.set_defaults(action=cmd_duos)

    s = sous.add_parser("a-voir", help="films non vus les plus reliés aux films vus"
                        " (sans documentaires ni téléfilms)")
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
