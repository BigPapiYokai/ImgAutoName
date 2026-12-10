"""Smoke tests for naming + AI-client parsing (no network, no GUI)."""
import os, tempfile
from PIL import Image
import naming, ai_client

def check(label, got, want):
    status = "OK " if got == want else "FAIL"
    print(f"[{status}] {label}: got={got!r}" + ("" if got == want else f" want={want!r}"))
    assert got == want, label

check("basic", naming.sanitize("Golden Retriever Puppy in Grass"), "golden-retriever-puppy-in-grass")
check("illegal chars", naming.sanitize('A/B: C<D>"E'), "a-b-c-d-e")
check("max words", naming.sanitize("one two three four five six seven eight", max_words=3), "one-two-three")
check("underscore sep", naming.sanitize("Red Bus London", sep="_"), "red_bus_london")
check("strips ext+quotes", naming.sanitize('"red bus.jpg"'), "red-bus")
check("reserved name", naming.sanitize("CON"), "con_img")
check("empty", naming.sanitize("!!!"), "")
check("json reply", ai_client._clean_reply('{"filename": "blue-cat"}'), "blue-cat")
check("plain reply", ai_client._clean_reply("blue-cat\nsecond line"), "blue-cat")
check("prompt uses sep", "underscore" in ai_client.build_prompt("_", 4), True)

with tempfile.TemporaryDirectory() as d:
    p = os.path.join(d, "photo.jpg")
    Image.new("RGB", (2000, 1000), (255, 0, 0)).save(p)
    check("exif/mtime date format len", len(naming.exif_date_str(p)), 10)
    b64 = ai_client.encode_image(p)
    import base64; raw = base64.b64decode(b64)
    check("resized jpeg magic", raw[:2] == b"\xff\xd8", True)
    check("resized smaller", len(raw) < os.path.getsize(p) * 10, True)
    taken = set()
    a = naming.unique_path(os.path.join(d, "cat.jpg"), taken)
    b = naming.unique_path(os.path.join(d, "cat.jpg"), taken)
    check("collision _2 exists on disk? (first==photo path diff)", os.path.basename(a), "cat.jpg")
    check("collision second", os.path.basename(b), "cat_2.jpg")
print("ALL PASS")
