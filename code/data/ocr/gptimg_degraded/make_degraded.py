"""Make gptimg_degraded: each clean ../gptimg picture with one kind of damage a forwarded or re-shot picture gets.

Run from the repo root:  python code/data/ocr/gptimg_degraded/make_degraded.py
Plain image processing (Pillow, numpy with a fixed seed): no AI here. The same command makes the same files.
truth.json is the clean set's truth with these file names; a value a careful person cannot read is null.
"""
from __future__ import annotations

import io
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageEnhance, ImageFilter

HERE = Path(__file__).resolve().parent
CLEAN = HERE.parent / "gptimg"
SEED = 2212

# picture -> (name, steps); each step is (kind, value)
PLAN = {
    "app_success.jpg": ("lowres", [("width", 400), ("jpeg", 35)]),
    "app_failed.jpg": ("blur", [("blur", 1.8), ("jpeg", 85)]),
    "app_pending_dark.jpg": ("jpeg12", [("jpeg", 12)]),
    "phone_photo.jpg": ("lowres_noise", [("width", 420), ("noise", 14), ("jpeg", 60)]),
    "debit_sms.jpg": ("sideways", [("rotate90", 1), ("jpeg", 80)]),
    "credit_sms.jpg": ("tilt", [("tilt", 6), ("jpeg", 50)]),
    "hindi_sms.jpg": ("blur", [("blur", 1.5), ("jpeg", 85)]),
    "imps_sms.jpg": ("lowres", [("width", 380), ("jpeg", 30)]),
    "bank_transfer.jpg": ("faded_noise", [("contrast", 0.45), ("noise", 18), ("jpeg", 70)]),
    "chat_upi.jpg": ("tilt", [("tilt", -5), ("jpeg", 70)]),
    "chat_account.jpg": ("jpeg15", [("jpeg", 15)]),
    "cropped.jpg": ("blur", [("blur", 2.2), ("jpeg", 85)]),
    "history.jpg": ("lowres", [("width", 420), ("jpeg", 40)]),
}


def _jpeg(im: Image.Image, q: int) -> Image.Image:
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=q)
    return Image.open(io.BytesIO(buf.getvalue())).convert("RGB")


def degrade(im: Image.Image, steps: list, rng: np.random.Generator) -> tuple[Image.Image, int]:
    q = 90
    for kind, v in steps:
        if kind == "width":
            im = im.resize((v, round(im.height * v / im.width)), Image.LANCZOS)
        elif kind == "blur":
            im = im.filter(ImageFilter.GaussianBlur(v))
        elif kind == "noise":
            a = np.asarray(im, dtype=np.float32) + rng.normal(0, v, (im.height, im.width, 1))
            im = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
        elif kind == "contrast":
            im = ImageEnhance.Contrast(im).enhance(v)
        elif kind == "rotate90":
            im = im.transpose(Image.ROTATE_270)          # turned a quarter clockwise, as a sideways photo
        elif kind == "tilt":
            im = im.rotate(v, resample=Image.BICUBIC, expand=True, fillcolor=(238, 238, 238))
        elif kind == "jpeg":
            q = v
            im = _jpeg(im, v)
    return im, q


def main() -> None:
    rng = np.random.default_rng(SEED)
    clean = json.loads((CLEAN / "truth.json").read_text(encoding="utf-8"))["samples"]
    for t in clean:
        name, steps = PLAN[t["file"]]
        im, q = degrade(Image.open(CLEAN / t["file"]).convert("RGB"), steps, rng)
        out = HERE / f"{Path(t['file']).stem}_{name}.jpg"
        im.save(out, "JPEG", quality=q)
        print(f"{out.name:34} {im.width}x{im.height}  {steps}")


if __name__ == "__main__":
    main()
