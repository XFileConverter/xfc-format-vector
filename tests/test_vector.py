import xml.etree.ElementTree as ET

import pytest

from xfc_format_vector import (
    SVG_NS,
    XLINK_NS,
    Page,
    Vector,
    parse_length,
    parse_svg,
    rename_ids,
    serialize,
)

SIMPLE = '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="20"><rect width="5"/></svg>'


def test_parse_normalizes_declaration_and_doctype() -> None:
    src = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN" '
        '"http://www.w3.org/Graphics/SVG/1.1/DTD/svg11.dtd">\n'
        "<!-- before root -->\n" + SIMPLE
    )
    page = parse_svg(src.encode("utf-8"))
    assert page.svg == SIMPLE
    assert (page.width, page.height) == (10, 20)


def test_internal_entities_are_expanded() -> None:
    # Adobe Illustrator writes namespace URIs as entities
    src = (
        '<!DOCTYPE svg [<!ENTITY ns_svg "http://www.w3.org/2000/svg">'
        '<!ENTITY ns_xlink "http://www.w3.org/1999/xlink">]>'
        '<svg xmlns="&ns_svg;" xmlns:xlink="&ns_xlink;"><use xlink:href="#a"/></svg>'
    )
    page = parse_svg(src)
    assert "&ns_" not in page.svg and "DOCTYPE" not in page.svg
    assert f'xmlns:xlink="{XLINK_NS}"' in page.svg
    assert '<use xlink:href="#a"/>' in page.svg


def test_prefixed_svg_becomes_default_namespace() -> None:
    page = parse_svg(f'<svg:svg xmlns:svg="{SVG_NS}"><svg:g><svg:path d="M0 0"/></svg:g></svg:svg>')
    assert page.svg == f'<svg xmlns="{SVG_NS}"><g><path d="M0 0"/></g></svg>'


def test_missing_namespace_is_adopted() -> None:
    page = parse_svg('<svg viewBox="0 0 4 3"><circle r="1"/></svg>')
    assert page.svg == f'<svg xmlns="{SVG_NS}" viewBox="0 0 4 3"><circle r="1"/></svg>'
    assert (page.width, page.height) == (4, 3)


def test_other_namespaces_keep_their_prefix() -> None:
    src = (
        f'<svg xmlns="{SVG_NS}" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" '
        'xmlns:foo="urn:foo"><g inkscape:label="Layer 1" foo:x="1"/><foo:thing/></svg>'
    )
    out = parse_svg(src).svg
    assert 'xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape"' in out
    assert 'xmlns:foo="urn:foo"' in out
    assert '<g inkscape:label="Layer 1" foo:x="1"/>' in out
    assert "<foo:thing/>" in out
    ET.fromstring(out)  # well-formed


def test_foreign_object_xhtml_is_html_compatible() -> None:
    src = (
        f'<svg xmlns="{SVG_NS}"><foreignObject><div xmlns="http://www.w3.org/1999/xhtml">'
        "a<br/><span/></div></foreignObject></svg>"
    )
    out = parse_svg(src).svg
    assert (
        '<foreignObject><div xmlns="http://www.w3.org/1999/xhtml">a<br/><span></span></div>' in out
    )


def test_escaping_and_comments_round_trip() -> None:
    src = (
        f'<svg xmlns="{SVG_NS}"><!-- note --><text title="a&quot;b&#10;c">1 &lt; 2 &amp; 3'
        "</text><style><![CDATA[a > b { fill: red }]]></style></svg>"
    )
    out = parse_svg(src).svg
    assert "<!-- note -->" in out
    assert 'title="a&quot;b&#10;c"' in out
    assert "1 &lt; 2 &amp; 3" in out
    assert "a &gt; b { fill: red }" in out
    again = parse_svg(out).svg
    assert again == out  # normalizing is idempotent


def test_xml_space_attribute() -> None:
    out = parse_svg(f'<svg xmlns="{SVG_NS}"><text xml:space="preserve"> a </text></svg>').svg
    assert '<text xml:space="preserve"> a </text>' in out


@pytest.mark.parametrize(
    "src",
    [
        "<html/>",
        "<svg",
        "not xml at all",
        '<!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]><svg>&e;</svg>',
    ],
)
def test_bad_input_raises_value_error(src: str) -> None:
    with pytest.raises(ValueError):
        parse_svg(src)


@pytest.mark.parametrize(
    ("value", "px"),
    [
        ("10", 10.0),
        ("10px", 10.0),
        ("1in", 96.0),
        ("72pt", 96.0),
        ("25.4mm", 96.0),
        (" 1e1 ", 10.0),
        ("50%", None),
        ("2em", None),
        ("auto", None),
        (None, None),
    ],
)
def test_parse_length(value: str | None, px: float | None) -> None:
    assert parse_length(value) == (pytest.approx(px) if px is not None else None)


def test_size_from_viewbox_aspect() -> None:
    p = parse_svg(f'<svg xmlns="{SVG_NS}" width="200" viewBox="0 0 100 50"/>')
    assert (p.width, p.height) == (200, 100)
    p = parse_svg(f'<svg xmlns="{SVG_NS}" width="100%" height="100%"/>')
    assert (p.width, p.height) == (None, None)


def test_page_requires_normalized_text() -> None:
    with pytest.raises(ValueError):
        Page('<?xml version="1.0"?><svg/>')
    with pytest.raises(ValueError):
        Page("<svgx/>")
    with pytest.raises(ValueError):
        Vector([])


def test_transport_round_trip() -> None:
    v = Vector(
        [parse_svg(SIMPLE), parse_svg(SIMPLE.replace('"10"', '"30"'), name="b")],
        title="Zażółć",
        extra={"source": "test"},
    )
    meta, buffers = v.__xfc_dump__()
    back = Vector.__xfc_load__(meta, {k: memoryview(bytes(b)) for k, b in buffers.items()})
    assert back == v


def test_transport_rejects_other_versions() -> None:
    meta, buffers = Vector.single(SIMPLE).__xfc_dump__()
    meta["version"] = 2
    with pytest.raises(ValueError, match="version 2"):
        Vector.__xfc_load__(meta, buffers)  # type: ignore[arg-type]


def test_to_bytes() -> None:
    data = parse_svg(SIMPLE).to_bytes()
    assert data.startswith(b'<?xml version="1.0" encoding="UTF-8"?>\n<svg')
    assert data.endswith(b"</svg>\n")


def test_rename_ids_updates_references() -> None:
    src = (
        f'<svg xmlns="{SVG_NS}" xmlns:xlink="{XLINK_NS}">'
        '<defs><linearGradient id="g"/><path id="p"/></defs>'
        "<style>#p, #pq { fill: url(#g) }</style>"
        '<rect fill="url(#g)" style="stroke: url(\'#g\')"/>'
        '<use xlink:href="#p"/><use href="#p"/><use href="other.svg#p"/>'
        '<animate id="a1" begin="0s"/><animate begin="a1.end+1s"/></svg>'
    )
    root = parse_svg(src).root()
    rename_ids(root, lambda i: f"x-{i}")
    out = serialize(root)
    assert 'id="x-g"' in out and 'id="x-p"' in out
    assert "#x-p, #pq { fill: url(#x-g) }" in out
    assert 'fill="url(#x-g)"' in out and "url('#x-g')" in out
    assert out.count('href="#x-p"') == 2
    assert 'href="other.svg#p"' in out
    assert 'begin="x-a1.end+1s"' in out
