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
