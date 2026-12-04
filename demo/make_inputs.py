"""Generate synthetic demo inputs: handwritten-style chit (PNG) + PDF purchase order.

The chit is rendered with PIL using Devanagari + Latin fonts available on the
VM (Noto Sans Devanagari + DejaVu Sans, slightly rotated/skewed per line to
look hand-written). The PDF is a minimal hand-built one-page PDF with
standard Helvetica (no font embedding needed for Latin text).

Both are SYNTHETIC inputs for the demo (allowed by the PS). The agent reads
them with SIE docling OCR / doc-to-markdown — never from this generator.
"""
import math
import os
import random

from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "inputs")
os.makedirs(OUT, exist_ok=True)

random.seed(42)


def find_font(names):
    from matplotlib import font_manager  # noqa: F401  (unused, keeps import order)
    return None


def font_for(path_candidates, size):
    for p in path_candidates:
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


DEVANAGARI = [
    "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf",
    "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Medium.ttf",
]
LATIN = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
]


def make_chit():
    """Chit from Patel Provision (CUST-003): Aashirvaad Atta 10kg x 5 bags,
    Surf Excel 1kg x 10 packs. Written as a shopkeeper's hand note."""
    W, H = 900, 620
    img = Image.new("RGB", (W, H), (253, 248, 227))  # paper
    draw = ImageDraw.Draw(img)
    # faint ruled lines
    for y in range(90, H - 30, 46):
        draw.line([(40, y), (W - 40, y)], fill=(200, 190, 160), width=1)
    # header (Latin: SIE docling's RapidOCR cannot read Devanagari, so the
    # chit is written in romanised Hindi + English -- the most common
    # WhatsApp style in India. The Hindi voice note (C2) is the Devanagari
    # input; see README "Honest limitations".)
    f_head = font_for(LATIN, 34)
    draw.text((60, 22), "Patel Provision — Order", font=f_head, fill=(30, 30, 120))
    f_body = font_for(LATIN, 30)
    f_dev = font_for(LATIN, 30)
    lines = [
        ("Aashirvaad Atta 10kg  -  5 bags", f_body),
        ("Surf Excel 1kg  -  10 pack", f_body),
        ("Haldi 2 packet", f_dev),
        ("Delivery: kal subah 9 baje", f_body),
    ]
    y = 100
    for text, f in lines:
        # slight per-line rotation for a hand-written feel
        line_img = Image.new("RGBA", (W - 80, 44), (0, 0, 0, 0))
        ld = ImageDraw.Draw(line_img)
        ld.text((0, 0), text, font=f, fill=(25, 25, 25, 255))
        angle = random.uniform(-1.2, 1.2)
        line_img = line_img.rotate(angle, resample=Image.BICUBIC, expand=False)
        img.paste(line_img, (55, y), line_img)
        y += 46
    # signature-ish scribble
    draw.text((60, H - 60), "— Patel", font=f_body, fill=(25, 25, 25))
    path = os.path.join(OUT, "chit_case3.png")
    img.save(path)
    print("wrote", path)
    return path


def make_pdf():
    """Minimal one-page PDF purchase order from Gupta Store (CUST-004)."""
    lines = [
        "PURCHASE ORDER  PO-2026-1187",
        "Gupta Store, Karol Bagh, New Delhi",
        "Date: 2026-12-04",
        "",
        "Please supply the following items:",
        "",
        "1. Britannia Good Day Biscuits 200g  -  30 packets",
        "2. Brooke Bond Red Label Tea 250g  -  15 packets",
        "3. Colgate MaxFresh Toothpaste 100g  -  25 tubes",
        "",
        "Delivery: 2026-12-05 morning. Payment: 7 days credit.",
        "Authorised: R. Gupta",
    ]
    content = []
    y = 760
    for line in lines:
        esc = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        size = 16 if line.startswith("PURCHASE") else 12
        content.append(f"BT /F1 {size} Tf 50 {y} Td ({esc}) Tj ET")
        y -= 26
    stream = "\n".join(content).encode("latin-1")
    objects = []
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>")
    objects.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                   b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>")
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    objects.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf += b"%d 0 obj\n" % i + obj + b"\nendobj\n"
    xref_pos = len(pdf)
    pdf += b"xref\n0 %d\n" % (len(objects) + 1)
    pdf += b"0000000000 65535 f \n"
    for off in offsets:
        pdf += b"%010d 00000 n \n" % off
    pdf += (b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
            % (len(objects) + 1, xref_pos))
    path = os.path.join(OUT, "po_case4.pdf")
    with open(path, "wb") as f:
        f.write(pdf)
    print("wrote", path)
    return path


if __name__ == "__main__":
    make_chit()
    make_pdf()
