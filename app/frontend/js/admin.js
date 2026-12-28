/* Rutas de Administración y estado de la cuenta de correo. Funciones puras. */

import { escapeHtml as esc } from "./format.js";

/** Enlaces de la navegación secundaria de Administración, en su orden. */
export const ADMIN_PAGES = [
  { key: "recogida", path: "#/admin", label: "Recogida y archivo" },
  { key: "periodicos", path: "#/admin/periodicos", label: "Periódicos" },
  { key: "fotos", path: "#/admin/fotos", label: "Fotos" },
  { key: "opinion", path: "#/admin/opinion", label: "Opinión" },
  { key: "criterio", path: "#/admin/criterio", label: "Tu criterio" },
  { key: "cuentas", path: "#/admin/cuentas", label: "Cuentas" },
  { key: "accesos", path: "#/admin/accesos", label: "Accesos API" },
  { key: "x", path: "#/admin/x", label: "Bot de X" },
  { key: "correo", path: "#/admin/correo", label: "Correo" },
  { key: "proxy", path: "#/admin/proxy", label: "Proxy" },
  { key: "ia", path: "#/admin/ia", label: "Motor de IA" },
  { key: "consumo", path: "#/admin/consumo", label: "Consumo IA" },
];

const ADMIN_KEYS = new Set(ADMIN_PAGES.map((item) => item.key));

/** Página de Administración de una ruta (`segments` de parseRoute) o null. */
export function adminPage(segments) {
  if (!Array.isArray(segments) || segments[0] !== "admin") return null;
  return ADMIN_KEYS.has(segments[1]) ? segments[1] : "recogida";
}

const OLD_ROUTES = {
  consumo: "#/admin/consumo",
  cuentas: "#/admin/cuentas",
};

/** Nueva ruta para una ruta vieja, o null. */
export function adminRedirect(segments) {
  if (!Array.isArray(segments)) return null;
  if (segments[0] === "admin" && segments[1] === "estado") return "#/estado";
  return OLD_ROUTES[segments[0]] ?? null;
}

/** Categorías de una fuente, con las etiquetas del selector. */
export const SOURCE_CATEGORIES = [
  { value: "general", label: "General" },
  { value: "deportes", label: "Deportes" },
];

/** Líneas ideológicas editables de un medio; el valor vacío es «sin asignar». */
export const IDEOLOGY_OPTIONS = [
  { value: "", label: "Sin asignar" },
  { value: "izquierda", label: "Izquierda" },
  { value: "centroizquierda", label: "Centroizquierda" },
  { value: "centro", label: "Centro" },
  { value: "centroderecha", label: "Centroderecha" },
  { value: "derecha", label: "Derecha" },
];

const SOURCE_SCHEME = /^[a-z][a-z0-9+.-]*:\/\//i;

/** Normaliza la dirección escrita: sin esquema añade https://. Devuelve {url} o {error}. */
export function sourceUrlInput(raw) {
  const text = String(raw ?? "").trim();
  if (!text) return { error: "Escribe la dirección de la portada." };
  if (/\s/.test(text)) return { error: "La dirección no puede tener espacios." };
  const url = SOURCE_SCHEME.test(text) ? text : `https://${text}`;
  let parsed;
  try {
    parsed = new URL(url);
  } catch {
    return { error: "Escribe una dirección válida, p. ej. elsaltodiario.com." };
  }
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    return { error: "La dirección tiene que empezar por http o https." };
  }
  if (!parsed.hostname.includes(".")) {
    return { error: "Escribe una dirección válida, p. ej. elsaltodiario.com." };
  }
  return { url };
}

/** Datos de la tarjeta de resultado de un descubrimiento (muestra de 8 titulares como máximo). */
export function discoveryCard(discovery) {
  const sample = Array.isArray(discovery?.sample) ? discovery.sample : [];
  return {
    id: String(discovery?.id ?? ""),
    name: String(discovery?.name ?? ""),
    homeUrl: String(discovery?.home_url ?? ""),
    rssUrls: Array.isArray(discovery?.rss_urls) ? [...discovery.rss_urls] : [],
    scrapeHome: Boolean(discovery?.scrape_home),
    selector: discovery?.selector ? String(discovery.selector) : null,
    notes: Array.isArray(discovery?.notes) ? [...discovery.notes] : [],
    needsProxy: Boolean(discovery?.needs_proxy),
    sample: sample.slice(0, 8),
  };
}

/** Cuerpo de `POST /sources` con los campos editables de la tarjeta. */
export function sourceFromDiscovery(discovery, { name, category } = {}) {
  const card = discoveryCard(discovery);
  return {
    id: card.id,
    name: String(name ?? card.name).trim(),
    category: String(category ?? "general"),
    home_url: card.homeUrl,
    rss_urls: card.rssUrls,
    scrape_home: card.scrapeHome,
    selector: card.selector,
  };
}

/** Estado visible de la configuración de correo de `GET /mail`. */
export function mailState(mail) {
  const configured = Boolean(mail?.configured);
  const source = mail?.source ?? null;
  const address = mail?.address ?? null;
  if (configured && source === "web") {
    return {
      kind: "web",
      address,
      title: `Activo: invitaciones desde ${address ?? ""}`,
    };
  }
  if (configured && source === "entorno") {
    return {
      kind: "entorno",
      address,
      title: "Activo por variables de entorno",
    };
  }
  return {
    kind: "none",
    address: null,
    title: "Sin configurar: las invitaciones se copian a mano",
  };
}

/** Datos de Administración → Periódicos; si el proxy falla, falla la página. */
export async function loadSourcesAdmin(api) {
  const [data, proxy] = await Promise.all([api.sources(), api.proxy()]);
  return { items: data.items ?? [], proxy };
}

/** Datos de Administración → Fotos; si falla la prioridad o los medios, falla la página. */
export async function loadPhotoPriorityAdmin(api) {
  const [data, priority] = await Promise.all([api.sources(), api.photoPriority()]);
  return { sources: data.items ?? [], entries: priority.items ?? [] };
}

/** Datos de Administración → Opinión; si falla la lista de temas, falla la página. */
export async function loadOpinionTopicsAdmin(api) {
  const data = await api.opinionTopics();
  return { items: data?.items ?? [] };
}

/** Datos de Administración → Correo; si los ajustes fallan, falla la página. */
export async function loadMailAdmin(api) {
  const [mail, settings] = await Promise.all([api.mail(), api.settings()]);
  return { mail, settings };
}

/** Texto de la fila de líneas propuestas según cuántos medios faltan. */
export function proposalText(count) {
  const number = Number(count) || 0;
  return `Hay ${number} ${number === 1 ? "medio" : "medios"} sin línea ideológica y con una propuesta preparada.`;
}

/** Filas del diálogo de líneas propuestas, en el orden recibido. */
export function proposalRowsHtml(items) {
  const list = Array.isArray(items) ? items : [];
  return list
    .map(
      (item) =>
        `<div class="proposal-row"><dt>${esc(item?.name ?? "")}</dt><dd>${esc(item?.ideology_label ?? "")}</dd></div>`,
    )
    .join("");
}
