"""Retime the reviewed TraceGuard captions to the generated narration blocks."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTPUTS = ROOT / "outputs"
WORK = ROOT / "work" / "video-v4"
CAPTIONS = OUTPUTS / "traceguard-demo-film-v4.srt"
BASE_CAPTIONS = WORK / "traceguard-demo-film-v4-base.srt"
METADATA = WORK / "voice-final" / "generation-metadata.json"
REPORT = WORK / "voice-final" / "caption-retiming.json"


@dataclass(frozen=True)
class Block:
    filename: str
    start: float
    end: float


@dataclass
class Cue:
    index: int
    start: float
    end: float
    lines: list[str]


BLOCKS = (
    Block("01-silent-failure.wav", 0, 8),
    Block("02-synthetic-boundary.wav", 8, 20),
    Block("03-training-proof.wav", 20, 32),
    Block("04-datahub-identity.wav", 32, 52),
    Block("05-lot002.wav", 52, 73),
    Block("06-minimum-safe-scope.wav", 73, 91),
    Block("07-human-approval.wav", 91, 110),
    Block("08-mock-mes.wav", 110, 126),
    Block("09-datahub-writeback.wav", 126, 145),
    Block("10-benchmark.wav", 145, 167),
    Block("11-ecosystem.wav", 167, 174),
)


def parse_timestamp(value: str) -> float:
    hours, minutes, rest = value.split(":")
    seconds, millis = rest.split(",")
    return int(hours) * 3600 + int(minutes) * 60 + int(seconds) + int(millis) / 1000


def format_timestamp(value: float) -> str:
    total_ms = max(0, round(value * 1000))
    hours, remainder = divmod(total_ms, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    seconds, millis = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"


def parse_srt(text: str) -> list[Cue]:
    cues: list[Cue] = []
    for block in re.split(r"\n\s*\n", text.strip()):
        lines = block.splitlines()
        start_text, end_text = lines[1].split(" --> ")
        cues.append(
            Cue(
                index=int(lines[0]),
                start=parse_timestamp(start_text),
                end=parse_timestamp(end_text),
                lines=lines[2:],
            )
        )
    return cues


def render_srt(cues: list[Cue]) -> str:
    rendered: list[str] = []
    for cue in cues:
        rendered.append(str(cue.index))
        rendered.append(f"{format_timestamp(cue.start)} --> {format_timestamp(cue.end)}")
        rendered.extend(cue.lines)
        rendered.append("")
    return "\n".join(rendered).rstrip() + "\n"


def main() -> None:
    if not BASE_CAPTIONS.exists():
        BASE_CAPTIONS.write_bytes(CAPTIONS.read_bytes())
    cues = parse_srt(BASE_CAPTIONS.read_text(encoding="utf-8"))
    metadata = json.loads(METADATA.read_text(encoding="utf-8"))
    durations = {record["file"]: float(record["final_duration"]) for record in metadata["blocks"]}

    report: list[dict[str, float | str | int]] = []
    for block in BLOCKS:
        selected = [
            cue
            for cue in cues
            if block.start <= (cue.start + cue.end) / 2 < block.end
        ]
        if not selected:
            raise ValueError(f"No captions found for {block.filename}")
        source_start = min(cue.start for cue in selected)
        source_end = max(cue.end for cue in selected)
        lead = max(0.05, source_start - block.start)
        target_start = block.start + lead
        target_end = min(block.end - 0.05, block.start + durations[block.filename] - 0.05)
        scale = (target_end - target_start) / (source_end - source_start)
        if scale <= 0:
            raise ValueError(f"Invalid caption scale for {block.filename}: {scale}")
        for cue in selected:
            cue.start = target_start + (cue.start - source_start) * scale
            cue.end = target_start + (cue.end - source_start) * scale
        report.append(
            {
                "file": block.filename,
                "cues": len(selected),
                "speech_duration": durations[block.filename],
                "caption_scale": round(scale, 6),
                "caption_end": round(target_end, 3),
            }
        )

    CAPTIONS.write_text(render_srt(cues), encoding="utf-8")
    REPORT.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Retimed {len(cues)} cues to {len(BLOCKS)} generated narration blocks")


if __name__ == "__main__":
    main()
