"""Draws FloorVox's app icons (PWA install, home screen, Apple touch) with Pillow.

A navy tile with five white sound-wave bars and one amber bar: a voice signal on the floor.
Run once after changing the design: uv run python -m scripts.make_icons
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parents[1] / "web" / "static" / "icons"
NAVY = (19, 41, 75)  # theme_color #13294B
WHITE = (255, 255, 255)
AMBER = (245, 166, 35)
BARS = (0.35, 0.6, 0.9, 0.6, 0.35)  # bar heights as a share of the drawing area


class IconMaker:
    def __init__(self, out: Path = OUT) -> None:
        self._out = out

    def draw(self, size: int, maskable: bool = False) -> Image.Image:
        image = Image.new("RGB", (size, size), NAVY)
        pen = ImageDraw.Draw(image)
        # Maskable icons may be cropped to a circle: keep the bars inside the middle 60%.
        area = size * (0.6 if maskable else 0.72)
        left = (size - area) / 2
        width = area / (len(BARS) * 2 - 1)
        for i, share in enumerate(BARS):
            height = area * share
            x = left + i * 2 * width
            y = (size - height) / 2
            pen.rounded_rectangle(
                (x, y, x + width, y + height),
                radius=width / 2,
                fill=AMBER if i == 2 else WHITE,
            )
        return image

    def write_all(self) -> list[Path]:
        self._out.mkdir(parents=True, exist_ok=True)
        files = {
            "icon-192.png": self.draw(192),
            "icon-512.png": self.draw(512),
            "icon-maskable-512.png": self.draw(512, maskable=True),
            "apple-touch-icon.png": self.draw(180),
        }
        for name, image in files.items():
            image.save(self._out / name, optimize=True)
        return [self._out / name for name in files]


if __name__ == "__main__":
    for path in IconMaker().write_all():
        print(path.relative_to(OUT.parents[2]))
