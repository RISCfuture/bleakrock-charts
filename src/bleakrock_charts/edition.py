"""Chart edition identity printed on every sheet and plate.

An edition is the release revision (the GitHub release tag without its
leading "v"), the effective date (the date that release is published) and
the Steam build of Deadstick the charts were generated from.
"""

import datetime as dt
import re
from dataclasses import dataclass

MONTHS = "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split()
REVISION = re.compile(r"v?(\d+\.\d+\.\d+)")
# The printed line, read back from PDF text with any run of whitespace.
PRINTED = re.compile(
    r"(?:REV\s+(?P<revision>\d+\.\d+\.\d+)|(?P<preview>PREVIEW))\s+"
    r"(?:EFF\s+(?P<day>\d\d)\s+(?P<month>[A-Z]{3})\s+(?P<year>\d\d)"
    r"|(?P<draft>NOT\s+FOR\s+RELEASE))\s+BUILD\s+(?P<build>\d+)\b"
)


@dataclass(frozen=True)
class ChartEdition:
    revision: str | None
    effective: dt.date | None
    build: str

    @classmethod
    def create(cls, revision, effective, build):
        """Validate CLI values. Without a revision the charts are a preview."""
        if revision is not None:
            m = REVISION.fullmatch(revision.strip())
            if not m:
                raise ValueError(f"Edition revision must be vX.Y.Z, not {revision!r}.")
            revision = m.group(1)
        if isinstance(effective, str):
            try:
                effective = dt.date.fromisoformat(effective)
            except ValueError:
                raise ValueError(
                    f"Effective date must be YYYY-MM-DD, not {effective!r}."
                ) from None
        if (revision is None) != (effective is None):
            raise ValueError("Give both an edition revision and an effective date.")
        return cls(revision, effective, str(build))

    @classmethod
    def from_args(cls, args, build):
        """The edition named by the generator's --edition and --effective options."""
        return cls.create(
            getattr(args, "edition", None), getattr(args, "effective", None), build
        )

    @classmethod
    def from_json(cls, record):
        """Inverse of as_json, as written to the generators' JSON outputs."""
        return cls.create(record["revision"], record["effective"], record["build"])

    @property
    def published(self):
        return self.revision is not None

    @property
    def tag(self):
        return f"v{self.revision}" if self.revision else None

    def date_text(self):
        """Jeppesen-style day month year, e.g. 15 DEC 26."""
        d = self.effective
        return f"{d.day:02d} {MONTHS[d.month - 1]} {d.year % 100:02d}" if d else None

    def revision_text(self):
        return f"REV {self.revision}" if self.revision else "PREVIEW"

    def effective_text(self):
        return f"EFF {self.date_text()}" if self.effective else "NOT FOR RELEASE"

    def build_text(self):
        return f"BUILD {self.build}"

    def line(self):
        """One-line identity: REV 1.4.0  EFF 15 DEC 26  BUILD 27120041."""
        return "  ".join(
            (self.revision_text(), self.effective_text(), self.build_text())
        )

    def register_text(self):
        """Markdown register header line carrying the printed edition line."""
        return f"Chart edition {self.line()}."

    def as_json(self):
        return {
            "revision": self.revision,
            "effective": self.effective.isoformat() if self.effective else None,
            "build": self.build,
        }


def parse_date_text(text):
    """Inverse of ChartEdition.date_text: 15 DEC 26 is 2026-12-15."""
    day, month, year = text.split()
    if month not in MONTHS or len(year) != 2:
        raise ValueError(f"Unrecognized chart date {text!r}.")
    return dt.date(2000 + int(year), MONTHS.index(month) + 1, int(day))


def printed_editions(text):
    """Every edition line printed in a page's extracted text, in order."""
    found = []
    for m in PRINTED.finditer(text):
        if (m["preview"] is None) != (m["draft"] is None):
            raise ValueError(f"Inconsistent edition line {' '.join(m[0].split())!r}.")
        effective = None
        if m["day"]:
            effective = parse_date_text(f"{m['day']} {m['month']} {m['year']}")
        found.append(ChartEdition.create(m["revision"], effective, m["build"]))
    return found
