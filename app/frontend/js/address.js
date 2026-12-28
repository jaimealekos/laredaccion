/* Dirección visible de la web: la noticia tiene ruta propia y el resto sigue por #/. */

const STORY_PATH = /^\/historia\/(\d+)\/?$/;
const STORY_HASH = /^#\/historia\/(\d+)$/;

/** Hash interno equivalente a la dirección actual; "" si no es ninguna. */
export function currentHash(location) {
  const hash = String(location?.hash ?? "");
  if (hash) return hash;
  const pathname = String(location?.pathname ?? "");
  const match = STORY_PATH.exec(pathname);
  return match ? `#/historia/${match[1]}` : "";
}

/** Dirección canónica que el navegador debe mostrar para un hash interno. */
export function canonicalAddress(hash) {
  const value = String(hash ?? "");
  const match = STORY_HASH.exec(value);
  if (match) return `/historia/${match[1]}`;
  return `/${value}`;
}
