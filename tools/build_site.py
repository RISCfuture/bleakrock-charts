"""Refresh chart samples, verify an edition, or build the static preview site."""

import argparse
import hashlib
import json
import re
import shutil
from html import escape
from pathlib import Path
from string import Template
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
PREVIEWS = SITE / "previews"
PACK_NAME = "Bleakrock-Pilot-Chart-Pack.zip"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check_metadata(edition, game_build):
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+(?:-[A-Za-z0-9.-]+)?", edition):
        raise ValueError("Use a release tag such as v1.0.0 for the edition.")
    if not re.fullmatch(r"[0-9]+", game_build):
        raise ValueError("Use the numeric Steam build ID for --game-build.")


def render_recipe(chart, sample):
    """Save the selectors with the images so layout edits require a refresh."""
    return {
        key: sample[key] for key in ("crop", "bookmark", "width") if key in sample
    } | {"pdf": chart["pdf"]}


def refresh_previews(charts, pack, edition, game_build):
    import pymupdf
    from PIL import Image

    check_metadata(edition, game_build)
    manifest = {"edition": edition, "game_build": game_build, "pdfs": {}, "images": {}}
    PREVIEWS.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=PREVIEWS) as temporary:
        stage = Path(temporary)
        for chart in charts:
            source = pack / chart["pdf"]
            manifest["pdfs"][source.name] = digest(source)
            with pymupdf.open(source) as document:
                for sample in chart["previews"]:
                    if "bookmark" in sample:
                        matches = [
                            page
                            for _, name, page in document.get_toc()
                            if name == sample["bookmark"]
                        ]
                        if len(matches) != 1 or not 1 <= matches[0] <= len(document):
                            raise ValueError(
                                f"Expected one page for bookmark {sample['bookmark']!r} in {source.name}"
                            )
                        page = document[matches[0] - 1]
                        clip = page.rect
                    else:
                        if len(document) != 1:
                            raise ValueError(f"Expected one sheet in {source.name}")
                        page = document[0]
                        clip = pymupdf.Rect(sample["crop"])
                        if clip.is_empty or not page.rect.contains(clip):
                            raise ValueError(f"Crop is outside {source.name}")
                    zoom = sample["width"] / clip.width
                    pixmap = page.get_pixmap(
                        matrix=pymupdf.Matrix(zoom, zoom), clip=clip, alpha=False
                    )
                    output = stage / f"{sample['id']}.webp"
                    Image.frombytes(
                        "RGB", (pixmap.width, pixmap.height), pixmap.samples
                    ).save(output, lossless=True, method=5)
                    manifest["images"][sample["id"]] = {
                        "recipe": render_recipe(chart, sample),
                        "width": pixmap.width,
                        "height": pixmap.height,
                        "sha256": digest(output),
                    }
        for image in stage.glob("*.webp"):
            image.replace(PREVIEWS / image.name)
        manifest_path = stage / "manifest.json"
        manifest_path.write_text(
            json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
        )
        manifest_path.replace(PREVIEWS / manifest_path.name)


def verify(charts, pack=None, edition=None, game_build=None):
    manifest = json.loads((PREVIEWS / "manifest.json").read_text(encoding="utf-8"))
    check_metadata(manifest["edition"], manifest["game_build"])
    if edition is not None and manifest["edition"] != edition:
        raise ValueError(
            f"Preview edition {manifest['edition']} does not match {edition}"
        )
    if game_build is not None and manifest["game_build"] != game_build:
        raise ValueError(
            f"Preview Steam build {manifest['game_build']} does not match {game_build}"
        )
    for chart in charts:
        pdf = chart["pdf"]
        if pack is not None and digest(pack / pdf) != manifest["pdfs"][pdf]:
            raise ValueError(
                f"{pdf} differs from the preview source. Refresh previews from the release PDFs."
            )
        for sample in chart["previews"]:
            key = sample["id"]
            image = manifest["images"][key]
            if image["recipe"] != render_recipe(chart, sample):
                raise ValueError(
                    f"Refresh {key} after editing the crop, source page or render size."
                )
            if digest(PREVIEWS / f"{key}.webp") != image["sha256"]:
                raise ValueError(
                    f"{key}.webp differs from its preview manifest. Refresh previews."
                )
    return manifest


def nav_links(charts, selected, current):
    chart_items = []
    for chart in charts:
        state = ' aria-current="true"' if chart is selected else ""
        target = escape(chart["previews"][0]["page"])
        chart_items.append(
            f'<li><a href="{target}"{state}><strong>{escape(chart["title"])}</strong>'
            f"<small>{escape(chart['summary'])}</small></a></li>"
        )
    plate_nav = ""
    if len(selected["previews"]) > 1:
        items = []
        for sample in selected["previews"]:
            state = ' aria-current="page"' if sample is current else ""
            items.append(
                f'<li><a href="{escape(sample["page"])}"{state}>{escape(sample["label"])}</a></li>'
            )
        plate_nav = (
            '<nav class="plate-nav" aria-label="Sample terminal plates"><ul>'
            + "".join(items)
            + "</ul></nav>"
        )
    return "".join(chart_items), plate_nav


def build(charts, manifest, output, repository):
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repository, flags=re.ASCII):
        raise ValueError("Use OWNER/REPOSITORY for --repository.")
    if output.resolve() == SITE or SITE in output.resolve().parents:
        raise ValueError("Use a build directory outside the site sources.")
    template = Template((SITE / "page.html").read_text(encoding="utf-8"))
    assets = output / "images"
    assets.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(SITE / "style.css", output / "style.css")
    repo = f"https://github.com/{repository}"
    for chart in charts:
        for sample in chart["previews"]:
            image = manifest["images"][sample["id"]]
            name = f"{sample['id']}.webp"
            shutil.copyfile(PREVIEWS / name, assets / name)
            chart_links, plate_links = nav_links(charts, chart, sample)
            page = template.substitute(
                title=escape(chart["title"]),
                caption=escape(sample["caption"]),
                alt=escape(sample["alt"]),
                guide=escape(chart["guide"]),
                repo=repo,
                release=f"{repo}/releases/tag/{manifest['edition']}",
                download=f"{repo}/releases/latest/download/{PACK_NAME}",
                edition=manifest["edition"],
                game_build=manifest["game_build"],
                chart_links=chart_links,
                plate_links=plate_links,
                image=f"images/{name}?v={image['sha256'][:12]}",
                width=image["width"],
                height=image["height"],
                sheet_type="plate" if "bookmark" in sample else "map",
            )
            (output / sample["page"]).write_text(page, encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--refresh-previews", metavar="PDF_DIRECTORY", type=Path)
    group.add_argument("--check-pack", metavar="PDF_DIRECTORY", type=Path)
    parser.add_argument("--edition", help="Chart release tag, e.g. v1.0.0")
    parser.add_argument("--game-build", help="Numeric Steam build ID")
    parser.add_argument("--output", type=Path, default=ROOT / "_site")
    parser.add_argument("--repository", default="RISCfuture/bleakrock-charts")
    args = parser.parse_args()
    charts = json.loads((SITE / "library.json").read_text(encoding="utf-8"))
    try:
        if args.refresh_previews:
            if not args.edition or not args.game_build:
                parser.error("--refresh-previews requires --edition and --game-build")
            refresh_previews(
                charts, args.refresh_previews, args.edition, args.game_build
            )
            verify(charts, args.refresh_previews, args.edition, args.game_build)
            print(f"Refreshed preview images for {args.edition}.")
        else:
            manifest = verify(charts, args.check_pack, args.edition, args.game_build)
            if args.check_pack:
                print(f"Verified all preview sources for {manifest['edition']}.")
            else:
                build(charts, manifest, args.output, args.repository)
                print(f"Built site in {args.output}")
    except (ValueError, OSError, KeyError, ImportError) as exc:
        parser.exit(1, f"{parser.prog}: {exc}\n")


if __name__ == "__main__":
    main()
