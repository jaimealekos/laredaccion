/* Rutas de Administración y estado de la cuenta de correo. Funciones puras. */

/** Enlaces de la navegación secundaria de Administración, en su orden. */
export const ADMIN_PAGES = [
  { key: "recogida", path: "#/admin", label: "Recogida y archivo" },
  { key: "periodicos", path: "#/admin/periodicos", label: "Periódicos" },
  { key: "cuentas", path: "#/admin/cuentas", label: "Cuentas" },
  { key: "correo", path: "#/admin/correo", label: "Correo" },
  { key: "ia", path: "#/admin/ia", label: "Motor de IA" },
  { key: "consumo", path: "#/admin/consumo", label: "Consumo IA" },
  { key: "estado", path: "#/admin/estado", label: "Estado" },
];

const ADMIN_KEYS = new Set(ADMIN_PAGES.map((item) => item.key));

/** Página de Administración de una ruta (`segments` de parseRoute) o null. */
export function adminPage(segments) {
  if (!Array.isArray(segments) || segments[0] !== "admin") return null;
  return ADMIN_KEYS.has(segments[1]) ? segments[1] : "recogida";
}

const OLD_ROUTES = {
  consumo: "#/admin/consumo",
  estado: "#/admin/estado",
  cuentas: "#/admin/cuentas",
};

/** Nueva ruta para una ruta vieja, o null. */
export function adminRedirect(segments) {
  const key = Array.isArray(segments) ? segments[0] : null;
  return OLD_ROUTES[key] ?? null;
}

/** Categorías de una fuente, con las etiquetas del selector. */
export const SOURCE_CATEGORIES = [
  { value: "general", label: "General" },
  { value: "deportes", label: "Deportes" },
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
