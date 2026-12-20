#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""对比获取 A 股实时上涨、下跌、平盘数量。

数据源：
1. akshare.stock_market_activity_legu()
2. 东方财富涨跌分布接口 push2ex.eastmoney.com/getTopicZDFenBu
"""

import argparse
from datetime import datetime

import requests
import akshare as ak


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


def parse_date(value):
    if not value:
        return None
    for fmt in ('%Y%m%d', '%Y-%m-%d'):
        try:
            return datetime.strptime(str(value).strip(), fmt).date()
        except ValueError:
            continue
    raise ValueError(f'日期格式错误: {value}（支持 YYYYMMDD 或 YYYY-MM-DD）')


def _require_today(date_value):
    target = parse_date(date_value) if date_value else None
    today = datetime.now().date()
    if target is not None and target != today:
        raise ValueError(
            f'仅支持当天实时数据，指定日期 {target.isoformat()} 不是当天 '
            f'{today.isoformat()}')
    return today


def fetch_legu_counts(date_value=None):
    """通过 akshare 赚钱效应接口获取上涨/下跌/平盘数量。"""
    _require_today(date_value)
    df = ak.stock_market_activity_legu()
    values = {}
    for _, row in df.iterrows():
        item = str(row.get('item', '')).strip()
        if item in ('上涨', '下跌', '平盘'):
            values[item] = int(float(row.get('value')))
    missing = [name for name in ('上涨', '下跌', '平盘') if name not in values]
    if missing:
        raise ValueError(f'乐咕接口缺少字段: {missing}')
    stat_time = ''
    for _, row in df.iterrows():
        if str(row.get('item', '')).strip() == '统计日期':
            stat_time = str(row.get('value', '')).strip()
            break
    return {
        'source': 'akshare.stock_market_activity_legu',
        'up': values['上涨'],
        'down': values['下跌'],
        'flat': values['平盘'],
        'total': values['上涨'] + values['下跌'] + values['平盘'],
        'time': stat_time,
    }


def fetch_eastmoney_counts(date_value=None):
    """通过东财涨跌分布接口汇总上涨/下跌/平盘数量。"""
    _require_today(date_value)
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
    return {
        'source': 'eastmoney.getTopicZDFenBu',
        'up': up,
        'down': down,
        'flat': flat,
        'total': up + down + flat,
        'time': str(data.get('qdate') or ''),
    }


def main():
    parser = argparse.ArgumentParser(
        description='获取上涨/下跌/平盘数量（仅支持当天实时数据）')
    parser.add_argument(
        '--date', default=None,
        help='日期，格式 YYYYMMDD 或 YYYY-MM-DD；省略则获取当天实时数据，指定日期仅支持当天')
    args = parser.parse_args()

    try:
        target = parse_date(args.date)
        today = datetime.now().date()
        if target is not None and target != today:
            raise ValueError(
                f'仅支持当天实时数据，指定日期 {target.isoformat()} 不是当天 '
                f'{today.isoformat()}')
    except ValueError as exc:
        print(f'日期校验失败: {exc}')
        raise SystemExit(1)

    print(f'目标日期: {today.isoformat()}')
    ok = True
    results = []
    for label, fetcher in (
            ('乐咕赚钱效应', fetch_legu_counts),
            ('东财涨跌分布', fetch_eastmoney_counts)):
        try:
            result = fetcher(args.date)
            results.append(result)
            print(f"{label}: 上涨={result['up']} 下跌={result['down']} "
                  f"平盘={result['flat']} 合计={result['total']} "
                  f"时间={result['time']}")
        except Exception as exc:
            ok = False
            print(f'{label}: 获取失败: {exc}')
    if len(results) == 2:
        left, right = results
        print('差值(乐咕-东财): '
              f"上涨={left['up'] - right['up']} "
              f"下跌={left['down'] - right['down']} "
              f"平盘={left['flat'] - right['flat']}")
    if not ok:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
