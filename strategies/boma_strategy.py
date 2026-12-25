#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""BOMA 策略：BOLL 与 MACD 组合信号（当前为可继续迭代的版本）。

买入 = 买入1 OR 买入2
    买入1 = BOLL 下轨反弹
            白名单(≥2/4): BAR>BAR[1] / close>MA5 / (ADX>20 AND +DI>-DI) / DIF>0
            黑名单: ADX14>30 AND MA20<MA20[1] AND (MA20[1]-MA20)>(MA20[2]-MA20[1])
    买入2 = 买入信号MACD1(B2) OR 买入信号MACD2(B3) OR 买入信号TREND(B5) OR 买入信号KDJ(B6) OR 买入信号SAR(B7)
        买入信号MACD1 = MACD金叉 AND DIF>=0
                       白名单(≥1/2): (ADX>20 AND +DI>-DI) / close>MA5
                       黑名单: ADX14<20 / (近3日累计涨幅>15% AND CLV<0.3)
        买入信号MACD2 = MACD[1]金叉 AND DIF[1]<0
                       白名单(≥2/3): BAR>BAR[1]>BAR[2] / 成交量>5日均量 / ADX>20 AND -DI下行 AND +DI上行
                       黑名单: close<MA20 / ADX14<20
        买入信号TREND = 个股进入涨势 AND (大盘涨势 AND ADXR<=ADX AND close<BOLL上轨 AND RSI14<80)
        买入信号KDJ = KDJ金叉
                       白名单(≥1/2): K<20 AND 最低价创20个交易日新低 AND K不创新低
                                     / 近3日K最大值>60 AND 40<K<60 AND (ADX>20 AND +DI>=-DI AND +DI>+DI[1])
        买入信号SAR = close[2]<SAR[2] AND close[1]>=SAR[1] AND close>=SAR
                       白名单: ADX14[1]>20 AND +DI[1]<-DI[1] AND close[1]<MA60[1]

卖出 = 卖出1 OR 卖出2
    卖出1 = BOLL 上轨回落 AND (DIF拐头向下 OR MACD红柱连续2根缩短)
    卖出2 = 卖出信号MACD1(S3) OR 卖出信号MACD2(S4) OR 卖出信号TREND(S5) OR 卖出信号ATR(S6) OR 卖出信号KDJ(S7) OR 卖出信号SAR(S8)
        卖出信号BOLL1(S1) = 跌破布林中轨
                           白名单: 中轨走平或转下 AND 成交量≥1.2×VOL_MA5
        卖出信号MACD1 = MACD死叉 AND -0.5*ATR14<DIF<0
                       白名单(≥2/4): close<MA60 AND MA60近5日斜率向下
                                     / ADX>25 AND +DI<-DI
                                     / 前10个交易日股价出现反弹，反弹高点未能突破MA60
                                     / 死叉当天收盘价位于当日振幅的下沿
                       黑名单(任一): 股价创近5日新低但DIF未创新低（底背离）
                                     / RSI<30 AND KDJ_J<0
        卖出信号MACD2 = MACD死叉 AND DIF>0
                       白名单(≥2/3): 近3日价格创20日新高，且该日DIF或MACD柱未创20日新高
                                     / 本轮红柱峰值<上一轮红柱峰值 AND 价格本轮高点>上一轮高点
                                     / 前3天MACD柱递减
                       黑名单: ADX>25 AND +DI>-DI
        卖出信号TREND = 个股趋势进入跌势 AND 大盘趋势=跌势
                       黑名单: close<BOLL下轨 / RSI14<20
        卖出信号KDJ = KDJ死叉
                       白名单: K>80 AND 最高价创20个交易日新高 AND K不创新高
        卖出信号SAR = (close[1]>SAR[1] AND close<SAR*0.95)
                       OR (close[2]>SAR[2] AND SAR[1]*0.95<=close[1]<SAR[1] AND close<SAR)
                       白名单: ADX>20 AND +DI[1]>-DI[1] AND close<MA20

信号编号:
    B1 买入信号BOLL  B2 买入信号MACD1  B3 买入信号MACD2
    B4 买入信号ADX   B5 买入信号TREND  B6 买入信号KDJ   B7 买入信号SAR
    S1 卖出信号BOLL1 S2 卖出信号BOLL2  S3 卖出信号MACD1
    S4 卖出信号MACD2 S5 卖出信号TREND  S6 卖出信号ATR
    S7 卖出信号KDJ   S8 卖出信号SAR
"""

import numpy as np
import pandas as pd

from core.strategy import Strategy
from core.indicators import (calc_adx, calc_adxr, calc_atr, calc_bollinger,
                             calc_kdj, calc_macd, calc_rsi, calc_sar,
                             update_atr_trailing_stop,
                             adjust_atr_stop_multiplier)

_SIGNAL_SWITCHES = None
_CLI_SIGNAL_SWITCHES = None

# squant.toml 中 [tool.stock-quant.boma] 的开关名称
SIGNAL_BOLL_BUY = '买入信号BOLL'
SIGNAL_MACD1_BUY = '买入信号MACD1'
SIGNAL_MACD2_BUY = '买入信号MACD2'
SIGNAL_ADX_BUY = '买入信号ADX'
SIGNAL_TREND_BUY = '买入信号TREND'
SIGNAL_KDJ_BUY = '买入信号KDJ'
SIGNAL_SAR_BUY = '买入信号SAR'
SIGNAL_BOLL1_SELL = '卖出信号BOLL1'
SIGNAL_BOLL2_SELL = '卖出信号BOLL2'
SIGNAL_MACD_SELL = '卖出信号MACD'  # 兼容旧配置：作为 MACD1/MACD2 的总开关
SIGNAL_MACD1_SELL = '卖出信号MACD1'
SIGNAL_MACD2_SELL = '卖出信号MACD2'
SIGNAL_ATR_SELL = '卖出信号ATR'
SIGNAL_TREND_SELL = '卖出信号TREND'
SIGNAL_KDJ_SELL = '卖出信号KDJ'
SIGNAL_SAR_SELL = '卖出信号SAR'
ATR_MAX_DRAWDOWN = 0.20

# --swbuy / --swsell 的位置顺序，与文档和 CLI 帮助保持一致
_BUY_SIGNAL_ORDER = (
    SIGNAL_BOLL_BUY, SIGNAL_MACD1_BUY, SIGNAL_MACD2_BUY,
    SIGNAL_ADX_BUY, SIGNAL_TREND_BUY, SIGNAL_KDJ_BUY,
    SIGNAL_SAR_BUY)
_SELL_SIGNAL_ORDER = (
    SIGNAL_BOLL1_SELL, SIGNAL_BOLL2_SELL, SIGNAL_MACD1_SELL,
    SIGNAL_MACD2_SELL, SIGNAL_TREND_SELL, SIGNAL_ATR_SELL,
    SIGNAL_KDJ_SELL, SIGNAL_SAR_SELL)

SIGNAL_NUMBERS = {
    SIGNAL_BOLL_BUY: 'B1',
    SIGNAL_MACD1_BUY: 'B2',
    SIGNAL_MACD2_BUY: 'B3',
    SIGNAL_ADX_BUY: 'B4',
    SIGNAL_TREND_BUY: 'B5',
    SIGNAL_KDJ_BUY: 'B6',
    SIGNAL_SAR_BUY: 'B7',
    SIGNAL_BOLL1_SELL: 'S1',
    SIGNAL_BOLL2_SELL: 'S2',
    SIGNAL_MACD1_SELL: 'S3',
    SIGNAL_MACD2_SELL: 'S4',
    SIGNAL_TREND_SELL: 'S5',
    SIGNAL_ATR_SELL: 'S6',
    SIGNAL_KDJ_SELL: 'S7',
    SIGNAL_SAR_SELL: 'S8',
}


def boma_signal_reason(name):
    """返回带编号的 BOMA 信号原因，如 B1：买入信号BOLL。"""
    name = str(name or '')
    code = SIGNAL_NUMBERS.get(name)
    return f'{code}：{name}' if code else name


def set_signal_switches(switches) -> None:
    """设置各买卖信号的独立开关（来自 squant.toml 的 [tool.stock-quant.boma]）。"""
    global _SIGNAL_SWITCHES
    _SIGNAL_SWITCHES = dict(switches) if switches else None


def _load_signal_switches():
    global _SIGNAL_SWITCHES
    if _SIGNAL_SWITCHES is None:
        try:
            from core.config import load_config
            _SIGNAL_SWITCHES = dict((load_config() or {}).get('boma') or {})
        except Exception:
            _SIGNAL_SWITCHES = {}
    return _SIGNAL_SWITCHES


def _parse_signal_mask(value, order, option):
    """解析 --swbuy/--swsell：按信号顺序映射为启用/关闭；多余位忽略。"""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        raise ValueError(f'{option} 不能为空')
    if any(ch not in ('0', '1') for ch in text):
        raise ValueError(f'{option} 需要由0/1组成的数字串')
    return {name: text[i] == '1'
            for i, name in enumerate(order) if i < len(text)}


def set_signal_masks(buy_mask=None, sell_mask=None) -> None:
    """设置 --swbuy/--swsell 的位置开关，优先于 squant.toml 配置。"""
    global _CLI_SIGNAL_SWITCHES
    parsed = {}
    buy_switches = _parse_signal_mask(buy_mask, _BUY_SIGNAL_ORDER, '--swbuy')
    sell_switches = _parse_signal_mask(sell_mask, _SELL_SIGNAL_ORDER, '--swsell')
    if buy_switches:
        parsed.update(buy_switches)
    if sell_switches:
        parsed.update(sell_switches)
    _CLI_SIGNAL_SWITCHES = parsed or None


def _sw_enabled(name: str) -> bool:
    """配置开关：CLI 掩码优先，其次 squant.toml；缺省启用。"""
    if _CLI_SIGNAL_SWITCHES is not None and name in _CLI_SIGNAL_SWITCHES:
        return _CLI_SIGNAL_SWITCHES[name]
    switches = _load_signal_switches()
    if not switches or name not in switches:
        return True
    value = switches.get(name)
    if isinstance(value, bool):
        return value
    try:
        return float(value) != 0
    except (TypeError, ValueError):
        return str(value).strip().lower() not in ('0', 'false', 'off', 'no', '')



def _bollinger_values(df, period=20, std=2.0):
    """优先复用预热期已计算的默认 BOLL 列，否则按参数重算。"""
    cols = ('BOLL_UPPER', 'BOLL_MIDDLE', 'BOLL_LOWER')
    if (period == 20 and abs(float(std) - 2.0) < 1e-9
            and all(c in df.columns for c in cols)):
        return df['BOLL_UPPER'], df['BOLL_MIDDLE'], df['BOLL_LOWER']
    bb = calc_bollinger(df, period=period, std=std)
    return bb['UPPER'], bb['MIDDLE'], bb['LOWER']


def _macd_values(df, fast=12, slow=26, signal=9):
    """优先复用预热期已计算的默认 MACD 列，否则按参数重算。"""
    cols = ('MACD_DIF', 'MACD_DEA', 'MACD_BAR')
    if ((fast, slow, signal) == (12, 26, 9)
            and all(c in df.columns for c in cols)):
        return df['MACD_DIF'], df['MACD_DEA'], df['MACD_BAR']
    md = calc_macd(df, fast=fast, slow=slow, signal=signal)
    return md['DIF'], md['DEA'], md['MACD']


def _macd2_red_runs(high, bar):
    """计算 MACD 红柱连续段，并返回每段红柱峰值与对应价格高点。"""
    red = bar > 0
    run_start = red & ~red.shift(1, fill_value=False)
    run_id = run_start.cumsum().where(red)
    stats = pd.DataFrame({
        'run_id': run_id,
        'bar': bar,
        'high': high,
    }).dropna(subset=['run_id'])
    if stats.empty:
        return run_id, pd.Series(dtype=float), pd.Series(dtype=float)
    grouped = stats.groupby('run_id')
    return (run_id,
            grouped['bar'].max(),
            grouped['high'].max())


def _macd2_red_peak_divergence_series(high, bar):
    """本轮红柱峰值低于上一轮，且本轮价格高点高于上一轮高点。"""
    run_id, bar_peaks, price_highs = _macd2_red_runs(high, bar)
    last_run = run_id.ffill()
    prev_run = last_run - 1
    # 当前红柱段使用截至当日的累计峰值，避免引用未来数据
    cur_bar_peak = bar.groupby(run_id).cummax()
    cur_price_high = high.groupby(run_id).cummax()
    if len(cur_bar_peak) == len(bar):
        cur_bar_peak = cur_bar_peak.reindex(bar.index).ffill()
        cur_price_high = cur_price_high.reindex(high.index).ffill()
    else:
        cur_bar_peak = last_run.map(bar_peaks)
        cur_price_high = last_run.map(price_highs)
    prev_bar_peak = prev_run.map(bar_peaks)
    prev_price_high = prev_run.map(price_highs)
    return ((cur_bar_peak < prev_bar_peak)
            & (cur_price_high > prev_price_high)).fillna(False)


def _macd2_red_peak_divergence_at(high, bar, pos):
    """单日版本：本轮红柱峰值低于上一轮，且本轮价格高点高于上一轮高点。"""
    try:
        pos = int(pos)
        if pos < 0 or len(bar) == 0:
            return False
        end = pos
        while end >= 0 and not (float(bar.iloc[end]) > 0):
            end -= 1
        if end < 0:
            return False
        start = end
        while start >= 0 and float(bar.iloc[start]) > 0:
            start -= 1
        start += 1
        prev_end = start - 1
        while prev_end >= 0 and not (float(bar.iloc[prev_end]) > 0):
            prev_end -= 1
        if prev_end < 0:
            return False
        prev_start = prev_end
        while prev_start >= 0 and float(bar.iloc[prev_start]) > 0:
            prev_start -= 1
        prev_start += 1
        cur_peak = float(bar.iloc[start:end + 1].max())
        prev_peak = float(bar.iloc[prev_start:prev_end + 1].max())
        cur_high = float(high.iloc[start:end + 1].max())
        prev_high = float(high.iloc[prev_start:prev_end + 1].max())
        return cur_peak < prev_peak and cur_high > prev_high
    except Exception:
        return False


def _macd1_prior_rebound_at(dif, pos, lookback=10):
    """死叉前 DIF 曾在零轴下方反弹但未突破零轴。"""
    try:
        pos = int(pos)
        if pos < 2:
            return False
        start = max(0, pos - int(lookback))
        prior = dif.iloc[start:pos]
        if len(prior) < 2:
            return False
        low = float(prior.min())
        high = float(prior.max())
        return (high < 0 and high > low
                and float(prior.iloc[-1]) > low)
    except Exception:
        return False


def _rsi14_values(df):
    """优先复用预热期已计算的 RSI14 列。"""
    if 'RSI14' in df.columns:
        return df['RSI14']
    return calc_rsi(df, 14)


def _kdj_values(df):
    """优先复用预热期已计算的 KDJ 列。"""
    if 'KDJ_K' in df.columns and 'KDJ_D' in df.columns:
        return df['KDJ_K'], df['KDJ_D']
    kdj = calc_kdj(df)
    return kdj['K'], kdj['D']


def _kdj_j_values(df):
    """优先复用预热期已计算的 KDJ_J 列。"""
    if 'KDJ_J' in df.columns:
        return df['KDJ_J']
    return calc_kdj(df)['J']


def _sar_values(df):
    """优先复用预热期已计算的 SAR 列。"""
    if 'SAR' in df.columns:
        return pd.to_numeric(df['SAR'], errors='coerce')
    return calc_sar(df)


_CONDITION_SWITCHES = '111111'


def set_condition_switches(value='111111'):
    """设置六组条件开关：买白/买黑/卖白/卖黑/全局买黑/全局卖黑。"""
    global _CONDITION_SWITCHES
    text = str(value if value is not None else '111111').strip()
    parts = [p.strip() for p in text.split(',') if p.strip()]
    if len(parts) == 1 and len(parts[0]) == 6:
        digits = list(parts[0])
    elif len(parts) == 6:
        digits = parts
    else:
        raise ValueError('--switch 需要6位0/1，或逗号分隔6个0/1')
    if any(d not in ('0', '1') for d in digits):
        raise ValueError('--switch 仅允许0/1')
    _CONDITION_SWITCHES = ''.join(digits)


def _condition_switch(index):
    return bool(_CONDITION_SWITCHES[index] == '1')


def _buy_conditions(base, whitelist=None, blacklist=None):
    return _apply_condition_groups(
        base,
        whitelist=whitelist if _condition_switch(0) else None,
        blacklist=blacklist if _condition_switch(1) else None)


def _sell_conditions(base, whitelist=None, blacklist=None):
    return _apply_condition_groups(
        base,
        whitelist=whitelist if _condition_switch(2) else None,
        blacklist=blacklist if _condition_switch(3) else None)


def _composite_score_series(df):
    """BOMA 全局黑名单使用的综合评分序列（缓存到 df.attrs）。"""
    cached = df.attrs.get('_boma_signal_score_series')
    if cached is not None:
        return cached
    try:
        from core.signal_score import compute_signal_score_series
        scores = compute_signal_score_series(df)
    except Exception:
        scores = pd.Series(0, index=df.index, dtype=int)
    df.attrs['_boma_signal_score_series'] = scores
    return scores


def _align_state_series(df, states):
    if states is None or len(states) == 0:
        return None
    try:
        aligned = states.reindex(df.index, method='ffill')
    except Exception:
        return None
    return aligned if len(aligned) and aligned.notna().any() else None


def _index_market_states(df, hs300_states=None, zz1000_states=None):
    """返回沪深300、中证1000两套与 df 对齐的趋势状态。"""
    if hs300_states is None:
        hs300_states = df.attrs.get('market_states_hs300')
    if zz1000_states is None:
        zz1000_states = df.attrs.get('market_states_zz1000')
    return (_align_state_series(df, hs300_states),
            _align_state_series(df, zz1000_states))


def _global_buy_blacklist_series(df, kdj_d=None, kdj_j=None,
                                 boll_upper=None, rsi14=None,
                                 hs300_states=None, zz1000_states=None,
                                 stock_states=None, score_series=None):
    """全局买入黑名单：任意一条成立即禁止 BOMA 所有买入信号。"""
    if not _condition_switch(4):
        return []
    if kdj_d is None:
        kdj_d = _kdj_values(df)[1]
    if kdj_j is None:
        kdj_j = _kdj_j_values(df)
    if boll_upper is None:
        boll_upper = _bollinger_values(df)[0]
    if rsi14 is None:
        rsi14 = _rsi14_values(df)
    if score_series is None:
        score_series = _composite_score_series(df)
    hs300_states, zz1000_states = _index_market_states(
        df, hs300_states, zz1000_states)
    if stock_states is None:
        stock_states = _get_stock_states(df)
    if stock_states is not None and len(stock_states) > 0:
        try:
            stock_states = stock_states.reindex(df.index, method='ffill')
        except Exception:
            stock_states = None
    all_bear = ((hs300_states == '跌势') & (zz1000_states == '跌势')
                & (stock_states == '跌势')
                if (hs300_states is not None and zz1000_states is not None
                    and stock_states is not None)
                else pd.Series(False, index=df.index))
    close = pd.to_numeric(df['close'], errors='coerce')
    return [
        (kdj_d > 85) & (kdj_j > 100),
        pd.to_numeric(rsi14, errors='coerce') > 85,
        close > boll_upper * 1.05,
        all_bear,
    ]


def _global_sell_blacklist_series(df, hs300_states=None, zz1000_states=None,
                                  stock_states=None, score_series=None):
    """全局卖出黑名单：任意一条成立即禁止 BOMA 所有卖出信号。"""
    if not _condition_switch(5):
        return []
    if score_series is None:
        score_series = _composite_score_series(df)
    hs300_states, zz1000_states = _index_market_states(
        df, hs300_states, zz1000_states)
    if stock_states is None:
        stock_states = _get_stock_states(df)
    if stock_states is not None and len(stock_states) > 0:
        try:
            stock_states = stock_states.reindex(df.index, method='ffill')
        except Exception:
            stock_states = None
    all_up = ((hs300_states == '涨势') & (zz1000_states == '涨势')
              & (stock_states == '涨势')
              if (hs300_states is not None and zz1000_states is not None
                  and stock_states is not None)
              else pd.Series(False, index=df.index))
    return [
        score_series > 5,
        all_up,
    ]


def _apply_condition_groups(base, whitelist=None, blacklist=None):
    """按“基础条件 / 白名单 / 黑名单”评估信号条件。

    - base：基础条件，必须全部满足（调用方已将多个基础条件用 AND 合并）；
    - whitelist：增强确认条件，至少满足一半（向上取整）的条件；为空表示不限制；
    - blacklist：排除条件，任意一个满足即阻止信号；为空表示不排除。

    支持传入 bool 或 pd.Series，返回相同类型。
    """
    def _as_list(items):
        if items is None:
            return []
        if isinstance(items, (list, tuple, set)):
            return list(items)
        return [items]

    if isinstance(base, pd.Series):
        out = base.fillna(False).astype(bool)
        whitelist = [c for c in _as_list(whitelist) if c is not None]
        if whitelist:
            count = pd.Series(0, index=out.index, dtype=int)
            for cond in whitelist:
                if isinstance(cond, pd.Series):
                    c = cond.reindex(out.index, fill_value=False)
                    c = c.fillna(False).astype(bool)
                else:
                    c = pd.Series(bool(cond), index=out.index, dtype=bool)
                count = count + c.astype(int)
            needed = (len(whitelist) + 1) // 2
            out = out & (count >= needed)
        for cond in _as_list(blacklist):
            if cond is None:
                continue
            if isinstance(cond, pd.Series):
                c = cond.reindex(out.index, fill_value=False)
                c = c.fillna(False).astype(bool)
            else:
                c = pd.Series(bool(cond), index=out.index, dtype=bool)
            out = out & ~c
        return out

    out = bool(base)
    if whitelist is not None:
        conds = [bool(c) for c in _as_list(whitelist) if c is not None]
        if conds:
            needed = (len(conds) + 1) // 2
            out = out and sum(conds) >= needed
    if blacklist is not None:
        conds = [bool(c) for c in _as_list(blacklist) if c is not None]
        if conds:
            out = out and not any(conds)
    return out


def _get_stock_states(df):
    """个股趋势状态序列（优先复用 df.attrs 缓存）。"""
    states = df.attrs.get('stock_trend_states')
    if states is not None and len(states) > 0:
        try:
            return states.reindex(df.index, method='ffill')
        except Exception:
            return None
    try:
        from core.market_trend import classify_stock_trend_series
        states = classify_stock_trend_series(df)
        df.attrs['stock_trend_states'] = states
        return states.reindex(df.index, method='ffill')
    except Exception:
        return None


class BOMAStrategy(Strategy):
    """BOLL 与 MACD 组合策略。"""

    integrates_buy_filter = True
    skip_market_regime = True

    def __init__(self, boll_period=20, boll_std=2, macd_fast=12,
                 macd_slow=26, macd_signal=9, name='BOMA',
                 use_atr_stop=False):
        super().__init__(name=name)
        self.use_atr_stop = bool(use_atr_stop)
        self.atr_stop_multiplier = 2.5
        self.boll_period = boll_period
        self.boll_std = boll_std
        self.macd_fast = macd_fast
        self.macd_slow = macd_slow
        self.macd_signal = macd_signal

    def latest_signal_reasons(self, df, signals):
        """返回最新信号实际触发的条件名列表（用于 analyze/scan 报告）。"""
        if df is None or len(df) == 0 or signals is None or len(signals) == 0:
            return []
        try:
            pos = len(df) - 1
            value = float(signals.iloc[-1])
            if value == 0:
                return []
            close = pd.to_numeric(df['close'], errors='coerce')
            c = float(close.iloc[pos])
            upper, middle, lower = _bollinger_values(
                df, period=self.boll_period, std=self.boll_std)
            dif, dea, bar = _macd_values(
                df, fast=self.macd_fast, slow=self.macd_slow,
                signal=self.macd_signal)
            rsi6 = calc_rsi(df, 6)
            rsi12 = calc_rsi(df, 12)
            ma5 = df['MA5'] if 'MA5' in df.columns else close.rolling(5).mean()
            rsi_order = rsi6.iloc[pos] > rsi12.iloc[pos]
            price_above_ma5 = c > float(ma5.iloc[pos])
            price_below_ma5 = c < float(ma5.iloc[pos])
            rsi14 = _rsi14_values(df)
            kdj_k, kdj_d = _kdj_values(df)
            kdj_j = _kdj_j_values(df)
            _lower = float(lower.iloc[pos])
            _middle = float(middle.iloc[pos])
            _upper = float(upper.iloc[pos])
            boll_near_lower = c < _lower + (_middle - _lower) / 2
            boll_near_upper = c > _upper - (_upper - _middle) / 2
            ma20 = df['MA20'] if 'MA20' in df.columns else close.rolling(20).mean()
            ma60 = df['MA60'] if 'MA60' in df.columns else close.rolling(60).mean()
            ma20_val = float(ma20.iloc[pos])
            ma20_prev = (float(ma20.iloc[pos - 1]) if pos > 0 else None)
            ma20_prev2 = (float(ma20.iloc[pos - 2]) if pos > 1 else None)
            bias20_val = ((c - ma20_val) / ma20_val) if ma20_val != 0 else None
            bias_range = (bias20_val is not None
                          and -0.10 < bias20_val < 0.0)
            vol_col = ('volume' if 'volume' in df.columns
                       else ('Volume' if 'Volume' in df.columns else None))
            if vol_col is not None:
                volume = pd.to_numeric(df[vol_col], errors='coerce')
                vol_ma5 = volume.rolling(5).mean()
                vol_ok = (pd.notna(volume.iloc[pos])
                          and pd.notna(vol_ma5.iloc[pos])
                          and float(volume.iloc[pos]) > float(vol_ma5.iloc[pos]))
            else:
                vol_ok = False
            market_states = df.attrs.get('market_states')
            if market_states is not None and len(market_states) > 0:
                try:
                    market_states = market_states.reindex(df.index, method='ffill')
                except Exception:
                    market_states = None
            state = (market_states.iloc[pos] if market_states is not None else None)
            mkt_bull = state == '涨势'
            mkt_prev = (market_states.iloc[pos - 1]
                        if market_states is not None and pos > 0 else None)
            mkt_enter_bear = (state == '跌势' and pd.notna(mkt_prev)
                              and mkt_prev != '跌势')
            st_states = _get_stock_states(df)
            stk_state = (st_states.iloc[pos]
                         if st_states is not None and len(st_states) > pos
                         else None)
            stk_prev = (st_states.iloc[pos - 1]
                        if st_states is not None and len(st_states) > pos > 0
                        else None)
            stk_enter_bull = (stk_state == '涨势' and pd.notna(stk_prev)
                              and stk_prev != '涨势')
            stk_enter_bear = (stk_state == '跌势' and pd.notna(stk_prev)
                              and stk_prev != '跌势')

            reasons = []
            if value < 0:
                _score_series = _composite_score_series(df)
                _sell_black = _global_sell_blacklist_series(
                    df, stock_states=st_states, score_series=_score_series)
                if any(bool(mask.iloc[pos]) for mask in _sell_black):
                    return []
            if value > 0 and any(
                    bool(mask.iloc[pos])
                    for mask in _global_buy_blacklist_series(
                        df, kdj_d=kdj_d, kdj_j=kdj_j,
                        boll_upper=upper,
                        stock_states=st_states)):
                return []
            if value > 0:
                lower_rebound = (close.iloc[pos - 1] <= lower.iloc[pos - 1]
                                 and c > float(lower.iloc[pos]))
                red_bar = bar.iloc[pos] > 0
                green_short_1 = (bar.iloc[pos] < 0 and bar.iloc[pos - 1] < 0
                                 and bar.iloc[pos] > bar.iloc[pos - 1])
                bar_ok = red_bar or green_short_1
                golden = (dif.iloc[pos - 1] <= dea.iloc[pos - 1]
                          and dif.iloc[pos] > dea.iloc[pos])
                adx = (df['ADX14'] if 'ADX14' in df.columns
                       else calc_adx(df)['ADX'])
                pdi = df['PLUS_DI'] if 'PLUS_DI' in df.columns else calc_adx(df)['PLUS_DI']
                mdi = df['MINUS_DI'] if 'MINUS_DI' in df.columns else calc_adx(df)['MINUS_DI']
                adxr = calc_adxr(df)
                cross_up = (pdi.iloc[pos - 1] <= mdi.iloc[pos - 1]
                            and pdi.iloc[pos] > mdi.iloc[pos])
                boll_blacklist = False
                if (pos > 1 and ma20_prev is not None
                        and ma20_prev2 is not None
                        and pd.notna(ma20_val) and pd.notna(ma20_prev)
                        and pd.notna(ma20_prev2)):
                    boll_blacklist = (adx.iloc[pos] > 30
                                      and ma20_val < ma20_prev
                                      and (ma20_prev - ma20_val)
                                      > (ma20_prev2 - ma20_prev))
                boll_whitelist = False
                if (pos > 0 and pd.notna(upper.iloc[pos - 1])
                        and pd.notna(middle.iloc[pos - 1])):
                    boll_whitelist = (
                        (float(upper.iloc[pos]) - float(upper.iloc[pos - 1]))
                        >= (float(middle.iloc[pos])
                            - float(middle.iloc[pos - 1])))
                buy_boll_base = lower_rebound
                if (_sw_enabled(SIGNAL_BOLL_BUY)
                        and _buy_conditions(
                            buy_boll_base,
                            whitelist=[bar.iloc[pos] > bar.iloc[pos - 1],
                                       price_above_ma5,
                                       adx.iloc[pos] > 20 and pdi.iloc[pos] > mdi.iloc[pos],
                                       dif.iloc[pos] > 0],
                            blacklist=[boll_blacklist])):
                    reasons.append(boma_signal_reason(SIGNAL_BOLL_BUY))

                buy_macd1_base = golden and dif.iloc[pos] >= 0
                buy_macd1_whitelist = [
                    adx.iloc[pos] > 20 and pdi.iloc[pos] > mdi.iloc[pos],
                ]
                if (_sw_enabled(SIGNAL_MACD1_BUY)
                        and _buy_conditions(
                            buy_macd1_base,
                            whitelist=buy_macd1_whitelist,
                            blacklist=[adx.iloc[pos] < 20,
                                       c < ma20_val])):
                    reasons.append(boma_signal_reason(SIGNAL_MACD1_BUY))

                macd2_golden_prev = (
                    pos >= 2
                    and dif.iloc[pos - 2] <= dea.iloc[pos - 2]
                    and dif.iloc[pos - 1] > dea.iloc[pos - 1])
                buy_macd2_base = (macd2_golden_prev
                                  and dif.iloc[pos - 1] < 0)
                bar_up_2 = (pos >= 2
                            and bar.iloc[pos] > bar.iloc[pos - 1]
                            and bar.iloc[pos - 1] > bar.iloc[pos - 2])
                di_turn = (pos > 0
                           and adx.iloc[pos] > 20
                           and mdi.iloc[pos] < mdi.iloc[pos - 1]
                           and pdi.iloc[pos] > pdi.iloc[pos - 1])
                if (_sw_enabled(SIGNAL_MACD2_BUY)
                        and _buy_conditions(
                            buy_macd2_base,
                            whitelist=[bar_up_2, vol_ok, di_turn],
                            blacklist=[c < ma20_val,
                                       adx.iloc[pos] < 20])):
                    reasons.append(boma_signal_reason(SIGNAL_MACD2_BUY))

                buy_adx_base = (adx.iloc[pos] > 25 and cross_up
                                and adxr.iloc[pos] > adx.iloc[pos]
                                and price_above_ma5)
                if (_sw_enabled(SIGNAL_ADX_BUY)
                        and _buy_conditions(
                            buy_adx_base, whitelist=[], blacklist=[])):
                    reasons.append(boma_signal_reason(SIGNAL_ADX_BUY))

                buy_trend_base = (mkt_bull and stk_enter_bull
                                  and adxr.iloc[pos] <= adx.iloc[pos]
                                  and c < float(upper.iloc[pos])
                                  and rsi14.iloc[pos] < 80)
                if (_sw_enabled(SIGNAL_TREND_BUY)
                        and _buy_conditions(
                            buy_trend_base, whitelist=[],
                            blacklist=[adx.iloc[pos] < 20])):
                    reasons.append(boma_signal_reason(SIGNAL_TREND_BUY))

                kdj_golden = (kdj_k.iloc[pos - 1] <= kdj_d.iloc[pos - 1]
                              and kdj_k.iloc[pos] > kdj_d.iloc[pos])
                buy_kdj_base = kdj_golden
                kdj_buy_whitelist = False
                if pos >= 20:
                    low = pd.to_numeric(df['low'], errors='coerce')
                    kdj_buy_whitelist = (
                        kdj_k.iloc[pos] < 20
                        and low.iloc[pos]
                        < low.iloc[pos - 20:pos].min()
                        and kdj_k.iloc[pos]
                        >= kdj_k.iloc[pos - 20:pos].min())
                kdj_buy_whitelist2 = False
                if pos >= 2:
                    kdj_buy_whitelist2 = (
                        kdj_k.iloc[pos - 2:pos + 1].max() > 60
                        and 40 < kdj_k.iloc[pos] < 60
                        and adx.iloc[pos] > 20
                        and pdi.iloc[pos] >= mdi.iloc[pos]
                        and pdi.iloc[pos] > pdi.iloc[pos - 1])
                if (_sw_enabled(SIGNAL_KDJ_BUY)
                        and _buy_conditions(
                            buy_kdj_base,
                            whitelist=[kdj_buy_whitelist,
                                       kdj_buy_whitelist2],
                            blacklist=[])):
                    reasons.append(boma_signal_reason(SIGNAL_KDJ_BUY))
                sar = _sar_values(df)
                buy_sar_base = (pos >= 2
                                and close.iloc[pos - 2] < sar.iloc[pos - 2]
                                and close.iloc[pos - 1] >= sar.iloc[pos - 1]
                                and c >= sar.iloc[pos])
                buy_sar_whitelist = [
                    pos > 0 and adx.iloc[pos - 1] > 20
                    and pdi.iloc[pos - 1] < mdi.iloc[pos - 1]
                    and close.iloc[pos - 1] < float(ma60.iloc[pos - 1]),
                ]
                if (_sw_enabled(SIGNAL_SAR_BUY)
                        and _buy_conditions(
                            buy_sar_base, whitelist=buy_sar_whitelist,
                            blacklist=[])):
                    reasons.append(boma_signal_reason(SIGNAL_SAR_BUY))
            else:
                adx = (df['ADX14'] if 'ADX14' in df.columns
                       else calc_adx(df)['ADX'])
                pdi = df['PLUS_DI'] if 'PLUS_DI' in df.columns else calc_adx(df)['PLUS_DI']
                mdi = df['MINUS_DI'] if 'MINUS_DI' in df.columns else calc_adx(df)['MINUS_DI']
                upper_pullback = (pos > 0
                                  and close.iloc[pos - 1] >= upper.iloc[pos - 1]
                                  and c < float(upper.iloc[pos]))
                break_mid = (pos > 0
                             and close.iloc[pos - 1] >= middle.iloc[pos - 1]
                             and c < float(middle.iloc[pos]))
                adx_falling = pos > 0 and adx.iloc[pos] < adx.iloc[pos - 1]
                dif_falling = pos > 0 and dif.iloc[pos] < dif.iloc[pos - 1]
                is_bull = stk_state == '涨势'
                is_nonbull = stk_state in ('震荡', '跌势')
                macd_red_bar_up = (pos > 0 and bar.iloc[pos] > 0
                                   and bar.iloc[pos] > bar.iloc[pos - 1])
                sell_boll1_base = break_mid
                sell_boll1_whitelist = (
                    pos > 0
                    and middle.iloc[pos] <= middle.iloc[pos - 1]
                    and vol_col is not None
                    and pd.notna(volume.iloc[pos])
                    and pd.notna(vol_ma5.iloc[pos])
                    and float(volume.iloc[pos])
                    >= 1.2 * float(vol_ma5.iloc[pos]))
                if (_sw_enabled(SIGNAL_BOLL1_SELL)
                        and _sell_conditions(
                            sell_boll1_base,
                            whitelist=[sell_boll1_whitelist],
                            blacklist=[])):
                    reasons.append(boma_signal_reason(SIGNAL_BOLL1_SELL))

                sell_boll2_base = is_nonbull and upper_pullback and dif_falling
                if (_sw_enabled(SIGNAL_BOLL2_SELL)
                        and _sell_conditions(
                            sell_boll2_base, whitelist=[],
                            blacklist=[macd_red_bar_up])):
                    reasons.append(boma_signal_reason(SIGNAL_BOLL2_SELL))

                death = (dif.iloc[pos - 1] >= dea.iloc[pos - 1]
                         and dif.iloc[pos] < dea.iloc[pos])
                atr = (df['ATR14'] if 'ATR14' in df.columns
                       else calc_atr(df))
                high = pd.to_numeric(df['high'], errors='coerce')
                low = pd.to_numeric(df['low'], errors='coerce')
                sell_macd1_base = (
                    death
                    and -0.5 * float(atr.iloc[pos])
                    < dif.iloc[pos] < 0)
                sell_macd1_whitelist = (
                    c < float(ma60.iloc[pos])
                    and pos >= 5
                    and ma60.iloc[pos] < ma60.iloc[pos - 5])
                sell_macd1_whitelist2 = (
                    adx.iloc[pos] > 25 and pdi.iloc[pos] < mdi.iloc[pos])
                sell_macd1_whitelist3 = False
                if pos >= 10:
                    win_high = high.iloc[pos - 10:pos]
                    win_ma60 = ma60.iloc[pos - 10:pos]
                    rebound_high = win_high.max()
                    sell_macd1_whitelist3 = (
                        pd.notna(rebound_high)
                        and float(rebound_high) > float(close.iloc[pos - 10])
                        and bool((win_high < win_ma60).all()))
                day_range = high.iloc[pos] - low.iloc[pos]
                sell_macd1_whitelist4 = (
                    pd.notna(day_range)
                    and float(day_range) > 0
                    and (c - float(low.iloc[pos]))
                    <= 0.2 * float(day_range))
                sell_macd1_blacklist = False
                if pos >= 5:
                    sell_macd1_blacklist = (
                        low.iloc[pos] < low.iloc[pos - 5:pos].min()
                        and dif.iloc[pos]
                        >= dif.iloc[pos - 5:pos].min())
                sell_macd1_blacklist2 = (
                    rsi14.iloc[pos] < 30
                    and kdj_j.iloc[pos] < 0)
                if (_sw_enabled(SIGNAL_MACD_SELL)
                        and _sw_enabled(SIGNAL_MACD1_SELL)
                        and _sell_conditions(
                            sell_macd1_base,
                            whitelist=[sell_macd1_whitelist,
                                       sell_macd1_whitelist2,
                                       sell_macd1_whitelist3,
                                       sell_macd1_whitelist4],
                            blacklist=[sell_macd1_blacklist,
                                       sell_macd1_blacklist2])):
                    reasons.append(boma_signal_reason(SIGNAL_MACD1_SELL))

                sell_macd2_base = death and dif.iloc[pos] > 0
                high = pd.to_numeric(df['high'], errors='coerce')
                atr = (df['ATR14'] if 'ATR14' in df.columns
                       else calc_atr(df))
                sell_macd2_whitelist = False
                for t in range(max(20, pos - 2), pos + 1):
                    if high.iloc[t] > high.iloc[t - 20:t].max():
                        if (dif.iloc[t] <= dif.iloc[t - 20:t].max()
                                or bar.iloc[t] <= bar.iloc[t - 20:t].max()):
                            sell_macd2_whitelist = True
                            break
                sell_macd2_blacklist2 = (
                    adx.iloc[pos] > 25 and pdi.iloc[pos] > mdi.iloc[pos])
                sell_macd2_whitelist2 = _macd2_red_peak_divergence_at(
                    high, bar, pos)
                sell_macd2_whitelist3 = (
                    pos >= 3
                    and bar.iloc[pos - 3] > bar.iloc[pos - 2]
                    > bar.iloc[pos - 1])
                if (_sw_enabled(SIGNAL_MACD_SELL)
                        and _sw_enabled(SIGNAL_MACD2_SELL)
                        and _sell_conditions(
                            sell_macd2_base,
                            whitelist=[sell_macd2_whitelist,
                                       sell_macd2_whitelist2,
                                       sell_macd2_whitelist3],
                            blacklist=[sell_macd2_blacklist2])):
                    reasons.append(boma_signal_reason(SIGNAL_MACD2_SELL))

                sell_trend_base = (state == '跌势' and stk_enter_bear)
                sell_trend_blacklist = [
                    c < float(lower.iloc[pos]),
                    rsi14.iloc[pos] < 20,
                ]
                if (_sw_enabled(SIGNAL_TREND_SELL)
                        and _sell_conditions(
                            sell_trend_base, whitelist=[],
                            blacklist=sell_trend_blacklist)):
                    reasons.append(boma_signal_reason(SIGNAL_TREND_SELL))

                kdj_death = (kdj_k.iloc[pos - 1] >= kdj_d.iloc[pos - 1]
                             and kdj_k.iloc[pos] < kdj_d.iloc[pos])
                sell_kdj_base = kdj_death
                sell_kdj_whitelist = False
                if pos >= 20:
                    high = pd.to_numeric(df['high'], errors='coerce')
                    sell_kdj_whitelist = (
                        kdj_k.iloc[pos] > 80
                        and high.iloc[pos]
                        > high.iloc[pos - 20:pos].max()
                        and kdj_k.iloc[pos]
                        <= kdj_k.iloc[pos - 20:pos].max())
                if (_sw_enabled(SIGNAL_KDJ_SELL)
                        and _sell_conditions(
                            sell_kdj_base,
                            whitelist=[sell_kdj_whitelist],
                            blacklist=[])):
                    reasons.append(boma_signal_reason(SIGNAL_KDJ_SELL))
                sar = _sar_values(df)
                sell_sar_base = (
                    (pos >= 1
                     and close.iloc[pos - 1] > sar.iloc[pos - 1]
                     and c < sar.iloc[pos] * 0.95)
                    or (pos >= 2
                        and close.iloc[pos - 2] > sar.iloc[pos - 2]
                        and sar.iloc[pos - 1] * 0.95
                        <= close.iloc[pos - 1]
                        < sar.iloc[pos - 1]
                        and c < sar.iloc[pos]))
                sell_sar_whitelist = (
                    pos >= 1
                    and adx.iloc[pos] > 20
                    and pdi.iloc[pos - 1] > mdi.iloc[pos - 1]
                    and c < float(ma20.iloc[pos]))
                if (_sw_enabled(SIGNAL_SAR_SELL)
                        and _sell_conditions(
                            sell_sar_base,
                            whitelist=[sell_sar_whitelist],
                            blacklist=[])):
                    reasons.append(boma_signal_reason(SIGNAL_SAR_SELL))
                if (self.use_atr_stop and _sw_enabled(SIGNAL_ATR_SELL)):
                    last_sell = None
                    for j in range(pos - 1, -1, -1):
                        if float(signals.iloc[j]) < 0:
                            last_sell = j
                            break
                    start = 0 if last_sell is None else last_sell + 1
                    entry = None
                    for j in range(start, pos):
                        if float(signals.iloc[j]) > 0:
                            entry = j
                            break
                    if entry is not None:
                        atr = (df['ATR14'] if 'ATR14' in df.columns
                               else calc_atr(df))
                        states = st_states
                        if states is not None and len(states) > 0:
                            try:
                                states = states.reindex(df.index, method='ffill')
                            except Exception:
                                states = None
                        stop_price = None
                        for j in range(entry, pos + 1):
                            stock_state = (states.iloc[j]
                                           if states is not None else None)
                            mult = adjust_atr_stop_multiplier(
                                self.atr_stop_multiplier, stock_state)
                            stop_price = update_atr_trailing_stop(
                                close.iloc[j], atr.iloc[j], stop_price,
                                multiplier=mult)
                        entry_peak = float(close.iloc[entry:pos + 1].max())
                        max_dd = ((entry_peak - c) / entry_peak
                                  if entry_peak > 0 else 0.0)
                        atr_base = (stop_price is not None
                                    and (c < stop_price
                                         or max_dd > ATR_MAX_DRAWDOWN)
                                    and c > float(lower.iloc[pos]))
                        if _apply_condition_groups(
                                atr_base, whitelist=[], blacklist=[]):
                            reasons.append(boma_signal_reason(SIGNAL_ATR_SELL))
            return reasons
        except Exception:
            return []

    def generate_signals(self, df):
        """生成 BOMA 买入/卖出信号。"""
        close = df['close']
        upper, middle, lower = _bollinger_values(
            df, period=self.boll_period, std=self.boll_std)
        dif, dea, bar = _macd_values(
            df, fast=self.macd_fast, slow=self.macd_slow,
            signal=self.macd_signal)
        rsi6 = calc_rsi(df, 6)
        rsi12 = calc_rsi(df, 12)
        rsi14 = _rsi14_values(df)
        kdj_k, kdj_d = _kdj_values(df)
        kdj_j = _kdj_j_values(df)
        adx = df['ADX14'] if 'ADX14' in df.columns else calc_adx(df)['ADX']
        adxr = calc_adxr(df)
        plus_di = df['PLUS_DI'] if 'PLUS_DI' in df.columns else calc_adx(df)['PLUS_DI']
        minus_di = df['MINUS_DI'] if 'MINUS_DI' in df.columns else calc_adx(df)['MINUS_DI']
        rsi_order = rsi6 > rsi12
        ma5 = df['MA5'] if 'MA5' in df.columns else close.rolling(5).mean()
        price_above_ma5 = close > ma5
        ma20 = df['MA20'] if 'MA20' in df.columns else close.rolling(20).mean()
        ma60 = df['MA60'] if 'MA60' in df.columns else close.rolling(60).mean()
        sar = _sar_values(df)
        bias20 = (close - ma20) / ma20.where(ma20 != 0)
        bias_range = (bias20 > -0.10) & (bias20 < 0)
        ma20_drop = ma20.shift(1) - ma20
        boll_blacklist = ((adx > 30)
                          & (ma20 < ma20.shift(1))
                          & (ma20_drop > ma20_drop.shift(1)))
        boll_whitelist = ((upper - upper.shift(1))
                          >= (middle - middle.shift(1)))
        boll_near_lower = close < lower + (middle - lower) / 2
        boll_near_upper = close > upper - (upper - middle) / 2
        adx_gt20 = adx > 20
        adx_lt25 = adx < 25
        pdi_gt_mdi = plus_di > minus_di
        vol_col = ('volume' if 'volume' in df.columns
                   else ('Volume' if 'Volume' in df.columns else None))
        if vol_col is not None:
            volume = pd.to_numeric(df[vol_col], errors='coerce')
            vol_above_ma5 = volume > volume.rolling(5).mean()
            vol_ge_1_2_ma5 = volume >= 1.2 * volume.rolling(5).mean()
            vol_gt_1_2_ma5 = volume > 1.2 * volume.rolling(5).mean()
        else:
            vol_above_ma5 = pd.Series(False, index=df.index)
            vol_ge_1_2_ma5 = pd.Series(False, index=df.index)
            vol_gt_1_2_ma5 = pd.Series(False, index=df.index)

        market_states = df.attrs.get('market_states')
        if market_states is not None and len(market_states) > 0:
            try:
                market_states = market_states.reindex(df.index, method='ffill')
            except Exception:
                market_states = None
        else:
            market_states = None
        if market_states is not None:
            mkt_bull = market_states == '涨势'
            mkt_bear = market_states == '跌势'
            mkt_enter_bear = (mkt_bear
                              & market_states.shift(1).notna()
                              & (market_states.shift(1) != '跌势'))
        else:
            mkt_bull = pd.Series(False, index=df.index)
            mkt_bear = pd.Series(False, index=df.index)
            mkt_enter_bear = pd.Series(False, index=df.index)

        lower_rebound = ((close.shift(1) <= lower.shift(1))
                         & (close > lower))
        upper_pullback = ((close.shift(1) >= upper.shift(1))
                          & (close < upper))

        red_bar = bar > 0
        green_bar = bar < 0
        green_shortening_1 = (green_bar & (bar.shift(1) < 0)
                              & (bar > bar.shift(1)))
        bar_ok = red_bar | green_shortening_1

        golden_cross = ((dif.shift(1) <= dea.shift(1)) & (dif > dea))
        death_cross = ((dif.shift(1) >= dea.shift(1)) & (dif < dea))
        di_cross_up = ((plus_di.shift(1) <= minus_di.shift(1))
                       & (plus_di > minus_di))
        di_cross_down = ((plus_di.shift(1) >= minus_di.shift(1))
                         & (plus_di < minus_di))
        kdj_golden_cross = ((kdj_k.shift(1) <= kdj_d.shift(1))
                            & (kdj_k > kdj_d))
        kdj_death_cross = ((kdj_k.shift(1) >= kdj_d.shift(1))
                           & (kdj_k < kdj_d))

        st_states = _get_stock_states(df)
        if st_states is not None:
            st_enter_bull = ((st_states == '涨势')
                             & st_states.shift(1).notna()
                             & (st_states.shift(1) != '涨势'))
            st_enter_bear = ((st_states == '跌势')
                             & st_states.shift(1).notna()
                             & (st_states.shift(1) != '跌势'))
        else:
            st_enter_bull = pd.Series(False, index=df.index)
            st_enter_bear = pd.Series(False, index=df.index)

        buy_boll_base = lower_rebound
        buy_boll = (_buy_conditions(
                        buy_boll_base,
                        whitelist=[bar > bar.shift(1), price_above_ma5,
                                   adx_gt20 & pdi_gt_mdi, dif > 0],
                        blacklist=[boll_blacklist])
                    if _sw_enabled(SIGNAL_BOLL_BUY)
                    else pd.Series(False, index=df.index))

        buy_macd1_base = golden_cross & (dif >= 0)
        buy_macd1 = (_buy_conditions(
                         buy_macd1_base,
                         whitelist=[adx_gt20 & pdi_gt_mdi],
                         blacklist=[adx < 20, close < ma20])
                     if _sw_enabled(SIGNAL_MACD1_BUY)
                     else pd.Series(False, index=df.index))

        buy_macd2_base = (golden_cross.shift(1) & (dif.shift(1) < 0))
        macd2_bar_up = ((bar > bar.shift(1))
                        & (bar.shift(1) > bar.shift(2)))
        macd2_di_turn = ((adx > 20)
                         & (minus_di < minus_di.shift(1))
                         & (plus_di > plus_di.shift(1)))
        buy_macd2 = (_buy_conditions(
                         buy_macd2_base,
                         whitelist=[macd2_bar_up, vol_above_ma5,
                                    macd2_di_turn],
                         blacklist=[close < ma20, adx < 20])
                     if _sw_enabled(SIGNAL_MACD2_BUY)
                     else pd.Series(False, index=df.index))

        buy_adx_base = ((adx > 25) & di_cross_up & (adxr > adx)
                        & price_above_ma5)
        buy_adx = (_buy_conditions(
                       buy_adx_base, whitelist=[], blacklist=[])
                   if _sw_enabled(SIGNAL_ADX_BUY)
                   else pd.Series(False, index=df.index))

        buy_trend_base = (mkt_bull & st_enter_bull & (adxr <= adx)
                          & (close < upper) & (rsi14 < 80))
        buy_trend = (_buy_conditions(
                         buy_trend_base, whitelist=[],
                         blacklist=[adx < 20])
                     if _sw_enabled(SIGNAL_TREND_BUY)
                     else pd.Series(False, index=df.index))

        buy_kdj_base = kdj_golden_cross
        low = pd.to_numeric(df['low'], errors='coerce')
        kdj_buy_whitelist = (
            (kdj_k < 20)
            & (low < low.shift(1).rolling(20).min())
            & (kdj_k >= kdj_k.shift(1).rolling(20).min()))
        kdj_buy_whitelist2 = (
            (kdj_k.rolling(3).max() > 60)
            & (kdj_k > 40) & (kdj_k < 60)
            & (adx > 20)
            & (plus_di >= minus_di)
            & (plus_di > plus_di.shift(1)))
        buy_kdj = (_buy_conditions(
                       buy_kdj_base,
                       whitelist=[kdj_buy_whitelist,
                                  kdj_buy_whitelist2],
                       blacklist=[])
                   if _sw_enabled(SIGNAL_KDJ_BUY)
                   else pd.Series(False, index=df.index))

        buy_sar_base = ((close.shift(2) < sar.shift(2))
                        & (close.shift(1) >= sar.shift(1))
                        & (close >= sar))
        buy_sar = (_buy_conditions(
                       buy_sar_base,
                       whitelist=[(adx.shift(1) > 20)
                                  & (plus_di.shift(1) < minus_di.shift(1))
                                  & (close.shift(1) < ma60.shift(1))],
                       blacklist=[])
                   if _sw_enabled(SIGNAL_SAR_BUY)
                   else pd.Series(False, index=df.index))

        buy_signal = (buy_boll | buy_macd1 | buy_macd2 | buy_adx
                      | buy_trend | buy_kdj | buy_sar)
        # 全局买入黑名单：任意一条命中，禁止所有买入
        score_series = _composite_score_series(df)
        buy_signal = _apply_condition_groups(
            buy_signal, whitelist=[],
            blacklist=_global_buy_blacklist_series(
                df, kdj_d=kdj_d, kdj_j=kdj_j, boll_upper=upper,
                rsi14=rsi14, stock_states=st_states,
                score_series=score_series))

        if st_states is not None:
            is_bull = st_states == '涨势'
            is_nonbull = st_states.isin(['震荡', '跌势'])
        else:
            is_bull = pd.Series(False, index=df.index)
            is_nonbull = pd.Series(False, index=df.index)
        break_mid = ((close.shift(1) >= middle.shift(1))
                     & (close < middle))
        adx_falling = adx < adx.shift(1)
        dif_falling = dif < dif.shift(1)
        macd_red_bar_up = (bar > 0) & (bar > bar.shift(1))
        sell_boll1_base = break_mid
        sell_boll1_whitelist = (
            (middle <= middle.shift(1)) & vol_ge_1_2_ma5)
        sell_boll1 = (_sell_conditions(
                          sell_boll1_base,
                          whitelist=[sell_boll1_whitelist],
                          blacklist=[])
                      if _sw_enabled(SIGNAL_BOLL1_SELL)
                      else pd.Series(False, index=df.index))
        sell_boll2_base = is_nonbull & upper_pullback & dif_falling
        sell_boll2 = (_sell_conditions(
                          sell_boll2_base, whitelist=[],
                          blacklist=[macd_red_bar_up])
                      if _sw_enabled(SIGNAL_BOLL2_SELL)
                      else pd.Series(False, index=df.index))

        atr = df['ATR14'] if 'ATR14' in df.columns else calc_atr(df)
        high = pd.to_numeric(df['high'], errors='coerce')
        low = pd.to_numeric(df['low'], errors='coerce')
        sell_macd1_base = (
            death_cross
            & (dif > -0.5 * atr)
            & (dif < 0))
        sell_macd1_whitelist = (
            (close < ma60)
            & (ma60 < ma60.shift(5)))
        sell_macd1_whitelist2 = (
            (adx > 25) & (plus_di < minus_di))
        high_prev10_max = high.shift(1).rolling(10, min_periods=10).max()
        sell_macd1_whitelist3 = (
            (high_prev10_max > close.shift(10))
            & ((high.shift(1) < ma60.shift(1))
               .rolling(10, min_periods=10).sum().eq(10)))
        day_range = high - low
        sell_macd1_whitelist4 = (
            (day_range > 0)
            & ((close - low) <= 0.2 * day_range))
        sell_macd1_blacklist = (
            (low < low.shift(1).rolling(5).min())
            & (dif >= dif.shift(1).rolling(5).min()))
        sell_macd1_blacklist2 = (rsi14 < 30) & (kdj_j < 0)
        sell_macd1 = (_sell_conditions(
                          sell_macd1_base,
                          whitelist=[sell_macd1_whitelist,
                                     sell_macd1_whitelist2,
                                     sell_macd1_whitelist3,
                                     sell_macd1_whitelist4],
                          blacklist=[sell_macd1_blacklist,
                                     sell_macd1_blacklist2])
                      if (_sw_enabled(SIGNAL_MACD_SELL)
                          and _sw_enabled(SIGNAL_MACD1_SELL))
                      else pd.Series(False, index=df.index))

        high = pd.to_numeric(df['high'], errors='coerce')
        atr = df['ATR14'] if 'ATR14' in df.columns else calc_atr(df)
        price_new20 = high > high.shift(1).rolling(20).max()
        dif_new20 = dif > dif.shift(1).rolling(20).max()
        bar_new20 = bar > bar.shift(1).rolling(20).max()
        macd2_div_day = price_new20 & (~dif_new20 | ~bar_new20)
        sell_macd2_whitelist = (
            macd2_div_day
            | macd2_div_day.shift(1).fillna(False)
            | macd2_div_day.shift(2).fillna(False))
        sell_macd2_blacklist2 = (adx > 25) & (plus_di > minus_di)
        sell_macd2_whitelist2 = _macd2_red_peak_divergence_series(
            high, bar)
        sell_macd2_whitelist3 = (
            (bar.shift(1) < bar.shift(2))
            & (bar.shift(2) < bar.shift(3)))
        sell_macd2_base = death_cross & (dif > 0)
        sell_macd2 = (_sell_conditions(
                          sell_macd2_base,
                          whitelist=[sell_macd2_whitelist,
                                     sell_macd2_whitelist2,
                                     sell_macd2_whitelist3],
                          blacklist=[sell_macd2_blacklist2])
                      if (_sw_enabled(SIGNAL_MACD_SELL)
                          and _sw_enabled(SIGNAL_MACD2_SELL))
                      else pd.Series(False, index=df.index))

        sell_trend_base = mkt_bear & st_enter_bear
        sell_trend = (_sell_conditions(
                          sell_trend_base, whitelist=[],
                          blacklist=[close < lower, rsi14 < 20])
                      if _sw_enabled(SIGNAL_TREND_SELL)
                      else pd.Series(False, index=df.index))

        sell_kdj_base = kdj_death_cross
        high = pd.to_numeric(df['high'], errors='coerce')
        sell_kdj_whitelist = (
            (kdj_k > 80)
            & (high > high.shift(1).rolling(20).max())
            & (kdj_k <= kdj_k.shift(1).rolling(20).max()))
        sell_kdj = (_sell_conditions(
                        sell_kdj_base,
                        whitelist=[sell_kdj_whitelist],
                        blacklist=[])
                    if _sw_enabled(SIGNAL_KDJ_SELL)
                    else pd.Series(False, index=df.index))

        sell_sar_base = (
            ((close.shift(1) > sar.shift(1))
             & (close < sar * 0.95))
            | ((close.shift(2) > sar.shift(2))
               & (sar.shift(1) * 0.95 <= close.shift(1))
               & (close.shift(1) < sar.shift(1))
               & (close < sar)))
        sell_sar_whitelist = (
            (adx > 20)
            & (plus_di.shift(1) > minus_di.shift(1))
            & (close < ma20))
        sell_sar = (_sell_conditions(
                        sell_sar_base,
                        whitelist=[sell_sar_whitelist],
                        blacklist=[])
                    if _sw_enabled(SIGNAL_SAR_SELL)
                    else pd.Series(False, index=df.index))

        sell_signal = (sell_boll1 | sell_boll2 | sell_macd1
                       | sell_macd2 | sell_trend | sell_kdj | sell_sar)
        atr_sell_mask = pd.Series(False, index=df.index, dtype=bool)

        # 全局卖出黑名单：任意一条命中，禁止所有卖出（含 ATR 风险退出）
        sell_block = pd.Series(False, index=df.index, dtype=bool)
        for _mask in _global_sell_blacklist_series(
                df, stock_states=st_states, score_series=score_series):
            sell_block = sell_block | _mask.fillna(False).astype(bool)
        sell_signal = sell_signal & ~sell_block

        # 信号条件独立于持仓：先得到可买/可卖掩码，再由回测层按持仓执行。
        buy_mask = buy_signal
        sell_mask = sell_signal

        atr = df['ATR14'] if 'ATR14' in df.columns else calc_atr(df)

        signals = pd.Series(0.0, index=df.index, dtype=float)
        in_pos = False
        stop_price = None
        peak_close = None

        for i in range(len(df)):
            stock_state = (st_states.iloc[i]
                           if st_states is not None and len(st_states) > i
                           else None)
            b = bool(buy_mask.iloc[i])
            sell_now = bool(sell_mask.iloc[i])
            if b and sell_now:
                # 同日买卖条件同时成立时，按实际持仓决定：空仓买，持仓卖
                desired = 1 if not in_pos else -1
            elif b:
                desired = 1
            elif sell_now:
                desired = -1
            else:
                desired = 0
            signals.iloc[i] = self.signal_value(desired)

            if desired > 0 and not in_pos:
                in_pos = True
                peak_close = float(close.iloc[i])
                stop_price = update_atr_trailing_stop(
                    float(close.iloc[i]), atr.iloc[i],
                    multiplier=adjust_atr_stop_multiplier(
                        self.atr_stop_multiplier, stock_state))
            elif desired < 0 and in_pos:
                in_pos = False
                stop_price = None
                peak_close = None

            # ATR/回撤是持仓期风险退出，不属于独立买卖条件
            if in_pos:
                cur_close = float(close.iloc[i])
                peak_close = (max(peak_close, cur_close)
                              if peak_close is not None else cur_close)
                max_dd = ((peak_close - cur_close) / peak_close
                          if peak_close and peak_close > 0 else 0.0)
                stop_price = update_atr_trailing_stop(
                    cur_close, atr.iloc[i], stop_price,
                    multiplier=adjust_atr_stop_multiplier(
                        self.atr_stop_multiplier, stock_state))
                atr_base = (stop_price is not None
                            and (cur_close < stop_price
                                 or max_dd > ATR_MAX_DRAWDOWN)
                            and cur_close > float(lower.iloc[i]))
                sell3 = (self.use_atr_stop
                         and _sw_enabled(SIGNAL_ATR_SELL)
                         and _apply_condition_groups(
                             atr_base, whitelist=[], blacklist=[]))
                if sell3 and not bool(sell_block.iloc[i]):
                    atr_sell_mask.iloc[i] = True
                    signals.iloc[i] = self.signal_value(-1)
                    in_pos = False
                    stop_price = None
                    peak_close = None

        sell_reason_masks = {
            SIGNAL_BOLL1_SELL: sell_boll1,
            SIGNAL_BOLL2_SELL: sell_boll2,
            SIGNAL_MACD1_SELL: sell_macd1,
            SIGNAL_MACD2_SELL: sell_macd2,
            SIGNAL_ATR_SELL: atr_sell_mask,
            SIGNAL_TREND_SELL: sell_trend,
            SIGNAL_KDJ_SELL: sell_kdj,
            SIGNAL_SAR_SELL: sell_sar,
        }
        buy_reason_masks = {
            SIGNAL_BOLL_BUY: buy_boll,
            SIGNAL_MACD1_BUY: buy_macd1,
            SIGNAL_MACD2_BUY: buy_macd2,
            SIGNAL_ADX_BUY: buy_adx,
            SIGNAL_TREND_BUY: buy_trend,
            SIGNAL_KDJ_BUY: buy_kdj,
            SIGNAL_SAR_BUY: buy_sar,
        }
        signals.attrs['boma_sell_reason_masks'] = {
            name: pd.Series(mask, index=df.index).fillna(False).astype(bool)
            for name, mask in sell_reason_masks.items()
        }
        signals.attrs['boma_buy_reason_masks'] = {
            name: pd.Series(mask, index=df.index).fillna(False).astype(bool)
            for name, mask in buy_reason_masks.items()
        }
        return signals
