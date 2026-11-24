"""Page « Tes goûts » : mon historique en graphiques (genres, pays, époques, notes, notoriété,
affinités, personnes). Tout se calcule à la génération, sur les films vus et notes.tsv ; les
barres sont du HTML et du CSS, chaque valeur est écrite à côté de sa barre."""

from collections import Counter, defaultdict
from html import escape

from . import interets, site
from .apropos import _n

PAR_LISTE = 12           # barres au plus par classement
PERSONNES = 8            # personnes par métier
AFFINITES = 8            # traits par côté (au-dessus, en dessous de ma moyenne)
AFFINITE_NOTES_MIN = 5   # films notés au moins pour qu'un trait figure parmi les affinités
METIERS = [("Director", "Réalisation"), ("Director of Photography", "Image"),
           ("Original Music Composer", "Musique"), ("Editor", "Montage")]
DESACCORDS = 8             # films de chaque côté
DESACCORD_VOTES_MIN = 300  # votes TMDB au moins : l'avis du public doit être solide
DESACCORD_MIN = 1.0        # écart d'au moins un point sur 5
REALISATEUR_NOTES_MIN = 3  # films notés au moins pour juger un réalisateur
REALISATEUR_RETENUE = 2    # comme interets.RETENUE : une moyenne sur peu de films est tirée vers la mienne
REALISATEURS_SUIVANTS = 4
SAGA_NOTES_MIN = 3
BUDGETS = [(0, 5e6, "moins de 5 M$"), (5e6, 20e6, "5 à 20 M$"), (20e6, 60e6, "20 à 60 M$"),
           (60e6, 150e6, "60 à 150 M$"), (150e6, 1e12, "plus de 150 M$")]
# Le festival d'un prix, d'après son nom ; les sélections portent déjà le nom du festival.
FESTIVAL_DU_PRIX = [("Palme", "Cannes"), ("Cannes", "Cannes"), ("Caméra d'or", "Cannes"), ("Un certain regard", "Cannes"),
                    ("Lion", "Venise"), ("Venise", "Venise"), ("Ours", "Berlin"), ("Berlin", "Berlin"),
                    ("Alfred-Bauer", "Berlin"), ("Léopard", "Locarno"), ("Coquille", "San Sebastián"),
                    ("Cristal", "Annecy"), ("Sundance", "Sundance"), ("Toronto", "Toronto")]
ACTEUR_NOTES_MIN = 4      # rôles principaux notés au moins pour juger un acteur
DUOS = 10
POSTES_DUO = {"Director of Photography": "image", "Original Music Composer": "musique", "Editor": "montage",
              "Screenplay": "scénario", "Writer": "scénario", "Production Design": "décors", "Costume Design": "costumes"}
COMPLETES = 10
COMPLETE_FILMS_MIN = 4     # films réalisés au moins
COMPLETE_PART_MIN = .6
COMPLETE_TOUT_MIN = 3      # films au moins pour « tout vu »     # part déjà vue au moins
DUREES = [(0, 90, "moins de 1 h 30"), (90, 105, "1 h 30 à 1 h 45"), (105, 120, "1 h 45 à 2 h"),
          (120, 150, "2 h à 2 h 30"), (150, 10_000, "plus de 2 h 30")]
PLEX_ATTENTE = 8
NOTORIETE = [(0, 1_000, "moins de 1 000 votes"), (1_000, 5_000, "1 000 à 5 000"),
             (5_000, 20_000, "5 000 à 20 000"), (20_000, 10**9, "plus de 20 000")]


def _pourcent(n, total):
    return f"{round(100 * n / total)} %" if total else "—"


def _moyenne(notes):
    return sum(notes) / len(notes) if notes else None


def _barres(lignes, haut=None, classe="barres"):
    """Classement en barres horizontales : [(nom (HTML), valeur, détail)] ; haut : la valeur d'une
    barre pleine (5 pour des notes), sinon la plus grande."""
    if not lignes:
        return "<p class=discret>Pas assez de données.</p>"
    haut = haut or max(v for _, v, _ in lignes) or 1
    return f'<ol class="{classe}">' + "".join(
        f'<li><span class=nom>{nom}</span><span class=piste><i style="--v:{v / haut:.3f}"></i></span>'
        f'<span class=val>{_n(v)}</span><span class=detail>{detail}</span></li>' for nom, v, detail in lignes) + "</ol>"


def _colonnes(lignes, haut=None):
    """Colonnes verticales : [(étiquette, valeur, détail au survol)] ; haut comme pour _barres."""
    haut = haut or max((v for _, v, _ in lignes), default=0) or 1
    return f'<ol class=colonnes style="--n:{len(lignes)}">' + "".join(
        f'<li title="{escape(detail)}"><span class=val>{_n(v)}</span><span class=puits><i style="--v:{v / haut:.3f}"></i></span>'
        f'<span class=nom>{escape(nom)}</span></li>' for nom, v, detail in lignes) + "</ol>"


def _ecarts(lignes):
    """Barres de part et d'autre de ma moyenne (axe au centre) : [(nom, écart en points de note, détail)],
    du plus aimé au moins aimé."""
    haut = max((abs(e) for _, e, _ in lignes), default=0) or 1
    return "<ol class=ecarts>" + "".join(
        f'<li title="{escape(detail)}"><span class=nom>{escape(nom)}</span>'
        f'<span class=axe><span class=gauche>{"" if e > 0 else f"<i style=--v:{abs(e) / haut:.3f}></i>"}</span>'
        f'<span class=droite>{f"<i style=--v:{e / haut:.3f}></i>" if e > 0 else ""}</span></span>'
        f'<span class=val>{"+" if e > 0 else "−"}{_n(abs(e), 2)}</span></li>' for nom, e, detail in lignes) + "</ol>"


def avis_public(f):
    """La note TMDB sur 5, si assez de votes la portent."""
    return f["note"] / 2 if f.get("note") and (f.get("votes") or 0) >= DESACCORD_VOTES_MIN else None


def avis_critique(f):
    """La critique sur 5 : Metacritic, sinon la part de critiques positives de Rotten Tomatoes."""
    score = f.get("metacritic") or f.get("rotten")
    return score / 20 if score else None


def desaccords(d, avis=avis_public):
    """([(film, ma note, l'avis sur 5)] des films que j'aime plus que le public (ou la critique,
    selon `avis`), puis de ceux que j'aime moins), les plus grands écarts d'abord."""
    ecarts = []
    for i, note in d.notes.items():
        public = avis(d.films.get(i) or {}) if i in d.vus else None
        if public is not None:
            if abs(note - public) >= DESACCORD_MIN:
                ecarts.append((i, note, public))
    ecarts.sort(key=lambda e: e[2] - e[1])
    return ([e for e in ecarts if e[1] > e[2]][:DESACCORDS],
            [e for e in reversed(ecarts) if e[1] < e[2]][:DESACCORDS])


def _tuiles_desaccord(d, films, qui):
    if not films:
        return "<p class=discret>Aucun pour l'instant.</p>"
    return "<ul class=mosaique>" + "".join(
        f'<li class=tuile><a class=visuel href="{site._url_film(i)}">'
        f'{site._image(d.films[i].get("affiche"), "w185", "affiche", d.titre(i))}</a>'
        f'<a href="{site._url_film(i)}">{escape(d.titre(i))}</a> <span class=annee>{d.films[i].get("annee") or ""}</span>'
        f'<span class=quand><b>toi {_n(note, 1)}</b> · {qui} {_n(public, 1)}</span></li>'
        for i, note, public in films) + "</ul>"


def _anime(d, i):
    return "16" in (d.films[i].get("genres") or "").split(",")


def realisateurs_notes(d, poste="Director", minimum=None):
    """[(personne, moyenne de mes notes, [(film, note)])] des personnes à ce poste (rôles principaux
    seulement pour les acteurs) dont j'ai noté au moins `minimum` films, de la plus aimée à la moins
    aimée ; le classement tire vers ma moyenne celles notées sur peu de films."""
    minimum = minimum or REALISATEUR_NOTES_MIN
    if not d.notes:
        return []
    moyenne = sum(d.notes.values()) / len(d.notes)
    films = defaultdict(set)
    for i in d.notes:
        if i in d.vus and not (poste == "Actor" and _anime(d, i)):  # une voix n'est pas un rôle
            for c in d.credits_film[i]:
                if c["poste"] == poste and (c["cle"] or poste != "Actor"):
                    films[c["personne_id"]].add(i)
    resultat = []
    for p, fs in films.items():
        if len(fs) >= minimum:
            notes = sorted(((i, d.notes[i]) for i in fs), key=lambda e: -e[1])
            somme = sum(n for _, n in notes)
            retenue = (somme + REALISATEUR_RETENUE * moyenne) / (len(notes) + REALISATEUR_RETENUE)
            resultat.append((retenue, p, somme / len(notes), notes))
    # Coréalisateurs : celui qui a fait le plus de mes films représente les autres, qui n'apportent rien de plus.
    gardes = []
    for _, p, m, notes in sorted(resultat, key=lambda e: (-e[0], -d.nb_vus.get(e[1], 0))):
        if not any({i for i, _ in notes} <= {i for i, _ in n} for _, _, n in gardes):
            gardes.append((p, m, notes))
    return gardes


def _realisateur(d, titre, p, m, notes, suivants, limite=None):
    pers = d.personnes.get(p) or {}
    films = " · ".join(f'<a href="{site._url_film(i)}">{escape(d.titre(i))}</a> {_n(n, 1)}' for i, n in notes[:limite])
    if limite and len(notes) > limite:
        films += " …"
    autres = " · ".join(f"{site._lien_personne(d, q)} {_n(mq, 1)}" for q, mq, _ in suivants)
    return (f'<div class=realisateur><a class=portrait href="{site._url_personne(p)}">'
            f'{site._image(pers.get("photo"), "w185", "affiche", pers.get("nom") or "")}</a>'
            f'<div><h3>{titre}</h3><p class=qui>{site._lien_personne(d, p)}</p>'
            f'<p class=moyenne><b>{_n(m, 1)}/5</b> en moyenne sur {len(notes)} films</p>'
            f'<p class=films>{films}</p>{f"<p class=detail>Ensuite : {autres}</p>" if autres else ""}</div></div>')


def duos(d):
    """[(réalisateur, collaborateur, poste, films vus ensemble)] des duos qui reviennent le plus dans
    mes films."""
    ensemble = defaultdict(set)
    for i in d.vus:
        credits = d.credits_film[i]
        for r in {c["personne_id"] for c in credits if c["poste"] == "Director"}:
            for c in credits:
                if c["poste"] in POSTES_DUO and c["personne_id"] != r:
                    ensemble[r, c["personne_id"], POSTES_DUO[c["poste"]]].add(i)
    return sorted(((r, q, poste, len(fs)) for (r, q, poste), fs in ensemble.items()), key=lambda e: -e[3])[:DUOS]


def _longs_metrages(d, p):
    """Les longs métrages sortis que la personne a réalisés (sans documentaires), si sa filmographie
    est entière dans la base ; sinon None."""
    if not (d.personnes.get(p) or {}).get("filmographie"):
        return None
    films = {c["film_id"] for c in d.credits_personne[p] if c["poste"] == "Director"}
    return [i for i in films if (f := d.films.get(i)) and (f.get("date_sortie") or "9") <= d.aujourdhui
            and (f.get("duree") or 0) >= site.LONG_METRAGE and "99" not in (f.get("genres") or "").split(",")]


def filmographies_completes(d):
    """[(réalisateur, [films par date])] des réalisateurs dont j'ai vu tous les longs métrages (au moins
    COMPLETE_TOUT_MIN), les plus prolifiques d'abord ; un coréalisateur dont les films sont déjà dans
    une autre ligne n'en a pas."""
    resultat = []
    for p in d.personnes:
        films = _longs_metrages(d, p)
        if films and len(films) >= COMPLETE_TOUT_MIN and all(i in d.vus for i in films):
            resultat.append((p, sorted(films, key=lambda i: d.films[i].get("date_sortie") or "")))
    resultat.sort(key=lambda e: (-len(e[1]), -d.nb_vus.get(e[0], 0)))
    gardes = []
    for p, films in resultat:
        if not any(set(films) <= set(autres) for _, autres in gardes):
            gardes.append((p, films))
    return gardes


def filmographies_presque_completes(d):
    """[(réalisateur, films vus, [films à voir])] des réalisateurs dont la filmographie est connue et
    dont j'ai vu au moins COMPLETE_PART_MIN des longs métrages sortis, sans les avoir tous vus."""
    resultat = []
    for p in d.personnes:
        films = _longs_metrages(d, p) or []
        vus = [i for i in films if i in d.vus]
        if len(films) >= COMPLETE_FILMS_MIN and len(vus) < len(films) and len(vus) / len(films) >= COMPLETE_PART_MIN:
            manquants = sorted((i for i in films if i not in d.vus), key=lambda i: d.films[i].get("annee") or 0)
            resultat.append((p, len(vus), manquants))
    resultat.sort(key=lambda e: (-e[1] / (e[1] + len(e[2])), -e[1], -d.nb_vus.get(e[0], 0)))
    vus_deja, gardes = set(), []
    for p, n, manque in resultat:  # coréalisateurs : un seul pour la même filmographie
        if (n, tuple(manque)) not in vus_deja:
            vus_deja.add((n, tuple(manque)))
            gardes.append((p, n, manque))
    return gardes[:COMPLETES]


def _tuiles(d, films, legende):
    return "<ul class=mosaique>" + "".join(
        f'<li class=tuile><a class=visuel href="{site._url_film(i)}">'
        f'{site._image(d.films[i].get("affiche"), "w185", "affiche", d.titre(i))}</a>'
        f'<a href="{site._url_film(i)}">{escape(d.titre(i))}</a> <span class=annee>{d.films[i].get("annee") or ""}</span>'
        f'<span class=quand>{legende(i)}</span></li>' for i in films) + "</ul>"


GENRES_PERSONNE = [(1, "femmes", "f"), (2, "hommes", "h"), (3, "non binaires", "nb"), (0, "inconnu", "inconnu")]
REALISATRICES = 6


def _repartition(comptes):
    """Une barre empilée, chaque part étiquetée : comptes {code: n} (voir GENRES_PERSONNE)."""
    total = sum(comptes.values()) or 1
    parts = [(nom, classe, comptes.get(code, 0)) for code, nom, classe in GENRES_PERSONNE if comptes.get(code)]
    return ("<div class=repartition>" + "".join(
        f'<span class={classe} style="--v:{n / total:.4f}" title="{nom} : {n}"></span>' for nom, classe, n in parts)
        + "</div><p class=legende>" + " · ".join(
        f'<i class={classe}></i>{nom} <b>{_pourcent(n, total)}</b> ({_n(n)})' for nom, classe, n in parts) + "</p>")


correlation = interets.correlation


def _accord(r):
    if r is None:
        return "pas assez de films"
    return ("tu vas franchement à contre-courant" if r < 0 else "tu ne suis presque pas" if r < .2
            else "tu suis de loin" if r < .4 else "tu suis assez" if r < .6 else "tu suis de près")


def sagas(d):
    """[(saga, moyenne, [(film, note)] par date de sortie)] des sagas dont j'ai noté au moins
    SAGA_NOTES_MIN volets, de la plus aimée à la moins aimée."""
    volets = defaultdict(list)
    for i, note in d.notes.items():
        f = d.films.get(i) or {}
        if i in d.vus and f.get("saga"):
            volets[f["saga"].removesuffix(" - Saga")].append(i)
    resultat = [(nom, sum(d.notes[i] for i in fs) / len(fs),
                 [(i, d.notes[i]) for i in sorted(fs, key=lambda i: d.films[i].get("date_sortie") or "")])
                for nom, fs in volets.items() if len(fs) >= SAGA_NOTES_MIN]
    return sorted(resultat, key=lambda e: -e[1])


def festivals(f):
    """Les festivals où le film a été primé ou sélectionné."""
    noms = set((f.get("selection") or "").split(" · ")) - {""}
    for prix in (f.get("recompense") or "").split(" · "):
        noms |= {festival for mot, festival in FESTIVAL_DU_PRIX if mot in prix}
    return noms


def _saga(d, titre, nom, m, volets):
    colonnes = _colonnes([(str(d.films[i].get("annee") or ""), n, f"{d.titre(i)} : {_n(n, 1)}/5") for i, n in volets], 5)
    films = " · ".join(f'<a href="{site._url_film(i)}">{escape(d.titre(i))}</a>' for i, _ in volets)
    return (f"<div class=saga><h3>{titre}</h3><p class=qui>{escape(nom)}</p>"
            f"<p class=moyenne><b>{_n(m, 1)}/5</b> en moyenne sur {len(volets)} volets</p>{colonnes}"
            f"<p class=films>{films}</p></div>")


def _figure(titre, phrase, contenu):
    return f"<section class=figure><h2>{titre}</h2><p class=sous-titre>{phrase}</p>{contenu}</section>"


def page(d):
    vus = [i for i in d.vus if i in d.films]
    total = len(vus)
    notes = {i: d.notes[i] for i in vus if i in d.notes}
    moyenne = _moyenne(list(notes.values())) or 0

    def note_moyenne(films):
        m = _moyenne([notes[i] for i in films if i in notes])
        return f"{_n(m, 1)}/5 en moyenne" if m else "pas noté"

    # Genres
    par_genre = defaultdict(list)
    for i in vus:
        for g in (d.films[i].get("genres") or "").split(","):
            if g in interets.GENRES:
                par_genre[g].append(i)
    genres = sorted(par_genre.items(), key=lambda e: -len(e[1]))[:PAR_LISTE]
    fig_genres = _figure(
        "Genres",
        (f"{escape(site._genre_court(genres[0][0]).capitalize())} en tête : {_pourcent(len(genres[0][1]), total)} de tes films. "
         "Un film compte dans chacun de ses genres.") if genres else "",
        _barres([(escape(site._genre_court(g)), len(fs), note_moyenne(fs)) for g, fs in genres]))

    # Pays
    par_pays = defaultdict(list)
    for i in vus:
        for p in site._pays(d.films[i]):
            par_pays[p].append(i)
    pays = sorted(par_pays.items(), key=lambda e: -len(e[1]))
    hors_us = sum(1 for i in vus if site._pays(d.films[i]) and "US" not in site._pays(d.films[i]))
    fig_pays = _figure(
        "Pays",
        f"{len(pays)} pays de production ; {_pourcent(hors_us, total)} de tes films sans les États-Unis. "
        "Une coproduction compte pour chacun de ses pays.",
        _barres([(escape(site.PAYS.get(p, p)), len(fs), note_moyenne(fs)) for p, fs in pays[:PAR_LISTE]]))

    # Époques
    par_decennie = defaultdict(list)
    for i in vus:
        if d.films[i].get("annee"):
            par_decennie[d.films[i]["annee"] // 10 * 10].append(i)
    decennies = sorted(par_decennie.items())
    meilleure = max(decennies, key=lambda e: len(e[1]), default=None)
    fig_epoques = _figure(
        "Époques",
        f"Les années {str(meilleure[0])[2:] if meilleure[0] < 2000 else meilleure[0]} d'abord : {len(meilleure[1])} films."
        if meilleure else "",
        _colonnes([(f"{str(x)[2:]}" if x < 2000 else str(x), len(fs), f"années {x} : {len(fs)} films, {note_moyenne(fs)}")
                   for x, fs in decennies]))

    # Notes
    par_note = Counter(notes.values())
    frequente = max(par_note, key=lambda n: par_note[n], default=None)
    fig_notes = _figure(
        "Tes notes",
        (f"{_n(len(notes))} films notés, {_n(moyenne, 2)}/5 en moyenne ; ta note la plus fréquente : {_n(frequente)}/5."
         if notes else "Aucun film noté pour l'instant."),
        _colonnes([(_n(n / 2), par_note.get(n / 2, 0), f"{_n(n / 2)}/5 : {par_note.get(n / 2, 0)} films")
                   for n in range(1, 11)]))

    # Notoriété
    tranches = [(nom, [i for i in vus if de <= (d.films[i].get("votes") or 0) < a]) for de, a, nom in NOTORIETE]
    fig_notoriete = _figure(
        "Notoriété",
        f"D'après les votes TMDB : {_pourcent(len(tranches[0][1]) + len(tranches[1][1]), total)} de tes films "
        "ont moins de 5 000 votes.",
        _colonnes([(nom, len(fs), f"{nom} : {len(fs)} films, {note_moyenne(fs)}") for nom, fs in tranches]))

    # Affinités : l'écart retenu du profil (prudent quand il y a peu de films), traduit en points de note.
    # Un thème TMDB est plus bavard qu'un genre : il lui faut deux fois plus de films.
    traits = [(t, e) for t, (e, n, _) in d.profil.items()
              if n >= AFFINITE_NOTES_MIN * (2 if t[0] == "mot" else 1)]
    def extremes(choisis, nom):
        plus = sorted((te for te in choisis if te[1] > 0), key=lambda te: -te[1])[:AFFINITES]
        moins = sorted((te for te in choisis if te[1] < 0), key=lambda te: -te[1])[-AFFINITES:]
        return _ecarts([(nom(t), e, f"{nom(t)} : {_n(d.profil[t][2], 1)}/5 sur {d.profil[t][1]} films")
                        for t, e in plus + moins])
    themes = extremes([te for te in traits if te[0][0] == "mot"], lambda t: t[1])
    cinemas = extremes([te for te in traits if te[0][0] != "mot"],
                       lambda t: interets.nom_trait(t).removeprefix("le cinéma des ").capitalize())
    fig_affinites = _figure(
        "Ce que tu aimes plus, ou moins",
        f"L'écart de tes notes à ta moyenne ({_n(moyenne, 2)}/5), freiné quand il y a peu de films : c'est ce que "
        "l'algorithme retient de tes goûts. « Pas pour moi » compte comme un 2/5, « M'intéresse » comme un 4/5.",
        f"<div class=deux><div><h3>Genres, cinémas, époques</h3>{cinemas}</div>"
        f"<div><h3>Thèmes TMDB</h3>{themes}</div></div>")

    # Langues
    par_langue = defaultdict(list)
    for i in vus:
        if d.films[i].get("langue"):
            par_langue[d.films[i]["langue"]].append(i)
    langues = sorted(par_langue.items(), key=lambda e: -len(e[1]))[:PAR_LISTE]
    nom_langue = lambda l: interets.LANGUES.get(l, l).removeprefix("le cinéma ")
    fig_langues = _figure(
        "Langues originales",
        f"{len(par_langue)} langues ; {_pourcent(total - len(par_langue.get('en', [])), total)} de tes films "
        "ne sont pas en anglais.",
        _barres([(escape(nom_langue(l)), len(fs), note_moyenne(fs)) for l, fs in langues]))

    # Contre l'avis général
    defendus, boudes = desaccords(d)
    fig_desaccords = _figure(
        "Contre l'avis du public",
        f"Ta note face à celle du public TMDB (ramenée sur 5), pour les films d'au moins {_n(DESACCORD_VOTES_MIN)} "
        f"votes, avec au moins {_n(DESACCORD_MIN)} point d'écart.",
        f"<div class=deux><div><h3>Tu les aimes, le public moins</h3>{_tuiles_desaccord(d, defendus, 'public')}</div>"
        f"<div><h3>Le public les aime, toi moins</h3>{_tuiles_desaccord(d, boudes, 'public')}</div></div>")
    defendus, boudes = desaccords(d, avis_critique)
    fig_critique = _figure(
        "Contre l'avis de la critique",
        f"Ta note face à la critique ramenée sur 5 : Metacritic, sinon la part de critiques positives sur "
        f"Rotten Tomatoes (d'après Wikidata), avec au moins {_n(DESACCORD_MIN)} point d'écart.",
        f"<div class=deux><div><h3>Tu les aimes, la critique moins</h3>{_tuiles_desaccord(d, defendus, 'critique')}</div>"
        f"<div><h3>La critique les aime, toi moins</h3>{_tuiles_desaccord(d, boudes, 'critique')}</div></div>")

    # Réalisateurs adorés et détestés
    classement = realisateurs_notes(d)
    fig_realisateurs = _figure(
        "Tes réalisateurs",
        f"D'après tes notes, pour les réalisateurs dont tu as noté au moins {REALISATEUR_NOTES_MIN} films ; "
        "une moyenne sur peu de films compte moins.",
        f"<div class=deux>{_realisateur(d, 'Celui que tu adores', *classement[0], classement[1:1 + REALISATEURS_SUIVANTS])}"
        f"{_realisateur(d, 'Celui que tu détestes', *classement[-1], classement[-2:-2 - REALISATEURS_SUIVANTS:-1])}</div>"
        if len(classement) >= 2 else "<p class=discret>Pas assez de films notés.</p>")

    # Réalisatrices et réalisateurs (genre selon TMDB)
    genre = lambda p: (d.personnes.get(p) or {}).get("genre") or 0
    par_film = {i: {c["personne_id"] for c in d.credits_film[i] if c["poste"] == "Director"} for i in vus}
    personnes = Counter(genre(p) for p in set().union(*par_film.values()))
    films_genre = Counter(1 if any(genre(p) == 1 for p in ps) else 2 if ps and all(genre(p) == 2 for p in ps)
                          else 0 for i, ps in par_film.items())
    note_f = _moyenne([n for i, n in notes.items() if any(genre(p) == 1 for p in par_film.get(i, ()))])
    note_h = _moyenne([n for i, n in notes.items() if par_film.get(i) and all(genre(p) == 2 for p in par_film[i])])
    realisatrices = Counter(p for ps in par_film.values() for p in ps if genre(p) == 1)
    fig_genre = _figure(
        "Réalisatrices et réalisateurs",
        "Selon le genre renseigné sur TMDB." + (f" Tu notes {_n(note_f, 1)}/5 en moyenne les films réalisés par une femme, "
                                               f"{_n(note_h, 1)}/5 ceux réalisés par des hommes." if note_f and note_h else ""),
        f"<h3>Les personnes</h3>{_repartition(personnes)}"
        f"<h3>Tes films</h3><p class=sous-titre>Un film compte pour une femme dès qu'une réalisatrice le cosigne.</p>"
        f"{_repartition(films_genre)}"
        + (f"<h3>Tes réalisatrices les plus vues</h3>"
           + _barres([(site._lien_personne(d, p), n, "") for p, n in realisatrices.most_common(REALISATRICES)])
           if realisatrices else ""))

    # Indépendance : la corrélation entre mes notes et l'avis du public, de la critique.
    r_public = correlation([(n, a) for i, n in notes.items() if (a := avis_public(d.films[i])) is not None])
    r_critique = correlation([(n, a) for i, n in notes.items() if (a := avis_critique(d.films[i])) is not None])
    r_public, r_critique = (None if r is None else round(r, 2) for r in (r_public, r_critique))
    fmt = lambda r: "—" if r is None else _n(r, 2)
    fig_independance = _figure(
        "Ton indépendance",
        "La corrélation entre tes notes et celles des autres : 1, tu notes comme eux ; 0, aucun rapport ; "
        "en dessous de 0, à l'inverse.",
        f"<dl class=stats><div><dt>{fmt(r_public)}</dt><dd>avec le public TMDB : {_accord(r_public)} l'avis du public</dd></div>"
        f"<div><dt>{fmt(r_critique)}</dt><dd>avec la critique : {_accord(r_critique)} l'avis de la critique</dd></div></dl>")

    # Sagas
    classement_sagas = sagas(d)
    fig_sagas = _figure(
        "Tes sagas",
        f"Ta note volet par volet, pour les sagas dont tu as noté au moins {SAGA_NOTES_MIN} films.",
        f"<div class=deux>{_saga(d, 'Celle que tu préfères', *classement_sagas[0])}"
        f"{_saga(d, 'Celle que tu aimes le moins', *classement_sagas[-1])}</div>"
        + "<p class=autres>Les autres : " + " · ".join(f"{escape(nom)} {_n(m, 1)}" for nom, m, _ in classement_sagas[1:-1]) + "</p>"
        if len(classement_sagas) >= 2 else "<p class=discret>Pas assez de sagas notées.</p>")

    # Budget
    tranches_budget = [(nom, [i for i in notes if de <= (d.films[i].get("budget") or 0) < a and d.films[i].get("budget")])
                       for de, a, nom in BUDGETS]
    moyennes_budget = [(nom, _moyenne([notes[i] for i in fs]), fs) for nom, fs in tranches_budget if fs]
    connus = sum(len(fs) for _, fs in tranches_budget)
    fig_budget = _figure(
        "Budget et note",
        f"Ta note moyenne selon le budget du film ({_n(connus)} films notés au budget connu).",
        _barres([(escape(nom), m, f"{len(fs)} films") for nom, m, fs in moyennes_budget], 5))

    # Festivals
    par_festival = defaultdict(list)
    for i in notes:
        for festival in festivals(d.films[i]):
            par_festival[festival].append(i)
    primes = [i for i in notes if d.films[i].get("recompense")]
    selectionnes = [i for i in notes if not d.films[i].get("recompense") and d.films[i].get("selection")]
    autres = [i for i in notes if not d.films[i].get("recompense") and not d.films[i].get("selection")]
    fig_festivals = _figure(
        "Festivals",
        f"{_pourcent(len(primes) + len(selectionnes), len(notes))} de tes films notés sont passés par un grand "
        "festival. Ta note moyenne :",
        _barres([(nom, _moyenne([notes[i] for i in fs]), f"{len(fs)} films") for nom, fs in
                 (("primés", primes), ("sélectionnés", selectionnes), ("ni l'un ni l'autre", autres)) if fs], 5)
        + "<h3>Par festival</h3>"
        + _barres([(escape(nom), _moyenne([notes[i] for i in fs]), f"{len(fs)} films")
                   for nom, fs in sorted(par_festival.items(), key=lambda e: -len(e[1]))], 5))

    # Personnes
    blocs = []
    for poste, nom in METIERS:
        compte = Counter(p for i in vus for p in {c["personne_id"] for c in d.credits_film[i] if c["poste"] == poste})
        blocs.append(f"<div><h3>{nom}</h3>" + _barres([
            (site._lien_personne(d, p), n, "") for p, n in compte.most_common(PERSONNES)]) + "</div>")
    fig_personnes = _figure("Les personnes que tu suis sans le savoir",
                            "Combien de tes films chacun a faits, par métier.",
                            f"<div class=quatre>{''.join(blocs)}</div>")

    # 5. Acteurs et actrices
    acteurs = Counter(c["personne_id"] for i in vus if not _anime(d, i) for c in {c["personne_id"]: c for c in d.credits_film[i]
                                                              if c["poste"] == "Actor" and c["cle"]}.values())
    classement_acteurs = realisateurs_notes(d, "Actor", ACTEUR_NOTES_MIN)
    fig_acteurs = _figure(
        "Tes acteurs et actrices",
        f"Les rôles principaux, sans les films d'animation. D'après tes notes, pour ceux dont tu as noté au moins {ACTEUR_NOTES_MIN} films.",
        (f"<div class=deux>{_realisateur(d, 'Celui ou celle que tu adores', *classement_acteurs[0], classement_acteurs[1:1 + REALISATEURS_SUIVANTS], 6)}"
         f"{_realisateur(d, 'Celui ou celle que tu fuis', *classement_acteurs[-1], classement_acteurs[-2:-2 - REALISATEURS_SUIVANTS:-1], 6)}</div>"
         if len(classement_acteurs) >= 2 else "")
        + "<h3>Les plus vus</h3><div class=quatre>"
        + "".join(f"<div>{_barres([(site._lien_personne(d, p), n, '') for p, n in tranche])}</div>"
                  for tranche in (acteurs.most_common(16)[:8], acteurs.most_common(16)[8:])) + "</div>")

    # 6. Équipes fidèles
    liste_duos = duos(d)
    fig_duos = _figure(
        "Les équipes fidèles",
        "Les duos réalisateur et collaborateur qui reviennent le plus dans tes films.",
        _barres([(f"{site._lien_personne(d, r)} × {site._lien_personne(d, q)}", n, poste) for r, q, poste, n in liste_duos],
                classe="barres larges"))

    # 7. Filmographies presque complètes
    completes = filmographies_presque_completes(d)
    tout_vu = filmographies_completes(d)
    fig_completes = _figure(
        "Tout vu, ou presque",
        f"Les réalisateurs dont tu as vu tous les longs métrages (au moins {COMPLETE_TOUT_MIN}), puis ceux dont "
        f"tu en as vu au moins {round(COMPLETE_PART_MIN * 100)} %, et ce qui te manque.",
        ("<h3>Tout vu</h3><ul class=completes>" + "".join(
            f'<li><span class=nom>{site._lien_personne(d, p)}</span> <b>{len(fs)}/{len(fs)}</b>'
            f'<span class=piste><i style="--v:1"></i></span>'
            f'<span class=detail>' + ", ".join(site._lien_film(d, i) for i in fs) + "</span></li>"
            for p, fs in tout_vu) + "</ul><h3>Presque</h3>" if tout_vu else "")
        + "<ul class=completes>" + "".join(
            f'<li><span class=nom>{site._lien_personne(d, p)}</span> <b>{n}/{n + len(manque)}</b>'
            f'<span class=piste><i style="--v:{n / (n + len(manque)):.3f}"></i></span>'
            f'<span class=detail>Il te manque : ' + ", ".join(site._lien_film(d, i) for i in manque) + "</span></li>"
            for p, n, manque in completes) + "</ul>" if completes else "<p class=discret>Aucun pour l'instant.</p>")

    # 8. Durée
    par_duree = [(nom, [i for i in notes if de <= (d.films[i].get("duree") or 0) < a and d.films[i].get("duree")])
                 for de, a, nom in DUREES]
    fig_duree = _figure(
        "Durée et note",
        "Ta note moyenne selon la durée du film.",
        _barres([(escape(nom), _moyenne([notes[i] for i in fs]), f"{len(fs)} films") for nom, fs in par_duree if fs], 5))

    # 9. Plex
    plex = [i for i, f in d.films.items() if f.get("dans_plex")]
    plex_vus = [i for i in plex if i in d.vus]
    attente = sorted((i for i in plex if i not in d.vus and i not in d.refuses
                      and (d.films[i].get("duree") or 0) >= site.LONG_METRAGE),
                     key=lambda i: -site.score_complet(d, i))
    fig_plex = _figure(
        "Ton Plex",
        f"{_n(len(plex))} films sur ton Plex : tu en as vu {_pourcent(len(plex_vus), len(plex))}, il en reste "
        f"{_n(len(attente))} à voir. Ceux que l'algorithme place en tête :",
        _tuiles(d, attente[:PLEX_ATTENTE], lambda i: f"{d.films[i]['duree']} min" if d.films[i].get("duree") else ""))

    # 10. Momo
    momo = set(site.vus_dans_momo(d))
    note_momo = _moyenne([n for i, n in notes.items() if i in momo])
    note_sans = _moyenne([n for i, n in notes.items() if i not in momo])
    fig_momo = _figure(
        "Momo",
        "Tes films vus dont parlent tes articles, et ce que tu en penses.",
        f"<dl class=stats><div><dt>{_pourcent(len(momo), total)}</dt><dd>de tes films vus ({_n(len(momo))}) ont des articles dans Momo</dd></div>"
        f"<div><dt>{_n(note_momo, 1) if note_momo else '—'}</dt><dd>sur 5 en moyenne pour ces films, contre "
        f"{_n(note_sans, 1) if note_sans else '—'} pour les autres</dd></div></dl>")

    stats = "".join(f"<div><dt>{chiffre}</dt><dd>{libelle}</dd></div>" for chiffre, libelle in site.statistiques(d))
    return site.page("Tes goûts", f"""<h1>Tes goûts</h1>
<p class=sous-titre>Ton historique en chiffres : {_n(total)} films vus. <a href="/historique.html">Les parcourir</a></p>
<dl class=stats>{stats}</dl>
<div class=infographie>
{fig_genres}{fig_pays}{fig_epoques}{fig_notes}{fig_realisateurs}{fig_genre}{fig_affinites}{fig_independance}{fig_desaccords}{fig_critique}{fig_sagas}{fig_budget}{fig_festivals}{fig_duree}{fig_langues}{fig_notoriete}{fig_acteurs}{fig_personnes}{fig_duos}{fig_completes}{fig_plex}{fig_momo}
</div>""")
