"""Crédito (autor o agencia) de la foto principal, leído del pie que le pone el medio.

Solo se devuelve un crédito si el pie pertenece a la misma foto que se muestra:
atribuir una foto a quien no la hizo es peor que dejarla sin firma. No se usa el
`creditText` del JSON-LD, porque hay medios que se firman ahí todas las fotos.
"""

import re
from urllib.parse import unquote, urlsplit

MAX_CREDIT_CHARS = 90
_MAX_CLIMB = 6
_MIN_KEY_CHARS = 5
_MIN_FOLDER_CHARS = 16
# lxml no cierra <source> y anida la foto en ellas: no cuentan como nivel.
_TRANSPARENT = ("source", "picture")

_CAPTION_SELECTOR = (
    "figcaption, [class*=media__caption], [class*=media__footer], td.pie"
)
# Clases con las que los medios marcan al autor dentro del pie. `credit` no está:
# en varios medios es el texto que describe la foto.
_CREDIT_SELECTOR = ", ".join(
    (
        "[class*=signature]",
        "[class*=media-source]",
        "[class*=caption-author]",
        "[class*=caption_author]",
        "[class*=media__author]",
        "[class*=footer-copy]",
        "[class*=firma]",
        "[data-aida-captionauthor]",
        "[itemprop=copyrightHolder]",
        ".author",
        ".autores",
        ".signs",
        ".a_m_m",
        ".v-fc__p",
    )
)
_AGENCIES = (
    r"EFE|EP|Europa Press|EuropaPress|Reuters|AFP|AP|Getty(?: Images)?|iStock|"
    r"Shutterstock|ACN|Pexels|Unsplash|Freepik|Pixabay|Wikimedia Commons|"
    r"Gtres|GTRES|Cordon Press|LaPresse|DPA|RTVE|Atresmedia|Mediaset|Telemadrid|"
    r"Instagram|Archivo|Cedida"
)
_LABELLED = re.compile(
    r"(?:^|[\s(.])(?:Fotos?|Fotografía|Imagen|Imágenes|Fuente|Font|Crédito)\s*:\s*"
    r"(?P<credit>[^:|]+?)\)?\.?$",
    re.IGNORECASE,
)
_UNLABELLED = re.compile(r"\bFotos? (?P<credit>[A-ZÁÉÍÓÚÑ][^.:|]+)\.?$")
_SEPARATED = re.compile(r"\s(?:\||/)\s*(?P<credit>[^|]+)$")
_AGENCY_TAIL = re.compile(
    rf"(?:^|[\s.(])(?P<credit>(?:{_AGENCIES})(?:\s?/\s?[^|()]+)?)\)?\.?$"
)
_SIZE_SUFFIX = re.compile(
    r"(?:(?:-[A-Za-z0-9]{8,}-{1,2}\d+x\d+@|[-_](?:thumb|\d{2,4}x\d{2,4}|\d{3,4}-\d{3,4}|recorte|lee-gratis|galiza|"
    r"pais-valencia|cartel|default|\d{1,2}|source|facebook|16-9)(?=$|[-_@.])).*)$"
)
_LABEL_PREFIX = re.compile(r"^(?:Fotos?|Imagen|Fuente)\s*:\s*", re.IGNORECASE)
_PLACEHOLDERS = {"author", "autor", "credit", "foto", "imagen"}


def extract(soup, image: str | None) -> str | None:
    """Crédito de `image` según el pie de esa foto en la página, o `None`."""
    key = _image_key(image)
    if key is None:
        return None
    for img in soup.find_all("img"):
        if key not in _img_keys(img):
            continue
        caption = _caption_of(img)
        credit = _caption_credit(caption) if caption is not None else None
        if credit is None:
            credit = _match(_AGENCY_TAIL, _clean(img.get("alt")))
        if credit is not None:
            return credit
    return None


def _image_key(url) -> str | None:
    """Nombre del fichero sin tamaño ni extensión: igual en todos los recortes."""
    if not isinstance(url, str) or not url.strip():
        return None
    try:
        path = unquote(unquote(urlsplit(url.strip()).path))
    except ValueError:
        return None
    parts = [part for part in re.split(r"[/|]", path) if part]
    if not parts:
        return None
    stem = _SIZE_SUFFIX.sub("", parts[-1].split(".")[0]).lower()
    if len(stem) >= _MIN_KEY_CHARS:
        return stem
    if len(parts) < 2:
        return None
    folder = parts[-2].lower()
    # Nombres como «97.jpg»: lo que identifica la foto es su carpeta.
    return folder if len(folder) >= _MIN_FOLDER_CHARS else f"{folder}/{stem}"


def _img_keys(img) -> set[str]:
    candidates = [img.get("src"), img.get("data-src")]
    picture = img.find_parent("picture")
    sources = picture.find_all("source") if picture is not None else []
    for tag in (img, *sources):
        for attribute in ("srcset", "data-srcset"):
            value = tag.get(attribute) or ""
            candidates += [
                part.split()[0]
                for part in re.split(r",\s+", value)
                if part.strip()
            ]
    return {key for key in map(_image_key, candidates) if key is not None}


def _caption_of(img):
    """Pie más cercano que comparte bloque con la foto y con ninguna otra."""
    blocks = (node for node in img.parents if node.name not in _TRANSPARENT)
    for level, parent in enumerate(blocks):
        if level >= _MAX_CLIMB or parent.name in ("article", "main", "body"):
            return None
        captions = parent.select(_CAPTION_SELECTOR)
        if captions:
            return captions[0] if len(parent.find_all("img")) == 1 else None
        if parent.name == "figure":
            return None
    return None


def _caption_credit(caption) -> str | None:
    marked = [
        node
        for node in caption.select(_CREDIT_SELECTOR)
        if not node.select(_CREDIT_SELECTOR)
    ]
    credit = _valid(" / ".join(filter(None, (_text(node) for node in marked))))
    if credit is not None:
        return credit
    # La Razón: descripción en <b> y autor en el <span> que la sigue.
    children = caption.find_all(True, recursive=False)
    if [child.name for child in children] == ["b", "span"]:
        return _valid(_text(children[1]))
    text = _text(caption)
    for pattern in (_LABELLED, _UNLABELLED, _SEPARATED, _AGENCY_TAIL):
        credit = _match(pattern, text)
        if credit is not None:
            return credit
    return None


def _match(pattern: re.Pattern, text: str) -> str | None:
    found = pattern.search(text)
    return _valid(found["credit"]) if found else None


def _text(node) -> str:
    return _clean(node.get_text(" ", strip=True))


def _clean(value) -> str:
    text = re.sub(r"\s+", " ", value or "").strip()
    return re.sub(r"\(\s+", "(", re.sub(r"\s+\)", ")", text))


def _valid(value: str) -> str | None:
    """Limpia separadores sobrantes y descarta lo que no puede ser una firma."""
    credit = _LABEL_PREFIX.sub("", value.strip(" /|·-.,"))
    if credit.startswith("(") and credit.endswith(")"):
        credit = credit[1:-1].strip()
    if (
        not 2 <= len(credit) <= MAX_CREDIT_CHARS
        or credit.lower() in _PLACEHOLDERS
        or re.search(r"[¿?¡!]", credit)
        or not re.search(r"[^\W\d_]", credit)
    ):
        return None
    return credit
