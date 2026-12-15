"""Static checks run by CI: blueprint YAML structure, fixtures and example package."""

import json
import pathlib
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent


class Loader(yaml.SafeLoader):
    pass


Loader.add_constructor("!input", lambda loader, node: {"!input": loader.construct_scalar(node)})

blueprint = yaml.load((ROOT / "blueprints/automation/frigate_false_positive_filter.yaml").read_text(), Loader)
meta = blueprint["blueprint"]
# Sections only group inputs in the form: their keys are flattened.
inputs = {key for name, value in meta["input"].items() for key in (value["input"] if value and "input" in value else [name])}
used = set()


def walk(node):
    if isinstance(node, dict):
        if set(node) == {"!input"}:
            used.add(node["!input"])
        for value in node.values():
            walk(value)
    elif isinstance(node, list):
        for value in node:
            walk(value)


walk({k: v for k, v in blueprint.items() if k != "blueprint"})
errors = []
if meta["domain"] != "automation":
    errors.append("domain must be automation")
if inputs != used:
    errors.append(f"declared but unused inputs: {inputs - used}; used but undeclared: {used - inputs}")
if blueprint.get("mode") != "queued":
    errors.append("mode must stay queued")
for path in (ROOT / "tests/fixtures").rglob("*.json"):
    json.loads(path.read_text())
package = yaml.safe_load((ROOT / "examples/packages/frigate_api.yaml").read_text())
if set(package["rest_command"]) != {"frigate_api_event", "frigate_api_review", "frigate_api_sub_label"}:
    errors.append("example package must define the three frigate_api_* commands")
print("\n".join(errors) or "static checks passed")
sys.exit(1 if errors else 0)
