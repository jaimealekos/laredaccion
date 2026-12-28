/* Opinión: temas, barra de posturas, viñetas y visor. */

import { escapeHtml as esc } from "./format.js";

const SHOWN = 4;
const VIEWER_TITLE_ID = "opinion-viewer-title";

const STANCE_LABELS = { yes: "A favor", unclear: "Con matices", no: "En contra" };

function list(value) {
  return Array.isArray(value) ? value : [];
}

function clean(value) {
  return String(value ?? "").trim();
}

function count(number, one, many) {
  return `${number} ${number === 1 ? one : many}`;
}

function bylineParts(column) {
  const source = clean(column?.source_name);
  const author = clean(column?.author);
  return {
    source,
    author: author && author !== source ? author : "",
  };
}

function signatureOf(column) {
  return bylineParts(column).author || bylineParts(column).source;
}

function bylineHtml(column) {
  const { author, source } = bylineParts(column);
  if (author && source) {
    return `<p class="opinion-by"><b>${esc(author)}</b> <span>${esc(source)}</span></p>`;
  }
  const name = author || source;
  return name ? `<p class="opinion-by">${esc(name)}</p>` : "";
}

function linkHtml(column, extraClass = "") {
  const className = ["opinion-link", extraClass].filter(Boolean).join(" ");
  return `<a class="${className}" href="${esc(column?.url ?? "")}" target="_blank" rel="noopener noreferrer">${esc(column?.title ?? "")}</a>`;
}

function photoHtml(url) {
  if (!clean(url)) return "";
  return `<div class="opinion-ph"><img src="${esc(url)}" alt="" loading="lazy" referrerpolicy="no-referrer"></div>`;
}

function columnsOf(topic) {
  return list(topic?.columns);
}

function sourceCount(columns) {
  const ids = new Set();
  for (const column of columns) {
    const key = clean(column?.source_id) || clean(column?.source_name);
    if (key) ids.add(key);
  }
  return ids.size;
}

function groupHtml(key, label, columns, leadSummary) {
  const items = columns.map((column, index) =>
    columnItemHtml(column, index === 0 && leadSummary, index >= SHOWN),
  );
  const rest = Math.max(0, columns.length - SHOWN);
  const more = rest
    ? `<button type="button" class="opinion-more">Ver ${rest} más</button>`
    : "";
  return `<section class="opinion-side opinion-side-${key} opinion-${key}" aria-label="${esc(label)}">
    <h3><span>${esc(label)}</span> <span class="opinion-side-count">${columns.length}</span></h3>
    <ol class="opinion-list">${items.join("")}</ol>
    ${more}
  </section>`;
}

function columnItemHtml(column, lead, hidden = false) {
  return `<li class="opinion-piece${lead ? " is-lead" : ""}"${hidden ? " hidden" : ""}>
    ${bylineHtml(column)}
    ${linkHtml(column)}
    ${lead && clean(column?.summary) ? `<p class="opinion-summary">${esc(column.summary)}</p>` : ""}
  </li>`;
}

function markHtml(column) {
  return `<a class="opinion-mark" href="${esc(column?.url ?? "")}" target="_blank" rel="noopener noreferrer" tabindex="-1" aria-hidden="true" data-signature="${esc(signatureOf(column))}" data-title="${esc(column?.title ?? "")}"></a>`;
}

function tallyHtml(groups) {
  const bars = groups
    .map((group) => {
      const size = group.items.length;
      const grow = Math.max(size, 1);
      return `<div class="opinion-group opinion-${group.key}" style="flex-grow:${grow}">
        <span class="opinion-marks" aria-hidden="true">${group.items.map(markHtml).join("")}</span>
        <span class="opinion-group-label"><b>${size}</b> ${esc(group.label)}</span>
      </div>`;
    })
    .join("");
  return `<div class="opinion-tally-box">
    <div class="opinion-tally" role="group" aria-label="Posturas por columna">${bars}</div>
    <p class="opinion-tally-note" aria-live="polite"></p>
  </div>`;
}

function debatePanelHtml(topic, columns) {
  const groups = [
    { key: "yes", label: clean(topic.yes_label) || STANCE_LABELS.yes, items: columns.filter((column) => column?.stance === "yes") },
    { key: "unclear", label: STANCE_LABELS.unclear, items: columns.filter((column) => column?.stance !== "yes" && column?.stance !== "no") },
    { key: "no", label: clean(topic.no_label) || STANCE_LABELS.no, items: columns.filter((column) => column?.stance === "no") },
  ];
  const total = Number.isFinite(Number(topic.n_columns)) ? Number(topic.n_columns) : columns.length;
  const sources = Number.isFinite(Number(topic.n_sources)) ? Number(topic.n_sources) : sourceCount(columns);
  return `<p class="opinion-count">${esc(count(total, "columna", "columnas"))} de ${esc(count(sources, "medio", "medios"))}</p>
    <h2 class="opinion-topic-title" tabindex="-1">${esc(topic.question ?? topic.name ?? "")}</h2>
    ${tallyHtml(groups)}
    <div class="opinion-sides">${groups.map((group) => groupHtml(group.key, group.label, group.items, true)).join("")}</div>`;
}

function plainPanelHtml(topic, columns) {
  const first =
    columns.find((column) => clean(column?.image) && clean(column?.summary)) ??
    columns.find((column) => clean(column?.image)) ??
    columns[0];
  if (!first) {
    return `<h2 class="opinion-topic-title" tabindex="-1">${esc(topic.name ?? "")}</h2>`;
  }
  const others = columns.filter((column) => column !== first);
  return `<h2 class="opinion-topic-title" tabindex="-1">${esc(topic.name ?? "")}</h2>
    <div class="opinion-angles">
      <article class="opinion-first">
        ${photoHtml(first.image)}
        ${bylineHtml(first)}
        ${linkHtml(first)}
        ${clean(first.summary) ? `<p class="opinion-summary">${esc(first.summary)}</p>` : ""}
      </article>
      <div class="opinion-plain">
        <ol class="opinion-list">${others.map((column) => columnItemHtml(column, false)).join("")}</ol>
      </div>
    </div>`;
}

/** Panel del tema abierto: con barra si `topic.debate`; si no, sin posturas. */
export function topicPanelHtml(topic) {
  if (!topic) return "";
  const columns = columnsOf(topic);
  return `<div class="opinion-topic-panel">${
    topic.debate ? debatePanelHtml(topic, columns) : plainPanelHtml(topic, columns)
  }</div>`;
}

/** Botones de los temas, con nombre y número; el primero abierto. */
export function topicRailHtml(topics = []) {
  const items = list(topics);
  if (!items.length) return "";
  return `<nav class="opinion-topics" aria-label="Temas de opinión">${items
    .map((topic, index) => {
      const columns = columnsOf(topic);
      const total = Number.isFinite(Number(topic.n_columns))
        ? Number(topic.n_columns)
        : columns.length;
      return `<button type="button" class="opinion-topic" data-open-topic="${esc(topic.id ?? "")}" aria-pressed="${index === 0 ? "true" : "false"}">${esc(topic.name ?? "")} <span>${esc(String(total))}</span></button>`;
    })
    .join("")}</nav>`;
}

/** Viñetas: la miniatura es un botón que abre el visor. */
export function cartoonsHtml(cartoons = []) {
  const items = list(cartoons);
  if (!items.length) return "";
  return `<section class="opinion-cartoons" aria-labelledby="opinion-cartoons-title">
    <h2 id="opinion-cartoons-title">Viñetas</h2>
    <div class="opinion-toons">${items
      .map(
        (cartoon, index) => `<article class="opinion-toon">
          <button type="button" class="opinion-toon-button" data-cartoon="${index}" aria-label="Ampliar viñeta: ${esc(cartoon?.title ?? "")}">
            ${clean(cartoon?.image) ? `<span class="opinion-ph opinion-toon-ph"><img src="${esc(cartoon.image)}" alt="" loading="lazy" referrerpolicy="no-referrer"></span>` : ""}
          </button>
          ${linkHtml(cartoon)}
          ${bylineHtml(cartoon)}
        </article>`,
      )
      .join("")}</div>
  </section>`;
}

function nextVoicesHtml(topic) {
  const columns = columnsOf(topic);
  const chosen = [];
  if (topic.debate) {
    const yes = columns.find((column) => column?.stance === "yes");
    const no = columns.find((column) => column?.stance === "no");
    if (yes) chosen.push(yes);
    if (no) chosen.push(no);
  }
  for (const column of columns) {
    if (chosen.length >= 2) break;
    if (!chosen.includes(column)) chosen.push(column);
  }
  if (!chosen.length) return "";
  return `<div class="opinion-next-voices">${chosen
    .map((column) => `<div class="opinion-voice">${linkHtml(column)}${bylineHtml(column)}</div>`)
    .join("")}</div>`;
}

function nextCardsHtml(topics, activeId) {
  const active = String(activeId ?? "");
  return list(topics)
    .filter((topic) => String(topic?.id ?? "") !== active)
    .slice(0, 3)
    .map(
      (topic) => `<article class="opinion-next-card">
      <h3><button type="button" class="opinion-next-open" data-open-topic="${esc(topic.id ?? "")}">${esc(topic.question ?? topic.name ?? "")}</button></h3>
      ${nextVoicesHtml(topic)}
    </article>`,
    )
    .join("");
}

/** «También se discute»: hasta tres temas más, con su titular como botón. */
export function discussionHtml(topics = [], activeId = null) {
  if (list(topics).length < 2) return "";
  return `<section class="opinion-next" aria-labelledby="opinion-next-title">
    <h2 id="opinion-next-title">También se discute</h2>
    <div class="opinion-next-grid" data-opinion-next>${nextCardsHtml(topics, activeId)}</div>
  </section>`;
}

/** «Por libre»: columnas que hoy no discuten con nadie. */
export function looseHtml(loose = []) {
  const items = list(loose);
  if (!items.length) return "";
  return `<section class="opinion-loose" aria-labelledby="opinion-loose-title">
    <h2 id="opinion-loose-title">Por libre</h2>
    <ul class="opinion-loose-list">${items
      .map((column) => `<li>${linkHtml(column)}${bylineHtml(column)}</li>`)
      .join("")}</ul>
  </section>`;
}

function viewerHtml() {
  return `<dialog class="opinion-viewer" aria-labelledby="${VIEWER_TITLE_ID}">
    <figure class="opinion-viewer-figure">
      <img class="opinion-viewer-image" src="" alt="" referrerpolicy="no-referrer">
      <figcaption class="opinion-viewer-caption">
        <p class="visually-hidden opinion-viewer-title" id="${VIEWER_TITLE_ID}"></p>
        <p class="opinion-viewer-author"></p>
        <p class="opinion-viewer-source"></p>
        <a class="opinion-viewer-link" href="#" target="_blank" rel="noopener noreferrer"></a>
      </figcaption>
    </figure>
  </dialog>`;
}

function legacyItemHtml(article) {
  const { author, source } = bylineParts(article);
  const signature = author || source;
  const when = article?.first_seen || article?.published_at;
  const relative = when ? relativeLabel(when) : "";
  const meta = [source, relative].filter(Boolean).join(" · ");
  return `<article class="opinion-legacy-item">
    ${signature ? `<p class="opinion-legacy-signature">${esc(signature)}</p>` : ""}
    <h2 class="opinion-legacy-title">${linkHtml(article)}</h2>
    ${meta ? `<p class="opinion-legacy-meta">${esc(meta)}</p>` : ""}
    ${clean(article?.summary) ? `<p class="opinion-legacy-summary">${esc(article.summary)}</p>` : ""}
  </article>`;
}

function relativeLabel(iso) {
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) return "";
  const minutes = Math.max(0, Math.floor((Date.now() - then) / 60_000));
  if (minutes < 60) return minutes < 1 ? "ahora mismo" : `hace ${minutes} min`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `hace ${hours} h`;
  if (hours < 48) return "ayer";
  const days = Math.floor(hours / 24);
  return `hace ${days} días`;
}

function legacyListHtml(items) {
  const entries = list(items);
  if (!entries.length) {
    return '<div class="empty"><p>Todavía no hay artículos de opinión.</p></div>';
  }
  return `<div class="opinion-legacy">${entries.map(legacyItemHtml).join("")}</div>`;
}

function hasPageContent(page) {
  if (!page || typeof page !== "object") return false;
  return ["topics", "cartoons", "loose"].some(
    (key) => list(page[key]).length > 0,
  );
}

function pageHtml(page) {
  const topics = list(page.topics);
  const first = topics[0] ?? null;
  return `<div class="opinion-page">
    <header class="opinion-head"><h1>Opinión</h1></header>
    ${topicRailHtml(topics)}
    <section class="opinion-stage" aria-live="polite">${first ? topicPanelHtml(first) : ""}</section>
    ${cartoonsHtml(page.cartoons)}
    ${discussionHtml(topics, first?.id ?? null)}
    ${looseHtml(page.loose)}
    <details class="opinion-order">
      <summary>Cómo se ordena esta página</summary>
      <p>La postura de cada columna la deduce una IA del titular y la entradilla; si no está clara, la columna va al centro (con matices). Los temas salen primero por más medios distintos y después por más columnas. Dentro de cada postura, primero una columna de cada medio y luego la siguiente.</p>
    </details>
    ${viewerHtml()}
  </div>`;
}

/** HTML completo de la página de Opinión; sin `page` o vacía, la lista de hoy. */
export function opinionHtml(data = {}) {
  const page = data?.page;
  if (hasPageContent(page)) return pageHtml(page);
  return `<header class="opinion-head"><h1>Opinión</h1></header>${legacyListHtml(data?.items)}`;
}

/** ¿Cierra el visor un clic en este elemento? El enlace no lo cierra. */
export function viewerDismiss(target, dialog) {
  if (target === dialog) return true;
  if (!target || typeof target.closest !== "function") return false;
  return !target.closest("a");
}

function prefersReducedMotion(doc) {
  try {
    return Boolean(
      doc?.defaultView?.matchMedia?.("(prefers-reduced-motion: reduce)").matches,
    );
  } catch {
    return false;
  }
}

function openViewer(dialog, cartoon, state) {
  if (!dialog) return;
  const image = dialog.querySelector(".opinion-viewer-image");
  const author = dialog.querySelector(".opinion-viewer-author");
  const source = dialog.querySelector(".opinion-viewer-source");
  const link = dialog.querySelector(".opinion-viewer-link");
  const title = dialog.querySelector(".opinion-viewer-title");
  const name = clean(cartoon?.title);
  const medium = clean(cartoon?.source_name);
  const signature = clean(cartoon?.author);
  state.current = cartoon;
  state.tried = false;
  if (image) {
    image.hidden = false;
    image.src = clean(cartoon?.full_image) || clean(cartoon?.image);
    image.alt = name;
  }
  if (title) title.textContent = name;
  if (author) {
    author.textContent = signature;
    author.hidden = !signature;
  }
  if (source) {
    source.textContent = medium;
    source.hidden = !medium;
  }
  if (link) {
    link.href = clean(cartoon?.url);
    link.textContent = medium ? `Ver en ${medium}` : "Ver";
  }
  if (typeof dialog.showModal === "function") dialog.showModal();
  else dialog.open = true;
}

/** Enlaza temas, «Ver más», visor de viñetas y fotos que fallan. */
export function wireOpinion(root, page) {
  if (!root || typeof root.querySelector !== "function") return;
  const doc = root.ownerDocument ?? (typeof document !== "undefined" ? document : null);
  const topics = list(page?.topics);
  const cartoons = list(page?.cartoons);
  const stage = root.querySelector(".opinion-stage");
  const nextHost = root.querySelector("[data-opinion-next]");
  const dialog = root.querySelector(".opinion-viewer");
  let activeId = topics.length ? String(topics[0]?.id ?? "") : null;
  let cartoonOpener = null;
  const viewerState = { current: null, tried: false };

  const topicById = (id) =>
    topics.find((topic) => String(topic?.id ?? "") === String(id));

  const openTopic = (id, { focus = false } = {}) => {
    const topic = topicById(id);
    if (!topic || !stage) return;
    activeId = String(topic.id ?? "");
    stage.innerHTML = topicPanelHtml(topic);
    for (const button of root.querySelectorAll(".opinion-topic")) {
      button.setAttribute("aria-pressed", String(button.dataset.openTopic === activeId));
    }
    if (nextHost) nextHost.innerHTML = nextCardsHtml(topics, activeId);
    if (focus) {
      const heading = stage.querySelector(".opinion-topic-title");
      stage.scrollIntoView?.({
        behavior: prefersReducedMotion(doc) ? "auto" : "smooth",
        block: "start",
      });
      heading?.focus?.({ preventScroll: true });
    }
  };

  if (stage) {
    stage.addEventListener("pointerover", (event) => {
      const mark = event.target?.closest?.(".opinion-mark");
      const note = stage.querySelector(".opinion-tally-note");
      if (!mark || !note) return;
      note.textContent = [mark.dataset.signature, mark.dataset.title]
        .filter(Boolean)
        .join(" · ");
    });
    stage.addEventListener("pointerleave", () => {
      const note = stage.querySelector(".opinion-tally-note");
      if (note) note.textContent = "";
    });
  }

  root.addEventListener("click", (event) => {
    const target = event.target;
    if (!target || typeof target.closest !== "function") return;
    const topicButton = target.closest("[data-open-topic]");
    if (topicButton) {
      const fromRail = Boolean(topicButton.classList?.contains("opinion-topic"));
      openTopic(topicButton.dataset.openTopic, { focus: !fromRail });
      return;
    }
    const more = target.closest(".opinion-more");
    if (more) {
      const side = more.closest(".opinion-side");
      for (const piece of side?.querySelectorAll(".opinion-piece[hidden]") ?? []) {
        piece.hidden = false;
      }
      more.remove();
      return;
    }
    const toon = target.closest(".opinion-toon-button");
    if (toon) {
      const cartoon = cartoons[Number(toon.dataset.cartoon)];
      if (!cartoon || !dialog) return;
      cartoonOpener = toon;
      openViewer(dialog, cartoon, viewerState);
    }
  });

  if (dialog) {
    const image = dialog.querySelector(".opinion-viewer-image");
    image?.addEventListener("error", () => {
      const full = clean(viewerState.current?.full_image);
      const fallback = clean(viewerState.current?.image);
      if (viewerState.tried || !fallback || !full || fallback === full) return;
      viewerState.tried = true;
      image.src = fallback;
    });
    dialog.addEventListener("click", (event) => {
      if (viewerDismiss(event.target, dialog)) dialog.close();
    });
    dialog.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        event.preventDefault?.();
        dialog.close();
      }
    });
    dialog.addEventListener("cancel", (event) => {
      event.preventDefault?.();
      dialog.close();
    });
    dialog.addEventListener("close", () => {
      viewerState.current = null;
      if (cartoonOpener?.focus) cartoonOpener.focus();
      cartoonOpener = null;
    });
  }

  root.addEventListener(
    "error",
    (event) => {
      const image = event.target;
      if (!image || image.tagName !== "IMG") return;
      if (image.closest?.(".opinion-viewer")) return;
      const photo = image.closest?.(".opinion-ph");
      if (photo) {
        const toon = photo.closest(".opinion-toon");
        if (toon) toon.remove();
        else photo.remove();
      }
    },
    true,
  );
}

function stanceOptionsHtml(selected) {
  const options = [
    { value: "yes", label: STANCE_LABELS.yes },
    { value: "unclear", label: STANCE_LABELS.unclear },
    { value: "no", label: STANCE_LABELS.no },
  ];
  const valid = options.some((option) => option.value === selected);
  const blank = valid
    ? ""
    : '<option value="" selected disabled>Sin asignar</option>';
  return `${blank}${options
    .map(
      (option) =>
        `<option value="${option.value}"${option.value === selected ? " selected" : ""}>${esc(option.label)}</option>`,
    )
    .join("")}`;
}

/** Administración → Opinión: temas con pregunta, su interruptor y sus posturas. */
export function opinionAdminHtml(topics = []) {
  const items = list(topics).filter((topic) => clean(topic?.question));
  const body = items.length
    ? items
        .map((topic) => {
          const columns = columnsOf(topic);
          return `<section class="opinion-admin-topic" data-opinion-admin-topic="${esc(topic.id ?? "")}" data-question="${esc(topic.question ?? "")}">
      <div class="section-head">
        <h3>${esc(topic.name ?? "")}</h3>
        <label class="switch">
          <input type="checkbox" role="switch" data-opinion-visible${topic.hidden ? "" : " checked"} aria-label="Mostrar la barra de ${esc(topic.name ?? "")}">
          <span class="switch-track" aria-hidden="true"></span>
          <span class="switch-text">Mostrar la barra</span>
        </label>
      </div>
      <p class="section-desc">${esc(topic.question ?? "")}${
        topic.debate || topic.hidden
          ? ""
          : " <b>Ahora sale sin barra: faltan posturas claras en los dos lados.</b>"
      }</p>
      <div class="source-list opinion-admin-columns">${columns
        .map((column) => {
          const { author, source } = bylineParts(column);
          const signature = author || source;
          const stance = ["yes", "unclear", "no"].includes(column?.stance)
            ? column.stance
            : "";
          return `<div class="source-row opinion-admin-row" data-opinion-column="${esc(column?.id ?? "")}" data-previous-stance="${esc(stance)}">
        <div class="source-id">
          <span class="source-name">${esc(signature)}</span>
          <span class="source-category">${esc(column?.title ?? "")}</span>
        </div>
        <label class="opinion-admin-stance">
          <span class="switch-text">Postura</span>
          <select data-opinion-stance aria-label="Postura de ${esc(column?.title ?? "")} en ${esc(topic.name ?? "")}">${stanceOptionsHtml(stance)}</select>
        </label>
      </div>`;
        })
        .join("")}</div>
    </section>`;
        })
        .join("")
    : '<p class="empty-inline">Todavía no hay temas con pregunta.</p>';
  return `<section class="opinion-admin" id="section-opinion-admin" aria-labelledby="h-opinion-admin">
    <div class="section-head"><h2 id="h-opinion-admin" class="admin-title" tabindex="-1">Opinión</h2></div>
    <p class="section-desc">Cada tema con pregunta tiene su barra de posturas. Oculta la barra para que el tema salga sin posturas y corrige la postura de una columna si la IA no acertó.</p>
    ${body}
    <p class="section-error" role="alert" hidden></p>
  </section>`;
}
