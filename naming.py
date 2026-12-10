"""Filename sanitising / collision helpers (stdlib only)."""
import os, re, unicodedata
from datetime import datetime

ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
MULTI = re.compile(r'[\s_]+')

def sanitize(name: str, sep: str = "-", max_words: int = 6,
             max_len: int = 60, lower: bool = True) -> str:
    """Turn an AI suggestion into a safe filename stem (no extension)."""
    if not name:
        return ""
    # Strip surrounding quotes / code fences models love to add
    name = name.strip().strip('"').strip("'").strip("`").strip()
    name = re.sub(r'^```[a-z]*', '', name).strip()
    # Drop a trailing extension the model may have included
    name = re.sub(r'\.(jpe?g|png|webp|gif|bmp|tiff?|heic)$', '', name, flags=re.I)
    name = unicodedata.normalize("NFKD", name)
    name = name.encode("ascii", "ignore").decode()
    name = ILLEGAL.sub(" ", name)
    name = MULTI.sub(" ", name).strip(" .-")
    words = [w.strip(".,;:!?()[]{}'\"") for w in name.split(" ")]
    words = [w for w in words if any(c.isalnum() for c in w)]
    words = words[:max_words] if max_words else words
    stem = sep.join(words)
    stem = re.sub(rf'\{re.escape(sep)}+', sep, stem).strip(sep + " .")
    if lower:
        stem = stem.lower()
    if len(stem) > max_len:
        stem = stem[:max_len].rstrip(sep + " .")
    # Windows reserved names
    if stem.upper() in {"CON","PRN","AUX","NUL"} or re.match(r'^(COM|LPT)\d$', stem, re.I):
        stem += "_img"
    return stem

def exif_date_str(path: str):
    """YYYY-MM-DD from EXIF DateTimeOriginal, else file mtime. None on failure."""
    try:
        from PIL import Image
        try:
            with Image.open(path) as im:
                exif = im.getexif()
                raw = None
                if exif:
                    raw = exif.get(36867) or exif.get(306)  # DateTimeOriginal / DateTime
                if raw:
                    dt = datetime.strptime(str(raw).strip(), "%Y:%m:%d %H:%M:%S")
                    return dt.strftime("%Y-%m-%d")
        except Exception:
            pass
    except Exception:
        pass
    try:
        return datetime.fromtimestamp(os.path.getmtime(path)).strftime("%Y-%m-%d")
    except Exception:
        return None

def unique_path(dest_path: str, taken: set) -> str:
    """Return dest_path, or dest_path with _2, _3 ... if it exists / is taken.
    `taken` holds lowercased full paths already claimed in this batch."""
    folder, filename = os.path.split(dest_path)
    stem, ext = os.path.splitext(filename)
    candidate, n = dest_path, 2
    while candidate.lower() in taken or (os.path.exists(candidate)
          and os.path.abspath(candidate) != os.path.abspath(dest_path)):
        candidate = os.path.join(folder, f"{stem}_{n}{ext}")
        n += 1
    taken.add(candidate.lower())
    return candidate
