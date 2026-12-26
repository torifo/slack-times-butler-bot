from dataclasses import dataclass, field


@dataclass(slots=True)
class DigestResult:
    period_label: str
    headline: str
    items: list[str] = field(default_factory=list)
