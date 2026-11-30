"""Single FSP/1 codec; constants and runtime schemas come from shared/."""
import json
import re
import struct
from pathlib import Path

from .errors import ProtocolError
from .models import Frame

SHARED = Path(__file__).resolve().parents[1] / 'shared'
CONSTANTS = json.loads((SHARED / 'protocol.json').read_text())
COMMANDS = json.loads((SHARED / 'commands.schema.json').read_text())
HEADER = struct.Struct('!4sBBHI')
DATA_HEADER = struct.Struct('!QQ')


def _check_length(kind: int, length: int) -> None:
    if kind == CONSTANTS['control_kind'] and 1 <= length <= CONSTANTS['control_max']:
        return
    if kind == CONSTANTS['data_kind'] and 17 <= length <= CONSTANTS['data_max']:
        return
    raise ProtocolError('Invalid frame kind or payload length')


def decode_header(header: bytes) -> tuple[int, int]:
    if len(header) != HEADER.size:
        raise ProtocolError('Incomplete frame header')
    magic, version, kind, flags, length = HEADER.unpack(header)
    if magic != CONSTANTS['magic'].encode('ascii') or version != CONSTANTS['version'] or flags != 0:
        raise ProtocolError('Invalid frame header')
    _check_length(kind, length)
    return kind, length


def encode_frame(frame: Frame) -> bytes:
    if type(frame.kind) is not int or not isinstance(frame.payload, bytes):
        raise ProtocolError('Invalid frame value types')
    _check_length(frame.kind, len(frame.payload))
    return HEADER.pack(CONSTANTS['magic'].encode('ascii'), CONSTANTS['version'],
                       frame.kind, 0, len(frame.payload)) + frame.payload


def decode_frame(raw: bytes) -> Frame:
    kind, length = decode_header(raw[:HEADER.size])
    if len(raw) != HEADER.size + length:
        raise ProtocolError('Frame size mismatch')
    return Frame(kind, raw[HEADER.size:])


def encode_data(transfer_id: int, offset: int, data: bytes) -> Frame:
    if (type(transfer_id) is not int or not 1 <= transfer_id < 2**64 or
            type(offset) is not int or not 0 <= offset < 2**64 or
            not isinstance(data, bytes) or not 1 <= len(data) <= CONSTANTS['chunk_max']):
        raise ProtocolError('Invalid DATA fields')
    return Frame(CONSTANTS['data_kind'], DATA_HEADER.pack(transfer_id, offset) + data)


def decode_data(frame: Frame) -> tuple[int, int, bytes]:
    if frame.kind != CONSTANTS['data_kind']:
        raise ProtocolError('Expected DATA')
    _check_length(frame.kind, len(frame.payload))
    transfer_id, offset = DATA_HEADER.unpack_from(frame.payload)
    if transfer_id == 0:
        raise ProtocolError('Zero transfer ID')
    return transfer_id, offset, frame.payload[DATA_HEADER.size:]


def _integer(token: str) -> int:
    if not re.fullmatch(r'0|[1-9][0-9]*', token):
        raise ProtocolError('Noncanonical integer')
    value = int(token)
    if value > CONSTANTS['json_int_max']:
        raise ProtocolError('Integer out of range')
    return value


def _reject_number(token: str):
    raise ProtocolError('Only canonical unsigned integer numbers are allowed')


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ProtocolError('Duplicate JSON key')
        result[key] = value
    return result


def _depth(text: str) -> None:
    depth = 0
    in_string = escaped = False
    for ch in text:
        if in_string:
            if escaped: escaped = False
            elif ch == '\\': escaped = True
            elif ch == '"': in_string = False
        elif ch == '"': in_string = True
        elif ch in '{[':
            depth += 1
            if depth > 16: raise ProtocolError('JSON nesting exceeds 16')
        elif ch in '}]': depth -= 1


def _values(value, depth=0):
    if isinstance(value, str):
        if '\0' in value: raise ProtocolError('NUL in JSON string')
        try: value.encode('utf-8')
        except UnicodeEncodeError as exc: raise ProtocolError('Invalid Unicode scalar') from exc
    elif type(value) is int:
        if not 0 <= value <= CONSTANTS['json_int_max']:
            raise ProtocolError('Integer out of range')
    elif isinstance(value, (dict, list)):
        if depth >= 16: raise ProtocolError('JSON nesting exceeds 16')
        if isinstance(value, dict):
            for key, item in value.items():
                if not isinstance(key, str): raise ProtocolError('Nonstring JSON key')
                _values(key, depth + 1); _values(item, depth + 1)
        else:
            for item in value: _values(item, depth + 1)
    elif value is not None and type(value) is not bool:
        raise ProtocolError('Unsupported JSON value')


def decode_control(payload: bytes) -> dict:
    if not 1 <= len(payload) <= CONSTANTS['control_max']:
        raise ProtocolError('Invalid CONTROL length')
    try:
        text = payload.decode('utf-8')
        _depth(text)
        value = json.loads(text, object_pairs_hook=_pairs, parse_int=_integer,
                           parse_float=_reject_number, parse_constant=_reject_number)
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise ProtocolError('Invalid CONTROL JSON') from exc
    if not isinstance(value, dict): raise ProtocolError('CONTROL must be an object')
    _values(value)
    return value


def encode_control(value: dict) -> Frame:
    if not isinstance(value, dict): raise ProtocolError('CONTROL must be an object')
    _values(value)
    payload = json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode('utf-8')
    _check_length(CONSTANTS['control_kind'], len(payload))
    return Frame(CONSTANTS['control_kind'], payload)


def validate_schema(value, schema: dict) -> None:
    """Runtime validator for the exact schema vocabulary generated for FSP.

    Tests additionally validate schemas with the independent jsonschema package.
    This keeps that development dependency out of the runtime client.
    """
    for part in schema.get('allOf', []):
        validate_schema(value, part)
    if 'if' in schema:
        try:
            validate_schema(value, schema['if'])
        except ProtocolError:
            validate_schema(value, schema.get('else', {}))
        else:
            validate_schema(value, schema.get('then', {}))
    if 'anyOf' in schema:
        for alternative in schema['anyOf']:
            try:
                validate_schema(value, alternative)
                return
            except ProtocolError: pass
        raise ProtocolError('No matching schema alternative')
    if 'const' in schema and (type(value) is not type(schema['const']) or value != schema['const']):
        raise ProtocolError('Unexpected constant')
    if 'enum' in schema and not any(type(value) is type(x) and value == x for x in schema['enum']):
        raise ProtocolError('Unexpected enum value')
    kind = schema.get('type')
    types = {'object': dict, 'array': list, 'string': str, 'integer': int, 'boolean': bool, 'null': type(None)}
    if kind and type(value) is not types[kind]: raise ProtocolError('Wrong field type')
    if isinstance(value, dict):
        properties = schema.get('properties', {})
        if set(schema.get('required', [])) - value.keys(): raise ProtocolError('Missing field')
        if not schema.get('additionalProperties', True) and value.keys() - properties.keys():
            raise ProtocolError('Unexpected field')
        for key, item in value.items():
            if key in properties: validate_schema(item, properties[key])
        for key, dependencies in schema.get('dependencies', {}).items():
            if key in value and set(dependencies) - value.keys(): raise ProtocolError('Incomplete guard')
    elif kind == 'array':
        if len(value) > schema.get('maxItems', len(value)): raise ProtocolError('Too many items')
        for item in value: validate_schema(item, schema['items'])
    elif kind == 'integer':
        if not schema['minimum'] <= value <= schema['maximum']: raise ProtocolError('Integer outside schema range')
    elif kind == 'string':
        _values(value)
        if not schema.get('minLength', 0) <= len(value) <= schema.get('maxLength', len(value)):
            raise ProtocolError('String length outside schema range')
        if len(value.encode('utf-8')) > schema.get('x-maxUtf8Bytes', len(value.encode('utf-8'))):
            raise ProtocolError('UTF-8 byte limit exceeded')
        if len(value.encode('utf-8')) < schema.get('x-minUtf8Bytes', 0):
            raise ProtocolError('UTF-8 byte minimum not met')
        if 'pattern' in schema and re.fullmatch(schema['pattern'], value) is None:
            raise ProtocolError('Invalid string format')


def validate_request(request: dict, last_rid: int = 0) -> None:
    if type(request) is not dict or set(request) != {'rid', 'op', 'args'}:
        raise ProtocolError('Invalid request envelope')
    rid = request['rid']
    if type(rid) is not int or not last_rid < rid <= CONSTANTS['rid_max']:
        raise ProtocolError('Invalid request ID')
    op = request['op']
    if not isinstance(op, str) or op not in COMMANDS:
        raise ProtocolError('Unknown operation')
    validate_schema(request['args'], COMMANDS[op]['args'])


def validate_response(response: dict, op: str, rid: int) -> None:
    if type(response) is not dict or type(response.get('rid')) is not int or response['rid'] != rid:
        raise ProtocolError('Mismatched response ID')
    if response.get('status') == 'OK':
        if set(response) != {'rid', 'status', 'data'} or op not in COMMANDS:
            raise ProtocolError('Invalid success envelope')
        validate_schema(response['data'], COMMANDS[op]['ok_data'])
    elif response.get('status') == 'ERROR':
        if (set(response) != {'rid', 'status', 'code', 'message'} or
                not isinstance(response['code'], str) or response['code'] not in CONSTANTS['errors'] or
                response['code'] == 'OK' or not isinstance(response['message'], str)):
            raise ProtocolError('Invalid error envelope')
        _values(response)
    else: raise ProtocolError('Invalid response status')


def validate_done(event: dict, rid: int) -> None:
    if (type(event) is not dict or set(event) != {'rid', 'op', 'data'} or
            type(event['rid']) is not int or event['rid'] != rid or event['op'] != 'TRANSFER_DONE'):
        raise ProtocolError('Invalid transfer event')
    ready = COMMANDS['DOWNLOAD_INIT']['ok_data']['properties']
    fields = {k: ready[k] for k in ('transfer_id', 'size', 'sha256')}
    validate_schema(event['data'], dict(type='object', properties=fields,
                    required=list(fields), additionalProperties=False))
