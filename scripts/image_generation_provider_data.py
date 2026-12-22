"""Canonical image-provider catalog inserted into the published manifest."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from coding_environment_data import MCP_ROUTE_CLIENTS  # noqa: E402

ALL_CLIENTS = list(MCP_ROUTE_CLIENTS)

IMAGEGEN_REPOSITORY = "hoops-mccann-dev/hoi4-imagegen-mcp"
IMAGEGEN_VERSION = "1.0.1"
IMAGEGEN_INSTALL_ROOT = ".tools/image_generation/hoi4-imagegen"
IMAGEGEN_COMPONENT_ID = "imagegen.hoi4_imagegen"
# Published v1.0.1 release assets (SHA256SUMS of the release, sizes from the GitHub release).
# HOI4 Agentic Setup downloads only the URL it derives from the version and target, and checks size and hash first.
IMAGEGEN_RELEASE_ASSETS = {
    "x86_64-pc-windows-msvc": ("zip", 21625801, "ba396dedbb57e04638ffdd4ed7176f273df123030ac3fff7292eb1556f5fa374"),
    "aarch64-apple-darwin": ("tar.gz", 21636757, "8dcc843c0310bcaca7def60e1def097e80202732c8772578132035ca1e5ff81c"),
    "x86_64-apple-darwin": ("tar.gz", 23684321, "3d273aa35f3d3f1577b47c656fe64edad543a4edb2fb8660e8fde8ed478e2ffa"),
    "x86_64-unknown-linux-gnu": ("tar.gz", 26051461, "609f872dcc5176a027eaedb514393e52cbf011d83608639f8df05fa51d9758cc"),
    "aarch64-unknown-linux-gnu": ("tar.gz", 25093331, "c91c776547d1f60a6792e298b8e54ba34d9b31b2e79cceeaabe76dcd373b8966"),
}
IMAGEGEN_CREDENTIAL_FIELDS = [
    {"id": "openai_api_key", "display_name": "OpenAI API key", "environment_name": "OPENAI_API_KEY"},
    {"id": "gemini_api_key", "display_name": "Gemini API key", "environment_name": "GEMINI_API_KEY"},
    {"id": "fal_key", "display_name": "fal key", "environment_name": "FAL_KEY"},
    {"id": "comfyui_api_key", "display_name": "ComfyUI API key", "environment_name": "COMFYUI_API_KEY"},
    {"id": "replicate_api_token", "display_name": "Replicate API token", "environment_name": "REPLICATE_API_TOKEN"},
    {"id": "bfl_api_key", "display_name": "Black Forest Labs API key", "environment_name": "BFL_API_KEY"},
    {"id": "leonardo_api_key", "display_name": "Leonardo API key", "environment_name": "LEONARDO_API_KEY"},
    {"id": "stability_api_key", "display_name": "Stability API key", "environment_name": "STABILITY_API_KEY"},
    {"id": "ideogram_api_key", "display_name": "Ideogram API key", "environment_name": "IDEOGRAM_API_KEY"},
    {"id": "recraft_api_key", "display_name": "Recraft API key", "environment_name": "RECRAFT_API_KEY"},
    {"id": "xai_api_key", "display_name": "xAI API key", "environment_name": "XAI_API_KEY"},
    {"id": "together_api_key", "display_name": "Together API key", "environment_name": "TOGETHER_API_KEY"},
    {"id": "openrouter_api_key", "display_name": "OpenRouter API key", "environment_name": "OPENROUTER_API_KEY"},
    {"id": "huggingface_token", "display_name": "Hugging Face token", "environment_name": "HF_TOKEN"},
    {"id": "openai_compatible_api_key", "display_name": "OpenAI-compatible server API key", "environment_name": "OPENAI_COMPATIBLE_API_KEY"},
]

COMFYUI_DEFAULT_ENDPOINT = "http://127.0.0.1:8188"
COMFYUI_DEFAULT_WORKFLOW = ".hoi4-imagegen/comfyui/text_to_image.json"
SDWEBUI_DEFAULT_ENDPOINT = "http://127.0.0.1:7860"


def _endpoint(provider: str) -> dict:
    default = COMFYUI_DEFAULT_ENDPOINT if provider == "comfyui" else SDWEBUI_DEFAULT_ENDPOINT
    return {"key": f"providers.{provider}.endpoint", "kind": "url", "required": True, "default": default}


# The backends HOI4 Agentic Setup offers for the hoi4-imagegen route, in display order. The keys are the
# environment variables hoi4-imagegen reads (`key_env_names`), the settings are the values it reads from
# `.hoi4-imagegen/config.toml`, and `replaces_providers` names the older stand-alone rows each one supersedes.
# Only the ChatGPT sign-in has been verified against the real service.
IMAGEGEN_BACKENDS = [
    {"id": "chatgpt_login", "display_name": "ChatGPT sign-in", "default": True, "credential_field": None,
     "live_verified": True},
    {"id": "openai", "display_name": "OpenAI Images API", "credential_field": "openai_api_key", "replaces_providers": ["openai_api"]},
    {"id": "gemini", "display_name": "Google Gemini", "credential_field": "gemini_api_key", "replaces_providers": ["gemini_api"]},
    {"id": "fal", "display_name": "fal.ai", "credential_field": "fal_key", "replaces_providers": ["fal_ai"]},
    {"id": "comfyui", "display_name": "ComfyUI (local server)", "credential_field": "comfyui_api_key",
     "settings": [_endpoint("comfyui"),
                  {"key": "providers.comfyui.workflow", "kind": "project_path", "required": True, "default": COMFYUI_DEFAULT_WORKFLOW}],
     "replaces_providers": ["comfyui_local"]},
    {"id": "replicate", "display_name": "Replicate", "credential_field": "replicate_api_token", "replaces_providers": ["replicate"]},
    {"id": "bfl", "display_name": "Black Forest Labs", "credential_field": "bfl_api_key", "replaces_providers": ["black_forest_labs"]},
    {"id": "leonardo", "display_name": "Leonardo", "credential_field": "leonardo_api_key", "replaces_providers": ["leonardo"]},
    {"id": "stability", "display_name": "Stability AI", "credential_field": "stability_api_key", "replaces_providers": ["stability_ai"]},
    {"id": "ideogram", "display_name": "Ideogram", "credential_field": "ideogram_api_key", "replaces_providers": ["ideogram"]},
    {"id": "recraft", "display_name": "Recraft", "credential_field": "recraft_api_key", "replaces_providers": ["recraft"]},
    {"id": "xai", "display_name": "xAI Grok", "credential_field": "xai_api_key", "replaces_providers": ["xai_grok"]},
    {"id": "together", "display_name": "Together AI", "credential_field": "together_api_key", "replaces_providers": ["together_ai"]},
    {"id": "openrouter", "display_name": "OpenRouter", "credential_field": "openrouter_api_key", "replaces_providers": ["openrouter"]},
    {"id": "huggingface", "display_name": "Hugging Face", "credential_field": "huggingface_token", "replaces_providers": ["huggingface_inference"]},
    {"id": "openai_compatible", "display_name": "OpenAI-compatible server", "credential_field": "openai_compatible_api_key",
     "settings": [{"key": "providers.openai_compatible.base_url", "kind": "url", "required": True},
                  {"key": "providers.openai_compatible.model", "kind": "text", "required": True}]},
    {"id": "automatic1111", "display_name": "Automatic1111 WebUI (local server)", "credential_field": None,
     "settings": [_endpoint("automatic1111")], "replaces_providers": ["automatic1111_local"]},
    {"id": "forge", "display_name": "Stable Diffusion WebUI Forge (local server)", "credential_field": None,
     "settings": [_endpoint("forge")], "replaces_providers": ["forge_local"]},
]


def build_imagegen_backends() -> list[dict]:
    """The `route.backends` declaration, every entry complete."""
    backends = []
    for entry in IMAGEGEN_BACKENDS:
        backends.append({
            "id": entry["id"],
            "display_name": entry["display_name"],
            "default": entry.get("default", False),
            "credential_field": entry["credential_field"],
            "replaces_providers": list(entry.get("replaces_providers", [])),
            "settings": [dict(setting) for setting in entry.get("settings", [])],
            "live_verified": entry.get("live_verified", False),
        })
    return backends


def build_imagegen_release_binary(version: str = IMAGEGEN_VERSION) -> dict:
    """The `route.release_binary` declaration: one verified archive per platform target."""
    targets = {}
    for triple, (archive, size, sha256) in IMAGEGEN_RELEASE_ASSETS.items():
        folder = f"hoi4-imagegen-v{version}-{triple}"
        suffix = ".exe" if "windows" in triple else ""
        targets[triple] = {
            "url": f"https://github.com/{IMAGEGEN_REPOSITORY}/releases/download/v{version}/{folder}.{archive}",
            "sha256": sha256,
            "size": size,
            "archive": archive,
            "entries": {"mcp": f"{folder}/hoi4-imagegen-mcp{suffix}", "cli": f"{folder}/hoi4-imagegen{suffix}"},
        }
    return {"version": version, "install_root": IMAGEGEN_INSTALL_ROOT, "targets": targets}


def _route(provider_id: str, auth: str, *, kind: str = "stdio_adapter", component: str | None = None,
           source_repository: str | None = None, source_revision: str | None = None,
           package_name: str | None = None, package_version: str | None = None,
           package_tree_sha256: str | None = None, runtime_entry: str | None = None,
           tools: dict[str, str] | None = None, tool_arguments: dict | None = None,
           supported_models: list[str] | None = None,
           result_format: str | None = None, primary_environment: str | None = None,
           server_id: str | None = None, credential_fields: list[dict] | None = None,
           release_binary: dict | None = None, backends: list[dict] | None = None) -> dict:
    value = {
        "kind": kind,
        "auth_method": auth,
        "server_id": server_id or (f"hoi4_image_{provider_id}" if kind not in {"native", "manual"} else None),
        "url": None,
        "component_id": component if component is not None else ("imagegen.runtime" if kind == "stdio_adapter" else None),
        "source_repository": source_repository,
        "source_revision": source_revision,
        "package_name": package_name,
        "package_version": package_version,
        "package_tree_sha256": package_tree_sha256,
        "source_tree_sha256": None,
        "package_lock_sha256": None,
        "runtime_entry": runtime_entry or (".tools/image_generation/runtime/server.py" if kind == "stdio_adapter" else None),
        "tool_names": tools if tools is not None else {
            "generate": "generate_image",
            "edit": "edit_image",
            "background_removal": "remove_background",
            "auth_status": "image_auth_status",
        },
        "supported_models": supported_models or [],
        "tool_arguments": tool_arguments if tool_arguments is not None else {
            "prompt": "prompt",
            "output_path": "out",
            "reference_images": "reference_images",
            "reference_image": "image",
            "width": "width",
            "height": "height",
            "transparent_background": "transparent_background",
        },
        "required_environment_names": [],
        "auth_headers": [],
        "api_protocol": None,
        "api_base_url": None,
        "default_model": None,
        "result_format": result_format or ("manual" if kind == "manual" else "png"),
        "credential_fields": credential_fields or [],
        "requires_primary_coding_environment": primary_environment,
    }
    if release_binary is not None:
        value["release_binary"] = release_binary
    if backends is not None:
        value["backends"] = backends
    return value


def _capabilities(*, references: bool, edits: bool, alpha: bool,
                  width: int | None = None, height: int | None = None,
                  maximum_pixels: int | None = None, reference_limit: int | None = None,
                  accepts_dimensions: bool = False, size_notes: str = "", reference_notes: str = "",
                  alpha_notes: str = "", edit_fallback: str = "",
                  background_removal: bool = False) -> dict:
    return {
        "reference_images": {
            "supported": references,
            "max_count": reference_limit,
            "notes": reference_notes or "Limits depend on the selected model.",
        },
        "image_edits": edits,
        "background_removal": background_removal,
        "transparent_background": {
            "native": alpha,
            "request_parameter": "transparent_background" if alpha else None,
            "notes": alpha_notes or ("Request a transparent PNG when supported and verify its alpha." if alpha else "Native alpha is not documented for this route."),
        },
        "size_limits": {
            "accepts_dimensions": accepts_dimensions,
            "maximum_width_px": width,
            "maximum_height_px": height,
            "maximum_pixels": maximum_pixels,
            "notes": size_notes or (
                "Use dimensions supported by the selected model."
                if accepts_dimensions else "This route uses the model's default image size; limits can vary by model."
            ),
        },
        "one_image_per_call": True,
        "alpha_verification": "Open the saved PNG and check its alpha channel before treating it as transparent.",
        "fallback_if_no_alpha": "Use a selected background-removal route and verify alpha; if none is configured, ask the maintainer for another route.",
        "fallback_if_no_edits": edit_fallback or "Make a new image from the reference if that fits, or choose another configured provider for an edit.",
    }


def _reference(name: str, url: str, maintenance: str, authentication: str,
               tools: list[str] | None = None, notes: str = "", version: str | None = None) -> dict:
    value = {
        "name": name,
        "url": url,
        "maintenance": maintenance,
        "authentication": authentication,
        "notes": notes,
        "tool_names": tools or [],
    }
    if version:
        value["version"] = version
    return value


def build_image_model_profiles() -> dict:
    """Reviewed request contracts; published beside the runtime, never accepted from project settings."""
    def profile(label: str, payload: dict, *, edit_endpoint: str | None = None,
                dimensions: bool = False, maximum: int = 2048, pixels: int = 4_194_304,
                minimum: int = 256, multiple: int = 32, alpha: bool = False,
                result_format: str = "png", aspect_ratios: list[str] | None = None,
                resolutions: list[str] | None = None) -> dict:
        return {
            "display_name": label,
            "payload": payload,
            "edit_endpoint": edit_endpoint,
            "result_format": result_format,
            "aspect_ratios": aspect_ratios or [],
            "resolutions": resolutions or [],
            "minimum_dimension": minimum,
            "dimension_multiple": multiple,
            "capabilities": _capabilities(
                references=bool(edit_endpoint), edits=bool(edit_endpoint), alpha=alpha,
                accepts_dimensions=dimensions, width=maximum, height=maximum,
                maximum_pixels=pixels, reference_limit=1 if edit_endpoint else 0,
                reference_notes="This adapter accepts one local reference." if edit_endpoint else "This adapter exposes text-to-image only.",
                size_notes=(f"Adapter bounds: {minimum}-{maximum} pixels per edge in multiples of {multiple}, at most {pixels} total pixels."
                            if dimensions else "Use the model's default size or its listed aspect-ratio and resolution controls.")),
        }

    nano_ratios = ["auto", "21:9", "16:9", "3:2", "4:3", "5:4", "1:1", "4:5", "3:4", "2:3", "9:16"]
    fal = {
        "fal-ai/flux-2-pro": profile("FLUX.2 Pro", {"image_size": "square_hd", "output_format": "png"},
            edit_endpoint="fal-ai/flux-2-pro/edit", dimensions=True, maximum=2560),
        "fal-ai/flux-2-flex": profile("FLUX.2 Flex", {"image_size": "square_hd", "output_format": "png"},
            edit_endpoint="fal-ai/flux-2-flex/edit", dimensions=True, maximum=2560),
        "fal-ai/flux/dev": profile("FLUX.1 Dev", {"image_size": "square_hd", "num_images": 1, "output_format": "png"}, dimensions=True),
        "fal-ai/flux/schnell": profile("FLUX.1 Schnell", {"image_size": "square_hd", "num_images": 1, "output_format": "png"}, dimensions=True),
        "fal-ai/bytedance/seedream/v4.5/text-to-image": profile("Seedream 4.5", {"image_size": "auto_2K", "num_images": 1, "max_images": 1},
            edit_endpoint="fal-ai/bytedance/seedream/v4.5/edit", dimensions=True, minimum=1920, maximum=4096, pixels=16_777_216, multiple=1),
        "fal-ai/nano-banana-2": profile("Nano Banana 2", {"num_images": 1, "output_format": "png", "limit_generations": True, "resolution": "1K"},
            edit_endpoint="fal-ai/nano-banana-2/edit", maximum=4096, pixels=16_777_216,
            aspect_ratios=nano_ratios + ["4:1", "1:4", "8:1", "1:8"], resolutions=["0.5K", "1K", "2K", "4K"]),
        "fal-ai/nano-banana-pro": profile("Nano Banana Pro", {"num_images": 1, "output_format": "png", "limit_generations": True, "resolution": "1K"},
            edit_endpoint="fal-ai/nano-banana-pro/edit", maximum=4096, pixels=16_777_216,
            aspect_ratios=nano_ratios, resolutions=["1K", "2K", "4K"]),
        "fal-ai/recraft/v4/text-to-image": profile("Recraft V4", {"image_size": "square_hd"}, result_format="webp"),
        "fal-ai/ideogram/v3": profile("Ideogram V3", {"image_size": "square_hd", "num_images": 1}),
        "fal-ai/ideogram/v3/generate-transparent": profile("Ideogram V3 Transparent", {"num_images": 1}, alpha=True,
            aspect_ratios=["1:3", "3:1", "1:2", "2:1", "9:16", "16:9", "10:16", "16:10", "2:3", "3:2", "3:4", "4:3", "4:5", "5:4", "1:1"]),
    }
    for model, entry in fal.items():
        entry["documentation_urls"] = [f"https://fal.ai/models/{model}/api"]
        if entry["edit_endpoint"]:
            entry["documentation_urls"].append(f"https://fal.ai/models/{entry['edit_endpoint']}/api")
    replicate = {
        "black-forest-labs/flux-schnell": profile("FLUX Schnell", {"num_outputs": 1, "output_format": "png"}),
        "black-forest-labs/flux-dev": profile("FLUX Dev", {"num_outputs": 1, "output_format": "png"}),
        "black-forest-labs/flux-1.1-pro": profile("FLUX 1.1 Pro", {"output_format": "png"}),
    }
    for model, entry in replicate.items():
        entry["documentation_urls"] = [f"https://replicate.com/{model}/api/schema"]
        entry["capabilities"]["background_removal"] = True
    together = {
        "black-forest-labs/FLUX.2-pro": profile("FLUX.2 Pro", {}, dimensions=True),
        "black-forest-labs/FLUX.2-dev": profile("FLUX.2 Dev", {"steps": 20}, dimensions=True),
        "black-forest-labs/FLUX.2-flex": profile("FLUX.2 Flex", {}, dimensions=True),
        "black-forest-labs/FLUX.1.1-pro": profile("FLUX 1.1 Pro", {}, dimensions=True, maximum=1440, pixels=2_073_600),
    }
    for entry in together.values():
        entry["documentation_urls"] = ["https://docs.together.ai/docs/inference/images/overview", "https://docs.together.ai/docs/inference/images/parameters"]
        entry["capabilities"]["reference_images"]["notes"] = "The adapter does not publish local references to the public URLs required by Together."
    return {"fal_ai": fal, "replicate": replicate, "together_ai": together}


def _provider(provider_id: str, display_name: str, description: str, requirements: list[str],
              good_for: list[str], cost: str, models: list[str], auth: str,
              capabilities: dict, *, availability: str = "supported",
              clients: list[str] | None = None, route: dict | None = None,
              reference_mcp: dict | None = None) -> dict:
    value = {
        "id": provider_id,
        "display_name": display_name,
        "description": description,
        "availability": availability,
        "requirements": requirements,
        "good_for": good_for,
        "cost_summary": cost,
        "documentation_url": None,
        "models": models,
        "supported_coding_environments": clients or ALL_CLIENTS,
        "route": route or _route(provider_id, auth),
        "capabilities": capabilities,
    }
    if reference_mcp:
        value["reference_mcp"] = reference_mcp
    return value


def build_image_generation_table(source_root: Path | None = None) -> dict:
    """Return the single provider catalog used by app setup and asset guidance."""
    providers = [
        _provider(
            "hoi4_imagegen", "HOI4 image generation (hoi4-imagegen)",
            "Use the hoi4-imagegen MCP server: one grouped tool per asset group, each with a required family, and a ChatGPT login or your own API key.",
            ["HOI4 Agentic Setup installs the hoi4-imagegen binary and the project MCP entry.",
             "A ChatGPT login (`hoi4-imagegen login`) or an API key in the environment (OPENAI_API_KEY, GEMINI_API_KEY, FAL_KEY) or a ComfyUI endpoint."],
            ["Every HOI4 graphical asset family", "Style references from the mod first, vanilla second", "Plans with a cost estimate before any paid call"],
            "ChatGPT login: plan usage limits apply. API keys: pay per image, shown in the plan before generation.",
            ["ChatGPT image generation (gpt-6-luna at high effort)", "OpenAI Images API", "Gemini", "fal.ai", "ComfyUI"], "chatgpt_login",
            _capabilities(references=True, edits=True, alpha=True, width=3840, height=3840,
                reference_notes="Add references with hoi4.image_references (role and rights note). Style references come from the mod's own art first and from the kit's vanilla shelf second.",
                alpha_notes="The tool proves transparency from the saved pixels and refuses an opaque result for a transparent family.",
                edit_fallback="Use hoi4.image_edit with a precise instruction, then process, validate and review again."),
            route=_route("hoi4_imagegen", "chatgpt_login", kind="release_binary", component=IMAGEGEN_COMPONENT_ID, server_id="hoi4_imagegen",
                source_repository="https://github.com/hoops-mccann-dev/hoi4-imagegen-mcp",
                package_name="hoi4-imagegen", package_version=IMAGEGEN_VERSION,
                credential_fields=IMAGEGEN_CREDENTIAL_FIELDS, release_binary=build_imagegen_release_binary(),
                backends=build_imagegen_backends(),
                tools={"status": "hoi4.image_status", "families": "hoi4.image_families", "references": "hoi4.image_references",
                       "icon": "hoi4.image_icon", "picture": "hoi4.image_picture", "portrait": "hoi4.image_portrait",
                       "flag": "hoi4.image_flag", "unit": "hoi4.image_unit", "interface": "hoi4.image_interface",
                       "generate": "hoi4.image_generate", "edit": "hoi4.image_edit", "process": "hoi4.image_process",
                       "validate": "hoi4.image_validate", "preview": "hoi4.image_preview", "review": "hoi4.image_review",
                       "install": "hoi4.image_install", "audit": "hoi4.image_audit", "ledger": "hoi4.image_ledger", "cancel": "hoi4.image_cancel"},
                tool_arguments={"family": "family", "prompt": "brief", "output_path": None, "reference_images": "refs",
                                "quality": "quality", "size": None, "transparent_background": None}),
            reference_mcp=_reference("hoi4-imagegen", "https://github.com/hoops-mccann-dev/hoi4-imagegen-mcp", "official", "ChatGPT login or API keys read from the environment",
                ["hoi4.image_icon", "hoi4.image_picture", "hoi4.image_portrait", "hoi4.image_flag", "hoi4.image_unit", "hoi4.image_interface"],
                "Release binary installed by HOI4 Agentic Setup; the archives, sizes and hashes are declared in the provider route.", version=IMAGEGEN_VERSION)),
        _provider("openai_api", "OpenAI Images API", "Use OpenAI image models with a key saved on this computer.",
            ["An OpenAI API key saved in the operating-system credential store."], ["General image work", "Reference edits", "Transparent PNG output"],
            "Pay per image; price changes with model and quality.", ["GPT Image 2.6 Sunburst", "GPT Image 2.6 Flare", "GPT Image 2.5 Sunburst", "GPT Image 2.5 Flare", "GPT Image 2"], "api_key_vault",
            _capabilities(references=True, edits=True, alpha=True, accepts_dimensions=True, width=3840, height=3840, maximum_pixels=8_294_400, reference_limit=16,
                reference_notes="Reference count depends on model and endpoint. Use local image paths with the edit tool.",
                alpha_notes="Supported GPT Image models can request transparent output. Verify the saved alpha.")),
        _provider("gemini_api", "Google Gemini images (Nano Banana)", "Use Google image models through the Gemini API.",
            ["A Google AI Studio API key saved in the operating-system credential store."], ["Reference-guided generations", "Image edits", "Several visual styles"],
            "Pay per image; cost depends on model and resolution.", ["Nano Banana 2.1", "Nano Banana 2 (Gemini 3.1 Flash Image)", "Nano Banana Pro (Gemini 3 Pro Image)"], "api_key_vault",
            _capabilities(references=True, edits=True, alpha=False, width=4096, height=4096, reference_limit=14,
                reference_notes="Reference-image limits vary by model.", alpha_notes="The API does not promise native transparent output."),
            reference_mcp=_reference("gemini-mcp", "https://github.com/chrischall/gemini-mcp", "community", "Google API key", ["generate_image", "edit_image"], "The setup app uses its own pinned adapter for vault-backed keys.")),
        _provider("fal_ai", "fal.ai", "Choose image models from fal's hosted catalog.",
            ["A fal API key saved in the operating-system credential store."], ["FLUX", "Recraft", "Ideogram", "Seedream", "Nano Banana and more"],
            "Pay per selected model run; price and limits vary by endpoint.", [], "api_key_vault",
            _capabilities(references=True, edits=True, alpha=True, accepts_dimensions=True, width=4096, height=4096, maximum_pixels=16_777_216, reference_limit=1,
                reference_notes="One local reference is supported by FLUX.2, Seedream, and Nano Banana. Other included models are text-to-image only.",
                size_notes="Dimensions depend on model. Nano Banana uses resolution tiers; Recraft and Ideogram use default sizes. Inspect the selected tool's schema.",
                alpha_notes="Only the Ideogram V3 Transparent selection offers native alpha; every saved result is verified."),
            reference_mcp=_reference("fal MCP", "https://mcp.fal.ai/mcp", "official", "fal API key", ["run_model", "get_model_schema", "upload_file"], "Hosted MCP sends the key in an authorization header; the app-managed route keeps it in the OS vault.")),
        _provider("replicate", "Replicate", "Use hosted models from many image providers through one account.",
            ["A Replicate API token saved in the operating-system credential store."], ["Trying different model families", "Fast drafts", "Model variety"],
            "Pay per selected model run; FLUX Schnell is the default.", [], "api_key_vault",
            _capabilities(references=False, edits=False, alpha=False,
                reference_notes="The included FLUX Schnell, Dev, and 1.1 Pro routes expose text-to-image only.", alpha_notes="Use a selected background-removal route when the model does not return alpha.", background_removal=True),
            reference_mcp=_reference("Replicate MCP", "https://replicate.com/docs/reference/mcp", "official", "Replicate token", [], "The server exposes Replicate's model and prediction API.")),
        _provider("black_forest_labs", "Black Forest Labs (FLUX)", "Use FLUX through the Black Forest Labs API.",
            ["A BFL API key saved in the operating-system credential store."], ["Detailed scenes", "Reference composition", "Image-to-image edits"],
            "Pay per image; price depends on model and quality.", ["FLUX.2 Pro", "FLUX.2 Max", "FLUX.2 Flex"], "api_key_vault",
            _capabilities(references=True, edits=True, alpha=False, accepts_dimensions=True, width=4096, height=4096, maximum_pixels=4_194_304, reference_limit=1,
                reference_notes="The app adapter sends one reference image to the selected FLUX endpoint.", alpha_notes="Native alpha output is not documented."),
            reference_mcp=_reference("Official FLUX MCP", "https://mcp.bfl.ai", "official", "BFL account sign-in", ["generate_image", "generate_variations"], "The setup app uses the API adapter so the key stays in the OS vault.", "1.2.0")),
        _provider("stability_ai", "Stability AI", "Use Stable Image and Stable Diffusion models through the Stability API.",
            ["A Stability API key saved in the operating-system credential store."], ["Image generation", "Image-to-image work", "Background removal"],
            "Pay per image; some image operations cost extra.", ["Stable Image Core", "Stable Image Ultra"], "api_key_vault",
            _capabilities(references=True, edits=True, alpha=False, width=2048, height=2048, reference_limit=1,
                reference_notes="Image-to-image and control features depend on the endpoint.", alpha_notes="Use the API background-removal operation, then verify alpha.", background_removal=True),
            reference_mcp=_reference("Stability image MCP", "https://github.com/alesurli/mcp-stability-ai", "community", "Stability API key", ["generate_image", "edit_image", "remove_background"], "No first-party image MCP was found; the setup app uses its own reviewed API adapter.")),
        _provider("ideogram", "Ideogram", "Use Ideogram's image models through its API.",
            ["An Ideogram API key saved in the operating-system credential store."], ["Readable lettering", "Design images", "Reference edits"],
            "API use is billed through Ideogram credits.", ["Ideogram 4"], "api_key_vault",
            _capabilities(references=True, edits=True, alpha=True, width=8192, height=8192, reference_limit=1,
                reference_notes="The app adapter supports one reference image for edits. The transparent route uses a size tier.", alpha_notes="Request the transparent generation route and verify alpha."),
            reference_mcp=_reference("Ideogram MCP", "https://mcp.ideogram.ai/mcp", "official", "Ideogram account sign-in", ["generate_image", "describe_image", "remix_image"], "The setup app uses the API route so the key stays in the OS vault.")),
        _provider("recraft", "Recraft", "Use Recraft raster models through its API.",
            ["A Recraft API key saved in the operating-system credential store, plus API units."], ["Graphic design", "Vector images", "Style-guided edits"],
            "Pay per image or operation; raster generation starts at a few cents.", ["Recraft V4.1", "Recraft V4"], "api_key_vault",
            _capabilities(references=True, edits=True, alpha=False, width=2048, height=2048, reference_limit=10,
                reference_notes="Image references and sizes depend on model.", alpha_notes="Use the background-removal operation for alpha and verify the result.", background_removal=True),
            reference_mcp=_reference("Recraft MCP", "https://mcp.recraft.ai/mcp", "official", "Recraft API key", [], "The setup app uses the API route so keys stay in the OS vault.")),
        _provider("leonardo", "Leonardo.Ai", "Use Leonardo image models through its API.",
            ["A Leonardo API key saved in the operating-system credential store."], ["Realistic scenes", "Style references", "Image-to-image editing"],
            "Pay per model use; check the current API estimate.", ["Lucid Origin"], "api_key_vault",
            _capabilities(references=False, edits=False, alpha=False, accepts_dimensions=True, width=3840, height=3616,
                reference_notes="This app adapter supports text-to-image only; choose a model-specific client for edits.", alpha_notes="Native alpha output is not exposed by the default route."),
            reference_mcp=_reference("Leonardo MCP", "https://mcp.leonardo.ai/v1/mcp", "official", "Leonardo API key", [], "The app-managed route keeps the key in the OS vault.")),
        _provider("adobe_firefly", "Adobe Firefly", "Use Adobe Firefly through an organization-provided API.",
            ["An Adobe organization, service API key, and IMS access token stored in the operating-system credential store."], ["Style references", "Structure references", "Creative workflows"],
            "API pricing depends on organization access and credits.", ["Firefly Image 5"], "enterprise_credentials",
            _capabilities(references=True, edits=True, alpha=False,
                reference_notes="Reference options depend on the Firefly workflow.", alpha_notes="This connected workflow does not expose background removal; use a selected remover route and verify alpha."),
            availability="conditional",
            reference_mcp=_reference("Adobe Run-Workflow MCP", "https://run-workflow.adobe.io/mcp", "official", "Organization IMS token and service API key", [], "The organization configures its workflow tools. Ask the MCP for tools/list and use only the exact names it returns.")),
        _provider("xai_grok", "xAI Grok Imagine", "Use Grok Imagine for prompt-based images and reference edits.",
            ["An xAI API key saved in the operating-system credential store."], ["Photoreal images", "Reference-guided edits"],
            "Pay per image; resolution and quality change the price.", ["grok-imagine-image-2.0"], "api_key_vault",
            _capabilities(references=True, edits=True, alpha=False, width=2048, height=2048, reference_limit=5,
                reference_notes="The API accepts reference images for edits.", alpha_notes="Native transparent output is not documented."),
            reference_mcp=_reference("grok-mcp", "https://github.com/libraz/grok-mcp", "community", "xAI API key", ["generate_image", "edit_image"], "No official image-generation MCP was found; the app uses its reviewed API adapter.")),
        _provider("together_ai", "Together AI", "Use open image models through Together's hosted API.",
            ["A Together API key saved in the operating-system credential store."], ["FLUX models", "Open model families", "Fast hosted generation"],
            "Pay per model; the connected route uses FLUX.2 Pro.", ["FLUX.2 Pro"], "api_key_vault",
            _capabilities(references=False, edits=False, alpha=False, accepts_dimensions=True, width=1920, height=1920,
                reference_notes="FLUX.2 accepts URL references, but the setup route does not publish project files to a public URL.", alpha_notes="Native alpha is not documented."),
            reference_mcp=_reference("Together Images API", "https://www.together.ai/models/flux-2-pro", "official", "Together API key", ["generate_image", "edit_image"])),
        _provider("openrouter", "OpenRouter", "Use one account to try image models from many providers.",
            ["An OpenRouter API key saved in the operating-system credential store."], ["Comparing image models", "Choosing among providers", "Reference edits where supported"],
            "Pay per model; the connected route uses GPT Image 2.6 Sunburst.", ["GPT Image 2.6 Sunburst", "GPT Image 2.5 Sunburst"], "api_key_vault",
            _capabilities(references=True, edits=True, alpha=True, reference_limit=16,
                size_notes="Choose one of the selected model's supported aspect ratios; the model chooses output pixel dimensions.",
                reference_notes="The connected model accepts reference images for editing.", alpha_notes="Request a transparent PNG and check that its pixels include transparency."),
            route=_route("openrouter", "api_key_vault", tool_arguments={
                "prompt": "prompt", "output_path": "out", "reference_image": "image", "reference_images": "reference_images",
                "aspect_ratio": "aspect_ratio", "transparent_background": "transparent_background",
            }),
            reference_mcp=_reference("OpenRouter MCP", "https://mcp.openrouter.ai/mcp", "official", "OpenRouter browser authorization", ["generate-image"], "The hosted MCP has short-lived authorization and a default spending cap. The setup app uses its Images API adapter for references.")),
        _provider("comfyui_local", "Local ComfyUI", "Use a ComfyUI server and checkpoint installed on this computer.",
            ["A local ComfyUI server, a compatible checkpoint, and available GPU memory."], ["Local models", "Prompt-based image creation", "One reference-guided edit"],
            "No per-image service bill; local hardware and model downloads are required.", ["Checkpoint selected in local ComfyUI"], "local",
            _capabilities(references=True, edits=True, alpha=False, accepts_dimensions=True, reference_limit=1,
                reference_notes="The included basic workflow supports one reference image; custom workflows can add more.", alpha_notes="The basic local workflow does not make transparent output."),
            availability="conditional",
            reference_mcp=_reference("Comfy-Org comfy-mcp", "https://github.com/Comfy-Org/comfy-mcp", "official", "Local ComfyUI server", [], "The setup app uses a local adapter and does not alter the separate HOI4 portrait workflow.", "0.10.0")),
        _provider("automatic1111_local", "AUTOMATIC1111", "Use a local AUTOMATIC1111 WebUI API server.",
            ["A local install started with API access enabled and a downloaded model."], ["Local image generation", "Image-to-image", "Inpainting"],
            "No per-image service bill; local hardware and models are required.", ["Models installed in AUTOMATIC1111"], "local",
            _capabilities(references=True, edits=True, alpha=False, accepts_dimensions=True, reference_limit=1,
                reference_notes="The local API and model determine accepted image sizes.", alpha_notes="Use a selected background-removal route and verify alpha."),
            availability="conditional",
            reference_mcp=_reference("image-generation-mcp", "https://github.com/pvliesdonk/image-generation-mcp", "community", "Local server URL", ["generate_image", "generate_image_from_image"], "The setup app uses its own pinned local API adapter.")),
        _provider("forge_local", "Stable Diffusion Forge", "Use a local Forge API server and installed model.",
            ["A local Forge install started with API access enabled and a downloaded model."], ["Local image generation", "Image-to-image", "Inpainting"],
            "No per-image service bill; local hardware and models are required.", ["Models installed in Forge"], "local",
            _capabilities(references=True, edits=True, alpha=False, accepts_dimensions=True, reference_limit=1,
                reference_notes="The local API and model determine accepted image sizes.", alpha_notes="Use a selected background-removal route and verify alpha."),
            availability="conditional",
            reference_mcp=_reference("image-generation-mcp", "https://github.com/pvliesdonk/image-generation-mcp", "community", "Local server URL", ["generate_image", "generate_image_from_image"], "The setup app uses its own pinned local API adapter.")),
        _provider("codex_native", "Codex image generation", "Use the image tool built into Codex with a ChatGPT plan.",
            ["Codex must be the primary coding client and signed in to a ChatGPT plan."], ["Image generation", "Reference-guided edits", "Transparent output"],
            "Uses the plan's Codex limits; there is no separate image API bill.", ["Codex image_gen"], "chatgpt_subscription",
            _capabilities(references=True, edits=True, alpha=True,
                reference_notes="Pass the reference files to the native Codex image tool.", alpha_notes="Request transparency and verify the saved PNG alpha."),
            route=_route("codex_native", "chatgpt_subscription", kind="native", tools={"generate": "image_gen"},
                tool_arguments={"prompt": "prompt", "output_path": None, "reference_images": "referenced_image_paths", "quality": None, "size": None, "transparent_background": "transparent_background"}, primary_environment="codex"),
            clients=["codex"]),
        _provider("microsoft_foundry", "Microsoft Foundry MAI Image", "Use Microsoft Foundry image models in a configured Azure resource.",
            ["A deployed MAI image model, its resource endpoint, deployment name, and API key saved on this computer."], ["Text-to-image", "Reference-guided edits"],
            "Pay per image; preview model prices may change.", ["MAI-Image-2.6", "MAI-Image-2.6-Flash"], "enterprise_credentials",
            _capabilities(references=True, edits=True, alpha=False, accepts_dimensions=True, width=1536, height=1536, maximum_pixels=2_359_296, reference_limit=5,
                reference_notes="Reference limit and resolution depend on model; the newest models are in preview.", alpha_notes="Native transparent output is not documented."),
            availability="conditional"),
        _provider("aws_bedrock", "AWS Bedrock image models", "Use supported image models and edit tools through AWS Bedrock.",
            ["An AWS account, supported region, model access, and AWS credentials."], ["Image edits", "Background removal", "Hosted model access"],
            "Pay per model or image operation; AWS pricing varies by region.", ["Stable Image Core", "Stable Image Ultra"], "cloud_credentials",
            _capabilities(references=True, edits=True, alpha=False, width=1536, height=1536, maximum_pixels=2_359_296, reference_limit=1,
                reference_notes="Stable Image Ultra accepts one reference image for edits. Stable Image Core is text-to-image only.", alpha_notes="Use a Bedrock background-removal operation and verify alpha.", background_removal=True),
            availability="conditional",
            reference_mcp=_reference("AWS Bedrock image MCP", "https://github.com/awslabs/bedrock-image-mcp-server", "official", "AWS credentials and model access", [], "Uses the Stability image models; retired Nova Canvas and Titan Image Generator routes are excluded.")),
        _provider("huggingface_inference", "Hugging Face Inference Providers", "Use image models available through Hugging Face providers.",
            ["A Hugging Face token saved in the operating-system credential store."], ["Trying different hosted models", "Open model families"],
            "Pay as you go; cost depends on model and provider.", ["FLUX.1 Krea Dev"], "api_key_vault",
            _capabilities(references=False, edits=False, alpha=False, accepts_dimensions=True,
                reference_notes="The included route covers text-to-image models. Use a model-specific client for image edits.", alpha_notes="Use a selected background-removal route and verify alpha."),
            reference_mcp=_reference("Hugging Face Inference Providers", "https://huggingface.co/docs/inference-providers/index", "official", "Hugging Face token", ["generate_image", "edit_image"])),
        _provider("midjourney_manual", "Midjourney (manual only)", "Use Midjourney manually, then add files to your mod. It has no public API and does not permit automated generation.",
            ["A Midjourney subscription and manual use of its web or Discord app."], ["Stylized concept art", "Manual image editing"],
            "Subscription plans; no connected API route.", ["Midjourney V8.2", "Edit model"], "manual",
            _capabilities(references=True, edits=True, alpha=False, reference_limit=4,
                reference_notes="Use references manually in the web editor.", alpha_notes="The public API does not document alpha output."),
            route=_route("midjourney_manual", "manual", kind="manual", tools={}, tool_arguments={}), availability="manual_only"),
        _provider("none", "None \u2014 I will make art myself", "Do not connect an image-generation provider.",
            ["No service account or local install is needed."], ["Using your own art", "Sourced images"], "No provider charge.", [], "none",
            _capabilities(references=False, edits=False, alpha=False,
                reference_notes="Add your own files to the project.", alpha_notes="No image route is selected.", edit_fallback="Create or edit the image yourself and add it to the project."),
            route=_route("none", "none", kind="manual", tools={}, tool_arguments={})),
    ]
    api_routes = {
        "openai_api": ("openai_images", "https://api.openai.com/v1", "gpt-image-2.6-sunburst", [("api_key", "OpenAI API key", "OPENAI_API_KEY")]),
        "gemini_api": ("gemini_generate_content", "https://generativelanguage.googleapis.com/v1", "gemini-nano-banana-2.1", [("api_key", "Google AI Studio API key", "GEMINI_API_KEY")]),
        "fal_ai": ("fal_queue", "https://queue.fal.run", "fal-ai/flux-2-pro", [("api_key", "fal API key", "FAL_KEY")]),
        "replicate": ("replicate_predictions", "https://api.replicate.com/v1", "black-forest-labs/flux-schnell", [("api_key", "Replicate API token", "REPLICATE_API_TOKEN")]),
        "black_forest_labs": ("bfl", "https://api.bfl.ai/v1", "flux-2-pro", [("api_key", "BFL API key", "BFL_API_KEY")]),
        "stability_ai": ("stability", "https://api.stability.ai/v2beta", "stable-image-ultra", [("api_key", "Stability API key", "STABILITY_API_KEY")]),
        "ideogram": ("ideogram", "https://api.ideogram.ai/v1", "ideogram-v4", [("api_key", "Ideogram API key", "IDEOGRAM_API_KEY")]),
        "recraft": ("recraft", "https://external.api.recraft.ai/v1", "recraftv4_1", [("api_key", "Recraft API key", "RECRAFT_API_KEY")]),
        "leonardo": ("leonardo", "https://cloud.leonardo.ai/api/rest/v1", "7b592283-e8a7-4c5a-9ba6-d18c31f258b9", [("api_key", "Leonardo API key", "LEONARDO_API_KEY")]),
        "adobe_firefly": ("adobe_firefly", "https://firefly-api.adobe.io/v3", "firefly_image", [("ims_token", "Adobe IMS access token", "ADOBE_IMS_TOKEN"), ("service_key", "Adobe service API key", "ADOBE_SERVICE_API_KEY")]),
        "xai_grok": ("xai_imagine", "https://api.x.ai/v1", "grok-imagine-image-2.0", [("api_key", "xAI API key", "XAI_API_KEY")]),
        "together_ai": ("together_images", "https://api.together.ai/v1", "black-forest-labs/FLUX.2-pro", [("api_key", "Together API key", "TOGETHER_API_KEY")]),
        "openrouter": ("openrouter_images", "https://openrouter.ai/api/v1", "openai/gpt-image-2.6-sunburst", [("api_key", "OpenRouter API key", "OPENROUTER_API_KEY")]),
        "comfyui_local": ("comfyui", None, None, []),
        "automatic1111_local": ("automatic1111", "http://127.0.0.1:7860", None, []),
        "forge_local": ("automatic1111", "http://127.0.0.1:7860", None, []),
        "microsoft_foundry": ("microsoft_foundry", None, None, [("resource_url", "Microsoft Foundry resource endpoint", "AZURE_ENDPOINT"), ("api_key", "Microsoft Foundry API key", "AZURE_API_KEY")]),
        "aws_bedrock": ("aws_bedrock", None, "stability.stable-image-ultra-v1:1", [("access_key", "AWS access key ID", "AWS_ACCESS_KEY_ID"), ("secret_key", "AWS secret access key", "AWS_SECRET_ACCESS_KEY")]),
        "huggingface_inference": ("huggingface_inference", "https://router.huggingface.co/hf-inference/models", "black-forest-labs/FLUX.1-Krea-dev", [("api_key", "Hugging Face token", "HF_TOKEN")]),
    }
    adapter_models = {
        "openai_api": ["gpt-image-2.6-sunburst", "gpt-image-2.6-flare", "gpt-image-2.5-sunburst", "gpt-image-2.5-flare", "gpt-image-2"],
        "gemini_api": ["gemini-nano-banana-2.1", "gemini-3.1-flash-image", "gemini-3-pro-image"],
        "black_forest_labs": ["flux-2-pro", "flux-2-max", "flux-2-flex"],
        "stability_ai": ["stable-image-core", "stable-image-ultra"],
        "ideogram": ["ideogram-v4"],
        "recraft": ["recraftv4_1", "recraftv4"],
        "leonardo": ["7b592283-e8a7-4c5a-9ba6-d18c31f258b9"],
        "xai_grok": ["grok-imagine-image-2.0"],
        "openrouter": ["openai/gpt-image-2.6-sunburst", "openai/gpt-image-2.5-sunburst"],
        "aws_bedrock": ["stability.stable-image-core-v1:1", "stability.stable-image-ultra-v1:1"],
        "huggingface_inference": ["black-forest-labs/FLUX.1-Krea-dev"],
    }
    model_profiles = build_image_model_profiles()
    for provider in providers:
        provider["route"]["supported_models"] = adapter_models.get(provider["id"], [])
        if provider["id"] in model_profiles:
            profiles = model_profiles[provider["id"]]
            provider["route"]["supported_models"] = list(profiles)
            provider["models"] = [profile["display_name"] for profile in profiles.values()]
    next(item for item in providers if item["id"] == "fal_ai")["route"]["result_format"] = "model_defined"
    proxy_routes = {
        "adobe_firefly": ("https://run-workflow.adobe.io/mcp", [("ims_token", "Adobe IMS access token", "ADOBE_IMS_TOKEN", "authorization", "Bearer "), ("service_key", "Adobe service API key", "ADOBE_SERVICE_API_KEY", "x-api-key", "")], {}),
    }
    oauth_routes = {}
    for item in providers:
        route = item["route"]
        values = api_routes.get(item["id"])
        if values:
            route["api_protocol"], route["api_base_url"], route["default_model"], credentials = values
            route["credential_fields"] = [
                {"id": field_id, "display_name": display_name, "environment_name": environment_name}
                for field_id, display_name, environment_name in credentials
            ]
        if item["id"] == "xai_grok":
            route["result_format"] = "jpeg"
        if item["id"] == "leonardo":
            route["result_format"] = "model_defined"
        if item["id"] in proxy_routes:
            url, credentials, tools = proxy_routes[item["id"]]
            route["api_protocol"] = "mcp_proxy"
            route["api_base_url"] = url
            route["default_model"] = None
            route["result_format"] = "model_defined"
            route["credential_fields"] = [
                {"id": field_id, "display_name": display_name, "environment_name": environment_name,
                 "header": header, "prefix": prefix}
                for field_id, display_name, environment_name, header, prefix in credentials
            ]
            route["tool_names"] = tools
            route["tool_arguments"] = {}
            route["auth_headers"] = sorted({field["header"] for field in route["credential_fields"]})
        if item["id"] in oauth_routes:
            url, tool_names = oauth_routes[item["id"]]
            route["kind"] = "remote_http"
            route["auth_method"] = "oauth"
            route["url"] = url
            route["server_id"] = item["id"]
            route["component_id"] = None
            route["runtime_entry"] = None
            route["api_protocol"] = None
            route["api_base_url"] = None
            route["default_model"] = None
            route["credential_fields"] = []
            route["tool_names"] = tool_names
    documentation = {
        "openai_api": "https://developers.openai.com/api/docs/guides/image-generation/",
        "gemini_api": "https://ai.google.dev/gemini-api/docs/image-generation",
        "fal_ai": "https://fal.ai/pricing",
        "replicate": "https://replicate.com/docs",
        "black_forest_labs": "https://bfl.ai/models/flux-3-image",
        "stability_ai": "https://platform.stability.ai/docs/getting-started/stable-image",
        "ideogram": "https://developer.ideogram.ai/",
        "recraft": "https://www.recraft.ai/docs",
        "leonardo": "https://docs.leonardo.ai/docs/connect-to-leonardoai-mcp",
        "adobe_firefly": "https://developer.adobe.com/firefly-services/docs/firefly-api/",
        "xai_grok": "https://docs.x.ai/developers/model-capabilities/imagine",
        "together_ai": "https://www.together.ai/models/flux-2-pro",
        "openrouter": "https://openrouter.ai/docs/guides/features/images",
        "comfyui_local": "https://docs.comfy.org/",
        "automatic1111_local": "https://github.com/AUTOMATIC1111/stable-diffusion-webui/wiki/API",
        "forge_local": "https://github.com/lllyasviel/stable-diffusion-webui-forge",
        "codex_native": "https://github.com/openai/codex/blob/main/codex-rs/skills/src/assets/samples/imagegen/SKILL.md",
        "microsoft_foundry": "https://learn.microsoft.com/en-us/azure/foundry/foundry-models/how-to/use-foundry-models-mai-image",
        "aws_bedrock": "https://docs.aws.amazon.com/bedrock/latest/userguide/stable-image-services.html",
        "huggingface_inference": "https://huggingface.co/docs/inference-providers/index",
        "midjourney_manual": "https://github.com/midjourney/docs/blob/main/data/faq.txt",
    }
    api_only = {"openai_api", "together_ai", "microsoft_foundry", "huggingface_inference"}
    for item in providers:
        item["documentation_url"] = documentation.get(item["id"])
        if item["id"] in api_only:
            item.pop("reference_mcp", None)
        if item["id"] == "aws_bedrock" and item.get("reference_mcp"):
            item["reference_mcp"]["url"] = "https://github.com/awslabs/bedrock-image-mcp-server"
    return {"default_provider": "hoi4_imagegen", "providers": providers}


def write_runtime_provider_catalog(source_root: Path | None = None) -> Path:
    """Write the route allowlist shipped beside the project-local adapter."""
    root = source_root or Path(__file__).resolve().parents[1]
    table = build_image_generation_table(root)
    catalog = {
        "default_provider": table["default_provider"],
        "model_profiles": build_image_model_profiles(),
        "providers": [
            {
                "id": provider["id"],
                "display_name": provider["display_name"],
                "availability": provider["availability"],
                "route": provider["route"],
                "capabilities": provider["capabilities"],
            }
            for provider in table["providers"]
        ],
    }
    output = root / ".tools" / "image_generation" / "runtime" / "provider_catalog.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return output


def build_image_generation_components(source_root: Path | None = None) -> list[dict]:
    """Return provider runtime components that the app installs on selection."""
    runtime_component = {
        "id": "imagegen.runtime",
        "display_name": "Image provider MCP adapter",
        "description": "Project-local, provider-neutral MCP adapter for selected image APIs and local image servers.",
        "category": "mcp",
        "optional": True,
        "platforms": ["windows", "macos", "linux"],
        "source": {
            "kind": "tree",
            "path": ".tools/image_generation/runtime",
            "include": ["**"],
        },
        "destination": {
            "path": ".tools/image_generation/runtime/",
            "ownership": "managed",
            "outside_project": False,
        },
        "dependencies": [],
        "required_tools": [{
            "id": "python",
            "required": True,
            "version_policy": "any",
            "version": ">=3.10",
            "commands": ["python", "python3", "py"],
            "health_checks": ["python --version"],
        }],
        "environment": [],
        "expected_files": [],
        "conflicts": [],
        "conflict_policy": "replace_if_unmodified",
        "validation": [],
        "update": {
            "strategy": "replace_if_unmodified",
            "remove_obsolete": True,
            "preserve_local_additions": True,
        },
        "capabilities": ["image generation", "image editing", "OS credential access", "local image servers"],
        "notes": ["API keys are read from the operating-system credential store at tool-call time and are never written to project files."],
    }
    imagegen_component = {
        "id": IMAGEGEN_COMPONENT_ID,
        "display_name": "hoi4-imagegen image server",
        "description": "Installs the verified hoi4-imagegen release binary for this platform into the project's tools folder.",
        "category": "mcp",
        "optional": True,
        "platforms": ["windows", "macos", "linux"],
        "source": {"kind": "generated", "path": IMAGEGEN_INSTALL_ROOT},
        "destination": {"path": IMAGEGEN_INSTALL_ROOT + "/", "ownership": "managed", "outside_project": False},
        "dependencies": [],
        "expected_files": [],
        "required_tools": [],
        "environment": [],
        "conflicts": [],
        "conflict_policy": "replace_if_unmodified",
        "validation": [],
        "update": {"strategy": "replace_if_unmodified", "remove_obsolete": True, "preserve_local_additions": True},
        "capabilities": ["image generation", "image editing"],
        "notes": ["The binary is downloaded from the manifest-declared release URL and verified before it is installed."],
    }
    return [runtime_component, imagegen_component]
