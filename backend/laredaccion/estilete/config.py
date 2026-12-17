"""Configuración mínima de extracción adaptada de Auténtico Estilete (MIT)."""

from __future__ import annotations

from dataclasses import dataclass

_DEFAULT_JUNK_PATTERNS: tuple[str, ...] = (
    r"^(lee|leer|ver) (también|además|más)\b",
    r"^te puede interesar",
    r"^(más|mas) información\b",
    r"^noticias relacionadas",
    r"^contenido relacionado",
    r"^suscr[íi]bete",
    r"^hazte socio",
    r"^únete\b",
    r"^(sigue|síguenos)\b.*\b"
    r"(whatsapp|telegram|twitter|x|google|instagram|facebook|tiktok|youtube)\b",
    r"^puedes seguir\b",
    r"^recibe (las|nuestras|el)\b",
    r"^archivado en\b",
    r"^(comentarios|comentar)\b",
    r"^compartir\b",
    r"^(publicidad|anuncio)$",
    r"^\(?(foto|imagen|vídeo|video)s?\s*:",
)


@dataclass(frozen=True)
class ExtractConfig:
    """Umbrales de extracción copiados de Auténtico Estilete."""

    min_coverage: float = 0.7
    min_paragraph_chars: int = 30
    min_heading_words: int = 2
    max_heading_words: int = 20
    min_article_chars: int = 400
    sentences_per_paragraph: int = 3
    min_live_updates: int = 5
    junk_patterns: tuple[str, ...] = _DEFAULT_JUNK_PATTERNS
