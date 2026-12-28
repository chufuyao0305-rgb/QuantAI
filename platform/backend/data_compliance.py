"""GAP-23: S/B/C/D data source compliance tier registry."""

TIERS = {
    'S': dict(
        tier='S',
        label='Official / Exchange Direct',
        commercial_allowed=True,
        redistribution_allowed=False,
        description='Official exchange, index vendor, or regulatory primary disclosures.',
    ),
    'B': dict(
        tier='B',
        label='Licensed / Free-Tier API',
        commercial_allowed=False,
        redistribution_allowed=False,
        description='Authenticated vendor API under personal/free-tier or contract quota.',
    ),
    'C': dict(
        tier='C',
        label='Scraped Public (Personal Only)',
        commercial_allowed=False,
        redistribution_allowed=False,
        description='Public web/open-interface scrape without upstream redistribution license; personal evaluation only.',
    ),
    'D': dict(
        tier='D',
        label='Synthetic / Fixture',
        commercial_allowed=False,
        redistribution_allowed=False,
        description='Deterministic synthetic or frozen fixture data for regression testing and demos.',
    ),
}

SOURCE_TIER_MAP = {
    'csi_official': 'S',
    'sw_official': 'S',
    'exchange_calendar': 'S',
    'zhitu': 'B',
    'zhitu_free': 'B',
    'tdx_daily_package': 'C',
    'tencent_market_snapshot': 'C',
    'tencent_realtime': 'C',
    'a_stock_data': 'C',
    'tencent_kline': 'C',
    'sina_adj': 'C',
    'baostock': 'C',
    'eastmoney_fundamentals': 'C',
    'eastmoney_margin': 'C',
    'tushare_pro': 'B',
    'jqdata': 'B',
    'exchange_direct': 'S',
    'public_news': 'C',
    'cninfo': 'C',
    'eastmoney': 'C',
    'cls': 'C',
    'wallstreetcn': 'C',
    'fixture': 'D',
    'synthetic': 'D',
}

SOURCE_META = {
    'csi_official': dict(domain='benchmark', name='中证指数官方成分与行情'),
    'sw_official': dict(domain='reference', name='申万行业历史分类'),
    'exchange_calendar': dict(domain='reference', name='交易所日历'),
    'zhitu': dict(domain='market', name='智兔 API（日线/实时/财报）'),
    'zhitu_free': dict(domain='market', name='智兔免费档 API'),
    'tdx_daily_package': dict(domain='market', name='通达信盘后全市场日线包'),
    'tencent_market_snapshot': dict(domain='valuation', name='腾讯全市场行情与 PE/PB 快照'),
    'tencent_realtime': dict(domain='market', name='腾讯个股实时行情快照'),
    'a_stock_data': dict(domain='market', name='A 股公开历史行情聚合'),
    'tencent_kline': dict(domain='market', name='腾讯单股历史 K 线'),
    'sina_adj': dict(domain='reference', name='新浪复权因子'),
    'baostock': dict(domain='fundamental', name='Baostock 估值与季报历史'),
    'eastmoney_fundamentals': dict(domain='fundamental', name='东方财富全市场 PIT 季报'),
    'eastmoney_margin': dict(domain='moneyflow', name='东方财富全市场融资融券余额'),
    'tushare_pro': dict(domain='market', name='Tushare Pro 商业授权接口（可插拔）'),
    'jqdata': dict(domain='market', name='聚宽 JQData 机构接口（可插拔）'),
    'exchange_direct': dict(domain='market', name='交易所 Level-1 授权直连（S 级预留）'),
    'public_news': dict(domain='news', name='公开资讯聚合'),
    'cninfo': dict(domain='news', name='巨潮资讯公告'),
    'eastmoney': dict(domain='news', name='东方财富个股新闻'),
    'cls': dict(domain='news', name='财联社电报'),
    'wallstreetcn': dict(domain='news', name='华尔街见闻快讯'),
    'fixture': dict(domain='synthetic', name='本地固定样本 (Fixture)'),
    'synthetic': dict(domain='synthetic', name='合成回归数据集'),
}


def classify_source(source_id: str) -> dict:
    key = (source_id or '').strip().lower()
    tier_code = SOURCE_TIER_MAP.get(key, 'C')
    meta = SOURCE_META.get(key, {})
    return dict(
        source_id=source_id,
        domain=meta.get('domain', 'other'),
        name=meta.get('name', source_id),
        **TIERS[tier_code],
    )


def catalog() -> dict:
    return dict(
        tiers=list(TIERS.values()),
        sources=[classify_source(k) for k in sorted(SOURCE_TIER_MAP.keys())],
    )
