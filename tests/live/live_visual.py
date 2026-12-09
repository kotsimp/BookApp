"""
live_visual.py - Books made of pictures, on an isolated copy with the real Gemini keys (never printed): a scanned book
(page images of printed text: Gemini Vision reads them, then the text is translated), a digital comic (real text in
its balloons: the free engine's draft, polished by Gemini) and a scanned comic (balloons in a picture: Gemini Vision
finds and translates them), each downloaded as PDF, the comics also as CBZ and EPUB. The pictures are drawn here.
Run: python tests/live/live_visual.py
"""
import io
import re
import sys
import textwrap
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from livebooks import BOOK_ONE  # noqa: E402
from livelib import (Server, check, copy_app, has_greek, pdf_text, real_keys, remove, summary, translate,  # noqa: E402
                     upload_full, wait_job)

T0 = time.time()
FONTS = [r"C:\Windows\Fonts\arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
         "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"]


def font(size):
    from PIL import ImageFont
    for f in FONTS:
        if Path(f).exists():
            return ImageFont.truetype(f, size)
    return ImageFont.load_default()


def png(img) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def pdf_of_images(images) -> bytes:
    import fitz
    doc = fitz.open()
    for img in images:
        page = doc.new_page(width=img.width * 72 / 150, height=img.height * 72 / 150)
        page.insert_image(page.rect, stream=png(img))
    data = doc.tobytes()
    doc.close()
    return data


def scanned_book() -> bytes:
    """Two pages of printed text, as a scanner makes them (pictures only, no text layer)."""
    from PIL import Image, ImageDraw
    pages, paras = [], BOOK_ONE[:9]
    for chunk in (paras[:5], paras[5:]):
        img = Image.new("RGB", (1240, 1754), "white")
        d = ImageDraw.Draw(img)
        y = 140
        for p in chunk:
            for line in textwrap.wrap(p, 62):
                d.text((120, y), line, fill=(20, 20, 20), font=font(30))
                y += 42
            y += 28
        pages.append(img)
    return pdf_of_images(pages)


BALLOONS = [("Where is the keeper?", "The storm is coming!"),
            ("He went out to sea with a lantern.", "Then we must keep the light turning!")]


def scanned_comic() -> bytes:
    """Two comic pages: coloured panels, figures, and speech balloons with English text, all one picture."""
    from PIL import Image, ImageDraw
    pages = []
    for first, second in BALLOONS:
        img = Image.new("RGB", (1200, 1700), (250, 246, 236))
        d = ImageDraw.Draw(img)
        for top, colour in ((60, (170, 205, 235)), (880, (235, 200, 160))):
            d.rectangle((60, top, 1140, top + 760), fill=colour, outline="black", width=6)
            d.ellipse((480, top + 420, 640, top + 580), fill=(240, 210, 180), outline="black", width=4)  # a head
            d.rectangle((500, top + 580, 620, top + 740), fill=(80, 90, 140), outline="black", width=4)
        for (x, y), text in (((140, 110), first), ((140, 930), second)):
            d.ellipse((x, y, x + 720, y + 300), fill="white", outline="black", width=5)
            d.polygon([(x + 420, y + 280), (x + 470, y + 420), (x + 500, y + 285)], fill="white", outline="black")
            lines = textwrap.wrap(text, 18)
            for k, line in enumerate(lines):
                d.text((x + 110, y + 95 + k * 58), line, fill="black", font=font(48))
        pages.append(img)
    return pdf_of_images(pages)


def digital_comic() -> bytes:
    """A comic page drawn with real text in its balloons (a PDF made by a comics program)."""
    import fitz
    doc = fitz.open()
    for first, second in BALLOONS:
        page = doc.new_page(width=600, height=850)
        for top, colour in ((30, (0.67, 0.8, 0.92)), (440, (0.92, 0.78, 0.63))):
            page.draw_rect(fitz.Rect(30, top, 570, top + 380), color=(0, 0, 0), fill=colour, width=3)
            page.draw_oval(fitz.Rect(240, top + 210, 320, top + 290), color=(0, 0, 0), fill=(0.94, 0.82, 0.7), width=2)
        for (x, y), text in (((70, 55), first), ((70, 465), second)):
            box = fitz.Rect(x, y, x + 360, y + 150)
            page.draw_oval(box, color=(0, 0, 0), fill=(1, 1, 1), width=2.5)
            page.insert_textbox(fitz.Rect(x + 55, y + 40, x + 305, y + 120), text, fontsize=17, fontname="helv",
                                align=1)
    data = doc.tobytes()
    doc.close()
    return data


keys = real_keys()
if not check("the real Gemini keys are there (config/settings.json)", len(keys) >= 1, len(keys)):
    sys.exit(1)
WORK, APP = copy_app("visual", {"gemini_api_keys": keys})
srv = Server(APP, WORK / "server.log")
try:
    print("\n=== A scanned book ===", flush=True)
    up = upload_full(srv, "Kerran Point scanned.pdf", scanned_book())
    check("recognised as scanned (pictures only)", up.get("is_scanned") is True, up)
    translate(srv, up["job_id"], read_scanned_text=True)
    js, steps = wait_job(srv, up["job_id"], timeout=1500)
    check("read by Gemini Vision and translated: done", js.get("status") == "done",
          (js.get("status"), js.get("error"), steps[-3:]))
    text = (srv.req("GET", f"/api/jobs/{up['job_id']}/text")[2] or {}).get("translated_text") or ""
    check("the translation: Greek, from the pages' text", has_greek(text, 400) and "lighthouse" not in text.lower(),
          text[:200])
    st, _, _, pdf = srv.req("GET", f"/api/download/{up['job_id']}?format=pdf")
    check("its PDF downloads", st == 200 and pdf[:4] == b"%PDF", st)

    for name, data, kind in (("Keeper comic.pdf", digital_comic(), "digital"),
                             ("Keeper scanned comic.pdf", scanned_comic(), "scanned")):
        print(f"\n=== A {kind} comic ===", flush=True)
        up = upload_full(srv, name, data)
        if kind == "scanned":
            check("a scanned comic: recognised as pictures only", up.get("is_scanned") is True, up)
        translate(srv, up["job_id"], layout_mode="comic", read_scanned_text=False)
        js, steps = wait_job(srv, up["job_id"], timeout=1500)
        check(f"the {kind} comic: done", js.get("status") == "done", (js.get("status"), js.get("error"), steps[-3:]))
        check(f"the {kind} comic: no balloon left untranslated", "untranslated" not in (js.get("current_step") or "").lower()
              and "free engine" not in (js.get("current_step") or ""), js.get("current_step"))
        st, _, _, pdf = srv.req("GET", f"/api/download/{up['job_id']}?format=pdf")
        words = pdf_text(pdf) if st == 200 and pdf[:4] == b"%PDF" else ""
        check(f"the {kind} comic's PDF: its balloons in Greek", has_greek(words, 30)
              and not re.search(r"Where is the keeper|lantern", words), (st, words[:200]))
        for fmt in ("cbz", "epub"):
            st, _, _, arc = srv.req("GET", f"/api/download/{up['job_id']}?format={fmt}", timeout=600)
            check(f"the {kind} comic as {fmt.upper()}", st == 200 and arc[:2] == b"PK" and len(arc) > 20000, (st, len(arc)))
    check("no error in the server log", "Traceback (most recent call last)" not in srv.log_text(),
          re.findall(r"Traceback.*\n.*\n.*\n.*", srv.log_text())[:1])
finally:
    srv.stop()
    print("work deleted:", remove(WORK), flush=True)
ok = summary(T0)
sys.exit(0 if ok else 1)
