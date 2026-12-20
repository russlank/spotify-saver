"""Application configuration module for environment settings and validation.

This module handles loading environment variables from .env files and provides
configuration settings for the SpotifySaver application.
"""

import os
from pathlib import Path
from dotenv import load_dotenv


def load_config():
    """Load configuration from ~/.spotify-saver/.env file with fallback."""
    # Primary: Load from ~/.spotify-saver/.env (created by init command)
    config_dir = Path.home() / ".spotify-saver"
    env_file = config_dir / ".env"

    if env_file.exists():
        load_dotenv(env_file)
    else:
        # Fallback: Load from project root .env (backward compatibility)
        env_path = Path(__file__).resolve().parents[2] / ".env"
        load_dotenv(env_path)


# Load configuration when module is imported
load_config()


class Config:
    """Configuration class for managing application settings.

    This class loads and manages configuration settings from environment variables,
    including Spotify API credentials, logging levels, and YouTube download settings.

    Attributes:
        SPOTIFY_CLIENT_ID: Spotify API client ID from environment
        SPOTIFY_CLIENT_SECRET: Spotify API client secret from environment
        SPOTIFY_REDIRECT_URI: OAuth redirect URI for Spotify authentication
        LOG_LEVEL: Application logging level (default: 'info')
        YTDLP_COOKIES_PATH: Path to YouTube Music cookies file for age-restricted content
    """

    SPOTIFY_CLIENT_ID = os.getenv("SPOTIFY_CLIENT_ID")
    SPOTIFY_CLIENT_SECRET = os.getenv("SPOTIFY_CLIENT_SECRET")
    SPOTIFY_REDIRECT_URI = os.getenv(
        "SPOTIFY_REDIRECT_URI", "http://localhost:8888/callback"
    )

    # Logger configuration
    LOG_LEVEL = os.getenv("LOG_LEVEL", "info").lower()

    # YouTube cookies file for bypassing age restrictions
    YTDLP_COOKIES_PATH = os.getenv("YTDLP_COOKIES_PATH", None)

    # Default output directory
    OUTPUT_DIR = os.getenv("SPOTIFYSAVER_OUTPUT_DIR", "Music")

    # Downloader configuration
    DOWNLOAD_TIMEOUT = os.getenv("DOWNLOAD_TIMEOUT", 10)

    # Best effort matching: when a track is not found on YouTube Music with the
    # regular strategies, also try looser matching (artist names across
    # Cyrillic/Latin spellings, titles without "(Remastered)"-style extras),
    # a search without the album name and, as a last resort, plain YouTube
    # videos. Finds more tracks at the cost of an occasional wrong match.
    BEST_EFFORT_MATCHING = os.getenv(
        "SPOTIFYSAVER_BEST_EFFORT_MATCHING", "false"
    ).strip().lower() in {"1", "true", "yes", "on"}

    # Sanitize folder and file names so they are valid on Windows too: replace
    # < > : " / \ | ? * with "_" and long dashes with "-". When disabled, only
    # characters no filesystem accepts ("/" and NUL) are replaced, keeping
    # names such as 'Song "Title"' as they are.
    SANITIZE_NAMES = os.getenv(
        "SPOTIFYSAVER_SANITIZE_NAMES", "true"
    ).strip().lower() not in {"0", "false", "no", "off"}

    @classmethod
    def validate(cls):
        """Validate that critical environment variables are configured.

        Raises:
            ValueError: If required Spotify API credentials are missing
        """
        if not cls.SPOTIFY_CLIENT_ID or not cls.SPOTIFY_CLIENT_SECRET:
            raise ValueError("Spotify API credentials missing in .env file")
