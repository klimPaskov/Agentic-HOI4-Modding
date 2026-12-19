"""Build the packed material textures expected by ``PdxMeshAdvanced``.

Meshy exports glTF metallic-roughness data as separate grayscale maps and as a
glTF packed map. HOI4 uses a different packed layout for the PDX ``spec``
and ``n`` slots. Keeping these conversions in the pilot runner makes the
material route repeatable and leaves the provider files untouched.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

from PIL import Image, ImageOps


PDX_SPECULAR_LEVEL = 32


def _percentile(channel: Image.Image, percent: float) -> int:
    histogram = channel.convert("L").histogram()
    target, running = sum(histogram) * percent / 100.0, 0
    for level, count in enumerate(histogram):
        running += count
        if running >= target:
            return level
    return 255


def remap_gloss_table(gloss: Image.Image, target_quantiles: Sequence[float]) -> list:
    """A 256-entry table that maps a glossiness channel onto a target distribution (quantile matching).

    Each level goes to the target value at its mid-rank among the non-zero pixels (zero stays zero: the empty
    parts of an atlas are matte and must not count toward the unit's distribution). `target_quantiles` holds the
    target's value at percentiles 0 to 100.
    """

    histogram = gloss.convert("L").histogram()
    counted = sum(histogram[1:])
    if counted <= 0:
        return list(range(256))
    target = list(target_quantiles)
    table, running = [0] * 256, 0
    for level in range(1, 256):
        count = histogram[level]
        if count:
            rank = (running + count / 2.0) / counted
            position = rank * (len(target) - 1)
            low = int(position)
            high = min(low + 1, len(target) - 1)
            value = target[low] + (target[high] - target[low]) * (position - low)
            table[level] = max(1, min(255, int(round(value))))
        running += count
    return table


def _channel_stats(image: Image.Image) -> Dict[str, Dict[str, float]]:
    """Return compact channel evidence for runtime texture QA."""

    rgba = image.convert("RGBA")
    result: Dict[str, Dict[str, float]] = {}
    for name, channel in zip(("R", "G", "B", "A"), rgba.split()):
        values = list(channel.getdata())
        result[name] = {
            "min": int(min(values)),
            "max": int(max(values)),
            "mean": round(sum(values) / len(values), 4),
        }
    return result


def _record(path: Path, root: Path) -> Dict[str, Any]:
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return {
        "path": str(path.resolve().relative_to(root.resolve())).replace("\\", "/"),
        "bytes": path.stat().st_size,
        "sha256": digest,
    }


def _replace_file(path: Path) -> None:
    """Remove an existing generated image before a Windows overwrite."""

    if path.exists():
        if not path.is_file():
            raise RuntimeError(f"Generated texture target is not a file: {path}")
        path.unlink()


PDX_METALLIC_SCALE = 0.35
PDX_GLOSS_SCALE = 0.65


def pack_pdx_specular_map(
    job: Path,
    specular_source_rel: str,
    specular_level: int = PDX_SPECULAR_LEVEL,
    gloss_scale: float = PDX_GLOSS_SCALE,
    gloss_p95_limit: Optional[float] = None,
    gloss_remap: Optional[Sequence[float]] = None,
) -> Dict[str, Any]:
    """Pack Meshy metallic and roughness maps into the HOI4 PDX layout.

    With `gloss_remap` (101 quantiles of a target glossiness distribution, `config/vanilla_gloss.json`) the unit's gloss is
    remapped onto that distribution instead of scaled (`remap_gloss`); `gloss_scale` and `gloss_p95_limit` are then ignored.
    With `gloss_p95_limit` the gloss scale is lowered, if need be, until the 95th percentile of the glossiness (alpha) is at
    most that (the kit's UNIT-DDS-SHINY warns above about 140): a shiny unit then keeps vanilla's range.

    `specular_level` (green) and `gloss_scale` (alpha) default to the Meshy values; a Tripo job passes its own
    (`runtime_specular_level`, `runtime_gloss_scale`), because Tripo's maps are far more matte than Meshy's.

    The source must be the provider's ``metallic_roughness.png``. The sibling
    grayscale maps are authoritative because the glTF packed alpha channel is
    not the HOI4 glossiness channel. The resulting channels are R=0,
    G=specular level, B=metallic, and A=255-roughness.
    PdxMeshAdvanced uses spec.A as Glossiness in the installed vanilla shader.
    """

    source = (job / specular_source_rel).resolve()
    if source.name.casefold() != "metallic_roughness.png":
        return {
            "status": "not_required",
            "source": str(source.relative_to(job)).replace("\\", "/"),
        }
    metal = source.with_name("metallic.png")
    rough = source.with_name("roughness.png")
    if not source.is_file() and not (metal.is_file() and rough.is_file()):
        raise FileNotFoundError(
            f"PDX material packing requires the provider packed map or its "
            f"metallic/roughness siblings: {source}"
        )
    for path in (metal, rough):
        if not path.is_file():
            raise FileNotFoundError(
                f"PDX material packing requires the provider sibling map: {path}"
            )

    with Image.open(metal) as metal_image, Image.open(rough) as rough_image:
        metal_l = metal_image.convert("L")
        rough_l = rough_image.convert("L")
        if metal_l.size != rough_l.size:
            raise ValueError(
                f"Metallic and roughness maps must have the same dimensions: "
                f"{metal_l.size} != {rough_l.size}"
            )
        zero = Image.new("L", metal_l.size, 0)
        specular = Image.new("L", metal_l.size, int(specular_level))
        # Meshy materials are far shinier than vanilla units, whose specular maps keep metalness
        # (blue) near 10-21 mean and 57-79 at the 95th percentile, and glossiness (alpha) near
        # 36-87 mean and 77-114 at the 95th percentile (ENG, FRA, FIN infantry, 1.19.4.1). Unscaled,
        # a total conversion mod's knights rendered with white specular speckles in game, so both channels are scaled.
        metal_l = metal_l.point(lambda value: round(value * PDX_METALLIC_SCALE))
        raw_gloss = ImageOps.invert(rough_l)
        if gloss_p95_limit is not None and gloss_remap is None:
            raw_p95 = float(_percentile(raw_gloss, 95.0))
            if raw_p95 > 0:
                gloss_scale = min(gloss_scale, gloss_p95_limit / raw_p95)
        if gloss_remap is not None:
            gloss_l = raw_gloss.point(remap_gloss_table(raw_gloss, gloss_remap))
        else:
            gloss_l = raw_gloss.point(lambda value: min(255, round(value * gloss_scale)))
        packed = Image.merge("RGBA", (zero, specular, metal_l, gloss_l))

    output = source.with_name("pdx_specular.png")
    _replace_file(output)
    packed.save(output, format="PNG", optimize=True)
    report = {
        "status": "packed",
        "layout": {
            "red": "unused_mask_zero",
            "green": f"specular_level_{int(specular_level)}",
            "blue": "metallic",
            "alpha": "glossiness_255_minus_roughness",
        },
        "gloss_scale": round(gloss_scale, 4),
        "source": {
            "glTF_packed_map": _record(source, job) if source.is_file() else None,
            "metallic": _record(metal, job),
            "roughness": _record(rough, job),
        },
        "output": _record(output, job),
        "dimensions": list(packed.size),
        "channel_stats": _channel_stats(packed),
    }
    report_path = job / "blender" / "reports" / "pdx_material_pack.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return report


def pack_pdx_specular_channels(
    job: Path,
    metallic_source_rel: str,
    roughness_source_rel: str,
    output_rel: str,
) -> Dict[str, Any]:
    """Pack separate metallic and roughness maps into a PDX specular texture."""

    metallic = (job / metallic_source_rel).resolve()
    roughness = (job / roughness_source_rel).resolve()
    output = (job / output_rel).resolve()
    for path in (metallic, roughness):
        if not path.is_file():
            raise FileNotFoundError(path)
    with Image.open(metallic) as metallic_image, Image.open(roughness) as roughness_image:
        metallic_l = metallic_image.convert("L")
        roughness_l = roughness_image.convert("L")
        if metallic_l.size != roughness_l.size:
            raise ValueError(
                f"Metallic and roughness maps must have the same dimensions: "
                f"{metallic_l.size} != {roughness_l.size}"
            )
        zero = Image.new("L", metallic_l.size, 0)
        specular = Image.new("L", metallic_l.size, PDX_SPECULAR_LEVEL)
        metallic_l = metallic_l.point(lambda value: round(value * PDX_METALLIC_SCALE))
        gloss_l = ImageOps.invert(roughness_l).point(lambda value: round(value * PDX_GLOSS_SCALE))
        packed = Image.merge("RGBA", (zero, specular, metallic_l, gloss_l))
    output.parent.mkdir(parents=True, exist_ok=True)
    _replace_file(output)
    packed.save(output, format="PNG", optimize=True)
    report = {
        "status": "packed",
        "layout": {
            "red": "unused_mask_zero",
            "green": f"specular_level_{PDX_SPECULAR_LEVEL}",
            "blue": "metallic",
            "alpha": "glossiness_255_minus_roughness",
        },
        "source": {
            "metallic": _record(metallic, job),
            "roughness": _record(roughness, job),
        },
        "output": _record(output, job),
        "dimensions": list(packed.size),
        "channel_stats": _channel_stats(packed),
    }
    report_path = job / "blender" / "reports" / "pdx_generation_specular_pack.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return report


def ensure_gltf_metallic_roughness_map(job: Path, source_rel: str) -> Dict[str, Any]:
    """Create a glTF-convention packed map when a provider only supplies sibling channels."""

    source = (job / source_rel).resolve()
    if source.is_file():
        return {"status": "present", "output": _record(source, job)}
    metallic = source.with_name("metallic.png")
    roughness = source.with_name("roughness.png")
    for path in (metallic, roughness):
        if not path.is_file():
            raise FileNotFoundError(path)
    with Image.open(metallic) as metallic_image, Image.open(roughness) as roughness_image:
        metallic_l = metallic_image.convert("L")
        roughness_l = roughness_image.convert("L")
        if metallic_l.size != roughness_l.size:
            raise ValueError(
                f"Metallic and roughness maps must have the same dimensions: "
                f"{metallic_l.size} != {roughness_l.size}"
            )
        zero = Image.new("L", metallic_l.size, 0)
        opaque = Image.new("L", metallic_l.size, 255)
        packed = Image.merge("RGBA", (zero, roughness_l, metallic_l, opaque))
    source.parent.mkdir(parents=True, exist_ok=True)
    _replace_file(source)
    packed.save(source, format="PNG", optimize=True)
    report = {
        "status": "created_from_siblings",
        "source": {
            "metallic": _record(metallic, job),
            "roughness": _record(roughness, job),
        },
        "output": _record(source, job),
        "dimensions": list(packed.size),
    }
    report_path = job / "blender" / "reports" / "gltf_metallic_roughness_source.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return report


def pack_pdx_normal_map(job: Path, normal_source_rel: str) -> Dict[str, Any]:
    """Pack a conventional RGB tangent normal into HOI4's PDX ``n`` layout.

    The pinned ``io_pdx_mesh`` material route reads the PDX normal texture's
    green channel as tangent X, its alpha channel as tangent Y, and supplies a
    constant tangent Z. The provider's RGB normal therefore needs R=unused,
    G=source.R, B=unused, and A=source.G. The previous pack put source.R in
    the unused red channel and left the engine's tangent-X channel at zero,
    which produced the bright, broken surfaces seen in the pilot's map render.
    """

    source = (job / normal_source_rel).resolve()
    if source.name.casefold() == "pdx_normal.png":
        with Image.open(source) as packed_source:
            stats = _channel_stats(packed_source)
        if stats["R"]["max"] != 0 or stats["B"]["max"] != 0:
            raise ValueError(
                f"Existing PDX normal has non-zero unused channels: {source}"
            )
        return {
            "status": "already_packed",
            "output": _record(source, job),
            "channel_stats": stats,
        }
    if not source.is_file():
        raise FileNotFoundError(f"PDX normal packing requires the provider normal map: {source}")

    with Image.open(source) as source_image:
        rgba = source_image.convert("RGBA")
        red = rgba.getchannel("R")
        green = rgba.getchannel("G")
        zero = Image.new("L", rgba.size, 0)
        packed = Image.merge("RGBA", (zero, red, zero, green))

    output = source.with_name("pdx_normal.png")
    _replace_file(output)
    packed.save(output, format="PNG", optimize=True)
    report = {
        "status": "packed",
        "layout": {
            "red": "unused_zero",
            "green": "source_normal_red_tangent_x",
            "blue": "unused_zero",
            "alpha": "source_normal_green_tangent_y",
        },
        "source": _record(source, job),
        "output": _record(output, job),
        "dimensions": list(packed.size),
        "channel_stats": _channel_stats(packed),
    }
    report_path = job / "blender" / "reports" / "pdx_normal_pack.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return report


def prepare_texture_source_rels(job: Path, source_rels: Dict[str, str]) -> Dict[str, str]:
    """Return Blender-friendly source paths while preparing runtime packs."""

    result = dict(source_rels)
    specular = result.get("specular")
    if not specular:
        return result
    if Path(specular).name.casefold() == "metallic_roughness.png":
        ensure_gltf_metallic_roughness_map(job, specular)
    report = pack_pdx_specular_map(job, specular)
    if report.get("status") == "packed":
        # The PDX packed map is for the final DDS only. Blender's Principled
        # roughness input must receive the provider roughness channel, or the
        # PDX mask/specular channels make the working preview appear chrome
        # black and exaggerate every normal-map defect.
        result["specular"] = str(
            Path(specular).with_name("roughness.png")
        ).replace("\\", "/")
    normal = result.get("normal")
    if normal:
        # Keep the conventional RGB normal in the Blender working scene so
        # previews and deformation review remain visually meaningful. The PDX
        # packed companion is selected only for the runtime DDS in the pilot
        # runner after Blender has extracted the working textures.
        pack_pdx_normal_map(job, normal)
    return result
