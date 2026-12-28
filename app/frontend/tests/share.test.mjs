import test from "node:test";
import assert from "node:assert/strict";

import { shareLinks, shareStory, shareText, storyShareUrl } from "../js/share.js";

test("shareText compone titular con marca y enlace", () => {
  assert.equal(
    shareText("El temporal deja 300 incidencias", "https://www.laredaccion.org.es/#/historia/7"),
    "El temporal deja 300 incidencias [La Redacción]\nhttps://www.laredaccion.org.es/#/historia/7",
  );
});

test("shareText normaliza espacios y tolera titulares o enlaces vacíos", () => {
  assert.equal(
    shareText("  El   temporal  ", " https://x.example/h "),
    "El temporal [La Redacción]\nhttps://x.example/h",
  );
  assert.equal(shareText("", "https://x.example/h"), "[La Redacción]\nhttps://x.example/h");
  assert.equal(shareText("Titular", ""), "Titular [La Redacción]");
});

test("storyShareUrl apunta a la dirección propia de la historia en el origen", () => {
  assert.equal(
    storyShareUrl(49608, { origin: "https://www.laredaccion.org.es", pathname: "/" }),
    "https://www.laredaccion.org.es/historia/49608",
  );
  assert.equal(
    storyShareUrl("a/b", { origin: "https://ejemplo.es", pathname: "/diario/index.html#/v/general" }),
    "https://ejemplo.es/historia/a%2Fb",
  );
  assert.equal(storyShareUrl("", { origin: "https://x.es", pathname: "/" }), "");
});

test("shareLinks devuelve los destinos en orden y codifica titular y URL", () => {
  const title = "Huelga & #1 100% en España";
  const url = "https://www.laredaccion.org.es/historia/7?a=1&b=2#arriba";
  const links = shareLinks({ title, url });

  assert.deepEqual(
    links.map((link) => link.key),
    ["whatsapp", "telegram", "x", "facebook", "linkedin", "email"],
  );
  assert.equal(links.find((link) => link.key === "email").label, "Correo electrónico");

  const encTitle = encodeURIComponent(title);
  const encUrl = encodeURIComponent(url);
  const encText = encodeURIComponent(`${title} [La Redacción]\n${url}`);
  const hrefs = Object.fromEntries(links.map((link) => [link.key, link.href]));

  assert.equal(hrefs.whatsapp, `https://wa.me/?text=${encText}`);
  assert.equal(hrefs.telegram, `https://t.me/share/url?url=${encUrl}&text=${encTitle}`);
  assert.equal(hrefs.x, `https://x.com/intent/post?text=${encTitle}&url=${encUrl}`);
  assert.equal(hrefs.facebook, `https://www.facebook.com/sharer/sharer.php?u=${encUrl}`);
  assert.equal(hrefs.linkedin, `https://www.linkedin.com/sharing/share-offsite/?url=${encUrl}`);
  assert.equal(hrefs.email, `mailto:?subject=${encTitle}&body=${encText}`);
  assert.ok(!links.some((link) => link.href.includes("#1")));
  assert.ok(!links.some((link) => link.href.includes("% en")));
});

test("shareStory usa la hoja nativa en móvil", async () => {
  const calls = [];
  const nav = {
    share: async (payload) => {
      calls.push(payload);
      return undefined;
    },
  };

  const result = await shareStory({
    title: "Titular de prueba",
    url: "https://www.laredaccion.org.es/#/historia/5",
    navigator: nav,
  });

  assert.equal(result, "shared");
  assert.deepEqual(calls, [
    {
      title: "La Redacción",
      text: "Titular de prueba [La Redacción]\nhttps://www.laredaccion.org.es/#/historia/5",
    },
  ]);
});

test("shareStory no copia si el usuario cancela la hoja nativa", async () => {
  let copied = false;
  const nav = {
    share: async () => {
      const error = new Error("cancelado");
      error.name = "AbortError";
      throw error;
    },
    clipboard: { writeText: async () => { copied = true; } },
  };

  assert.equal(
    await shareStory({ title: "Titular", url: "https://x.es", navigator: nav }),
    "cancelled",
  );
  assert.equal(copied, false);
});

test("shareStory copia al portapapeles sin hoja nativa o si falla", async () => {
  for (const share of [
    undefined,
    async () => { throw new Error("no disponible"); },
  ]) {
    const copied = [];
    const nav = {
      ...(share ? { share } : {}),
      clipboard: { writeText: async (text) => { copied.push(text); } },
    };

    assert.equal(
      await shareStory({ title: "Titular", url: "https://x.es/h", navigator: nav }),
      "copied",
    );
    assert.deepEqual(copied, ["Titular [La Redacción]\nhttps://x.es/h"]);
  }
});

test("shareStory devuelve error si no puede compartir ni copiar", async () => {
  assert.equal(
    await shareStory({ title: "Titular", url: "https://x.es", navigator: {} }),
    "error",
  );
  assert.equal(
    await shareStory({
      title: "Titular",
      url: "https://x.es",
      navigator: {
        share: async () => { throw new Error("fallo"); },
        clipboard: { writeText: async () => { throw new Error("sin permiso"); } },
      },
    }),
    "error",
  );
});
