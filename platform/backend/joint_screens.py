"""Bounded joint screening of real candidates using existing tasks, budgets and engine adapter."""
from datetime import date,datetime,time,timezone,timedelta
from decimal import Decimal,ROUND_HALF_UP
import math
import secrets
from hashlib import sha256
from typing import Literal
from uuid import UUID,uuid4
from pathlib import Path

from pydantic import BaseModel,Field,field_validator,model_validator
from sqlalchemy import text
import model_catalog
import model_configs
import model_replay
import research_budgets as budgets
import prediction_backtests
import tasks
import live_model_budget as live_budget
from strategy_versions import digest,encoded

LABELS=('up_session','down_session','flat_session')
TERMINAL=('succeeded','failed','cancelled')
FORMULA='rank-percentile-weighted-label-v1'
TZ=timezone(timedelta(hours=8))
LEGACY_MODE='offline_contract'
ADMISSION_MODES=(live_budget.LIVE_MODE,live_budget.REPLAY_MODE)


def engine_manifest():
    from engines.tradingagents_paths import resolve_engine_dir
    from engines.tradingagents import ENGINE_SCRIPT
    root=resolve_engine_dir()
    script=Path(__file__).with_name('engines')/ENGINE_SCRIPT
    files={p.relative_to(root/'dist').as_posix():sha256(p.read_bytes()).hexdigest() for p in sorted((root/'dist').rglob('*.js'))}
    if not files: raise ValueError('JOINT_ENGINE_UNAVAILABLE')
    return dict(commit='1441337941cfca71085719daa1997cb3a4335694',
                script_sha256=sha256(script.read_bytes()).hexdigest(),adapter_sha256=sha256(script.with_name('tradingagents.py').read_bytes()).hexdigest(),
                dist_sha256=digest(files),dependency_lock_sha256=sha256((root/'package-lock.json').read_bytes()).hexdigest(),
                source_tree_sha256=sha256((root/'pinned-source-tree.json').read_bytes()).hexdigest() if (root/'pinned-source-tree.json').exists() else None)


class Mapping(BaseModel,extra='forbid'):
    name:str=Field(min_length=1,max_length=80)
    quant_weight:Decimal=Field(default=Decimal('0.8'),ge=0,le=1,max_digits=4,decimal_places=3,allow_inf_nan=False)
    up_session:int=Field(default=75,ge=0,le=100,strict=True)
    down_session:int=Field(default=25,ge=0,le=100,strict=True)
    flat_session:int=Field(default=50,ge=0,le=100,strict=True)
    # Optional P1 fusion fields (None keeps legacy linear formula byte-compatible)
    fusion_mode:Literal['linear','risk_gate'] | None=None
    veto_ai_threshold:int | None=Field(default=None,ge=0,le=100,strict=True)
    veto_penalty:Decimal | None=Field(default=None,ge=0,le=1,max_digits=4,decimal_places=3,allow_inf_nan=False)
    confidence_gating:bool | None=None

    @field_validator('name')
    @classmethod
    def name_valid(cls,value):
        if not value.strip() or any(ord(c)<32 for c in value): raise ValueError('invalid name')
        return value.strip()


class Input(BaseModel,extra='forbid'):
    prediction_id:UUID | None=None
    lake_research_task_id:UUID | None=None
    screen_task_id:UUID | None=None
    mapping_version_id:UUID
    model_config_version_id:UUID
    as_of:date
    candidate_limit:int=Field(default=3,ge=1,le=20,strict=True)
    language:Literal['zh','en']='zh'
    # offline_contract stays parseable so admitted runs remain verifiable; admission rejects it.
    mode:Literal['offline_contract','deepseek_live','replay']='deepseek_live'
    # Optional P1 fields (None keeps legacy request hashes byte-compatible)
    evidence_profile:Literal['bars_v1','pit_rich_v2'] | None=None
    blind_eval:bool | None=None

    @model_validator(mode='after')
    def check_source(self):
        provided=sum(bool(x) for x in (self.prediction_id,self.lake_research_task_id,self.screen_task_id))
        if provided!=1:
            raise ValueError('exactly one of prediction_id, lake_research_task_id or screen_task_id is required')
        return self


class Submission(Input):
    precheck_token:str=Field(min_length=20,max_length=100)


class Draft(BaseModel,extra='forbid'):
    instruments:list[str]=Field(min_length=1,max_length=5)


def create_mapping(db,space,user,body):
    dumped=body.model_dump(mode='json',exclude_none=True)
    is_gate=body.fusion_mode=='risk_gate'
    if is_gate:
        dumped.setdefault('veto_ai_threshold',35)
        dumped.setdefault('veto_penalty','0.35')
        dumped.setdefault('confidence_gating',True)
        formula='risk-gate-v1'
    else:
        formula=FORMULA
    config=dict(dumped,formula_version=formula,rounding='half_up_6_decimals',
                label_definition='session_close_vs_open',origin='deepseek_joint_evaluation')
    fingerprint=digest(config)
    row=db.execute(text('INSERT INTO joint_mappings(workspace_id,created_by,config,sha256) VALUES (:space,:user,CAST(:config AS jsonb),:hash) ON CONFLICT(workspace_id,sha256) DO NOTHING RETURNING id'),
                   dict(space=space,user=user,config=encoded(config),hash=fingerprint)).first()
    created=row is not None
    identifier=row.id if row else db.scalar(text('SELECT id FROM joint_mappings WHERE workspace_id=:space AND sha256=:hash'),dict(space=space,hash=fingerprint))
    return mapping(db,space,identifier),created


def mapping(db,space,identifier):
    row=db.execute(text('SELECT * FROM joint_mappings WHERE workspace_id=:space AND id=:id'),dict(space=space,id=identifier)).first()
    if row is None: raise ValueError('JOINT_MAPPING_MISSING')
    if digest(row.config)!=row.sha256: raise ValueError('JOINT_MAPPING_INTEGRITY_FAILED')
    return dict(id=str(row.id),config=row.config,sha256=row.sha256,created_at=row.created_at.isoformat())


def mappings(db,space):
    return [mapping(db,space,i) for i in db.scalars(text('SELECT id FROM joint_mappings WHERE workspace_id=:space ORDER BY created_at DESC,id LIMIT 50'),dict(space=space))]


def _canonical_instrument(symbol: str) -> str:
    s=str(symbol).strip()
    if s.startswith('CN:'): return s
    if len(s)==8 and s[:2] in ('SH','SZ','BJ') and s[2:].isdigit():
        return f'CN:{s[:2]}:{s[2:]}'
    return s


def _extract_lake_evidence(task_id: str,payload: dict,day: str,pred_sha: str) -> dict:
    oos=payload.get('oos') or {}
    bt=payload.get('backtest') or {}
    net=bt.get('net') if isinstance(bt.get('net'),dict) else {}
    bench=bt.get('benchmark') if isinstance(bt.get('benchmark'),dict) else {}
    recon=payload.get('reconciliation') or {}
    windows=payload.get('windows') or []
    matched=next((w for w in windows if isinstance(w.get('test'),list) and len(w['test'])==2 and w['test'][0]<=day<=w['test'][1]),None)
    win=matched or (windows[-1] if windows else {})
    top_features=[dict(feature=str(f['feature']),gain=round(float(f['gain']),2))
                  for f in (win.get('top_features') or [])[:5] if isinstance(f,dict) and 'feature' in f]
    net_ret=bt.get('total_return') if isinstance(bt.get('total_return'),(int,float)) else net.get('total_return')
    bench_ret=bt.get('benchmark_total_return') if isinstance(bt.get('benchmark_total_return'),(int,float)) else bench.get('total_return')
    excess=round(float(net_ret)-float(bench_ret),6) if isinstance(net_ret,(int,float)) and isinstance(bench_ret,(int,float)) else None
    yearly=bt.get('yearly') if isinstance(bt.get('yearly'),dict) else {}
    yearly_bench=bt.get('yearly_benchmark') if isinstance(bt.get('yearly_benchmark'),dict) else {}
    yearly_excess={str(y):round(float(yearly[y])-float(yearly_bench[y]),6)
                   for y in sorted(yearly) if y in yearly_bench and isinstance(yearly[y],(int,float)) and isinstance(yearly_bench[y],(int,float))}
    return dict(
        lake_research_task_id=task_id,
        predictions_sha256=pred_sha,
        oos_days=int(oos['days']) if isinstance(oos.get('days'),(int,float)) else None,
        oos_rank_ic_mean=round(float(oos['rank_ic_mean']),6) if isinstance(oos.get('rank_ic_mean'),(int,float)) else None,
        oos_rank_icir=round(float(oos['rank_icir']),6) if isinstance(oos.get('rank_icir'),(int,float)) else None,
        oos_ic_positive_ratio=round(float(oos['ic_positive_ratio']),6) if isinstance(oos.get('ic_positive_ratio'),(int,float)) else None,
        reconciliation_passed=bool(recon.get('passed')),
        equity_max_rel_diff=float(recon['equity_max_rel_diff']) if isinstance(recon.get('equity_max_rel_diff'),(int,float)) else None,
        net_total_return=round(float(net_ret),6) if isinstance(net_ret,(int,float)) else None,
        benchmark_total_return=round(float(bench_ret),6) if isinstance(bench_ret,(int,float)) else None,
        excess_return=excess,
        yearly_excess=yearly_excess,
        top_features=top_features,
    )


def lake_sources(db,space) -> list[dict]:
    rows=db.execute(text(
        "SELECT t.id,t.created_at,lr.config,lr.artifact_dir,tr.payload "
        "FROM tasks t JOIN lake_research_runs lr ON lr.task_id=t.id "
        "JOIN task_results tr ON tr.task_id=t.id "
        "WHERE t.workspace_id=:space AND t.operation='lake_research' AND t.status='succeeded' "
        "ORDER BY t.created_at DESC LIMIT 20"
    ),dict(space=space)).all()
    items=[]
    for r in rows:
        payload=r.payload if isinstance(r.payload,dict) else {}
        windows=payload.get('windows') or []
        bt=payload.get('backtest') or {}
        as_of=(windows[-1]['test'][1] if windows and isinstance(windows[-1].get('test'),list) and len(windows[-1]['test'])==2 else bt.get('end'))
        if not as_of: continue
        base=Path(r.artifact_dir)
        available=(base/'output'/'predictions.parquet').exists() and (base/'input'/'bars.parquet').exists()
        pred_sha=((payload.get('artifacts') or {}).get('predictions.parquet') or {}).get('sha256') or ''
        ev=_extract_lake_evidence(str(r.id),payload,str(as_of),pred_sha)
        items.append(dict(
            task_id=str(r.id),
            created_at=r.created_at.isoformat() if r.created_at else None,
            as_of=str(as_of),
            start_date=(r.config or {}).get('start_date'),
            end_date=(r.config or {}).get('end_date'),
            universe_size=(r.config or {}).get('universe_size'),
            available=available,
            evidence=ev,
        ))
    return items


def compute_fusion_score(
    quant_score: float,
    ai_component: Decimal,
    map_config: dict,
    *,
    ai_stance: str | None = None,
    confidence: str | None = None,
    anomaly_level: str | None = None,
    ai_score_value: float | None = None,
) -> dict:
    """Fuse quant and AI scores using either legacy linear blend or P1 risk-gate mode."""
    quant_w = Decimal(str(map_config['quant_weight']))
    q_dec = Decimal(str(quant_score))
    if map_config.get('fusion_mode') != 'risk_gate':
        score = quant_w * q_dec + (Decimal('1') - quant_w) * ai_component
        return dict(
            joint_score=float(score.quantize(Decimal('0.000001'), rounding=ROUND_HALF_UP)),
            fusion_mode='linear',
            effective_ai_weight=None,
            risk_veto=None,
            pre_veto_score=None,
        )

    base_ai_w = Decimal('1') - quant_w
    if map_config.get('confidence_gating', True):
        conf_mult = {'high': Decimal('1.0'), 'medium': Decimal('0.7'), 'low': Decimal('0.35')}.get(
            confidence or '', Decimal('0.6')
        )
    else:
        conf_mult = Decimal('1.0')
    eff_ai_w = (base_ai_w * conf_mult).quantize(Decimal('0.0001'), rounding=ROUND_HALF_UP)
    pre_veto = (Decimal('1') - eff_ai_w) * q_dec + eff_ai_w * ai_component

    threshold = int(map_config.get('veto_ai_threshold') if map_config.get('veto_ai_threshold') is not None else 35)
    penalty = Decimal(str(map_config.get('veto_penalty') if map_config.get('veto_penalty') is not None else '0.35'))
    eff_ai_num = float(ai_score_value) if ai_score_value is not None else float(ai_component)
    high_anom = anomaly_level == 'high'
    low_ai = (eff_ai_num < threshold) and (confidence != 'low')

    risk_veto = None
    factor = Decimal('1')
    if high_anom and ai_stance == 'bearish':
        risk_veto = 'fundamental_and_ai_veto'
        factor = Decimal('1') - min(Decimal('0.6'), penalty * Decimal('1.25'))
    elif low_ai:
        risk_veto = 'ai_low_score_veto'
        factor = Decimal('1') - penalty
    elif high_anom:
        risk_veto = 'fundamental_high_risk_penalty'
        factor = Decimal('1') - (penalty * Decimal('0.5'))

    final_score = max(Decimal('0'), pre_veto * factor)
    return dict(
        joint_score=float(final_score.quantize(Decimal('0.000001'), rounding=ROUND_HALF_UP)),
        fusion_mode='risk_gate',
        effective_ai_weight=float(eff_ai_w),
        risk_veto=risk_veto,
        pre_veto_score=float(pre_veto.quantize(Decimal('0.000001'), rounding=ROUND_HALF_UP)),
    )


def _lake_research_frozen(db,space,body,*,include_external_pit=True):
    import duckdb
    row=db.execute(text(
        "SELECT t.id,t.status,lr.config,lr.artifact_dir,tr.payload "
        "FROM tasks t JOIN lake_research_runs lr ON lr.task_id=t.id "
        "LEFT JOIN task_results tr ON tr.task_id=t.id "
        "WHERE t.id=:id AND t.workspace_id=:space AND t.operation='lake_research'"
    ),dict(id=body.lake_research_task_id,space=space)).first()
    if row is None: raise ValueError('JOINT_LAKE_RESEARCH_MISSING')
    if row.status!='succeeded' or not isinstance(row.payload,dict): raise ValueError('JOINT_LAKE_RESEARCH_NOT_READY')
    payload=row.payload
    base=Path(row.artifact_dir)
    pred_path=base/'output'/'predictions.parquet'
    bars_path=base/'input'/'bars.parquet'
    if not pred_path.exists() or not bars_path.exists(): raise ValueError('JOINT_LAKE_ARTIFACT_MISSING')
    expected_sha=((payload.get('artifacts') or {}).get('predictions.parquet') or {}).get('sha256')
    pred_sha=sha256(pred_path.read_bytes()).hexdigest()
    if expected_sha and pred_sha!=expected_sha: raise ValueError('JOINT_PREDICTION_LINEAGE_INVALID')
    day=body.as_of.isoformat()
    con=duckdb.connect()
    try:
        day_preds=con.execute(
            "SELECT CAST(instrument AS VARCHAR) AS inst, CAST(score AS DOUBLE) AS score "
            "FROM read_parquet(?) WHERE CAST(datetime AS DATE)=CAST(? AS DATE) "
            "ORDER BY score DESC, inst ASC",
            [str(pred_path),day],
        ).fetchall()
        if not day_preds: raise ValueError('JOINT_AS_OF_MISMATCH')
        universe_size=len(day_preds)
        pool_limit=max(20,body.candidate_limit)
        top_preds=day_preds[:pool_limit]
        qlib_syms=[r[0] for r in top_preds]
        placeholders=','.join(['?']*len(qlib_syms))
        bar_rows=con.execute(
            f"SELECT CAST(instrument AS VARCHAR) AS inst, CAST(date AS VARCHAR) AS d, "
            f"CAST(open AS DOUBLE) AS open, CAST(high AS DOUBLE) AS high, "
            f"CAST(low AS DOUBLE) AS low, CAST(close AS DOUBLE) AS close, "
            f"CAST(volume AS DOUBLE) AS volume, CAST(amount AS DOUBLE) AS amount "
            f"FROM read_parquet(?) WHERE instrument IN ({placeholders}) AND CAST(date AS DATE)<=CAST(? AS DATE) "
            f"ORDER BY inst, d",
            [str(bars_path),*qlib_syms,day],
        ).fetchall()
    finally:
        con.close()
    bars_by_sym: dict[str,list[dict]]={}
    for inst,d,o,h,l,c,v,a in bar_rows:
        canonical=_canonical_instrument(inst)
        bars_by_sym.setdefault(inst,[]).append(dict(
            instrument_id=canonical,date=str(d)[:10],
            open=round(float(o),6),high=round(float(h),6),low=round(float(l),6),
            close=round(float(c),6),volume=round(float(v),2),amount=round(float(a),2),
        ))
    available_at=datetime.combine(body.as_of,time(15),TZ).isoformat()
    snapshot_version=f'lake:{str(body.lake_research_task_id)[:8]}:{pred_sha[:8]}'
    lake_ev=_extract_lake_evidence(str(body.lake_research_task_id),payload,day,pred_sha)
    rich_mode=(body.evidence_profile=='pit_rich_v2')
    pit_ctx_map: dict[str,dict]={}
    news_map: dict[str,list[dict]]={}
    if rich_mode and include_external_pit:
        import joint_evidence
        canon_syms=[_canonical_instrument(s) for s in qlib_syms]
        pit_ctx_map=joint_evidence.load_lake_pit_context(canon_syms,day)
        news_map=joint_evidence.load_news_context(db,space,canon_syms,body.as_of)
    candidates=[]
    for index,(sym,raw_score) in enumerate(top_preds):
        if not math.isfinite(raw_score): raise ValueError('JOINT_PREDICTION_LINEAGE_INVALID')
        history=(bars_by_sym.get(sym) or [])
        visible=history[-4:]
        if not visible or visible[-1]['date']!=day: raise ValueError('JOINT_COVERAGE_INVALID')
        canonical=_canonical_instrument(sym)
        quant_score=float(Decimal(100)*(universe_size-index-1)/(universe_size-1)) if universe_size>1 else 100.0
        quant_stance='bullish' if quant_score>=60.0 else 'bearish' if quant_score<=40.0 else 'neutral'
        evidence=dict(
            schema_version=1,instrument=canonical,as_of=day,available_at=available_at,
            lake_research_task_id=str(body.lake_research_task_id),prediction_sha256=pred_sha,
            snapshot_version=snapshot_version,
            quant_context=dict(
                raw_score=round(float(raw_score),6),quant_rank=index+1,quant_score=round(quant_score,6),
                universe_size=universe_size,quant_stance=quant_stance,
                lake_research_evidence=lake_ev,
            ),
            bars=visible,
        )
        if rich_mode:
            import joint_evidence
            evidence['evidence_bundle']=joint_evidence.build_rich_evidence_bundle(
                canonical,day,history[-120:],pit_ctx=pit_ctx_map.get(canonical),news_items=news_map.get(canonical)
            )
        candidates.append(dict(
            instrument=canonical,raw_score=round(float(raw_score),6),quant_rank=index+1,
            quant_score=round(quant_score,6),quant_stance=quant_stance,
            selected=index<body.candidate_limit,evidence=evidence,evidence_sha256=digest(evidence),
        ))
    source=dict(
        source_kind='lake_research',
        lake_research_task_id=str(body.lake_research_task_id),
        prediction_sha256=pred_sha,
        snapshot_version=snapshot_version,
        universe_size=universe_size,
        pool_limit=len(candidates),
        lake_research_evidence=lake_ev,
    )
    return source,candidates


def screen_sources(db,space) -> list[dict]:
    """List succeeded real cross-section screens usable as joint screening candidate pools."""
    rows=db.execute(text(
        "SELECT t.id,t.created_at,tr.payload,tr.sha256 "
        "FROM tasks t JOIN task_results tr ON tr.task_id=t.id "
        "WHERE t.workspace_id=:space AND t.operation='screen' AND t.status='succeeded' "
        "ORDER BY t.created_at DESC LIMIT 30"
    ),dict(space=space)).all()
    items=[]
    for r in rows:
        payload=r.payload if isinstance(r.payload,dict) else {}
        if payload.get('kind')!='cross_section_screen':
            continue
        cands=payload.get('candidates') or []
        if not cands:
            continue
        items.append(dict(
            task_id=str(r.id),
            created_at=r.created_at.isoformat() if r.created_at else None,
            as_of=str(payload.get('as_of') or ''),
            total=len(cands),
            total_scanned=payload.get('total_scanned'),
            matched_count=payload.get('matched_count'),
            source=payload.get('source'),
            factor_weights=(payload.get('rules') or {}).get('factor_weights') or {},
            available=True,
        ))
    return items


def _screen_task_frozen(db,space,body,*,include_external_pit=True):
    row=db.execute(text(
        "SELECT t.id,t.status,tr.payload,tr.sha256 "
        "FROM tasks t LEFT JOIN task_results tr ON tr.task_id=t.id "
        "WHERE t.id=:id AND t.workspace_id=:space AND t.operation='screen'"
    ),dict(id=body.screen_task_id,space=space)).first()
    if row is None: raise ValueError('JOINT_SCREEN_SOURCE_MISSING')
    if row.status!='succeeded' or not isinstance(row.payload,dict): raise ValueError('JOINT_SCREEN_SOURCE_NOT_READY')
    if row.sha256 and digest(row.payload)!=row.sha256: raise ValueError('JOINT_PREDICTION_LINEAGE_INVALID')
    payload=row.payload
    if payload.get('kind')!='cross_section_screen': raise ValueError('JOINT_SCREEN_SOURCE_INVALID')
    day=body.as_of.isoformat()
    if str(payload.get('as_of') or '')[:10]!=day: raise ValueError('JOINT_AS_OF_MISMATCH')
    raw_cands=[c for c in (payload.get('candidates') or []) if isinstance(c,dict) and c.get('instrument_id')]
    if not raw_cands: raise ValueError('JOINT_COVERAGE_INVALID')
    raw_cands.sort(key=lambda c:(-float(c.get('composite_score') or 0.0),str(c['instrument_id'])))
    pool=raw_cands[:max(20,body.candidate_limit)]
    canon_syms=[_canonical_instrument(c['instrument_id']) for c in pool]
    rich_mode=(body.evidence_profile=='pit_rich_v2')
    bars_by_sym: dict[str,list[dict]]={}
    pit_ctx_map: dict[str,dict]={}
    news_map: dict[str,list[dict]]={}
    if include_external_pit:
        try:
            import duckdb
            import pit_lake
            bars_dir=pit_lake.lake_root()/'bars'
            if bars_dir.exists() and any(bars_dir.glob('*.parquet')):
                min_iso=(body.as_of-timedelta(days=180 if rich_mode else 20)).isoformat()
                placeholders=','.join(['?']*len(canon_syms))
                glob_p=str(bars_dir/'*.parquet').replace('\\','/')
                con=duckdb.connect()
                try:
                    bar_rows=con.execute(
                        f"SELECT CAST(instrument_id AS VARCHAR) AS inst, CAST(date AS VARCHAR) AS d, "
                        f"CAST(open AS DOUBLE) AS open, CAST(high AS DOUBLE) AS high, "
                        f"CAST(low AS DOUBLE) AS low, CAST(close AS DOUBLE) AS close, "
                        f"CAST(volume AS DOUBLE) AS volume, CAST(amount AS DOUBLE) AS amount "
                        f"FROM read_parquet('{glob_p}', union_by_name=true) "
                        f"WHERE instrument_id IN ({placeholders}) AND CAST(date AS VARCHAR)>=? AND CAST(date AS VARCHAR)<=? AND close>0 "
                        f"ORDER BY inst, d",
                        [*canon_syms,min_iso,day],
                    ).fetchall()
                finally:
                    con.close()
                for inst,d,o,h,l,c,v,a in bar_rows:
                    bars_by_sym.setdefault(str(inst),[]).append(dict(
                        instrument_id=str(inst),date=str(d)[:10],
                        open=round(float(o),6),high=round(float(h),6),low=round(float(l),6),
                        close=round(float(c),6),volume=round(float(v or 0.0),2),amount=round(float(a or 0.0),2),
                    ))
        except Exception:
            bars_by_sym={}
        if rich_mode:
            import joint_evidence
            pit_ctx_map=joint_evidence.load_lake_pit_context(canon_syms,day)
            news_map=joint_evidence.load_news_context(db,space,canon_syms,body.as_of)

    available_at=datetime.combine(body.as_of,time(15),TZ).isoformat()
    src_sha=row.sha256 or digest(payload)
    snapshot_version=f'screen:{str(body.screen_task_id)[:8]}:{src_sha[:8]}'
    universe_size=len(raw_cands)
    candidates=[]
    for index,c in enumerate(pool):
        canonical=_canonical_instrument(c['instrument_id'])
        raw_score=float(c.get('composite_score') or 0.0)
        if not math.isfinite(raw_score): raise ValueError('JOINT_PREDICTION_LINEAGE_INVALID')
        history=bars_by_sym.get(canonical) or []
        visible=history[-4:]
        if not visible or visible[-1]['date']!=day:
            px=float(c.get('close') or 0.0)
            if px<=0: raise ValueError('JOINT_COVERAGE_INVALID')
            visible=[dict(
                instrument_id=canonical,date=day,
                open=round(float(c.get('open') or px),6),
                high=round(float(c.get('high') or px),6),
                low=round(float(c.get('low') or px),6),
                close=round(px,6),
                volume=round(float(c.get('volume') or 0.0),2),
                amount=round(float(c.get('turnover') or 0.0),2),
            )]
            history=history+visible
        quant_score=float(Decimal(100)*(universe_size-index-1)/(universe_size-1)) if universe_size>1 else 100.0
        quant_stance='bullish' if quant_score>=60.0 else 'bearish' if quant_score<=40.0 else 'neutral'
        evidence=dict(
            schema_version=1,instrument=canonical,as_of=day,available_at=available_at,
            screen_task_id=str(body.screen_task_id),prediction_sha256=src_sha,
            snapshot_version=snapshot_version,
            quant_context=dict(
                raw_score=round(raw_score,6),quant_rank=index+1,quant_score=round(quant_score,6),
                universe_size=universe_size,quant_stance=quant_stance,
                factor_coverage=c.get('factor_coverage'),
                factor_scores=c.get('factor_scores'),
            ),
            bars=visible,
        )
        if rich_mode:
            import joint_evidence
            ctx=dict(pit_ctx_map.get(canonical) or {})
            if not ctx.get('industry') and c.get('industry'):
                ctx['industry']=c.get('industry')
            if not ctx.get('name') and c.get('name'):
                ctx['name']=c.get('name')
            evidence['evidence_bundle']=joint_evidence.build_rich_evidence_bundle(
                canonical,day,history[-120:],pit_ctx=ctx,news_items=news_map.get(canonical)
            )
        candidates.append(dict(
            instrument=canonical,raw_score=round(raw_score,6),quant_rank=index+1,
            quant_score=round(quant_score,6),quant_stance=quant_stance,
            selected=index<body.candidate_limit,evidence=evidence,evidence_sha256=digest(evidence),
        ))
    source=dict(
        source_kind='screen_cross_section',
        screen_task_id=str(body.screen_task_id),
        prediction_sha256=src_sha,
        snapshot_version=snapshot_version,
        universe_size=universe_size,
        pool_limit=len(candidates),
    )
    return source,candidates


def frozen(db,space,body,*,include_external_pit=True):
    chosen=mapping(db,space,body.mapping_version_id)
    model=db.execute(text('SELECT * FROM model_configs WHERE id=:id AND workspace_id=:space'),dict(id=body.model_config_version_id,space=space)).first()
    if model is None: raise ValueError('JOINT_MODEL_MISSING')
    model_data=dict(name=model.name,provider=model.provider,model=model.model,max_output_tokens=model.max_output_tokens)
    known=model_configs.is_legacy(model.provider) or model_catalog.model(model.provider,model.model) is not None
    if not known or digest(model_data)!=model.input_hash: raise ValueError('JOINT_MODEL_INTEGRITY_FAILED')
    if body.lake_research_task_id is not None:
        config,candidates=_lake_research_frozen(db,space,body,include_external_pit=include_external_pit)
    elif body.screen_task_id is not None:
        config,candidates=_screen_task_frozen(db,space,body,include_external_pit=include_external_pit)
    else:
        config,row=prediction_backtests.evidence(db,space,body.prediction_id)
        day=body.as_of.isoformat()
        predictions=config['predictions']
        if max(p['datetime'] for p in predictions)!=day: raise ValueError('JOINT_AS_OF_MISMATCH')
        for p in predictions:
            expected=datetime.combine(date.fromisoformat(p['datetime']),time(15),TZ)
            if (datetime.fromisoformat(p['available_at'])!=expected or p['snapshot_version']!=config['snapshot_version']
                or p['model_sha256']!=config['model_sha256'] or p['feature_version']!=config['feature_version']
                or not math.isfinite(p['score'])):
                raise ValueError('JOINT_PREDICTION_LINEAGE_INVALID')
        today=sorted([p for p in predictions if p['datetime']==day],key=lambda p:(-p['score'],p['instrument']))
        if not today or len({p['instrument'] for p in today})!=len(today): raise ValueError('JOINT_COVERAGE_INVALID')
        bars=config['input_snapshot']['bars']
        universe={b['instrument_id'] for b in bars}
        if len(today)!=config['securities'] or {p['instrument'] for p in today}!=universe:
            raise ValueError('JOINT_COVERAGE_INVALID')
        rich_mode=(body.evidence_profile=='pit_rich_v2')
        pit_ctx_map: dict[str,dict]={}
        news_map: dict[str,list[dict]]={}
        if rich_mode and include_external_pit:
            import joint_evidence
            insts=[p['instrument'] for p in today]
            pit_ctx_map=joint_evidence.load_lake_pit_context(insts,day)
            news_map=joint_evidence.load_news_context(db,space,insts,body.as_of)
        candidates=[]
        for index,p in enumerate(today):
            history=sorted([b for b in bars if b['instrument_id']==p['instrument'] and b['date']<=day],key=lambda b:b['date'])
            visible=history[-4:]
            if not visible or visible[-1]['date']!=day: raise ValueError('JOINT_COVERAGE_INVALID')
            quant_score=float(Decimal(100)*(len(today)-index-1)/(len(today)-1)) if len(today)>1 else 100.0
            quant_stance='bullish' if quant_score>=60.0 else 'bearish' if quant_score<=40.0 else 'neutral'
            evidence=dict(schema_version=1,instrument=p['instrument'],as_of=day,available_at=p['available_at'],
                          prediction_id=str(body.prediction_id),prediction_sha256=config['prediction_sha256'],
                          snapshot_version=config['snapshot_version'],
                          quant_context=dict(raw_score=p['score'],quant_rank=index+1,quant_score=quant_score,
                                             universe_size=len(today),quant_stance=quant_stance),
                          bars=visible)
            if rich_mode:
                import joint_evidence
                evidence['evidence_bundle']=joint_evidence.build_rich_evidence_bundle(
                    p['instrument'],day,history[-120:],pit_ctx=pit_ctx_map.get(p['instrument']),news_items=news_map.get(p['instrument'])
                )
            candidates.append(dict(instrument=p['instrument'],raw_score=p['score'],quant_rank=index+1,
                                   quant_score=quant_score,quant_stance=quant_stance,
                                   selected=index<body.candidate_limit,evidence=evidence,evidence_sha256=digest(evidence)))
    inputs=dict(request=body.model_dump(mode='json',exclude_none=True),source=config,mapping=chosen,
                model=dict(id=str(model.id),sha256=model.input_hash,**model_data),candidates=candidates,
                engine=engine_manifest(),
                estimated_amount='0',price_version='offline-zero-v1',currency='CNY',external_calls_enabled=False,
                output_token_upper=sum(c['selected'] for c in candidates)*model.max_output_tokens)
    if body.mode==live_budget.LIVE_MODE:
        estimate=live_budget.maximum_cost(model.max_output_tokens,input_limit=live_budget.JOINT_INPUT_TOKENS)*sum(c['selected'] for c in candidates)
        inputs.update(estimated_amount=str(estimate),price_version=live_budget.PRICE_VERSION,
                      external_calls_enabled=True,provider_model=live_budget.MODEL)
    elif body.mode==live_budget.REPLAY_MODE:
        for candidate in candidates:
            if not candidate['selected']: continue
            recording=model_replay.find(db,space,'joint_evaluate',replay_key(candidate['evidence_sha256'],inputs['model']))
            if recording is None: raise ValueError('JOINT_REPLAY_MISSING')
            candidate['replay_recording_id']=recording['id']
        inputs.update(price_version='replay-zero-v1',provider_model=model.model)
    return inputs,digest(inputs)


def replay_key(evidence_sha256,model):
    from engines.tradingagents import COMMIT
    return model_replay.request_key('joint_evaluate',dict(
        evidence_sha256=evidence_sha256,provider=model['provider'],model=model['model'],
        max_output_tokens=model['max_output_tokens'],engine_commit=COMMIT))


def admissible(db,space,body,inputs):
    """New runs need a live or replay mode, a catalog model and real (non-synthetic) candidates."""
    if body.mode not in ADMISSION_MODES: raise ValueError('JOINT_MODE_RETIRED')
    if model_configs.is_legacy(inputs['model']['provider']): raise ValueError('MODEL_CONFIG_LEGACY')
    if model_configs.is_disabled(db,space,body.model_config_version_id): raise ValueError('MODEL_CONFIG_DISABLED')
    if any(str(c['instrument']).startswith('SYNTH_') for c in inputs['candidates']): raise ValueError('JOINT_DATA_SYNTHETIC')


def precheck(db,space,user,body):
    if body.mode not in ADMISSION_MODES: raise ValueError('JOINT_MODE_RETIRED')
    if model_configs.is_disabled(db,space,body.model_config_version_id): raise ValueError('MODEL_CONFIG_DISABLED')
    inputs,fingerprint=frozen(db,space,body)
    admissible(db,space,body,inputs)
    selected_count=sum(c['selected'] for c in inputs['candidates'])
    if body.mode==live_budget.LIVE_MODE:
        live_budget.require_enabled()
        live_budget.check_available(db,inputs['model']['max_output_tokens'],count=max(1,selected_count),input_limit=live_budget.JOINT_INPUT_TOKENS)
    policy=budgets.lock(db,space)
    if policy is None: raise budgets.BudgetError('BUDGET_NOT_CONFIGURED')
    usage=budgets.usage(db,space)
    if usage['active']>=policy.concurrency: raise budgets.BudgetError('BUDGET_CONCURRENCY')
    if Decimal(usage['actual'])+Decimal(usage['pending'])+Decimal(inputs['estimated_amount'])>policy.monthly_limit: raise budgets.BudgetError('BUDGET_EXCEEDED')
    token=secrets.token_urlsafe(32)
    db.execute(text('INSERT INTO joint_prechecks(token_hash,workspace_id,owner_id,input_hash,inputs,budget_version) VALUES (:token,:space,:user,:hash,CAST(:inputs AS jsonb),:version)'),
               dict(token=sha256(token.encode()).hexdigest(),space=space,user=user,hash=fingerprint,inputs=encoded(inputs),version=policy.version))
    return dict(precheck_token=token,expires_in_seconds=600,input_hash=fingerprint,
                source_kind='lake_research' if body.lake_research_task_id else ('screen_cross_section' if body.screen_task_id else 'prediction'),
                lake_research_task_id=str(body.lake_research_task_id) if body.lake_research_task_id else None,
                screen_task_id=str(body.screen_task_id) if body.screen_task_id else None,
                lake_research_evidence=inputs['source'].get('lake_research_evidence'),
                universe_size=inputs['source'].get('universe_size',len(inputs['candidates'])),
                candidates=[{k:v for k,v in c.items() if k not in ('evidence','evidence_sha256')} for c in inputs['candidates']],
                mapping=inputs['mapping'],
                as_of=body.as_of.isoformat(),candidate_count=sum(c['selected'] for c in inputs['candidates']),
                estimated_amount=inputs['estimated_amount'],currency='CNY',output_token_upper=inputs['output_token_upper'],external_calls_enabled=inputs['external_calls_enabled'])


def submit(db,space,user,key,token,body):
    policy=budgets.lock(db,space)
    if body.mode not in ADMISSION_MODES: raise ValueError('JOINT_MODE_RETIRED')
    inputs,fingerprint=frozen(db,space,body)
    previous=db.execute(text("SELECT id,input_hash FROM tasks WHERE workspace_id=:space AND owner_id=:user AND operation='joint_screen' AND idempotency_key=:key"),dict(space=space,user=user,key=key)).first()
    if previous:
        if previous.input_hash!=fingerprint: raise ValueError('IDEMPOTENCY_CONFLICT')
        return str(previous.id),False
    row=db.execute(text('SELECT * FROM joint_prechecks WHERE token_hash=:token AND workspace_id=:space AND owner_id=:user AND expires_at>now() FOR UPDATE'),dict(token=sha256(token.encode()).hexdigest(),space=space,user=user)).first()
    if not row or row.consumed_at or policy is None or row.budget_version!=policy.version: raise ValueError('JOINT_PRECHECK_STALE')
    admissible(db,space,body,inputs)
    if row.input_hash!=fingerprint or digest(row.inputs)!=fingerprint: raise ValueError('JOINT_PRECHECK_MISMATCH')
    # Capacity is rechecked now; actual per-child reservations happen on dispatch.
    usage=budgets.usage(db,space)
    if usage['active']>=policy.concurrency: raise budgets.BudgetError('BUDGET_CONCURRENCY')
    if Decimal(usage['actual'])+Decimal(usage['pending'])+Decimal(inputs['estimated_amount'])>policy.monthly_limit: raise budgets.BudgetError('BUDGET_EXCEEDED')
    parent=db.scalar(text("INSERT INTO tasks(workspace_id,owner_id,operation,input_hash,idempotency_key) VALUES (:space,:user,'joint_screen',:hash,:key) RETURNING id"),dict(space=space,user=user,hash=fingerprint,key=key))
    db.execute(text('INSERT INTO joint_runs VALUES (:id,CAST(:inputs AS jsonb),:hash)'),dict(id=parent,inputs=encoded(inputs),hash=fingerprint))
    db.execute(text("INSERT INTO task_attempts(task_id,attempt,status) VALUES (:id,1,'queued')"),dict(id=parent))
    tasks.event(db,parent,1,'queued')
    enqueued=0
    concurrency_limit=max(1,int(policy.concurrency or 1))
    for candidate in inputs['candidates']:
        if not candidate['selected']: continue
        child=db.scalar(text("INSERT INTO tasks(workspace_id,owner_id,operation,input_hash,idempotency_key) VALUES (:space,:user,'joint_evaluate',:hash,:key) RETURNING id"),dict(space=space,user=user,hash=candidate['evidence_sha256'],key=uuid4()))
        db.execute(text('INSERT INTO joint_children(task_id,parent_id,position,evidence,sha256) VALUES (:id,:parent,:n,CAST(:evidence AS jsonb),:hash)'),dict(id=child,parent=parent,n=candidate['quant_rank'],evidence=encoded(candidate['evidence']),hash=candidate['evidence_sha256']))
        if enqueued<concurrency_limit:
            tasks.enqueue(db,child,1)
            enqueued+=1
        else:
            db.execute(text("INSERT INTO task_attempts(task_id,attempt,status) VALUES (:id,1,'queued')"),dict(id=child))
            tasks.event(db,child,1,'queued')
    db.execute(text('UPDATE joint_prechecks SET consumed_at=now() WHERE token_hash=:token'),dict(token=row.token_hash))
    return str(parent),True


def _strip_dynamic_bundles(inputs: dict) -> dict:
    """Copy `inputs` stripping external `evidence_bundle` snapshots for stable source-lineage checks."""
    cleaned={k:v for k,v in inputs.items() if k not in ('engine','estimated_amount')}
    cands=[]
    for c in cleaned.get('candidates') or []:
        if not isinstance(c,dict):
            cands.append(c)
            continue
        ev=c.get('evidence')
        if isinstance(ev,dict) and 'evidence_bundle' in ev:
            ev_clean={k:v for k,v in ev.items() if k!='evidence_bundle'}
            cands.append({k:v for k,v in c.items() if k not in ('evidence','evidence_sha256')}|dict(evidence=ev_clean))
        else:
            cands.append(c)
    cleaned['candidates']=cands
    return cleaned


def load(db,parent,verify=True,verify_engine=False):
    row=db.execute(text('SELECT j.*,t.workspace_id,t.owner_id,t.status FROM joint_runs j JOIN tasks t ON t.id=j.task_id WHERE j.task_id=:id'),dict(id=parent)).one()
    if digest(row.inputs)!=row.sha256: raise ValueError('JOINT_INPUT_INTEGRITY_FAILED')
    if verify:
        req=Input(**row.inputs['request'])
        is_rich=(req.evidence_profile=='pit_rich_v2')
        current,_=frozen(db,row.workspace_id,req,include_external_pit=not is_rich)
        if verify_engine and current['engine']!=row.inputs['engine']: raise ValueError('JOINT_ENGINE_VERSION_UNAVAILABLE')
        if is_rich:
            # NOTE: 历史补导新闻/估值快照不应使已冻结的 pit_rich_v2 运行误报源变更；
            # 冻结的 evidence_bundle 本身已受 joint_runs.sha256 与 joint_children.sha256 保护。
            if _strip_dynamic_bundles(current)!=_strip_dynamic_bundles(row.inputs):
                raise ValueError('JOINT_SOURCE_CHANGED')
        elif {k:v for k,v in current.items() if k not in ('engine','estimated_amount')}!={k:v for k,v in row.inputs.items() if k not in ('engine','estimated_amount')}:
            raise ValueError('JOINT_SOURCE_CHANGED')
    return row


def lock_parent(db,task):
    parent=db.scalar(text('SELECT parent_id FROM joint_children WHERE task_id=:id'),dict(id=task))
    if parent: db.execute(text('SELECT id FROM tasks WHERE id=:id FOR UPDATE'),dict(id=parent))
    return parent


def child_input(db,task):
    child=db.execute(text('SELECT c.*,t.owner_id,t.workspace_id FROM joint_children c JOIN tasks t ON t.id=c.task_id WHERE c.task_id=:id'),dict(id=task)).one()
    parent=load(db,child.parent_id,verify_engine=True)
    if parent.status!='queued': raise ValueError('JOINT_PARENT_STOPPED')
    if digest(child.evidence)!=child.sha256: raise ValueError('JOINT_EVIDENCE_INTEGRITY_FAILED')
    expected=next((c for c in parent.inputs['candidates'] if c['quant_rank']==child.position and c['selected']),None)
    if expected is None or expected['evidence']!=child.evidence: raise ValueError('JOINT_EVIDENCE_INTEGRITY_FAILED')
    live=parent.inputs['request'].get('mode')==live_budget.LIVE_MODE
    child_amount=str(live_budget.maximum_cost(parent.inputs['model']['max_output_tokens'],input_limit=live_budget.JOINT_INPUT_TOKENS)) if live else '0'
    child_price=live_budget.PRICE_VERSION if live else parent.inputs['price_version']
    reservation,_=budgets.reserve(db,child.workspace_id,child.owner_id,task,child.sha256,child_amount,child_price)
    db.execute(text('UPDATE joint_children SET reservation_id=:res WHERE task_id=:id'),dict(id=task,res=reservation))
    return child,parent


def settle(db,task,succeeded):
    row=db.execute(text('SELECT c.reservation_id,t.workspace_id,t.attempt,j.inputs FROM joint_children c JOIN tasks t ON t.id=c.task_id JOIN joint_runs j ON j.task_id=c.parent_id WHERE c.task_id=:id'),dict(id=task)).first()
    if row and row.reservation_id:
        actual = None
        if succeeded:
            if row.inputs.get('request', {}).get('mode') == live_budget.LIVE_MODE:
                actual = live_budget.actual_total(db, [task], row.attempt)
            else:
                actual = '0'
        budgets.finish_bounded(db,row.workspace_id,row.reservation_id,actual)


def candidate_of(parent,child):
    return next(c for c in parent.inputs['candidates'] if c['quant_rank']==child.position and c['selected'])


def record_replay(db,child,parent,output,task):
    model=parent.inputs['model']
    model_replay.record(db,child.workspace_id,'joint_evaluate',replay_key(child.sha256,model),output,
                        model=model['model'],source_task=task,user=child.owner_id)


def validate_output(evidence,result,mode=live_budget.LIVE_MODE,recording_id=None):
    """`mode` is the run's request mode; replayed results are recorded live outputs re-validated without a new call."""
    import json
    from engines.tradingagents import COMMIT
    replay=mode==live_budget.REPLAY_MODE
    live=mode in (live_budget.LIVE_MODE,live_budget.REPLAY_MODE)
    if replay and not recording_id: raise ValueError('JOINT_ENGINE_CONTRACT_FAILED')
    if result.get('commit')!=COMMIT or result.get('transport_calls')!=1 or result.get('external_calls')!=int(live): raise ValueError('JOINT_ENGINE_CONTRACT_FAILED')
    raw_answer=(result.get('answer') or '').strip()
    if live and raw_answer.startswith('```'):
        lines=raw_answer.splitlines()
        if lines and lines[0].startswith('```'): lines=lines[1:]
        if lines and lines[-1].strip().startswith('```'): lines=lines[:-1]
        raw_answer='\n'.join(lines).strip()
    try: output=json.loads(raw_answer)
    except (ValueError,KeyError,TypeError) as error: raise ValueError('JOINT_LABEL_INVALID') from error
    expected_keys={'schema_version','instrument','as_of','label','evidence_sha256','citations'}
    optional_keys=set()
    if live:
        expected_keys.add('assessment')
        optional_keys.update({'ai_stance','ai_score','confidence','key_risks'})
        assessment=output.get('assessment') if isinstance(output,dict) else None
        if not isinstance(assessment,str) or not 1<=len(assessment.strip())<=1500:
            raise ValueError('JOINT_LABEL_INVALID')
        if isinstance(output,dict) and 'ai_stance' in output and output['ai_stance'] not in ('bullish','bearish','neutral'):
            raise ValueError('JOINT_LABEL_INVALID')
        if isinstance(output,dict) and 'ai_score' in output:
            raw_ai=output['ai_score']
            if isinstance(raw_ai,bool) or not isinstance(raw_ai,(int,float)) or not math.isfinite(raw_ai) or not 0<=float(raw_ai)<=100:
                raise ValueError('JOINT_LABEL_INVALID')
        if isinstance(output,dict) and 'confidence' in output and output['confidence'] not in ('low','medium','high'):
            raise ValueError('JOINT_LABEL_INVALID')
        if isinstance(output,dict) and 'key_risks' in output:
            kr=output['key_risks']
            if not isinstance(kr,list) or len(kr)>5 or any(not isinstance(x,str) or not 1<=len(x.strip())<=200 for x in kr):
                raise ValueError('JOINT_LABEL_INVALID')
    last=evidence['bars'][-1]
    label='up_session' if last['close']>last['open'] else 'down_session' if last['close']<last['open'] else 'flat_session'
    citation=dict(snapshot_version=evidence['snapshot_version'],instrument=evidence['instrument'],date=evidence['as_of'],fields=['open','close'],evidence_sha256=digest(evidence))
    if (not isinstance(output,dict) or not expected_keys.issubset(set(output)) or not set(output).issubset(expected_keys|optional_keys)
        or output.get('schema_version')!=1
        or output.get('instrument')!=evidence['instrument'] or output.get('as_of')!=evidence['as_of']
        or output.get('label')!=label or output.get('evidence_sha256')!=digest(evidence) or output.get('citations')!=[citation]):
        raise ValueError('JOINT_LABEL_INVALID')
    is_synth = str(evidence['instrument']).startswith('SYNTH_')
    if live:
        if result.get('mode')!=live_budget.LIVE_MODE:
            raise ValueError('JOINT_ENGINE_CONTRACT_FAILED')
        if replay:
            return dict(kind='joint_evaluation',schema_version=1,evaluation=output,engine_result=result,
                        origin=live_budget.MODEL,synthetic=is_synth,external_calls=0,
                        estimated_peak_amount='0',replay_recording_id=recording_id)
        return dict(kind='joint_evaluation',schema_version=1,evaluation=output,engine_result=result,
                    origin=live_budget.MODEL,synthetic=is_synth,external_calls=1,
                    estimated_peak_amount=result['estimated_peak_amount'])
    return dict(kind='joint_evaluation',schema_version=1,evaluation=output,engine_result=result,
                origin='offline_contract_fixture',synthetic=is_synth,external_calls=0,actual_amount='0')


def reconcile(db,batch_size=100):
    # Called after recovery/settlement commits. Never lock a parent while holding
    # a child row from tasks.recover: all joint transitions use parent -> child.
    # Parents already queued for aggregation need nothing; ready ones go first so pending parents cannot starve them.
    parents=db.execute(text("SELECT t.id,t.workspace_id FROM tasks t JOIN joint_runs j ON j.task_id=t.id WHERE t.status='queued' "
                            "AND NOT EXISTS(SELECT 1 FROM outbox o WHERE o.task_id=t.id AND o.attempt=t.attempt) "
                            "ORDER BY EXISTS(SELECT 1 FROM joint_children c JOIN tasks child ON child.id=c.task_id "
                            "WHERE c.parent_id=t.id AND child.status NOT IN ('succeeded','failed','cancelled')),t.created_at "
                            "LIMIT :batch FOR UPDATE OF t SKIP LOCKED"),dict(batch=batch_size)).all()
    for p in parents:
        parent=p.id
        pending=db.execute(text(
            "SELECT c.task_id,t.status,t.attempt,EXISTS(SELECT 1 FROM outbox o WHERE o.task_id=c.task_id AND o.attempt=t.attempt) AS in_outbox "
            "FROM joint_children c JOIN tasks t ON t.id=c.task_id "
            "WHERE c.parent_id=:id AND t.status NOT IN ('succeeded','failed','cancelled') ORDER BY c.position"
        ),dict(id=parent)).all()
        if not pending:
            db.execute(text('INSERT INTO outbox(task_id,attempt) SELECT id,attempt FROM tasks WHERE id=:id ON CONFLICT(task_id,attempt) DO NOTHING'),dict(id=parent))
            continue
        policy=budgets.lock(db,p.workspace_id)
        limit=max(1,int(policy.concurrency or 1)) if policy else 1
        in_flight=int(db.scalar(text(
            "SELECT count(*) FROM tasks t "
            "WHERE t.workspace_id=:space AND t.operation IN ('research_run','joint_evaluate') "
            "AND t.status NOT IN ('succeeded','failed','cancelled') "
            "AND (t.status!='queued' OR EXISTS(SELECT 1 FROM outbox o WHERE o.task_id=t.id AND o.attempt=t.attempt))"
        ),dict(space=p.workspace_id)) or 0)
        for c in pending:
            if in_flight>=limit: break
            if c.status=='queued' and not c.in_outbox:
                db.execute(text('INSERT INTO outbox(task_id,attempt) VALUES (:id,:attempt) ON CONFLICT(task_id,attempt) DO NOTHING'),dict(id=c.task_id,attempt=c.attempt))
                in_flight+=1


def aggregate(db,parent):
    frozen_row=load(db,parent)
    children=db.execute(text('SELECT c.*,t.status,t.error_code,r.payload,r.sha256 AS result_sha256 FROM joint_children c JOIN tasks t ON t.id=c.task_id LEFT JOIN task_results r ON r.task_id=t.id WHERE c.parent_id=:id ORDER BY c.position'),dict(id=parent)).all()
    expected=sum(c['selected'] for c in frozen_row.inputs['candidates'])
    if len(children)!=expected or any(c.status not in TERMINAL for c in children): raise ValueError('JOINT_CHILDREN_PENDING')
    by_position={c.position:c for c in children}
    result=[]
    map_config=frozen_row.inputs['mapping']['config']
    mode=frozen_row.inputs['request']['mode']
    replay=mode==live_budget.REPLAY_MODE
    live=mode in (live_budget.LIVE_MODE,live_budget.REPLAY_MODE)
    external_calls=0
    for candidate in frozen_row.inputs['candidates']:
        item=dict(candidate)
        item.update(ai_status='not_selected',reason='TOP_N_LIMIT',label=None,joint_score=None,joint_rank=None,child_task_id=None,citations=[])
        if candidate['selected']:
            child=by_position[candidate['quant_rank']]
            item['child_task_id']=str(child.task_id)
            if child.status=='succeeded':
                if child.payload is None or digest(child.payload)!=child.result_sha256 or digest(child.evidence)!=child.sha256:
                    raise ValueError('JOINT_CHILD_INTEGRITY_FAILED')
                valid=validate_output(child.evidence,child.payload['engine_result'],mode,candidate.get('replay_recording_id'))
                external_calls+=valid['external_calls']
                if valid!=child.payload: raise ValueError('JOINT_CHILD_INTEGRITY_FAILED')
                label=valid['evaluation']['label']
                raw_ai_score=valid['evaluation'].get('ai_score') if live else None
                # Legacy payloads carry no ai_score; absence of score_source means label mapping.
                ai_component=Decimal(str(raw_ai_score)) if raw_ai_score is not None else Decimal(map_config[label])
                q_stance=candidate.get('quant_stance') or ('bullish' if candidate['quant_score']>=60.0 else 'bearish' if candidate['quant_score']<=40.0 else 'neutral')
                a_stance=(valid['evaluation'].get('ai_stance') if live else None) or {'up_session':'bullish','down_session':'bearish','flat_session':'neutral'}[label]
                anom_level=((candidate.get('evidence') or {}).get('evidence_bundle') or {}).get('anomaly_flags',{}).get('level') if isinstance(candidate.get('evidence'),dict) else None
                fusion=compute_fusion_score(
                    candidate['quant_score'],ai_component,map_config,
                    ai_stance=a_stance,
                    confidence=valid['evaluation'].get('confidence') if live else None,
                    anomaly_level=anom_level,
                    ai_score_value=float(raw_ai_score) if raw_ai_score is not None else None,
                )
                if (q_stance=='bullish' and a_stance=='bearish') or (q_stance=='bearish' and a_stance=='bullish'):
                    divergence='divergent'
                elif q_stance==a_stance:
                    divergence='aligned'
                else:
                    divergence='partial'
                item.update(ai_status='evaluated',reason=None,label=label,quant_stance=q_stance,ai_stance=a_stance,divergence=divergence,
                            joint_score=fusion['joint_score'],citations=valid['evaluation']['citations'])
                if fusion['fusion_mode']=='risk_gate':
                    item['fusion_mode']='risk_gate'
                    item['effective_ai_weight']=fusion['effective_ai_weight']
                    item['pre_veto_score']=fusion['pre_veto_score']
                    if fusion['risk_veto']:
                        item['risk_veto']=fusion['risk_veto']
                if live:
                    item['assessment']=valid['evaluation']['assessment']
                    if raw_ai_score is not None:
                        item['ai_score']=round(float(raw_ai_score),2)
                        item['score_source']='ai_score'
                    if 'confidence' in valid['evaluation']:
                        item['confidence']=valid['evaluation']['confidence']
                    if 'key_risks' in valid['evaluation']:
                        item['key_risks']=valid['evaluation']['key_risks']
            else: item.update(ai_status='unassessed',reason=child.error_code or ('CANCELLED' if child.status=='cancelled' else 'JOINT_CHILD_FAILED'))
        result.append(item)
    is_gate=map_config.get('fusion_mode')=='risk_gate'
    ordered=sorted(
        [c for c in result if c['ai_status']=='evaluated'],
        key=lambda c:(1 if (is_gate and c.get('risk_veto') in ('fundamental_and_ai_veto','ai_low_score_veto')) else 0,-c['joint_score'],c['quant_rank'],c['instrument']),
    )
    for rank,c in enumerate(ordered,1): c['joint_rank']=rank
    success=len(ordered)
    fusion_summary=dict(
        aligned=sum(1 for c in ordered if c.get('divergence')=='aligned'),
        divergent=sum(1 for c in ordered if c.get('divergence')=='divergent'),
        partial=sum(1 for c in ordered if c.get('divergence')=='partial'),
    )
    if is_gate:
        fusion_summary['vetoed']=sum(1 for c in ordered if c.get('risk_veto'))
    is_synth=all(str(c['instrument']).startswith('SYNTH_') for c in result)
    base_restrictions=(['SYNTHETIC_ONLY'] if is_synth else ['POINT_IN_TIME_BOUNDED'])
    req_data=frozen_row.inputs['request']
    extra_source={}
    if req_data.get('lake_research_task_id'):
        extra_source=dict(
            source_kind='lake_research',
            lake_research_task_id=req_data['lake_research_task_id'],
            lake_research_evidence=frozen_row.inputs['source'].get('lake_research_evidence'),
            universe_size=frozen_row.inputs['source'].get('universe_size',len(result)),
        )
    elif req_data.get('screen_task_id'):
        extra_source=dict(
            source_kind='screen_cross_section',
            screen_task_id=req_data['screen_task_id'],
            universe_size=frozen_row.inputs['source'].get('universe_size',len(result)),
        )
    usage_rows=[dict(task_id=str(c.task_id),usage=c.payload['engine_result'].get('usage') if c.status=='succeeded' else None,
                     node_version=c.payload['engine_result'].get('node_version') if c.status=='succeeded' else None) for c in children]
    live_actual=Decimal('0')
    if live and not replay:
        for urow in usage_rows:
            u=urow.get('usage')
            if isinstance(u,dict) and isinstance(u.get('inputTokens'),int) and isinstance(u.get('outputTokens'),int):
                live_actual+=live_budget.peak_cost(u['inputTokens'],u['outputTokens'])
    return dict(kind='joint_screen_report',schema_version=1,parent_task_id=str(parent),synthetic=is_synth,mode=mode,external_calls=external_calls,
                as_of=req_data['as_of'],prediction_id=req_data.get('prediction_id'),**extra_source,
                input_sha256=frozen_row.sha256,mapping=frozen_row.inputs['mapping'],model=frozen_row.inputs['model'],engine=frozen_row.inputs['engine'],
                candidates=result,joint_order=[c['instrument'] for c in ordered],
                counts=dict(total=len(result),selected=expected,evaluated=success,unassessed=expected-success,not_selected=len(result)-expected),
                fusion_summary=fusion_summary,
                completion='complete' if success==expected else 'partial' if success else 'unassessed',
                child_results=[dict(task_id=str(c.task_id),status=c.status,result_sha256=c.result_sha256) for c in children],
                **{('provider_usage' if live else 'fixture_usage'):usage_rows},
                price_version=frozen_row.inputs['price_version'],estimated_amount=frozen_row.inputs['estimated_amount'],
                actual_amount=str(live_actual) if live else '0',currency='CNY',
                restrictions=base_restrictions+([] if live else ['OFFLINE_CONTRACT_LABELS_NOT_LIVE_AI'])+
                             (['REPLAYED_RECORDING'] if replay else [])+
                             ['NOT_INVESTMENT_ADVICE']+(['STRICT_UNAVAILABLE'] if is_synth else []))


def read(db,space,user,parent,verify=True):
    row=db.execute(text("SELECT t.*,r.payload,r.sha256 AS result_sha256 FROM tasks t JOIN joint_runs j ON j.task_id=t.id LEFT JOIN task_results r ON r.task_id=t.id WHERE t.id=:id AND t.workspace_id=:space AND t.owner_id=:user"),dict(id=parent,space=space,user=user)).first()
    if row is None: raise ValueError('JOINT_RUN_MISSING')
    if row.payload:
        if digest(row.payload)!=row.result_sha256: raise ValueError('JOINT_RESULT_INTEGRITY_FAILED')
        if verify:
            recomputed=aggregate(db,parent)
            if row.payload.get('actual_amount') is None and recomputed.get('actual_amount') is not None:
                recomputed=dict(recomputed,actual_amount=None)
            if recomputed!=row.payload: raise ValueError('JOINT_RESULT_INTEGRITY_FAILED')
    frozen_row=load(db,parent,verify=verify)
    children=db.execute(text('SELECT t.id,t.status,t.error_code,c.position FROM joint_children c JOIN tasks t ON t.id=c.task_id WHERE c.parent_id=:id ORDER BY c.position'),dict(id=parent)).all()
    return dict(task_id=str(parent),status=row.status,error_code=row.error_code,result=row.payload,
                request=frozen_row.inputs['request'],input_sha256=frozen_row.sha256,
                can_cancel=row.status in ('queued','running'),children=[dict(task_id=str(c.id),status=c.status,reason=c.error_code,quant_rank=c.position) for c in children])


def cancel(db,space,user,parent,reason):
    row=db.execute(text('SELECT t.* FROM tasks t JOIN joint_runs j ON j.task_id=t.id WHERE t.id=:id AND t.workspace_id=:space AND t.owner_id=:user FOR UPDATE OF t'),dict(id=parent,space=space,user=user)).first()
    if row is None: raise ValueError('JOINT_RUN_MISSING')
    if row.status not in ('queued','running','cancel_requested'): raise ValueError('TASK_TERMINAL')
    for child in db.scalars(text('SELECT task_id FROM joint_children WHERE parent_id=:id ORDER BY position'),dict(id=parent)):
        tasks.cancel(db,space,user,child,reason)
    return tasks.cancel(db,space,user,parent,reason)


def draft(db,space,user,parent,key,body):
    db.execute(text('SELECT id FROM workspaces WHERE id=:space FOR UPDATE'),dict(space=space))
    report=read(db,space,user,parent)['result']
    if not report or not report['joint_order']: raise ValueError('JOINT_DRAFT_UNAVAILABLE')
    if len(set(body.instruments))!=len(body.instruments) or any(s not in report['joint_order'] for s in body.instruments): raise ValueError('JOINT_DRAFT_SELECTION_INVALID')
    fingerprint=digest(dict(parent=str(parent),instruments=body.instruments))
    previous=db.execute(text('SELECT id,input_hash FROM joint_drafts WHERE workspace_id=:space AND owner_id=:user AND idempotency_key=:key'),dict(space=space,user=user,key=key)).first()
    if previous:
        if previous.input_hash!=fingerprint: raise ValueError('IDEMPOTENCY_CONFLICT')
        return read_draft(db,space,user,previous.id),False
    identifier=str(uuid4())
    payload=dict(id=identifier,kind='joint_strategy_draft',executable=False,parent_task_id=str(parent),report_sha256=digest(report),
                 source_kind=report.get('source_kind','prediction'),
                 prediction_id=report.get('prediction_id'),
                 lake_research_task_id=report.get('lake_research_task_id'),
                 screen_task_id=report.get('screen_task_id'),
                 lake_research_evidence=report.get('lake_research_evidence'),
                 mapping=report['mapping'],as_of=report['as_of'],
                 instruments=body.instruments,candidates=[next(c for c in report['candidates'] if c['instrument']==s) for s in body.instruments],restrictions=report['restrictions'])
    db.execute(text('INSERT INTO joint_drafts(id,workspace_id,owner_id,parent_id,idempotency_key,input_hash,payload,sha256) VALUES (:id,:space,:user,:parent,:key,:input,CAST(:p AS jsonb),:hash)'),dict(id=identifier,space=space,user=user,parent=parent,key=key,input=fingerprint,p=encoded(payload),hash=digest(payload)))
    return payload,True


def read_draft(db,space,user,identifier):
    row=db.execute(text('SELECT * FROM joint_drafts WHERE id=:id AND workspace_id=:space AND owner_id=:user'),dict(id=identifier,space=space,user=user)).first()
    if row is None: raise ValueError('JOINT_DRAFT_MISSING')
    if digest(row.payload)!=row.sha256 or digest(read(db,space,user,row.parent_id)['result'])!=row.payload['report_sha256']:
        raise ValueError('JOINT_DRAFT_INTEGRITY_FAILED')
    return row.payload


def _load_lake_hfq_series(instruments: set[str], min_as_of: date, max_as_of: date) -> tuple[bool, dict[str, list[tuple[str, float]]]]:
    """Load PIT-lake HFQ close series `[min_as_of - 10d, max_as_of + 45d]` for ex-post forward return evaluation."""
    if not instruments:
        return False, {}
    try:
        import duckdb
        import pit_lake_reference
        ref = pit_lake_reference.load_manifest()
        if not ref:
            return False, {}
        first_s = date.fromisoformat(ref['first_session'])
        last_s = date.fromisoformat(ref['last_session'])
        q_start = max(first_s, min_as_of - timedelta(days=10))
        q_end = min(last_s, max_as_of + timedelta(days=45))
        if q_start > q_end:
            return False, {}
        day_glob = pit_lake_reference._day_glob()
        events_path = str(pit_lake_reference.reference_dir() / 'adj_events.parquet').replace('\\', '/')
        con = duckdb.connect()
        try:
            con.execute('CREATE TEMP TABLE sel(inst VARCHAR)')
            con.executemany('INSERT INTO sel VALUES (?)', [(s,) for s in sorted(instruments)])
            rows = con.execute(f"""
                SELECT d.instrument_id, CAST(d.date AS VARCHAR) AS date,
                       d.close * coalesce(e.hfq_factor, 1.0) AS adj_close
                FROM (
                    SELECT instrument_id, CAST(date AS DATE) AS date, close
                    FROM read_parquet('{day_glob}', union_by_name=true)
                    WHERE CAST(date AS DATE) BETWEEN DATE '{q_start}' AND DATE '{q_end}'
                      AND close > 0
                ) d
                JOIN sel ON sel.inst = d.instrument_id
                ASOF LEFT JOIN read_parquet('{events_path}') e
                  ON d.instrument_id = e.instrument_id AND d.date >= e.ex_date
                ORDER BY d.instrument_id, d.date
            """).fetchall()
        finally:
            con.close()
        series: dict[str, list[tuple[str, float]]] = {}
        for inst, d_iso, adj_c in rows:
            if adj_c is not None and adj_c > 0:
                series.setdefault(str(inst), []).append((str(d_iso)[:10], float(adj_c)))
        return True, series
    except Exception:
        return False, {}


def _forward_return(series: list[tuple[str, float]], as_of_iso: str, horizon: int) -> float | None:
    if not series:
        return None
    base_idx = None
    for idx, (d_iso, _) in enumerate(series):
        if d_iso <= as_of_iso:
            base_idx = idx
        else:
            break
    if base_idx is None:
        return None
    target_idx = base_idx + horizon
    if target_idx >= len(series):
        return None
    p0 = series[base_idx][1]
    pt = series[target_idx][1]
    if p0 <= 0 or pt <= 0:
        return None
    return round(pt / p0 - 1.0, 6)


def divergence_stats(db, space, user, mode: str = 'deepseek_live', limit: int = 30) -> dict:
    """Aggregate cross-section consensus/divergence samples and compute ex-post PIT-lake forward returns."""
    if mode not in ('deepseek_live', 'replay', 'offline_contract', 'all'):
        raise ValueError('JOINT_INVALID_MODE')
    rows = db.execute(
        text(
            "SELECT t.id, t.created_at, r.payload, r.sha256 "
            "FROM tasks t JOIN joint_runs j ON j.task_id=t.id "
            "JOIN task_results r ON r.task_id=t.id "
            "WHERE t.workspace_id=:space AND t.owner_id=:user AND t.status='succeeded' "
            "ORDER BY t.created_at DESC, t.id DESC LIMIT :limit"
        ),
        dict(space=space, user=user, limit=max(1, min(50, int(limit)))),
    ).all()

    samples: list[dict] = []
    run_ids: set[str] = set()
    as_of_dates: set[date] = set()
    real_instruments: set[str] = set()

    for r in rows:
        payload = r.payload
        if not isinstance(payload, dict) or digest(payload) != r.sha256:
            continue
        run_mode = payload.get('mode') or 'offline_contract'
        if mode != 'all' and run_mode != mode:
            continue
        as_of_iso = str(payload.get('as_of') or '')[:10]
        try:
            as_of_d = date.fromisoformat(as_of_iso)
        except ValueError:
            continue
        cands = [c for c in (payload.get('candidates') or []) if isinstance(c, dict) and c.get('ai_status') == 'evaluated']
        if not cands:
            continue
        run_ids.add(str(r.id))
        as_of_dates.add(as_of_d)
        for c in cands:
            inst = _canonical_instrument(str(c.get('instrument') or ''))
            if inst and not inst.startswith('SYNTH_'):
                real_instruments.add(inst)
            div = c.get('divergence') or 'partial'
            if div not in ('aligned', 'partial', 'divergent'):
                div = 'partial'
            samples.append(dict(
                task_id=str(r.id),
                mode=run_mode,
                as_of=as_of_iso,
                instrument=inst,
                quant_rank=c.get('quant_rank'),
                joint_rank=c.get('joint_rank'),
                quant_score=c.get('quant_score'),
                ai_score=c.get('ai_score'),
                joint_score=c.get('joint_score'),
                quant_stance=c.get('quant_stance'),
                ai_stance=c.get('ai_stance'),
                divergence=div,
                confidence=c.get('confidence'),
                risk_veto=c.get('risk_veto'),
                fwd_5d=None,
                fwd_20d=None,
                excess_5d=None,
                excess_20d=None,
            ))

    lake_available = False
    if real_instruments and as_of_dates:
        lake_available, series_map = _load_lake_hfq_series(real_instruments, min(as_of_dates), max(as_of_dates))
        if lake_available:
            for s in samples:
                ser = series_map.get(s['instrument'])
                if ser:
                    s['fwd_5d'] = _forward_return(ser, s['as_of'], 5)
                    s['fwd_20d'] = _forward_return(ser, s['as_of'], 20)

    # Deduplicate by (as_of, instrument) keeping the latest run so repeated runs do not inflate stats
    dedup_seen: set[tuple[str, str]] = set()
    dedup_samples: list[dict] = []
    for s in samples:
        key = (s['as_of'], s['instrument'])
        if key in dedup_seen:
            continue
        dedup_seen.add(key)
        dedup_samples.append(s)

    # Compute cross-sectional equal-weight baseline return per as_of date for excess return attribution
    by_day_5d: dict[str, list[float]] = {}
    by_day_20d: dict[str, list[float]] = {}
    for s in dedup_samples:
        if isinstance(s.get('fwd_5d'), (int, float)):
            by_day_5d.setdefault(s['as_of'], []).append(float(s['fwd_5d']))
        if isinstance(s.get('fwd_20d'), (int, float)):
            by_day_20d.setdefault(s['as_of'], []).append(float(s['fwd_20d']))
    bench_5d = {d: sum(vs) / len(vs) for d, vs in by_day_5d.items() if len(vs) >= 2}
    bench_20d = {d: sum(vs) / len(vs) for d, vs in by_day_20d.items() if len(vs) >= 2}
    for s in dedup_samples:
        if isinstance(s.get('fwd_5d'), (int, float)) and s['as_of'] in bench_5d:
            s['excess_5d'] = round(float(s['fwd_5d']) - bench_5d[s['as_of']], 6)
        if isinstance(s.get('fwd_20d'), (int, float)) and s['as_of'] in bench_20d:
            s['excess_20d'] = round(float(s['fwd_20d']) - bench_20d[s['as_of']], 6)

    def _avg(vals: list[float]) -> float | None:
        return round(sum(vals) / len(vals), 6) if vals else None

    def _win(vals: list[float]) -> float | None:
        return round(sum(1 for v in vals if v > 0) / len(vals), 4) if vals else None

    def _summarize(bucket: list[dict], key: str) -> dict:
        q_scores = [float(x['quant_score']) for x in bucket if isinstance(x.get('quant_score'), (int, float))]
        a_scores = [float(x['ai_score']) for x in bucket if isinstance(x.get('ai_score'), (int, float))]
        j_scores = [float(x['joint_score']) for x in bucket if isinstance(x.get('joint_score'), (int, float))]
        r5 = [float(x['fwd_5d']) for x in bucket if isinstance(x.get('fwd_5d'), (int, float))]
        r20 = [float(x['fwd_20d']) for x in bucket if isinstance(x.get('fwd_20d'), (int, float))]
        e5 = [float(x['excess_5d']) for x in bucket if isinstance(x.get('excess_5d'), (int, float))]
        e20 = [float(x['excess_20d']) for x in bucket if isinstance(x.get('excess_20d'), (int, float))]
        return dict(
            group=key,
            count=len(bucket),
            avg_quant_score=_avg(q_scores),
            avg_ai_score=_avg(a_scores),
            avg_joint_score=_avg(j_scores),
            eval_5d_count=len(r5),
            avg_fwd_5d=_avg(r5),
            avg_excess_5d=_avg(e5),
            win_rate_5d=_win(r5),
            eval_20d_count=len(r20),
            avg_fwd_20d=_avg(r20),
            avg_excess_20d=_avg(e20),
            win_rate_20d=_win(r20),
        )

    groups = [
        _summarize([s for s in dedup_samples if s['divergence'] == k], k)
        for k in ('aligned', 'partial', 'divergent')
    ]
    overall = _summarize(dedup_samples, 'overall')

    # Compare ex-post performance of top-3 by quant_rank vs top-3 by joint_rank, plus true promotion/eviction deltas
    q_top = [s for s in dedup_samples if isinstance(s.get('quant_rank'), int) and s['quant_rank'] <= 3]
    j_top = [s for s in dedup_samples if isinstance(s.get('joint_rank'), int) and s['joint_rank'] <= 3]
    promoted = [
        s for s in dedup_samples
        if isinstance(s.get('quant_rank'), int) and s['quant_rank'] > 3
        and isinstance(s.get('joint_rank'), int) and s['joint_rank'] <= 3
    ]
    demoted = [
        s for s in dedup_samples
        if isinstance(s.get('quant_rank'), int) and s['quant_rank'] <= 3
        and (not isinstance(s.get('joint_rank'), int) or s['joint_rank'] > 3)
    ]
    vetoed = [s for s in dedup_samples if s.get('risk_veto')]
    non_vetoed = [s for s in dedup_samples if not s.get('risk_veto')]
    rank_comparison = dict(
        quant_top3=_summarize(q_top, 'quant_top3'),
        joint_top3=_summarize(j_top, 'joint_top3'),
        ai_promoted=_summarize(promoted, 'ai_promoted'),
        ai_demoted=_summarize(demoted, 'ai_demoted'),
    )
    veto_comparison = dict(
        vetoed=_summarize(vetoed, 'vetoed'),
        passed=_summarize(non_vetoed, 'passed'),
    )

    return dict(
        mode=mode,
        runs_count=len(run_ids),
        as_of_dates=sorted({d.isoformat() for d in as_of_dates}),
        sample_count=len(dedup_samples),
        raw_sample_count=len(samples),
        lake_available=lake_available,
        groups=groups,
        overall=overall,
        rank_comparison=rank_comparison,
        veto_comparison=veto_comparison,
        samples=dedup_samples[:120],
        methodology='ex_post_pit_lake_hfq_close_dedup_excess_vs_cross_section_equal_weight',
    )

