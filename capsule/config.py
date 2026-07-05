"""Configuration: loaded from capsule.toml (see `capsule init`), env-overridable.

Search order for the config file:
  1. CAPSULE_CONFIG env var
  2. ./capsule.toml (project root)
  3. built-in defaults (Claude Code + Codex enabled, standard paths)
"""
import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent

DEFAULT_CONFIG_TOML = """\
# Memory Capsule configuration.

[sources.claude]            # Claude Code sessions
enabled = true
path = "~/.claude/projects"

[sources.codex]             # Codex sessions
enabled = true
path = "~/.codex/sessions"

# Any number of extra document folders (local dirs, synced Google Drive, notes...).
# Each matching file becomes one document in memory.
# [[sources.custom]]
# name = "gdrive-notes"
# enabled = true
# path = "~/Library/CloudStorage/GoogleDrive-you@gmail.com/My Drive/notes"
# include = ["*.md", "*.txt"]
# max_kb = 1024             # skip files larger than this

[models]                    # every pipeline role is switchable independently
provider = "ollama"
base_url = "http://localhost:11434"
map = "qwen3.5:9b"          # chunk-level summaries (fast, bulk)
reduce = "qwen3.6:27b"      # session cards + project digests (quality)
extract = "qwen3.6:27b"     # entity/relation extraction (quality)
embed = "nomic-embed-text"  # vectors for Neo4j vector index

[storage]
data_dir = "data"           # relative paths resolve against the project root

[neo4j]
uri = "bolt://localhost:7687"
user = "neo4j"
password = ""               # leave empty and set NEO4J_PASSWORD instead
"""


def _expand(p: str | Path) -> Path:
    path = Path(p).expanduser()
    return path if path.is_absolute() else PROJECT_ROOT / path


@dataclass
class SourceSpec:
    enabled: bool = True
    path: Path = Path()


@dataclass
class CustomSource:
    name: str
    path: Path
    enabled: bool = True
    include: list[str] = field(default_factory=lambda: ["*.md", "*.txt"])
    max_kb: int = 1024


@dataclass
class ModelsConfig:
    provider: str = "ollama"
    base_url: str = "http://localhost:11434"
    map: str = "qwen3.5:9b"
    reduce: str = "qwen3.6:27b"
    extract: str = "qwen3.6:27b"
    embed: str = "nomic-embed-text"


@dataclass
class Neo4jConfig:
    uri: str = "bolt://localhost:7687"
    user: str = "neo4j"
    password: str = ""

    def resolved_password(self) -> str:
        return os.environ.get("NEO4J_PASSWORD") or self.password


@dataclass
class Config:
    claude: SourceSpec = field(
        default_factory=lambda: SourceSpec(True, Path.home() / ".claude" / "projects")
    )
    codex: SourceSpec = field(
        default_factory=lambda: SourceSpec(True, Path.home() / ".codex" / "sessions")
    )
    custom_sources: list[CustomSource] = field(default_factory=list)
    models: ModelsConfig = field(default_factory=ModelsConfig)
    neo4j: Neo4jConfig = field(default_factory=Neo4jConfig)
    data_dir: Path = field(default_factory=lambda: PROJECT_ROOT / "data")
    config_path: Path | None = None

    @property
    def db_path(self) -> Path:
        return self.data_dir / "capsule.db"

    @property
    def normalized_dir(self) -> Path:
        return self.data_dir / "normalized"

    @property
    def cards_dir(self) -> Path:
        return self.data_dir / "cards"

    def ensure_dirs(self) -> None:
        for d in (self.data_dir, self.normalized_dir, self.cards_dir):
            d.mkdir(parents=True, exist_ok=True)

    @classmethod
    def default_config_file(cls) -> Path:
        if "CAPSULE_CONFIG" in os.environ:
            return Path(os.environ["CAPSULE_CONFIG"]).expanduser()
        return PROJECT_ROOT / "capsule.toml"

    @classmethod
    def load(cls, path: Path | None = None) -> "Config":
        cfg_file = path or cls.default_config_file()
        if not cfg_file.is_file():
            return cls()

        with open(cfg_file, "rb") as f:
            raw = tomllib.load(f)

        cfg = cls(config_path=cfg_file)
        sources = raw.get("sources", {})
        for name in ("claude", "codex"):
            if name in sources:
                spec = sources[name]
                default = getattr(cfg, name)
                setattr(cfg, name, SourceSpec(
                    enabled=spec.get("enabled", True),
                    path=_expand(spec.get("path", default.path)),
                ))
        for spec in sources.get("custom", []):
            if "name" not in spec or "path" not in spec:
                raise ValueError("custom source needs both 'name' and 'path'")
            cfg.custom_sources.append(CustomSource(
                name=spec["name"],
                path=_expand(spec["path"]),
                enabled=spec.get("enabled", True),
                include=spec.get("include", ["*.md", "*.txt"]),
                max_kb=spec.get("max_kb", 1024),
            ))

        m = raw.get("models", {})
        cfg.models = ModelsConfig(
            provider=m.get("provider", cfg.models.provider),
            base_url=m.get("base_url", cfg.models.base_url),
            map=m.get("map", cfg.models.map),
            reduce=m.get("reduce", cfg.models.reduce),
            extract=m.get("extract", cfg.models.extract),
            embed=m.get("embed", cfg.models.embed),
        )

        n = raw.get("neo4j", {})
        cfg.neo4j = Neo4jConfig(
            uri=n.get("uri", cfg.neo4j.uri),
            user=n.get("user", cfg.neo4j.user),
            password=n.get("password", ""),
        )

        storage = raw.get("storage", {})
        if "data_dir" in storage:
            cfg.data_dir = _expand(storage["data_dir"])
        return cfg
