"""One palette and one font family (IBM Plex, OFL 1.1) for every showcase asset."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SHOWCASE = ROOT / "showcase"
VIDEO = SHOWCASE / "video"
FONTS = VIDEO / "fonts"
BUILD = SHOWCASE / ".build"
VIDEOS = SHOWCASE / "videos"
STILLS = SHOWCASE / "stills"
REPO = "github.com/Wassbdr/slacheck"

BG = "#0d1321"
PANEL = "#162036"
LINE = "#33415c"
INK = "#e6ebf5"
MUTED = "#94a3b8"
ACCENT = "#5cc8ff"
OK = "#5bd6a0"
BAD = "#ff6b6b"
WARN = "#f2c14e"

SANS = "IBM Plex Sans"
MONO = "IBM Plex Mono"
SANS_REGULAR = FONTS / "IBMPlexSans-Regular.ttf"
SANS_MEDIUM = FONTS / "IBMPlexSans-Medium.ttf"
SANS_SEMIBOLD = FONTS / "IBMPlexSans-SemiBold.ttf"
MONO_REGULAR = FONTS / "IBMPlexMono-Regular.ttf"
MONO_SEMIBOLD = FONTS / "IBMPlexMono-SemiBold.ttf"

TERMINAL_THEME = {
    "name": "slacheck",
    "background": BG, "foreground": INK, "selection": LINE, "cursor": ACCENT,
    "black": BG, "red": BAD, "green": OK, "yellow": WARN,
    "blue": ACCENT, "magenta": "#b9a5ff", "cyan": ACCENT, "white": INK,
    "brightBlack": "#64748b", "brightRed": BAD, "brightGreen": OK, "brightYellow": WARN,
    "brightBlue": ACCENT, "brightMagenta": "#b9a5ff", "brightCyan": ACCENT,
    "brightWhite": "#ffffff",
}


def rgb(color: str) -> tuple[int, int, int]:
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))  # type: ignore[return-value]


def register_matplotlib_fonts() -> None:
    from matplotlib import font_manager

    for path in FONTS.glob("*.ttf"):
        font_manager.fontManager.addfont(str(path))
