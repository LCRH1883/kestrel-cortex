"""Text blocks and errors shared by readers, without database models or converters."""

from dataclasses import dataclass, field


class StepFailed(Exception):
    def __init__(self, step: str, message: str, needs_review: bool = False):
        super().__init__(message)
        self.step = step
        self.needs_review = needs_review


@dataclass
class SectionText:
    """One section block (HTML/Markdown/DOCX): offsets are code points into `text`."""

    key: str
    type: str
    text: str
    heading_path: list[str] = field(default_factory=list)
    line_start: int | None = None
    line_end: int | None = None
    page_hint: int | None = None
    origin: str = "embedded"
    geometry: dict = field(default_factory=dict)
