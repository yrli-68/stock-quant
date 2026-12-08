#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""BOMA 信号开关对比测试。

用法:
    python switch_test.py [--case 1|2|3] [--mode sequential|individual|both]
                          [--sw MASK] [analyze 其他选项...]

--case 1（默认）：对比 --switch 条件组，基准 000000
--case 2：对比 --swbuy 买入信号开关，基准 00000000
--case 3：对比 --swsell 卖出信号开关，基准 0000000

脚本自动执行 analyze 获取基准与各开关场景信号，筛选信号质量为“好/差”的信号，
生成 HTML/CSV 对比表。analyze 的对应开关、--verbose、--output-file 由脚本接管。
"""

import argparse
import csv
import html
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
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
    ('买入信号BOLL', '10000000'),
    ('买入信号MACD1', '01000000'),
    ('买入信号MACD2', '00100000'),
    ('买入信号ADX', '00010000'),
    ('买入信号TREND', '00001000'),
    ('买入信号KDJ', '00000100'),
]
SWSELL_GROUPS = [
    ('卖出信号BOLL1', '1000000'),
    ('卖出信号BOLL2', '0100000'),
    ('卖出信号MACD1', '0010000'),
    ('卖出信号MACD2', '0001000'),
    ('卖出信号ATR', '0000100'),
    ('卖出信号TREND', '0000010'),
    ('卖出信号KDJ', '0000001'),
]
CASE_CONFIG = {
    1: {'option': '--switch', 'groups': GROUP_LABELS, 'width': 6,
        'title': '条件组开关'},
    2: {'option': '--swbuy', 'groups': SWBUY_GROUPS, 'width': 8,
        'title': '买入信号开关'},
    3: {'option': '--swsell', 'groups': SWSELL_GROUPS, 'width': 7,
        'title': '卖出信号开关'},
}
SUMMARY_HEADERS = ['场景', '开关', '启用条件组', '基准好信号数', '当前好信号',
                   '消失好信号', '基准坏信号数', '当前坏信号', '消失坏信号',
                   '胜率']
GOOD_SUMMARY_HEADERS = ['场景', '开关', '启用条件组', '基准好信号数',
                        '当前好信号数', '保留好信号', '消失好信号',
                        '新增好信号', '好信号保留率', '原因变化']
BAD_SUMMARY_HEADERS = ['场景', '开关', '启用条件组', '基准坏信号数',
                       '当前坏信号数', '保留坏信号', '淘汰坏信号',
                       '新增坏信号', '坏信号淘汰率', '原因变化']
DIFF_HEADERS = ['场景', '开关', '差异', '策略', '日期', '股票代码',
                '收盘价', '信号', '5日涨幅', '信号质量', '基准原因', '当前原因']
BASELINE_HEADERS = ['策略', '日期', '股票代码', '收盘价', '信号',
                    '5日涨幅', '信号原因']
ANALYZE_LONG_OPTIONS = {
    '--limit', '--maxdrawdown', '--message', '--switch', '--swbuy',
    '--swsell', '--symbol', '--symbol-file', '--hot', '--start', '--end',
    '--buy-date', '--strategy', '--index', '--capital', '--output',
    '--output-file', '--threads', '--filter', '--chart', '--verbose',
    '--notify', '--plan-time', '--help',
}


def _strip_html(text):
    return html.unescape(re.sub(r'<[^>]+>', '', text)).strip()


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
                if quality not in ('好', '差') or side not in ('买入', '卖出'):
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


def _strip_analyze_args(args, ignored_option='--switch'):
    args = _normalize_analyze_args(args)
    result = []
    skip_next = False
    for arg in args:
        if skip_next:
            skip_next = False
            continue
        if arg in (ignored_option, '-of', '--output-file'):
            skip_next = True
            continue
        if arg == '--verbose':
            continue
        if (arg.startswith(ignored_option + '=')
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


def _run_analyze(base_args, mask, report_path, option='--switch'):
    cmd = [sys.executable, str(MAIN), 'analyze', *base_args,
           option, mask, '--verbose',
           '--output-file', str(report_path)]
    env = os.environ.copy()
    env['PYTHONIOENCODING'] = 'utf-8'
    proc = subprocess.run(cmd, cwd=str(BASE_DIR), env=env,
                          text=True, capture_output=True)
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or '').strip()[-3000:]
        raise RuntimeError(f'analyze 执行失败（switch={mask}）:\n{tail}')
    if not Path(report_path).exists():
        tail = (proc.stderr or proc.stdout or '').strip()[-3000:]
        raise RuntimeError(f'未生成分析报告（switch={mask}）:\n{tail}')
    return _extract_quality_signals(report_path)


def _normalize_custom_switch(value, width):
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
            f'--sw 需要{width}位0/1，或逗号分隔{width}个0/1')
    if any(d not in ('0', '1') for d in digits):
        raise SystemExit('--sw 仅允许0/1')
    return ''.join(digits)


def _build_scenarios(mode, custom_switch=None, groups=None, width=6):
    groups = groups or GROUP_LABELS
    baseline = '0' * width
    scenarios = [('基准-全部关闭', baseline, '无')]
    if custom_switch:
        scenarios.append(('指定开关', custom_switch, '自定义'))
    if mode in ('sequential', 'both'):
        digits = list(baseline)
        for i, (label, _) in enumerate(groups):
            digits[i] = '1'
            scenarios.append((f'累计开启-{label}', ''.join(digits), label))
    if mode in ('individual', 'both'):
        for i, (label, _) in enumerate(groups):
            digits = list(baseline)
            digits[i] = '1'
            scenarios.append((f'单独开启-{label}', ''.join(digits), label))
    return scenarios


def _quality_maps(records):
    good = {}
    bad = {}
    for record in records:
        target = good if record['quality'] == '好' else bad
        target[_signal_key(record)] = record
    return good, bad


def _build_comparison(baseline, scenario_defs, results):
    baseline_good, baseline_bad = _quality_maps(baseline)
    summary = []
    good_summary = []
    bad_summary = []
    good_diff = []
    bad_diff = []
    for name, mask, group in scenario_defs:
        current_good, current_bad = _quality_maps(results.get(name) or [])
        base_good_keys = set(baseline_good)
        base_bad_keys = set(baseline_bad)
        cur_good_keys = set(current_good)
        cur_bad_keys = set(current_bad)

        retained_good = base_good_keys & cur_good_keys
        lost_good = base_good_keys - cur_good_keys
        added_good = cur_good_keys - base_good_keys
        retained_bad = base_bad_keys & cur_bad_keys
        eliminated_bad = base_bad_keys - cur_bad_keys
        added_bad = cur_bad_keys - base_bad_keys

        good_reason_changes = sum(
            1 for key in retained_good
            if baseline_good[key]['reason'] != current_good[key]['reason'])
        bad_reason_changes = sum(
            1 for key in retained_bad
            if baseline_bad[key]['reason'] != current_bad[key]['reason'])
        good_retention = (f'{len(retained_good) / len(base_good_keys) * 100:.1f}%'
                          if base_good_keys else 'N/A')
        bad_elimination = (f'{len(eliminated_bad) / len(base_bad_keys) * 100:.1f}%'
                           if base_bad_keys else 'N/A')

        total_current = len(cur_good_keys) + len(cur_bad_keys)
        win_rate = (f'{len(cur_good_keys) / total_current * 100:.1f}%'
                    if total_current else 'N/A')
        summary.append([
            name, mask, group, len(base_good_keys), len(cur_good_keys),
            len(lost_good), len(base_bad_keys), len(cur_bad_keys),
            len(eliminated_bad), win_rate,
        ])
        good_summary.append([
            name, mask, group, len(base_good_keys), len(cur_good_keys),
            len(retained_good), len(lost_good), len(added_good),
            good_retention, good_reason_changes,
        ])
        bad_summary.append([
            name, mask, group, len(base_bad_keys), len(cur_bad_keys),
            len(retained_bad), len(eliminated_bad), len(added_bad),
            bad_elimination, bad_reason_changes,
        ])

        for key in sorted(added_good, key=lambda k: (
                current_good[k]['date'], current_good[k]['symbol'],
                current_good[k]['strategy'])):
            good_diff.append(_diff_row(name, mask, '新增', current_good[key]))
        for key in sorted(lost_good, key=lambda k: (
                baseline_good[k]['date'], baseline_good[k]['symbol'],
                baseline_good[k]['strategy'])):
            good_diff.append(_diff_row(name, mask, '消失', baseline_good[key]))
        for key in sorted(added_bad, key=lambda k: (
                current_bad[k]['date'], current_bad[k]['symbol'],
                current_bad[k]['strategy'])):
            bad_diff.append(_diff_row(name, mask, '新增', current_bad[key]))
        for key in sorted(eliminated_bad, key=lambda k: (
                baseline_bad[k]['date'], baseline_bad[k]['symbol'],
                baseline_bad[k]['strategy'])):
            bad_diff.append(_diff_row(name, mask, '淘汰', baseline_bad[key]))

    return summary, good_summary, bad_summary, good_diff, bad_diff


def _diff_row(name, mask, status, record):
    baseline_reason = record['reason'] if status in ('消失', '淘汰') else ''
    current_reason = record['reason'] if status == '新增' else ''
    return [
        name, mask, status, record['strategy'], record['date'],
        record['symbol'], record['close'], record['side'], record['pct'],
        record['quality'], baseline_reason, current_reason,
    ]


def _table_html(headers, rows):
    head = ''.join(f'<th>{html.escape(str(h))}</th>' for h in headers)
    body = ''.join(
        '<tr>' + ''.join(f'<td>{html.escape(str(c))}</td>' for c in row) + '</tr>'
        for row in rows)
    if not rows:
        body = (f'<tr><td colspan="{len(headers)}" '
                'style="color:#7f8c8d;">无记录</td></tr>')
    return f'<table><tr>{head}</tr>{body}</table>'


def _write_csv(path, headers, rows):
    with open(path, 'w', encoding='utf-8-sig', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(headers)
        writer.writerows(rows)


def _write_report(path, summary, good_summary, bad_summary, good_diff, bad_diff,
                  baseline, analyze_args, mode, case_info=''):
    stamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    baseline_good = [r for r in baseline if r['quality'] == '好']
    baseline_bad = [r for r in baseline if r['quality'] == '差']

    def _signal_rows(records):
        return [[r['strategy'], r['date'], r['symbol'], r['close'],
                 r['side'], r['pct'], r['reason']] for r in records]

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
    <div><strong>筛选口径:</strong> 仅保留信号质量为“好/差”的买入、卖出信号</div>
</div>
<h2>好/坏信号汇总统计</h2>
<p>胜率 = 当前好信号 / (当前好信号 + 当前坏信号) × 100%。</p>
{_table_html(SUMMARY_HEADERS, summary)}
<h2>好信号分析</h2>
<p>好信号保留率 = 当前仍保留的基准好信号数 / 基准好信号数。</p>
{_table_html(GOOD_SUMMARY_HEADERS, good_summary)}
<h3>基准好信号列表（--switch 000000）</h3>
<p>共 {len(baseline_good)} 条。</p>
{_table_html(BASELINE_HEADERS, _signal_rows(baseline_good))}
<h3>好信号差异明细</h3>
{_table_html(DIFF_HEADERS, good_diff)}
<h2>坏信号分析</h2>
<p>坏信号淘汰率 = 当前已淘汰的基准坏信号数 / 基准坏信号数。</p>
{_table_html(BAD_SUMMARY_HEADERS, bad_summary)}
<h3>基准坏信号列表（--switch 000000）</h3>
<p>共 {len(baseline_bad)} 条。</p>
{_table_html(BASELINE_HEADERS, _signal_rows(baseline_bad))}
<h3>坏信号差异明细</h3>
{_table_html(DIFF_HEADERS, bad_diff)}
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
                '  python switch_test.py --case 1 --sw 111101 -s 300725'))
    parser.add_argument('--help', action='help', help='显示本脚本帮助')
    parser.add_argument(
        '--mode', choices=['sequential', 'individual', 'both'],
        default='sequential',
        help='sequential=从000000逐位累计开启（默认）；individual=每次只开启一个条件组；both=两者都跑')
    parser.add_argument(
        '--case', type=int, choices=(1, 2, 3), default=1,
        help='1=对比--switch条件组（默认）；2=对比--swbuy；3=对比--swsell；'
             '当前 case 对应的输入选项会被忽略并由脚本自动生成')
    parser.add_argument(
        '--out', default='report', help='对比报告输出目录（默认 report）')
    parser.add_argument(
        '--sw', dest='custom_switch', default=None, metavar='MASK',
        help='额外加入对比的开关；位数随--case变化（6/8/7位）')
    args, analyze_args = parser.parse_known_args()
    case_cfg = CASE_CONFIG[args.case]
    analyze_args = _strip_analyze_args(analyze_args, case_cfg['option'])
    custom_switch = _normalize_custom_switch(
        args.custom_switch, case_cfg['width'])

    scenarios = _build_scenarios(
        args.mode, custom_switch, case_cfg['groups'], case_cfg['width'])
    out_dir = Path(args.out)
    if not out_dir.is_absolute():
        out_dir = BASE_DIR / out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    stem = f'switch_test_{stamp}'
    report_path = out_dir / f'{stem}.html'
    summary_path = out_dir / f'{stem}_summary.csv'
    good_summary_path = out_dir / f'{stem}_good_summary.csv'
    bad_summary_path = out_dir / f'{stem}_bad_summary.csv'
    good_diff_path = out_dir / f'{stem}_good_diff.csv'
    bad_diff_path = out_dir / f'{stem}_bad_diff.csv'

    print(f'对比类型: case {args.case}（{case_cfg["option"]}，'
          f'{case_cfg["title"]}）')
    print(f'analyze 参数: {" ".join(analyze_args) or "默认"}')
    print(f'对比场景: {len(scenarios)} 个，模式={args.mode}')

    results = {}
    temp_dir = tempfile.mkdtemp(prefix='switch_test_')
    try:
        for i, (name, mask, _) in enumerate(scenarios, 1):
            print(f'[{i}/{len(scenarios)}] {name}  '
                  f'{case_cfg["option"]} {mask} ...', flush=True)
            report_file = Path(temp_dir) / f'{i:02d}_{mask}.html'
            results[name] = _run_analyze(
                analyze_args, mask, report_file, case_cfg['option'])
            print(f'    好/差信号 {len(results[name])} 条', flush=True)
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)

    baseline = results[scenarios[0][0]]
    summary, good_summary, bad_summary, good_diff, bad_diff = _build_comparison(
        baseline, scenarios, results)
    _write_csv(summary_path, SUMMARY_HEADERS, summary)
    _write_csv(good_summary_path, GOOD_SUMMARY_HEADERS, good_summary)
    _write_csv(bad_summary_path, BAD_SUMMARY_HEADERS, bad_summary)
    _write_csv(good_diff_path, DIFF_HEADERS, good_diff)
    _write_csv(bad_diff_path, DIFF_HEADERS, bad_diff)
    case_info = f'case {args.case} / {case_cfg["option"]} / {case_cfg["title"]}'
    _write_report(report_path, summary, good_summary, bad_summary, good_diff,
                  bad_diff, baseline, analyze_args, args.mode, case_info)

    print()
    _print_summary('好/坏信号汇总统计', SUMMARY_HEADERS, summary)
    print()
    _print_summary('好信号分析', GOOD_SUMMARY_HEADERS, good_summary)
    print()
    _print_summary('坏信号分析', BAD_SUMMARY_HEADERS, bad_summary)
    print()
    print(f'对比报告   : {report_path}')
    print(f'汇总统计   : {summary_path}')
    print(f'好信号汇总 : {good_summary_path}')
    print(f'坏信号汇总 : {bad_summary_path}')
    print(f'好信号差异 : {good_diff_path}')
    print(f'坏信号差异 : {bad_diff_path}')


if __name__ == '__main__':
    main()
