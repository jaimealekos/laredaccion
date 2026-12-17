"""Pruebas de los iconos web, el manifest y las etiquetas para iOS."""

import json
import struct
from pathlib import Path

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _png_info(path: Path) -> tuple[int, int, int]:
    data = path.read_bytes()
    assert data[:8] == PNG_SIGNATURE
    width, height = struct.unpack(">II", data[16:24])
    color_type = data[25]
    return width, height, color_type


def test_index_declara_iconos_ios_manifest_y_aplicacion_web():
    index = (FRONTEND / "index.html").read_text(encoding="utf-8")

    for expected in (
        '<meta name="theme-color" content="#9E1B1F">',
        '<meta name="application-name" content="La Redacción">',
        '<meta name="apple-mobile-web-app-capable" content="yes">',
        '<meta name="mobile-web-app-capable" content="yes">',
        '<meta name="apple-mobile-web-app-status-bar-style" content="default">',
        '<meta name="apple-mobile-web-app-title" content="La Redacción">',
        '<link rel="manifest" href="manifest.webmanifest">',
        '<link rel="icon" href="favicon.ico" sizes="any">',
        '<link rel="icon" type="image/png" sizes="32x32" '
        'href="icons/favicon-32x32.png">',
        '<link rel="icon" type="image/png" sizes="16x16" '
        'href="icons/favicon-16x16.png">',
        '<link rel="apple-touch-icon" sizes="180x180" '
        'href="icons/apple-touch-icon.png">',
        '<link rel="apple-touch-icon" sizes="167x167" '
        'href="icons/apple-touch-icon-167x167.png">',
        '<link rel="apple-touch-icon" sizes="152x152" '
        'href="icons/apple-touch-icon-152x152.png">',
        '<link rel="apple-touch-icon" sizes="120x120" '
        'href="icons/apple-touch-icon-120x120.png">',
    ):
        assert expected in index


def test_iconos_ios_son_png_opacos_del_tamano_declarado():
    expected = {
        "apple-touch-icon.png": 180,
        "apple-touch-icon-167x167.png": 167,
        "apple-touch-icon-152x152.png": 152,
        "apple-touch-icon-120x120.png": 120,
    }
    for name, size in expected.items():
        width, height, color_type = _png_info(FRONTEND / "icons" / name)
        assert (width, height) == (size, size)
        # Color RGB sin canal alfa: iOS pinta el fondo y no deja transparencias.
        assert color_type == 2


def test_manifest_e_iconos_pwa_son_coherentes():
    manifest = json.loads(
        (FRONTEND / "manifest.webmanifest").read_text(encoding="utf-8")
    )
    assert manifest["name"] == "La Redacción"
    assert manifest["short_name"] == "La Redacción"
    assert manifest["start_url"] == "/"
    assert manifest["display"] == "standalone"
    assert manifest["theme_color"] == "#9E1B1F"
    assert manifest["background_color"] == "#F7F4EE"

    purposes = set()
    for icon in manifest["icons"]:
        path = FRONTEND / icon["src"]
        width, height, _color_type = _png_info(path)
        assert f"{width}x{height}" == icon["sizes"]
        assert icon["type"] == "image/png"
        purposes.add(icon["purpose"])
    assert purposes == {"any", "maskable"}

    for name in ("favicon-16x16.png", "favicon-32x32.png"):
        width, height, _ = _png_info(FRONTEND / "icons" / name)
        assert f"{width}x{height}" == name.removeprefix("favicon-").removesuffix(
            ".png"
        ).replace("x", "x")

    ico = (FRONTEND / "favicon.ico").read_bytes()
    assert ico[:4] == b"\x00\x00\x01\x00"
    assert len(ico) > 1000
