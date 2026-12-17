"""TEMPORARY: measure a clean 4.22.3 install and check its route contract. Removed before merge."""
import importlib.util
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import refresh_mcp_package_pin as r

spec = importlib.util.spec_from_file_location("b", r.BOOTSTRAP)
b = importlib.util.module_from_spec(spec)
spec.loader.exec_module(b)
prefix = b.user_prefix()
plat = b.platform_name()
print("prefix", prefix, "platform", plat)
integrity = b.PACKAGE_INTEGRITY
ev = r.measure(Path(prefix), integrity, "4.22.3", plat)
print("MEASURED " + json.dumps(ev, sort_keys=True))
mods = Path(prefix) / ("lib/node_modules" if plat != "windows" else "node_modules")
entry = mods / "hoi4-agent-tools" / ev["runtime_entry"]
for label, profiles in (("core", None), ("all", "all")):
    try:
        routes = r.list_routes(["node", str(entry)], profiles)
    except Exception as exc:  # noqa: BLE001
        print("ROUTES", label, "ERROR", exc)
        continue
    print("ROUTES", label, len(routes), json.dumps(routes))
    if label == "all":
        print("ROUTES missing", sorted(set(r.ROUTE_CONTRACT) - set(routes)), "extra", sorted(set(routes) - set(r.ROUTE_CONTRACT)))
    else:
        print("CORE equal", routes == list(r.REQUIRED_TOOLS))
