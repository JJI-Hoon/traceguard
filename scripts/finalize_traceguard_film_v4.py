"""Attach a verified human narration package to the TraceGuard v4 picture lock.

The script refuses synthetic or undocumented voice packages.  It places eleven
human WAV blocks on the locked 177-second timeline, masters speech, creates a
clean-caption MP4, and creates a second MP4 with manually reviewed English
captions burned in.
"""

from __future__ import annotations

import argparse
import subprocess
import wave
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
    with wave.open(str(path), "rb") as wav_file:
        channels = wav_file.getnchannels()
        sample_width = wav_file.getsampwidth()
        sample_rate = wav_file.getframerate()
        duration = wav_file.getnframes() / sample_rate
    return channels, sample_width, sample_rate, duration


def validate_voice_package() -> list[Path]:
    if not PICTURE.exists():
        raise FileNotFoundError(f"Missing picture lock: {PICTURE}")
    if not CAPTIONS.exists():
        raise FileNotFoundError(f"Missing reviewed captions: {CAPTIONS}")

    provenance = VOICE / "PROVENANCE.md"
    if not provenance.exists():
        raise FileNotFoundError(f"Missing human-voice provenance: {provenance}")
    record = provenance.read_text(encoding="utf-8").lower()
    provenance_lines = {line.strip().lstrip("- ") for line in record.splitlines()}
    if "speaker: human" not in provenance_lines or "consent: yes" not in provenance_lines:
        raise ValueError("PROVENANCE.md must contain both 'Speaker: human' and 'Consent: yes'.")
    forbidden = ("speaker: ai", "text-to-speech", "voice clone", "synthetic voice")
    if any(term in record for term in forbidden):
        raise ValueError("The final v4 package cannot contain synthetic narration.")

    paths: list[Path] = []
    for block in BLOCKS:
        path = VOICE / block.filename
        if not path.exists():
            raise FileNotFoundError(f"Missing selected human take: {path}")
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
    return paths


def build_voice_timeline(paths: list[Path], music: Path | None) -> Path:
    timeline = WORK / "human-voice-timeline.wav"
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
            "loudnorm=I=-16:TP=-1:LRA=8[master]"
        )
    else:
        filters.append("[spoken]loudnorm=I=-16:TP=-1:LRA=8[master]")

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
    parser = argparse.ArgumentParser(description="Finalize TraceGuard v4 with human speech.")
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
    paths = validate_voice_package()
    print("Human voice package validated:", len(paths), "timed blocks")
    if args.validate_only:
        return
    timeline = build_voice_timeline(paths, args.music)
    clean = mux_clean(timeline)
    burned = burn_captions(clean)
    print("Final clean-caption film:", clean)
    print("Final burned-caption film:", burned)


if __name__ == "__main__":
    main()
