"use strict";
const el = id => document.getElementById(id);
const text = (id, value) => { el(id).textContent = value; };
const show = (id, visible) => { el(id).hidden = !visible; };
const status = (id, value) => { text(id, value); show(id, Boolean(value)); };
const add = (list, value) => {
  const node = document.createElement("li");
  node.textContent = value;
  list.append(node);
  return node;
};

// Build the visual picker from the existing native select. The option values
// remain the single request contract, including the default mixed game.
const categorySelect = el("category");
const categoryOptions = [...categorySelect.options];
const categoryLabels = new Map(categoryOptions.map(option => [option.value, option.textContent.trim()]));
function categoryTheme(node, key) {
  if (categoryLabels.has(key)) node.dataset.category = key;
  else delete node.dataset.category;
}
function syncCategoryPicker() {
  for (const button of el("categoryGrid").querySelectorAll("button")) {
    button.setAttribute("aria-pressed", String(button.dataset.category === categorySelect.value));
  }
}
function setupCategoryPicker() {
  const ordered = [...categoryOptions.filter(o => o.value !== "mixed"), ...categoryOptions.filter(o => o.value === "mixed")];
  for (const option of ordered) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "categoryChoice";
    categoryTheme(button, option.value);
    const label = categoryLabels.get(option.value);
    const split = label.indexOf(" ");
    const icon = document.createElement("span");
    icon.className = "categoryIcon";
    icon.textContent = label.slice(0, split);
    icon.setAttribute("aria-hidden", "true");
    const name = document.createElement("span");
    name.className = "categoryName";
    name.textContent = label.slice(split + 1);
    button.append(icon, name);
    button.addEventListener("click", () => {
      categorySelect.value = option.value;
      syncCategoryPicker();
    });
    el("categoryGrid").append(button);
  }
  syncCategoryPicker();
  categorySelect.addEventListener("change", syncCategoryPicker);
  categorySelect.hidden = true;
  show("categoryGrid", true);
}

const app = window.Telegram?.WebApp;
let state;
let busy = false;
let clock;
let posterRetry;
let league = {};

const authError = "Telegram sessiyasını təsdiqləmək olmadı. Tətbiqi bağla və botdan yenidən aç.";
const outside = "Bu tətbiqi Telegram-da @ozanculture_bot üzərindən aç.";
const request = async (path, body, headers) => {
  const response = await fetch(path, {method:"POST", body, headers, credentials:"omit", cache:"no-store"});
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw Object.assign(new Error("Request failed"), {status:response.status, data});
  return data;
};

function renderLeague() {
  const rows = league[el("period").value] || [];
  const list = el("standings");
  list.replaceChildren();
  for (const row of rows) {
    const node = add(list, row.name || "Oyunçu");
    const score = document.createElement("span");
    score.textContent = (row.score ?? 0) + " xal";
    score.className = "leagueScore";
    node.append(score);
  }
  show("empty", rows.length === 0);
}

async function dashboard() {
  try {
    const data = await request("/app/api/dashboard", app.initData, {"Content-Type":"text/plain; charset=utf-8"});
    const profile = data.profile;
    text("profileName", profile.name || "Oyunçu");
    for (const key of ["games", "score", "correct"]) text(key, profile[key] ?? 0);
    const mastery = profile.mastery || [];
    const earned = mastery.filter(b => b.rank > 0);
    el("badges").replaceChildren();
    for (const badge of earned) categoryTheme(add(el("badges"), badge.name + " · " + badge.title), badge.category);
    if (!earned.length) add(el("badges"), "Hələ kateqoriya nişanı yoxdur");
    text("masteryPoints", (profile.mastery_points || 0) + " ustalıq xalı");
    el("masteryProgress").replaceChildren();
    for (const category of mastery) {
      const progress = category.next_correct === null ? "Ustad" :
        category.distinct_correct + "/" + category.next_correct + " fərqli düzgün · " +
        (category.recent_total >= 30 ? category.accuracy + "%" : category.recent_total + "/30 fərqli cəhd") +
        " (hədəf " + category.next_accuracy + "%)";
      categoryTheme(add(el("masteryProgress"), category.name + " · " + progress), category.category);
    }
    el("categoryStats").replaceChildren();
    for (const category of (profile.categories || [])) {
      categoryTheme(add(el("categoryStats"), category.name + " · " + category.correct + " düzgün · " + category.score + " xal"), category.id);
    }
    show("categorySection", Boolean(profile.categories?.length));
    const credits = data.poster_credits;
    if (credits && /^data:image\/png;base64,[A-Za-z0-9+/=]+$/.test(credits.logo_data || "")) {
      el("creditLogo").src = credits.logo_data;
      text("creditNotice", credits.notice || "");
      show("posterCredits", true);
    } else {
      show("posterCredits", false);
    }
    league = data.league || {};
    renderLeague();
    show("dashboard", true);
    status("status", "");
  } catch (error) {
    status("status", error.status === 401 ? authError : "Profili yükləmək olmadı.");
  }
}

function stopClock() {
  clearInterval(clock);
  clock = undefined;
}

function renderState(data, elapsed) {
  state = data;
  const activeCategory = data.status === "question" && data.question?.category;
  categoryTheme(el("roundPanel"), activeCategory);
  text("roundCategory", categoryLabels.get(activeCategory) || "");
  show("roundCategory", categoryLabels.has(activeCategory));
  show("joinGate", false);
  show("playHome", data.status === "idle");
  show("playCategory", data.status === "idle" || data.status === "finished");
  show("roundPanel", data.status === "question");
  show("finished", data.status === "finished");
  show("retryPlay", false);
  status("playStatus", data.poster_replaced ? "Şəkil dəyişdirildi. Yeni sual üçün vaxt yeniləndi." : "");
  const feedback = data.feedback;
  show("feedback", Boolean(feedback));
  if (feedback) {
    el("feedback").dataset.correct = String(Boolean(feedback.correct));
    const label = feedback.answer || "—";
    const title = el("feedbackTitle");
    title.textContent = feedback.correct ? "✓ " : "Düzgün cavab: ";
    const credit = feedback.image_credit;
    if (credit && typeof credit.path === "string" && credit.path.startsWith("/app/image-credits#")) {
      const answer = document.createElement("a");
      answer.textContent = label;
      answer.href = credit.path;
      answer.target = "_blank";
      answer.rel = "noopener noreferrer";
      title.append(answer);
    } else {
      title.append(label);
    }
    if (feedback.correct) title.append(" · +" + feedback.points + " xal");
  }
  if (data.status === "finished") {
    text("finalScore", data.score + " xal");
    text("replayInfo", data.ranked ? "Nəticən liqaya əlavə olundu. Yenidən oynasan, növbəti oyun məşq sayılacaq." : "Məşq nəticəsi liqa xallarına əlavə olunmur.");
    if (data.ranked) void dashboard();
    return;
  }
  if (data.status !== "question") return;
  const q = data.question;
  text("roundCount", "Sual " + (data.round + 1) + "/" + data.total);
  text("roundScore", data.score + " xal" + (data.ranked === false ? " · Məşq" : ""));
  text("question", q.text);
  const poster = el("filmPoster");
  if (typeof q.poster_data === "string" && /^data:image\/jpeg;base64,[A-Za-z0-9+/=]+$/.test(q.poster_data)) {
    poster.src = q.poster_data;
    show("filmPoster", true);
  } else {
    poster.removeAttribute("src");
    show("filmPoster", false);
  }
  const progress = el("gameProgress");
  progress.max = data.total;
  progress.value = data.round + 1;
  const options = el("options");
  options.replaceChildren();
  q.options.forEach((option, choice) => {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = option;
    button.setAttribute("aria-pressed", "false");
    button.addEventListener("click", () => {
      if (busy || state !== data) return;
      button.setAttribute("aria-pressed", "true");
      void play("answer", {session:data.session, round:data.round, choice, question_token:q.question_token});
    });
    options.append(button);
  });
  const start = performance.now();
  const secondsLeft = Number.isFinite(data.server_time)
    ? q.deadline - data.server_time - Math.min(elapsed / 2000, 1)
    : q.deadline - Date.now() / 1000;
  function update() {
    const left = Math.max(0, Math.ceil(secondsLeft - (performance.now() - start) / 1000));
    text("timer", left + " san.");
    el("timer").classList.toggle("low", left < 6);
    if (left === 0 && !busy) void play("state");
  }
  clock = setInterval(update, 200);
  update();
}

function renderError(error) {
  if (error.status === 403 && error.data?.error === "subscription_required") {
    for (const id of ["roundPanel", "finished", "playHome", "playCategory", "feedback", "retryPlay"]) show(id, false);
    status("playStatus", "");
    const link = el("joinLink");
    const url = error.data.channel_url;
    if (typeof url === "string" && /^https:\/\/t\.me\/[+A-Za-z0-9_/-]{1,128}$/.test(url)) {
      link.href = url;
      show("joinLink", true);
    } else {
      link.removeAttribute("href");
      show("joinLink", false);
    }
    show("joinGate", true);
    return;
  }
  if (error.data?.error === "poster_unavailable" || error.data?.error === "poster_retry") {
    status("playStatus", "Şəkil yüklənir. Xalların saxlanılıb; oyun avtomatik davam edəcək.");
    show("retryPlay", true);
    posterRetry = setTimeout(() => void play("state"), 10000);
    return;
  }
  status("playStatus", error.status === 401 ? authError : error.status === 503
    ? "Oyun hazırda əlçatan deyil. Bir az sonra yenidən yoxla."
    : "Oyunla əlaqə kəsildi. Yenidən yoxlayıb davam edə bilərsən.");
  show("retryPlay", error.status !== 401);
}

function setBusy(value) {
  busy = value;
  for (const id of ["playStart", "playAgain", "checkMembership", "retryPlay"]) el(id).disabled = value;
  for (const button of el("options").querySelectorAll("button")) button.disabled = value;
  el("roundPanel").setAttribute("aria-busy", String(value));
}

async function play(action, extra = {}) {
  if (busy || !app?.initData) return;
  clearTimeout(posterRetry);
  setBusy(true);
  stopClock();
  show("retryPlay", false);
  status("playStatus", action === "answer" ? "Cavab yoxlanır…" : action === "start" ? "Oyun hazırlanır…" : "Oyun yoxlanır…");
  const started = performance.now();
  try {
    const data = await request("/app/api/play", JSON.stringify({init_data:app.initData, action, ...extra}), {"Content-Type":"application/json"});
    if (!["idle","question","finished"].includes(data.status)) throw new Error("Invalid game state");
    setBusy(false);
    renderState(data, performance.now() - started);
  } catch (error) {
    setBusy(false);
    for (const button of el("options").querySelectorAll("button")) button.disabled = true;
    renderError(error);
  }
}

setupCategoryPicker();
el("period").addEventListener("change", renderLeague);
el("playStart").addEventListener("click", () => void play("start", {category:el("category").value}));
el("playAgain").addEventListener("click", () => void play("start", {category:el("category").value}));
el("checkMembership").addEventListener("click", () => void play("state"));
el("retryPlay").addEventListener("click", () => void play("state"));
el("joinLink").addEventListener("click", event => {
  if (el("joinLink").href && typeof app?.openTelegramLink === "function") {
    event.preventDefault();
    app.openTelegramLink(el("joinLink").href);
  }
});
app?.ready();
app?.expand?.();
if (app?.initData) {
  void dashboard();
  void play("state");
} else {
  status("playStatus", outside);
  status("status", "");
}
