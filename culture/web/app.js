"use strict";
const el = id => document.getElementById(id);
const text = (id, value) => { el(id).textContent = value; };
const add = (list, value) => {
  const node = document.createElement("li");
  node.textContent = value;
  list.append(node);
};
const modes = {easy:"Asan", classic:"Klassik", expert:"Ekspert"};

async function start() {
  const app = window.Telegram?.WebApp;
  app?.ready();
  if (!app?.initData) {
    text("status", "Profilini görmək üçün tətbiqi Telegram-da @ozanculture_bot üzərindən aç.");
    return;
  }
  try {
    const response = await fetch("/app/api/dashboard", {
      method:"POST", body:app.initData, headers:{"Content-Type":"text/plain; charset=utf-8"},
      credentials:"omit", cache:"no-store",
    });
    if (response.status === 401) {
      text("status", "Telegram sessiyasını təsdiqləmək olmadı. Tətbiqi bağla və botdan yenidən aç.");
      return;
    }
    if (!response.ok) throw new Error("Dashboard unavailable");
    const {profile, league, mode_scores} = await response.json();
    text("profileName", profile.name || "Oyunçu");
    for (const key of ["games", "score", "correct"]) text(key, profile[key] ?? 0);
    const badges = (profile.achievements || []).map(badge => typeof badge === "string" ? badge : badge.title || badge.label || badge.name).filter(Boolean);
    for (const badge of badges.length ? badges : ["Hələ nailiyyət yoxdur"]) add(el("badges"), badge);
    if (profile.categories?.length) {
      for (const category of profile.categories) {
        add(el("categoryStats"), category.name + " · " + category.correct + " düzgün · " + category.score + " xal");
      }
      el("categorySection").hidden = false;
    }
    if (mode_scores) {
      for (const [key, label] of Object.entries(modes)) add(el("modeStats"), label + " · " + (mode_scores[key] || 0) + " xal");
      el("modeSection").hidden = false;
    }
    const render = () => {
      const rows = league[el("period").value]?.[el("mode").value] || [];
      const list = el("standings");
      list.replaceChildren();
      for (const row of rows) add(list, row.name + " · " + row.score + " xal");
      el("empty").hidden = rows.length > 0;
    };
    el("mode").addEventListener("change", render);
    el("period").addEventListener("change", render);
    render();
    el("status").hidden = true;
    el("dashboard").hidden = false;
  } catch {
    text("status", "Məlumatı yükləmək olmadı. Bir az sonra yenidən yoxla.");
  }
}
start();
