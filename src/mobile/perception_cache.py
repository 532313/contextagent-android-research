"""Small foreground-session cache for exact initial-perception inputs only.

Never used for tool answers. No disk writes; hits never extend observation age.
The native host clears this cache on conversation reset and leaving the app.
"""
from collections import OrderedDict
import hashlib
import json
import time

TTL_SECONDS=600
MAX_ENTRIES=2
_entries=OrderedDict()

def key(image_sha256,prompt,max_tokens,model_signature):
    if not model_signature:return None
    value={'image_sha256':image_sha256,'prompt':prompt,'max_tokens':max_tokens,
           'model_signature':model_signature,'temperature':0,'seed':42,'component':'initial_perception_v1'}
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def _expire(now):
    for k,v in list(_entries.items()):
        if now<v['born'] or now-v['born']>=TTL_SECONDS:del _entries[k]

def get(k,now=None):
    now=time.monotonic() if now is None else now;_expire(now)
    if k not in _entries:return None
    _entries.move_to_end(k)
    return dict(_entries[k])

def put(k,caption,source_run_id,now=None):
    if k is None or not caption.strip() or len(caption)>4096:return False
    now=time.monotonic() if now is None else now;_expire(now)
    _entries[k]={'caption':caption,'caption_sha256':hashlib.sha256(caption.encode()).hexdigest(),
                 'source_run_id':source_run_id,'born':now}
    _entries.move_to_end(k)
    while len(_entries)>MAX_ENTRIES:_entries.popitem(last=False)
    return True

def clear():_entries.clear()

def snapshot_json():
    _expire(time.monotonic())
    return json.dumps({'status':'ok','check':'perception_cache','entries':len(_entries),
                       'max_entries':MAX_ENTRIES,'ttl_seconds':TTL_SECONDS,'storage':'process memory only'})
