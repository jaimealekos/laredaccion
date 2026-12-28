/* Menú privado de la barra: solo existe con sesión y flota sobre la página. */

import { ADMIN_PAGES } from "./admin.js";
import { escapeHtml as esc } from "./format.js";

const ACCOUNT_ITEM = { path: "#/ajustes", label: "Cuenta y sesión" };

/** Enlaces del menú según la cuenta; vacío sin sesión. */
export function adminMenuItems(user) {
  if (!user) return [];
  if (!user.is_admin) return [ACCOUNT_ITEM];
  return [
    { path: "#/estado", label: "Estado" },
    ...ADMIN_PAGES.map(({ path, label }) => ({ path, label })),
    ACCOUNT_ITEM,
  ];
}

function menuHtml(items, hash) {
  const links = items
    .map(
      ({ path, label }) =>
        `<li><a href="${esc(path)}"${path === hash ? ' aria-current="page"' : ""}>${esc(label)}</a></li>`,
    )
    .join("");
  return `<button type="button" class="admin-menu-button" aria-label="Administración" title="Administración" aria-expanded="false" aria-controls="admin-menu-panel">
      <svg aria-hidden="true" viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round">
        <path d="M2 4.5h6M12.5 4.5H14M2 11.5h1.5M8 11.5h6"></path>
        <circle cx="10.2" cy="4.5" r="1.9"></circle><circle cx="5.8" cy="11.5" r="1.9"></circle>
      </svg>
    </button>
    <div class="admin-menu-panel" id="admin-menu-panel" hidden><ul>${links}</ul></div>`;
}

function setOpen(menu, open) {
  menu.querySelector(".admin-menu-panel").hidden = !open;
  menu.querySelector(".admin-menu-button").setAttribute("aria-expanded", String(open));
}

function isOpen(menu) {
  return menu !== null && !menu.querySelector(".admin-menu-panel").hidden;
}

/** Pone, actualiza o quita el menú; abierto, el sondeo de la sesión no lo cierra. */
export function syncAdminMenu(nav, user, hash) {
  const current = nav.querySelector(".admin-menu");
  const items = adminMenuItems(user);
  if (items.length === 0) {
    current?.remove();
    return;
  }
  const key = `${hash}|${items.length}`;
  if (current?.dataset.key === key) return;
  const menu = current ?? document.createElement("div");
  menu.className = "admin-menu";
  menu.dataset.key = key;
  menu.innerHTML = menuHtml(items, hash);
  if (!current) nav.prepend(menu);
}

/** Abrir y cerrar: botón, clic fuera, elegir un enlace y Escape. */
export function setupAdminMenu(nav) {
  const find = () => nav.querySelector(".admin-menu");
  document.addEventListener("click", (event) => {
    const menu = find();
    if (!menu) return;
    const onButton = event.target.closest?.(".admin-menu-button");
    const onLink = event.target.closest?.(".admin-menu-panel a");
    if (onButton) setOpen(menu, !isOpen(menu));
    else if (onLink || !event.target.closest?.(".admin-menu")) setOpen(menu, false);
  });
  document.addEventListener("keydown", (event) => {
    const menu = find();
    if (event.key !== "Escape" || !isOpen(menu)) return;
    setOpen(menu, false);
    menu.querySelector(".admin-menu-button").focus();
  });
}
