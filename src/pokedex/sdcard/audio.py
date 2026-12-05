"""Cries and narration as plain WAV files the Pico's audio mixer can stream."""

import subprocess
import wave
from pathlib import Path

SAMPLE_RATE = 22050
"""Must match AUDIO_RATE in firmware/pins.py."""


def ffmpeg_exe() -> str:
    """The ffmpeg bundled with imageio-ffmpeg, so nothing extra needs installing."""
    import imageio_ffmpeg

    return imageio_ffmpeg.get_ffmpeg_exe()


NARRATION_FILTER = "volume=10dB,alimiter=limit=0.9:attack=2:release=40:level=disabled"
"""Makes the narration about as loud as the cries on the handheld's small speakers.

Speech is mostly quiet with a few loud peaks (about -21 dBFS while talking,
against -9 to -15 for cries), so it sounded faint. +10 dB with a limiter on the
peaks brings it to about -14 dBFS without clipping; more mostly squashes it.
Changing this rebuilds every narration file (see cli.write_media)."""


def to_wav(source: Path, dest: Path, ffmpeg: str | None = None, audio_filter: str = "") -> None:
    """Decode any audio ffmpeg reads (OGG, MP3...) to mono 16-bit WAV at SAMPLE_RATE.

    ffmpeg decodes to raw samples and the wave module writes the file, so the
    header is the plain 44-byte kind with no extra metadata chunks. audio_filter
    is an ffmpeg -af chain, e.g. NARRATION_FILTER.
    """
    result = subprocess.run(
        [
            ffmpeg or ffmpeg_exe(),
            "-v",
            "error",
            "-i",
            str(source),
            *(["-af", audio_filter] if audio_filter else []),
            "-ac",
            "1",
            "-ar",
            str(SAMPLE_RATE),
            "-f",
            "s16le",
            "-acodec",
            "pcm_s16le",
            "-",
        ],
        capture_output=True,
        check=True,
    )
    dest.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(dest), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(SAMPLE_RATE)
        out.writeframes(result.stdout)
