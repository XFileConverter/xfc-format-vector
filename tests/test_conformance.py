"""xfc-core's format conformance suite: valid manifest, api declared, transport round trips."""

from xfc_core.testing import format_conformance_tests

from xfc_format_vector import SVG_NS, Vector, parse_svg


def samples() -> list[Vector]:
    page = f'<svg xmlns="{SVG_NS}" width="10mm" height="5mm"><text>Zażółć</text></svg>'
    return [
        Vector.single(page),
        Vector([parse_svg(page), parse_svg(f'<svg xmlns="{SVG_NS}"/>', name="empty")], title="t"),
    ]


globals().update(format_conformance_tests(samples))
