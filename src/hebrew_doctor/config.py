"""All the server's settings in one place, read from the environment and from a .env file.

Precedence: a real environment variable (for example from claude_desktop_config.json)
wins over the .env file, which wins over the defaults below. Every variable starts with
HEBREW_DOCTOR_, for example HEBREW_DOCTOR_ALLOWED_DIRS.

A future secret (an API key, for example) belongs in a SecretStr field: it is never
printed, logged, written to the journal or returned in a response.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Final

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

ENV_PREFIX: Final = "HEBREW_DOCTOR_"
# The project root (next to pyproject.toml), not the current folder: Claude Desktop
# starts the server from a folder of its own choosing.
ENV_FILE: Path = Path(__file__).resolve().parents[2] / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix=ENV_PREFIX,
        env_file_encoding="utf-8",
        extra="ignore",
        validate_default=True,
    )

    allowed_dirs: Annotated[list[Path], NoDecode] = Field(
        default_factory=list, description="Folders the server may touch, separated by ';'."
    )
    data_dir: Path | None = Field(None, description="Journal and backups. Empty: %LOCALAPPDATA%\\hebrew-doctor.")

    max_items: int = Field(50, ge=1, le=500, description="Items shown in each list of an answer.")
    max_field_chars: int = Field(1000, ge=50, description="Longest single string in an answer.")
    max_text_chars: int = Field(20_000, ge=100, description="Longest 'text' returned by fix_layout / fix_reversed.")
    max_output_bytes: int = Field(65_536, ge=4096, description="Largest whole answer, as UTF-8 JSON.")
    max_file_size_mb: int = Field(50, ge=1, description="Text files larger than this are skipped.")
    max_extract_gb: int = Field(2, ge=1, description="Largest ZIP content that may be extracted.")

    tool_timeout: float = Field(120, gt=0, description="Seconds a tool may run before it stops.")
    extract_timeout: float = Field(600, gt=0, description="Seconds for extract_zip_hebrew and restore_names_from_zip.")
    command_timeout: float = Field(30, gt=0, description="Seconds an external command may run.")
    max_workers: int = Field(4, ge=1, le=32, description="Worker threads for blocking work.")

    @field_validator("allowed_dirs", mode="before")
    @classmethod
    def _split_dirs(cls, value: Any) -> Any:
        """'D:\\a; "D:\\b"' -> [Path('D:\\a'), Path('D:\\b')], resolved."""
        if isinstance(value, str):
            parts = (p.strip().strip('"').strip() for p in value.split(";"))
            return [Path(p).expanduser().resolve() for p in parts if p]
        if isinstance(value, list):
            return [Path(p).expanduser().resolve() for p in value]
        return value

    @field_validator("data_dir", mode="before")
    @classmethod
    def _empty_is_none(cls, value: Any) -> Any:
        if isinstance(value, str) and not value.strip().strip('"'):
            return None
        return value.strip().strip('"') if isinstance(value, str) else value

    @property
    def resolved_data_dir(self) -> Path:
        """data_dir, or the per-user default: %LOCALAPPDATA%\\hebrew-doctor (~/.hebrew-doctor off Windows)."""
        if self.data_dir is not None:
            return self.data_dir
        local = os.environ.get("LOCALAPPDATA")
        return Path(local) / "hebrew-doctor" if local else Path.home() / ".hebrew-doctor"

    @property
    def max_file_size(self) -> int:
        return self.max_file_size_mb * 1024 * 1024

    @property
    def max_extract(self) -> int:
        return self.max_extract_gb * 1024**3


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """The settings, read once. Tests call get_settings.cache_clear() to read them again."""
    return Settings(_env_file=ENV_FILE if ENV_FILE.is_file() else None)
