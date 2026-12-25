#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""BOMA 信号开关对比测试。

用法:
    python switch_test.py [--case 1|2|3|4] [--mode sequential|individual|both]
                          [--sw MASK] [--base MASK] [analyze 其他选项...]

--case 1（默认）：对比 --switch 条件组，基准 000000
--case 2：对比 --swbuy 买入信号开关，基准 11111111
--case 3：对比 --swsell 卖出信号开关，基准 11111111
--case 4：以 --swbuy 11111111 + --swsell 11111111 为基准，
          分别遍历 B1..B7 与 S1..S8，输出一个汇总 HTML 测试结果

--base MASK：指定比较基准场景的掩码；缺省时使用当前 case 的默认基准。
   case 1/2/3 位数分别为 6/8/8，case 4 为 16 位（1-8 位 --swbuy，9-16 位 --swsell）。
--mask MASK：仅扫描 MASK 中为 1 的场景开关；比较基准始终保留。
  case 1/2/3：分别对应 --switch / --swbuy / --swsell 的位；
  case 4：第 1-8 位为 --swbuy，第 9-16 位为 --swsell。
case 1/2/3/4 下若命令行额外传入对应开关（--switch/--swbuy/--swsell；case4 可传 --swbuy/--swsell），
该 MASK 也会作为一个对比场景加入。

脚本自动执行 analyze 获取基准与各开关场景信号，仅统计好信号并分析其保留/变化，
生成 HTML 对比表。analyze 的对应开关、--verbose、--output-file 由脚本接管。

输出文件名：switch_<股票池>_<开始yymmdd>_<结束yymmdd>_case<N>_sw<switch>_b<swbuy>_s<swsell>_g<基准好信号占比>_<mmddHHMM>.html
股票池取 -sf 文件名（不含扩展名），未指定 -sf 时取 -s 股票代码。
"""

import argparse
import html
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent
MAIN = BASE_DIR / 'main.py'
GROUP_LABELS = [
    ('买入白名单', '100000'),
    ('买入黑名单', '010000'),
    ('卖出白名单', '001000'),
    ('卖出黑名单', '000100'),
    ('全局买入黑名单', '000010'),
    ('全局卖出黑名单', '000001'),
]
SWBUY_GROUPS = [
    ('B1 买入信号BOLL', '10000000'),
    ('B2 买入信号MACD1', '01000000'),
    ('B3 买入信号MACD2', '00100000'),
    ('B4 买入信号ADX', '00010000'),
    ('B5 买入信号TREND', '00001000'),
    ('B6 买入信号KDJ', '00000100'),
    ('B7 买入信号SAR', '00000010'),
]
SWSELL_GROUPS = [
    ('S1 卖出信号BOLL1', '10000000'),
    ('S2 卖出信号BOLL2', '01000000'),
    ('S3 卖出信号MACD1', '00100000'),
    ('S4 卖出信号MACD2', '00010000'),
    ('S5 卖出信号TREND', '00001000'),
    ('S6 卖出信号ATR', '00000100'),
    ('S7 卖出信号KDJ', '00000010'),
    ('S8 卖出信号SAR', '00000001'),
]
CASE_CONFIG = {
    1: {'option': '--switch', 'groups': GROUP_LABELS, 'width': 6,
        'title': '条件组开关'},
    2: {'option': '--swbuy', 'groups': SWBUY_GROUPS, 'width': 8,
        'title': '买入信号开关'},
    3: {'option': '--swsell', 'groups': SWSELL_GROUPS, 'width': 8,
        'title': '卖出信号开关'},
    4: {'option': '--swbuy + --swsell', 'groups': None, 'width': 8,
        'title': '买入+卖出信号组合', 'ignored': ('--swbuy', '--swsell')},
}
SUMMARY_HEADERS = ['场景', '开关', '启用条件组', '信号总数',
                   '好信号数', '好信号占比', '平均涨幅%', '去端涨幅%']
GOOD_SUMMARY_HEADERS = ['场景', '开关', '启用条件组', '基准好信号数',
                        '当前好信号数', '保留好信号', '消失好信号',
                        '新增好信号', '好信号保留率', '原因变化']
DIFF_HEADERS = ['场景', '开关', '差异', '策略', '日期', '股票代码',
                '收盘价', '信号', '5日涨幅', '信号质量', '基准原因', '当前原因']
BASELINE_HEADERS = ['日期', '股票代码', '收盘价', '信号',
                    '信号原因', '5日涨幅', '信号质量']
ANALYZE_LONG_OPTIONS = {
    '--limit', '--maxdrawdown', '--message', '--switch', '--swbuy',
    '--swsell', '--symbol', '--symbol-file', '--hot', '--start', '--end',
    '--buy-date', '--strategy', '--index', '--capital', '--output',
    '--output-file', '--threads', '--filter', '--chart', '--verbose',
    '--notify', '--plan-time', '--help',
}


def _strip_html(text):
    return html.unescape(re.sub(r'<[^>]+>', '', text)).strip()


def _quality_from_pct(pct_text, side):
    """switch_test 口径：买入涨为好；卖出跌为好；0% 归为差。"""
    try:
        text = str(pct_text or '').strip().rstrip('%')
        value = float(text)
    except (TypeError, ValueError):
        return 'N/A'
    if value != value:
        return 'N/A'
    if side == '卖出':
        return '好' if value < 0 else '差'
    return '好' if value > 0 else '差'


def _pct_value(pct_text):
    try:
        value = float(str(pct_text or '').strip().rstrip('%'))
        return value if value == value else None
    except (TypeError, ValueError):
        return None


def _avg_pct(records):
    values = []
    for record in records or []:
        value = _pct_value(record.get('pct'))
        if value is not None:
            values.append(value)
    if not values:
        return 'N/A'
    return f'{sum(values) / len(values):.2f}%'


def _trimmed_avg_pct(records):
    values = []
    for record in records or []:
        value = _pct_value(record.get('pct'))
        if value is not None:
            values.append(value)
    if not values:
        return 'N/A'
    values.sort()
    trim_count = int(len(values) * 0.05)
    if trim_count > 0 and len(values) > trim_count * 2:
        values = values[trim_count:-trim_count]
    if not values:
        return 'N/A'
    return f'{sum(values) / len(values):.2f}%'


def _extract_quality_signals(report_path):
    text = Path(report_path).read_text(encoding='utf-8')
    start = re.search(r'<h2[^>]*>\s*信号质量表\s*</h2>', text)
    if not start:
        return []
    section = text[start.end():]
    nxt = re.search(r'<h2[^>]*>', section)
    if nxt:
        section = section[:nxt.start()]

    records = []
    chunks = list(re.finditer(r'<h3[^>]*>(.*?)</h3>', section, re.S))
    for i, chunk in enumerate(chunks):
        strategy = _strip_html(chunk.group(1))
        body = section[chunk.end():]
        if i + 1 < len(chunks):
            body = body[:chunks[i + 1].start() - chunk.end()]
        for tbl in re.findall(r'<table\b.*?</table>', body, re.S):
            for row_html in re.findall(r'<tr[^>]*>(.*?)</tr>', tbl, re.S):
                cells = [_strip_html(c) for c in re.findall(
                    r'<t[dh][^>]*>(.*?)</t[dh]>', row_html, re.S)]
                if len(cells) != 7 or cells[0] == '日期':
                    continue
                date, symbol, close, side, pct, quality, reason = cells
                if quality == 'N/A' or side not in ('买入', '卖出'):
                    continue
                quality = _quality_from_pct(pct, side)
                if quality == 'N/A':
                    continue
                records.append({
                    'strategy': strategy,
                    'date': date,
                    'symbol': symbol,
                    'close': close,
                    'side': side,
                    'pct': pct,
                    'quality': quality,
                    'reason': reason,
                })

    deduped = {}
    for record in records:
        key = _signal_key(record)
        deduped[key] = record
    return sorted(deduped.values(),
                  key=lambda r: (r['date'], r['symbol'], r['strategy'], r['side']))


def _signal_key(record):
    return (record['strategy'], record['date'],
            record['symbol'], record['side'])


def _normalize_analyze_args(args):
    """兼容 -maxdrawdown 这类单横线长选项，以及可省略值的 --limit。"""
    normalized = []
    for arg in args:
        if arg.startswith('-') and not arg.startswith('--') and len(arg) > 1:
            candidate = '--' + arg[1:]
            if candidate.split('=', 1)[0] in ANALYZE_LONG_OPTIONS:
                arg = candidate
        normalized.append(arg)

    result = []
    i = 0
    while i < len(normalized):
        arg = normalized[i]
        if arg == '--limit':
            if i + 1 >= len(normalized) or normalized[i + 1].startswith('-'):
                result.append('--limit=1111')
                i += 1
                continue
        result.append(arg)
        i += 1
    return result


def _strip_analyze_args(args, ignored_options='--switch'):
    args = _normalize_analyze_args(args)
    if isinstance(ignored_options, str):
        ignored_options = (ignored_options,)
    ignored_options = tuple(ignored_options)
    result = []
    skip_next = False
    for i, arg in enumerate(args):
        if skip_next:
            skip_next = False
            continue
        if arg in ignored_options or arg in ('-of', '--output-file'):
            skip_next = True
            continue
        if arg == '--verbose':
            if i + 1 < len(args) and args[i + 1] in ('0', '1'):
                skip_next = True
            continue
        if (arg.startswith('--verbose=')
                or any(arg.startswith(opt + '=') for opt in ignored_options)
                or arg.startswith('--output-file=') or arg.startswith('-of=')):
            continue
        result.append(arg)

    sf_values = []
    for i, arg in enumerate(result):
        if arg in ('-sf', '--symbol-file') and i + 1 < len(result):
            sf_values.append(result[i + 1])
        elif arg.startswith('--symbol-file='):
            sf_values.append(arg.split('=', 1)[1])
    if any(',' in value for value in sf_values):
        raise SystemExit('switch_test.py 暂不支持多个 -sf 文件，请改用单个 -sf 或 -s。')
    return result


def _run_analyze(base_args, run_masks, report_path):
    cmd = [sys.executable, str(MAIN), 'analyze', *base_args]
    for option, mask in run_masks:
        cmd.extend([option, mask])
    cmd.extend(['--verbose', '--output-file', str(report_path)])
    label = ', '.join(f'{opt} {mask}' for opt, mask in run_masks)
    env = os.environ.copy()
    env['PYTHONIOENCODING'] = 'utf-8'
    proc = subprocess.run(cmd, cwd=str(BASE_DIR), env=env,
                          text=True, capture_output=True)
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or '').strip()[-3000:]
        raise RuntimeError(f'analyze 执行失败（{label}）:\n{tail}')
    if not Path(report_path).exists():
        tail = (proc.stderr or proc.stdout or '').strip()[-3000:]
        raise RuntimeError(f'未生成分析报告（{label}）:\n{tail}')
    return _extract_quality_signals(report_path)


def _normalize_custom_switch(value, width, option='--sw'):
    if value is None:
        return None
    text = str(value).strip()
    parts = [p.strip() for p in text.split(',') if p.strip()]
    if len(parts) == 1 and len(parts[0]) == width:
        digits = list(parts[0])
    elif len(parts) == width:
        digits = parts
    else:
        raise SystemExit(
            f'{option} 需要{width}位0/1，或逗号分隔{width}个0/1')
    if any(d not in ('0', '1') for d in digits):
        raise SystemExit(f'{option} 仅允许0/1')
    return ''.join(digits)


def _normalize_mask_filter(value, width, case, label='--mask'):
    if value is None:
        return None
    text = str(value).strip()
    if len(text) != width or any(ch not in ('0', '1') for ch in text):
        raise SystemExit(f'{label} 需要{width}位0/1（case {case}）')
    return text


def _build_scenarios(mode, custom_switch=None, groups=None, width=6,
                     option='--switch', mask_filter=None, base_mask=None):
    groups = groups or GROUP_LABELS
    zero_base = '0' * width
    baseline = (base_mask if base_mask is not None else
                ('1' * width if option in ('--swbuy', '--swsell')
                 else zero_base))
    if baseline == zero_base:
        baseline_name = '基准-全部关闭'
    elif baseline == '1' * width:
        baseline_name = '基准-全部开启'
    else:
        baseline_name = '基准-自定义'

    def _add(name, mask, group, run_masks=None):
        return {'name': name, 'mask': mask, 'group': group,
                'run_masks': run_masks or [(option, mask)]}

    def _selected(index):
        return mask_filter is None or mask_filter[index] == '1'

    scenarios = [_add(baseline_name, baseline, '无')]
    if custom_switch:
        scenarios.append(_add('指定开关', custom_switch, '自定义'))
    if mode in ('sequential', 'both'):
        digits = list(zero_base)
        for i, (label, _) in enumerate(groups):
            if not _selected(i):
                continue
            digits[i] = '1'
            scenarios.append(_add(f'累计开启-{label}', ''.join(digits), label))
    if mode in ('individual', 'both'):
        for i, (label, _) in enumerate(groups):
            if not _selected(i):
                continue
            digits = list(zero_base)
            digits[i] = '1'
            scenarios.append(_add(f'单独开启-{label}', ''.join(digits), label))
    return scenarios


def _build_case4_scenarios(mode, custom_switch=None, mask_filter=None,
                           base_mask=None):
    """case 4：基准买卖全开，再分别遍历 B1..B7 与 S1..S8。"""
    buy_base = '0' * 8
    sell_base = '0' * 8
    baseline_buy = base_mask[:8] if base_mask is not None else '1' * 8
    baseline_sell = base_mask[8:16] if base_mask is not None else '1' * 8
    buy_selected = ([True] * len(SWBUY_GROUPS) if mask_filter is None
                    else [ch == '1' for ch in mask_filter[:8]])
    sell_selected = ([True] * len(SWSELL_GROUPS) if mask_filter is None
                     else [ch == '1' for ch in mask_filter[8:16]])

    def _add(name, group, buy_mask, sell_mask):
        return {
            'name': name,
            'mask': f'B={buy_mask} S={sell_mask}',
            'group': group,
            'run_masks': [('--swbuy', buy_mask), ('--swsell', sell_mask)],
        }

    if baseline_buy == '1' * 8 and baseline_sell == '1' * 8:
        baseline_name = '基准-买卖全开'
    elif baseline_buy == '0' * 8 and baseline_sell == '0' * 8:
        baseline_name = '基准-买卖全关'
    else:
        baseline_name = '基准-自定义'
    scenarios = [_add(baseline_name, '无',
                      baseline_buy, baseline_sell)]
    if custom_switch:
        scenarios.append(_add('指定买入开关', '自定义',
                              custom_switch, sell_base))

    if mode in ('sequential', 'both'):
        buy_digits = list(buy_base)
        for i, (label, _) in enumerate(SWBUY_GROUPS):
            if not buy_selected[i]:
                continue
            buy_digits[i] = '1'
            scenarios.append(_add(f'累计开启-{label}', label,
                                  ''.join(buy_digits), sell_base))
        sell_digits = list(sell_base)
        for i, (label, _) in enumerate(SWSELL_GROUPS):
            if not sell_selected[i]:
                continue
            sell_digits[i] = '1'
            scenarios.append(_add(f'累计开启-{label}', label,
                                  buy_base, ''.join(sell_digits)))
    if mode in ('individual', 'both'):
        for i, (label, _) in enumerate(SWBUY_GROUPS):
            if not buy_selected[i]:
                continue
            buy_digits = list(buy_base)
            buy_digits[i] = '1'
            scenarios.append(_add(f'单独开启-{label}', label,
                                  ''.join(buy_digits), sell_base))
        for i, (label, _) in enumerate(SWSELL_GROUPS):
            if not sell_selected[i]:
                continue
            sell_digits = list(sell_base)
            sell_digits[i] = '1'
            scenarios.append(_add(f'单独开启-{label}', label,
                                  buy_base, ''.join(sell_digits)))
    return scenarios


def _add_command_mask_scenarios(case, raw_args, scenarios, width=8):
    """将命令行显式传入的开关 MASK 加入对比场景。"""
    args = _normalize_analyze_args(raw_args)

    def _insert(scenario):
        run_masks = scenario.get('run_masks') or []
        if not any(s.get('run_masks') == run_masks for s in scenarios):
            scenarios.insert(1, scenario)

    if case == 2:
        raw_buy = _last_arg_value(args, ('--swbuy',))
        if raw_buy is not None:
            buy_mask = _normalize_custom_switch(raw_buy, width, '--swbuy')
            _insert({
                'name': '指定开关(--swbuy)',
                'mask': buy_mask,
                'group': '自定义',
                'run_masks': [('--swbuy', buy_mask)],
            })
    elif case == 3:
        raw_sell = _last_arg_value(args, ('--swsell',))
        if raw_sell is not None:
            sell_mask = _normalize_custom_switch(raw_sell, width, '--swsell')
            _insert({
                'name': '指定开关(--swsell)',
                'mask': sell_mask,
                'group': '自定义',
                'run_masks': [('--swsell', sell_mask)],
            })
    elif case == 4:
        raw_buy = _last_arg_value(args, ('--swbuy',))
        raw_sell = _last_arg_value(args, ('--swsell',))
        if raw_buy is not None or raw_sell is not None:
            buy_mask = (_normalize_custom_switch(raw_buy, width, '--swbuy')
                        if raw_buy is not None else '0' * width)
            sell_mask = (_normalize_custom_switch(raw_sell, width, '--swsell')
                         if raw_sell is not None else '0' * width)
            if raw_buy is not None and raw_sell is not None:
                opt_label = '--swbuy+--swsell'
            elif raw_buy is not None:
                opt_label = '--swbuy'
            else:
                opt_label = '--swsell'
            _insert({
                'name': f'指定开关({opt_label})',
                'mask': f'B={buy_mask} S={sell_mask}',
                'group': '自定义',
                'run_masks': [('--swbuy', buy_mask),
                              ('--swsell', sell_mask)],
            })
    return scenarios


def _quality_maps(records):
    good = {}
    for record in records:
        if record['quality'] == '好':
            good[_signal_key(record)] = record
    return good


def _build_comparison(baseline, scenario_defs, results):
    baseline_good = _quality_maps(baseline)
    summary = []
    good_summary = []
    good_diff = []
    for scenario in scenario_defs:
        name = scenario['name']
        mask = scenario['mask']
        group = scenario['group']
        records = results.get(name) or []
        current_good = _quality_maps(records)
        base_good_keys = set(baseline_good)
        cur_good_keys = set(current_good)

        retained_good = base_good_keys & cur_good_keys
        lost_good = base_good_keys - cur_good_keys
        added_good = cur_good_keys - base_good_keys

        good_reason_changes = sum(
            1 for key in retained_good
            if baseline_good[key]['reason'] != current_good[key]['reason'])
        good_retention = (f'{len(retained_good) / len(base_good_keys) * 100:.1f}%'
                          if base_good_keys else 'N/A')

        count_good = len(current_good)
        total_signal = len(records)

        def _ratio(count):
            return f'{count / total_signal * 100:.1f}%' if total_signal else 'N/A'

        summary.append([
            name, mask, group, total_signal,
            count_good, _ratio(count_good),
            _avg_pct(records),
            _trimmed_avg_pct(records),
        ])
        good_summary.append([
            name, mask, group, len(base_good_keys), len(cur_good_keys),
            len(retained_good), len(lost_good), len(added_good),
            good_retention, good_reason_changes,
        ])

        for key in sorted(added_good, key=lambda k: (
                current_good[k]['date'], current_good[k]['symbol'],
                current_good[k]['strategy'])):
            good_diff.append(_diff_row(name, mask, '新增', current_good[key]))
        for key in sorted(lost_good, key=lambda k: (
                baseline_good[k]['date'], baseline_good[k]['symbol'],
                baseline_good[k]['strategy'])):
            good_diff.append(_diff_row(name, mask, '消失', baseline_good[key]))

    return summary, good_summary, good_diff


def _diff_row(name, mask, status, record):
    baseline_reason = record['reason'] if status in ('消失', '淘汰') else ''
    current_reason = record['reason'] if status == '新增' else ''
    return [
        name, mask, status, record['strategy'], record['date'],
        record['symbol'], record['close'], record['side'], record['pct'],
        record['quality'], baseline_reason, current_reason,
    ]


def _table_html(headers, rows, cell_styles=None):
    cell_styles = cell_styles or {}

    def _style_attr(index):
        style = cell_styles.get(index)
        return f' style="{style}"' if style else ''

    head = ''.join(
        f'<th{_style_attr(i)}>{html.escape(str(h))}</th>'
        for i, h in enumerate(headers))
    body = ''.join(
        '<tr>' + ''.join(
            f'<td{_style_attr(i)}>{html.escape(str(c))}</td>'
            for i, c in enumerate(row)) + '</tr>'
        for row in rows)
    if not rows:
        body = (f'<tr><td colspan="{len(headers)}" '
                'style="color:#7f8c8d;">无记录</td></tr>')
    return f'<table><tr>{head}</tr>{body}</table>'


def _write_report(path, summary, good_summary, good_diff,
                  baseline, analyze_args, mode, case_info='',
                  scenarios=None, results=None):
    stamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    baseline_records = list(baseline or [])

    scenario_keys = []
    for scenario in (scenarios or [])[1:]:
        name = scenario['name']
        display_name = name
        if display_name.startswith('单独开启-'):
            display_name = display_name[len('单独开启-'):]
        scenario_keys.append((
            display_name,
            {_signal_key(r) for r in (results or {}).get(name) or []},
        ))
    baseline_headers = BASELINE_HEADERS + [name for name, _ in scenario_keys]
    baseline_cell_styles = {
        0: 'min-width:92px;white-space:nowrap;',
        3: 'width:4em;min-width:4em;max-width:4em;white-space:nowrap;',
        4: 'width:8em;min-width:8em;max-width:8em;white-space:normal;',
    }

    def _signal_rows(records):
        rows = []
        for r in records:
            key = _signal_key(r)
            quality = '坏' if r.get('quality') == '差' else r.get('quality')
            row = [r['date'], r['symbol'], r['close'], r['side'],
                   r['reason'], r['pct'], quality]
            row.extend('*' if key in keys else ''
                       for _, keys in scenario_keys)
            rows.append(row)
        return rows

    doc = f'''<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<title>BOMA 信号开关对比测试</title>
<style>
body {{ font-family: 'Microsoft YaHei', sans-serif; max-width: 1500px;
       margin: 0 auto; padding: 20px; color: #2c3e50; background: #fafafa; }}
h1 {{ border-bottom: 3px solid #3498db; padding-bottom: 8px; }}
h2 {{ border-bottom: 2px solid #bdc3c7; padding-bottom: 6px; margin-top: 30px; }}
table {{ border-collapse: collapse; width: 100%; margin: 12px 0; font-size: 13px; }}
th, td {{ border: 1px solid #ddd; padding: 6px 8px; text-align: center; }}
th {{ background: #3498db; color: white; }}
tr:nth-child(even) {{ background: #f2f2f2; }}
.info {{ background: #ecf0f1; padding: 12px; border-radius: 5px; }}
</style>
</head>
<body>
<h1>BOMA 信号开关对比测试</h1>
<div class="info">
    <div><strong>生成时间:</strong> {stamp}</div>
    <div><strong>对比模式:</strong> {html.escape(mode)}</div>
    <div><strong>对比类型:</strong> {html.escape(case_info)}</div>
    <div><strong>analyze 参数:</strong> {html.escape(' '.join(analyze_args) or '默认')}</div>
    <div><strong>筛选口径:</strong> 买入信号：5日涨幅>0%为好；卖出信号：5日涨幅<0%为好。仅统计好信号</div>
</div>
<h2>信号汇总统计</h2>
<p>信号总数 = 全部信号数；好信号占比 = 好信号数 / 信号总数 × 100%；平均涨幅% = 全部信号5日涨幅的平均值；去端涨幅% = 剔除5日涨幅排序最前5%和最后5%数据项后剩余数据项的5日涨幅平均值。</p>
{_table_html(SUMMARY_HEADERS, summary)}
<h3>基准信号列表</h3>
<p>共 {len(baseline_records)} 条；场景列标注 * 表示该信号在对应场景结果中仍存在。</p>
{_table_html(baseline_headers, _signal_rows(baseline_records), baseline_cell_styles)}
</body>
</html>'''
    Path(path).write_text(doc, encoding='utf-8')


def _print_summary(title, headers, rows):
    print(title)
    widths = [len(h) for h in headers]
    for row in rows:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], len(str(cell)))
    print('\t'.join(h.ljust(widths[i]) for i, h in enumerate(headers)))
    print('\t'.join('-' * w for w in widths))
    for row in rows:
        print('\t'.join(str(c).ljust(widths[i]) for i, c in enumerate(row)))


def _arg_value(args, names):
    for i, arg in enumerate(args):
        for name in names:
            if arg == name and i + 1 < len(args):
                return args[i + 1]
            if arg.startswith(name + '='):
                return arg.split('=', 1)[1]
    return None


def _last_arg_value(args, names):
    value = None
    for i, arg in enumerate(args):
        for name in names:
            if arg == name and i + 1 < len(args):
                value = args[i + 1]
            elif arg.startswith(name + '='):
                value = arg.split('=', 1)[1]
    return value


def _union_mask(scenarios, option):
    width = 0
    for scenario in scenarios:
        for opt, mask in scenario.get('run_masks') or []:
            if opt == option:
                width = max(width, len(mask))
    if width == 0:
        return ''
    digits = ['0'] * width
    for scenario in scenarios:
        for opt, mask in scenario.get('run_masks') or []:
            if opt != option:
                continue
            for i, ch in enumerate(mask):
                if ch == '1':
                    digits[i] = '1'
    return ''.join(digits)


def _command_mask(args, option):
    value = _last_arg_value(args, (option,))
    if value is None:
        return ''
    return re.sub(r'[^0-9]+', '', str(value))


def _mask_tag(prefix, value, width):
    digits = str(value or '')
    if not digits:
        digits = '0' * width
    return f'{prefix}{digits}'


def _parse_date(value):
    if not value:
        return None
    for fmt in ('%Y%m%d', '%Y-%m-%d'):
        try:
            return datetime.strptime(str(value).strip(), fmt)
        except ValueError:
            continue
    return None


def _resolve_period(analyze_args):
    start = _parse_date(_arg_value(analyze_args, ('-st', '--start')))
    end = _parse_date(_arg_value(analyze_args, ('-e', '--end')))
    try:
        duration = int(_arg_value(analyze_args, ('-d', '--duration')))
    except (TypeError, ValueError):
        duration = 364
    if start is None and end is None:
        end = datetime.now()
        start = end - timedelta(days=duration)
    elif start is None:
        start = end - timedelta(days=duration)
    elif end is None:
        end = start + timedelta(days=duration)
    return start.strftime('%y%m%d'), end.strftime('%y%m%d')


def _baseline_good_tag(baseline):
    total = len(baseline)
    good = sum(1 for record in baseline if record.get('quality') == '好')
    return f'g{int(good / total * 100) if total else 0}'


def _pool_tag(analyze_args):
    file_value = _arg_value(analyze_args, ('-sf', '--symbol-file'))
    if file_value:
        value = Path(str(file_value).strip()).stem
    else:
        symbols = _arg_value(analyze_args, ('-s', '--symbol')) or 'pool'
        parts = [p for p in re.split(r'[,\s，]+', str(symbols).strip()) if p]
        value = '_'.join(parts) or 'pool'
    value = re.sub(r'[^\w.-]+', '_', value).strip('_')
    return value or 'pool'


def _build_report_stem(args, scenarios, analyze_args, baseline):
    start_tag, end_tag = _resolve_period(analyze_args)
    if args.case == 1:
        switch_mask = _union_mask(scenarios, '--switch')
        buy_mask = _command_mask(analyze_args, '--swbuy')
        sell_mask = _command_mask(analyze_args, '--swsell')
    elif args.case == 2:
        switch_mask = _command_mask(analyze_args, '--switch')
        buy_mask = _union_mask(scenarios, '--swbuy')
        sell_mask = _command_mask(analyze_args, '--swsell')
    elif args.case == 3:
        switch_mask = _command_mask(analyze_args, '--switch')
        buy_mask = _command_mask(analyze_args, '--swbuy')
        sell_mask = _union_mask(scenarios, '--swsell')
    else:
        switch_mask = _command_mask(analyze_args, '--switch')
        buy_mask = _union_mask(scenarios, '--swbuy')
        sell_mask = _union_mask(scenarios, '--swsell')
    switch_mask = switch_mask or '111111'
    pool_tag = _pool_tag(analyze_args)
    time_tag = datetime.now().strftime('%m%d%H%M')
    return (f'switch_{pool_tag}_{start_tag}_{end_tag}_case{args.case}'
            f'_{_mask_tag("sw", switch_mask, 6)}'
            f'_{_mask_tag("b", buy_mask, 8)}'
            f'_{_mask_tag("s", sell_mask, 8)}'
            f'_{_baseline_good_tag(baseline)}_{time_tag}')


def main():
    parser = argparse.ArgumentParser(
        add_help=False,
        description='BOMA 信号开关对比测试',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=('示例:\n'
                '  python switch_test.py -s 300725 -st 20240101 -e 20241231\n'
                '  python switch_test.py --mode individual -sf input/pool.txt\n'
                '  python switch_test.py --mode both -s 300725\n'
                '  python switch_test.py --case 2 -s 300725\n'
                '  python switch_test.py --case 3 -s 300725\n'
                '  python switch_test.py --case 4 -s 300725\n'
                '  python switch_test.py --case 1 --mask 101000 --mode individual -s 300725\n'
                '  python switch_test.py --case 1 --switch 101010 -s 300725\n'
                '  python switch_test.py --case 4 --mask 1000000010000000 -s 300725\n'
                '  python switch_test.py --case 1 --sw 111101 -s 300725'))
    parser.add_argument('--help', action='help', help='显示本脚本帮助')
    parser.add_argument(
        '--mode', choices=['sequential', 'individual', 'both'],
        default='individual',
        help='individual=每次只开启一个条件组（默认）；sequential=逐位累计开启；both=两者都跑')
    parser.add_argument(
        '--case', type=int, choices=(1, 2, 3, 4), default=1,
        help='1=对比--switch条件组（默认）；2=对比--swbuy；3=对比--swsell；'
             '4=以买卖全开为基准，遍历--swbuy与--swsell；'
             'case1 下命令行 --switch 会额外加入对比；其他 case 对应输入选项由脚本自动生成')
    parser.add_argument(
        '--out', default='report', help='对比报告输出目录（默认 report）')
    parser.add_argument(
        '--sw', dest='custom_switch', default=None, metavar='MASK',
        help='额外加入对比的开关；位数随--case变化（6/8/8/8位，case4为买入开关）')
    parser.add_argument(
        '--mask', default=None, metavar='MASK',
        help='仅扫描MASK中为1的场景开关，比较基准始终保留；'
             'case1/2/3位数分别为6/8/8，case4为16位（1-8位--swbuy，9-16位--swsell）')
    parser.add_argument(
        '--base', default=None, metavar='MASK',
        help='指定比较基准场景的掩码；缺省时使用当前case默认基准；'
             'case1/2/3位数分别为6/8/8，case4为16位（1-8位--swbuy，9-16位--swsell）')
    aliases = {'-case': '--case', '-mask': '--mask', '-mode': '--mode',
               '-out': '--out', '-sw': '--sw', '-base': '--base'}
    raw_argv = []
    for arg in sys.argv[1:]:
        replaced = aliases.get(arg)
        if replaced is None:
            for short, long in aliases.items():
                if arg.startswith(short + '='):
                    replaced = long + arg[len(short):]
                    break
        raw_argv.append(replaced if replaced is not None else arg)
    args, analyze_args = parser.parse_known_args(raw_argv)
    raw_analyze_args = list(analyze_args)
    case_cfg = CASE_CONFIG[args.case]
    ignored_options = case_cfg.get('ignored', (case_cfg['option'],))
    analyze_args = _strip_analyze_args(analyze_args, ignored_options)
    custom_switch = _normalize_custom_switch(
        args.custom_switch, case_cfg['width'])
    mask_width = 16 if args.case == 4 else case_cfg['width']
    mask_filter = _normalize_mask_filter(args.mask, mask_width, args.case)
    base_mask = _normalize_mask_filter(
        args.base, mask_width, args.case, '--base')

    if args.case == 4:
        scenarios = _build_case4_scenarios(
            args.mode, custom_switch, mask_filter, base_mask)
    else:
        scenarios = _build_scenarios(
            args.mode, custom_switch, case_cfg['groups'],
            case_cfg['width'], case_cfg['option'], mask_filter, base_mask)
    if args.case == 1:
        raw_switch = _last_arg_value(
            raw_analyze_args, ('-switch', '--switch'))
        command_switch = (_normalize_custom_switch(
            raw_switch, case_cfg['width'], '--switch')
            if raw_switch is not None else None)
        run_masks = [('--switch', command_switch)] if command_switch else []
        if run_masks and not any(
                scenario.get('run_masks') == run_masks
                for scenario in scenarios):
            scenarios.insert(1, {
                'name': '指定开关(--switch)',
                'mask': command_switch,
                'group': '自定义',
                'run_masks': run_masks,
            })
    elif args.case in (2, 3, 4):
        scenarios = _add_command_mask_scenarios(
            args.case, raw_analyze_args, scenarios,
            case_cfg['width'])
    out_dir = Path(args.out)
    if not out_dir.is_absolute():
        out_dir = BASE_DIR / out_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    print(f'对比类型: case {args.case}（{case_cfg["option"]}，'
          f'{case_cfg["title"]}）')
    print(f'analyze 参数: {" ".join(analyze_args) or "默认"}')
    if mask_filter:
        print(f'场景筛选 mask: {mask_filter}')
    print(f'对比场景: {len(scenarios)} 个，模式={args.mode}')

    results = {}
    temp_dir = tempfile.mkdtemp(prefix='switch_test_')
    try:
        for i, scenario in enumerate(scenarios, 1):
            name = scenario['name']
            mask = scenario['mask']
            print(f'[{i}/{len(scenarios)}] {name}  {mask} ...',
                  flush=True)
            safe_mask = re.sub(r'[^\w.-]+', '_', mask)
            report_file = Path(temp_dir) / f'{i:02d}_{safe_mask}.html'
            results[name] = _run_analyze(
                analyze_args, scenario['run_masks'], report_file)
            good_count = sum(
                1 for r in results[name] if r.get('quality') == '好')
            print(f'    信号 {len(results[name])} 条，好信号 {good_count} 条',
                  flush=True)
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)

    baseline = results[scenarios[0]['name']]
    stem = _build_report_stem(args, scenarios, analyze_args, baseline)
    report_path = out_dir / f'{stem}.html'
    summary, good_summary, good_diff = _build_comparison(
        baseline, scenarios, results)
    case_info = f'case {args.case} / {case_cfg["option"]} / {case_cfg["title"]}'
    if mask_filter:
        case_info += f' / mask {mask_filter}'
    _write_report(report_path, summary, good_summary, good_diff,
                  baseline, analyze_args, args.mode, case_info,
                  scenarios=scenarios, results=results)

    print()
    _print_summary('信号汇总统计', SUMMARY_HEADERS, summary)
    print()
    _print_summary('好信号分析', GOOD_SUMMARY_HEADERS, good_summary)
    print()
    print(f'对比报告: {report_path}')


if __name__ == '__main__':
    main()
