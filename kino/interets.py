"""Mes centres d'intérêt, au-delà des personnes : ce que mes notes disent des genres, des
langues, des décennies et des mots-clés TMDB que j'aime, et ce que ma bibliothèque Momo
dit des personnes et des films qui m'intéressent. Rien n'est écrit dans la base : tout se
calcule à la génération du site, à partir de notes.tsv et momo.json."""

from collections import defaultdict

# Une catégorie n'est crue qu'avec assez de notes : l'écart à ma moyenne est « tiré » vers 0
# comme si RETENUE notes moyennes s'y ajoutaient.
RETENUE = 4
POIDS_AFFINITE = 4.0     # points de score par point de note au-dessus de ma moyenne
PLAFOND = 6.0            # bonus (ou malus) d'affinité au plus
BONUS_MOMO_FILM = 1.5    # le film a des articles qui lui sont consacrés dans Momo
BONUS_MOMO_PERSONNE = 1.0  # une personne qui le relie à mes films a des articles dans Momo
NOTE_REFUS = 2.0         # un film « pas pour moi » compte dans le profil comme un film noté 2/5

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


def libelle(trait, prof):
    """« le cinéma japonais, que tu notes 4,3 en moyenne »."""
    nature, valeur = trait
    if nature == "genre":
        nom = GENRES[valeur]
    elif nature == "langue":
        nom = LANGUES.get(valeur, "ce cinéma")
    elif nature == "decennie":
        nom = f"le cinéma des années {str(valeur)[2:] if valeur < 2000 else valeur}"
    else:
        nom = f"le thème « {valeur} »"
    _, n, moyenne = prof[trait]
    return f"{nom}, que tu notes {moyenne:.1f}".replace(".", ",") + f" en moyenne sur {n} films"


def bonus_momo(film_id, personnes, momo_films, momo_personnes):
    """Points pour un film que ma bibliothèque Momo signale : des articles qui lui sont
    consacrés, ou à une des personnes qui le relient à mes films."""
    return ((BONUS_MOMO_FILM if momo_films.get(film_id) else 0)
            + (BONUS_MOMO_PERSONNE if any(momo_personnes.get(p) for p in personnes) else 0))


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


def qualite(film, prix=0.0):
    """Sur 10 : moyenne de la note TMDB corrigée et des critiques disponibles (Metacritic,
    Rotten Tomatoes), plus un peu pour les prix (`prix` : poids des prix de festival)."""
    mesures = [m for m in (note_tmdb_corrigee(film),
                           film["metacritic"] / 10 if film.get("metacritic") else None,
                           film["rotten"] / 10 if film.get("rotten") else None) if m is not None]
    if not mesures:
        return None
    return min(10.0, sum(mesures) / len(mesures) + 0.3 * prix)


def bonus_qualite(q):
    return 0.0 if q is None else POIDS_QUALITE * (q - QUALITE_NEUTRE)


def peu_explore(trait, prof, vus_par_trait, seuil=3):
    """Une langue ou un genre que j'ai peu vu (moins de `seuil` films), sans l'avoir mal noté."""
    return vus_par_trait.get(trait, 0) < seuil and (prof.get(trait, (0,))[0] >= 0)
