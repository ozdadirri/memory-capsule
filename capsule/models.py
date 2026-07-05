from dataclasses import dataclass, field, asdict


@dataclass
class Turn:
    role: str  # "user" | "assistant"
    text: str
    ts: str | None = None


@dataclass
class NormalizedSession:
    session_id: str
    source: str  # "claude" | "codex"
    raw_path: str
    project_hint: str | None = None
    cwd: str | None = None
    git_branch: str | None = None
    title_hint: str | None = None
    started_at: str | None = None
    ended_at: str | None = None
    turns: list[Turn] = field(default_factory=list)

    @property
    def n_user_turns(self) -> int:
        return sum(1 for t in self.turns if t.role == "user")

    @property
    def text_chars(self) -> int:
        return sum(len(t.text) for t in self.turns)

    def to_dict(self) -> dict:
        return asdict(self)
