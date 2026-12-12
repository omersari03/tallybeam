"""Draw the TallyBeam icon (four tally marks crossed by an I-beam) into desktop/assets.

Every size is drawn separately so the strokes stay legible at 16 px.
Run: python desktop/packaging/make_icon.py
"""

from pathlib import Path
import math
from PIL import Image, ImageDraw

ASSETS = Path(__file__).resolve().parents[1] / "assets"
BACKGROUND, MARK, BEAM = "#26222B", "#FFFFFF", "#E8434C"
GRID = 256  # design units
MARKS_X = (83, 113, 143, 173)
MARKS_X_SMALL = (72, 104, 136, 168)  # whole pixels at 16 px
MARKS_Y = (60, 196)
BEAM_LINE = ((33, 176), (223, 80))


def beam_parts(width, flange):
    """Web plus the two end flanges of an I-beam laid across the marks."""
    (x0, y0), (x1, y1) = BEAM_LINE
    length = math.dist(*BEAM_LINE)
    nx, ny = -(y1 - y0) / length * flange / 2, (x1 - x0) / length * flange / 2
    return [(BEAM_LINE, width)] + [(((x - nx, y - ny), (x + nx, y + ny)), width) for x, y in BEAM_LINE]


def settings(size):
    if size <= 24:
        return dict(marks=MARKS_X_SMALL, mark=16, beam=24, flange=0, halo=12)
    if size <= 48:
        return dict(marks=MARKS_X, mark=17, beam=20, flange=46, halo=16)
    return dict(marks=MARKS_X, mark=16, beam=18, flange=52, halo=16)


def render(size):
    s = settings(size)
    scale = 8 if size <= 256 else 4
    k = size * scale / GRID
    image = Image.new("RGBA", (size * scale,) * 2, (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    def line(points, width, color):
        (x0, y0), (x1, y1) = points
        r = width / 2
        draw.line([x0 * k, y0 * k, x1 * k, y1 * k], fill=color, width=round(width * k))
        for x, y in points:
            draw.ellipse([(x - r) * k, (y - r) * k, (x + r) * k, (y + r) * k], fill=color)

    draw.rounded_rectangle([4 * k, 4 * k, 252 * k, 252 * k], radius=58 * k, fill=BACKGROUND)
    for x in s["marks"]:
        line(((x, MARKS_Y[0]), (x, MARKS_Y[1])), s["mark"], MARK)
    parts = beam_parts(s["beam"], s["flange"]) if s["flange"] else [(BEAM_LINE, s["beam"])]
    for points, width in parts:
        line(points, width + s["halo"], BACKGROUND)
    for points, width in parts:
        line(points, width, BEAM)
    return image.resize((size, size), Image.Resampling.LANCZOS)


def svg():
    s = settings(256)

    def line(points, width, color):
        (x0, y0), (x1, y1) = points
        return (
            f'<line x1="{x0:.1f}" y1="{y0:.1f}" x2="{x1:.1f}" y2="{y1:.1f}" stroke="{color}" '
            f'stroke-width="{width}" stroke-linecap="round"/>'
        )

    parts = beam_parts(s["beam"], s["flange"])
    body = [f'<rect x="4" y="4" width="248" height="248" rx="58" fill="{BACKGROUND}"/>']
    body += [line(((x, MARKS_Y[0]), (x, MARKS_Y[1])), s["mark"], MARK) for x in s["marks"]]
    body += [line(points, width + s["halo"], BACKGROUND) for points, width in parts]
    body += [line(points, width, BEAM) for points, width in parts]
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256" role="img" aria-label="TallyBeam">\n'
        + "\n".join(body)
        + "\n</svg>\n"
    )


def main():
    sizes = (16, 20, 24, 32, 40, 48, 64, 128, 256)
    frames = [render(size) for size in sizes]
    frames[-1].save(
        ASSETS / "brand.ico",
        format="ICO",
        sizes=[(n, n) for n in sizes],
        append_images=frames[:-1],
        bitmap_format="png",
    )
    render(512).save(ASSETS / "brand.png", optimize=True)
    (ASSETS / "brand.svg").write_text(svg(), encoding="utf-8")


if __name__ == "__main__":
    main()
