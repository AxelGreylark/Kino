# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Une seule personne : Anthony, cinéphile, propriétaire du site. Il l'ouvre surtout le soir sur l'iPad (et parfois l'iPhone ou le Mac) pour choisir un film à regarder, marquer ce qu'il a vu, le noter, et repérer ce qui sort en salle ou en vidéo. Le site n'est accessible que sur son réseau Tailscale ; il n'a pas d'autre public.

## Product Purpose

Kino est un « Roon du cinéma » : il relie les films par les personnes qui les ont faits (réalisation, image, montage, musique, scénario, décors, costumes, interprétation) pour recommander, à partir de ce qu'Anthony a déjà vu et noté, des films à voir ce soir, en salle, en vidéo ou plus tard. Réussir, c'est qu'il trouve en deux minutes un film qui lui plaît, et qu'il découvre des films moins connus qu'il n'aurait pas cherchés.

## Positioning

Les recommandations passent par les artisans du cinéma qu'il connaît déjà (« photographie par Ben Davis, 6 de tes films »), pas par la popularité ni par des goûts agrégés. Tout se calcule sur ses propres données (Plex, historique, notes, bibliothèque d'articles Momo) avec une IA locale (Gemma) ; la recette est publique dans la page À propos.

## Operating Context

- Site statique régénéré chaque heure sur le Mac (`python3 -m kino sync`) et servi par la mediabox (http://mediabox:8099).
- Actions depuis le site : marquer vu (répercuté dans Plex), noter sur 5 (répercuté dans Plex), écarter « Pas pour moi », demander un film dans Seerr, ouvrir les séances AlloCiné près de Paris, la page iTunes, une bande-annonce.
- Accueil en rubriques (Ce soir, À l'affiche, Tout juste disponible, Leur chef-d'œuvre qui te manque, Films qui pourraient te plaire, Lu dans Momo, Pépites, Hors de tes habitudes, puis « Pour flâner »), fiches film et personne, pages À voir, Compléter (mosaïque pour cocher et noter vite), À noter, Carte (graphe de tous ses films), À propos.

## Capabilities and Constraints

- Code, commentaires, textes et messages en français ; tutoiement.
- Pages HTML générées en Python, CSS et JS faits main, sans framework ni dépendance de build ; bibliothèques JS vendorisées (Graphology, Sigma) pour la carte.
- Le catalogue (kino.sqlite) est jetable ; aucune donnée personnelle n'y est écrite. Jamais de jeton affiché.
- Données des films et personnes : TMDB (mention obligatoire), Wikidata, Wikipédia, iTunes ; affiches TMDB.
- Environ 83 000 pages générées : tout changement de gabarit doit rester léger.

## Brand Commitments

- Nom : Kino.
- Ton : sobre, précis, phrases courtes ; pas de « Recommandé car… » ; le générique court (« Réalisé par…, Photographie par…, Musique par…, Avec… ») est voulu sous chaque film recommandé.

## Evidence on Hand

Données réelles : son historique, ses notes, sa bibliothèque Plex, ses articles Momo. Aucune donnée à inventer.

## Product Principles

1. Le film d'abord : les affiches et le générique portent l'interface.
2. Expliquer pourquoi un film est proposé, par les personnes qui le relient à ses goûts.
3. Agir sans quitter la page : vu, note, écarter, demander.
4. Favoriser la découverte (films d'auteur, festivals, pépites peu vues) plutôt que la popularité.
5. Tout reste local et personnel.
