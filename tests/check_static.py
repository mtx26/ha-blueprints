"""Static checks run by CI: structure of every blueprint, fixtures and example package."""

import json
import pathlib
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent


class Loader(yaml.SafeLoader):
    pass


Loader.add_constructor("!input", lambda loader, node: {"!input": loader.construct_scalar(node)})


def walk(node, used):
    if isinstance(node, dict):
        if set(node) == {"!input"}:
            used.add(node["!input"])
        for value in node.values():
            walk(value, used)
    elif isinstance(node, list):
        for value in node:
            walk(value, used)
    return used


errors = []
paths = sorted((ROOT / "blueprints").rglob("*.yaml"))
if not paths:
    errors.append("no blueprint found")
for path in paths:
    rel = path.relative_to(ROOT)
    blueprint = yaml.load(path.read_text(), Loader)
    meta = blueprint["blueprint"]
    # Sections only group inputs in the form: their keys are flattened.
    inputs = {key for name, value in meta["input"].items() for key in (value["input"] if value and "input" in value else [name])}
    used = walk({k: v for k, v in blueprint.items() if k != "blueprint"}, set())
    if meta["domain"] != "automation":
        errors.append(f"{rel}: domain must be automation")
    if inputs != used:
        errors.append(f"{rel}: declared but unused inputs: {inputs - used}; used but undeclared: {used - inputs}")
    if blueprint.get("mode") != "queued":
        errors.append(f"{rel}: mode must stay queued")
for path in (ROOT / "tests/fixtures").rglob("*.json"):
    json.loads(path.read_text())
package = yaml.safe_load((ROOT / "examples/packages/frigate_api.yaml").read_text())
if set(package["rest_command"]) != {"frigate_api_event", "frigate_api_sub_label"}:
    errors.append("example package must define the two frigate_api_* commands")
print("\n".join(errors) or f"static checks passed ({len(paths)} blueprints)")
sys.exit(1 if errors else 0)
