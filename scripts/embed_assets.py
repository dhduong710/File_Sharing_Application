"""Embed canonical schemas/migrations so the server works from any cwd."""
import json
from pathlib import Path

root = Path(__file__).resolve().parents[1]
files = {'fsp_commands_json': 'shared/commands.schema.json',
         'fsp_core_sql': 'server/schema/001_core.sql',
         'fsp_acl_sql': 'server/schema/002_acl_log.sql'}
output = ['/* Generated at build time; edit the canonical files. */']
for name, path in files.items():
    output.append(f'static const char {name}[] =')
    output.extend(json.dumps(line, ensure_ascii=True) for line in (root/path).read_text().splitlines(True))
    output.append(';')
(root/'build').mkdir(exist_ok=True)
(root/'build/assets.h').write_text('\n'.join(output)+'\n')
