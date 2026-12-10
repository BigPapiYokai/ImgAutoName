"""End-to-end smoke test: launch GUI, add photos, mock the AI, analyze, rename on disk.
Run: python test_gui_smoke.py   (needs a display; creates temp files only)"""
import os, tempfile, time
from PIL import Image
import app as appmod
import ai_client

# Mock AI + dialogs
ai_client.OllamaClient.describe = lambda self, b64, prompt: "Red Sports Car on Road"
ai_client.OllamaClient.describe_full = lambda self, b64, prompt: {
    "filename": "Red Sports Car on Road",
    "description": "A red sports car on a coastal road.",
    "keywords": ["red car", "coastal road"]}
appmod.messagebox.askyesno = lambda *a, **k: True
appmod.messagebox.showinfo = lambda *a, **k: None
appmod.messagebox.showwarning = lambda *a, **k: None

def pump(root, until, timeout=30):
    t0 = time.time()
    while time.time() - t0 < timeout:
        root.update()
        if until(): return True
        time.sleep(0.05)
    return False

with tempfile.TemporaryDirectory() as d:
    paths = []
    for name, color in [("IMG_0001.jpg", (200, 30, 30)), ("IMG_0002.jpg", (30, 30, 200))]:
        p = os.path.join(d, name)
        Image.new("RGB", (400, 300), color).save(p); paths.append(p)

    root = appmod.App(); root.withdraw()
    try:
        root._add_paths(paths)
        assert len(root.items) == 2, root.items
        # regression: actually selecting a row (Treeview iids are 'I001', not ints)
        first_iid = root.tree.get_children()[0]
        root.tree.selection_set(first_iid); root.update()
        assert [i.path for i in root._selected_items()] == [paths[0]], root._selected_items()
        root._show_preview()
        root.meta_var.set(True)   # exercise the metadata checkbox path
        root.analyze(False)
        assert pump(root, lambda: not root.busy), "analyze never finished"
        for it in root.items:
            assert it.proposed == "red-sports-car-on-road", it
            assert it.status.startswith("Ready"), it
        print("proposed:", [i.proposed for i in root.items])
        assert all(i.description == "A red sports car on a coastal road." for i in root.items), root.items
        assert all(i.keywords == ["red car", "coastal road"] for i in root.items), root.items

        root.apply_renames()
        assert pump(root, lambda: not root.busy), "apply never finished"
        on_disk = sorted(os.listdir(d))
        print("on disk:", on_disk)
        assert on_disk == ["red-sports-car-on-road.jpg", "red-sports-car-on-road_2.jpg"], on_disk
        import piexif
        desc = piexif.load(os.path.join(d, on_disk[0]))["0th"].get(270, b"")
        if isinstance(desc, (tuple, list)): desc = bytes(desc)
        assert b"coastal road" in desc, desc
        print("metadata in renamed file OK:", desc[:60])

        root.undo_last()
        on_disk = sorted(os.listdir(d))
        print("after undo:", on_disk)
        assert on_disk == ["IMG_0001.jpg", "IMG_0002.jpg"], on_disk
        print("GUI SMOKE PASS")
    finally:
        root.destroy()
