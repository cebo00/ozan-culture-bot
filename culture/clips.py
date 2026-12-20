"""Extract bounded, anonymous MP3s from Telegram music posts."""

import re
import subprocess
from hashlib import sha256

from imageio_ffmpeg import get_ffmpeg_exe

from games.cultural_game.answer_validator import normalize

# Public peer ID of @mahnlar_77. A renamed channel must never inherit access.
CHANNEL_ID = -1002251317505
CHANNEL_NAME = "mahnlar_77"
MAX_BYTES = 20 * 1024 * 1024
SECONDS = 20


class InvalidSong(ValueError):
    """Safe Azerbaijani message for the requesting channel admin."""


def post_url(post):
    return f"https://t.me/{CHANNEL_NAME}/{int(post)}"


def metadata(message):
    audio = message.audio or message.document
    if not audio or getattr(message, "has_protected_content", False):
        raise InvalidSong("Bu paylaşımda istifadə edilə bilən MP3 tapılmadı.")
    filename = (audio.file_name or "").strip()
    if audio.mime_type not in (
        "audio/mpeg",
        "audio/mp3",
    ) and not filename.lower().endswith(".mp3"):
        raise InvalidSong("Yalnız MP3 faylı qəbul edilir.")
    if (audio.file_size or 0) > MAX_BYTES:
        raise InvalidSong("Fayl Telegram botunun 20 MB yükləmə həddini keçir.")
    title = (getattr(audio, "title", None) or "").strip()
    artist = (getattr(audio, "performer", None) or "").strip()
    # Some channel uploads carry no ID3 title. Prefer a labelled filename
    # to a caption, and never treat an arbitrary caption as the answer.
    filename = clean(filename.replace("_", " "))
    title, artist = clean(title), clean(artist)
    if re.fullmatch(
        r"(?i)(unknown( title)?|untitled|audio|track|file|aud)([ _-]*\d+)?", title
    ):
        title = ""
    for field in (title, filename, clean((message.caption or "").partition("\n")[0])):
        parts = re.split(r"\s+[-–—]\s+|\s*[–—]\s*", field, maxsplit=1)
        if len(parts) == 2 and all(parts):
            artist = artist or parts[0]
            if not title or title == field:
                title = parts[1]
            break
    if (
        not title
        and not re.fullmatch(
            r"(?i)(source|download|music|mp3|song|unnamed|recording|voice|audio|track|file|aud|ptt)?[\d ._-]*",
            filename,
        )
        and not re.fullmatch(r"(?i)[a-f\d]{16,}", filename)
    ):
        title = filename
    return {
        "file_id": audio.file_id,
        "unique": audio.file_unique_id,
        "title": clean(title),
        "artist": clean(artist),
        "duration": getattr(audio, "duration", 0) or 0,
    }


def clean(text):
    text = re.sub(r"(?i)https?://\S+|@\w+|#\w+|\.mp3\b", "", text)
    return " ".join(text.split()).strip(" -–—|")


def excerpt(data: bytes, duration: int) -> bytes:
    if not data or len(data) > MAX_BYTES:
        raise InvalidSong("MP3 faylı boşdur və ya 20 MB həddini keçir.")
    # Input is never a URL or path. Decode only MP3 from stdin. No inherited
    # credentials, artwork, source metadata, or original filename reach the clip.
    start = min(35, max(0, (duration - SECONDS) // 3))
    proc = subprocess.run(
        [
            get_ffmpeg_exe(),
            "-v",
            "error",
            "-nostdin",
            "-threads",
            "1",
            "-protocol_whitelist",
            "pipe",
            "-f",
            "mp3",
            "-i",
            "pipe:0",
            "-ss",
            str(start),
            "-t",
            str(SECONDS),
            "-map",
            "0:a:0",
            "-vn",
            "-map_metadata",
            "-1",
            "-map_chapters",
            "-1",
            "-ar",
            "44100",
            "-ac",
            "2",
            "-c:a",
            "libmp3lame",
            "-b:a",
            "96k",
            "-id3v2_version",
            "0",
            "-write_id3v1",
            "0",
            "-f",
            "mp3",
            "pipe:1",
        ],
        input=data,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=18,
        env={},
        check=False,
    )
    # At 96 kbit/s a complete 20-second sample contains ~240 KB.
    if proc.returncode or not 239_500 <= len(proc.stdout) <= 242_000:
        raise InvalidSong("Ən azı 20 saniyəlik oxuna bilən MP3 lazımdır.")
    return proc.stdout


def question(post, song):
    title, artist = song["title"], song["artist"]
    norm = normalize(title)
    if (
        not norm
        or len(title) > 110
        or len(artist) > 100
        or norm in {"unknown", "untitled", "audio", "track", "unknown title"}
        or re.fullmatch(r"(audio|track|file|aud)\s*\d+", norm)
    ):
        raise InvalidSong(
            f"Adı dəqiqləşdirin. Şəxsi çatda /mahni {post} İfaçı — Mahnının adı yazın."
        )
    # Use a stable ID across reuploads, without a song title in the Telegram payload.
    identity = sha256(f"{normalize(artist)}|{norm}".encode()).hexdigest()[:32]
    letters = [c for c in title if c.isalnum()] or list(norm)
    first = (
        f"İlk hərf və ya rəqəm · {letters[0]}"
        if len(letters) > 1
        else "Adı tək işarədir."
    )
    length = f"Adında {len(norm.split())} söz, {len(letters)} hərf və ya rəqəm var."
    artist_hint = (
        f"İfaçı · {artist}"
        if artist and f" {norm} " not in f" {normalize(artist)} "
        else None
    )
    hint3 = artist_hint or (
        f"Son işarə · {letters[-1]}"
        if len(letters) > 1
        else "Bir işarə ilə cavab verin."
    )
    return {
        "_id": "song_" + identity,
        "category": "music",
        "language": "az",
        "enabled": True,
        "question_type": "audio",
        "difficulty": "medium",
        "text": "Dinlə və mahnının adını tap.",
        "answers": {"title": [title]},
        "hints": [length, first, hint3],
        "explanation": f"İfaçı · {artist}" if artist else "Mənbə · Mahnılar",
        "audio_post": post,
        "media": None,
    }
