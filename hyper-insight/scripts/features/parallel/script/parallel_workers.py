"""Bounded, production per-rank scheduling; workers publish caches atomically."""
from concurrent.futures import ProcessPoolExecutor
from decimal import Decimal
import hashlib,json,time
from pathlib import Path

def _rank_input(task):
    from parallel_domain_split import read_rank
    rank,source,out,refresh=task
    try:
        row,hit=read_rank(rank,source,Path(out)/'cache'/f'rank_{rank}.json',refresh)
    except (OSError,ValueError):
        # The coordinator handles unreadable ranks and records their failures.
        return {'rank':rank,'cache_hit':False}
    return {'rank':rank,'cache_hit':hit,'events':len(row['events'])}

def prepare_rank_inputs(sources,out,workers,refresh=False):
    with ProcessPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(_rank_input,[(rank,src,str(out),refresh) for rank,src in sorted(sources.items())]))

def _stream_input(task):
    from timeline_streams import _acyclic_gc_scope
    with _acyclic_gc_scope():return _stream_task(task)

def _stream_task(task):
    started=time.perf_counter()
    print(json.dumps({'event':'stream_rank_start','rank':task[0]}),flush=True)
    from timeline_streams import _rank_report,_signature,_write_gzip,_read_gzip_json,VERSION,ADAPTER_ALIASES
    from workflow_support import load_json
    rank,out=task;out=Path(out);row=load_json(out/f'cache/rank_{rank}.json');pp=load_json(out/'report.json')
    source=next(s for s in pp['sources'] if int(s['rank'])==rank);trace=Path(source['trace']);signature=_signature([trace,Path(source['metadata'])]);origin=Decimal(pp['time_origin_us'])
    stage=pp.get('rank_stages',{}).get(str(rank))
    if stage is None:
        stage=next((g['members'].index(rank) for g in pp['groups'] if g['kind']=='pp' and rank in g['members']),None)
    if row.get('metadata',{}).get('distributed_args',{}).get('pipeline_model_parallel_size')==1:stage=0
    key=hashlib.sha256(json.dumps({'stage':stage,'communication_ordinals':sorted(int(e['ordinal']) for e in row['events']),
        'micro_sources':[(r['region_id'],r.get('source_ordinal'),r.get('source_name')) for r in pp['compute_regions'] if int(r['rank'])==rank]},ensure_ascii=False,sort_keys=True).encode()).hexdigest()
    from timeline_streams import derived_path,evidence_part,diagnostic_key,_diagnose_distcomm
    diagnostic=diagnostic_key(trace)
    path=derived_path(out/'timeline_cache',rank)
    path.parent.mkdir(parents=True,exist_ok=True)
    if path.exists():
        try:
            cached=_read_gzip_json(path,verify_derived=True)
            if cached.get('diagnostic_key')!=diagnostic:raise ValueError('stale diagnostics')
            evidence_part(path,rank,cached['data'])
        except (OSError,EOFError,ValueError,KeyError,TypeError):cached={}
        if cached.get('version')==VERSION and cached.get('fingerprint')==signature and cached.get('input_key')==key and cached.get('time_origin_us')==str(origin) and cached.get('adapter_aliases')==list(ADAPTER_ALIASES):return {'rank':rank,'cache_hit':True}
    data=_rank_report(row,trace,origin,stage,pp,scan_cache=out/f'timeline_cache/raw_rank_{rank}.json.gz')
    if _signature([trace,Path(source['metadata'])])!=signature:raise ValueError('Source changed during worker extraction')
    from worker_budget import enabled
    if enabled('PIPELINE'):
        from timeline_streams import evidence_line
        _diagnose_distcomm(data,trace,out/'timeline_cache',rank)
        if diagnostic_key(trace)!=diagnostic:raise ValueError('TLV changed during worker extraction')
        import gzip
        packed=gzip.compress(evidence_line(rank,data),compresslevel=1,mtime=0)
        part=path.parent/f'evidence_{rank}.gz'
        temporary=part.with_suffix('.tmp');temporary.write_bytes(packed);temporary.replace(part)
        data['evidence_sha256']=hashlib.sha256(packed).hexdigest()
        for field in ('associations','witnesses','unavailable_associations'):
            data.pop(field,None)
    _write_gzip(path,{'version':VERSION,'fingerprint':signature,'time_origin_us':str(origin),'adapter_aliases':list(ADAPTER_ALIASES),'input_key':key,'data':data,'diagnostic_key':diagnostic},derived=True)
    result={'rank':rank,'cache_hit':False,'events':len(data['events']),'elapsed_seconds':round(time.perf_counter()-started,3)}
    print(json.dumps({'event':'stream_rank_complete',**result}),flush=True)
    return result

def prepare_stream_inputs(ranks,pp,out,workers):
    from parallel_domain_split import dump_json
    dump_json(Path(out)/'report.json',pp)
    from worker_budget import dispatch
    sizes={int(source['rank']):Path(source['trace']).stat().st_size for source in pp['sources']}
    return list(dispatch(_stream_input,[(int(row['rank']),str(out)) for row in ranks],workers,lambda task:sizes[task[0]],sum(sizes.values())))
