"""Exercise the actual GTK window without a desktop session."""

from pathlib import Path
import subprocess
import sys
import tempfile
import time

from PIL import Image, ImageChops
from reportlab.pdfgen.canvas import Canvas

from wayland import Display


def make_pdf(path):
    pdf = Canvas(str(path))
    for width, height, color in [
        (200, 400, "red"),
        (400, 200, "blue"),
        (300, 300, "lime"),
    ]:
        pdf.setPageSize((width, height))
        pdf.setFillColor(color)
        pdf.rect(width / 4, height / 4, width / 2, height / 2, stroke=0, fill=1)
        pdf.showPage()
    pdf.save()


def expect(display, size, paper, color):
    expected = Image.new("RGB", size, "black")
    expected.paste("white", paper)
    x, y, right, bottom = paper
    dx, dy = (right - x) // 4, (bottom - y) // 4
    expected.paste(color, (x + dx, y + dy, right - dx, bottom - dy))

    # Process input even when the expected result is an unchanged frame.
    deadline = time.monotonic() + 5
    display.pump(0.08)
    while True:
        actual = display.image
        if actual and actual.size == size:
            diff = ImageChops.difference(actual, expected).getbbox()
            if diff is None:
                return
            reason = f"different pixels in {diff}"
        else:
            reason = f"actual size {actual.size if actual else None}"
        if time.monotonic() >= deadline:
            raise AssertionError(f"Expected {color} page at {size}, {reason}")
        display.pump(0.02)


def test_window(display):
    display.resize(640, 480)
    first = ((640, 480), (200, 0, 440, 480), "red")
    second = ((640, 480), (0, 80, 640, 400), "blue")
    third = ((640, 480), (80, 0, 560, 480), "lime")
    expect(display, *first)

    # Linux input event codes, as sent by wl_keyboard.
    left, right, up, down = 105, 106, 103, 108
    page_up, page_down, home, end = 104, 109, 102, 107
    for code, page in [
        (left, first),
        (end, third),
        (end, third),
        (left, second),
        (right, third),
        (page_down, third),
        (up, second),
        (page_up, first),
        (down, second),
        (left, first),
        (page_down, second),
    ]:
        display.key(code)
        expect(display, *page)

    for button in (272, 273):
        display.click(button)
        expect(display, *second)
    for delta in (10, -10):
        display.scroll(delta)
        expect(display, *second)

    display.resize(800, 400)
    expect(display, (800, 400), (0, 0, 800, 400), "blue")
    display.resize(400, 640)
    expect(display, (400, 640), (0, 220, 400, 420), "blue")
    display.key(home)
    expect(display, (400, 640), (40, 0, 360, 640), "red")


def run(binary):
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "mixed sizes #1.pdf"
        for args in ([], [path], [__file__], [path, path]):
            result = subprocess.run([binary, *args], capture_output=True, timeout=5)
            assert result.returncode == 1 and result.stderr, args
        make_pdf(path)
        q, escape = 16, 1
        for quit_key in (q, escape):
            with Display(binary, path) as display:
                expect(display, (960, 720), (300, 0, 660, 720), "red")
                if quit_key == q:
                    test_window(display)
                display.key(quit_key)
                assert display.app.wait(timeout=5) == 0
    print("Wayland end-to-end tests passed")


if __name__ == "__main__":
    run(sys.argv[1] if len(sys.argv) > 1 else "target/debug/showpdf")
