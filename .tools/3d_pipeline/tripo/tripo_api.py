"""Tripo's API route: a small client that uses the user's own key. NOT RECOMMENDED because of cost, and UNTESTED against the live API.

    py -3.13 -B .tools/3d_pipeline/tripo/tripo_api.py balance
    py -3.13 -B .tools/3d_pipeline/tripo/tripo_api.py unit <picture.png> <inbox folder> <asset_slug> --clip preset:idle --clip preset:walk --max-credits 120 --yes

Tripo's API platform bills separately from the website, and the same model costs more credits there than on the page or the
Canvas, so the by-hand and Chrome routes stay the recommended ones. This client exists for users who have an API key and want
the agent to run without a browser. It reads the key from `TRIPO_API_KEY` and never prints it.

The request and response shapes follow Tripo's public API documentation (v2 openapi: upload, task, task status, balance). The
kit's tests run against hand-written responses only, because no live key was available when this was written. The first live
run may therefore need a fix: if a call fails, read the error line, compare it with https://platform.tripo3d.ai/docs and
report it as an issue on the kit repository.

The unit flow: upload the picture, make an HD model, rig it, make one clip per `--clip` from the rig, and download each into
`<inbox>/clips/`. Join them as the Canvas path does (`tripo/join_clips.py`, see docs/3d-canvas.md), then go on with the card
from its attack check. Nothing is spent without `--yes`, and `--max-credits` stops the run before a step that would pass it.
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

BASE_URL = "https://api.tripo3d.ai/v2/openapi"
KEY_ENV = "TRIPO_API_KEY"
# What the card's settings map to on the API: texture and PBR on, 20000 faces, triangle mesh.
MODEL_SETTINGS = {"texture": True, "pbr": True, "face_limit": 20000, "quad": False}
RIG_SPEC = "mixamo"


class TripoApiError(RuntimeError):
    """A Tripo API call failed. The message never holds the key."""


# A transport takes (method, url, headers, body bytes or None) and returns (status, body bytes). Tests pass a fake one.
Transport = Callable[[str, str, Dict[str, str], Optional[bytes]], Tuple[int, bytes]]


def urllib_transport(method: str, url: str, headers: Dict[str, str], body: Optional[bytes]) -> Tuple[int, bytes]:
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310 - the URL is BASE_URL or a link Tripo returned
            return response.status, response.read(256 * 1024 * 1024)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(64 * 1024)
    except (urllib.error.URLError, OSError) as exc:
        raise TripoApiError(f"Tripo could not be reached ({type(exc).__name__})") from None


class TripoApi:
    def __init__(
        self,
        key: str,
        transport: Transport = urllib_transport,
        sleep: Callable[[float], None] = time.sleep,
        poll_seconds: float = 5.0,
        max_polls: int = 240,
    ):
        if not key.strip():
            raise TripoApiError(f"no {KEY_ENV} set")
        self._key = key.strip()
        self._transport = transport
        self._sleep = sleep
        self.poll_seconds = poll_seconds
        self.max_polls = max_polls

    def _call(self, method: str, path: str, payload: Optional[Dict[str, Any]] = None, raw: Optional[Tuple[bytes, str]] = None) -> Dict[str, Any]:
        headers = {"Authorization": f"Bearer {self._key}", "User-Agent": "hoi4-3d-model-pipeline"}
        body: Optional[bytes] = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(payload).encode("utf-8")
        elif raw is not None:
            body, headers["Content-Type"] = raw
        status, data = self._transport(method, f"{BASE_URL}{path}", headers, body)
        try:
            answer = json.loads(data.decode("utf-8"))
        except ValueError:
            raise TripoApiError(f"Tripo answered {path} with HTTP {status} and no JSON") from None
        if status >= 400 or not isinstance(answer, dict) or answer.get("code") != 0:
            code = answer.get("code") if isinstance(answer, dict) else None
            message = str(answer.get("message", "")) if isinstance(answer, dict) else ""
            raise TripoApiError(f"Tripo refused {path} (HTTP {status}, code {code}) {message}".strip())
        return answer.get("data") or {}

    def balance(self) -> float:
        return float(self._call("GET", "/user/balance")["balance"])

    def upload(self, picture: Path) -> str:
        """Upload a picture and return its file token."""
        suffix = picture.suffix.lower().lstrip(".")
        if suffix not in ("png", "jpg", "jpeg", "webp"):
            raise TripoApiError(f"{picture.name}: Tripo takes png, jpg or webp pictures")
        boundary = uuid.uuid4().hex
        mime = mimetypes.guess_type(picture.name)[0] or "application/octet-stream"
        head = f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{picture.name}"\r\nContent-Type: {mime}\r\n\r\n'.encode()
        body = head + picture.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
        data = self._call("POST", "/upload", raw=(body, f"multipart/form-data; boundary={boundary}"))
        return str(data["image_token"])

    def start(self, payload: Dict[str, Any]) -> str:
        return str(self._call("POST", "/task", payload)["task_id"])

    def wait(self, task_id: str) -> Dict[str, Any]:
        """Poll a task until it ends. Returns its data (with `output`). Raises on failure or when it never ends."""
        for _ in range(self.max_polls):
            data = self._call("GET", f"/task/{task_id}")
            status = data.get("status")
            if status == "success":
                return data
            if status in ("failed", "cancelled", "banned", "expired", "unknown"):
                raise TripoApiError(f"task {task_id} ended as {status} (Tripo returns the credits of a failed task)")
            self._sleep(self.poll_seconds)
        raise TripoApiError(f"task {task_id} did not finish in time")

    def download(self, url: str, target: Path) -> None:
        status, data = self._transport("GET", url, {"User-Agent": "hoi4-3d-model-pipeline"}, None)  # a signed link: the key is not sent
        if status != 200 or not data:
            raise TripoApiError(f"download of {target.name} failed (HTTP {status})")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


def model_url(task: Dict[str, Any]) -> str:
    output = task.get("output") or {}
    url = output.get("pbr_model") or output.get("model")
    if not url:
        raise TripoApiError("the finished task holds no model link")
    return str(url)


def make_unit(
    api: TripoApi, picture: Path, inbox: Path, slug: str, clips: List[str], max_credits: float, log: Callable[[str], None] = print
) -> List[Path]:
    """Picture to rigged model to one GLB per clip. Stops before a step the credit cap does not cover."""
    start = api.balance()
    log(f"API balance {start:g} credits, cap {max_credits:g}")

    def spent() -> float:
        return start - api.balance()

    token = api.upload(picture)
    kind = picture.suffix.lower().lstrip(".").replace("jpeg", "jpg")
    model_id = api.start({"type": "image_to_model", "file": {"type": kind, "file_token": token}, **MODEL_SETTINGS})
    log(f"HD model task {model_id}")
    api.wait(model_id)
    if spent() > max_credits:
        raise TripoApiError(f"the model alone cost {spent():g} credits, over the cap {max_credits:g}; stopped before the rig")
    rig_id = api.start({"type": "animate_rig", "original_model_task_id": model_id, "out_format": "glb", "spec": RIG_SPEC})
    log(f"rig task {rig_id}")
    api.wait(rig_id)
    written: List[Path] = []
    for clip in clips:
        if spent() > max_credits:
            raise TripoApiError(f"{spent():g} credits spent, over the cap {max_credits:g}; stopped before clip {clip}")
        task_id = api.start({"type": "animate_retarget", "original_model_task_id": rig_id, "animation": clip, "out_format": "glb"})
        done = api.wait(task_id)
        name = clip.split(":", 1)[-1].replace("/", "_")
        target = inbox / "clips" / f"{slug}__{name}.glb"
        api.download(model_url(done), target)
        written.append(target)
        log(f"clip {clip} saved as {target}")
    log(f"spent about {spent():g} credits")
    return written


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("balance", help="print the API balance (free)")
    unit = sub.add_parser("unit", help="picture to rigged clips (spends credits)")
    unit.add_argument("picture", type=Path)
    unit.add_argument("inbox", type=Path)
    unit.add_argument("slug")
    unit.add_argument("--clip", action="append", default=[], help="a preset such as preset:walk, once per clip")
    unit.add_argument("--max-credits", type=float, required=True)
    unit.add_argument("--yes", action="store_true", help="confirm that the run may spend credits")
    args = parser.parse_args(argv)
    try:
        api = TripoApi(os.environ.get(KEY_ENV, ""))
        if args.command == "balance":
            print(f"API balance: {api.balance():g} credits")
            return 0
        if not args.yes:
            print("This spends API credits (the API costs more than the website). Run again with --yes after the user agreed to the cap.")
            return 2
        if not args.clip:
            print("Give at least one --clip, for example --clip preset:idle.")
            return 2
        make_unit(api, args.picture, args.inbox, args.slug, args.clip, args.max_credits)
    except TripoApiError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
