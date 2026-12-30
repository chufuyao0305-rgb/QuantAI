from typing import Literal
from pydantic import BaseModel, Field

# Both local exploration and AI proposals compile to the same bounded, causal DSL.
class Idea(BaseModel, extra='forbid'):
    family: Literal['momentum', 'volume', 'volatility', 'channel', 'reversal', 'pressure']
    window: Literal[3, 5, 10, 20]


class Discovery(BaseModel, extra='forbid'):
    mode: Literal['rules', 'live'] = 'rules'
    goal: str = Field(default='', max_length=250)


def compile_idea(idea):
    w = idea.window
    return dict(
        momentum=f'close / Ref(close, {w}) - 1',
        volume=f'volume / Mean(volume, {w})',
        volatility=f'Std(close / Ref(close, 1) - 1, {w})',
        channel=f'(close - Min(low, {w})) / (Max(high, {w}) - Min(low, {w}) + 0.000001)',
        reversal=f'Mean(close, {w}) / close - 1',
        pressure=f'Mean((close / open - 1) * Rank(volume), {w})',
    )[idea.family]


def propose(db, space, user, body):
    ideas = [Idea(family=f, window=w) for f, w in [
        ('momentum',5), ('volume',5), ('volatility',5), ('channel',3), ('reversal',5), ('pressure',3)]]
    cost = None
    if body.mode == 'live':
        from strategy_ai_draft import _call_deepseek_json
        result, _, cost = _call_deepseek_json(
            '按研究假设提出2到6个互异的量价因子候选。只输出JSON对象 ideas 数组。'
            '每项仅允许 family 和 window。family 只能取 momentum, volume, volatility, channel, reversal, pressure。'
            'window 只能取整数3,5,10,20。不要生成代码或虚构表现。',
            dict(goal=body.goal), db=db, space=space, user=user, source='factor_discovery')
        raw = result.get('ideas') if isinstance(result, dict) else None
        if not isinstance(raw, list) or not 2 <= len(raw) <= 6:
            raise ValueError('INVALID_IDEAS')
        try:
            ideas = [Idea.model_validate(i) for i in raw]
        except ValueError:
            raise ValueError('INVALID_IDEAS') from None
        if len({compile_idea(i) for i in ideas}) != len(ideas):
            raise ValueError('INVALID_IDEAS')
    return dict(mode=body.mode, cost=cost, ideas=[dict(**i.model_dump(), expression=compile_idea(i)) for i in ideas])
