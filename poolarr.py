#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""股票池区间涨幅统计工具。

用法:
    python poolarr.py -st 20250701 -e 20251231 -sf input/pool.txt -m hs

-m 板块:
    sh = 上证指数成分股
    sz = 深证成指成分股
    hs = 沪深300成分股
    zz = 中证1000成分股

价格使用前复权收盘价；区间首尾取开始日/结束日之间实际存在的交易日。
结果按区间涨幅从高到低输出到 CSV。
"""

import argparse
import csv
import re
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.data_fetcher import DataFetcher


BOARDS = {
    'sh': {'index_code': '000001', 'name': '上证指数'},
    'sz': {'index_code': '399001', 'name': '深证成指'},
    'hs': {'index_code': '000300', 'name': '沪深300'},
    'zz': {'index_code': '000852', 'name': '中证1000'},
}
CSV_HEADERS = ['排名', '股票代码', '股票名称', '板块', '起始日期',
               '起始价', '结束日期', '结束价', '涨幅(%)', '复权类型']


def _parse_date(value):
    text = str(value or '').strip()
    for fmt in ('%Y%m%d', '%Y-%m-%d'):
        try:
            return datetime.strptime(text, fmt).strftime('%Y-%m-%d')
        except ValueError:
            continue
    raise argparse.ArgumentTypeError(
        f'日期格式错误: {value}，期望 YYYYMMDD 或 YYYY-MM-DD')


def _read_symbols(path):
    p = Path(path)
    if not p.is_absolute():
        p = ROOT / p
    if not p.exists():
        alt = ROOT / 'input' / Path(path).name
        if alt.exists():
            p = alt
        else:
            raise FileNotFoundError(f'股票池文件不存在: {path}')
    text = p.read_text(encoding='utf-8')
    symbols = []
    seen = set()
    for token in re.split(r'[,\s，]+', text):
        m = re.search(r'(?<!\d)(\d{6})(?!\d)', token)
        if not m:
            continue
        code = m.group(1)
        if code not in seen:
            seen.add(code)
            symbols.append(code)
    return symbols


def _extract_constituents(ak, index_code):
    """获取指数成分股，返回 {code: name}。"""
    loaders = [
        ('index_stock_cons', '品种代码', '品种名称'),
        ('index_stock_cons_csindex', '成分券代码', '成分券名称'),
        ('index_stock_cons_weight_csindex', '成分券代码', '成分券名称'),
        ('index_stock_cons_sina', '品种代码', '品种名称'),
    ]
    last_error = None
    for func_name, code_col, name_col in loaders:
        fn = getattr(ak, func_name, None)
        if fn is None:
            continue
        try:
            df = fn(symbol=index_code)
        except Exception as exc:
            last_error = exc
            continue
        if df is None or len(df) == 0:
            continue
        code_col = code_col if code_col in df.columns else None
        if code_col is None:
            for col in df.columns:
                vals = df[col].astype(str).str.extract(
                    r'(?<!\d)(\d{6})(?!\d)')[0].dropna()
                if len(vals) >= max(1, len(df) // 2):
                    code_col = col
                    break
        if code_col is None:
            continue
        name_col = name_col if name_col in df.columns else None
        out = {}
        for _, row in df.iterrows():
            m = re.search(r'(?<!\d)(\d{6})(?!\d)', str(row.get(code_col, '')))
            if not m:
                continue
            code = m.group(1)
            name = str(row.get(name_col, '') or '').strip() if name_col else ''
            if code and code not in out:
                out[code] = name
        if out:
            return out
    raise RuntimeError(f'获取指数 {index_code} 成分股失败: {last_error}')


def _get_constituents(index_code):
    try:
        import akshare as ak
    except ImportError as exc:
        raise RuntimeError('缺少 akshare，无法获取指数成分股') from exc
    return _extract_constituents(ak, index_code)


def _name_from_db(symbol):
    try:
        from core.db import fetch_stock_info
        info = fetch_stock_info(symbol, force=True)
        if info and info.get('name'):
            return str(info['name']).strip()
    except Exception:
        pass
    return ''


def _fetch_return(fetcher, symbol, start_date, end_date):
    df = fetcher.get_stock_data(symbol, start_date, end_date, adjust='qfq')
    if df is None or len(df) < 2:
        return None
    close = pd.to_numeric(df['close'], errors='coerce').dropna()
    if len(close) < 2:
        return None
    first_date = close.index[0]
    last_date = close.index[-1]
    first_price = float(close.iloc[0])
    last_price = float(close.iloc[-1])
    if first_price <= 0:
        return None
    ret = (last_price / first_price - 1.0) * 100.0
    return {
        'first_date': pd.Timestamp(first_date).strftime('%Y-%m-%d'),
        'first_price': first_price,
        'last_date': pd.Timestamp(last_date).strftime('%Y-%m-%d'),
        'last_price': last_price,
        'return': ret,
    }


def main():
    parser = argparse.ArgumentParser(
        description='股票池区间复权涨幅统计（按指数成分股过滤）')
    parser.add_argument('-st', '--start', default=None, type=_parse_date,
                        help='开始日期 YYYYMMDD；省略时为结束时间前365天')
    parser.add_argument('-e', '--end', required=True, type=_parse_date,
                        help='结束日期 YYYYMMDD')
    parser.add_argument('-sf', '--symbol-file', required=True,
                        help='股票池文件，代码以空格/逗号/换行分隔')
    parser.add_argument('-m', '--market', default=None,
                        type=str.lower, choices=list(BOARDS.keys()),
                        help='板块：sh=上证指数 / sz=深证成指 / hs=沪深300 / zz=中证1000；不指定则分析全部股票')
    parser.add_argument('-o', '--output', default=None,
                        help='输出CSV路径；默认 report/poolarr_<板块>_<start>_<end>.csv')
    args = parser.parse_args()
    if args.start is None:
        args.start = (pd.Timestamp(args.end) - pd.Timedelta(days=365)).strftime('%Y-%m-%d')

    if args.start > args.end:
        parser.error('开始日期不能晚于结束日期')

    board = BOARDS[args.market] if args.market else None
    symbols = _read_symbols(args.symbol_file)
    if not symbols:
        parser.error(f'股票池文件无有效6位股票代码: {args.symbol_file}')

    print(f'股票池: {args.symbol_file}，输入 {len(symbols)} 只')
    if board:
        print(f'板块: {args.market}（{board["name"]} {board["index_code"]}）')
    else:
        print('板块: 全部股票（未指定 -m）')
    print(f'区间: {args.start} ~ {args.end}，复权类型: qfq')

    if board:
        print('正在获取指数成分股...')
        try:
            members = _get_constituents(board['index_code'])
        except Exception as exc:
            print(f'错误: {exc}', file=sys.stderr)
            return 1
        print(f'指数成分股: {len(members)} 只')
        targets = [s for s in symbols if s in members]
        skipped = len(symbols) - len(targets)
        print(f'属于该板块: {len(targets)} 只，已跳过非板块股票: {skipped} 只')
    else:
        members = {}
        targets = list(symbols)
        skipped = 0
        print(f'待分析股票: {len(targets)} 只')

    fetcher = DataFetcher()
    rows = []
    failed = []
    for i, symbol in enumerate(targets, 1):
        print(f'[{i}/{len(targets)}] {symbol} ...', end=' ', flush=True)
        try:
            item = _fetch_return(fetcher, symbol, args.start, args.end)
        except Exception as exc:
            item = None
            failed.append((symbol, str(exc)))
        if item is None:
            if not any(s == symbol for s, _ in failed):
                failed.append((symbol, '数据不足'))
            print('跳过')
            continue
        rows.append({
            'code': symbol,
            'name': members.get(symbol) or _name_from_db(symbol),
            'board': board['name'] if board else '全部',
            **item,
        })
        print(f'{item["first_date"]} {item["first_price"]:.4f} -> '
              f'{item["last_date"]} {item["last_price"]:.4f}，'
              f'{item["return"]:.2f}%')

    rows.sort(key=lambda r: r['return'], reverse=True)

    if args.output:
        output = Path(args.output)
        if not output.is_absolute():
            output = ROOT / output
    else:
        stamp_start = args.start.replace('-', '')
        stamp_end = args.end.replace('-', '')
        mode_tag = args.market or 'all'
        output = ROOT / 'report' / (
            f'poolarr_{mode_tag}_{stamp_start}_{stamp_end}.csv')
    output.parent.mkdir(parents=True, exist_ok=True)

    with open(output, 'w', encoding='utf-8-sig', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(CSV_HEADERS)
        for rank, row in enumerate(rows, 1):
            writer.writerow([
                rank, row['code'], row['name'], row['board'],
                row['first_date'], f'{row["first_price"]:.4f}',
                row['last_date'], f'{row["last_price"]:.4f}',
                f'{row["return"]:.2f}', 'qfq',
            ])

    print()
    print(f'有效结果: {len(rows)} 只，跳过/失败: {len(failed)} 只')
    if rows:
        print('涨幅前 10:')
        for rank, row in enumerate(rows[:10], 1):
            print(f'  {rank:>2}. {row["code"]} {row["name"]:<8} '
                  f'{row["return"]:>8.2f}%')
    print(f'CSV 已输出: {output}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
