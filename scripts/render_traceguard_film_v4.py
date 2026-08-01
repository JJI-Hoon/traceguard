"""Render the evidence-first TraceGuard v4 picture lock.

The renderer deliberately separates synthetic factory reenactments from actual
TraceGuard and DataHub screens.  It produces a silent, caption-free 2:57 picture
lock; narration and manually reviewed captions are attached only after the
approved script and voice provenance are locked.
"""

from __future__ import annotations

import argparse
import math
import subprocess
from dataclasses import dataclass
from pathlib import Path

import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "work" / "video-v4"
CAPTURES = WORK / "captures"
LAYOUTS = WORK / "layouts"
CLIPS = WORK / "clips"
OUTPUTS = ROOT / "outputs"
ASSETS = ROOT / "assets" / "video-v2"
OLD_CAPTURES = ROOT / "work" / "video-v2" / "captures"
FFMPEG = Path(imageio_ffmpeg.get_ffmpeg_exe())

WIDTH = 1920
HEIGHT = 1080
FPS = 30
TOTAL_DURATION = 177.0

BG = "#06111a"
PANEL = "#0d1b29"
PANEL_2 = "#122438"
WHITE = "#f7fafc"
MUTED = "#9fb4c8"
CYAN = "#22d3ee"
BLUE = "#3b82f6"
GREEN = "#34d399"
AMBER = "#fbbf24"
RED = "#fb5d69"
ORANGE = "#ff6a3d"

FONT_REGULAR = Path("C:/Windows/Fonts/segoeui.ttf")
FONT_SEMIBOLD = Path("C:/Windows/Fonts/seguisb.ttf")
FONT_BOLD = Path("C:/Windows/Fonts/seguisb.ttf")
FONT_MONO = Path("C:/Windows/Fonts/consola.ttf")


@dataclass(frozen=True)
class Scene:
    key: str
    duration: float
    motion: str = "slow"


SCENES = (
    Scene("01-silent-failure", 8),
    Scene("02-synthetic-boundary", 12, "static"),
    Scene("03-training-proof", 12, "static"),
    Scene("04-datahub-properties", 10, "ui"),
    Scene("05-datahub-lineage", 10, "ui"),
    Scene("06-agent-resolved", 9, "ui"),
    Scene("07-lot002", 12, "ui"),
    Scene("08-model-scope", 9, "ui"),
    Scene("09-camera-control", 9, "ui"),
    Scene("10-agent-trace", 8, "ui"),
    Scene("11-human-approval", 11, "ui"),
    Scene("12-mock-mes", 8, "ui"),
    Scene("13-floor-actions", 8),
    Scene("14-writeback", 9, "ui"),
    Scene("15-model-quarantine", 6, "ui"),
    Scene("16-decision-document", 4, "ui"),
    Scene("17-benchmark-overview", 10, "static"),
    Scene("18-benchmark-detail", 12, "static"),
    Scene("19-ecosystem", 7, "static"),
    Scene("20-close", 3, "static"),
)


def run(command: list[str | Path]) -> None:
    print("$", " ".join(str(part) for part in command))
    subprocess.run([str(part) for part in command], cwd=ROOT, check=True)


def selected_font(size: int, *, bold: bool = False, mono: bool = False) -> ImageFont.FreeTypeFont:
    path = FONT_MONO if mono else FONT_BOLD if bold else FONT_REGULAR
    return ImageFont.truetype(str(path), size=size)


def wrap_lines(text: str, size: int, width_px: int, *, bold: bool = False) -> list[str]:
    font = selected_font(size, bold=bold)
    words = text.split()
    lines: list[str] = []
    current: list[str] = []
    probe = ImageDraw.Draw(Image.new("RGB", (2, 2)))
    for word in words:
        candidate = " ".join([*current, word])
        if not current or probe.textbbox((0, 0), candidate, font=font)[2] <= width_px:
            current.append(word)
        else:
            lines.append(" ".join(current))
            current = [word]
    if current:
        lines.append(" ".join(current))
    return lines


def draw_wrapped(
    draw: ImageDraw.ImageDraw,
    xy: tuple[int, int],
    text: str,
    *,
    size: int,
    width: int,
    fill: str = WHITE,
    bold: bool = False,
    spacing: int = 10,
) -> int:
    lines = wrap_lines(text, size, width, bold=bold)
    line_height = size + spacing
    font = selected_font(size, bold=bold)
    for index, line in enumerate(lines):
        draw.text((xy[0], xy[1] + index * line_height), line, font=font, fill=fill)
    return xy[1] + len(lines) * line_height


def rounded_panel(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    *,
    fill: str = PANEL,
    outline: str = "#20364c",
    radius: int = 28,
    width: int = 2,
) -> None:
    draw.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)


def pill(
    draw: ImageDraw.ImageDraw,
    xy: tuple[int, int],
    text: str,
    *,
    fill: str = "#123143",
    color: str = CYAN,
    size: int = 24,
) -> tuple[int, int, int, int]:
    font = selected_font(size, bold=True)
    bbox = draw.textbbox((0, 0), text, font=font)
    width = bbox[2] + 34
    height = bbox[3] - bbox[1] + 22
    box = (xy[0], xy[1], xy[0] + width, xy[1] + height)
    draw.rounded_rectangle(box, radius=height // 2, fill=fill, outline=color, width=2)
    draw.text((xy[0] + 17, xy[1] + 8), text, font=font, fill=color)
    return box


def brand(draw: ImageDraw.ImageDraw, *, footer: bool = True) -> None:
    draw.ellipse((62, 50, 84, 72), fill=ORANGE)
    draw.ellipse((91, 50, 113, 72), fill=CYAN)
    draw.text((128, 42), "TRACEGUARD", font=selected_font(30, bold=True), fill=WHITE)
    if footer:
        draw.text(
            (62, 1022),
            "Synthetic factory data · Actual TraceGuard/DataHub screens",
            font=selected_font(21),
            fill="#7089a0",
        )


def canvas() -> tuple[Image.Image, ImageDraw.ImageDraw]:
    image = Image.new("RGB", (WIDTH, HEIGHT), BG)
    draw = ImageDraw.Draw(image)
    for y in range(HEIGHT):
        mix = y / HEIGHT
        color = (6 + round(4 * mix), 17 + round(8 * mix), 26 + round(13 * mix))
        draw.line((0, y, WIDTH, y), fill=color)
    return image, draw


def cover(path: Path, size: tuple[int, int]) -> Image.Image:
    image = Image.open(path).convert("RGB")
    ratio = max(size[0] / image.width, size[1] / image.height)
    image = image.resize(
        (round(image.width * ratio), round(image.height * ratio)), Image.Resampling.LANCZOS
    )
    left = (image.width - size[0]) // 2
    top = (image.height - size[1]) // 2
    return image.crop((left, top, left + size[0], top + size[1]))


def contain(
    path: Path,
    size: tuple[int, int],
    background: str = "#08131d",
    crop: tuple[int, int, int, int] | None = None,
) -> Image.Image:
    image = Image.open(path).convert("RGB")
    if crop is not None:
        image = image.crop(crop)
    ratio = min(size[0] / image.width, size[1] / image.height)
    image = image.resize(
        (round(image.width * ratio), round(image.height * ratio)), Image.Resampling.LANCZOS
    )
    output = Image.new("RGB", size, background)
    output.paste(image, ((size[0] - image.width) // 2, (size[1] - image.height) // 2))
    return output


def paste_rounded(
    target: Image.Image,
    source: Image.Image,
    xy: tuple[int, int],
    *,
    radius: int = 22,
    outline: str = "#31506b",
) -> None:
    mask = Image.new("L", source.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, source.width, source.height), radius=radius, fill=255
    )
    border = Image.new("RGB", (source.width + 8, source.height + 8), outline)
    border_mask = Image.new("L", border.size, 0)
    ImageDraw.Draw(border_mask).rounded_rectangle(
        (0, 0, border.width, border.height), radius=radius + 4, fill=255
    )
    target.paste(border, (xy[0] - 4, xy[1] - 4), border_mask)
    target.paste(source, xy, mask)


def screen_label(draw: ImageDraw.ImageDraw, kind: str) -> None:
    mapping = {
        "traceguard": ("ACTUAL TRACEGUARD UI · SYNTHETIC DATA", CYAN),
        "datahub": ("ACTUAL DATAHUB CORE UI · SYNTHETIC METADATA", ORANGE),
        "github": ("ACTUAL PUBLIC GITHUB EVIDENCE", GREEN),
        "evidence": ("ACTUAL SOURCE + PUBLIC EVIDENCE", GREEN),
        "measured": ("PUBLIC MEASURED BENCHMARK EVIDENCE", GREEN),
    }
    text, color = mapping[kind]
    box = pill(draw, (WIDTH - 590, 42), text, fill="#0b1b27", color=color, size=20)
    if box[2] > WIDTH - 50:
        # This branch is defensive for future longer labels.
        pass


def photo_scene(
    source: Path,
    output: Path,
    *,
    headline: str,
    subhead: str,
    metric: str,
) -> None:
    image = cover(source, (WIDTH, HEIGHT)).convert("RGBA")
    image = ImageEnhance.Color(image).enhance(0.82)
    overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
    overlay_draw = ImageDraw.Draw(overlay)
    for x in range(WIDTH):
        alpha = round(225 * (1 - x / WIDTH) + 45 * x / WIDTH)
        overlay_draw.line((x, 0, x, HEIGHT), fill=(3, 10, 18, alpha))
    image.alpha_composite(overlay)
    draw = ImageDraw.Draw(image)
    brand(draw)
    pill(
        draw,
        (WIDTH - 520, 42),
        "SYNTHETIC FACTORY REENACTMENT",
        fill="#2b1716",
        color=ORANGE,
        size=20,
    )
    pill(
        draw,
        (WIDTH - 410, 98),
        "AI-GENERATED NARRATION",
        fill="#10273a",
        color=CYAN,
        size=18,
    )
    draw_wrapped(draw, (82, 236), headline, size=74, width=940, bold=True)
    draw_wrapped(draw, (86, 440), subhead, size=32, width=820, fill="#c8d7e5")
    rounded_panel(draw, (84, 650, 760, 805), fill="#07131fdc", outline="#32516b")
    draw.text((120, 680), metric, font=selected_font(40, bold=True), fill=WHITE)
    draw.text(
        (120, 744),
        "Synthetic event · no production deployment",
        font=selected_font(24),
        fill=MUTED,
    )
    image.convert("RGB").save(output, quality=96)


def boundary_scene(output: Path) -> None:
    image, draw = canvas()
    brand(draw)
    pill(
        draw,
        (WIDTH - 420, 130),
        "AI-GENERATED NARRATION",
        fill="#10273a",
        color=CYAN,
        size=18,
    )
    draw.text(
        (72, 130),
        "WHAT IS SYNTHETIC — AND WHAT ACTUALLY RUNS",
        font=selected_font(48, bold=True),
        fill=WHITE,
    )
    draw.text(
        (74, 196),
        "The factory story is simulated. The governed software workflow is real.",
        font=selected_font(29),
        fill=MUTED,
    )
    rounded_panel(draw, (70, 280, 930, 920), fill="#1f1716", outline=ORANGE)
    pill(draw, (112, 320), "SYNTHETIC FACTORY INPUTS", fill="#2b1716", color=ORANGE)
    synthetic = (
        "Factory reenactment and operator shots",
        "Camera observations and weld features",
        "MES, QMS, inventory, and shipment rows",
        "No camera hardware or image dataset",
        "No private company or production data",
    )
    for index, line in enumerate(synthetic):
        y = 410 + index * 88
        draw.ellipse((118, y + 10, 134, y + 26), fill=ORANGE)
        draw.text((160, y), line, font=selected_font(29), fill=WHITE)
    rounded_panel(draw, (990, 280, 1850, 920), fill="#0a2027", outline=CYAN)
    pill(draw, (1032, 320), "ACTUAL RUNNING SOFTWARE", fill="#0b2830", color=CYAN)
    actual = (
        "Trained logistic models v1 and v2",
        "DataHub Core lineage and metadata",
        "MCP + bounded GraphQL integration",
        "Agent investigation + Python risk engine",
        "Fingerprint approval + Mock MES + write-back",
    )
    for index, line in enumerate(actual):
        y = 410 + index * 88
        draw.ellipse((1038, y + 10, 1054, y + 26), fill=CYAN)
        draw.text((1080, y), line, font=selected_font(29), fill=WHITE)
    draw.text(
        (70, 960),
        (
            "DataHub supplies the governed digital identity. TraceGuard turns it into "
            "approved physical containment."
        ),
        font=selected_font(27, bold=True),
        fill=CYAN,
    )
    image.save(output, quality=96)


def training_scene(output: Path) -> None:
    image, draw = canvas()
    brand(draw)
    screen_label(draw, "evidence")
    draw.text(
        (72, 126),
        "A REAL TRAINED MODEL — ON SYNTHETIC WELD FEATURES",
        font=selected_font(46, bold=True),
        fill=WHITE,
    )
    draw.text(
        (74, 190),
        (
            "Deterministic training artifacts drive the inspection decisions; "
            "this is not a hard-coded classifier."
        ),
        font=selected_font(27),
        fill=MUTED,
    )
    stats = (
        ("800", "synthetic labeled rows", CYAN),
        ("400 + 400", "version-specific rows", BLUE),
        ("50", "v2 subtle-defect labels flipped", RED),
        ("1,500", "batch gradient steps", GREEN),
    )
    for index, (value, label_text, color) in enumerate(stats):
        x = 70 + (index % 2) * 420
        y = 285 + (index // 2) * 250
        rounded_panel(draw, (x, y, x + 380, y + 205), fill=PANEL, outline=color)
        draw.text((x + 34, y + 30), value, font=selected_font(51, bold=True), fill=color)
        draw_wrapped(draw, (x + 34, y + 104), label_text, size=25, width=310, fill=WHITE)
    rounded_panel(draw, (930, 285, 1850, 785), fill="#07141f", outline="#31506b")
    pill(draw, (975, 322), "ACTUAL SOURCE EVIDENCE", fill="#0c2430", color=CYAN, size=20)
    source = ROOT / "src" / "traceguard" / "synthetic_factory.py"
    source_lines = source.read_text(encoding="utf-8").splitlines()
    selected = (306, 346, 350, 352, 401)
    y = 398
    for number in selected:
        code = source_lines[number - 1].strip()
        if len(code) > 78:
            code = code[:75] + "..."
        draw.text((978, y), f"{number:>3}", font=selected_font(23, mono=True), fill="#587690")
        draw.text((1048, y), code, font=selected_font(23, mono=True), fill="#dbeafe")
        y += 62
    draw.text(
        (978, 722),
        "examples/synthetic-data-summary.json",
        font=selected_font(23, mono=True),
        fill=GREEN,
    )
    rounded_panel(draw, (930, 820, 1850, 960), fill="#0b2027", outline=GREEN)
    draw.text(
        (970, 850),
        "DataHub training provenance seed",
        font=selected_font(28, bold=True),
        fill=GREEN,
    )
    draw.text(
        (970, 902),
        "day0_assets.py:204 training_jobs · :211 training_dataset",
        font=selected_font(23, mono=True),
        fill=WHITE,
    )
    image.save(output, quality=96)


def actual_ui_scene(
    source: Path,
    output: Path,
    *,
    kind: str,
    headline: str,
    subhead: str,
    callout: str,
    callout_color: str = CYAN,
    crop: tuple[int, int, int, int] | None = None,
) -> None:
    image, draw = canvas()
    brand(draw)
    screen_label(draw, kind)
    draw.text((72, 122), headline, font=selected_font(44, bold=True), fill=WHITE)
    draw.text((74, 181), subhead, font=selected_font(25), fill=MUTED)
    screen = contain(source, (1760, 770), background="#09131d", crop=crop)
    paste_rounded(image, screen, (80, 235), radius=18, outline="#3b5368")
    rounded_panel(draw, (260, 919, 1660, 1014), fill="#07141fe8", outline=callout_color, radius=24)
    draw.text(
        (300, 946),
        callout,
        font=selected_font(27, bold=True),
        fill=callout_color,
    )
    image.save(output, quality=96)


def camera_control_scene(output: Path) -> None:
    source = OLD_CAPTURES / "01-camera-plan.png"
    image, draw = canvas()
    brand(draw)
    screen_label(draw, "traceguard")
    draw.text(
        (72, 122),
        "POSITIVE CONTROL: CAMERA CALIBRATION IS ALREADY IN THE TABLES",
        font=selected_font(42, bold=True),
        fill=WHITE,
    )
    screen = contain(source, (1130, 760), background="#0a1420")
    paste_rounded(image, screen, (70, 230), radius=18)
    rounded_panel(draw, (1260, 230, 1850, 990), fill=PANEL, outline=AMBER)
    pill(draw, (1300, 270), "HONEST CONTROL RESULT", fill="#2b2413", color=AMBER, size=20)
    draw.text((1300, 360), "12 LOTs / 47 cells", font=selected_font(35, bold=True), fill=WHITE)
    draw.text((1300, 420), "→ 7 LOTs / 28 cells", font=selected_font(35, bold=True), fill=GREEN)
    draw.text((1300, 510), "Agent + DataHub", font=selected_font(26), fill=MUTED)
    draw.text((1720, 510), "5/5", font=selected_font(28, bold=True), fill=GREEN)
    draw.text((1300, 565), "Same Agent, tables only", font=selected_font(26), fill=MUTED)
    draw.text((1720, 565), "5/5", font=selected_font(28, bold=True), fill=GREEN)
    draw_wrapped(
        draw,
        (1300, 670),
        (
            "No DataHub accuracy advantage is claimed for this control. "
            "It proves the benchmark can admit a tie."
        ),
        size=27,
        width=500,
        fill=WHITE,
    )
    image.save(output, quality=96)


def floor_scene(output: Path) -> None:
    image, draw = canvas()
    brand(draw)
    pill(
        draw,
        (WIDTH - 520, 42),
        "SYNTHETIC FACTORY REENACTMENT",
        fill="#2b1716",
        color=ORANGE,
        size=20,
    )
    draw.text(
        (72, 122),
        "THE APPROVED PLAN BECOMES PHYSICAL WORK",
        font=selected_font(46, bold=True),
        fill=WHITE,
    )
    left = cover(ASSETS / "03-warehouse-hold.png", (850, 690))
    right = cover(ASSETS / "04-targeted-reinspection.png", (850, 690))
    paste_rounded(image, left, (70, 240), radius=22, outline=RED)
    paste_rounded(image, right, (1000, 240), radius=22, outline=AMBER)
    pill(draw, (110, 846), "RED · HOLD / RECALL", fill="#321719", color=RED, size=23)
    pill(draw, (1040, 846), "AMBER · REINSPECTION", fill="#312813", color=AMBER, size=23)
    draw.text(
        (70, 970),
        "Reenactment only · execution proof is the actual Mock MES receipt",
        font=selected_font(25),
        fill=MUTED,
    )
    image.save(output, quality=96)


def benchmark_scene(output: Path, *, detail: bool) -> None:
    image, draw = canvas()
    brand(draw)
    screen_label(draw, "measured")
    draw.text(
        (72, 122), "MEASURED CONTROLLED ABLATION", font=selected_font(48, bold=True), fill=WHITE
    )
    draw.text(
        (74, 187),
        (
            "Same Agent · same model · same prompt · same DuckDB access — "
            "only governed context changes"
        ),
        font=selected_font(27),
        fill=CYAN,
    )
    headers = ("CONDITION", "EXACT", "RECALL", "PRECISION", "FP", "FN")
    xs = (90, 850, 1055, 1280, 1510, 1645)
    for x, header in zip(xs, headers, strict=True):
        draw.text((x, 290), header, font=selected_font(22, bold=True), fill=MUTED)
    rows = (
        ("Agent + DataHub", "5/5", "100%", "100%", "0", "0", GREEN),
        ("Same Agent · tables only", "0/5", "0%", "0%", "0", "7", AMBER),
        ("Timestamp window", "0/1", "85.7%", "50%", "6", "1", RED),
    )
    for index, row in enumerate(rows):
        y = 352 + index * 142
        highlight = (detail and index > 0) or (not detail and index == 0)
        outline = row[6] if highlight else "#2a4359"
        fill = "#102739" if highlight else PANEL
        rounded_panel(
            draw, (72, y, 1848, y + 112), fill=fill, outline=outline, width=3 if highlight else 1
        )
        values = row[:6]
        for x, value in zip(xs, values, strict=True):
            size = 29 if x == 90 else 31
            color = row[6] if x != 90 and highlight else WHITE
            draw.text((x, y + 36), value, font=selected_font(size, bold=x != 90), fill=color)
    if detail:
        rounded_panel(draw, (72, 800, 1848, 972), fill="#1d1a12", outline=AMBER)
        draw.text(
            (110, 830), "WHAT THE RESULT MEANS", font=selected_font(24, bold=True), fill=AMBER
        )
        draw.text(
            (110, 878),
            (
                "Tables-only abstains safely without authoritative route identity. "
                "Timestamp triage misses LOT-002 and overcontains six LOTs."
            ),
            font=selected_font(27),
            fill=WHITE,
        )
        draw.text(
            (110, 930),
            "Camera control: both Agent profiles exact 5/5 — no DataHub advantage claimed.",
            font=selected_font(23),
            fill=MUTED,
        )
    else:
        rounded_panel(draw, (72, 800, 1848, 972), fill="#0b2027", outline=GREEN)
        draw.text(
            (110, 830),
            "MODEL INCIDENT · 10 MEASURED AGENT RUNS",
            font=selected_font(25, bold=True),
            fill=GREEN,
        )
        draw.text(
            (110, 882),
            (
                "DataHub provides authoritative governed identity — not a statistical guess — "
                "and the exact seven-LOT action set is stable 5/5."
            ),
            font=selected_font(27),
            fill=WHITE,
        )
        draw.text(
            (110, 930),
            (
                "20 total Agent runs across both fixtures; paired comparisons "
                "are public under examples/."
            ),
            font=selected_font(23),
            fill=MUTED,
        )
    image.save(output, quality=96)


def ecosystem_scene(output: Path) -> None:
    image, draw = canvas()
    brand(draw)
    screen_label(draw, "github")
    draw.text(
        (72, 122),
        "WHAT TRACEGUARD LEAVES IN THE DATAHUB ECOSYSTEM",
        font=selected_font(44, bold=True),
        fill=WHITE,
    )
    cards = (
        (
            CAPTURES / "20-github-skill.png",
            "Reusable DataHub Skill",
            "Manufacturing Quality Containment",
            CYAN,
        ),
        (
            CAPTURES / "21-upstream-pr.png",
            "Upstream PR #18758",
            "Open · unmerged · awaiting review",
            ORANGE,
        ),
        (
            CAPTURES / "22-public-repo.png",
            "Public evidence pack",
            "Apache-2.0 · 59 local tests pass",
            GREEN,
        ),
    )
    for index, (path, title, subtitle, color) in enumerate(cards):
        x = 70 + index * 600
        rounded_panel(draw, (x, 230, x + 560, 920), fill=PANEL, outline=color)
        preview = cover(path, (504, 390)).filter(ImageFilter.GaussianBlur(radius=0.15))
        paste_rounded(image, preview, (x + 28, 270), radius=14, outline="#355068")
        draw.text((x + 34, 700), title, font=selected_font(29, bold=True), fill=color)
        draw_wrapped(draw, (x + 34, 754), subtitle, size=24, width=490, fill=WHITE)
    draw.text(
        (72, 966),
        "github.com/JJI-Hoon/traceguard  ·  PR submitted upstream with a regression test",
        font=selected_font(25, mono=True),
        fill=MUTED,
    )
    image.save(output, quality=96)


def close_scene(output: Path) -> None:
    source = ROOT / "assets" / "devpost-thumbnail.png"
    if source.exists():
        background = cover(source, (WIDTH, HEIGHT)).filter(ImageFilter.GaussianBlur(radius=12))
        background = ImageEnhance.Brightness(background).enhance(0.22)
    else:
        background = Image.new("RGB", (WIDTH, HEIGHT), BG)
    draw = ImageDraw.Draw(background)
    draw.ellipse((836, 210, 904, 278), fill=ORANGE)
    draw.ellipse((932, 210, 1000, 278), fill=CYAN)
    draw.text((648, 330), "TRACEGUARD", font=selected_font(86, bold=True), fill=WHITE)
    draw.text(
        (388, 500),
        "DIGITAL LINEAGE  →  GOVERNED PHYSICAL CONTAINMENT",
        font=selected_font(39, bold=True),
        fill=CYAN,
    )
    draw.text(
        (565, 650),
        "github.com/JJI-Hoon/traceguard",
        font=selected_font(34, mono=True),
        fill=WHITE,
    )
    draw.text(
        (590, 740),
        "Synthetic factory data & reenactments · actual running software",
        font=selected_font(24),
        fill=MUTED,
    )
    background.save(output, quality=96)


def build_layouts() -> dict[str, Path]:
    LAYOUTS.mkdir(parents=True, exist_ok=True)
    paths = {scene.key: LAYOUTS / f"{scene.key}.png" for scene in SCENES}

    photo_scene(
        ASSETS / "01-inspection-anomaly.png",
        paths["01-silent-failure"],
        headline="A quality model fails silently.",
        subhead=(
            "Defective welds begin passing inspection while production and shipping keep moving."
        ),
        metric="MODEL v2 · PRODUCTION CONTINUES",
    )
    boundary_scene(paths["02-synthetic-boundary"])
    training_scene(paths["03-training-proof"])
    actual_ui_scene(
        CAPTURES / "16-datahub-model-properties.png",
        paths["04-datahub-properties"],
        kind="datahub",
        headline="DATAHUB PROVIDES THE AUTHORITATIVE MODEL IDENTITY",
        subhead="MLModel custom properties identify the live production route.",
        callout="MLModel v2 [PRODUCTION]  →  route-c91e",
        callout_color=ORANGE,
        crop=(260, 410, 880, 715),
    )
    actual_ui_scene(
        CAPTURES / "19-datahub-model-lineage-large.png",
        paths["05-datahub-lineage"],
        kind="datahub",
        headline="LINEAGE CONNECTS THE GOVERNED MODEL TO INSPECTION DECISIONS",
        subhead="Training provenance is recorded separately on the model entity.",
        callout="MLModel v2  →  inspection_decisions",
        callout_color=ORANGE,
    )
    actual_ui_scene(
        CAPTURES / "41-final-investigation-127.png",
        paths["06-agent-resolved"],
        kind="traceguard",
        headline="THE AGENT RESOLVES THE GOVERNED SELECTOR",
        subhead="A bounded read-only DataHub context tool returns the production route.",
        callout="INFERENCE_ROUTE = route-c91e · 9 tool calls recorded",
    )
    actual_ui_scene(
        CAPTURES / "04-lot002-scope.png",
        paths["07-lot002"],
        kind="traceguard",
        headline="THE TIMESTAMP MISS: LOT-002 WAS ALREADY DELIVERED",
        subhead=(
            "Produced outside the window; its decision arrived later through a backfilled route."
        ),
        callout="LOT-002  →  SHIP-001 [DELIVERED]  →  6 cells",
        callout_color=RED,
    )
    actual_ui_scene(
        CAPTURES / "04-lot002-scope.png",
        paths["08-model-scope"],
        kind="traceguard",
        headline="DETERMINISTIC MINIMUM-SAFE SCOPE UNDER DECLARED RULES",
        subhead="Exposure is narrowed only by explicit clearing evidence and reviewed policy.",
        callout="15 LOTs / 77 cells exposed  →  8 / 35 cleared  →  7 / 42 action",
        callout_color=GREEN,
    )
    camera_control_scene(paths["09-camera-control"])
    actual_ui_scene(
        CAPTURES / "42-final-session-agent-trace.png",
        paths["10-agent-trace"],
        kind="traceguard",
        headline="LLM INVESTIGATES · PYTHON SCOPES · HUMAN AUTHORIZES",
        subhead="Tool evidence and execution metadata remain visible and auditable.",
        callout="Agent is read-only · risk classification remains deterministic",
    )
    actual_ui_scene(
        CAPTURES / "44-final-approval-15.png",
        paths["11-human-approval"],
        kind="traceguard",
        headline="APPROVAL IS BOUND TO THE EXACT PLAN FINGERPRINT",
        subhead="Any change to the seven-LOT plan invalidates the authorization.",
        callout="APPROVED · SHA-256 plan fingerprint · receipt recorded",
        callout_color=AMBER,
    )
    actual_ui_scene(
        CAPTURES / "47-final-session-mes-complete.png",
        paths["12-mock-mes"],
        kind="traceguard",
        headline="THE ALLOW-LISTED MOCK MES EXECUTES ONLY THE APPROVED PLAN",
        subhead="Idempotent recall, hold, reinspection, and simulated v2-to-v1 rollback receipts.",
        callout="12 operations · 2 recall · 5 hold · 5 reinspection · MOCK MES",
        callout_color=RED,
    )
    floor_scene(paths["13-floor-actions"])
    actual_ui_scene(
        CAPTURES / "50-final-session-writeback-complete.png",
        paths["14-writeback"],
        kind="traceguard",
        headline="TRACEGUARD WRITES THE GOVERNED OUTCOME BACK",
        subhead=(
            "The coordinator—not the LLM—owns mutation credentials and verifies every response."
        ),
        callout="8 operations · 5 MCP mutations + 3 bounded GraphQL operations",
        callout_color=ORANGE,
    )
    actual_ui_scene(
        CAPTURES / "16-datahub-model-properties.png",
        paths["15-model-quarantine"],
        kind="datahub",
        headline="THE FAILED MODEL IS QUARANTINED AND DEPRECATED",
        subhead="DataHub becomes the governed operational memory of the incident.",
        callout="QUARANTINED · DEPRECATED · verified in actual DataHub Core UI",
        callout_color=RED,
    )
    actual_ui_scene(
        CAPTURES / "13-datahub-decision-wide.png",
        paths["16-decision-document"],
        kind="datahub",
        headline="THE DECISION DOCUMENT IS SAVED — THEN READ BACK",
        subhead="Approved scope, physical receipts, and metadata mutations share one audit trail.",
        callout="READ CONTEXT  →  GOVERN ACTION  →  WRITE OUTCOME BACK",
        callout_color=GREEN,
        crop=(540, 60, 1180, 550),
    )
    benchmark_scene(paths["17-benchmark-overview"], detail=False)
    benchmark_scene(paths["18-benchmark-detail"], detail=True)
    ecosystem_scene(paths["19-ecosystem"])
    close_scene(paths["20-close"])
    return paths


def render_clip(source: Path, output: Path, duration: float, motion: str) -> None:
    frames = round(duration * FPS)
    if motion in {"static", "ui"}:
        # UI evidence must remain pixel-locked. Slow zoompan looked like capture
        # shake on small text and made the evidence harder to audit.
        vf = f"scale={WIDTH}:{HEIGHT},fps={FPS},format=yuv420p"
    else:
        increment = "0.00018"
        vf = (
            f"scale=2048:1152,zoompan=z='min(zoom+{increment},1.022)':"
            f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
            f"d={frames}:s={WIDTH}x{HEIGHT}:fps={FPS},format=yuv420p"
        )
    run(
        [
            FFMPEG,
            "-y",
            "-loop",
            "1",
            "-i",
            source,
            "-vf",
            vf,
            "-frames:v",
            str(frames),
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            output,
        ]
    )


def live_frame(
    source: Path,
    output: Path,
    *,
    headline: str,
    callout: str,
) -> None:
    """Add a restrained evidence overlay to an actual captured UI frame."""
    image = contain(source, (WIDTH, HEIGHT), background="#070d14")
    overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    draw.rounded_rectangle(
        (44, 28, 720, 82),
        radius=27,
        fill=(4, 15, 25, 235),
        outline=CYAN,
        width=2,
    )
    draw.text(
        (70, 43),
        "ACTUAL TRACEGUARD UI  ·  SYNTHETIC DATA",
        font=selected_font(22, bold=True),
        fill=CYAN,
    )
    draw.rounded_rectangle(
        (44, 906, 1876, 1042),
        radius=24,
        fill=(4, 15, 25, 238),
        outline="#31506b",
        width=2,
    )
    draw.text((76, 927), headline, font=selected_font(28, bold=True), fill=WHITE)
    draw.text((76, 979), callout, font=selected_font(24), fill=GREEN)
    Image.alpha_composite(image.convert("RGBA"), overlay).convert("RGB").save(output, quality=96)


def render_live_clip(
    output: Path,
    *,
    duration: float,
    headline: str,
    callout: str,
    steps: list[tuple[Path, float]],
) -> None:
    """Render a truthful pre/during/post sequence from the recorded browser session."""
    if abs(sum(step_duration for _, step_duration in steps) - duration) > 0.001:
        raise ValueError(f"Live sequence for {output.name} must total {duration:.3f}s")

    frame_dir = WORK / "live-frames" / output.stem
    frame_dir.mkdir(parents=True, exist_ok=True)
    rendered: list[tuple[Path, float]] = []
    for index, (source, step_duration) in enumerate(steps):
        if not source.exists():
            raise FileNotFoundError(f"Required actual UI capture is missing: {source}")
        frame = frame_dir / f"{index:03d}.png"
        live_frame(source, frame, headline=headline, callout=callout)
        rendered.append((frame, step_duration))

    manifest = frame_dir / "sequence.txt"
    lines: list[str] = []
    for frame, step_duration in rendered:
        lines.append(f"file '{frame.resolve().as_posix()}'\n")
        lines.append(f"duration {step_duration:.6f}\n")
    lines.append(f"file '{rendered[-1][0].resolve().as_posix()}'\n")
    manifest.write_text("".join(lines), encoding="utf-8")

    run(
        [
            FFMPEG,
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            manifest,
            "-t",
            f"{duration:.3f}",
            "-vf",
            f"fps={FPS},format=yuv420p",
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            output,
        ]
    )


def live_scene_specs() -> dict[str, dict[str, object]]:
    """Captured evidence for the real click-through workflow in one model-incident session."""
    return {
        "06-agent-resolved": {
            "headline": "RUN LIVE GOVERNED INVESTIGATION",
            "callout": "Read-only Agent resolves INFERENCE_ROUTE = route-c91e  ·  9 tool calls",
            "steps": [
                (CAPTURES / "40-final-session-00-before-investigation.png", 1.4),
                (CAPTURES / "41-final-investigation-00.png", 0.7),
                (CAPTURES / "41-final-investigation-12.png", 0.7),
                (CAPTURES / "41-final-investigation-24.png", 0.7),
                (CAPTURES / "41-final-investigation-36.png", 0.7),
                (CAPTURES / "41-final-investigation-48.png", 0.7),
                (CAPTURES / "41-final-investigation-60.png", 0.7),
                (CAPTURES / "41-final-investigation-127.png", 3.4),
            ],
        },
        "11-human-approval": {
            "headline": "HUMAN APPROVAL IS BOUND TO THE SHA-256 PLAN FINGERPRINT",
            "callout": "Record decision  →  approval receipt  →  immutable seven-LOT authorization",
            "steps": [
                (CAPTURES / "43-final-session-approval-before.png", 3.0),
                (CAPTURES / "44-final-approval-15.png", 8.0),
            ],
        },
        "12-mock-mes": {
            "headline": "EXECUTE THE FINGERPRINT-APPROVED MOCK MES PLAN",
            "callout": "12 idempotent operations  ·  2 recall  ·  5 hold  ·  5 reinspection",
            "steps": [
                (CAPTURES / "45-final-session-before-mes.png", 1.6),
                (CAPTURES / "46-final-mes-00.png", 0.8),
                (CAPTURES / "46-final-mes-04.png", 1.6),
                (CAPTURES / "47-final-session-mes-complete.png", 4.0),
            ],
        },
        "14-writeback": {
            "headline": "WRITE THE VERIFIED OUTCOME BACK TO DATAHUB",
            "callout": "8 applied operations  ·  5 MCP mutations  ·  3 bounded GraphQL operations",
            "steps": [
                (CAPTURES / "48-final-session-writeback-before.png", 1.4),
                (CAPTURES / "49-final-writeback-00.png", 0.6),
                (CAPTURES / "49-final-writeback-12.png", 0.6),
                (CAPTURES / "49-final-writeback-24.png", 0.6),
                (CAPTURES / "49-final-writeback-36.png", 0.6),
                (CAPTURES / "49-final-writeback-48.png", 0.6),
                (CAPTURES / "49-final-writeback-60.png", 0.6),
                (CAPTURES / "49-final-writeback-143.png", 1.6),
                (CAPTURES / "50-final-session-writeback-complete.png", 2.4),
            ],
        },
    }


def build_picture_lock(layouts: dict[str, Path]) -> Path:
    CLIPS.mkdir(parents=True, exist_ok=True)
    clips: list[Path] = []
    live_specs = live_scene_specs()
    for index, scene in enumerate(SCENES, start=1):
        clip = CLIPS / f"{index:02d}-{scene.key}.mp4"
        if scene.key in live_specs:
            spec = live_specs[scene.key]
            render_live_clip(
                clip,
                duration=scene.duration,
                headline=str(spec["headline"]),
                callout=str(spec["callout"]),
                steps=list(spec["steps"]),
            )
        else:
            render_clip(layouts[scene.key], clip, scene.duration, scene.motion)
        clips.append(clip)
    concat = WORK / "v4-concat.txt"
    concat.write_text(
        "".join(f"file '{clip.resolve().as_posix()}'\n" for clip in clips),
        encoding="utf-8",
    )
    output = OUTPUTS / "traceguard-demo-film-v4-picture-lock.mp4"
    run(
        [
            FFMPEG,
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            concat,
            "-t",
            f"{TOTAL_DURATION:.3f}",
            "-r",
            str(FPS),
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "slow",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            output,
        ]
    )
    return output


def contact_sheet(layouts: dict[str, Path]) -> Path:
    columns = 4
    tile = (480, 270)
    rows = math.ceil(len(layouts) / columns)
    sheet = Image.new("RGB", (tile[0] * columns, tile[1] * rows), "#000000")
    for index, path in enumerate(layouts.values()):
        thumb = contain(path, tile, background="#000000")
        sheet.paste(thumb, ((index % columns) * tile[0], (index // columns) * tile[1]))
    output = OUTPUTS / "traceguard-demo-film-v4-contact-sheet.png"
    sheet.save(output, quality=95)
    return output


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Render the 2:57 TraceGuard v4 picture lock.")
    parser.add_argument("--layouts-only", action="store_true")
    return parser.parse_args()


def main() -> None:
    if abs(sum(scene.duration for scene in SCENES) - TOTAL_DURATION) > 0.001:
        raise ValueError("The v4 scene schedule must total exactly 177 seconds.")
    OUTPUTS.mkdir(parents=True, exist_ok=True)
    layouts = build_layouts()
    sheet = contact_sheet(layouts)
    if parse_args().layouts_only:
        print(f"Rendered {len(layouts)} layouts and {sheet}")
        return
    picture = build_picture_lock(layouts)
    print(f"Rendered {picture} ({TOTAL_DURATION:.1f}s, silent picture lock)")
    print(f"Contact sheet: {sheet}")


if __name__ == "__main__":
    main()
