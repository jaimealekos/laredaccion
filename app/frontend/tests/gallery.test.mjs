import test from "node:test";
import assert from "node:assert/strict";

import { galleryHtml, photoCaption, scrolledIndex, storyPhotos, withoutPhoto } from "../js/gallery.js";

test("storyPhotos da cada foto una vez, con el autor y el medio que la publican", () => {
  const story = {
    lead: { image: "https://a.test/1.jpg", image_credit: null, source_name: "ABC" },
    articles: [
      { image: "https://a.test/1.jpg", image_credit: null, source_name: "ABC" },
      { image: "https://b.test/2.jpg", image_credit: "EFE", source_name: "El Mundo" },
      { image: null, source_name: "AS" },
    ],
  };
  assert.deepEqual(storyPhotos(story), [
    { url: "https://a.test/1.jpg", credit: "", source: "ABC" },
    { url: "https://b.test/2.jpg", credit: "EFE", source: "El Mundo" },
  ]);
  assert.deepEqual(storyPhotos(null), []);
});

test("storyPhotos usa story.photos si es una lista y conserva su forma", () => {
  const story = {
    lead: { image: "https://a.test/1.jpg", image_credit: null, source_name: "ABC" },
    articles: [{ image: "https://b.test/2.jpg", image_credit: "EFE", source_name: "El Mundo" }],
    photos: [
      { url: "https://c.test/3.jpg", credit: null, source_id: "c", source_name: "Gamma" },
      { url: "https://b.test/2.jpg", credit: "Reuters", source_id: "b", source_name: "Beta" },
      { url: "https://b.test/2.jpg", credit: "Otra", source_id: "b", source_name: "Beta" },
    ],
  };

  assert.deepEqual(storyPhotos(story), [
    { url: "https://c.test/3.jpg", credit: "", source: "Gamma" },
    { url: "https://b.test/2.jpg", credit: "Reuters", source: "Beta" },
  ]);
  assert.deepEqual(storyPhotos({ ...story, photos: [] }), []);
});

test("storyPhotos sin photos se comporta como hoy", () => {
  const story = {
    lead: { image: "https://a.test/1.jpg", image_credit: null, source_name: "ABC" },
    articles: [{ image: "https://b.test/2.jpg", image_credit: "EFE", source_name: "El Mundo" }],
  };

  assert.deepEqual(storyPhotos(story), [
    { url: "https://a.test/1.jpg", credit: "", source: "ABC" },
    { url: "https://b.test/2.jpg", credit: "EFE", source: "El Mundo" },
  ]);
});

test("photoCaption acaba con el medio entre corchetes", () => {
  assert.equal(photoCaption({ credit: "EFE", source: "ABC" }), "Foto: EFE [ABC]");
  assert.equal(photoCaption({ credit: "Foto cedida", source: "CTXT" }), "Foto cedida [CTXT]");
  assert.equal(photoCaption({ credit: "", source: "ABC" }), "[ABC]");
  assert.equal(photoCaption({ credit: "", source: "" }), "");
});

test("withoutPhoto quita la rota sin mover la que se está viendo", () => {
  const photos = ["a", "b", "c"].map((url) => ({ url }));
  const view = (index, url) => {
    const result = withoutPhoto(photos, index, url);
    return result.photos[result.index]?.url;
  };
  assert.equal(view(1, "a"), "b");
  assert.equal(view(1, "c"), "b");
  assert.equal(view(1, "b"), "c");
  assert.equal(view(2, "c"), "b");
  assert.equal(view(0, "desconocida"), "a");
  assert.deepEqual(withoutPhoto([{ url: "a" }], 0, "a"), { photos: [], index: 0 });
});

test("galleryHtml escapa los datos de los medios y sin fotos no pinta nada", () => {
  assert.equal(galleryHtml([]), "");
  const html = galleryHtml([{ url: 'https://a.test/"x', credit: "<b>", source: "ABC" }]);
  assert.ok(!html.includes("<b>") && !html.includes('/"x'));
  assert.ok(html.includes('referrerpolicy="no-referrer"'));
});

test("galleryHtml pinta todas las fotos y solo pide la primera", () => {
  const photos = ["1", "2", "3"].map((n) => ({ url: `https://a.test/${n}.jpg`, credit: "", source: "ABC" }));
  const html = galleryHtml(photos);
  assert.equal(html.match(/<img /g).length, 3);
  assert.equal(html.match(/ src="/g).length, 1);
  assert.ok(html.includes('src="https://a.test/1.jpg"'));
});

test("scrolledIndex da la foto más visible sin salirse de la tira", () => {
  assert.equal(scrolledIndex(0, 390, 3), 0);
  assert.equal(scrolledIndex(190, 390, 3), 0);
  assert.equal(scrolledIndex(200, 390, 3), 1);
  assert.equal(scrolledIndex(-60, 390, 3), 0);
  assert.equal(scrolledIndex(9999, 390, 3), 2);
  assert.equal(scrolledIndex(100, 0, 3), 0);
});
