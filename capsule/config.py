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


def _load_dotenv(path: Path = PROJECT_ROOT / ".env") -> None:
    """Populate os.environ from a .env file, without overriding vars already set."""
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


_load_dotenv()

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
    api_key: str = ""

    def resolved_api_key(self) -> str:
        return os.environ.get("LLM_API_KEY") or self.api_key

    def apply_env(self) -> None:
        """Env vars (from .env / shell) override capsule.toml for the shared LLM."""
        self.base_url = os.environ.get("LLM_API_URL", self.base_url)
        model = os.environ.get("LLM_MODEL")
        if model:
            self.map = model
            self.reduce = model
            self.extract = model
        self.embed = os.environ.get("EMBED_MODEL", self.embed)


@dataclass
class Neo4jConfig:
    uri: str = "bolt://localhost:7687"
    user: str = "neo4j"
    password: str = ""

    def resolved_password(self) -> str:
        return os.environ.get("NEO4J_PASSWORD") or self.password

    def apply_env(self) -> None:
        uri = os.environ.get("NEO4J_URL", self.uri)
        if uri.startswith("http://"):
            uri = "bolt://" + uri[len("http://"):]
        elif uri.startswith("https://"):
            uri = "bolt+s://" + uri[len("https://"):]
        self.uri = uri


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
            cfg = cls()
            cfg.models.apply_env()
            cfg.neo4j.apply_env()
            return cfg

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
        cfg.models.apply_env()

        n = raw.get("neo4j", {})
        cfg.neo4j = Neo4jConfig(
            uri=n.get("uri", cfg.neo4j.uri),
            user=n.get("user", cfg.neo4j.user),
            password=n.get("password", ""),
        )
        cfg.neo4j.apply_env()

        storage = raw.get("storage", {})
        if "data_dir" in storage:
            cfg.data_dir = _expand(storage["data_dir"])
        return cfg
