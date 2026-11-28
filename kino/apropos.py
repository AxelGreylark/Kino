"""Page « À propos » : la recette des recommandations, en formules, avec des exemples calculés
sur le catalogue du jour. Poids et seuils sont lus dans le code : la page reste juste quand un
réglage change."""

from html import escape

from . import cahiers, catalogue, notes_chronicart, interets, itunes, requetes, site, telerama, wikidata
from .base import ROLES_CLES
from .requetes import POIDS_NOTES, POIDS_POSTES, poste_fr


def _n(x, decimales=1):
    """Nombre à la française : 1,5 ; 12 000."""
    if x is None:
        return "—"
    if isinstance(x, int) or float(x).is_integer():
        return f"{int(x):,}".replace(",", " ")
    return f"{x:.{decimales}f}".replace(".", ",")


def _f(texte):
    return f"<p class=formule>{texte}</p>"


def _clair(texte):
    """L'explication imagée, pour qui n'aime pas les formules."""
    return f"<p class=enclair><b>En clair.</b> {texte}</p>"


def _parts(d, i):
    """Les huit ingrédients du score d'un film."""
    f = d.films[i]
    liens = requetes._principaux(d.liens.get(i, []))
    prix = site._poids_prix(f)
    q = interets.qualite(f, prix, d.poids_qualite)
    a, trait = interets.affinite(f, d.profil)
    return {"liens": liens, "L": requetes.score(d.liens.get(i, [])), "A": a, "trait": trait, "q": q,
            "Q": interets.bonus_qualite(q), "P": prix,
            "M": interets.bonus_momo(i, [p for *_, p in liens], d.momo_films, d.momo_personnes),
            "E": d.bonus_interet(i), "F": d.bonus_realisatrice(i), "G": d.bonus_studio(i)}


def _ligne(d, i):
    x = _parts(d, i)
    cellules = "".join(f"<td>{_n(x[k], 2)}</td>" for k in "LAQPMEFG")
    return f"<tr><td>{site._lien_film(d, i)}</td>{cellules}<td><b>{_n(sum(x[k] for k in 'LAQPMEFG'), 2)}</b></td></tr>"


def page(d):
    exemple = d.a_voir[0]["id"] if d.a_voir else None
    x = _parts(d, exemple) if exemple else None
    f = d.films.get(exemple, {})
    moyenne = sum(d.notes.values()) / len(d.notes) if d.notes else 0
    w_public, w_critique, w_telerama, w_chronicart = d.poids_qualite or (1, 2, 1, 1)

    poids = {}
    for p, v in POIDS_POSTES.items():
        poids.setdefault(poste_fr(p), v)
    table_w = ("<tr><th>poste</th>" + "".join(f"<td>{escape(n)}</td>" for n in poids) + "</tr><tr><th>w</th>"
               + "".join(f"<td>{_n(v)}</td>" for v in poids.values()) + "</tr>")
    table_pi = ("<tr><th>ma note</th>" + "".join(f"<td>{n}★</td>" for n in POIDS_NOTES) + "<td>aucune</td></tr>"
                "<tr><th>π</th>" + "".join(f"<td>{_n(v, 2)}</td>" for v in POIDS_NOTES.values()) + "<td>1</td></tr>")

    ex_l = ex_a = ex_q = ""
    if x:
        ex_l = "<ul>" + "".join(
            f"<li>{site._lien_personne(d, p)}, {poste_fr(poste)}, {n} de mes films : "
            f"{_n(POIDS_POSTES.get(poste, 0))} × √(Σπ) = <b>{_n(v, 2)}</b></li>"
            for v, n, poste, p in x["liens"]) + f"</ul><p>L = <b>{_n(x['L'], 2)}</b></p>"
        traits = sorted((t for t in interets.caracteristiques(f) if t in d.profil), key=lambda t: -abs(d.profil[t][0]))
        ex_a = ("<ul>" + "".join(f"<li>{escape(interets.libelle(t, d.profil))} → écart {_n(d.profil[t][0], 2)}</li>"
                                 for t in traits[:5]) + f"</ul><p>A = <b>{_n(x['A'], 2)}</b></p>")
        ex_q = (f"<p>{_n(f.get('note'))}/10 sur {_n(f.get('votes') or 0)} votes → corrigée "
                f"{_n(interets.note_tmdb_corrigee(f), 2)}"
                + (f" ; Metacritic {f['metacritic']}" if f.get("metacritic") else "")
                + (f" ; Rotten Tomatoes {f['rotten']} %" if f.get("rotten") else "")
                + (f" ; Télérama {telerama.LIBELLES[f['telerama']]}" if f.get("telerama") is not None else "")
                + (f" ; Chronicart {f['chronicart']}/5" if f.get("chronicart") is not None else "")
                + f" → q = {_n(x['q'], 2)} → Q = {_n(interets.POIDS_QUALITE)} × ({_n(x['q'], 2)} − "
                  f"{_n(interets.QUALITE_NEUTRE)}) = <b>{_n(x['Q'], 2)}</b></p>")
    prime = max((i for i in d.scores if " · " in (d.films[i].get("recompense") or "")),
                key=lambda i: d.scores[i], default=None)
    ex_p = (f"<p>{site._lien_film(d, prime)} — {escape(d.films[prime]['recompense'])} → P = "
            f"<b>{_n(site._poids_prix(d.films[prime]), 2)}</b></p>") if prime else ""

    pepite = next(iter(site.pepites(d)), None)
    ailleurs = next(iter(site.hors_zone(d)), (None,))[0]
    exemples = [i for i in dict.fromkeys((exemple, pepite, ailleurs)) if i]

    rubriques = [
        ("Films qui pourraient me plaire", "L > 0 ; hors de Plex", "S"),
        ("À l'affiche", f"nouveauté en salle (ni ressortie ni avant-première) ; {site.RECOS} films + 1 pépite + 1 hors de mes "
                        f"habitudes ; L (sans les compositeurs) ≥ {_n(site.EN_SALLE_LIEN_MIN)}, ou un réalisateur ou "
                        f"scénariste connu avec A ≥ 0 ; jamais A < {_n(site.AFFINITE_MIN)}",
         f"S + fraîcheur ({_n(site.FRAICHEUR)} à la sortie, 0 après {site.FRAICHEUR_JOURS} j)"),
        ("Nouveautés VOD", f"top iTunes, sorti il y a moins de {itunes.RECENT} j", "hors franchise, puis L"),
        ("Films à venir", "pas sorti en France ; relié ou lu dans Momo", "date de sortie, la plus proche d'abord"),
        ("Le web en parle", "cité ou recommandé par un article de cinéma", "article le plus récent"),
        ("Réalisés par des femmes", f"une réalisatrice au moins (genre TMDB) ; au moins {site.REALISATRICES_VOTES} votes, q ≥ {_n(site.REALISATRICES_QUALITE)}",
         "S"),
        ("Pépites", f"{_n(site.PEPITE_VOTES[0])}–{_n(site.PEPITE_VOTES[1])} votes, q ≥ {_n(site.PEPITE_QUALITE)}, L > 0", "q"),
        ("Hors de mes habitudes", f"q ≥ {_n(site.HORS_ZONE_QUALITE)} ; langue vue < 3 fois ou genre < 5 ; écart ≥ 0",
         "q, +1,5 si L > 0"),
        ("Nouveaux cinéastes", f"premier long métrage de son réalisateur, sorti depuis {catalogue.PREMIERS_ANS} ans ; "
                               f"≥ {site.NOUVEAUX_VOTES} votes ; q ≥ {_n(site.NOUVEAUX_QUALITE)} ; A ≥ 0 ; ni animation ni Plex",
         "S"),
        ("Grands cinéastes à découvrir", f"réalisateur dont je n'ai vu aucun film, avec au moins {site.GRANDS_FILMS} films "
                                         f"≥ {site.GRANDS_VOTES} votes et q ≥ {_n(site.GRANDS_QUALITE)} ; A ≥ 0 ; "
                                         "ni animation, ni premier film, ni Plex ; un film par cinéaste", "S"),
        ("Animation", f"film d'animation ; ≥ {site.ANIMATION_VOTES} votes ; q ≥ {_n(site.ANIMATION_QUALITE)} ; relié ou non ; "
                      "hors de Plex", "S"),
        ("Top 10 des Cahiers", f"dans un top 10 annuel de la rédaction des Cahiers du cinéma (depuis {cahiers.DEPUIS})", "S"),
        ("Top 100 du NYTimes", "dans les 100 meilleurs films du siècle du NYT (2025)", "S"),
        ("Chronicart a adoré", f"noté 5/5 par Chronicart ; ≥ {site.TELERAMA_VOTES} votes", "S"),
        ("Consensus critique", f"au moins {site.CONSENSUS_SIGNAUX} signaux parmi Télérama 4 T, top 10 des Cahiers, top 100 "
                               f"du NYTimes, Chronicart 5/5, Metacritic ≥ {site.CONSENSUS_METACRITIC}, prix en festival",
         "nombre de signaux, puis S"),
        ("Films courts", f"{site.LONG_METRAGE} à {site.COURTS_DUREE} min ; ≥ {site.COURTS_VOTES} votes ; q ≥ {_n(site.COURTS_QUALITE)} ; A ≥ 0 ; hors de Plex", "S"),
        ("Télérama a adoré", f"noté « Bravo » (4 T) par Télérama ; ≥ {site.TELERAMA_VOTES} votes", "S"),
        ("Documentaires", f"documentaire ; ≥ {site.DOCUMENTAIRES_VOTES} votes ; q ≥ {_n(site.DOCUMENTAIRES_QUALITE)} ; "
                          "relié ou non ; hors de Plex", "S"),
        ("Films cultes", f"recettes < {requetes.CULTE_RENTABLE} × budget ; RT ≥ {requetes.CULTE_ROTTEN} % ou MC ≥ "
                         f"{requetes.CULTE_METACRITIC} ; TMDB ≥ {_n(requetes.CULTE_NOTE)} ; L > 0", "S"),
        ("Ce soir", f"dans mon Plex, au moins {requetes.LONG_METRAGE} min ; durée maximale (1 h 45 par défaut) et genre "
                    "choisis dans la page", "S"),
        ("Leur chef-d'œuvre qui me manque", "pour chaque réalisateur dont j’ai vu 2 films : son meilleur film non vu",
         "q + 0,3 × √(films vus de lui)"),
        ("Premiers films", "1er long métrage d'un réalisateur suivi", "films vus de lui"),
        ("Cinéma du jour", "une langue tirée chaque jour", "S"),
    ]
    table_r = "".join(f"<tr><td>{escape(n)}</td><td>{escape(c)}</td><td>{escape(t)}</td></tr>" for n, c, t in rubriques)

    corps = f"""<article class=apropos>
<h1>La recette</h1>
<p class=sous-titre>Chaque film non vu reçoit un score S ; les rubriques filtrent et trient.</p>
{_f("S = <b>L</b> + <b>A</b> + <b>Q</b> + <b>P</b> + <b>M</b> + <b>E</b> + <b>F</b> + <b>G</b>")}
{_clair("Une recette à huit ingrédients qu'on verse dans le même bol : <b>qui</b> a fait le film et que je "
        "connais (L), <b>ce que j’aime</b> d'habitude (A), <b>sa qualité</b> (Q), <b>ses médailles</b> (P), "
        "<b>ce qu'en disent mes lectures</b> (M) et <b>mes envies</b> (E), et un coup de pouce aux <b>réalisatrices</b> (F) ; les <b>indépendants</b> gagnent un peu et les <b>gros studios</b> perdent un peu (G). Plus le bol est plein, plus le film monte.")}
<table class=calcul><tr><th>Aujourd'hui</th><th>L</th><th>A</th><th>Q</th><th>P</th><th>M</th><th>E</th><th>F</th><th>G</th><th>S</th></tr>
{"".join(_ligne(d, i) for i in exemples)}</table>
<p class=discret>Ma première recommandation, ma première pépite, mon premier film hors de mes habitudes.</p>

<h2>L · les personnes</h2>
{_f("L = Σ<sub>3 personnes les plus fortes</sub> w(poste) × √( Σ<sub>mes films avec elle</sub> π(ma note) ) − Σ<sub>personnes de films pas aimés</sub> w(poste) × √( −Σπ )")}
<table class=calcul>{table_w}</table>
<table class=calcul>{table_pi}</table>
<p>Une personne compte si elle a fait au moins 2 de mes films (poste clé ou {ROLES_CLES} premiers rôles), ou si elle a réalisé un seul de mes films et que je l'ai noté 4★ ou plus : ce film compte alors pour {_n(requetes.CINEASTE_AIME)} film. Quand la somme des π d'une personne est négative (ses films, tu ne les as pas aimés), elle retire des points au lieu d'en donner, même pour un seul film réalisé.
Une saga = un film. √ : 16 films pèsent 2,8 fois 2 films, pas 8 fois. Un film revu sans note compte comme
{_n(interets.NOTE_REVU)}★ (ici et dans A).</p>
{_clair("Chaque personne que je connais est un <b>pont</b> entre le film et moi. Le pont est plus solide si "
        "j’ai vu beaucoup de ses films, et surtout si je les ai aimés : un film adoré (5★) vaut une fois et demie "
        "un film neutre ; un film raté (2★ ou moins) fait l'inverse et m'éloigne des autres films de ses auteurs. Le poste compte aussi : le regard d'un réalisateur ou d'un chef "
        "opérateur se retrouve plus d'un film à l'autre que celui d'un acteur. La racine carrée, c'est l'effet "
        "des amis qui recommandent : le premier convainc beaucoup, le dixième n'ajoute presque rien. On ne garde "
        "que les trois ponts les plus solides, pour qu'une même équipe ne gonfle pas le score à l'infini.")}
{ex_l}

<h2>A · mes affinités</h2>
{_f(f"écart(t) = Σ (ma note − {_n(moyenne, 2)}) ÷ (n<sub>t</sub> + {interets.RETENUE})")}
{_f(f"A = {_n(interets.POIDS_AFFINITE)} × [ moy(genres) + langue + ½ décennie + moy(3 thèmes) ],  borné à ±{_n(interets.PLAFOND)}")}
<p>t = genre, langue, décennie ou thème TMDB ; n<sub>t</sub> = mes films notés qui l'ont ;
{_n(moyenne, 2)} = ma moyenne. « Pas pour moi » compte comme {_n(interets.NOTE_REFUS)}★, « M'intéresse » comme {_n(interets.NOTE_INTERET)}★.</p>
{_clair("C'est ma <b>mémoire de spectateur</b>. Pour chaque genre, langue, décennie ou thème, on regarde si "
        "je note ces films au-dessus ou en dessous de ma moyenne habituelle. Le « + " + str(interets.RETENUE) + " » "
        "est une dose de prudence : un restaurant noté 5 étoiles par deux clients ne prouve pas grand-chose, "
        "il faut plusieurs films pour qu'une préférence compte vraiment. Un film qui coche mes catégories "
        "préférées gagne jusqu'à " + _n(interets.PLAFOND) + " points ; un film qui coche celles que je note mal "
        "en perd autant.")}
{ex_a}

<h2>Q · la qualité</h2>
{_f(f"corrigée = (v × note + {interets.VOTES_DE_CONFIANCE} × {_n(interets.MOYENNE_TMDB)}) ÷ (v + {interets.VOTES_DE_CONFIANCE})")}
{_f(f"q = ( {_n(w_public, 2)} × corrigée + {_n(w_critique, 2)} × critique + {_n(w_telerama, 2)} × Télérama + {_n(w_chronicart, 2)} × Chronicart ) ÷ {_n(w_public + w_critique + w_telerama + w_chronicart, 2)} + 0,3 × P  (≤ 10)")}
<p>critique = moy(Metacritic ÷ 10, Rotten Tomatoes ÷ 10). Télérama : {", ".join(f"{telerama.LIBELLES[t]} {_n(v)}" for t, v in telerama.SUR_10.items())}. Chronicart : 2 + 1,5 × note de 1 à 5 (critiques de 1997 à 2018 ; un 0 est un article sans note).
Une mesure absente ne compte pas. Les poids : à quel point mes notes suivent le public, la critique américaine,
Télérama et Chronicart (corrélation, au moins {_n(interets.POIDS_AVIS_MIN)}){"" if d.poids_qualite else " ; faute d'assez de films notés, chaque mesure compte pareil"}.</p>
{_f(f"Q = {_n(interets.POIDS_QUALITE)} × (q − {_n(interets.QUALITE_NEUTRE)})")}
{_clair("On ajoute <b>" + str(interets.VOTES_DE_CONFIANCE) + " spectateurs moyens</b> dans la salle avant "
        "de lire la note. Si seulement dix personnes ont adoré le film, leur enthousiasme se dilue dans la foule ; "
        "si trois mille l'ont adoré, il tient. Puis on demande l'avis des critiques, quand on l'a. Un film au-dessus "
        "de " + _n(interets.QUALITE_NEUTRE) + "/10 gagne des points, un film en dessous en perd : la célébrité ne "
        "compte pas, seul ce qu'on en pense compte.")}
{ex_q}

<h2>P · les prix de festival</h2>
{_f(f"P = meilleur prix + 0,5 × (nombre de prix − 1)   sinon   P = meilleure sélection ; + {_n(cahiers.POIDS)} si top 10 des Cahiers, + {_n(site.POIDS_NYT)} si top 100 du NYT")}
<p class=discret>Sélection sans prix : {" · ".join(f"{escape(nom)} {_n(v)}" for nom, v in wikidata.FESTIVALS.values())}.</p>
<p class=discret>{" · ".join(f"{escape(nom)} {_n(v)}" for nom, v in sorted(wikidata.PRIX.values(), key=lambda e: -e[1]))}</p>
{_clair("Comme un sportif : la <b>médaille la plus brillante</b> compte en entier (une Palme d'or vaut plus "
        "qu'un prix du public), chaque médaille en plus n'ajoute qu'une petite décoration. Les Oscars ne sont "
        "pas sur la liste : on récompense le cinéma des festivals, pas celui des campagnes de promotion.")}
{ex_p}

<h2>M · Momo</h2>
{_f(f"M = {_n(interets.BONUS_MOMO_FILM)} × [articles sur le film] + {_n(interets.BONUS_MOMO_PERSONNE)} × [articles sur une de ses personnes]")}
{_clair("Le <b>bouche-à-oreille de mes lectures</b> : si un article que j’ai gardé parle du film, ou de "
        "quelqu'un qui l'a fait, le film reçoit un petit coup de pouce. Les crochets valent 1 si c'est vrai, 0 sinon.")}

<h2>E · mes envies</h2>
{_f(f"E = {_n(interets.BONUS_INTERET_FILM)} × [le film m'intéresse] + {_n(interets.BONUS_INTERET_PERSONNE)} × [une de ses personnes clés a fait un film qui m'intéresse]")}
{_clair("Ce que j’ai <b>entouré</b> (page Envies, ou « M'intéresse » sur une fiche) remonte, et entraîne un peu "
        "les autres films de ses réalisateurs et techniciens. Aucune demande n'est faite à Seerr.")}

<h2>F · les réalisatrices</h2>
{_f(f"F = {_n(interets.BONUS_REALISATRICE)} × [le film est réalisé ou coréalisé par une femme]")}
{_clair("Les réalisatrices sont rares dans ce que j’ai vu : ce <b>coup de pouce</b> "
        "fait remonter les leurs, à la mesure d'un lien solide avec mes films. Le genre est celui que renseigne TMDB.")}

<h2>G · indépendants et gros studios</h2>
{_f(f"G = {_n(interets.BONUS_INDEPENDANT)} × [maison indépendante] − {_n(interets.MALUS_STUDIO)} × [produit par une major depuis {interets.STUDIOS_DEPUIS}, ou budget ≥ {interets.BLOCKBUSTER // 1_000_000} M$]")}
<p class=discret>Indépendants : {escape(" · ".join(sorted(interets.INDEPENDANTS - {"Neon"})))}, et le mot-clé TMDB « independent film ».</p>
<p class=discret>Gros studios : {escape(" · ".join(sorted(interets.GROS_STUDIOS)))}.</p>
{_clair("Les majors hollywoodiennes et leurs marques grand public (pas leurs filiales d'auteur comme Searchlight "
        "ou Focus Features) <b>reculent d'un cran</b> ; les maisons indépendantes, d'A24 aux Films du Losange, "
        "<b>avancent d'un demi-cran</b>. Avant " + str(interets.STUDIOS_DEPUIS) + ", tout Hollywood passait par les studios : les "
        "classiques n'y perdent rien.")}

<h2>Filtres et diversité</h2>
<p>Chaque rubrique : les {site.RECOS} meilleurs, puis la première pépite de la rubrique ({_n(site.PEPITE_VOTES[0])} à
{_n(site.PEPITE_VOTES[1])} votes, q ≥ {_n(site.PEPITE_QUALITE)}), puis le premier film qui sort de mes
habitudes (langue vue moins de 3 fois ou genre moins de 5, sans l'avoir mal noté). Jamais A &lt; {_n(site.AFFINITE_MIN)}.
Exclus : vus, écartés, &lt; {requetes.LONG_METRAGE} min, documentaires, téléfilms, &lt; {requetes.VOTES_MIN} votes.
Au plus {requetes.PAR_PERSONNE} films par personne, {site.PAR_FAMILLE} par famille et par rubrique.</p>
{_clair("Un <b>videur</b> à l'entrée écarte ce qui n'a rien à faire là (déjà vu, refusé, trop court…). Puis "
        "un <b>plan de table</b> : jamais plus de " + str(site.PAR_FAMILLE) + " films de la même famille à la même "
        "table. Chaque rubrique sert les trois meilleurs plats de la carte, puis une spécialité peu connue mais "
        "excellente, puis un plat d'une cuisine que je connais peu, pour goûter autre chose sans tomber dans ce "
        "que je n'aime pas.")}

<h2>Rubriques</h2>
<table class=calcul><tr><th>Rubrique</th><th>Condition</th><th>Tri</th></tr>{table_r}</table>
</article>"""
    return site.page("À propos", corps)
