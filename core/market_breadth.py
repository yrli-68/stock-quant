#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""市场广度样本覆盖检查与回填。

在 analyze/backtest 计算大盘趋势 ADR10 前，检查 ADR10 窗口内每个交易日
的股票样本数；若低于阈值，随机抽取股票从网络补齐，并重算市场广度。
"""

import logging
import random
import time
from datetime import timedelta

import pandas as pd

from core.db import fetch_market_trade_dates, get_connection
from core.data_fetcher import DataFetcher

logger = logging.getLogger(__name__)

ADR_SAMPLE_TARGET = 500
ADR_WINDOW = 10
ADR_MAX_FETCH = 800


def _window_trade_dates(end_date, window):
    end_dt = pd.Timestamp(end_date).normalize()
    start_dt = end_dt - timedelta(days=30)
    dates = fetch_market_trade_dates(
        start_dt.strftime('%Y-%m-%d'), end_dt.strftime('%Y-%m-%d'), force=True)
    dates = sorted(pd.Timestamp(d).normalize() for d in dates)
    # 交易日历/数据库通常还没有今天的数据；当前交易日必须显式纳入 ADR 窗口
    now = pd.Timestamp.now()
    today = now.normalize()
    closed = now.time() >= pd.Timestamp('15:00').time()
    # 盘中实时行情不写入 daily_kline，因此也不纳入数据库广度回填。
    dates = [d for d in dates if d != today or closed]
    if (closed and end_dt == today and end_dt.weekday() < 5
            and end_dt not in dates):
        dates.append(end_dt)
        dates = sorted(dict.fromkeys(dates))
    return dates[-window:]


def _sample_counts(dates):
    if not dates:
        return {}
    placeholders = ','.join(['%s'] * len(dates))
    sql = f"""
        SELECT trade_date, COUNT(DISTINCT code)
        FROM daily_kline
        WHERE asset_type = 'stock' AND adjust_type = 'raw'
          AND trade_date IN ({placeholders})
        GROUP BY trade_date
    """
    params = [d.strftime('%Y-%m-%d') for d in dates]
    try:
        with get_connection(force=True) as conn:
            if conn is None:
                return {}
            cursor = conn.cursor()
            cursor.execute(sql, params)
            rows = cursor.fetchall()
        out = {pd.Timestamp(d).normalize(): int(n) for d, n in rows}
        return {d: out.get(d, 0) for d in dates}
    except Exception as exc:
        logger.warning("检查 ADR 股票样本数失败: %s", exc)
        return {}


def _existing_symbols(dates, required_dates=None):
    """返回在 required_dates 每个日期都已存在的股票代码。"""
    if not dates:
        return set()
    placeholders = ','.join(['%s'] * len(dates))
    sql = f"""
        SELECT trade_date, code
        FROM daily_kline
        WHERE asset_type = 'stock' AND adjust_type = 'raw'
          AND trade_date IN ({placeholders})
    """
    params = [d.strftime('%Y-%m-%d') for d in dates]
    try:
        with get_connection(force=True) as conn:
            if conn is None:
                return set()
            cursor = conn.cursor()
            cursor.execute(sql, params)
            by_date = {d: set() for d in dates}
            for trade_date, code in cursor.fetchall():
                d = pd.Timestamp(trade_date).normalize()
                if d in by_date:
                    by_date[d].add(str(code))
    except Exception as exc:
        logger.warning("读取 ADR 已有股票样本失败: %s", exc)
        return set()

    required = [d for d in (required_dates or dates) if d in by_date]
    if not required:
        return set()
    covering = set(by_date[required[0]])
    for d in required[1:]:
        covering &= by_date[d]
    return covering


def _stock_symbols(fetcher):
    try:
        stock_list = fetcher.get_stock_list(sort_key='changepercent', max_pages=60)
        if stock_list is not None and len(stock_list):
            if 'symbol' in stock_list.columns:
                symbols = stock_list['symbol'].astype(str).tolist()
            elif 'code' in stock_list.columns:
                symbols = stock_list['code'].astype(str).tolist()
            else:
                symbols = []
            symbols = [s for s in symbols if s]
            if symbols:
                return list(dict.fromkeys(symbols))
    except Exception as exc:
        logger.warning("获取股票列表失败，尝试使用全量代码: %s", exc)
    try:
        return list(dict.fromkeys(fetcher.get_all_stock_codes()))
    except Exception as exc:
        logger.warning("获取全量股票代码失败: %s", exc)
        return []


def _fetch_and_store(fetcher, symbols, start_date, end_date):
    added = 0
    total = len(symbols)
    for idx, symbol in enumerate(symbols, 1):
        try:
            df = fetcher.get_stock_data(symbol, start_date, end_date, adjust='')
            if df is None or len(df) == 0:
                continue
            raw = df.reset_index()
            if 'date' not in raw.columns and 'index' in raw.columns:
                raw = raw.rename(columns={'index': 'date'})
            if 'date' not in raw.columns:
                continue
            raw = raw[pd.to_datetime(raw['date']).between(
                pd.Timestamp(start_date), pd.Timestamp(end_date))]
            if raw.empty:
                continue
            fetcher._store_kline_df(symbol, raw, asset_type='stock')
            added += 1
        except Exception as exc:
            logger.warning("补齐股票 %s 失败: %s", symbol, exc)
        if idx % 20 == 0:
            logger.info("ADR 样本补齐进度: %d/%d，已写入 %d 只", idx, total, added)
    return added


def _recompute_breadth(dates):
    if not dates:
        return 0
    count = 0
    for d in dates:
        done = False
        for attempt in range(3):
            try:
                # 每个日期使用独立连接，避免单个存储过程超时后连接失效拖累后续日期
                with get_connection(force=True, read_timeout=120) as conn:
                    if conn is None:
                        return count
                    cursor = conn.cursor()
                    cursor.execute(
                        "CALL recompute_market_breadth(%s, 'ALL_A')",
                        (d.strftime('%Y-%m-%d'),))
                    conn.commit()
                count += 1
                done = True
                break
            except Exception as exc:
                logger.warning("重算市场广度失败 %s（第%d次）: %s",
                               d.date(), attempt + 1, exc)
                if attempt < 2:
                    time.sleep(1.0 * (attempt + 1))
        if not done:
            logger.warning("重算市场广度最终失败: %s", d.date())
    return count


def ensure_adr_sample_coverage(end_date, target=ADR_SAMPLE_TARGET,
                               window=ADR_WINDOW, max_fetch=ADR_MAX_FETCH):
    """确保 ADR 窗口内每个交易日至少有 target 只股票样本。

    若不足，随机抽取数据库中尚未覆盖的股票，从网络补齐并重算市场广度。
    返回摘要字典，便于调用方输出提示。
    """
    dates = _window_trade_dates(end_date, window)
    if not dates:
        return {'skipped': True, 'reason': '无可用交易日', 'fetched': 0}
    before = _sample_counts(dates)
    if not before:
        return {'skipped': True, 'reason': '无法读取样本数', 'fetched': 0}
    short_dates = [d for d in dates if before.get(d, 0) < target]
    if not short_dates:
        return {'skipped': False, 'window': dates, 'before': before,
                'after': before, 'fetched': 0, 'recomputed': 0}

    logger.info("ADR10 样本不足，窗口内需补齐: %s",
                ', '.join(f'{d.date()}={before.get(d, 0)}' for d in short_dates))
    fetcher = DataFetcher(log_level=logging.INFO)
    all_symbols = _stock_symbols(fetcher)
    existing = _existing_symbols(dates, short_dates)
    candidates = [s for s in all_symbols if s not in existing]
    random.shuffle(candidates)
    if not candidates:
        return {'skipped': True, 'reason': '没有可补充的股票代码',
                'fetched': 0, 'before': before}

    fetched_total = 0
    start_date = min(dates).strftime('%Y-%m-%d')
    end_date_str = max(dates).strftime('%Y-%m-%d')
    while fetched_total < max_fetch:
        counts = _sample_counts(dates)
        if all(counts.get(d, 0) >= target for d in dates):
            break
        need = max(target - counts.get(d, 0) for d in dates)
        batch_size = min(max_fetch - fetched_total, max(50, need + 20),
                         len(candidates))
        if batch_size <= 0:
            break
        batch = candidates[:batch_size]
        candidates = candidates[batch_size:]
        fetched_total += _fetch_and_store(
            fetcher, batch, start_date, end_date_str)

    after = _sample_counts(dates)
    recomputed = _recompute_breadth(dates)
    logger.info("ADR10 样本补齐完成: 新增 %d 只，样本数 %s",
                fetched_total,
                ', '.join(f'{d.date()}={after.get(d, 0)}' for d in dates))
    return {'skipped': False, 'window': dates, 'before': before,
            'after': after, 'fetched': fetched_total,
            'recomputed': recomputed}
