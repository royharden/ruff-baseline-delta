# Ruff lint baseline delta

Compare two Ruff JSON reports to see which lint findings were added, resolved, or unchanged. Roy Harden's Python comparator identifies a finding by its relative filename, rule code, row, and column. It deduplicates findings and sorts each output group for reproducible comparisons.

## Run the example

Requires Python 3.9 or newer. The comparator uses only the standard library.

```sh
python -B delta.py --root fixtures before.json after.json
python -B -m unittest -v test_delta
```

The example resolves E501 in `b.py`, adds F401 in `c.py`, and leaves F401 in `a.py` unchanged. Each report is a JSON array of objects with a relative forward-slash `filename`, a rule `code`, and a `location` with positive integer `row` and `column`. Diagnostic messages and other optional fields are omitted from the output. Supply reports inside the named root and normalize filenames to relative paths before comparison. Moving a finding to another row or column changes its identity.

## Upstream compatibility

The study checked the JSON format against [Astral's Ruff source snapshot](https://github.com/astral-sh/ruff/commit/48630fbedd706272d489f81bbcb308b27feb4174) with one synthetic F401 finding. The comparator reads JSON files without invoking Ruff. The pinned upstream Ruff source is published under the [MIT License with bundled notices](https://github.com/astral-sh/ruff/blob/48630fbedd706272d489f81bbcb308b27feb4174/LICENSE).
