"""Resolve an existing sheet register, compare printed ink, and replace only changed PDF pages."""
import json
import shutil
from pathlib import Path
from uuid import uuid4

import fitz


def validate_pdf(path):
    from PIL import Image
    with fitz.open(path) as doc:
        if len(doc) != 1 or any(abs(v*25.4/72-wanted) >= 1 for v,wanted in
                                zip((doc[0].rect.width,doc[0].rect.height),(420,297))):
            raise ValueError("Expected one landscape A3 page: " + str(path))
        sheet = doc[0]
        pix = sheet.get_pixmap(matrix=fitz.Matrix(.5,.5), clip=sheet.rect+(9,9,-9,-9),
                               colorspace=fitz.csGRAY, alpha=False)
        dark, light = Image.frombytes("L",(pix.width,pix.height),pix.samples).getextrema()
        if dark >= 247 or light-dark < 8:
            raise ValueError("No visible drawing inside the A3 paper border: " + str(path))


def pixels(page):
    return page.get_pixmap(dpi=144, colorspace=fitz.csRGB, alpha=False, annots=True)


def same_page(a, b):
    if a.rect != b.rect:
        return False
    x, y = pixels(a), pixels(b)
    return x.width == y.width and x.height == y.height and x.digest == y.digest


def difference(previous, current, image):
    import numpy as np
    from PIL import Image, ImageDraw
    with fitz.open(previous) as a, fitz.open(current) as b:
        x, y = pixels(a[0]), pixels(b[0])
    if (x.width, x.height) != (y.width, y.height):
        return {"state": "paper_size_changed", "dpi": 144}
    def array(p):
        return np.frombuffer(p.samples, dtype=np.uint8).reshape(p.height, p.width, 3)
    older, newer = array(x), array(y)
    mask = (older != newer).any(axis=2)
    count = int(mask.sum())
    if not count:
        return {"state": "identical", "dpi": 144, "changed_pixels": 0}
    ys, xs = np.where(mask)
    box = [int(xs.min()), int(ys.min()), int(xs.max())+1, int(ys.max())+1]
    window = (max(0, box[0]-32), max(0, box[1]-35), min(x.width, box[2]+32), min(x.height, box[3]+35))
    crops = [Image.fromarray(v).crop(window) for v in (older, newer)]
    for crop in crops:
        crop.thumbnail((760, 660))
    w, h = crops[0].size
    pair = Image.new("RGB", (2*w+4, h+20), "white")
    draw = ImageDraw.Draw(pair)
    for idx, crop in enumerate(crops):
        left = (w+4)*idx
        draw.text((left, 2), ("Before", "After")[idx], fill="black")
        pair.paste(crop, (left, 20))
    pair.save(image)
    return {"state": "changed", "dpi": 144, "changed_pixels": count, "bounds_px": box, "comparison": str(image)}


def checked_book(book, sheets, verify):
    path = Path(book["path"])
    if not path.is_absolute() or not verify(path, book["sha256"]):
        raise ValueError("Previous bound book changed or is missing")
    index = book["index"]
    if not isinstance(index, dict) or {s["code"] for s in sheets} != index.keys():
        raise ValueError("Submit the full sheet register for this drawing, including its unchanged sheets")
    with fitz.open(path) as doc:
        if doc.needs_pass or doc.get_sigflags() > 0:
            raise ValueError("Encrypted or signed book requires its publishing workflow")
        numbers = [row["page"] for row in index.values()]
        if (any(type(n) is not int or not 1 <= n <= len(doc) for n in numbers) or len(set(numbers)) != len(numbers)):
            raise ValueError("Duplicate or out-of-range prior book page")
    return path, index


def replace_pages(book, delivered, prior_pages, work, verify, digest):
    source, index = checked_book(book, delivered, verify)
    # A link, selectable string or vector can change even with identical raster ink.
    changed = [p for p in delivered if p["action"] == "printed"]
    if not changed:
        return {"path": str(source), "sha256": book["sha256"], "replaced": [], "inherited": True}
    target = work / "book.pdf"
    commit = work / "book-commit.json"
    binding = [[p["code"],index[p["code"]]["page"],p["pdf_sha256"]] for p in changed]
    if commit.is_file():
        saved = json.loads(commit.read_bytes())
        if (saved["prior_sha256"] != book["sha256"] or saved["binding"] != binding or
                Path(saved["path"]) != target or not verify(target,saved["sha256"])):
            raise ValueError("Published book checkpoint changed")
        return saved
    draft = work / ("book-" + uuid4().hex + ".pdf")
    shutil.copyfile(source, draft)
    swaps = []
    try:
        with fitz.open(draft) as doc:
            initial_pages = len(doc)
            toc = doc.get_toc()
            labels = doc.get_page_labels()
            for row in changed:
                code = row["code"]
                slot = index[code]["page"] - 1
                old = prior_pages[(code, row["layout"])]
                with fitz.open(old["pdf"]) as before, fitz.open(row["pdf"]) as after:
                    if not same_page(doc[slot], before[0]):
                        raise ValueError("Book slot does not match original printed sheet: " + code)
                    if doc[slot].rect != after[0].rect:
                        raise ValueError("Replacement page size differs: " + code)
                    # Preserve the old page object referred to by internal links and bookmarks.
                    original_xref = doc.page_xref(slot)
                    doc.insert_pdf(after)
                    doc.xref_copy(doc.page_xref(len(doc)-1), original_xref, keep=["Parent"])
                    for annot in doc[slot].annot_xrefs():
                        doc.xref_set_key(annot[0], "P", str(original_xref) + " 0 R")
                    doc.delete_page(len(doc)-1)
                    swaps.append({"code": code, "page": slot+1, "pdf_sha256": row["pdf_sha256"]})
            if len(doc) != initial_pages or doc.get_toc() != toc or doc.get_page_labels() != labels:
                raise ValueError("Book pagination, labels or outline changed")
            doc.saveIncr()
        with fitz.open(draft) as doc:
            for row in changed:
                with fitz.open(row["pdf"]) as expected:
                    if not same_page(doc[index[row["code"]]["page"]-1], expected[0]):
                        raise ValueError("Published page differs from CAD output: " + row["code"])
        if target.exists():
            # This file is inside this immutable request directory. A previous process may have
            # stopped after publishing the book but before writing its final receipt.
            with fitz.open(target) as existing, fitz.open(draft) as candidate:
                if len(existing) != len(candidate) or any(not same_page(existing[i], candidate[i]) for i in range(len(candidate))):
                    raise ValueError("Unverified book at the target path")
        else:
            draft.rename(target)
        result = {"path": str(target), "sha256": digest(target), "prior": str(source), "binding":binding,
                  "prior_sha256": book["sha256"], "page_count": initial_pages, "replaced": swaps}
        tmp = work / ("book-" + uuid4().hex + ".tmp")
        tmp.write_text(json.dumps(result,ensure_ascii=False),encoding="utf-8")
        tmp.rename(commit)
        return result
    finally:
        draft.unlink(missing_ok=True)
