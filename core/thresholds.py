#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""统一阈值配置（squant.toml 的 [tool.stock-quant.thresholds] 节）

配置项（均为数值）：
    PE_THRESHOLD            scan 选股时 PE 上限（PE > 该值剔除）

策略未显式传入参数时从此处读取阈值；显式传参（如 None）仍可覆盖。
"""

from core.config import load_config

_DEFAULTS = {
    'PE_THRESHOLD': 100.0,
}

# 构造函数中用于表示「未传入，读取配置」的哨兵；None 仍表示「禁用该条件」
UNSET = object()

_cache = None


def load_thresholds(force=False):
    """读取阈值配置；字段缺失或非法时使用默认值。"""
    global _cache
    if _cache is not None and not force:
        return _cache
    vals = dict(_DEFAULTS)
    sec = load_config(force=force).get('thresholds') or {}
    for key in vals:
        if key in sec and sec[key] is not None:
            try:
                vals[key] = float(sec[key])
            except (TypeError, ValueError):
                pass
    _cache = vals
    return vals


def get_threshold(name):
    """按名称读取阈值，未知名称返回 None。"""
    return load_thresholds().get(name, _DEFAULTS.get(name))
