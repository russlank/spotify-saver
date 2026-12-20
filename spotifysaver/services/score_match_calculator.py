from typing import Dict, List, Optional, Union
from spotifysaver.models.track import Track
from spotifysaver.spotlog import get_logger
from spotifysaver.services.text_matching import (
    best_title_similarity,
    fold,
    names_match,
    similarity,
    strip_extras,
)

class ScoreMatchCalculator:
    """
    Service to calculate match scores between YouTube Music results and Spotify tracks.

    With ``best_effort`` enabled, artist, title and album names are compared
    loosely (Cyrillic/Latin spellings, "ё"/"е", small spelling differences,
    "(Remastered)"-style extras, "Artist - Song" video titles). Otherwise names
    are compared as before: lowercased, exact artist names.
    """
    def __init__(self, best_effort: bool = False):
        self.best_effort = best_effort
        self.logger = get_logger(f"{self.__class__.__name__}")

    def _similar(self, a: str, b: str) -> float:
        """Calculate similarity between strings (0-1) using SequenceMatcher.
        
        Args:
            a: First string to compare
            b: Second string to compare
            
        Returns:
            float: Similarity ratio between 0.0 and 1.0
        """
        from difflib import SequenceMatcher

        return SequenceMatcher(None, a, b).ratio()
    
    def _normalize(self, text: str) -> str:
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
    
    def _score_duration(self, yt_duration: int, sp_duration: int) -> float:
        """
        Score based on duration difference.

        Args:
            yt_duration (int): YouTube Music duration in seconds
            sp_duration (int): Spotify track duration in seconds
            
        Returns:
            float: Duration score (0.0 to 0.3)
        """
        diff = abs(yt_duration - sp_duration)
        return 1 if diff <= 2 else max(0, 1 - (diff / 5)) * 0.3

    def _score_artist_overlap(
        self, yt_artists_raw: List[Dict], sp_artists: List[str], yt_title: str = ""
    ) -> float:
        """
        Score based on artist name overlap.

        Names are compared loosely: case, Cyrillic/Latin script, "ё"/"е" and
        small spelling differences are ignored. For uploads whose artist field
        is a channel name, the main artist also counts if it appears in the title.

        Args:
            yt_artists_raw (List[Dict]): YouTube Music artist data
            sp_artists (List[str]): Spotify track artist names
            yt_title (str): YouTube title, checked for the main artist's name

        Returns:
            float: Artist overlap score (0.0 to 0.4)
        """
        if not sp_artists:
            return 0
        if not self.best_effort:
            yt_set = {a["name"].lower() for a in yt_artists_raw if isinstance(a, dict)}
            sp_set = {a.lower() for a in sp_artists}
            overlap = len(yt_set & sp_set) / max(len(sp_set), 1)
            main_match = sp_artists[0].lower() in yt_set
            return overlap * 0.3 + (0.1 if main_match else 0)

        yt_artists = [
            a["name"] for a in yt_artists_raw if isinstance(a, dict) and a.get("name")
        ]

        def found(sp_artist: str) -> bool:
            return any(names_match(sp_artist, yt) for yt in yt_artists)

        matched = sum(1 for a in sp_artists if found(a))
        overlap = matched / len(sp_artists)
        main_match = found(sp_artists[0])
        if not main_match and yt_title:
            folded_main = fold(sp_artists[0])
            main_match = bool(folded_main) and folded_main in fold(yt_title)
            # "Artist - Song" uploads: compare the part before the dash loosely
            for sep in (" - ", " – ", " — "):
                if not main_match and sep in yt_title:
                    main_match = names_match(sp_artists[0], yt_title.split(sep, 1)[0])
            if main_match:
                overlap = max(overlap, 1 / len(sp_artists))
        return overlap * 0.3 + (0.1 if main_match else 0)

    def _score_title_similarity(
        self, yt_title: str, sp_title: str, sp_artists: List[str] = ()
    ) -> float:
        """
        Score based on title similarity and token overlap.

        Titles are compared in several forms (full, without bracketed extras
        such as "(Remastered)" or "(Из к/ф ...)", and without the artist name
        for "Artist - Song" uploads) and the best match is used.

        Args:
            yt_title (str): YouTube Music title
            sp_title (str): Spotify track title
            sp_artists (List[str]): Spotify artists, removed from video titles
        Returns:
            float: Title similarity score (0.0 to 0.3)
        """
        if self.best_effort:
            sim = best_title_similarity(yt_title, sp_title, sp_artists)
            yt_tokens = set(fold(yt_title).split())
            sp_tokens = set(fold(strip_extras(sp_title)).split())
        else:
            norm_yt = self._normalize(yt_title)
            norm_sp = self._normalize(sp_title)
            sim = self._similar(norm_yt, norm_sp)
            yt_tokens = set(norm_yt.split())
            sp_tokens = set(norm_sp.split())

        # Penalize if token overlap is weak
        token_overlap = len(yt_tokens & sp_tokens) / max(len(sp_tokens), 1)
        if token_overlap < 0.3:
            sim *= 0.5

        return sim * 0.3

    def _score_album_bonus(self, album_data: Union[str, Dict], sp_album: str) -> float:
        """
        Bonus if album name matches.
        
        Args:
            album_data (Union[str, Dict]): YouTube Music album data
            sp_album (str): Spotify album name
            
        Returns:
            float: Bonus score (0.1 or 0)
        """
        if not album_data or not sp_album:
            return 0
        album_name = (
            album_data.get("name", "")
            if isinstance(album_data, dict)
            else str(album_data)
        )
        if not self.best_effort:
            return 0.1 if sp_album.lower() in album_name.lower() else 0
        folded_yt, folded_sp = fold(album_name), fold(strip_extras(sp_album))
        if not folded_yt or not folded_sp:
            return 0
        if folded_sp in folded_yt or similarity(folded_yt, folded_sp) >= 0.8:
            return 0.1
        return 0

    def _score_components(self, yt_result: Dict, track: Track) -> Dict[str, float]:
        """Compute the individual score components for a result."""
        yt_title = yt_result.get("title", "") or ""
        return {
            "duration_score": self._score_duration(
                yt_result.get("duration_seconds", 0) or 0, track.duration
            ),
            "artist_score": self._score_artist_overlap(
                yt_result.get("artists", []) or [], track.artists, yt_title
            ),
            "title_score": self._score_title_similarity(
                yt_title, track.name, track.artists
            ),
            "album_bonus": self._score_album_bonus(
                yt_result.get("album"), track.album_name
            ),
        }

    def _total(self, parts: Dict[str, float]) -> float:
        total = sum(parts.values())
        # Very low title similarity can not be outweighed by duration/artist alone
        if parts["title_score"] < 0.1:
            total = min(total, 0.5)
        return total

    def _calculate_match_score(
        self,
        yt_result: Dict,
        track: Track,
        strict: bool,
        max_duration_diff: Optional[int] = None,
    ) -> float:
        """
        Refined scoring system for matching YouTube Music results to Spotify tracks.

        Args:
            yt_result (Dict): YouTube Music result data
            track (Track): Spotify track data
            strict (bool): Whether to use strict scoring thresholds
            max_duration_diff (int, optional): Reject results whose duration
                differs from the Spotify track by more than this many seconds

        Returns:
            float: Match score between 0.0 and 1.0+ (0 if below threshold)
        """
        try:
            if max_duration_diff is not None:
                yt_duration = yt_result.get("duration_seconds") or 0
                if not yt_duration or abs(yt_duration - track.duration) > max_duration_diff:
                    return 0

            parts = self._score_components(yt_result, track)
            total_score = self._total(parts)

            self.logger.debug(f"Scoring result for '{yt_result.get('title', 'Unknown')}'")
            for name, value in parts.items():
                self.logger.debug(f"{name}: {value:.3f}")
            self.logger.debug(f"Total score: {total_score:.3f}")

            threshold = 0.7 if strict else 0.6
            return total_score if total_score >= threshold else 0

        except Exception as e:
            self.logger.error(f"Error calculating score: {str(e)}")
            self.logger.debug(f"Problematic result: {yt_result}")
            return 0

    def explain_score(self, yt_result: Dict, track: Track, strict: bool = False) -> Dict:
        """
        Explain the score breakdown for a given YouTube result and Spotify track.

        Args:
            yt_result (Dict): YouTube Music result data
            track (Track): Spotify track data
            strict (bool): Whether to use strict scoring thresholds

        Returns:
            dict: Breakdown of each component and total score
        """
        try:
            parts = self._score_components(yt_result, track)
            total_score = self._total(parts)
            threshold = 0.7 if strict else 0.6

            return {
                "yt_title": yt_result.get("title", ""),
                "yt_videoId": yt_result.get("videoId", ""),
                **{k: round(v, 3) for k, v in parts.items()},
                "total_score": round(total_score, 3),
                "threshold": threshold,
                "passed": total_score >= threshold,
            }

        except Exception as e:
            self.logger.error(f"Error explaining score: {str(e)}")
            return {"error": str(e)}
