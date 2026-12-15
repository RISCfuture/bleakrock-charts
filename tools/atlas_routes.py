"""Static destinations for sharing the atlas from a GitHub Pages project site."""

import re
import shutil
from dataclasses import dataclass
from html import escape
from pathlib import Path

FONTS = Path(__file__).resolve().parents[1] / "src/bleakrock_charts/fonts"


@dataclass(frozen=True)
class Destination:
    path: str
    label: str
    title: str
    detail: str
    aliases: tuple[str, ...] = ()
    point: tuple[float, float] | None = None
    page: int | None = None

    @property
    def image(self):
        return "previews/" + self.path.replace("/", "-") + ".jpg"

    def metadata(self, site_url):
        target = site_url + self.path + "/"
        title = f"{self.title} · {self.label} · Bleakrock"
        desc = f"{self.detail} · Deadstick chart atlas · For simulation only"
        tags = {
            "og:type": "website",
            "og:url": target,
            "og:site_name": "Bleakrock chart atlas",
            "og:image:width": "1200",
            "og:image:height": "630",
            "twitter:card": "summary_large_image",
        }
        for prefix in ("og", "twitter"):
            tags.update(
                {
                    f"{prefix}:title": title,
                    f"{prefix}:description": desc,
                    f"{prefix}:image": site_url + self.image,
                    f"{prefix}:image:alt": f"{title}. {desc}",
                }
            )
        return "\n  ".join(
            [
                f"<title>{escape(title)}</title>",
                f'<link rel="canonical" href="{escape(target)}">',
                f'<meta name="description" content="{escape(desc)}">',
                *(
                    f'<meta {"property" if k.startswith("og:") else "name"}="{k}" content="{escape(v)}">'
                    for k, v in tags.items()
                ),
            ]
        )


def destinations(index):
    routes = [
        Destination(
            "vfr",
            "VFR",
            "Sectional",
            "Terrain, landmarks, airports and airspace",
            ("",),
        ),
        Destination(
            "ifr", "IFR", "Low enroute", "Airways, radio aids and minimum altitudes"
        ),
        Destination(
            "point", "Map point", "Chart position", "Grid position and nearby navaids"
        ),
    ]
    for fix in index.get("fixes", []):
        ident = fix["ident"]
        radials = " / ".join(
            f"{r['ident']} R-{r['radial']:03d}" for r in fix["radials"]
        )
        routes.append(
            Destination(
                "fix/" + ident.lower(),
                "Intersection",
                ident,
                radials,
                ("fix/" + ident.upper(),),
                (fix["x"], fix["y"]),
            )
        )
    for point in index.get("reporting_points", []):
        if point["kind"] == "Airport":
            continue
        code = point["ident"]
        routes.append(
            Destination(
                "vp/" + code.lower(),
                "VFR checkpoint · " + code,
                point["name"],
                point["kind"]
                + " · "
                + ", ".join(a["ident"] for a in point["airports"]),
                ("vp/" + code,),
                (point["x"], point["y"]),
            )
        )
    for group in index["groups"]:
        airport = group["airport"]
        for item in [airport, *group["navaids"]]:
            if not item:
                continue
            kind = item.get("type", "Airport")
            family = {
                "Airport": "airport",
                "VOR/DME": "vor",
                "VOR": "vor",
                "NDB": "ndb",
            }[kind]
            ident, name = item["ident"], item["name"]
            slug = re.sub("[^a-zA-Z0-9]+", "-", name).strip("-")
            path = f"{family}/{ident.lower()}"
            aliases = {
                f"{family}/{s}"
                for s in (ident.upper(), slug, slug.upper(), slug.lower())
            }
            if kind == "Airport":
                detail = f"Elevation {item['elevation_ft']:,} ft"
            elif kind == "NDB":
                detail = f"{item['frequency']:g} kHz"
            else:
                detail = f"{item['frequency']:g} MHz"
            routes.append(
                Destination(
                    path,
                    f"{kind} · {ident}",
                    name,
                    detail,
                    tuple(sorted(aliases - {path})),
                    (group["x"], group["y"]),
                )
            )
        for plate in airport["plates"] if airport else ():
            number = plate["index"]
            path = "plate/" + number.lower()
            aliases = {"plate/" + number.upper()} - {path}
            routes.append(
                Destination(
                    path,
                    f"Plate {number}",
                    airport["name"],
                    plate["title"],
                    tuple(aliases),
                    page=plate["page"],
                )
            )

    seen = set()
    pages = set()
    for route in routes:
        if route.page is not None:
            if route.page in pages or type(route.page) is not int or route.page < 2:
                raise ValueError(f"Invalid or duplicate plate page for {route.path}")
            pages.add(route.page)
        for path in (route.path, *route.aliases):
            if path and not re.fullmatch(
                r"(?:vfr|ifr|point|(?:airport|vor|ndb|plate|fix|vp)/[A-Za-z0-9-]+)",
                path,
            ):
                raise ValueError(f"Invalid chart address {path!r}")
            # Multiple spellings may identify one route (including Ede/EDE).
            key = path.lower()
            if key in seen:
                raise ValueError(f"Duplicate chart address {path}")
        seen.update(p.lower() for p in (route.path, *route.aliases))
    return routes


def site_url(repository):
    owner, repo = repository.split("/")
    base = f"https://{owner.lower()}.github.io/"
    return base if repo.lower() == f"{owner.lower()}.github.io" else base + repo + "/"


def write_routes(output, repository, index, template, missing):
    base = site_url(repository)
    routes = destinations(index)
    for route in routes:
        html = template.replace("__METADATA__", route.metadata(base))
        for path in (route.path, *route.aliases):
            directory = output / path
            directory.mkdir(parents=True, exist_ok=True)
            prefix = "../" * len(Path(path).parts) or "./"
            (directory / "index.html").write_text(
                html.replace("__BASE__", prefix), encoding="utf-8"
            )
    links = "\n".join(
        f'<li><a href="{escape(base + r.path)}/">{escape(r.title)} ({escape(r.label.split(" · ")[-1])})</a></li>'
        for r in sorted(routes, key=lambda r: r.title)
        if r.path.startswith("airport/")
    )
    (output / "404.html").write_text(
        missing.replace("__AIRPORTS__", links).replace("__SITE__", escape(base)),
        encoding="utf-8",
    )
    return routes


def make_card(route, picture, target, mark):
    """Render lettering separately from the existing PDF artwork."""
    from PIL import Image, ImageDraw, ImageFont, ImageOps

    card = Image.new("RGB", (1200, 630), "#102747")
    draw = ImageDraw.Draw(card)

    def line(x, y, value, size, color="#ffffff", max_width=480, bold=True):
        font_file = FONTS / (
            "BleakrockTerminal-Bold.ttf" if bold else "BleakrockTerminal-Regular.ttf"
        )
        while True:
            font = ImageFont.truetype(str(font_file), size)
            if font.getlength(value) <= max_width:
                break
            size -= 1
        draw.text((x, y), value, fill=color, font=font, anchor="lt")

    teal = "#82e2d0"
    card.paste(mark, (50, 34), mark)
    line(131, 55, "BLEAKROCK", 36)
    line(52, 208, route.label.upper(), 32, teal)
    line(48, 271, route.title, 76)
    # Keep long procedure names and map descriptions legible.
    words = route.detail.split()
    rows = [words[0]]
    for word in words[1:]:
        if len(rows[-1] + " " + word) > 27:
            rows.append(word)
        else:
            rows[-1] += " " + word
    for i, row in enumerate(rows):
        line(52, 378 + i * 39, row, 31, "#e1ebf8", bold=False)
    line(52, 555, "DEADSTICK   /   SIMULATION ONLY", 21, teal)
    if route.page:
        draw.rectangle((569, 0, 1200, 630), fill="#dce7ef")
        picture.thumbnail((580, 584), Image.Resampling.LANCZOS)
        card.paste(
            picture, (569 + (631 - picture.width) // 2, (630 - picture.height) // 2)
        )
    else:
        card.paste(
            ImageOps.fit(picture, (630, 630), method=Image.Resampling.LANCZOS), (570, 0)
        )
    draw.rectangle((565, 0, 571, 630), fill=teal)
    card.save(target, quality=91, subsampling=0, optimize=True)


def publish_media(charts, output, index, routes):
    import pymupdf
    from PIL import Image

    with pymupdf.open(charts / "Bleakrock-Terminal-Charts.pdf") as book:
        bookmarks = sorted(
            (page, label) for depth, label, page in book.get_toc() if depth == 2
        )
        expected = sorted(
            (p["page"], p["index"] + " " + p["title"])
            for group in index["groups"]
            if group["airport"]
            for p in group["airport"]["plates"]
        )
        if bookmarks != expected or [p for p, _ in expected] != list(
            range(2, len(book) + 1)
        ):
            raise ValueError("Plate links disagree with terminal book bookmarks")
    (output / "previews").mkdir(exist_ok=True)
    with Image.open(output / "mark.png") as source:
        mark = source.resize((68, 68), Image.Resampling.LANCZOS)
    for key, name in (
        ("vfr", "VFR-Sectional"),
        ("ifr", "IFR-Enroute"),
        ("terminal", "Terminal-Charts"),
    ):
        shutil.copyfile(charts / f"Bleakrock-{name}.pdf", output / f"{key}.pdf")
    frame = pymupdf.Rect(index["frame"])
    with (
        pymupdf.open(output / "vfr.pdf") as vfr,
        pymupdf.open(output / "ifr.pdf") as ifr,
    ):
        displays = {"vfr": vfr[0].get_displaylist(), "ifr": ifr[0].get_displaylist()}
        for route in routes:
            if route.page:
                for path in (route.path, *route.aliases):
                    shutil.copyfile(
                        output / f"plates/{route.page}.pdf", output / (path + ".pdf")
                    )
                with Image.open(output / f"plates/{route.page}.webp") as image:
                    make_card(route, image.convert("RGB"), output / route.image, mark)
                continue
            # Intersections are charted only on the low enroute sheet.
            on_ifr = route.path == "ifr" or route.path.startswith("fix/")
            display = displays["ifr" if on_ifr else "vfr"]
            rect = frame
            if route.point:
                x, y = route.point
                cx, cy = frame.x0 + x * frame.width, frame.y0 + y * frame.height
                radius = min(88, frame.width / 2, frame.height / 2)
                cx = max(frame.x0 + radius, min(frame.x1 - radius, cx))
                cy = max(frame.y0 + radius, min(frame.y1 - radius, cy))
                rect = pymupdf.Rect(cx - radius, cy - radius, cx + radius, cy + radius)
            scale = 900 / min(rect.width, rect.height)
            pix = display.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=rect)
            make_card(
                route,
                Image.frombytes("RGB", (pix.width, pix.height), pix.samples),
                output / route.image,
                mark,
            )
