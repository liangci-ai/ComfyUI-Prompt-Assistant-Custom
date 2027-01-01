"""Read the installed version once. The extension directory may be read-only."""
from pathlib import Path
import re


def get_version(path=Path(__file__).with_name('pyproject.toml')):
    # Also support Python 3.10 without a TOML dependency. Only accept [project].version.
    try:
        in_project = False
        for line in path.read_text(encoding='utf-8-sig').splitlines():
            if line.lstrip().startswith('['):
                in_project = line.partition('#')[0].strip() == '[project]'
            elif in_project:
                match = re.fullmatch(r'''\s*version\s*=\s*(['"])([0-9][\w.+-]*)\1\s*(?:#.*)?''', line)
                if match:
                    return match[2]
    except (OSError, UnicodeError):
        pass
    return 'unknown'


VERSION = get_version()
