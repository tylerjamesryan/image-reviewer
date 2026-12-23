"""Incremental transactional SQLite store; source images are never written."""
import json
import sqlite3
import uuid
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from . import config, indexing

class Session:
    def __init__(self, path):
        self.path = Path(path)
        if not self.path.is_file():
            raise FileNotFoundError('Session file does not exist: '+str(path))
        self._local = threading.local()
        self._connections = []
        self._writer = ThreadPoolExecutor(max_workers=1, thread_name_prefix='session-save')
        try:
            if self.meta('format') != 1:
                raise ValueError('Unsupported session format.')
            self.project = config.validate(self.meta('project'))
            self.images = [{'id': r[0], 'path': r[1]} for r in self.db.execute('SELECT id,path FROM images ORDER BY position')]
            if not self.images:
                raise ValueError('Session has no indexed images.')
            position = self.meta('position')
            if not isinstance(position, list) or len(position) != 2 or any(not isinstance(v, int) for v in position):
                raise ValueError('Invalid saved navigation state.')
            self.db.execute('PRAGMA journal_mode=WAL')
            self.history = []
        except Exception:
            self.db.close()
            self._writer.shutdown()
            raise

    @property
    def db(self):
        if not hasattr(self._local, 'db'):
            connection = sqlite3.connect(str(self.path), timeout=2, check_same_thread=False)
            connection.execute('PRAGMA foreign_keys=ON')
            connection.execute('PRAGMA synchronous=FULL')
            self._local.db = connection
            self._connections.append(connection)
        return self._local.db

    def submit(self, operation):
        """Serialize GUI mutations off the UI thread; reads use a separate WAL connection."""
        return self._writer.submit(operation)

    @classmethod
    def create(cls, path, project, folder, reviewer, randomized=False):
        project = config.validate(project)
        if not reviewer.strip():
            raise ValueError('Reviewer ID is required.')
        paths, seed = indexing.ordered(indexing.discover(folder, project.get('recursive', False)), randomized)
        if not paths:
            raise ValueError('No supported image files found.')
        # Exclusive creation prevents accidentally replacing another reviewer session.
        with open(path, 'xb'):
            pass
        db = sqlite3.connect(str(path))
        try:
            with db:
                db.executescript('CREATE TABLE meta(key TEXT PRIMARY KEY,value TEXT NOT NULL); CREATE TABLE images(id TEXT PRIMARY KEY,path TEXT UNIQUE NOT NULL,position INTEGER UNIQUE NOT NULL); CREATE TABLE responses(image TEXT REFERENCES images(id),field TEXT,value TEXT NOT NULL,PRIMARY KEY(image,field)); CREATE TABLE notes(image TEXT PRIMARY KEY REFERENCES images(id),value TEXT NOT NULL);')
                values = {'format': 1, 'project': project, 'folder': str(Path(folder).resolve()), 'reviewer': reviewer, 'seed': seed, 'position': [0, 0], 'started': False}
                db.executemany('INSERT INTO meta VALUES (?,?)', [(k, json.dumps(v)) for k, v in values.items()])
                db.executemany('INSERT INTO images VALUES (?,?,?)', [(uuid.uuid4().hex, p, i) for i, p in enumerate(paths)])
        finally:
            db.close()
        return cls(path)

    def meta(self, key):
        row = self.db.execute('SELECT value FROM meta WHERE key=?', (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def _meta(self, key, value):
        self.db.execute('INSERT OR REPLACE INTO meta VALUES (?,?)', (key, json.dumps(value)))

    def navigate(self, image, field):
        with self.db:
            self._meta('position', [image, field])

    def get(self, image, field):
        row = self.db.execute('SELECT value FROM responses WHERE image=? AND field=?', (image, field)).fetchone()
        return json.loads(row[0]) if row else None

    def commit(self, image, field_id, value):
        field = next(f for f in self.project['fields'] if f['id'] == field_id)
        value = config.response(field, value) if value is not None else None
        previous = self.get(image, field_id)
        with self.db:
            self._write(image, field_id, value)
            self._meta('started', True)
        self.history.append((image, field_id, previous))

    def _write(self, image, field, value):
        if value is None:
            self.db.execute('DELETE FROM responses WHERE image=? AND field=?', (image, field))
        else:
            self.db.execute('INSERT OR REPLACE INTO responses VALUES (?,?,?)', (image, field, json.dumps(value, ensure_ascii=False)))

    def undo(self):
        if not self.history:
            return None
        image, field, value = self.history[-1]
        with self.db:
            self._write(image, field, value)
        self.history.pop()
        return image, field

    def note(self, image):
        row = self.db.execute('SELECT value FROM notes WHERE image=?', (image,)).fetchone()
        return row[0] if row else ''

    def save_note(self, image, text):
        with self.db:
            self.db.execute('INSERT OR REPLACE INTO notes VALUES (?,?)', (image, text))
            self._meta('started', True)

    def missing(self):
        rows = {(r[0], r[1]): json.loads(r[2]) for r in self.db.execute('SELECT image,field,value FROM responses')}
        return [(i, j) for i, image in enumerate(self.images) for j, f in enumerate(self.project['fields']) if f.get('required', False) and rows.get((image['id'], f['id'])) is None]

    def first_field(self, image):
        return next((j for j, f in enumerate(self.project['fields']) if f.get('required', False) and self.get(self.images[image]['id'], f['id']) is None), 0)

    def update_project(self, project):
        project = config.validate(project)
        if project.get('recursive', False) != self.project.get('recursive', False):
            raise ValueError('The image index is frozen. Change subfolder inclusion in a new session.')
        if self.meta('started') and config.schema(project) != config.schema(self.project):
            raise ValueError('Annotation schema is locked. Create a new session to change fields.')
        with self.db:
            self._meta('project', project)
        self.project = project

    def inventory(self, folder=None):
        actual = set(indexing.discover(folder or self.meta('folder'), self.project.get('recursive', False)))
        frozen = {i['path'] for i in self.images}
        return sorted(frozen-actual), sorted(actual-frozen)

    def relink(self, folder):
        missing, _ = self.inventory(folder)
        if missing:
            raise ValueError('This folder does not contain every frozen relative path.')
        with self.db:
            self._meta('folder', str(Path(folder).resolve()))

    def close(self):
        self._writer.shutdown(wait=True)
        for connection in self._connections:
            connection.close()
