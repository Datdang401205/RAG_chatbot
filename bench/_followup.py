import json, time, statistics, sys, tempfile, gc
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dotenv import load_dotenv
load_dotenv(ROOT/'.env', override=True)
from langchain_core.documents import Document
from langchain_core.messages import AIMessage, HumanMessage
from bench.run_bench import build_index, list_ingest_files, query_with_timing, _release_chroma, _history_messages
from src.chain import build_answer_chain, format_docs
from src.config import EMBED_MODEL, CHUNK_SIZE, CHUNK_OVERLAP, RETRIEVER_K
from src.config import require_api_key
from eval.run_eval import _score_case, load_dataset

require_api_key()
# build temp index
td = tempfile.TemporaryDirectory(prefix='bench_fu_')
idx = build_index(Path(td.name), list_ingest_files(), EMBED_MODEL, CHUNK_SIZE, CHUNK_OVERLAP, [])
store, embeddings = idx['store'], idx['embeddings']
chain = build_answer_chain()

def extract_usage(chunks):
    # merge usage_metadata across chunks
    merged = None
    last_rm = {}
    last_meta = {}
    for ch in chunks:
        um = getattr(ch,'usage_metadata',None)
        if um:
            try:
                merged = um if merged is None else (merged + um)
            except Exception:
                # dict-like sum fallback
                m = dict(merged) if merged else {}
                for k,v in (dict(um)).items():
                    if isinstance(v,(int,float)):
                        m[k]=m.get(k,0)+v
                merged=m
        rm = getattr(ch,'response_metadata',None) or {}
        if rm: last_rm = rm
        meta = getattr(ch,'metadata',None) or {}
        if meta: last_meta=meta
    # normalize
    def norm(u):
        if not u: return None
        d=dict(u)
        inp=d.get('input_tokens', d.get('prompt_tokens', d.get('input_token_count')))
        out=d.get('output_tokens', d.get('completion_tokens', d.get('output_token_count')))
        if inp is None and out is None: return None
        return {'input_tokens': int(inp or 0), 'output_tokens': int(out or 0), 'raw': d}
    u = norm(merged)
    if u: return u, 'usage_metadata_merged'
    # response_metadata
    for src in (last_rm, last_meta):
        for k in ('token_count','token_usage','usage','billed_units'):
            if k in src and src[k]:
                d=src[k] if isinstance(src[k], dict) else {'raw':src[k]}
                inp=d.get('input_tokens', d.get('prompt_tokens', d.get('input_token_count'))
)
                out=d.get('output_tokens', d.get('completion_tokens', d.get('output_token_count'))
)
                if inp is not None or out is not None:
                    return {'input_tokens':int(inp or 0),'output_tokens':int(out or 0),'raw':d}, f'response_metadata.{k}'
    return {'input_tokens':0,'output_tokens':0,'raw':{}}, 'unavailable'

def stream_call(payload):
    t0=time.perf_counter(); ttft=None; chunks=[]; texts=[]
    for ch in chain.stream(payload):
        if ttft is None: ttft=time.perf_counter()-t0
        chunks.append(ch)
        content=getattr(ch,'content',ch)
        if isinstance(content,str): texts.append(content)
        elif isinstance(content,list):
            for it in content:
                if isinstance(it,str): texts.append(it)
                elif isinstance(it,dict) and 'text' in it: texts.append(str(it['text']))
    total=time.perf_counter()-t0
    usage,src=extract_usage(chunks)
    return ''.join(texts), ttft, total, usage, src, chunks

def nonstream_call(payload):
    t0=time.perf_counter()
    msg=chain.invoke(payload)
    total=time.perf_counter()-t0
    usage,src=extract_usage([msg])
    return getattr(msg,'content',''), None, total, usage, src

# 3 verification calls: 1 non-stream warmup fallback check + 2 streaming? user says "Verify with 3 calls..."
# We'll do: 1 non-stream warmup, 2 streaming on h29/h37? That's 3 calls and also gives us failure reproduction.
cases={c['id']:c for c in load_dataset(ROOT/'eval/dataset_hard.jsonl')}
test_ids=['h29','h37']
results=[]
# non-stream warmup
payload_ws={"context":"[doc]\nVantara.", "chat_history":[], "question":"Say ok."}
ans,ttft,total,usage,src=nonstream_call(payload_ws)
results.append({'id':'warmup_nonstream','mode':'nonstream','in':usage['input_tokens'],'out':usage['output_tokens'],'src':src})
for cid in test_ids:
    case=cases[cid]
    retrieved,e_s,s_s=query_with_timing(store,embeddings,case['question'],RETRIEVER_K)
    docs=[Document(page_content=c['text'], metadata={'source':c['source'],'page':c.get('page')}) for c in retrieved]
    ctx=format_docs(docs)
    payload={"context":ctx,"chat_history":_history_messages(case.get('history')),"question":case['question']}
    ans,ttft,total,usage,src=stream_call(payload)
    score=_score_case(case,ans,retrieved,ctx)
    results.append({'id':cid,'mode':'stream','in':usage['input_tokens'],'out':usage['output_tokens'],'src':src,'passed':score['passed'],'cause':score.get('cause'),'answer':ans,'retrieved':retrieved,'expected_sources':case.get('expect_sources'),'expect_page':case.get('expect_page'),'type':case.get('type')})

print('===TOKEN_VERIFY===')
for r in results:
    print(json.dumps({k:r[k] for k in ['id','mode','in','out','src'] if k in r}, ensure_ascii=False))
print('===FAILURES===')
for r in results:
    if 'passed' in r:
        print(json.dumps(r, ensure_ascii=False))

_release_chroma(store)
td.cleanup()
