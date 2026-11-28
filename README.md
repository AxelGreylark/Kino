# Kino

Un « Roon du cinéma » : partir de mes films vus, rendre chaque nom du générique
cliquable, relier les films et les techniciens entre eux.

Ce dépôt contient pour l'instant la première brique : **le catalogue**, une base
SQLite construite par un script à partir de Trakt, Plex et TMDB, et quelques
requêtes pour juger si les liens sont intéressants. L'app viendra lire cette base.

## Mise en route

Python 3.10 ou plus récent, sans aucune dépendance.

```sh
cp .env.exemple .env      # puis remplir les clés
python3 -m kino sync      # construit kino.sqlite
```

Il faut :

- **TMDB** : le « jeton d'accès en lecture à l'API » (Paramètres → API du compte).
- **Trakt** : le « Client ID » d'une application créée sur
  `trakt.tv/oauth/applications`, et le nom du profil. Le profil doit être public,
  sinon ajouter un jeton d'accès (`TRAKT_JETON`).
- **Plex** : l'adresse du serveur (`http://adresse-du-NAS:32400`) et son
  `X-Plex-Token`. Pour le trouver : dans Plex Web, ouvrir un film, « … » →
  « Voir les infos » → « Voir le XML » ; le jeton est à la fin de l'adresse de
  la page, après `X-Plex-Token=`.

Avec `PLEX_DEPUIS=AAAA-MM-JJ`, `sync` lit aussi l'historique en ligne du compte
plex.tv, à partir de cette date : les films marqués vus dans l'app Plex, même
absents du serveur (recherche, onglet « Découvrir »). Ils sont recopiés dans
`vus.tsv`. La date évite de reprendre un vieil historique déjà trié à la main.

Trakt et Plex sont chacun facultatifs, mais il faut au moins une source.

Une troisième source se passe de tout compte : **`vus.tsv`**, une liste saisie à la
main (jamais versionnée). Une ligne par visionnage, colonnes séparées par des
tabulations : identifiant TMDB, date (vide si inconnue), titre pour mémoire.

```
9323		Ghost in the Shell
976893	2024-03-10	Perfect Days
```

Elle sert aux films vus ailleurs, et à ceux que Plex a oubliés : Plex ne marque
« vu » que les films encore présents sur le serveur. Pour ne plus en perdre,
`sync` y recopie chaque film vu sur Plex, avec sa date.

Pour y ajouter un film sans ouvrir le fichier :

```sh
python3 -m kino ajouter "Perfect Days"                 # vu aujourd'hui
python3 -m kino ajouter "Ghost in the Shell" --annee 1995 --sans-date
python3 -m kino ajouter "Heat" --date 2024-06-01        # en cas de doute, la liste des candidats s'affiche
python3 -m kino ajouter 9323                           # par identifiant TMDB
```

## Les questions

```sh
python3 -m kino stats                      # taille du catalogue
python3 -m kino techniciens                # qui revient le plus derrière la caméra, aux postes clés (--tout : tous)
python3 -m kino techniciens --poste "Director of Photography"
python3 -m kino duos                       # les couples qui reviennent, sans les interprètes (--distribution)
python3 -m kino a-voir                     # films non vus les plus reliés, avec leurs raisons (sans documentaires ni téléfilms)
python3 -m kino personne "Deakins"         # filmographie, films vus cochés, « vus 7 sur 23 »
```

## Le site

Brouillon de l'interface, avant l'app SwiftUI : un site statique régénéré à chaque
`sync` (ou par `python3 -m kino site`) dans `site/`.

- **Fil** : une vingtaine de cartes, les mêmes toute la journée. Les films vus
  récents d'abord, puis un mélange de films vus sans date, de personnes qui
  reviennent et de films à voir.
- **Films cultes** : des films pas encore vus, boudés en salle (recettes sous deux
  fois le budget, ou sous 15 M$ sans budget connu) mais aimés de la critique
  (Rotten Tomatoes 80 % ou Metacritic 70) et du public (7,2/10 sur TMDB, 500 votes).
  Box-office, budget et critiques viennent de Wikidata, retrouvés par
  l'identifiant TMDB. Seuls ceux reliés à tes films sont proposés, avec ce qui les relie.
- **Fiche film** : les postes clés avec « N de tes films » à côté de chaque nom
  qui revient, le reste du générique replié par département, la saga, et la
  bande-annonce YouTube (en VO, sinon en anglais, sinon en français ; le lecteur ne se charge
  qu'au clic) pour les films vus, en salle et les 300 mieux reliés à voir.
- **Fiche personne** : ses films vus, ce qui manque trié par score, ses
  collaborateurs réguliers, la biographie : l'introduction de l'article Wikipédia
  en français, trouvé par l'identifiant Wikidata que donne TMDB (pas de recherche
  par nom, donc pas d'homonyme) ; à défaut TMDB en français, Wikipédia en anglais,
  puis TMDB en anglais.
- **À voir**, une recherche sur tout le catalogue, et le fil d'Ariane du parcours.
- **Marquer vu** depuis la fiche d'un film pas encore vu (aujourd'hui, ou date
  inconnue) : la ligne s'ajoute à `vus.tsv` sur la mediabox, et le site la
  montre au prochain `sync`.
- **Compléter** : une mosaïque de films probablement vus (à tour de rôle connus,
  français, indépendants ; Palmes et Lions d'or en avant, franchises et blockbusters
  en arrière) à cocher « vu, date inconnue » puis noter ; « aucun des autres » les
  écarte pour de bon (`pas_vus.tsv`).
- **À noter** : les films vus sans note, à noter d'un toucher. Les notes
  (`notes.tsv`, jamais dans la base) partent aussi dans Plex et pèsent dans les liens :
  un film noté 5/5 compte 1,5, sans note 1 ; noté 2/5 ou moins, il compte contre (−0,5, −1)
  et éloigne des autres films de ses personnes.
- **Nouveautés VOD** : les sorties récentes des classements iTunes France
  reliées à tes films.
- **Dans mes articles** : sur la fiche d'un film ou d'une personne, les articles de la
  bibliothèque Momo qui lui sont consacrés, ouverts dans l'app par un lien `feuillet://`.

`python3 -m kino momo` (sur le Mac, avec Ollama) relie les articles de Momo aux
films et aux personnes, puis régénère le site. La recherche plein texte de l'index
de Dis Momo (`MOMO_INDEX`, `~/momo-rag/index.sqlite` par défaut) propose :

- pour les films, les articles dont un passage cite un film vu et son réalisateur ;
- pour les personnes, ceux qui citent en entier le nom de quelqu'un qui revient dans
  au moins deux films vus à la réalisation, au scénario, à l'image, au montage, à la
  musique, aux costumes ou à la production (pas les interprètes).

Ensuite, il trie toute la bibliothèque : cinéma ou pas (l'adresse suffit pour les
rubriques cinéma du Monde et du NYT, Gemma lit titre et résumé des autres), puis relève
dans les articles de cinéma les films qu'ils recommandent ou analysent favorablement,
retrouvés sur TMDB par titre et année. Ils forment la rubrique **Le web en parle** de
l'accueil, et la fiche du film cite l'article.

Le modèle local (`MOMO_MODELE`, `gemma4:26b-mlx` par défaut) lit chaque article
avec la liste de ce qu'il pourrait traiter (pour un film, aussi les autres volets
de sa saga ; pour une personne, son métier et quelques films) et dit seul ce qui en
est le sujet. Ses avis restent dans `momo.json` (personnel, non versionné) : un
article n'est relu que si sa liste de candidats change, et `sync` se contente de
les afficher.

Avec `KINO_DISTANT=root@mediabox:/opt/kino`, la mediabox garde `vus.tsv` et
`notes.tsv` (ils y font foi : `sync` et `ajouter` les rapatrient puis les y
renvoient) et sert le site, publié par rsync avec le code de `kino`, sur le
réseau Tailscale seulement. Le serveur (`kino/serveur.py`, bibliothèque standard)
sert les pages et note les films marqués vus ; l'installer une fois :

    scp mediabox/kino.service root@mediabox:/etc/systemd/system/
    ssh root@mediabox 'systemctl daemon-reload && systemctl enable --now kino \
      && tailscale serve --bg --http=8099 http://127.0.0.1:8098'

soit http://mediabox:8099. Chaque publication le redémarre. Dans `/opt/kino/.env` :
`SEERR_CLE` (boutons Seerr) et `PLEX_JETON` (films marqués vus et notés aussi dans Plex).

Sur le Mac, `mac/fr.anthony.kino-sync.plist` lance `sync` toutes les heures :

    cp mac/fr.anthony.kino-sync.plist ~/Library/LaunchAgents/
    launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/fr.anthony.kino-sync.plist

(journal : `~/Library/Logs/kino-sync.log`). Lancé par launchd, Python n'a pas forcément
l'accès au réseau local que macOS accorde au Terminal : si le NAS ne répond pas, `sync`
reprend la dernière liste de la bibliothèque Plex (`plex.json`, personnel) et fait le reste.
Pour qu'il lise vraiment Plex, autoriser Python dans Réglages Système → Confidentialité et
sécurité → Réseau local.

## Comment ça marche

1. **Films vus.** Trakt fait foi (chaque lecture, avec sa date, et les notes).
   Plex complète : sa dernière lecture d'un film est ajoutée si Trakt ne l'a pas
   ce jour-là, et les films présents sur le serveur sont marqués `dans_plex`.
   Tout est rapproché par l'identifiant TMDB, jamais par le titre.
2. **Génériques.** Pour chaque film vu, TMDB donne la distribution et l'équipe
   entière, par département et par poste.
3. **Filmographies.** Seulement pour les personnes qui reviennent dans au moins
   deux films vus à un **poste clé** (réalisation, image, montage, musique,
   scénario, décors, costumes, ou l'un des cinq premiers rôles). C'est ce
   qui fait entrer les films non vus dans la base, et ce qui permet « vus sur total ».
4. **Sagas.** Les volets des sagas des films vus sont reliés entre eux.

Le catalogue est **jetable** : `sync` le vide et le reconstruit à chaque fois.
Seule la table `cache` persiste (réponses de TMDB, gardées 30 jours), ce qui rend
les reconstructions rapides. Rien de personnel ne doit donc être écrit dans cette
base : les notes vivront dans une base à part.

Dans `techniciens`, `duos` et `a-voir`, une saga vue compte pour **une seule
œuvre** : sans cela, neuf Star Wars faits par la même équipe écrasent tous les
autres liens. La fiche `personne` continue de compter les films.

Le score de `a-voir` additionne, pour les trois liens les plus forts d'un film, la
racine du nombre d'œuvres vues avec la personne, multipliée par le poids de son
poste : réalisation et image 1 ; montage, décors et scénario 0,8 ; costumes 0,7 ;
musique 0,5 ; interprètes 0,2. Une équipe très suivie reste en tête sans écraser
les autres pistes. Une même personne ne porte pas plus
de trois films de la liste ; le reste de sa filmographie est dans sa fiche.

## La base

| Table | Contenu |
| --- | --- |
| `film` | un film ; `complet = 1` si son générique entier est chargé |
| `personne` | une personne ; `filmographie = 1` si toute sa filmographie est chargée |
| `credit` | film, personne, département, poste, rôle ; `cle = 1` pour les postes clés |
| `visionnage` | film, date, source (`trakt`, `plex` ou `liste`) ; date vide : vu, sans savoir quand |
| `note` | note Trakt sur 10 |
| `lien_film` | lien entre deux films (pour l'instant : `saga`) |
| `vu` (vue) | films vus, nombre de fois, dernière date, œuvre (la saga, s'il y en a une) |

Les postes et départements gardent leurs noms TMDB (en anglais) dans la base ;
la traduction se fait à l'affichage.

## Archive Chronic'art

Le site de Chronic'art expose l'API WordPress : on en garde une copie brute,
puis on en sort les critiques. Les textes restent la propriété du magazine et
de leurs auteurs : archive personnelle, jamais republiée en entier.

```sh
# 1. Copie brute (≈ 140 requêtes, une par seconde)
mkdir -p ~/Chronicart/api && cd ~/Chronicart/api
curl -s "https://www.chronicart.com/wp-json/wp/v2/categories?per_page=100" > categories.json
for page in $(seq 1 140); do
  f=$(printf 'posts-%03d.json' $page)
  curl -sf "https://www.chronicart.com/wp-json/wp/v2/posts?per_page=100&page=$page&orderby=id&order=asc&_embed=author,wp:term" -o "$f" || { rm -f "$f"; break; }
  sleep 1
done

# 2. Critiques de cinéma (rubrique « cinema » et ses sous-rubriques)
cd ~/Kino
python3 -m kino chronicart ~/Chronicart/api --sortie ~/Chronicart
```

Résultat dans `~/Chronicart` : `critiques.jsonl` (une critique par ligne :
titre, date, auteur, rubriques, mots-clés, chapeau, texte, lien, images),
`critiques/AAAA/<id>-<slug>.md` pour la lecture ou l'import dans Momo, et
`images.txt`, les images à télécharger à part. `--tout` garde toutes les rubriques.

Puis chaque critique est rattachée à son film TMDB (titre, réalisateur cité dans le texte,
année) ; le résultat va dans `rattachements.jsonl`, avec un degré de confiance :

```sh
python3 -m kino rattacher ~/Chronicart/critiques.jsonl
```

`python3 -m kino site` lit ensuite ces deux fichiers dans `~/Chronicart` (ou dans
`KINO_CHRONICART`) : les rattachements « sûr » et « probable » ajoutent à la fiche du
film un extrait de la critique, son auteur et le lien vers la page d'origine et sa copie
dans la Wayback Machine ; le profil montre les plumes qui ont écrit sur le plus de films
vus. Rien n'est écrit dans la base.

## Tests

```sh
python3 -m unittest discover -s tests
```

Ils tournent sans réseau, sur des réponses factices.

## Ensuite

- Liens entre films par Wikidata (adaptation, remake, « inspiré de »).
- Coulisses : Wikipédia, et les passages des articles de Momo.
- Le chemin le plus court entre deux films.
- L'app SwiftUI, et la base des notes personnelles.

Données de films et de personnes fournies par TMDB ; ce projet n'est ni approuvé
ni certifié par TMDB.
