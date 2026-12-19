"""Cross-platform font helpers."""

from __future__ import annotations

from PyQt6.QtGui import QFont, QFontDatabase


def monospace_font(pixel_size: int = 11) -> QFont:
    """Return the platform's fixed-width system font at the given pixel size.

    A stylesheet ``font-family: monospace`` only resolves on Linux; macOS has
    no font family named "Monospace", so Qt falls back to a proportional font
    and logs a warning. The system fixed font is Consolas on Windows, Menlo /
    SF Mono on macOS and the fontconfig monospace font on Linux.

    :param pixel_size: Font size in pixels.
    :return: A fixed-width QFont.
    """
    font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
    font.setPixelSize(pixel_size)
    return font
