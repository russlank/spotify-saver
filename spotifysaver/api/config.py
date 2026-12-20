"""API Configuration Settings"""

import os
import re
from typing import List, Optional


class APIConfig:
    """Configuration settings for the FastAPI application."""

    # CORS settings
    ALLOWED_ORIGINS: List[str] = ["*"]

    # API settings
    DEFAULT_OUTPUT_DIR: str = "Music"
    MAX_CONCURRENT_DOWNLOADS: int = 3

    # File settings
    ALLOWED_FORMATS: List[str] = ["m4a", "mp3"]
    DEFAULT_FORMAT: str = "m4a"

    # Service settings
    API_PORT: int = 8000
    API_HOST: str = "0.0.0.0"
    LOG_LEVEL: str = "info"

    @classmethod
    def get_output_dir(cls) -> str:
        """Get the output directory from environment or default."""
        return os.getenv("SPOTIFYSAVER_OUTPUT_DIR", cls.DEFAULT_OUTPUT_DIR)

    @classmethod
    def get_best_effort_matching(cls) -> bool:
        """Default for best effort matching, from SPOTIFYSAVER_BEST_EFFORT_MATCHING."""
        value = os.getenv("SPOTIFYSAVER_BEST_EFFORT_MATCHING", "false")
        return value.strip().lower() in {"1", "true", "yes", "on"}

    @classmethod
    def get_sanitize_names(cls) -> bool:
        """Default for name sanitizing, from SPOTIFYSAVER_SANITIZE_NAMES (on unless disabled)."""
        value = os.getenv("SPOTIFYSAVER_SANITIZE_NAMES", "true")
        return value.strip().lower() not in {"0", "false", "no", "off"}

    @classmethod
    def _extract_format_from_ytdlp(cls, ytdlp_format: str) -> Optional[str]:
        """Extract app output format from a yt-dlp format expression."""
        if not ytdlp_format:
            return None

        value = ytdlp_format.strip().lower()
        if value in cls.ALLOWED_FORMATS:
            return value

        ext_match = re.search(r"ext\s*=\s*(m4a|mp3)", value)
        if ext_match:
            return ext_match.group(1)

        return None

    @classmethod
    def get_default_format(cls) -> str:
        """Get default output format from env with safe fallbacks.

        Priority:
        1) SPOTIFYSAVER_DEFAULT_FORMAT (new explicit setting)
        2) YTDLP_FORMAT (compatibility with existing docker setups)
        3) APIConfig.DEFAULT_FORMAT
        """
        explicit_format = os.getenv("SPOTIFYSAVER_DEFAULT_FORMAT")
        if explicit_format:
            explicit = explicit_format.strip().lower()
            if explicit in cls.ALLOWED_FORMATS:
                return explicit

        ytdlp_format = os.getenv("YTDLP_FORMAT", "")
        parsed = cls._extract_format_from_ytdlp(ytdlp_format)
        if parsed in cls.ALLOWED_FORMATS:
            return parsed

        return cls.DEFAULT_FORMAT
