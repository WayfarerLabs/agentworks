"""Shared bounded metadata readers executed by Antigravity target observations."""

METADATA_SOURCE = r"""
import json, re

def read_json(path):
    if not path.exists() and not path.is_symlink():
        return {}
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 65536:
        raise ValueError()
    def unique(pairs):
        value = {}
        for key, child in pairs:
            if key in value:
                raise ValueError()
            value[key] = child
        return value
    with path.open('rb') as stream:
        data = stream.read(65537)
    if len(data) > 65536:
        raise ValueError()
    value = json.loads(data.decode('utf-8'), object_pairs_hook=unique)
    if not isinstance(value, dict):
        raise ValueError()
    return value

def native_name(path, fallback, required):
    if path.is_symlink() or not path.is_file():
        raise ValueError()
    with path.open('rb') as stream:
        first = stream.readline(65537)
        if first.strip() != b'---':
            raise ValueError()
        header = bytearray()
        while True:
            line = stream.readline(65537)
            if not line or len(header) + len(line) > 65536:
                raise ValueError()
            if line.strip() == b'---':
                break
            header.extend(line)
    fields = re.findall(r'^name:[ \t]*(.*)$', header.decode('utf-8'), re.M)
    if not fields:
        if required:
            raise ValueError()
        return fallback
    if len(fields) != 1:
        raise ValueError()
    value = fields[0].strip()
    if value.startswith('"'):
        value, end = json.JSONDecoder().raw_decode(value)
        trailer = fields[0].strip()[end:].lstrip()
        if trailer and not trailer.startswith('#'):
            raise ValueError()
    elif value.startswith("'"):
        match = re.fullmatch(r"'([^']*)'(?:[ \t]+#.*)?", value)
        if match is None:
            raise ValueError()
        value = match[1]
    else:
        value = value.split(' #', 1)[0].rstrip()
    if not isinstance(value, str) or re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]*', value) is None:
        raise ValueError()
    return value

"""
