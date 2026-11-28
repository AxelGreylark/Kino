"""Mes centres d'intérêt, au-delà des personnes : ce que mes notes disent des genres, des
langues, des décennies et des mots-clés TMDB que j’aime, et ce que ma bibliothèque Momo
dit des personnes et des films qui m'intéressent. Rien n'est écrit dans la base : tout se
calcule à la génération du site, à partir de notes.tsv et momo.json."""

from collections import defaultdict

from . import notes_chronicart, telerama

# Une catégorie n'est crue qu'avec assez de notes : l'écart à ma moyenne est « tiré » vers 0
# comme si RETENUE notes moyennes s'y ajoutaient.
RETENUE = 4
POIDS_AFFINITE = 4.0     # points de score par point de note au-dessus de ma moyenne
PLAFOND = 6.0            # bonus (ou malus) d'affinité au plus
BONUS_MOMO_FILM = 1.5    # le film a des articles qui lui sont consacrés dans Momo
BONUS_MOMO_PERSONNE = 1.0  # une personne qui le relie à mes films a des articles dans Momo
NOTE_REFUS = 2.0         # un film « pas pour moi » compte dans le profil comme un film noté 2/5
NOTE_INTERET = 4.0       # un film qui m'intéresse, comme un film noté 4/5
BONUS_INTERET_FILM = 3.0      # le film m'intéresse
BONUS_INTERET_PERSONNE = 1.0  # une de ses personnes clés a fait un film qui m'intéresse
BONUS_REALISATRICE = 1.0      # réalisé ou coréalisé par une femme (genre TMDB)
MALUS_STUDIO = 1.0       # produit par un gros studio hollywoodien, ou budget d'au moins BLOCKBUSTER
BLOCKBUSTER = 80_000_000  # dollars (Wikidata)
STUDIOS_DEPUIS = 1970    # avant, tout Hollywood passait par les studios : pas de malus
# Les majors et leurs marques grand public (noms TMDB) ; pas leurs filiales d'auteur (Searchlight,
# Focus Features, Sony Pictures Classics).
GROS_STUDIOS = {
    "Warner Bros. Pictures", "Warner Bros. Animation", "New Line Cinema", "DC Films", "DC Studios",
    "Universal Pictures", "Illumination", "DreamWorks Pictures", "DreamWorks Animation",
    "Columbia Pictures", "Sony Pictures Animation", "Paramount Pictures", "Paramount Animation",
    "20th Century Fox", "20th Century Studios", "TSG Entertainment", "Walt Disney Pictures",
    "Walt Disney Productions", "Walt Disney Animation Studios", "Pixar", "Marvel Studios",
    "Lucasfilm Ltd.", "Touchstone Pictures", "Metro-Goldwyn-Mayer", "Legendary Pictures",
    "Village Roadshow Pictures", "Lionsgate",
}
BONUS_INDEPENDANT = 0.5  # produit ou distribué par une maison indépendante
# Les mêmes maisons que catalogue.DISTRIBUTEURS_INDEPENDANTS, par leur nom TMDB : un film dont on a
# lu la fiche compte même s'il n'est pas sorti dans les recherches par distributeur.
INDEPENDANTS = {
    "A24", "NEON", "Neon", "Annapurna Pictures", "Searchlight Pictures", "Fox Searchlight Pictures", "IFC Films",
    "Magnolia Pictures", "MUBI", "Sony Pictures Classics", "Killer Films", "Kino Lorber", "Janus Films",
    "Oscilloscope", "Strand Releasing", "Bleecker Street", "Roadside Attractions", "Film Movement",
    "Music Box Films", "Cinereach", "Utopia", "Curzon Artificial Eye", "Les Films du Losange",
    "Why Not Productions", "Haut et Court", "Les Films Pelléas", "CG Cinéma", "Memento Films International",
    "Memento Films Distribution", "Le Pacte", "Pyramide Films", "Diaphana Films", "MK2 Productions",
    "Rectangle Productions", "Chi-Fou-Mi Productions", "Les films du Worso", "Tessalit Productions",
    "Celluloid Dreams", "Komplizen Film", "Lucky Red", "El Deseo", "Zentropa Entertainments",
    "Element Pictures", "Film4 Productions", "Bitters End",
}
NOTE_REVU = 4.0          # un film revu sans note compte comme un film noté 4/5
POIDS_AVIS_MIN = 0.1     # poids au plus bas du public ou de la critique dans q

GENRES = {
    "28": "l'action", "12": "l'aventure", "16": "l'animation", "35": "la comédie", "80": "le policier",
    "99": "le documentaire", "18": "le drame", "10751": "le cinéma familial", "14": "la fantasy",
    "36": "l'histoire", "27": "l'horreur", "10402": "la musique", "9648": "le mystère",
    "10749": "la romance", "878": "la science-fiction", "10770": "le téléfilm", "53": "le thriller",
    "10752": "la guerre", "37": "le western",
}
LANGUES = {
    "fr": "le cinéma français", "en": "le cinéma anglophone", "ja": "le cinéma japonais",
    "ko": "le cinéma coréen", "it": "le cinéma italien", "es": "le cinéma hispanophone",
    "de": "le cinéma allemand", "zh": "le cinéma chinois", "cn": "le cinéma hongkongais",
    "da": "le cinéma danois", "sv": "le cinéma suédois", "fa": "le cinéma iranien",
    "ro": "le cinéma roumain", "pl": "le cinéma polonais", "hu": "le cinéma hongrois", "tr": "le cinéma turc",
    "el": "le cinéma grec", "pt": "le cinéma lusophone", "ru": "le cinéma russe", "hi": "le cinéma indien",
    "ta": "le cinéma tamoul", "te": "le cinéma télougou", "ml": "le cinéma malayalam", "th": "le cinéma thaï",
    "nl": "le cinéma néerlandais", "he": "le cinéma israélien", "ar": "le cinéma arabe", "cs": "le cinéma tchèque",
    "fi": "le cinéma finlandais", "no": "le cinéma norvégien", "is": "le cinéma islandais", "id": "le cinéma indonésien",
    "tl": "le cinéma philippin", "vi": "le cinéma vietnamien", "ka": "le cinéma géorgien", "sr": "le cinéma serbe",
    "bn": "le cinéma bengali", "ur": "le cinéma pakistanais", "uk": "le cinéma ukrainien", "et": "le cinéma estonien",
}


def caracteristiques(film):
    """Ce qui décrit un film pour le profil : [(nature, valeur)]."""
    traits = [("genre", g) for g in (film.get("genres") or "").split(",") if g in GENRES]
    if film.get("langue"):
        traits.append(("langue", film["langue"]))
    if film.get("annee"):
        traits.append(("decennie", film["annee"] // 10 * 10))
    traits += [("mot", m) for m in (film.get("mots_cles") or "").split("|") if m]
    return traits


def profil(films, notes):
    """{(nature, valeur): (écart retenu à ma moyenne, nombre de notes, moyenne)} d'après mes
    films notés."""
    if not notes:
        return {}
    moyenne = sum(notes.values()) / len(notes)
    ecarts, nombres, sommes = defaultdict(float), defaultdict(int), defaultdict(float)
    for i, note in notes.items():
        for trait in set(caracteristiques(films.get(i) or {})):
            ecarts[trait] += note - moyenne
            nombres[trait] += 1
            sommes[trait] += note
    return {t: (ecarts[t] / (nombres[t] + RETENUE), nombres[t], sommes[t] / nombres[t]) for t in ecarts}


def affinite(film, prof):
    """(points, trait le plus parlant) : les genres comptent en moyenne, la langue et la
    décennie chacune, les mots-clés par leurs trois écarts les plus nets ; borné à ±PLAFOND."""
    par_nature = defaultdict(list)
    for trait in caracteristiques(film):
        if trait in prof:
            par_nature[trait[0]].append((prof[trait][0], trait))
    total, parlants = 0.0, []
    for nature, ecarts in par_nature.items():
        if nature == "mot":
            ecarts = sorted(ecarts, key=lambda e: -abs(e[0]))[:3]
        moyenne = sum(e for e, _ in ecarts) / len(ecarts)
        total += moyenne * (0.5 if nature == "decennie" else 1)
        parlants += ecarts
    points = max(-PLAFOND, min(PLAFOND, POIDS_AFFINITE * total))
    meilleur = max(parlants, key=lambda e: e[0], default=(0, None))
    return points, meilleur[1] if meilleur[0] > 0 else None


def nom_trait(trait):
    """« le cinéma japonais », « le drame », « le thème « vengeance » »."""
    nature, valeur = trait
    if nature == "genre":
        return GENRES[valeur]
    if nature == "langue":
        return LANGUES.get(valeur, "ce cinéma")
    if nature == "decennie":
        return f"le cinéma des années {str(valeur)[2:] if valeur < 2000 else valeur}"
    return f"le thème « {valeur} »"


def libelle(trait, prof):
    """« le cinéma japonais, que je note 4,3 en moyenne »."""
    nom = nom_trait(trait)
    _, n, moyenne = prof[trait]
    return f"{nom}, que je note {moyenne:.1f}".replace(".", ",") + f" en moyenne sur {n} films"


def bonus_momo(film_id, personnes, momo_films, momo_personnes):
    """Points pour un film que ma bibliothèque Momo signale : des articles qui lui sont
    consacrés, ou à une des personnes qui le relient à mes films."""
    return ((BONUS_MOMO_FILM if momo_films.get(film_id) else 0)
            + (BONUS_MOMO_PERSONNE if any(momo_personnes.get(p) for p in personnes) else 0))


def bonus_interet(film_id, personnes, interesses, personnes_interet):
    """Points pour un film que j’ai marqué « m'intéresse », ou fait par quelqu'un (poste clé)
    d'un film qui m'intéresse."""
    return ((BONUS_INTERET_FILM if film_id in interesses else 0)
            + (BONUS_INTERET_PERSONNE if personnes_interet & set(personnes) else 0))


# Qualité, indépendante de la notoriété : la note TMDB tirée vers la moyenne quand il y a peu
# de votes (un 9/10 sur 12 votes ne prouve rien), les critiques quand Wikidata les donne, et les
# prix de festival.
MOYENNE_TMDB = 6.5
VOTES_DE_CONFIANCE = 150   # autant de votes « moyens » ajoutés à ceux du film
QUALITE_NEUTRE = 6.5
POIDS_QUALITE = 1.5        # points de score par point de qualité au-dessus de QUALITE_NEUTRE


def note_tmdb_corrigee(film):
    votes, note = film.get("votes") or 0, film.get("note")
    if note is None:
        return None
    return (votes * note + VOTES_DE_CONFIANCE * MOYENNE_TMDB) / (votes + VOTES_DE_CONFIANCE)


def _critique(film):
    """La critique sur 10 : moyenne de Metacritic et de Rotten Tomatoes, quand on les a."""
    mesures = [film[c] / 10 for c in ("metacritic", "rotten") if film.get(c)]
    return (sum(mesures) / len(mesures), len(mesures)) if mesures else (None, 0)


def _telerama(film):
    """La note de Télérama sur 10 (voir telerama.SUR_10), quand on l'a."""
    return telerama.SUR_10.get(film.get("telerama"))


def _chronicart(film):
    n = film.get("chronicart")
    return None if n is None else notes_chronicart.sur_10(n)


def correlation(paires):
    """Coefficient de Pearson de [(x, y)], ou None s'il y a trop peu de points ou aucune variation."""
    if len(paires) < 10:
        return None
    n = len(paires)
    mx, my = sum(x for x, _ in paires) / n, sum(y for _, y in paires) / n
    sxy = sum((x - mx) * (y - my) for x, y in paires)
    sx = sum((x - mx) ** 2 for x, _ in paires) ** .5
    sy = sum((y - my) ** 2 for _, y in paires) ** .5
    return sxy / (sx * sy) if sx and sy else None


def poids_qualite(films, notes):
    """(poids du public, de la critique américaine, de Télérama, de Chronicart) dans q : à quel point
    mes notes suivent chacun (corrélation, au moins POIDS_AVIS_MIN) ; None, poids d'origine, faute
    d'assez de films notés. Télérama ou Chronicart sans assez de films notés en commun : poids 1."""
    def suivi(avis):
        return correlation([(n, a) for i, n in notes.items() if (a := avis(films.get(i) or {})) is not None])
    public, critique = suivi(note_tmdb_corrigee), suivi(lambda f: _critique(f)[0])
    if public is None or critique is None:
        return None
    francais = [suivi(_telerama), suivi(_chronicart)]
    return (max(public, POIDS_AVIS_MIN), max(critique, POIDS_AVIS_MIN),
            *(1.0 if c is None else max(c, POIDS_AVIS_MIN) for c in francais))


def qualite(film, prix=0.0, poids=None):
    """Sur 10 : moyenne de la note TMDB corrigée (le public), de la critique américaine (Metacritic,
    Rotten Tomatoes), de Télérama et de Chronicart, plus un peu pour les prix (`prix` : poids des prix de festival).
    `poids` : (public, critique, Télérama, Chronicart), voir poids_qualite ; sans lui, chaque mesure compte pareil."""
    public, (critique, n) = note_tmdb_corrigee(film), _critique(film)
    avis = (public, critique, _telerama(film), _chronicart(film))
    mesures = [(m, w) for m, w in zip(avis, poids or (1, n, 1, 1)) if m is not None]
    if not mesures:
        return None
    return min(10.0, sum(m * w for m, w in mesures) / sum(w for _, w in mesures) + 0.3 * prix)


def gros_studio(film):
    """Un film de gros studio : produit par une major depuis STUDIOS_DEPUIS, ou au budget d'au
    moins BLOCKBUSTER."""
    if (film.get("budget") or 0) >= BLOCKBUSTER:
        return True
    return ((film.get("annee") or 0) >= STUDIOS_DEPUIS
            and bool(set((film.get("studios") or "").split("|")) & GROS_STUDIOS))


def independant(film):
    return bool(film.get("independant")) or bool(set((film.get("studios") or "").split("|")) & INDEPENDANTS)


def bonus_studio(film):
    """G : un peu plus pour une maison indépendante, moins pour un gros studio."""
    return ((BONUS_INDEPENDANT if independant(film) else 0.0)
            - (MALUS_STUDIO if gros_studio(film) else 0.0))


def bonus_qualite(q):
    return 0.0 if q is None else POIDS_QUALITE * (q - QUALITE_NEUTRE)


def peu_explore(trait, prof, vus_par_trait, seuil=3):
    """Une langue ou un genre que j’ai peu vu (moins de `seuil` films), sans l'avoir mal noté."""
    return vus_par_trait.get(trait, 0) < seuil and (prof.get(trait, (0,))[0] >= 0)
