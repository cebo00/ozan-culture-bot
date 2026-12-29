"""Verified bundled images for the visual knowledge categories.

New artwork is held in bounded local packs for compact distribution; existing
individual JPEGs remain compatible. No arbitrary archive extraction is allowed.
"""
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import json
import re
from tempfile import NamedTemporaryFile
from zipfile import BadZipFile, ZipFile

from PIL import Image

from config import ROOT

VISUAL_CATEGORIES = frozenset(("art", "architecture", "world_culture", "flags", "animals"))
MEDIA = ROOT / "assets" / "media"
PACKS = ROOT / "assets" / "visual_packs"
CACHE = ROOT / ".visual-cache"
MAX_BYTES = 4 * 1024 * 1024
FILE = re.compile(r"[a-zA-Z0-9_-]+\.jpg")
PACK = re.compile(r"visual_[0-9]{2}\.pack")
DIGEST = re.compile(r"[a-f0-9]{64}")


def requires_image(q):
    return q.get("category") in VISUAL_CATEGORIES


@lru_cache(maxsize=1)
def pack_index():
    path = PACKS / "index.json"
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Invalid visual pack index")
    for name, item in data.items():
        if (not FILE.fullmatch(name) or not isinstance(item, dict)
                or not isinstance(item.get("pack"), str) or not PACK.fullmatch(item["pack"])
                or not isinstance(item.get("sha256"), str) or not DIGEST.fullmatch(item["sha256"])
                or type(item.get("bytes")) is not int or not 0 < item["bytes"] <= MAX_BYTES):
            raise ValueError("Invalid visual pack entry")
    return data


def bundled(name):
    return pack_index().get(name)


def ready(q):
    """Use actual shipped artwork, never a text-only question in these categories."""
    if not requires_image(q):
        return True
    media = q.get("media") or {}
    name = media.get("file")
    if not (media.get("clue", True) and isinstance(name, str) and FILE.fullmatch(name)):
        return False
    local = (MEDIA / name).is_file()
    entry = bundled(name)
    return local or bool(entry and (PACKS / entry["pack"]).is_file()
                         and media.get("sha256") == entry["sha256"])


def _verified(data, digest=None):
    if not data or len(data) > MAX_BYTES:
        raise ValueError("Visual file too large or empty")
    if digest and sha256(data).hexdigest() != digest:
        raise ValueError("Visual file content changed")
    try:
        with Image.open(BytesIO(data)) as image:
            if image.format != "JPEG" or max(image.size) > 6000 or min(image.size) < 100:
                raise ValueError("Invalid visual dimensions or format")
            image.verify()
    except Image.DecompressionBombError as exc:
        raise ValueError("Visual image exceeds safety limit") from exc
    return data


def read_visual(media):
    name = media.get("file")
    if not isinstance(name, str) or not FILE.fullmatch(name):
        raise ValueError("Invalid artwork filename")
    path = MEDIA / name
    digest = media.get("sha256")
    entry = bundled(name)
    if not entry:
        if path.stat().st_size > MAX_BYTES:
            raise ValueError("Visual file too large")
        return _verified(path.read_bytes(), digest)
    if digest != entry["sha256"]:
        raise ValueError("Visual manifest digest mismatch")
    try:
        with ZipFile(PACKS / entry["pack"]) as archive:
            # Only this single validated basename can be read. Never extract an
            # archive path, never trust a decompressed file's declared length.
            info = archive.getinfo(name)
            if info.filename != name or info.file_size != entry["bytes"]:
                raise ValueError("Visual pack size mismatch")
            with archive.open(info) as stream:
                data = stream.read(MAX_BYTES + 1)
            if len(data) != entry["bytes"]:
                raise ValueError("Visual pack data length mismatch")
    except (BadZipFile, KeyError, RuntimeError) as exc:
        raise ValueError("Unreadable visual pack") from exc
    return _verified(data, digest)


def materialized(media):
    """Produce a concrete app-private path only when an API requires a path."""
    name = media.get("file")
    if not isinstance(name, str) or not FILE.fullmatch(name):
        raise ValueError("Invalid artwork filename")
    local = MEDIA / name
    entry = bundled(name)
    if not entry:
        return local
    digest = entry["sha256"]
    if media.get("sha256") != digest:
        raise ValueError("Visual manifest digest mismatch")
    target = CACHE / (digest + "-" + name)
    try:
        if target.stat().st_size == entry["bytes"] and sha256(target.read_bytes()).hexdigest() == digest:
            return target
    except OSError:
        pass
    data = read_visual(media)
    CACHE.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=CACHE, delete=False) as output:
        temp = Path(output.name)
        try:
            output.write(data)
            output.flush()
            temp.replace(target)
        finally:
            temp.unlink(missing_ok=True)
    return target
