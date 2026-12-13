"""Internal vector graphics format ``xfc/vector`` (version 1). Standard library only.

A ``Vector`` is one drawing, or several pages of drawings, as **normalized SVG** plus metadata:

- ``pages``: one or more ``Page``; each holds one standalone SVG document (``svg``, text) and its
  size in CSS pixels (``width`` × ``height``, 96 per inch; ``None`` when the SVG doesn't say);
- ``title``: the document title, if any;
- ``extra``: other JSON-compatible metadata a decoder wants to pass on.

Normalized SVG (what ``Page.svg`` always holds; ``parse_svg`` turns any SVG into it):

1. The text starts with the root element ``<svg`` — no XML declaration, DOCTYPE, comment or
   processing instruction before it — and the root is ``svg`` in the SVG namespace.
2. The SVG namespace is the default namespace, declared on the root (``xmlns="…/2000/svg"``).
   Other namespaces with a prefix (xlink, inkscape, …) are declared on the root too; XHTML or
   MathML content (inside ``<foreignObject>``) declares its namespace as the default namespace on
   its own top element. ``xml:`` needs no declaration.
3. No DTD, so no entity references other than ``&amp; &lt; &gt; &quot; &apos;`` and numeric
   character references.
4. Empty SVG elements are written self-closed (``<path …/>``); empty XHTML elements have an end
   tag, except void elements (``<br/>``).

So the text is valid standalone XML *and* can be pasted unchanged into an HTML page. Encoding
(UTF-8) is applied only when a page is written out or transported.

Decoders return one from ``convert()`` (``Result(object=vector)``); encoders receive it as
``job.input``. Between modules it travels as JSON metadata + one UTF-8 buffer per page
(``__xfc_dump__`` / ``__xfc_load__``), see xfc-core's DESIGN.md.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any

__all__ = [
    "FORMAT",
    "MATHML_NS",
    "NAMESPACES",
    "SVG_NS",
    "VERSION",
    "XHTML_NS",
    "XLINK_NS",
    "XML_NS",
    "Page",
    "Vector",
    "iter_elements",
    "page_from_element",
    "parse_length",
    "parse_svg",
    "rename_ids",
    "serialize",
    "svg_size",
]

FORMAT = "xfc/vector"
VERSION = 1

SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"
XHTML_NS = "http://www.w3.org/1999/xhtml"
MATHML_NS = "http://www.w3.org/1998/Math/MathML"
XML_NS = "http://www.w3.org/XML/1998/namespace"

NAMESPACES: dict[str, str] = {
    SVG_NS: "svg",
    XLINK_NS: "xlink",
    XHTML_NS: "xhtml",
    MATHML_NS: "math",
    "http://www.inkscape.org/namespaces/inkscape": "inkscape",
    "http://sodipodi.sourceforge.net/DTD/sodipodi-0.dtd": "sodipodi",
    "http://www.w3.org/1999/02/22-rdf-syntax-ns#": "rdf",
    "http://creativecommons.org/ns#": "cc",
    "http://purl.org/dc/elements/1.1/": "dc",
}
"""Well-known namespaces and their usual prefixes (used when a document gives none)."""

# Namespaces whose elements declare themselves as the default namespace (no prefix), so the
# text stays valid when pasted into HTML: the HTML parser ignores prefixes on elements.
DEFAULT_NS = (SVG_NS, XHTML_NS, MATHML_NS)

# HTML void elements: no end tag (inside <foreignObject>)
HTML_VOID = frozenset("area base br col embed hr img input link meta source track wbr".split())


# ---- the data model ---------------------------------------------------------------------------


@dataclass
class Page:
    """One drawing: normalized SVG text and its size in CSS pixels (``None`` = not stated)."""

    svg: str
    width: float | None = None
    height: float | None = None
    name: str | None = None  # e.g. the id of the <svg> element it came from

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        if not isinstance(self.svg, str):
            raise TypeError(f"Page.svg must be text, not {type(self.svg).__name__}")
        if not self.svg.startswith("<svg") or self.svg[4:5] not in (" ", ">", "/", "\n", "\t"):
            raise ValueError("Page.svg must start with the root <svg> element (normalized SVG)")
        for v in (self.width, self.height):
            if v is not None and not v > 0:
                raise ValueError(f"invalid page size {self.width}x{self.height}")

    @classmethod
    def from_svg(cls, data: str | bytes, name: str | None = None) -> Page:
        """Parse and normalize any SVG document (see ``parse_svg``)."""
        return parse_svg(data, name=name)

    def root(self) -> ET.Element:
        """The SVG as an ElementTree element (tags are ``{namespace}name``)."""
        return ET.fromstring(self.svg)

    def to_bytes(self, xml_declaration: bool = True) -> bytes:
        """The page as an ``.svg`` file (UTF-8)."""
        head = '<?xml version="1.0" encoding="UTF-8"?>\n' if xml_declaration else ""
        return (head + self.svg + ("" if self.svg.endswith("\n") else "\n")).encode("utf-8")


@dataclass
class Vector:
    pages: list[Page]
    title: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        if not self.pages:
            raise ValueError("a vector needs at least one page")
        for p in self.pages:
            if not isinstance(p, Page):
                raise TypeError(f"pages must be Page objects, not {type(p).__name__}")
            p.validate()

    @classmethod
    def single(cls, svg: str | bytes, **kw: Any) -> Vector:
        """A one-page vector from any SVG document (parsed and normalized)."""
        return cls([parse_svg(svg)], **kw)

    # ---- transport ----------------------------------------------------------------------

    def __xfc_dump__(self) -> tuple[dict[str, Any], dict[str, bytes | memoryview]]:
        meta: dict[str, Any] = {
            "version": VERSION,
            "title": self.title,
            "pages": [{"width": p.width, "height": p.height, "name": p.name} for p in self.pages],
            "extra": self.extra,
        }
        buffers: dict[str, bytes | memoryview] = {
            f"page-{i}": p.svg.encode("utf-8") for i, p in enumerate(self.pages)
        }
        return meta, buffers

    @classmethod
    def __xfc_load__(cls, meta: dict[str, Any], buffers: dict[str, memoryview]) -> Vector:
        if meta.get("version") != VERSION:
            raise ValueError(f"xfc/vector version {meta.get('version')} is not supported")
        pages = [
            Page(
                svg=bytes(buffers[f"page-{i}"]).decode("utf-8"),
                width=p.get("width"),
                height=p.get("height"),
                name=p.get("name"),
            )
            for i, p in enumerate(meta["pages"])
        ]
        return cls(pages, title=meta.get("title"), extra=dict(meta.get("extra") or {}))


# ---- lengths ----------------------------------------------------------------------------------

# CSS pixels per unit (CSS 2.1 absolute lengths: 96 px per inch)
UNITS = {
    "": 1.0,
    "px": 1.0,
    "in": 96.0,
    "cm": 96 / 2.54,
    "mm": 96 / 25.4,
    "q": 96 / 101.6,
    "pt": 96 / 72,
    "pc": 16.0,
}
_LENGTH = re.compile(r"^\s*([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)\s*([a-zA-Z%]*)\s*$")


def parse_length(value: str | None) -> float | None:
    """An SVG length in CSS pixels: ``"10mm"`` → 37.795…; ``None`` for percentages, ``auto``,
    relative units (em, ex) and anything unreadable."""
    if value is None:
        return None
    m = _LENGTH.match(value)
    if not m:
        return None
    unit = m.group(2).lower()
    if unit not in UNITS:
        return None
    return float(m.group(1)) * UNITS[unit]


def svg_size(root: ET.Element) -> tuple[float | None, float | None]:
    """The size of an ``<svg>`` element in CSS pixels: its width/height attributes, else its
    viewBox (a missing or relative one of the two is taken from the viewBox's aspect ratio)."""
    w = parse_length(root.get("width"))
    h = parse_length(root.get("height"))
    vb = _viewbox(root.get("viewBox"))
    if vb is not None:
        vw, vh = vb
        if w is None and h is None:
            w, h = vw, vh
        elif w is None and h is not None:
            w = h * vw / vh
        elif h is None and w is not None:
            h = w * vh / vw
    if w is not None and w <= 0 or h is not None and h <= 0:
        return None, None
    return w, h


def _viewbox(value: str | None) -> tuple[float, float] | None:
    if not value:
        return None
    try:
        parts = [float(v) for v in re.split(r"[\s,]+", value.strip())]
    except ValueError:
        return None
    if len(parts) != 4 or parts[2] <= 0 or parts[3] <= 0:
        return None
    return parts[2], parts[3]


# ---- parsing ----------------------------------------------------------------------------------


class _Builder(ET.TreeBuilder):
    """TreeBuilder that keeps comments and records the prefixes the document used."""

    def __init__(self) -> None:
        super().__init__(insert_comments=True, insert_pis=True)
        self.prefixes: dict[str, str] = {}  # namespace uri -> first prefix seen

    def start_ns(self, prefix: str, uri: str) -> None:
        self.prefixes.setdefault(uri, prefix)


def parse_svg(data: str | bytes, name: str | None = None) -> Page:
    """Parse any SVG document — with or without XML declaration, DOCTYPE, internal entities,
    ``svg:`` prefixes — and return it as a normalized ``Page``.

    An ``<svg>`` root without a namespace (a common mistake) is taken as SVG. Raises
    ``ValueError`` when the text isn't well-formed XML or its root isn't ``<svg>``.
    """
    builder = _Builder()
    parser = ET.XMLParser(target=builder)
    try:
        parser.feed(data)
        root = parser.close()
    except ET.ParseError as e:
        raise ValueError(f"not a well-formed SVG document: {e}") from None
    if root.tag == "svg":  # no namespace declared: adopt every un-namespaced element
        for el in root.iter():
            if isinstance(el.tag, str) and not el.tag.startswith("{"):
                el.tag = f"{{{SVG_NS}}}{el.tag}"
    if root.tag != f"{{{SVG_NS}}}svg":
        raise ValueError(f"the root element is {_local(root.tag)!r}, not 'svg'")
    return page_from_element(root, name=name, prefixes=builder.prefixes)


def page_from_element(
    root: ET.Element, name: str | None = None, prefixes: dict[str, str] | None = None
) -> Page:
    """A ``Page`` from an ``<svg>`` element tree (e.g. one built or edited with ElementTree)."""
    w, h = svg_size(root)
    return Page(serialize(root, prefixes), w, h, name if name is not None else root.get("id"))


# ---- serializing ------------------------------------------------------------------------------


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _split(tag: str) -> tuple[str, str]:
    if tag.startswith("{"):
        uri, local = tag[1:].split("}", 1)
        return uri, local
    return "", tag


def _esc_text(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _esc_attr(s: str) -> str:
    return (
        _esc_text(s)
        .replace('"', "&quot;")
        .replace("\n", "&#10;")
        .replace("\r", "&#13;")
        .replace("\t", "&#9;")
    )


_PREFIX_OK = re.compile(r"^[A-Za-z_][\w.-]*$")


def _prefix_map(root: ET.Element, prefixes: dict[str, str] | None) -> dict[str, str]:
    """uri -> prefix for every namespace used by attributes, or by elements outside DEFAULT_NS."""
    used: list[str] = []
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        uri, _ = _split(el.tag)
        if uri and uri not in DEFAULT_NS and uri not in used:
            used.append(uri)
        for a in el.attrib:
            uri, _ = _split(a)
            if uri and uri != XML_NS and uri not in used:
                used.append(uri)
    result: dict[str, str] = {}
    taken = {"xml", "xmlns"}
    for uri in used:
        for cand in ((prefixes or {}).get(uri), NAMESPACES.get(uri)):
            if cand and _PREFIX_OK.match(cand) and cand not in taken:
                break
        else:
            n = 1
            while f"ns{n}" in taken:
                n += 1
            cand = f"ns{n}"
        result[uri] = cand
        taken.add(cand)
    return result


def serialize(root: ET.Element, prefixes: dict[str, str] | None = None) -> str:
    """Normalized SVG text of an ``<svg>`` element tree (``{namespace}name`` tags, as ElementTree
    makes them). ``prefixes`` (uri -> prefix) suggests prefixes for non-SVG namespaces."""
    if root.tag != f"{{{SVG_NS}}}svg":
        raise ValueError(f"the root element must be SVG's <svg>, not {root.tag!r}")
    pmap = _prefix_map(root, prefixes)
    out: list[str] = []
    w = out.append

    def qname(tag: str) -> str:
        uri, local = _split(tag)
        if not uri:
            return local
        if uri == XML_NS:
            return f"xml:{local}"
        return f"{pmap[uri]}:{local}"

    def element(el: ET.Element, default: str, top: bool) -> None:
        tag = el.tag
        if tag is ET.Comment:
            text = (el.text or "").replace("--", "- -")
            w(f"<!--{text}-->")
        elif tag is ET.ProcessingInstruction:
            w(f"<?{el.text}?>")
        else:
            assert isinstance(tag, str)
            uri, local = _split(tag)
            attrs = []
            if uri in DEFAULT_NS:
                name = local
                if uri != default or top:
                    attrs.append(f' xmlns="{uri}"')
                    default = uri
            else:
                name = qname(tag)
            if top:
                attrs.extend(f' xmlns:{p}="{_esc_attr(u)}"' for u, p in pmap.items())
            for k, v in el.attrib.items():
                attrs.append(f' {qname(k)}="{_esc_attr(v)}"')
            w(f"<{name}{''.join(attrs)}")
            if el.text or len(el):
                w(">")
                if el.text:
                    w(_esc_text(el.text))
                for child in el:
                    element(child, default, False)
                w(f"</{name}>")
            elif uri == XHTML_NS and local not in HTML_VOID:
                w(f"></{name}>")
            else:
                w("/>")
        if el.tail and not top:
            w(_esc_text(el.tail))

    element(root, "", True)
    return "".join(out)


# ---- helpers for converters -------------------------------------------------------------------


def iter_elements(root: ET.Element) -> Iterator[ET.Element]:
    """Every element below (and including) ``root``, without comments and PIs."""
    return (el for el in root.iter() if isinstance(el.tag, str))


def rename_ids(root: ET.Element, rename: Callable[[str], str]) -> None:
    """Give every ``id`` in the tree a new name and update the references to it: ``href`` /
    ``xlink:href`` (``#id``), ``url(#id)`` in attributes and ``style``, and ``#id`` selectors in
    ``<style>`` elements. Used to keep ids unique when several pages end up in one document."""
    ids = {el.get("id") for el in iter_elements(root) if el.get("id")}
    if not ids:
        return
    new = {i: rename(i) for i in ids}  # type: ignore[arg-type]
    alt = "|".join(re.escape(i) for i in sorted(ids, key=len, reverse=True))
    url_re = re.compile(rf"url\(\s*(['\"]?)#({alt})\1\s*\)")
    sel_re = re.compile(rf"#({alt})(?![\w-])")

    def fix_urls(s: str) -> str:
        return url_re.sub(lambda m: f"url({m.group(1)}#{new[m.group(2)]}{m.group(1)})", s)

    href_keys = ("href", f"{{{XLINK_NS}}}href")
    for el in iter_elements(root):
        for k, v in list(el.attrib.items()):
            if k == "id" and v in new:
                el.set(k, new[v])
            elif k in href_keys and v.startswith("#") and v[1:] in new:
                el.set(k, "#" + new[v[1:]])
            elif "url(" in v:
                el.set(k, fix_urls(v))
            elif k in ("begin", "end") and v:  # SMIL timing: "otherAnim.end+1s"
                el.set(k, re.sub(rf"(?<![\w-])({alt})(?=\.)", lambda m: new[m.group(1)], v))
        if el.tag == f"{{{SVG_NS}}}style" and el.text:
            el.text = sel_re.sub(lambda m: "#" + new[m.group(1)], fix_urls(el.text))
