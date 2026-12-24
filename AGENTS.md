# ha-blueprints — instructions for agents

- Roles of the blueprints: [README](README.md). Each one works alone: never make one require
  another. A Frigate review gives one notification per phone, sent by BP2 only; BP1 sends none.
- A choice specific to one home (delay, threshold, entity) is a blueprint input with a default
  value, documented in the blueprint's guide, never hard-coded. No input for a hypothetical
  need.
- Checks: [docs/testing.md](docs/testing.md). They run in a disposable Home Assistant, never
  against a real installation. `tests/check_model.py` fails when `docs/model/` no longer
  matches the YAML.
- Docs are in English.
