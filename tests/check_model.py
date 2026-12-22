"""CI check: the diagrams of docs/model/ name only what the YAML has, and their `%% sync:` blocks match it."""

import pathlib
import re
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
BP2 = (ROOT / "blueprints/automation/frigate_smart_notifications.yaml").read_text()
IDENT = re.compile(r"[A-Za-z_]\w*(?:\.\w+)*")
# Where BP2 builds each record of its store: the bracket right after each match.
STORE = {
    "AutomationState": [r"new_store: >-\s*\{\{ (?=\{)"],
    "Review": [r"set base = old if old is mapping else (?=\{)", r"\{\{ dict(?=\(base,)",
               r"set d = api_review\.data[^\n]*\n\s*\{\{ (?=\{)", r"'review': dict(?=\(rv,)", r"dict(?=\(d\.review,)"],
    "PhoneNotification": [r"set rec\.v = (?:dict)?(?=[({])"],
}


class Loader(yaml.SafeLoader):
    pass


Loader.add_constructor("!input", lambda loader, node: loader.construct_scalar(node))


def vocabulary():
    words = set()

    def walk(node):
        if isinstance(node, dict):
            for key, value in node.items():
                walk(key)
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)
        elif isinstance(node, str):
            for token in IDENT.findall(node):
                words.update([token, *token.split(".")])

    for path in [*(ROOT / "blueprints").rglob("*.yaml"), *(ROOT / "examples").rglob("*.yaml")]:
        walk(yaml.load(path.read_text(), Loader))
    words.update(p.name for d in ("blueprints", "examples", "tests") for p in (ROOT / d).rglob("*"))
    return words


def known(token, words):
    parts = token.split(".")
    return token in words or all(p in words for p in parts) or any(
        w.startswith(token) or w.endswith(token) for w in words if token.startswith("_") or token.endswith("_"))


def bracket_items(text, i):
    """Top-level comma-separated items of the bracket opening at text[i]."""
    depth, start, items = 0, i + 1, []
    for j in range(i, len(text)):
        if text[j] in "([{":
            depth += 1
        elif text[j] in ")]}":
            depth -= 1
            if depth == 0:
                return items + [text[start:j]]
        elif text[j] == "," and depth == 1:
            items.append(text[start:j])
            start = j + 1
    raise ValueError("unbalanced bracket")


def written_keys(cls):
    keys = set()
    for pattern in STORE[cls]:
        matches = list(re.finditer(pattern, BP2))
        if not matches:
            sys.exit(f"tests/check_model.py: pattern {pattern!r} no longer matches the BP2 blueprint: update STORE")
        for m in matches:
            for item in bracket_items(BP2, m.end()):
                found = re.match(r"\s*(\w+)\s*=(?!=)", item) or re.match(r"\s*'(\w+)'\s*:", item)
                if found:
                    keys.add(found.group(1))
    return keys


errors = []
words = vocabulary()
for doc in sorted((ROOT / "docs/model").glob("*.md")):
    text = doc.read_text()
    rel = doc.relative_to(ROOT)
    names = [n for code in re.findall(r"`([^`\n]+)`", text) for n in IDENT.findall(code)]
    for block in re.findall(r"```mermaid\n(.*?)```", text, re.S):
        lines = [l for l in block.split("---")[-1].splitlines() if not l.strip().startswith("%%")]
        body = re.sub(r"#lt;.*?#gt;", "", "\n".join(lines))
        names += IDENT.findall(body)
        for kind, *args in (l.split()[2:] for l in block.splitlines() if l.strip().startswith("%% sync:")):
            if kind == "statuses":
                code = set(re.findall(r"set status = '([^']+)'", BP2))
                drawn = set(re.findall(r'"status = ([^"<]+?)(?:<br>[^"]*)?"', body))
                for s in code - drawn:
                    errors.append(f"status `{s}` is set by BP2 but missing from {rel}")
                for s in drawn - code:
                    errors.append(f"status `{s}` is drawn in {rel} but BP2 never sets it")
            elif kind == "store":
                cls = args[0]
                attrs = re.findall(rf"^\s*{cls} : [+\-#~]?(\w+)(.*)$", body, re.M)
                roles = re.findall(rf'^\s*{cls} "[^"]*" \*-- "[^"]*" \w+ : (\w+)', body, re.M)
                drawn = {a for a, rest in attrs if "{PK}" not in rest} | set(roles)
                code = written_keys(cls)
                for k in code - drawn:
                    errors.append(f"field `{k}` is written in BP2's store but missing from {cls} in {rel}")
                for k in drawn - code:
                    errors.append(f"field `{k}` of {cls} in {rel} is never written by BP2 (a map key needs {{PK}})")
            else:
                errors.append(f"{rel}: unknown sync kind {kind!r}")
    for name in sorted({n for n in names if "_" in n or "." in n}):
        if not known(name, words):
            errors.append(f"name `{name}` in {rel} does not exist in the blueprints or packages")
    for cls, member in re.findall(r"^\s*(\w+) : [+\-#~]?(\w+)", text, re.M):
        if member not in words:
            errors.append(f"attribute `{member}` of {cls} in {rel} does not exist in the blueprints or packages")
print("\n".join(errors) or "model in sync with the code")
sys.exit(1 if errors else 0)
