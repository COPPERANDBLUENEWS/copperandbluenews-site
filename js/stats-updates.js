// Stats Updates list (stats-updates.html): weekly and monthly Oilers stats, newest first.
// Reads data/stats-updates.json (written by scripts/build_stats_update.py). Each card opens its own page.
(() => {
  const {$, esc, getJSON} = CBN;
  const root = $("suList"), meta = $("suMeta");
  let items = [], filter = "all";
  const kindOk = i => filter === "all" || i.kind === filter;
  const when = iso => new Date(iso + "T12:00:00").toLocaleDateString("en-US", {month: "short", day: "numeric", year: "numeric"});
  function paint() {
    const rows = items.filter(kindOk);
    if (!rows.length) { root.innerHTML = `<p class="su-empty">No ${filter === "all" ? "" : filter + " "}updates yet. The first one posts Monday morning.</p>`; return; }
    root.innerHTML = rows.map(i => `<a class="su-item ${esc(i.kind)}" href="${esc(i.url)}">
      <span class="su-badge">${i.kind === "monthly" ? "Monthly" : "Weekly"}</span><span class="su-meta">Published ${esc(when(i.published))}</span>
      <h2>${esc(i.title)}: ${esc(i.label)}</h2>
      <div class="su-nums"><span><b>${esc(i.record)}</b> record</span><span><b>${esc(i.points)}</b> pts</span>${i.season ? `<span><b>${esc(i.season)}</b> season${i.rank ? `, ${i.rank === 1 ? "1st" : i.rank === 2 ? "2nd" : i.rank === 3 ? "3rd" : i.rank + "th"} in Pacific` : ""}</span>` : ""}</div>
      <p>${esc(i.summary)}</p></a>`).join("");
  }
  document.querySelectorAll("#suFilters button").forEach(b => b.addEventListener("click", () => {
    filter = b.dataset.filter;
    document.querySelectorAll("#suFilters button").forEach(x => { const on = x === b; x.classList.toggle("on", on); x.setAttribute("aria-pressed", on); });
    paint();
  }));
  getJSON("data/stats-updates.json").then(d => {
    items = Array.isArray(d.items) ? d.items : [];
    paint();
    if (meta) meta.textContent = "Weekly updates post Monday mornings (Mon to Sun before). Monthly updates post on the 1st. Source: public NHL API.";
  }).catch(() => { root.textContent = "Couldn't load the stats updates. Try again in a moment."; });
})();
