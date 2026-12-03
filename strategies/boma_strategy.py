#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""BOMA 策略：BOLL 与 MACD 组合信号（当前为可继续迭代的版本）。

买入 = 买入1 OR 买入2
    买入1 = BOLL 下轨反弹
            白名单(≥2/4): (MACD红柱 OR 绿柱缩短1根) / RSI6>RSI12 / close>MA5 / (UPPER-UPPER[1])>=(MIDDLE-MIDDLE[1])
            黑名单: ADX14>30 AND MA20<MA20[1] AND (MA20[1]-MA20)>(MA20[2]-MA20[1])
    买入2 = 买入信号MACD1 OR 买入信号MACD2 OR 买入信号TREND OR 买入信号KDJ
        买入信号MACD1 = MACD金叉 AND DIF>=0
                       白名单(≥2/3): 大盘涨势 / (ADX>20 AND +DI>-DI) / close>MA5
        买入信号MACD2 = MACD金叉 AND DIF<0 AND RSI14<40 AND -10%<BIAS20<0 AND ADX14<25
                        AND 当日成交量>5日均量
        买入信号TREND = 个股进入涨势 AND (大盘涨势 AND ADXR<=ADX AND close<BOLL上轨 AND RSI14<80)
        买入信号KDJ = KDJ金叉 AND K<20 AND (close>MA5 OR MACD柱加大)

卖出 = 卖出1 OR 卖出2
    卖出1 = BOLL 上轨回落 AND (DIF拐头向下 OR MACD红柱连续2根缩短)
    卖出2 = 卖出信号MACD1 OR 卖出信号MACD2 OR 卖出信号TREND OR 卖出信号KDJ
        卖出信号MACD1 = 个股趋势∈{涨势,震荡} AND MACD死叉 AND close<BOLL_MIDDLE
                        AND +DI向下 AND -DI向上 AND ADX14>=20
        卖出信号MACD2 = 个股趋势=跌势 AND MACD死叉
        卖出信号TREND = 大盘进入跌势 AND 个股进入跌势
        卖出信号KDJ = KDJ死叉 AND D>80 AND (close<MA5 OR MACD柱减小)
"""

import numpy as np
import pandas as pd

from core.strategy import Strategy
from core.indicators import (calc_adx, calc_adxr, calc_atr, calc_bollinger,
                             calc_kdj, calc_macd, calc_rsi, update_atr_trailing_stop,
                             adjust_atr_stop_multiplier)

_SIGNAL_SWITCHES = None

# squant.toml 中 [tool.stock-quant.boma] 的开关名称
SIGNAL_BOLL_BUY = '买入信号BOLL'
SIGNAL_MACD1_BUY = '买入信号MACD1'
SIGNAL_MACD2_BUY = '买入信号MACD2'
SIGNAL_ADX_BUY = '买入信号ADX'
SIGNAL_TREND_BUY = '买入信号TREND'
SIGNAL_KDJ_BUY = '买入信号KDJ'
SIGNAL_BOLL1_SELL = '卖出信号BOLL1'
SIGNAL_BOLL2_SELL = '卖出信号BOLL2'
SIGNAL_MACD_SELL = '卖出信号MACD'  # 兼容旧配置：作为 MACD1/MACD2 的总开关
SIGNAL_MACD1_SELL = '卖出信号MACD1'
SIGNAL_MACD2_SELL = '卖出信号MACD2'
SIGNAL_ATR_SELL = '卖出信号ATR'
SIGNAL_TREND_SELL = '卖出信号TREND'
SIGNAL_KDJ_SELL = '卖出信号KDJ'
ATR_MAX_DRAWDOWN = 0.20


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


def _sw_enabled(name: str) -> bool:
    """配置开关：缺省为启用；0/false/off/空串表示关闭。"""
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

    def __init__(self, boll_period=20, boll_std=2, macd_fast=12,
                 macd_slow=26, macd_signal=9, name='BOMA',
                 use_atr_stop=False):
        super().__init__(name=name)
        self.use_atr_stop = bool(use_atr_stop)
        self.atr_stop_multiplier = 2.0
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
            _lower = float(lower.iloc[pos])
            _middle = float(middle.iloc[pos])
            _upper = float(upper.iloc[pos])
            boll_near_lower = c < _lower + (_middle - _lower) / 2
            boll_near_upper = c > _upper - (_upper - _middle) / 2
            ma20 = df['MA20'] if 'MA20' in df.columns else close.rolling(20).mean()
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
                if pos > 0 and pd.notna(upper.iloc[pos - 1])                         and pd.notna(middle.iloc[pos - 1]):
                    boll_whitelist = (
                        (float(upper.iloc[pos]) - float(upper.iloc[pos - 1]))
                        >= (float(middle.iloc[pos])
                            - float(middle.iloc[pos - 1])))
                buy_boll_base = lower_rebound
                if (_sw_enabled(SIGNAL_BOLL_BUY)
                        and _apply_condition_groups(
                            buy_boll_base,
                            whitelist=[bar_ok, rsi_order, price_above_ma5,
                                       boll_whitelist],
                            blacklist=[boll_blacklist])):
                    reasons.append('买入信号BOLL')

                buy_macd1_base = golden and dif.iloc[pos] >= 0
                buy_macd1_whitelist = [
                    mkt_bull,
                    adx.iloc[pos] > 20 and pdi.iloc[pos] > mdi.iloc[pos],
                    price_above_ma5,
                ]
                if (_sw_enabled(SIGNAL_MACD1_BUY)
                        and _apply_condition_groups(
                            buy_macd1_base,
                            whitelist=buy_macd1_whitelist,
                            blacklist=[])):
                    reasons.append('买入信号MACD1')

                buy_macd2_base = (golden and dif.iloc[pos] < 0
                                  and rsi14.iloc[pos] < 40 and bias_range
                                  and adx.iloc[pos] < 25 and vol_ok)
                if (_sw_enabled(SIGNAL_MACD2_BUY)
                        and _apply_condition_groups(
                            buy_macd2_base, whitelist=[], blacklist=[])):
                    reasons.append('买入信号MACD2')

                buy_adx_base = (adx.iloc[pos] > 25 and cross_up
                                and adxr.iloc[pos] > adx.iloc[pos]
                                and price_above_ma5)
                if (_sw_enabled(SIGNAL_ADX_BUY)
                        and _apply_condition_groups(
                            buy_adx_base, whitelist=[], blacklist=[])):
                    reasons.append('买入信号ADX')

                buy_trend_base = (mkt_bull and stk_enter_bull
                                  and adxr.iloc[pos] <= adx.iloc[pos]
                                  and c < float(upper.iloc[pos])
                                  and rsi14.iloc[pos] < 80)
                if (_sw_enabled(SIGNAL_TREND_BUY)
                        and _apply_condition_groups(
                            buy_trend_base, whitelist=[], blacklist=[])):
                    reasons.append('买入信号TREND')

                kdj_golden = (kdj_k.iloc[pos - 1] <= kdj_d.iloc[pos - 1]
                              and kdj_k.iloc[pos] > kdj_d.iloc[pos])
                buy_kdj_base = kdj_golden and kdj_k.iloc[pos] < 20
                macd_bar_up = (pos > 0
                               and bar.iloc[pos] > bar.iloc[pos - 1])
                if (_sw_enabled(SIGNAL_KDJ_BUY)
                        and _apply_condition_groups(
                            buy_kdj_base,
                            whitelist=[price_above_ma5, macd_bar_up,
                                       boll_near_lower],
                            blacklist=[])):
                    reasons.append('买入信号KDJ')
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
                sell_boll1_base = is_bull and break_mid and adx_falling
                if (_sw_enabled(SIGNAL_BOLL1_SELL)
                        and _apply_condition_groups(
                            sell_boll1_base, whitelist=[], blacklist=[])):
                    reasons.append('卖出信号BOLL1')

                sell_boll2_base = is_nonbull and upper_pullback and dif_falling
                if (_sw_enabled(SIGNAL_BOLL2_SELL)
                        and _apply_condition_groups(
                            sell_boll2_base, whitelist=[], blacklist=[])):
                    reasons.append('卖出信号BOLL2')

                death = (dif.iloc[pos - 1] >= dea.iloc[pos - 1]
                         and dif.iloc[pos] < dea.iloc[pos])
                di_bearish = (pdi.iloc[pos] < pdi.iloc[pos - 1]
                              and mdi.iloc[pos] > mdi.iloc[pos - 1]
                              and adx.iloc[pos] >= 20)
                sell_macd1_base = (stk_state in ('涨势', '震荡')
                                   and death
                                   and c < float(middle.iloc[pos])
                                   and di_bearish)
                if (_sw_enabled(SIGNAL_MACD_SELL)
                        and _sw_enabled(SIGNAL_MACD1_SELL)
                        and _apply_condition_groups(
                            sell_macd1_base, whitelist=[], blacklist=[])):
                    reasons.append('卖出信号MACD1')

                sell_macd2_base = stk_state == '跌势' and death
                if (_sw_enabled(SIGNAL_MACD_SELL)
                        and _sw_enabled(SIGNAL_MACD2_SELL)
                        and _apply_condition_groups(
                            sell_macd2_base, whitelist=[], blacklist=[])):
                    reasons.append('卖出信号MACD2')

                sell_trend_base = mkt_enter_bear and stk_enter_bear
                if (_sw_enabled(SIGNAL_TREND_SELL)
                        and _apply_condition_groups(
                            sell_trend_base, whitelist=[], blacklist=[])):
                    reasons.append('卖出信号TREND')

                kdj_death = (kdj_k.iloc[pos - 1] >= kdj_d.iloc[pos - 1]
                             and kdj_k.iloc[pos] < kdj_d.iloc[pos])
                sell_kdj_base = kdj_death and kdj_d.iloc[pos] > 80
                macd_bar_down = (pos > 0
                                 and bar.iloc[pos] < bar.iloc[pos - 1])
                if (_sw_enabled(SIGNAL_KDJ_SELL)
                        and _apply_condition_groups(
                            sell_kdj_base,
                            whitelist=[price_below_ma5, macd_bar_down,
                                       boll_near_upper],
                            blacklist=[])):
                    reasons.append('卖出信号KDJ')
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
                        states = df.attrs.get('market_states')
                        if states is not None and len(states) > 0:
                            try:
                                states = states.reindex(df.index, method='ffill')
                            except Exception:
                                states = None
                        stop_price = None
                        for j in range(entry, pos + 1):
                            st = states.iloc[j] if states is not None else None
                            mult = adjust_atr_stop_multiplier(
                                self.atr_stop_multiplier, st)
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
                            reasons.append('卖出信号ATR')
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
        adx = df['ADX14'] if 'ADX14' in df.columns else calc_adx(df)['ADX']
        adxr = calc_adxr(df)
        plus_di = df['PLUS_DI'] if 'PLUS_DI' in df.columns else calc_adx(df)['PLUS_DI']
        minus_di = df['MINUS_DI'] if 'MINUS_DI' in df.columns else calc_adx(df)['MINUS_DI']
        rsi_order = rsi6 > rsi12
        ma5 = df['MA5'] if 'MA5' in df.columns else close.rolling(5).mean()
        price_above_ma5 = close > ma5
        ma20 = df['MA20'] if 'MA20' in df.columns else close.rolling(20).mean()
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
        else:
            vol_above_ma5 = pd.Series(False, index=df.index)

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
        buy_boll = (_apply_condition_groups(
                        buy_boll_base,
                        whitelist=[bar_ok, rsi_order, price_above_ma5,
                                   boll_whitelist],
                        blacklist=[boll_blacklist])
                    if _sw_enabled(SIGNAL_BOLL_BUY)
                    else pd.Series(False, index=df.index))

        buy_macd1_base = golden_cross & (dif >= 0)
        buy_macd1 = (_apply_condition_groups(
                         buy_macd1_base,
                         whitelist=[mkt_bull,
                                    adx_gt20 & pdi_gt_mdi,
                                    price_above_ma5],
                         blacklist=[])
                     if _sw_enabled(SIGNAL_MACD1_BUY)
                     else pd.Series(False, index=df.index))

        buy_macd2_base = (golden_cross & (dif < 0)
                          & (rsi14 < 40) & bias_range & adx_lt25
                          & vol_above_ma5)
        buy_macd2 = (_apply_condition_groups(
                         buy_macd2_base, whitelist=[], blacklist=[])
                     if _sw_enabled(SIGNAL_MACD2_BUY)
                     else pd.Series(False, index=df.index))

        buy_adx_base = ((adx > 25) & di_cross_up & (adxr > adx)
                        & price_above_ma5)
        buy_adx = (_apply_condition_groups(
                       buy_adx_base, whitelist=[], blacklist=[])
                   if _sw_enabled(SIGNAL_ADX_BUY)
                   else pd.Series(False, index=df.index))

        buy_trend_base = (mkt_bull & st_enter_bull & (adxr <= adx)
                          & (close < upper) & (rsi14 < 80))
        buy_trend = (_apply_condition_groups(
                         buy_trend_base, whitelist=[], blacklist=[])
                     if _sw_enabled(SIGNAL_TREND_BUY)
                     else pd.Series(False, index=df.index))

        buy_kdj_base = kdj_golden_cross & (kdj_k < 20)
        buy_kdj = (_apply_condition_groups(
                       buy_kdj_base,
                       whitelist=[price_above_ma5, bar > bar.shift(1),
                                  boll_near_lower],
                       blacklist=[])
                   if _sw_enabled(SIGNAL_KDJ_BUY)
                   else pd.Series(False, index=df.index))

        buy_signal = (buy_boll | buy_macd1 | buy_macd2 | buy_adx
                      | buy_trend | buy_kdj)

        if st_states is not None:
            st_bull_mid = st_states.isin(['涨势', '震荡'])
            st_bear_high = st_states.isin(['跌势'])
            is_bull = st_states == '涨势'
            is_nonbull = st_states.isin(['震荡', '跌势'])
        else:
            st_bull_mid = pd.Series(False, index=df.index)
            st_bear_high = pd.Series(False, index=df.index)
            is_bull = pd.Series(False, index=df.index)
            is_nonbull = pd.Series(False, index=df.index)
        break_mid = ((close.shift(1) >= middle.shift(1))
                     & (close < middle))
        adx_falling = adx < adx.shift(1)
        dif_falling = dif < dif.shift(1)
        sell_boll1_base = is_bull & break_mid & adx_falling
        sell_boll1 = (_apply_condition_groups(
                          sell_boll1_base, whitelist=[], blacklist=[])
                      if _sw_enabled(SIGNAL_BOLL1_SELL)
                      else pd.Series(False, index=df.index))
        sell_boll2_base = is_nonbull & upper_pullback & dif_falling
        sell_boll2 = (_apply_condition_groups(
                          sell_boll2_base, whitelist=[], blacklist=[])
                      if _sw_enabled(SIGNAL_BOLL2_SELL)
                      else pd.Series(False, index=df.index))

        di_bearish = ((plus_di < plus_di.shift(1))
                      & (minus_di > minus_di.shift(1))
                      & (adx >= 20))
        sell_macd1_base = (st_bull_mid & death_cross
                           & (close < middle) & di_bearish)
        sell_macd1 = (_apply_condition_groups(
                          sell_macd1_base, whitelist=[], blacklist=[])
                      if (_sw_enabled(SIGNAL_MACD_SELL)
                          and _sw_enabled(SIGNAL_MACD1_SELL))
                      else pd.Series(False, index=df.index))

        sell_macd2_base = st_bear_high & death_cross
        sell_macd2 = (_apply_condition_groups(
                          sell_macd2_base, whitelist=[], blacklist=[])
                      if (_sw_enabled(SIGNAL_MACD_SELL)
                          and _sw_enabled(SIGNAL_MACD2_SELL))
                      else pd.Series(False, index=df.index))

        sell_trend_base = mkt_enter_bear & st_enter_bear
        sell_trend = (_apply_condition_groups(
                          sell_trend_base, whitelist=[], blacklist=[])
                      if _sw_enabled(SIGNAL_TREND_SELL)
                      else pd.Series(False, index=df.index))

        sell_kdj_base = kdj_death_cross & (kdj_d > 80)
        sell_kdj = (_apply_condition_groups(
                        sell_kdj_base,
                        whitelist=[close < ma5, bar < bar.shift(1),
                                   boll_near_upper],
                        blacklist=[])
                    if _sw_enabled(SIGNAL_KDJ_SELL)
                    else pd.Series(False, index=df.index))

        sell_signal = (sell_boll1 | sell_boll2 | sell_macd1
                       | sell_macd2 | sell_trend | sell_kdj)

        atr = df['ATR14'] if 'ATR14' in df.columns else calc_atr(df)

        signals = pd.Series(0.0, index=df.index, dtype=float)
        in_pos = False
        stop_price = None
        peak_close = None

        for i in range(len(df)):
            state = (market_states.iloc[i]
                     if market_states is not None else None)
            stk_state = (st_states.iloc[i]
                         if st_states is not None else None)
            both_up = (state == '涨势' and stk_state == '涨势')
            either_down = (state == '跌势' or stk_state == '跌势')
            atr_mult = adjust_atr_stop_multiplier(
                self.atr_stop_multiplier, state)
            if not in_pos:
                if (not either_down) and bool(buy_signal.iloc[i]):
                    signals.iloc[i] = self.signal_value(1)
                    in_pos = True
                    peak_close = float(close.iloc[i])
                    stop_price = update_atr_trailing_stop(
                        float(close.iloc[i]), atr.iloc[i],
                        multiplier=atr_mult)
            else:
                cur_close = float(close.iloc[i])
                peak_close = (max(peak_close, cur_close)
                              if peak_close is not None else cur_close)
                max_dd = ((peak_close - cur_close) / peak_close
                          if peak_close and peak_close > 0 else 0.0)
                stop_price = update_atr_trailing_stop(
                    cur_close, atr.iloc[i], stop_price,
                    multiplier=atr_mult)
                atr_base = (stop_price is not None
                            and (cur_close < stop_price
                                 or max_dd > ATR_MAX_DRAWDOWN)
                            and cur_close > float(lower.iloc[i]))
                sell3 = (self.use_atr_stop
                         and _sw_enabled(SIGNAL_ATR_SELL)
                         and _apply_condition_groups(
                             atr_base, whitelist=[], blacklist=[]))
                suppress_sell = both_up
                if ((not suppress_sell)
                        and (bool(sell_signal.iloc[i]) or sell3)):
                    signals.iloc[i] = self.signal_value(-1)
                    in_pos = False
                    stop_price = None
                    peak_close = None

        return signals
