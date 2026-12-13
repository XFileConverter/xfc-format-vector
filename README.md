# xfc-format-vector

Internal vector graphics format (xfc/vector): pages of normalized SVG

| | |
|---|---|
| Module id | `fmt.vector` |
| Kind | format |
| Manifest | [`pyproject.toml`](pyproject.toml) → `[tool.xfc]` |

Part of [XFileConverter](https://github.com/XFileConverter). See
[xfc-docs](https://github.com/XFileConverter/xfc-docs) for the architecture and conventions.

## The format

`xfc/vector` (version 1) is one drawing, or several pages of drawings, as **normalized SVG**:
the SVG standard is the data model, so any vector library can read and write it.

| Field | Meaning |
|---|---|
| `pages` | one or more `Page`: `svg` (normalized SVG text), `width` / `height` in CSS px (96/in, `None` = not stated), `name` |
| `title` | document title, if any |
| `extra` | other JSON-compatible metadata |

Normalized SVG starts with the root `<svg>` (no XML declaration, DOCTYPE or entities), declares
the SVG namespace as the default namespace and every other namespace on the root, so it is valid
standalone XML **and** can be pasted unchanged into an HTML page. Between processes each page
travels as one UTF-8 buffer.

```python
from xfc_format_vector import Vector, parse_svg

page = parse_svg(open("logo.svg", "rb").read())  # any SVG → normalized Page
vector = Vector([page], title="Logo")
root = page.root()  # ElementTree element, for editing
```

Helpers: `parse_svg`, `serialize` / `page_from_element` (ElementTree → normalized SVG),
`parse_length`, `svg_size`, `rename_ids` (keep ids unique when pages share a document).
Standard library only.

## Development

With the [devkit](https://xfileconverter.github.io/xfc-docs/making-modules/) in an
XFileConverter installation (`xfc-cli modules install entry.devkit`):

```sh
xfc-devkit check     # manifest, lint, lock file
xfc-devkit test      # pytest in the module's environment
xfc-devkit try photo.png -t webp       # convert with this checkout in your installation
xfc-devkit debug photo.png -t webp     # the same, in one process (breakpoint() and pdb work)
```

Or directly with uv:

```sh
uv sync          # creates .venv with the dev dependencies
uv run pytest    # tests
uvx ruff check . && uvx ruff format .
```

## Releasing

Set `project.version` in `pyproject.toml`, commit, then push a matching tag `vX.Y.Z`.
CI builds and publishes the release (`xfc-devkit release X.Y.Z` does all of it).
Pre-releases (`X.Y.Zrc1`, `a1`, `b1`) are published on the beta channel.
