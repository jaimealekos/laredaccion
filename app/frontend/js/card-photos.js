/* Fotos de las tarjetas de portada: en pantalla táctil se pasan con el dedo.
   Con ratón se ve solo la primera; las demás quedan de reserva por si falla. */

import { escapeHtml as esc } from "./format.js";
import { scrolledIndex } from "./gallery.js";

const TOUCH_SCREEN = "(hover: none) and (pointer: coarse)";

/** `variant` es la clase del marco; la foto de apertura (`eager`) se pide ya. */
export function cardPhotosHtml(images, href, { variant, eager = false }) {
  if (!images.length) return "";
  const loading = eager ? 'fetchpriority="high"' : 'loading="lazy" decoding="async"';
  // Solo la primera lleva `src`: el resto se pide cuando hace falta.
  const slides = images
    .map(
      (url, index) =>
        `<img ${index === 0 ? "src" : "data-src"}="${esc(url)}" alt="" ${index === 0 ? loading : 'decoding="async"'} referrerpolicy="no-referrer">`,
    )
    .join("");
  return `<div class="${variant}">
    <a class="gallery-track media-track" href="${esc(href)}" tabindex="-1" aria-hidden="true">${slides}</a>
    <span class="gallery-count" aria-hidden="true"${images.length < 2 ? " hidden" : ""}>1/${images.length}</span>
  </div>`;
}

function load(image) {
  if (!image?.dataset.src) return;
  image.src = image.dataset.src;
  delete image.dataset.src;
}

function currentIndex(track) {
  return scrolledIndex(track.scrollLeft, track.clientWidth, track.children.length);
}

function updateCount(track) {
  const count = track.parentElement.querySelector(".gallery-count");
  count.textContent = `${currentIndex(track) + 1}/${track.children.length}`;
  count.hidden = track.children.length < 2;
}

function trackOf(target) {
  return target instanceof HTMLImageElement ? target.closest(".media-track") : null;
}

/**
 * Atiende todas las tarjetas de `root`, también las que se pinten después.
 * `onEmpty(track)` se llama cuando a una tarjeta no le queda ninguna foto.
 */
export function bindCardPhotos(root, onEmpty) {
  const touch = window.matchMedia(TOUCH_SCREEN);

  // Llegada la foto que se ve, se adelanta la siguiente y ninguna más.
  root.addEventListener(
    "load",
    (event) => {
      const track = trackOf(event.target);
      if (!track || !touch.matches) return;
      if (track.children[currentIndex(track)] === event.target) {
        load(event.target.nextElementSibling);
      }
    },
    true,
  );
  root.addEventListener(
    "error",
    (event) => {
      const track = trackOf(event.target);
      if (!track) return;
      event.target.remove();
      if (!track.children.length) {
        onEmpty(track);
        return;
      }
      load(track.children[currentIndex(track)]);
      updateCount(track);
    },
    true,
  );
  root.addEventListener(
    "scroll",
    (event) => {
      const track = event.target;
      if (!(track instanceof Element) || !track.matches(".media-track")) return;
      const index = currentIndex(track);
      load(track.children[index]);
      load(track.children[index + 1]);
      updateCount(track);
    },
    { capture: true, passive: true },
  );
}
