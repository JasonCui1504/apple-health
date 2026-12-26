"""
Draws the HealthDash icons: a heartbeat line on a dark green square.

    scripts/app/icon.png                        the Mac app (rounded square with space around it)
    healthdash/web/static/apple-touch-icon.png  Safari "Add to Dock" and the iPhone home screen
    healthdash/web/static/icon-512.png          the same, bigger, for the web app manifest
    healthdash/web/phone/icon-180.png, icon-512.png   the blood pressure phone app: the same with "BP" on it

The web icons are plain full squares: Safari and the iPhone round the corners themselves.
Run it again after changing a color:  python scripts/app/draw_icon.py
(If you change the colors, change them in healthdash/web/static/favicon.svg too.)
"""

from pathlib import Path

from PIL import Image, ImageDraw

LINE_COLOR = (124, 176, 141)      # muted sage green, like the other icons in the Dock
TOP_COLOR = (27, 38, 31)          # the background fades from this at the top...
BOTTOM_COLOR = (16, 21, 18)       # ...to this at the bottom
DRAW_SIZE = 4096                  # draw big, then shrink, for smooth edges

# The heartbeat line, on a 1024 x 1024 grid.
LINE_POINTS = [(250, 540), (400, 540), (450, 430), (520, 690), (590, 330), (650, 540), (775, 540)]
LINE_WIDTH = 38

# "BP", drawn as thick lines (so no font is needed): the straight parts, then each letter's round parts as
# half circles [left, top, right, bottom] joined to the stem by straight lines.
LETTER_COLOR = (234, 243, 236)
LETTER_WIDTH = 32
LETTER_LINES = [[(397, 672), (397, 822)], [(397, 672), (442, 672)], [(397, 744), (447, 744)], [(397, 822), (447, 822)],
                [(547, 672), (547, 822)], [(547, 672), (590, 672)], [(547, 756), (590, 756)]]
LETTER_CURVES = [(406, 672, 478, 744), (408, 744, 486, 822), (548, 672, 632, 756)]


def mix(color_a, color_b, amount):
    """A color part-way between color_a (amount 0) and color_b (amount 1)."""
    result = []
    for index in range(3):
        result.append(round(color_a[index] + (color_b[index] - color_a[index]) * amount))
    return tuple(result)


def draw_letters(drawing, scale):
    half = LETTER_WIDTH * scale / 2
    for start, end in LETTER_LINES:
        start = [start[0] * scale, start[1] * scale]
        end = [end[0] * scale, end[1] * scale]
        drawing.line([*start, *end], fill=LETTER_COLOR, width=round(half * 2))
        for x, y in [start, end]:
            drawing.ellipse([x - half, y - half, x + half, y + half], fill=LETTER_COLOR)
    for left, top, right, bottom in LETTER_CURVES:
        box = [left * scale - half, top * scale - half, right * scale + half, bottom * scale + half]
        drawing.arc(box, -90, 90, fill=LETTER_COLOR, width=round(half * 2))


def draw_icon(rounded_with_margin, letters=False):
    """Returns the icon as a DRAW_SIZE picture. rounded_with_margin: the Mac app's shape.
    letters: moves the heartbeat up and writes "BP" under it."""
    big = DRAW_SIZE
    scale = big / 1024

    # The background: a top-to-bottom fade.
    fade = Image.new("RGB", (big, big))
    fade_drawing = ImageDraw.Draw(fade)
    for y in range(big):
        fade_drawing.line([(0, y), (big, y)], fill=mix(TOP_COLOR, BOTTOM_COLOR, y / big))

    if rounded_with_margin:
        # macOS app icons are a rounded square with empty space around it.
        margin = 100 * scale
        shape = Image.new("L", (big, big), 0)
        ImageDraw.Draw(shape).rounded_rectangle([margin, margin, big - margin, big - margin],
                                                radius=185 * scale, fill=255)
        icon = Image.new("RGBA", (big, big), (0, 0, 0, 0))
        icon.paste(fade, (0, 0), shape)
        line_scale = scale
        line_shift = 0
    else:
        # Web icons fill the whole square, and the line is drawn a bit bigger to fill it.
        icon = fade.convert("RGBA")
        line_scale = scale * 1.15
        line_shift = (big - 1024 * line_scale) / 2   # keeps the bigger line centered

    points = []
    for x, y in LINE_POINTS:
        points.append((x * line_scale + line_shift, y * line_scale + line_shift - (130 * scale if letters else 0)))
    drawing = ImageDraw.Draw(icon)
    width = round(LINE_WIDTH * line_scale)
    drawing.line(points, fill=LINE_COLOR, width=width, joint="curve")
    radius = width // 2
    for x, y in [points[0], points[-1]]:   # round ends
        drawing.ellipse([x - radius, y - radius, x + radius, y + radius], fill=LINE_COLOR)
    if letters:
        draw_letters(drawing, scale)
    return icon


if __name__ == "__main__":
    repo = Path(__file__).parent.parent.parent
    static = repo / "healthdash" / "web" / "static"
    draw_icon(True).resize((1024, 1024), Image.LANCZOS).save(repo / "scripts" / "app" / "icon.png")
    web_icon = draw_icon(False).convert("RGB")   # no see-through parts: iPhones would show them black
    web_icon.resize((180, 180), Image.LANCZOS).save(static / "apple-touch-icon.png")
    web_icon.resize((512, 512), Image.LANCZOS).save(static / "icon-512.png")
    phone = repo / "healthdash" / "web" / "phone"
    phone_icon = draw_icon(False, letters=True).convert("RGB")
    phone_icon.resize((180, 180), Image.LANCZOS).save(phone / "icon-180.png")
    phone_icon.resize((512, 512), Image.LANCZOS).save(phone / "icon-512.png")
    print("Drew the icons.")
