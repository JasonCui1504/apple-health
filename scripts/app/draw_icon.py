"""
Draws scripts/app/icon.png, the HealthDash app icon: a heartbeat line on a dark green square.
Run it again after changing a color:  python scripts/app/draw_icon.py
"""

from pathlib import Path

from PIL import Image, ImageDraw

LINE_COLOR = (124, 176, 141)      # muted sage green, like the other icons in the Dock
TOP_COLOR = (27, 38, 31)          # the background fades from this at the top...
BOTTOM_COLOR = (16, 21, 18)       # ...to this at the bottom
SIZE = 1024
SCALE = 4                         # draw 4 times bigger, then shrink, for smooth edges


def mix(color_a, color_b, amount):
    """A color part-way between color_a (amount 0) and color_b (amount 1)."""
    result = []
    for index in range(3):
        result.append(round(color_a[index] + (color_b[index] - color_a[index]) * amount))
    return tuple(result)


def draw_icon(path):
    big = SIZE * SCALE
    margin = 100 * SCALE          # macOS icons leave space around the square
    corner = 185 * SCALE

    # The background: a top-to-bottom fade, cut to a rounded square.
    fade = Image.new("RGB", (big, big))
    fade_drawing = ImageDraw.Draw(fade)
    for y in range(big):
        fade_drawing.line([(0, y), (big, y)], fill=mix(TOP_COLOR, BOTTOM_COLOR, y / big))
    shape = Image.new("L", (big, big), 0)
    ImageDraw.Draw(shape).rounded_rectangle([margin, margin, big - margin, big - margin], radius=corner, fill=255)
    icon = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    icon.paste(fade, (0, 0), shape)

    # The heartbeat line, with round ends.
    points = []
    for x, y in [(250, 540), (400, 540), (450, 430), (520, 690), (590, 330), (650, 540), (775, 540)]:
        points.append((x * SCALE, y * SCALE))
    drawing = ImageDraw.Draw(icon)
    width = 38 * SCALE
    drawing.line(points, fill=LINE_COLOR, width=width, joint="curve")
    radius = width // 2
    for x, y in [points[0], points[-1]]:
        drawing.ellipse([x - radius, y - radius, x + radius, y + radius], fill=LINE_COLOR)

    icon.resize((SIZE, SIZE), Image.LANCZOS).save(path)


if __name__ == "__main__":
    draw_icon(Path(__file__).parent / "icon.png")
