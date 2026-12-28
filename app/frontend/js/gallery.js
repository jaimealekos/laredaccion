/* Galería de la ficha: las fotos de los distintos medios, con su pie. */

import { escapeHtml as esc } from "./format.js";
import { storyImages } from "./layout.js";

/** Cuántas fotos siguientes se descargan por adelantado. */
export const PRELOAD_AHEAD = 3;

/** Fotos de la historia, sin repetir: `{url, credit, source}`. */
export function storyPhotos(story) {
  if (Array.isArray(story?.photos)) {
    const seen = new Set();
    const result = [];
    for (const photo of story.photos) {
      const url = String(photo?.url ?? "").trim();
      if (!/^https?:\/\//i.test(url) || seen.has(url)) continue;
      seen.add(url);
      result.push({
        url,
        credit: String(photo?.credit ?? "").trim(),
        source: String(photo?.source_name ?? "").trim(),
      });
    }
    return result;
  }
  const articles = [story?.lead, ...(Array.isArray(story?.articles) ? story.articles : [])];
  return storyImages(story).map((url) => {
    const owners = articles.filter((article) => article?.image === url);
    const owner = owners.find((article) => article.image_credit) ?? owners[0];
    return {
      url,
      credit: String(owner.image_credit ?? "").trim(),
      source: String(owner.source_name ?? "").trim(),
    };
  });
}

/** «Foto: Autor [Medio]»; sin autor conocido, solo «[Medio]». */
export function photoCaption({ credit, source }) {
  const author = !credit || /^foto/i.test(credit) ? credit : `Foto: ${credit}`;
  return [author, source && `[${source}]`].filter(Boolean).join(" ");
}

/** Quita una foto que no carga y deja el índice en la que se estaba viendo o la siguiente. */
export function withoutPhoto(photos, index, url) {
  const position = photos.findIndex((photo) => photo.url === url);
  if (position < 0) return { photos, index };
  const rest = photos.filter((photo) => photo.url !== url);
  const shifted = position < index ? index - 1 : index;
  return { photos: rest, index: Math.max(0, Math.min(shifted, rest.length - 1)) };
}

/** Foto que se está viendo según lo deslizada que esté la tira. */
export function scrolledIndex(scrollLeft, width, count) {
  if (!(width > 0) || count < 1) return 0;
  return Math.max(0, Math.min(Math.round(scrollLeft / width), count - 1));
}

function arrowButton(step, path) {
  return `<button type="button" class="gallery-arrow" data-step="${step}" hidden><svg aria-hidden="true" viewBox="0 0 16 16" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="${path}"/></svg></button>`;
}

/** Solo la primera foto lleva `src`; las demás lo reciben al acercarse a ellas. */
export function galleryHtml(photos) {
  if (!photos.length) return "";
  const slides = photos
    .map(({ url }, index) => {
      const source = index === 0 ? `src="${esc(url)}" fetchpriority="high"` : "";
      return `<img class="detail-image" ${source} alt="" decoding="sync" referrerpolicy="no-referrer">`;
    })
    .join("");
  return `<figure class="detail-figure">
      <div class="gallery-frame">
        <div class="gallery-track" tabindex="-1">${slides}</div>
        <span class="gallery-count" aria-hidden="true" hidden></span>
        ${arrowButton(-1, "M10 3L5 8l5 5")}
        ${arrowButton(1, "M6 3l5 5-5 5")}
      </div>
      <figcaption class="detail-credit" aria-live="polite">${esc(photoCaption(photos[0]))}</figcaption>
    </figure>`;
}

/** En el móvil se desliza la tira con el dedo; con ratón o teclado, flechas. */
export function bindGallery(figure, initialPhotos) {
  const track = figure.querySelector(".gallery-track");
  const caption = figure.querySelector(".detail-credit");
  const count = figure.querySelector(".gallery-count");
  const buttons = [...figure.querySelectorAll(".gallery-arrow")];
  const images = new Map(
    [...track.children].map((image, index) => [initialPhotos[index].url, image]),
  );
  let current = { photos: initialPhotos, index: 0 };

  const load = ({ url }) => {
    const image = images.get(url);
    if (!image.hasAttribute("src")) image.src = url;
  };

  const showCurrent = () => {
    track.scrollLeft = current.index * track.clientWidth;
  };

  const discard = (url) => {
    images.get(url).remove();
    current = withoutPhoto(current.photos, current.index, url);
    if (!current.photos.length) {
      figure.remove();
      return;
    }
    showCurrent();
    render();
  };

  /** Primero la foto que se ve; las siguientes, cuando ya ha llegado. */
  const preload = () => {
    const { photos, index } = current;
    load(photos[index]);
    const shown = images.get(photos[index].url);
    if (!shown.complete || shown.naturalWidth === 0) return;
    photos.slice(index + 1, index + 1 + PRELOAD_AHEAD).forEach(load);
  };

  const render = () => {
    const { photos, index } = current;
    const text = photoCaption(photos[index]);
    if (caption.textContent !== text) caption.textContent = text;
    count.textContent = `${index + 1}/${photos.length}`;
    count.hidden = photos.length < 2;
    for (const button of buttons) {
      const target = index + Number(button.dataset.step);
      const exists = target >= 0 && target < photos.length;
      const hadFocus = button === document.activeElement;
      button.hidden = !exists;
      if (exists) {
        const label = Number(button.dataset.step) < 0 ? "Foto anterior" : "Foto siguiente";
        button.setAttribute("aria-label", `${label} (${target + 1} de ${photos.length})`);
      } else if (hadFocus) {
        // En el extremo, el foco del teclado pasa a la otra flecha.
        const other = buttons.find((candidate) => candidate !== button);
        other.hidden = photos.length < 2;
        other.focus();
      }
    }
    preload();
  };

  for (const [url, image] of images) {
    image.addEventListener("load", preload);
    image.addEventListener("error", () => discard(url));
  }
  track.addEventListener(
    "scroll",
    () => {
      const index = scrolledIndex(track.scrollLeft, track.clientWidth, current.photos.length);
      if (index === current.index) return;
      current = { ...current, index };
      render();
    },
    { passive: true },
  );
  for (const button of buttons) {
    button.addEventListener("click", () => {
      current = { ...current, index: current.index + Number(button.dataset.step) };
      showCurrent();
      render();
    });
  }
  render();
}
