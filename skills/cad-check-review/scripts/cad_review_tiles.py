"""Prepare small, registered, lossless CAD review tiles without changing source images."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile

from PIL import Image, ImageDraw

SIZE = 640
OVERLAP = 64


def starts(length):
    last = max(0, length - SIZE)
    return sorted(set([*range(0, last, SIZE - OVERLAP), last]))


def fingerprint(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def render(source, reference=None):
    sources = [path.resolve(strict=True) for path in (reference, source) if path]
    hashes = [fingerprint(path) for path in sources]
    key = hashlib.sha256(json.dumps([1, list(map(str, sources)), hashes]).encode()).hexdigest()
    parent = Path(os.environ.get("LOCALAPPDATA", tempfile.gettempdir())) / "CodexModelPicker" / "cad-review-tiles"
    parent.mkdir(parents=True, exist_ok=True)
    target = parent / key[:24]
    if (target / "index.json").is_file():
        return target
    with tempfile.TemporaryDirectory(dir=parent) as temp:
        directory = Path(temp) / "review"
        directory.mkdir()
        images = []
        try:
            for path in sources:
                with Image.open(path) as src:
                    images.append(src.convert("RGBA" if "A" in src.getbands() or "transparency" in src.info else "RGB"))
            width, height = images[-1].size
            if any(img.size != (width, height) for img in images):
                raise ValueError("Raw and overlay rasters must share dimensions and registration")
            index = {"sources": list(map(str, sources)), "sha256": hashes, "size": [width, height],
                     "overlap_px": OVERLAP, "comparison": "raw-left, overlay-right" if reference else "single", "tiles": []}
            overview = images[-1].copy()
            overview.thumbnail((1152, 900))
            labels = ImageDraw.Draw(overview)
            for row, y in enumerate(starts(height), 1):
                for col, x in enumerate(starts(width), 1):
                    box = (x, y, min(x + SIZE, width), min(y + SIZE, height))
                    tw, th = box[2] - x, box[3] - y
                    label = f"r{row:02d}c{col:02d}"
                    tile = Image.new("RGBA" if any(im.mode == "RGBA" for im in images) else "RGB", (tw * len(images), th))
                    for i, img in enumerate(images):
                        tile.paste(img.crop(box), (tw * i, 0))
                    tile.save(directory / (label + ".png"))
                    index["tiles"].append({"file": label + ".png", "source_box": box})
                    ox, oy = round(x * overview.width / width), round(y * overview.height / height)
                    labels.text((ox + 2, oy + 2), label, fill="white", stroke_width=2, stroke_fill="black")
            overview.convert("RGB").save(directory / "overview.jpg", quality=83)
            (directory / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")
            try:
                directory.rename(target)
            except OSError:
                if not (target / "index.json").is_file():
                    raise
        finally:
            for img in images:
                img.close()
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--reference", type=Path, help="same registered extent and pixel grid as source")
    args = parser.parse_args()
    print(render(args.source, args.reference) / "index.json")

