import copy
import csv
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import subprocess
import sys
from annotator import config, indexing
from annotator.session import Session
from annotator.export import export_csv, filename

def all_fields():
    p = config.default_project()
    p['fields'] = [
        {'id': 'category', 'label': 'Category', 'type': 'single', 'required': True, 'options': ['Yes', 'No']},
        {'id': 'tags', 'label': 'Tags', 'type': 'multi', 'required': True, 'options': ['A', 'B']},
        {'id': 'rating', 'label': 'Rating', 'type': 'rating', 'required': True, 'min': '0.0', 'max': '1.0', 'interval': '0.1', 'style': 'slider'},
        {'id': 'number', 'label': 'Number', 'type': 'numeric', 'required': False, 'integer': False},
        {'id': 'text', 'label': 'Text', 'type': 'text', 'required': True}]
    return config.validate(p)

class CoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.folder = self.root / 'images'
        self.folder.mkdir()
        for name in ['image_10.png', 'image_2.png', 'image_1.jpg']:
            (self.folder / name).write_bytes(b'test source image bytes')
        self.sessions = []

    def tearDown(self):
        for session in self.sessions:
            session.close()
        self.tmp.cleanup()

    def create(self, name='one', reviewer='R/1', project=None, random=False):
        s = Session.create(self.root/(name+'.sqlite'), project or all_fields(), self.folder, reviewer, random)
        self.sessions.append(s)
        return s

    def test_natural_order_and_recursive_duplicate_basenames(self):
        self.assertEqual(indexing.discover(self.folder), ['image_1.jpg', 'image_2.png', 'image_10.png'])
        (self.folder/'sub').mkdir()
        (self.folder/'sub'/'image_2.png').write_bytes(b'another')
        p = all_fields()
        p['recursive'] = True
        s = self.create(project=p)
        self.assertEqual(len(s.images), 4)
        self.assertEqual(len({im['id'] for im in s.images}), 4)
        self.assertEqual(len({im['path'] for im in s.images}), 4)

    def test_shuffle_persisted_and_independent(self):
        paths = [str(i) for i in range(100)]
        a, seed = indexing.ordered(paths, True)
        self.assertEqual(a, indexing.ordered(paths, True, seed)[0])
        b, other_seed = indexing.ordered(paths, True)
        self.assertNotEqual(seed, other_seed)
        self.assertNotEqual(a, b)
        s = self.create(random=True)
        resumed = Session(s.path)
        try:
            self.assertEqual(s.images, resumed.images)
            self.assertEqual(s.meta('seed'), resumed.meta('seed'))
        finally:
            resumed.close()

    def test_json_and_sqlite_all_types_roundtrip(self):
        p = all_fields()
        path = self.root/'project.json'
        config.save(path, p)
        self.assertEqual(config.load(path), p)
        s = self.create(project=config.load(path))
        self.assertEqual(s.project, p)
        image = s.images[0]['id']
        values = ['Yes', [], '0.3', '-1.2300000000000000000000000001', 'punctuation, space; N 123']
        for f, v in zip(p['fields'], values):
            s.commit(image, f['id'], v)
        s.save_note(image, 'line 1\nline 2, "quoted"')
        s.navigate(2, 4)
        resumed = Session(s.path)
        try:
            self.assertEqual(resumed.meta('position'), [2, 4])
            self.assertEqual(resumed.note(image), 'line 1\nline 2, "quoted"')
            self.assertEqual([resumed.get(image, f['id']) for f in p['fields']], values)
        finally:
            resumed.close()

    def test_missing_empty_clear_undo_and_completion(self):
        s = self.create()
        image = s.images[0]['id']
        self.assertIsNone(s.get(image, 'tags'))
        s.commit(image, 'tags', [])
        self.assertEqual(s.get(image, 'tags'), [])
        self.assertNotIn((0, 1), s.missing())
        s.commit(image, 'tags', None)
        self.assertIn((0, 1), s.missing())
        s.undo()
        self.assertEqual(s.get(image, 'tags'), [])
        self.assertEqual(s.first_field(0), 0)
        s.commit(image, 'category', 'Yes')
        self.assertEqual(s.first_field(0), 2)
        s.commit(image, 'text', '   ')
        self.assertIsNone(s.get(image, 'text'))

    def test_independent_reviewers_and_csv(self):
        a = self.create('a', 'Reviewer / A')
        b = self.create('b', 'Reviewer B')
        a.commit(a.images[0]['id'], 'tags', [])
        a.commit(a.images[0]['id'], 'number', '001.2300')
        a.save_note(a.images[0]['id'], 'note, with comma')
        self.assertIsNone(b.get(b.images[0]['id'], 'tags'))
        self.assertIn('Reviewer_A', filename(a))
        self.assertIn(a.project['id'], filename(a))
        path = self.root/filename(a)
        export_csv(a, path)
        with path.open(encoding='utf-8-sig', newline='') as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]['reviewer_id'], 'Reviewer / A')
        self.assertEqual(rows[0]['tags__completed'], '1')
        self.assertEqual(rows[0]['tags__A'], '0')
        self.assertEqual(rows[1]['tags__completed'], '')
        self.assertEqual(rows[1]['tags__A'], '')
        self.assertEqual(rows[0]['number'], '001.2300')
        self.assertEqual(rows[0]['notes'], 'note, with comma')
        self.assertEqual(rows[1]['category'], '')
        with self.assertRaises(FileExistsError):
            export_csv(a, path)
        with self.assertRaises(FileExistsError):
            self.create('a')

    def test_schema_lock_and_presentation_changes(self):
        s = self.create()
        s.commit(s.images[0]['id'], 'tags', [])
        changed = copy.deepcopy(s.project)
        changed['fields'][0]['options'].append('Maybe')
        with self.assertRaises(ValueError):
            s.update_project(changed)
        changed = copy.deepcopy(s.project)
        changed['display']['filenames'] = False
        changed['controls']['bindings']['notes'] = 'M'
        s.update_project(changed)
        self.assertFalse(s.project['display']['filenames'])

    def test_inventory_and_relink_no_source_changes(self):
        before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in self.folder.iterdir()}
        s = self.create()
        s.commit(s.images[0]['id'], 'category', 'Yes')
        self.assertEqual(before, {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in self.folder.iterdir()})
        old_order = copy.deepcopy(s.images)
        (self.folder/'image_2.png').rename(self.folder/'new.png')
        missing, added = s.inventory()
        self.assertEqual(missing, ['image_2.png'])
        self.assertEqual(added, ['new.png'])
        self.assertEqual(s.images, old_order)
        with self.assertRaises(ValueError):
            s.relink(self.folder)
        (self.folder/'new.png').rename(self.folder/'image_2.png')
        moved = self.root/'moved'
        self.folder.rename(moved)
        s.relink(moved)
        self.assertEqual(s.inventory(), ([], []))

    def test_numeric_and_scale_validation(self):
        f = {'type': 'numeric', 'integer': False}
        for v in ['+2', '-.25', '1.000000000000000000001', '1e20', '0']:
            self.assertEqual(config.response(f, v), v)
        self.assertIsNone(config.response(f, ' '))
        for v in ['NaN', 'Infinity', '1,2', '--2', '12abc', '1_000']:
            with self.assertRaises(ValueError, msg=v):
                config.response(f, v)
        for v in ['0.1', '3', '-1']:
            with self.assertRaises(ValueError):
                config.response({'type': 'numeric', 'integer': True, 'min': 0, 'max': 2}, v)
        self.assertEqual(config.rating_values({'min': 0, 'max': 0.3, 'interval': 0.1}), ['0.0', '0.1', '0.2', '0.3'])
        for params in [{'min': 0, 'max': 1, 'interval': 0.3}, {'min': 0, 'max': 1, 'interval': 0}, {'min': 3, 'max': 1, 'interval': 1}, {'min': 'NaN', 'max': 1, 'interval': 1}]:
            with self.assertRaises(ValueError):
                config.rating_values(params)

    def test_header_and_binding_conflicts(self):
        for key in ['Tab', '1', 'Ctrl+O', 'Right', 'Shift+Return', 'Ctrl+Up']:
            p = all_fields()
            p['controls']['bindings']['notes'] = key
            with self.assertRaises(ValueError):
                config.validate(p)
        p = all_fields()
        p['fields'][0]['shortcuts'] = ['N', '2']
        with self.assertRaises(ValueError):
            config.validate(p)

    def test_header_collisions_rejected(self):
        p = all_fields()
        p['fields'][1]['options'] = ['a b', 'a-b']
        with self.assertRaises(ValueError):
            config.validate(p)
        p = all_fields()
        p['fields'][0]['id'] = 'notes'
        with self.assertRaises(ValueError):
            config.validate(p)

    def test_abrupt_exit_keeps_committed_data(self):
        s = self.create()
        script = "from annotator.session import Session; import sys,os; s=Session(sys.argv[1]); s.commit(s.images[0]['id'],'category','Yes'); s.save_note(s.images[0]['id'],'saved before exit'); s.navigate(1,2); os._exit(0)"
        subprocess.run([sys.executable, '-c', script, str(s.path)], check=True, timeout=10)
        resumed = Session(s.path)
        try:
            self.assertEqual(resumed.get(resumed.images[0]['id'], 'category'), 'Yes')
            self.assertEqual(resumed.note(resumed.images[0]['id']), 'saved before exit')
            self.assertEqual(resumed.meta('position'), [1, 2])
            self.assertEqual(resumed.images, s.images)
        finally:
            resumed.close()

if __name__ == '__main__':
    unittest.main()
