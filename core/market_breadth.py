#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""当日市场广度（上涨/下跌/平盘家数）同步。

当 ADR10 计算所需的 end_date 为当天时，通过 akshare 赚钱效应接口或
东方财富涨跌分布接口获取实时上涨/下跌/平盘家数，并写入 market_breadth。
"""

import logging
from datetime import datetime

import pandas as pd
import requests

from core.db import get_write_connection

logger = logging.getLogger(__name__)

EASTMONEY_URL = 'https://push2ex.eastmoney.com/getTopicZDFenBu'
EASTMONEY_PARAMS = {
    'ut': '7eea3edcaed734bea9cbfc24409ed989',
    'dpt': 'wz.ztzt',
    'Pageindex': 0,
    'pagesize': 20,
    'sort': 'f3',
    'asc': 0,
}
HEADERS = {'User-Agent': 'Mozilla/5.0'}
_LAST_SYNC = None


def _parse_date(value):
    if value is None:
        return datetime.now().date()
    if isinstance(value, datetime):
        return value.date()
    if hasattr(value, 'date') and not isinstance(value, str):
        try:
            return value.date()
        except Exception:
            pass
    text = str(value).strip()
    for fmt in ('%Y%m%d', '%Y-%m-%d'):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValueError(f'日期格式错误: {value}（支持 YYYYMMDD 或 YYYY-MM-DD）')


def _fetch_legu_counts():
    """akshare 乐咕赚钱效应接口：获取上涨/下跌/平盘数量。"""
    import akshare as ak
    df = ak.stock_market_activity_legu()
    values = {}
    stat_time = ''
    for _, row in df.iterrows():
        item = str(row.get('item', '')).strip()
        if item in ('上涨', '下跌', '平盘'):
            values[item] = int(float(row.get('value')))
        elif item == '统计日期':
            stat_time = str(row.get('value', '')).strip()
    missing = [name for name in ('上涨', '下跌', '平盘') if name not in values]
    if missing:
        raise ValueError(f'乐咕接口缺少字段: {missing}')
    api_date = ''
    if stat_time:
        try:
            api_date = pd.Timestamp(stat_time).date().isoformat()
        except Exception:
            api_date = ''
    return {
        'up': values['上涨'],
        'down': values['下跌'],
        'flat': values['平盘'],
        'total': values['上涨'] + values['下跌'] + values['平盘'],
        'source': 'akshare_legu',
        'time': stat_time,
        'api_date': api_date,
    }


def _fetch_eastmoney_counts():
    """东方财富涨跌分布接口：按涨幅区间汇总上涨/下跌/平盘数量。"""
    resp = requests.get(
        EASTMONEY_URL, params=EASTMONEY_PARAMS,
        headers=HEADERS, timeout=15)
    resp.raise_for_status()
    payload = resp.json()
    data = payload.get('data') or {}
    fenbu = data.get('fenbu') or []
    if not fenbu:
        raise ValueError('东财涨跌分布接口返回为空')
    up = down = flat = 0
    for item in fenbu:
        for key, count in item.items():
            try:
                bucket = int(key)
                value = int(count)
            except (TypeError, ValueError):
                continue
            if bucket > 0:
                up += value
            elif bucket < 0:
                down += value
            else:
                flat += value
    qdate = str(data.get('qdate') or '')
    api_date = ''
    if qdate:
        try:
            api_date = datetime.strptime(qdate, '%Y%m%d').date().isoformat()
        except ValueError:
            api_date = ''
    return {
        'up': up,
        'down': down,
        'flat': flat,
        'total': up + down + flat,
        'source': 'eastmoney_zdfb',
        'time': qdate,
        'api_date': api_date,
    }


def fetch_today_market_counts(target_date=None):
    """优先乐咕接口，失败或日期不符时回退东财涨跌分布接口。"""
    target = _parse_date(target_date)
    errors = []
    for fetcher in (_fetch_legu_counts, _fetch_eastmoney_counts):
        try:
            data = fetcher()
            if data.get('total', 0) <= 0:
                raise ValueError('上涨/下跌/平盘数量合计为 0')
            api_date = str(data.get('api_date') or '').strip()
            if api_date and api_date != target.isoformat():
                raise ValueError(
                    f'接口返回日期 {api_date} 不是目标日期 {target.isoformat()}')
            return data
        except Exception as exc:
            errors.append(f'{fetcher.__name__}: {exc}')
    raise RuntimeError('当日市场广度获取失败；' + '；'.join(errors))


def _store_market_breadth(trade_date, data):
    sql = """
        INSERT INTO market_breadth
            (universe_code, trade_date, advance_count, decline_count,
             flat_count, total_count, source)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        ON DUPLICATE KEY UPDATE
            advance_count = VALUES(advance_count),
            decline_count = VALUES(decline_count),
            flat_count = VALUES(flat_count),
            total_count = VALUES(total_count),
            source = VALUES(source),
            updated_at = CURRENT_TIMESTAMP
    """
    params = (
        'ALL_A', trade_date.isoformat(), int(data['up']),
        int(data['down']), int(data['flat']), int(data['total']),
        str(data.get('source') or '')[:30],
    )
    with get_write_connection(force=True) as conn:
        if conn is None:
            raise RuntimeError('数据库不可写')
        cursor = conn.cursor()
        cursor.execute(sql, params)
        conn.commit()


def sync_today_market_breadth(end_date=None, force=False):
    """当 end_date 为当天时，同步当日市场广度到 market_breadth。"""
    global _LAST_SYNC
    target = _parse_date(end_date)
    today = datetime.now().date()
    if target != today:
        return {'skipped': True, 'reason': 'not_today',
                'date': target.isoformat()}
    if (not force and _LAST_SYNC is not None
            and _LAST_SYNC.get('date') == today.isoformat()):
        return _LAST_SYNC.get('result') or {}

    try:
        data = fetch_today_market_counts(today)
        _store_market_breadth(today, data)
        result = {
            'skipped': False,
            'date': today.isoformat(),
            'up': int(data['up']),
            'down': int(data['down']),
            'flat': int(data['flat']),
            'total': int(data['total']),
            'source': data.get('source'),
        }
        _LAST_SYNC = {'date': today.isoformat(), 'result': result}
        logger.info(
            "已写入当日市场广度 %s: 上涨=%s 下跌=%s 平盘=%s 来源=%s",
            today.isoformat(), result['up'], result['down'],
            result['flat'], result['source'])
        return result
    except Exception as exc:
        logger.warning("同步当日市场广度失败: %s", exc)
        return {'skipped': True, 'reason': 'error', 'error': str(exc)}
