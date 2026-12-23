"""Transactional, one-time import of the existing local server data."""
import hashlib
import io
import json
import os
import struct
from xml.etree import ElementTree as ET

from storage import ROOT, SCHEMA_VERSION, database_path, quote

GARAGE_FIELDS = (
    ('uuid','s'),('tank_id','I'),('level','B'),('n_exp','I'),('ext_flag','I'),
    ('stth_level','B'),('external_id','I'),('war_count','I'),('week_war_count','I'),
    ('cont_type','B'),('cash_hire','B'),('coin_hire','B'),('exist_time','I'),
    ('halo_id','I'),('skin_frame_type','B'),('own_time','I'),('stth_count','B'),
    ('com_skill_id','I'),('crystal_scheme_id','B'),('tal_page_uuid','s'),
    ('prof_val','I'),('battle_gains','i'))


def parse_garage(payload):
    stream = io.BytesIO(payload)
    def read(fmt):
        return struct.unpack('<'+fmt, stream.read(struct.calcsize('<'+fmt)))[0]
    records = []
    for _ in range(read('H')):
        records.append({name: stream.read(read('H')).decode('utf-8') if fmt=='s' else read(fmt)
                        for name,fmt in GARAGE_FIELDS})
    trailer = stream.read()
    # Two NotifyTankList flags, followed by the capture's transport padding.
    # Preserve the entire suffix byte-for-byte rather than invent its meaning.
    if len(trailer)<2:
        raise ValueError(f'Invalid NotifyTankList trailer: {len(trailer)} bytes')
    return records,trailer


def tank_instance_payload(record):
    out = bytearray()
    for name,fmt in GARAGE_FIELDS:
        value = record[name]
        if fmt=='s':
            raw = value.encode('utf-8')
            out.extend(struct.pack('<H',len(raw))+raw)
        else:
            out.extend(struct.pack('<'+fmt,value))
    return bytes(out)


def garage_payload(records, trailer):
    out = bytearray(struct.pack('<H',len(records)))
    for record in records:
        out.extend(tank_instance_payload(record))
    return bytes(out)+trailer


def initialize(path=None, root=ROOT):
    if path is not None:raise ValueError('Configure BB_MYSQL_URL instead of a database file.')
    from mysql_bootstrap import initialize as bootstrap
    bootstrap()
    return False
