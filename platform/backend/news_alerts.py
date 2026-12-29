"""Synthetic and public news, frozen rule observations and independent in-app delivery."""
from collections import Counter
from copy import deepcopy
from datetime import datetime,timezone,timedelta
from decimal import Decimal as D
from uuid import UUID,uuid4,uuid5
from typing import Literal
import re
from pydantic import BaseModel,Field,field_validator,model_validator
from sqlalchemy import text
from strategy_versions import digest,encoded
import paper,tasks

UTC=timezone.utc
TZ=timezone(timedelta(hours=8))
LABELS=('positive','negative','mixed','neutral','unassessed')
WORDS={'positive':['approved','expansion'],'negative':['cancelled','delay']}
ALGORITHM='synthetic-keywords-v1'
CN_WORDS={'positive':['增长','预增','扭亏','中标','获批','回购','增持','分红','签署','突破','上调','创新高'],
          'negative':['下滑','预亏','亏损','减持','处罚','立案','诉讼','违规','下调','终止','风险提示','退市','冻结','质押']}
CN_V1_ALGORITHM='cn-keywords-v1'
CN_V2_ALGORITHM='cn-finance-v2'
CN_ALGORITHM='cn-finance-v3'
CN_LEXICON_VERSIONS={CN_V2_ALGORITHM:'v2',CN_ALGORITHM:'v3'}
INDEX_BACKFILL_LIMIT=500
PUBLIC_ORIGIN='public_scraped'
PUBLIC_RESTRICTIONS=['scraped_public_unlicensed','personal_only','summary_link_only']
FOCUS_CODES_LIMIT=50
RULE_ALGORITHM='paper-observation-threshold-v1'


def aware(value):
    value=datetime.fromisoformat(value) if isinstance(value,str) else value
    if value.tzinfo is None or value.utcoffset() is None: raise ValueError('NEWS_AS_OF_INVALID')
    return value


def fixtures(version):
    alpha=dict(title={'zh':'合成样例：扩建获批','en':'Synthetic expansion approved'},summary={'zh':'虚构证券SYNTH_0的合成扩建样例，无真实事件。','en':'Synthetic expansion for SYNTH_0; not a real event.'},body={'zh':'这是合成资讯正文。','en':'This is a synthetic fixture body.'},rights='synthetic_full',instruments=['SYNTH_0'])
    beta=dict(title={'zh':'合成样例：项目延期','en':'Synthetic project delay'},summary={'zh':'虚构证券SYNTH_1的合成延期摘要。','en':'A synthetic delay summary for SYNTH_1.'},body=None,rights='summary_link_only',instruments=['SYNTH_1'])
    gamma=dict(title={'zh':'合成样例：常规记录','en':'Synthetic routine record'},summary={'zh':'未包含字典关键词的样例。','en':'A routine synthetic fixture.'},body=None,rights='summary_link_only',instruments=['SYNTH_0'])
    def row(content,source,path,published,available):
        return dict(content=deepcopy(content),source=dict(source_id=source,canonical_uri='synthetic://'+source+'/'+path,published_at=published,available_at=available))
    rows=[row(alpha,'publisher-a','alpha','2024-01-02T09:00:00+08:00','2024-01-02T09:05:00+08:00'),
          row(alpha,'publisher-b','syndicated-alpha','2024-01-03T09:00:00+08:00','2024-01-03T10:00:00+08:00'),
          row(beta,'publisher-a','beta','2024-01-02T12:00:00+08:00','2024-01-02T13:00:00+08:00'),
          row(gamma,'publisher-a','gamma','2024-01-04T09:00:00+08:00','2024-01-04T09:30:00+08:00')]
    if version=='synthetic-news-v2':
        changed=deepcopy(alpha);changed['title']={'zh':'合成修订：扩建获批但延期','en':'Synthetic expansion approved with delay'}
        rows.append(row(changed,'publisher-a','alpha','2024-01-03T14:00:00+08:00','2024-01-03T14:05:00+08:00'))
    return rows


def annotate_cn_v1(content):
    text_value=' '.join((content['title']['zh'],content['summary']['zh']))
    counts={term:text_value.count(term) for words in CN_WORDS.values() for term in words}
    positive={t for t in CN_WORDS['positive'] if counts[t]};negative={t for t in CN_WORDS['negative'] if counts[t]}
    label='mixed' if positive and negative else 'positive' if positive else 'negative' if negative else 'unassessed'
    return dict(algorithm=CN_V1_ALGORITHM,dictionary_sha256=digest(CN_WORDS),label=label,matched_terms=sorted(positive|negative),
                coverage=dict(matched_occurrences=sum(counts.values()),token_count=len(text_value)),
                synthetic=False,external_calls=0,not_live_sentiment=True)


def annotate_cn(content,algorithm=CN_ALGORITHM):
    import news_events
    title,summary=content['title']['zh'],content['summary']['zh'];version=CN_LEXICON_VERSIONS[algorithm]
    r=news_events.analyze(title,summary,content.get('provider') or '',version=version,linked=bool(content.get('instruments')))
    return dict(algorithm=algorithm,dictionary_sha256=news_events.lexicon_sha256(version),label=r['label'],score=r['score'],
                event_type=r['event_type'],impact_level=r['impact_level'],matched_terms=r['sentiment_terms'],
                negated_terms=r['negated_terms'],event_terms=r['event_terms'],
                coverage=dict(matched_occurrences=r['occurrences'],token_count=len(' '.join((title,summary)))),
                synthetic=False,external_calls=0,not_live_sentiment=True)


def annotate(content,algorithm=None):
    """Annotate new content with the current algorithm; pass a stored algorithm to re-derive it for verification."""
    if content.get('origin')==PUBLIC_ORIGIN:
        if algorithm==CN_V1_ALGORITHM: return annotate_cn_v1(content)
        return annotate_cn(content,algorithm if algorithm in CN_LEXICON_VERSIONS else CN_ALGORITHM)
    text_value=' '.join((content['title']['en'],content['summary']['en'],(content['body'] or {}).get('en','')))
    tokens=re.findall('[a-z]+',text_value.lower())
    positive=set(tokens)&set(WORDS['positive']);negative=set(tokens)&set(WORDS['negative'])
    label='mixed' if positive and negative else 'positive' if positive else 'negative' if negative else 'unassessed'
    return dict(algorithm=ALGORITHM,dictionary_sha256=digest(WORDS),label=label,matched_terms=sorted(positive|negative),
                coverage=dict(matched_occurrences=sum(t in positive|negative for t in tokens),token_count=len(tokens)),
                synthetic=True,external_calls=0,not_live_sentiment=True)


class Import(BaseModel,extra='forbid'):
    source:Literal['fixture','cninfo','eastmoney','cls','wallstreetcn','watchlist_cninfo']='fixture'
    fixture_version:Literal['synthetic-news-v1','synthetic-news-v2']='synthetic-news-v1'
    code:str|None=Field(default=None,pattern=r'^\d{6}\.(SH|SZ)$')
    limit:int=Field(default=20,ge=1,le=50,strict=True)
    only_a_share:bool=False
    codes:list[str]|None=Field(default=None,min_length=1,max_length=FOCUS_CODES_LIMIT)
    since:datetime|None=None

    @model_validator(mode='after')
    def valid(self):
        if (self.source in ('cninfo','eastmoney'))!=(self.code is not None): raise ValueError('code')
        if (self.codes is None)!=(self.since is None): raise ValueError('codes')
        if self.codes is not None:
            if self.source!='watchlist_cninfo' or len(set(self.codes))!=len(self.codes) or any(not re.fullmatch(r'\d{6}\.(SH|SZ)',c) for c in self.codes): raise ValueError('codes')
            if self.since.tzinfo is None or self.since.utcoffset() is None: raise ValueError('since')
        return self


ACCOUNT_LEVEL_KINDS=('cash_available','account_drawdown','daily_loss')
RISK_METRIC_KINDS=('account_drawdown','daily_loss')


class RuleConfig(BaseModel,extra='forbid'):
    kind:Literal['price_close','position_weight','cash_available','account_drawdown','daily_loss','news_label']
    instrument:str|None=Field(default=None,pattern=r'^(SYNTH_[0-3]|CN:(SH|SZ|BJ):\d{6})$')
    comparator:Literal['gte','lte']='gte'
    threshold:D=Field(ge=0,le=10000000,decimal_places=6,allow_inf_nan=False)
    label:Literal['positive','negative','mixed','neutral','unassessed']|None=None
    lookback_days:int|None=Field(default=None,ge=1,le=30,strict=True)

    @model_validator(mode='after')
    def valid(self):
        if (self.kind in ACCOUNT_LEVEL_KINDS)!=(self.instrument is None): raise ValueError('instrument')
        if self.kind=='news_label':
            if self.label is None or self.lookback_days is None or self.comparator!='gte' or not 1<=self.threshold<=20 or self.threshold!=self.threshold.to_integral_value(): raise ValueError('news threshold')
        elif self.label is not None or self.lookback_days is not None: raise ValueError('news fields')
        if self.kind in ('position_weight','account_drawdown','daily_loss') and self.threshold>1: raise ValueError('ratio')
        if self.kind=='price_close' and self.threshold<=0: raise ValueError('price')
        return self


class NewRule(RuleConfig):
    name:str=Field(min_length=1,max_length=80)
    account_id:UUID
    _name=field_validator('name')(paper.Rule.clean.__func__)


class Version(RuleConfig):
    parent_version_id:UUID


class Control(BaseModel,extra='forbid'):
    enabled:bool=Field(strict=True)
    mute_minutes:int=Field(ge=0,le=1440,strict=True)
    expected_revision:int=Field(ge=1,strict=True)


class Evaluation(BaseModel,extra='forbid'):
    account_id:UUID
    rule_version_ids:list[UUID]=Field(min_length=1,max_length=10)
    expected_session:int=Field(ge=0,le=5000,strict=True)
    expected_ledger_sha256:str=Field(pattern='^[0-9a-f]{64}$')

    @field_validator('rule_version_ids')
    @classmethod
    def unique(cls,value):
        if len(set(value))!=len(value): raise ValueError('duplicate rules')
        return value


class Retry(BaseModel,extra='forbid'):
    expected_generation:int=Field(ge=1,le=2,strict=True)


def lock(db,space): db.execute(text('SELECT id FROM workspaces WHERE id=:s FOR UPDATE'),dict(s=space))


def submit_task(db,space,user,key,operation,inputs):
    fingerprint=digest(inputs)
    old=db.execute(text('SELECT id,input_hash FROM tasks WHERE workspace_id=:s AND owner_id=:u AND operation=:op AND idempotency_key=:k'),dict(s=space,u=user,op=operation,k=key)).first()
    if old:
        if old.input_hash!=fingerprint: raise ValueError('IDEMPOTENCY_CONFLICT')
        return str(old.id),False
    identifier=db.scalar(text('INSERT INTO tasks(workspace_id,owner_id,operation,input_hash,idempotency_key) VALUES (:s,:u,:op,:h,:k) RETURNING id'),dict(s=space,u=user,op=operation,h=fingerprint,k=key))
    tasks.enqueue(db,identifier,1)
    return str(identifier),True


def submit_import(db,space,user,key,body):
    lock(db,space)
    if body.source=='fixture': inputs=dict(fixture_version=body.fixture_version,rows=fixtures(body.fixture_version),synthetic=True,external_calls=0)
    else:
        inputs=dict(source=body.source,code=body.code,limit=body.limit,synthetic=False,external_calls=1,restrictions=PUBLIC_RESTRICTIONS)
        if body.only_a_share:
            inputs['only_a_share']=True
        if body.codes is not None:
            inputs.update(codes=body.codes,since=body.since.astimezone(UTC).isoformat(),external_calls=len(body.codes))
    identifier,created=submit_task(db,space,user,key,'news_import',inputs)
    if created: db.execute(text('INSERT INTO news_imports VALUES (:id,CAST(:i AS jsonb),:h)'),dict(id=identifier,i=encoded(inputs),h=digest(inputs)))
    return identifier,created


def source_record(row,item_sha):
    p=row.payload
    if digest(p)!=row.sha256 or p['item_sha256']!=item_sha or p['source_id']!=row.source_id or p['canonical_uri']!=row.canonical_uri or aware(p['published_at'])>aware(p['available_at']): raise ValueError('NEWS_SOURCE_INTEGRITY')
    return dict(id=str(row.id),sha256=row.sha256,**p)


def item(db,space,user,identifier,as_of=None,source_ids=None):
    cutoff=aware(as_of or datetime.now(UTC))
    row=db.execute(text('SELECT * FROM news_items WHERE id=:id AND workspace_id=:s AND owner_id=:u'),dict(id=identifier,s=space,u=user)).first()
    if not row: raise ValueError('NEWS_ITEM_MISSING')
    if digest(row.content)!=row.sha256 or digest(row.annotation)!=row.annotation_sha256 or annotate(row.content,row.annotation.get('algorithm'))!=row.annotation: raise ValueError('NEWS_ITEM_INTEGRITY')
    if row.content['rights']=='summary_link_only' and row.content['body'] is not None: raise ValueError('NEWS_RETENTION_INVALID')
    sources=[]
    for r in db.execute(text('SELECT * FROM news_sources WHERE item_id=:id ORDER BY id'),dict(id=identifier)):
        p=source_record(r,row.sha256)
        if aware(p['available_at'])<=cutoff and (source_ids is None or str(r.id) in source_ids): sources.append(p)
    if not sources or source_ids is not None and {p['id'] for p in sources}!=set(source_ids): raise ValueError('NEWS_ITEM_MISSING')
    return dict(id=str(row.id),content=row.content,sha256=row.sha256,annotation=row.annotation,annotation_sha256=row.annotation_sha256,
                sources=sorted(sources,key=lambda p:(aware(p['available_at']),p['id'])),as_of=cutoff.isoformat())


def derived(content,annotation):
    """Event type, impact and score for the query index; v2 annotations carry them, older ones are re-derived."""
    if 'event_type' in annotation: return annotation['event_type'],annotation['impact_level'],annotation['score']
    import news_events
    title=content['title'].get('zh') or content['title'].get('en') or ''
    summary=content['summary'].get('zh') or content['summary'].get('en') or ''
    r=news_events.analyze(title,summary,content.get('provider') or '',linked=bool(content.get('instruments')))
    return r['event_type'],r['impact_level'],r['score']


def index_item(db,identifier,content,annotation):
    event,impact,score=derived(content,annotation)
    db.execute(text("""UPDATE news_items i SET
        instruments=ARRAY(SELECT jsonb_array_elements_text(i.content->'instruments')),label=i.annotation->>'label',
        provider=coalesce(i.content->>'provider',(SELECT s.source_id FROM news_sources s WHERE s.item_id=i.id ORDER BY (s.payload->>'available_at')::timestamptz,s.id LIMIT 1)),
        first_available_at=(SELECT min((s.payload->>'available_at')::timestamptz) FROM news_sources s WHERE s.item_id=i.id),
        first_published_at=(SELECT min((s.payload->>'published_at')::timestamptz) FROM news_sources s WHERE s.item_id=i.id),
        event_type=:event,impact_level=:impact,sentiment_score=:score WHERE i.id=:id"""),dict(id=identifier,event=event,impact=impact,score=score))


def ensure_index(db,space,user):
    """Fill index columns for rows written before migration 065 (bounded per call)."""
    for row in db.execute(text('SELECT id,content,annotation FROM news_items WHERE workspace_id=:s AND owner_id=:u AND (event_type IS NULL OR first_available_at IS NULL) LIMIT :n'),dict(s=space,u=user,n=INDEX_BACKFILL_LIMIT)):
        index_item(db,row.id,row.content,row.annotation)


def referenced_items(db):
    """Items frozen into alert evaluation inputs; their annotation is part of that evidence and must stay as stored."""
    return {r[0] for r in db.execute(text("SELECT DISTINCT n->>'id' FROM alert_evaluations e,jsonb_array_elements(e.inputs->'news') n"))}


def reannotate_public(db,apply=False,limit=None):
    """Re-label verified public items with the current algorithm, skipping items referenced by alert evaluations."""
    keep=referenced_items(db);stats=dict(scanned=0,upgraded=0,referenced=0,integrity_failed=0);changes=Counter()
    rows=db.execute(text("""SELECT id,content,sha256,annotation,annotation_sha256 FROM news_items
        WHERE content->>'origin'=:origin AND annotation->>'algorithm'<>:algorithm ORDER BY id LIMIT :n"""),
        dict(origin=PUBLIC_ORIGIN,algorithm=CN_ALGORITHM,n=limit)).all()
    for row in rows:
        stats['scanned']+=1
        if str(row.id) in keep: stats['referenced']+=1;continue
        if digest(row.content)!=row.sha256 or digest(row.annotation)!=row.annotation_sha256 or annotate(row.content,row.annotation.get('algorithm'))!=row.annotation:
            stats['integrity_failed']+=1;continue
        fresh=annotate(row.content);changes[(row.annotation['label'],fresh['label'])]+=1;stats['upgraded']+=1
        if apply:
            db.execute(text('UPDATE news_items SET annotation=CAST(:a AS jsonb),annotation_sha256=:h WHERE id=:id'),dict(a=encoded(fresh),h=digest(fresh),id=row.id))
            index_item(db,row.id,row.content,fresh)
    return dict(stats,algorithm=CN_ALGORITHM,applied=apply,label_changes=[dict(before=a,after=b,count=n) for (a,b),n in sorted(changes.items())])


def news(db,space,user,as_of=None,instrument=None,label=None,before=None,limit=20,*,source=None,event_type=None,impact=None,query=None,since=None,public_only=False):
    """Visible items, newest first by first availability, keyset-paged by item id."""
    cutoff=aware(as_of or datetime.now(UTC));ensure_index(db,space,user)
    where=['workspace_id=:s','owner_id=:u','first_available_at<=:cutoff'];params=dict(s=space,u=user,cutoff=cutoff,limit=limit)
    if before:
        anchor=db.scalar(text('SELECT first_available_at FROM news_items WHERE id=:id AND workspace_id=:s AND owner_id=:u'),dict(id=before,s=space,u=user))
        if anchor is None: raise ValueError('NEWS_CURSOR_MISSING')
        where.append('(first_available_at,id)<(:anchor,:before)');params.update(anchor=anchor,before=before)
    if instrument: where.append('instruments @> ARRAY[CAST(:instrument AS text)]');params['instrument']=instrument
    if label: where.append('label=:label');params['label']=label
    if source: where.append('EXISTS (SELECT 1 FROM news_sources ns WHERE ns.item_id=news_items.id AND ns.source_id=:source)');params['source']=source
    if event_type: where.append('event_type=:event_type');params['event_type']=event_type
    if impact: where.append('impact_level=:impact');params['impact']=impact
    if since: where.append('first_available_at>=:since');params['since']=aware(since)
    if public_only: where.append("content->>'origin'=:origin");params['origin']=PUBLIC_ORIGIN
    if query:
        where.append("(content->'title'->>'zh' ILIKE :query ESCAPE '\\' OR content->'summary'->>'zh' ILIKE :query ESCAPE '\\')")
        params['query']='%'+re.sub(r'([\\%_])',r'\\\1',query)+'%'
    visible=[]
    for identifier in db.scalars(text(f"SELECT id FROM news_items WHERE {' AND '.join(where)} ORDER BY first_available_at DESC,id DESC LIMIT :limit"),params):
        try: visible.append(item(db,space,user,identifier,cutoff))
        except ValueError as error:
            if str(error)!='NEWS_ITEM_MISSING': raise
    return dict(items=visible,next_cursor=visible[-1]['id'] if len(visible)==limit else None,as_of=cutoff.isoformat(),
                synthetic=all(v['content'].get('origin')!=PUBLIC_ORIGIN for v in visible))


def topics(db,space,user,as_of=None,days=None):
    """Per-instrument coverage, sentiment balance and heat (last 24h against the prior 20-day daily average)."""
    import news_events,news_entity_linker
    cutoff=aware(as_of or datetime.now(UTC));ensure_index(db,space,user)
    window="(CAST(:days AS integer) IS NULL OR first_available_at>CAST(:cutoff AS timestamptz)-make_interval(days=>CAST(:days AS integer)))"
    params=dict(s=space,u=user,cutoff=cutoff,days=days)
    base=f"FROM news_items WHERE workspace_id=:s AND owner_id=:u AND first_available_at<=:cutoff"
    rows=db.execute(text(f"""SELECT inst,
        count(*) FILTER (WHERE {window}) AS total,
        count(*) FILTER (WHERE {window} AND label='positive') AS positive,
        count(*) FILTER (WHERE {window} AND label='negative') AS negative,
        count(*) FILTER (WHERE {window} AND label='mixed') AS mixed,
        count(*) FILTER (WHERE {window} AND label='neutral') AS neutral,
        count(*) FILTER (WHERE {window} AND label='unassessed') AS unassessed,
        count(*) FILTER (WHERE {window} AND impact_level='high') AS high_impact,
        count(*) FILTER (WHERE first_available_at>CAST(:cutoff AS timestamptz)-interval '1 day') AS last_24h,
        count(*) FILTER (WHERE first_available_at<=CAST(:cutoff AS timestamptz)-interval '1 day' AND first_available_at>CAST(:cutoff AS timestamptz)-interval '21 days') AS prior_20d,
        max(first_available_at) FILTER (WHERE {window}) AS latest_at
        {base.replace('FROM news_items','FROM news_items, unnest(instruments) AS inst')}
        GROUP BY inst HAVING count(*) FILTER (WHERE {window})>0 ORDER BY total DESC,inst LIMIT 300"""),params).mappings().all()
    names=news_entity_linker.instrument_names([r['inst'] for r in rows],db=db,workspace_id=space)
    items=[]
    for r in rows:
        baseline=r['prior_20d']/20
        items.append(dict(instrument=r['inst'],name=names.get(r['inst']),total=r['total'],positive=r['positive'],negative=r['negative'],
                          mixed=r['mixed'],neutral=r['neutral'],unassessed=r['unassessed'],high_impact=r['high_impact'],
                          last_24h=r['last_24h'],heat=round(r['last_24h']/baseline,2) if baseline else None,
                          sentiment_index=round(100*(r['positive']-r['negative'])/r['total']) if r['total'] else 0,
                          latest_at=r['latest_at'].isoformat() if r['latest_at'] else None))
    events=db.execute(text(f"SELECT coalesce(event_type,'general') AS kind,count(*) AS n,count(*) FILTER (WHERE impact_level='high') AS high {base} AND {window} GROUP BY 1 ORDER BY 2 DESC"),params).all()
    labels=dict(db.execute(text(f"SELECT coalesce(label,'unassessed'),count(*) {base} AND {window} GROUP BY 1"),params).all())
    public=db.scalar(text(f"SELECT count(*) {base} AND {window} AND content->>'origin'=:origin"),dict(params,origin=PUBLIC_ORIGIN))
    summary=dict(by_event=[dict(event_type=e.kind,label_zh=news_events.EVENT_LABELS_ZH.get(e.kind,e.kind),label_en=news_events.EVENT_LABELS_EN.get(e.kind,e.kind),count=e.n) for e in events],
                 by_sentiment=labels,high_impact_count=sum(e.high for e in events))
    return dict(items=items,as_of=cutoff.isoformat(),days=days,synthetic=not public,event_summary=summary)


def public_rows(source,code,limit,retrieved,fetch=None,*,db=None,workspace_id=None,owner_id=None,only_a_share=False,catalog=None,
                codes=None,since=None,stats=None):
    """Fetch a bounded public page and shape it like fixture rows (summary and link only).

    Automatically links mentioned A-share stocks (`instruments`) from title/summary using
    the local instruments catalog, supports `only_a_share` noise filtering on broad
    telegraph streams, and supports `watchlist_cninfo` batch announcement sync for focus stocks.
    With frozen `codes` and `since` (scheduled sync) every stock is read from `since` onwards with
    up to `limit` announcements each; otherwise the latest few per current focus stock are sampled.
    """
    import news_entity_linker

    live=fetch is None
    if source=='watchlist_cninfo':
        import public_news
        if codes is not None:
            focus_codes,per_stock=list(codes),limit
        else:
            focus_codes=news_entity_linker.collect_focus_codes(db,workspace_id,owner_id,max_codes=15) if db is not None else []
            per_stock=max(1,min(3,limit))
        if not focus_codes:
            return []
        if fetch is not None: batch_fetcher=lambda c,lim: fetch('cninfo',c,lim)
        elif since is not None: batch_fetcher=lambda c,lim: public_news.cninfo(c,lim,since=since)
        else: batch_fetcher=None
        batch=public_news.cninfo_announcements_batch(focus_codes,limit_per_stock=per_stock,fetcher=batch_fetcher)
        if batch['errors'] and len(batch['errors'])==len(focus_codes):
            first=batch['errors'][0]['error']
            raise ValueError(first if first.startswith('NEWS_') else 'NEWS_FETCH_FAILED')
        if stats is not None: stats.update(codes=len(focus_codes),failed_codes=[e['code'] for e in batch['errors']])
        raw_items=batch['items'] if codes is not None else batch['items'][:limit]
    else:
        if fetch is None:
            import public_news
            fetch=public_news.fetch
        raw_items=fetch(source,code,limit)

    cat=catalog if catalog is not None else news_entity_linker.get_catalog(db=db,workspace_id=workspace_id,allow_remote=live)
    rows=[]
    for raw in raw_items:
        raw_published=aware(raw['published_at'])
        # CNINFO evening disclosures carry next-day announcement dates (00:00:00+08:00);
        # once retrieved from the public site, the announcement is already public as of `retrieved`.
        eff_source=raw.get('source_id') or ('cninfo' if source=='watchlist_cninfo' else source)
        date_only=eff_source=='cninfo' and (raw_published.hour,raw_published.minute,raw_published.second)==(0,0,0)
        published=min(raw_published,retrieved)
        available=raw_published.replace(hour=23,minute=59,second=59) if date_only else raw_published
        available=max(published,min(available,retrieved))
        summary=raw.get('summary') or ''
        linked=news_entity_linker.extract_instruments(
            raw.get('title') or '',
            summary,
            existing=raw.get('instruments') or [],
            catalog=cat,
        )
        if only_a_share and source in ('cls','wallstreetcn') and not linked:
            continue
        content=dict(title={'zh':raw['title'],'en':raw['title']},summary={'zh':summary,'en':summary},body=None,
                     rights='summary_link_only',instruments=linked,origin=PUBLIC_ORIGIN,language='zh',provider=eff_source)
        rows.append(dict(content=content,source=dict(source_id=eff_source,canonical_uri=raw['url'],
                                                     published_at=published.isoformat(),available_at=available.isoformat())))
    return rows


def known_link(db,space,user,source):
    """An item already holding this exact public link (it may have been merged from another wire)."""
    row=db.execute(text('SELECT i.id,i.sha256,i.content FROM news_sources ns JOIN news_items i ON i.id=ns.item_id WHERE i.workspace_id=:s AND i.owner_id=:u AND ns.source_id=:src AND ns.canonical_uri=:uri LIMIT 1'),
                   dict(s=space,u=user,src=source['source_id'],uri=source['canonical_uri'])).first()
    return (row.id,row.sha256,row.content) if row else None


def extend_summary(db,space,user,existing,content):
    """Complete an item whose stored summary was cut short by an earlier import, when the source repeats the full text.

    Only unreferenced items are rewritten; the item hash and every source payload that cites it move together.
    """
    identifier,fingerprint,stored=existing
    old=(stored.get('summary') or {}).get('zh') or '';new=(content.get('summary') or {}).get('zh') or ''
    if stored.get('origin')!=PUBLIC_ORIGIN or not old or len(new)<=len(old) or not new.startswith(old): return existing
    if str(identifier) in referenced_items(db): return existing
    fresh=dict(stored,summary=dict(stored['summary'],zh=new,en=new if stored['summary'].get('en')==old else stored['summary'].get('en')))
    fresh['instruments']=list(dict.fromkeys([*(stored.get('instruments') or []),*(content.get('instruments') or [])]))
    annotation=annotate(fresh);digest_new=digest(fresh)
    if db.scalar(text('SELECT 1 FROM news_items WHERE workspace_id=:s AND owner_id=:u AND sha256=:h'),dict(s=space,u=user,h=digest_new)): return existing
    db.execute(text('UPDATE news_items SET content=CAST(:c AS jsonb),sha256=:h,annotation=CAST(:a AS jsonb),annotation_sha256=:ah WHERE id=:id'),
               dict(c=encoded(fresh),h=digest_new,a=encoded(annotation),ah=digest(annotation),id=identifier))
    for r in db.execute(text('SELECT id,payload FROM news_sources WHERE item_id=:id'),dict(id=identifier)).all():
        payload=dict(r.payload,item_sha256=digest_new)
        db.execute(text('UPDATE news_sources SET payload=CAST(:p AS jsonb),sha256=:h WHERE id=:id'),dict(p=encoded(payload),h=digest(payload),id=r.id))
    return identifier,digest_new,fresh


def near_duplicate(db,space,user,content,source):
    """The same event wired by another public source within the dedup window; announcements are never merged."""
    import news_dedup
    if source['source_id']=='cninfo': return None
    moment=aware(source['available_at'])
    rows=db.execute(text("""SELECT i.id,i.sha256,i.content FROM news_items i
        WHERE i.workspace_id=:s AND i.owner_id=:u AND i.content->>'origin'=:origin
          AND i.first_available_at BETWEEN :lo AND :hi
          AND NOT EXISTS (SELECT 1 FROM news_sources ns WHERE ns.item_id=i.id AND ns.source_id IN (:src,'cninfo'))
        ORDER BY i.first_available_at DESC LIMIT :n"""),
        dict(s=space,u=user,origin=PUBLIC_ORIGIN,lo=moment-news_dedup.WINDOW,hi=moment+news_dedup.WINDOW,src=source['source_id'],n=news_dedup.CANDIDATE_LIMIT)).all()
    match,_=news_dedup.best_match(content['title']['zh'],[(row.id,row.content['title']['zh']) for row in rows])
    row=next((row for row in rows if row.id==match),None)
    return (row.id,row.sha256,row.content) if row else None


def import_request(db,task):
    r=db.execute(text('SELECT i.*,t.workspace_id,t.owner_id,t.input_hash,t.created_at FROM news_imports i JOIN tasks t ON t.id=i.task_id WHERE i.task_id=:id'),dict(id=task)).one()
    public=r.inputs.get('source') not in (None,'fixture')
    if digest(r.inputs)!=r.sha256 or r.sha256!=r.input_hash or not public and r.inputs['rows']!=fixtures(r.inputs['fixture_version']): raise ValueError('NEWS_IMPORT_INTEGRITY')
    return r,public


def fetch_rows(db,task,fetch=None):
    """Network phase of a public import, kept outside the result transaction; None for fixtures."""
    r,public=import_request(db,task)
    if not public: return None
    retrieved=datetime.now(UTC);stats={}
    try:
        rows=public_rows(
            r.inputs['source'],r.inputs['code'],r.inputs['limit'],retrieved,fetch,
            db=db,workspace_id=r.workspace_id,owner_id=r.owner_id,
            only_a_share=bool(r.inputs.get('only_a_share',False)),
            codes=r.inputs.get('codes'),since=aware(r.inputs['since']) if r.inputs.get('since') else None,stats=stats,
        )
    except ValueError as error: raise ValueError(str(error) if str(error).startswith('NEWS_') else 'NEWS_FETCH_FAILED') from None
    return dict(rows=rows,retrieved=retrieved,stats=stats)


def import_news(db,task,fetch=None,fetched=None):
    r,public=import_request(db,task)
    if public:
        fetched=fetched or fetch_rows(db,task,fetch)
        rows,retrieved,stats=fetched['rows'],fetched['retrieved'],fetched['stats']
    else: rows=r.inputs['rows']
    lock(db,r.workspace_id)
    added=added_sources=linked_items=merged=0;members=[];high_impact_new=[]
    for entry in rows:
        content=entry['content'];annotation=annotate(content);fingerprint=digest(content)
        if content['rights']=='summary_link_only' and content['body'] is not None: raise ValueError('NEWS_RETENTION_INVALID')
        if content.get('instruments'): linked_items+=1
        source=entry['source'];existing=None;is_new=False
        if public:
            existing=known_link(db,r.workspace_id,r.owner_id,source)
            if existing: existing=extend_summary(db,r.workspace_id,r.owner_id,existing,content)
            if existing is None:
                existing=near_duplicate(db,r.workspace_id,r.owner_id,content,source)
                if existing: merged+=1
        if existing:
            identifier,fingerprint,content=existing
        else:
            identifier=db.scalar(text('INSERT INTO news_items(workspace_id,owner_id,content,sha256,annotation,annotation_sha256) VALUES (:s,:u,CAST(:c AS jsonb),:h,CAST(:a AS jsonb),:ah) ON CONFLICT(workspace_id,owner_id,sha256) DO NOTHING RETURNING id'),dict(s=r.workspace_id,u=r.owner_id,c=encoded(content),h=fingerprint,a=encoded(annotation),ah=digest(annotation)))
            is_new=bool(identifier)
            if identifier: added+=1
            else: identifier=db.scalar(text('SELECT id FROM news_items WHERE workspace_id=:s AND owner_id=:u AND sha256=:h'),dict(s=r.workspace_id,u=r.owner_id,h=fingerprint))
        if public: payload=dict(source,item_sha256=fingerprint,retrieved_at=retrieved.isoformat(),restrictions=PUBLIC_RESTRICTIONS,import_task_id=str(task))
        else: payload=dict(source,item_sha256=fingerprint,retrieved_at=r.created_at.isoformat(),fixture_version=r.inputs['fixture_version'],import_task_id=str(task))
        source_id=db.scalar(text('INSERT INTO news_sources(item_id,source_id,canonical_uri,payload,sha256) VALUES (:id,:source,:uri,CAST(:p AS jsonb),:h) ON CONFLICT(item_id,source_id,canonical_uri) DO NOTHING RETURNING id'),dict(id=identifier,source=source['source_id'],uri=source['canonical_uri'],p=encoded(payload),h=digest(payload)))
        if source_id: added_sources+=1
        else: source_id=db.scalar(text('SELECT id FROM news_sources WHERE item_id=:id AND source_id=:s AND canonical_uri=:uri'),dict(id=identifier,s=source['source_id'],uri=source['canonical_uri']))
        stored=item(db,r.workspace_id,r.owner_id,identifier)
        index_item(db,identifier,stored['content'],stored['annotation'])
        db.execute(text('INSERT INTO news_import_members VALUES (:t,:s) ON CONFLICT DO NOTHING'),dict(t=task,s=source_id))
        members.append(dict(item_id=str(identifier),source_id=str(source_id)))
        if is_new and public and r.inputs.get('source')=='watchlist_cninfo':
            import news_events
            ev=news_events.classify_event(content['title']['zh'],content['summary']['zh'],source['source_id'])
            if ev.get('impact_level')=='high':
                high_impact_new.append(dict(
                    title=content['title']['zh'],
                    url=source['canonical_uri'],
                    instruments=content.get('instruments') or [],
                    event_type=ev['event_type'],
                    event_label_zh=ev['event_label_zh'],
                ))
    if high_impact_new:
        import alert_webhooks
        alert_webhooks.defer_news_events(r.workspace_id,high_impact_new)
    if public:
        result=dict(kind='public_news_import',source=r.inputs['source'],code=r.inputs['code'],fetched=len(rows),linked_items=linked_items,added_items=added,added_sources=added_sources,merged_sources=merged,high_impact_pushed=len(high_impact_new),members=members,synthetic=False,external_calls=r.inputs['external_calls'],restrictions=PUBLIC_RESTRICTIONS)
        if r.inputs.get('codes') is not None: result.update(codes=stats['codes'],failed_codes=stats['failed_codes'],since=r.inputs['since'])
        return result
    return dict(kind='synthetic_news_import',fixture_version=r.inputs['fixture_version'],added_items=added,added_sources=added_sources,members=members,synthetic=True,external_calls=0)


def family(db,space,user,identifier):
    r=db.execute(text('SELECT * FROM alert_rules WHERE id=:id AND workspace_id=:s AND owner_id=:u'),dict(id=identifier,s=space,u=user)).first()
    if not r: raise ValueError('ALERT_RULE_MISSING')
    if digest(dict(name=r.name,account_id=str(r.account_id)))!=r.identity_sha256: raise ValueError('ALERT_RULE_INTEGRITY')
    return r


def version(db,space,user,identifier):
    r=db.execute(text('SELECT v.* FROM alert_rule_versions v JOIN alert_rules f ON f.id=v.rule_id WHERE v.id=:id AND f.workspace_id=:s AND f.owner_id=:u'),dict(id=identifier,s=space,u=user)).first()
    if not r: raise ValueError('ALERT_VERSION_MISSING')
    f=family(db,space,user,r.rule_id)
    if digest(r.config)!=r.sha256: raise ValueError('ALERT_VERSION_INTEGRITY')
    RuleConfig(**{k:r.config[k] for k in RuleConfig.model_fields})
    if r.parent_id:
        parent=db.execute(text('SELECT * FROM alert_rule_versions WHERE id=:id'),dict(id=r.parent_id)).first()
        if not parent or parent.rule_id!=f.id or parent.ordinal!=r.ordinal-1 or digest(parent.config)!=parent.sha256 or parent.sha256!=r.config['parent_sha256']: raise ValueError('ALERT_VERSION_INTEGRITY')
    elif r.ordinal!=1 or r.config['parent_sha256'] is not None: raise ValueError('ALERT_VERSION_INTEGRITY')
    return dict(id=str(r.id),rule_id=str(f.id),name=f.name,account_id=str(f.account_id),ordinal=r.ordinal,config=r.config,sha256=r.sha256)


def describe_rule(db,space,user,identifier):
    f=family(db,space,user,identifier);paper.read(db,space,user,f.account_id)
    ids=db.scalars(text('SELECT id FROM alert_rule_versions WHERE rule_id=:id ORDER BY ordinal DESC LIMIT 20'),dict(id=f.id)).all()
    return dict(id=str(f.id),name=f.name,account_id=str(f.account_id),enabled=f.enabled,muted_until=f.muted_until.isoformat() if f.muted_until else None,
                control_revision=f.control_revision,versions=[version(db,space,user,i) for i in ids])


def create_rule(db,space,user,key,body):
    lock(db,space);fingerprint=digest(body.model_dump(mode='json'))
    old=db.execute(text('SELECT id,request_hash FROM alert_rules WHERE workspace_id=:s AND owner_id=:u AND idempotency_key=:k'),dict(s=space,u=user,k=key)).first()
    if old:
        if old.request_hash!=fingerprint: raise ValueError('IDEMPOTENCY_CONFLICT')
        return describe_rule(db,space,user,old.id),False
    acc=paper.read(db,space,user,body.account_id)
    acc_instruments={b['instrument_id'] for b in acc.get('bars',[])}
    if body.instrument and body.instrument not in acc_instruments: raise ValueError('ALERT_INSTRUMENT_MISMATCH')
    if db.scalar(text('SELECT count(*) FROM alert_rules WHERE workspace_id=:s AND owner_id=:u'),dict(s=space,u=user))>=20: raise ValueError('ALERT_RULE_LIMIT')
    identifier=db.scalar(text('INSERT INTO alert_rules(workspace_id,owner_id,name,account_id,identity_sha256,request_hash,idempotency_key) VALUES (:s,:u,:name,:a,:h,:rh,:k) RETURNING id'),dict(s=space,u=user,name=body.name,a=body.account_id,h=digest(dict(name=body.name,account_id=str(body.account_id))),rh=fingerprint,k=key))
    cfg=RuleConfig(**{k:getattr(body,k) for k in RuleConfig.model_fields}).model_dump(mode='json')
    cfg.update(algorithm=RULE_ALGORITHM,parent_sha256=None)
    db.execute(text('INSERT INTO alert_rule_versions(rule_id,ordinal,config,sha256,idempotency_key,request_hash) VALUES (:r,1,CAST(:c AS jsonb),:h,:k,:rh)'),dict(r=identifier,c=encoded(cfg),h=digest(cfg),k=key,rh=fingerprint))
    return describe_rule(db,space,user,identifier),True


def create_version(db,space,user,identifier,key,body):
    lock(db,space);f=family(db,space,user,identifier);fingerprint=digest(body.model_dump(mode='json'))
    old=db.execute(text('SELECT id,request_hash FROM alert_rule_versions WHERE rule_id=:r AND idempotency_key=:k'),dict(r=f.id,k=key)).first()
    if old:
        if old.request_hash!=fingerprint: raise ValueError('IDEMPOTENCY_CONFLICT')
        return version(db,space,user,old.id),False
    latest=db.scalar(text('SELECT id FROM alert_rule_versions WHERE rule_id=:r ORDER BY ordinal DESC LIMIT 1'),dict(r=f.id))
    if latest!=body.parent_version_id: raise ValueError('ALERT_PARENT_CONFLICT')
    acc=paper.read(db,space,user,f.account_id)
    acc_instruments={b['instrument_id'] for b in acc.get('bars',[])}
    if body.instrument and body.instrument not in acc_instruments: raise ValueError('ALERT_INSTRUMENT_MISMATCH')
    parent=version(db,space,user,latest)
    if parent['ordinal']>=20: raise ValueError('ALERT_VERSION_LIMIT')
    cfg=RuleConfig(**{k:getattr(body,k) for k in RuleConfig.model_fields}).model_dump(mode='json');cfg.update(algorithm=RULE_ALGORITHM,parent_sha256=parent['sha256'])
    identifier=db.scalar(text('INSERT INTO alert_rule_versions(rule_id,ordinal,parent_id,config,sha256,idempotency_key,request_hash) VALUES (:r,:n,:p,CAST(:c AS jsonb),:h,:k,:rh) RETURNING id'),dict(r=f.id,n=parent['ordinal']+1,p=latest,c=encoded(cfg),h=digest(cfg),k=key,rh=fingerprint))
    return version(db,space,user,identifier),True


def control(db,space,user,identifier,body):
    lock(db,space);f=family(db,space,user,identifier)
    if f.control_revision!=body.expected_revision: raise ValueError('ALERT_CONTROL_CONFLICT')
    muted=datetime.now(UTC)+timedelta(minutes=body.mute_minutes) if body.mute_minutes else None
    db.execute(text('UPDATE alert_rules SET enabled=:e,muted_until=:m,control_revision=control_revision+1 WHERE id=:id'),dict(e=body.enabled,m=muted,id=f.id))
    return describe_rule(db,space,user,identifier)


def account_state(a): return dict(id=a['id'],session=a['session'],ledger_sha256=a['ledger_sha256'],snapshot_sha256=a['snapshot_sha256'],rule_sha256=a['rule']['sha256'])


def frozen(db,space,user,body):
    a=paper.read(db,space,user,body.account_id)
    if a['session']!=body.expected_session or a['ledger_sha256']!=body.expected_ledger_sha256: raise ValueError('ALERT_STATE_STALE')
    cutoff=aware(a['as_of']+'T15:00:00+08:00')
    selected=[version(db,space,user,i) for i in body.rule_version_ids]
    if any(v['account_id']!=a['id'] for v in selected): raise ValueError('ALERT_ACCOUNT_MISMATCH')
    found={}
    for v in selected:
        cfg=v['config']
        if cfg['kind']!='news_label': continue
        page=news(db,space,user,cutoff,instrument=cfg['instrument'],since=cutoff-timedelta(days=cfg['lookback_days']),limit=50)
        for entry in page['items']: found.setdefault(entry['id'],entry)
    articles=[found[k] for k in sorted(found)]
    is_synth=bool(a.get('synthetic',True))
    out=dict(account=a,versions=selected,news=articles,as_of=cutoff.isoformat(),synthetic=is_synth,external_calls=0)
    if any(v['config']['kind'] in RISK_METRIC_KINDS for v in selected):
        out['risk']=paper.risk_metrics(db,space,user,body.account_id)
    return out


def submit_evaluation(db,space,user,key,body):
    lock(db,space)
    request_hash=digest(body.model_dump(mode='json'))
    old=db.execute(text("SELECT t.id,e.inputs FROM tasks t JOIN alert_evaluations e ON e.task_id=t.id WHERE t.workspace_id=:s AND t.owner_id=:u AND t.idempotency_key=:k"),dict(s=space,u=user,k=key)).first()
    if old:
        if old.inputs['request_hash']!=request_hash: raise ValueError('IDEMPOTENCY_CONFLICT')
        return str(old.id),False
    inputs=frozen(db,space,user,body);inputs['request_hash']=request_hash
    identifier,created=submit_task(db,space,user,key,'alert_evaluate',inputs)
    if created: db.execute(text('INSERT INTO alert_evaluations VALUES (:id,CAST(:i AS jsonb),:h)'),dict(id=identifier,i=encoded(inputs),h=digest(inputs)))
    return identifier,created


def load_evaluation(db,space,user,identifier,fresh=False):
    r=db.execute(text('SELECT e.*,t.input_hash,t.status,t.error_code,tr.payload,tr.sha256 AS result_sha256 FROM alert_evaluations e JOIN tasks t ON t.id=e.task_id LEFT JOIN task_results tr ON tr.task_id=t.id WHERE t.id=:id AND t.workspace_id=:s AND t.owner_id=:u'),dict(id=identifier,s=space,u=user)).first()
    if not r: raise ValueError('ALERT_EVALUATION_MISSING')
    if digest(r.inputs)!=r.sha256 or r.sha256!=r.input_hash: raise ValueError('ALERT_INPUT_INTEGRITY')
    current=paper.read(db,space,user,r.inputs['account']['id'])
    old=r.inputs['account']
    if current['snapshot_sha256']!=old['snapshot_sha256'] or current['rule']['sha256']!=old['rule']['sha256'] or not db.scalar(text('SELECT 1 FROM paper_ledger WHERE account_id=:a AND sha256=:h'),dict(a=old['id'],h=old['ledger_sha256'])): raise ValueError('ALERT_SOURCE_INTEGRITY')
    if fresh and account_state(current)!=account_state(old): raise ValueError('ALERT_STATE_STALE')
    for v in r.inputs['versions']:
        if version(db,space,user,v['id'])!=v: raise ValueError('ALERT_VERSION_INTEGRITY')
    for n in r.inputs['news']:
        if item(db,space,user,n['id'],r.inputs['as_of'],[s['id'] for s in n['sources']])!=n: raise ValueError('ALERT_NEWS_INTEGRITY')
    if r.status=='succeeded' or r.result_sha256 is not None:
        if r.status!='succeeded' or not isinstance(r.payload,dict) or digest(r.payload)!=r.result_sha256: raise ValueError('ALERT_RESULT_INTEGRITY')
        if not isinstance(r.payload.get('outcomes'),list) or len(r.payload['outcomes'])!=len(r.inputs['versions']): raise ValueError('ALERT_RESULT_INTEGRITY')
        for outcome,v in zip(r.payload['outcomes'],r.inputs['versions']):
            if outcome['rule_version_id']!=v['id'] or outcome['observation']!=observe(r.inputs,v): raise ValueError('ALERT_RESULT_INTEGRITY')
    return r


def observe(inputs,v):
    cfg=v['config'];a=inputs['account'];kind=cfg['kind'];symbol=cfg['instrument'];cutoff=aware(inputs['as_of'])
    source=dict(account_id=a['id'],snapshot_sha256=a['snapshot_sha256'],session=a['session'],as_of=inputs['as_of'])
    if kind=='price_close':
        bar=next(b for b in a['bars'] if b['instrument_id']==symbol);value=D(str(bar['close']))
        source.update(instrument=symbol,bar_sha256=digest(bar))
    elif kind=='position_weight':
        p=next(p for p in a['positions'] if p['instrument']==symbol);value=D(p['market_value'])/D(a['equity']) if D(a['equity']) else D(0)
        source.update(instrument=symbol,ledger_sha256=a['ledger_sha256'],market_value=p['market_value'],equity=a['equity'])
    elif kind=='cash_available':
        value=D(a['available_cash']);source.update(ledger_sha256=a['ledger_sha256'])
    elif kind=='account_drawdown':
        risk=inputs.get('risk') or {}
        value=D(str(risk.get('drawdown','0')))
        source.update(ledger_sha256=a['ledger_sha256'],equity=str(risk.get('equity',a['equity'])),
                      peak_equity=str(risk.get('peak_equity',a['equity'])),peak_session=int(risk.get('peak_session',0)))
    elif kind=='daily_loss':
        risk=inputs.get('risk') or {}
        value=D(str(risk.get('daily_loss','0')))
        source.update(ledger_sha256=a['ledger_sha256'],equity=str(risk.get('equity',a['equity'])),
                      prev_equity=str(risk.get('prev_equity',a['equity'])))
    else:
        since=cutoff-timedelta(days=cfg['lookback_days'])
        visible=[n for n in inputs['news'] if symbol in n['content']['instruments'] and n['annotation']['label']==cfg['label']
                 and since<=min(aware(s['available_at']) for s in n['sources'])<=cutoff]
        value=D(len(visible));source.update(instrument=symbol,label=cfg['label'],since=since.isoformat(),items=sorted([dict(id=n['id'],sha256=n['sha256'],annotation_sha256=n['annotation_sha256']) for n in visible],key=lambda n:n['id']))
    matched=value>=D(cfg['threshold']) if cfg['comparator']=='gte' else value<=D(cfg['threshold'])
    return dict(kind=kind,instrument=symbol,value=str(value),threshold=cfg['threshold'],comparator=cfg['comparator'],matched=matched,
                source=source,observation_key=digest(dict(kind=kind,value=str(value),source=source)))


def create_delivery(db,space,user,alert_id,alert_sha):
    delivery=uuid4();job=uuid5(delivery,'generation:1')
    inputs=dict(delivery_id=str(delivery),alert_id=str(alert_id),alert_sha256=alert_sha,channel='in_app',generation=1)
    task,_=submit_task(db,space,user,job,'notification_deliver',inputs)
    db.execute(text('INSERT INTO notification_deliveries VALUES (:id,:a,:t,1)'),dict(id=delivery,a=alert_id,t=task))
    db.execute(text('INSERT INTO notification_jobs VALUES (:t,:d,CAST(:i AS jsonb),:h)'),dict(t=task,d=delivery,i=encoded(inputs),h=digest(inputs)))
    return str(delivery)


def evaluate(db,task):
    t=db.execute(text('SELECT workspace_id,owner_id FROM tasks WHERE id=:id'),dict(id=task)).one()
    lock(db,t.workspace_id);r=load_evaluation(db,t.workspace_id,t.owner_id,task,True)
    now=datetime.now(UTC);outcomes=[]
    for v in r.inputs['versions']:
        f=family(db,t.workspace_id,t.owner_id,v['rule_id']);observation=observe(r.inputs,v)
        control_state=dict(enabled=f.enabled,muted_until=f.muted_until.isoformat() if f.muted_until else None,revision=f.control_revision,checked_at=now.isoformat())
        alert_id=delivery_id=None
        if not f.enabled: decision='disabled'
        elif f.muted_until and f.muted_until>now: decision='muted'
        elif not observation['matched']: decision='not_triggered'
        else:
            is_synth=bool(r.inputs.get('synthetic',True))
            payload=dict(rule_version=v,observation=observation,evaluation_task_id=str(task),observed_at=r.inputs['as_of'],evaluated_at=now.isoformat(),synthetic=is_synth,external_calls=0)
            alert_id=db.scalar(text('INSERT INTO alerts(workspace_id,owner_id,rule_version_id,evaluation_task_id,observation_key,payload,sha256) VALUES (:s,:u,:v,:t,:o,CAST(:p AS jsonb),:h) ON CONFLICT(workspace_id,owner_id,rule_version_id,observation_key) DO NOTHING RETURNING id'),dict(s=t.workspace_id,u=t.owner_id,v=v['id'],t=task,o=observation['observation_key'],p=encoded(payload),h=digest(payload)))
            if alert_id:
                decision='triggered';delivery_id=create_delivery(db,t.workspace_id,t.owner_id,alert_id,digest(payload))
            else:
                decision='duplicate';alert_id=db.scalar(text('SELECT id FROM alerts WHERE workspace_id=:s AND owner_id=:u AND rule_version_id=:v AND observation_key=:o'),dict(s=t.workspace_id,u=t.owner_id,v=v['id'],o=observation['observation_key']))
                read_alert(db,t.workspace_id,t.owner_id,alert_id)
                delivery_id=str(db.scalar(text('SELECT id FROM notification_deliveries WHERE alert_id=:id'),dict(id=alert_id)))
        outcomes.append(dict(rule_version_id=v['id'],observation=observation,control=control_state,decision=decision,alert_id=str(alert_id) if alert_id else None,delivery_id=delivery_id))
    return dict(kind='frozen_alert_evaluation',as_of=r.inputs['as_of'],evaluated_at=now.isoformat(),outcomes=outcomes,synthetic=bool(r.inputs.get('synthetic',True)),external_calls=0)


def read_evaluation(db,space,user,identifier):
    r=load_evaluation(db,space,user,identifier)
    return dict(task_id=str(identifier),status=r.status,error_code=r.error_code,result=r.payload,account=account_state(r.inputs['account']),sha256=r.result_sha256,as_of=r.inputs['as_of'])


def read_alert(db,space,user,identifier):
    r=db.execute(text('SELECT * FROM alerts WHERE id=:id AND workspace_id=:s AND owner_id=:u'),dict(id=identifier,s=space,u=user)).first()
    if not r: raise ValueError('ALERT_MISSING')
    if digest(r.payload)!=r.sha256: raise ValueError('ALERT_INTEGRITY')
    e=load_evaluation(db,space,user,r.evaluation_task_id)
    v=next((v for v in e.inputs['versions'] if v['id']==str(r.rule_version_id)),None)
    if not v or r.payload['rule_version']!=v or r.payload['observation']!=observe(e.inputs,v) or r.observation_key!=r.payload['observation']['observation_key']: raise ValueError('ALERT_INTEGRITY')
    d=db.execute(text('SELECT d.*,t.status,t.error_code FROM notification_deliveries d JOIN tasks t ON t.id=d.task_id WHERE d.alert_id=:id'),dict(id=identifier)).first()
    return dict(id=str(r.id),payload=r.payload,sha256=r.sha256,acknowledged_at=r.acknowledged_at.isoformat() if r.acknowledged_at else None,
                delivery=dict(id=str(d.id),task_id=str(d.task_id),status=d.status,error_code=d.error_code,generation=d.generation,can_retry=d.status in ('failed','cancelled') and d.generation<3) if d else None)


def acknowledge(db,space,user,identifier):
    read_alert(db,space,user,identifier)
    db.execute(text('UPDATE alerts SET acknowledged_at=coalesce(acknowledged_at,now()) WHERE id=:id'),dict(id=identifier))
    return read_alert(db,space,user,identifier)


def notification_payload(alert):
    p=alert['payload'];v=p['rule_version'];o=p['observation']
    return dict(kind='in_app_rule_alert',alert_id=alert['id'],alert_sha256=alert['sha256'],rule_name=v['name'],rule_version_id=v['id'],
                metric=o['kind'],instrument=o['instrument'],value=o['value'],threshold=o['threshold'],comparator=o['comparator'],observed_at=p['observed_at'],synthetic=bool(p.get('synthetic',True)))


def write_inbox(db,space,user,delivery,payload):
    identifier=db.scalar(text('INSERT INTO notifications(delivery_id,workspace_id,owner_id,payload,sha256) VALUES (:d,:s,:u,CAST(:p AS jsonb),:h) ON CONFLICT(delivery_id) DO NOTHING RETURNING id'),dict(d=delivery,s=space,u=user,p=encoded(payload),h=digest(payload)))
    if not identifier:
        row=db.execute(text('SELECT * FROM notifications WHERE delivery_id=:d'),dict(d=delivery)).one()
        if row.payload!=payload or row.sha256!=digest(payload): raise ValueError('NOTIFICATION_INTEGRITY')
        identifier=row.id
    return str(identifier)


def deliver(db,task):
    j=db.execute(text('SELECT j.*,t.workspace_id,t.owner_id,t.input_hash FROM notification_jobs j JOIN tasks t ON t.id=j.task_id WHERE t.id=:id'),dict(id=task)).one()
    lock(db,j.workspace_id)
    if digest(j.inputs)!=j.sha256 or j.sha256!=j.input_hash or j.inputs['channel']!='in_app': raise ValueError('NOTIFICATION_INPUT_INTEGRITY')
    d=db.execute(text('SELECT * FROM notification_deliveries WHERE id=:id'),dict(id=j.delivery_id)).one()
    if str(d.task_id)!=str(task) or d.generation!=j.inputs['generation']: raise ValueError('NOTIFICATION_GENERATION_STALE')
    alert=read_alert(db,j.workspace_id,j.owner_id,d.alert_id)
    if alert['sha256']!=j.inputs['alert_sha256']: raise ValueError('NOTIFICATION_SOURCE_INTEGRITY')
    identifier=write_inbox(db,j.workspace_id,j.owner_id,d.id,notification_payload(alert))
    import alert_webhooks
    alert_webhooks.defer_alert(j.workspace_id,alert)
    return dict(kind='in_app_delivery',notification_id=identifier,delivery_id=str(d.id),alert_id=alert['id'],channel='in_app',external_calls=0)


def retry_delivery(db,space,user,identifier,key,body):
    lock(db,space)
    d=db.execute(text('SELECT d.*,t.status FROM notification_deliveries d JOIN tasks t ON t.id=d.task_id JOIN alerts a ON a.id=d.alert_id WHERE d.id=:id AND a.workspace_id=:s AND a.owner_id=:u'),dict(id=identifier,s=space,u=user)).first()
    if not d: raise ValueError('NOTIFICATION_DELIVERY_MISSING')
    alert=read_alert(db,space,user,d.alert_id)
    inputs=dict(delivery_id=str(d.id),alert_id=alert['id'],alert_sha256=alert['sha256'],channel='in_app',generation=body.expected_generation+1)
    old=db.execute(text("SELECT id,input_hash FROM tasks WHERE workspace_id=:s AND owner_id=:u AND operation='notification_deliver' AND idempotency_key=:k"),dict(s=space,u=user,k=key)).first()
    if old:
        if old.input_hash!=digest(inputs): raise ValueError('IDEMPOTENCY_CONFLICT')
        return str(old.id),False
    if d.generation!=body.expected_generation or d.status not in ('failed','cancelled'): raise ValueError('NOTIFICATION_RETRY_CONFLICT')
    task,created=submit_task(db,space,user,key,'notification_deliver',inputs)
    db.execute(text('INSERT INTO notification_jobs VALUES (:t,:d,CAST(:i AS jsonb),:h)'),dict(t=task,d=d.id,i=encoded(inputs),h=digest(inputs)))
    db.execute(text('UPDATE notification_deliveries SET task_id=:t,generation=:g WHERE id=:id'),dict(t=task,g=inputs['generation'],id=d.id))
    return task,created


def read_notification(db,space,user,identifier,mark=False):
    row=db.execute(text('SELECT * FROM notifications WHERE id=:id AND workspace_id=:s AND owner_id=:u'),dict(id=identifier,s=space,u=user)).first()
    if not row: raise ValueError('NOTIFICATION_MISSING')
    if digest(row.payload)!=row.sha256: raise ValueError('NOTIFICATION_INTEGRITY')
    alert=read_alert(db,space,user,row.payload['alert_id'])
    if row.payload!=notification_payload(alert): raise ValueError('NOTIFICATION_SOURCE_INTEGRITY')
    read_at=row.read_at
    if mark: read_at=db.scalar(text('UPDATE notifications SET read_at=coalesce(read_at,now()) WHERE id=:id RETURNING read_at'),dict(id=identifier))
    return dict(id=str(row.id),payload=row.payload,sha256=row.sha256,read_at=read_at.isoformat() if read_at else None,created_at=row.created_at.isoformat())
