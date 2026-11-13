"""Biographies tirées de Wikipédia : l'introduction de l'article, en texte simple.

Le chemin passe par l'identifiant Wikidata que donne TMDB, jamais par une recherche
sur le nom : pas d'homonyme possible. Les appels sont groupés (50 identifiants par appel
à Wikidata, 20 articles par appel à Wikipédia) et faits un par un, Wikimédia refusant
les rafales ; chaque réponse est rangée personne par personne dans le cache de TMDB."""

import re
from urllib.parse import quote, urlencode

from .reseau import ErreurReseau

WIKIDATA = "https://www.wikidata.org/w/api.php?"
# Prononciation et restes des modèles retirés : « (/ˈstiːvən/) », « ( ) », « ( Écouter) »…
VIDES = re.compile(r"\s*\((?:[\s,;:]|Écouter|Listen|/[^/()]*/|\[[^\]()]*\])*\)")


def nettoyer(texte):
    paragraphes = [VIDES.sub("", p).strip() for p in (texte or "").split("\n")]
    return "\n".join(p for p in paragraphes if p)


def par_lots(tmdb, cles, taille, telecharger):
    """{clé: valeur} depuis le cache ; les clés manquantes sont demandées par lots à
    `telecharger(lot) -> {clé: valeur}`, puis rangées une à une."""
    resultat, manquantes = {}, []
    for cle, nom in cles.items():
        trouve, corps = tmdb._en_cache(nom)
        if trouve:
            resultat[cle] = corps
        else:
            manquantes.append(cle)
    for debut in range(0, len(manquantes), taille):
        lot = manquantes[debut:debut + taille]
        reponses = telecharger(lot)
        tmdb.appels += 1
        for cle in lot:
            resultat[cle] = reponses.get(cle)
            tmdb._ranger(cles[cle], resultat[cle])
        tmdb.con.commit()
    return resultat


def _titres(tmdb, qs, langue):
    """{Q…: titre de l'article dans cette langue, ou None}."""
    def telecharger(lot):
        corps = tmdb.lire(WIKIDATA + urlencode({
            "action": "wbgetentities", "ids": "|".join(lot), "props": "sitelinks",
            "sitefilter": f"{langue}wiki", "format": "json"}), {}) or {}
        return {q: ((e.get("sitelinks") or {}).get(f"{langue}wiki") or {}).get("title")
                for q, e in (corps.get("entities") or {}).items()}
    return par_lots(tmdb, {q: f"wikidata:{langue}:{q}" for q in qs}, 50, telecharger)


def _extraits(tmdb, titres, langue):
    """{titre: introduction en texte simple, ou None}."""
    def telecharger(lot):
        corps = tmdb.lire(f"https://{langue}.wikipedia.org/w/api.php?" + urlencode({
            "action": "query", "prop": "extracts", "exintro": 1, "explaintext": 1, "exlimit": "max",
            "redirects": 1, "format": "json", "titles": "|".join(lot)}), {}) or {}
        requete = corps.get("query") or {}
        textes = {p.get("title"): p.get("extract") for p in (requete.get("pages") or {}).values()}
        # Le titre demandé a pu être normalisé, puis redirigé, avant d'arriver à sa page.
        renvois = {r["from"]: r["to"] for r in (requete.get("normalized") or []) + (requete.get("redirects") or [])}

        def page(t):
            for _ in range(3):
                t = renvois.get(t, t)
            return t
        return {t: textes.get(page(t)) for t in lot}
    return par_lots(tmdb, {t: f"wikipedia:{langue}:{t}" for t in titres}, 20, telecharger)


def biographies(con, tmdb, langue, seulement_sans_bio=False, journal=print):
    """Remplace la biographie des personnes à filmographie par l'introduction de leur
    article Wikipédia dans cette langue, quand il existe. Wikipédia injoignable : on garde
    ce qu'on a."""
    condition = " AND COALESCE(biographie, '') = ''" if seulement_sans_bio else ""
    gens = [(l["tmdb_id"], l["wikidata"]) for l in con.execute(
        f"SELECT tmdb_id, wikidata FROM personne WHERE filmographie = 1 AND wikidata IS NOT NULL{condition}")]
    try:
        titres = _titres(tmdb, [q for _, q in gens], langue)
        extraits = _extraits(tmdb, sorted({t for t in titres.values() if t}), langue)
    except ErreurReseau as erreur:
        journal(f"Wikipédia ({langue}) injoignable, biographies laissées telles quelles : {erreur}")
        return
    for i, q in gens:
        titre = titres.get(q)
        texte = nettoyer(extraits.get(titre)) if titre else ""
        if len(texte) >= 80:  # une ligne seule ne vaut pas mieux que TMDB
            source = f"https://{langue}.wikipedia.org/wiki/{quote(titre.replace(' ', '_'))}"
            con.execute("UPDATE personne SET biographie = ?, bio_source = ? WHERE tmdb_id = ?", (texte, source, i))
