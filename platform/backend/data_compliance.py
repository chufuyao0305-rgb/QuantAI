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
    'a_stock_data': 'C',
    'tencent_kline': 'C',
    'sina_adj': 'C',
    'baostock': 'C',
    'public_news': 'C',
    'cninfo': 'C',
    'eastmoney': 'C',
    'cls': 'C',
    'wallstreetcn': 'C',
    'fixture': 'D',
    'synthetic': 'D',
}


def classify_source(source_id: str) -> dict:
    key = (source_id or '').strip().lower()
    tier_code = SOURCE_TIER_MAP.get(key, 'C')
    return dict(source_id=source_id, **TIERS[tier_code])


def catalog() -> dict:
    return dict(
        tiers=list(TIERS.values()),
        sources=[classify_source(k) for k in sorted(SOURCE_TIER_MAP.keys())],
    )
