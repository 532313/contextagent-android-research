from mobile import perception_cache as cache

def verify():
    cache.clear();k=cache.key('image','prompt',64,'model')
    assert cache.put(k,'visible leaves','source1',0)
    assert cache.get(k,1)['source_run_id']=='source1'
    for other in [cache.key('changed','prompt',64,'model'),cache.key('image','changed',64,'model'),
                  cache.key('image','prompt',96,'model'),cache.key('image','prompt',64,'changed')]:
        assert cache.get(other,2) is None
    got=cache.get(k,599);got['caption']='modified'
    assert cache.get(k,599)['caption']=='visible leaves'
    assert cache.get(k,600) is None # Reads cannot make stale observations fresh.
    cache.put('a','a','a',0);cache.put('b','b','b',1);cache.get('a',2);cache.put('c','c','c',3)
    assert cache.get('b',4) is None and cache.get('a',4)
    assert cache.get('a',-1) is None # Monotonic clock rollback must fail closed.
    assert cache.key('image','prompt',64,None) is None and not cache.put(None,'x','x',0)
    cache.clear();assert cache.get('c',4) is None
    return {'exact_inputs_only':True,'ttl_not_refreshed_by_hits':True,'bounded_lru':True,
            'rollback_invalidates':True,'missing_model_identity_disables_cache':True,'explicit_clear':True}

if __name__=='__main__':print(verify())
