/* Funciones puras de las cuentas: estado de la invitación y validación de contraseñas. */

const INVITE_DATE = new Intl.DateTimeFormat("es-ES", {
  day: "numeric",
  month: "short",
  year: "numeric",
  timeZone: "Europe/Madrid",
});

export function inviteDate(iso) {
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? "" : INVITE_DATE.format(date);
}

/** {kind: "active"|"invite"|"none", text} para la columna «Estado». */
export function accountState(account) {
  if (account?.active) return { kind: "active", text: "Activa" };
  if (account?.invite_expires) {
    const until = inviteDate(account.invite_expires);
    return {
      kind: "invite",
      until: account.invite_expires,
      text: until
        ? `Invitación pendiente hasta ${until}`
        : "Invitación pendiente",
    };
  }
  return { kind: "none", text: "Sin invitación vigente" };
}

export function accountRole(account) {
  return account?.is_admin ? "Administrador" : "Usuario";
}

/** Motivo por el que una contraseña nueva no vale, o null si es correcta. */
export function passwordProblem(password, repeat) {
  if (String(password ?? "").length < 10) {
    return "Necesita al menos 10 caracteres.";
  }
  if (password !== repeat) return "No coincide con la contraseña nueva.";
  return null;
}
