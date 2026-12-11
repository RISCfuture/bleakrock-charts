"""Command-line interface for Bleakrock simulator charts."""

import argparse
import struct
from pathlib import Path

from bleakrock_charts.edition import ChartEdition
from bleakrock_charts.game.paths import BUILD_ENV


def _build_option(parser):
    parser.add_argument(
        "--build",
        help="Steam build ID of the installed game, when its Steam app manifest "
        f"cannot be found (also read from ${BUILD_ENV})",
    )


def _edition_options(parser):
    parser.add_argument(
        "--edition",
        metavar="vX.Y.Z",
        help="release tag printed on every chart as its revision (requires --effective; "
        "without both, the charts are marked PREVIEW)",
    )
    parser.add_argument(
        "--effective",
        metavar="YYYY-MM-DD",
        help="effective date printed on every chart: the UTC date the GitHub release "
        "will be published (requires --edition)",
    )


def _enroute_options(parser):
    g = parser.add_mutually_exclusive_group()
    g.add_argument(
        "--game",
        type=Path,
        help="Steam install directory, or the game's Unity _Data directory",
    )
    g.add_argument(
        "--from-cache",
        type=Path,
        help="render from an existing extracted data.json, island.png and terrain.npz",
    )
    parser.add_argument(
        "--cache",
        type=Path,
        default=Path(".deadstick-cache"),
        help="directory for reusable extracted assets",
    )
    parser.add_argument(
        "--out", type=Path, default=Path("charts"), help="output directory"
    )
    _build_option(parser)
    _edition_options(parser)
    parser.add_argument("--chart", choices=["both", "vfr", "ifr"], default="both")
    parser.add_argument(
        "--terminal-procedures",
        type=Path,
        help="Terminal generator's JSON register for IFR airport coloring",
    )
    parser.add_argument(
        "--source-only",
        action="store_true",
        help="omit the chart-authored airways, Class E areas and fictional geographic names",
    )
    parser.add_argument(
        "--dpi",
        type=int,
        default=160,
        help="terrain raster resolution at full print size (72–300; labels remain vector)",
    )
    parser.add_argument(
        "--terrain-step",
        type=int,
        choices=[2, 4, 8, 16],
        default=4,
        help="read every Nth 4-metre terrain sample when extracting",
    )


def _terminal_options(parser):
    parser.add_argument(
        "--game",
        type=Path,
        help="Deadstick Steam install for scene geometry and terrain",
    )
    parser.add_argument(
        "--from-cache", type=Path, help="Reuse an enroute extraction directory"
    )
    parser.add_argument("--cache", type=Path, default=Path(".deadstick-cache"))
    parser.add_argument(
        "--ground",
        type=Path,
        help="Reuse a bleakrock-charts survey JSON in place of a new scene survey",
    )
    parser.add_argument(
        "--airspace",
        type=Path,
        help="Use the enroute generator's Bleakrock-airspace.json",
    )
    parser.add_argument("--out", type=Path, default=Path("charts"))
    _build_option(parser)
    _edition_options(parser)


def _survey_options(parser):
    parser.add_argument("--game", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    _build_option(parser)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="bleakrock-charts", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    _enroute_options(
        commands.add_parser("enroute", help="Generate sectional and low enroute charts")
    )
    _terminal_options(
        commands.add_parser(
            "terminal", help="Generate the terminal chart book and procedure register"
        )
    )
    _survey_options(
        commands.add_parser(
            "survey", help="Extract reusable airport geometry and obstruction data"
        )
    )
    args = parser.parse_args(argv)
    if args.command == "enroute" and not 72 <= args.dpi <= 300:
        parser.error("--dpi must be 72–300")
    if args.command in ("enroute", "terminal"):
        try:
            # The build is not known until extraction; check the options first.
            ChartEdition.create(args.edition, args.effective, "0")
        except ValueError as exc:
            parser.error(f"{exc} Use --edition vX.Y.Z --effective YYYY-MM-DD.")

    try:
        if args.command == "enroute":
            from bleakrock_charts.enroute.generate import run
        elif args.command == "terminal":
            from bleakrock_charts.terminal.generate import run
        else:
            from bleakrock_charts.game.ground import run
        run(args)
    except (OSError, ValueError, KeyError, EOFError, struct.error) as exc:
        parser.exit(1, f"Chart generation failed: {exc}\n")
