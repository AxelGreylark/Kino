// Fil d'Ariane du parcours et recherche dans le catalogue.

(function ariane() {
  const nav = document.querySelector(".ariane");
  let chemin = [];
  try { chemin = JSON.parse(sessionStorage.getItem("ariane") || "[]"); } catch (e) {}
  if (document.body.hasAttribute("data-accueil")) chemin = [];
  else {
    const ici = location.pathname;
    const deja = chemin.findIndex((e) => e.u === ici);
    if (deja >= 0) chemin = chemin.slice(0, deja + 1);
    else chemin.push({ t: document.body.dataset.titre, u: ici });
  }
  try { sessionStorage.setItem("ariane", JSON.stringify(chemin)); } catch (e) {}
  if (chemin.length < 2) return;
  nav.innerHTML = chemin.map((e, i) => {
    const t = e.t.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
    return i === chemin.length - 1 ? `<b>${t}</b>` : `<a href="${e.u}">${t}</a>`;
  }).join('<span class="sep">→</span>');
})();

(function recherche() {
  const champ = document.querySelector(".recherche input");
  const liste = document.querySelector(".resultats");
  let index = null, actif = -1;
  const sansAccents = (s) => s.normalize("NFD").replace(/\p{Mn}/gu, "").toLowerCase();
  const charger = () => index || (index = fetch("/recherche.json").then((r) => r.json()));
  const echapper = (s) => s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

  champ.addEventListener("focus", charger);
  champ.addEventListener("input", async () => {
    const q = sansAccents(champ.value.trim());
    if (q.length < 2) { liste.innerHTML = ""; return; }
    const mots = q.split(/\s+/);
    const trouves = [];
    for (const e of await charger()) {
      if (mots.every((m) => e[3].includes(m))) trouves.push(e);
      if (trouves.length === 15) break;
    }
    actif = -1;
    liste.innerHTML = trouves.map((e) =>
      `<li><a href="${e[1]}">${echapper(e[0])}<small>${echapper(e[2])}</small></a></li>`).join("");
  });
  champ.addEventListener("keydown", (ev) => {
    const liens = [...liste.querySelectorAll("a")];
    if (!liens.length) return;
    if (ev.key === "ArrowDown" || ev.key === "ArrowUp") {
      ev.preventDefault();
      actif = (actif + (ev.key === "ArrowDown" ? 1 : -1) + liens.length) % liens.length;
      liens.forEach((a, i) => a.classList.toggle("actif", i === actif));
    } else if (ev.key === "Enter") {
      location.href = liens[Math.max(actif, 0)].href;
    } else if (ev.key === "Escape") {
      liste.innerHTML = "";
    }
  });
  document.addEventListener("click", (ev) => {
    if (!ev.target.closest(".recherche")) liste.innerHTML = "";
  });
})();

// Marquer un film vu depuis sa fiche : la mediabox l'ajoute à vus.tsv, le site suit au prochain sync.
document.querySelectorAll(".marquer button").forEach((bouton) => bouton.addEventListener("click", async () => {
  const bloc = bouton.closest(".marquer");
  const boutons = bloc.querySelectorAll("button");
  boutons.forEach((b) => (b.disabled = true));
  try {
    const reponse = await fetch("/vu", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        film: Number(bloc.dataset.film), titre: bloc.dataset.titre,
        date: bouton.dataset.date === "aujourdhui" ? new Date().toLocaleDateString("sv") : "",
      }),
    });
    if (!reponse.ok) throw new Error(reponse.status);
    const plex = (await reponse.json()).plex ? " Marqué vu dans Plex aussi." : " (Plex n'a pas suivi.)";
    bloc.innerHTML = `<p class="vu-le">Noté.${plex} Ma note ?</p>`;
    bloc.append(blocEtoiles(bloc.dataset.film, bloc.dataset.titre));  // la note part aussi dans Plex
  } catch (e) {
    boutons.forEach((b) => (b.disabled = false));
    bloc.querySelector(".erreur").hidden = false;
  }
}));

// Bande-annonce : un bouton sous l'affiche ; le lecteur YouTube ne se charge qu'au clic, dans
// une fenêtre qu'on ferme par la croix, Échap ou un clic à côté (la vidéo s'arrête alors).
document.querySelectorAll(".bouton-bande").forEach((bouton) => {
  bouton.addEventListener("click", () => {
    const fenetre = document.createElement("dialog");
    fenetre.className = "popin-bande";
    fenetre.setAttribute("aria-label", `Bande-annonce : ${bouton.dataset.titre}`);
    const fermer = document.createElement("button");
    fermer.className = "fermer";
    fermer.setAttribute("aria-label", "Fermer");
    fermer.textContent = "×";
    const cadre = document.createElement("iframe");
    cadre.src = `https://www.youtube-nocookie.com/embed/${encodeURIComponent(bouton.dataset.video)}?autoplay=1&rel=0`;
    cadre.allow = "autoplay; encrypted-media; picture-in-picture; fullscreen";
    cadre.allowFullscreen = true;
    fenetre.append(fermer, cadre);
    fermer.addEventListener("click", () => fenetre.close());
    fenetre.addEventListener("click", (ev) => { if (ev.target === fenetre) fenetre.close(); });
    fenetre.addEventListener("close", () => { fenetre.remove(); bouton.focus(); });
    document.body.append(fenetre);
    fenetre.showModal();
  });
});

// Seerr : le bouton pour demander le film, puis où il en est, de la demande à Plex ; l'état se
// rafraîchit tout seul tant que le film avance (voir serveur.suivi).
const ETAPES = ["demandé", "trouvé", "téléchargement", "transfert", "disponible"];
const LIBELLES_SUIVI = { "demandé": "Demandé", "trouvé": "Trouvé", "téléchargement": "En cours de téléchargement",
                         "transfert": "En cours de transfert vers le NAS", "disponible": "Disponible sur Plex" };
document.querySelectorAll(".seerr").forEach(async (bloc) => {
  const bouton = bloc.querySelector("button"), etat = bloc.querySelector(".etat");
  let minuterie = null;
  const afficher = ({ statut, progression, sous_titres }) => {
    bouton.hidden = statut !== "absent";
    const rang = ETAPES.indexOf(statut);
    etat.innerHTML = rang < 0 ? "" :
      `<span class="suivi etape-${rang + 1}"><span class=libelle>${LIBELLES_SUIVI[statut]}`
      + (progression != null && statut !== "disponible" ? ` · ${progression} %` : "") + "</span>"
      + `<span class=jauge style="--avance:${progression != null && statut !== "disponible" ? progression : 100}%"></span>`
      + `<span class=etapes>${ETAPES.map((e, i) => `<span class="${i <= rang ? "faite" : ""}" title="${LIBELLES_SUIVI[e]}"></span>`).join("")}</span>`
      + (sous_titres ? `<span class=sous-titres>${sous_titres}</span>` : "") + "</span>";
    bloc.hidden = false;
    clearTimeout(minuterie);
    if (rang >= 0 && statut !== "disponible") minuterie = setTimeout(rafraichir, statut === "demandé" ? 60000 : 15000);
  };
  const rafraichir = async () => {
    try {
      const r = await fetch(`/seerr?film=${bloc.dataset.film}`);
      if (r.ok) afficher(await r.json());
      return r.ok;
    } catch (e) { return false; }
  };
  if (!(await rafraichir())) return;  // serveur sans clé Seerr, ou site ouvert sans le serveur
  bouton.addEventListener("click", async () => {
    bouton.disabled = true;
    try {
      const r = await fetch("/seerr", { method: "POST", headers: { "Content-Type": "application/json" },
                                        body: JSON.stringify({ film: Number(bloc.dataset.film) }) });
      if (!r.ok) throw new Error(r.status);
      afficher(await r.json());
    } catch (e) {
      bouton.disabled = false;
      etat.textContent = "Pas demandé : Seerr ne répond pas.";
    }
  });
});

// Une rangée d'étoiles à noter, créée à la volée (fiche juste marquée vue, page Compléter).
function blocEtoiles(film, titre, note = "") {
  const zones = Array.from({ length: 10 }, (_, n) =>
    `<button data-note="${(n + 1) / 2}" aria-label="${(n + 1) / 2} sur 5"></button>`).join("");
  const bloc = document.createElement("div");
  bloc.className = "noter";
  Object.assign(bloc.dataset, { film, titre, note });
  bloc.innerHTML = `<span class=etoiles><span class=zones>${zones}</span></span> <span class=etat></span>`;
  initNoter(bloc, false);
  return bloc;
}

// Note sur 5 : survol pour prévisualiser, clic pour enregistrer (notes.tsv, puis Plex).
function initNoter(bloc, relire = true) {
  const etoiles = bloc.querySelector(".etoiles"), etat = bloc.querySelector(".etat");
  let note = Number(bloc.dataset.note) || 0;
  const montrer = (n) => etoiles.style.setProperty("--note", n);
  const dire = () => { etat.textContent = note ? `${String(note).replace(".", ",")}/5` : "Pas encore noté"; };
  montrer(note); dire();
  if (relire) {  // la note a pu changer depuis la génération du site
    fetch(`/note?film=${bloc.dataset.film}`).then((r) => r.ok ? r.json() : null)
      .then((j) => { if (j) { note = j.note || 0; montrer(note); dire(); } }).catch(() => {});
  }
  bloc.querySelectorAll("button").forEach((zone) => {
    zone.addEventListener("mouseenter", () => montrer(zone.dataset.note));
    zone.addEventListener("click", async () => {
      const voulue = Number(zone.dataset.note);
      try {
        const r = await fetch("/note", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ film: Number(bloc.dataset.film), note: voulue, titre: bloc.dataset.titre }) });
        if (!r.ok) throw new Error(r.status);
        note = voulue; dire();
        if (!(await r.json()).plex) etat.textContent += " · Plex n'a pas suivi";
      } catch (e) {
        etat.textContent = "Pas enregistrée : le serveur ne répond pas.";
      }
      montrer(note);
    });
  });
  etoiles.addEventListener("mouseleave", () => montrer(note));
}
// Fiches : une note relue par film. Page À noter : toutes d'un coup, par /vus.
document.querySelectorAll(".noter:not(.mosaique-note)").forEach((bloc) => initNoter(bloc));
(async function aNoter() {
  const blocs = document.querySelectorAll(".mosaique-note");
  if (!blocs.length) return;
  let notes = {};
  try { const r = await fetch("/vus"); if (r.ok) notes = (await r.json()).notes || {}; } catch (e) {}
  blocs.forEach((bloc) => { bloc.dataset.note = notes[bloc.dataset.film] || ""; initNoter(bloc, false); });
})();

// Compléter : cocher une affiche = vu, date inconnue ; puis les étoiles apparaissent dessous.
(async function completer() {
  const tuiles = [...document.querySelectorAll(".mosaique .tuile")].filter((t) => t.querySelector(".cocher"));
  if (!tuiles.length) return;
  let deja = { vus: [], notes: {} };
  try { const r = await fetch("/vus"); if (r.ok) deja = await r.json(); } catch (e) {}
  const etoiles = (tuile, note) => tuile.append(blocEtoiles(tuile.dataset.film, tuile.dataset.titre, note || ""));
  const cocher = (tuile, oui, note) => {
    tuile.classList.toggle("vue", oui);
    tuile.querySelector(".cocher").setAttribute("aria-pressed", oui);
    tuile.querySelector(".noter")?.remove();
    if (oui) etoiles(tuile, note);
  };
  tuiles.forEach((tuile) => {
    const film = Number(tuile.dataset.film);
    if (deja.vus.includes(film)) cocher(tuile, true, deja.notes[film]);
    tuile.querySelector(".cocher").addEventListener("click", async (ev) => {
      const bouton = ev.currentTarget, oui = !tuile.classList.contains("vue");
      bouton.disabled = true;
      try {
        const r = await fetch(oui ? "/vu" : "/pas-vu", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ film, titre: tuile.dataset.titre, date: "" }) });
        if (!r.ok) throw new Error(r.status);
        cocher(tuile, oui);
      } catch (e) {
        tuile.classList.add("erreur");
        setTimeout(() => tuile.classList.remove("erreur"), 1500);
      }
      bouton.disabled = false;
    });
  });
})();

// Compléter : « aucun des autres » écarte pour de bon les affiches non cochées.
document.querySelector(".renouveler button")?.addEventListener("click", async (ev) => {
  const bouton = ev.currentTarget, etat = document.querySelector(".renouveler .etat");
  const films = [...document.querySelectorAll(".mosaique .tuile:not(.vue)")].map((t) => Number(t.dataset.film));
  bouton.disabled = true;
  try {
    const r = await fetch("/pas-vus", { method: "POST", headers: { "Content-Type": "application/json" },
                                        body: JSON.stringify({ films }) });
    if (!r.ok) throw new Error(r.status);
    etat.textContent = `${films.length} films écartés. D'autres seront proposés au prochain sync.`;
  } catch (e) {
    bouton.disabled = false;
    etat.textContent = "Pas enregistré : le serveur ne répond pas.";
  }
});

// Schéma « Liens avec mes films », façon graphe local d'Obsidian : simulation de forces
// (répulsion entre nœuds, ressorts sur les liens, gravité vers le centre), nœuds déplaçables,
// voisins mis en avant au survol, clic pour ouvrir la fiche.
(function grapheLocal() {
  const bloc = document.querySelector(".graphe");
  const source = document.querySelector(".graphe-donnees");
  if (!bloc || !source) return;
  const { noeuds, liens } = JSON.parse(source.textContent);
  const svg = bloc.querySelector("svg"), ns = "http://www.w3.org/2000/svg";
  const L = bloc.clientWidth || 700, H = Math.max(360, Math.min(560, 160 + noeuds.length * 9));
  svg.setAttribute("viewBox", `0 0 ${L} ${H}`);
  svg.style.height = `${H}px`;
  const parId = Object.fromEntries(noeuds.map((n, k) => {
    const angle = (k / noeuds.length) * 2 * Math.PI, r = n.type === "centre" ? 0 : n.type === "personne" ? 90 : 180;
    Object.assign(n, { x: L / 2 + r * Math.cos(angle), y: H / 2 + r * Math.sin(angle), vx: 0, vy: 0 });
    return [n.id, n];
  }));
  const voisins = Object.fromEntries(noeuds.map((n) => [n.id, new Set([n.id])]));
  liens.forEach((l) => { voisins[l.de].add(l.a); voisins[l.a].add(l.de); });
  const el = (nom, attrs, parent) => {
    const e = document.createElementNS(ns, nom);
    Object.entries(attrs).forEach(([k, v]) => e.setAttribute(k, v));
    parent.append(e);
    return e;
  };
  const traits = liens.map((l) => el("line", { class: "g-lien" }, svg));
  const groupes = noeuds.map((n) => {
    const g = el("g", { class: `g-noeud g-${n.type}` }, svg);
    const rayon = n.type === "centre" ? 11 : n.type === "personne" ? 7 : 5 + (n.note || 0);
    el("circle", { r: rayon }, g);
    const t = el("text", { y: rayon + 13 }, g);
    t.textContent = n.nom + (n.note ? ` · ${String(n.note).replace(".", ",")}/5` : "");
    n.largeur = t.getComputedTextLength() || n.nom.length * 6;
    const titre = el("title", {}, g);
    const poste = liens.find((l) => l.de === n.id && l.poste)?.poste;
    titre.textContent = poste ? `${n.nom} — ${poste} sur ce film` : n.nom;
    return g;
  });
  let chaleur = 1, saisi = null;
  function pas() {
    for (const a of noeuds) {
      for (const b of noeuds) {
        if (a === b) continue;
        const dx = a.x - b.x, dy = a.y - b.y, d2 = dx * dx + dy * dy + 0.01;
        const f = 9000 / d2;
        a.vx += dx * f / Math.sqrt(d2); a.vy += dy * f / Math.sqrt(d2);
      }
      a.vx += (L / 2 - a.x) * 0.002; a.vy += (H / 2 - a.y) * 0.005;
    }
    // Les noms : deux étiquettes qui se chevauchent s'écartent, sur l'axe où elles se recouvrent le moins.
    for (let i = 0; i < noeuds.length; i++) {
      for (let j = i + 1; j < noeuds.length; j++) {
        const a = noeuds[i], b = noeuds[j];
        const ox = (a.largeur + b.largeur) / 2 + 8 - Math.abs(a.x - b.x), oy = 30 - Math.abs(a.y - b.y);
        if (ox <= 0 || oy <= 0) continue;
        if (oy < ox) { const s = Math.sign(a.y - b.y) || 1; a.vy += s * oy * 0.2; b.vy -= s * oy * 0.2; }
        else { const s = Math.sign(a.x - b.x) || 1; a.vx += s * ox * 0.2; b.vx -= s * ox * 0.2; }
      }
    }
    for (const l of liens) {
      const a = parId[l.de], b = parId[l.a];
      const dx = b.x - a.x, dy = b.y - a.y, d = Math.sqrt(dx * dx + dy * dy) || 1;
      const voulu = b.type === "centre" ? 150 : 95, f = (d - voulu) * 0.03;
      a.vx += dx / d * f; a.vy += dy / d * f; b.vx -= dx / d * f; b.vy -= dy / d * f;
    }
    for (const n of noeuds) {
      if (n === saisi) { n.vx = n.vy = 0; continue; }
      if (n.type === "centre" && !saisi) { n.x += (L / 2 - n.x) * 0.1; n.y += (H / 2 - n.y) * 0.1; }
      n.x = Math.max(20, Math.min(L - 20, n.x + n.vx * chaleur));
      n.y = Math.max(20, Math.min(H - 28, n.y + n.vy * chaleur));
      n.vx *= 0.55; n.vy *= 0.55;
    }
  }
  function dessiner() {
    liens.forEach((l, k) => {
      const a = parId[l.de], b = parId[l.a];
      traits[k].setAttribute("x1", a.x); traits[k].setAttribute("y1", a.y);
      traits[k].setAttribute("x2", b.x); traits[k].setAttribute("y2", b.y);
    });
    noeuds.forEach((n, k) => groupes[k].setAttribute("transform", `translate(${n.x},${n.y})`));
  }
  function animer() {
    pas(); dessiner();
    chaleur *= 0.985;
    if (chaleur > 0.02 || saisi) requestAnimationFrame(animer);
  }
  for (let k = 0; k < 250; k++) pas();  // placement de départ sans clignotement
  dessiner();
  requestAnimationFrame(animer);
  const point = (ev) => {
    const r = svg.getBoundingClientRect();
    return { x: (ev.clientX - r.left) * L / r.width, y: (ev.clientY - r.top) * H / r.height };
  };
  noeuds.forEach((n, k) => {
    const g = groupes[k];
    let bouge = false;
    g.addEventListener("pointerenter", () => {
      svg.classList.add("survol");
      groupes.forEach((h, j) => h.classList.toggle("proche", voisins[n.id].has(noeuds[j].id)));
      traits.forEach((t, j) => t.classList.toggle("proche", liens[j].de === n.id || liens[j].a === n.id));
    });
    g.addEventListener("pointerleave", () => svg.classList.remove("survol"));
    g.addEventListener("pointerdown", (ev) => {
      saisi = n; bouge = false; g.setPointerCapture(ev.pointerId);
      chaleur = Math.max(chaleur, 0.5); requestAnimationFrame(animer);
    });
    g.addEventListener("pointermove", (ev) => {
      if (saisi !== n) return;
      const p = point(ev); n.x = p.x; n.y = p.y; bouge = true;
    });
    g.addEventListener("pointerup", () => {
      saisi = null;
      if (!bouge && n.url && n.type !== "centre") location.href = n.url;
    });
  });
})();

// « Pas pour moi » : sur une carte, le film disparaît ; sur la fiche, le bouton bascule.
async function ecarter(film, annuler = false) {
  const r = await fetch("/pas-pour-moi", { method: "POST", headers: { "Content-Type": "application/json" },
                                           body: JSON.stringify({ film, annuler }) });
  if (!r.ok) throw new Error(r.status);
}
document.querySelectorAll(".carte .pas-pour-moi").forEach((bouton) => bouton.addEventListener("click", async () => {
  const carte = bouton.closest(".carte");
  try {
    await ecarter(Number(bouton.dataset.film)); carte.classList.add("ecartee");
    // Dans « Ce soir », la vue suivante qui passe les filtres prend la place.
    setTimeout(() => { carte.remove(); document.querySelector(".filtres-ce-soir")?.dispatchEvent(new Event("change")); }, 300);
  }
  catch (e) { bouton.textContent = "!"; }
}));
// Fiche : « M'intéresse » et « Pas pour moi » s'excluent (le serveur retire le film de l'autre liste).
const LIBELLES = { "pas-pour-moi-fiche": ["Pas pour moi", "Écarté de mes recommandations · annuler"],
                   "interesse-fiche": ["M’intéresse", "Dans mes envies · retirer"] };
function etatFiche(bouton, oui) {
  bouton.dataset.marque = oui ? "oui" : "";
  bouton.textContent = LIBELLES[bouton.className][oui ? 1 : 0];
}
document.querySelectorAll(".pas-pour-moi-fiche, .interesse-fiche").forEach((bouton) => {
  bouton.dataset.marque = bouton.dataset.marque || bouton.dataset.ecarte || "";
  bouton.addEventListener("click", async () => {
    const annuler = bouton.dataset.marque === "oui";
    try {
      const r = await fetch(bouton.className === "interesse-fiche" ? "/interesse" : "/pas-pour-moi", { method: "POST",
        headers: { "Content-Type": "application/json" }, body: JSON.stringify({ film: Number(bouton.dataset.film), annuler }) });
      if (!r.ok) throw new Error(r.status);
      etatFiche(bouton, !annuler);
      bouton.parentElement.querySelectorAll("button").forEach((b) => { if (b !== bouton && !annuler) etatFiche(b, false); });
    } catch (e) { bouton.textContent = "Pas enregistré : le serveur ne répond pas."; }
  });
});

// Envies : toucher une affiche l'entoure au crayon (m'intéresse), la toucher encore la retire.
(async function envies() {
  const tuiles = document.querySelectorAll(".tuile.envie");
  if (!tuiles.length) return;
  let deja = [];
  try { const r = await fetch("/vus"); if (r.ok) deja = (await r.json()).interesses || []; } catch (e) {}
  const marquer = (tuile, oui) => {
    tuile.classList.toggle("interesse", oui);
    tuile.querySelector(".interesser").setAttribute("aria-pressed", oui);
  };
  tuiles.forEach((tuile) => {
    const film = Number(tuile.dataset.film);
    if (deja.includes(film)) marquer(tuile, true);
    tuile.querySelector(".interesser").addEventListener("click", async (ev) => {
      const bouton = ev.currentTarget, oui = !tuile.classList.contains("interesse");
      bouton.disabled = true;
      try {
        const r = await fetch("/interesse", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ film, annuler: !oui }) });
        if (!r.ok) throw new Error(r.status);
        marquer(tuile, oui);
      } catch (e) {
        tuile.classList.add("erreur");
        setTimeout(() => tuile.classList.remove("erreur"), 1500);
      }
      bouton.disabled = false;
    });
  });
})();
// Écartés depuis la génération du site : cachés sans attendre le sync.
fetch("/vus").then((r) => (r.ok ? r.json() : null)).then((j) => {
  const ecartes = new Set((j && j.ecartes) || []);
  document.querySelectorAll(".carte .pas-pour-moi").forEach((b) => {
    if (ecartes.has(Number(b.dataset.film))) b.closest(".carte").remove();
  });
}).catch(() => {});

// « Ce soir » : n'affiche que les RUBRIQUE premières vues (déjà classées) qui passent la durée et le
// genre et l'époque choisis ; la première est entourée au crayon. Le choix est retenu sur cet appareil.
(function ceSoir() {
  const form = document.querySelector(".filtres-ce-soir"), bande = document.querySelector(".rangee.bande");
  if (!form || !bande) return;
  const vide = document.querySelector(".ce-soir-vide"), RUBRIQUE = 5;
  try { const r = JSON.parse(localStorage.getItem("ce-soir") || "{}");
        for (const [k, v] of Object.entries(r)) if (form.elements[k] && [...form.elements[k].options].some((o) => o.value === v)) form.elements[k].value = v;
  } catch (e) {}
  function appliquer() {
    const [court, long] = form.elements.duree.value.split("-").map(Number), genre = form.elements.genre.value;
    const [de, a] = (form.elements.epoque.value || "0-9999").split("-").map(Number);
    let n = 0;
    bande.querySelectorAll(".vue-film").forEach((vue) => {
      const duree = Number(vue.dataset.duree);
      const ok = n < RUBRIQUE && duree >= court && duree <= long && (!genre || vue.dataset.genres.split(",").includes(genre))
        && Number(vue.dataset.annee) >= de && Number(vue.dataset.annee) <= a;
      vue.hidden = !ok; vue.classList.toggle("elu", ok && n === 0);
      if (ok) n++;
    });
    bande.hidden = n === 0; vide.hidden = n > 0;
    try { localStorage.setItem("ce-soir", JSON.stringify({ duree: form.elements.duree.value, genre, epoque: form.elements.epoque.value })); } catch (e) {}
  }
  form.addEventListener("change", appliquer);
  appliquer();
})();

// Historique : filtre les films vus par genre, décennie et note ; les notes données depuis la
// génération sont relues sur le serveur. Le choix est retenu sur cet appareil.
(async function historique() {
  const form = document.querySelector(".filtres-historique");
  if (!form) return;
  const tuiles = document.querySelectorAll(".vu-historique"), vide = document.querySelector(".ce-soir-vide");
  const compte = document.querySelector(".compte");
  try { const r = JSON.parse(localStorage.getItem("historique") || "{}");
        for (const [k, v] of Object.entries(r)) if (form.elements[k] && [...form.elements[k].options].some((o) => o.value === v)) form.elements[k].value = v;
  } catch (e) {}
  function appliquer() {
    const genre = form.elements.genre.value, note = form.elements.note.value, pays = form.elements.pays.value;
    const [de, a] = (form.elements.epoque.value || "0-9999").split("-").map(Number);
    const [bas, haut] = note && note !== "aucune" ? (note.includes("-") ? note.split("-") : [note, note]).map(Number) : [0, 5];
    let n = 0;
    tuiles.forEach((t) => {
      const annee = Number(t.dataset.annee), v = t.dataset.note;
      const ok = (!genre || t.dataset.genres.split(",").includes(genre)) && annee >= de && annee <= a
        && (!pays || t.dataset.pays.split(",").includes(pays))
        && (note === "aucune" ? v === "" : !note || (v !== "" && Number(v) >= bas && Number(v) <= haut));
      t.hidden = !ok;
      if (ok) n++;
    });
    compte.textContent = `${n} film${n > 1 ? "s" : ""}`;
    vide.hidden = n > 0;
    try { localStorage.setItem("historique", JSON.stringify({ genre, epoque: form.elements.epoque.value, pays, note })); } catch (e) {}
  }
  form.addEventListener("change", appliquer);
  appliquer();
  try {
    const r = await fetch("/vus");
    if (!r.ok) return;
    const notes = (await r.json()).notes || {};
    tuiles.forEach((t) => {
      const v = notes[t.dataset.film];
      if (v === undefined) return;
      t.dataset.note = v;
      t.querySelector(".note-vue").textContent = ` · ${String(v).replace(".", ",")}/5`;
    });
    appliquer();
  } catch (e) {}
})();

// Biographie : les premières phrases, puis « Lire la suite » déploie le reste.
document.querySelectorAll(".lire-suite").forEach((bouton) => {
  const suite = bouton.parentElement.querySelector(".bio-suite");
  bouton.addEventListener("click", () => {
    const ouvrir = suite.hidden;
    suite.hidden = !ouvrir;
    bouton.textContent = ouvrir ? "Réduire" : "Lire la suite";
    bouton.setAttribute("aria-expanded", String(ouvrir));
  });
});
