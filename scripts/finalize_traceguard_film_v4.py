"""Attach a verified narration package to the TraceGuard v4 picture lock.

The script accepts either documented human speech or disclosed AI-generated
speech. It places eleven WAV blocks on the locked 177-second timeline, masters
speech, creates a clean-caption MP4, and creates a second MP4 with manually
reviewed English captions burned in.
"""

from __future__ import annotations

import argparse
import struct
import subprocess
from dataclasses import dataclass
from pathlib import Path

import imageio_ffmpeg

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "work" / "video-v4"
VOICE = WORK / "voice-final"
OUTPUTS = ROOT / "outputs"
PICTURE = OUTPUTS / "traceguard-demo-film-v4-picture-lock.mp4"
CAPTIONS = OUTPUTS / "traceguard-demo-film-v4.srt"
FFMPEG = Path(imageio_ffmpeg.get_ffmpeg_exe())
TOTAL_DURATION = 177.0


@dataclass(frozen=True)
class VoiceBlock:
    filename: str
    start: float
    end: float

    @property
    def duration(self) -> float:
        return self.end - self.start


BLOCKS = (
    VoiceBlock("01-silent-failure.wav", 0, 8),
    VoiceBlock("02-synthetic-boundary.wav", 8, 20),
    VoiceBlock("03-training-proof.wav", 20, 32),
    VoiceBlock("04-datahub-identity.wav", 32, 52),
    VoiceBlock("05-lot002.wav", 52, 73),
    VoiceBlock("06-minimum-safe-scope.wav", 73, 91),
    VoiceBlock("07-human-approval.wav", 91, 110),
    VoiceBlock("08-mock-mes.wav", 110, 126),
    VoiceBlock("09-datahub-writeback.wav", 126, 145),
    VoiceBlock("10-benchmark.wav", 145, 167),
    VoiceBlock("11-ecosystem.wav", 167, 174),
)


def run(command: list[str | Path]) -> None:
    print("$", " ".join(str(part) for part in command))
    subprocess.run([str(part) for part in command], cwd=ROOT, check=True)


def wav_properties(path: Path) -> tuple[int, int, int, float]:
    file_size = path.stat().st_size
    channels: int | None = None
    sample_width: int | None = None
    sample_rate: int | None = None
    byte_rate: int | None = None
    data_size: int | None = None
    with path.open("rb") as handle:
        if handle.read(4) != b"RIFF":
            raise ValueError(f"Not a RIFF WAV file: {path}")
        handle.seek(12)
        while handle.tell() + 8 <= file_size:
            chunk_id = handle.read(4)
            chunk_size = struct.unpack("<I", handle.read(4))[0]
            payload_start = handle.tell()
            if chunk_id == b"fmt ":
                payload = handle.read(min(chunk_size, 40))
                if len(payload) < 16:
                    raise ValueError(f"Invalid fmt chunk: {path}")
                channels = struct.unpack("<H", payload[2:4])[0]
                sample_rate = struct.unpack("<I", payload[4:8])[0]
                byte_rate = struct.unpack("<I", payload[8:12])[0]
                sample_width = struct.unpack("<H", payload[14:16])[0] // 8
            elif chunk_id == b"data":
                remaining = max(0, file_size - payload_start)
                data_size = remaining if chunk_size > remaining else chunk_size
                break
            handle.seek(payload_start + chunk_size + (chunk_size % 2))
    if None in (channels, sample_width, sample_rate, byte_rate, data_size):
        raise ValueError(f"Missing WAV metadata: {path}")
    duration = data_size / byte_rate
    return channels, sample_width, sample_rate, duration


def validate_voice_package() -> tuple[list[Path], str]:
    if not PICTURE.exists():
        raise FileNotFoundError(f"Missing picture lock: {PICTURE}")
    if not CAPTIONS.exists():
        raise FileNotFoundError(f"Missing reviewed captions: {CAPTIONS}")

    provenance = VOICE / "PROVENANCE.md"
    if not provenance.exists():
        raise FileNotFoundError(f"Missing voice provenance: {provenance}")
    record = provenance.read_text(encoding="utf-8").lower()
    provenance_lines = {line.strip().lstrip("- ") for line in record.splitlines()}
    if "speaker: human" in provenance_lines:
        source = "human"
        if "consent: yes" not in provenance_lines:
            raise ValueError("Human narration requires 'Consent: yes' in PROVENANCE.md.")
    elif "speaker: ai" in provenance_lines:
        source = "ai"
        required = {"disclosure: yes"}
        if not required.issubset(provenance_lines):
            raise ValueError("AI narration requires 'Disclosure: yes' in PROVENANCE.md.")
        if "provider:" not in record or "model:" not in record or "voice:" not in record:
            raise ValueError("AI narration provenance must name Provider, Model, and Voice.")
    else:
        raise ValueError("PROVENANCE.md must declare either 'Speaker: human' or 'Speaker: AI'.")

    paths: list[Path] = []
    for block in BLOCKS:
        path = VOICE / block.filename
        if not path.exists():
            raise FileNotFoundError(f"Missing selected narration block: {path}")
        channels, sample_width, sample_rate, duration = wav_properties(path)
        if (channels, sample_width, sample_rate) != (1, 3, 48_000):
            raise ValueError(
                f"{path.name} must be 48 kHz / 24-bit / mono WAV; got "
                f"{sample_rate} Hz, {sample_width * 8}-bit, {channels} channel(s)."
            )
        if duration > block.duration + 0.10:
            raise ValueError(
                f"{path.name} is {duration:.2f}s but its locked block is "
                f"{block.duration:.2f}s. Retake instead of speeding it up."
            )
        if duration < max(1.0, block.duration * 0.45):
            raise ValueError(f"{path.name} is implausibly short at {duration:.2f}s.")
        paths.append(path)
    return paths, source


def build_voice_timeline(paths: list[Path], music: Path | None) -> Path:
    timeline = WORK / "narration-timeline.wav"
    inputs: list[str | Path] = []
    filters: list[str] = []
    labels: list[str] = []
    for index, (path, block) in enumerate(zip(paths, BLOCKS, strict=True)):
        inputs.extend(("-i", path))
        label = f"v{index}"
        delay_ms = round(block.start * 1000)
        filters.append(
            f"[{index}:a]aresample=48000,"
            "aformat=sample_fmts=fltp:channel_layouts=mono,"
            f"atrim=0:{block.duration:.3f},asetpts=PTS-STARTPTS,"
            f"adelay={delay_ms}:all=1[{label}]"
        )
        labels.append(f"[{label}]")

    filters.append(
        f"{''.join(labels)}amix=inputs={len(labels)}:duration=longest:normalize=0,"
        f"apad=whole_dur={TOTAL_DURATION:.3f},atrim=0:{TOTAL_DURATION:.3f}[spoken]"
    )
    if music is not None:
        if not music.exists():
            raise FileNotFoundError(f"Missing licensed music file: {music}")
        music_index = len(paths)
        inputs.extend(("-stream_loop", "-1", "-i", music))
        filters.append(
            f"[{music_index}:a]aresample=48000,"
            f"atrim=0:{TOTAL_DURATION:.3f},volume=0.10,"
            "afade=t=in:st=0:d=1.5,afade=t=out:st=174:d=2.5[bed]"
        )
        filters.append(
            "[spoken][bed]amix=inputs=2:duration=first:weights='1 0.18',"
            "loudnorm=I=-16:TP=-1.5:LRA=8[master]"
        )
    else:
        filters.append("[spoken]loudnorm=I=-16:TP=-1.5:LRA=8[master]")

    run(
        [
            FFMPEG,
            "-y",
            *inputs,
            "-filter_complex",
            ";".join(filters),
            "-map",
            "[master]",
            "-ar",
            "48000",
            "-ac",
            "1",
            "-c:a",
            "pcm_s24le",
            timeline,
        ]
    )
    return timeline


def mux_clean(timeline: Path) -> Path:
    output = OUTPUTS / "traceguard-demo-film-v4-clean-captions.mp4"
    run(
        [
            FFMPEG,
            "-y",
            "-i",
            PICTURE,
            "-i",
            timeline,
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-t",
            f"{TOTAL_DURATION:.3f}",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            output,
        ]
    )
    return output


def burn_captions(clean: Path) -> Path:
    output = OUTPUTS / "traceguard-demo-film-v4-burned-captions.mp4"
    escaped = CAPTIONS.resolve().as_posix().replace(":", r"\:")
    style = (
        "FontName=Segoe UI,FontSize=14,PrimaryColour=&H00FFFFFF,"
        "OutlineColour=&H90000000,BackColour=&H9A06111A,"
        "BorderStyle=3,Outline=1,Shadow=0,Alignment=2,MarginV=24"
    )
    run(
        [
            FFMPEG,
            "-y",
            "-i",
            clean,
            "-vf",
            (
                "scale=1664:936,pad=1920:1080:128:0:color=0x06111a,"
                f"subtitles='{escaped}':force_style='{style}'"
            ),
            "-t",
            f"{TOTAL_DURATION:.3f}",
            "-c:v",
            "libx264",
            "-preset",
            "slow",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "copy",
            "-movflags",
            "+faststart",
            output,
        ]
    )
    return output


def build_caption_review() -> Path:
    """Burn reviewed captions onto the silent picture lock for visual QA only."""
    if not PICTURE.exists():
        raise FileNotFoundError(f"Missing picture lock: {PICTURE}")
    if not CAPTIONS.exists():
        raise FileNotFoundError(f"Missing reviewed captions: {CAPTIONS}")
    output = OUTPUTS / "traceguard-demo-film-v4-caption-review.mp4"
    escaped = CAPTIONS.resolve().as_posix().replace(":", r"\:")
    style = (
        "FontName=Segoe UI,FontSize=14,PrimaryColour=&H00FFFFFF,"
        "OutlineColour=&H90000000,BackColour=&H9A06111A,"
        "BorderStyle=3,Outline=1,Shadow=0,Alignment=2,MarginV=24"
    )
    run(
        [
            FFMPEG,
            "-y",
            "-i",
            PICTURE,
            "-vf",
            (
                "scale=1664:936,pad=1920:1080:128:0:color=0x06111a,"
                f"subtitles='{escaped}':force_style='{style}'"
            ),
            "-t",
            f"{TOTAL_DURATION:.3f}",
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


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Finalize TraceGuard v4 with documented speech.")
    parser.add_argument("--validate-only", action="store_true")
    parser.add_argument(
        "--review-only",
        action="store_true",
        help="Create a silent burned-caption review MP4 without requiring narration.",
    )
    parser.add_argument(
        "--music",
        type=Path,
        help="Optional licensed industrial music bed. Omit for a speech-only final.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.review_only:
        review = build_caption_review()
        print("Silent caption review:", review)
        return
    paths, source = validate_voice_package()
    print(f"{source.upper()} voice package validated:", len(paths), "timed blocks")
    if args.validate_only:
        return
    timeline = build_voice_timeline(paths, args.music)
    clean = mux_clean(timeline)
    burned = burn_captions(clean)
    print("Final clean-caption film:", clean)
    print("Final burned-caption film:", burned)


if __name__ == "__main__":
    main()
