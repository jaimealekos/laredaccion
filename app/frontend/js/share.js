/**
 * Compartir una historia de La Redacción.
 *
 * En móvil usa la hoja nativa (Web Share API: WhatsApp, Gmail, etc.); si no
 * está disponible, copia el texto al portapapeles. Funciones puras/injectables
 * para probar sin navegador.
 */

export const SHARE_BRAND = "[La Redacción]";

/** Texto que se comparte: «<titular> [La Redacción]\n<url>». */
export function shareText(title, url) {
  const cleanTitle = String(title ?? "").replace(/\s+/g, " ").trim();
  const cleanUrl = String(url ?? "").trim();
  const line = cleanTitle ? `${cleanTitle} ${SHARE_BRAND}` : SHARE_BRAND;
  return cleanUrl ? `${line}\n${cleanUrl}` : line;
}

/** URL absoluta y compartible de la ficha de una historia. */
export function storyShareUrl(storyId, location = globalThis.location) {
  if (storyId === null || storyId === undefined || storyId === "") return "";
  const origin = String(location?.origin ?? "");
  return `${origin}/historia/${encodeURIComponent(String(storyId))}`;
}

/** Enlaces de compartir de una noticia, en el orden en que se pintan. */
export function shareLinks({ title = "", url = "" } = {}) {
  const cleanTitle = String(title ?? "").replace(/\s+/g, " ").trim();
  const cleanUrl = String(url ?? "").trim();
  const text = shareText(cleanTitle, cleanUrl);
  const encTitle = encodeURIComponent(cleanTitle);
  const encUrl = encodeURIComponent(cleanUrl);
  const encText = encodeURIComponent(text);
  return [
    { key: "whatsapp", label: "WhatsApp", href: `https://wa.me/?text=${encText}` },
    { key: "telegram", label: "Telegram", href: `https://t.me/share/url?url=${encUrl}&text=${encTitle}` },
    { key: "x", label: "X", href: `https://x.com/intent/post?text=${encTitle}&url=${encUrl}` },
    { key: "facebook", label: "Facebook", href: `https://www.facebook.com/sharer/sharer.php?u=${encUrl}` },
    { key: "linkedin", label: "LinkedIn", href: `https://www.linkedin.com/sharing/share-offsite/?url=${encUrl}` },
    { key: "email", label: "Correo electrónico", href: `mailto:?subject=${encTitle}&body=${encText}` },
  ];
}

/**
 * Comparte el texto con la hoja nativa o lo copia al portapapeles.
 * Devuelve "shared", "copied", "cancelled" o "error".
 */
export async function shareStory({ title, url, navigator: nav = globalThis.navigator } = {}) {
  const text = shareText(title, url);
  if (typeof nav?.share === "function") {
    try {
      await nav.share({ title: "La Redacción", text });
      return "shared";
    } catch (error) {
      if (error?.name === "AbortError") return "cancelled";
    }
  }
  if (typeof nav?.clipboard?.writeText === "function") {
    try {
      await nav.clipboard.writeText(text);
      return "copied";
    } catch {
      /* se intenta y, si falla, se avisa como error */
    }
  }
  return "error";
}
