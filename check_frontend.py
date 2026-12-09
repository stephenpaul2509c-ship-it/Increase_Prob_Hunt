"""Syntax-check inline browser JavaScript without contacting CDN services."""
import re
import subprocess
from pathlib import Path
import tempfile


def main():
    root=Path(__file__).parent
    for path in (root/'web').glob('*.html'):
        for script in re.findall(r'<script\b[^>]*>(.*?)</script>',path.read_text(encoding='utf-8'), re.S):
            if not script.strip():
                continue
            with tempfile.NamedTemporaryFile(suffix='.js',mode='w',encoding='utf-8',delete=False,dir=root) as file:
                file.write(script); target=Path(file.name)
            try:
                subprocess.run(['node','--check',str(target)],check=True)
            finally:
                target.unlink()
        print(f'{path.name}: JavaScript syntax OK')


if __name__=='__main__':
    main()
