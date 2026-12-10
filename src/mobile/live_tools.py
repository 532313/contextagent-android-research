"""Read-only mobile adapters with provenance; no sandbox data in live mode."""
import re
import inspect
import datetime
import json
import time
import urllib.parse
import urllib.request

LIVE_TOOLS = ('get_current_datetime', 'wikipedia_search', 'check_agenda_time_conflict', 'vllm', 'get_city_weather')

def wikipedia_search(query):
    params = {'action': 'query', 'generator': 'search', 'gsrsearch': query, 'gsrlimit': 1,
              'prop': 'extracts', 'exintro': 1, 'explaintext': 1, 'exsentences': 2, 'format': 'json'}
    url = 'https://en.wikipedia.org/w/api.php?' + urllib.parse.urlencode(params)
    request = urllib.request.Request(url, headers={'User-Agent': 'ContextAgentRunner/0.4 (local research prototype)'})
    with urllib.request.urlopen(request, timeout=12) as response:
        payload = json.load(response)
    if 'error' in payload:
        raise RuntimeError(str(payload['error']))
    pages = payload.get('query', {}).get('pages', {})
    if not pages:
        raise RuntimeError('No encyclopedia result')
    page = next(iter(pages.values()))
    extract = page.get('extract', '')
    if not extract:
        raise RuntimeError('Encyclopedia returned no extract')
    return {'status': 'ok', 'title': page['title'], 'text': extract[:600], 'truncated': len(extract) > 600,
            'source': 'https://en.wikipedia.org/?curid=' + str(page['pageid']),
            'retrieved_at': datetime.datetime.now(datetime.timezone.utc).isoformat()}

def execute(calls, bridge, visual_tool=None):
    """Use the original executor for dependency resolution; retain native provenance."""
    if bridge.cancelled():raise RuntimeError('Cancelled')
    from collections import defaultdict,deque
    import contextlib,io
    from utils import execute_tools_with_memory
    history=defaultdict(deque);failed=set()
    dependencies={call['name']:set(re.findall(r'\$RESULTS?\(([^.()]+)',json.dumps(call['parameters']))) for call in calls}
    def key(name,params):return name,json.dumps(params,sort_keys=True,ensure_ascii=False)
    def dispatch(call):
        start=time.perf_counter();name,params=call['name'],call['parameters']
        try:
            if bridge.cancelled():raise RuntimeError('Cancelled')
            if dependencies.get(name,set()) & failed:raise ValueError('upstream_tool_failed')
            if any(value is None for value in params.values()):raise ValueError('unresolved_tool_argument')
            from tool_registry import functions
            inspect.signature(functions[name]).bind(**params)
            if name in ('get_current_datetime','check_agenda_time_conflict','wikipedia_search'):
                result=json.loads(str(bridge.readOnlyTool(json.dumps(call))))
                if name=='get_current_datetime' and result.get('datetime'):
                    result['now_iso']=result['datetime'].split('[')[0]
            elif name=='get_city_weather':
                import config
                from tools.get_city_weather import get_city_weather
                previous=config.MODE
                try:
                    config.set_mode('live');value=get_city_weather(**params)
                finally:config.set_mode(previous)
                result={'status':'error' if str(value).lower().startswith(('error','network error:','no forecast available')) else 'ok','text':value,
                        'source':'Open-Meteo via repository get_city_weather','simulated':False}
                if result['status']=='error':result['error']=value
            elif name=='vllm' and visual_tool is not None:
                result={'status':'ok','text':visual_tool(**params),'source':'selected image / local VLM','simulated':False}
            else:raise ValueError('Tool unavailable in live read-only mode: '+name)
        except Exception as error:
            result={'status':'error','error':str(error),'source':name,'simulated':False}
        if result.get('status')=='error' or 'error' in result:failed.add(name)
        history[key(name,params)].append((result,(time.perf_counter()-start)*1000))
        return result
    memory={}
    with contextlib.redirect_stdout(io.StringIO()):
        rows=execute_tools_with_memory(calls,dispatch,memory)
    for row in rows:
        q=history.get(key(row['tool_name'],row['tool_parameters']))
        row['mode']='live_read_only';row['executor']='repository execute_tools_with_memory'
        if q:
            raw,wall=q.popleft();row['normalized_results']=row['results'];row['results']=raw;row['wall_ms']=wall
    return rows
