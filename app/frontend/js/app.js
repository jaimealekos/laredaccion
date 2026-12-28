import { canonicalAddress, currentHash } from "./address.js";
import { ApiError, createApi } from "./api.js";
import {
  adminPage,
  adminRedirect,
  discoveryCard,
  loadMailAdmin,
  loadOpinionTopicsAdmin,
  loadPhotoPriorityAdmin,
  loadSourcesAdmin,
  mailState,
  proposalRowsHtml,
  proposalText,
  sourceFromDiscovery,
  sourceUrlInput,
  ADMIN_PAGES,
  IDEOLOGY_OPTIONS,
  SOURCE_CATEGORIES,
} from "./admin.js";
import { setupAdminMenu, syncAdminMenu } from "./adminmenu.js";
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
import { compareEntries, compareHeading } from "./compare.js";
import { titleVersions } from "./coverage.js";
import { digestDayLabel, digestSections } from "./digest.js";
import {
  displayHref,
  displayStandfirst,
  displayTitle,
  generatedTitle,
  showsTitleChanged,
  storyRedaction,
} from "./headlines.js";
import { playLogo, setupLogo } from "./logo.js";
import {
  DESARROLLO_PROGRAMA,
  PROGRAM_NAME,
  PROGRAM_VERSION,
  REPOSITORY_URL,
  SINOPSIS_PROGRAMA,
} from "./program.js";
import { functionUsageByDay, functionUsageSummary } from "./usage.js";
import {
  aiKindLabel,
  correctToggleText,
  durationText,
  hourText,
  lastCycleText,
  levelText,
  monitorUpdatedMarkup,
  percentText,
  renderHourlyBars,
  renderTimeline,
  showCorrectByDefault,
  sizeText,
  visibleSources,
} from "./monitor.js";
import { tabItems } from "./nav.js";
import {
  weekHref,
  weekRangeLabel,
  weekTitle,
  weeksNewestFirst,
} from "./weekly.js";
import {
  botStatus,
  credentialHint,
  dailyLimitValue,
  queueStatusClass,
  queueStatusLabel,
  storyMinValue,
  xFormPayload,
} from "./xbot.js";
import {
  PROXY_MODES,
  proxyMissingNote,
  proxyPasswordState,
  proxyTagText,
  proxyTestText,
  proxyUntilText,
  proxyUrlInput,
  timelineLegend,
} from "./proxy.js";
import {
  activatePaper,
  deactivatePaper,
  isExcludedFromFeed,
  movePaper,
  myPapersGroups,
} from "./papers.js";
import {
  addTag,
  cleanEntries,
  edgeScrollSpeed,
  enterPriority,
  entryKey,
  leavePriority,
  moveEntry,
  priorityModel,
  removeEntry,
} from "./photo-priority.js";
import {
  apiExamples,
  approvalNote,
  requestProblem,
  sortClients,
  statusLabel,
} from "./publicapi.js";
import {
  bylineText,
  escapeHtml as esc,
  relativeTime,
  updatedText,
} from "./format.js";
import {
  estimateTextHeight,
  packStories,
  planImageRelocation,
  storyImages,
} from "./layout.js";
import { bindCardPhotos, cardPhotosHtml } from "./card-photos.js";
import { bindGallery, galleryHtml, storyPhotos } from "./gallery.js";
import { createPullToRefresh } from "./pullrefresh.js";
import {
  createReadTracker,
  filterNewStories,
  loadOnlyNew,
  saveOnlyNew,
} from "./readstate.js";
import {
  SEGUNDA_PORTADA_OFFSET,
  SEGUNDA_PRELOAD_MARGIN,
  feedMode,
  segundaItems,
  segundaKicker,
  segundaPages,
} from "./segunda.js";
import { shareStory, storyShareUrl } from "./share.js";
import { shareIconsHtml } from "./share-icons.js";
import { listHtml, storyMediaHtml } from "./story-media.js";
import { opinionAdminHtml, opinionHtml, wireOpinion } from "./opinion.js";
import {
  editorialDayHtml,
  editorialDays,
  editorialHtml,
  editorialItemsHtml,
  editorialMoreHtml,
} from "./editorial.js";
import { changeHtml, turnAttribute, turnTime } from "./changes.js";
import {
  outlookAnchor,
  outlookHtml,
  outlookItems,
  thermometerHtml,
} from "./outlook.js";
import {
  acceptsChoice,
  addPairs,
  choose,
  choiceForKey,
  criteriaState,
  currentPair,
  needsMore,
  pairHtml,
  progress,
  resultHtml,
  voteDropped,
  voteSaved,
} from "./criteria.js";
import {
  loadVideoTeam,
  parseVideoRoute,
  videoHtml,
  videoSkeletonHtml,
  wireVideo,
} from "./video.js";

const KINDS_WITH_KICKER = new Set(["ultima_hora", "opinion", "analisis", "entrevista"]);
const FEED_LIMIT = 40;
const EDITORIAL_PAGE = 100;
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
  thermometer: false,
  feed: null,
  liga: null,
  ligaLink: null,
  previousHash: null,
  currentHash: null,
  statusTimer: null,
  monitorTimer: null,
  monitorShowCorrect: null,
  monitorOffline: false,
  monitorGeneratedAt: null,
  confirmAction: null,
  confirmTrigger: null,
  confirmBusy: "Borrando…",
  papersOpen: false,
  papersSources: null,
  papersLoading: false,
  adminFocus: false,
};

const api = createApi();
const readTracker = createReadTracker();
let onlyNewEnabled = loadOnlyNew();
createPullToRefresh();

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
const confirmDialog = document.getElementById("confirm-dialog");
const confirmForm = document.getElementById("confirm-form");
const confirmTitle = document.getElementById("confirm-title");
const confirmText = document.getElementById("confirm-text");
const confirmSubmit = document.getElementById("confirm-submit");
const confirmCancel = document.getElementById("confirm-cancel");
const compareDialog = document.getElementById("compare-dialog");
const compareTitle = document.getElementById("compare-title");
const compareList = document.getElementById("compare-list");
const compareLink = document.getElementById("compare-link");
const titleDialog = document.getElementById("title-dialog");
const titleVersionsList = document.getElementById("title-versions");
const proposalDialog = document.getElementById("proposal-dialog");
const proposalList = document.getElementById("proposal-list");
const proposalError = document.getElementById("proposal-error");
const proposalConfirm = document.getElementById("proposal-confirm");
const proposalCancel = document.getElementById("proposal-cancel");

let routeToken = 0;
let feedBackSnapshot = null;
let segundaObserver = null;
let toastTimer = null;
let compareTrigger = null;
let titleTrigger = null;
let proposalItems = [];
let proposalTrigger = null;
let proposalToken = 0;
let proposalBusy = false;
let criteriaKeyCleanup = null;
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

function money(value) {
  return `${formatNumber(value, 4)} $`;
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
  const hash = currentHash(location) || "#/v/general";
  const withoutHash = hash.slice(1);
  const [path, queryString = ""] = withoutHash.split("?");
  const segments = path.split("/").filter(Boolean);
  const query = new URLSearchParams(queryString);
  return { hash, segments, query };
}

function syncCanonicalAddress() {
  const canonical = canonicalAddress(currentHash(location));
  if (location.pathname + location.hash !== canonical) {
    history.replaceState(history.state, "", canonical);
  }
}

function handleAddressChange() {
  syncCanonicalAddress();
  if (currentHash(location) === state.currentHash) return;
  void route();
}

/* ---------- cabecera, pestañas y arranque ---------- */

// Cada cuánto se refresca «actualizado hace…» y cada cuánto se vuelve a pedir la sesión.
const UPDATED_TICK_MS = 60_000;
const SESSION_POLL_MS = 5 * 60_000;
const MONITOR_REFRESH_MS = 60_000;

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
  const isActive = active.page === item.page;
  return `<a href="#/${item.page}"${
    isActive ? ' aria-current="page"' : ""
  }>${esc(item.label)}</a>`;
}

function renderTabs(active = {}) {
  const { left, right } = tabItems({
    views: state.views,
    thermometer: state.thermometer,
  });
  syncAdminMenu(tabs.closest("nav"), state.user, currentHash(location));
  tabs.innerHTML = `${left.map((item) => tabHtml(item, active)).join("")}
    <div class="tab-group">${right.map((item) => tabHtml(item, active)).join("")}</div>`;

  tabs
    .querySelector("#papers-toggle")
    ?.addEventListener("click", () => setPapersOpen(!state.papersOpen));

  const onlyNew = document.getElementById("tabs-only-new");
  if (onlyNew) {
    onlyNew.hidden = !active.view;
    const checkbox = onlyNew.querySelector(".only-new-input");
    if (checkbox) checkbox.checked = onlyNewEnabled;
  }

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
  banner.innerHTML = `<div class="ai-banner"><div class="wrap">
    <p><strong>IA desactivada.</strong> Los titulares nuevos no se etiquetan ni se agrupan;
    el resumen puede salir incompleto.</p>
  </div></div>`;
}

async function refreshViews() {
  const data = await api.views();
  state.views = data.items ?? [];
  state.thermometer = data.termometro === true;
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
  if (["ajustes", "admin", "consumo", "cuentas"].includes(segments[0])) {
    return { page: "ajustes" };
  }
  if (["api", "opinion", "editorial", "termometro", "resumen", "entrar", "invitacion", "estado", "acerca"].includes(segments[0])) {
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
  return `<button type="button" class="chip" data-compare="${lead.id}" data-story="${story.id}" aria-haspopup="dialog" aria-controls="compare-dialog" title="${esc(names)}">${story.n_sources} medios<span class="visually-hidden"> — ver los medios</span></button>`;
}

function openCompareDialog(id, trigger, storyId) {
  const story = renderedStories.get(String(id));
  if (!story) {
    if (storyId) location.hash = `#/historia/${storyId}`;
    return;
  }
  compareTrigger = trigger instanceof HTMLElement ? trigger : null;
  const entries = compareEntries(story);
  compareTitle.textContent = compareHeading(entries.length);
  compareList.innerHTML = entries
    .map((entry) => {
      const title = !entry.title
        ? ""
        : entry.url
          ? `<a href="${esc(entry.url)}" target="_blank" rel="noopener">${esc(entry.title)}</a>`
          : esc(entry.title);
      return `<li>
        <span class="compare-source">${esc(entry.source)}</span>
        ${title ? `<p class="compare-headline">${title}</p>` : ""}
      </li>`;
    })
    .join("");
  compareLink.href = `#/historia/${story.id}`;
  compareDialog.showModal();
}

function openTitleDialog(id, trigger) {
  const story = renderedStories.get(String(id));
  const versions = titleVersions(story?.lead);
  if (versions.length === 0) return;
  titleTrigger = trigger instanceof HTMLElement ? trigger : null;
  const before = versions.filter((version) => !version.isCurrent);
  const current = versions.find((version) => version.isCurrent);
  const lines = (list) =>
    list
      .map(
        (version) => `<li>
          <time datetime="${esc(version.seenAt ?? "")}">${esc(formatClock(version.seenAt))}</time>
          <span>${esc(version.title)}</span>
        </li>`,
      )
      .join("");
  titleVersionsList.innerHTML = `${
    before.length
      ? `<section><h3>Antes</h3><ol class="title-version-list">${lines(before)}</ol></section>`
      : ""
  }<section><h3>Ahora</h3><ol class="title-version-list">${lines(
      current ? [current] : [],
    )}</ol></section>`;
  titleDialog.showModal();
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

function titleChangedButton(lead) {
  if (!lead?.title_changed) return "";
  return `<button type="button" class="meta-button" data-title-dialog="${lead.id}" aria-haspopup="dialog" aria-controls="title-dialog">Titular modificado</button>`;
}

function shareButton(story, lead) {
  if (story?.id == null || lead?.id == null) return "";
  return `<button type="button" class="share-button" data-share="${lead.id}" aria-label="Compartir noticia" title="Compartir"><svg aria-hidden="true" viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="3" r="2"/><circle cx="4" cy="8" r="2"/><circle cx="12" cy="13" r="2"/><path d="M5.8 7.1l4.4-2.5M5.8 8.9l4.4 2.5"/></svg><span class="share-text">Compartir</span></button>`;
}

function metaRow(story, lead, nowMs = Date.now()) {
  const when = lead.first_seen || story.first_seen;
  const relative = relativeTime(when, nowMs);
  return `<div class="meta">
    ${bylineHtml(lead)}
    ${when ? '<span class="meta-sep" aria-hidden="true">·</span>' : ""}
    ${when ? `<time datetime="${esc(when)}" title="${esc(formatDateTime(when))}">${esc(relative)}</time>` : ""}
    ${showsTitleChanged(story) ? titleChangedButton(lead) : ""}
    ${chip(story, lead)}
    ${shareButton(story, lead)}
  </div>`;
}

function storyTitle(story, className) {
  return `<h2 class="${className}"><a href="${esc(displayHref(story))}">${esc(displayTitle(story))}</a></h2>`;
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
        <a href="${esc(article.url)}" target="_blank" rel="noopener">${esc(article.title)}${externalHint()}</a>
      </li>`,
    )
    .join("")}</ul>`;
}

function renderOpening(
  story,
  nowMs = Date.now(),
  { highlightNew = false, newIds = null } = {},
) {
  const lead = story.lead;
  const images = storyImages(story);
  const isNew =
    highlightNew &&
    (newIds
      ? newIds.has(String(story.id))
      : !readTracker.isRead(story.id, turnTime(story)));
  return `<article class="opening${images.length ? " has-image" : ""}${isNew ? " is-new" : ""}" data-article="${lead.id}" data-story="${story.id}"${turnAttribute(story)}>
    <div class="opening-text">
      ${kicker(lead)}
      ${storyTitle(story, "opening-title")}
      ${changeHtml(story)}
      ${displayStandfirst(story) ? `<p class="opening-summary">${esc(displayStandfirst(story))}</p>` : ""}
      ${metaRow(story, lead, nowMs)}
    </div>
    ${cardPhotosHtml(images, displayHref(story), { variant: "opening-media", eager: true })}
    ${otherHeadlines(story)}
  </article>`;
}

function renderCard(
  story,
  nowMs = Date.now(),
  { highlightNew = false, newIds = null } = {},
) {
  const lead = story.lead;
  const images = storyImages(story);
  const isNew =
    highlightNew &&
    (newIds
      ? newIds.has(String(story.id))
      : !readTracker.isRead(story.id, turnTime(story)));
  return `<article class="card${isNew ? " is-new" : ""}" data-article="${lead.id}" data-story="${story.id}"${turnAttribute(story)}>
    ${cardPhotosHtml(images, displayHref(story), { variant: "card-media" })}
    ${kicker(lead)}
    ${storyTitle(story, "card-title")}
    ${changeHtml(story)}
    ${displayStandfirst(story) ? `<p class="card-summary">${esc(displayStandfirst(story))}</p>` : ""}
    ${metaRow(story, lead, nowMs)}
  </article>`;
}

function renderCell(cell, nowMs = Date.now(), options = {}) {
  if (cell.kind === "stack") {
    return `<div class="card-stack">${cell.stories
      .map((story) => renderCard(story, nowMs, options))
      .join("")}</div>`;
  }
  return renderCard(cell.story, nowMs, options);
}

function renderCells(stories, nowMs = Date.now(), options = {}) {
  return packStories(stories)
    .map((cell) => renderCell(cell, nowMs, options))
    .join("");
}

function rememberStories(stories) {
  for (const story of stories) {
    const id = story?.lead?.id;
    if (id == null) continue;
    renderedStories.set(String(id), story);
  }
}

function samePortadaSide(card, other) {
  const feed = card.closest(".feed");
  if (!feed || !feed.contains(other)) return false;
  const head = feed.querySelector(".segunda-portada-head");
  if (!head) return true;
  const afterHead = (element) =>
    Boolean(
      head.compareDocumentPosition(element) & Node.DOCUMENT_POSITION_FOLLOWING,
    );
  return afterHead(card) === afterHead(other);
}

function feedCardDescriptors(card = null) {
  return [...main.querySelectorAll(".feed .card")]
    .filter((other) => !card || samePortadaSide(card, other))
    .map((item) => ({
      id: item.dataset.article,
      hasImage:
        !item.classList.contains("card-noimage") &&
        Boolean(item.querySelector(".card-media")),
      inStack: Boolean(item.closest(".card-stack")),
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

function applyRelocation(plan, sideCard = null) {
  const cards = [...main.querySelectorAll(".feed .card")].filter(
    (card) => !sideCard || samePortadaSide(sideCard, card),
  );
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
  settleOutlook();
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

function emptyFeed() {
  return `<div class="empty"><p>No hay historias en esta vista ahora mismo. Llegarán con la próxima recogida.</p></div>`;
}

function recordNewStories(feed, items) {
  for (const story of items) {
    if (story?.id != null && !readTracker.isRead(story.id, turnTime(story))) {
      feed.newIds.add(String(story.id));
    }
  }
}

function ensureSegunda(feed) {
  if (!feed.segunda || typeof feed.segunda !== "object") {
    feed.segunda = {
      offset: SEGUNDA_PORTADA_OFFSET,
      items: [],
      newIds: new Set(),
      loading: false,
      loaded: false,
      done: false,
      error: null,
    };
  } else if (!(feed.segunda.newIds instanceof Set)) {
    feed.segunda.newIds = new Set(feed.segunda.newIds ?? []);
  }
  return feed.segunda;
}

function segundaHeaderHtml(kicker) {
  const continued = kicker !== segundaKicker({ atTop: true });
  return `<header class="segunda-portada-head${continued ? " is-continued" : ""}">
    <p class="segunda-portada-kicker">${esc(kicker)}</p>
    <h2 class="segunda-portada-title">Segunda portada</h2>
    <p class="segunda-portada-note">Las siguientes noticias más importantes.</p>
  </header>`;
}

function feedShownIds(feed, mode) {
  const outlookIds = outlookVisibleItems(feed).map((story) => String(story.id));
  if (mode.kind === "new") {
    return [...mode.items.map((story) => String(story.id)), ...outlookIds];
  }
  if (mode.kind === "feed") {
    return [...feed.items.map((story) => String(story.id)), ...outlookIds];
  }
  return [];
}

function segundaDisplayItems(feed, mode) {
  const segunda = ensureSegunda(feed);
  if (!Array.isArray(segunda.items) || segunda.items.length === 0) return [];
  const onlyNew = mode.kind === "segunda" ? true : onlyNewEnabled;
  const shownIds = mode.kind === "segunda" ? [] : feedShownIds(feed, mode);
  return segundaPages({
    items: segunda.items,
    pageSize: feed.limit,
    shownIds,
    newIds: segunda.newIds,
    onlyNew,
  });
}

function loadAreaContent(feed) {
  const segunda = ensureSegunda(feed);
  if (feed.done) return '<p class="feed-end">No hay más historias.</p>';
  if (segunda.loading) {
    if (segunda.loaded) {
      return `<button type="button" class="btn btn-secondary load-more" id="load-more" disabled aria-busy="true">${spinner()}Cargando…</button>`;
    }
    return `<p class="segunda-loading">${spinner()}Cargando la Segunda portada…</p>`;
  }
  if (segunda.error) {
    return `<p class="segunda-error">${esc(segunda.error)}</p><button type="button" class="btn btn-secondary" data-segunda-retry>Reintentar</button>`;
  }
  if (segunda.loaded) {
    if (segunda.done) return '<p class="feed-end">No hay más historias.</p>';
    return '<button type="button" class="btn btn-secondary load-more" id="load-more">Cargar más</button>';
  }
  if (typeof IntersectionObserver !== "function") {
    return '<button type="button" class="btn btn-secondary" data-segunda-load>Ver la Segunda portada</button>';
  }
  return "";
}

function disconnectSegundaObserver() {
  if (segundaObserver) {
    segundaObserver.disconnect();
    segundaObserver = null;
  }
}

function observeSegundaLoad(feed, feedElement, area) {
  disconnectSegundaObserver();
  if (!feed || feed !== state.feed || !area) return;
  const segunda = ensureSegunda(feed);
  if (feed.done || segunda.loaded || segunda.loading || segunda.error) return;
  if (typeof IntersectionObserver !== "function") return;
  segundaObserver = new IntersectionObserver(
    (entries) => {
      if (!entries.some((entry) => entry.isIntersecting)) return;
      disconnectSegundaObserver();
      void loadSegunda(feed);
    },
    { rootMargin: `0px 0px ${SEGUNDA_PRELOAD_MARGIN} 0px` },
  );
  segundaObserver.observe(area);
}

function refreshLoadArea(feed) {
  const feedElement = main.querySelector(".feed");
  const area = feedElement?.querySelector("#load-area");
  if (!area) return;
  area.innerHTML = loadAreaContent(feed);
  observeSegundaLoad(feed, feedElement, area);
}

function insertSegundaContinuation(feed, feedElement) {
  const segunda = ensureSegunda(feed);
  const area = feedElement?.querySelector("#load-area");
  if (!area) return false;
  const mode = feedMode({
    onlyNew: onlyNewEnabled,
    items: feed.items,
    newIds: feed.newIds,
    segunda,
  });
  const display = segundaDisplayItems(feed, mode);
  if (display.length === 0) return false;
  const nowMs = Date.now();
  const options = { highlightNew: true, newIds: segunda.newIds };
  const html = `${segundaHeaderHtml(
    segundaKicker({ onlyNew: onlyNewEnabled, atTop: false }),
  )}${renderOpening(display[0], nowMs, options)}${renderCells(
    display.slice(1),
    nowMs,
    options,
  )}`;
  const template = document.createElement("template");
  template.innerHTML = html;
  const nodes = [...template.content.children];
  area.before(...nodes);
  for (const node of nodes) {
    if (node.matches?.(".segunda-portada-head")) continue;
    readTracker.observe(node);
  }
  return true;
}

async function loadSegunda(feed) {
  if (!feed || feed !== state.feed) return;
  const segunda = ensureSegunda(feed);
  if (segunda.loading || segunda.loaded || feed.done) return;
  disconnectSegundaObserver();
  segunda.loading = true;
  segunda.error = null;
  refreshLoadArea(feed);
  try {
    const data = await api.stories(feed.key, {
      limit: feed.limit,
      offset: segunda.offset,
    });
    if (feed !== state.feed) return;
    const items = data.items ?? [];
    segunda.items = items;
    segunda.newIds = new Set();
    recordNewStories(segunda, items);
    segunda.offset += items.length;
    segunda.done = items.length < feed.limit;
    segunda.loaded = true;
    segunda.loading = false;
    rememberStories(items);
    const feedElement = main.querySelector(".feed");
    const atTop =
      onlyNewEnabled && filterNewStories(feed.items, feed.newIds).length === 0;
    if (atTop) {
      if (feedElement) paintFeed(feedElement, feed);
    } else if (feedElement) {
      insertSegundaContinuation(feed, feedElement);
      refreshLoadArea(feed);
    }
  } catch (error) {
    if (feed !== state.feed) return;
    segunda.error = apiMessage(error);
    segunda.loading = false;
    const feedElement = main.querySelector(".feed");
    const atTop =
      onlyNewEnabled && filterNewStories(feed.items, feed.newIds).length === 0;
    if (atTop) {
      if (feedElement) paintFeed(feedElement, feed);
    } else {
      refreshLoadArea(feed);
    }
  } finally {
    if (feed === state.feed) segunda.loading = false;
  }
}

function paintFeed(feedElement, feed) {
  paintFeedStories(feedElement, feed);
  placeLiga(feedElement, feed);
  placeOutlook(feedElement, feed);
}

function outlookAnchorInfo(feedElement) {
  if (!feedElement) return { cells: [], anchor: null };
  const children = [...feedElement.children];
  const head = feedElement.querySelector(":scope > .segunda-portada-head");
  const limit = head ? children.indexOf(head) : children.length;
  const cells = children
    .slice(0, limit < 0 ? children.length : limit)
    .filter((element) => element.matches(".card, .card-stack"));
  const index = outlookAnchor(cells.length);
  const anchor =
    index < 0
      ? feedElement.querySelector(":scope > .opening")
      : (cells[index] ?? null);
  return { cells, anchor };
}

function outlookVisibleItems(feed) {
  const outlook = feed?.outlook;
  if (!outlook || !Array.isArray(outlook.items)) return [];
  return onlyNewEnabled
    ? outlookItems({ items: outlook.items, newIds: outlook.newIds, onlyNew: true })
    : outlook.items;
}

function placeOutlook(feedElement, feed) {
  if (!feedElement) return;
  for (const existing of feedElement.querySelectorAll(":scope > .outlook")) {
    existing.remove();
  }
  if (!feed?.outlook) return;
  if (!feedElement.querySelector(":scope > .opening")) return;
  if (feedElement.firstElementChild?.matches(".segunda-portada-head")) return;
  const html = outlookHtml(outlookVisibleItems(feed), Date.now());
  if (!html) return;
  const { anchor } = outlookAnchorInfo(feedElement);
  if (!anchor) return;
  const template = document.createElement("template");
  template.innerHTML = html;
  const node = template.content.firstElementChild;
  if (!node) return;
  anchor.after(node);
  readTracker.observe(node);
}

function settleOutlook() {
  const feedElement = main.querySelector(".feed");
  if (!feedElement) return;
  const node = feedElement.querySelector(":scope > .outlook");
  if (!node) return;
  if (feedElement.firstElementChild?.matches(".segunda-portada-head")) return;
  if (!feedElement.querySelector(":scope > .opening")) return;
  const { anchor } = outlookAnchorInfo(feedElement);
  if (!anchor || node.previousElementSibling === anchor) return;
  anchor.after(node);
}

async function loadOutlook(feed) {
  if (!feed) return;
  let data;
  try {
    data = await api.outlook();
  } catch (error) {
    console.warn("No se pudo cargar «Lo que casi nadie cuenta»", error);
    return;
  }
  if (feed !== state.feed) return;
  const feedElement = main.querySelector(".feed");
  if (feedElement) {
    const { anchor } = outlookAnchorInfo(feedElement);
    if (anchor && anchor.getBoundingClientRect().bottom < window.innerHeight) {
      return;
    }
  }
  const items = outlookItems({
    items: data?.poco_contadas ?? [],
    feedItems: feed.items,
  });
  feed.outlook = { items, newIds: new Set() };
  recordNewStories(feed.outlook, items);
  placeOutlook(feedElement, feed);
}

function paintFeedStories(feedElement, feed) {
  disconnectSegundaObserver();
  readTracker.clear();
  const mode = feedMode({
    onlyNew: onlyNewEnabled,
    items: feed.items,
    newIds: feed.newIds,
    segunda: feed.segunda ?? null,
  });
  if (mode.kind === "loading") {
    feedElement.innerHTML = `<div class="empty only-new-empty"><p>No hay noticias nuevas.</p></div><div id="load-area">${loadAreaContent(feed)}</div>`;
    if (mode.shouldLoad && !feed.done) void loadSegunda(feed);
    else observeSegundaLoad(feed, feedElement, feedElement.querySelector("#load-area"));
    return;
  }
  if (mode.kind === "error") {
    feedElement.innerHTML = `<div class="empty only-new-empty"><p>No hay noticias nuevas.</p></div><div id="load-area">${loadAreaContent(feed)}</div>`;
    return;
  }
  if (mode.kind === "empty") {
    feedElement.innerHTML = `<div class="empty only-new-empty"><p>No hay noticias nuevas.</p></div><div id="load-area">${loadAreaContent(feed)}</div>`;
    return;
  }
  if (mode.kind === "segunda") {
    const segunda = ensureSegunda(feed);
    const display = segundaDisplayItems(feed, mode);
    if (display.length === 0) {
      feedElement.innerHTML = `<div class="empty only-new-empty"><p>No hay noticias nuevas.</p></div><div id="load-area">${loadAreaContent(feed)}</div>`;
      return;
    }
    const nowMs = Date.now();
    const options = { highlightNew: true, newIds: segunda.newIds };
    const body = `${renderOpening(display[0], nowMs, options)}${renderCells(
      display.slice(1),
      nowMs,
      options,
    )}`;
    feedElement.innerHTML = `${segundaHeaderHtml(
      segundaKicker({ onlyNew: true, atTop: true }),
    )}${body}<div id="load-area">${loadAreaContent(feed)}</div>`;
    readTracker.observe(feedElement);
    return;
  }
  if (mode.items.length === 0) {
    feedElement.innerHTML = emptyFeed();
    return;
  }
  const items = mode.items;
  const nowMs = Date.now();
  const topOptions = { highlightNew: true, newIds: feed.newIds };
  const body = `${renderOpening(items[0], nowMs, topOptions)}${renderCells(
    items.slice(1),
    nowMs,
    topOptions,
  )}`;
  let segundaHtml = "";
  const segunda = feed.segunda;
  if (segunda?.loaded && Array.isArray(segunda.items) && segunda.items.length > 0) {
    const display = segundaDisplayItems(feed, mode);
    if (display.length > 0) {
      const options = { highlightNew: true, newIds: segunda.newIds };
      segundaHtml = `${segundaHeaderHtml(
        segundaKicker({ onlyNew: onlyNewEnabled, atTop: false }),
      )}${renderOpening(display[0], nowMs, options)}${renderCells(
        display.slice(1),
        nowMs,
        options,
      )}`;
    }
  }
  feedElement.innerHTML = `${body}${segundaHtml}<div id="load-area">${loadAreaContent(feed)}</div>`;
  readTracker.observe(feedElement);
  observeSegundaLoad(feed, feedElement, feedElement.querySelector("#load-area"));
}

function setOnlyNewEnabled(enabled) {
  onlyNewEnabled = Boolean(enabled);
  saveOnlyNew(onlyNewEnabled);
  document.querySelectorAll(".only-new-input").forEach((input) => {
    input.checked = onlyNewEnabled;
  });
  const current = main.querySelector(".feed");
  if (state.feed && current && Array.isArray(state.feed.items)) {
    paintFeed(current, state.feed);
  }
}

async function loadMore() {
  const feed = state.feed;
  if (!feed || feed.done) return;
  const segunda = ensureSegunda(feed);
  if (segunda.loading || !segunda.loaded || segunda.done) return;
  const button = document.getElementById("load-more");
  if (!button) return;
  segunda.loading = true;
  button.innerHTML = `${spinner()}Cargando…`;
  button.disabled = true;
  button.setAttribute("aria-busy", "true");

  try {
    const data = await api.stories(feed.key, { limit: feed.limit, offset: segunda.offset });
    if (feed !== state.feed) return;
    const items = data.items ?? [];
    const feedElement = main.querySelector(".feed");
    const area = feedElement?.querySelector("#load-area");
    if (!feedElement || !area) return;
    const shownIds = [...feedElement.querySelectorAll("[data-story]")].map((element) =>
      String(element.dataset.story),
    );
    segunda.items.push(...items);
    segunda.offset += items.length;
    segunda.done = items.length < feed.limit;
    recordNewStories(segunda, items);
    rememberStories(items);
    const display = segundaItems({
      items,
      shownIds,
      newIds: segunda.newIds,
      onlyNew: onlyNewEnabled,
    });
    let firstAdded = null;
    if (display.length > 0) {
      const template = document.createElement("template");
      template.innerHTML = renderCells(display, Date.now(), {
        highlightNew: true,
        newIds: segunda.newIds,
      });
      const nodes = [...template.content.children];
      area.before(...nodes);
      for (const node of nodes) {
        readTracker.observe(node);
        if (!firstAdded) {
          firstAdded = node.matches?.(".card") ? node : node.querySelector?.(".card");
        }
      }
    }
    segunda.loading = false;
    refreshLoadArea(feed);
    firstAdded?.querySelector(".card-title a")?.focus();
  } catch (error) {
    if (feed === state.feed) {
      showToastError(error);
      segunda.loading = false;
      refreshLoadArea(feed);
    }
  } finally {
    if (feed === state.feed) segunda.loading = false;
  }
}

function feedShellHtml(view, key) {
  return `<div class="wrap">
    <h1 class="visually-hidden">${esc(view ? view.name : key)}</h1>
    <div class="feed" aria-busy="true"></div>
  </div>`;
}

function saveFeedBackSnapshot() {
  if (!state.feed || !state.currentHash) return null;
  return {
    hash: state.currentHash,
    scrollY: window.scrollY,
    feed: {
      ...state.feed,
      items: [...state.feed.items],
      newIds: new Set(state.feed.newIds),
      segunda: state.feed.segunda
        ? {
            ...state.feed.segunda,
            items: [...(state.feed.segunda.items ?? [])],
            newIds: new Set(state.feed.segunda.newIds ?? []),
            loading: false,
          }
        : undefined,
    },
  };
}

function restoreFeedBackSnapshot(snapshot, token) {
  if (!isCurrent(token)) return;
  const feed = snapshot.feed;
  const view = state.views.find((item) => item.key === feed.key);
  renderedStories.clear();
  setDocumentTitle(view ? view.name : feed.key);
  main.innerHTML = feedShellHtml(view, feed.key);
  const feedElement = main.querySelector(".feed");
  feedElement.removeAttribute("aria-busy");
  state.feed = feed;
  rememberStories(feed.items);
  if (feed.segunda?.items?.length) rememberStories(feed.segunda.items);
  paintFeed(feedElement, feed);
  requestAnimationFrame(() => {
    if (!isCurrent(token)) return;
    window.scrollTo({ top: snapshot.scrollY });
    // Se abrió una ficha antes de que llegara la franja.
    if (feed.key === "general" && !feed.outlook) void loadOutlook(feed);
  });
}

async function renderFeed(key, token) {
  const view = state.views.find((item) => item.key === key);
  renderedStories.clear();
  setDocumentTitle(view ? view.name : key);
  main.innerHTML = feedShellHtml(view, key);
  const feedElement = main.querySelector(".feed");
  const cancelSkeleton = delayedSkeleton(feedElement, token, feedSkeleton());
  if (key === LIGA_VIEW) startLiga();

  try {
    const data = await api.stories(key, { limit: FEED_LIMIT, offset: 0 });
    cancelSkeleton();
    if (!isCurrent(token)) return;
    feedElement.removeAttribute("aria-busy");
    const items = data.items ?? [];
    state.feed = {
      key,
      limit: FEED_LIMIT,
      done: items.length < FEED_LIMIT,
      items,
      newIds: new Set(),
    };
    ensureSegunda(state.feed);
    if (items.length === 0) {
      feedElement.innerHTML = emptyFeed();
      placeLiga(feedElement, state.feed);
      return;
    }
    recordNewStories(state.feed, items);
    rememberStories(items);
    paintFeed(feedElement, state.feed);
    if (key === "general") void loadOutlook(state.feed);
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

/** Espera antes de la escena del logotipo, para que se vea primero la página quieta. */
const ABOUT_LOGO_DELAY_MS = 500;

async function renderAcerca(token) {
  if (!isCurrent(token)) return;
  setDocumentTitle("Acerca de");
  main.innerHTML = `<div class="wrap"><article class="about">
    <h1 class="about-logo"></h1>
    <p class="about-version">${esc(`${PROGRAM_NAME} ${PROGRAM_VERSION}`)}</p>
    <p class="about-synopsis">${esc(SINOPSIS_PROGRAMA)}</p>
    <p class="about-description">${esc(DESARROLLO_PROGRAMA)}</p>
    <div class="about-foot">
      <section>
        <h2>Créditos</h2>
        <p><strong>Jaime Alekos Miralles</strong></p>
        <p>Idea, diseño y dirección</p>
      </section>
      <section>
        <h2>Código</h2>
        <p><a href="${esc(REPOSITORY_URL)}#readme" target="_blank" rel="noopener">${esc(REPOSITORY_URL)}</a></p>
      </section>
    </div>
  </article></div>`;
  const title = main.querySelector(".about-logo");
  const logo = document.querySelector(".brand .logo").cloneNode(true);
  title.append(logo);
  setupLogo(title);
  setTimeout(() => playLogo(logo), ABOUT_LOGO_DELAY_MS);
}

/* ---------- detalle de historia ---------- */

function detailSkeleton() {
  return `<div class="sk sk-line sk-lead"></div><div class="sk sk-line sk-lead short"></div>
    ${'<div class="sk sk-line sk-row"></div>'.repeat(6)}`;
}

function redactionSources(redaction) {
  const sources = redaction?.sources;
  if (!Array.isArray(sources)) return [];
  return sources.filter(
    (source) => source && typeof source.name === "string" && source.name.trim(),
  );
}

function bindStoryMedia(section, story) {
  if (!section) return;
  let sortKey = "portada";
  let onlyChanged = false;
  loadPapers(); // La categoría de cada medio ordena el aviso de la gráfica.

  const columnFrom = (event) => {
    const column = event.target?.closest?.(".sm-col");
    if (!column || !section.contains(column)) return null;
    return column.dataset?.range !== undefined ? column : null;
  };

  const hideTip = () => {
    const tip = section.querySelector(".sm-tip");
    if (tip) tip.hidden = true;
  };

  const repaint = () => {
    const list = section.querySelector(".sm-list");
    const sportsIds = new Set(
      (state.papersSources ?? []).filter(sourceIsSports).map((source) => source.id),
    );
    if (list) list.innerHTML = listHtml(story, sortKey, onlyChanged, sportsIds);
    hideTip();
  };

  const showTip = (column) => {
    const chart = section.querySelector(".sm-chart");
    const tip = chart?.querySelector(".sm-tip");
    if (!chart || !tip) return;
    tip.textContent = "";
    const range = document.createElement("b");
    range.textContent = column.dataset.range ?? "";
    const count = document.createElement("span");
    count.textContent = column.dataset.count ?? "";
    const list = document.createElement("ul");
    for (const { clock, sources } of JSON.parse(column.dataset.lines ?? "[]")) {
      const item = document.createElement("li");
      if (clock) {
        const time = document.createElement("b");
        time.textContent = `${clock}:`;
        item.append(time, " ");
      }
      item.append(sources);
      list.append(item);
    }
    tip.append(range, count, list);
    tip.hidden = false;
    const chartRect = chart.getBoundingClientRect();
    const columnRect = column.getBoundingClientRect();
    const tipWidth = tip.getBoundingClientRect().width;
    const center = columnRect.left + columnRect.width / 2 - chartRect.left;
    const maxLeft = Math.max(0, chartRect.width - tipWidth);
    const left = Math.min(Math.max(center - tipWidth / 2, 0), maxLeft);
    tip.style.left = `${left}px`;
  };

  section.addEventListener("click", (event) => {
    // En pantallas táctiles, el toque muestra el aviso y otro toque fuera lo quita.
    const column = columnFrom(event);
    if (column) showTip(column);
    else hideTip();
    const button = event.target?.closest?.("[data-sort]");
    if (!button || !section.contains(button)) return;
    sortKey = button.dataset.sort || "portada";
    for (const other of section.querySelectorAll("[data-sort]")) {
      other.setAttribute(
        "aria-pressed",
        other.dataset.sort === sortKey ? "true" : "false",
      );
    }
    repaint();
  });

  section.addEventListener("change", (event) => {
    const checkbox = event.target?.closest?.(".sm-only input");
    if (!checkbox || !section.contains(checkbox)) return;
    onlyChanged = checkbox.checked;
    repaint();
  });

  section.addEventListener("pointerover", (event) => {
    const column = columnFrom(event);
    if (column) showTip(column);
  });

  section.addEventListener("pointerout", (event) => {
    if (columnFrom(event)) hideTip();
  });

  section.addEventListener("pointerleave", hideTip);

  section.addEventListener("focusin", (event) => {
    const column = columnFrom(event);
    if (column) showTip(column);
  });

  section.addEventListener("focusout", (event) => {
    if (columnFrom(event)) hideTip();
  });

  section.addEventListener("keydown", (event) => {
    if (event.key === "Escape") hideTip();
  });

  const onDocumentKey = (event) => {
    if (!section.isConnected) {
      document.removeEventListener("keydown", onDocumentKey);
      return;
    }
    if (event.key === "Escape") hideTip();
  };
  document.addEventListener("keydown", onDocumentKey);
}

function renderDetail(story, token) {
  if (!isCurrent(token)) return;
  const lead = story.lead;
  const photos = storyPhotos(story);
  const media = `${story.n_sources} medios`;
  const first = relativeTime(story.first_seen, Date.now());
  const updated = relativeTime(story.updated_at, Date.now());
  const redaction = storyRedaction(story);
  const sources = redaction ? redactionSources(redaction) : [];
  const shareIcons = shareIconsHtml({
    title: displayTitle(story),
    url: storyShareUrl(story.id, window.location),
  });
  setDocumentTitle(displayTitle(story));
  main.innerHTML = `<div class="wrap"><div class="detail">
    <a class="text-link back" href="#/v/general" id="back-link">← Volver</a>
    ${kicker(lead)}
    <h1>${esc(displayTitle(story))}</h1>
    <p class="meta detail-meta">${esc(media)} · visto por primera vez <time datetime="${esc(
      story.first_seen,
    )}" title="${esc(formatDateTime(story.first_seen))}">${esc(first)}</time>${
      updated
        ? ` · actualizada <time datetime="${esc(story.updated_at)}" title="${esc(
            formatDateTime(story.updated_at),
          )}">${esc(updated)}</time>`
        : ""
    }</p>
    ${galleryHtml(photos)}
    ${
      redaction
        ? `<p class="detail-standfirst">${esc(redaction.standfirst)}</p>
           <div class="redaccion-body">${redaction.paragraphs
             .map((paragraph) => `<p>${esc(paragraph)}</p>`)
             .join("")}</div>`
        : ""
    }
    <div class="redaccion-foot">
      ${
        sources.length
          ? `<p class="redaccion-sources"><span class="redaccion-sources-label">Fuentes:</span> ${sources
              .map((source) => esc(source.name))
              .join(", ")}</p>`
          : ""
      }
      ${shareIcons}
    </div>
    ${storyMediaHtml(story)}
  </div></div>`;
  const figure = main.querySelector(".detail-figure");
  if (figure) bindGallery(figure, photos);
  const mediaSection = main.querySelector(".sm");
  if (mediaSection) bindStoryMedia(mediaSection, story);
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
      const message = data.ignored_terms
        ? '<p>Las palabras muy cortas o comunes no cuentan en la búsqueda. Escribe al menos un término de 3 letras (o una sigla en mayúsculas, como PP o UE).</p>'
        : `<p>Ningún titular contiene «${esc(q)}».</p>`;
      container.innerHTML = `<div class="empty">${message}</div>`;
      return;
    }
    container.innerHTML = `<p class="meta">${items.length} titulares</p><ol class="search-list">${items
      .map((article) => {
        const when = article.published_at || article.first_seen;
        return `<li>
          <span class="label">${esc(bylineText(article.source_name, article.author))}</span>
          <a class="row-link" href="${esc(article.url)}" target="_blank" rel="noopener">${highlightHtml(article.title, q)}${externalHint()}</a>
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
    const sources = await api.publicSources();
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
  return `<a class="chip" href="#/historia/${article.story_id}" title="${esc(info.names.join(", "))}">${info.count} medios<span class="visually-hidden"> — comparar titulares</span></a>`;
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
    <h2 class="paper-lead-title"><a href="${esc(article.url)}" target="_blank" rel="noopener">${esc(article.title)}${externalHint()}</a></h2>
    ${article.summary ? `<p class="paper-lead-sum">${esc(article.summary)}</p>` : ""}
    ${paperByline(article)}
    ${paperChipSlot(article)}
  </article>`;
}

function paperCard(article) {
  return `<article class="paper-item paper-card" data-article="${article.id}">
    <div class="paper-card-body">
      <h3 class="paper-card-title"><a href="${esc(article.url)}" target="_blank" rel="noopener">${esc(article.title)}${externalHint()}</a></h3>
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
    <h3 class="paper-row-title"><a href="${esc(article.url)}" target="_blank" rel="noopener">${esc(article.title)}${externalHint()}</a></h3>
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
      source.ideology
        ? `<p class="paper-ideology">Línea: ${esc(source.ideology_label ?? source.ideology)}</p>`
        : ""
    }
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

async function renderOpinion(token) {
  setDocumentTitle("Opinión");
  main.innerHTML = `<div class="wrap"><div class="opinion-root" aria-busy="true"></div></div>`;
  const container = main.querySelector(".opinion-root");
  const cancelSkeleton = delayedSkeleton(container, token, opinionSkeleton());
  try {
    const data = await api.opinion();
    cancelSkeleton();
    if (!isCurrent(token)) return;
    container.removeAttribute("aria-busy");
    container.innerHTML = opinionHtml(data);
    wireOpinion(container, data.page);
  } catch (error) {
    cancelSkeleton();
    if (!isCurrent(token)) return;
    container.removeAttribute("aria-busy");
    showError(container, "No se pudo cargar la opinión", apiMessage(error), {
      retry: () => route(),
    });
  }
}

/* ---------- editorial ---------- */

function editorialSkeleton() {
  return '<div class="sk sk-line sk-row"></div>'.repeat(6);
}

function wireEditorialMore(container, data, token) {
  const initial = Array.isArray(data?.items) ? data.items : [];
  const seen = new Set(initial.map((item) => item?.id));
  let offset = initial.length;
  container.addEventListener("click", (event) => {
    const button = event.target?.closest?.("[data-editorial-more]");
    if (!button || button.disabled) return;
    const list = container.querySelector("[data-editorial-list]");
    const moreRow = container.querySelector("[data-editorial-more-row]");
    if (!list || !moreRow) return;
    button.disabled = true;
    void (async () => {
      try {
        const next = await api.editorial({
          limit: EDITORIAL_PAGE,
          offset,
        });
        if (!isCurrent(token)) return;
        const items = Array.isArray(next?.items) ? next.items : [];
        offset += items.length;
        const fresh = items.filter((item) => {
          const id = item?.id;
          if (seen.has(id)) return false;
          seen.add(id);
          return true;
        });
        for (const day of editorialDays(fresh)) {
          // El primer día de la página nueva suele continuar el último ya pintado.
          const painted = list.querySelector(
            `[data-editorial-day="${day.key}"] [data-editorial-day-list]`,
          );
          if (painted) {
            painted.insertAdjacentHTML("beforeend", editorialItemsHtml(day.items));
          } else {
            list.insertAdjacentHTML("beforeend", editorialDayHtml(day));
          }
        }
        const total = next?.total ?? data?.total;
        moreRow.innerHTML = items.length ? editorialMoreHtml(total, offset) : "";
      } catch (error) {
        if (!isCurrent(token)) return;
        button.disabled = false;
        showToastError(error);
      }
    })();
  });
}

async function renderEditorial(token) {
  setDocumentTitle("Editorial");
  main.innerHTML = `<div class="wrap"><div class="editorial-root" aria-busy="true"></div></div>`;
  const container = main.querySelector(".editorial-root");
  const cancelSkeleton = delayedSkeleton(container, token, editorialSkeleton());
  try {
    const data = await api.editorial({
      limit: EDITORIAL_PAGE,
      offset: 0,
    });
    cancelSkeleton();
    if (!isCurrent(token)) return;
    container.removeAttribute("aria-busy");
    container.innerHTML = editorialHtml(data);
    wireEditorialMore(container, data, token);
  } catch (error) {
    cancelSkeleton();
    if (!isCurrent(token)) return;
    container.removeAttribute("aria-busy");
    showError(container, "No se pudo cargar Editorial", apiMessage(error), {
      retry: () => route(),
    });
  }
}

/* ---------- Termómetro ---------- */

function thermometerSkeleton() {
  return '<div class="sk sk-line sk-row"></div>'.repeat(6);
}

async function renderThermometer(token) {
  setDocumentTitle("Termómetro");
  main.innerHTML = `<div class="wrap"><div class="thermo-root" aria-busy="true"></div></div>`;
  const container = main.querySelector(".thermo-root");
  const cancelSkeleton = delayedSkeleton(container, token, thermometerSkeleton());
  try {
    const data = await api.outlook();
    cancelSkeleton();
    if (!isCurrent(token)) return;
    container.removeAttribute("aria-busy");
    container.innerHTML = thermometerHtml(data?.termometro);
  } catch (error) {
    cancelSkeleton();
    if (!isCurrent(token)) return;
    container.removeAttribute("aria-busy");
    showError(container, "No se pudo cargar el Termómetro", apiMessage(error), {
      retry: () => route(),
    });
  }
}

/* ---------- La Liga y Champions, dentro de Deportes ---------- */

const LIGA_VIEW = "deportes";
const VIDEO_FOCUSABLE = [
  '[aria-label="Jornada anterior"]',
  '[aria-label="Jornada siguiente"]',
  "[data-video-round]",
  "[data-video-team]",
];

function hashSegments(hash) {
  return hash.replace(/^#\/?/, "").split("/").filter(Boolean);
}

function openVideoStandings(container) {
  if (window.matchMedia?.("(min-width: 1000px)")?.matches) {
    const details = container.querySelector(".video-standings");
    if (details) details.open = true;
  }
}

function paintLigaBlock(block) {
  const { node, data, segments } = block;
  node.innerHTML = videoHtml(data, parseVideoRoute(segments) ?? {}, {
    storedTeam: loadVideoTeam(data?.id),
  });
  openVideoStandings(node);
  wireVideo(node, data, { navigate: (hash) => navigateLigaBlock(block, hash) });
}

/** Un bloque por competición: cada uno carga, falla y se repinta por su cuenta. */
async function loadLigaBlock(liga, block) {
  const { node } = block;
  node.setAttribute("aria-busy", "true");
  node.innerHTML = videoSkeletonHtml();
  try {
    const data = await api.videoCompetition(block.id);
    if (liga !== state.liga) return;
    if (!data?.matches?.length) {
      node.hidden = true;
      return;
    }
    block.data = data;
    paintLigaBlock(block);
  } catch (error) {
    if (liga !== state.liga) return;
    showError(node, `No se pudo cargar ${block.name}`, apiMessage(error), {
      retry: () => loadLigaBlock(liga, block),
    });
  } finally {
    node.removeAttribute("aria-busy");
  }
}

async function loadLiga(liga, link) {
  try {
    const response = await api.videos();
    if (liga !== state.liga) return;
    const route = parseVideoRoute(link ?? []);
    const competitions = Array.isArray(response?.competitions) ? response.competitions : [];
    const linked = link ? (route?.competition ?? competitions[0]?.id) : null;
    liga.blocks = competitions.map(({ id, name }) => {
      const node = document.createElement("section");
      node.className = "video-root";
      node.setAttribute("aria-label", name);
      return { id, name, node, segments: id === linked ? link : [], data: null };
    });
    liga.node.replaceChildren(...liga.blocks.map((block) => block.node));
    await Promise.all(liga.blocks.map((block) => loadLigaBlock(liga, block)));
    // Con todos pintados: el alto de los de arriba ya no mueve al que se busca.
    if (liga === state.liga) {
      liga.blocks.find((block) => block.id === linked)?.node.scrollIntoView();
    }
  } catch (error) {
    if (liga !== state.liga) return;
    showError(liga.node, "No se pudieron cargar las competiciones", apiMessage(error), {
      retry: () => loadLiga(liga, link),
    });
  }
}

/** Otra jornada o equipo: solo se repinta su bloque. */
function navigateLigaBlock(block, hash) {
  const { node } = block;
  block.segments = hashSegments(hash);
  // Repintar destruye el control que tenía el foco: se devuelve a su equivalente.
  const focused = document.activeElement;
  const focusSelector = node.contains(focused)
    ? VIDEO_FOCUSABLE.find((selector) => focused.matches(selector))
    : null;
  paintLigaBlock(block);
  if (focusSelector) {
    const target = node.querySelector(focusSelector);
    (target?.disabled ? node.querySelector("[data-video-round]") : target)
      ?.focus({ preventScroll: true });
  }
  // Al elegir equipo en la clasificación, los partidos pueden quedar fuera de la vista.
  if (node.querySelector(".video-controls")?.getBoundingClientRect().bottom < 0) {
    node.scrollIntoView();
  }
}

/** Bloques nuevos para esta visita a Deportes, con la jornada o el equipo de un enlace si lo hay. */
function startLiga() {
  const node = document.createElement("div");
  node.className = "video-blocks";
  const link = state.ligaLink;
  state.ligaLink = null;
  state.liga = { node, blocks: [] };
  void loadLiga(state.liga, link);
}

/** Coloca los bloques tras la noticia de apertura; `paintFeed` lo suelta al repintar. */
function placeLiga(feedElement, feed) {
  const liga = state.liga;
  if (feed.key !== LIGA_VIEW || !liga) return;
  // Un vídeo abierto volvería a arrancar solo al recolocar los bloques.
  for (const block of liga.blocks) {
    if (block.data && block.node.querySelector("iframe")) paintLigaBlock(block);
  }
  const opening = feedElement.querySelector(":scope > .opening");
  if (opening) opening.after(liga.node);
  else feedElement.prepend(liga.node);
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
      api.publicSources(),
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

/** Titulares de los medios de un punto, con enlace: mismo formato que la antigua ventanita. */
function digestSourcesHtml(item, id) {
  const lines = item.sources
    .map((source) => {
      const name = `<strong>${esc(source.name)}</strong>`;
      if (!source.title) return `<p>${name}</p>`;
      if (!source.url) return `<p>${name} – ${esc(source.title)}</p>`;
      return `<p>${name} – <a href="${esc(source.url)}" target="_blank" rel="noopener">${esc(source.title)}${externalHint()}</a></p>`;
    })
    .join("");
  return `<div class="digest-sources" id="${esc(id)}" hidden>${lines}</div>`;
}

function digestTextHtml(item) {
  const text = esc(item.text);
  if (item.storyId) {
    return `<p class="digest-text"><a class="digest-link" href="#/historia/${encodeURIComponent(String(item.storyId))}">${text}</a></p>`;
  }
  return `<p class="digest-text">${text}</p>`;
}

/** Punto del resumen; «N medios» despliega la lista y la repliega. En Medio ya se ve entera. */
function digestLineHtml(item, mode, index) {
  if (item.sources.length === 0) return digestTextHtml(item);
  const count = digestCountLabel(item.sources.length);
  if (mode === "medium") {
    return `<div class="digest-text-wrap">
      ${digestTextHtml(item)}
      <p class="digest-count-line"><span class="digest-count">${count}</span></p>
    </div>`;
  }
  const listId = `digest-sources-${index}`;
  return `<div class="digest-text-wrap">
    ${digestTextHtml(item)}
    <p class="digest-count-line"><button type="button" class="digest-count" data-digest-sources aria-expanded="false" aria-controls="${listId}">${count}<span class="visually-hidden" data-digest-sources-label> — ver los medios</span></button></p>
    ${digestSourcesHtml(item, listId)}
  </div>`;
}

function digestArticlesHtml(sources) {
  const withTitle = sources.filter((source) => source.title && source.url);
  if (withTitle.length === 0) return "";
  return `<ul class="digest-articles">${withTitle
    .map(
      (source) => `<li>
        <span class="digest-article-source">${esc(source.name)}</span>
        <div>
          <a href="${esc(source.url)}" target="_blank" rel="noopener">${esc(source.title)}${externalHint()}</a>
          ${source.summary ? `<p class="digest-article-summary">${esc(source.summary)}</p>` : ""}
        </div>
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
              ${digestLineHtml(item, mode, number)}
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

async function renderDigestView({ token, title, backHref = null, missingText, load, weeklyLink = false }) {
  setDocumentTitle(title);
  main.innerHTML = `<div class="wrap"><div class="digest">
    ${backHref ? `<a class="text-link back" href="${esc(backHref)}">← Archivo</a>` : ""}
    <div class="title-row"><h1>${esc(title)}</h1>${
      weeklyLink
        ? '<a class="text-link weekly-link" href="#/resumen/semana">Resumen semanal</a>'
        : ""
    }</div>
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

  // «N medios» despliega y repliega la lista; el contenido se repinta al cambiar de modo.
  content.addEventListener("click", (event) => {
    const button = event.target.closest?.("[data-digest-sources]");
    if (!button) return;
    const id = button.getAttribute("aria-controls");
    const list = id ? document.getElementById(id) : null;
    if (!list) return;
    const open = button.getAttribute("aria-expanded") === "true";
    button.setAttribute("aria-expanded", open ? "false" : "true");
    const label = button.querySelector("[data-digest-sources-label]");
    if (label) label.textContent = open ? " — ver los medios" : " — ocultar los medios";
    list.hidden = open;
  });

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
    weeklyLink: true,
  });
}

/* ---------- resumen semanal ---------- */

function weeklySourcesHtml(item) {
  const articles = Array.isArray(item?.articles) ? item.articles : [];
  if (articles.length === 0) return "";
  const links = articles
    .map(
      (article) =>
        `<a href="${esc(article.url)}" target="_blank" rel="noopener">${esc(article.source_name)}</a>`,
    )
    .join(" · ");
  return `<p class="story-sources">En: ${links}</p>`;
}

function weeklyListHtml(data) {
  const items = Array.isArray(data?.items) ? data.items : [];
  if (items.length === 0) {
    return '<div class="empty"><p>Este resumen semanal no tiene historias.</p></div>';
  }
  return `<ol class="weekly-list">${items
    .map(
      (item) => `
      <li class="weekly-item">
        <h2 class="weekly-story-title"><a href="#/historia/${esc(item.story_id)}">${esc(item.title)}</a></h2>
        <p class="meta">${item.n_sources === 1 ? "1 medio" : `${Number(item.n_sources) || 0} medios`}</p>
        ${weeklySourcesHtml(item)}
      </li>`,
    )
    .join("")}</ol>`;
}

async function renderWeekly(token, day) {
  setDocumentTitle("Resumen semanal");
  main.innerHTML = `<div class="wrap"><div class="digest weekly">
    <a class="text-link back" href="#/resumen">← Resumen del día</a>
    <div class="title-row"><h1>Resumen semanal</h1></div>
    <div class="weekly-controls"></div>
    <div class="weekly-content" aria-busy="true"></div>
  </div></div>`;
  const content = main.querySelector(".weekly-content");
  const controls = main.querySelector(".weekly-controls");
  const cancelSkeleton = delayedSkeleton(content, token, digestSkeleton());

  let weeks = [];
  try {
    weeks = weeksNewestFirst((await api.weekly()).items);
  } catch {
    /* Sin la lista, el resumen concreto sigue siendo legible. */
  }

  let data = null;
  let missing = false;
  try {
    data = day ? await api.weeklyForDay(day) : await api.weeklyLatest();
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) missing = true;
    else {
      cancelSkeleton();
      if (!isCurrent(token)) return;
      content.removeAttribute("aria-busy");
      showError(content, "No se pudo cargar el resumen semanal", apiMessage(error), {
        retry: () => route(),
      });
      return;
    }
  }
  cancelSkeleton();
  if (!isCurrent(token)) return;
  content.removeAttribute("aria-busy");

  if (data) {
    main.querySelector(".title-row h1").textContent = weekTitle(data.day);
  }
  if (weeks.length > 0) {
    const current = data?.day ?? weeks[0].day;
    controls.innerHTML = `<label class="visually-hidden" for="weekly-day">Semana</label>
      <select id="weekly-day" class="weekly-select">${weeks
        .map(
          (item) =>
            `<option value="${esc(item.day)}"${item.day === current ? " selected" : ""}>${esc(weekRangeLabel(item.day))}</option>`,
        )
        .join("")}</select>`;
    controls.querySelector("#weekly-day").addEventListener("change", (event) => {
      location.hash = weekHref(event.target.value);
    });
  }

  if (missing) {
    content.innerHTML =
      '<div class="empty"><p>No hay resumen de esa semana.</p></div>';
    return;
  }
  if (!data) {
    content.innerHTML =
      '<div class="empty"><p>El primer resumen semanal se publica el domingo a las 9:00.</p></div>';
    return;
  }
  content.innerHTML = weeklyListHtml(data);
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
    ["editorial", "Importancia en portadas"],
    ["freshness", "Frescura"],
  ];
  const sum = Number(weights.editorial) + Number(weights.freshness);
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

function proxyModeOptions(selected) {
  const current = PROXY_MODES.some((mode) => mode.value === selected) ? selected : "auto";
  return PROXY_MODES.map(
    (mode) =>
      `<option value="${esc(mode.value)}"${mode.value === current ? " selected" : ""}>${esc(mode.label)}</option>`,
  ).join("");
}

function ideologyOptions(selected) {
  const current = IDEOLOGY_OPTIONS.some((item) => item.value === selected)
    ? selected
    : "";
  return IDEOLOGY_OPTIONS.map(
    (item) =>
      `<option value="${esc(item.value)}"${item.value === current ? " selected" : ""}>${esc(item.label)}</option>`,
  ).join("");
}

function sourceRow(source) {
  const cadence = source.cadence_min == null ? "" : source.cadence_min;
  const mode = PROXY_MODES.some((item) => item.value === source.proxy_mode)
    ? source.proxy_mode
    : "auto";
  const ideology = source.ideology ?? "";
  const until = proxyUntilText(source.proxy_until);
  return `<div class="source-row${source.enabled ? "" : " is-disabled"}" data-source-id="${esc(source.id)}">
    <div class="source-id">
      <span class="source-name">${esc(source.name)}</span>
      <span class="source-category">${esc(source.category)}</span>
      ${until ? `<span class="source-proxy-until">${esc(until)}</span>` : ""}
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
    <div class="source-ideology">
      <span class="source-ideology-text" aria-hidden="true">Línea ideológica</span>
      <select id="source-ideology-${esc(source.id)}" data-source-ideology data-previous="${esc(ideology)}" aria-label="Línea ideológica de ${esc(source.name)}">${ideologyOptions(ideology)}</select>
    </div>
    <div class="source-proxy">
      <span class="source-proxy-text" aria-hidden="true">Descarga</span>
      <select id="source-proxy-${esc(source.id)}" data-source-proxy data-previous="${esc(mode)}" aria-label="Descarga de ${esc(source.name)}">${proxyModeOptions(source.proxy_mode)}</select>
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
  const needsProxy = card.needsProxy
    ? `<div class="callout callout-warn" role="status"><p>Este periódico solo se ha podido leer a través del proxy</p></div>`
    : "";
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
    ${needsProxy}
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

function sourcesPageHtml(sources, proxy) {
  const missing = proxyMissingNote(proxy);
  return `<h2 class="admin-title" tabindex="-1">Periódicos</h2>
    <p class="section-desc">Los cambios se guardan al momento. La cadencia propia sustituye a la general; vacía, usa la general.</p>
    ${missing ? `<p class="help source-proxy-note">${esc(missing)}</p>` : ""}
    ${sourceAddSectionHtml()}
    <div id="source-proposal"></div>
    <div class="source-list">
      <div class="source-head" aria-hidden="true">
        <span>Medio</span><span>Recoger</span><span>Cadencia propia</span><span>Línea ideológica</span><span>Descarga</span><span>Acción</span>
      </div>
      ${sources.map(sourceRow).join("")}
    </div>`;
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

function myPapersSectionHtml(sources, excluded, orders) {
  if (sources === null) {
    return `<section class="settings-section" id="section-my-papers" aria-labelledby="h-my-papers">
      <div class="section-head"><h2 id="h-my-papers">Mis periódicos</h2></div>
      <div class="alert" role="alert"><p class="alert-title">No se pudieron cargar tus periódicos</p><p>${esc(excluded)}</p></div>
    </section>`;
  }
  const categories = myPapersGroups(sources, excluded, orders);
  return `<section class="settings-section" id="section-my-papers" aria-labelledby="h-my-papers">
    <div class="section-head">
      <h2 id="h-my-papers">Mis periódicos</h2>
      <p class="section-desc">Se guarda, pero ahora no cambia nada: la web sale igual para todos, sin personalizar.</p>
    </div>
    <div class="papers-groups" data-paper-groups>${paperGroupsHtml(categories)}</div>
    <p class="section-error" role="alert" hidden></p>
    <p class="visually-hidden" aria-live="polite" data-paper-announce></p>
  </section>`;
}

function paperGroupsHtml(categories) {
  return categories
    .map((category) => {
      const groups = category.groups
        .map((group) => {
          const empty =
            group.key === "active"
              ? "No hay periódicos en tu portada."
              : "No hay periódicos desactivados.";
          const groupId = `${category.key}:${group.key}`;
          return `<p class="papers-group">${group.label}</p>
            <div class="source-list" data-paper-group="${esc(groupId)}">${
              group.items.length
                ? group.items.map((item) => myPaperRow(item, group.key)).join("")
                : `<p class="empty-inline">${empty}</p>`
            }</div>`;
        })
        .join("");
      return `<div class="papers-category" data-paper-category="${esc(category.key)}">
        <p class="papers-category-label">${esc(category.label)}</p>
        ${groups}
      </div>`;
    })
    .join("");
}

function myPaperRow(source, groupKey) {
  const active = groupKey === "active";
  const handle = active
    ? `<button type="button" class="paper-handle" data-paper-handle aria-label="Mover ${esc(source.name)}: arrastra o usa las flechas arriba y abajo"><span aria-hidden="true">⠿</span></button>`
    : "";
  return `<div class="source-row source-row-feed source-row-paper${
    active ? "" : " no-handle"
  }" data-source-id="${esc(source.id)}">
    ${handle}
    <div class="source-id">
      <span class="source-name">${esc(source.name)}</span>
    </div>
    <label class="switch">
      <input type="checkbox" role="switch" data-feed-toggle${source.inFeed ? " checked" : ""} aria-label="En mi portada: ${esc(source.name)}">
      <span class="switch-track" aria-hidden="true"></span>
      <span class="switch-text" aria-hidden="true">En mi portada</span>
    </label>
  </div>`;
}

function wireMyPapers(container, sources, excluded, orders) {
  const section = container.querySelector("#section-my-papers");
  if (!section) return;
  const host = section.querySelector("[data-paper-groups]");
  const live = section.querySelector("[data-paper-announce]");
  if (!host) return;
  const sourceById = new Map(
    (Array.isArray(sources) ? sources : []).map((source) => [source.id, source]),
  );
  let currentExcluded = Array.isArray(excluded) ? [...excluded] : [];
  // Las listas de cada categoría se completan con los activados que la API
  // manda en el resto, para que activar uno lo deje al final de verdad.
  let currentOrders = Object.fromEntries(
    myPapersGroups(sources, currentExcluded, orders).map((category) => [
      category.key,
      category.groups[0].items.map((item) => item.id),
    ]),
  );
  let busy = false;
  let drag = null;

  const render = (focus = null) => {
    host.innerHTML = paperGroupsHtml(
      myPapersGroups(sources, currentExcluded, currentOrders),
    );
    if (!focus) return;
    const row = [...host.querySelectorAll(".source-row")].find(
      (item) => item.dataset.sourceId === focus.id,
    );
    if (!row) return;
    const target =
      focus.kind === "toggle"
        ? row.querySelector("[data-feed-toggle]")
        : row.querySelector("[data-paper-handle]");
    target?.focus();
  };

  const focusedControl = () => {
    const element = document.activeElement;
    const row = element?.closest?.(".source-row");
    if (!row) return null;
    return {
      id: row.dataset.sourceId,
      kind: element.matches("[data-feed-toggle]") ? "toggle" : "handle",
    };
  };

  const persist = async (nextExcluded, nextOrders, announcement) => {
    const focus = focusedControl();
    if (busy) {
      // Un guardado en curso: se descarta este cambio y se repinta para no dejar un interruptor falso.
      render(focus);
      return;
    }
    busy = true;
    const previous = { excluded: currentExcluded, orders: currentOrders };
    currentExcluded = nextExcluded;
    currentOrders = nextOrders;
    render(focus);
    try {
      await api.saveMySources(currentExcluded, currentOrders);
      clearSectionError(section);
      invalidateFeedCache();
      if (announcement && live) live.textContent = announcement;
    } catch (error) {
      currentExcluded = previous.excluded;
      currentOrders = previous.orders;
      render(focus);
      sectionError(section, apiMessage(error));
    } finally {
      busy = false;
    }
  };

  const nameOf = (id) => sourceById.get(id)?.name ?? id;

  host.addEventListener("change", (event) => {
    const checkbox = event.target.closest("[data-feed-toggle]");
    if (!checkbox) return;
    const row = checkbox.closest(".source-row");
    const id = row.dataset.sourceId;
    const category = sourceById.get(id)?.category;
    const wanted = checkbox.checked;
    const next = wanted
      ? activatePaper(currentExcluded, currentOrders, id, category)
      : deactivatePaper(currentExcluded, currentOrders, id);
    const announcement = `${nameOf(id)} ${wanted ? "activado" : "desactivado"}.`;
    persist(next.excluded, next.orders, announcement);
  });

  host.addEventListener("keydown", (event) => {
    const handle = event.target.closest("[data-paper-handle]");
    if (!handle) return;
    if (event.key !== "ArrowUp" && event.key !== "ArrowDown") return;
    event.preventDefault();
    const row = handle.closest(".source-row");
    const category = row.closest("[data-paper-category]")?.dataset.paperCategory;
    const id = row.dataset.sourceId;
    const order = currentOrders[category] ?? [];
    const from = order.indexOf(id);
    const to = from + (event.key === "ArrowUp" ? -1 : 1);
    if (from < 0 || to < 0 || to >= order.length) return;
    const nextOrders = {
      ...currentOrders,
      [category]: movePaper(order, id, to),
    };
    const announcement = `${nameOf(id)} movido a la posición ${to + 1}.`;
    persist(currentExcluded, nextOrders, announcement);
  });

  const activeRows = (category) => {
    const list = [...host.querySelectorAll(".source-list")].find(
      (item) => item.dataset.paperGroup === `${category}:active`,
    );
    return list ? [...list.querySelectorAll(".source-row")] : [];
  };

  // Coloca la fila arrastrada delante de la primera fila cuyo centro queda por debajo del puntero.
  const moveDraggedRow = (pointerY) => {
    const others = drag.rows.filter((row) => row !== drag.row);
    const before = others.find((row) => {
      const rect = row.getBoundingClientRect();
      return pointerY < rect.top + rect.height / 2;
    });
    if (before) {
      if (drag.row.nextElementSibling !== before) before.before(drag.row);
    } else if (others.length > 0 && others[others.length - 1].nextElementSibling !== drag.row) {
      others[others.length - 1].after(drag.row);
    }
  };

  const finishDrag = (event, cancelled) => {
    if (!drag || event.pointerId !== drag.pointerId) return;
    document.removeEventListener("pointermove", onPointerMove);
    document.removeEventListener("pointerup", onPointerUp);
    document.removeEventListener("pointercancel", onPointerCancel);
    const { id, row, category } = drag;
    drag = null;
    row.classList.remove("is-dragging");
    host.classList.remove("is-reordering");
    const index = activeRows(category).indexOf(row);
    const order = currentOrders[category] ?? [];
    if (cancelled || index < 0 || index === order.indexOf(id)) {
      render({ id, kind: "handle" });
      return;
    }
    const nextOrders = {
      ...currentOrders,
      [category]: movePaper(order, id, index),
    };
    const announcement = `${nameOf(id)} movido a la posición ${index + 1}.`;
    persist(currentExcluded, nextOrders, announcement);
  };

  const onPointerMove = (event) => {
    if (!drag || event.pointerId !== drag.pointerId) return;
    moveDraggedRow(event.clientY);
  };
  const onPointerUp = (event) => finishDrag(event, false);
  const onPointerCancel = (event) => finishDrag(event, true);

  host.addEventListener("pointerdown", (event) => {
    const handle = event.target.closest("[data-paper-handle]");
    if (!handle || busy || drag || event.button > 0) return;
    const row = handle.closest(".source-row");
    if (!row) return;
    const category = row.closest("[data-paper-category]")?.dataset.paperCategory;
    // Sin el comportamiento por defecto no hay selección de texto; el foco se da a mano.
    event.preventDefault();
    handle.focus();
    handle.setPointerCapture?.(event.pointerId);
    drag = {
      id: row.dataset.sourceId,
      row,
      category,
      rows: activeRows(category),
      pointerId: event.pointerId,
    };
    row.classList.add("is-dragging");
    host.classList.add("is-reordering");
    document.addEventListener("pointermove", onPointerMove);
    document.addEventListener("pointerup", onPointerUp);
    document.addEventListener("pointercancel", onPointerCancel);
  });
}

function invalidateFeedCache() {
  state.feed = null;
  if (state.papersOpen) loadPapers({ force: true });
  else state.papersSources = null;
}

/* ---------- API pública ---------- */

function apiRequestFormHtml() {
  return `<form class="settings-section api-request" id="api-request-form" aria-labelledby="h-api-request" novalidate>
    <div class="section-head"><h2 id="h-api-request">Pedir acceso</h2></div>
    <div class="setting-row">
      <div class="setting-text">
        <label class="setting-label" for="api-name">Nombre</label>
        <p class="setting-desc" id="api-name-desc">Entre 2 y 80 caracteres.</p>
      </div>
      <div class="setting-control">
        <input type="text" id="api-name" autocomplete="name" aria-describedby="api-name-desc">
      </div>
    </div>
    <div class="setting-row">
      <div class="setting-text">
        <label class="setting-label" for="api-email">Correo</label>
        <p class="setting-desc" id="api-email-desc">La clave se envía a este correo si se aprueba la solicitud.</p>
      </div>
      <div class="setting-control">
        <input type="email" id="api-email" autocomplete="email" aria-describedby="api-email-desc">
      </div>
    </div>
    <div class="setting-row">
      <div class="setting-text">
        <label class="setting-label" for="api-purpose">Para qué la quieres</label>
        <p class="setting-desc" id="api-purpose-desc">Entre 10 y 1000 caracteres.</p>
      </div>
      <div class="setting-control">
        <textarea id="api-purpose" rows="4" aria-describedby="api-purpose-desc"></textarea>
      </div>
    </div>
    <p class="form-error" role="alert" hidden></p>
    <div class="section-foot">
      <span class="save-status" role="status"></span>
      <button type="submit" class="btn btn-primary" id="api-request-submit">Solicitar acceso</button>
    </div>
  </form>`;
}

async function renderApiPage(token) {
  setDocumentTitle("API y RSS");
  const examples = apiExamples(location.origin);
  main.innerHTML = `<div class="wrap"><article class="api-page">
    <h1 class="api-title">API y RSS</h1>
    <p class="section-desc">La API pública devuelve los grupos de titulares —las historias que dan dos o más medios— con el titular generado, los medios y sus enlaces. El RSS trae las 50 historias más recientes.</p>

    <section class="api-offer" aria-labelledby="h-api-offer">
      <h2 id="h-api-offer">Qué ofrece</h2>
      <ul>
        <li>Grupos con titular generado (si existe) y el titular de cada medio.</li>
        <li>Filtros por fecha y por palabra en el titular.</li>
        <li>Un RSS 2.0 listo para cualquier lector.</li>
      </ul>
    </section>

    <section class="api-examples" aria-labelledby="h-api-examples">
      <h2 id="h-api-examples">Ejemplos</h2>
      <p class="api-example-label">Historias por palabra:</p>
      <pre class="api-example"><code>${esc(examples.stories)}</code></pre>
      <p class="api-example-label">RSS:</p>
      <pre class="api-example"><code>${esc(examples.rss)}</code></pre>
      <p class="help">La clave va en la cabecera <code>X-API-Key</code> o, en el RSS, como <code>?key=</code>.</p>
    </section>

    <div id="api-request-result" aria-live="polite"></div>
    ${apiRequestFormHtml()}
  </article></div>`;

  const form = main.querySelector("#api-request-form");
  const nameInput = main.querySelector("#api-name");
  const emailInput = main.querySelector("#api-email");
  const purposeInput = main.querySelector("#api-purpose");
  const error = form.querySelector(".form-error");
  const button = main.querySelector("#api-request-submit");
  const result = main.querySelector("#api-request-result");

  for (const input of [nameInput, emailInput, purposeInput]) {
    input.addEventListener("input", () => clearFieldError(input));
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    error.hidden = true;
    for (const input of [nameInput, emailInput, purposeInput]) clearFieldError(input);
    const problem = requestProblem({
      name: nameInput.value,
      email: emailInput.value,
      purpose: purposeInput.value,
    });
    if (problem) {
      const target = { name: nameInput, email: emailInput, purpose: purposeInput }[problem.field];
      setFieldError(target, problem.message);
      target.focus();
      return;
    }
    setButtonBusy(button, true, "Enviando…");
    try {
      await api.requestApiAccess(
        nameInput.value.trim(),
        emailInput.value.trim(),
        purposeInput.value.trim(),
      );
      if (!isCurrent(token)) return;
      form.hidden = true;
      result.innerHTML = `<div class="callout callout-ok" role="status">
        <p class="callout-title">Solicitud enviada. Si se aprueba, la clave llega por correo.</p>
      </div>`;
      result.scrollIntoView?.({ block: "nearest" });
    } catch (failure) {
      if (!isCurrent(token)) return;
      error.textContent = apiMessage(failure);
      error.hidden = false;
    } finally {
      setButtonBusy(button, false);
    }
  });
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
    const [settings, papersResult] = await Promise.all([
      api.settings(),
      papers,
    ]);
    const [sources, mine] = papersResult.error ? [null, null] : papersResult;
    cancelSkeleton();
    if (!isCurrent(token)) return;
    renderSettingsContent(
      container,
      settings,
      papersResult.error ? null : sources.items ?? [],
      papersResult.error ? apiMessage(papersResult.error) : mine.excluded ?? [],
      papersResult.error ? [] : mine.order ?? {},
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

function renderSettingsContent(
  container,
  settings,
  sources,
  excluded,
  order,
) {
  container.removeAttribute("aria-busy");
  container.innerHTML = `${settingsHead("usuario")}
  <div class="settings-body">
    ${accountSettingsSection()}

    <section class="settings-section" id="section-weights" aria-labelledby="h-weights">
      <div class="section-head"><h2 id="h-weights">Orden del feed</h2><p class="section-desc">Solo cuenta para elegir las noticias del resumen diario: la web sale igual para todos.</p></div>
      ${weightsSection(settings.weights ?? {})}
      <div class="section-foot">
        <span class="save-status" role="status"></span>
        <button type="button" class="btn btn-primary" id="save-weights" disabled>Guardar</button>
      </div>
    </section>

    ${myPapersSectionHtml(sources, excluded, order)}
  </div>`;

  setupPasswordToggles(container);
  wireAccount(container);
  wireSettings(container, settings);
  if (sources !== null) wireMyPapers(container, sources, excluded, order);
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
    () => loadSourcesAdmin(api),
    (content, data, token) => {
      content.innerHTML = sourcesPageHtml(data.items, data.proxy);
      wireSources(content, token);
      void loadProposal(content, token);
    },
    { errorTitle: "No se pudieron cargar los periódicos" },
  );
}

async function loadProposal(content, token) {
  const host = content.querySelector("#source-proposal");
  if (!host) return;
  try {
    const data = await api.ideologyProposal();
    if (!isCurrent(token)) return;
    const items = Array.isArray(data?.items) ? data.items : [];
    if (!items.length) {
      host.innerHTML = "";
      return;
    }
    host.innerHTML = `<div class="proposal">
    <p class="proposal-text">${esc(proposalText(items.length))}</p>
    <button type="button" class="btn btn-secondary" id="open-proposal" aria-haspopup="dialog">Asignar las líneas propuestas</button>
  </div>`;
    host.querySelector("#open-proposal")?.addEventListener("click", (event) => {
      proposalItems = items;
      proposalToken = token;
      proposalTrigger = event.currentTarget;
      openProposalDialog();
    });
  } catch (error) {
    if (!isCurrent(token)) return;
    host.innerHTML = `<p class="section-error" role="alert">No se pudieron cargar las líneas propuestas: ${esc(apiMessage(error))}</p>`;
  }
}

function openProposalDialog() {
  if (!proposalDialog) return;
  proposalBusy = false;
  proposalError.hidden = true;
  proposalError.textContent = "";
  proposalCancel.disabled = false;
  setDialogBusy(proposalConfirm, false, "Confirmar");
  proposalList.innerHTML = proposalRowsHtml(proposalItems);
  proposalDialog.showModal();
  proposalCancel.focus();
}

function setupProposalDialog() {
  if (!proposalDialog) return;
  proposalCancel.addEventListener("click", () => {
    if (proposalBusy) return;
    proposalDialog.close();
  });
  proposalDialog.addEventListener("cancel", (event) => {
    if (proposalBusy) event.preventDefault();
  });
  proposalDialog.addEventListener("close", () => {
    proposalBusy = false;
    proposalCancel.disabled = false;
    setDialogBusy(proposalConfirm, false, "Confirmar");
    if (proposalTrigger instanceof HTMLElement && proposalTrigger.isConnected) {
      proposalTrigger.focus();
    }
    proposalTrigger = null;
  });
  proposalConfirm.addEventListener("click", async () => {
    if (proposalBusy) return;
    proposalBusy = true;
    proposalError.hidden = true;
    proposalError.textContent = "";
    proposalCancel.disabled = true;
    setDialogBusy(proposalConfirm, true, "Asignando…");
    try {
      const result = await api.applyIdeologyProposal();
      const updated = Number(result?.updated) || 0;
      proposalBusy = false;
      proposalDialog.close();
      toast(`Línea asignada a ${updated} ${updated === 1 ? "medio" : "medios"}`);
      try {
        await refreshViews();
      } catch (error) {
        // La pestaña Termómetro aparecerá al recargar la página.
        console.warn("No se pudieron actualizar las secciones", error);
      }
      renderTabs(activeRoute());
      if (isCurrent(proposalToken)) {
        state.adminFocus = true;
        await renderAdminSources(proposalToken);
      }
    } catch (error) {
      proposalBusy = false;
      setDialogBusy(proposalConfirm, false, "Confirmar");
      proposalCancel.disabled = false;
      proposalError.textContent = `No se pudieron asignar las líneas: ${apiMessage(error)}`;
      proposalError.hidden = false;
      if (!proposalDialog.open) toast(proposalError.textContent);
    }
  });
}

async function renderAdminPhotos(token) {
  setDocumentTitle("Fotos");
  await renderAdmin(
    "fotos",
    token,
    () => loadPhotoPriorityAdmin(api),
    (content, data) => {
      content.innerHTML = photoPriorityPageHtml(data.entries, data.sources);
      wirePhotoPriority(content, data.sources, data.entries);
    },
    { errorTitle: "No se pudieron cargar las fotos" },
  );
}

function wireOpinionAdmin(container) {
  const section = container.querySelector("#section-opinion-admin");
  if (!section) return;
  section.addEventListener("change", async (event) => {
    const target = event.target;
    if (!target || typeof target.matches !== "function") return;
    const topicEl = target.closest("[data-opinion-admin-topic]");
    if (!topicEl) return;
    const topicId = topicEl.dataset.opinionAdminTopic;
    clearSectionError(section);
    try {
      if (target.matches("[data-opinion-visible]")) {
        const nextChecked = target.checked;
        target.disabled = true;
        try {
          await api.saveOpinionTopic(topicId, !nextChecked);
          toast("Tema actualizado");
        } catch (error) {
          target.checked = !nextChecked;
          sectionError(section, apiMessage(error));
        } finally {
          target.disabled = false;
        }
      } else if (target.matches("[data-opinion-stance]")) {
        const row = target.closest("[data-opinion-column]");
        const articleId = row?.dataset.opinionColumn;
        const stance = target.value;
        if (!articleId || !["yes", "unclear", "no"].includes(stance)) return;
        const previous = row.dataset.previousStance ?? "";
        target.disabled = true;
        try {
          await api.saveOpinionStance(
            topicId,
            articleId,
            stance,
            topicEl.dataset.question,
          );
          row.dataset.previousStance = stance;
          toast("Postura guardada");
        } catch (error) {
          target.value = previous;
          sectionError(section, apiMessage(error));
        } finally {
          target.disabled = false;
        }
      }
    } catch (error) {
      sectionError(section, apiMessage(error));
    }
  });
}

async function renderAdminOpinion(token) {
  setDocumentTitle("Opinión");
  await renderAdmin(
    "opinion",
    token,
    () => loadOpinionTopicsAdmin(api),
    (content, data) => {
      content.innerHTML = opinionAdminHtml(data.items);
      wireOpinionAdmin(content);
    },
    { errorTitle: "No se pudieron cargar los temas de opinión" },
  );
}

function stopCriteriaKeys() {
  if (criteriaKeyCleanup) {
    criteriaKeyCleanup();
    criteriaKeyCleanup = null;
  }
}

async function renderAdminCriteria(token) {
  setDocumentTitle("Tu criterio");
  await renderAdmin(
    "criterio",
    token,
    () => api.criteria(),
    (content, data, pageToken) => {
      let current = criteriaState(data);
      let lastChoiceAt = 0;
      let sending = false;
      let failed = false;
      let halted = false;
      let fetchingMore = false;
      let lastError = null;
      let applying = false;

      const initial = progress(current);
      content.innerHTML = `<h2 class="admin-title" tabindex="-1">Tu criterio</h2>
<section class="criteria-duel" aria-labelledby="criteria-question">
  <div class="criteria-head">
    <h3 class="criteria-question" id="criteria-question">¿Cuál va más arriba?</h3>
    <p class="criteria-count">${esc(initial.text)}</p>
  </div>
  <div class="criteria-track" aria-hidden="true"><span class="criteria-fill" style="width:${initial.percent}%"></span></div>
  <p class="empty-inline" data-criteria-empty hidden>No hay más parejas por ahora. Vuelve cuando la Portada haya cambiado.</p>
  ${pairHtml(currentPair(current) ?? { a: {}, b: {} })}
  <button type="button" class="btn btn-secondary btn-block criteria-same" data-choice="igual">Me da igual</button>
  <p class="criteria-keys">Con el teclado: flecha izquierda o derecha para elegir y flecha abajo si te da igual.</p>
  <p class="visually-hidden" role="status" id="criteria-status"></p>
</section>
<div id="criteria-error"></div>
<div id="criteria-result"></div>
<p class="section-desc criteria-help">Elige como si hicieras tú la Portada. Con 30 elecciones se calcula cuánto debe pesar la importancia de una noticia frente a cuántos medios la destacan. «Me da igual» no cuenta para las 30.</p>`;

      const duel = content.querySelector(".criteria-duel");
      const pairBox = content.querySelector(".criteria-pair");
      const choices = [...content.querySelectorAll(".criteria-choice")];
      const sameButton = content.querySelector(".criteria-same");
      const keysNote = content.querySelector(".criteria-keys");
      const emptyNote = content.querySelector("[data-criteria-empty]");
      const countEl = content.querySelector(".criteria-count");
      const fillEl = content.querySelector(".criteria-fill");
      const statusEl = content.querySelector("#criteria-status");
      const errorBox = content.querySelector("#criteria-error");
      const resultBox = content.querySelector("#criteria-result");

      const setChoice = (button, side) => {
        const title = typeof side?.title === "string" ? side.title : "";
        const standfirst =
          typeof side?.standfirst === "string" ? side.standfirst.trim() : "";
        const titleEl = button.querySelector(".criteria-title");
        if (titleEl) titleEl.textContent = title;
        let standEl = button.querySelector(".criteria-standfirst");
        if (standfirst) {
          if (!standEl) {
            standEl = document.createElement("span");
            standEl.className = "criteria-standfirst";
            button.append(standEl);
          }
          standEl.textContent = standfirst;
        } else if (standEl) {
          standEl.remove();
        }
      };

      const renderPair = () => {
        const pair = currentPair(current);
        if (pair) {
          emptyNote.hidden = true;
          pairBox.hidden = false;
          sameButton.hidden = false;
          keysNote.hidden = false;
          for (const button of choices) {
            button.disabled = false;
            setChoice(button, pair[button.dataset.choice]);
          }
          return;
        }
        if (fetchingMore) {
          emptyNote.hidden = true;
          pairBox.hidden = false;
          sameButton.hidden = false;
          keysNote.hidden = false;
          for (const button of choices) button.disabled = true;
          return;
        }
        emptyNote.hidden = false;
        pairBox.hidden = true;
        sameButton.hidden = true;
        keysNote.hidden = true;
        for (const button of choices) button.disabled = true;
      };

      const renderProgress = () => {
        const state = progress(current);
        countEl.textContent = state.text;
        fillEl.style.width = `${state.percent}%`;
      };

      const renderResult = () => {
        resultBox.innerHTML = resultHtml(current);
      };

      const renderError = () => {
        if (!lastError || current.pending.length === 0) {
          errorBox.innerHTML = "";
          return;
        }
        const count = current.pending.length;
        const prefix =
          count === 1
            ? "No se ha guardado tu última elección"
            : `No se han guardado tus últimas ${count} elecciones`;
        errorBox.innerHTML = `<p class="section-error" role="alert">${esc(prefix)}: ${esc(apiMessage(lastError))}</p><button type="button" class="btn btn-secondary criteria-retry">Reintentar</button>`;
      };

      const updateStatus = () => {
        const pendingDecisive = current.pending.filter(
          (vote) => vote.choice === "a" || vote.choice === "b",
        ).length;
        const total = current.decisive + pendingDecisive;
        statusEl.textContent =
          total >= current.needed
            ? `Ya hay ${current.needed} elecciones. El resultado está debajo.`
            : `Elección ${total} de ${current.needed}. Pareja nueva.`;
      };

      const flush = async () => {
        if (sending || failed || halted) return;
        sending = true;
        try {
          while (current.pending.length && !failed && !halted) {
            const vote = current.pending[0];
            try {
              const response = await api.voteCriteria({
                a: vote.a,
                b: vote.b,
                choice: vote.choice,
              });
              // Fuera de la página se siguen enviando los votos en cola, sin pintar.
              current = voteSaved(current, response);
              if (!isCurrent(pageToken)) continue;
              renderProgress();
              if (!applying) renderResult();
              renderError();
            } catch (error) {
              if (
                error instanceof ApiError &&
                (error.status === 400 || error.status === 404)
              ) {
                current = voteDropped(current);
                renderProgress();
                renderError();
                continue;
              }
              if (
                error instanceof ApiError &&
                (error.status === 401 || error.status === 403)
              ) {
                showToastError(error);
                halted = true;
                break;
              }
              failed = true;
              lastError = error;
              renderError();
              break;
            }
          }
        } finally {
          sending = false;
        }
      };

      const maybeFetchMore = async () => {
        if (fetchingMore || halted || !needsMore(current)) return;
        fetchingMore = true;
        renderPair();
        try {
          const data = await api.criteria();
          if (!isCurrent(pageToken)) return;
          const pairs = Array.isArray(data?.pairs) ? data.pairs : [];
          current = addPairs(current, pairs);
        } catch (error) {
          if (!isCurrent(pageToken)) return;
          showToastError(error);
        } finally {
          fetchingMore = false;
          if (isCurrent(pageToken)) renderPair();
        }
      };

      const handleChoice = (choice) => {
        const now = Date.now();
        if (!acceptsChoice(lastChoiceAt, now)) return;
        const next = choose(current, choice);
        if (next === current) return;
        lastChoiceAt = now;
        current = next;
        renderPair();
        renderProgress();
        updateStatus();
        renderError();
        void maybeFetchMore();
        void flush();
      };

      const applyWeight = async (button, weight, busyText, successText) => {
        const other =
          button.id === "criteria-apply"
            ? resultBox.querySelector("#criteria-reset")
            : resultBox.querySelector("#criteria-apply");
        setButtonBusy(button, true, busyText);
        if (other) other.disabled = true;
        applying = true;
        try {
          await api.saveCriteriaWeight(weight);
          const data = await api.criteria();
          if (!isCurrent(pageToken)) return;
          current = {
            ...current,
            weight: data?.weight ?? current.weight,
            defaultWeight: data?.default_weight ?? current.defaultWeight,
            suggestion: data?.suggestion ?? null,
          };
          renderResult();
          toast(successText);
          const heading =
            resultBox.querySelector("h3") ??
            content.querySelector(".admin-title");
          heading?.focus?.();
        } catch (error) {
          if (!isCurrent(pageToken)) return;
          showToastError(error);
          setButtonBusy(button, false);
          if (other) other.disabled = false;
        } finally {
          applying = false;
        }
      };

      renderPair();
      renderProgress();
      renderResult();

      content.addEventListener("click", (event) => {
        const target = event.target;
        const choiceEl = target?.closest?.(".criteria-choice");
        if (choiceEl) {
          if (choiceEl.disabled) return;
          handleChoice(choiceEl.dataset.choice);
          return;
        }
        const same = target?.closest?.(".criteria-same");
        if (same) {
          if (same.disabled) return;
          handleChoice("igual");
          return;
        }
        const retry = target?.closest?.(".criteria-retry");
        if (retry) {
          lastError = null;
          failed = false;
          renderError();
          void flush();
          return;
        }
        const apply = target?.closest?.("#criteria-apply");
        if (apply) {
          void applyWeight(
            apply,
            current.suggestion?.weight,
            "Aplicando…",
            "La Portada ya usa tu criterio",
          );
          return;
        }
        const reset = target?.closest?.("#criteria-reset");
        if (reset) {
          void applyWeight(
            reset,
            null,
            "Volviendo…",
            "La Portada vuelve al peso de serie",
          );
        }
      });

      stopCriteriaKeys();
      const onKeyDown = (event) => {
        const active = document.activeElement;
        const inside =
          active === document.body ||
          active === main ||
          Boolean(active?.classList?.contains("admin-title")) ||
          Boolean(active && duel.contains(active));
        if (!inside) return;
        if (document.querySelector("dialog[open]")) return;
        const choice = choiceForKey(event);
        if (!choice) return;
        event.preventDefault();
        handleChoice(choice);
      };
      document.addEventListener("keydown", onKeyDown);
      criteriaKeyCleanup = () =>
        document.removeEventListener("keydown", onKeyDown);

      if (window.matchMedia?.("(max-width: 599px)")?.matches) {
        requestAnimationFrame(() => {
          if (!isCurrent(pageToken)) return;
          duel.scrollIntoView?.({ block: "start" });
        });
      }
    },
    { errorTitle: "No se pudo cargar Tu criterio" },
  );
}

function photoPriorityRowHtml(row, zone) {
  const isTag = row.type === "tag";
  const classes = ["source-row", "source-row-feed", "source-row-paper", "source-row-photo"];
  if (zone === "auto") classes.push("is-auto");
  if (isTag) classes.push("has-action");
  const sourceAttrs = isTag ? "" : ` data-source-id="${esc(row.id)}"`;
  const keyAttrs = ` data-photo-key="${esc(row.key)}" data-photo-type="${esc(row.type)}"${sourceAttrs}`;
  const number =
    zone === "priority"
      ? `<span class="photo-number" aria-hidden="true">${row.number}</span>`
      : "";
  const badge = isTag ? '<span class="badge photo-badge">Etiqueta</span>' : "";
  const action = isTag
    ? `<button type="button" class="btn btn-danger-outline btn-sm" data-photo-remove aria-label="Quitar etiqueta ${esc(row.name)}">Quitar</button>`
    : "";
  return `<div class="${classes.join(" ")}"${keyAttrs}>
    <button type="button" class="paper-handle" data-photo-handle aria-label="Mover ${esc(row.name)}: arrastra o usa las flechas arriba y abajo"><span aria-hidden="true">⠿</span></button>
    ${number}
    <div class="source-id">
      <span class="source-name">${esc(row.name)}</span>
      ${badge}
    </div>
    ${action}
  </div>`;
}

function photoZonesHtml(model) {
  const priority = model.priority
    .map((row) => photoPriorityRowHtml(row, "priority"))
    .join("");
  const automatic = model.automatic
    .map((row) => photoPriorityRowHtml(row, "auto"))
    .join("");
  return `<div class="photo-zone" data-photo-zone="priority">${priority}</div>
    <div class="photo-divider" data-photo-divider role="separator"><span>A partir de aquí, orden automático</span></div>
    <div class="photo-zone" data-photo-zone="auto">${automatic}</div>`;
}

function photoPriorityPageHtml(entries, sources) {
  return `<section class="photo-priority" id="section-photo-priority" aria-labelledby="h-photo-priority">
    <div class="section-head"><h2 id="h-photo-priority" class="admin-title" tabindex="-1">Fotos</h2></div>
    <p class="section-desc">Decide qué foto sale primero cuando varios medios dan la misma noticia. Una etiqueta da prioridad a las fotos en cuyo autor aparece ese texto, sea cual sea el medio.</p>
    <form class="photo-tag-form" id="photo-tag-form" novalidate>
      <div class="field">
        <label class="field-label" for="photo-tag-input">Etiqueta nueva</label>
        <input type="text" id="photo-tag-input" autocomplete="off" maxlength="60" placeholder="P. ej., Associated Press">
      </div>
      <button type="submit" class="btn btn-secondary" id="photo-tag-add">Añadir</button>
    </form>
    <div class="photo-list" data-photo-list>${photoZonesHtml(priorityModel(entries, sources))}</div>
    <p class="section-error" role="alert" hidden></p>
    <p class="visually-hidden" aria-live="polite" data-photo-announce></p>
  </section>`;
}

function wirePhotoPriority(container, sources, entries) {
  const section = container.querySelector("#section-photo-priority");
  if (!section) return;
  const host = section.querySelector("[data-photo-list]");
  const live = section.querySelector("[data-photo-announce]");
  const form = section.querySelector("#photo-tag-form");
  if (!host) return;
  const sourceList = Array.isArray(sources) ? sources : [];
  const sourceById = new Map(sourceList.map((source) => [String(source.id), source]));
  let current = cleanEntries(entries, sourceList);
  let busy = false;
  let drag = null;

  const labelOfSource = (id) => sourceById.get(String(id))?.name ?? String(id ?? "");
  const labelOfKey = (key) => {
    const entry = current.find((item) => entryKey(item) === key);
    if (entry?.type === "tag") return entry.text;
    if (entry?.type === "source") return labelOfSource(entry.id);
    const id = String(key ?? "").replace(/^source:/, "");
    return labelOfSource(id);
  };
  const sameEntries = (left, right) => JSON.stringify(left) === JSON.stringify(right);
  const focusHandle = (key) => {
    if (!key) return;
    const row = [...host.querySelectorAll("[data-photo-key]")].find(
      (item) => item.dataset.photoKey === key,
    );
    row?.querySelector("[data-photo-handle]")?.focus();
  };
  const render = (focusKey = null) => {
    host.innerHTML = photoZonesHtml(priorityModel(current, sourceList));
    focusHandle(focusKey);
  };
  const focusedKey = () =>
    document.activeElement?.closest?.("[data-photo-key]")?.dataset.photoKey ?? null;

  const persist = async (next, announcement, focusKey = null) => {
    const focus = focusKey ?? focusedKey();
    if (busy) {
      render(focus);
      return;
    }
    busy = true;
    const previous = current;
    current = cleanEntries(next, sourceList);
    render(focus);
    try {
      const saved = await api.savePhotoPriority(current);
      if (Array.isArray(saved?.items)) current = cleanEntries(saved.items, sourceList);
      clearSectionError(section);
      invalidateFeedCache();
      if (announcement && live) live.textContent = announcement;
      render(focus);
    } catch (error) {
      current = previous;
      render(focus);
      sectionError(section, apiMessage(error));
    } finally {
      busy = false;
    }
  };

  form?.addEventListener("submit", (event) => {
    event.preventDefault();
    const input = form.querySelector("#photo-tag-input");
    if (busy) {
      sectionError(section, "Aún se está guardando el cambio anterior. Pulsa «Añadir» otra vez.");
      return;
    }
    const result = addTag(current, input?.value ?? "");
    if (result.error) {
      sectionError(section, result.error);
      input?.focus();
      return;
    }
    const added = result.entries[result.entries.length - 1];
    clearSectionError(section);
    if (input) input.value = "";
    persist(result.entries, `Etiqueta «${added.text}» añadida.`, entryKey(added));
  });

  host.addEventListener("click", (event) => {
    const button = event.target.closest("[data-photo-remove]");
    if (!button) return;
    const key = button.closest("[data-photo-key]")?.dataset.photoKey;
    if (!key) return;
    const name = labelOfKey(key);
    persist(removeEntry(current, key), `Etiqueta «${name}» quitada.`);
    form?.querySelector("#photo-tag-input")?.focus();
  });

  host.addEventListener("keydown", (event) => {
    const handle = event.target.closest("[data-photo-handle]");
    if (!handle) return;
    if (event.key !== "ArrowUp" && event.key !== "ArrowDown") return;
    event.preventDefault();
    const row = handle.closest("[data-photo-key]");
    if (!row) return;
    const key = row.dataset.photoKey;
    const model = priorityModel(current, sourceList);
    const priorityKeys = model.priority.map((item) => item.key);
    const autoKeys = model.automatic.map((item) => item.key);
    const name = labelOfKey(key);
    if (priorityKeys.includes(key)) {
      const index = priorityKeys.indexOf(key);
      if (event.key === "ArrowUp") {
        if (index === 0) return;
        persist(moveEntry(current, key, index - 1), `${name} movido a la posición ${index}.`, key);
        return;
      }
      if (index < priorityKeys.length - 1) {
        persist(moveEntry(current, key, index + 1), `${name} movido a la posición ${index + 2}.`, key);
        return;
      }
      const entry = current.find((item) => entryKey(item) === key);
      if (!entry || entry.type === "tag") return;
      persist(leavePriority(current, key), `${name} pasa al orden automático.`, key);
      return;
    }
    if (!autoKeys.includes(key)) return;
    if (event.key !== "ArrowUp") return;
    const sourceId = row.dataset.sourceId ?? "";
    persist(
      enterPriority(current, sourceId, current.length),
      `${labelOfSource(sourceId)} pasa a la zona con prioridad.`,
      key,
    );
  });

  // La lista no cabe en la pantalla: cerca de un borde, la página se desplaza sola.
  const autoScroll = () => {
    if (!drag) return;
    const speed = edgeScrollSpeed(drag.pointerY, window.innerHeight);
    if (speed !== 0) window.scrollBy({ top: speed, behavior: "instant" });
    moveDraggedRow(drag.pointerY);
    drag.frame = requestAnimationFrame(autoScroll);
  };

  const moveDraggedRow = (pointerY) => {
    const divider = host.querySelector("[data-photo-divider]");
    if (!divider) return;
    const rect = divider.getBoundingClientRect();
    let zoneName = pointerY < rect.top + rect.height / 2 ? "priority" : "auto";
    if (drag.isTag) zoneName = "priority";
    const zone = host.querySelector(`[data-photo-zone="${zoneName}"]`);
    if (!zone) return;
    const rows = [...zone.querySelectorAll(".source-row")].filter((row) => row !== drag.row);
    const before = rows.find((row) => {
      const box = row.getBoundingClientRect();
      return pointerY < box.top + box.height / 2;
    });
    if (before) {
      if (drag.row.parentElement !== zone || drag.row.nextElementSibling !== before) {
        before.before(drag.row);
      }
      return;
    }
    const last = rows[rows.length - 1];
    if (last) {
      if (drag.row.parentElement !== zone || last.nextElementSibling !== drag.row) {
        last.after(drag.row);
      }
    } else if (drag.row.parentElement !== zone) {
      zone.appendChild(drag.row);
    }
  };

  const finishDrag = (event, cancelled) => {
    if (!drag || event.pointerId !== drag.pointerId) return;
    document.removeEventListener("pointermove", onPointerMove);
    document.removeEventListener("pointerup", onPointerUp);
    document.removeEventListener("pointercancel", onPointerCancel);
    cancelAnimationFrame(drag.frame);
    if (!cancelled) moveDraggedRow(event.clientY);
    const { key, row, isTag, sourceId } = drag;
    drag = null;
    row.classList.remove("is-dragging");
    host.classList.remove("is-reordering");
    if (cancelled) {
      render(key);
      return;
    }
    const zoneName = row.closest("[data-photo-zone]")?.dataset.photoZone;
    if (!zoneName) {
      render(key);
      return;
    }
    const zoneRows = [...row.parentElement.querySelectorAll(".source-row")];
    const index = zoneRows.indexOf(row);
    const inPriority = current.some((entry) => entryKey(entry) === key);
    let next = current;
    let announcement = null;
    if (zoneName === "priority") {
      if (inPriority) {
        next = moveEntry(current, key, index);
        announcement = `${labelOfKey(key)} movido a la posición ${index + 1}.`;
      } else {
        next = enterPriority(current, sourceId, index);
        announcement = `${labelOfSource(sourceId)} pasa a la zona con prioridad.`;
      }
    } else {
      if (isTag) {
        render(key);
        return;
      }
      if (inPriority) {
        next = leavePriority(current, key);
        announcement = `${labelOfKey(key)} pasa al orden automático.`;
      }
    }
    if (sameEntries(next, current)) {
      render(key);
      return;
    }
    persist(next, announcement, key);
  };

  const onPointerMove = (event) => {
    if (!drag || event.pointerId !== drag.pointerId) return;
    drag.pointerY = event.clientY;
  };
  const onPointerUp = (event) => finishDrag(event, false);
  const onPointerCancel = (event) => finishDrag(event, true);

  host.addEventListener("pointerdown", (event) => {
    const handle = event.target.closest("[data-photo-handle]");
    if (!handle || busy || drag || event.button > 0) return;
    const row = handle.closest(".source-row");
    if (!row) return;
    event.preventDefault();
    handle.focus();
    handle.setPointerCapture?.(event.pointerId);
    const key = row.dataset.photoKey;
    const entry = current.find((item) => entryKey(item) === key);
    drag = {
      key,
      row,
      pointerId: event.pointerId,
      pointerY: event.clientY,
      isTag: entry?.type === "tag" || row.dataset.photoType === "tag",
      sourceId: row.dataset.sourceId ?? "",
    };
    row.classList.add("is-dragging");
    host.classList.add("is-reordering");
    drag.frame = requestAnimationFrame(autoScroll);
    document.addEventListener("pointermove", onPointerMove);
    document.addEventListener("pointerup", onPointerUp);
    document.addEventListener("pointercancel", onPointerCancel);
  });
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
      // En un equipo compartido, lo leído no pasa a quien venga detrás.
      readTracker.forget();
      await Promise.all([refreshSession(), refreshViews()]);
      navigate("#/v/general");
    } catch (failure) {
      showToastError(failure);
      setButtonBusy(button, false);
    }
  });
}

function wireSettings(container, settings) {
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
      editorial: Number(container.querySelector("#weight-editorial").value),
      freshness: Number(container.querySelector("#weight-freshness").value),
    };
    if (weights.editorial === 0 && weights.freshness === 0) {
      sectionError(weightsSectionElement, "Los dos pesos no pueden ser cero a la vez.");
      container.querySelector("#weight-editorial").focus();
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
    const ideologySelect = row.querySelector("[data-source-ideology]");
    const proxySelect = row.querySelector("[data-source-proxy]");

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

    ideologySelect?.addEventListener("change", async () => {
      const previous = ideologySelect.dataset.previous ?? "";
      const value = ideologySelect.value;
      row.setAttribute("aria-busy", "true");
      ideologySelect.disabled = true;
      try {
        await api.patchSource(id, { ideology: value === "" ? null : value });
        ideologySelect.dataset.previous = value;
      } catch (error) {
        ideologySelect.value = previous;
        showToastError(error);
      } finally {
        ideologySelect.disabled = false;
        row.removeAttribute("aria-busy");
      }
    });

    proxySelect?.addEventListener("change", async () => {
      const previous = proxySelect.dataset.previous ?? "auto";
      const wanted = proxySelect.value;
      row.setAttribute("aria-busy", "true");
      proxySelect.disabled = true;
      try {
        await api.patchSource(id, { proxy_mode: wanted });
        proxySelect.dataset.previous = wanted;
      } catch (error) {
        proxySelect.value = previous;
        showToastError(error);
      } finally {
        proxySelect.disabled = false;
        row.removeAttribute("aria-busy");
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

const MONITOR_LEVELS = new Set(["ok", "warn", "error", "off"]);

function monitorLevel(level) {
  return MONITOR_LEVELS.has(level) ? level : "off";
}

function monitorDot(level, { large = false } = {}) {
  const safe = monitorLevel(level);
  return `<span class="monitor-dot${large ? " monitor-dot-lg" : ""} is-${safe}" aria-hidden="true"></span><span class="visually-hidden">${esc(levelText(safe))}</span>`;
}

function monitorOverall(overall) {
  const level = monitorLevel(overall?.level);
  return `<section class="monitor-overall is-${level}">
    <p class="monitor-overall-title">${monitorDot(level, { large: true })}<span>${esc(overall?.title ?? "")}</span></p>
    <p class="monitor-overall-summary">${esc(overall?.summary ?? "")}</p>
  </section>`;
}

function monitorLights(lights) {
  return `<div class="monitor-lights">${lights
    .map((light) => {
      const level = monitorLevel(light.level);
      return `<div class="monitor-light">
        ${monitorDot(level)}
        <div>
          <p class="monitor-light-label">${esc(light.label ?? "")}</p>
          <p class="monitor-light-detail">${esc(light.detail ?? "")}</p>
        </div>
      </div>`;
    })
    .join("")}</div>`;
}

function monitorStat(label, value, meta = "", tone = null) {
  const toneClass = tone ? ` ${tone}` : "";
  return `<div class="stat">
    <span class="label">${esc(label)}</span>
    <span class="stat-number${toneClass}">${esc(value)}</span>
    ${meta ? `<span class="meta">${esc(meta)}</span>` : ""}
  </div>`;
}

function monitorStatFigures(kpis, lights) {
  const recogida = lights.find((light) => light.key === "recogida");
  const tone = recogida?.level === "error" ? "error" : recogida?.level === "warn" ? "warn" : null;
  const proxy = lights.find((light) => light.key === "proxy");
  const hasProxy = Boolean(proxy && proxy.level !== "off");
  const last = lastCycleText(kpis, Date.now());
  return `<div class="stats monitor-stats${hasProxy ? " has-proxy" : ""}">
    ${monitorStat("Última recogida", last.value, last.meta, tone)}
    ${monitorStat("Artículos nuevos 24 h", formatNumber(kpis.articles_24h, 0))}
    ${monitorStat(
      "Periódicos correctos",
      `${formatNumber(kpis.sources_ok, 0)} / ${formatNumber(kpis.sources_active, 0)}`,
    )}
    ${
      hasProxy
        ? monitorStat("Descargas por proxy 24 h", formatNumber(kpis.proxy_uses_24h, 0))
        : ""
    }
    ${monitorStat("Pendientes de IA", formatNumber(kpis.pending_ai, 0))}
    ${monitorStat("Gasto de IA hoy", money(kpis.ai_cost_today), `mes: ${money(kpis.ai_cost_month)}`)}
  </div>`;
}

function monitorSourceRow(source) {
  const level = monitorLevel(source.level);
  const items =
    source.last_items === null || source.last_items === undefined
      ? "—"
      : formatNumber(source.last_items, 0);
  const median =
    source.median_items_24h === null || source.median_items_24h === undefined
      ? "—"
      : formatNumber(source.median_items_24h, 0);
  const proxyTag = proxyTagText(source)
    ? '<span class="proxy-tag">proxy</span>'
    : "";
  return `<article class="monitor-source is-${level}">
    <div class="monitor-source-main">
      <span class="monitor-source-name">${monitorDot(level)}<span class="monitor-source-text">${esc(source.name ?? source.id ?? "")}</span>${proxyTag}</span>
      <span class="monitor-source-track">${renderTimeline(source.timeline)}</span>
      <span class="monitor-figures">
        <span class="monitor-figure"><span class="monitor-fig-label">éxito </span>${esc(percentText(source.success_pct_24h))}</span>
        <span class="monitor-figure">${esc(`${items}`)}<span class="monitor-fig-label"> titulares</span>${esc(` (normal ${median})`)}</span>
        <span class="monitor-figure">${esc(formatNumber(source.new_articles_24h ?? 0, 0))}<span class="monitor-fig-label"> nuevos</span></span>
        <span class="monitor-figure">${esc(percentText(source.meta_pct_24h))}<span class="monitor-fig-label"> con firma o foto</span></span>
      </span>
    </div>
    <p class="monitor-reason">${esc(source.reason ?? "")}</p>
  </article>`;
}

function monitorSources(sources, showCorrect) {
  const list = visibleSources(sources, showCorrect);
  const correct = sources.filter((source) => source.level === "ok").length;
  const toggle =
    correct > 0
      ? `<button type="button" class="btn btn-secondary" id="monitor-toggle-correct">${esc(
          correctToggleText(correct, showCorrect),
        )}</button>`
      : "";
  const header = `<div class="monitor-source-head" aria-hidden="true">
    <span>Periódico</span>
    <span>24 h</span>
    <span class="monitor-figure">Éxito</span>
    <span class="monitor-figure">Titulares</span>
    <span class="monitor-figure">Nuevos</span>
    <span class="monitor-figure">Firma/foto</span>
  </div>`;
  return `<section class="monitor-section monitor-sources">
    <div class="monitor-section-head"><h3>Periódicos</h3>${toggle}</div>
    <p class="monitor-legend">${esc(timelineLegend())}</p>
    ${header}
    ${list.map(monitorSourceRow).join("") || '<p class="meta">No hay periódicos que mostrar.</p>'}
  </section>`;
}

function monitorHourlyTable(title, hourly, columns) {
  return `<table class="visually-hidden">
    <caption>${esc(title)}</caption>
    <thead><tr><th scope="col">Hora</th>${columns
      .map((column) => `<th scope="col">${esc(column.label)}</th>`)
      .join("")}</tr></thead>
    <tbody>${hourly
      .map(
        (hour) =>
          `<tr><td>${esc(hourText(hour.hour))}</td>${columns
            .map((column) => `<td>${esc(column.value(hour))}</td>`)
            .join("")}</tr>`,
      )
      .join("")}</tbody>
  </table>`;
}

function monitorActivity(hourly) {
  const articles = renderHourlyBars(hourly, {
    key: "new_articles",
    formatValue: (value) => `${formatNumber(value, 0)} nuevos`,
    extraTip: (hour) =>
      Number(hour.fetch_failures) > 0
        ? ` · ${formatNumber(hour.fetch_failures, 0)} fallos`
        : "",
    ariaLabel: "Artículos nuevos por hora en las últimas 24 horas",
    emptyText: "Sin artículos nuevos en 24 h",
  });
  const cost = renderHourlyBars(hourly, {
    key: "ai_cost",
    formatValue: (value) => money(value),
    extraTip: (hour) => ` · ${formatNumber(hour.ai_calls, 0)} llamadas`,
    ariaLabel: "Gasto de IA por hora en las últimas 24 horas",
    emptyText: "Sin gasto de IA en 24 h",
  });
  return `<section class="monitor-section">
    <h3>Actividad en 24 h</h3>
    <div class="monitor-charts">
      <figure class="monitor-chart">
        <figcaption>Artículos nuevos</figcaption>
        ${articles}
        ${monitorHourlyTable("Artículos nuevos por hora", hourly, [
          { label: "Artículos nuevos", value: (hour) => formatNumber(hour.new_articles, 0) },
          { label: "Fallos de recogida", value: (hour) => formatNumber(hour.fetch_failures, 0) },
        ])}
      </figure>
      <figure class="monitor-chart">
        <figcaption>Gasto de IA</figcaption>
        ${cost}
        ${monitorHourlyTable("Gasto de IA por hora", hourly, [
          { label: "Dólares", value: (hour) => money(hour.ai_cost) },
          { label: "Llamadas", value: (hour) => formatNumber(hour.ai_calls, 0) },
        ])}
      </figure>
    </div>
  </section>`;
}

function monitorAi(ai, light) {
  const level = monitorLevel(light?.level);
  const byKind = ai.by_kind_24h && typeof ai.by_kind_24h === "object" ? ai.by_kind_24h : {};
  const kinds = Object.keys(byKind);
  const rows = kinds
    .map((kind) => {
      const data = byKind[kind] ?? {};
      const tokens = (Number(data.prompt_tokens) || 0) + (Number(data.completion_tokens) || 0);
      return `<tr>
        <td data-label="Tipo">${esc(aiKindLabel(kind))}</td>
        <td data-label="Llamadas" class="numeric">${esc(formatNumber(data.calls, 0))}</td>
        <td data-label="Tokens" class="numeric">${esc(formatNumber(tokens, 0))}</td>
        <td data-label="Coste" class="numeric">${esc(money(data.cost))}</td>
      </tr>`;
    })
    .join("");
  const clusters = ai.clusters_24h ?? {};
  return `<section class="monitor-section">
    <h3>IA</h3>
    <p class="meta">${esc(ai.provider ?? "")} · ${esc(ai.model ?? "")}</p>
    ${light ? `<p class="monitor-ai-state">${monitorDot(level)}<span>${esc(light.detail ?? "")}</span></p>` : ""}
    ${
      kinds.length > 0
        ? `<table class="status-table monitor-ai-table">
            <thead><tr>
              <th scope="col">Tipo</th>
              <th scope="col" class="numeric">Llamadas</th>
              <th scope="col" class="numeric">Tokens</th>
              <th scope="col" class="numeric">Coste</th>
            </tr></thead>
            <tbody>${rows}</tbody>
          </table>`
        : '<p class="meta">Sin consumo de IA en 24 h.</p>'
    }
    <p class="meta monitor-ai-clusters">En 24 h: ${esc(
      formatNumber(clusters.new_stories, 0),
    )} historias nuevas · ${esc(formatNumber(clusters.joined, 0))} unidas · ${esc(
      formatNumber(clusters.asked_ai, 0),
    )} preguntas a la IA</p>
    <p class="meta">Pendientes: ${esc(formatNumber(ai.pending, 0))} · Fallidos en 24 h: ${esc(
      formatNumber(ai.tag_failed_24h, 0),
    )}</p>
  </section>`;
}

function monitorCycles(cycles) {
  if (cycles.length === 0) {
    return `<section class="monitor-section"><h3>Últimos ciclos</h3><p class="meta">Sin ciclos registrados.</p></section>`;
  }
  const items = cycles
    .map((cycle) => {
      const errors = Array.isArray(cycle.errors) ? cycle.errors : [];
      const level = monitorLevel(cycle.level ?? (errors.length > 0 ? "warn" : "ok"));
      return `<li>
        ${monitorDot(level)}
        <time datetime="${esc(cycle.started)}">${esc(formatClock(cycle.started))}</time>
        <span class="monitor-cycle-duration">${esc(durationText(cycle.duration_s))}</span>
        <span class="monitor-cycle-summary">${esc(formatNumber(cycle.fetched, 0))} medios · ${esc(
          formatNumber(cycle.new_articles, 0),
        )} nuevos · ${esc(formatNumber(cycle.new_stories, 0))} historias</span>
        ${
          errors.length > 0
            ? `<details class="monitor-cycle-errors"><summary>${errors.length} ${
                errors.length === 1 ? "error" : "errores"
              }</summary><ul>${errors
                .map((error) => `<li>${esc(error)}</li>`)
                .join("")}</ul></details>`
            : ""
        }
      </li>`;
    })
    .join("");
  return `<section class="monitor-section"><h3>Últimos ciclos</h3><ul class="monitor-cycles">${items}</ul></section>`;
}

function monitorFoot(kpis, cache) {
  return `<p class="meta monitor-foot">Base de datos: ${esc(sizeText(kpis.db_size_mb))} · Caché: ${esc(
    formatNumber(cache.entries, 0),
  )} páginas guardadas · ${esc(sizeText(cache.mb))} · <a class="text-link" href="#/admin/consumo">Consumo detallado</a></p>`;
}

function paintMonitorUpdated() {
  const updated = document.getElementById("monitor-updated");
  if (!updated) return;
  updated.innerHTML = monitorUpdatedMarkup(
    state.monitorGeneratedAt,
    Date.now(),
    state.monitorOffline,
  );
}

function paintMonitor(data, token, content) {
  if (!isCurrent(token)) return;
  const kpis = data.kpis ?? {};
  const lights = Array.isArray(data.lights) ? data.lights : [];
  const sources = Array.isArray(data.sources) ? data.sources : [];
  const hourly = Array.isArray(data.hourly) ? data.hourly : [];
  const cycles = Array.isArray(data.cycles) ? data.cycles : [];
  const ai = data.ai ?? {};
  const cache = data.cache ?? {};
  const showCorrect = state.monitorShowCorrect ?? showCorrectByDefault(sources);
  const iaLight = lights.find((light) => light.key === "ia") ?? null;

  content.innerHTML = `<div class="monitor-body">
    ${monitorOverall(data.overall)}
    ${monitorLights(lights)}
    ${monitorStatFigures(kpis, lights)}
    ${monitorSources(sources, showCorrect)}
    ${monitorActivity(hourly)}
    ${monitorAi(ai, iaLight)}
    ${monitorCycles(cycles)}
    ${monitorFoot(kpis, cache)}
  </div>`;

  state.monitorGeneratedAt = data.generated_at ?? Date.now();
  paintMonitorUpdated();

  content.querySelector("#monitor-toggle-correct")?.addEventListener("click", () => {
    state.monitorShowCorrect = !showCorrect;
    paintMonitor(data, token, content);
  });
}

function monitorSkeleton() {
  return `<div class="sk sk-line sk-lead"></div>
    <div class="sk sk-line sk-lead short"></div>
    ${'<div class="sk sk-line sk-row"></div>'.repeat(8)}`;
}

function scheduleMonitorRefresh(token) {
  clearInterval(state.monitorTimer);
  state.monitorTimer = setInterval(async () => {
    if (document.hidden || !isCurrent(token)) return;
    if (parseRoute().segments[0] !== "estado") return;
    const content = main.querySelector(".monitor-content");
    if (!content) return;
    try {
      const data = await api.monitor();
      if (isCurrent(token) && !document.hidden) {
        state.monitorOffline = false;
        paintMonitor(data, token, content);
      }
    } catch {
      if (!isCurrent(token)) return;
      state.monitorOffline = true;
      paintMonitorUpdated();
    }
  }, MONITOR_REFRESH_MS);
}

function bindMonitorCycle(token) {
  const button = main.querySelector("#run-cycle");
  if (!button) return;
  button.addEventListener("click", async () => {
    setButtonBusy(button, true, "Recogiendo…");
    try {
      await api.cycle();
      toast("Recogida lanzada. Los datos se actualizan en unos segundos.");
      clearTimeout(state.statusTimer);
      state.statusTimer = setTimeout(async () => {
        const content = main.querySelector(".monitor-content");
        if (!content || !isCurrent(token)) return;
        try {
          const data = await api.monitor();
          state.monitorOffline = false;
          paintMonitor(data, token, content);
        } catch {
          state.monitorOffline = true;
          paintMonitorUpdated();
        }
      }, 10000);
    } catch (error) {
      showToastError(error);
    } finally {
      setButtonBusy(button, false);
    }
  });
}

async function renderMonitor(token) {
  setDocumentTitle("Estado");
  state.monitorShowCorrect = null;
  state.monitorOffline = false;
  state.monitorGeneratedAt = null;
  main.innerHTML = `<div class="wrap"><div class="monitor" aria-busy="true">
    <div class="title-row">
      <div>
        <h1 class="admin-title" tabindex="-1">Estado</h1>
        <p class="meta" id="monitor-updated"></p>
      </div>
      <button type="button" class="btn btn-primary" id="run-cycle">Recoger ahora</button>
    </div>
    <div class="monitor-tooltip-host">
      <div class="monitor-content" aria-busy="true"></div>
    </div>
  </div></div>`;
  const content = main.querySelector(".monitor-content");
  bindChartTips(main.querySelector(".monitor-tooltip-host"));
  bindMonitorCycle(token);
  scheduleMonitorRefresh(token);
  const cancelSkeleton = delayedSkeleton(content, token, monitorSkeleton());
  try {
    const data = await api.monitor();
    cancelSkeleton();
    if (!isCurrent(token)) return;
    content.removeAttribute("aria-busy");
    main.querySelector(".monitor").removeAttribute("aria-busy");
    state.monitorOffline = false;
    paintMonitor(data, token, content);
  } catch (error) {
    cancelSkeleton();
    if (!isCurrent(token)) return;
    content.removeAttribute("aria-busy");
    main.querySelector(".monitor").removeAttribute("aria-busy");
    showError(content, "No se pudo cargar el estado", apiMessage(error), {
      retry: () => route(),
    });
  }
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
  const label = provider.label ?? provider.provider;
  const windows = Array.isArray(provider.windows) ? provider.windows : [];
  const figures = Array.isArray(provider.figures) ? provider.figures : [];
  const checked = provider.checked_at
    ? `<p class="meta account-footer">Consultado a las ${esc(formatClock(provider.checked_at))}</p>`
    : "";
  return `<section class="account">
    <h3>${esc(label)}</h3>
    ${
      provider.error
        ? `<div class="alert alert-warn" role="alert">
            <p class="alert-title">No se pudo leer el cupo de ${esc(label)}</p>
            <p>${esc(provider.error)}. El gasto registrado y las gráficas de abajo salen de las llamadas hechas, no de esta consulta.</p>
          </div>`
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

function functionUsageTable(usage) {
  const { rows, total } = functionUsageSummary(
    usage.by_kind_today,
    usage.by_kind,
  );
  const title = "Consumo por función";
  if (rows.length === 0) {
    return `<h3>${esc(title)}</h3><p class="meta">Sin consumo de IA este mes.</p>`;
  }
  return `<h3>${esc(title)}</h3>
    <table class="status-table">
      <thead><tr>
        <th scope="col">Función</th>
        <th scope="col" class="numeric">Hoy llamadas</th>
        <th scope="col" class="numeric">Hoy tokens</th>
        <th scope="col" class="numeric">Hoy coste</th>
        <th scope="col" class="numeric">Mes llamadas</th>
        <th scope="col" class="numeric">Mes tokens entrada</th>
        <th scope="col" class="numeric">Mes tokens salida</th>
        <th scope="col" class="numeric">Mes coste</th>
        <th scope="col" class="numeric">% del mes</th>
      </tr></thead>
      <tbody>${rows
        .map(
          (row) => `<tr>
            <td data-label="Función">${esc(aiKindLabel(row.key))}</td>
            <td data-label="Hoy llamadas" class="numeric">${esc(formatNumber(row.callsToday, 0))}</td>
            <td data-label="Hoy tokens" class="numeric">${esc(formatNumber(row.tokensToday, 0))}</td>
            <td data-label="Hoy coste" class="numeric">${money(row.usdToday)}</td>
            <td data-label="Mes llamadas" class="numeric">${esc(formatNumber(row.callsMonth, 0))}</td>
            <td data-label="Mes tokens entrada" class="numeric">${esc(formatNumber(row.promptTokensMonth, 0))}</td>
            <td data-label="Mes tokens salida" class="numeric">${esc(formatNumber(row.completionTokensMonth, 0))}</td>
            <td data-label="Mes coste" class="numeric">${money(row.usdMonth)}</td>
            <td data-label="% del mes" class="numeric">${esc(formatNumber(row.percentMonth, 1))} %</td>
          </tr>`,
        )
        .join("")}</tbody>
      <tfoot><tr>
        <th scope="row">Total</th>
        <td class="numeric">${esc(formatNumber(total.callsToday, 0))}</td>
        <td class="numeric">${esc(formatNumber(total.tokensToday, 0))}</td>
        <td class="numeric">${money(total.usdToday)}</td>
        <td class="numeric">${esc(formatNumber(total.callsMonth, 0))}</td>
        <td class="numeric">${esc(formatNumber(total.promptTokensMonth, 0))}</td>
        <td class="numeric">${esc(formatNumber(total.completionTokensMonth, 0))}</td>
        <td class="numeric">${money(total.usdMonth)}</td>
        <td class="numeric">${esc(formatNumber(total.percentMonth, 1))} %</td>
      </tr></tfoot>
    </table>`;
}

function functionDailyUsageTable(monthKindsByDay) {
  const { rows, total } = functionUsageByDay(monthKindsByDay);
  const title = "Consumo por función y día";
  if (rows.length === 0) {
    return `<h3>${esc(title)}</h3><p class="meta">Sin consumo de IA este mes.</p>`;
  }
  return `<h3>${esc(title)}</h3>
    <table class="status-table">
      <thead><tr>
        <th scope="col">Día</th>
        <th scope="col">Función</th>
        <th scope="col" class="numeric">Llamadas</th>
        <th scope="col" class="numeric">Tokens entrada</th>
        <th scope="col" class="numeric">Tokens salida</th>
        <th scope="col" class="numeric">Tokens totales</th>
        <th scope="col" class="numeric">Coste</th>
        <th scope="col" class="numeric">% del gasto del día</th>
      </tr></thead>
      <tbody>${rows
        .map(
          (row) => `<tr>
            <td data-label="Día">${esc(bucketDateLabel(row.day, "day"))}</td>
            <td data-label="Función">${esc(aiKindLabel(row.key))}</td>
            <td data-label="Llamadas" class="numeric">${esc(formatNumber(row.calls, 0))}</td>
            <td data-label="Tokens entrada" class="numeric">${esc(formatNumber(row.promptTokens, 0))}</td>
            <td data-label="Tokens salida" class="numeric">${esc(formatNumber(row.completionTokens, 0))}</td>
            <td data-label="Tokens totales" class="numeric">${esc(formatNumber(row.tokens, 0))}</td>
            <td data-label="Coste" class="numeric">${money(row.usd)}</td>
            <td data-label="% del gasto del día" class="numeric">${esc(formatNumber(row.percentDay, 1))} %</td>
          </tr>`,
        )
        .join("")}</tbody>
      <tfoot><tr>
        <th scope="row" colspan="2">Total del mes</th>
        <td class="numeric">${esc(formatNumber(total.calls, 0))}</td>
        <td class="numeric">${esc(formatNumber(total.promptTokens, 0))}</td>
        <td class="numeric">${esc(formatNumber(total.completionTokens, 0))}</td>
        <td class="numeric">${esc(formatNumber(total.tokens, 0))}</td>
        <td class="numeric">${money(total.usd)}</td>
        <td class="numeric">${esc(formatNumber(total.usd > 0 ? 100 : 0, 1))} %</td>
      </tr></tfoot>
    </table>`;
}

function segundaSection(settings) {
  return `<section class="settings-section" id="section-redaccion-segunda" aria-labelledby="h-redaccion-segunda">
    <div class="setting-row">
      <div class="setting-text">
        <p id="h-redaccion-segunda" class="setting-label">Redacción propia en la Segunda portada</p>
        <p class="setting-desc">Titular y entradilla de La Redacción también en los puestos 41 a 80. Apagada, ahí se ven los de un medio y se gasta menos. Lo ya redactado no se borra.</p>
      </div>
      <div class="setting-control">
        <label class="switch">
          <input type="checkbox" role="switch" id="redaccion-segunda" aria-labelledby="h-redaccion-segunda"${settings.redaccion_segunda ? " checked" : ""}>
          <span class="switch-track" aria-hidden="true"></span>
          <span class="switch-text" aria-hidden="true">Redactar</span>
        </label>
        <div class="control-foot"><span class="save-status" role="status"></span></div>
      </div>
    </div>
  </section>`;
}

function bindSegundaSwitch(content) {
  const section = content.querySelector("#section-redaccion-segunda");
  const toggle = section?.querySelector("#redaccion-segunda");
  toggle?.addEventListener("change", async () => {
    const wanted = toggle.checked;
    toggle.disabled = true;
    try {
      await api.patchSettings({ redaccion_segunda: wanted });
      clearSectionError(section);
      showSaved(section);
    } catch (error) {
      toggle.checked = !wanted;
      sectionError(section, apiMessage(error));
    } finally {
      toggle.disabled = false;
    }
  });
}

async function renderUsage(token) {
  setDocumentTitle("Consumo IA");
  await renderAdmin(
    "consumo",
    token,
    async () => {
      const [usageResult, accountResult, settingsResult] = await Promise.allSettled([
        api.usage(),
        api.account(),
        api.settings(),
      ]);
      if (usageResult.status === "rejected") throw usageResult.reason;
      if (settingsResult.status === "rejected") throw settingsResult.reason;
      return {
        usage: usageResult.value ?? {},
        settings: settingsResult.value,
        account:
          accountResult.status === "fulfilled"
            ? accountResult.value
            : {
                providers: [],
                error: apiMessage(accountResult.reason),
              },
      };
    },
    (content, { usage, account, settings }) => {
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
        ${segundaSection(settings)}
        <div class="usage-charts">
          ${chartSection("Últimos 7 días", usage.week, "day")}
          ${chartSection("Este mes", usage.month, "day", futureKeys)}
          ${chartSection("Últimos 12 meses", usage.year, "month")}
        </div>
        ${functionUsageTable(usage)}
        ${functionDailyUsageTable(usage.month_kinds_by_day)}
        ${bucketTable("Este mes por modelo", usage.by_model, "Modelo")}
        ${bucketTable("Este mes por proveedor", usage.by_provider, "Proveedor")}
      </div>`;
      bindChartTips(content.querySelector(".usage-charts"));
      bindSegundaSwitch(content);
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
  if (currentHash(location) === hash) route();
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
    <p class="auth-note">Para recuperar la contraseña, pide al administrador una invitación nueva.</p>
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
  <p class="auth-note"><a class="text-link" href="#/entrar">Entrar con tu contraseña</a></p>`;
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
      // Sustituye la entrada del historial: la dirección lleva el código.
      location.replace("#/v/general");
      toast("Contraseña elegida.");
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

/* ---------- accesos a la API ---------- */

function apiClientStatusHtml(client) {
  const kinds = {
    pending: "badge-warn",
    approved: "badge-ok",
    rejected: "badge",
    revoked: "badge",
  };
  const hint = client.key_hint ? ` ··${esc(client.key_hint)}` : "";
  return `<span class="badge badge-dot ${kinds[client.status] ?? "badge"}">${esc(
    statusLabel(client.status),
  )}${hint}</span>`;
}

function apiClientsTableHtml(clients) {
  const rows = sortClients(clients);
  if (!rows.length) {
    return '<p class="empty-inline">Todavía no hay solicitudes.</p>';
  }
  return `<table class="accounts-table api-clients-table">
    <thead><tr>
      <th scope="col">Solicitante</th>
      <th scope="col">Para qué</th>
      <th scope="col">Fecha</th>
      <th scope="col">Estado</th>
      <th scope="col">Último uso</th>
      <th scope="col" class="numeric">Peticiones</th>
      <th scope="col"><span class="visually-hidden">Acción</span></th>
    </tr></thead>
    <tbody>${rows
      .map((client) => {
        const actions = [];
        if (client.status === "pending") {
          actions.push(
            `<button type="button" class="btn btn-primary btn-sm" data-api-action="approve" data-api-id="${esc(
              client.id,
            )}">Aprobar</button>`,
            `<button type="button" class="btn btn-secondary btn-sm" data-api-action="reject" data-api-id="${esc(
              client.id,
            )}">Rechazar</button>`,
          );
        } else if (client.status === "approved") {
          actions.push(
            `<button type="button" class="btn btn-danger-outline btn-sm" data-api-action="revoke" data-api-id="${esc(
              client.id,
            )}">Revocar</button>`,
          );
        }
        const lastUsed = client.last_used_at
          ? formatDateTime(client.last_used_at)
          : "Nunca";
        return `<tr>
          <td data-col="user"><span class="account-name">${esc(client.name)}</span><span class="account-email">${esc(
            client.email,
          )}</span></td>
          <td data-col="purpose"><span class="access-purpose">${esc(client.purpose)}</span></td>
          <td data-col="date">${esc(formatDateTime(client.created_at))}</td>
          <td data-col="state">${apiClientStatusHtml(client)}</td>
          <td data-col="used">${esc(lastUsed)}</td>
          <td data-col="requests" class="numeric">${esc(formatNumber(client.requests, 0))}</td>
          <td data-col="action" class="api-client-actions">${actions.join("")}</td>
        </tr>`;
      })
      .join("")}</tbody>
  </table>`;
}

function paintApiKeyResult(container, result) {
  const target = container.querySelector("#api-key-result");
  if (!target) return;
  target.innerHTML = `<div class="callout callout-ok" role="status">
    <p class="callout-title">Acceso aprobado</p>
    <p>${esc(approvalNote(result.emailed))}</p>
    <div class="copy-field">
      <label class="visually-hidden" for="api-key-value">Clave de la API</label>
      <input type="text" id="api-key-value" readonly value="${esc(result.key ?? "")}">
      <button type="button" class="btn btn-secondary" id="copy-api-key">Copiar</button>
    </div>
  </div>`;
  target.scrollIntoView?.({ block: "nearest" });
}

async function refreshApiClients(container) {
  const data = await api.apiClients();
  const wrap = container.querySelector(".api-clients-wrap");
  if (wrap) wrap.innerHTML = apiClientsTableHtml(data.items ?? []);
}

function renderAccessesContent(container, clients = []) {
  container.innerHTML = `<h2 class="admin-title" tabindex="-1">Accesos API</h2>
    <p class="section-desc">Solicitudes de acceso a la API pública y al RSS. Las pendientes salen primero.</p>
    <div class="api-clients-wrap">${apiClientsTableHtml(clients)}</div>
    <div id="api-key-result" aria-live="polite"></div>`;

  container.addEventListener("click", async (event) => {
    const copy = event.target.closest("#copy-api-key");
    if (copy) {
      const input = container.querySelector("#api-key-value");
      if (!input) return;
      const done = () => {
        copy.textContent = "Copiado";
        setTimeout(() => {
          copy.textContent = "Copiar";
        }, 2000);
        toast("Clave copiada");
      };
      const copied = navigator.clipboard?.writeText(input.value);
      if (copied?.then) {
        copied.then(done, () => {
          input.select();
          toast("Selecciona y copia la clave");
        });
      } else {
        input.select();
        toast("Selecciona y copia la clave");
      }
      return;
    }

    const button = event.target.closest("[data-api-action]");
    if (!button) return;
    const id = button.dataset.apiId;
    const action = button.dataset.apiAction;
    const labels = {
      approve: "Aprobando…",
      reject: "Rechazando…",
      revoke: "Revocando…",
    };
    setButtonBusy(button, true, labels[action] ?? "Guardando…");
    try {
      if (action === "approve") {
        const result = await api.approveApiClient(id);
        paintApiKeyResult(container, result);
      } else if (action === "reject") {
        await api.rejectApiClient(id);
        toast("Solicitud rechazada");
      } else if (action === "revoke") {
        await api.revokeApiClient(id);
        toast("Acceso revocado");
      }
      await refreshApiClients(container);
    } catch (error) {
      showToastError(error);
    } finally {
      setButtonBusy(button, false);
    }
  });
}

async function renderAdminAccesses(token) {
  setDocumentTitle("Accesos API");
  await renderAdmin(
    "accesos",
    token,
    () => api.apiClients(),
    (content, data) => renderAccessesContent(content, data.items ?? []),
    { errorTitle: "No se pudieron cargar los accesos API" },
  );
}

/* ---------- bot de X ---------- */

const X_CREDENTIAL_INPUTS = [
  ["api_key", "API key", "api-key"],
  ["api_secret", "Secreto de la API", "api-secret"],
  ["access_token", "Token de acceso", "access-token"],
  ["access_secret", "Secreto del token", "access-secret"],
];

function xCredentialFieldHtml(field, label, inputId, hints) {
  return `<div class="setting-row">
    <div class="setting-text">
      <label class="setting-label" for="x-${inputId}">${esc(label)}</label>
      <p class="setting-desc">${esc(credentialHint(hints, field))}</p>
    </div>
    <div class="setting-control">
      <div class="password-field">
        <input type="password" id="x-${inputId}" autocomplete="off" spellcheck="false">
        <button type="button" class="password-toggle" aria-controls="x-${inputId}">Mostrar</button>
      </div>
    </div>
  </div>`;
}

function xQueueTableHtml(items) {
  const rows = Array.isArray(items) ? items : [];
  if (rows.length === 0) {
    return '<p class="empty-inline">La cola está vacía.</p>';
  }
  return `<table class="accounts-table x-queue-table">
    <thead><tr>
      <th scope="col">Texto</th>
      <th scope="col">Origen</th>
      <th scope="col">Estado</th>
      <th scope="col">Fecha</th>
      <th scope="col">Error</th>
      <th scope="col"><span class="visually-hidden">Acción</span></th>
    </tr></thead>
    <tbody>${rows
      .map(
        (item) => `<tr>
          <td data-col="text"><span class="x-queue-text">${esc(item.text)}</span>${
            item.url
              ? `<span class="account-email">${esc(item.url)}</span>`
              : ""
          }</td>
          <td data-col="origin">${esc(item.origin)}</td>
          <td data-col="state"><span class="${queueStatusClass(item.status)}">${esc(queueStatusLabel(item.status))}</span></td>
          <td data-col="date">${esc(formatDateTime(item.created_at))}</td>
          <td data-col="error"><span class="x-queue-error">${esc(item.error ?? "")}</span></td>
          <td data-col="action">${
            item.status === "pending"
              ? `<button type="button" class="btn btn-secondary btn-sm" data-x-discard="${esc(item.id)}">Descartar</button>`
              : ""
          }</td>
        </tr>`,
      )
      .join("")}</tbody>
  </table>`;
}

function renderXContent(container, data) {
  const active = Boolean(data?.active);
  const sent = Number(data?.sent_today) || 0;
  const limit = Number(data?.daily_limit) || 0;
  const hints = data?.hints ?? {};
  const twikit = data?.mode === "twikit";
  const twikitUser = hints?.username ? `··${hints.username}` : "sin configurar";
  const reports = data?.reports ?? {};
  container.innerHTML = `<h2 class="admin-title" tabindex="-1">Bot de X</h2>
    <p class="section-desc">${
      twikit
        ? "Publica en X con twikit a través de un túnel SOCKS. La cuenta se configura en el servidor."
        : "Publica en X los tuits que se encolan. Sin las cuatro credenciales no se publica nada."
    }</p>
    <div class="callout ${active ? "callout-ok" : "callout-warn"}" role="status">
      <p class="callout-title">${esc(botStatus(data))}</p>
      <p class="meta">${esc(`${sent} enviados hoy · límite diario ${limit}`)}</p>
    </div>
    ${
      twikit
        ? `<div class="callout callout-warn" role="note">
            <p>twikit usa la API interna de X: incumple sus reglas de automatización y la cuenta puede quedar suspendida. Usuario configurado: ${esc(twikitUser)}.</p>
          </div>`
        : `<div class="callout callout-info" role="note">
            <p>La API de X para publicar puede tener coste según el plan de la cuenta: compruébalo antes de activar.</p>
          </div>`
    }

    <form class="settings-section x-form" id="x-form" aria-label="Credenciales del bot de X" novalidate>
      <div data-x-api-fields${twikit ? " hidden" : ""}>
        ${X_CREDENTIAL_INPUTS.map(([field, label, inputId]) =>
          xCredentialFieldHtml(field, label, inputId, hints),
        ).join("")}
      </div>
      <div class="setting-row">
        <div class="setting-text">
          <label class="setting-label" for="x-daily-limit">Límite diario</label>
          <p class="setting-desc">Tuits que puede publicar al día (0 = ninguno).</p>
        </div>
        <div class="setting-control">
          <input type="number" id="x-daily-limit" min="0" max="1000" step="1" value="${esc(limit)}">
        </div>
      </div>
      <p class="section-error" role="alert" hidden></p>
      <div class="section-foot">
        ${twikit ? "" : '<button type="button" class="btn btn-danger-outline" id="x-delete">Quitar credenciales</button>'}
        <button type="submit" class="btn btn-primary" id="x-save">Guardar</button>
      </div>
    </form>

    <section class="settings-section" id="section-x-reports" aria-labelledby="h-x-reports">
      <div class="section-head"><h2 id="h-x-reports">Qué se publica en X</h2></div>
      <div class="setting-row">
        <div class="setting-text">
          <label class="setting-label" for="x-post-stories">Noticias de Portada</label>
          <p class="setting-desc">Al entrar en Portada, titular y enlace, una sola vez. De 8 a 24 h, una cada media hora como mucho: la mejor situada de las que han entrado en la última hora.</p>
        </div>
        <div class="setting-control">
          <label class="switch">
            <input type="checkbox" role="switch" id="x-post-stories" data-x-report="stories" aria-label="Publicar en X las noticias de Portada"${reports.stories ? " checked" : ""}>
            <span class="switch-track" aria-hidden="true"></span>
            <span class="switch-text" aria-hidden="true">Publicar</span>
          </label>
        </div>
      </div>
      <div class="setting-row">
        <div class="setting-text">
          <label class="setting-label" for="x-story-min">Mínimo de medios</label>
          <p class="setting-desc">Medios que tienen que contar la noticia para que se publique (1 a 100). Con 1, valen todas.</p>
        </div>
        <div class="setting-control">
          <input type="number" id="x-story-min" min="1" max="100" step="1" value="${esc(data?.story_min_sources ?? "")}">
        </div>
      </div>
      <div class="setting-row">
        <div class="setting-text">
          <label class="setting-label" for="x-post-daily">Informe diario</label>
          <p class="setting-desc">Se publica al generar el resumen del día.</p>
        </div>
        <div class="setting-control">
          <label class="switch">
            <input type="checkbox" role="switch" id="x-post-daily" data-x-report="daily" aria-label="Publicar el informe diario en X"${reports.daily ? " checked" : ""}>
            <span class="switch-track" aria-hidden="true"></span>
            <span class="switch-text" aria-hidden="true">Publicar</span>
          </label>
        </div>
      </div>
      <div class="setting-row">
        <div class="setting-text">
          <label class="setting-label" for="x-post-weekly">Informe semanal</label>
          <p class="setting-desc">Se publica los domingos al generar el resumen semanal.</p>
        </div>
        <div class="setting-control">
          <label class="switch">
            <input type="checkbox" role="switch" id="x-post-weekly" data-x-report="weekly" aria-label="Publicar el informe semanal en X"${reports.weekly ? " checked" : ""}>
            <span class="switch-track" aria-hidden="true"></span>
            <span class="switch-text" aria-hidden="true">Publicar</span>
          </label>
        </div>
      </div>
      <p class="help">Los enlaces de los tuits apuntan a la web; si no es pública, no se podrá abrir desde X.</p>
      <p class="section-error" role="alert" hidden></p>
    </section>

    <section class="settings-section" aria-labelledby="h-x-queue">
      <div class="section-head"><h2 id="h-x-queue">Cola</h2></div>
      ${xQueueTableHtml(data?.queue)}
    </section>`;
  setupPasswordToggles(container);

  const reportsSection = container.querySelector("#section-x-reports");
  const reportKeys = {
    daily: "x_post_digest",
    weekly: "x_post_weekly",
    stories: "x_post_stories",
  };
  container.addEventListener("change", async (event) => {
    if (event.target.id === "x-story-min") {
      const minimum = storyMinValue(event.target.value);
      if (minimum === null) {
        sectionError(reportsSection, "El mínimo de medios tiene que ser un número entre 1 y 100.");
        return;
      }
      try {
        await api.patchSettings({ x_story_min_sources: minimum });
        clearSectionError(reportsSection);
        showSaved(reportsSection);
      } catch (error) {
        sectionError(reportsSection, apiMessage(error));
      }
      return;
    }
    const toggle = event.target.closest("[data-x-report]");
    if (!toggle) return;
    const key = reportKeys[toggle.dataset.xReport];
    const wanted = toggle.checked;
    toggle.disabled = true;
    try {
      await api.patchSettings({ [key]: wanted });
      clearSectionError(reportsSection);
      showSaved(reportsSection);
    } catch (error) {
      toggle.checked = !wanted;
      sectionError(reportsSection, apiMessage(error));
    } finally {
      toggle.disabled = false;
    }
  });

  container.addEventListener("submit", async (event) => {
    if (event.target.id !== "x-form") return;
    event.preventDefault();
    const error = container.querySelector(".section-error");
    error.hidden = true;
    const limitInput = container.querySelector("#x-daily-limit");
    if (dailyLimitValue(limitInput.value) === null) {
      error.textContent = "El límite diario tiene que ser un número entre 0 y 1000.";
      error.hidden = false;
      limitInput.focus();
      return;
    }
    const body = xFormPayload({
      apiKey: container.querySelector("#x-api-key").value,
      apiSecret: container.querySelector("#x-api-secret").value,
      accessToken: container.querySelector("#x-access-token").value,
      accessSecret: container.querySelector("#x-access-secret").value,
      dailyLimit: limitInput.value,
    });
    const button = container.querySelector("#x-save");
    setButtonBusy(button, true, "Guardando…");
    try {
      await api.saveXBot(body);
      toast("Bot de X guardado");
      route();
    } catch (failure) {
      error.textContent = apiMessage(failure);
      error.hidden = false;
    } finally {
      setButtonBusy(button, false);
    }
  });

  container.addEventListener("click", async (event) => {
    if (event.target.closest("#x-delete")) {
      openConfirm({
        title: "Quitar credenciales de X",
        text: "El bot quedará desactivado. La cola se conserva.",
        confirmLabel: "Quitar",
        busyLabel: "Quitando…",
        action: async () => {
          await api.deleteXBot();
          toast("Credenciales borradas");
          route();
        },
      });
      return;
    }
    const discard = event.target.closest("[data-x-discard]");
    if (!discard) return;
    setButtonBusy(discard, true, "Descartando…");
    try {
      await api.discardXQueue(discard.dataset.xDiscard);
      toast("Tuit descartado");
      route();
    } catch (failure) {
      showToastError(failure);
    } finally {
      setButtonBusy(discard, false);
    }
  });
}

async function renderAdminX(token) {
  setDocumentTitle("Bot de X");
  await renderAdmin(
    "x",
    token,
    () => api.xBot(),
    (content, data) => renderXContent(content, data),
    { errorTitle: "No se pudo cargar el bot de X" },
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

function mailPageHtml(mail, settings = {}) {
  const info = mailState(mail);
  const saved = info.kind === "web";
  const alerts = settings.alerts_email !== false;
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

    <section class="settings-section" id="section-mail-alerts" aria-labelledby="h-mail-alerts">
      <div class="setting-row">
        <div class="setting-text">
          <h3 id="h-mail-alerts" class="setting-label">Avisos de funcionamiento</h3>
          <p class="setting-desc">Cambios de estado de los periódicos y del proxy.</p>
        </div>
        <div class="setting-control">
          <label class="check">
            <input type="checkbox" id="mail-alerts"${alerts ? " checked" : ""}>
            <span>Avisarme por correo si un periódico o el proxy dejan de funcionar</span>
          </label>
          <div class="control-foot"><span class="save-status" role="status"></span></div>
        </div>
      </div>
    </section>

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

function paintMail(content, mail, token, settings, { saved = false } = {}) {
  content.innerHTML = mailPageHtml(mail, settings);
  wireMail(content, mail, token, settings);
  if (saved) showSaved(content);
}

function wireMail(content, mail, token, settings) {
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
      paintMail(content, updated, token, settings, { saved: true });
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

  const alerts = content.querySelector("#mail-alerts");
  const alertsSection = content.querySelector("#section-mail-alerts");
  alerts?.addEventListener("change", async () => {
    const wanted = alerts.checked;
    alerts.disabled = true;
    try {
      await api.patchSettings({ alerts_email: wanted });
      showSaved(alertsSection);
      clearSectionError(alertsSection);
    } catch (error) {
      alerts.checked = !wanted;
      sectionError(alertsSection, apiMessage(error));
    } finally {
      alerts.disabled = false;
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
    () => loadMailAdmin(api),
    (content, data) => paintMail(content, data.mail, token, data.settings),
    { errorTitle: "No se pudo cargar el correo" },
  );
}

/* ---------- proxy ---------- */

function proxyHealthRows(health) {
  const lastOk = health?.last_ok_at ? formatDateTime(health.last_ok_at) : "Nunca";
  const lastErrorAt = health?.last_error_at ? formatDateTime(health.last_error_at) : "";
  const lastError =
    lastErrorAt && health?.last_error
      ? `${lastErrorAt} · ${health.last_error}`
      : lastErrorAt || "Ninguno";
  return `<dl class="proxy-health">
    <div><dt>Último uso correcto</dt><dd>${esc(lastOk)}</dd></div>
    <div><dt>Último error</dt><dd>${esc(lastError)}</dd></div>
    <div><dt>Usos en 24 h</dt><dd>${esc(formatNumber(health?.uses_24h, 0))}</dd></div>
  </dl>`;
}

function proxyPageHtml(proxy) {
  const password = proxyPasswordState(proxy);
  const enabled = Boolean(proxy?.enabled);
  return `<div class="proxy-config">
    <h2 class="admin-title" tabindex="-1">Proxy</h2>
    <p class="section-desc">Para los periódicos que bloquean la IP de este servidor. En modo automático, si una descarga directa falla, se repite por aquí</p>

    <form class="settings-section proxy-form" id="proxy-form" aria-label="Proxy de descarga" novalidate>
      <div class="setting-row">
        <div class="setting-text">
          <label class="setting-label" for="proxy-url">Dirección</label>
          <p class="setting-desc" id="proxy-url-desc">Con esquema, host y puerto: https://host:8080.</p>
        </div>
        <div class="setting-control">
          <input type="url" id="proxy-url" autocomplete="off" autocapitalize="none" spellcheck="false" placeholder="https://host:8080" aria-describedby="proxy-url-desc" value="${esc(proxy?.url ?? "")}">
        </div>
      </div>
      <div class="setting-row">
        <div class="setting-text">
          <label class="setting-label" for="proxy-username">Usuario</label>
          <p class="setting-desc" id="proxy-username-desc">Opcional.</p>
        </div>
        <div class="setting-control">
          <input type="text" id="proxy-username" autocomplete="off" autocapitalize="none" spellcheck="false" aria-describedby="proxy-username-desc" value="${esc(proxy?.username ?? "")}">
        </div>
      </div>
      <div class="setting-row">
        <div class="setting-text">
          <p class="setting-label">Contraseña</p>
          <p class="setting-desc">Opcional; se guarda cifrada.</p>
        </div>
        <div class="setting-control">
          <div class="proxy-password">
            <span class="badge ${password.configured ? "badge-ok badge-dot" : "badge-warn"}">${esc(password.text)}</span>
            ${password.configured ? '<button type="button" class="btn btn-secondary btn-sm" id="proxy-change-password" aria-expanded="false">Cambiar</button>' : ""}
          </div>
          <div class="field proxy-password-edit"${password.configured ? " hidden" : ""}>
            <div class="password-field">
              <input type="password" id="proxy-password" autocomplete="off" spellcheck="false">
              <button type="button" class="password-toggle" aria-controls="proxy-password">Mostrar</button>
            </div>
            ${password.configured ? '<p class="help">Déjala vacía para conservar la guardada.</p>' : ""}
          </div>
        </div>
      </div>
      <div class="setting-row">
        <div class="setting-text"><p class="setting-label">Usar el proxy</p></div>
        <div class="setting-control">
          <label class="switch">
            <input type="checkbox" role="switch" id="proxy-enabled"${enabled ? " checked" : ""}>
            <span class="switch-track" aria-hidden="true"></span>
            <span class="switch-text" aria-hidden="true">Usar el proxy</span>
          </label>
        </div>
      </div>
      <p class="section-error" role="alert" hidden></p>
      <div class="section-foot">
        <span class="save-status" role="status"></span>
        <button type="button" class="btn btn-secondary" id="proxy-test">Probar</button>
        <button type="submit" class="btn btn-primary" id="proxy-save">Guardar</button>
      </div>
      <div id="proxy-test-result" aria-live="polite"></div>
    </form>

    <section class="settings-section" aria-labelledby="h-proxy-health">
      <div class="section-head"><h2 id="h-proxy-health">Salud</h2></div>
      <div id="proxy-health">${proxyHealthRows(proxy?.health)}</div>
    </section>

    ${
      proxy?.url
        ? `<section class="settings-section proxy-remove" aria-labelledby="h-proxy-remove">
      <div class="setting-row">
        <div class="setting-text">
          <h3 id="h-proxy-remove" class="setting-label">Quitar el proxy</h3>
          <p class="setting-desc">Se borra la configuración guardada y las descargas dejan de usarlo.</p>
        </div>
        <div class="setting-control">
          <div class="control-foot"><button type="button" class="btn btn-danger-outline" id="proxy-remove">Quitar</button></div>
        </div>
      </div>
    </section>`
        : ""
    }
  </div>`;
}

function paintProxy(content, proxy, token, { saved = false } = {}) {
  content.innerHTML = proxyPageHtml(proxy);
  wireProxy(content, proxy, token);
  if (saved) showSaved(content);
}

function wireProxy(content, proxy, token) {
  setupPasswordToggles(content);
  const form = content.querySelector("#proxy-form");
  const urlInput = content.querySelector("#proxy-url");
  const usernameInput = content.querySelector("#proxy-username");
  const passwordInput = content.querySelector("#proxy-password");
  const passwordEdit = content.querySelector(".proxy-password-edit");
  const changePassword = content.querySelector("#proxy-change-password");
  const enabledInput = content.querySelector("#proxy-enabled");
  const saveButton = content.querySelector("#proxy-save");
  const testButton = content.querySelector("#proxy-test");
  const resultBox = content.querySelector("#proxy-test-result");

  urlInput.addEventListener("input", () => clearFieldError(urlInput));

  changePassword?.addEventListener("click", () => {
    const opening = passwordEdit.hidden;
    passwordEdit.hidden = !opening;
    changePassword.setAttribute("aria-expanded", String(opening));
    changePassword.textContent = opening ? "Cancelar" : "Cambiar";
    if (opening) {
      passwordInput.focus();
    } else {
      passwordInput.value = "";
      clearFieldError(passwordInput);
    }
  });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    clearSectionError(form);
    clearFieldError(urlInput);
    const { url, error } = proxyUrlInput(urlInput.value);
    if (error) {
      setFieldError(urlInput, error);
      urlInput.focus();
      return;
    }
    const body = {
      url,
      username: usernameInput.value.trim(),
      enabled: enabledInput.checked,
    };
    if (!proxy.has_password || !passwordEdit.hidden) {
      if (passwordInput.value) body.password = passwordInput.value;
      else if (!proxy.has_password) body.password = "";
    }
    setButtonBusy(saveButton, true, "Guardando…");
    try {
      const updated = await api.saveProxy(body);
      paintProxy(content, updated, token, { saved: true });
    } catch (failure) {
      const message = apiMessage(failure);
      if (failure instanceof ApiError && failure.status === 400) {
        if (/contrase|usuario/i.test(message)) setFieldError(passwordInput, message);
        else if (/direcci|url|host|puerto|esquema/i.test(message)) setFieldError(urlInput, message);
        else sectionError(form, message);
      } else {
        sectionError(form, message);
      }
    } finally {
      setButtonBusy(saveButton, false);
    }
  });

  // Prueba el proxy guardado descargando la portada del primer periódico activo; la dirección
  // del formulario no es un destino, así que no se envía.
  testButton.addEventListener("click", async () => {
    setButtonBusy(testButton, true, "Probando…");
    resultBox.innerHTML = "";
    try {
      const result = await api.testProxy();
      const ok = Boolean(result?.ok);
      resultBox.innerHTML = `<div class="callout ${ok ? "callout-ok" : "callout-error"}" role="${ok ? "status" : "alert"}"><p>${ok ? "✓ " : ""}${esc(proxyTestText(result))}</p></div>`;
      const updated = await api.proxy().catch(() => null);
      if (updated) {
        const health = content.querySelector("#proxy-health");
        if (health) health.innerHTML = proxyHealthRows(updated.health);
      }
    } catch (failure) {
      resultBox.innerHTML = `<div class="callout callout-error" role="alert"><p>${esc(apiMessage(failure))}</p></div>`;
    } finally {
      setButtonBusy(testButton, false);
    }
  });

  content.querySelector("#proxy-remove")?.addEventListener("click", () => {
    openConfirm({
      title: "¿Quitar el proxy?",
      text: "Se borra la configuración guardada y las descargas dejan de usarlo.",
      confirmLabel: "Quitar",
      busyLabel: "Quitando…",
      action: async () => {
        await api.deleteProxy();
        toast("Proxy quitado");
        await renderAdminProxy(token);
      },
    });
  });
}

async function renderAdminProxy(token) {
  setDocumentTitle("Proxy");
  await renderAdmin(
    "proxy",
    token,
    () => api.proxy(),
    (content, proxy) => paintProxy(content, proxy, token),
    { errorTitle: "No se pudo cargar el proxy" },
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
  stopCriteriaKeys();
  const { hash, segments, query } = parseRoute();
  const fromHash = state.currentHash;
  const restoring =
    feedBackSnapshot &&
    segments[0] === "v" &&
    feedBackSnapshot.hash === hash &&
    (fromHash ?? "").startsWith("#/historia/")
      ? feedBackSnapshot
      : null;
  if (state.feed && segments[0] === "historia") {
    feedBackSnapshot = saveFeedBackSnapshot();
  } else if (!restoring) {
    feedBackSnapshot = null;
  }
  state.previousHash = state.currentHash;
  state.currentHash = hash;
  clearTimeout(state.statusTimer);
  state.statusTimer = null;
  clearInterval(state.monitorTimer);
  state.monitorTimer = null;
  state.feed = null;
  disconnectSegundaObserver();
  readTracker.clear();
  main.focus();
  if (!restoring) window.scrollTo({ top: 0 });
  if (document.body.classList.contains("search-open")) {
    closeMobileSearch({ restoreFocus: false });
  }

  if (state.papersOpen) renderPapers();

  if (restoring) {
    feedBackSnapshot = null;
    renderTabs(activeRoute());
    restoreFeedBackSnapshot(restoring, token);
    return;
  }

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
  if (segments[0] === "editorial") {
    renderTabs({ page: "editorial" });
    await renderEditorial(token);
    return;
  }
  if (segments[0] === "termometro") {
    renderTabs({ page: "termometro" });
    await renderThermometer(token);
    return;
  }
  // Enlaces de cuando La Liga tenía página propia.
  if (segments[0] === "video") {
    state.ligaLink = segments;
    location.replace(`#/v/${LIGA_VIEW}`);
    return;
  }
  if (segments[0] === "resumen") {
    renderTabs({ page: "resumen" });
    if (segments[1] === "semana") {
      await renderWeekly(
        token,
        segments[2] ? decodeURIComponent(segments[2]) : null,
      );
    } else {
      await renderDigest(token);
    }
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
  if (segments[0] === "api") {
    renderTabs({ page: "api" });
    await renderApiPage(token);
    return;
  }
  if (segments[0] === "acerca") {
    renderTabs({ page: "acerca" });
    await renderAcerca(token);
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
  if (segments[0] === "estado") {
    if (!state.user) {
      location.hash = "#/entrar";
      return;
    }
    if (!state.user.is_admin) {
      location.hash = "#/ajustes";
      return;
    }
    renderTabs({ page: "estado" });
    await renderMonitor(token);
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
    else if (page === "fotos") await renderAdminPhotos(token);
    else if (page === "opinion") await renderAdminOpinion(token);
    else if (page === "criterio") await renderAdminCriteria(token);
    else if (page === "cuentas") await renderAdminAccounts(token);
    else if (page === "accesos") await renderAdminAccesses(token);
    else if (page === "x") await renderAdminX(token);
    else if (page === "correo") await renderAdminMail(token);
    else if (page === "proxy") await renderAdminProxy(token);
    else if (page === "ia") await renderAdminAI(token);
    else if (page === "consumo") await renderUsage(token);
    else await renderAdminCollect(token);
    return;
  }
  const key = segments[0] === "v" ? decodeURIComponent(segments[1] ?? "general") : "general";
  renderTabs({ view: key });
  await renderFeed(key, token);
}

function restackWithoutImage(track) {
  const card = track.closest(".card");
  track.closest(".card-media, .opening-media")?.remove();
  if (!card) return;
  card.classList.add("card-noimage");
  if (card.closest(".card-stack")) return;

  const descriptors = feedCardDescriptors(card);
  const plan = planImageRelocation(descriptors, card.dataset.article, {
    heights: feedHeights(descriptors),
  });
  if (plan) applyRelocation(plan, card);
}

function setupGlobalHandlers() {
  setupAdminMenu(tabs.closest("nav"));
  main.addEventListener("click", (event) => {
    const copyLink = event.target.closest("[data-share-copy]");
    if (copyLink) {
      const url = copyLink.dataset.shareUrl || "";
      const copied = navigator.clipboard?.writeText(url);
      if (copied?.then) {
        copied.then(
          () => toast("Enlace copiado"),
          () => toast("No se pudo copiar el enlace", { error: true }),
        );
      } else {
        toast("No se pudo copiar el enlace", { error: true });
      }
      return;
    }
    const share = event.target.closest("[data-share]");
    if (share) {
      const story = renderedStories.get(String(share.dataset.share));
      if (story) {
        const url = storyShareUrl(story.id, window.location);
        void shareStory({ title: displayTitle(story), url }).then((result) => {
          if (result === "copied") toast("Texto copiado para compartir");
          else if (result === "error") toast("No se pudo compartir la noticia", { error: true });
        });
      }
      return;
    }
    const segundaRetry = event.target.closest("[data-segunda-retry]");
    if (segundaRetry) {
      const feed = state.feed;
      if (feed) {
        const segunda = ensureSegunda(feed);
        segunda.error = null;
        segunda.loading = false;
        void loadSegunda(feed);
      }
      return;
    }
    const segundaLoad = event.target.closest("[data-segunda-load]");
    if (segundaLoad) {
      if (state.feed) void loadSegunda(state.feed);
      return;
    }
    const compare = event.target.closest("[data-compare]");
    if (compare) {
      openCompareDialog(compare.dataset.compare, compare, compare.dataset.story);
      return;
    }
    const titleButton = event.target.closest("[data-title-dialog]");
    if (titleButton) {
      openTitleDialog(titleButton.dataset.titleDialog, titleButton);
      return;
    }
    if (event.target.closest("#load-more")) loadMore();
  });

  main.addEventListener("input", (event) => {
    if (event.target instanceof HTMLElement && event.target.matches("[aria-invalid='true']")) {
      clearFieldError(event.target);
    }
  });

  document.addEventListener("change", (event) => {
    const toggle = event.target.closest?.(".only-new-input");
    if (!toggle) return;
    setOnlyNewEnabled(toggle.checked);
  });

  document.addEventListener("click", (event) => {
    if (event.target.closest?.(".admin-nav a")) state.adminFocus = true;
  });

  bindCardPhotos(main, restackWithoutImage);

  window.addEventListener("hashchange", handleAddressChange);
  window.addEventListener("popstate", handleAddressChange);

  document.querySelectorAll("[data-close]").forEach((button) => {
    button.addEventListener("click", () => {
      document.getElementById(button.dataset.close)?.close();
    });
  });

  // Clic en el fondo (fuera de la caja): cierra la comparativa.
  compareDialog.addEventListener("click", (event) => {
    if (event.target !== compareDialog) return;
    const box = compareDialog.getBoundingClientRect();
    const outside =
      event.clientX < box.left ||
      event.clientX > box.right ||
      event.clientY < box.top ||
      event.clientY > box.bottom;
    if (outside) compareDialog.close();
  });
  compareDialog.addEventListener("close", () => {
    if (compareTrigger instanceof HTMLElement && compareTrigger.isConnected) {
      compareTrigger.focus();
    }
  });
  titleDialog?.addEventListener("close", () => {
    if (titleTrigger instanceof HTMLElement && titleTrigger.isConnected) {
      titleTrigger.focus();
    }
  });
  // El enlace del pie navega dentro de la app: el diálogo no debe quedar encima.
  compareLink.addEventListener("click", () => compareDialog.close());
  const closeDialogsOnNavigate = () => {
    if (compareDialog.open) compareDialog.close();
    if (titleDialog.open) titleDialog.close();
    if (proposalDialog?.open) proposalDialog.close();
  };
  window.addEventListener("hashchange", closeDialogsOnNavigate);
  window.addEventListener("popstate", closeDialogsOnNavigate);
}

async function boot() {
  renderToday();
  setInterval(renderToday, UPDATED_TICK_MS);
  setInterval(pollSession, SESSION_POLL_MS);
  setupSearch();
  setupGlobalHandlers();
  setupConfirmDialog();
  setupProposalDialog();
  setupPapers();

  if (!currentHash(location)) {
    history.replaceState(null, "", "#/v/general");
  }
  syncCanonicalAddress();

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
