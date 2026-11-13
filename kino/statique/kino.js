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
    bloc.innerHTML = '<p class="vu-le">✓ Noté. Le site le montrera vu après le prochain sync.</p>';
  } catch (e) {
    boutons.forEach((b) => (b.disabled = false));
    bloc.querySelector(".erreur").hidden = false;
  }
}));

// Bande-annonce : l'image d'abord, le lecteur YouTube seulement au clic.
document.querySelectorAll(".bande-annonce").forEach((bouton) => {
  bouton.addEventListener("click", () => {
    const cadre = document.createElement("iframe");
    cadre.src = `https://www.youtube-nocookie.com/embed/${encodeURIComponent(bouton.dataset.video)}?autoplay=1&rel=0`;
    cadre.className = "bande-annonce";
    cadre.allow = "autoplay; encrypted-media; picture-in-picture; fullscreen";
    cadre.allowFullscreen = true;
    bouton.replaceWith(cadre);
  });
});
