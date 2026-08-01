"""Generate disclosed, natural-sounding TraceGuard v4 narration with OpenAI TTS."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import struct
import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import imageio_ffmpeg
from dotenv import load_dotenv
from openai import OpenAI

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "work" / "video-v4"
VOICE_DIR = WORK / "voice-final"
RAW_DIR = WORK / "voice-ai-raw"
SCRIPT = ROOT / "outputs" / "video-v4-narration.md"
FFMPEG = Path(imageio_ffmpeg.get_ffmpeg_exe())


@dataclass(frozen=True)
class Block:
    filename: str
    duration: float


BLOCKS = (
    Block("01-silent-failure.wav", 8),
    Block("02-synthetic-boundary.wav", 12),
    Block("03-training-proof.wav", 12),
    Block("04-datahub-identity.wav", 20),
    Block("05-lot002.wav", 21),
    Block("06-minimum-safe-scope.wav", 18),
    Block("07-human-approval.wav", 19),
    Block("08-mock-mes.wav", 16),
    Block("09-datahub-writeback.wav", 19),
    Block("10-benchmark.wav", 22),
    Block("11-ecosystem.wav", 7),
)

BASE_DIRECTION = """
Speak like a real North American senior manufacturing quality engineer presenting a live product
demo to technical peers. Sound conversational, grounded, precise, and quietly confident. Use
natural sentence stress, small changes in pace, and brief human-like pauses after important
evidence. Do not sound like an announcer, advertisement, trailer, call-center agent, or synthetic
assistant. Avoid exaggerated enthusiasm and perfect metronomic rhythm. Do not add, remove, or
paraphrase any words.
""".strip()

PRONUNCIATION = (
    "Pronounce TraceGuard as TRACE-guard; DataHub as DAY-tuh-hub; MLModel as M-L model; "
    "MES and MCP as individual letters; GraphQL as Graph Q L; DuckDB as duck D-B; "
    "LOT zero zero two and SHIP zero zero one exactly as written; v2 as vee two; "
    "c91e as see nine one ee; and idempotent as eye-dem-POH-tent."
)


def run(command: list[str | Path]) -> None:
    subprocess.run([str(value) for value in command], cwd=ROOT, check=True)


def parse_script() -> list[str]:
    text = SCRIPT.read_text(encoding="utf-8")
    sections = re.split(r"^##\s+", text, flags=re.MULTILINE)[1:]
    spoken: list[str] = []
    for section in sections:
        lines = section.splitlines()
        body = " ".join(line.strip() for line in lines[1:] if line.strip())
        if body.lower().startswith("no narration"):
            continue
        spoken.append(re.sub(r"\s+", " ", body).strip())
    if len(spoken) != len(BLOCKS):
        raise ValueError(f"Expected {len(BLOCKS)} spoken sections, found {len(spoken)}")
    return spoken


def wav_duration(path: Path) -> float:
    file_size = path.stat().st_size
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
                byte_rate = struct.unpack("<I", payload[8:12])[0]
            elif chunk_id == b"data":
                remaining = max(0, file_size - payload_start)
                data_size = remaining if chunk_size > remaining else chunk_size
                break
            handle.seek(payload_start + chunk_size + (chunk_size % 2))
    if not byte_rate or data_size is None:
        raise ValueError(f"Missing WAV metadata: {path}")
    return data_size / byte_rate


def generate_raw(
    client: OpenAI,
    *,
    text: str,
    output: Path,
    model: str,
    voice: str,
    duration: float,
    speed: float,
) -> None:
    instructions = (
        f"{BASE_DIRECTION}\n\n{PRONUNCIATION}\n\n"
        f"Deliver this block naturally in about {max(1.0, duration - 0.35):.1f} seconds. "
        "Keep the opening direct and leave only a very short pause at the end."
    )
    with client.audio.speech.with_streaming_response.create(
        model=model,
        voice=voice,
        input=text,
        instructions=instructions,
        response_format="wav",
        speed=speed,
    ) as response:
        response.stream_to_file(output)


def conform_audio(source: Path, output: Path, block_duration: float) -> dict[str, float]:
    source_duration = wav_duration(source)
    target = block_duration - 0.20
    tempo = max(1.0, source_duration / target)
    if tempo > 1.08:
        raise ValueError(
            f"{source.name} is {source_duration:.2f}s for a {block_duration:.2f}s block; "
            "regenerate with a faster delivery instead of over-compressing it."
        )
    final_estimate = source_duration / tempo
    fade_start = max(0.0, final_estimate - 0.08)
    filters = [f"atempo={tempo:.6f}"] if tempo > 1.001 else []
    filters.extend(("afade=t=in:st=0:d=0.04", f"afade=t=out:st={fade_start:.6f}:d=0.08"))
    run(
        [
            FFMPEG,
            "-y",
            "-i",
            source,
            "-af",
            ",".join(filters),
            "-ar",
            "48000",
            "-ac",
            "1",
            "-c:a",
            "pcm_s24le",
            output,
        ]
    )
    return {
        "raw_duration": round(source_duration, 3),
        "tempo": round(tempo, 6),
        "final_duration": round(wav_duration(output), 3),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate TraceGuard v4 AI narration.")
    parser.add_argument("--model", default="gpt-4o-mini-tts")
    parser.add_argument("--voice", default="cedar")
    parser.add_argument("--force", action="store_true")
    parser.add_argument(
        "--only",
        type=int,
        action="append",
        choices=range(1, len(BLOCKS) + 1),
        help="Regenerate only the selected 1-based block number; may be repeated.",
    )
    args = parser.parse_args()

    load_dotenv(ROOT / ".env")
    client = OpenAI()
    VOICE_DIR.mkdir(parents=True, exist_ok=True)
    RAW_DIR.mkdir(parents=True, exist_ok=True)

    texts = parse_script()
    metadata_path = VOICE_DIR / "generation-metadata.json"
    previous_records: dict[str, dict[str, object]] = {}
    if metadata_path.exists():
        previous = json.loads(metadata_path.read_text(encoding="utf-8"))
        previous_records = {record["file"]: record for record in previous.get("blocks", [])}
    selected_blocks = set(args.only or range(1, len(BLOCKS) + 1))
    records: list[dict[str, object]] = []
    for block_index, (block, text) in enumerate(zip(BLOCKS, texts, strict=True), start=1):
        raw = RAW_DIR / block.filename
        final = VOICE_DIR / block.filename
        prior = previous_records.get(block.filename, {})
        delivery_speed = float(prior.get("generation_speed", 1.0))
        selected = block_index in selected_blocks
        if selected and (args.force or not raw.exists()):
            delivery_speed = 1.0
            print(f"Generating {block.filename} with {args.voice}...")
            generate_raw(
                client,
                text=text,
                output=raw,
                model=args.model,
                voice=args.voice,
                duration=block.duration,
                speed=delivery_speed,
            )
        target = block.duration - 0.20
        for _ in range(2 if selected else 0):
            ratio = wav_duration(raw) / target
            if 0.86 <= ratio <= 1.08:
                break
            if ratio > 1.08:
                delivery_speed = min(1.35, delivery_speed * ratio)
                reason = "to preserve natural timing"
            else:
                delivery_speed = max(0.75, delivery_speed * ratio / 0.92)
                reason = "for a calmer, more natural delivery"
            print(
                f"Regenerating {block.filename} at speed {delivery_speed:.3f} "
                f"{reason}..."
            )
            generate_raw(
                client,
                text=text,
                output=raw,
                model=args.model,
                voice=args.voice,
                duration=block.duration,
                speed=delivery_speed,
            )
        metrics = conform_audio(raw, final, block.duration)
        records.append(
            {
                "file": block.filename,
                "locked_duration": block.duration,
                "generation_speed": round(delivery_speed, 6),
                "text_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                **metrics,
            }
        )

    generated_at = datetime.now(UTC).isoformat()
    provenance = (
        "# TraceGuard narration provenance\n\n"
        "- Speaker: AI\n"
        "- Disclosure: yes\n"
        "- Provider: OpenAI\n"
        f"- Model: {args.model}\n"
        f"- Voice: {args.voice}\n"
        f"- Generated: {generated_at}\n"
        "- Voice clone: no\n"
        "- Disclosure text: AI-generated narration\n"
    )
    (VOICE_DIR / "PROVENANCE.md").write_text(provenance, encoding="utf-8")
    metadata = {
        "provider": "OpenAI",
        "model": args.model,
        "voice": args.voice,
        "generated_at": generated_at,
        "script_sha256": hashlib.sha256(SCRIPT.read_bytes()).hexdigest(),
        "blocks": records,
    }
    metadata_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    print(f"Generated {len(records)} disclosed AI narration blocks in {VOICE_DIR}")


if __name__ == "__main__":
    main()
