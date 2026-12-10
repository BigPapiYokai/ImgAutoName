"""Metadata writing tests: fill real files, read tags back. Run: python test_metadata.py"""
import os, tempfile
from PIL import Image
import metadata

DESC = "A shiny red sports car parked on a coastal road."
KW = ["red car", "sports car", "coastal road"]
TITLE = "Red sports car on coastal road"

def read_jpeg(path):
    import piexif
    d = piexif.load(path)
    z, e = d["0th"], d["Exif"]
    def xp(tag):
        v = z.get(tag, b"")
        if isinstance(v, (tuple, list)): v = bytes(v)  # piexif gives BYTE tags as int tuples
        return v.decode("utf-16le", "ignore").rstrip("\x00") if isinstance(v, bytes) else v
    return dict(desc=z.get(270, b"").decode("utf-8", "ignore"), title=xp(40091),
                keywords=xp(40094), software=z.get(305, b"").decode("utf-8", "ignore"),
                dto=(e.get(36867, b"") or b"").decode("utf-8", "ignore") if isinstance(e.get(36867), bytes) else e.get(36867, ""))

with tempfile.TemporaryDirectory() as d:
    # JPEG (piexif path)
    p = os.path.join(d, "photo.jpg")
    Image.new("RGB", (320, 240), (200, 30, 30)).save(p, quality=90)
    before = os.path.getsize(p)
    fields = metadata.fill_metadata(p, TITLE, DESC, KW, "ImgAutoName v1.2.0")
    r = read_jpeg(p)
    print("jpeg fields:", fields); print("jpeg readback:", r)
    assert r["desc"] == DESC and r["title"] == TITLE and "red car" in r["keywords"], r
    assert r["software"] == "ImgAutoName v1.2.0" and len(r["dto"]) == 19, r
    with Image.open(p) as im: assert im.size == (320, 240) and im.format == "JPEG"
    print("jpeg size before/after:", before, os.path.getsize(p))

    # PNG (text chunks)
    p = os.path.join(d, "photo.png")
    Image.new("RGB", (200, 150), (30, 200, 30)).save(p)
    fields = metadata.fill_metadata(p, TITLE, DESC, KW, "ImgAutoName v1.2.0")
    with Image.open(p) as im:
        text = dict(getattr(im, "text", {}) or {})
    print("png fields:", fields, "text:", text)
    assert text.get("Title") == TITLE and text.get("Description") == DESC and "red car" in text.get("Keywords", ""), text

    # TIFF (tags)
    p = os.path.join(d, "photo.tiff")
    Image.new("RGB", (200, 150), (30, 30, 200)).save(p)
    fields = metadata.fill_metadata(p, TITLE, DESC, KW, "ImgAutoName v1.2.0")
    with Image.open(p) as im:
        tags = dict(im.tag_v2)
    desc = tags.get(270)
    print("tiff fields:", fields, "desc tag:", desc)
    assert desc == DESC, tags.get(270)

    # WebP (exif)
    p = os.path.join(d, "photo.webp")
    Image.new("RGB", (200, 150), (200, 200, 30)).save(p)
    fields = metadata.fill_metadata(p, TITLE, DESC, KW, "ImgAutoName v1.2.0")
    with Image.open(p) as im:
        exif = im.getexif(); d270 = exif.get(270)
    print("webp fields:", fields, "desc:", d270)
    assert d270 == DESC, d270

    # Unsupported format raises cleanly
    try:
        metadata.fill_metadata(os.path.join(d, "x.gif"), TITLE, DESC, KW, "ImgAutoName")
        raise AssertionError("gif should be unsupported")
    except metadata.UnsupportedFormat:
        print("gif correctly unsupported")

    assert metadata.humanize("2024-06-01-red-sports_car") == "Red sports car"
    assert metadata.strip_date_prefix("2024-06-01-red_car") == "red_car"
print("METADATA PASS")
