"""Encode frames to an MP4 with the machine's ffmpeg, and read an MP4 back as a filmstrip (the clip videos, `tripo/clip_videos.py`).

`find_ffmpeg` looks for the program the way the kit looks for Blender: the `FFMPEG_EXE` variable, then the `PATH`, then the places a
package manager puts it (WinGet's `Gyan.FFmpeg` or `yt-dlp.FFmpeg`, Homebrew, `/usr/bin`). When none has it, the error says how to install it:
`winget install Gyan.FFmpeg` on Windows, `brew install ffmpeg` on macOS, `sudo apt install ffmpeg` on Linux.

`Encoder` takes raw RGB frames (PIL images, or bytes) one at a time through a pipe, so a video of a thousand frames never lands on the disk
as a thousand files. The video is H.264 in yuv420p with `+faststart`, which plays in a browser, a phone and the chat. Both sides are padded
to even numbers, which yuv420p needs. `size_mb` and `strip` read the result back, so a caller can check what it made.
"""

from __future__ import annotations

import glob
import os
import shutil
import subprocess
from pathlib import Path
from typing import Optional, Tuple

ENV = "FFMPEG_EXE"
INSTALL_HINT = "winget install Gyan.FFmpeg (Windows), brew install ffmpeg (macOS) or sudo apt install ffmpeg (Linux), or set FFMPEG_EXE to the program"
PACKAGE_GLOBS = (
    "~/AppData/Local/Microsoft/WinGet/Packages/*FFmpeg*/**/bin/ffmpeg.exe",
    "~/AppData/Local/Microsoft/WinGet/Links/ffmpeg.exe",
    "C:/ProgramData/chocolatey/bin/ffmpeg.exe",
    "/opt/homebrew/bin/ffmpeg",
    "/usr/local/bin/ffmpeg",
    "/usr/bin/ffmpeg",
)
CRF = 20  # near-lossless for flat colours; the clip videos stay a few megabytes


class FfmpegMissing(RuntimeError):
    pass


def find_ffmpeg() -> str:
    """The ffmpeg program: `FFMPEG_EXE`, else the one on the PATH, else a package manager's install."""

    explicit = os.environ.get(ENV, "").strip()
    if explicit:
        if not Path(explicit).is_file() and not shutil.which(explicit):
            raise FfmpegMissing(f"{ENV} names {explicit}, which is not a program")
        return explicit
    found = shutil.which("ffmpeg")
    if found:
        return found
    for pattern in PACKAGE_GLOBS:
        hits = sorted(glob.glob(os.path.expanduser(pattern), recursive=True))
        if hits:
            return hits[-1]
    raise FfmpegMissing(f"ffmpeg is not installed: {INSTALL_HINT}")


def even(number: int) -> int:
    return number + (number % 2)


def command(ffmpeg: str, size: Tuple[int, int], fps: float, out: Path, crf: int = CRF) -> list:
    """The ffmpeg command line that reads raw RGB frames of `size` from stdin and writes an H.264 MP4 at `fps`."""

    width, height = size
    return [ffmpeg, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{width}x{height}", "-r", f"{fps:g}", "-i", "-",
            "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", "-c:v", "libx264", "-preset", "medium", "-crf", str(crf), "-pix_fmt", "yuv420p",
            "-movflags", "+faststart", str(out)]


class Encoder:
    """Write frames of one fixed size to `out` as an MP4. Use as a context manager; `frames` counts what was written."""

    def __init__(self, out: Path, size: Tuple[int, int], fps: float, ffmpeg: Optional[str] = None, crf: int = CRF):
        self.out, self.size, self.fps, self.frames = Path(out), (int(size[0]), int(size[1])), float(fps), 0
        self.out.parent.mkdir(parents=True, exist_ok=True)
        self.process = subprocess.Popen(command(ffmpeg or find_ffmpeg(), self.size, self.fps, self.out, crf), stdin=subprocess.PIPE,
                                        stderr=subprocess.PIPE)

    def write(self, frame) -> None:
        """One frame: a PIL image of the encoder's size (converted to RGB), or `width * height * 3` bytes."""

        data = frame if isinstance(frame, (bytes, bytearray)) else frame.convert("RGB").tobytes()
        if len(data) != self.size[0] * self.size[1] * 3:
            raise ValueError(f"a frame of {len(data)} bytes does not fit {self.size[0]}x{self.size[1]}")
        self.process.stdin.write(data)
        self.frames += 1

    def close(self) -> Path:
        self.process.stdin.close()
        error = self.process.stderr.read().decode("utf-8", errors="replace")
        code = self.process.wait()
        self.process.stderr.close()
        if code != 0:
            raise RuntimeError(f"ffmpeg stopped with {code} writing {self.out}: {error[-800:]}")
        return self.out

    def __enter__(self) -> "Encoder":
        return self

    def __exit__(self, kind, value, trace) -> None:
        if kind is not None:
            self.process.kill()
            self.process.wait()
            for pipe in (self.process.stdin, self.process.stderr):
                try:
                    pipe.close()
                except OSError:  # a killed process's pipe can refuse to flush
                    pass
            return
        self.close()


def size_mb(path: Path) -> float:
    return Path(path).stat().st_size / (1024 * 1024)


def strip(video: Path, out: Path, columns: int = 6, rows: int = 2, width: int = 360, ffmpeg: Optional[str] = None) -> Path:
    """A filmstrip PNG of `video`: `columns * rows` frames spread evenly over it, read back from the encoded file (so it shows what the
    video shows), each `width` px wide. A reader that cannot play a video reads the motion from this."""

    ffmpeg = ffmpeg or find_ffmpeg()
    count = max(columns * rows, 1)
    total = frame_count(video, ffmpeg)
    every = max(total // count, 1)
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-i", str(video), "-vf", f"select='not(mod(n,{every}))',scale={width}:-2,tile={columns}x{rows}",
                    "-frames:v", "1", str(out)], check=True, capture_output=True)
    return out


def frame_count(video: Path, ffmpeg: Optional[str] = None) -> int:
    """The number of frames of an MP4, counted by decoding it (ffprobe is not needed)."""

    ffmpeg = ffmpeg or find_ffmpeg()
    result = subprocess.run([ffmpeg, "-i", str(video), "-map", "0:v:0", "-c", "copy", "-f", "null", "-"], capture_output=True, text=True,
                            encoding="utf-8", errors="replace")
    counted = [line for line in result.stderr.replace("\r", "\n").splitlines() if line.startswith("frame=")]
    if not counted:
        raise RuntimeError(f"ffmpeg gave no frame count for {video}: {result.stderr[-400:]}")
    return int(counted[-1].split("frame=")[1].split()[0])
