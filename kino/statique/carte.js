// La carte de mes films : Graphology (le graphe), ForceAtlas2 (la disposition, calculée une
// fois au chargement) et Sigma.js (le dessin en WebGL). Données : /carte.json, écrit au sync.
(async function carte() {
  const zone = document.querySelector(".carte-zone");
  const etat = zone.querySelector(".carte-etat"), info = zone.querySelector(".carte-info");
  const caseReco = document.querySelector(".carte-reco"), choixCouleur = document.querySelector(".carte-couleur");
  const cherche = document.querySelector(".carte-cherche"), legende = document.querySelector(".carte-legende");
  const SigmaClasse = Sigma.Sigma || Sigma.default || Sigma;
  const Graphe = graphology.Graph || graphology;
  const FA2 = graphologyLibrary.layoutForceAtlas2;
  const donnees = await (await fetch("/carte.json")).json();

  const LANGUES = { fr: "français", en: "anglais", ja: "japonais", ko: "coréen", it: "italien", es: "espagnol",
                    de: "allemand", zh: "chinois", cn: "cantonais", da: "danois", sv: "suédois" };
  const GENRES = { 28: "action", 12: "aventure", 16: "animation", 35: "comédie", 80: "policier", 99: "documentaire",
                   18: "drame", 10751: "famille", 14: "fantasy", 36: "histoire", 27: "horreur", 10402: "musique",
                   9648: "mystère", 10749: "romance", 878: "science-fiction", 53: "thriller", 10752: "guerre", 37: "western" };
  const PALETTE = ["#4e79a7", "#f28e2b", "#e15759", "#76b7b2", "#59a14f", "#edc948", "#b07aa1", "#ff9da7", "#9c755f", "#86bcb6", "#d37295"];
  const AUTRE = "#9a958c", RECO = "#c9c4bb";

  // Couleurs : chaque catégorie présente dans mes films reçoit une teinte, les plus fréquentes d'abord.
  const categorie = {
    decennie: (n) => (n.a ? `${Math.floor(n.a / 10) * 10}` : null),
    langue: (n) => n.l,
    genre: (n) => (n.g ? String(n.g) : null),
    famille: (n) => familles[String(n.id)] ?? null,
  };
  // Familles : communautés du graphe (Louvain), nommées par la personne qui relie le plus de
  // films en leur sein.
  let familles = {}, nomsFamilles = {};
  function calculerFamilles() {
    familles = graphologyLibrary.communitiesLouvain(graphe, { rng: () => 0.42 });
    const compte = {};
    graphe.forEachEdge((e, attrs, a, b) => {
      if (familles[a] !== familles[b]) return;
      attrs.gens.forEach((p) => { const k = `${familles[a]}|${p}`; compte[k] = (compte[k] || 0) + 1; });
    });
    nomsFamilles = {};
    Object.entries(compte).sort((x, y) => y[1] - x[1]).forEach(([k]) => {
      const [f, p] = k.split("|");
      if (!(f in nomsFamilles)) nomsFamilles[f] = donnees.personnes[p];
    });
  }
  const nomCategorie = {
    decennie: (c) => `années ${c.slice(2)}`.replace("années 00", "années 2000").replace("années 10", "années 2010").replace("années 20", "années 2020"),
    langue: (c) => LANGUES[c] || c,
    genre: (c) => GENRES[c] || c,
    famille: (c) => `famille ${nomsFamilles[c] || c}`,
  };
  function teintes(mode) {
    const compte = {};
    donnees.noeuds.filter((n) => n.v && graphe.hasNode(String(n.id))).forEach((n) => {
      const c = categorie[mode](n); if (c !== null && c !== undefined) compte[c] = (compte[c] || 0) + 1;
    });
    let ordre = Object.keys(compte).sort((a, b) => compte[b] - compte[a]).slice(0, PALETTE.length);
    if (mode === "decennie") ordre = ordre.sort();
    return Object.fromEntries(ordre.map((c, k) => [c, PALETTE[k]]));
  }

  let rendu = null, graphe = null, survol = null, trouve = null;

  function construire() {
    const avecReco = caseReco.checked;
    graphe = new Graphe();
    const hasard = (k) => { const x = Math.sin(k * 9301 + 49297) * 233280; return x - Math.floor(x); };
    donnees.noeuds.forEach((n) => {
      if (!n.v && !avecReco) return;
      graphe.addNode(String(n.id), { label: n.t, x: hasard(n.id) * 100, y: hasard(n.id + 7) * 100,
        size: n.v ? 2.5 + (n.n || 2.5) * 1.3 : 3, film: n });
    });
    donnees.liens.forEach(([a, b, w, gens]) => {
      if (graphe.hasNode(String(a)) && graphe.hasNode(String(b)))
        graphe.addEdge(String(a), String(b), { weight: w, size: Math.min(3, 0.4 + w), gens });
    });
    // Réglages retenus après mesure : liens courts par rapport à la distance moyenne
    // (les familles se resserrent), faible gravité pour qu'elles s'écartent.
    FA2.assign(graphe, { iterations: 1000, settings: { ...FA2.inferSettings(graphe), barnesHutOptimize: graphe.order > 600,
                                                       gravity: 0.05, scalingRatio: 20, edgeWeightInfluence: 1 } });
    calculerFamilles();
    colorer();
    if (rendu) rendu.kill();
    rendu = new SigmaClasse(graphe, zone, {
      labelRenderedSizeThreshold: 9, labelDensity: 0.4, labelFont: "system-ui, sans-serif",
      defaultEdgeColor: getComputedStyle(document.body).getPropertyValue("--trait").trim() || "#ddd",
      nodeReducer, edgeReducer,
    });
    rendu.on("enterNode", ({ node }) => { survol = node; montrer(node); rendu.refresh(); });
    rendu.on("leaveNode", () => { survol = null; info.hidden = true; rendu.refresh(); });
    rendu.on("clickNode", ({ node }) => { location.href = `/film/${node}.html`; });
    etat.hidden = true;
  }

  function colorer() {
    const mode = choixCouleur.value, couleurs = teintes(mode);
    graphe.forEachNode((cle, attrs) => {
      const c = categorie[mode](attrs.film);
      graphe.setNodeAttribute(cle, "color", attrs.film.v || mode === "famille" ? couleurs[c] || AUTRE : RECO);
    });
    legende.innerHTML = Object.entries(couleurs).map(([c, couleur]) =>
      `<span><i style="background:${couleur}"></i>${nomCategorie[mode](c)}</span>`).join("") +
      `<span><i style="background:${AUTRE}"></i>autres</span>` +
      (caseReco.checked ? `<span><i style="background:${RECO}"></i>recommandés</span>` : "");
  }

  function nodeReducer(cle, attrs) {
    const r = { ...attrs };
    const centre = survol || trouve;
    if (centre && cle !== centre && !graphe.areNeighbors(cle, centre)) { r.color = "#e8e4dd"; r.label = ""; }
    if (centre && (cle === centre || graphe.areNeighbors(cle, centre))) r.forceLabel = true;
    if (cle === trouve) { r.highlighted = true; r.size = attrs.size * 1.6; }
    return r;
  }
  function edgeReducer(cle, attrs) {
    const centre = survol || trouve;
    if (centre && !graphe.extremities(cle).includes(centre)) return { ...attrs, hidden: true };
    return centre ? { ...attrs, color: "#b4462b" } : attrs;
  }

  function montrer(cle) {
    const f = graphe.getNodeAttribute(cle, "film");
    const gens = {};
    graphe.forEachEdge(cle, (e, attrs) => attrs.gens.forEach((p) => { gens[p] = (gens[p] || 0) + 1; }));
    const relie = Object.entries(gens).sort((a, b) => b[1] - a[1]).slice(0, 5).map(([p]) => donnees.personnes[p]);
    info.innerHTML = `<b>${f.t}</b> ${f.a || ""}${f.n ? ` · ${String(f.n).replace(".", ",")}/5` : ""}` +
      `${f.v ? "" : " · recommandé"}<br><small>${graphe.degree(cle)} voisins, par ${relie.join(", ") || "—"}</small>`;
    info.hidden = false;
  }

  caseReco.addEventListener("change", () => { etat.hidden = false; setTimeout(construire, 20); });
  choixCouleur.addEventListener("change", () => { colorer(); rendu.refresh(); });
  cherche.addEventListener("input", () => {
    const q = cherche.value.trim().toLowerCase();
    trouve = null;
    if (q.length >= 2) graphe.forEachNode((cle, attrs) => { if (!trouve && attrs.label.toLowerCase().includes(q)) trouve = cle; });
    if (trouve) {
      const pos = rendu.getNodeDisplayData(trouve);
      rendu.getCamera().animate({ x: pos.x, y: pos.y, ratio: 0.35 }, { duration: 500 });
      montrer(trouve);
    } else info.hidden = true;
    rendu.refresh();
  });
  setTimeout(construire, 20);  // laisser s'afficher « Calcul de la carte… »
})();
