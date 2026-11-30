"""Generate C constants and command schemas. --check detects stale artifacts."""
import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
P = json.loads((ROOT / 'shared/protocol.json').read_text())


def obj(properties=None, optional=()):
    properties = properties or {}
    return dict(type='object', properties=properties,
                required=[k for k in properties if k not in optional],
                additionalProperties=False)


def integer(minimum=0, maximum=None):
    return dict(type='integer', minimum=minimum,
                maximum=P['json_int_max'] if maximum is None else maximum)


def string(minimum=0, maximum=None, pattern=None):
    s = dict(type='string', minLength=minimum)
    # JSON Schema lengths count characters; runtime also enforces UTF-8 bytes.
    if maximum is not None:
        s.update(maxLength=maximum, **{'x-maxUtf8Bytes': maximum})
    if pattern is not None:
        s['pattern'] = pattern
    return s


def nullable(s):
    return {'anyOf': [s, {'type': 'null'}]}


def schemas():
    u, ident = integer(), integer(1)
    path = string(1, P['path_max_bytes'])
    digest = string(64, 64, '^[0-9a-f]{64}$')
    user = string(3, 32, '^[a-z0-9_]{3,32}$')
    access = {'enum': ['owner', 'read', 'read_write']}
    entry = obj(dict(id=u, name=string(0,255), path=path,
                     type={'enum':['file','dir']}, size=u,
                     owner=string(0,32), version=u, access=access))
    entry['allOf'] = [
        {'if': {'properties': {'id': {'const': 0}}},
         'then': {'properties': {'version': {'const': 0}, 'type': {'const':'dir'},
                                'size': {'const': 0}, 'access': {'const':'read'}}},
         'else': {'properties': {'id': ident, 'version': ident}}},
        {'if': {'properties': {'type': {'const':'dir'}}},
         'then': {'properties': {'size': {'const':0}}}}
    ]
    grant = obj(dict(user=user, access={'enum':['none','read','read_write']}))
    log = obj(dict(id=ident, ts_utc=string(pattern=r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$'),
                   op=string(), path=nullable(string()), outcome={'enum':['ok','error','sent']},
                   code=nullable({'enum':[c for c in P['errors'] if c != 'OK']}), bytes=nullable(u)))
    page = dict(cursor={**u,'default':0}, limit={**integer(1,200),'default':100})
    def args(fields=None, pagination=False, guard=False):
        fields = dict(fields or {}); optional=[]
        if pagination:
            fields.update(page); optional += list(page)
        if guard:
            fields.update(expected_id=ident,expected_version=ident)
            optional += ['expected_id','expected_version']
        result=obj(fields,optional)
        if guard:
            result['dependencies']={'expected_id':['expected_version'],'expected_version':['expected_id']}
        return result
    def listing(item):
        return obj(dict(entries={'type':'array','items':item,'maxItems':P['page_max']},next_cursor=nullable(u)))
    ready=dict(transfer_id=ident,offset={'const':0},chunk_size={'const':P['chunk_max']})
    d={}
    def add(op,a=None,o=None):
        d[op]={'args':obj() if a is None else a,'ok_data':obj() if o is None else o}
    # Volume I §3.1 measures passwords in UTF-8 bytes, not characters.
    password={**string(1,128), 'x-minUtf8Bytes':8}
    credentials=args(dict(username=user,password=password))
    add('REGISTER',credentials,obj(dict(user_id=ident)))
    add('LOGIN',credentials,obj(dict(user_id=ident,username=user,session_id=string(16,16,'^(?!0{16}$)[0-9a-f]{16}$'),cwd=path)))
    add('LOGOUT'); add('PING')
    add('PWD',o=obj(dict(cwd=path)))
    add('CD',args(dict(path=path)),obj(dict(cwd=path)))
    add('LIST',args(dict(path=path),pagination=True),listing(entry))
    add('MKDIR',args(dict(path=path)),obj(dict(entry=entry)))
    add('STAT',args(dict(path=path),guard=True),obj(dict(entry=entry,sha256=nullable(digest))))
    d['STAT']['ok_data']['allOf'] = [
        {'if': {'properties': {'entry': {'properties': {'type': {'const':'dir'}}}}},
         'then': {'properties': {'sha256': {'type':'null'}}},
         'else': {'properties': {'sha256': digest}}}
    ]
    for op in ('RENAME','MOVE','COPY'):
        add(op,args(dict(src=path,dst=path),guard=True),obj(dict(entry=entry)))
    add('DELETE',args(dict(path=path,recursive={'type':'boolean'}),guard=True))
    add('SEARCH',args(dict(query=string(1,128),base_path=path),pagination=True),listing(entry))
    add('ACL_GET',args(dict(path=path),guard=True),obj(dict(access=access,grants={'type':'array','items':grant})))
    add('ACL_SET',args(dict(path=path,user=user,access={'enum':['none','read','read_write','inherit']}),guard=True))
    add('LOG_LIST',args(pagination=True),listing(log))
    add('UPLOAD_INIT',args(dict(path=path,size=integer(0,P['file_max']),sha256=digest)),obj(ready))
    add('UPLOAD_COMMIT',args(dict(transfer_id=ident)),obj(dict(entry=entry,sha256=digest)))
    add('TRANSFER_ABORT',args(dict(transfer_id=ident)))
    add('DOWNLOAD_INIT',args(dict(path=path),guard=True),obj({**ready,'size':u,'sha256':digest}))
    assert list(d)==P['ops']
    return d


def common_header():
    mapping={'MAGIC':'magic','VERSION':'version','CONTROL':'control_kind','DATA':'data_kind',
             'HEADER':'header_bytes','DATA_HEADER':'data_header_bytes','CONTROL_MAX':'control_max',
             'DATA_MAX':'data_max','CHUNK_MAX':'chunk_max','RID_MAX':'rid_max','JSON_MAX':'json_int_max',
             'FILE_MAX':'file_max','TREE_MAX':'tree_bytes_max','NODE_MAX':'tree_nodes_max',
             'DEPTH_MAX':'depth_max','PATH_MAX':'path_max_bytes','NAME_MAX':'name_max_bytes',
             'USER_MAX':'username_max_bytes','PASSWORD_MAX':'password_max_bytes','CLIENT_MAX':'client_max',
             'PAGE_MAX':'page_max','PAGE_DEFAULT':'page_default','IDLE_MS':'idle_seconds',
             'PING_MS':'ping_seconds','PROGRESS_MS':'no_progress_seconds','FRAME_MS':'frame_seconds',
             'DB_BUSY_MS':'db_busy_ms','KDF_ITERATIONS':'kdf_iterations','PORT':'port'}
    lines=['/* Generated by scripts/generate_contract.py; edit shared/protocol.json. */',
           '#ifndef FSP_COMMON_H','#define FSP_COMMON_H','#include <stdint.h>',
           '#include <stddef.h>','#include <stdbool.h>']
    for name,key in mapping.items():
        value=P[key]
        if key.endswith('_seconds'): value*=1000
        v=json.dumps(value) if isinstance(value,str) else f'UINT64_C({value})' if value>2147483647 else f'{value}u'
        lines.append(f'#define FSP_{name} {v}')
    lines += ['typedef enum {']+[f'    FSP_{c},' for c in P['errors']]+['} FspCode;',
              'const char *fsp_code_name(FspCode code);','#endif']
    return '\n'.join(lines)+'\n'


def main():
    parser=argparse.ArgumentParser(); parser.add_argument('--check',action='store_true'); opt=parser.parse_args()
    codes='/* Generated from shared/protocol.json. */\n#include "fsp_common.h"\nconst char *fsp_code_name(FspCode code) {\n    switch (code) {\n'
    codes+=''.join(f'    case FSP_{c}: return "{c}";\n' for c in P['errors'])
    codes+='    default: return "IO_ERROR";\n    }\n}\n'
    files={'server/include/fsp_common.h':common_header(),
           'server/src/codes.c':codes,
           'shared/commands.schema.json':json.dumps(schemas(),indent=2)+'\n'}
    stale=[]
    for name,content in files.items():
        path=ROOT/name
        if opt.check:
            if not path.exists() or path.read_text()!=content: stale.append(name)
        else: path.write_text(content)
    if stale: parser.exit(1,'Stale generated contracts: '+', '.join(stale)+'\n')


if __name__=='__main__': main()
