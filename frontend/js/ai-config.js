/* Lógica pura de Administración → Motor de IA. */

const PRICE_FORMAT = new Intl.NumberFormat("es-ES", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 4,
});

function normalizeText(value) {
  return String(value ?? "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase();
}

/** Estado visible de la clave de un proveedor: {kind, text}. */
export function keyState(key) {
  const configured = Boolean(key?.configured);
  const hint = String(key?.hint ?? "").trim();
  const suffix = hint ? ` ··${hint}` : "";
  if (configured && key?.source === "web") {
    return { kind: "web", text: `Guardada en la web${suffix}` };
  }
  if (configured) {
    return { kind: "env", text: `Del entorno${suffix}` };
  }
  return { kind: "none", text: "Sin clave" };
}

/** Qué ofrece el proveedor: chat y embeddings, o solo chat. */
export function capabilityText(provider) {
  return provider?.chat && provider?.embeddings ? "Chat y embeddings" : "Solo chat";
}

function priceValue(value) {
  if (value === null || value === undefined || value === "") return null;
  const number = Number(value);
  return Number.isFinite(number) && number >= 0 ? number : null;
}

/** Precio por millón de tokens: «0,15 $ / 0,60 $ por millón» o «precio desconocido». */
export function priceText(inputUsdM, outputUsdM) {
  const input = priceValue(inputUsdM);
  const output = priceValue(outputUsdM);
  if (input === null || output === null) return "precio desconocido";
  return `${PRICE_FORMAT.format(input)} $ / ${PRICE_FORMAT.format(output)} $ por millón`;
}

/** Etiqueta de una opción de modelo: «Nombre — 0,15 $ / 0,60 $ por millón». */
export function modelLabel(model) {
  const name = String(model?.name ?? "").trim() || String(model?.id ?? "").trim();
  return `${name} — ${priceText(model?.input_usd_m, model?.output_usd_m)}`;
}

/** Modelos cuyo nombre o identificador contienen el texto, sin distinguir tildes ni mayúsculas. */
export function filterModels(models, query) {
  const list = Array.isArray(models) ? models : [];
  const term = normalizeText(query).trim();
  if (!term) return [...list];
  return list.filter((model) =>
    normalizeText(`${model?.name ?? ""} ${model?.id ?? ""}`).includes(term),
  );
}

/** Id visible: conserva el elegido si sigue en la lista y, si no, usa el primero. */
export function visibleModelId(models, chosen) {
  const list = Array.isArray(models) ? models : [];
  if (list.length === 0) return "";
  return list.some((model) => model.id === chosen) ? chosen : list[0].id;
}

/** Presupuesto mensual escrito por el administrador: {value} (null si vacío) o {error}. */
export function parseBudget(raw) {
  const text = String(raw ?? "").trim();
  if (!text) return { value: null };
  const number = Number(text.replace(",", "."));
  if (!Number.isFinite(number) || number <= 0) {
    return { error: "Escribe un presupuesto mayor que cero o déjalo vacío." };
  }
  return { value: number };
}
