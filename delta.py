"""Compare synthetic Ruff JSON reports by diagnostic identity.

The comparator never reads a workspace, never runs Ruff, and never emits
source text or unrecognized JSON fields. Callers that do have an executable
must relativize its filenames first, and only when the resolved path stays
inside the generated fixture root.
"""
import json
import os
from pathlib import Path
import sys


class DeltaError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def _fail(code):
    raise DeltaError(code)


def validate_relative(filename):
    """Accept only a synthetic relative forward-slash path."""
    if type(filename) is not str or filename == '':
        _fail('invalid_path')
    if '\\' in filename or ':' in filename or '\x00' in filename:
        _fail('invalid_path')
    if filename.startswith('/'):
        _fail('invalid_path')
    parts = filename.split('/')
    if any(part in ('', '.', '..') for part in parts):
        _fail('invalid_path')
    return filename


def _positive_int(value):
    if value is None:
        _fail('missing_field')
    # bool is a subclass of int; JSON true/false must not count as coordinates.
    if type(value) is not int:
        _fail('invalid_coordinate')
    if value <= 0:
        _fail('invalid_coordinate')
    return value


def diagnostic_key(item):
    if type(item) is not dict:
        _fail('invalid_report')
    for field in ('filename', 'code', 'location'):
        if field not in item or item[field] is None:
            _fail('missing_field')
    filename = item['filename']
    if type(filename) is not str:
        _fail('invalid_path')
    validate_relative(filename)
    code = item['code']
    if type(code) is not str or code == '':
        _fail('invalid_code')
    location = item['location']
    if type(location) is not dict:
        _fail('invalid_location')
    for field in ('row', 'column'):
        if field not in location:
            _fail('missing_field')
    row = _positive_int(location['row'])
    column = _positive_int(location['column'])
    return (filename, code, row, column)


def parse_report(text):
    if type(text) is not str:
        _fail('invalid_json')
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        _fail('invalid_json')
    if type(data) is not list:
        _fail('invalid_report')
    return {diagnostic_key(item) for item in data}


def _render(keys):
    rows = []
    for filename, code, row, column in sorted(keys):
        rows.append({
            'code': code,
            'column': column,
            'filename': filename,
            'row': row,
        })
    return rows


def compare_texts(before_text, after_text):
    before = parse_report(before_text)
    after = parse_report(after_text)
    payload = {
        'added': _render(after - before),
        'resolved': _render(before - after),
        'unchanged': _render(before & after),
    }
    return json.dumps(payload, indent=2, sort_keys=True) + '\n'


def confined_text(path, root):
    """Read a report file only when its real path stays inside root."""
    root_real = Path(root).resolve()
    candidate = Path(path)
    if not candidate.is_absolute():
        candidate = root_real / candidate
    lexical = Path(os.path.abspath(candidate))
    try:
        real = candidate.resolve(strict=True)
    except OSError:
        _fail('invalid_path')
    if not real.is_file():
        _fail('invalid_path')
    if not lexical.is_relative_to(root_real) or not real.is_relative_to(root_real):
        _fail('symlink_escape')
    return real.read_text(encoding='utf-8')


def relativize_emitted(filename, fixture_root):
    """Keep an executable filename only when it resolves inside fixture_root.

    Absolute host paths are allowed only as input. The returned key is the
    forward-slash path relative to the fixture root. Relative input is rejected
    when it contains a drive prefix, backslash, or parent segment.
    """
    if type(filename) is not str or filename == '' or '\x00' in filename:
        _fail('invalid_path')
    root = Path(fixture_root).resolve()
    emitted = Path(filename)
    if emitted.is_absolute():
        candidate = emitted
    else:
        if '\\' in filename or ':' in filename or filename.startswith('/'):
            _fail('invalid_path')
        if any(part in ('', '.', '..') for part in filename.split('/')):
            _fail('invalid_path')
        candidate = root / emitted
    lexical = Path(os.path.abspath(candidate))
    try:
        real = candidate.resolve(strict=True)
    except OSError:
        _fail('invalid_path')
    if not real.is_file() or not lexical.is_relative_to(root) or not real.is_relative_to(root):
        _fail('symlink_escape')
    return validate_relative(real.relative_to(root).as_posix())


def main(argv=None):
    arguments = list(sys.argv[1:] if argv is None else argv)
    if len(arguments) != 4 or arguments[0] != '--root':
        sys.stderr.write('error: invalid_report\n')
        return 2
    try:
        text = compare_texts(
            confined_text(arguments[2], arguments[1]),
            confined_text(arguments[3], arguments[1]),
        )
    except DeltaError as exc:
        sys.stderr.write(f'error: {exc.code}\n')
        return 2
    sys.stdout.write(text)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
