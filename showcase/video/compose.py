"""Edit terminal captures into a video: retimed typing, camera moves, highlights, captions."""

from __future__ import annotations

import math
import re
import subprocess
from dataclasses import dataclass, field
from functools import cache, lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from theme import ACCENT, BG, INK, LINE, MONO_REGULAR, MUTED, PANEL, SANS_MEDIUM, SANS_SEMIBOLD, rgb

SRC_W, SRC_H, PADDING = 2560, 1440, 60


def ease(x: float) -> float:
    x = min(1.0, max(0.0, x))
    return x * x * x * (x * (6 * x - 15) + 10)


@cache
def font(path: Path, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(path), size)


class Capture:
    """Frames and final screen text of one recorded command."""

    def __init__(self, directory: Path, name: str) -> None:
        raw = subprocess.run(
            ["ffmpeg", "-loglevel", "error", "-i", str(directory / f"{name}.mp4"),
             "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
            check=True, capture_output=True,
        ).stdout
        frames = np.frombuffer(raw, np.uint8).reshape(-1, SRC_H, SRC_W, 3)
        screens = re.split(r"\n─+\n", (directory / f"{name}.txt").read_text())
        self.rows = [screen for screen in screens if screen.strip()][-1].split("\n")
        self.pitch = (SRC_H - 2 * PADDING) / len(self.rows)
        used = [i for i, row in enumerate(self.rows) if row.strip()]
        ink = np.nonzero((np.abs(frames[-1].astype(int) - rgb(BG)).sum(axis=2) > 60).any(axis=0))[0]
        longest = max(len(self.rows[i].rstrip()) for i in used)
        self.char = (ink[-1] + 1 - PADDING) / longest
        typed = 1
        while self.rows[typed].startswith(">"):
            typed += 1
        below = PADDING + int(self.pitch * typed) + 6
        background = np.array(rgb(BG), int)
        blank = [
            not (np.abs(frame[below:].astype(int) - background).sum(axis=2) > 60).any()
            for frame in frames
        ]
        output = max(i for i, empty in enumerate(blank) if empty) + 1
        start = output - 1
        while start and blank[start - 1]:
            start -= 1
        while start + 1 < output and not np.any(frames[start + 1] != frames[start]):
            start += 1
        end = len(frames) - 1
        while end > output and not np.any(frames[end] != frames[end - 1]):
            end -= 1
        self.typing = frames[start:output]
        self.output = frames[output:end + 1]
        self.fps = 25.0
        width = min(float(SRC_W), max(
            2 * PADDING + self.char * longest,
            (2 * PADDING + self.pitch * (used[-1] + 4)) * 16 / 9,
            SRC_W / 1.75,
        ))
        self.home = (0.0, 0.0, width, width * 9 / 16)

    def row(self, pattern: str) -> int:
        return next(i for i, row in enumerate(self.rows) if re.search(pattern, row))

    def box(self, pattern: str, group: int = 0, pad: int = 14) -> tuple[int, int, int, int]:
        """Source pixel box of the first screen row match (or one of its groups)."""
        i = self.row(pattern)
        match = re.search(pattern, self.rows[i])
        assert match
        x0 = PADDING + self.char * match.start(group)
        x1 = PADDING + self.char * match.end(group)
        y0 = PADDING + self.pitch * i
        return (int(x0 - pad), int(y0 - pad / 2), int(x1 + pad), int(y0 + self.pitch + pad / 2))

    def rows_box(self, first: str, last: str, pad: int = 16) -> tuple[int, int, int, int]:
        a, b = self.row(first), self.row(last)
        width = max(len(self.rows[i].rstrip()) for i in range(a, b + 1))
        return (
            PADDING - pad, int(PADDING + self.pitch * a - pad / 2),
            int(PADDING + self.char * width + pad), int(PADDING + self.pitch * (b + 1) + pad / 2),
        )


Box = tuple[int, int, int, int]
Rect = tuple[float, float, float, float]


@dataclass
class Shot:
    """One command on a timeline. Times are seconds from the start of the shot."""

    capture: Capture | None
    duration: float
    type_seconds: float = 1.6
    lead: float = 0.5
    camera: list[tuple[float, Box | None]] = field(default_factory=list)
    highlights: list[tuple[float, float, Box]] = field(default_factory=list)
    captions: list[tuple[float, float, str]] = field(default_factory=list)
    card: Image.Image | None = None

    @property
    def output_at(self) -> float:
        return self.lead + self.type_seconds + 0.25

    def source(self, t: float) -> np.ndarray:
        assert self.capture is not None
        typing, output = self.capture.typing, self.capture.output
        if t < self.lead:
            return typing[0]
        if t < self.lead + self.type_seconds:
            return typing[int((t - self.lead) / self.type_seconds * (len(typing) - 1))]
        if t < self.output_at:
            return typing[-1]
        return output[min(len(output) - 1, int((t - self.output_at) * self.capture.fps))]

    def view(self, t: float) -> tuple[float, float, float, float]:
        """Interpolated camera rectangle in source pixels, kept at 16:9."""
        assert self.capture is not None
        full = self.capture.home
        keys = [(0.0, None), *self.camera] if not self.camera or self.camera[0][0] > 0 else self.camera
        cap = self.capture
        rects = [
            (at, full if box is None else fit(box, cap.rows, cap.char, cap.pitch))
            for at, box in keys
        ]
        for (t0, a), (t1, b) in zip(rects, rects[1:], strict=False):
            if t <= t1:
                span = min(1.2, t1 - t0)
                k = ease((t - (t1 - span)) / span) if span else 1.0
                return tuple(p + (q - p) * k for p, q in zip(a, b, strict=True))  # type: ignore[return-value]
        return rects[-1][1]


def fit(box: Box, rows: list[str], char: float, pitch: float, margin: int = 70) -> Rect:
    """16:9 view of the padded box that never cuts a line.

    The view starts at the left edge on a row boundary and is widened until
    every row it shows fits to its last character. Zoom is capped at 1.75x.
    """
    y0, y1 = box[1] - margin, box[3] + margin
    width = min(max(box[2] + margin, (y1 - y0) * 16 / 9, SRC_W / 1.75), float(SRC_W))
    while True:
        height = width * 9 / 16
        top = min(max(0.0, (y0 + y1) / 2 - height * 0.4), SRC_H - height)
        first = max(0, round((top - PADDING) / pitch))
        top = max(0.0, min(PADDING + first * pitch - PADDING / 2, SRC_H - height))
        if top > 0:
            first = max(first, math.ceil((top - PADDING) / pitch))
        last = min(len(rows), math.ceil((top + height - PADDING) / pitch))
        longest = max((len(row.rstrip()) for row in rows[first:last]), default=0)
        needed = min(float(SRC_W), PADDING + char * longest + margin)
        if needed <= width:
            return (0.0, top, width, top + height)
        width = needed


def caption_layer(text: str, size: tuple[int, int]) -> Image.Image:
    width, height = size
    scale = width / 1920
    face = font(SANS_MEDIUM, round(40 * scale))
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    text_width = draw.textlength(text, font=face)
    pad_x, box_h = round(34 * scale), round(84 * scale)
    x0 = (width - text_width) / 2 - pad_x
    y0 = height - box_h - round(64 * scale)
    draw.rounded_rectangle(
        (x0, y0, x0 + text_width + 2 * pad_x, y0 + box_h), radius=round(16 * scale),
        fill=(*rgb(PANEL), 242), outline=rgb(LINE), width=max(1, round(2 * scale)),
    )
    draw.rounded_rectangle(
        (x0, y0 + round(18 * scale), x0 + round(6 * scale), y0 + box_h - round(18 * scale)),
        radius=3, fill=rgb(ACCENT),
    )
    draw.text((x0 + pad_x, y0 + box_h / 2), text, font=face, fill=rgb(INK), anchor="lm")
    return layer


@lru_cache(maxsize=256)
def scrim(size: tuple[int, int], alpha: float) -> Image.Image:
    """Mask that clears the band behind a caption so terminal text never runs under it."""
    width, height = size
    band, ramp = round(height * 0.2), round(height * 0.07)
    column = np.zeros(height, np.float32)
    column[height - band:] = 1.0
    column[height - band - ramp:height - band] = np.linspace(0, 1, ramp)
    mask = np.repeat((column * alpha * 255).astype(np.uint8)[:, None], width, axis=1)
    return Image.fromarray(mask, "L")


def card(title: str, lines: list[str], size: tuple[int, int] = (1920, 1080), kicker: str = "",
         footer: str = "") -> Image.Image:
    """A title or end card in the shared identity."""
    width, height = size
    scale = width / 1920
    image = Image.new("RGB", size, rgb(BG))
    draw = ImageDraw.Draw(image)
    x = round(160 * scale)
    y = round(height * 0.30)
    if kicker:
        draw.text((x, y - round(70 * scale)), kicker, font=font(MONO_REGULAR, round(30 * scale)),
                  fill=rgb(ACCENT))
    draw.text((x, y), title, font=font(SANS_SEMIBOLD, round(84 * scale)), fill=rgb(INK))
    y += round(150 * scale)
    draw.rectangle((x, y - round(22 * scale), x + round(120 * scale), y - round(16 * scale)),
                   fill=rgb(ACCENT))
    for line in lines:
        draw.text((x, y + round(10 * scale)), line, font=font(SANS_MEDIUM, round(44 * scale)),
                  fill=rgb(INK))
        y += round(72 * scale)
    if footer:
        draw.text((x, height - round(150 * scale)), footer,
                  font=font(MONO_REGULAR, round(34 * scale)), fill=rgb(MUTED))
    return image


def render_shot_frame(shot: Shot, t: float, size: tuple[int, int], cache: dict) -> Image.Image:
    if shot.card is not None:
        return shot.card if shot.card.size == size else shot.card.resize(size, Image.LANCZOS)
    source = shot.source(t)
    view = tuple(round(v, 1) for v in shot.view(t))
    glow = [
        (box, round(min(ease((t - a) / 0.35), ease((b - t) / 0.35)), 2))
        for a, b, box in shot.highlights if a <= t <= b
    ]
    captions = [
        (text, round(min(ease((t - a) / 0.3), ease((b - t) / 0.3)), 2))
        for a, b, text in shot.captions if a <= t <= b
    ]
    key = (id(shot), source.ctypes.data, view, tuple(glow), tuple(captions))
    if cache.get("key") == key:
        return cache["image"]
    frame = source
    for box, alpha in glow:
        if alpha <= 0:
            continue
        x0, y0, x1, y1 = box
        dimmed = frame.astype(np.float32)
        background = np.array(rgb(BG), np.float32)
        keep = dimmed[y0:y1, x0:x1].copy()
        dimmed = background + (dimmed - background) * (1 - 0.62 * alpha)
        dimmed[y0:y1, x0:x1] = keep
        frame = dimmed.astype(np.uint8)
    image = Image.fromarray(frame)
    draw = ImageDraw.Draw(image, "RGBA")
    for box, alpha in glow:
        draw.rounded_rectangle(box, radius=12, outline=(*rgb(ACCENT), int(255 * alpha)), width=4)
    # Blank the rows that the view only shows in part, so no line is cut in half.
    pitch = shot.capture.pitch
    top, bottom = view[1], view[3]
    first = PADDING + math.ceil((top - PADDING) / pitch - 0.05) * pitch
    last = PADDING + math.floor((bottom - PADDING) / pitch + 0.05) * pitch
    if top > PADDING and first > top:
        draw.rectangle((0, top, SRC_W, first), fill=rgb(BG))
    if last < bottom < SRC_H - PADDING:
        draw.rectangle((0, last, SRC_W, bottom), fill=rgb(BG))
    image = image.resize(size, Image.LANCZOS, box=view)
    if captions:
        image.paste(Image.new("RGB", size, rgb(BG)), (0, 0),
                    scrim(size, max(alpha for _, alpha in captions)))
    for text, alpha in captions:
        layer = caption_layer(text, size)
        if alpha < 1:
            layer.putalpha(layer.getchannel("A").point(lambda v, a=alpha: int(v * a)))
        offset = round((1 - alpha) * 14 * size[0] / 1920)
        image.paste(layer, (0, offset), layer)
    cache["key"], cache["image"] = key, image
    return image


def frames(shots: list[Shot], size: tuple[int, int], fps: int, fade: float = 0.45):
    """Yield RGB frames; consecutive shots overlap by a crossfade."""
    starts, at = [], 0.0
    for shot in shots:
        starts.append(at)
        at += shot.duration - fade
    total = at + fade
    caches: list[dict] = [{} for _ in shots]
    bar = rgb(ACCENT)
    for n in range(round(total * fps)):
        t = n / fps
        active = [i for i, s in enumerate(starts) if s <= t < s + shots[i].duration]
        image = render_shot_frame(shots[active[0]], t - starts[active[0]], size, caches[active[0]])
        if len(active) > 1:
            # Dip through the background: two terminals are never drawn over each other.
            k = (t - starts[active[1]]) / fade
            if k >= 0.5:
                image = render_shot_frame(
                    shots[active[1]], t - starts[active[1]], size, caches[active[1]],
                )
            image = Image.blend(image, Image.new("RGB", size, rgb(BG)), ease(1 - abs(2 * k - 1)))
        else:
            image = image.copy()
        if n < fps * 0.4:
            image = Image.blend(Image.new("RGB", size, rgb(BG)), image, ease(t / 0.4))
        draw = ImageDraw.Draw(image)
        thickness = max(3, round(6 * size[1] / 1080))
        draw.rectangle((0, size[1] - thickness, round(size[0] * t / total), size[1]), fill=bar)
        yield image


def encode_mp4(stream, path: Path, size: tuple[int, int], fps: int, crf: int = 20) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    encoder = subprocess.Popen(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
         "-s", f"{size[0]}x{size[1]}", "-r", str(fps), "-i", "-",
         "-c:v", "libx264", "-preset", "slow", "-crf", str(crf), "-pix_fmt", "yuv420p",
         "-movflags", "+faststart", str(path)],
        stdin=subprocess.PIPE,
    )
    assert encoder.stdin
    for image in stream:
        encoder.stdin.write(image.tobytes())
    encoder.stdin.close()
    if encoder.wait():
        raise SystemExit(f"ffmpeg failed writing {path}")


def encode_gif(stream, path: Path, size: tuple[int, int], fps: int, colors: int = 48) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    graph = (
        f"split[a][b];[a]palettegen=max_colors={colors}:stats_mode=diff[p];"
        "[b][p]paletteuse=dither=none:diff_mode=rectangle"
    )
    encoder = subprocess.Popen(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
         "-s", f"{size[0]}x{size[1]}", "-r", str(fps), "-i", "-", "-vf", graph, str(path)],
        stdin=subprocess.PIPE,
    )
    assert encoder.stdin
    for image in stream:
        encoder.stdin.write(image.tobytes())
    encoder.stdin.close()
    if encoder.wait():
        raise SystemExit(f"ffmpeg failed writing {path}")
