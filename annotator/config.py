"""Project validation and lossless numeric response handling."""
import copy
import json
import re
from decimal import Decimal, InvalidOperation

TYPES = ('single', 'multi', 'rating', 'numeric', 'text')
DEFAULT_KEYS = {'previous_image': 'Left', 'next_image': 'Right', 'notes': 'N', 'clear': 'Backspace', 'undo': 'Ctrl+Z'}
RESERVED = {'tab', 'shift+tab', 'enter', 'up', 'down', 'escape', 'ctrl+enter', 'ctrl+o', 'ctrl+n', 'ctrl+e', 'ctrl+,', 'ctrl+q', 'ctrl+c', 'ctrl+v', 'ctrl+x', 'ctrl+a', 'ctrl+y', 'ctrl+backspace', 'ctrl+delete', 'shift+insert', 'ctrl+insert'}
BASE_HEADERS = {'reviewer_id', 'filename', 'relative_path', 'image_id', 'presentation_index', 'notes'}

def default_project():
    return {'id': 'research', 'name': 'Research review', 'fields': [
        {'id': 'label', 'label': 'Label', 'type': 'single', 'required': True, 'options': ['Accept', 'Reject', 'Unsure']}],
        'display': {'filenames': True, 'options': True, 'progress': True, 'fit': True},
        'controls': {'bindings': dict(DEFAULT_KEYS), 'auto_advance': True, 'auto_image': True},
        'session': {'reviewer_id': '', 'output_directory': '', 'filename_convention': '{project}_{reviewer}_annotations.csv', 'allow_incomplete': True},
        'ordering': 'natural', 'recursive': False}

def decimal(value):
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValueError('Enter a valid number.') from None
    if not number.is_finite():
        raise ValueError('Numbers must be finite.')
    return number

def rating_values(field):
    low, high, step = (decimal(field.get(k, v)) for k, v in [('min', 1), ('max', 5), ('interval', 1)])
    if step <= 0 or high < low:
        raise ValueError('Rating requires max ≥ min and a positive interval.')
    count = (high-low)/step
    nearest = count.to_integral_value()
    if abs(count-nearest) > Decimal('1e-9'):
        raise ValueError('Rating interval must reach max exactly.')
    if nearest > 10000:
        raise ValueError('Rating scales support at most 10,001 steps.')
    return [str(low+i*step) for i in range(int(nearest)+1)]

def headers_for(field):
    if field['type'] == 'multi':
        return [field['id']+'__completed'] + [field['id']+'__'+safe_name(o) for o in field['options']]
    return [field['id']]

def safe_name(value):
    return re.sub(r'[^A-Za-z0-9_]+', '_', str(value)).strip('_') or 'value'

def binding_key(value):
    if not isinstance(value, str):
        raise ValueError('Keyboard bindings must be strings.')
    key = value.lower().replace(' ', '')
    if ',' in key and key != 'ctrl+,':
        raise ValueError('Use a single key combination per shortcut.')
    parts = key.split('+')
    modifiers, name = parts[:-1], parts[-1]
    names = {'return': 'enter', 'esc': 'escape', 'pgup': 'pageup', 'pgdown': 'pagedown', 'del': 'delete'}
    name = names.get(name, name)
    if len(modifiers) != len(set(modifiers)) or any(m not in ('ctrl', 'shift', 'alt', 'meta') for m in modifiers):
        raise ValueError(f'Invalid keyboard shortcut: {value}.')
    if not (len(name) == 1 and name.isprintable() or name in {'tab', 'enter', 'escape', 'up', 'down', 'left', 'right', 'home', 'end', 'pageup', 'pagedown', 'backspace', 'delete', 'insert', 'space'} or re.fullmatch(r'f(?:[1-9]|1[0-9]|2[0-4])', name)):
        raise ValueError(f'Invalid keyboard shortcut: {value}.')
    return '+'.join(sorted(modifiers)+[name])

def validate(project):
    if not isinstance(project, dict):
        raise ValueError('Project JSON must be an object.')
    p = copy.deepcopy(project)
    for key in ('id', 'name'):
        if not isinstance(p.get(key), str) or not p[key].strip():
            raise ValueError(f'Project {key} is required.')
    if not isinstance(p.get('fields'), list) or not p['fields']:
        raise ValueError('Define at least one annotation field.')
    ids, headers = set(), set(BASE_HEADERS)
    for f in p['fields']:
        if not isinstance(f, dict):
            raise ValueError('Every annotation field must be an object.')
        fid = f.get('id', '')
        if not isinstance(fid, str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*', fid) or fid in ids:
            raise ValueError(f'Invalid or duplicate field ID: {fid!r}. Use letters, digits and underscores, starting with a letter.')
        ids.add(fid)
        if not str(f.get('label', '')).strip() or f.get('type') not in TYPES:
            raise ValueError(f'{fid}: label and valid type required.')
        if not isinstance(f.get('required', False), bool):
            raise ValueError(f'{fid}: required must be true or false.')
        if f['type'] in ('single', 'multi'):
            opts = f.get('options')
            if not isinstance(opts, list) or not opts or any(not isinstance(o, str) or not o.strip() for o in opts) or len(set(opts)) != len(opts):
                raise ValueError(f'{fid}: provide distinct, nonempty category labels.')
        if f['type'] == 'rating':
            rating_values(f)
            if f.get('style', 'slider') not in ('slider', 'buttons'):
                raise ValueError(f'{fid}: rating style must be slider or buttons.')
        if f['type'] == 'numeric':
            f.setdefault('min', None)
            f.setdefault('max', None)
            f.setdefault('integer', False)
            if not isinstance(f['integer'], bool):
                raise ValueError(f'{fid}: integer must be true or false.')
            for bound in ('min', 'max'):
                if f.get(bound) is not None:
                    decimal(f[bound])
            if f.get('min') is not None and f.get('max') is not None and decimal(f['min']) > decimal(f['max']):
                raise ValueError(f'{fid}: minimum exceeds maximum.')
        for h in headers_for(f):
            if h in headers:
                raise ValueError(f'CSV header collision: {h}. Change field IDs or option labels.')
            headers.add(h)
    defaults = default_project()
    for group in ('display', 'controls', 'session'):
        if not isinstance(p.get(group, {}), dict):
            raise ValueError(f'{group} must be an object.')
        p[group] = {**defaults[group], **p.get(group, {})}
    if not isinstance(p['controls'].get('bindings', {}), dict):
        raise ValueError('Keyboard bindings must be an object.')
    p['controls']['bindings'] = {**DEFAULT_KEYS, **p['controls'].get('bindings', {})}
    bindings = p['controls']['bindings']
    used = {binding_key(k) for k in RESERVED}
    for action, key in bindings.items():
        if action not in DEFAULT_KEYS or not isinstance(key, str) or not key.strip():
            raise ValueError('Invalid keyboard action or empty binding.')
        key = binding_key(key)
        if key in used or key.split('+')[-1] in ('tab', 'enter', 'up', 'down') or key in list('0123456789') or key == 'ctrl+z' and action != 'undo':
            raise ValueError(f'Keyboard conflict: {key}.')
        used.add(key)
    for f in p['fields']:
        keys = f.get('shortcuts', list('1234567890')[:len(f.get('options', []))])
        if not isinstance(keys, list) or len(keys) > len(f.get('options', [])):
            raise ValueError(f'{f["id"]}: shortcuts must be a list, at most one per option.')
        local = set(used)
        for key in keys:
            normalized = binding_key(key)
            if not normalized or normalized in local or normalized.split('+')[-1] in ('tab', 'enter', 'up', 'down') or normalized == 'ctrl+z':
                raise ValueError(f'{f["id"]}: conflicting category shortcut {key}.')
            local.add(normalized)
    if p.get('ordering', 'natural') not in ('natural', 'random'):
        raise ValueError('Ordering must be natural or random.')
    convention = p['session']['filename_convention']
    if not isinstance(convention, str):
        raise ValueError('CSV filename convention must be a string.')
    if '{project}' not in convention or '{reviewer}' not in convention:
        raise ValueError('CSV filename convention must include {project} and {reviewer}.')
    try:
        convention.format(project='project', reviewer='reviewer')
    except (KeyError, ValueError):
        raise ValueError('Invalid CSV filename convention.') from None
    return p

def load(path):
    with open(path, encoding='utf-8') as stream:
        return validate(json.load(stream))

def save(path, project):
    with open(path, 'w', encoding='utf-8') as stream:
        json.dump(validate(project), stream, indent=2, ensure_ascii=False)

def schema(project):
    # Entire field definitions, including order and requiredness, are immutable.
    return [{k: v for k, v in f.items() if k not in ('label', 'shortcuts')} for f in project['fields']]

def response(field, value):
    kind = field['type']
    if kind == 'single':
        if value not in field['options']:
            raise ValueError('Choose a listed category.')
    elif kind == 'multi':
        if not isinstance(value, list) or any(v not in field['options'] for v in value):
            raise ValueError('Choose listed categories.')
        value = [o for o in field['options'] if o in value]
    elif kind == 'rating':
        if str(value) not in rating_values(field):
            raise ValueError('Choose a scale step.')
        value = str(value)
    elif kind == 'numeric':
        value = str(value).strip()
        if not value:
            return None
        if not re.fullmatch(r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?', value):
            raise ValueError('Enter a valid number.')
        n = decimal(value)
        if field.get('integer', False) and n != n.to_integral_value():
            raise ValueError('Enter a whole number.')
        if field.get('min') is not None and n < decimal(field['min']) or field.get('max') is not None and n > decimal(field['max']):
            raise ValueError('Number is outside the allowed range.')
    elif kind == 'text':
        value = str(value)
        if not value.strip():
            return None
    return value
