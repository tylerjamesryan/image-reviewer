import random
import re
import secrets
from pathlib import Path

EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp', '.bmp', '.tif', '.tiff'}

def natural_key(path):
    return tuple((1, int(p)) if p.isdigit() else (0, p.casefold()) for p in re.split(r'(\d+)', str(path)))

def discover(folder, recursive=False):
    root = Path(folder)
    if not root.is_dir():
        raise ValueError('Select an accessible image folder.')
    return sorted((p.relative_to(root).as_posix() for p in (root.rglob('*') if recursive else root.iterdir()) if p.is_file() and p.suffix.lower() in EXTENSIONS), key=lambda p: (natural_key(p), p))

def ordered(paths, randomized=False, seed=None):
    result = list(paths)
    if randomized:
        seed = secrets.randbits(63) if seed is None else seed
        random.Random(seed).shuffle(result)
    return result, seed
