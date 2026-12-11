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

    def as_json(self):
        return {
            "revision": self.revision,
            "effective": self.effective.isoformat() if self.effective else None,
            "build": self.build,
        }
