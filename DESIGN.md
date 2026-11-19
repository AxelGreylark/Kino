---
name: Kino
description: Planche contact personnelle pour choisir un film le soir, reliée par les artisans du cinéma.
colors:
  papier: "#f4f4f1"
  surface: "#ffffff"
  encre: "#121212"
  discret: "#575752"
  trait: "#d9d9d3"
  crayon-rouge: "#e3312d"
  vu: "#3d3d39"
  film: "#0e0e0d"
  sur-film: "#ecece8"
  film-doux: "#262624"
  bord-orange: "#e8902f"
  etoile: "#e0a526"
typography:
  display:
    fontFamily: "Archivo, Arial Narrow, sans-serif"
    fontSize: "52px"
    fontWeight: 800
    lineHeight: 0.98
    letterSpacing: "-0.01em"
    fontVariation: "'wdth' 76"
  headline:
    fontFamily: "Archivo, Arial Narrow, sans-serif"
    fontSize: "44px"
    fontWeight: 800
    lineHeight: 1.05
    letterSpacing: "-0.01em"
    fontVariation: "'wdth' 78"
  title:
    fontFamily: "Archivo, Arial Narrow, sans-serif"
    fontSize: "30px"
    fontWeight: 800
    lineHeight: 1.05
    letterSpacing: "-0.01em"
    fontVariation: "'wdth' 78"
  title-carte:
    fontFamily: "Archivo, Arial Narrow, sans-serif"
    fontSize: "18px"
    fontWeight: 720
    lineHeight: 1.14
    fontVariation: "'wdth' 84"
  body:
    fontFamily: "-apple-system, BlinkMacSystemFont, Helvetica Neue, sans-serif"
    fontSize: "16px"
    fontWeight: 400
    lineHeight: 1.5
  body-sm:
    fontFamily: "-apple-system, BlinkMacSystemFont, Helvetica Neue, sans-serif"
    fontSize: "14px"
    fontWeight: 400
    lineHeight: 1.45
  label-bord:
    fontFamily: "Archivo, Arial Narrow, sans-serif"
    fontSize: "12px"
    fontWeight: 600
    lineHeight: 1
    letterSpacing: "0.08em"
    fontFeature: "'tnum'"
    fontVariation: "'wdth' 80"
rounded:
  tirage: "1px"
  carre: "2px"
  sm: "3px"
spacing:
  gouttiere-mobile: "16px"
  carte-gap: "18px"
  gouttiere: "24px"
  rubrique: "30px"
  groupe: "64px"
  colonne: "1100px"
components:
  bouton:
    backgroundColor: "transparent"
    textColor: "{colors.encre}"
    rounded: "{rounded.sm}"
    padding: "6px 12px"
    typography: "{typography.body-sm}"
  bouton-hover:
    backgroundColor: "{colors.encre}"
    textColor: "{colors.papier}"
  pas-pour-moi:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.encre}"
    rounded: "{rounded.carre}"
    size: "28px"
  pas-pour-moi-hover:
    backgroundColor: "{colors.crayon-rouge}"
    textColor: "#ffffff"
  pas-pour-moi-film:
    backgroundColor: "{colors.film}"
    textColor: "{colors.sur-film}"
    rounded: "{rounded.carre}"
    size: "28px"
  onglet-sommaire:
    backgroundColor: "transparent"
    textColor: "{colors.encre}"
    rounded: "{rounded.sm}"
    padding: "5px 10px 4px"
  onglet-sommaire-hover:
    backgroundColor: "{colors.encre}"
    textColor: "{colors.papier}"
  recherche:
    backgroundColor: "{colors.film-doux}"
    textColor: "{colors.sur-film}"
    rounded: "{rounded.sm}"
    padding: "7px 12px"
  en-tete:
    backgroundColor: "{colors.film}"
    textColor: "{colors.sur-film}"
    padding: "10px 24px"
  vue-tiree:
    backgroundColor: "{colors.film}"
    rounded: "{rounded.tirage}"
    padding: "5px 5px 17px"
    width: "190px"
---

# Design System: Kino

## Overview

**Creative North Star: « La planche contact »**

Kino se lit comme une planche contact posée sur la table : un papier photo blanc neutre, des bandes de film noires tirées en contact, des numéros de vue et des durées imprimés en orange de bord de pellicule, et le crayon gras rouge de celui qui choisit. Chaque rubrique est une rangée de vues numérotées qu'on fait défiler du doigt ; le choix, l'état « vu » et les signalements s'écrivent à la main, au crayon, par-dessus les tirages. Le monde refuse les rangées d'affiches sur fond sombre des services de vidéo : le fond est le papier, le noir n'appartient qu'au film.

La densité est celle d'une table de travail : beaucoup d'affiches, du texte courant serré, des titres en Archivo très étroit et très gras qui tiennent sur une colonne de vue. Le texte courant reste en police système, pour que le générique court (« Réalisé par…, Photographie par… ») se lise comme une légende et non comme un titre. La rubrique « Ce soir » est la seule bande de film pleine largeur, avec perforations ; partout ailleurs, chaque affiche est un tirage isolé dans son cadre noir avec son numéro de vue.

Le mouvement est rare : la boucle de crayon se trace une fois au chargement, une carte écartée s'efface, une affiche pâlit au survol. Rien ne flotte, rien ne brille.

**Key Characteristics:**
- Papier photo neutre comme fond, noir de film comme seul aplat sombre.
- Numéros de vue (1A, 2A…) et durées en orange de bord, Archivo étroit à chiffres tabulaires.
- Crayon gras rouge pour tout ce qui est marqué à la main : boucle (choisi), trait (vu), ondulé (Pépite), croix (écarter).
- Titres en Archivo condensé 720–800, texte courant en police système.
- Contrôles carrés à bord noir, qui s'encrent au survol.

## Colors

Une palette de chambre noire : papier, encre, film, et deux couleurs seulement qui ne sont pas des gris, l'orange du bord de pellicule et le rouge du crayon.

### Primary
- **Rouge crayon gras** (crayon-rouge) : la main de l'utilisateur. Boucle autour de la vue choisie, trait qui barre un film vu, soulignement ondulé « Pépite » / « Hors de tes habitudes », survol du bouton « Pas pour moi », anneau de focus, sélection de texte, scores et compteurs, nœud central et personnes dans le graphe. En mode sombre il s'éclaircit (#ff5a4a).

### Secondary
- **Orange bord de pellicule** (bord-orange) : uniquement ce qui serait imprimé sur la pellicule. Numéros de vue, durées, barre de durée proportionnelle sous le titre dans « Ce soir », survol du logo. Jamais sur le papier hors d'un cadre de film.

### Tertiary
- **Or étoile** (etoile) : remplissage des étoiles de note, et rien d'autre.

### Neutral
- **Papier photo** (papier) : fond de page ; aussi la couleur des perforations de la bande en mode clair. Sombre : #1f1f1d.
- **Blanc de tirage** (surface) : fonds des panneaux (résultats de recherche, graphe, carte, formules). Sombre : #272725.
- **Encre** (encre) : texte, bords des contrôles, filet au-dessus des groupes. Sombre : #ececea.
- **Gris légende** (discret) : années, métiers, sous-titres, fil d'Ariane, nombres. Sombre : #a8a8a2.
- **Filet** (trait) : séparateurs, soulignés de liens au repos, liens du graphe, place d'une image manquante. Sombre : #3a3a36.
- **Gris vu** (vu) : nœuds des films vus dans le graphe, teinte de fond des encadrés « en clair ». Sombre : #cfcfca.
- **Noir film** (film) : en-tête, bande « Ce soir », cadres des tirages. Sombre : #050505.
- **Blanc sur film** (sur-film) : texte posé sur le noir de film.
- **Film doux** (film-doux) : champ de recherche dans l'en-tête. Sombre : #222220.

### Named Rules
**La règle du crayon.** Le rouge ne sert qu'à ce qu'une main aurait marqué sur la planche (choisi, vu, signalé, écarté, focus). Il n'est jamais une couleur de fond de section ni de bouton au repos.

**La règle du bord.** L'orange n'existe qu'imprimé dans la marge d'un film : sur un cadre noir, en petites capitales étroites. Un orange posé sur le papier est une faute.

## Typography

**Display Font:** Archivo variable (wght 100–900, wdth 62–125, auto-hébergée, OFL) avec Arial Narrow en secours
**Body Font:** police système (-apple-system, BlinkMacSystemFont, Helvetica Neue)

**Character:** Un grotesque de presse condensé, très gras, pour tout ce qui nomme (marque, titres de page, rubriques, titres de film, numéros de vue) ; la police système, discrète, pour tout ce qui raconte. L'axe de largeur porte la hiérarchie autant que la taille.

### Hierarchy
- **Display** (800, 52px, largeur 76 %, interlignage 0,98) : titre de fiche film ou personne. 40px sous 700px.
- **Headline** (800, 44px, largeur 78 %) : grands groupes de l'accueil (« Pour flâner »), précédés d'un filet d'encre.
- **Title** (800, 30px, largeur 78 %) : titres de rubrique. « Ce soir » monte à 40px, les rubriques d'appoint descendent à 24px, les sections de fiche à 26px.
- **Titre de carte** (720, 18px, largeur 84 %, interlignage 1,14) : titre du film sous l'affiche, l'année en police système 13px à chiffres tabulaires. 15px dans les rubriques compactes.
- **Body** (400, 16px, interlignage 1,5) : synopsis à 65ch, biographies à 70ch.
- **Body-sm** (14px, 1,45) : générique court sous chaque carte (13px en compact), boutons, états, sous-titres.
- **Label bord** (600, 10–12px, largeur 80 %, +0,08em, chiffres tabulaires) : numéros de vue et durées, en orange bord.

### Named Rules
**La règle de l'étroit.** Tout titre est en Archivo condensé (largeur 76–85 %) et gras (650–800) avec `text-wrap: balance` ; jamais d'Archivo pour du texte courant, jamais de police système en titre de rubrique.

**La règle des chiffres.** Années, durées, numéros de vue, nombres et scores sont en chiffres tabulaires.

## Layout

Une colonne centrée de 1100px avec 24px de gouttière (16px sous 700px). Les rubriques sont des rangées horizontales en grille à colonnes automatiques, qu'on fait défiler avec un aimantage au début de chaque carte : 190px par vue (150px sur téléphone, 140px / 120px en compact), 18px d'écart. Les personnes ont des rangées plus serrées (124px, portraits ovales).

La bande « Ce soir » sort de la colonne au-dessus de 700px et occupe toute la largeur de l'écran, vues de 170 à 210px alignées sur le bord gauche de la colonne ; sur téléphone elle va d'un bord à l'autre. Un sommaire de rubriques collant (sous l'en-tête collant) permet de sauter entre elles ; il redevient statique sur téléphone.

Rythme vertical : 30px entre rubriques, 64px avant un groupe. Fiche : affiche de 240px (160px sur téléphone) à gauche du texte, empilée sous 700px. Les mosaïques (Compléter, films proches) sont des grilles auto-remplies de 118px minimum.

## Elevation & Depth

Le monde est plat : la profondeur vient du contraste papier / noir de film, pas des ombres. Les tirages ne flottent pas ; ils sont encadrés. Une seule ombre structurelle existe, sous la liste flottante des résultats de recherche, plus une ombre douce sous les portraits ovales.

### Shadow Vocabulary
- **Liste flottante** (`box-shadow: 0 8px 24px var(--ombre)`, ombre à 12 % en clair, 40 % en sombre) : résultats de recherche, seul élément qui recouvre la page.
- **Portrait** (`box-shadow: 0 4px 14px var(--ombre)`) : sous les portraits ovales des personnes.

### Named Rules
**La règle de la table.** Rien ne s'élève au survol sauf un portrait (3px). Une affiche réagit en pâlissant (opacité 0,88), pas en se soulevant.

## Shapes

Le monde est à angles vifs. Les tirages ont 1px de rayon, les contrôles 2 à 3px, rien n'est arrondi au-delà. Les affiches de film sont toujours en 2:3, encadrées de noir : 5px sur trois côtés et 17px en bas pour le numéro dans les rangées, 7px et 22px sur la fiche. Seul cercle légitime : le portrait ovale (4:5) des personnes, et les nœuds du graphe.

La bande « Ce soir » porte des perforations : deux rangées de rectangles couleur papier, à 7px du haut et du bas. Ce motif répété appartient au matériau du film et à cette bande seule.

Les marques au crayon sont des tracés SVG à bouts arrondis, en `currentColor` : boucle (épaisseur 2, tracée en 1,1s au chargement, désactivée si mouvement réduit), barre diagonale de bas à gauche vers haut à droite (épaisseur 3), croix (2,2).

## Components

### Boutons
Carrés, à bord d'encre, sans remplissage ; ils s'encrent au survol.
- **Shape :** coins presque vifs (3px), bord 1px encre.
- **Repos :** fond transparent, texte encre, 14px, 6px 12px.
- **Hover :** fond encre, texte papier. Désactivé : opacité 0,5.
- **Focus :** anneau 2px rouge crayon, décalé de 2px.

### « Pas pour moi » (écarter)
- Bouton carré 28px, rayon 2px, bord encre, fond blanc, croix SVG 14px au crayon. En haut à droite de l'affiche, visible au survol (toujours à 0,8 sur écran tactile).
- **Hover :** fond et bord rouge crayon, croix blanche.
- **Sur film :** toujours visible, fond noir film, bord #8d8d87, croix blanc sur film.
- La carte écartée s'efface en 0,3s (opacité 0, échelle 0,95).

### Onglets du sommaire
- Archivo 650, largeur 85 %, 14px ; bord encre 1px, rayon 3px ; s'encrent au survol. La rangée se fond à droite par un masque de 40px.

### Recherche
- Dans l'en-tête noir : champ film doux, bord #3a3a37, rayon 3px. Sous 700px, réduit à une loupe de 38px qui prend toute la ligne au focus. Résultats : panneau blanc de tirage, filet, liste flottante ; ligne active sur fond papier.

### Navigation
- En-tête collant noir film : marque « Kino » en Archivo 800 à 80 %, 26px, blanc, orange au survol ; liens gris clair (#bdbdb6), blancs au survol, qui défilent horizontalement sur téléphone avec un fondu au bord.

### Vue tirée (carte de film)
La pièce de base : l'affiche tirée comme une vue de la planche.
- Cadre noir film autour de l'affiche 2:3, numéro de vue « nA » en orange bord dans la marge du bas, compté automatiquement dans la rangée.
- Dessous : titre de carte, année, ligne d'infos (date, note, « dans Plex » en gras), puis le générique court en 14px avec les personnes qui relient en gras et leur nombre de films en petit.
- Signalement « Pépite » / « Hors de tes habitudes » : mot en gras 600 souligné d'un trait ondulé rouge crayon de 2px.

### Bande « Ce soir » (signature)
- Rangée sur noir film pleine largeur, perforations en haut et en bas, texte blanc sur film.
- Chaque vue : « nA · 1 h 43 » en orange bord au-dessus de l'affiche, titre blanc, barre orange de 3px dont la longueur suit la durée (110 min = pleine largeur), générique en #cfcfca, personnes en blanc.
- La première vue est entourée de la boucle au crayon rouge. Pas d'action de lecture ni de note dans la bande : on y écarte seulement.

### Tirage vu (fiche, Compléter)
- Un film vu est barré d'un trait diagonal rouge crayon sur l'affiche. Dans Compléter, la tuile cochée est voilée de papier à 35 % sous le même trait.

### Note
- Cinq étoiles en masque SVG, filet en fond et or étoile en remplissage proportionnel ; état en gris légende à côté.

## Do's and Don'ts

### Do:
- **Do** poser chaque affiche dans un cadre noir film avec son numéro de vue en orange bord (Archivo 600, largeur 80 %, +0,08em, chiffres tabulaires).
- **Do** marquer au crayon rouge (#e3312d) et en SVG tout état posé par l'utilisateur : boucle pour choisi, trait pour vu, ondulé pour Pépite, croix pour écarter.
- **Do** garder les titres en Archivo condensé gras et le texte courant en police système.
- **Do** dessiner les contrôles carrés (2–3px) à bord d'encre qui s'encrent au survol.
- **Do** laisser le papier (#f4f4f1) comme fond ; le noir n'apparaît que comme film (en-tête, bande, cadres).

### Don't:
- **Don't** mettre des rangées d'affiches sur fond sombre façon service de vidéo : seule « Ce soir » est une bande de film.
- **Don't** utiliser l'orange bord ailleurs que dans la marge d'un film.
- **Don't** étendre les rayures répétées des perforations à d'autres surfaces : elles appartiennent à la bande « Ce soir ».
- **Don't** utiliser de glyphes ou d'icônes de police pour les marques : la croix, le trait et la boucle sont des tracés SVG.
- **Don't** arrondir au-delà de 3px, ni utiliser de pilule, sauf le portrait ovale.
- **Don't** ajouter d'ombre portée aux cartes ni de soulèvement au survol des affiches.
