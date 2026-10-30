"""Acceptance tests for the synthetic Ruff baseline delta."""
import contextlib
import json
from io import StringIO
from pathlib import Path
import tempfile
import unittest

from delta import DeltaError, compare_texts, confined_text, main, relativize_emitted

ROOT = Path(__file__).resolve().parent
BEFORE = (ROOT / 'fixtures/before.json').read_text(encoding='utf-8')
AFTER = (ROOT / 'fixtures/after.json').read_text(encoding='utf-8')
EXPECTED = json.dumps({
    'added': [{'code': 'F401', 'column': 1, 'filename': 'c.py', 'row': 3}],
    'resolved': [{'code': 'E501', 'column': 1, 'filename': 'b.py', 'row': 2}],
    'unchanged': [{'code': 'F401', 'column': 1, 'filename': 'a.py', 'row': 1}],
}, indent=2, sort_keys=True) + '\n'


def _item(filename, code, row, column, **extra):
    item = {
        'filename': filename,
        'code': code,
        'location': {'row': row, 'column': column},
    }
    item.update(extra)
    return item


class DeltaTests(unittest.TestCase):
    def test_acceptance_fixture_is_sorted_and_hides_unknown_fields(self):
        output = compare_texts(BEFORE, AFTER)
        self.assertEqual(output, EXPECTED)
        self.assertNotIn('unused import', output)
        self.assertNotIn('example.invalid', output)
        self.assertNotIn('note', output)
        parsed = json.loads(output)
        self.assertEqual([row['filename'] for row in parsed['unchanged']], ['a.py'])
        self.assertEqual([row['filename'] for row in parsed['resolved']], ['b.py'])
        self.assertEqual([row['filename'] for row in parsed['added']], ['c.py'])

    def test_reverse_order_and_duplicates_are_byte_identical(self):
        before_items = json.loads(BEFORE)
        after_items = json.loads(AFTER)
        scrambled_before = json.dumps(list(reversed(before_items)) + before_items)
        scrambled_after = json.dumps(list(reversed(after_items)) + after_items)
        self.assertEqual(compare_texts(scrambled_before, scrambled_after), EXPECTED)
        swapped = compare_texts(AFTER, BEFORE)
        self.assertNotEqual(swapped, EXPECTED)
        self.assertEqual(compare_texts(BEFORE, AFTER), EXPECTED)

    def test_empty_reports_succeed(self):
        output = compare_texts('[]', '[]')
        self.assertEqual(json.loads(output), {'added': [], 'resolved': [], 'unchanged': []})

    def test_invalid_reports_use_stable_redacted_errors(self):
        samples = {
            '{': 'invalid_json',
            '"nope"': 'invalid_report',
            '[{}]': 'missing_field',
            json.dumps([{'filename': 'a.py', 'code': 'F401'}]): 'missing_field',
            json.dumps([{'filename': 'a.py', 'code': 'F401', 'location': None}]): 'missing_field',
            json.dumps([{'filename': 'a.py', 'code': None, 'location': {'row': 1, 'column': 1}}]): 'missing_field',
            json.dumps([{'filename': None, 'code': 'F401', 'location': {'row': 1, 'column': 1}}]): 'missing_field',
            json.dumps([_item('a.py', 'F401', None, 1)]): 'missing_field',
            json.dumps([_item('a.py', 'F401', 0, 1)]): 'invalid_coordinate',
            json.dumps([_item('a.py', 'F401', 1, -1)]): 'invalid_coordinate',
            json.dumps([_item('a.py', 'F401', True, 1)]): 'invalid_coordinate',
            json.dumps([_item('a.py', 'F401', 1, False)]): 'invalid_coordinate',
            json.dumps([_item('a.py', 'F401', '1', 1)]): 'invalid_coordinate',
            json.dumps([_item('a.py', '', 1, 1)]): 'invalid_code',
            json.dumps([_item('a.py', 401, 1, 1)]): 'invalid_code',
            json.dumps([{'filename': 'a.py', 'code': 'F401', 'location': ['row']}]): 'invalid_location',
            json.dumps([_item('C:/x', 'F401', 1, 1)]): 'invalid_path',
            json.dumps([_item('C:x', 'F401', 1, 1)]): 'invalid_path',
            json.dumps([_item('//server/share', 'F401', 1, 1)]): 'invalid_path',
            json.dumps([_item('a\\..\\b', 'F401', 1, 1)]): 'invalid_path',
            json.dumps([_item('/tmp/a.py', 'F401', 1, 1)]): 'invalid_path',
            json.dumps([_item('../a.py', 'F401', 1, 1)]): 'invalid_path',
            json.dumps([_item('foo/../../etc/passwd', 'F401', 1, 1)]): 'invalid_path',
            json.dumps([_item('./a.py', 'F401', 1, 1)]): 'invalid_path',
            json.dumps([_item('a//b.py', 'F401', 1, 1)]): 'invalid_path',
            json.dumps([_item('', 'F401', 1, 1)]): 'invalid_path',
        }
        for text, code in samples.items():
            with self.subTest(text=text, code=code):
                with self.assertRaises(DeltaError) as caught:
                    compare_texts(text, '[]')
                self.assertEqual(caught.exception.code, code)
                self.assertNotIn(text, str(caught.exception))

    def test_nested_relative_path_is_kept_and_sorted(self):
        before = json.dumps([
            _item('pkg/b.py', 'E501', 2, 4),
            _item('pkg/a.py', 'F401', 1, 1),
        ])
        after = json.dumps([_item('pkg/a.py', 'F401', 1, 1)])
        parsed = json.loads(compare_texts(before, after))
        self.assertEqual(parsed['unchanged'][0]['filename'], 'pkg/a.py')
        self.assertEqual(parsed['resolved'][0]['filename'], 'pkg/b.py')
        self.assertEqual(parsed['added'], [])

    def test_confinement_rejects_symlink_and_parent_escape(self):
        base = ROOT / '.build' / 'test-tmp'
        base.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=base) as folder:
            folder = Path(folder)
            rootlet = folder / 'root'
            rootlet.mkdir()
            outside = folder / 'outside.json'
            outside.write_text('[]', encoding='utf-8')
            inside = rootlet / 'inside.json'
            inside.write_text(BEFORE, encoding='utf-8')
            self.assertIn('a.py', confined_text(inside, rootlet))
            link = rootlet / 'escape.json'
            link.symlink_to(outside)
            with self.assertRaises(DeltaError) as caught:
                confined_text(link, rootlet)
            self.assertEqual(caught.exception.code, 'symlink_escape')
            with self.assertRaises(DeltaError) as caught:
                confined_text(rootlet / '..' / 'outside.json', rootlet)
            self.assertEqual(caught.exception.code, 'symlink_escape')
            target = rootlet / 'fixture.py'
            target.write_text('import os\n', encoding='utf-8')
            self.assertEqual(relativize_emitted(str(target.resolve()), rootlet), 'fixture.py')
            self.assertEqual(relativize_emitted('fixture.py', rootlet), 'fixture.py')
            outside_py = folder / 'outside.py'
            outside_py.write_text('import os\n', encoding='utf-8')
            with self.assertRaises(DeltaError) as caught:
                relativize_emitted(str(outside_py.resolve()), rootlet)
            self.assertEqual(caught.exception.code, 'symlink_escape')
            escaped = rootlet / 'linked.py'
            escaped.symlink_to(outside_py)
            with self.assertRaises(DeltaError) as caught:
                relativize_emitted('linked.py', rootlet)
            self.assertEqual(caught.exception.code, 'symlink_escape')

    def test_cli_reads_only_inside_root_and_redacts_errors(self):
        base = ROOT / '.build' / 'test-tmp'
        base.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=base) as folder:
            folder = Path(folder)
            before = folder / 'before.json'
            after = folder / 'after.json'
            before.write_text(BEFORE, encoding='utf-8')
            after.write_text(AFTER, encoding='utf-8')
            stdout = StringIO()
            with contextlib.redirect_stdout(stdout):
                self.assertEqual(main(['--root', str(folder), str(before), str(after)]), 0)
            self.assertEqual(stdout.getvalue(), EXPECTED)
            broken = folder / 'broken.json'
            broken.write_text('{', encoding='utf-8')
            stderr = StringIO()
            with contextlib.redirect_stderr(stderr):
                code = main(['--root', str(folder), str(broken), str(after)])
            self.assertEqual(code, 2)
            self.assertEqual(stderr.getvalue(), 'error: invalid_json\n')


if __name__ == '__main__':
    unittest.main()
