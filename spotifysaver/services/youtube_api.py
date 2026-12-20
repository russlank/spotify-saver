"""YouTube Music Searcher Service"""

from functools import lru_cache
from typing import List, Dict, Optional, Tuple

from ytmusicapi import YTMusic

from spotifysaver.config import Config
from spotifysaver.models.track import Track
from spotifysaver.spotlog import get_logger
from spotifysaver.services.score_match_calculator import ScoreMatchCalculator
from spotifysaver.services.text_matching import search_title
from spotifysaver.services.errors.errors import (
    YouTubeAPIError,
    AlbumNotFoundError,
    InvalidResultError,
)


class YoutubeMusicSearcher:
    """YouTube Music search service for finding tracks.
    
    This class provides functionality to search for tracks on YouTube Music
    using various strategies and scoring algorithms to find the best matches
    for Spotify tracks.
    
    Attributes:
        ytmusic: YTMusic API client instance
        max_retries: Maximum number of retry attempts for failed searches
    """
    
    # Max duration difference (seconds) accepted for plain video results
    VIDEO_MAX_DURATION_DIFF = 5

    def __init__(self, best_effort: Optional[bool] = None):
        """Initialize the YouTube Music searcher.

        Sets up the YTMusic client and configures retry behavior.

        Args:
            best_effort: Enable best effort matching (looser name matching, a
                search without the album name and a plain video fallback) to
                find more tracks. Defaults to the SPOTIFYSAVER_BEST_EFFORT_MATCHING setting.
        """
        self.best_effort = (
            Config.BEST_EFFORT_MATCHING if best_effort is None else best_effort
        )
        self.ytmusic = YTMusic()
        self.scorer = ScoreMatchCalculator(best_effort=self.best_effort)
        self.max_retries = 3
        self.logger = get_logger(f"{self.__class__.__name__}")

    @staticmethod
    def _similar(a: str, b: str) -> float:
        """Calculate similarity between strings (0-1) using SequenceMatcher.
        
        Args:
            a: First string to compare
            b: Second string to compare
            
        Returns:
            float: Similarity ratio between 0.0 and 1.0
        """
        from difflib import SequenceMatcher

        return SequenceMatcher(None, a, b).ratio()

    @staticmethod
    def _normalize(text: str) -> str:
        """Consistent text normalization for comparison.
        
        Removes common words and characters that might interfere with matching.
        
        Args:
            text: Text to normalize
            
        Returns:
            str: Normalized text string
        """
        text = (
            text.lower()
            .replace("official", "")
            .replace("video", "")
            .translate(str.maketrans("", "", "()[]-"))
        )
        return " ".join([w for w in text.split() if w not in {"lyrics", "audio"}])

    def _query(self, track: Track, with_album: bool = True) -> str:
        """Build a search query from the artist, the title and optionally the album.

        In best effort mode, extras such as "(Remastered)" are cut from the
        title and album; otherwise the original query format is used.
        """
        if not self.best_effort:
            return self._normalize(f"{track.artists[0]} {track.name} {track.album_name}")
        parts = [track.artists[0] if track.artists else "", search_title(track.name)]
        if with_album and track.album_name:
            parts.append(search_title(track.album_name))
        return " ".join(p for p in parts if p)

    def _search_with_fallback(self, track: Track) -> Optional[str]:
        """Prioritized search strategy with multiple fallback methods.

        Tries different search strategies, from the most to the least precise,
        until a match is found. Best effort mode adds a search without the
        album name and a final search of plain YouTube videos. A strategy that finds nothing (or fails to find
        the album) does not stop the remaining strategies.

        Args:
            track: Track object to search for

        Returns:
            str: YouTube Music URL if found, None otherwise
        """
        if self.best_effort:
            search_strategies = [
                self._search_exact_match,
                self._search_without_album,
                self._search_album_context,
                self._search_fuzzy_match,
                self._search_videos,
            ]
        else:
            search_strategies = [
                self._search_exact_match,
                self._search_album_context,
                self._search_fuzzy_match,
            ]

        for strategy in search_strategies:
            try:
                url = strategy(track)
            except (AlbumNotFoundError, InvalidResultError) as e:
                self.logger.debug(f"{strategy.__name__} failed for {track.name}: {e}")
                continue
            if url:
                self.logger.info(
                    f"Found track: {track.name} by {track.artists[0]} using {strategy.__name__}"
                )
                return url
        self.logger.warning(f"No results found for {track.name} by {track.artists[0]}")
        return None

    def _search_exact_match(self, track: Track) -> Optional[str]:
        """Exact search with song filter (artist, title and album).

        Args:
            track: Track object to search for

        Returns:
            str: YouTube Music URL if found, None otherwise
        """
        results = self.ytmusic.search(
            query=self._query(track),
            filter="songs",
            limit=5,
            ignore_spelling=True
        )
        self.logger.debug(f"Exact match search results: {results}")
        return self._process_results(results, track, strict=True)

    def _search_without_album(self, track: Track) -> Optional[str]:
        """Song search with only artist and title.

        Soundtracks and compilations often have a different album name on
        YouTube Music, which makes the album part of the query a hindrance.

        Args:
            track: Track object to search for

        Returns:
            str: YouTube Music URL if found, None otherwise
        """
        results = self.ytmusic.search(
            query=self._query(track, with_album=False),
            filter="songs",
            limit=10,
            ignore_spelling=True
        )
        return self._process_results(results, track, strict=False)

    def _search_album_context(self, track: Track) -> Optional[str]:
        """Search for the album and match the track inside its track list.

        Args:
            track: Track object to search for

        Returns:
            str: YouTube Music URL if found, None otherwise

        Raises:
            AlbumNotFoundError: If the album cannot be found
            InvalidResultError: If the API returns invalid data
        """
        try:
            if self.best_effort:
                album_query = " ".join(
                    p for p in (
                        track.artists[0] if track.artists else "",
                        search_title(track.album_name or ""),
                    ) if p
                )
            else:
                album_query = self._query(track)
            album_results = self.ytmusic.search(
                query=album_query,
                filter="albums",
                limit=1
            )

            if not album_results:
                raise AlbumNotFoundError(f"Album '{track.album_name}' not found")

            if (
                not isinstance(album_results[0], dict)
                or "browseId" not in album_results[0]
            ):
                raise InvalidResultError("Invalid album search result format")

            album_tracks = self.ytmusic.get_album(album_results[0]["browseId"]).get(
                "tracks", []
            )

            if not album_tracks:
                raise AlbumNotFoundError(
                    f"No tracks found in album '{track.album_name}'"
                )

            return self._process_results(album_tracks, track, strict=False)

        except YouTubeAPIError:
            raise
        except Exception as e:
            raise InvalidResultError(f"Unexpected error in album search: {str(e)}")

    def _search_fuzzy_match(self, track: Track) -> Optional[str]:
        """More flexible song search that allows spelling corrections.

        Args:
            track: Track object to search for

        Returns:
            str: YouTube Music URL if found, None otherwise
        """
        results = self.ytmusic.search(
            query=self._query(track, with_album=False),
            filter="songs",
            limit=10,
            ignore_spelling=False,  # Allow spelling corrections
        )
        return self._process_results(results, track, strict=False)

    def _search_videos(self, track: Track) -> Optional[str]:
        """Last resort: search regular YouTube videos (user uploads, clips).

        Many recordings, e.g. folk songs or soundtracks, only exist as plain
        videos. Since those carry less metadata, a result must also be within
        a few seconds of the Spotify track's duration to be accepted.

        Args:
            track: Track object to search for

        Returns:
            str: YouTube Music URL if found, None otherwise
        """
        results = self.ytmusic.search(
            query=self._query(track, with_album=False),
            filter="videos",
            limit=10,
        )
        return self._process_results(
            results, track, strict=False, max_duration_diff=self.VIDEO_MAX_DURATION_DIFF
        )

    def _process_results(
        self,
        results: List[Dict],
        track: Track,
        strict: bool,
        max_duration_diff: Optional[int] = None,
    ) -> Optional[str]:
        """Evaluate and select the best result.

        Args:
            results: List of search results from YouTube Music
            track: Original track to match against
            strict: Whether to use strict matching criteria
            max_duration_diff: Optional maximum duration difference in seconds

        Returns:
            str: YouTube Music URL of the best match, None if no valid matches
        """
        if not results:
            self.logger.debug(f"No results found for {track.name} by {track.artists[0]}")
            return None

        scored_results = []
        for result in results:
            if not isinstance(result, dict) or not result.get("videoId"):
                continue
            score = self.scorer._calculate_match_score(
                result, track, strict, max_duration_diff=max_duration_diff
            )
            self.logger.debug(f"Score for {result.get('title', 'Unknown')} is {score}")
            if score > 0:
                scored_results.append((score, result))

        if not scored_results:
            self.logger.debug(f"No valid matches found for {track.name} by {track.artists[0]}")
            return None

        scored_results.sort(reverse=True, key=lambda x: x[0])
        best_match = scored_results[0][1]
        self.logger.info(
            f"Best match for {track.name} by {track.artists[0]}: {best_match.get('title', 'Unknown')} with score {scored_results[0][0]}"
        )
        return f"https://music.youtube.com/watch?v={best_match['videoId']}"

    def search_raw(self, track: Track) -> List[Dict]:
        """Return raw YouTube Music search results for a given track."""
        return self.ytmusic.search(self._query(track), filter="songs")

    @lru_cache(maxsize=100)
    def search_track(self, track: Track) -> Optional[str]:
        """Search for a track with elegant error handling.
        
        Main entry point for track searching with retry logic and caching.
        
        Args:
            track: Track object to search for
            
        Returns:
            str: YouTube Music URL if found, None if not found after all attempts
        """
        last_error = None

        for attempt in range(1, self.max_retries + 1):
            try:
                return self._search_with_fallback(track)

            except AlbumNotFoundError as e:
                self.logger.warning(f"Attempt {attempt}: {str(e)}")
                last_error = e
            except InvalidResultError as e:
                self.logger.error(f"Attempt {attempt}: Invalid API response - {str(e)}")
                last_error = e
            except Exception as e:
                self.logger.error(f"Attempt {attempt}: Unexpected error - {str(e)}")
                last_error = e

        self.logger.error(f"All attempts failed for '{track.name}'")
        if last_error:
            self.logger.info(f"Last error details: {str(last_error)}")
        return None
