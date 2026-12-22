# Software model

A small model of the three blueprints (BP1, the Frigate AI false alarm
filter; BP2, the Frigate smart notifications; the daily routine), for
whoever maintains them. It only draws what the guides cannot say as well in
words or tables.

| Model | 4+1 view | Diagrams |
|---|---|---|
| Architectural | Physical, development | [Where the blueprints run](architecture.md) |
| Structural | Logical | None: a blueprint is YAML with no classes; its inputs are the tables of each guide |
| Dynamic | Process, scenarios (+1) | [A review notified](behaviour.md#a-review-notified-bp2), [status of a rule](behaviour.md#status-of-a-rule-bp2) |
| Data | Persistent data | [BP2 store](data.md) |

The diagrams use the code's names. The CI script
[`tests/check_model.py`](../../tests/check_model.py) keeps them in sync: every
code-like name (with `_` or `.`) and every attribute must exist in the YAML,
the rule statuses must equal those BP2 sets, and the store's fields must
equal the keys BP2 writes.
