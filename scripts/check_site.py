#!/usr/bin/env python3
"""Validación sin dependencias para la web estática de GitHub Pages."""

from __future__ import annotations

import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlparse
from xml.etree import ElementTree


ROOT = Path(__file__).resolve().parents[1]
SITE_ORIGIN = "https://cuentosjmvv.es"
SITEMAP_NS = {
    "s": "http://www.sitemaps.org/schemas/sitemap/0.9",
    "image": "http://www.google.com/schemas/sitemap-image/1.1",
}
URL_ATTRS = {"a": ("href",), "img": ("src", "srcset"), "link": ("href",), "script": ("src",)}
SAN_NICOLAS_ISBN = "9788409924981"
SAN_NICOLAS_LEGAL_DEPOSIT = "CA 656-2026"
SAN_NICOLAS_SCHEMA_COPIES = 6
PEREZ_HARDBACK_ISBN = "9788409927814"
PEREZ_HARDBACK_SCHEMA_COPIES = 3
PEREZ_PREVIOUS_HARDBACK_ISBN = "9798195889562"
PEREZ_PREVIOUS_HARDBACK_SCHEMA_COPIES = 3
GOODREADS_AUTHOR_URL = "https://www.goodreads.com/author/show/70320935.Don_Juan_Manuel_Vela_Vacas"
VISIBLE_ISBNS_BY_PAGE = {
    "prensa.html": {PEREZ_HARDBACK_ISBN, SAN_NICOLAS_ISBN},
    "en/press.html": {PEREZ_HARDBACK_ISBN, SAN_NICOLAS_ISBN},
    "fr/presse.html": {PEREZ_HARDBACK_ISBN, SAN_NICOLAS_ISBN},
}
VISIBLE_ISBN_BY_PAGE = {
    "el-origen-del-ratoncito-perez.html": PEREZ_HARDBACK_ISBN,
    "en/el-origen-del-ratoncito-perez.html": PEREZ_HARDBACK_ISBN,
    "fr/el-origen-del-ratoncito-perez.html": PEREZ_HARDBACK_ISBN,
    "san-nicolas.html": SAN_NICOLAS_ISBN,
    "en/san-nicolas.html": SAN_NICOLAS_ISBN,
    "fr/san-nicolas.html": SAN_NICOLAS_ISBN,
}
OBSOLETE_PUBLIC_FILES = {
    "ARREGLAR_GITHUB.bat",
    "ARREGLAR_GITHUB_ROBUSTO.bat",
    "AUDITORIA_FINAL.txt",
    "LEEME.txt",
    "LEEME_GITHUB.txt",
    "LEEME_SEO.txt",
    "_arreglo_github.ps1",
    "_arreglo_github_robusto.ps1",
    "aplicar-correccion-validador.py",
    "sitemap-prueba.txt",
    "style.css",
}


class PageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.description = ""
        self.robots = ""
        self.canonical = ""
        self.language = ""
        self.h1_count = 0
        self.urls: list[tuple[str, str, str]] = []
        self.images: list[dict[str, str]] = []
        self.ids: list[str] = []
        self.alternates: dict[str, str] = {}
        self.stylesheets: list[str] = []
        self.json_ld: list[str] = []
        self.blank_links: list[dict[str, str]] = []
        self.generic_aria_labels: list[str] = []
        self.structure: list[str] = []
        self._inside_topbar = False
        self.navigation_outside_header = False
        self._in_title = False
        self._in_json_ld = False
        self._json_buffer: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        data = {key.lower(): (value or "") for key, value in attrs}
        tag = tag.lower()
        if tag == "header" and "topbar" in data.get("class", "").split():
            self._inside_topbar = True
        if tag == "nav" and "desktop-book-nav" in data.get("class", "").split() and not self._inside_topbar:
            self.navigation_outside_header = True
        if tag == "html":
            self.language = data.get("lang", "")
        if tag == "div" and data.get("aria-label") and not data.get("role"):
            self.generic_aria_labels.append(data["aria-label"])
        if tag in {"header", "main", "section", "article", "details", "footer"}:
            self.structure.append(f"{tag}:{data.get('class', '')}")
        if tag == "title":
            self._in_title = True
        if tag == "h1":
            self.h1_count += 1
        if data.get("id"):
            self.ids.append(data["id"])
        if tag == "meta":
            name = data.get("name", "").lower()
            if name == "description":
                self.description = data.get("content", "").strip()
            elif name == "robots":
                self.robots = data.get("content", "").lower()
        if tag == "link":
            rel = set(data.get("rel", "").lower().split())
            if "stylesheet" in rel and data.get("href"):
                self.stylesheets.append(data["href"])
            if "canonical" in rel:
                self.canonical = data.get("href", "")
            if "alternate" in rel and data.get("hreflang"):
                self.alternates[data["hreflang"].lower()] = data.get("href", "")
        if tag == "script" and data.get("type", "").lower() == "application/ld+json":
            self._in_json_ld = True
            self._json_buffer = []
        if tag == "img":
            self.images.append(data)
        if tag == "a" and data.get("target", "").lower() == "_blank":
            self.blank_links.append(data)
        for attr in URL_ATTRS.get(tag, ()):
            if value := data.get(attr):
                if attr == "srcset":
                    for item in value.split(","):
                        self.urls.append((tag, attr, item.strip().split()[0]))
                else:
                    self.urls.append((tag, attr, value))

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag == "header":
            self._inside_topbar = False
        if tag == "title":
            self._in_title = False
        if tag == "script" and self._in_json_ld:
            self._in_json_ld = False
            self.json_ld.append("".join(self._json_buffer).strip())
            self._json_buffer = []

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data
        if self._in_json_ld:
            self._json_buffer.append(data)


def parse_page(path: Path) -> PageParser:
    parser = PageParser()
    parser.feed(path.read_text(encoding="utf-8"))
    parser.title = re.sub(r"\s+", " ", parser.title).strip()
    return parser


def url_to_path(source: Path, raw_url: str) -> tuple[Path | None, str]:
    raw_url = raw_url.strip()
    if not raw_url or raw_url.startswith(("#", "data:", "mailto:", "tel:", "javascript:")):
        return None, ""
    parsed = urlparse(raw_url)
    if parsed.scheme in {"http", "https"}:
        if f"{parsed.scheme}://{parsed.netloc}" != SITE_ORIGIN:
            return None, ""
        route = unquote(parsed.path)
        candidate = ROOT / route.lstrip("/")
    elif parsed.scheme or parsed.netloc:
        return None, ""
    else:
        route = unquote(parsed.path)
        candidate = ROOT / route.lstrip("/") if route.startswith("/") else source.parent / route
    if not route:
        candidate = ROOT / "index.html"
    elif route.endswith("/"):
        candidate = candidate / "index.html"
    return candidate.resolve(), unquote(parsed.fragment)


def iter_json_urls(value: object):
    if isinstance(value, dict):
        for child in value.values():
            yield from iter_json_urls(child)
    elif isinstance(value, list):
        for child in value:
            yield from iter_json_urls(child)
    elif isinstance(value, str) and value.startswith(SITE_ORIGIN):
        yield value


def iter_json_property(value: object, property_name: str):
    if isinstance(value, dict):
        if property_name in value:
            yield value[property_name]
        for child in value.values():
            yield from iter_json_property(child, property_name)
    elif isinstance(value, list):
        for child in value:
            yield from iter_json_property(child, property_name)


def json_ld_nodes(value: object) -> list[dict[str, object]]:
    """Devuelve solo entidades declaradas, no referencias @id anidadas."""
    if not isinstance(value, dict):
        return []
    graph = value.get("@graph")
    if isinstance(graph, list):
        return [node for node in graph if isinstance(node, dict)]
    return [value]


def schema_types(node: dict[str, object]) -> set[str]:
    value = node.get("@type")
    if isinstance(value, str):
        return {value}
    if isinstance(value, list):
        return {item for item in value if isinstance(item, str)}
    return set()


def valid_isbn13(value: str) -> bool:
    if not re.fullmatch(r"\d{13}", value):
        return False
    total = sum(int(digit) * (1 if index % 2 == 0 else 3) for index, digit in enumerate(value[:12]))
    return (10 - total % 10) % 10 == int(value[-1])


def fail(errors: list[str], path: Path, message: str) -> None:
    errors.append(f"{path.relative_to(ROOT)}: {message}")


def main() -> int:
    errors: list[str] = []
    html_files = sorted(ROOT.rglob("*.html"))
    pages = {path.resolve(): parse_page(path) for path in html_files}
    json_ld_by_page: dict[Path, list[object]] = {}
    isbn_records: list[tuple[Path, str, str]] = []
    legal_deposit_records: list[tuple[Path, str, str]] = []

    for path, page in pages.items():
        if page.navigation_outside_header:
            fail(errors, path, "navegación de escritorio fuera de la cabecera")
        duplicates = sorted({item for item in page.ids if page.ids.count(item) > 1})
        if duplicates:
            fail(errors, path, f"identificadores duplicados: {', '.join(duplicates)}")
        for label in page.generic_aria_labels:
            fail(errors, path, f"div con aria-label pero sin role: {label!r}")
        for image in page.images:
            if not image.get("alt", "").strip():
                fail(errors, path, f"imagen sin texto alternativo: {image.get('src', '(sin src)')}")
            if not image.get("width") or not image.get("height"):
                fail(errors, path, f"imagen sin dimensiones: {image.get('src', '(sin src)')}")
            if image.get("sizes") and not image.get("srcset"):
                fail(errors, path, f"imagen con sizes pero sin srcset: {image.get('src', '(sin src)')}")
        for link in page.blank_links:
            rel = set(link.get("rel", "").lower().split())
            if "noopener" not in rel:
                fail(errors, path, f"enlace target=_blank sin rel=noopener: {link.get('href', '')}")

        for tag, attr, raw_url in page.urls:
            target, fragment = url_to_path(path, raw_url)
            if target is None:
                continue
            if target == ROOT or target.is_dir():
                target = target / "index.html"
            if not target.exists():
                fail(errors, path, f"recurso local inexistente en {tag}[{attr}]: {raw_url}")
                continue
            if fragment and target.suffix.lower() in {".html", ".htm"}:
                target_page = pages.get(target.resolve())
                if target_page and fragment not in target_page.ids:
                    fail(errors, path, f"fragmento inexistente: {raw_url}")

        parsed_json_ld: list[object] = []
        for index, block in enumerate(page.json_ld, start=1):
            try:
                data = json.loads(block)
            except json.JSONDecodeError as exc:
                fail(errors, path, f"JSON-LD {index} inválido: {exc.msg} (línea {exc.lineno})")
                continue
            parsed_json_ld.append(data)
            for isbn_value in iter_json_property(data, "isbn"):
                isbn = str(isbn_value)
                if not valid_isbn13(isbn):
                    fail(errors, path, f"ISBN en JSON-LD no es un ISBN-13 válido: {isbn}")
            for raw_url in iter_json_urls(data):
                target, _ = url_to_path(path, raw_url)
                if target is not None and target.suffix and not target.exists():
                    fail(errors, path, f"URL local inexistente en JSON-LD: {raw_url}")
        json_ld_by_page[path] = parsed_json_ld

        declared_nodes = [node for data in parsed_json_ld for node in json_ld_nodes(data)]
        declared_ids = [node.get("@id") for node in declared_nodes if isinstance(node.get("@id"), str)]
        duplicate_schema_ids = sorted({item for item in declared_ids if declared_ids.count(item) > 1})
        if duplicate_schema_ids:
            fail(errors, path, f"entidades JSON-LD duplicadas: {', '.join(duplicate_schema_ids)}")

        for node in declared_nodes:
            node_id = node.get("@id", "")
            if "isbn" in node:
                isbn_records.append((path, str(node_id), str(node["isbn"])))
            identifiers = node.get("identifier", [])
            if isinstance(identifiers, dict):
                identifiers = [identifiers]
            if isinstance(identifiers, list):
                for identifier in identifiers:
                    if isinstance(identifier, dict) and identifier.get("propertyID") == "Depósito Legal":
                        legal_deposit_records.append((path, str(node_id), str(identifier.get("value", ""))))

        html = path.read_text(encoding="utf-8")
        for candidate in re.findall(r"(?<!\d)97[89](?:[\s-]?\d){10}(?!\d)", html):
            normalized = re.sub(r"\D", "", candidate)
            if normalized not in {SAN_NICOLAS_ISBN, PEREZ_HARDBACK_ISBN, PEREZ_PREVIOUS_HARDBACK_ISBN}:
                fail(errors, path, f"ISBN no registrado o antiguo: {candidate}")

        html_without_json_ld = re.sub(
            r'<script\b[^>]*type=["\']application/ld\+json["\'][^>]*>[\s\S]*?</script>',
            "",
            html,
            flags=re.I,
        )
        visible_isbns = {
            re.sub(r"\D", "", candidate)
            for candidate in re.findall(r"(?<!\d)97[89](?:[\s-]?\d){10}(?!\d)", html_without_json_ld)
        }
        relative_path = path.relative_to(ROOT).as_posix()
        expected_visible_isbn = VISIBLE_ISBN_BY_PAGE.get(relative_path)
        expected_visible_isbns = VISIBLE_ISBNS_BY_PAGE.get(
            relative_path, {expected_visible_isbn} if expected_visible_isbn else set()
        )
        if visible_isbns and visible_isbns != expected_visible_isbns:
            fail(errors, path, f"ISBN visible incorrecto: {sorted(visible_isbns)}")
        if expected_visible_isbns and not expected_visible_isbns.issubset(visible_isbns):
            fail(errors, path, f"faltan ISBN visibles de las ediciones disponibles: {sorted(expected_visible_isbns - visible_isbns)}")
        if SAN_NICOLAS_LEGAL_DEPOSIT in html_without_json_ld:
            fail(errors, path, "el depósito legal no debe mostrarse fuera de los datos estructurados")

    san_nicolas_isbn_count = 0
    perez_hardback_isbn_count = 0
    perez_previous_hardback_isbn_count = 0
    for path, node_id, isbn in isbn_records:
        if not valid_isbn13(isbn):
            fail(errors, path, f"ISBN-13 con dígito de control inválido: {isbn}")
        if isbn == SAN_NICOLAS_ISBN and "#san-nicolas-work/lang-es" in node_id:
            san_nicolas_isbn_count += 1
        elif isbn == PEREZ_HARDBACK_ISBN and "#perez-work/lang-es/hardcover" in node_id:
            perez_hardback_isbn_count += 1
        elif isbn == PEREZ_PREVIOUS_HARDBACK_ISBN and "#perez-work/lang-es/hardcover-previous" in node_id:
            perez_previous_hardback_isbn_count += 1
        else:
            fail(errors, path, f"ISBN asignado a una edición incorrecta: {node_id} = {isbn}")
    for path, node_id, legal_deposit in legal_deposit_records:
        if legal_deposit != SAN_NICOLAS_LEGAL_DEPOSIT or "#san-nicolas-work/lang-es" not in node_id:
            fail(errors, path, f"depósito legal asignado a una edición incorrecta: {node_id} = {legal_deposit}")
    if san_nicolas_isbn_count != SAN_NICOLAS_SCHEMA_COPIES:
        errors.append(
            "ISBN San Nicolás: debe declararse "
            f"{SAN_NICOLAS_SCHEMA_COPIES} veces y se declara {san_nicolas_isbn_count}"
        )
    if perez_hardback_isbn_count != PEREZ_HARDBACK_SCHEMA_COPIES:
        errors.append(
            "ISBN tapa dura Pérez: debe declararse "
            f"{PEREZ_HARDBACK_SCHEMA_COPIES} veces y se declara {perez_hardback_isbn_count}"
        )
    if perez_previous_hardback_isbn_count != PEREZ_PREVIOUS_HARDBACK_SCHEMA_COPIES:
        errors.append(
            "ISBN tapa dura anterior de Pérez: debe declararse "
            f"{PEREZ_PREVIOUS_HARDBACK_SCHEMA_COPIES} veces y se declara {perez_previous_hardback_isbn_count}"
        )
    if len(legal_deposit_records) != SAN_NICOLAS_SCHEMA_COPIES:
        errors.append(
            "Depósito Legal: debe acompañar a las seis declaraciones de la edición española "
            f"y se declara {len(legal_deposit_records)} veces"
        )

    language_clusters = [
        ["index.html", "en/index.html", "fr/index.html"],
        ["el-origen-del-ratoncito-perez.html", "en/el-origen-del-ratoncito-perez.html", "fr/el-origen-del-ratoncito-perez.html"],
        ["jara-la-noble-ppp.html", "en/jara-la-noble-ppp.html", "fr/jara-la-noble-ppp.html"],
        ["origen-ratoncito-perez.html", "en/origen-ratoncito-perez.html", "fr/origen-ratoncito-perez.html"],
        ["san-nicolas.html", "en/san-nicolas.html", "fr/san-nicolas.html"],
        ["prensa.html", "en/press.html", "fr/presse.html"],
    ]
    for cluster in language_clusters:
        # La pagina editorial de origen puede tener una estructura distinta por idioma
        # sin que eso implique un error tecnico de la web.
        if cluster[0] == "origen-ratoncito-perez.html":
            continue
        reference = pages[(ROOT / cluster[0]).resolve()].structure
        for candidate in cluster[1:]:
            if pages[(ROOT / candidate).resolve()].structure != reference:
                errors.append(f"{candidate}: la estructura no coincide con la versión española {cluster[0]}")

    schema_requirements = {
        "home": ({"Person", "Organization", "WebSite", "WebPage", "ProfilePage", "CollectionPage", "CreativeWorkSeries"}, language_clusters[0]),
        "perez": ({"Person", "Organization", "WebPage", "Book", "BreadcrumbList", "FAQPage"}, language_clusters[1]),
        "jara": ({"Person", "Organization", "WebPage", "Book", "BreadcrumbList"}, language_clusters[2]),
        "origin": ({"Person", "Article", "BreadcrumbList", "FAQPage"}, language_clusters[3]),
        "saint": ({"WebPage", "Book", "BreadcrumbList"}, language_clusters[4]),
    }
    for cluster_name, (required_types, paths) in schema_requirements.items():
        for relative_path in paths:
            path = (ROOT / relative_path).resolve()
            nodes = [node for data in json_ld_by_page.get(path, []) for node in json_ld_nodes(data)]
            present_types = set().union(*(schema_types(node) for node in nodes)) if nodes else set()
            missing_types = sorted(required_types - present_types)
            if missing_types:
                fail(errors, path, f"schema {cluster_name} incompleto; faltan tipos: {', '.join(missing_types)}")
            if cluster_name == "perez":
                faq_count = sum("FAQPage" in schema_types(node) for node in nodes)
                if faq_count != 1:
                    fail(errors, path, f"debe declarar una sola FAQPage y declara {faq_count}")

    san_work_id = f"{SITE_ORIGIN}/#san-nicolas-work"
    san_spanish_edition_ids = {
        f"{san_work_id}/lang-es/hardcover",
        f"{san_work_id}/lang-es/kindle",
    }
    # Cada ficha agrupa las ediciones en español y, cuando ya existe, el
    # Kindle en su propio idioma. La ficha francesa preparada añade
    # lang-fr/kindle; hasta que se suba, su estado actual (solo las
    # ediciones en español) también es válido. No se admite ningún otro
    # conjunto: ni ediciones de otro idioma ni ediciones a medias.
    san_edition_options_by_page = {
        "san-nicolas.html": (san_spanish_edition_ids | {f"{san_work_id}/lang-fr/kindle"},),
        "en/san-nicolas.html": (san_spanish_edition_ids | {f"{san_work_id}/lang-en/kindle"},),
        "fr/san-nicolas.html": (
            san_spanish_edition_ids,
            san_spanish_edition_ids | {f"{san_work_id}/lang-fr/kindle"},
        ),
    }
    san_examples_by_page: dict[str, set[str]] = {}
    for relative_path in language_clusters[4]:
        path = (ROOT / relative_path).resolve()
        nodes = [node for data in json_ld_by_page.get(path, []) for node in json_ld_nodes(data)]
        nodes_by_id = {node.get("@id"): node for node in nodes if isinstance(node.get("@id"), str)}
        work = nodes_by_id.get(san_work_id, {})
        examples = {
            item.get("@id")
            for item in work.get("workExample", [])
            if isinstance(item, dict) and isinstance(item.get("@id"), str)
        }
        san_examples_by_page[relative_path] = examples
        if examples not in san_edition_options_by_page[relative_path]:
            expected = " o ".join(
                str(sorted(option)) for option in san_edition_options_by_page[relative_path]
            )
            fail(
                errors,
                path,
                "la obra de San Nicolás no agrupa correctamente sus ediciones: "
                f"{sorted(examples)}; esperadas {expected}",
            )
        for edition_id in examples:
            edition = nodes_by_id.get(edition_id, {})
            example_of_work = edition.get("exampleOfWork", {})
            if not isinstance(example_of_work, dict) or example_of_work.get("@id") != san_work_id:
                fail(errors, path, f"la edición {edition_id} no enlaza con su obra principal")

    perez_work_id = f"{SITE_ORIGIN}/#perez-work"
    perez_edition_ids = {
        f"{perez_work_id}/lang-es/kindle",
        f"{perez_work_id}/lang-es/hardcover",
        f"{perez_work_id}/lang-es/hardcover-previous",
        f"{perez_work_id}/lang-en/kindle",
        f"{perez_work_id}/lang-fr/kindle",
    }
    for relative_path in language_clusters[1]:
        path = (ROOT / relative_path).resolve()
        html = path.read_text(encoding="utf-8")
        nodes = [node for data in json_ld_by_page.get(path, []) for node in json_ld_nodes(data)]
        nodes_by_id = {node.get("@id"): node for node in nodes if isinstance(node.get("@id"), str)}
        work = nodes_by_id.get(perez_work_id, {})
        examples = {
            item.get("@id")
            for item in work.get("workExample", [])
            if isinstance(item, dict) and isinstance(item.get("@id"), str)
        }
        if examples != perez_edition_ids:
            fail(errors, path, f"la obra de Pérez no agrupa correctamente sus ediciones: {sorted(examples)}")
        for edition_id in perez_edition_ids:
            edition = nodes_by_id.get(edition_id, {})
            example_of_work = edition.get("exampleOfWork", {})
            if not isinstance(example_of_work, dict) or example_of_work.get("@id") != perez_work_id:
                fail(errors, path, f"la edición {edition_id} no enlaza con su obra principal")
        previous_edition = nodes_by_id.get(f"{perez_work_id}/lang-es/hardcover-previous", {})
        if previous_edition.get("sameAs") != "https://www.amazon.es/dp/B0H274BD3J":
            fail(errors, path, "la edición anterior de Pérez no enlaza con su ficha histórica de Amazon")
        if "aggregateRating" in html:
            fail(errors, path, "no deben agregarse como datos estructurados las valoraciones procedentes de Amazon")
        if GOODREADS_AUTHOR_URL not in html:
            fail(errors, path, "falta Goodreads en la identidad estructurada del autor")

    perez_spanish_html = (ROOT / "el-origen-del-ratoncito-perez.html").read_text(encoding="utf-8")
    for required_text in (
        "29 valoraciones globales en Amazon",
        "Ver las reseñas de la edición anterior en Amazon",
        "https://www.amazon.es/dp/B0H274BD3J#customerReviews",
    ):
        if required_text not in perez_spanish_html:
            fail(errors, ROOT / "el-origen-del-ratoncito-perez.html", f"falta la prueba social verificable: {required_text}")

    for relative_path in language_clusters[2] + language_clusters[4]:
        path = (ROOT / relative_path).resolve()
        if GOODREADS_AUTHOR_URL not in path.read_text(encoding="utf-8"):
            fail(errors, path, "falta Goodreads en la identidad estructurada del autor")

    for css in sorted(ROOT.glob("*.css")):
        text = css.read_text(encoding="utf-8")
        for raw_url in re.findall(r"url\(\s*['\"]?([^)'\"]+)", text, flags=re.I):
            target, _ = url_to_path(css, raw_url)
            if target is not None and not target.exists():
                fail(errors, css, f"recurso CSS inexistente: {raw_url}")

    for path in html_files:
        html = path.read_text(encoding="utf-8")
        if "TU_TAG" in html:
            fail(errors, path, "contiene un identificador provisional de afiliación")
        if re.search(r'href=["\']https://www\.letraminuscula\.com/amz/', html):
            fail(errors, path, "mantiene un intermediario antiguo en los enlaces de Amazon")

    purchase_contracts = {
        "perez": {
            "es": {"B0HLYNHB35", "8409927810"},
            "en": {"B0H2C62YNM"},
            "fr": {"B0H12YB6KW"},
        },
        "jara": {
            "es": {"B0H6NPP9KH"},
            "en": {"B0HB9VHXXD"},
            "fr": {"B0HBBZ1M5L"},
        },
    }
    product_pages = {
        "perez": [ROOT / "el-origen-del-ratoncito-perez.html", ROOT / "en/el-origen-del-ratoncito-perez.html", ROOT / "fr/el-origen-del-ratoncito-perez.html"],
        "jara": [ROOT / "jara-la-noble-ppp.html", ROOT / "en/jara-la-noble-ppp.html", ROOT / "fr/jara-la-noble-ppp.html"],
    }
    language_names = {
        "es": {"Español", "Espagnol"},
        "en": {"English", "Anglais"},
        "fr": {"Français"},
    }
    for product, paths in product_pages.items():
        for path in paths:
            html = path.read_text(encoding="utf-8")
            page_language = "en" if path.parent.name == "en" else "fr" if path.parent.name == "fr" else "es"
            details_blocks = re.findall(r'<details class="buy-item"([^>]*)>([\s\S]*?)</details>', html, flags=re.I)
            seen_languages: set[str] = set()
            open_languages: set[str] = set()
            for attributes, block in details_blocks:
                title_match = re.search(r'buy-language-title">([^<]+)', block)
                title = title_match.group(1).strip() if title_match else ""
                language = next((code for code, names in language_names.items() if title in names), "")
                if not language:
                    fail(errors, path, f"idioma de compra no reconocido: {title!r}")
                    continue
                seen_languages.add(language)
                if re.search(r"\bopen\b", attributes):
                    open_languages.add(language)
                asins = set(re.findall(r"amazon\.es/dp/([A-Z0-9]+)", block))
                expected = purchase_contracts[product][language]
                if asins != expected:
                    fail(errors, path, f"enlaces de compra {language} incorrectos: {sorted(asins)}; esperados {sorted(expected)}")
            if seen_languages != {"es", "en", "fr"}:
                fail(errors, path, f"faltan bloques de compra: {sorted({'es', 'en', 'fr'} - seen_languages)}")
            if open_languages not in ({page_language}, set()):
                fail(errors, path, f"debe estar abierto solo el bloque {page_language} y están abiertos {sorted(open_languages)}")

    # Como en los datos estructurados: enlaces a las ediciones en español y,
    # cuando ya existe, al Kindle en el idioma de la ficha (EN: B0HXC7YDQN;
    # FR preparada: B0HXBMRSMW). La ficha francesa actual, aún sin ese
    # enlace, también es válida hasta que se suba la preparada.
    san_spanish_asins = {"8409924986", "B0H98JJD4W"}
    san_asin_options_by_page = {
        "san-nicolas.html": (san_spanish_asins | {"B0HXBMRSMW"},),
        "en/san-nicolas.html": (san_spanish_asins | {"B0HXC7YDQN"},),
        "fr/san-nicolas.html": (san_spanish_asins, san_spanish_asins | {"B0HXBMRSMW"}),
    }
    san_kindle_by_page = {
        "en/san-nicolas.html": ("B0HXC7YDQN", f"{san_work_id}/lang-en/kindle"),
        "fr/san-nicolas.html": ("B0HXBMRSMW", f"{san_work_id}/lang-fr/kindle"),
    }
    for relative_path in language_clusters[4]:
        path = ROOT / relative_path
        html = path.read_text(encoding="utf-8")
        asins = set(re.findall(r"amazon\.es/dp/([A-Z0-9]+)", html))
        if asins not in san_asin_options_by_page[relative_path]:
            expected = " o ".join(
                str(sorted(option)) for option in san_asin_options_by_page[relative_path]
            )
            fail(
                errors,
                path,
                f"enlaces de compra de San Nicolás incorrectos: {sorted(asins)}; esperados {expected}",
            )
        # El enlace de compra y la edición declarada deben ir juntos: una
        # ficha a medias (ASIN sin edición o edición sin ASIN) no pasa.
        if relative_path in san_kindle_by_page:
            kindle_asin, kindle_edition_id = san_kindle_by_page[relative_path]
            if (kindle_asin in asins) != (kindle_edition_id in san_examples_by_page[relative_path]):
                fail(
                    errors,
                    path,
                    "el Kindle en el idioma de la ficha debe aparecer a la vez en los "
                    f"enlaces de compra ({kindle_asin}) y en las ediciones declaradas "
                    f"({kindle_edition_id})",
                )

    image_files = [path for path in (ROOT / "images").rglob("*") if path.is_file()]
    image_total = sum(path.stat().st_size for path in image_files)
    image_budget = 15 * 1024 * 1024
    file_budget = 750 * 1024
    if image_total > image_budget:
        errors.append(f"images/: supera el presupuesto de 15 MiB ({image_total / 1024 / 1024:.2f} MiB)")
    for image in image_files:
        if image.stat().st_size > file_budget:
            fail(errors, image, f"supera el presupuesto individual de 750 KiB ({image.stat().st_size / 1024:.0f} KiB)")

    cname_path = ROOT / "CNAME"
    expected_domain = urlparse(SITE_ORIGIN).netloc
    if not cname_path.exists() or cname_path.read_text(encoding="utf-8").strip() != expected_domain:
        errors.append(f"CNAME: debe contener exactamente {expected_domain}")
    robots_text = (ROOT / "robots.txt").read_text(encoding="utf-8")
    if f"Sitemap: {SITE_ORIGIN}/sitemap.xml" not in robots_text:
        errors.append(f"robots.txt: debe referenciar {SITE_ORIGIN}/sitemap.xml")

    sitemap_path = ROOT / "sitemap.xml"
    sitemap = ElementTree.parse(sitemap_path)
    sitemap_urls = sitemap.findall("s:url", SITEMAP_NS)
    locs = [node.text.strip() for node in sitemap.findall(".//s:loc", SITEMAP_NS) if node.text]
    if len(locs) != len(set(locs)):
        fail(errors, sitemap_path, "contiene URLs duplicadas")
    if len(locs) != 25:
        fail(errors, sitemap_path, f"debe contener 25 páginas publicables y contiene {len(locs)}")

    # Las ilustraciones interiores son las mismas en los tres idiomas, pero
    # cada ficha anuncia en el sitemap la portada de su propio idioma.
    saint_common_images = {
        f"{SITE_ORIGIN}/images/es/san-nicolas-hero.webp",
        f"{SITE_ORIGIN}/images/es/san-nicolas-joven.webp",
        f"{SITE_ORIGIN}/images/es/san-nicolas-pieten.webp",
        f"{SITE_ORIGIN}/images/es/san-nicolas-reyes-magos.webp",
    }
    expected_saint_images_by_loc = {
        f"{SITE_ORIGIN}/san-nicolas.html": saint_common_images
        | {f"{SITE_ORIGIN}/images/es/san-nicolas-cover.webp"},
        f"{SITE_ORIGIN}/en/san-nicolas.html": saint_common_images
        | {f"{SITE_ORIGIN}/images/en/san-nicolas-cover.webp"},
        f"{SITE_ORIGIN}/fr/san-nicolas.html": saint_common_images
        | {f"{SITE_ORIGIN}/images/fr/san-nicolas-cover.webp"},
    }
    for url_node in sitemap_urls:
        loc_node = url_node.find("s:loc", SITEMAP_NS)
        lastmod_node = url_node.find("s:lastmod", SITEMAP_NS)
        loc = loc_node.text.strip() if loc_node is not None and loc_node.text else "(sin loc)"
        lastmod = lastmod_node.text.strip() if lastmod_node is not None and lastmod_node.text else ""
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", lastmod):
            fail(errors, sitemap_path, f"lastmod ausente o inválido para {loc}: {lastmod!r}")
        target, _ = url_to_path(sitemap_path, loc)
        structured_dates = (
            [
                str(node.get("dateModified", ""))[:10]
                for data in json_ld_by_page.get(target.resolve(), [])
                for node in json_ld_nodes(data)
                if node.get("dateModified")
            ]
            if target is not None
            else []
        )
        if structured_dates and lastmod < max(structured_dates):
            fail(
                errors,
                sitemap_path,
                f"lastmod {lastmod} anterior a dateModified {max(structured_dates)} para {loc}",
            )
        if loc in expected_saint_images_by_loc:
            expected_saint_images = expected_saint_images_by_loc[loc]
            image_urls = {
                node.text.strip()
                for node in url_node.findall("image:image/image:loc", SITEMAP_NS)
                if node.text
            }
            if image_urls != expected_saint_images:
                missing = sorted(expected_saint_images - image_urls)
                extra = sorted(image_urls - expected_saint_images)
                fail(errors, sitemap_path, f"imágenes de San Nicolás desincronizadas; faltan={missing}, sobran={extra}")

    hreflang_reference: dict[str, dict[str, str]] = {}
    titles: dict[str, list[str]] = {}
    descriptions: dict[str, list[str]] = {}
    for loc in locs:
        target, _ = url_to_path(sitemap_path, loc)
        if target is None or not target.exists():
            fail(errors, sitemap_path, f"URL sin archivo local: {loc}")
            continue
        page = pages.get(target.resolve())
        if page is None:
            fail(errors, sitemap_path, f"URL no apunta a HTML analizable: {loc}")
            continue
        if page.canonical != loc:
            fail(errors, target, f"canonical {page.canonical!r} no coincide con sitemap {loc!r}")
        if page.language not in {"es", "en", "fr"}:
            fail(errors, target, f"idioma HTML inválido o ausente: {page.language!r}")
        if not page.title:
            fail(errors, target, "falta title")
        elif not 30 <= len(page.title) <= 65:
            fail(errors, target, f"title fuera del intervalo SEO de 30–65 caracteres: {len(page.title)}")
        if not page.description:
            fail(errors, target, "falta meta description")
        elif not 100 <= len(page.description) <= 170:
            fail(errors, target, f"meta description fuera del intervalo SEO de 100–170 caracteres: {len(page.description)}")
        if not page.stylesheets:
            fail(errors, target, "falta la hoja de estilos")
        if page.title:
            titles.setdefault(page.title.casefold(), []).append(loc)
        if page.description:
            descriptions.setdefault(page.description.casefold(), []).append(loc)
        if page.h1_count != 1:
            fail(errors, target, f"debe tener un H1 y tiene {page.h1_count}")
        if "noindex" in page.robots:
            fail(errors, target, "está en el sitemap pero tiene noindex")
        if not page.robots:
            fail(errors, target, "falta una directiva robots explícita")
        # El aviso legal solo existe en español; no debe anunciar versiones EN/FR inexistentes.
        required = {"es", "x-default"} if loc == f"{SITE_ORIGIN}/aviso-legal.html" else {"es", "en", "fr", "x-default"}
        if set(page.alternates) != required:
            missing = sorted(required - set(page.alternates))
            extra = sorted(set(page.alternates) - required)
            fail(errors, target, f"hreflang incompleto; faltan={missing}, sobran={extra}")
        hreflang_reference[loc] = page.alternates

    for value, urls in titles.items():
        if len(urls) > 1:
            errors.append(f"SEO: title duplicado en {', '.join(urls)}: {value!r}")
    for value, urls in descriptions.items():
        if len(urls) > 1:
            errors.append(f"SEO: meta description duplicada en {', '.join(urls)}: {value!r}")

    loc_set = set(locs)
    for loc, alternates in hreflang_reference.items():
        for language, alternate in alternates.items():
            if alternate not in loc_set:
                errors.append(f"sitemap.xml: hreflang {language} de {loc} no está en sitemap: {alternate}")
                continue
            other = hreflang_reference.get(alternate, {})
            if other != alternates:
                errors.append(f"sitemap.xml: clúster hreflang no recíproco entre {loc} y {alternate}")

    for relative_path in OBSOLETE_PUBLIC_FILES:
        if (ROOT / relative_path).exists():
            errors.append(f"publicación: permanece el archivo técnico obsoleto {relative_path}")

    if errors:
        print("VALIDACIÓN FALLIDA")
        for error in errors:
            print(f"- {error}")
        return 1

    print(f"VALIDACIÓN CORRECTA: {len(html_files)} HTML, {len(locs)} páginas publicables y 0 enlaces locales rotos.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
