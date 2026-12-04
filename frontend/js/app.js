import { ApiError, createApi } from "./api.js";
import {
  adminPage,
  adminRedirect,
  discoveryCard,
  mailState,
  sourceFromDiscovery,
  sourceUrlInput,
  ADMIN_PAGES,
  SOURCE_CATEGORIES,
} from "./admin.js";
import { accountState, inviteDate, passwordProblem } from "./accounts.js";
import {
  capabilityText,
  filterModels,
  keyState,
  modelLabel,
  parseBudget,
  visibleModelId,
} from "./ai-config.js";
import {
  archiveCalendarDays,
  archiveDateLabel,
  archiveDayKey,
  archiveTimeLabel,
  monthGrid,
  monthLabel,
  monthOfKey,
  shiftMonth,
  SNAPSHOT_LABELS,
  nextSnapshotHour,
} from "./archive.js";
import {
  accountBarColor,
  chartScale,
  renderBarChart,
} from "./chart.js";
import { digestDayLabel, digestSections } from "./digest.js";
import { tabItems } from "./nav.js";
import { isExcludedFromFeed, myPapersGroups, toggleExclusion } from "./papers.js";
import { togglePinned } from "./pins.js";
import {
  bylineText,
  escapeHtml as esc,
  coverageHeadlines,
  explanationText,
  isCoverageLabel,
  relativeTime,
  updatedText,
} from "./format.js";
import {
  estimateTextHeight,
  packStories,
  planImageRelocation,
  storyImages,
} from "./layout.js";
import { createTracker } from "./tracker.js";

const KINDS_WITH_KICKER = new Set(["ultima_hora", "opinion", "analisis", "entrevista"]);
const FEED_LIMIT = 40;
const PAPERS_STORAGE_KEY = "laredaccion.papers";
const DIGEST_VIEW_KEY = "laredaccion.digest-view";
const DESKTOP_QUERY = "(min-width: 1024px)";
const NETWORK_ERROR =
  "No hay conexión con el servidor de La Redacción. Comprueba tu conexión y vuelve a intentarlo.";

const state = {
  views: [],
  session: null,
  user: null,
  lastUpdate: null,
  aiEnabled: true,
  feed: null,
  previousHash: null,
  currentHash: null,
  statusTimer: null,
  confirmAction: null,
  confirmTrigger: null,
  confirmBusy: "Borrando…",
  papersOpen: false,
  papersSources: null,
  papersLoading: false,
  adminFocus: false,
};

const api = createApi();
const canBeacon =
  typeof navigator !== "undefined" && typeof navigator.sendBeacon === "function";
const tracker = createTracker({
  send: (events) => (state.user ? api.sendEvents(events) : undefined),
  beacon: canBeacon
    ? (events) => (state.user ? api.beaconEvents(events) : true)
    : null,
});

const main = document.getElementById("main");
const layout = document.getElementById("layout");
const papersPanel = document.getElementById("papers");
const papersBackdrop = document.getElementById("papers-backdrop");
const tabs = document.getElementById("tabs");
const aviso = document.getElementById("aviso");
const banner = document.getElementById("ai-banner");
const searchForm = document.getElementById("search-form");
const searchInput = document.getElementById("search-input");
const searchToggle = document.getElementById("search-toggle");
const searchCancel = document.getElementById("search-cancel");
const viewDialog = document.getElementById("view-dialog");
const viewForm = document.getElementById("view-form");
const viewName = document.getElementById("view-name");
const viewDescription = document.getElementById("view-description");
const viewError = document.getElementById("view-error");
const viewWait = document.getElementById("view-wait");
const viewSubmit = document.getElementById("view-submit");
const confirmDialog = document.getElementById("confirm-dialog");
const confirmForm = document.getElementById("confirm-form");
const confirmTitle = document.getElementById("confirm-title");
const confirmText = document.getElementById("confirm-text");
const confirmSubmit = document.getElementById("confirm-submit");
const confirmCancel = document.getElementById("confirm-cancel");

let routeToken = 0;
let toastTimer = null;
let dialogTrigger = null;
const renderedStories = new Map();

/* ---------- utilidades generales ---------- */

function toast(message, { error = false, sticky = false } = {}) {
  clearTimeout(toastTimer);
  aviso.textContent = message;
  aviso.classList.toggle("is-error", error);
  if (!sticky) {
    toastTimer = setTimeout(
      () => {
        aviso.textContent = "";
        aviso.classList.remove("is-error");
      },
      error ? 8000 : 4000,
    );
  }
}

function apiMessage(error) {
  if (error instanceof ApiError) {
    if (error.status === 503) {
      return `La IA está desactivada o no responde: ${error.message}`;
    }
    return error.message;
  }
  return NETWORK_ERROR;
}

function formatDateFull(date) {
  return new Intl.DateTimeFormat("es-ES", { dateStyle: "full" }).format(date);
}

function formatDateTime(iso) {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return new Intl.DateTimeFormat("es-ES", {
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }).format(date);
}

function timeHtml(iso) {
  if (!iso) return "";
  return `<time datetime="${esc(iso)}" title="${esc(formatDateTime(iso))}">${esc(
    relativeTime(iso, Date.now()),
  )}</time>`;
}

const CLOCK = new Intl.DateTimeFormat("es-ES", {
  hour: "2-digit",
  minute: "2-digit",
  timeZone: "Europe/Madrid",
});

const DAY_NUMBER = new Intl.DateTimeFormat("es-ES", {
  day: "numeric",
  timeZone: "Europe/Madrid",
});

const MONTH_SHORT = new Intl.DateTimeFormat("es-ES", {
  month: "short",
  timeZone: "Europe/Madrid",
});

const DATE_LABEL = new Intl.DateTimeFormat("es-ES", {
  day: "numeric",
  month: "short",
  year: "numeric",
  timeZone: "Europe/Madrid",
});

const DATE_PARTS = new Intl.DateTimeFormat("en-GB", {
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  timeZone: "Europe/Madrid",
});

function formatClock(iso) {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return CLOCK.format(date);
}

function relativeFuture(iso) {
  if (!iso) return "";
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) return "";
  const minutes = Math.max(0, Math.floor((then - Date.now()) / 60_000));
  if (minutes < 1) return "ahora mismo";
  if (minutes < 60) return `en ${minutes} min`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `en ${hours} h`;
  const days = Math.floor(hours / 24);
  return `en ${days} ${days === 1 ? "día" : "días"}`;
}

function madridDateKey(date = new Date()) {
  const parts = DATE_PARTS.formatToParts(date);
  const pick = (type) => parts.find((part) => part.type === type)?.value ?? "";
  return `${pick("year")}-${pick("month")}-${pick("day")}`;
}

function bucketDate(key, mode) {
  const iso = mode === "month" ? `${key}-01T12:00:00Z` : `${key}T12:00:00Z`;
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? null : date;
}

function bucketXLabel(key, mode) {
  const date = bucketDate(key, mode);
  if (!date) return String(key ?? "");
  return mode === "month" ? MONTH_SHORT.format(date) : DAY_NUMBER.format(date);
}

function bucketDateLabel(key, mode) {
  const date = bucketDate(key, mode);
  if (!date) return String(key ?? "");
  return mode === "month"
    ? MONTH_SHORT.format(date) + " " + date.getUTCFullYear()
    : DATE_LABEL.format(date);
}

function isDesktop() {
  return typeof matchMedia === "function" && matchMedia(DESKTOP_QUERY).matches;
}

function formatNumber(value, digits = 2) {
  return new Intl.NumberFormat("es-ES", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(Number(value) || 0);
}

function signedNumber(value) {
  const number = Number(value) || 0;
  const text = formatNumber(Math.abs(number));
  if (number < 0) return `−${text}`;
  if (number > 0) return `+${text}`;
  return text;
}

function money(value) {
  return `${formatNumber(value, 4)} $`;
}

function sumUsage(usage) {
  if (!usage || typeof usage !== "object") return 0;
  return Object.values(usage).reduce((total, value) => total + (Number(value) || 0), 0);
}

function spinner() {
  return '<span class="spinner" aria-hidden="true"></span>';
}

function externalHint() {
  return '<span class="visually-hidden"> (se abre en otra pestaña)</span>';
}

function setButtonBusy(button, busy, busyText) {
  if (!button) return;
  if (busy) {
    button.dataset.label = button.textContent;
    button.innerHTML = `${spinner()}${busyText}`;
    button.disabled = true;
    button.setAttribute("aria-busy", "true");
  } else {
    button.textContent = button.dataset.label || busyText;
    button.disabled = false;
    button.removeAttribute("aria-busy");
  }
}

function setupPasswordToggles(container) {
  container.querySelectorAll(".password-toggle").forEach((button) => {
    const input = document.getElementById(button.getAttribute("aria-controls"));
    if (!input) return;
    button.addEventListener("click", () => {
      const showing = input.type === "password";
      input.type = showing ? "text" : "password";
      button.textContent = showing ? "Ocultar" : "Mostrar";
    });
  });
}

function isCurrent(token) {
  return token === routeToken;
}

function delayedSkeleton(container, token, html, delay = 150) {
  const timer = setTimeout(() => {
    if (isCurrent(token) && container.isConnected) {
      container.innerHTML = html;
      aviso.textContent = "Cargando…";
    }
  }, delay);
  return () => {
    clearTimeout(timer);
    if (aviso.textContent === "Cargando…") aviso.textContent = "";
  };
}

function showError(container, title, message, { retry = null, action = "" } = {}) {
  container.innerHTML = `<div class="alert" role="alert">
    <p class="alert-title">${esc(title)}</p>
    <p>${esc(message)}</p>
    ${action}
    ${retry ? '<button type="button" class="btn btn-secondary" data-retry>Reintentar</button>' : ""}
  </div>`;
  if (retry) container.querySelector("[data-retry]").addEventListener("click", retry);
}

function showToastError(error) {
  toast(apiMessage(error), { error: true });
}

function parseRoute() {
  const hash = location.hash || "#/v/general";
  const withoutHash = hash.slice(1);
  const [path, queryString = ""] = withoutHash.split("?");
  const segments = path.split("/").filter(Boolean);
  const query = new URLSearchParams(queryString);
  return { hash, segments, query };
}

/* ---------- cabecera, pestañas y arranque ---------- */

// Cada cuánto se refresca «actualizado hace…» y cada cuánto se vuelve a pedir la sesión.
const UPDATED_TICK_MS = 60_000;
const SESSION_POLL_MS = 5 * 60_000;

function renderToday() {
  const today = document.getElementById("today");
  if (!today) return;
  const updated = updatedText(state.lastUpdate, Date.now());
  const date = formatDateFull(new Date());
  today.textContent = updated ? `${date} | ${updated}` : date;
}

const TAB_SEPARATOR = '<span class="tab-sep" aria-hidden="true"></span>';

function viewTab(view, active) {
  const isActive = active.view === view.key;
  return `<a href="#/v/${encodeURIComponent(view.key)}"${
    isActive ? ' aria-current="page"' : ""
  }>${esc(view.name)}</a>`;
}

function papersTab(active) {
  const isActive = active.page === "papers";
  const expanded = state.papersOpen ? "true" : "false";
  return `<button type="button" class="tab-papers" id="papers-toggle" aria-controls="papers" aria-expanded="${expanded}"${
    isActive ? ' aria-current="page"' : ""
  }>Periódicos</button>`;
}

function tabHtml(item, active) {
  if (item.kind === "separator") return TAB_SEPARATOR;
  if (item.kind === "papers") return papersTab(active);
  if (item.kind === "view") return viewTab(item, active);
  if (item.kind === "add") {
    return item.disabled
      ? '<button type="button" class="tab-add" id="new-view" aria-disabled="true" aria-label="Crear vista" title="Crear vistas necesita la IA, que está desactivada">+</button>'
      : '<button type="button" class="tab-add" id="new-view" aria-label="Crear vista">+</button>';
  }
  const isActive = active.page === item.page;
  return `<a href="#/${item.page}"${
    isActive ? ' aria-current="page"' : ""
  }>${esc(item.label)}</a>`;
}

function renderTabs(active = {}) {
  const { left, right } = tabItems({
    views: state.views,
    user: state.user,
    aiEnabled: state.aiEnabled,
  });
  tabs.innerHTML = `${left.map((item) => tabHtml(item, active)).join("")}
    <div class="tab-group">${right.map((item) => tabHtml(item, active)).join("")}</div>`;

  tabs.querySelector("#new-view")?.addEventListener("click", openViewDialog);
  tabs
    .querySelector("#papers-toggle")
    ?.addEventListener("click", () => setPapersOpen(!state.papersOpen));

  const current = tabs.querySelector('[aria-current="page"]');
  current?.scrollIntoView?.({ block: "nearest", inline: "nearest" });
}

function syncPapersToggle() {
  const toggle = document.getElementById("papers-toggle");
  toggle?.setAttribute("aria-expanded", state.papersOpen ? "true" : "false");
}

function renderAiBanner() {
  if (state.aiEnabled) {
    banner.innerHTML = "";
    return;
  }
  const link = state.user?.is_admin ? ' <a href="#/admin/estado">Ver estado</a>' : "";
  banner.innerHTML = `<div class="ai-banner"><div class="wrap">
    <p><strong>IA desactivada.</strong> Los titulares nuevos no se etiquetan ni se agrupan;
    no se pueden crear vistas y el resumen puede salir incompleto.${link}</p>
  </div></div>`;
}

async function refreshViews() {
  const data = await api.views();
  state.views = data.items ?? [];
}

async function refreshSession() {
  const data = await api.session();
  state.session = data;
  state.user = data.user ?? null;
  state.aiEnabled = data.ai_enabled !== false;
  state.lastUpdate = data.last_update ?? null;
  renderAiBanner();
  renderToday();
  renderTabs(activeRoute());
  return data;
}

async function pollSession() {
  try {
    await refreshSession();
  } catch {
    /* La sesión no impide navegar; cada pantalla muestra su propio error. */
  }
}

function activeRoute() {
  const { segments } = parseRoute();
  if (segments[0] === "v") return { view: decodeURIComponent(segments[1] ?? "") };
  if (segments[0] === "p") return { page: "papers" };
  if (segments[0] === "archivo") return { page: "archivo" };
  if (["ajustes", "admin", "consumo", "estado", "cuentas"].includes(segments[0])) {
    return { page: "ajustes" };
  }
  if (["opinion", "resumen", "entrar", "invitacion"].includes(segments[0])) {
    return { page: segments[0] };
  }
  return {};
}

function currentPaperId() {
  const { segments } = parseRoute();
  return segments[0] === "p" ? decodeURIComponent(segments[1] ?? "") : null;
}

function setDocumentTitle(name) {
  document.title = name ? `${name} — La Redacción` : "La Redacción";
}

/* ---------- búsqueda ---------- */

function openMobileSearch() {
  document.body.classList.add("search-open");
  searchToggle.setAttribute("aria-expanded", "true");
  searchInput.focus();
}

function closeMobileSearch({ restoreFocus = true } = {}) {
  document.body.classList.remove("search-open");
  searchToggle.setAttribute("aria-expanded", "false");
  if (restoreFocus) searchToggle.focus();
}

function setupSearch() {
  searchForm.addEventListener("submit", (event) => {
    event.preventDefault();
    const query = searchInput.value.trim();
    if (!query) return;
    document.body.classList.remove("search-open");
    searchToggle.setAttribute("aria-expanded", "false");
    location.hash = `#/buscar?q=${encodeURIComponent(query)}`;
  });

  searchInput.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      event.preventDefault();
      if (document.body.classList.contains("search-open")) {
        closeMobileSearch();
      } else {
        searchInput.value = "";
        searchInput.blur();
      }
    }
  });

  searchToggle.addEventListener("click", () => {
    if (document.body.classList.contains("search-open")) closeMobileSearch();
    else openMobileSearch();
  });

  searchCancel.addEventListener("click", () => closeMobileSearch());

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && document.body.classList.contains("search-open")) {
      event.preventDefault();
      closeMobileSearch();
      return;
    }
    if (event.key !== "/" || event.ctrlKey || event.metaKey || event.altKey) return;
    const target = event.target;
    const field =
      target instanceof HTMLElement &&
      (target.matches("input, textarea, select") || target.isContentEditable);
    if (field) return;
    event.preventDefault();
    if (matchMedia("(max-width: 767px)").matches) openMobileSearch();
    else searchInput.focus();
  });
}

/* ---------- diálogos ---------- */

function setDialogBusy(button, busy, busyText) {
  if (busy) {
    button.dataset.label = button.textContent;
    button.innerHTML = `${spinner()}${busyText}`;
    button.disabled = true;
    button.setAttribute("aria-busy", "true");
  } else {
    button.textContent = button.dataset.label || busyText;
    button.disabled = false;
    button.removeAttribute("aria-busy");
  }
}

function openViewDialog() {
  if (!state.aiEnabled) {
    toast("Crear vistas necesita la IA, que está desactivada", { error: true });
    return;
  }
  dialogTrigger = document.activeElement;
  viewForm.reset();
  viewError.hidden = true;
  viewWait.hidden = true;
  viewName.removeAttribute("aria-invalid");
  viewName.readOnly = false;
  viewDescription.readOnly = false;
  viewSubmit.disabled = false;
  viewSubmit.textContent = "Crear vista";
  viewDialog.showModal();
  viewName.focus();
}

function setupViewDialog() {
  viewDialog.querySelectorAll("[data-close]").forEach((button) => {
    button.addEventListener("click", () => viewDialog.close());
  });

  viewDialog.addEventListener("close", () => {
    if (dialogTrigger instanceof HTMLElement) dialogTrigger.focus();
  });

  viewForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const name = viewName.value.trim();
    const description = viewDescription.value.trim();
    if (!name) {
      viewError.textContent = "Pon un nombre a la vista.";
      viewError.hidden = false;
      viewName.focus();
      return;
    }

    viewError.hidden = true;
    viewWait.hidden = false;
    viewName.readOnly = true;
    viewDescription.readOnly = true;
    setDialogBusy(viewSubmit, true, "Creando…");

    try {
      const created = await api.createView(name, description);
      viewDialog.close();
      await refreshViews();
      renderTabs(activeRoute());
      location.hash = `#/v/${encodeURIComponent(created.key)}`;
      toast("Vista creada");
    } catch (error) {
      viewError.textContent = apiMessage(error);
      viewError.hidden = false;
    } finally {
      setDialogBusy(viewSubmit, false, "Crear vista");
      viewWait.hidden = true;
      viewName.readOnly = false;
      viewDescription.readOnly = false;
    }
  });
}

function openConfirm({
  title,
  text,
  action,
  confirmLabel = "Borrar",
  busyLabel = "Borrando…",
}) {
  state.confirmTrigger = document.activeElement;
  state.confirmAction = action;
  state.confirmBusy = busyLabel;
  confirmTitle.textContent = title;
  confirmText.textContent = text;
  confirmSubmit.disabled = false;
  confirmSubmit.textContent = confirmLabel;
  confirmDialog.showModal();
  confirmCancel.focus();
}

function setupConfirmDialog() {
  confirmCancel.addEventListener("click", () => confirmDialog.close());

  confirmDialog.addEventListener("close", () => {
    if (state.confirmTrigger instanceof HTMLElement) state.confirmTrigger.focus();
    state.confirmAction = null;
  });

  confirmForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const action = state.confirmAction;
    if (!action) return;
    const busyLabel = state.confirmBusy || "Borrando…";
    setDialogBusy(confirmSubmit, true, busyLabel);
    try {
      await action();
      confirmDialog.close();
    } catch (error) {
      showToastError(error);
      setDialogBusy(confirmSubmit, false, confirmSubmit.dataset.label || "Borrar");
    }
  });
}

/* ---------- feed ---------- */

function kicker(article) {
  let text = null;
  let hot = false;
  if (KINDS_WITH_KICKER.has(article.kind) && article.kind_label) {
    text = article.kind_label;
    hot = article.kind === "ultima_hora";
  } else if (article.topic_label) {
    text = article.topic_label;
  }
  if (!text) return "";
  return `<p class="kicker${hot ? " kicker-hot" : ""}">${esc(text)}</p>`;
}

function chip(story, lead) {
  if ((story.n_sources ?? 0) < 2) return "";
  const names = (story.sources ?? []).map((source) => source.name).join(", ");
  return `<a class="chip" href="#/historia/${story.id}" data-expand="${lead.id}" title="${esc(names)}">${story.n_sources} medios<span class="visually-hidden"> — comparar titulares</span></a>`;
}

function authorSuffix(article) {
  const source = String(article.source_name ?? "").trim();
  const author = String(article.author ?? "").trim();
  if (!source || bylineText(source, author) === source) return "";
  return `<span class="meta-author"> · ${esc(author)}</span>`;
}

function bylineHtml(article) {
  const source = String(article.source_name ?? "").trim();
  const author = String(article.author ?? "").trim();
  if (!source) {
    return `<span class="meta-byline"><span class="meta-source">${esc(
      bylineText("", author),
    )}</span></span>`;
  }
  return `<span class="meta-byline"><span class="meta-source">${esc(
    source,
  )}</span>${authorSuffix(article)}</span>`;
}

function metaRow(story, lead, nowMs = Date.now()) {
  const when = lead.first_seen || story.first_seen;
  const relative = relativeTime(when, nowMs);
  return `<div class="meta">
    ${bylineHtml(lead)}
    ${when ? '<span class="meta-sep" aria-hidden="true">·</span>' : ""}
    ${when ? `<time datetime="${esc(when)}" title="${esc(formatDateTime(when))}">${esc(relative)}</time>` : ""}
    ${chip(story, lead)}
  </div>`;
}

function coverageTip(story) {
  const lines = coverageHeadlines(story);
  if (lines.length === 0) return "";
  return `<div class="why-tip" role="tooltip">${lines
    .map((line) => `<p>${line.source ? `<strong>${esc(line.source)}</strong> – ` : ""}${esc(line.title)}</p>`)
    .join("")}</div>`;
}

function explanationLabel(item, story) {
  if (!isCoverageLabel(item.label)) return esc(item.label);
  return `<span class="why-cover" tabindex="0" aria-expanded="false">${esc(item.label)}</span>`;
}

function why(story) {
  if (!explanationText(story.explanation)) return "";
  const items = story.explanation.map((item) => explanationLabel(item, story)).join(" · ");
  const tip = story.explanation.some((item) => isCoverageLabel(item.label)) ? coverageTip(story) : "";
  return `<div class="why-wrap"><p class="why"><span class="why-label">Por qué:</span> ${items}</p>${tip}</div>`;
}

function fallbackAttributes(fallbacks) {
  return ` data-fallbacks="${esc(JSON.stringify(fallbacks))}"`;
}

function openingImage(image, url, fallbacks) {
  if (!image) return "";
  return `<a class="opening-media" href="${esc(url)}" target="_blank" rel="noopener" tabindex="-1" aria-hidden="true">
    <img src="${esc(image)}" alt="" fetchpriority="high" referrerpolicy="no-referrer"${fallbackAttributes(fallbacks)}>
  </a>`;
}

function otherHeadlines(story) {
  const lead = story.lead;
  const seen = new Set([lead.source_id]);
  const others = [];
  for (const article of story.articles ?? []) {
    if (article.source_id === lead.source_id || seen.has(article.source_id)) continue;
    seen.add(article.source_id);
    others.push(article);
    if (others.length === 3) break;
  }
  if (others.length === 0) return "";
  return `<ul class="other-headlines">${others
    .map(
      (article) => `<li>
        <span class="label">${esc(bylineText(article.source_name, article.author))}</span>
        <a href="${esc(article.url)}" target="_blank" rel="noopener" data-open="${article.id}">${esc(article.title)}${externalHint()}</a>
      </li>`,
    )
    .join("")}</ul>`;
}

function renderOpening(story, nowMs = Date.now()) {
  const lead = story.lead;
  const images = storyImages(story);
  const image = images[0] ?? null;
  return `<article class="opening${image ? " has-image" : ""}" data-article="${lead.id}">
    <div class="opening-text">
      ${kicker(lead)}
      <h2 class="opening-title"><a href="${esc(lead.url)}" target="_blank" rel="noopener" data-open="${lead.id}">${esc(lead.title)}${externalHint()}</a></h2>
      ${lead.summary ? `<p class="opening-summary">${esc(lead.summary)}</p>` : ""}
      ${metaRow(story, lead, nowMs)}
      ${why(story)}
    </div>
    ${openingImage(image, lead.url, images.slice(1))}
    ${otherHeadlines(story)}
  </article>`;
}

function cardImage(image, url, fallbacks) {
  if (!image) return "";
  return `<a class="card-media" href="${esc(url)}" target="_blank" rel="noopener" tabindex="-1" aria-hidden="true">
    <img src="${esc(image)}" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer"${fallbackAttributes(fallbacks)}>
  </a>`;
}

function renderCard(story, nowMs = Date.now()) {
  const lead = story.lead;
  const images = storyImages(story);
  return `<article class="card" data-article="${lead.id}">
    ${cardImage(images[0] ?? null, lead.url, images.slice(1))}
    ${kicker(lead)}
    <h2 class="card-title"><a href="${esc(lead.url)}" target="_blank" rel="noopener" data-open="${lead.id}">${esc(lead.title)}${externalHint()}</a></h2>
    ${lead.summary ? `<p class="card-summary">${esc(lead.summary)}</p>` : ""}
    ${metaRow(story, lead, nowMs)}
    ${why(story)}
  </article>`;
}

function renderCell(cell, nowMs = Date.now()) {
  if (cell.kind === "stack") {
    return `<div class="card-stack">${cell.stories
      .map((story) => renderCard(story, nowMs))
      .join("")}</div>`;
  }
  return renderCard(cell.story, nowMs);
}

function renderCells(stories, nowMs = Date.now()) {
  return packStories(stories)
    .map((cell) => renderCell(cell, nowMs))
    .join("");
}

function rememberStories(stories) {
  for (const story of stories) {
    const id = story?.lead?.id;
    if (id == null) continue;
    renderedStories.set(String(id), story);
  }
}

function feedCardDescriptors() {
  return [...main.querySelectorAll(".feed .card")].map((card) => ({
    id: card.dataset.article,
    hasImage:
      !card.classList.contains("card-noimage") &&
      Boolean(card.querySelector(".card-media")),
    inStack: Boolean(card.closest(".card-stack")),
  }));
}

function feedHeights(descriptors) {
  const heights = new Map();
  for (const descriptor of descriptors) {
    const story = renderedStories.get(String(descriptor.id));
    if (!story) return null;
    heights.set(descriptor.id, estimateTextHeight(story));
  }
  return heights;
}

function applyRelocation(plan) {
  const cards = [...main.querySelectorAll(".feed .card")];
  const find = (id) => cards.find((card) => card.dataset.article === String(id));
  const anchor = find(plan.anchorId);
  if (!anchor || anchor.closest(".card-stack")) return;

  const stack = document.createElement("div");
  stack.className = "card-stack";
  anchor.replaceWith(stack);
  stack.append(anchor);
  for (const id of plan.moveIds) {
    const card = find(id);
    if (!card || card === anchor || card.closest(".card-stack")) continue;
    stack.append(card);
  }
}

function feedSkeleton() {
  const card = `<article class="card skeleton-card">
    <div class="sk sk-card-image"></div>
    <div class="sk sk-line sk-title"></div>
    <div class="sk sk-line sk-title short"></div>
    <div class="sk sk-line sk-summary"></div>
    <div class="sk sk-line sk-meta"></div>
  </article>`;
  return `<article class="opening skeleton-opening">
    <div class="opening-text">
      <div class="sk sk-line sk-lead"></div>
      <div class="sk sk-line sk-lead"></div>
      <div class="sk sk-line sk-summary"></div>
      <div class="sk sk-line sk-summary short"></div>
    </div>
    <div class="sk sk-opening-image"></div>
  </article>${card.repeat(6)}`;
}

function emptyFeed(view) {
  if (view && view.builtin === false) {
    return `<div class="empty"><p>Esta vista aún no tiene titulares. Se llena con lo publicado en los últimos 2 días y con lo que llegue en las próximas recogidas.</p></div>`;
  }
  const statusLink = state.user?.is_admin
    ? '<p><a class="text-link" href="#/admin/estado">Ver estado</a></p>'
    : "";
  return `<div class="empty"><p>No hay historias en esta vista ahora mismo. Llegarán con la próxima recogida.</p>${statusLink}</div>`;
}

function feedFooter(feed) {
  if (feed.done) return '<p class="feed-end">No hay más historias.</p>';
  return '<button type="button" class="btn btn-secondary load-more" id="load-more">Cargar más</button>';
}

function observeStories(container) {
  container.querySelectorAll("[data-article]").forEach((element) => {
    tracker.observe(element, Number(element.dataset.article));
  });
}

function unobserveStories(container) {
  container.querySelectorAll("[data-article]").forEach((element) => {
    tracker.unobserve(element);
  });
}

async function loadMore() {
  const feed = state.feed;
  if (!feed || feed.loading || feed.done) return;
  const button = document.getElementById("load-more");
  if (!button) return;
  feed.loading = true;
  button.innerHTML = `${spinner()}Cargando…`;
  button.disabled = true;
  button.setAttribute("aria-busy", "true");

  try {
    const data = await api.stories(feed.key, { limit: feed.limit, offset: feed.offset });
    if (feed !== state.feed) return;
    const items = data.items ?? [];
    const feedElement = document.querySelector(".feed");
    const area = document.getElementById("load-area");
    const existingCards = feedElement.querySelectorAll(".card").length;
    rememberStories(items);
    const html = renderCells(items);
    area.insertAdjacentHTML("beforebegin", html);
    feed.offset += items.length;
    feed.done = items.length < feed.limit;
    area.innerHTML = feedFooter(feed);
    const cards = [...feedElement.querySelectorAll(".card")];
    for (const card of cards.slice(existingCards)) {
      tracker.observe(card, Number(card.dataset.article));
    }
    cards[existingCards]?.querySelector(".card-title a")?.focus();
  } catch (error) {
    if (feed === state.feed) {
      showToastError(error);
      button.innerHTML = "Cargar más";
      button.disabled = false;
      button.removeAttribute("aria-busy");
    }
  } finally {
    if (feed === state.feed) feed.loading = false;
  }
}

async function renderFeed(key, token) {
  const view = state.views.find((item) => item.key === key);
  renderedStories.clear();
  setDocumentTitle(view ? view.name : key);
  main.innerHTML = `<div class="wrap">
    ${view && view.builtin === false && view.description ? `<p class="view-desc">${esc(view.description)}</p>` : ""}
    <h1 class="visually-hidden">${esc(view ? view.name : key)}</h1>
    <div class="feed" aria-busy="true"></div>
  </div>`;
  const feedElement = main.querySelector(".feed");
  const cancelSkeleton = delayedSkeleton(feedElement, token, feedSkeleton());

  try {
    const data = await api.stories(key, { limit: FEED_LIMIT, offset: 0 });
    cancelSkeleton();
    if (!isCurrent(token)) return;
    feedElement.removeAttribute("aria-busy");
    const items = data.items ?? [];
    const currentView = data.view ?? view;
    state.feed = {
      key,
      limit: FEED_LIMIT,
      offset: items.length,
      done: items.length < FEED_LIMIT,
      loading: false,
    };
    if (items.length === 0) {
      feedElement.innerHTML = emptyFeed(currentView);
      return;
    }
    rememberStories(items);
    feedElement.innerHTML = `${renderOpening(items[0])}${renderCells(
      items.slice(1),
    )}<div id="load-area">${feedFooter(state.feed)}</div>`;
    observeStories(feedElement);
  } catch (error) {
    cancelSkeleton();
    if (!isCurrent(token)) return;
    feedElement.removeAttribute("aria-busy");
    if (error instanceof ApiError && error.status === 404) {
      showError(
        feedElement,
        "No se pudo cargar la portada",
        `La vista «${key}» no existe.`,
        { action: '<p><a class="text-link" href="#/v/general">Ir a Portada</a></p>' },
      );
    } else {
      showError(feedElement, "No se pudo cargar la portada", apiMessage(error), {
        retry: () => route(),
      });
    }
  }
}

/* ---------- detalle de historia ---------- */

function detailSkeleton() {
  return `<div class="sk sk-line sk-lead"></div><div class="sk sk-line sk-lead short"></div>
    ${'<div class="sk sk-line sk-row"></div>'.repeat(6)}`;
}

function positionLabel(position) {
  if (position === 0) return '<span class="opening-source">Abre portada</span>';
  if (typeof position === "number") return `N.º ${position + 1} en portada`;
  return "";
}

function explanationRows(story) {
  const explanation = story.explanation;
  if (!Array.isArray(explanation) || explanation.length === 0) return "";
  return `<h2>Por qué sale</h2>
    <div class="explanation">${explanation
      .map(
        (item) => `<div class="explanation-row${isCoverageLabel(item.label) ? " why-wrap" : ""}">
          <span>${explanationLabel(item, story)}</span>${isCoverageLabel(item.label) ? coverageTip(story) : ""}
          <span class="explanation-value">${signedNumber(item.value)}</span>
        </div>`,
      )
      .join("")}</div>`;
}

function renderDetail(story, token) {
  if (!isCurrent(token)) return;
  const lead = story.lead;
  const images = storyImages(story);
  const image = images[0] ?? null;
  const articles = story.articles ?? [];
  const media = `${story.n_sources} medios`;
  const first = relativeTime(story.first_seen, Date.now());
  const updated = relativeTime(story.updated_at, Date.now());
  setDocumentTitle(story.title);
  main.innerHTML = `<div class="wrap"><div class="detail">
    <a class="text-link back" href="#/v/general" id="back-link">← Volver</a>
    ${kicker(lead)}
    <h1>${esc(story.title)}</h1>
    <p class="meta detail-meta">${esc(media)} · visto por primera vez <time datetime="${esc(
      story.first_seen,
    )}" title="${esc(formatDateTime(story.first_seen))}">${esc(first)}</time>${
      updated
        ? ` · actualizada <time datetime="${esc(story.updated_at)}" title="${esc(
            formatDateTime(story.updated_at),
          )}">${esc(updated)}</time>`
        : ""
    }</p>
    ${image ? `<img class="detail-image" src="${esc(image)}" alt=""${fallbackAttributes(images.slice(1))}>` : ""}
    ${explanationRows(story)}
    <h2>Titulares por medio (${articles.length})</h2>
    <ol class="headlines">${articles
      .map(
        (article) => `<li>
          <div class="headline-source">
            <span class="source-name">${esc(article.source_name)}${authorSuffix(article)}</span>
            <span class="source-position">${positionLabel(article.position)}</span>
          </div>
          <div class="headline-body">
            <a class="headline-link" href="${esc(article.url)}" target="_blank" rel="noopener" data-open="${article.id}">${esc(article.title)}${externalHint()}</a>
            ${article.summary ? `<p class="headline-summary">${esc(article.summary)}</p>` : ""}
            <p class="meta">${timeHtml(article.published_at || article.first_seen)}${
              article.kind_label ? ` · ${esc(article.kind_label)}` : ""
            }</p>
          </div>
        </li>`,
      )
      .join("")}</ol>
  </div></div>`;
  document.getElementById("back-link").addEventListener("click", (event) => {
    const previous = state.previousHash;
    if (previous && previous.startsWith("#/")) {
      event.preventDefault();
      history.back();
    }
  });
}

async function renderDetailRoute(id, token) {
  setDocumentTitle("Historia");
  main.innerHTML = `<div class="wrap"><div class="detail" aria-busy="true"></div></div>`;
  const container = main.querySelector(".detail");
  const cancelSkeleton = delayedSkeleton(container, token, detailSkeleton());
  try {
    const story = await api.story(id);
    cancelSkeleton();
    renderDetail(story, token);
  } catch (error) {
    cancelSkeleton();
    if (!isCurrent(token)) return;
    container.removeAttribute("aria-busy");
    if (error instanceof ApiError && error.status === 404) {
      showError(container, "No se pudo cargar la historia", "Esta historia ya no existe (se purgó o se fusionó con otra).", {
        action: '<p><a class="text-link" href="#/v/general">Ir a Portada</a></p>',
      });
    } else {
      showError(container, "No se pudo cargar la historia", apiMessage(error), {
        retry: () => route(),
      });
    }
  }
}

/* ---------- búsqueda ---------- */

const ACCENTS = {
  a: "[aáàäâ]",
  e: "[eéèëê]",
  i: "[iíìïî]",
  o: "[oóòöô]",
  u: "[uúùüû]",
  n: "[nñ]",
  c: "[cç]",
};

function escapeRegExp(text) {
  return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function accentPattern(character) {
  const group = ACCENTS[character.toLowerCase()];
  return group ?? escapeRegExp(character);
}

function highlightHtml(text, query) {
  const words = query.trim().split(/\s+/).filter(Boolean);
  if (words.length === 0) return esc(text);
  const pattern = words
    .map((word) => [...word].map(accentPattern).join(""))
    .join("|");
  const regex = new RegExp(pattern, "gi");
  let result = "";
  let last = 0;
  for (const match of text.matchAll(regex)) {
    result += esc(text.slice(last, match.index));
    result += `<mark>${esc(match[0])}</mark>`;
    last = match.index + match[0].length;
  }
  return result + esc(text.slice(last));
}

function searchSkeleton() {
  return `<div class="sk sk-line sk-lead"></div><div class="sk sk-line sk-lead short"></div>
    ${'<div class="sk sk-line sk-row"></div>'.repeat(6)}`;
}

async function renderSearch(query, token) {
  const q = query.get("q") ?? "";
  searchInput.value = q;
  setDocumentTitle(q ? `Buscar «${q}»` : "Buscar");
  main.innerHTML = `<div class="wrap"><div class="search-page">
    <h1>${q ? `Resultados para «${esc(q)}»` : "Buscar"}</h1>
    <div class="search-results" aria-busy="true"></div>
  </div></div>`;
  const container = main.querySelector(".search-results");

  if (!q.trim()) {
    container.removeAttribute("aria-busy");
    container.innerHTML =
      '<div class="empty"><p>Escribe algo en la caja de búsqueda.</p></div>';
    return;
  }

  const cancelSkeleton = delayedSkeleton(container, token, searchSkeleton());
  try {
    const data = await api.search(q);
    cancelSkeleton();
    if (!isCurrent(token)) return;
    container.removeAttribute("aria-busy");
    const items = data.items ?? [];
    if (items.length === 0) {
      container.innerHTML = `<div class="empty"><p>Ningún titular contiene «${esc(q)}».</p></div>`;
      return;
    }
    container.innerHTML = `<p class="meta">${items.length} titulares</p><ol class="search-list">${items
      .map((article) => {
        const when = article.published_at || article.first_seen;
        return `<li>
          <span class="label">${esc(bylineText(article.source_name, article.author))}</span>
          <a class="row-link" href="${esc(article.url)}" target="_blank" rel="noopener" data-open="${article.id}">${highlightHtml(article.title, q)}${externalHint()}</a>
          <p class="meta">${timeHtml(when)}${
            article.topic_label ? ` · ${esc(article.topic_label)}` : ""
          }${
            article.story_id !== null && article.story_id !== undefined
              ? ` · <a class="text-link" href="#/historia/${article.story_id}">Ver historia</a>`
              : ""
          }</p>
        </li>`;
      })
      .join("")}</ol>`;
  } catch (error) {
    cancelSkeleton();
    if (!isCurrent(token)) return;
    container.removeAttribute("aria-busy");
    showError(container, "No se pudo buscar", apiMessage(error), {
      retry: () => route(),
    });
  }
}

/* ---------- periódicos ---------- */

function sourceIsSports(source) {
  return source.category === "deportes";
}

function setPapersOpen(open, { persist = true, restoreFocus = false, load = true } = {}) {
  state.papersOpen = open;
  const desktop = isDesktop();
  papersPanel.hidden = !open;
  papersBackdrop.hidden = !(open && !desktop);
  layout.classList.toggle("has-papers", open && desktop);
  document.body.classList.toggle("papers-open", open && !desktop);
  if (persist) {
    try {
      localStorage.setItem(PAPERS_STORAGE_KEY, open ? "open" : "closed");
    } catch {
      /* Sin almacenamiento, el estado solo dura la sesión. */
    }
  }
  syncPapersToggle();
  if (open && load) {
    loadPapers();
    renderPapers();
  }
  if (open && !desktop) papersPanel.querySelector("#papers-close")?.focus();
  if (!open && restoreFocus) document.getElementById("papers-toggle")?.focus();
}

function setPapersHtml(html) {
  const restoreCloseFocus =
    !isDesktop() && document.activeElement?.id === "papers-close";
  papersPanel.innerHTML = html;
  if (restoreCloseFocus) papersPanel.querySelector("#papers-close")?.focus();
}

function papersHeaderHtml() {
  return `<div class="papers-head">
    <h2>Periódicos</h2>
    <button type="button" class="papers-close" id="papers-close" aria-label="Cerrar periódicos">×</button>
  </div>`;
}

async function loadPapers({ force = false } = {}) {
  if (state.papersLoading) return;
  if (state.papersSources && !force) return;
  state.papersLoading = true;
  if (state.papersOpen) renderPapers();
  try {
    const sources = await api.sources();
    state.papersSources = sources.items ?? [];
    state.papersLoading = false;
    if (state.papersOpen) renderPapers();
  } catch (error) {
    state.papersLoading = false;
    if (state.papersOpen) renderPapersError(error);
  }
}

function papersRow(source, lastOk, activeId) {
  const active = source.id === activeId;
  const excluded = isExcludedFromFeed(source);
  return `<li><a class="paper-row${active ? " is-active" : ""}${excluded ? " is-excluded" : ""}" href="#/p/${encodeURIComponent(source.id)}"${
    active ? ' aria-current="page"' : ""
  }>
    <span class="paper-name">${esc(source.name)}${excluded ? ' <span class="visually-hidden">(no está en tu portada)</span>' : ""}</span>
    <span class="paper-time">${lastOk ? timeHtml(lastOk) : ""}</span>
  </a></li>`;
}

function renderPapers() {
  if (!state.papersOpen) return;
  if (state.papersLoading && !state.papersSources) {
    setPapersHtml(`${papersHeaderHtml()}
      ${'<div class="sk sk-line sk-row"></div>'.repeat(6)}`);
    return;
  }
  if (!state.papersSources) return;
  const activeId = currentPaperId();
  const enabled = state.papersSources.filter((source) => source.enabled);
  const general = enabled.filter((source) => !sourceIsSports(source));
  const sports = enabled.filter(sourceIsSports);
  const group = (label, list) => {
    if (list.length === 0) return "";
    return `<p class="papers-group">${label}</p>
      <ul class="paper-list-nav">${list
        .map((source) => papersRow(source, null, activeId))
        .join("")}</ul>`;
  };
  setPapersHtml(`${papersHeaderHtml()}
    ${group("Generales", general)}
    ${group("Deportes", sports)}
    ${enabled.length === 0 ? '<p class="meta">No hay periódicos activos.</p>' : ""}`);
}

function renderPapersError(error) {
  setPapersHtml(`${papersHeaderHtml()}
    <div class="alert" role="alert">
      <p class="alert-title">No se pudieron cargar los periódicos</p>
      <p>${esc(apiMessage(error))}</p>
      <button type="button" class="btn btn-secondary" data-papers-retry>Reintentar</button>
    </div>`);
}

function setupPapers() {
  papersBackdrop.addEventListener("click", () => setPapersOpen(false, { restoreFocus: true }));
  papersPanel.addEventListener("click", (event) => {
    if (event.target.closest("#papers-close")) {
      setPapersOpen(false, { restoreFocus: true });
      return;
    }
    if (event.target.closest("[data-papers-retry]")) {
      loadPapers({ force: true });
      return;
    }
    if (event.target.closest(".paper-row") && !isDesktop()) {
      setPapersOpen(false, { persist: false });
    }
  });
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || !state.papersOpen || isDesktop()) return;
    if (document.querySelector("dialog[open]")) return;
    event.preventDefault();
    setPapersOpen(false, { restoreFocus: true });
  });
  matchMedia(DESKTOP_QUERY).addEventListener?.("change", (event) => {
    if (!event.matches) setPapersOpen(false, { persist: false, load: false });
    else setPapersOpen(state.papersOpen, { persist: false, load: false });
  });
}

/* ---------- lector de portada de un medio ---------- */

function paperSkeleton() {
  return `<div class="sk sk-line sk-lead"></div>
    <div class="sk sk-line sk-lead short"></div>
    ${'<div class="sk sk-line sk-row"></div>'.repeat(5)}`;
}

async function storyChipMap(items) {
  const ids = [
    ...new Set(
      items
        .map((article) => article.story_id)
        .filter((id) => id !== null && id !== undefined),
    ),
  ];
  const map = new Map();
  await Promise.all(
    ids.map(async (id) => {
      try {
        const story = await api.story(id);
        const articles = Array.isArray(story.articles) ? story.articles : [];
        const sources = new Set(articles.map((article) => article.source_id));
        const count = articles.length || story.n_sources || 0;
        if (count >= 2 && sources.size >= 2) {
          const names = [...new Set(articles.map((article) => article.source_name).filter(Boolean))];
          map.set(id, { count, names });
        }
      } catch (error) {
        console.warn(`No se pudo leer la historia ${id}; se omite su chip`, error);
      }
    }),
  );
  return map;
}

function paperChipSlot(article) {
  if (article.story_id === null || article.story_id === undefined) return "";
  return `<p class="paper-chip" data-chip-article="${article.id}" hidden></p>`;
}

function paperChipHtml(article, chips) {
  const info = chips.get(article.story_id);
  if (!info) return "";
  return `<a class="chip" href="#/historia/${article.story_id}" data-expand="${article.id}" title="${esc(info.names.join(", "))}">${info.count} medios<span class="visually-hidden"> — comparar titulares</span></a>`;
}

function fillPaperChips(container, items, chips) {
  for (const article of items) {
    const html = paperChipHtml(article, chips);
    if (!html) continue;
    const slot = container.querySelector(`[data-chip-article="${article.id}"]`);
    if (!slot) continue;
    slot.innerHTML = html;
    slot.hidden = false;
  }
}

function paperByline(article) {
  return `<p class="paper-byline">${bylineHtml(article)}</p>`;
}

function paperLead(article) {
  return `<article class="paper-item paper-lead" data-article="${article.id}">
    ${
      article.image
        ? `<a class="paper-lead-image" href="${esc(article.url)}" target="_blank" rel="noopener" tabindex="-1" aria-hidden="true"><img src="${esc(article.image)}" alt="" loading="lazy" referrerpolicy="no-referrer"></a>`
        : ""
    }
    <h2 class="paper-lead-title"><a href="${esc(article.url)}" target="_blank" rel="noopener" data-open="${article.id}">${esc(article.title)}${externalHint()}</a></h2>
    ${article.summary ? `<p class="paper-lead-sum">${esc(article.summary)}</p>` : ""}
    ${paperByline(article)}
    ${paperChipSlot(article)}
  </article>`;
}

function paperCard(article) {
  return `<article class="paper-item paper-card" data-article="${article.id}">
    <div class="paper-card-body">
      <h3 class="paper-card-title"><a href="${esc(article.url)}" target="_blank" rel="noopener" data-open="${article.id}">${esc(article.title)}${externalHint()}</a></h3>
      ${article.summary ? `<p class="paper-card-sum">${esc(article.summary)}</p>` : ""}
      ${paperByline(article)}
      ${paperChipSlot(article)}
    </div>
    ${
      article.image
        ? `<a class="paper-thumb" href="${esc(article.url)}" target="_blank" rel="noopener" tabindex="-1" aria-hidden="true"><img src="${esc(article.image)}" alt="" width="96" height="64" loading="lazy" referrerpolicy="no-referrer"></a>`
        : ""
    }
  </article>`;
}

function paperCompact(article) {
  return `<article class="paper-item paper-row-item" data-article="${article.id}">
    <h3 class="paper-row-title"><a href="${esc(article.url)}" target="_blank" rel="noopener" data-open="${article.id}">${esc(article.title)}${externalHint()}</a></h3>
    ${paperByline(article)}
    ${paperChipSlot(article)}
  </article>`;
}

function paperFrontBody(items) {
  const hasPosition = (article) =>
    article.position !== null && article.position !== undefined;
  const positioned = items.filter(hasPosition);
  const unpositioned = items.filter((article) => !hasPosition(article));
  const leadIndex = (() => {
    const levelOne = positioned.findIndex((article) => article.heading_level === 1);
    if (levelOne !== -1) return levelOne;
    return positioned.length > 0 ? 0 : -1;
  })();

  let body = "";
  if (positioned.length > 0) {
    const lead = leadIndex >= 0 ? positioned[leadIndex] : null;
    const rest = positioned.filter((_, index) => index !== leadIndex);
    body += lead ? paperLead(lead) : "";
    body += rest
      .map((article) =>
        article.heading_level === 1 || article.heading_level === 2
          ? paperCard(article)
          : paperCompact(article),
      )
      .join("");
  }
  if (unpositioned.length > 0) {
    body += '<h2 class="paper-separator">También en su RSS</h2>';
    body += unpositioned.map((article) => paperCompact(article)).join("");
  }
  return body;
}

function paperFrontHtml(data) {
  const source = data.source ?? {};
  const items = Array.isArray(data.items) ? data.items : [];

  const header = `<h1 class="paper-title">${esc(source.name ?? "")}</h1>
    ${
      data.fetched_at
        ? `<p class="paper-meta">Portada de las ${formatClock(data.fetched_at)} · ${esc(relativeTime(data.fetched_at, Date.now()))}</p>`
        : ""
    }
    ${
      source.home_url
        ? `<a class="text-link paper-home" href="${esc(source.home_url)}" target="_blank" rel="noopener">Abrir la web del medio ↗${externalHint()}</a>`
        : ""
    }`;

  if (items.length === 0) {
    return `${header}<div class="empty"><p>Aún no hay ninguna portada recogida de este medio</p></div>`;
  }
  return `${header}<div class="paper-list">${paperFrontBody(items)}</div>`;
}

async function renderPaperFront(id, token) {
  setDocumentTitle("Portada");
  main.innerHTML = `<div class="wrap"><div class="paper-front" aria-busy="true"></div></div>`;
  const container = main.querySelector(".paper-front");
  const cancelSkeleton = delayedSkeleton(container, token, paperSkeleton());
  try {
    const data = await api.sourceFront(id);
    cancelSkeleton();
    if (!isCurrent(token)) return;
    const items = Array.isArray(data.items) ? data.items : [];
    setDocumentTitle(data.source?.name || "Portada");
    container.removeAttribute("aria-busy");
    container.innerHTML = paperFrontHtml(data);
    observeStories(container);
    if (items.length > 0) {
      storyChipMap(items).then((chips) => {
        if (isCurrent(token) && container.isConnected) fillPaperChips(container, items, chips);
      });
    }
  } catch (error) {
    cancelSkeleton();
    if (!isCurrent(token)) return;
    container.removeAttribute("aria-busy");
    showError(container, "No se pudo cargar la portada del medio", apiMessage(error), {
      retry: () => route(),
    });
  }
}

/* ---------- opinión ---------- */

function opinionSkeleton() {
  return '<div class="sk sk-line sk-row"></div>'.repeat(6);
}

function opinionSignature(article) {
  return (
    String(article.author ?? "").trim() ||
    String(article.source_name ?? "").trim()
  );
}

function opinionMeta(article) {
  const source = String(article.source_name ?? "").trim();
  const when = article.first_seen || article.published_at;
  const relative = relativeTime(when, Date.now());
  return [source, relative].filter(Boolean).join(" · ");
}

function opinionItemHtml(article) {
  const signature = opinionSignature(article);
  const meta = opinionMeta(article);
  return `<article class="opinion-item">
    ${
      signature
        ? `<p class="opinion-signature">${esc(signature)}</p>`
        : ""
    }
    <h2 class="opinion-title"><a href="${esc(article.url)}" target="_blank" rel="noopener" data-open="${article.id}">${esc(article.title)}${externalHint()}</a></h2>
    ${meta ? `<p class="opinion-meta">${esc(meta)}</p>` : ""}
    ${
      article.summary
        ? `<p class="opinion-summary">${esc(article.summary)}</p>`
        : ""
    }
  </article>`;
}

async function renderOpinion(token) {
  setDocumentTitle("Opinión");
  main.innerHTML = `<div class="wrap"><div class="opinion">
    <div class="title-row"><h1>Opinión</h1></div>
    <div class="opinion-list" aria-busy="true"></div>
  </div></div>`;
  const container = main.querySelector(".opinion-list");
  const cancelSkeleton = delayedSkeleton(container, token, opinionSkeleton());
  try {
    const data = await api.opinion();
    cancelSkeleton();
    if (!isCurrent(token)) return;
    container.removeAttribute("aria-busy");
    const items = data.items ?? [];
    if (items.length === 0) {
      container.innerHTML =
        '<div class="empty"><p>Todavía no hay artículos de opinión.</p></div>';
      return;
    }
    container.innerHTML = items.map(opinionItemHtml).join("");
  } catch (error) {
    cancelSkeleton();
    if (!isCurrent(token)) return;
    container.removeAttribute("aria-busy");
    showError(container, "No se pudo cargar la opinión", apiMessage(error), {
      retry: () => route(),
    });
  }
}

/* ---------- archivo de portadas ---------- */

function archiveSkeleton() {
  return `<div class="sk sk-line sk-lead"></div>
    ${'<div class="sk sk-line sk-row"></div>'.repeat(6)}`;
}

const WEEKDAYS = ["L", "M", "X", "J", "V", "S", "D"];

function calendarHtml(year, month, daysByKey, selectedKey, bounds) {
  const todayKey = archiveDayKey(new Date().toISOString());
  const prev = shiftMonth(year, month, -1);
  const next = shiftMonth(year, month, 1);
  const canPrev = prev.year * 12 + prev.month >= bounds.min;
  const canNext = next.year * 12 + next.month <= bounds.max;
  const rows = monthGrid(year, month)
    .map(
      (week) => `<tr>${week
        .map((cell) => {
          if (!cell) return "<td></td>";
          const classes = ["calendar-day"];
          if (cell.key === todayKey) classes.push("is-today");
          const entry = daysByKey.get(cell.key);
          if (!entry) {
            return `<td><span class="${classes.join(" ")}">${cell.day}</span></td>`;
          }
          classes.push("has-snapshots");
          if (entry.hasDigest) classes.push("has-digest");
          const selected = cell.key === selectedKey;
          return `<td><button type="button" class="${classes.join(" ")}" data-day="${cell.key}" aria-pressed="${selected}">${cell.day}</button></td>`;
        })
        .join("")}</tr>`,
    )
    .join("");
  return `<div class="calendar-head">
      <button type="button" class="calendar-nav" data-month="-1" aria-label="Mes anterior"${canPrev ? "" : " disabled"}>‹</button>
      <h2>${esc(monthLabel(year, month))}</h2>
      <button type="button" class="calendar-nav" data-month="1" aria-label="Mes siguiente"${canNext ? "" : " disabled"}>›</button>
    </div>
    <table class="calendar-grid">
      <thead><tr>${WEEKDAYS.map((day) => `<th scope="col">${day}</th>`).join("")}</tr></thead>
      <tbody>${rows}</tbody>
    </table>`;
}

function archiveDayHtml(day) {
  if (!day) return "";
  const digestLink = day.hasDigest
    ? `<p class="archive-digest-link"><a class="text-link" href="#/archivo/resumen/${encodeURIComponent(day.key)}">Resumen del día</a></p>`
    : "";
  const byLabel = new Map(day.items.map((item) => [archiveTimeLabel(item.slot), item]));
  const slots = day.items.length === 0
    ? '<p class="meta">Sin fotos de portada ese día</p>'
    : `<ol class="archive-slots">${SNAPSHOT_LABELS.map((label) => {
        const item = byLabel.get(label);
        return item
          ? `<li><a class="archive-slot" href="#/archivo/${item.id}">${esc(label)}</a></li>`
          : `<li><span class="archive-slot is-missing" title="Sin foto a esta hora">${esc(label)}</span></li>`;
      }).join("")}</ol>`;
  return `<h2>${esc(day.label)}</h2>${digestLink}${slots}`;
}

async function renderArchive(token) {
  setDocumentTitle("Archivo");
  main.innerHTML = `<div class="wrap"><div class="archive" aria-busy="true">
    <h1>Archivo</h1>
    <div class="archive-content"></div>
  </div></div>`;
  const container = main.querySelector(".archive-content");
  const cancelSkeleton = delayedSkeleton(container, token, archiveSkeleton());
  try {
    const [data, digestData] = await Promise.all([api.archive(), api.digests()]);
    cancelSkeleton();
    if (!isCurrent(token)) return;
    main.querySelector(".archive").removeAttribute("aria-busy");
    const days = archiveCalendarDays(data.items ?? [], digestData.items ?? []);
    if (days.length === 0) {
      container.innerHTML = `<div class="empty"><p>Todavía no hay fotos ni resúmenes. La primera foto se hará a las ${nextSnapshotHour()}.</p></div>`;
      return;
    }
    const daysByKey = new Map(days.map((day) => [day.key, day]));
    const newest = monthOfKey(days[0].key);
    const oldest = monthOfKey(days[days.length - 1].key);
    const bounds = {
      min: oldest.year * 12 + oldest.month,
      max: newest.year * 12 + newest.month,
    };
    const requested = parseRoute().query.get("dia");
    let selectedKey = requested && daysByKey.has(requested) ? requested : days[0].key;
    let shown = { ...monthOfKey(selectedKey) };

    container.innerHTML = `<div class="archive-layout">
      <div class="calendar"></div>
      <section class="archive-detail" aria-live="polite"></section>
    </div>`;
    const calendar = container.querySelector(".calendar");
    const detail = container.querySelector(".archive-detail");
    const paint = () => {
      calendar.innerHTML = calendarHtml(shown.year, shown.month, daysByKey, selectedKey, bounds);
      detail.innerHTML = archiveDayHtml(daysByKey.get(selectedKey));
    };
    calendar.addEventListener("click", (event) => {
      const dayButton = event.target.closest("[data-day]");
      const navButton = event.target.closest("[data-month]");
      if (dayButton) selectedKey = dayButton.dataset.day;
      else if (navButton && !navButton.disabled) shown = shiftMonth(shown.year, shown.month, Number(navButton.dataset.month));
      else return;
      paint();
    });
    paint();
  } catch (error) {
    cancelSkeleton();
    if (!isCurrent(token)) return;
    main.querySelector(".archive").removeAttribute("aria-busy");
    showError(container, "No se pudo cargar el archivo", apiMessage(error), {
      retry: () => route(),
    });
  }
}

async function renderArchiveDigest(day, token) {
  const label = digestDayLabel(day);
  await renderDigestView({
    token,
    title: label ? `Resumen del ${label}` : "Resumen",
    backHref: `#/archivo?dia=${encodeURIComponent(day)}`,
    missingText: "No hay resumen de ese día.",
    load: () => api.digestForDay(day),
  });
}

async function renderArchiveSnapshot(id, token) {
  setDocumentTitle("Archivo");
  main.innerHTML = `<div class="wrap"><div class="archive" aria-busy="true"></div></div>`;
  const container = main.querySelector(".archive");
  const cancelSkeleton = delayedSkeleton(container, token, archiveSkeleton());
  try {
    const [snapshot, sourcesData] = await Promise.all([
      api.archiveSnapshot(id),
      api.sources(),
    ]);
    cancelSkeleton();
    if (!isCurrent(token)) return;
    container.removeAttribute("aria-busy");
    const items = Array.isArray(snapshot.items) ? snapshot.items : [];
    const sources = (sourcesData.items ?? []).filter((source) => source.enabled);
    const when = `${esc(archiveDateLabel(snapshot.slot))}, ${esc(archiveTimeLabel(snapshot.slot))}`;
    const takenAt = new Date(snapshot.taken_at).getTime();
    const referenceMs = Number.isNaN(takenAt) ? Date.now() : takenAt;
    const papers = sources
      .map(
        (source) =>
          `<a class="archive-paper" href="#/archivo/${snapshot.id}/p/${encodeURIComponent(source.id)}">${esc(source.name)}</a>`,
      )
      .join("");
    const stories =
      items.length === 0
        ? '<div class="empty"><p>No hay historias en esta foto.</p></div>'
        : `<div class="feed">${renderOpening(items[0], referenceMs)}${renderCells(items.slice(1), referenceMs)}</div>`;
    rememberStories(items);
    container.innerHTML = `<a class="text-link back" href="#/archivo">← Archivo</a>
      <h1>Portada del ${when}</h1>
      <nav class="archive-papers" aria-label="Periódicos de esta foto">${papers}</nav>
      ${stories}`;
  } catch (error) {
    cancelSkeleton();
    if (!isCurrent(token)) return;
    container.removeAttribute("aria-busy");
    if (error instanceof ApiError && error.status === 404) {
      showError(container, "No se pudo cargar la foto", "Esta foto ya no existe.", {
        action: '<p><a class="text-link" href="#/archivo">Ir al Archivo</a></p>',
      });
    } else {
      showError(container, "No se pudo cargar la foto", apiMessage(error), {
        retry: () => route(),
      });
    }
  }
}

async function renderArchiveFront(id, sourceId, token) {
  setDocumentTitle("Archivo");
  main.innerHTML = `<div class="wrap"><div class="paper-front" aria-busy="true"></div></div>`;
  const container = main.querySelector(".paper-front");
  const cancelSkeleton = delayedSkeleton(container, token, paperSkeleton());
  try {
    const snapshot = await api.archiveSnapshot(id);
    const data = await api.sourceFront(sourceId, snapshot.taken_at);
    cancelSkeleton();
    if (!isCurrent(token)) return;
    container.removeAttribute("aria-busy");
    const source = data.source ?? {};
    const items = Array.isArray(data.items) ? data.items : [];
    const day = esc(archiveDateLabel(snapshot.slot));
    const time = esc(archiveTimeLabel(snapshot.slot));
    const header = `<a class="text-link back" href="#/archivo/${snapshot.id}">← Portada del ${time}</a>
      <h1 class="paper-title">${esc(source.name ?? "")}, ${day} ${time}</h1>`;
    if (items.length === 0) {
      container.innerHTML = `${header}<div class="empty"><p>No hay portada guardada de ${esc(
        source.name ?? sourceId,
      )} para ese momento.</p></div>`;
    } else {
      container.innerHTML = `${header}<div class="paper-list">${paperFrontBody(items)}</div>`;
      storyChipMap(items).then((chips) => {
        if (isCurrent(token) && container.isConnected) {
          fillPaperChips(container, items, chips);
        }
      });
    }
    setDocumentTitle(source.name ? `${source.name} · Archivo` : "Archivo");
  } catch (error) {
    cancelSkeleton();
    if (!isCurrent(token)) return;
    container.removeAttribute("aria-busy");
    showError(container, "No se pudo cargar la portada guardada", apiMessage(error), {
      retry: () => route(),
    });
  }
}

/* ---------- resumen del día ---------- */

function digestSkeleton() {
  return '<div class="sk sk-line sk-prose"></div>'.repeat(8);
}

function digestMeta(digest) {
  if (!digest) return "";
  const day = new Date(`${digest.day}T12:00:00Z`);
  const dayText = new Intl.DateTimeFormat("es-ES", {
    weekday: "long",
    day: "numeric",
    month: "long",
  }).format(day);
  const created = new Date(digest.created_at);
  const time = Number.isNaN(created.getTime())
    ? ""
    : ` · generado a las ${new Intl.DateTimeFormat("es-ES", {
        hour: "2-digit",
        minute: "2-digit",
      }).format(created)}`;
  return `${dayText}${time}`;
}

function digestCountLabel(count) {
  return count === 1 ? "1 medio" : `${count} medios`;
}

/** Texto de la viñeta con «N medios» discreto; al pasar, la lista periódico – titular. */
function digestLineHtml(item) {
  if (item.sources.length === 0) return `<p class="digest-text">${esc(item.text)}</p>`;
  const lines = item.sources
    .map((source) => `<p><strong>${esc(source.name)}</strong>${source.title ? ` – ${esc(source.title)}` : ""}</p>`)
    .join("");
  return `<div class="why-wrap">
    <p class="digest-text">${esc(item.text)}</p>
    <p class="digest-count-line"><span class="why-cover digest-count" tabindex="0" aria-expanded="false">${digestCountLabel(item.sources.length)}</span></p>
    <div class="why-tip" role="tooltip">${lines}</div>
  </div>`;
}

function digestArticlesHtml(sources) {
  const withTitle = sources.filter((source) => source.title && source.url);
  if (withTitle.length === 0) return "";
  return `<ul class="digest-articles">${withTitle
    .map(
      (source) => `<li>
        <span class="digest-article-source">${esc(source.name)}</span>
        <a href="${esc(source.url)}" target="_blank" rel="noopener">${esc(source.title)}${externalHint()}</a>
        ${source.summary ? `<p class="digest-article-summary">${esc(source.summary)}</p>` : ""}
      </li>`,
    )
    .join("")}</ul>`;
}

function digestBody(digest, mode) {
  if (!digest) return "";
  let number = 0;
  return digestSections(digest)
    .map((section) => {
      const title = section.title ? `<h2 class="digest-section">${esc(section.title)}</h2>` : "";
      const items = section.items
        .map((item) => {
          number += 1;
          return `<li class="digest-item">
            <span class="digest-num" aria-hidden="true">${String(number).padStart(2, "0")}</span>
            <div class="digest-item-body">
              ${digestLineHtml(item)}
              ${mode === "medium" ? digestArticlesHtml(item.sources) : ""}
            </div>
          </li>`;
        })
        .join("");
      return `${title}<ol class="digest-items">${items}</ol>`;
    })
    .join("");
}

function readDigestMode() {
  try {
    return localStorage.getItem(DIGEST_VIEW_KEY) === "medium" ? "medium" : "short";
  } catch {
    return "short";
  }
}

function writeDigestMode(mode) {
  try {
    localStorage.setItem(DIGEST_VIEW_KEY, mode);
  } catch {
    /* Sin almacenamiento, la elección dura la sesión. */
  }
}

async function renderDigestView({ token, title, backHref = null, missingText, load }) {
  setDocumentTitle(title);
  main.innerHTML = `<div class="wrap"><div class="digest">
    ${backHref ? `<a class="text-link back" href="${esc(backHref)}">← Archivo</a>` : ""}
    <div class="title-row"><h1>${esc(title)}</h1></div>
    <div class="digest-bar">
      <p class="digest-meta meta"></p>
      <div class="digest-switch" role="group" aria-label="Extensión del resumen">
        <button type="button" class="digest-mode" data-digest-mode="short" aria-pressed="true">Corto</button>
        <button type="button" class="digest-mode" data-digest-mode="medium" aria-pressed="false" disabled title="Disponible desde el próximo resumen">Medio</button>
      </div>
    </div>
    <div class="digest-content" aria-busy="true"></div>
  </div></div>`;
  const content = main.querySelector(".digest-content");
  const metaLine = main.querySelector(".digest-meta");
  const shortButton = main.querySelector('[data-digest-mode="short"]');
  const mediumButton = main.querySelector('[data-digest-mode="medium"]');
  const cancelSkeleton = delayedSkeleton(content, token, digestSkeleton());

  let digest = null;
  let mode = readDigestMode();

  function applyMode() {
    const canMedium = Boolean(digest && Array.isArray(digest.detail));
    if (mode === "medium" && !canMedium) mode = "short";
    shortButton.setAttribute("aria-pressed", mode === "short" ? "true" : "false");
    mediumButton.setAttribute("aria-pressed", mode === "medium" ? "true" : "false");
    mediumButton.disabled = !canMedium;
    mediumButton.title = canMedium
      ? ""
      : "Disponible desde el próximo resumen";
    content.innerHTML = digestBody(digest, mode);
  }

  function chooseMode(next) {
    mode = next;
    writeDigestMode(mode);
    applyMode();
  }

  shortButton.addEventListener("click", () => chooseMode("short"));
  mediumButton.addEventListener("click", () => chooseMode("medium"));

  try {
    digest = await load();
    cancelSkeleton();
    if (!isCurrent(token)) return;
    content.removeAttribute("aria-busy");
    metaLine.textContent = digestMeta(digest);
    applyMode();
  } catch (error) {
    cancelSkeleton();
    if (!isCurrent(token)) return;
    content.removeAttribute("aria-busy");
    if (error instanceof ApiError && error.status === 404) {
      content.innerHTML = `<div class="empty"><p>${esc(missingText)}</p></div>`;
    } else {
      showError(content, "No se pudo cargar el resumen", apiMessage(error), {
        retry: () => route(),
      });
    }
  }
}

async function renderDigest(token) {
  await renderDigestView({
    token,
    title: "Resumen del día",
    missingText: "El resumen de hoy se publica a las 7:00.",
    load: () => api.digest(),
  });
}

/* ---------- ajustes ---------- */

function fieldErrorAnchor(input) {
  return input.closest(".password-field, .field-inline") ?? input;
}

function setFieldError(input, message) {
  clearFieldError(input);
  const error = document.createElement("p");
  error.className = "field-error";
  error.id = `error-${input.id}`;
  error.innerHTML = `<span class="visually-hidden">Error: </span>${esc(message)}`;
  input.setAttribute("aria-invalid", "true");
  const described = input.getAttribute("aria-describedby");
  input.dataset.originalDescribedby = described ?? "";
  input.setAttribute(
    "aria-describedby",
    [error.id, ...(described ? described.split(/\s+/).filter(Boolean) : [])].join(" "),
  );
  fieldErrorAnchor(input).insertAdjacentElement("afterend", error);
  return error;
}

function clearFieldError(input) {
  const anchor = fieldErrorAnchor(input);
  const existing = anchor.parentElement?.querySelector(`#error-${input.id}`);
  if (!existing) return;
  existing.remove();
  input.removeAttribute("aria-invalid");
  const original = input.dataset.originalDescribedby;
  delete input.dataset.originalDescribedby;
  if (original) input.setAttribute("aria-describedby", original);
  else input.removeAttribute("aria-describedby");
}

function showSaved(section, text = "Guardado") {
  const status = section.querySelector(".save-status");
  if (!status) return;
  status.textContent = text;
  setTimeout(() => {
    status.textContent = "";
  }, 3000);
}

function sectionError(section, message) {
  let block = section.querySelector(".section-error");
  if (!block) {
    block = document.createElement("p");
    block.className = "section-error";
    block.setAttribute("role", "alert");
  }
  block.textContent = message;
  block.hidden = false;
  const foot = section.querySelector(".section-foot");
  if (foot) foot.before(block);
  else if (!block.isConnected) section.appendChild(block);
}

function clearSectionError(section) {
  const block = section.querySelector(".section-error");
  if (!block) return;
  block.textContent = "";
  block.hidden = true;
}

function settingsSkeleton() {
  return `<div class="sk sk-line sk-lead"></div>${'<div class="sk sk-line sk-section"></div>'.repeat(5)}`;
}

function weightsSection(weights) {
  const rows = [
    ["interest", "Interés personal"],
    ["editorial", "Importancia en portadas"],
    ["freshness", "Frescura"],
  ];
  const sum =
    Number(weights.interest) + Number(weights.editorial) + Number(weights.freshness);
  return rows
    .map(([key, label]) => {
      const value = Number(weights[key]) || 0;
      const percent = sum > 0 ? Math.round((value / sum) * 100) : 0;
      return `<div class="setting-row">
        <div class="setting-text">
          <label class="setting-label" for="weight-${key}">${label}</label>
        </div>
        <div class="setting-control">
          <div class="range-control">
            <input type="range" id="weight-${key}" data-weight="${key}" min="0" max="1" step="0.05" value="${value}">
            <output for="weight-${key}">${formatNumber(value)} <span class="range-percent">(${percent} %)</span></output>
          </div>
        </div>
      </div>`;
    })
    .join("");
}

function sourceRow(source) {
  const cadence = source.cadence_min == null ? "" : source.cadence_min;
  return `<div class="source-row${source.enabled ? "" : " is-disabled"}" data-source-id="${esc(source.id)}">
    <div class="source-id">
      <span class="source-name">${esc(source.name)}</span>
      <span class="source-category">${esc(source.category)}</span>
    </div>
    <label class="switch">
      <input type="checkbox" role="switch" data-source-toggle${source.enabled ? " checked" : ""} aria-label="Recoger ${esc(source.name)}">
      <span class="switch-track" aria-hidden="true"></span>
      <span class="switch-text" aria-hidden="true">Recoger</span>
    </label>
    <div class="source-cadence">
      <span class="source-cadence-text" aria-hidden="true">Cadencia propia</span>
      <div class="field-inline">
        <input type="number" id="source-cadence-${esc(source.id)}" inputmode="numeric" min="5" max="1440" placeholder="general" value="${cadence}" aria-label="Cadencia propia de ${esc(source.name)}, en minutos" data-source-cadence>
        <span class="unit">min</span>
      </div>
    </div>
    <div class="source-action">
      <button type="button" class="btn btn-danger-outline btn-sm" data-remove-source data-source-name="${esc(source.name)}" aria-label="Quitar ${esc(source.name)}">Quitar</button>
    </div>
  </div>`;
}

function sourceCategoryOptions(selected) {
  return SOURCE_CATEGORIES.map(
    (item) =>
      `<option value="${esc(item.value)}"${item.value === selected ? " selected" : ""}>${esc(item.label)}</option>`,
  ).join("");
}

function discoveryCardHtml(discovery) {
  const card = discoveryCard(discovery);
  const notes = card.notes.length
    ? `<div class="source-result-block">
        <h3>Cómo se leerá</h3>
        <ul class="source-notes">${card.notes.map((note) => `<li>${esc(note)}</li>`).join("")}</ul>
      </div>`
    : "";
  const sample = card.sample.length
    ? `<div class="source-result-block">
        <h3>Titulares que ha encontrado</h3>
        <ul class="source-sample">${card.sample.map((title) => `<li>${esc(title)}</li>`).join("")}</ul>
      </div>`
    : "";
  return `<form class="source-result" id="source-result-form" novalidate>
    <div class="source-result-fields">
      <div class="field">
        <label class="field-label" for="source-name">Nombre</label>
        <input type="text" id="source-name" autocomplete="off" value="${esc(card.name)}">
      </div>
      <div class="field">
        <label class="field-label" for="source-category">Categoría</label>
        <select id="source-category">${sourceCategoryOptions("general")}</select>
      </div>
    </div>
    ${notes}
    ${sample}
    <p class="section-error" role="alert" hidden></p>
    <div class="section-foot">
      <button type="button" class="btn btn-secondary" id="source-result-cancel">Cancelar</button>
      <button type="submit" class="btn btn-primary" id="source-result-add">Añadir periódico</button>
    </div>
  </form>`;
}

function sourceAddSectionHtml() {
  return `<section class="settings-section" id="source-add" aria-labelledby="h-source-add">
    <div class="section-head"><h2 id="h-source-add">Añadir periódico</h2></div>
    <form class="source-search" id="source-search-form" novalidate>
      <div class="setting-row">
        <div class="setting-text">
          <label class="setting-label" for="source-url">Dirección de la portada</label>
          <p class="setting-desc" id="source-url-desc">P. ej., elsaltodiario.com. Buscar tarda unos segundos: se descarga la portada y se prueban sus fuentes.</p>
        </div>
        <div class="setting-control">
          <input type="url" id="source-url" autocomplete="off" autocapitalize="none" spellcheck="false" placeholder="elsaltodiario.com" aria-describedby="source-url-desc">
          <div class="control-foot"><button type="submit" class="btn btn-secondary" id="source-search">Buscar</button></div>
        </div>
      </div>
      <p class="section-error" role="alert" hidden></p>
    </form>
    <div id="source-discovery" aria-live="polite"></div>
  </section>`;
}

function sourcesPageHtml(sources) {
  return `<h2 class="admin-title" tabindex="-1">Periódicos</h2>
    <p class="section-desc">Los cambios se guardan al momento. La cadencia propia sustituye a la general; vacía, usa la general.</p>
    ${sourceAddSectionHtml()}
    <div class="source-list">
      <div class="source-head" aria-hidden="true">
        <span>Medio</span><span>Recoger</span><span>Cadencia propia</span><span>Acción</span>
      </div>
      ${sources.map(sourceRow).join("")}
    </div>`;
}

function customViewRow(view) {
  return `<div class="list-row" data-view-key="${esc(view.key)}">
    <div>
      <p class="list-row-name">${esc(view.name)}</p>
      <p class="list-row-desc">${esc(view.description)}</p>
    </div>
    <button type="button" class="btn btn-danger-outline btn-sm" data-delete-view="${esc(view.key)}" data-view-name="${esc(view.name)}">Borrar</button>
  </div>`;
}

function interestSection(interest) {
  const weights = interest.weights ?? [];
  const updated = interest.updated_at
    ? `Actualizado ${timeHtml(interest.updated_at)}`
    : "Sin actualizar";
  const head = `<div class="section-head">
    <h2 id="h-interest">Lo que he aprendido</h2>
    <p class="section-desc">${updated}</p>
  </div>`;
  if (weights.length === 0) {
    return `<section class="settings-section" id="section-interest" aria-labelledby="h-interest">
      ${head}
      <p class="empty-inline">Aún no hay datos: lee unas cuantas noticias y vuelve más tarde.</p>
    </section>`;
  }
  const max = Math.max(...weights.map((item) => Math.abs(Number(item.value) || 0)), 1);
  return `<section class="settings-section" id="section-interest" aria-labelledby="h-interest">
    ${head}
    <div class="interest-list">${weights
      .map((item) => {
        const value = Number(item.value) || 0;
        const half = (Math.abs(value) / max) * 50;
        return `<div class="interest-row">
          <span class="interest-label">${esc(item.label)}</span>
          <span class="bar"><span class="bar-fill ${value < 0 ? "negative" : "positive"}" style="width:${half}%"></span></span>
          <span class="interest-value">${signedNumber(value)}</span>
        </div>`;
      })
      .join("")}</div>
  </section>`;
}

function settingsHead(activeTab) {
  const admin = Boolean(state.user?.is_admin);
  const tabs = admin
    ? `<nav class="settings-tabs" aria-label="Ajustes">
        <a href="#/ajustes"${activeTab === "usuario" ? ' aria-current="page"' : ""}>Usuario</a>
        <a href="#/admin"${activeTab === "admin" ? ' aria-current="page"' : ""}>Administración</a>
      </nav>`
    : "";
  return `<header class="settings-head"><h1>Ajustes</h1>${tabs}</header>`;
}

function adminNavHtml(pageKey) {
  const items = ADMIN_PAGES.map((item) =>
    item.key === pageKey
      ? `<li><a href="${item.path}" aria-current="page">${esc(item.label)}</a></li>`
      : `<li><a href="${item.path}">${esc(item.label)}</a></li>`,
  );
  return `<nav class="admin-nav" aria-label="Administración"><ul>${items.join("")}</ul></nav>`;
}

function adminPageShell(pageKey) {
  return `<div class="wrap"><div class="settings">
    ${settingsHead("admin")}
    <div class="admin-layout">
      ${adminNavHtml(pageKey)}
      <div class="admin-content" aria-busy="true"></div>
    </div>
  </div></div>`;
}

function syncAdminNav() {
  main
    .querySelector(".admin-nav [aria-current='page']")
    ?.scrollIntoView?.({ block: "nearest", inline: "nearest" });
  if (state.adminFocus) {
    state.adminFocus = false;
    main.querySelector(".admin-title")?.focus();
  }
}

async function renderAdmin(pageKey, token, load, paint, { errorTitle = "No se pudo cargar la página" } = {}) {
  main.innerHTML = adminPageShell(pageKey);
  const content = main.querySelector(".admin-content");
  const cancelSkeleton = delayedSkeleton(content, token, settingsSkeleton());
  try {
    const data = await load();
    cancelSkeleton();
    if (!isCurrent(token)) return;
    content.removeAttribute("aria-busy");
    paint(content, data, token);
    syncAdminNav();
  } catch (error) {
    cancelSkeleton();
    if (!isCurrent(token)) return;
    content.removeAttribute("aria-busy");
    showError(content, errorTitle, apiMessage(error), { retry: () => route() });
  }
}

function accountSettingsSection() {
  const user = state.user;
  if (!user) return "";
  return `<section class="settings-section" id="section-account" aria-labelledby="h-account">
    <div class="section-head"><h2 id="h-account">Cuenta</h2></div>
    <div class="setting-row">
      <div class="setting-text"><p class="setting-label">Usuario</p></div>
      <div class="setting-control"><p class="setting-value">${esc(user.username)}</p></div>
    </div>
    <div class="setting-row">
      <div class="setting-text"><p class="setting-label">Correo</p></div>
      <div class="setting-control"><p class="setting-value">${esc(user.email)}</p></div>
    </div>
    <div class="setting-row">
      <div class="setting-text">
        <p class="setting-label">Contraseña</p>
        <p class="setting-desc">Al menos 10 caracteres.</p>
      </div>
      <div class="setting-control">
        <form id="password-form" novalidate>
          <div class="field">
            <label class="field-label" for="password-current">Contraseña actual</label>
            <div class="password-field">
              <input type="password" id="password-current" autocomplete="current-password">
              <button type="button" class="password-toggle" aria-controls="password-current">Mostrar</button>
            </div>
          </div>
          <div class="field">
            <label class="field-label" for="password-new">Contraseña nueva</label>
            <div class="password-field">
              <input type="password" id="password-new" autocomplete="new-password">
              <button type="button" class="password-toggle" aria-controls="password-new">Mostrar</button>
            </div>
          </div>
          <div class="field">
            <label class="field-label" for="password-repeat">Repite la contraseña nueva</label>
            <input type="password" id="password-repeat" autocomplete="new-password">
          </div>
          <p class="form-error" id="password-error" role="alert" hidden></p>
          <div class="control-foot">
            <span class="save-status" role="status"></span>
            <button type="submit" class="btn btn-primary" id="save-password">Cambiar contraseña</button>
          </div>
        </form>
      </div>
    </div>
    <div class="setting-row">
      <div class="setting-text">
        <p class="setting-label">Sesión</p>
        <p class="setting-desc">Cierra la sesión en este navegador.</p>
      </div>
      <div class="setting-control">
        <div class="control-foot"><button type="button" class="btn btn-secondary" id="logout">Salir</button></div>
      </div>
    </div>
  </section>`;
}

function myPapersSectionHtml(sources, excluded) {
  if (sources === null) {
    return `<section class="settings-section" id="section-my-papers" aria-labelledby="h-my-papers">
      <div class="section-head"><h2 id="h-my-papers">Mis periódicos</h2></div>
      <div class="alert" role="alert"><p class="alert-title">No se pudieron cargar tus periódicos</p><p>${esc(excluded)}</p></div>
    </section>`;
  }
  const groups = myPapersGroups(sources, excluded);
  const list = groups
    .map(
      (group) => `<p class="papers-group">${group.label}</p>
        <div class="source-list">${group.items.map(myPaperRow).join("")}</div>`,
    )
    .join("");
  return `<section class="settings-section" id="section-my-papers" aria-labelledby="h-my-papers">
    <div class="section-head">
      <h2 id="h-my-papers">Mis periódicos</h2>
      <p class="section-desc">Los apagados no salen en tu portada, tus vistas, Opinión ni la búsqueda. Puedes seguir abriéndolos desde la columna de periódicos.</p>
    </div>
    ${list || '<p class="empty-inline">No hay periódicos activos.</p>'}
    <p class="section-error" role="alert" hidden></p>
  </section>`;
}

function myPaperRow(source) {
  return `<div class="source-row source-row-feed" data-source-id="${esc(source.id)}">
    <div class="source-id">
      <span class="source-name">${esc(source.name)}</span>
      <span class="source-category">${esc(source.category)}</span>
    </div>
    <label class="switch">
      <input type="checkbox" role="switch" data-feed-toggle${source.inFeed ? " checked" : ""} aria-label="En mi portada: ${esc(source.name)}">
      <span class="switch-track" aria-hidden="true"></span>
      <span class="switch-text" aria-hidden="true">En mi portada</span>
    </label>
  </div>`;
}

function wireMyPapers(container, excluded) {
  const section = container.querySelector("#section-my-papers");
  if (!section) return;
  const toggles = [...section.querySelectorAll("[data-feed-toggle]")];
  let current = Array.isArray(excluded) ? [...excluded] : [];

  toggles.forEach((checkbox) => {
    checkbox.addEventListener("change", async () => {
      const row = checkbox.closest(".source-row");
      const wanted = checkbox.checked;
      const next = toggleExclusion(current, row.dataset.sourceId, wanted);
      row.setAttribute("aria-busy", "true");
      toggles.forEach((input) => {
        input.disabled = true;
      });
      try {
        await api.saveMySources(next);
        current = next;
        clearSectionError(section);
        invalidateFeedCache();
      } catch (error) {
        checkbox.checked = !wanted;
        sectionError(section, apiMessage(error));
      } finally {
        toggles.forEach((input) => {
          input.disabled = false;
        });
        row.removeAttribute("aria-busy");
      }
    });
  });
}

function invalidateFeedCache() {
  state.feed = null;
  if (state.papersOpen) loadPapers({ force: true });
  else state.papersSources = null;
}

async function renderSettings(token) {
  setDocumentTitle("Ajustes");
  main.innerHTML = `<div class="wrap"><div class="settings" aria-busy="true">
    ${settingsHead("usuario")}
    <div class="settings-loading"></div>
  </div></div>`;
  const container = main.querySelector(".settings");
  const loading = main.querySelector(".settings-loading");
  const cancelSkeleton = delayedSkeleton(loading, token, settingsSkeleton());

  try {
    // «Mis periódicos» falla aparte: no tumba el resto de Ajustes.
    const papers = Promise.all([api.sources(), api.mySources()]).catch((error) => ({ error }));
    const [settings, interest, papersResult] = await Promise.all([
      api.settings(),
      api.interest(),
      papers,
    ]);
    const [sources, mine] = papersResult.error ? [null, null] : papersResult;
    cancelSkeleton();
    if (!isCurrent(token)) return;
    renderSettingsContent(
      container,
      settings,
      interest,
      papersResult.error ? null : sources.items ?? [],
      papersResult.error ? apiMessage(papersResult.error) : mine.excluded ?? [],
      token,
    );
  } catch (error) {
    cancelSkeleton();
    if (!isCurrent(token)) return;
    container.removeAttribute("aria-busy");
    container.innerHTML = `${settingsHead("usuario")}<div class="settings-error"></div>`;
    showError(container.querySelector(".settings-error"), "No se pudieron cargar los ajustes", apiMessage(error), {
      retry: () => route(),
    });
  }
}

function renderSettingsContent(container, settings, interest, sources, excluded, token) {
  const customViews = state.views.filter((view) => view.builtin === false);
  container.removeAttribute("aria-busy");
  container.innerHTML = `${settingsHead("usuario")}
  <div class="settings-body">
    ${accountSettingsSection()}

    <section class="settings-section" id="section-profile" aria-labelledby="h-profile">
      <div class="section-head"><h2 id="h-profile">Perfil</h2></div>
      <div class="setting-row">
        <div class="setting-text">
          <label class="setting-label" for="profile-text">Qué te interesa</label>
          <p class="setting-desc" id="profile-text-desc">Descríbelo con tus palabras. Se combina con lo que aprende de tu lectura.</p>
        </div>
        <div class="setting-control setting-control-wide">
          <textarea id="profile-text" rows="8" aria-describedby="profile-text-desc">${esc(settings.profile_text ?? "")}</textarea>
        </div>
      </div>
      <div class="section-foot">
        <span class="save-status" role="status"></span>
        <button type="button" class="btn btn-primary" id="save-profile" disabled>Guardar</button>
      </div>
    </section>

    <section class="settings-section" id="section-weights" aria-labelledby="h-weights">
      <div class="section-head"><h2 id="h-weights">Orden del feed</h2></div>
      ${weightsSection(settings.weights ?? {})}
      <div class="section-foot">
        <span class="save-status" role="status"></span>
        <button type="button" class="btn btn-primary" id="save-weights" disabled>Guardar</button>
      </div>
    </section>

    ${myPapersSectionHtml(sources, excluded)}

    <section class="settings-section" id="section-views" aria-labelledby="h-views">
      <div class="section-head">
        <h2 id="h-views">Vistas personalizadas</h2>
        <button type="button" class="btn btn-secondary" id="create-view"${
          state.aiEnabled ? "" : " disabled"
        }>Crear vista</button>
      </div>
      ${
        customViews.length === 0
          ? '<p class="empty-inline">Todavía no has creado ninguna vista.</p>'
          : `<div class="list-rows">${customViews.map(customViewRow).join("")}</div>`
      }
    </section>

    ${interestSection(interest)}
  </div>`;

  setupPasswordToggles(container);
  wireAccount(container);
  wireSettings(container, settings, token);
  if (sources !== null) wireMyPapers(container, excluded);
}

function numberRow(id, label, description, value, min, max, unit) {
  return `<div class="setting-row">
    <div class="setting-text">
      <label class="setting-label" for="${id}">${esc(label)}</label>
      <p class="setting-desc" id="${id}-desc">${esc(description)}</p>
    </div>
    <div class="setting-control">
      <div class="field-inline">
        <input type="number" id="${id}" inputmode="numeric" min="${min}" max="${max}" value="${value}" aria-describedby="${id}-desc">
        <span class="unit">${esc(unit)}</span>
      </div>
    </div>
  </div>`;
}

function collectionPageHtml(settings) {
  return `<h2 class="admin-title" tabindex="-1">Recogida y archivo</h2>
    ${numberRow("cadence-min", "Recoger cada", "Cada periódico puede tener la suya en Periódicos. Entre 5 y 1440 minutos.", settings.cadence_min, 5, 1440, "min")}
    ${numberRow("feed-window", "Feed de las últimas", "Entre 1 y 168 horas.", settings.feed_window_hours, 1, 168, "horas")}
    ${numberRow("opinion-window", "Opinión de las últimas", "Entre 1 y 168 horas.", settings.opinion_window_hours, 1, 168, "horas")}
    ${numberRow("opinion-per-source", "Máximo por medio en Opinión", "Entre 1 y 20 artículos.", settings.opinion_per_source_max, 1, 20, "artículos")}
    ${numberRow("retention-days", "Conservar vectores de IA", "Entre 1 y 365 días.", settings.retention_days, 1, 365, "días")}
    <div class="section-foot">
      <span class="save-status" role="status"></span>
      <button type="button" class="btn btn-primary" id="save-collection" disabled>Guardar</button>
    </div>`;
}

async function renderAdminCollect(token) {
  setDocumentTitle("Recogida y archivo");
  await renderAdmin(
    "recogida",
    token,
    () => api.settings(),
    (content, settings) => {
      content.innerHTML = collectionPageHtml(settings);
      wireCollection(content, settings);
    },
    { errorTitle: "No se pudieron cargar los ajustes" },
  );
}

async function renderAdminSources(token) {
  setDocumentTitle("Periódicos");
  await renderAdmin(
    "periodicos",
    token,
    () => api.sources(),
    (content, data, token) => {
      content.innerHTML = sourcesPageHtml(data.items ?? []);
      wireSources(content, token);
    },
    { errorTitle: "No se pudieron cargar los periódicos" },
  );
}

function wireAccount(container) {
  const form = container.querySelector("#password-form");
  const logout = container.querySelector("#logout");
  const error = container.querySelector("#password-error");
  const section = container.querySelector("#section-account");

  form?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const current = container.querySelector("#password-current");
    const next = container.querySelector("#password-new");
    const repeat = container.querySelector("#password-repeat");
    const button = form.querySelector("#save-password");
    error.hidden = true;
    clearFieldError(next);
    clearFieldError(repeat);
    const problem = passwordProblem(next.value, repeat.value);
    if (problem) {
      const target = problem === "No coincide con la contraseña nueva." ? repeat : next;
      setFieldError(target, problem);
      target.focus();
      return;
    }
    setButtonBusy(button, true, "Guardando…");
    try {
      await api.changePassword(current.value, next.value);
      form.reset();
      clearSectionError(section);
      showSaved(section, "Contraseña cambiada");
    } catch (failure) {
      error.textContent = apiMessage(failure);
      error.hidden = false;
    } finally {
      setButtonBusy(button, false);
    }
  });

  logout?.addEventListener("click", async (event) => {
    const button = event.currentTarget;
    setButtonBusy(button, true, "Saliendo…");
    try {
      await api.logout();
      await Promise.all([refreshSession(), refreshViews()]);
      navigate("#/v/general");
    } catch (failure) {
      showToastError(failure);
      setButtonBusy(button, false);
    }
  });
}

function wireSettings(container, settings, token) {
  const profile = container.querySelector("#profile-text");
  const saveProfile = container.querySelector("#save-profile");
  const profileSection = container.querySelector("#section-profile");

  profile.addEventListener("input", () => {
    saveProfile.disabled = profile.value === (settings.profile_text ?? "");
  });

  saveProfile.addEventListener("click", async () => {
    setButtonBusy(saveProfile, true, "Guardando…");
    try {
      await api.patchSettings({ profile_text: profile.value });
      settings.profile_text = profile.value;
      showSaved(profileSection);
      clearSectionError(profileSection);
    } catch (error) {
      sectionError(profileSection, apiMessage(error));
    } finally {
      setButtonBusy(saveProfile, false);
      saveProfile.disabled = profile.value === (settings.profile_text ?? "");
    }
  });

  const weightInputs = [...container.querySelectorAll("[data-weight]")];
  const saveWeights = container.querySelector("#save-weights");
  const weightsSectionElement = container.querySelector("#section-weights");

  const updatePercents = () => {
    const values = weightInputs.map((input) => Number(input.value));
    const sum = values.reduce((total, value) => total + value, 0);
    weightInputs.forEach((input, index) => {
      const control = input.closest(".range-control");
      control.querySelector(".range-percent").textContent =
        `(${sum > 0 ? Math.round((values[index] / sum) * 100) : 0} %)`;
      control.querySelector("output").firstChild.textContent =
        `${formatNumber(values[index])} `;
    });
  };

  weightInputs.forEach((input) => {
    input.addEventListener("input", () => {
      saveWeights.disabled = false;
      updatePercents();
    });
  });

  saveWeights.addEventListener("click", async () => {
    const weights = {
      interest: Number(container.querySelector("#weight-interest").value),
      editorial: Number(container.querySelector("#weight-editorial").value),
      freshness: Number(container.querySelector("#weight-freshness").value),
    };
    if (weights.interest === 0 && weights.editorial === 0 && weights.freshness === 0) {
      sectionError(weightsSectionElement, "Los tres pesos no pueden ser cero a la vez.");
      container.querySelector("#weight-interest").focus();
      return;
    }
    clearSectionError(weightsSectionElement);
    setButtonBusy(saveWeights, true, "Guardando…");
    let saved = false;
    try {
      await api.patchSettings({ weights });
      settings.weights = weights;
      showSaved(weightsSectionElement);
      saved = true;
    } catch (error) {
      sectionError(weightsSectionElement, apiMessage(error));
    } finally {
      setButtonBusy(saveWeights, false);
      saveWeights.disabled = saved;
    }
  });

  container.querySelector("#create-view")?.addEventListener("click", openViewDialog);

  container.querySelectorAll("[data-delete-view]").forEach((button) => {
    button.addEventListener("click", () => {
      const key = button.dataset.deleteView;
      const name = button.dataset.viewName;
      openConfirm({
        title: `¿Borrar la vista «${name}»?`,
        text: "Sus titulares siguen en las demás vistas.",
        action: async () => {
          await api.deleteView(key);
          await refreshViews();
          renderTabs(activeRoute());
          if (location.hash === `#/v/${key}`) location.hash = "#/v/general";
          route();
          toast("Vista borrada");
        },
      });
    });
  });
}

function wireCollection(container, settings) {
  const cadence = container.querySelector("#cadence-min");
  const feedWindow = container.querySelector("#feed-window");
  const opinionWindow = container.querySelector("#opinion-window");
  const opinionPerSource = container.querySelector("#opinion-per-source");
  const retention = container.querySelector("#retention-days");
  const saveCollection = container.querySelector("#save-collection");

  const markChanged = () => {
    saveCollection.disabled = false;
  };
  [cadence, feedWindow, opinionWindow, opinionPerSource, retention].forEach((input) => {
    input.addEventListener("input", markChanged);
    input.addEventListener("change", markChanged);
  });

  const validateNumber = (input, min, max, unit) => {
    const value = Number(input.value);
    if (!Number.isInteger(value) || value < min || value > max) {
      setFieldError(input, `Tiene que estar entre ${min} y ${max} ${unit}.`);
      input.focus();
      return null;
    }
    clearFieldError(input);
    return value;
  };

  saveCollection.addEventListener("click", async () => {
    clearSectionError(container);
    const cadenceValue = validateNumber(cadence, 5, 1440, "minutos");
    if (cadenceValue === null) return;
    const feedValue = validateNumber(feedWindow, 1, 168, "horas");
    if (feedValue === null) return;
    const opinionWindowValue = validateNumber(opinionWindow, 1, 168, "horas");
    if (opinionWindowValue === null) return;
    const opinionPerSourceValue = validateNumber(opinionPerSource, 1, 20, "artículos");
    if (opinionPerSourceValue === null) return;
    const retentionValue = validateNumber(retention, 1, 365, "días");
    if (retentionValue === null) return;

    setButtonBusy(saveCollection, true, "Guardando…");
    let saved = false;
    try {
      await api.patchSettings({
        cadence_min: cadenceValue,
        feed_window_hours: feedValue,
        opinion_window_hours: opinionWindowValue,
        opinion_per_source_max: opinionPerSourceValue,
        retention_days: retentionValue,
      });
      showSaved(container);
      saved = true;
    } catch (error) {
      sectionError(container, apiMessage(error));
    } finally {
      setButtonBusy(saveCollection, false);
      saveCollection.disabled = saved;
    }
  });
}

function wireDiscoveryResult(container, resultBox, discovery, token) {
  const form = resultBox.querySelector("#source-result-form");
  const nameInput = resultBox.querySelector("#source-name");
  const categoryInput = resultBox.querySelector("#source-category");
  const addButton = resultBox.querySelector("#source-result-add");
  const cancelButton = resultBox.querySelector("#source-result-cancel");

  nameInput.addEventListener("input", () => clearFieldError(nameInput));

  cancelButton.addEventListener("click", () => {
    resultBox.innerHTML = "";
    container.querySelector("#source-url")?.focus();
  });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    clearSectionError(form);
    clearFieldError(nameInput);
    const source = sourceFromDiscovery(discovery, {
      name: nameInput.value,
      category: categoryInput.value,
    });
    if (!source.name) {
      setFieldError(nameInput, "Escribe un nombre.");
      nameInput.focus();
      return;
    }
    setButtonBusy(addButton, true, "Añadiendo…");
    try {
      await api.addSource(source);
      toast("Se recogerá en el próximo ciclo");
      await renderAdminSources(token);
    } catch (error) {
      sectionError(form, apiMessage(error));
      setButtonBusy(addButton, false);
    }
  });
}

function wireSources(container, token) {
  const searchForm = container.querySelector("#source-search-form");
  const urlInput = container.querySelector("#source-url");
  const searchButton = container.querySelector("#source-search");
  const addSection = container.querySelector("#source-add");
  const resultBox = container.querySelector("#source-discovery");

  urlInput?.addEventListener("input", () => clearFieldError(urlInput));

  searchForm?.addEventListener("submit", async (event) => {
    event.preventDefault();
    clearFieldError(urlInput);
    clearSectionError(addSection);
    const { url, error } = sourceUrlInput(urlInput.value);
    if (error) {
      setFieldError(urlInput, error);
      urlInput.focus();
      return;
    }
    resultBox.innerHTML = "";
    setButtonBusy(searchButton, true, "Buscando…");
    try {
      const discovery = await api.discoverSource(url);
      resultBox.innerHTML = discoveryCardHtml(discovery);
      wireDiscoveryResult(container, resultBox, discovery, token);
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 400) {
        setFieldError(urlInput, apiMessage(failure));
        urlInput.focus();
      } else {
        sectionError(addSection, apiMessage(failure));
      }
    } finally {
      setButtonBusy(searchButton, false);
    }
  });

  container.querySelectorAll(".source-row").forEach((row) => {
    const id = row.dataset.sourceId;
    const checkbox = row.querySelector("[data-source-toggle]");
    const cadenceInput = row.querySelector("[data-source-cadence]");

    checkbox.addEventListener("change", async () => {
      const wanted = checkbox.checked;
      row.setAttribute("aria-busy", "true");
      checkbox.disabled = true;
      try {
        await api.patchSource(id, { enabled: wanted });
        row.classList.toggle("is-disabled", !wanted);
      } catch (error) {
        checkbox.checked = !wanted;
        showToastError(error);
      } finally {
        checkbox.disabled = false;
        row.removeAttribute("aria-busy");
      }
    });

    const commitCadence = async () => {
      const previous = cadenceInput.dataset.previous ?? "";
      const raw = cadenceInput.value.trim();
      const value = raw === "" ? null : Number(raw);
      if (value !== null && (!Number.isInteger(value) || value < 5 || value > 1440)) {
        setFieldError(cadenceInput, "Tiene que estar entre 5 y 1440 minutos.");
        cadenceInput.focus();
        return;
      }
      clearFieldError(cadenceInput);
      if ((value ?? "") === (previous === "" ? "" : Number(previous))) return;
      row.setAttribute("aria-busy", "true");
      try {
        await api.patchSource(id, { cadence_min: value === 0 ? null : value });
        cadenceInput.dataset.previous = value === 0 ? "" : String(value ?? "");
      } catch (error) {
        cadenceInput.value = previous;
        showToastError(error);
      } finally {
        row.removeAttribute("aria-busy");
      }
    };

    cadenceInput.addEventListener("focus", () => {
      cadenceInput.dataset.previous = cadenceInput.value;
    });
    cadenceInput.addEventListener("blur", commitCadence);
    cadenceInput.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        cadenceInput.blur();
      }
    });

    row.querySelector("[data-remove-source]")?.addEventListener("click", (event) => {
      const button = event.currentTarget;
      openConfirm({
        title: `¿Quitar ${button.dataset.sourceName}?`,
        text: "Dejará de recogerse. Sus noticias ya guardadas se quedan.",
        confirmLabel: "Quitar",
        busyLabel: "Quitando…",
        action: async () => {
          await api.deleteSource(id);
          toast("Periódico quitado");
          await renderAdminSources(token);
        },
      });
    });
  });
}

/* ---------- estado ---------- */

function lastCycleStats(status) {
  const cycle = status.last_cycle;
  if (!cycle) {
    return `<div class="stat"><span class="label">Último ciclo</span><span class="stat-number">—</span><span class="meta">Aún no ha habido ciclo</span></div>
      <div class="stat"><span class="label">Titulares nuevos</span><span class="stat-number">—</span><span class="meta">Aún no ha habido ciclo</span></div>
      <div class="stat"><span class="label">Pendientes de IA</span><span class="stat-number">—</span><span class="meta">Aún no ha habido ciclo</span></div>`;
  }
  const finished = cycle.finished || cycle.started;
  const duration =
    cycle.started && cycle.finished
      ? Math.max(
          0,
          Math.round((new Date(cycle.finished).getTime() - new Date(cycle.started).getTime()) / 1000),
        )
      : null;
  return `<div class="stat">
      <span class="label">Último ciclo</span>
      <span class="stat-number">${timeHtml(finished)}</span>
      <span class="meta">${duration === null ? "" : `duró ${duration} s`}</span>
    </div>
    <div class="stat">
      <span class="label">Titulares nuevos</span>
      <span class="stat-number">${cycle.new_articles ?? 0}</span>
      <span class="meta">en el último ciclo</span>
    </div>
    <div class="stat">
      <span class="label">Pendientes de IA</span>
      <span class="stat-number">${status.pending_ai ?? 0}</span>
      <span class="meta${status.ai_enabled ? "" : " warn"}">${
        status.ai_enabled ? "sin etiquetar" : "IA desactivada"
      }</span>
    </div>`;
}

function sourceState(source) {
  if (!source.enabled) return { text: "Desactivada", className: "state-off" };
  const attempt = source.last_attempt ? new Date(source.last_attempt).getTime() : 0;
  const ok = source.last_ok ? new Date(source.last_ok).getTime() : 0;
  if (source.last_error && (!ok || attempt > ok)) {
    return { text: "Error", className: "state-error" };
  }
  if (ok && (!attempt || ok >= attempt)) return { text: "Correcto", className: "state-ok" };
  if (source.last_error) return { text: "Error", className: "state-error" };
  return { text: "—", className: "state-off" };
}

function sourcesTable(sources) {
  return `<table class="status-table">
    <thead>
      <tr>
        <th scope="col">Medio</th>
        <th scope="col">Estado</th>
        <th scope="col">Última correcta</th>
        <th scope="col">Último intento</th>
        <th scope="col" class="numeric">Titulares</th>
        <th scope="col">Último error</th>
      </tr>
    </thead>
    <tbody>${sources
      .map((source) => {
        const status = sourceState(source);
        return `<tr>
          <td data-label="Medio">${esc(source.name)}</td>
          <td data-label="Estado"><span class="state ${status.className}">${status.text}</span></td>
          <td data-label="Última correcta">${timeHtml(source.last_ok)}</td>
          <td data-label="Último intento">${timeHtml(source.last_attempt)}</td>
          <td data-label="Titulares" class="numeric">${source.last_items ?? "—"}</td>
          <td data-label="Último error" class="error-cell">${esc(source.last_error ?? "")}</td>
        </tr>`;
      })
      .join("")}</tbody>
  </table>`;
}

function usageKinds(status) {
  return [
    ...new Set([
      ...Object.keys(status.ai_usage?.today ?? {}),
      ...Object.keys(status.ai_usage?.month ?? {}),
    ]),
  ].sort();
}

function usageTable(status) {
  const kinds = usageKinds(status);
  if (kinds.length === 0) return '<p class="meta">Sin consumo registrado.</p>';
  return `<table class="status-table">
    <thead><tr><th scope="col">Tipo</th><th scope="col" class="numeric">Hoy</th><th scope="col" class="numeric">Mes</th></tr></thead>
    <tbody>${kinds
      .map(
        (kind) => `<tr>
          <td data-label="Tipo">${esc(kind)}</td>
          <td data-label="Hoy" class="numeric">${money(status.ai_usage?.today?.[kind] ?? 0)}</td>
          <td data-label="Mes" class="numeric">${money(status.ai_usage?.month?.[kind] ?? 0)}</td>
        </tr>`,
      )
      .join("")}</tbody>
  </table>`;
}

function renderStatus(status, token, content) {
  if (!isCurrent(token)) return;
  setDocumentTitle("Estado");
  const today = sumUsage(status.ai_usage?.today);
  const month = sumUsage(status.ai_usage?.month);
  const calls = status.ai_usage?.calls_today ?? 0;
  const errors = status.last_cycle?.errors ?? [];

  content.innerHTML = `<div class="status">
    <div class="title-row">
      <h2 class="admin-title" tabindex="-1">Estado</h2>
      <button type="button" class="btn btn-primary" id="run-cycle">Recoger ahora</button>
    </div>
    <div class="stats">
      ${lastCycleStats(status)}
      <div class="stat">
        <span class="label">Consumo de IA</span>
        <span class="stat-number">${money(today)}</span>
        <span class="meta">hoy · ${calls} llamadas · mes: ${money(month)}</span>
      </div>
    </div>
    ${
      errors.length > 0
        ? `<div class="alert" role="alert">
            <p class="alert-title">Errores del último ciclo</p>
            <ul class="mono-list">${errors.map((error) => `<li>${esc(error)}</li>`).join("")}</ul>
          </div>`
        : ""
    }
    <h3>Fuentes</h3>
    ${sourcesTable(status.sources ?? [])}
    <h3>Consumo por tipo</h3>
    ${usageTable(status)}
    <p class="usage-link"><a class="text-link" href="#/admin/consumo">Ver consumo detallado</a></p>
  </div>`;

  content.querySelector("#run-cycle").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    setButtonBusy(button, true, "Recogiendo…");
    try {
      await api.cycle();
      toast("Recogida lanzada. Los datos se actualizan en unos segundos.");
      clearTimeout(state.statusTimer);
      state.statusTimer = setTimeout(async () => {
        try {
          const fresh = await api.status();
          const current = main.querySelector(".admin-content");
          if (isCurrent(token) && current) renderStatus(fresh, token, current);
        } catch {
          /* La pantalla actual sigue mostrando el último estado conocido. */
        }
      }, 10000);
    } catch (error) {
      showToastError(error);
    } finally {
      setButtonBusy(button, false);
    }
  });
}

async function renderStatusRoute(token) {
  setDocumentTitle("Estado");
  await renderAdmin(
    "estado",
    token,
    () => api.status(),
    (content, status) => renderStatus(status, token, content),
    { errorTitle: "No se pudo cargar el estado" },
  );
}

/* ---------- consumo de IA ---------- */

function usageStat(label, value, meta = "") {
  return `<div class="stat">
    <span class="label">${esc(label)}</span>
    <span class="stat-number">${value}</span>
    ${meta ? `<span class="meta">${esc(meta)}</span>` : ""}
  </div>`;
}

function accountWindowRow(window) {
  const percent = Number(window.percent) || 0;
  const clamped = Math.max(0, Math.min(100, percent));
  const tone = accountBarColor(percent, window.status ?? "ok");
  const reset = window.resets_at
    ? `se renueva ${relativeFuture(window.resets_at)}`
    : "";
  return `<div class="account-window">
    <span class="account-label">${esc(window.label)}</span>
    <div class="account-meter" role="meter" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${clamped}" aria-label="${esc(window.label)}: ${formatNumber(clamped, 1)} %">
      <span class="account-fill tone-${tone}" style="width:${clamped}%"></span>
    </div>
    <span class="account-percent">${formatNumber(percent, 1)} %</span>
    ${reset ? `<span class="account-reset">${esc(reset)}</span>` : ""}
  </div>`;
}

function accountFigure(figure) {
  return `<div class="account-figure">
    <dt>${esc(figure.label)}</dt>
    <dd>${esc(figure.value)}</dd>
  </div>`;
}

function providerMeters(provider) {
  const windows = Array.isArray(provider.windows) ? provider.windows : [];
  const figures = Array.isArray(provider.figures) ? provider.figures : [];
  const checked = provider.checked_at
    ? `<p class="meta account-footer">Consultado a las ${esc(formatClock(provider.checked_at))}</p>`
    : "";
  return `<section class="account">
    <h3>${esc(provider.label ?? provider.provider)}</h3>
    ${
      provider.error
        ? `<div class="alert alert-warn" role="alert"><p>${esc(provider.error)}</p></div>`
        : ""
    }
    ${
      windows.length > 0
        ? `<div class="account-windows">${windows.map(accountWindowRow).join("")}</div>`
        : ""
    }
    ${
      figures.length > 0
        ? `<dl class="account-figures">${figures.map(accountFigure).join("")}</dl>`
        : ""
    }
    ${
      windows.length === 0 && figures.length === 0
        ? '<p class="meta">Sin datos del proveedor.</p>'
        : ""
    }
    ${checked}
  </section>`;
}

function accountSection(account) {
  const providers = Array.isArray(account?.providers) ? account.providers : [];
  if (providers.length === 0) {
    return account?.error
      ? `<div class="alert alert-warn" role="alert"><p>${esc(account.error)}</p></div>`
      : "";
  }
  return providers.map(providerMeters).join("");
}

function projectionSection(projection) {
  const data = projection ?? {};
  const spent = Number(data.spent_usd) || 0;
  const remaining = Number(data.remaining_usd) || 0;
  const total = Number(data.projected_total_usd) || 0;
  const days = Number(data.elapsed_days) || 0;
  return `<div class="stats usage-stats">
    ${usageStat("Gastado este mes", money(spent))}
    ${usageStat(
      "Previsto resto de mes",
      money(remaining),
      `regla de tres sobre ${formatNumber(days, 1)} días`,
    )}
    ${usageStat("Total previsto del mes", money(total))}
  </div>`;
}

function chartTable(title, buckets, mode) {
  return `<table>
    <caption>${esc(title)}</caption>
    <thead><tr>
      <th scope="col">Fecha</th>
      <th scope="col">Dólares</th>
      <th scope="col">Llamadas</th>
      <th scope="col">Tokens entrada</th>
      <th scope="col">Tokens salida</th>
    </tr></thead>
    <tbody>${buckets
      .map(
        (bucket) => `<tr>
          <td>${esc(bucketDateLabel(bucket.key, mode))}</td>
          <td>${esc(money(bucket.usd))}</td>
          <td>${esc(formatNumber(bucket.calls, 0))}</td>
          <td>${esc(formatNumber(bucket.prompt_tokens, 0))}</td>
          <td>${esc(formatNumber(bucket.completion_tokens, 0))}</td>
        </tr>`,
      )
      .join("")}</tbody>
  </table>`;
}

function chartSection(title, buckets, mode, futureKeys = new Set()) {
  const list = Array.isArray(buckets) ? buckets : [];
  const bars = list.map((bucket) => ({
    value: Number(bucket.usd) || 0,
    future: futureKeys.has(bucket.key),
    title: `${bucketDateLabel(bucket.key, mode)}: ${money(bucket.usd)} · ${formatNumber(
      bucket.calls,
      0,
    )} llamadas · ${formatNumber(bucket.prompt_tokens, 0)} tokens de entrada · ${formatNumber(
      bucket.completion_tokens,
      0,
    )} de salida`,
    xLabel: bucketXLabel(bucket.key, mode),
  }));
  const scale = chartScale(bars.map((bar) => bar.value));
  const total = bars.reduce((sum, bar) => sum + bar.value, 0);
  return `<section class="chart">
    <h3>${esc(title)}</h3>
    ${renderBarChart({
      bars,
      scale,
      ariaLabel: `${title}: ${money(total)} en total`,
      formatTick: money,
    })}
    <div class="visually-hidden">${chartTable(title, list, mode)}</div>
  </section>`;
}

function bucketTable(title, buckets, keyLabel) {
  const list = Array.isArray(buckets) ? buckets : [];
  if (list.length === 0) {
    return `<h3>${esc(title)}</h3><p class="meta">Sin consumo este mes.</p>`;
  }
  return `<h3>${esc(title)}</h3>
    <table class="status-table">
      <thead><tr>
        <th scope="col">${esc(keyLabel)}</th>
        <th scope="col" class="numeric">Llamadas</th>
        <th scope="col" class="numeric">Tokens entrada</th>
        <th scope="col" class="numeric">Tokens salida</th>
        <th scope="col" class="numeric">Dólares</th>
      </tr></thead>
      <tbody>${list
        .map(
          (bucket) => `<tr>
            <td data-label="${esc(keyLabel)}">${esc(bucket.key)}</td>
            <td data-label="Llamadas" class="numeric">${esc(formatNumber(bucket.calls, 0))}</td>
            <td data-label="Tokens entrada" class="numeric">${esc(formatNumber(bucket.prompt_tokens, 0))}</td>
            <td data-label="Tokens salida" class="numeric">${esc(formatNumber(bucket.completion_tokens, 0))}</td>
            <td data-label="Dólares" class="numeric">${money(bucket.usd)}</td>
          </tr>`,
        )
        .join("")}</tbody>
    </table>`;
}

async function renderUsage(token) {
  setDocumentTitle("Consumo IA");
  await renderAdmin(
    "consumo",
    token,
    async () => {
      const [usageResult, accountResult] = await Promise.allSettled([
        api.usage(),
        api.account(),
      ]);
      if (usageResult.status === "rejected") throw usageResult.reason;
      return {
        usage: usageResult.value ?? {},
        account:
          accountResult.status === "fulfilled"
            ? accountResult.value
            : {
                providers: [],
                error: apiMessage(accountResult.reason),
              },
      };
    },
    (content, { usage, account }) => {
      const today = madridDateKey();
      const futureKeys = new Set(
        (usage.month ?? [])
          .filter((bucket) => bucket.key > today)
          .map((bucket) => bucket.key),
      );

      content.innerHTML = `<div class="usage">
        <h2 class="admin-title" tabindex="-1">Consumo IA</h2>
        ${accountSection(account)}
        ${projectionSection(usage.projection)}
        <div class="usage-charts">
          ${chartSection("Últimos 7 días", usage.week, "day")}
          ${chartSection("Este mes", usage.month, "day", futureKeys)}
          ${chartSection("Últimos 12 meses", usage.year, "month")}
        </div>
        ${bucketTable("Este mes por tipo", usage.by_kind, "Tipo")}
        ${bucketTable("Este mes por modelo", usage.by_model, "Modelo")}
        ${bucketTable("Este mes por proveedor", usage.by_provider, "Proveedor")}
      </div>`;
      bindChartTips(content.querySelector(".usage-charts"));
    },
    { errorTitle: "No se pudo cargar el consumo de IA" },
  );
}

/** Aviso instantáneo al pasar el ratón por una barra (data-tip de chart.js). */
function bindChartTips(container) {
  if (!container) return;
  const tip = document.createElement("div");
  tip.className = "chart-tip";
  tip.setAttribute("aria-hidden", "true");
  tip.hidden = true;
  container.append(tip);
  container.addEventListener("pointermove", (event) => {
    const bar = event.target.closest?.(".chart-bar");
    if (!bar) {
      tip.hidden = true;
      return;
    }
    tip.textContent = bar.dataset.tip;
    tip.hidden = false;
    const box = container.getBoundingClientRect();
    const half = tip.offsetWidth / 2;
    const x = Math.min(Math.max(event.clientX - box.left, half), box.width - half);
    tip.style.left = `${x}px`;
    tip.style.top = `${event.clientY - box.top}px`;
  });
  container.addEventListener("pointerleave", () => {
    tip.hidden = true;
  });
}

/* ---------- entrar, invitación y cuentas ---------- */

function navigate(hash) {
  if (location.hash === hash) route();
  else location.hash = hash;
}

function loginReturnHash() {
  const previous = state.previousHash;
  if (
    previous &&
    previous.startsWith("#/") &&
    !previous.startsWith("#/entrar") &&
    !previous.startsWith("#/invitacion")
  ) {
    return previous;
  }
  return "#/v/general";
}

function renderLogin() {
  setDocumentTitle("Entrar");
  main.innerHTML = `<div class="wrap"><div class="auth">
    <div class="auth-card">
      <h1 class="auth-title">Entrar</h1>
      <p class="auth-subtitle">Con tu usuario o tu correo.</p>
      <form id="login-form" class="auth-form" novalidate>
        <div class="field">
          <label class="field-label" for="login-name">Usuario o correo</label>
          <input type="text" id="login-name" autocomplete="username" autocapitalize="none" spellcheck="false" required>
        </div>
        <div class="field">
          <label class="field-label" for="login-password">Contraseña</label>
          <div class="password-field">
            <input type="password" id="login-password" autocomplete="current-password" required>
            <button type="button" class="password-toggle" aria-controls="login-password">Mostrar</button>
          </div>
        </div>
        <p class="form-error" id="login-error" role="alert" hidden></p>
        <button type="submit" class="btn btn-primary btn-block" id="login-submit">Entrar</button>
      </form>
    </div>
    <p class="auth-note">¿Has olvidado la contraseña? Pide al administrador una invitación nueva.</p>
  </div></div>`;
  const form = main.querySelector("#login-form");
  const name = main.querySelector("#login-name");
  const password = main.querySelector("#login-password");
  const error = main.querySelector("#login-error");
  const button = main.querySelector("#login-submit");

  setupPasswordToggles(main);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    error.hidden = true;
    setButtonBusy(button, true, "Entrando…");
    try {
      await api.login(name.value.trim(), password.value);
      await Promise.all([refreshSession(), refreshViews()]);
      navigate(loginReturnHash());
    } catch (failure) {
      error.textContent = apiMessage(failure);
      error.hidden = false;
      password.value = "";
      password.focus();
    } finally {
      setButtonBusy(button, false);
    }
  });
}

function inviteSkeleton() {
  return `<div class="sk sk-line" style="height:28px;width:70%"></div>
    <div class="sk sk-line" style="height:15px;width:60%;margin-top:16px"></div>
    <div class="sk" style="height:56px;margin-top:24px"></div>
    <div class="sk sk-line" style="height:44px;margin-top:24px"></div>
    <div class="sk sk-line" style="height:44px;margin-top:16px"></div>`;
}

async function renderInvite(token, routeTokenId) {
  setDocumentTitle("Invitación");
  main.innerHTML = `<div class="wrap"><div class="auth">
    <div class="auth-card" aria-busy="true"></div>
  </div></div>`;
  const container = main.querySelector(".auth");
  const card = main.querySelector(".auth-card");
  const cancelSkeleton = delayedSkeleton(card, routeTokenId, inviteSkeleton(), 300);

  let info;
  try {
    info = await api.inviteInfo(token);
  } catch (error) {
    cancelSkeleton();
    if (!isCurrent(routeTokenId)) return;
    container.innerHTML = `<div class="auth-card">
      <h1 class="auth-title">La invitación ya no vale</h1>
      <p class="auth-subtitle">${esc(apiMessage(error))} Pide al administrador una nueva.</p>
      <a class="btn btn-secondary btn-block" href="#/entrar" style="margin-top: var(--sp-6)">Ir a Entrar</a>
    </div>`;
    return;
  }
  cancelSkeleton();
  if (!isCurrent(routeTokenId)) return;
  container.innerHTML = `<div class="auth-card">
    <h1 class="auth-title">Elige tu contraseña</h1>
    <p class="auth-subtitle">Hola, ${esc(info.username)}. Con ella entrarás en La Redacción.</p>
    <dl class="auth-identity">
      <div><dt>Usuario</dt><dd>${esc(info.username)}</dd></div>
      <div><dt>Correo</dt><dd>${esc(info.email)}</dd></div>
    </dl>
    <form id="invite-form" class="auth-form" novalidate>
      <input type="text" class="visually-hidden" autocomplete="username" value="${esc(info.username)}" tabindex="-1" aria-hidden="true" readonly>
      <div class="field">
        <label class="field-label" for="invite-password">Contraseña nueva</label>
        <div class="password-field">
          <input type="password" id="invite-password" autocomplete="new-password" aria-describedby="invite-password-help">
          <button type="button" class="password-toggle" aria-controls="invite-password">Mostrar</button>
        </div>
        <p class="help" id="invite-password-help">Al menos 10 caracteres.</p>
      </div>
      <div class="field">
        <label class="field-label" for="invite-repeat">Repite la contraseña</label>
        <input type="password" id="invite-repeat" autocomplete="new-password">
      </div>
      <p class="form-error" id="invite-error" role="alert" hidden></p>
      <button type="submit" class="btn btn-primary btn-block" id="invite-submit">Guardar y entrar</button>
    </form>
  </div>
  <p class="auth-note">¿Ya tienes contraseña? <a class="text-link" href="#/entrar">Entrar</a></p>`;
  const form = container.querySelector("#invite-form");
  const password = container.querySelector("#invite-password");
  const repeat = container.querySelector("#invite-repeat");
  const error = container.querySelector("#invite-error");
  const button = container.querySelector("#invite-submit");

  setupPasswordToggles(container);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    error.hidden = true;
    clearFieldError(password);
    clearFieldError(repeat);
    const problem = passwordProblem(password.value, repeat.value);
    if (problem) {
      const target = problem === "No coincide con la contraseña nueva." ? repeat : password;
      setFieldError(target, problem);
      target.focus();
      return;
    }
    setButtonBusy(button, true, "Guardando…");
    try {
      await api.acceptInvite(token, password.value);
      await Promise.all([refreshSession(), refreshViews()]);
      navigate("#/v/general");
      toast("Contraseña elegida. Ya estás dentro.");
    } catch (failure) {
      error.textContent = apiMessage(failure);
      error.hidden = false;
    } finally {
      setButtonBusy(button, false);
    }
  });
}

function accountsTableHtml(accounts) {
  return `<table class="accounts-table">
    <thead><tr>
      <th scope="col">Usuario</th>
      <th scope="col">Rol</th>
      <th scope="col">Estado</th>
      <th scope="col"><span class="visually-hidden">Acción</span></th>
    </tr></thead>
    <tbody>${accounts
      .map((account) => {
        const stateInfo = accountState(account);
        const role = account.is_admin
          ? '<span class="badge badge-admin">Administrador</span>'
          : '<span class="badge">Usuario</span>';
        let stateHtml;
        let action;
        if (stateInfo.kind === "active") {
          stateHtml = '<span class="badge badge-ok badge-dot">Activa</span>';
          action = { label: "Restablecer contraseña", confirm: true };
        } else if (stateInfo.kind === "invite") {
          const date = inviteDate(account.invite_expires);
          stateHtml = `<span class="badge badge-warn badge-dot">Pendiente</span>${
            date ? `<span class="account-sub">Caduca el ${esc(date)}</span>` : ""
          }`;
          action = { label: "Reenviar invitación", confirm: false };
        } else {
          stateHtml = '<span class="badge badge-dot">Sin invitación</span>';
          action = { label: "Enviar invitación", confirm: false };
        }
        return `<tr>
          <td data-col="user"><span class="account-name">${esc(account.username)}</span><span class="account-email">${esc(account.email)}</span></td>
          <td data-col="role">${role}</td>
          <td data-col="state">${stateHtml}</td>
          <td data-col="action"><button type="button" class="btn btn-secondary btn-sm" data-invite="${esc(
            account.id,
          )}" data-email="${esc(account.email)}" data-confirm="${
            action.confirm ? "true" : "false"
          }" data-label="${esc(action.label)}">${esc(action.label)}</button></td>
        </tr>`;
      })
      .join("")}</tbody>
  </table>`;
}

function paintInviteResult(container, result, email) {
  const target = container.querySelector("#invite-result");
  if (!target) return;
  if (result.email_sent) {
    target.innerHTML = `<div class="callout callout-ok" role="status">
      <p class="callout-title">Invitación enviada a ${esc(email)}</p>
      <p>El enlace vale 7 días.</p>
    </div>`;
    target.scrollIntoView?.({ block: "nearest" });
    return;
  }
  const reason = result.email_error || "correo no configurado";
  target.innerHTML = `<div class="callout callout-warn" role="status">
    <p class="callout-title">No se pudo enviar el correo</p>
    <p>${esc(reason)}. Pásale este enlace; vale 7 días.</p>
    <div class="copy-field">
      <label class="visually-hidden" for="invite-url">Enlace de invitación</label>
      <input type="text" id="invite-url" readonly value="${esc(result.invite_url ?? "")}">
      <button type="button" class="btn btn-secondary" id="copy-invite">Copiar</button>
    </div>
  </div>`;
  target.scrollIntoView?.({ block: "nearest" });
}

async function refreshAccountsTable(container) {
  const data = await api.users();
  const wrap = container.querySelector(".accounts-table-wrap");
  if (wrap) wrap.innerHTML = accountsTableHtml(data.items ?? []);
}

async function sendAccountInvite(container, id, email, button) {
  if (button) setButtonBusy(button, true, "Enviando…");
  try {
    const result = await api.inviteUser(id);
    paintInviteResult(container, result, email);
    await refreshAccountsTable(container).catch(showToastError);
  } catch (error) {
    showToastError(error);
  } finally {
    if (button) setButtonBusy(button, false);
  }
}

function renderAccountsContent(container, accounts = []) {
  container.innerHTML = `
    <h2 class="admin-title" tabindex="-1">Cuentas</h2>
    <h3 class="visually-hidden">Personas</h3>
    <div class="accounts-table-wrap"></div>
    <div id="invite-result" aria-live="polite"></div>
    <section class="settings-section" id="section-new-account" aria-labelledby="h-new-account">
      <div class="section-head"><h3 id="h-new-account">Nueva cuenta</h3></div>
      <form id="new-account-form" novalidate>
        <div class="setting-row">
          <div class="setting-text">
            <p class="setting-label">Invitar a una persona</p>
            <p class="setting-desc">Le llega un correo con un enlace para elegir su contraseña. El enlace vale 7 días.</p>
          </div>
          <div class="setting-control">
            <div class="field">
              <label class="field-label" for="new-username">Usuario</label>
              <input type="text" id="new-username" autocomplete="off" autocapitalize="none" spellcheck="false" required>
            </div>
            <div class="field">
              <label class="field-label" for="new-email">Correo</label>
              <input type="email" id="new-email" autocomplete="off" required>
            </div>
            <p class="form-error" id="new-account-error" role="alert" hidden></p>
          </div>
        </div>
        <div class="section-foot">
          <span class="save-status" role="status"></span>
          <button type="submit" class="btn btn-primary" id="create-account">Crear y enviar invitación</button>
        </div>
      </form>
    </section>`;

  const tableWrap = container.querySelector(".accounts-table-wrap");
  tableWrap.innerHTML = accountsTableHtml(accounts);
  const form = container.querySelector("#new-account-form");
  const username = container.querySelector("#new-username");
  const email = container.querySelector("#new-email");
  const error = container.querySelector("#new-account-error");
  const button = container.querySelector("#create-account");

  container.addEventListener("click", (event) => {
    const inviteButton = event.target.closest("[data-invite]");
    if (inviteButton) {
      const id = inviteButton.dataset.invite;
      const address = inviteButton.dataset.email;
      if (inviteButton.dataset.confirm === "true") {
        openConfirm({
          title: "¿Restablecer la contraseña?",
          text: `Se enviará una invitación a ${address}. Hasta que la use, su contraseña actual sigue valiendo.`,
          confirmLabel: "Enviar invitación",
          busyLabel: "Enviando…",
          action: async () => {
            const result = await api.inviteUser(id);
            paintInviteResult(container, result, address);
            await refreshAccountsTable(container).catch(showToastError);
          },
        });
      } else {
        sendAccountInvite(container, id, address, inviteButton);
      }
      return;
    }
    const copyButton = event.target.closest("#copy-invite");
    if (copyButton) {
      const input = container.querySelector("#invite-url");
      if (!input) return;
      const done = () => {
        copyButton.textContent = "Copiado";
        setTimeout(() => {
          copyButton.textContent = "Copiar";
        }, 2000);
        toast("Enlace copiado");
      };
      const copied = navigator.clipboard?.writeText(input.value);
      if (copied?.then) {
        copied.then(done, () => {
          input.select();
          toast("Selecciona y copia el enlace");
        });
      } else {
        input.select();
        toast("Selecciona y copia el enlace");
      }
    }
  });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    error.hidden = true;
    clearFieldError(username);
    clearFieldError(email);
    const usernameValue = username.value.trim();
    const address = email.value.trim();
    let firstInvalid = null;
    if (!usernameValue) {
      setFieldError(username, "Escribe un nombre de usuario.");
      firstInvalid = username;
    }
    if (!address || !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(address)) {
      setFieldError(email, "Escribe un correo con @, p. ej. ana@gmail.com.");
      firstInvalid ??= email;
    }
    if (firstInvalid) {
      firstInvalid.focus();
      return;
    }
    setButtonBusy(button, true, "Creando…");
    try {
      const result = await api.createUser(usernameValue, address);
      form.reset();
      paintInviteResult(container, result, result.user?.email ?? address);
      await refreshAccountsTable(container).catch(showToastError);
    } catch (failure) {
      error.textContent = apiMessage(failure);
      error.hidden = false;
    } finally {
      setButtonBusy(button, false);
    }
  });
}

async function renderAdminAccounts(token) {
  setDocumentTitle("Cuentas");
  await renderAdmin(
    "cuentas",
    token,
    () => api.users(),
    (content, data) => renderAccountsContent(content, data.items ?? []),
    { errorTitle: "No se pudieron cargar las cuentas" },
  );
}

/* ---------- correo ---------- */

function mailStatusHtml(mail) {
  const info = mailState(mail);
  if (info.kind === "web") {
    const updated = mail.updated_at ? `Guardado el ${formatDateTime(mail.updated_at)}` : "";
    return `<div class="callout callout-ok" role="status">
      <p class="callout-title">${esc(info.title)}</p>
      ${updated ? `<p class="meta">${esc(updated)}</p>` : ""}
    </div>`;
  }
  if (info.kind === "entorno") {
    return `<div class="callout callout-info" role="status">
      <p class="callout-title">Activo por variables de entorno</p>
      <p class="meta">Si guardas aquí una cuenta de Gmail, manda esa.</p>
    </div>`;
  }
  return `<div class="callout callout-warn" role="status">
    <p class="callout-title">Sin configurar: las invitaciones se copian a mano</p>
  </div>`;
}

function mailPageHtml(mail) {
  const info = mailState(mail);
  const saved = info.kind === "web";
  const help = saved
    ? '<p class="help" id="mail-password-help">Guardada. Déjala vacía para conservarla.</p>'
    : "";
  return `<h2 class="admin-title" tabindex="-1">Correo</h2>
    <p class="section-desc">Las invitaciones salen desde una cuenta de Gmail con la verificación en dos pasos activada
      y una clave de aplicación, que se crea en
      <a class="text-link" href="https://myaccount.google.com/apppasswords" target="_blank" rel="noopener">myaccount.google.com/apppasswords<span class="visually-hidden"> (se abre en una pestaña nueva)</span><svg class="ext-icon" aria-hidden="true" viewBox="0 0 12 12" width="12" height="12"><path d="M5 2H2v8h8V7M7 2h3v3M10 2L5.5 6.5" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round"/></svg></a>.</p>
    ${mailStatusHtml(mail)}

    <form class="settings-section mail-form" id="mail-form" aria-label="Cuenta de Gmail" novalidate>
      <div class="setting-row">
        <div class="setting-text">
          <label class="setting-label" for="mail-address">Cuenta de Google</label>
          <p class="setting-desc" id="mail-address-desc">Gmail o Google Workspace, de cualquier dominio.</p>
        </div>
        <div class="setting-control">
          <input type="email" id="mail-address" autocomplete="off" autocapitalize="none" spellcheck="false" aria-describedby="mail-address-desc">
        </div>
      </div>
      <div class="setting-row">
        <div class="setting-text">
          <label class="setting-label" for="mail-password">Clave de aplicación</label>
          <p class="setting-desc" id="mail-password-desc">16 letras; puedes pegarla con los espacios.</p>
        </div>
        <div class="setting-control">
          <div class="field">
            <div class="password-field">
              <input type="password" id="mail-password" autocomplete="off" spellcheck="false" aria-describedby="mail-password-desc${saved ? " mail-password-help" : ""}">
              <button type="button" class="password-toggle" aria-controls="mail-password">Mostrar</button>
            </div>
            ${help}
          </div>
        </div>
      </div>
      <p class="section-error" role="alert" hidden></p>
      <div class="section-foot">
        <span class="save-status" role="status"></span>
        <button type="submit" class="btn btn-primary" id="mail-save">Guardar</button>
      </div>
    </form>

    <section class="settings-section" aria-labelledby="h-mail-tools">
      <h3 id="h-mail-tools" class="visually-hidden">Prueba y retirada</h3>
      <div class="setting-row">
        <div class="setting-text">
          <p class="setting-label">Correo de prueba</p>
          <p class="setting-desc">Se envía a tu correo (${esc(state.user?.email ?? "")}) con la configuración guardada.</p>
        </div>
        <div class="setting-control">
          <div class="control-foot"><button type="button" class="btn btn-secondary" id="mail-test"${
            mail.configured ? "" : " disabled"
          }>Enviar correo de prueba</button></div>
          <div id="mail-test-result" aria-live="polite"></div>
        </div>
      </div>
      ${
        saved
          ? `<div class="setting-row">
        <div class="setting-text">
          <p class="setting-label">Quitar la cuenta</p>
          <p class="setting-desc">Vuelven a mandar las variables de entorno, si las hay.</p>
        </div>
        <div class="setting-control">
          <div class="control-foot"><button type="button" class="btn btn-danger-outline" id="mail-remove">Quitar</button></div>
        </div>
      </div>`
          : ""
      }
    </section>`;
}

function paintMail(content, mail, token, { saved = false } = {}) {
  content.innerHTML = mailPageHtml(mail);
  wireMail(content, mail, token);
  if (saved) showSaved(content);
}

function wireMail(content, mail, token) {
  const form = content.querySelector("#mail-form");
  const addressInput = content.querySelector("#mail-address");
  const passwordInput = content.querySelector("#mail-password");
  const saveButton = content.querySelector("#mail-save");
  const testButton = content.querySelector("#mail-test");

  setupPasswordToggles(content);

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    clearSectionError(content);
    clearFieldError(addressInput);
    clearFieldError(passwordInput);
    setButtonBusy(saveButton, true, "Guardando…");
    try {
      const updated = await api.saveMail(addressInput.value.trim(), passwordInput.value);
      paintMail(content, updated, token, { saved: true });
    } catch (error) {
      if (error instanceof ApiError && error.status === 400) {
        if (error.message.includes("16 letras")) setFieldError(passwordInput, error.message);
        else if (error.message.includes("correo válido")) setFieldError(addressInput, error.message);
        else sectionError(content, error.message);
      } else {
        sectionError(content, apiMessage(error));
      }
    } finally {
      setButtonBusy(saveButton, false);
    }
  });

  testButton?.addEventListener("click", async () => {
    const resultBox = content.querySelector("#mail-test-result");
    setButtonBusy(testButton, true, "Enviando…");
    try {
      const result = await api.testMail();
      resultBox.innerHTML = result.sent
        ? `<div class="callout callout-ok" role="status"><p>Correo de prueba enviado a ${esc(result.to)}</p></div>`
        : `<div class="callout callout-error" role="alert"><p>${esc(result.error || "No se pudo enviar el correo de prueba.")}</p></div>`;
    } catch (error) {
      resultBox.innerHTML = `<div class="callout callout-error" role="alert"><p>${esc(apiMessage(error))}</p></div>`;
    } finally {
      setButtonBusy(testButton, false);
    }
  });

  content.querySelector("#mail-remove")?.addEventListener("click", () => {
    openConfirm({
      title: "¿Quitar la cuenta de Gmail?",
      text: "Las invitaciones saldrán por las variables de entorno o habrá que copiarlas a mano.",
      confirmLabel: "Quitar",
      busyLabel: "Quitando…",
      action: async () => {
        await api.deleteMail();
        await renderAdminMail(token);
      },
    });
  });
}

async function renderAdminMail(token) {
  setDocumentTitle("Correo");
  await renderAdmin(
    "correo",
    token,
    () => api.mail(),
    (content, mail) => paintMail(content, mail, token),
    { errorTitle: "No se pudo cargar el correo" },
  );
}

/* ---------- motor de IA ---------- */

function aiWarningHtml(config) {
  if (config.ready) return "";
  const problem =
    config.problem || (config.disabled ? "la IA está desactivada" : "falta configurar una clave");
  return `<div class="callout callout-warn" role="alert"><p>La IA está parada: ${esc(problem)}</p></div>`;
}

function aiProviderKeyCard(provider) {
  const state = keyState(provider.key);
  const id = `ai-key-${provider.id}`;
  const hasKey = state.kind !== "none";
  const badge = hasKey
    ? `<span class="badge badge-ok badge-dot">${esc(state.text)}</span>`
    : `<span class="badge badge-warn">${esc(state.text)}</span>`;
  return `<form class="ai-provider${hasKey ? " has-key" : ""}" data-provider="${esc(provider.id)}" novalidate aria-label="Clave de ${esc(provider.label)}">
    <div class="ai-key-head">
      <div class="ai-key-name">
        <h3>${esc(provider.label)}</h3>
        <span class="ai-key-cap">${esc(capabilityText(provider))}</span>
      </div>
      <div class="ai-key-state">
        ${badge}
        ${hasKey ? '<button type="button" class="btn btn-secondary btn-sm" data-change-key aria-expanded="false">Cambiar</button>' : ""}
        ${
          state.kind === "web"
            ? '<button type="button" class="btn btn-danger-outline btn-sm" data-remove-key>Quitar</button>'
            : ""
        }
      </div>
    </div>
    <div class="ai-key-edit"${hasKey ? " hidden" : ""}>
      <label class="visually-hidden" for="${esc(id)}">Clave de ${esc(provider.label)}</label>
      <div class="password-field">
        <input type="password" id="${esc(id)}" autocomplete="off" spellcheck="false" placeholder="Pega aquí la clave">
        <button type="button" class="password-toggle" aria-controls="${esc(id)}">Mostrar</button>
      </div>
      <button type="submit" class="btn btn-primary">Guardar clave</button>
    </div>
    <p class="section-error" role="alert" hidden></p>
  </form>`;
}

function aiProviderSelectHtml(config) {
  const available = (config.providers ?? []).filter(
    (provider) => provider.chat && provider.key?.configured,
  );
  if (available.length === 0) {
    return '<select id="ai-chat-provider" disabled><option value="">Sin proveedores con clave</option></select>';
  }
  const current = available.some((provider) => provider.id === config.chat?.provider)
    ? config.chat.provider
    : available[0].id;
  const options = available
    .map(
      (provider) =>
        `<option value="${esc(provider.id)}"${provider.id === current ? " selected" : ""}>${esc(provider.label)}</option>`,
    )
    .join("");
  return `<select id="ai-chat-provider">${options}</select>`;
}

function aiEmbedOptionsHtml(config) {
  const providers = config.providers ?? [];
  return ["opencode_go", "openrouter"]
    .map((id) => {
      const provider = providers.find((item) => item.id === id);
      const label = provider?.label ?? id;
      const disabled = !provider || !provider.embeddings || !provider.key?.configured;
      const checked = !disabled && config.embed?.provider === id;
      return `<label class="ai-embed-option${disabled ? " is-disabled" : ""}">
        <input type="radio" name="ai-embed-provider" value="${esc(id)}"${
          checked ? " checked" : ""
        }${disabled ? " disabled" : ""}>
        <span>${esc(label)}</span>
      </label>`;
    })
    .join("");
}

function aiPageHtml(config) {
  const providers = Array.isArray(config.providers) ? config.providers : [];
  const budget =
    config.monthly_budget_usd === null || config.monthly_budget_usd === undefined
      ? ""
      : String(config.monthly_budget_usd);
  return `<div class="ai-config">
    <h2 class="admin-title" tabindex="-1">Motor de IA</h2>
    <p class="section-desc">Elige el proveedor y el modelo de chat, y el proveedor de embeddings. Los cambios se aplican en la siguiente llamada.</p>
    ${aiWarningHtml(config)}
    <section class="settings-section" aria-labelledby="h-ai-keys">
      <div class="section-head">
        <h2 id="h-ai-keys">Claves</h2>
        <p class="section-desc">La clave guardada en la web manda sobre la del entorno. Solo se muestran los últimos cuatro caracteres.</p>
      </div>
      <div class="ai-keys">${providers.map(aiProviderKeyCard).join("")}</div>
    </section>
    <form id="ai-config-form" novalidate>
      <section class="settings-section" aria-labelledby="h-ai-chat">
        <div class="section-head">
          <h2 id="h-ai-chat">Chat</h2>
          <p class="section-desc">Solo aparecen los proveedores con clave.</p>
        </div>
        <div class="setting-row">
          <div class="setting-text"><label class="setting-label" for="ai-chat-provider">Proveedor</label></div>
          <div class="setting-control">${aiProviderSelectHtml(config)}</div>
        </div>
        <div class="setting-row">
          <div class="setting-text">
            <label class="setting-label" for="ai-chat-model">Modelo</label>
            <p class="setting-desc" id="ai-models-status" aria-live="polite"></p>
          </div>
          <div class="setting-control">
            <input type="text" id="ai-model-search" placeholder="Buscar modelo" autocomplete="off" spellcheck="false">
            <select id="ai-chat-model" disabled><option value="">Cargando…</option></select>
          </div>
        </div>
      </section>
      <section class="settings-section" aria-labelledby="h-ai-embed">
        <div class="section-head"><h2 id="h-ai-embed">Embeddings</h2></div>
        <div class="setting-row">
          <div class="setting-text"><p class="setting-label">Proveedor de embeddings</p></div>
          <div class="setting-control">
            <div class="ai-embed-options">${aiEmbedOptionsHtml(config)}</div>
            <p class="help">Mismo modelo (Qwen3 Embedding 8B) en ambos: cambiar no obliga a recalcular nada.</p>
          </div>
        </div>
      </section>
      <section class="settings-section" aria-labelledby="h-ai-budget">
        <div class="section-head"><h2 id="h-ai-budget">Presupuesto</h2></div>
        <div class="setting-row">
          <div class="setting-text">
            <label class="setting-label" for="ai-budget">Presupuesto mensual (opcional)</label>
            <p class="setting-desc">En dólares. Déjalo vacío para no fijar límite.</p>
          </div>
          <div class="setting-control">
            <div class="field-inline">
              <input type="text" id="ai-budget" inputmode="decimal" autocomplete="off" value="${esc(budget)}">
              <span class="unit">USD</span>
            </div>
          </div>
        </div>
      </section>
      <p class="section-error" role="alert" hidden></p>
      <div class="section-foot">
        <span class="save-status" role="status"></span>
        <button type="submit" class="btn btn-primary" id="ai-save-config">Guardar configuración</button>
      </div>
    </form>
  </div>`;
}

function paintAIConfig(content, config, token, { savedText = "", keep = null } = {}) {
  content.innerHTML = aiPageHtml(config);
  wireAIConfig(content, config, token, keep);
  if (savedText) showSaved(content, savedText);
}

function wireAIConfig(content, config, token, keep = null) {
  setupPasswordToggles(content);
  const form = content.querySelector("#ai-config-form");
  const providerSelect = content.querySelector("#ai-chat-provider");
  const modelSelect = content.querySelector("#ai-chat-model");
  const modelSearch = content.querySelector("#ai-model-search");
  const modelStatus = content.querySelector("#ai-models-status");
  const budgetInput = content.querySelector("#ai-budget");
  const saveButton = content.querySelector("#ai-save-config");
  const providers = Array.isArray(config.providers) ? config.providers : [];
  let models = [];
  let loadToken = 0;
  let chosenModel = "";

  if (keep?.budget !== undefined) budgetInput.value = keep.budget;
  if (keep?.embed) {
    content.querySelectorAll("input[name='ai-embed-provider']").forEach((radio) => {
      radio.checked = radio.value === keep.embed && !radio.disabled;
    });
  }

  function renderModelOptions() {
    if (models.length === 0) {
      modelSelect.innerHTML = '<option value="">Sin modelos disponibles</option>';
      modelSelect.disabled = true;
      return;
    }
    const filtered = filterModels(models, modelSearch.value);
    if (filtered.length === 0) {
      modelSelect.innerHTML = '<option value="">Ningún modelo coincide</option>';
      modelSelect.disabled = true;
      return;
    }
    const visible = visibleModelId(filtered, chosenModel);
    modelSelect.innerHTML = filtered
      .map(
        (model) =>
          `<option value="${esc(model.id)}"${model.id === visible ? " selected" : ""}>${esc(modelLabel(model))}</option>`,
      )
      .join("");
    modelSelect.disabled = false;
  }

  function currentEdits() {
    return {
      provider: providerSelect?.value ?? "",
      model: chosenModel || modelSelect?.value || "",
      search: modelSearch?.value ?? "",
      budget: budgetInput?.value ?? "",
      embed:
        content.querySelector("input[name='ai-embed-provider']:checked")?.value ?? "",
    };
  }

  async function loadModels(providerId, selectedModel = "", searchTerm = "") {
    const request = ++loadToken;
    models = [];
    chosenModel = selectedModel;
    modelSearch.value = searchTerm;
    modelSelect.innerHTML = '<option value="">Cargando…</option>';
    modelSelect.disabled = true;
    modelSearch.disabled = true;
    modelStatus.textContent = "Cargando modelos…";
    try {
      const data = await api.aiModels(providerId);
      if (request !== loadToken || !content.isConnected) return;
      models = Array.isArray(data?.items) ? data.items : [];
      modelSearch.disabled = models.length === 0;
      modelStatus.textContent = "";
      renderModelOptions();
    } catch (error) {
      if (request !== loadToken || !content.isConnected) return;
      models = [];
      modelSelect.innerHTML = '<option value="">—</option>';
      modelSelect.disabled = true;
      modelSearch.disabled = true;
      modelStatus.textContent = apiMessage(error);
    }
  }

  if (keep?.provider && providerSelect) {
    const known = [...providerSelect.options].some(
      (option) => option.value === keep.provider,
    );
    if (known) providerSelect.value = keep.provider;
  }
  const initialProvider = providerSelect?.value ?? "";
  if (initialProvider) {
    const selectedModel = keep
      ? keep.model
      : config.chat?.provider === initialProvider
        ? config.chat.model
        : "";
    loadModels(initialProvider, selectedModel, keep?.search ?? "");
  }

  providerSelect?.addEventListener("change", () => {
    if (!providerSelect.value) return;
    loadModels(
      providerSelect.value,
      config.chat?.provider === providerSelect.value ? config.chat.model : "",
    );
  });

  modelSearch?.addEventListener("input", () => {
    renderModelOptions();
  });

  modelSelect?.addEventListener("change", () => {
    chosenModel = modelSelect.value;
  });

  content.querySelectorAll(".ai-provider").forEach((providerForm) => {
    const providerId = providerForm.dataset.provider;
    const provider = providers.find((item) => item.id === providerId);
    const input = providerForm.querySelector("input[type='password']");
    const submit = providerForm.querySelector("button[type='submit']");

    providerForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      clearFieldError(input);
      clearSectionError(providerForm);
      setButtonBusy(submit, true, "Guardando…");
      const edits = currentEdits();
      try {
        await api.saveAIKey(providerId, input.value.trim());
        const updated = await api.aiConfig();
        paintAIConfig(content, updated, token, {
          savedText: "Clave guardada",
          keep: edits,
        });
      } catch (error) {
        if (error instanceof ApiError && error.status === 400) {
          setFieldError(input, error.message);
        } else {
          sectionError(providerForm, apiMessage(error));
        }
      } finally {
        setButtonBusy(submit, false);
      }
    });

    const changeButton = providerForm.querySelector("[data-change-key]");
    changeButton?.addEventListener("click", () => {
      const editor = providerForm.querySelector(".ai-key-edit");
      const opening = editor.hidden;
      editor.hidden = !opening;
      changeButton.setAttribute("aria-expanded", String(opening));
      changeButton.textContent = opening ? "Cancelar" : "Cambiar";
      if (opening) input.focus();
      else {
        input.value = "";
        clearFieldError(input);
      }
    });

    providerForm.querySelector("[data-remove-key]")?.addEventListener("click", () => {
      openConfirm({
        title: `¿Quitar la clave de ${provider?.label ?? providerId}?`,
        text: "Si hay una en el entorno, volverá a usarse.",
        confirmLabel: "Quitar",
        busyLabel: "Quitando…",
        action: async () => {
          const edits = currentEdits();
          await api.deleteAIKey(providerId);
          const updated = await api.aiConfig();
          paintAIConfig(content, updated, token, {
            savedText: "Clave quitada",
            keep: edits,
          });
        },
      });
    });
  });

  form?.addEventListener("submit", async (event) => {
    event.preventDefault();
    clearSectionError(form);
    clearFieldError(budgetInput);

    const budget = parseBudget(budgetInput.value);
    if (budget.error) {
      setFieldError(budgetInput, budget.error);
      budgetInput.focus();
      return;
    }

    const providerId = providerSelect?.value ?? "";
    const modelId = chosenModel || modelSelect?.value || "";
    const embedProvider =
      content.querySelector("input[name='ai-embed-provider']:checked")?.value ?? "";
    if (!providerId || !modelId) {
      sectionError(form, "Elige un proveedor y un modelo de chat con clave.");
      return;
    }
    if (!embedProvider) {
      sectionError(form, "Elige un proveedor de embeddings.");
      return;
    }

    setButtonBusy(saveButton, true, "Guardando…");
    try {
      const updated = await api.saveAIConfig({
        chat_provider: providerId,
        chat_model: modelId,
        embed_provider: embedProvider,
        monthly_budget_usd: budget.value,
      });
      const label =
        (updated.providers ?? []).find((item) => item.id === updated.chat?.provider)?.label ??
        providerId;
      paintAIConfig(content, updated, token, {
        savedText: `Guardado: la siguiente llamada usa ${label} · ${updated.chat?.model ?? modelId}`,
      });
    } catch (error) {
      sectionError(form, apiMessage(error));
    } finally {
      setButtonBusy(saveButton, false);
    }
  });
}

async function renderAdminAI(token) {
  setDocumentTitle("Motor de IA");
  await renderAdmin(
    "ia",
    token,
    () => api.aiConfig(),
    (content, config) => paintAIConfig(content, config, token),
    { errorTitle: "No se pudo cargar el motor de IA" },
  );
}

/* ---------- enrutado ---------- */

async function route() {
  const token = ++routeToken;
  const { hash, segments, query } = parseRoute();
  state.previousHash = state.currentHash;
  state.currentHash = hash;
  clearTimeout(state.statusTimer);
  state.statusTimer = null;
  state.feed = null;
  unobserveStories(main);
  main.focus();
  window.scrollTo({ top: 0 });
  if (document.body.classList.contains("search-open")) {
    closeMobileSearch({ restoreFocus: false });
  }

  if (state.papersOpen) renderPapers();

  const redirect = adminRedirect(segments);
  if (redirect) {
    location.hash = redirect;
    return;
  }

  if (segments[0] === "historia") {
    renderTabs({});
    await renderDetailRoute(decodeURIComponent(segments[1] ?? ""), token);
    return;
  }
  if (segments[0] === "buscar") {
    renderTabs({});
    await renderSearch(query, token);
    return;
  }
  if (segments[0] === "p") {
    renderTabs({ page: "papers" });
    await renderPaperFront(decodeURIComponent(segments[1] ?? ""), token);
    return;
  }
  if (segments[0] === "archivo") {
    renderTabs({ page: "archivo" });
    if (segments[1] === "resumen" && segments[2]) {
      await renderArchiveDigest(decodeURIComponent(segments[2]), token);
    } else if (segments[2] === "p") {
      await renderArchiveFront(
        segments[1],
        decodeURIComponent(segments[3] ?? ""),
        token,
      );
    } else if (segments[1]) {
      await renderArchiveSnapshot(segments[1], token);
    } else {
      await renderArchive(token);
    }
    return;
  }
  if (segments[0] === "opinion") {
    renderTabs({ page: "opinion" });
    await renderOpinion(token);
    return;
  }
  if (segments[0] === "resumen") {
    renderTabs({ page: "resumen" });
    await renderDigest(token);
    return;
  }
  if (segments[0] === "entrar") {
    renderTabs({ page: "entrar" });
    await renderLogin();
    return;
  }
  if (segments[0] === "invitacion") {
    renderTabs({ page: "invitacion" });
    await renderInvite(decodeURIComponent(segments[1] ?? ""), token);
    return;
  }
  if (segments[0] === "ajustes") {
    if (!state.user) {
      location.hash = "#/entrar";
      return;
    }
    renderTabs({ page: "ajustes" });
    await renderSettings(token);
    return;
  }
  if (segments[0] === "admin") {
    if (!state.user) {
      location.hash = "#/entrar";
      return;
    }
    if (!state.user.is_admin) {
      location.hash = "#/ajustes";
      return;
    }
    renderTabs({ page: "ajustes" });
    const page = adminPage(segments);
    if (page === "periodicos") await renderAdminSources(token);
    else if (page === "cuentas") await renderAdminAccounts(token);
    else if (page === "correo") await renderAdminMail(token);
    else if (page === "ia") await renderAdminAI(token);
    else if (page === "consumo") await renderUsage(token);
    else if (page === "estado") await renderStatusRoute(token);
    else await renderAdminCollect(token);
    return;
  }
  const key = segments[0] === "v" ? decodeURIComponent(segments[1] ?? "general") : "general";
  renderTabs({ view: key });
  await renderFeed(key, token);
}

function imageFallbacks(img) {
  try {
    const parsed = JSON.parse(img.dataset.fallbacks || "[]");
    return Array.isArray(parsed) ? parsed.filter((value) => typeof value === "string") : [];
  } catch {
    return [];
  }
}

function useNextImage(img) {
  const [next, ...rest] = imageFallbacks(img);
  if (!next) return false;
  img.dataset.fallbacks = JSON.stringify(rest);
  img.src = next;
  return true;
}

function restackWithoutImage(img) {
  const card = img.closest(".card");
  img.closest(".card-media, .opening-media, .detail-image")?.remove();
  if (!card) return;
  card.classList.add("card-noimage");
  if (card.closest(".card-stack")) return;

  const descriptors = feedCardDescriptors();
  const plan = planImageRelocation(descriptors, card.dataset.article, {
    heights: feedHeights(descriptors),
  });
  if (plan) applyRelocation(plan);
}

function setupPinTips() {
  let pinned = null;

  const unpin = () => {
    if (!pinned) return;
    pinned.classList.remove("pinned");
    pinned.querySelector(".why-cover")?.setAttribute("aria-expanded", "false");
    pinned = null;
  };

  const pin = (wrap) => {
    unpin();
    pinned = wrap;
    wrap.classList.add("pinned");
    wrap.querySelector(".why-cover")?.setAttribute("aria-expanded", "true");
  };

  const toggle = (cover) => {
    const wrap = cover.closest(".why-wrap");
    if (!wrap) return;
    if (togglePinned(pinned, wrap) === null) unpin();
    else pin(wrap);
  };

  document.addEventListener("click", (event) => {
    const cover = event.target.closest?.(".why-cover");
    if (cover) {
      toggle(cover);
      return;
    }
    if (!pinned) return;
    if (event.target.closest?.(".why-tip") && pinned.contains(event.target)) return;
    unpin();
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && pinned) {
      event.preventDefault();
      unpin();
      return;
    }
    if (event.key !== "Enter" && event.key !== " ") return;
    const cover = event.target.closest?.(".why-cover");
    if (!cover) return;
    event.preventDefault();
    toggle(cover);
  });
}

function setupGlobalHandlers() {
  main.addEventListener("click", (event) => {
    // Leer el archivo no entrena el interés: ni aperturas ni despliegues.
    const tracked = Boolean(state.user) && !location.hash.startsWith("#/archivo");
    const open = event.target.closest("[data-open]");
    if (open && tracked) tracker.opened(Number(open.dataset.open));
    const expand = event.target.closest("[data-expand]");
    if (expand && tracked) tracker.expanded(Number(expand.dataset.expand));
    if (event.target.closest("#load-more")) loadMore();
  });

  main.addEventListener("input", (event) => {
    if (event.target instanceof HTMLElement && event.target.matches("[aria-invalid='true']")) {
      clearFieldError(event.target);
    }
  });

  document.addEventListener("click", (event) => {
    if (event.target.closest?.(".admin-nav a")) state.adminFocus = true;
  });

  main.addEventListener(
    "error",
    (event) => {
      if (!(event.target instanceof HTMLImageElement)) return;
      if (!useNextImage(event.target)) restackWithoutImage(event.target);
    },
    true,
  );

  window.addEventListener("hashchange", route);

  document.querySelectorAll("[data-close]").forEach((button) => {
    button.addEventListener("click", () => {
      document.getElementById(button.dataset.close)?.close();
    });
  });
}

async function boot() {
  renderToday();
  setInterval(renderToday, UPDATED_TICK_MS);
  setInterval(pollSession, SESSION_POLL_MS);
  setupSearch();
  setupPinTips();
  setupGlobalHandlers();
  setupViewDialog();
  setupConfirmDialog();
  setupPapers();

  if (!location.hash) {
    history.replaceState(null, "", "#/v/general");
  }

  let papersStored = false;
  try {
    papersStored = localStorage.getItem(PAPERS_STORAGE_KEY) === "open";
  } catch {
    /* Sin almacenamiento: cerrada. */
  }
  state.papersOpen = isDesktop() && papersStored;
  setPapersOpen(state.papersOpen, { persist: false, load: false });

  try {
    await refreshSession();
  } catch {
    /* Sin sesión se navega como visitante; cada pantalla mostrará su error. */
  }

  try {
    await refreshViews();
  } catch (error) {
    main.innerHTML = '<div class="wrap"><div class="boot-error"></div></div>';
    showError(main.querySelector(".boot-error"), "No se pudo cargar La Redacción", apiMessage(error), {
      retry: () => boot(),
    });
    return;
  }

  renderTabs(activeRoute());
  if (state.papersOpen) loadPapers();
  await route();

  const { query } = parseRoute();
  if (query.get("q") !== null) searchInput.value = query.get("q");
}

boot();
