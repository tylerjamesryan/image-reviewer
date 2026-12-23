import csv
from pathlib import Path
from .config import headers_for, safe_name

def filename(session):
    p = session.project
    name = p['session']['filename_convention'].format(project=safe_name(p['id']), reviewer=safe_name(session.meta('reviewer')))
    return safe_name(Path(name).stem) + '.csv'

def export_csv(session, path, overwrite=False):
    fields = session.project['fields']
    headers = ['reviewer_id', 'filename', 'relative_path', 'image_id', 'presentation_index']
    for f in fields:
        headers.extend(headers_for(f))
    headers.append('notes')
    with open(path, 'w' if overwrite else 'x', newline='', encoding='utf-8-sig') as stream:
        writer = csv.writer(stream)
        writer.writerow(headers)
        for index, image in enumerate(session.images):
            row = [session.meta('reviewer'), Path(image['path']).name, image['path'], image['id'], index+1]
            for f in fields:
                value = session.get(image['id'], f['id'])
                if f['type'] == 'multi':
                    row.extend(['']*(len(f['options'])+1) if value is None else [1]+[int(o in value) for o in f['options']])
                else:
                    row.append('' if value is None else value)
            writer.writerow(row+[session.note(image['id'])])
