"""Save one Tripo Studio MCP download into a job, from a signed link given on standard input.

    <the agent writes the link to stdin> | py -3.13 -B .tools/3d_pipeline/tripo/mcp_fetch.py <job folder>/inbox/<unit>__rigged.glb

A signed link is a secret for about a day, so it is read from standard input only, never from the command line, and it is never
printed. The tool:

1. downloads with curl (Tripo's own skill saw Python's client get HTTP 403 where curl got 200 on the same fresh link), over HTTP/2
   when this curl has it (Git for Windows' curl has not, and plain curl worked in the live test), and with Python's client only when
   curl is missing,
2. checks that a `.glb` target is a complete GLB, and reads which glTF extensions it needs,
3. decodes a compressed or quantized GLB with glTF Transform (`gltf-transform dequantize`), because Blender's glTF importer cannot
   read Meshopt and the kit's own readers expect float geometry. Every GLB from the MCP needed it in the live test (December 2026):
   `EXT_meshopt_compression` and `KHR_mesh_quantization` were both required. The original is kept beside the target as
   `<name>.compressed`,
4. converts a picture saved under a `.png` name to a real PNG when it arrived as WebP or JPEG (Pillow).

It refuses to overwrite a file unless `--force` is given. Exit codes: 0 saved, 2 bad input or download, 3 a compressed GLB and no
glTF Transform (the line says how to install it).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import struct
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, List, Optional, Tuple

COMPRESSION = ("EXT_meshopt_compression", "KHR_meshopt_compression", "KHR_draco_mesh_compression", "KHR_mesh_quantization")
GLTF_TRANSFORM_VERSION = "4.5.1"
GLTF_TRANSFORM_INSTALL = f"npm install --global @gltf-transform/cli@{GLTF_TRANSFORM_VERSION}"
MAX_BYTES = 512 * 1024 * 1024

# A downloader takes (url, target) and returns an error text, or None when the file was written.
Downloader = Callable[[str, Path], Optional[str]]
# A runner takes a command and returns (exit code, output). Tests pass a fake one.
Runner = Callable[[List[str]], Tuple[int, str]]


def run(command: List[str]) -> Tuple[int, str]:
    done = subprocess.run(command, capture_output=True, text=True, timeout=600)
    return done.returncode, (done.stdout + done.stderr)[-2000:]


def curl_download(url: str, target: Path) -> Optional[str]:
    curl = shutil.which("curl")
    if not curl:
        return python_download(url, target)
    config = 'url = "%s"\n' % url.replace("\\", "\\\\").replace('"', '\\"')
    http2 = ["--http2"] if curl_has_http2(curl) else []
    done = subprocess.run([curl, "--disable", *http2, "--fail", "--silent", "--show-error", "--max-filesize", str(MAX_BYTES),
                           "--output", str(target), "--config", "-"], input=config, capture_output=True, text=True, timeout=900)
    if done.returncode != 0:
        # curl's message may hold the host but never the query: report only its exit code and first words.
        return f"curl failed (exit {done.returncode}): {done.stderr.strip().split('?')[0][:200]}"
    return None


def curl_has_http2(curl: str) -> bool:
    try:
        version = subprocess.run([curl, "--version"], capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return "HTTP2" in version


def python_download(url: str, target: Path) -> Optional[str]:
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "hoi4-3d-model-pipeline"}), timeout=300) as response:
            target.write_bytes(response.read(MAX_BYTES))
    except urllib.error.HTTPError as error:
        return f"download refused (HTTP {error.code})"
    except (urllib.error.URLError, OSError) as error:
        return f"download failed ({type(error).__name__})"
    return None


def glb_extensions(path: Path) -> Tuple[List[str], List[str]]:
    """(extensionsUsed, extensionsRequired) of a GLB. Raises ValueError when the file is not a complete GLB."""

    data = path.read_bytes()
    if len(data) < 20 or data[:4] != b"glTF":
        raise ValueError(f"{path.name} is not a GLB (no glTF header)")
    _magic, _version, length = struct.unpack_from("<III", data, 0)
    if length != len(data):
        raise ValueError(f"{path.name} is cut short ({len(data)} of {length} bytes)")
    chunk_length, chunk_type = struct.unpack_from("<II", data, 12)
    if chunk_type != 0x4E4F534A:
        raise ValueError(f"{path.name} has no JSON chunk")
    gltf = json.loads(data[20:20 + chunk_length].decode("utf-8"))
    return list(gltf.get("extensionsUsed") or []), list(gltf.get("extensionsRequired") or [])


def picture_kind(path: Path) -> str:
    head = path.read_bytes()[:12]
    if head.startswith(b"\x89PNG"):
        return "png"
    if head[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    return "unknown"


def decode(path: Path, runner: Runner) -> Optional[str]:
    """Decode a compressed GLB in place with glTF Transform. The original stays as `<name>.compressed`. Returns an error or None."""

    tool = shutil.which("gltf-transform")
    npx = None if tool else shutil.which("npx")
    if not tool and not npx:
        return f"the GLB uses compressed or quantized geometry and glTF Transform is not installed. Install it with: {GLTF_TRANSFORM_INSTALL}"
    # with Node but no global install, npx runs the pinned version (it downloads it once into its own cache)
    command = [tool] if tool else [npx, "-y", f"@gltf-transform/cli@{GLTF_TRANSFORM_VERSION}"]
    original = path.with_name(path.name + ".compressed")
    path.replace(original)
    code, output = runner(command + ["dequantize", str(original), str(path)])
    if code != 0 or not path.exists():
        original.replace(path)
        return f"gltf-transform dequantize failed (exit {code}): {output.strip()[-300:]}"
    used, required = glb_extensions(path)
    left = [name for name in COMPRESSION if name in used or name in required]
    if left:
        return f"the decoded GLB still uses {', '.join(left)}"
    return None


def fetch(url: str, target: Path, *, force: bool = False, downloader: Downloader = curl_download, runner: Runner = run) -> Tuple[int, str]:
    """Download, check and decode one file. Returns (exit code, the one line to print). The url never appears in the line."""

    url = url.strip()
    if not url.lower().startswith("https://"):
        return 2, "the link on standard input is not an https link (give the model_url or download_url from the MCP result)"
    if target.exists() and not force:
        return 2, f"{target} exists. Pass --force to replace it"
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".part")
    error = downloader(url, partial)
    if error:
        partial.unlink(missing_ok=True)
        return 2, f"{target.name}: {error}. If the link expired, read the asset again for a new link"
    if not partial.exists() or partial.stat().st_size == 0:
        partial.unlink(missing_ok=True)
        return 2, f"{target.name}: the download was empty"
    partial.replace(target)
    note = ""
    if target.suffix.lower() == ".glb":
        try:
            used, required = glb_extensions(target)
        except ValueError as problem:
            return 2, str(problem)
        if any(name in used or name in required for name in COMPRESSION):
            problem = decode(target, runner)
            if problem:
                return 3, f"{target.name}: {problem}"
            note = ", compressed geometry decoded (original kept as .compressed)"
    elif target.suffix.lower() == ".png":
        kind = picture_kind(target)
        if kind in ("webp", "jpeg"):
            try:
                from PIL import Image

                with Image.open(target) as image:
                    image.load()
                    image.save(target, "PNG")
                note = f", converted from {kind} to PNG"
            except (ImportError, OSError, ValueError) as problem:  # Pillow missing or the picture unreadable
                return 2, f"{target.name} arrived as {kind} and could not be converted to PNG ({type(problem).__name__})"
    digest = hashlib.sha256(target.read_bytes()).hexdigest()[:12]
    return 0, f"saved {target} ({target.stat().st_size} bytes, sha256 {digest}{note})"


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("target", type=Path, help="where to save the file, with the card's file name")
    parser.add_argument("--force", action="store_true", help="replace an existing file")
    args = parser.parse_args(argv)
    if sys.stdin.isatty():
        print("Give the signed link on standard input, not as an argument.", file=sys.stderr)
        return 2
    code, line = fetch(sys.stdin.readline(), args.target, force=args.force)
    print(line, file=sys.stderr if code else sys.stdout)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
