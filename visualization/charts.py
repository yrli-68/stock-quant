# 可视化模块 - 图表生成器
# 使用 matplotlib 和 mplfinance 绘制各类量化分析图表
# 所有图表均支持中文字体显示

import matplotlib
matplotlib.use('Agg')  # 使用非交互式后端，避免GUI相关错误
import matplotlib.pyplot as plt
import matplotlib.font_manager as fm
import matplotlib.ticker as mticker
from matplotlib.collections import LineCollection, PatchCollection
from matplotlib.patches import Rectangle
import mplfinance as mpf
import pandas as pd
import numpy as np
import os
import warnings
import functools
import threading
from datetime import datetime

# 忽略matplotlib的一些非关键警告
warnings.filterwarnings('ignore', category=UserWarning, module='matplotlib')

# matplotlib/mplfinance 使用 pyplot 全局状态，多线程并发绘图不安全，
# 用全局锁串行化所有绘图调用（数据抓取/策略计算仍可并行）。
_PLOT_LOCK = threading.Lock()


def _synchronized_plot(func):
    """装饰器：使绘图方法在多线程环境下串行执行，避免 pyplot 状态竞争"""
    @functools.wraps(func)
    def wrapper(self, *args, **kwargs):
        with _PLOT_LOCK:
            return func(self, *args, **kwargs)
    return wrapper


@functools.lru_cache(maxsize=64)
def _cached_breadth_adl(start_date, end_date, universe_code='ALL_A'):
    """进程内缓存 market_breadth 的 ADL 查询结果。"""
    try:
        from core.db import fetch_market_breadth_adl
        rows = fetch_market_breadth_adl(start_date, end_date,
                                        universe_code=universe_code, force=True)
    except Exception:
        return ()
    return tuple(rows)

# ============================================================================
# X 轴日期刻度
# ============================================================================


def _adaptive_month_ticks(index, fig_width_in=16.0, fontsize=10):
    """生成自适应月度 x 轴刻度，标签格式为 YY-MM（如 25-06）。

    依据图宽、字号与标签近似宽度估算可容纳的标签数量，选择能避免文字重叠的
    最小月份间隔（1/2/3/4/6/12/24/36 个月）；并在首个刻度与第二个刻度过近时
    去掉首个刻度。返回 (ticks, labels)，ticks 为 index 中的整数位置。
    """
    month_idx = []
    prev_ym = None
    for i, d in enumerate(index):
        try:
            ym = (d.year, d.month)
        except AttributeError:
            dt = pd.Timestamp(d)
            ym = (dt.year, dt.month)
        if ym != prev_ym:
            month_idx.append(i)
            prev_ym = ym
    if not month_idx:
        return [], []

    # 数字字符宽度约为 0.62×字号；另预留约 1.4×字号间隙。
    # mplfinance 会占用较多左右留白，实际绘图区约图宽的 65%，据此保守估算。
    label_pt = 5 * fontsize * 0.62
    gap_pt = fontsize * 1.4
    usable_pt = max(60.0, fig_width_in * 72.0 * 0.65)
    max_labels = max(2, int(usable_pt / (label_pt + gap_pt)))

    n_months = len(month_idx)
    candidates = (1, 2, 3, 4, 6, 12, 24, 36)
    step = candidates[-1]
    for cand in candidates:
        if (n_months + cand - 1) // cand <= max_labels:
            step = cand
            break

    ticks = month_idx[::step]
    labels = []
    for i in ticks:
        d = index[i]
        labels.append(d.strftime('%y-%m') if hasattr(d, 'strftime')
                      else pd.Timestamp(d).strftime('%y-%m'))

    if len(ticks) >= 2:
        gaps = [ticks[j + 1] - ticks[j] for j in range(len(ticks) - 1)]
        med = float(np.median(gaps))
        if med > 0 and (ticks[1] - ticks[0]) < 0.5 * med:
            ticks = ticks[1:]
            labels = labels[1:]
    return ticks, labels

# ============================================================================
# 中文字体设置
# ============================================================================


def _setup_chinese_font():
    """通过显式文件路径创建 FontProperties，确保中文正确渲染"""
    import os

    local_font_dir = os.path.expanduser('~/.local/share/fonts/noto')
    regular_path = os.path.join(local_font_dir, 'NotoSansCJKsc-Regular.otf')
    bold_path = os.path.join(local_font_dir, 'NotoSansCJKsc-Bold.otf')

    if not os.path.exists(regular_path):
        # 回退：使用 DejaVu Sans（无法显示中文）
        fp = fm.FontProperties()
        plt.rcParams['axes.unicode_minus'] = False
        return fp, fp

    # 注册字体文件
    for p in [regular_path, bold_path]:
        if os.path.exists(p):
            try:
                fm.fontManager.addfont(p)
            except Exception:
                pass

    fp_regular = fm.FontProperties(fname=regular_path)
    fp_bold = fm.FontProperties(fname=bold_path if os.path.exists(bold_path) else regular_path)
    plt.rcParams['axes.unicode_minus'] = False

    # 同时设置 rcParams（供 mplfinance 等不使用显式 FontProperties 的库使用）
    font_name = fp_regular.get_name()
    plt.rcParams['font.family'] = 'sans-serif'
    plt.rcParams['font.sans-serif'] = [font_name, 'DejaVu Sans']

    return fp_regular, fp_bold


FP_REGULAR, FP_BOLD = _setup_chinese_font()

# ============================================================================
# 全局配色方案
# ============================================================================

# K线主图均线叠加（MA5/MA10/MA20/MA60）配色
_MA5_COLOR = '#16a085'    # 青色
_MA10_COLOR = '#f39c12'   # 橙色
_MA20_COLOR = '#3498db'   # 蓝色
_MA60_COLOR = '#e74c3c'   # 红色

# 配色方案：采用柔和的颜色搭配，保证图表美观
COLOR_UP = '#e74c3c'        # 上涨红色
COLOR_DOWN = '#2ecc71'      # 下跌绿色
COLOR_UP_LIGHT = '#f1948a'  # 浅红色
COLOR_DOWN_LIGHT = '#82e0aa'  # 浅绿色
COLOR_BLUE = '#3498db'      # 蓝色主色调
COLOR_ORANGE = '#e67e22'    # 橙色
COLOR_PURPLE = '#9b59b6'    # 紫色
COLOR_TEAL = '#1abc9c'      # 青色
COLOR_DARK = '#2c3e50'      # 深色文字
COLOR_GRAY = '#95a5a6'      # 灰色
COLOR_BG = '#fafafa'        # 背景色
COLOR_GOLD = '#f39c12'      # 金色

# 多策略配色列表
STRATEGY_COLORS = ['#3498db', '#e74c3c', '#2ecc71', '#e67e22', '#9b59b6', '#1abc9c', '#f39c12', '#34495e']

# 信号点图表中策略因子子图的高度比例（原 1.2，调整为原来的 4/5）
FACTOR_PANEL_RATIO = 1.2 * 4 / 5

# ============================================================================
# 图表生成器类
# ============================================================================


class ChartGenerator:
    """图表生成器，用于生成各类量化分析图表"""

    def __init__(self, output_dir='./output', prefix='', date_tag=''):
        """
        初始化图表生成器

        Parameters
        ----------
        output_dir : str, 图表输出目录
        prefix : str, 文件名前缀（如股票代码），避免批量分析时互相覆盖
        date_tag : str, 日期标签（如 yyyymmdd_360d），追加到文件名末尾
        """
        self.output_dir = output_dir
        self.prefix = (prefix + '_') if prefix else ''
        self.date_tag = date_tag
        os.makedirs(output_dir, exist_ok=True)

    def _get_save_path(self, filename):
        """获取完整的保存路径（自动加前缀与日期后缀）"""
        if self.date_tag:
            base, ext = os.path.splitext(filename)
            filename = f'{base}_{self.date_tag}{ext}'
        return os.path.join(self.output_dir, self.prefix + filename)

    def _ma_price_overlays(self, df, panel=0):
        """生成叠加在K线主图(panel)上的 MA5/MA10/MA20/MA60 曲线 addplot 列表"""
        specs = [(5, _MA5_COLOR), (10, _MA10_COLOR), (20, _MA20_COLOR), (60, _MA60_COLOR)]
        plots = []
        for period, color in specs:
            col = f'MA{period}'
            if col in df.columns:
                plots.append(mpf.make_addplot(df[col], panel=panel, color=color,
                                              width=1.0, secondary_y=False,
                                              label=f'MA{period}'))
        return plots

    def _add_ma_legend(self, ax):
        """在 K 线主图显示 MA 曲线图例。"""
        handles, labels = [], []
        for line in ax.get_lines():
            lab = line.get_label()
            if lab and lab.startswith('MA'):
                handles.append(line)
                labels.append(lab)
        if handles:
            try:
                ax.legend(handles, labels, loc='upper left', fontsize=8,
                          framealpha=0.7, prop=FP_REGULAR,
                          ncol=min(4, len(labels)))
            except Exception:
                pass

    def _adl_series(self, df):
        """从 market_breadth 读取 ADL 累计线，并对齐到 df 的日期索引。"""
        if df is None or len(df) == 0:
            return None
        idx = df.index
        if not isinstance(idx, pd.DatetimeIndex):
            idx = pd.DatetimeIndex(pd.to_datetime(idx))
        rows = _cached_breadth_adl(idx.min().strftime('%Y-%m-%d'),
                                   idx.max().strftime('%Y-%m-%d'))
        if not rows:
            return None
        adl = pd.Series({pd.Timestamp(d): float(v) for d, v in rows}).sort_index()
        return adl.reindex(idx)

    @_synchronized_plot
    def plot_kline_with_indicators(self, df, title='K线图与技术指标', save_path=None):
        """
        绘制K线图 + 成交量 + MACD + RSI 子图

        Parameters
        ----------
        df : pd.DataFrame
            包含 OHLCV 数据以及 'MACD', 'MACD_Signal', 'MACD_Hist', 'RSI' 列的 DataFrame
        title : str, 图表标题
        save_path : str, 保存路径，默认自动生成

        Returns
        -------
        str : 保存的文件路径
        """
        if save_path is None:
            save_path = self._get_save_path('kline_indicators.png')

        # 确保数据按日期排序，索引为DatetimeIndex
        if not isinstance(df.index, pd.DatetimeIndex):
            if 'date' in df.columns:
                df = df.set_index('date')
            df.index = pd.to_datetime(df.index)
        df = df.sort_index()

        # 规范化列名以兼容 mplfinance（将小写列名转为大写，指标列名映射）
        df = df.copy()
        rename_map = {}
        # OHLCV 列名规范化
        ohlc_map = {'open': 'Open', 'high': 'High', 'low': 'Low', 'close': 'Close', 'volume': 'Volume'}
        for old_col, new_col in ohlc_map.items():
            if old_col in df.columns and new_col not in df.columns:
                rename_map[old_col] = new_col
        # 指标列名映射
        indi_map = {'MACD_DIF': 'MACD', 'MACD_DEA': 'MACD_Signal', 'MACD_BAR': 'MACD_Hist', 'RSI14': 'RSI',
                     'BOLL_UPPER': 'BOLL_UPPER', 'BOLL_MIDDLE': 'BOLL_MIDDLE', 'BOLL_LOWER': 'BOLL_LOWER'}
        for old_col, new_col in indi_map.items():
            if old_col in df.columns and new_col not in df.columns:
                rename_map[old_col] = new_col
        if rename_map:
            df = df.rename(columns=rename_map)

        # 检查必要的列
        required_ohlc = ['Open', 'High', 'Low', 'Close', 'Volume']
        for col in required_ohlc:
            if col not in df.columns:
                raise ValueError(f"缺少必要列: {col}")

        # 准备MACD面板
        add_plots = []
        panel_colors = []

        # MACD指标
        if 'MACD' in df.columns and 'MACD_Signal' in df.columns and 'MACD_Hist' in df.columns:
            add_plots.append(mpf.make_addplot(df['MACD'], panel=2, color=COLOR_BLUE, width=1.2, ylabel='MACD', secondary_y=False))
            add_plots.append(mpf.make_addplot(df['MACD_Signal'], panel=2, color=COLOR_ORANGE, width=1.2, secondary_y=False))
            # MACD柱状图
            macd_hist_colors = [COLOR_UP if v >= 0 else COLOR_DOWN for v in df['MACD_Hist']]
            add_plots.append(mpf.make_addplot(df['MACD_Hist'], type='bar', panel=2, color=macd_hist_colors, width=0.8, secondary_y=False))

        # RSI指标
        if 'RSI' in df.columns:
            add_plots.append(mpf.make_addplot(df['RSI'], panel=3, color=COLOR_PURPLE, width=1.2, ylabel='RSI', secondary_y=False))
            # 添加RSI参考线
            add_plots.append(mpf.make_addplot(pd.Series(70, index=df.index), panel=3, color=COLOR_GRAY, width=0.8, linestyle='--', secondary_y=False))
            add_plots.append(mpf.make_addplot(pd.Series(30, index=df.index), panel=3, color=COLOR_GRAY, width=0.8, linestyle='--', secondary_y=False))

        # 布林带指标
        has_boll = 'BOLL_UPPER' in df.columns and 'BOLL_MIDDLE' in df.columns and 'BOLL_LOWER' in df.columns
        boll_panel = 4 if 'RSI' in df.columns else 3
        if has_boll:
            add_plots.append(mpf.make_addplot(df['BOLL_UPPER'], panel=boll_panel, color=COLOR_UP, width=1.0, alpha=0.7, ylabel='BOLL', secondary_y=False))
            add_plots.append(mpf.make_addplot(df['BOLL_MIDDLE'], panel=boll_panel, color=COLOR_GRAY, width=1.0, alpha=0.8, linestyle='--', secondary_y=False))
            add_plots.append(mpf.make_addplot(df['BOLL_LOWER'], panel=boll_panel, color=COLOR_DOWN, width=1.0, alpha=0.7, secondary_y=False))

        # 设置面板比例
        if has_boll and 'RSI' in df.columns:
            panel_ratios = (3, 1, FACTOR_PANEL_RATIO, FACTOR_PANEL_RATIO, FACTOR_PANEL_RATIO)
        elif has_boll:
            panel_ratios = (3, 1, FACTOR_PANEL_RATIO, FACTOR_PANEL_RATIO)
        elif 'RSI' in df.columns:
            panel_ratios = (3, 1, FACTOR_PANEL_RATIO, FACTOR_PANEL_RATIO)
        else:
            panel_ratios = (3, 1, FACTOR_PANEL_RATIO)

        # 自定义样式
        mc = mpf.make_marketcolors(
            up=COLOR_UP,
            down=COLOR_DOWN,
            edge='inherit',
            wick='inherit',
            volume={'up': COLOR_UP, 'down': COLOR_DOWN},
            alpha=0.9
        )
        s = mpf.make_mpf_style(
            marketcolors=mc,
            gridstyle=':',
            gridcolor='#e0e0e0',
            facecolor=COLOR_BG,
            figcolor=COLOR_BG,
            y_on_right=False,
            rc={
                'font.sans-serif': [FP_REGULAR.get_name(), 'DejaVu Sans'],
                'axes.unicode_minus': False,
            }
        )

        # 绘制图表
        fig, axes = mpf.plot(
            df,
            type='candle',
            style=s,
            volume=True,
            addplot=add_plots if add_plots else None,
            title=title,
            panel_ratios=panel_ratios,
            figsize=(16, 8),
            returnfig=True,
            warn_too_much_data=len(df) + 1
        )

        # 手动添加全局标题，y越小，标题越靠下，离K线越近，y取值范围 0~1：1=最顶部，0=最底部
        fig.suptitle(title, y=0.91, fontsize=12)

        # mpf.plot 不走 FontProperties，需在画完后强制修正各轴的字体
        for ax in axes:
            if ax.get_title():
                ax.set_title(ax.get_title(), fontproperties=FP_BOLD)
            if ax.get_ylabel():
                ax.set_ylabel(ax.get_ylabel(), fontproperties=FP_REGULAR)
            for label in (ax.get_xticklabels() + ax.get_yticklabels()):
                label.set_fontproperties(FP_REGULAR)
            legend = ax.get_legend()
            if legend is not None:
                for text in legend.get_texts():
                    text.set_fontproperties(FP_REGULAR)

        # 调整布局（收紧标题间距）
        fig.tight_layout(pad=0.1)
        fig.savefig(save_path, dpi=150, bbox_inches='tight', facecolor=COLOR_BG)
        plt.close(fig)

        return save_path

    @_synchronized_plot
    def plot_equity_curve(self, backtest_result, title='权益曲线与回撤', save_path=None):
        """
        绘制权益曲线和回撤曲线

        Parameters
        ----------
        backtest_result : dict
            回测结果字典，需包含 'equity_curve', 'benchmark_curve' (可选), 'drawdown' (可选)
        title : str, 图表标题
        save_path : str, 保存路径

        Returns
        -------
        str : 保存的文件路径
        """
        if save_path is None:
            save_path = self._get_save_path('equity_curve.png')

        # 创建子图
        fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(14, 4.5), gridspec_kw={'height_ratios': [2.5, 1]})
        fig.patch.set_facecolor(COLOR_BG)

        # 权益曲线
        equity = backtest_result.get('equity_curve', None)
        if equity is not None:
            if isinstance(equity, pd.Series):
                ax1.plot(equity.index, equity.values, color=COLOR_BLUE, linewidth=1.8, label='策略权益')
            else:
                ax1.plot(equity, color=COLOR_BLUE, linewidth=1.8, label='策略权益')

        # 基准曲线（如果有）
        benchmark = backtest_result.get('benchmark_curve', None)
        if benchmark is not None:
            if isinstance(benchmark, pd.Series):
                ax1.plot(benchmark.index, benchmark.values, color=COLOR_GRAY, linewidth=1.2, linestyle='--', label='基准')
            else:
                ax1.plot(benchmark, color=COLOR_GRAY, linewidth=1.2, linestyle='--', label='基准')

        # 初始资金参考线
        if equity is not None:
            if isinstance(equity, pd.Series):
                initial_value = equity.values[0] if len(equity) > 0 else 0
            else:
                initial_value = equity[0] if len(equity) > 0 else 0
            ax1.axhline(y=initial_value, color=COLOR_DARK, linewidth=0.8, linestyle=':', alpha=0.5)

        ax1.set_title(title, fontsize=14, fontproperties=FP_BOLD, color=COLOR_DARK)
        ax1.set_ylabel('权益', fontsize=11, fontproperties=FP_REGULAR, color=COLOR_DARK)
        ax1.legend(loc='upper left', prop=FP_REGULAR, framealpha=0.9, edgecolor='#ddd')
        ax1.grid(True, alpha=0.3, linestyle=':')
        ax1.set_facecolor(COLOR_BG)

        # 回撤曲线
        drawdown = backtest_result.get('drawdown', None)
        if drawdown is not None:
            if isinstance(drawdown, pd.Series):
                ax2.fill_between(drawdown.index, 0, drawdown.values * 100, color=COLOR_UP, alpha=0.3)
                ax2.plot(drawdown.index, drawdown.values * 100, color=COLOR_UP, linewidth=1.2)
            else:
                ax2.fill_between(range(len(drawdown)), 0, np.array(drawdown) * 100, color=COLOR_UP, alpha=0.3)
                ax2.plot(np.array(drawdown) * 100, color=COLOR_UP, linewidth=1.2)
        else:
            # 从权益曲线计算回撤
            if equity is not None:
                if isinstance(equity, pd.Series):
                    cummax = equity.cummax()
                    dd = (equity - cummax) / cummax * 100
                    ax2.fill_between(dd.index, 0, dd.values, color=COLOR_UP, alpha=0.3)
                    ax2.plot(dd.index, dd.values, color=COLOR_UP, linewidth=1.2)
                else:
                    equity_arr = np.array(equity)
                    cummax = np.maximum.accumulate(equity_arr)
                    dd = (equity_arr - cummax) / cummax * 100
                    ax2.fill_between(range(len(dd)), 0, dd, color=COLOR_UP, alpha=0.3)
                    ax2.plot(dd, color=COLOR_UP, linewidth=1.2)

        ax2.set_ylabel('回撤 (%)', fontsize=11, fontproperties=FP_REGULAR, color=COLOR_DARK)
        ax2.set_xlabel('日期', fontsize=11, fontproperties=FP_REGULAR, color=COLOR_DARK)
        ax2.grid(True, alpha=0.3, linestyle=':')
        ax2.set_facecolor(COLOR_BG)
        ax2.axhline(y=0, color=COLOR_DARK, linewidth=0.5, linestyle='-')

        # 格式化百分比
        ax2.yaxis.set_major_formatter(mticker.FormatStrFormatter('%.0f%%'))

        fig.tight_layout()
        fig.savefig(save_path, dpi=150, bbox_inches='tight', facecolor=COLOR_BG)
        plt.close(fig)

        return save_path

    @_synchronized_plot
    def plot_trade_distribution(self, trades_df, save_path=None):
        """
        绘制交易盈亏分布饼图和柱状图

        Parameters
        ----------
        trades_df : pd.DataFrame
            交易记录DataFrame，需包含 'pnl' 或 'return' 列
        save_path : str, 保存路径

        Returns
        -------
        str : 保存的文件路径
        """
        if save_path is None:
            save_path = self._get_save_path('trade_distribution.png')

        if trades_df is None or len(trades_df) == 0:
            # 创建空图提示
            fig, ax = plt.subplots(figsize=(12, 5))
            ax.text(0.5, 0.5, '无交易记录', ha='center', va='center',
                    fontproperties=FP_REGULAR, fontsize=16, color=COLOR_GRAY)
            fig.savefig(save_path, dpi=150, bbox_inches='tight', facecolor=COLOR_BG)
            plt.close(fig)
            return save_path

        fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 6))
        fig.patch.set_facecolor(COLOR_BG)

        # 确定盈亏列
        pnl_col = 'pnl' if 'pnl' in trades_df.columns else ('return' if 'return' in trades_df.columns else None)
        if pnl_col is None:
            raise ValueError("交易记录中缺少 'pnl' 或 'return' 列")

        trades = trades_df[pnl_col].dropna()

        # 盈亏分类
        win_count = (trades > 0).sum()
        lose_count = (trades < 0).sum()
        flat_count = (trades == 0).sum()

        # 饼图 - 胜率分布
        labels = ['盈利', '亏损']
        sizes = [win_count, lose_count]
        if flat_count > 0:
            labels.append('持平')
            sizes.append(flat_count)
        colors_pie = [COLOR_UP, COLOR_DOWN, COLOR_GRAY]
        explode = (0.05, 0, 0) if flat_count > 0 else (0.05, 0)

        wedges, texts, autotexts = ax1.pie(
            sizes, labels=labels, colors=colors_pie[:len(sizes)],
            autopct='%1.1f%%', startangle=90, explode=explode,
            shadow=False, textprops={'fontsize': 11, 'fontproperties': FP_REGULAR}
        )
        for autotext in autotexts:
            autotext.set_color('white')
            autotext.set_fontweight('bold')
        ax1.set_title('交易盈亏分布', fontsize=13, fontproperties=FP_BOLD, color=COLOR_DARK)

        # 柱状图 - 盈亏金额分布
        if len(trades) > 0:
            bins = min(30, max(10, len(trades) // 3))
            n, bins_edges, patches = ax2.hist(
                trades.values, bins=bins, color=COLOR_BLUE, alpha=0.7, edgecolor='white', linewidth=0.5
            )
            # 根据正负值着色
            bin_centers = 0.5 * (bins_edges[:-1] + bins_edges[1:])
            for patch, center in zip(patches, bin_centers):
                patch.set_facecolor(COLOR_UP if center >= 0 else COLOR_DOWN)

            ax2.axvline(x=0, color=COLOR_DARK, linewidth=1, linestyle='-')
            ax2.axvline(x=trades.mean(), color=COLOR_ORANGE, linewidth=1.5, linestyle='--', label=f'均值: {trades.mean():.4f}')
            ax2.set_title('盈亏分布直方图', fontsize=13, fontproperties=FP_BOLD, color=COLOR_DARK)
            ax2.set_xlabel('盈亏金额', fontsize=11, fontproperties=FP_REGULAR, color=COLOR_DARK)
            ax2.set_ylabel('频次', fontsize=11, fontproperties=FP_REGULAR, color=COLOR_DARK)
            ax2.legend(loc='upper right', prop=FP_REGULAR, framealpha=0.9)
            ax2.grid(True, alpha=0.3, linestyle=':')

        for ax in [ax2]:
            ax.set_facecolor(COLOR_BG)

        fig.tight_layout()
        fig.savefig(save_path, dpi=150, bbox_inches='tight', facecolor=COLOR_BG)
        plt.close(fig)

        return save_path

    @_synchronized_plot
    def plot_signal_on_price(self, df, signals, title='买卖信号标注', save_path=None, other_signals=None):
        """
        在价格图上标注买卖信号

        Parameters
        ----------
        df : pd.DataFrame
            包含 'close' 列的 OHLC 数据
        signals : pd.Series
            信号序列，1表示买入，-1表示卖出，0表示无信号
        title : str, 图表标题
        save_path : str, 保存路径
        other_signals : dict, optional
            其他策略的信号 {策略名: pd.Series}，作为浅色背景标记

        Returns
        -------
        str : 保存的文件路径
        """
        if save_path is None:
            save_path = self._get_save_path('signal_on_price.png')

        if not isinstance(df.index, pd.DatetimeIndex):
            if 'date' in df.columns:
                df = df.set_index('date')
            df.index = pd.to_datetime(df.index)
        df = df.sort_index()

        if not isinstance(signals.index, pd.DatetimeIndex):
            signals.index = pd.to_datetime(signals.index)

        common_idx = df.index.intersection(signals.index)
        df_aligned = df.loc[common_idx]
        signals_aligned = signals.loc[common_idx]

        fig, ax = plt.subplots(figsize=(16, 3.5))
        fig.patch.set_facecolor(COLOR_BG)

        # 绘制其他策略信号作为浅色背景
        if other_signals:
            for name, other_sig in other_signals.items():
                if other_sig is None or len(other_sig) == 0:
                    continue
                if not isinstance(other_sig.index, pd.DatetimeIndex):
                    other_sig.index = pd.to_datetime(other_sig.index)
                other_aligned = other_sig.loc[other_sig.index.intersection(df_aligned.index)]

                buy_sig = other_aligned[other_aligned > 0]
                sell_sig = other_aligned[other_aligned < 0]

                if len(buy_sig) > 0:
                    buy_prices = df_aligned.loc[buy_sig.index, 'close']
                    ax.scatter(buy_sig.index, buy_prices, color='#999999', marker='o',
                               s=40, zorder=2, alpha=0.6, edgecolors='#999999', linewidth=0.5, facecolors='white')

                if len(sell_sig) > 0:
                    sell_prices = df_aligned.loc[sell_sig.index, 'close']
                    ax.scatter(sell_sig.index, sell_prices, color='#999999', marker='o',
                               s=40, zorder=2, alpha=0.6, edgecolors='#999999', linewidth=0.5, facecolors='white')

        # 绘制收盘价
        ax.plot(df_aligned.index, df_aligned['close'], color=COLOR_BLUE, linewidth=1.2, label='收盘价', alpha=0.8)

        # 标注买入信号
        buy_signals = signals_aligned[signals_aligned > 0]
        sell_signals = signals_aligned[signals_aligned < 0]

        if len(buy_signals) > 0:
            buy_prices = df_aligned.loc[buy_signals.index, 'close']
            ax.scatter(buy_signals.index, buy_prices, color=COLOR_UP, marker='^',
                       s=60, zorder=5, label=f'买入 ({len(buy_signals)}次)', edgecolors='white', linewidth=0.5)

        if len(sell_signals) > 0:
            sell_prices = df_aligned.loc[sell_signals.index, 'close']
            ax.scatter(sell_signals.index, sell_prices, color=COLOR_DOWN, marker='v',
                       s=60, zorder=5, label=f'卖出 ({len(sell_signals)}次)', edgecolors='white', linewidth=0.5)

        ax.set_title(" ", fontsize=11, fontproperties=FP_BOLD, color=COLOR_DARK)
        ax.set_ylabel('价格', fontsize=11, fontproperties=FP_REGULAR, color=COLOR_DARK)
        ax.set_xlabel('日期', fontsize=11, fontproperties=FP_REGULAR, color=COLOR_DARK)
        ax.legend(loc='upper left', prop=FP_REGULAR, framealpha=0.9, edgecolor='#ddd')
        ax.grid(True, alpha=0.3, linestyle=':')
        ax.set_facecolor(COLOR_BG)

        fig.tight_layout()

        # 手动添加全局标题，y越小，标题越靠下，离K线越近，y取值范围 0~1：1=最顶部，0=最底部
        fig.suptitle(title, y=1, fontsize=16)
    
        fig.savefig(save_path, dpi=150, bbox_inches='tight', facecolor=COLOR_BG)
        plt.close(fig)

        return save_path

    # 策略 → 指标子图类型
    STRATEGY_INDICATOR_TYPE = {
        'quality_value': 'quality_value',
    }

    def _indicator_base_key(self, key):
        """去掉增强级后缀得到基础策略 key（增强变体共用同指标子图）

        基础键可能带后缀，故优先精确匹配已知基础键，
        否则在已知基础键中取最长前缀并校验其余部分为数字。
        """
        key = str(key)
        if key in self.STRATEGY_INDICATOR_TYPE:
            return key
        for b in sorted(self.STRATEGY_INDICATOR_TYPE, key=len, reverse=True):
            if key.startswith(b) and key[len(b):].isdigit():
                return b
        import re as _re
        m = _re.match(r'^(.*?)(\d+)$', key)
        return m.group(1) if m else key

    def _annotate_signal_reasons(self, ax, df, buy_reason_labels=None,
                                 sell_reason_labels=None):
        """在买入三角下方/卖出三角上方标注信号原因编号。"""
        if not buy_reason_labels and not sell_reason_labels:
            return
        low_col = 'Low' if 'Low' in df.columns else 'low'
        high_col = 'High' if 'High' in df.columns else 'high'
        if low_col not in df.columns or high_col not in df.columns:
            return
        low = pd.to_numeric(df[low_col], errors='coerce')
        high = pd.to_numeric(df[high_col], errors='coerce')
        pos_map = {pd.Timestamp(ts).normalize(): i
                   for i, ts in enumerate(df.index)}

        def _draw(labels, is_buy):
            for date_key, label in (labels or {}).items():
                text = str(label or '').strip()
                if not text:
                    continue
                try:
                    pos = pos_map.get(pd.Timestamp(date_key).normalize())
                except Exception:
                    continue
                if pos is None:
                    continue
                y_val = float(low.iloc[pos] if is_buy else high.iloc[pos])
                if not np.isfinite(y_val):
                    continue
                if is_buy:
                    xy = (pos, y_val * 0.995)
                    offset = (0, -16)
                    va = 'top'
                    color = COLOR_UP
                else:
                    xy = (pos, y_val * 1.005)
                    offset = (0, 16)
                    va = 'bottom'
                    color = COLOR_DOWN
                ax.annotate(
                    text, xy=xy, xytext=offset, textcoords='offset points',
                    ha='center', va=va, fontsize=8, color=color,
                    fontproperties=FP_REGULAR, zorder=10, clip_on=False,
                    bbox=dict(boxstyle='round,pad=0.15', fc='white',
                              ec='none', alpha=0.75))

        _draw(buy_reason_labels, True)
        _draw(sell_reason_labels, False)

    def _price_signal_addplots(self, df, buy_mask, sell_mask, panel=0):
        """在主 K 线面板标注买卖点：买入三角在低点下方，卖出三角在高点上方。"""
        plots = []
        if df is None or 'Low' not in df.columns or 'High' not in df.columns:
            return plots
        low = pd.to_numeric(df['Low'], errors='coerce')
        high = pd.to_numeric(df['High'], errors='coerce')
        buy_pts = (low * 0.995).where(buy_mask)
        sell_pts = (high * 1.005).where(sell_mask)
        if buy_pts.notna().any():
            plots.append(mpf.make_addplot(
                buy_pts, type='scatter', panel=panel, marker='^',
                markersize=90, color=COLOR_UP, edgecolors=COLOR_UP,
                linewidths=1.0, label='买', secondary_y=False))
        if sell_pts.notna().any():
            plots.append(mpf.make_addplot(
                sell_pts, type='scatter', panel=panel, marker='v',
                markersize=90, color=COLOR_DOWN, edgecolors=COLOR_DOWN,
                linewidths=1.0, label='卖', secondary_y=False))
        return plots

    def _strategy_indicator_addplots(self, df, strategy_key, panel, signals=None):
        """根据策略生成对应的技术指标 addplot 列表（绘制在 panel 面板）"""
        plots = []
        ind_type = self.STRATEGY_INDICATOR_TYPE.get(self._indicator_base_key(strategy_key))
        if ind_type == 'macd':
            if all(c in df.columns for c in ('MACD_DIF', 'MACD_DEA', 'MACD_BAR')):
                plots.append(mpf.make_addplot(df['MACD_DIF'], panel=panel, color=COLOR_BLUE, width=1.2, ylabel='MACD', label='DIF', secondary_y=False))
                plots.append(mpf.make_addplot(df['MACD_DEA'], panel=panel, color=COLOR_ORANGE, width=1.2, label='DEA', secondary_y=False))
                hist_colors = [COLOR_UP if v >= 0 else COLOR_DOWN for v in df['MACD_BAR']]
                plots.append(mpf.make_addplot(df['MACD_BAR'], type='bar', panel=panel, color=hist_colors, width=0.8, label='MACD', secondary_y=False))
        elif ind_type == 'rsi':
            if 'RSI14' in df.columns:
                plots.append(mpf.make_addplot(df['RSI14'], panel=panel, color=COLOR_PURPLE, width=1.2, ylabel='RSI', label='RSI', secondary_y=False))
                plots.append(mpf.make_addplot(pd.Series(70, index=df.index), panel=panel, color=COLOR_GRAY, width=0.8, linestyle='--', label='超买70', secondary_y=False))
                plots.append(mpf.make_addplot(pd.Series(30, index=df.index), panel=panel, color=COLOR_GRAY, width=0.8, linestyle='--', label='超卖30', secondary_y=False))
        elif ind_type == 'boll':
            if all(c in df.columns for c in ('BOLL_UPPER', 'BOLL_MIDDLE', 'BOLL_LOWER')):
                plots.append(mpf.make_addplot(df['BOLL_UPPER'], panel=panel, color=COLOR_UP, width=1.0, alpha=0.7, ylabel='BOLL', label='上轨', secondary_y=False))
                plots.append(mpf.make_addplot(df['BOLL_MIDDLE'], panel=panel, color=COLOR_GRAY, width=1.0, alpha=0.8, linestyle='--', label='中轨', secondary_y=False))
                plots.append(mpf.make_addplot(df['BOLL_LOWER'], panel=panel, color=COLOR_DOWN, width=1.0, alpha=0.7, label='下轨', secondary_y=False))
                if 'Close' in df.columns:
                    plots.append(mpf.make_addplot(df['Close'], panel=panel, color=COLOR_BLUE, width=0.8, alpha=0.8, label='收盘价', secondary_y=False))
        elif ind_type == 'kdj':
            if all(c in df.columns for c in ('KDJ_K', 'KDJ_D', 'KDJ_J')):
                plots.append(mpf.make_addplot(df['KDJ_K'], panel=panel, color=COLOR_BLUE, width=1.2, ylabel='KDJ', label='K', secondary_y=False))
                plots.append(mpf.make_addplot(df['KDJ_D'], panel=panel, color=COLOR_ORANGE, width=1.2, label='D', secondary_y=False))
                plots.append(mpf.make_addplot(df['KDJ_J'], panel=panel, color=COLOR_PURPLE, width=1.0, label='J', secondary_y=False))
                plots.append(mpf.make_addplot(pd.Series(80, index=df.index), panel=panel, color=COLOR_GRAY, width=0.8, linestyle='--', label='超买80', secondary_y=False))
                plots.append(mpf.make_addplot(pd.Series(20, index=df.index), panel=panel, color=COLOR_GRAY, width=0.8, linestyle='--', label='超卖20', secondary_y=False))
        elif ind_type == 'sar':
            if 'SAR' in df.columns:
                plots.append(mpf.make_addplot(df['SAR'], panel=panel, color=COLOR_PURPLE, width=1.0, ylabel='SAR', label='SAR', secondary_y=False))
            if 'Close' in df.columns:
                plots.append(mpf.make_addplot(df['Close'], panel=panel, color=COLOR_BLUE, width=0.8, alpha=0.8, label='收盘价', secondary_y=False))
        elif ind_type == 'ma':
            for period, color in ((10, COLOR_ORANGE), (30, COLOR_TEAL)):
                col = f'MA{period}'
                if col in df.columns:
                    plots.append(mpf.make_addplot(df[col], panel=panel, color=color, width=1.0, ylabel='MA', label=f'MA{period}', secondary_y=False))
        elif ind_type == 'sg2':
            # SG2：MA5 快线与 MA20 慢线
            if 'MA5' in df.columns:
                plots.append(mpf.make_addplot(df['MA5'], panel=panel, color=COLOR_ORANGE, width=1.0, ylabel='MA', label='MA5', secondary_y=False))
            if 'MA20' in df.columns:
                plots.append(mpf.make_addplot(df['MA20'], panel=panel, color=COLOR_TEAL, width=1.0, label='MA20', secondary_y=False))
        elif ind_type == 'ema':
            for period, color in ((10, COLOR_ORANGE), (30, COLOR_TEAL)):
                col = f'EMA{period}'
                if col in df.columns:
                    plots.append(mpf.make_addplot(df[col], panel=panel, color=color, width=1.0, ylabel='EMA', label=f'EMA{period}', secondary_y=False))
        elif ind_type == 'momentum':
            if 'MOM60' in df.columns:
                plots.append(mpf.make_addplot(df['MOM60'], panel=panel, color=COLOR_BLUE, width=1.0, ylabel='MOM60', label='MOM60', secondary_y=False))
        elif ind_type == 'volatility':
            if 'HV20' in df.columns:
                plots.append(mpf.make_addplot(df['HV20'], panel=panel, color=COLOR_TEAL, width=1.0, ylabel='HV20', label='HV20', secondary_y=False))
        elif ind_type == 'volume':
            if 'Volume' in df.columns:
                vol_ma = df['Volume'].rolling(5).mean()
                ratio = df['Volume'] / vol_ma
                plots.append(mpf.make_addplot(ratio, panel=panel, color=COLOR_BLUE, width=1.0, ylabel='量比', label='量比', secondary_y=False))
        elif ind_type == 'quality_value':
            z_score = None
            combined = None
            buy_threshold = 0.55
            sell_threshold = 0.45
            if signals is not None and hasattr(signals, 'attrs'):
                z_score = signals.attrs.get('z_score')
                combined = signals.attrs.get('combined_score')
                buy_threshold = signals.attrs.get('z_buy', 0.55)
                sell_threshold = signals.attrs.get('z_sell', 0.45)
            if z_score is not None:
                z_score = z_score.reindex(df.index)
                plots.append(mpf.make_addplot(z_score, panel=panel, color=COLOR_BLUE, width=1.1, ylabel='Z分数', label='综合得分Z', secondary_y=False))
                plots.append(mpf.make_addplot(pd.Series(buy_threshold, index=df.index), panel=panel, color=COLOR_UP, width=0.8, linestyle='--', label='买入阈值', secondary_y=False))
                plots.append(mpf.make_addplot(pd.Series(sell_threshold, index=df.index), panel=panel, color=COLOR_DOWN, width=0.8, linestyle='--', label='卖出阈值', secondary_y=False))
            elif combined is not None:
                combined = combined.reindex(df.index)
                plots.append(mpf.make_addplot(combined, panel=panel, color=COLOR_BLUE, width=1.1, ylabel='质价分', label='综合得分', secondary_y=False))
                plots.append(mpf.make_addplot(pd.Series(buy_threshold, index=df.index), panel=panel, color=COLOR_UP, width=0.8, linestyle='--', label='买入阈值', secondary_y=False))
                plots.append(mpf.make_addplot(pd.Series(sell_threshold, index=df.index), panel=panel, color=COLOR_DOWN, width=0.8, linestyle='--', label='卖出阈值', secondary_y=False))
        elif ind_type == 'composite':
            z_score = None
            z_buy = 1.0
            z_sell = -1.0
            if signals is not None and hasattr(signals, 'attrs'):
                z_score = signals.attrs.get('z_score')
                z_buy = signals.attrs.get('z_buy', 1.0)
                z_sell = signals.attrs.get('z_sell', -1.0)
            if z_score is None:
                z_score = signals.attrs.get('weighted_sum') if signals is not None and hasattr(signals, 'attrs') else None
                z_buy = 0.3
                z_sell = -0.3
            if z_score is not None:
                z_score = z_score.reindex(df.index)
                plots.append(mpf.make_addplot(z_score, panel=panel, color=COLOR_BLUE, width=1.1, ylabel='Z分数', label='Z分数', secondary_y=False))
                plots.append(mpf.make_addplot(pd.Series(z_buy, index=df.index), panel=panel, color=COLOR_UP, width=0.8, linestyle='--', label='买入阈值', secondary_y=False))
                plots.append(mpf.make_addplot(pd.Series(z_sell, index=df.index), panel=panel, color=COLOR_DOWN, width=0.8, linestyle='--', label='卖出阈值', secondary_y=False))

        # 买卖点标注在指标子图（panel）上，位置依据指标量纲选取
        if signals is not None and len(signals) > 0:
            buy_val, sell_val = self._indicator_marker_values(df, ind_type)
            if buy_val is not None and sell_val is not None:
                buy_pts = pd.Series(buy_val, index=df.index).where(signals > 0)
                sell_pts = pd.Series(sell_val, index=df.index).where(signals < 0)
                plots.append(mpf.make_addplot(buy_pts, type='scatter', panel=panel,
                                              marker='^', markersize=80, color=COLOR_UP,
                                              edgecolors=COLOR_UP, linewidths=1.0,
                                              label='买', secondary_y=False))
                plots.append(mpf.make_addplot(sell_pts, type='scatter', panel=panel,
                                              marker='v', markersize=80, color=COLOR_DOWN,
                                              edgecolors=COLOR_DOWN, linewidths=1.0,
                                              label='卖', secondary_y=False))

        return plots

    def _indicator_marker_values(self, df, ind_type):
        """返回指标子图上买卖点标注的 y 值 (buy_val, sell_val)"""
        if ind_type == 'rsi':
            return 10.0, 90.0
        if ind_type == 'kdj':
            return 15.0, 85.0
        if ind_type == 'macd':
            cols = [c for c in ('MACD_DIF', 'MACD_DEA', 'MACD_BAR') if c in df.columns]
            if not cols:
                return None, None
            vals = np.column_stack([
                pd.to_numeric(df[c], errors='coerce').to_numpy(dtype=float)
                for c in cols])
            vals = vals[~pd.isna(vals).all(axis=1)]
            if vals.size == 0:
                return None, None
            lo, hi = float(np.nanmin(vals)), float(np.nanmax(vals))
            span = (hi - lo) if hi != lo else (abs(hi) or 1.0)
            return lo - span * 0.05, hi + span * 0.05
        if ind_type == 'ma':
            cols = [f'MA{p}' for p in (10, 30) if f'MA{p}' in df.columns]
            if not cols:
                return None, None
            vals = np.column_stack([
                pd.to_numeric(df[c], errors='coerce').to_numpy(dtype=float)
                for c in cols])
            vals = vals[~pd.isna(vals).all(axis=1)]
            if vals.size == 0:
                return None, None
            lo, hi = float(np.nanmin(vals)), float(np.nanmax(vals))
            span = (hi - lo) if hi != lo else (abs(hi) or 1.0)
            return lo - span * 0.05, hi + span * 0.05
        if ind_type == 'sg2':
            cols = [c for c in ('MA5', 'MA20') if c in df.columns]
            if not cols:
                return None, None
            vals = np.column_stack([
                pd.to_numeric(df[c], errors='coerce').to_numpy(dtype=float)
                for c in cols])
            vals = vals[~pd.isna(vals).all(axis=1)]
            if vals.size == 0:
                return None, None
            lo, hi = float(np.nanmin(vals)), float(np.nanmax(vals))
            span = (hi - lo) if hi != lo else (abs(hi) or 1.0)
            return lo - span * 0.05, hi + span * 0.05
        if ind_type == 'ema':
            cols = [f'EMA{p}' for p in (10, 30) if f'EMA{p}' in df.columns]
            if not cols:
                return None, None
            vals = np.column_stack([
                pd.to_numeric(df[c], errors='coerce').to_numpy(dtype=float)
                for c in cols])
            vals = vals[~pd.isna(vals).all(axis=1)]
            if vals.size == 0:
                return None, None
            lo, hi = float(np.nanmin(vals)), float(np.nanmax(vals))
            span = (hi - lo) if hi != lo else (abs(hi) or 1.0)
            return lo - span * 0.05, hi + span * 0.05
        if ind_type == 'sar':
            cols = [c for c in ('SAR', 'Close') if c in df.columns]
            if not cols:
                return None, None
            vals = np.column_stack([
                pd.to_numeric(df[c], errors='coerce').to_numpy(dtype=float)
                for c in cols])
            vals = vals[~pd.isna(vals).all(axis=1)]
            if vals.size == 0:
                return None, None
            lo, hi = float(np.nanmin(vals)), float(np.nanmax(vals))
            span = (hi - lo) if hi != lo else (abs(hi) or 1.0)
            return lo - span * 0.05, hi + span * 0.05
        if ind_type == 'boll':
            if all(c in df.columns for c in ('BOLL_UPPER', 'BOLL_LOWER')):
                lo = float(df['BOLL_LOWER'].min())
                hi = float(df['BOLL_UPPER'].max())
                span = (hi - lo) if hi != lo else (abs(hi) or 1.0)
                return lo - span * 0.05, hi + span * 0.05
            return None, None
        if ind_type == 'momentum':
            if 'MOM60' in df.columns:
                v = df['MOM60'].dropna()
                if len(v):
                    lo, hi = float(v.min()), float(v.max())
                    span = (hi - lo) if hi != lo else (abs(hi) or 1.0)
                    return lo - span * 0.05, hi + span * 0.05
            return None, None
        if ind_type == 'volatility':
            if 'HV20' in df.columns:
                v = df['HV20'].dropna()
                if len(v):
                    lo, hi = float(v.min()), float(v.max())
                    span = (hi - lo) if hi != lo else (abs(hi) or 1.0)
                    return lo - span * 0.05, hi + span * 0.05
            return None, None
        if ind_type == 'volume':
            return 1.0, 0.0
        if ind_type == 'quality_value':
            return 0.8, 0.2
        if ind_type == 'composite':
            return 0.8, 0.2
        return None, None

    def _reposition_signal_markers(self, axes, panel, buy_val, sell_val):
        """将指标子图上的买卖点散点重定位到靠近子图边框位置

        买入点 Y 位于底部边框上方，间隙 = 子图高度的 1/8；
        卖出点 Y 位于顶部边框下方，间隙 = 子图高度的 1/8。

        通过散点集合的常量 Y 值识别买卖点集合（buy_val / sell_val）。
        """
        if buy_val is None or sell_val is None:
            return
        try:
            ax = axes[panel * 2]
            ymin, ymax = ax.get_ylim()
            # 保证有足够余量容纳两侧各 1/8 高度的标记
            height = ymax - ymin
            if height < 2.5:
                pad = (2.5 - height) / 2
                ymin -= pad
                ymax += pad
                height = ymax - ymin
            buy_gap = height / 8
            sell_gap = height / 8
            for coll in ax.collections:
                if not hasattr(coll, 'get_offsets'):
                    continue
                offs = coll.get_offsets()
                if offs is None or len(offs) == 0:
                    continue
                offs = np.asarray(offs, dtype=float)
                if offs.ndim != 2 or offs.shape[1] < 2:
                    continue
                ys = offs[:, 1]
                finite = np.isfinite(ys)
                if not finite.any():
                    continue
                yvals = ys[finite]
                if np.allclose(yvals, buy_val, atol=1e-6):
                    offs[finite, 1] = ymin + buy_gap
                    coll.set_offsets(offs)
                elif np.allclose(yvals, sell_val, atol=1e-6):
                    offs[finite, 1] = ymax - sell_gap
                    coll.set_offsets(offs)
            ax.set_ylim(ymin, ymax)
        except Exception:
            pass

    def _apply_price_equity_split(self, axes, df, eq_series_list):
        """把权益曲线放到K线主图上方，K线占下方约 60%，权益占上方约 1/3。"""
        try:
            price_lo = pd.to_numeric(df['Low'], errors='coerce')
            price_hi = pd.to_numeric(df['High'], errors='coerce')
            px_min = float(price_lo.min())
            px_max = float(price_hi.max())
            if not np.isfinite(px_min) or not np.isfinite(px_max):
                return
            if px_max <= px_min:
                px_max = px_min + max(abs(px_min) * 0.02, 1.0)
            k_lo, k_hi = 0.12, 0.72
            k_span = (px_max - px_min) / (k_hi - k_lo)
            k_ymin = px_min - k_lo * k_span
            axes[0].set_ylim(k_ymin, k_ymin + k_span)

            valid_list = []
            for series in eq_series_list:
                if series is None:
                    continue
                vals = pd.to_numeric(series, errors='coerce').dropna()
                if len(vals):
                    valid_list.append(vals)
            if not valid_list:
                return
            eq_min = min(float(v.min()) for v in valid_list)
            eq_max = max(float(v.max()) for v in valid_list)
            e_lo, e_hi = 0.64, 0.97
            span = max((eq_max - eq_min) / (e_hi - e_lo),
                       abs(eq_min) * 0.05, 1.0) * 1.08
            eq_lower = eq_min - e_lo * span
            eq_ax = axes[1]
            eq_ax.set_ylim(eq_lower, eq_lower + span)
            eq_ax.set_zorder(axes[0].get_zorder() + 1)
            eq_ax.patch.set_visible(False)
            eq_ax.yaxis.set_major_formatter(
                mticker.FuncFormatter(lambda x, _: f'{x / 10000:,.0f}'))
            eq_ax.set_ylabel('权益(万)')
        except Exception:
            pass

    @_synchronized_plot
    def plot_signal_composite(self, df, signals, strategy_key='', title='买卖信号', save_path=None, equity_curve=None, buy_reason_labels=None, sell_reason_labels=None):
        """
        K线主图（含 MA 曲线图例、买卖点标注）+ 策略指标子图；权益曲线叠加在K线主图上方（不含成交量/ADL）

        Parameters
        ----------
        df : pd.DataFrame
            包含 OHLCV 及技术指标列的 DataFrame
        signals : pd.Series
            信号序列，1=买入，-1=卖出，0=持有
        strategy_key : str
            策略 key，决定指标子图类型
        title : str
            图表标题
        save_path : str
            保存路径
        """
        if save_path is None:
            save_path = self._get_save_path('signal_composite.png')

        if not isinstance(df.index, pd.DatetimeIndex):
            if 'date' in df.columns:
                df = df.set_index('date')
            df.index = pd.to_datetime(df.index)
        df = df.sort_index()

        _sig_attrs = getattr(signals, 'attrs', None)
        if not isinstance(signals.index, pd.DatetimeIndex):
            signals.index = pd.to_datetime(signals.index)
        signals = signals.reindex(df.index).fillna(0).astype(float)
        if _sig_attrs:
            try:
                signals.attrs = _sig_attrs
            except Exception:
                pass

        # 规范化 OHLCV 列名以兼容 mplfinance
        df = df.copy()
        rename_map = {}
        ohlc_map = {'open': 'Open', 'high': 'High', 'low': 'Low', 'close': 'Close', 'volume': 'Volume'}
        for old_col, new_col in ohlc_map.items():
            if old_col in df.columns and new_col not in df.columns:
                rename_map[old_col] = new_col
        if rename_map:
            df = df.rename(columns=rename_map)
        for col in ('Open', 'High', 'Low', 'Close'):
            if col not in df.columns:
                raise ValueError(f"缺少必要列: {col}")

        add_plots = []
        panel_ratios = [3]  # 仅 K 线主图（取消成交量图）

        # K线主图叠加 MA5/MA10/MA20/MA60（带图例）
        add_plots.extend(self._ma_price_overlays(df, panel=0))

        # 在主 K 线价格面板标注买卖点
        add_plots.extend(self._price_signal_addplots(df, signals > 0, signals < 0))

        # 指标子图（取消 ADL 曲线）
        next_panel = 1
        indicator_panel = next_panel
        ind_plots = self._strategy_indicator_addplots(df, strategy_key, indicator_panel, signals=signals)
        has_indicator = bool(ind_plots)
        if has_indicator:
            add_plots.extend(ind_plots)
            panel_ratios.append(FACTOR_PANEL_RATIO)
            next_panel += 1

        # 权益曲线叠加在K线主图上方（次坐标轴），不再单独占用子图
        eq_series = None
        if equity_curve is not None:
            eq_series = equity_curve.reindex(df.index)
            add_plots.append(mpf.make_addplot(
                eq_series, panel=0, secondary_y=True, color=COLOR_BLUE,
                width=1.3, ylabel='权益', label='权益'))

        mc = mpf.make_marketcolors(up=COLOR_UP, down=COLOR_DOWN, edge='inherit', wick='inherit',
                                   volume={'up': COLOR_UP, 'down': COLOR_DOWN}, alpha=0.9)
        s = mpf.make_mpf_style(
            marketcolors=mc, gridstyle=':', gridcolor='#e0e0e0',
            facecolor=COLOR_BG, figcolor=COLOR_BG, y_on_right=False,
            rc={'font.sans-serif': [FP_REGULAR.get_name(), 'DejaVu Sans'], 'axes.unicode_minus': False}
        )

        fig, axes = mpf.plot(
            df, type='candle', style=s, volume=False, addplot=add_plots,
            panel_ratios=tuple(panel_ratios), figsize=(16, 6.5),
            returnfig=True, warn_too_much_data=len(df) + 1,
            datetime_format='%y-%m', xrotation=0
        )
        self._add_ma_legend(axes[0])

        # 将指标子图上的买卖点散点重定位到靠近子图边框（买入贴近底部、卖出贴近顶部）
        if has_indicator:
            ind_type = self.STRATEGY_INDICATOR_TYPE.get(self._indicator_base_key(strategy_key))
            buy_val, sell_val = self._indicator_marker_values(df, ind_type)
            self._reposition_signal_markers(axes, indicator_panel, buy_val, sell_val)

        if eq_series is not None:
            self._apply_price_equity_split(axes, df, [eq_series])
        self._annotate_signal_reasons(
            axes[0], df, buy_reason_labels=buy_reason_labels,
            sell_reason_labels=sell_reason_labels)

        # 标题
        # fig.text(0.5, 0.015, title, ha='center', va='top', fontsize=12, color=COLOR_DARK)

        # 手动添加全局标题，y越小，标题越靠下，离K线越近，y取值范围 0~1：1=最顶部，0=最底部
        fig.suptitle(" \n"+title, y=0.95, fontsize=12, fontproperties=FP_BOLD)


        for ax in axes:
            if ax.get_ylabel():
                ax.set_ylabel(ax.get_ylabel(), fontproperties=FP_REGULAR)
            for label in (ax.get_xticklabels() + ax.get_yticklabels()):
                label.set_fontproperties(FP_REGULAR)

        # 指标子图图例置于左侧
        if has_indicator:
            ind_ax = axes[indicator_panel * 2]
            if ind_ax.get_legend() is not None:
                ind_ax.legend(loc='upper left', fontsize=8, framealpha=0.7, prop=FP_REGULAR)

        # 权益曲线起终点标注（万元）
        if eq_series is not None and len(eq_series) > 0:
            eq_ax = axes[1]
            first_idx = eq_series.first_valid_index()
            if first_idx is not None:
                first_pos = df.index.get_loc(first_idx)
                first_val = eq_series.loc[first_idx]
                if pd.notna(first_val):
                    eq_ax.annotate(f'{first_val / 10000:,.2f}万',
                                   xy=(first_pos, first_val),
                                   xytext=(8, 8), textcoords='offset points',
                                   fontsize=9, color=COLOR_BLUE,
                                   fontproperties=FP_REGULAR)
            last_val = eq_series.iloc[-1]
            if pd.notna(last_val):
                eq_ax.annotate(f'{last_val / 10000:,.2f}万',
                               xy=(len(df) - 1, last_val),
                               xytext=(-10, 8), textcoords='offset points',
                               fontsize=9, color=COLOR_BLUE,
                               fontproperties=FP_REGULAR)

        # X轴：自适应月度刻度（YY-MM，自动间隔避免重叠）
        bottom_ax = axes[-2]
        ticks, labels = _adaptive_month_ticks(df.index, fig_width_in=16, fontsize=10)
        if ticks:
            bottom_ax.set_xticks(ticks)
            bottom_ax.set_xticklabels(labels, fontsize=8,
                                      fontproperties=FP_REGULAR)

        fig.tight_layout(rect=[0, 0.03, 1, 1])
        fig.savefig(save_path, dpi=150, bbox_inches='tight', facecolor=COLOR_BG)
        plt.close(fig)

        return save_path

    @_synchronized_plot
    def plot_index_equity_with_trades(self, index_df, equity_curve, trades,
                                      title='指数K线与权益曲线', save_path=None,
                                      trend_states=None, index_frames=None):
        """按纵向分区绘制权益、指数K线和趋势：权益/中证1000K/趋势/沪深300K。"""
        if save_path is None:
            save_path = self._get_save_path('index_equity.png')
        if index_df is None or len(index_df) == 0:
            raise ValueError('指数数据为空')

        def _standardize(frame):
            if frame is None or len(frame) == 0:
                return None
            df = frame.copy()
            if not isinstance(df.index, pd.DatetimeIndex):
                if 'date' in df.columns:
                    df = df.set_index('date')
                df.index = pd.to_datetime(df.index)
            rename = {}
            for old, new in (('open', 'Open'), ('high', 'High'),
                             ('low', 'Low'), ('close', 'Close')):
                if old in df.columns and new not in df.columns:
                    rename[old] = new
            if rename:
                df = df.rename(columns=rename)
            if not all(c in df.columns for c in
                       ('Open', 'High', 'Low', 'Close')):
                return None
            return df.sort_index()

        base = _standardize(index_df)
        if base is None:
            raise ValueError('缺少必要列: Open/High/Low/Close')
        timeline = base.index

        if isinstance(equity_curve, pd.Series):
            eq = equity_curve.copy()
        else:
            eq = pd.Series(list(equity_curve or []))
        if not isinstance(eq.index, pd.DatetimeIndex):
            eq.index = pd.to_datetime(eq.index)
        eq = eq.sort_index().reindex(timeline, method='ffill')

        frames = {}
        for key, frame in (index_frames or {}).items():
            item = _standardize(frame)
            if item is None:
                continue
            key_text = str(key)
            if key_text in ('中证1000', '沪深300'):
                label = key_text
            elif '000852' in key_text:
                label = '中证1000'
            elif '000300' in key_text:
                label = '沪深300'
            else:
                label = key_text
            frames[label] = item
        if '中证1000' not in frames:
            frames['中证1000'] = base
        if '沪深300' not in frames:
            frames['沪深300'] = base

        trend_map = {}
        if isinstance(trend_states, pd.Series):
            trend_map['中证1000'] = trend_states
        elif isinstance(trend_states, dict):
            for key, value in trend_states.items():
                trend_map[str(key)] = value
        else:
            for item in trend_states or []:
                if isinstance(item, (list, tuple)) and len(item) == 2:
                    trend_map[str(item[0])] = item[1]
                elif isinstance(item, pd.Series):
                    trend_map['中证1000'] = item

        fig = plt.figure(figsize=(16, 5.76), facecolor=COLOR_BG)
        grid = fig.add_gridspec(5, 1, height_ratios=[3, 3, 0.5, 3, 0.5],
                                hspace=0.0)
        ax_eq = fig.add_subplot(grid[0])
        ax_zz_k = fig.add_subplot(grid[1], sharex=ax_eq)
        ax_zz_t = fig.add_subplot(grid[2], sharex=ax_eq)
        ax_hs_k = fig.add_subplot(grid[3], sharex=ax_eq)
        ax_hs_t = fig.add_subplot(grid[4], sharex=ax_eq)
        axes = [ax_eq, ax_zz_k, ax_zz_t, ax_hs_k, ax_hs_t]
        for i, ax in enumerate(axes):
            ax.set_facecolor(COLOR_BG)
            ax.set_axisbelow(True)
            ax.grid(False)
            # 仅保留最外框，移除各纵向分区之间的水平分隔线
            ax.spines['top'].set_visible(i == 0)
            ax.spines['bottom'].set_visible(i == len(axes) - 1)

        x_pos = np.arange(len(timeline))
        ax_eq.plot(x_pos, eq.to_numpy(dtype=float), color=COLOR_BLUE,
                   linewidth=1.5, label='权益', zorder=3)
        ax_eq.set_ylabel('权益(万元)', fontproperties=FP_REGULAR)
        ax_eq.yaxis.set_major_formatter(
            mticker.FuncFormatter(lambda x, _: f'{x / 10000:,.0f}'))

        # 标注权益曲线起点、最高点、最低点、终点
        try:
            eq_valid = eq.dropna()
            if len(eq_valid) > 0:
                first_idx = eq_valid.index[0]
                last_idx = eq_valid.index[-1]
                high_idx = eq_valid.idxmax()
                low_idx = eq_valid.idxmin()
                points = [
                    (first_idx, '起点', (8, 10), 'left'),
                    (high_idx, '最高', (0, -12), 'center'),
                    (low_idx, '最低', (0, 12), 'center'),
                    (last_idx, '终点', (-8, 10), 'right'),
                ]
                for idx, label, offset, ha in points:
                    try:
                        pos = int(timeline.get_loc(idx))
                        val = float(eq.loc[idx])
                    except Exception:
                        continue
                    if pd.isna(val):
                        continue
                    ax_eq.scatter([pos], [val], s=28, color=COLOR_BLUE,
                                  zorder=8, clip_on=True)
                    ax_eq.annotate(
                        f'{label} {val / 10000:.2f}万',
                        xy=(pos, val), xytext=offset,
                        textcoords='offset points', ha=ha,
                        va='bottom' if offset[1] >= 0 else 'top',
                        fontsize=8, color=COLOR_BLUE,
                        fontproperties=FP_REGULAR, zorder=9,
                        bbox=dict(boxstyle='round,pad=0.2', fc='white',
                                  ec='none', alpha=0.8))
        except Exception:
            pass

        def _draw_candles(ax, frame, label):
            if frame is None:
                ax.text(0.5, 0.5, f'{label} 数据为空', ha='center',
                        va='center', transform=ax.transAxes,
                        fontproperties=FP_REGULAR, color='#7f8c8d')
                return
            pos_map = {pd.Timestamp(d).normalize(): i
                       for i, d in enumerate(timeline)}
            lows, highs = [], []
            for date, row in frame.iterrows():
                pos = pos_map.get(pd.Timestamp(date).normalize())
                if pos is None:
                    continue
                try:
                    o = float(row['Open'])
                    h = float(row['High'])
                    lo = float(row['Low'])
                    c = float(row['Close'])
                except Exception:
                    continue
                if any(pd.isna(v) for v in (o, h, lo, c)):
                    continue
                color = COLOR_UP if c >= o else COLOR_DOWN
                ax.vlines(pos, lo, h, color=color, linewidth=0.7, zorder=2)
                bottom = min(o, c)
                height = abs(c - o)
                if height <= 0:
                    height = max((h - lo) * 0.01, 1e-9)
                ax.add_patch(Rectangle(
                    (pos - 0.3, bottom), 0.6, height,
                    facecolor=color, edgecolor=color, alpha=0.9, zorder=3))
                lows.append(lo)
                highs.append(h)
            if lows and highs:
                lo, hi = min(lows), max(highs)
                pad = (hi - lo) * 0.05 if hi > lo else max(abs(lo) * 0.01, 1.0)
                ax.set_ylim(lo - pad, hi + pad)
            ax.set_ylabel(f'{label}点位', fontproperties=FP_REGULAR)

        _draw_candles(ax_zz_k, frames.get('中证1000'), '中证1000')
        _draw_candles(ax_hs_k, frames.get('沪深300'), '沪深300')

        def _draw_trend(ax, states, label):
            ax.set_ylim(-0.5, 0.5)
            ax.set_yticks([])
            ax.tick_params(labelleft=False)
            if states is None or len(states) == 0:
                ax.text(0.5, 0.5, f'{label} 数据为空', ha='center',
                        va='center', transform=ax.transAxes,
                        fontproperties=FP_REGULAR, color='#7f8c8d')
                return
            aligned = states.reindex(timeline, method='ffill')
            colors = {'涨势': COLOR_UP, '跌势': COLOR_DOWN,
                      '震荡': COLOR_GRAY}
            segments, seg_colors = [], []
            start_i = 0
            prev = aligned.iloc[0]
            for i in range(1, len(aligned) + 1):
                if i < len(aligned) and aligned.iloc[i] == prev:
                    continue
                segments.append([(start_i - 0.5, 0), (i - 0.5, 0)])
                seg_colors.append(colors.get(str(prev), COLOR_GRAY))
                if i < len(aligned):
                    start_i = i
                    prev = aligned.iloc[i]
            if segments:
                coll = LineCollection(segments, colors=seg_colors,
                                      linewidths=9, zorder=3)
                coll.set_capstyle('butt')
                ax.add_collection(coll)

        _draw_trend(ax_zz_t, trend_map.get('中证1000'), '中证1000趋势')
        _draw_trend(ax_hs_t, trend_map.get('沪深300'), '沪深300趋势')

        def _draw_markers(ax, frame, label):
            if frame is None:
                return
            pos_map = {pd.Timestamp(d).normalize(): i
                       for i, d in enumerate(timeline)}
            seen_buy, seen_sell = set(), set()
            for t in trades or []:
                trade_label = str(t.get('index_label') or '')
                if trade_label and trade_label != label:
                    continue
                for date_key, side, marker, color, offset in (
                        ('entry_date', 'buy', '^', COLOR_UP, -12),
                        ('exit_date', 'sell', 'v', COLOR_DOWN, 10)):
                    pos = pos_map.get(pd.Timestamp(t.get(date_key)).normalize())
                    if pos is None:
                        continue
                    seen = seen_buy if side == 'buy' else seen_sell
                    if pos in seen:
                        continue
                    seen.add(pos)
                    try:
                        idx = int(frame.index.get_indexer(
                            [timeline[pos]], method='ffill')[0])
                        if idx < 0:
                            continue
                        if side == 'buy':
                            y = float(frame['Low'].iloc[idx]) * 0.995
                        else:
                            y = float(frame['High'].iloc[idx]) * 1.005
                    except Exception:
                        continue
                    ax.scatter([pos], [y], marker=marker, s=45, color=color,
                               edgecolors=color, zorder=6, clip_on=True)
                    ax.annotate(str(t.get('symbol') or ''), xy=(pos, y),
                                xytext=(0, offset), textcoords='offset points',
                                ha='center',
                                va='top' if side == 'buy' else 'bottom',
                                fontsize=8, color=color,
                                fontproperties=FP_REGULAR, zorder=7,
                                bbox=dict(boxstyle='round,pad=0.15',
                                          fc='white', ec='none', alpha=0.75))

        _draw_markers(ax_zz_k, frames.get('中证1000'), '中证1000')
        _draw_markers(ax_hs_k, frames.get('沪深300'), '沪深300')

        try:
            from matplotlib.ticker import FixedLocator, FixedFormatter
            tick_pos, tick_labels = _adaptive_month_ticks(
                timeline, fig_width_in=16, fontsize=10)
            if tick_pos:
                for ax in axes:
                    ax.xaxis.set_major_locator(FixedLocator(tick_pos))
                    ax.xaxis.set_major_formatter(FixedFormatter(tick_labels))
                    ax.grid(True, axis='x', color='#d9d9d9',
                            linestyle=':', linewidth=0.8, zorder=0)
        except Exception:
            pass
        for ax in axes[:-1]:
            ax.tick_params(labelbottom=False)
        for ax in axes:
            ax.set_xlim(-1, len(timeline))
            for label in (ax.get_xticklabels() + ax.get_yticklabels()):
                label.set_fontproperties(FP_REGULAR)

        try:
            fig.subplots_adjust(left=0.06, right=0.94, top=0.98, bottom=0.06)
        except Exception:
            pass
        fig.savefig(save_path, dpi=150, bbox_inches='tight', facecolor=COLOR_BG)
        plt.close(fig)
        return save_path

    @_synchronized_plot
    def plot_multi_strategy_composite(self, df, strategies_data, title='多策略信号图表', save_path=None, buy_reason_labels=None, sell_reason_labels=None):
        """
        多策略综合图表：一个K线图，含各策略指标子图 + 主图上方权益曲线

        结构（不含成交量/ADL 子图）:
        - panel 0: K线（含 MA 曲线图例、买卖点标注）及上方权益曲线（次坐标轴）
        - panel 1..N: 各策略指标子图（sar/quality_value 等），买卖点标注在各自指标子图

        Parameters
        ----------
        df : pd.DataFrame
            包含 OHLCV 及技术指标列的 DataFrame
        strategies_data : list of dict
            每个策略一个 dict: {
                'key': 策略key,
                'name': 策略显示名,
                'signals': 信号序列(1/-1/0),
                'equity_curve': 权益曲线(pd.Series),
            }
        title : str
            图表标题
        save_path : str
            保存路径

        Returns
        -------
        str : 保存的文件路径
        """
        if save_path is None:
            save_path = self._get_save_path('multi_strategy_composite.png')

        if not isinstance(df.index, pd.DatetimeIndex):
            if 'date' in df.columns:
                df = df.set_index('date')
            df.index = pd.to_datetime(df.index)
        df = df.sort_index()

        # 规范化 OHLCV 列名以兼容 mplfinance
        df = df.copy()
        rename_map = {}
        ohlc_map = {'open': 'Open', 'high': 'High', 'low': 'Low', 'close': 'Close', 'volume': 'Volume'}
        for old_col, new_col in ohlc_map.items():
            if old_col in df.columns and new_col not in df.columns:
                rename_map[old_col] = new_col
        if rename_map:
            df = df.rename(columns=rename_map)
        for col in ('Open', 'High', 'Low', 'Close'):
            if col not in df.columns:
                raise ValueError(f"缺少必要列: {col}")

        add_plots = []
        panel_ratios = [3]  # 仅 K 线主图（取消成交量图）

        # K线主图叠加 MA5/MA10/MA20/MA60（带图例）
        add_plots.extend(self._ma_price_overlays(df, panel=0))

        # 各策略指标子图（含各自买卖点标注；取消 ADL 曲线）
        next_panel = 1
        indicator_panels = []  # (panel, strategy_key)
        for sd in strategies_data:
            signals = sd.get('signals')
            if signals is not None and len(signals) > 0:
                if not isinstance(signals.index, pd.DatetimeIndex):
                    signals.index = pd.to_datetime(signals.index)
                signals = signals.reindex(df.index).fillna(0).astype(float)
                sd['signals'] = signals
            else:
                sd['signals'] = pd.Series(0.0, index=df.index, dtype=float)
            sk = sd.get('key', '')
            ind_plots = self._strategy_indicator_addplots(df, sk, next_panel, signals=sd['signals'])
            if ind_plots:
                add_plots.extend(ind_plots)
                panel_ratios.append(FACTOR_PANEL_RATIO)
                indicator_panels.append((next_panel, sk))
                next_panel += 1

        # 在主 K 线标注所有策略的买卖点（任一策略买入/卖出即标注）
        buy_mask = pd.Series(False, index=df.index)
        sell_mask = pd.Series(False, index=df.index)
        for sd in strategies_data:
            s = sd.get('signals')
            if s is None or len(s) == 0:
                continue
            s = pd.to_numeric(s.reindex(df.index), errors='coerce').fillna(0)
            buy_mask = buy_mask | (s > 0)
            sell_mask = sell_mask | (s < 0)
        add_plots.extend(self._price_signal_addplots(df, buy_mask, sell_mask))

        # 权益曲线叠加在K线主图上方（次坐标轴），每个策略一条
        has_equity = False
        eq_series_list = []
        for i, sd in enumerate(strategies_data):
            eq = sd.get('equity_curve')
            if eq is None:
                continue
            eq_series = eq.reindex(df.index)
            color = STRATEGY_COLORS[i % len(STRATEGY_COLORS)]
            add_plots.append(mpf.make_addplot(
                eq_series, panel=0, secondary_y=True, color=color, width=1.0,
                label=sd.get('name', sd.get('key', '')), ylabel='权益'))
            eq_series_list.append(eq_series)
            has_equity = True

        mc = mpf.make_marketcolors(up=COLOR_UP, down=COLOR_DOWN, edge='inherit', wick='inherit',
                                   volume={'up': COLOR_UP, 'down': COLOR_DOWN}, alpha=0.9)
        s = mpf.make_mpf_style(
            marketcolors=mc, gridstyle=':', gridcolor='#e0e0e0',
            facecolor=COLOR_BG, figcolor=COLOR_BG, y_on_right=False,
            rc={'font.sans-serif': [FP_REGULAR.get_name(), 'DejaVu Sans'], 'axes.unicode_minus': False}
        )

        extra_panels = len(indicator_panels)
        fig, axes = mpf.plot(
            df, type='candle', style=s, volume=False, addplot=add_plots,
            panel_ratios=tuple(panel_ratios), figsize=(16, 6 + FACTOR_PANEL_RATIO * extra_panels),
            returnfig=True, warn_too_much_data=len(df) + 1,
            datetime_format='%y-%m', xrotation=0
        )
        self._add_ma_legend(axes[0])

        # 各指标子图买卖点重定位到靠近子图边框
        for panel, sk in indicator_panels:
            ind_type = self.STRATEGY_INDICATOR_TYPE.get(self._indicator_base_key(sk))
            buy_val, sell_val = self._indicator_marker_values(df, ind_type)
            self._reposition_signal_markers(axes, panel, buy_val, sell_val)

        if eq_series_list:
            self._apply_price_equity_split(axes, df, eq_series_list)
        self._annotate_signal_reasons(
            axes[0], df, buy_reason_labels=buy_reason_labels,
            sell_reason_labels=sell_reason_labels)

        fig.suptitle(" \n"+title, y=0.97, fontsize=13, fontproperties=FP_BOLD)

        for ax in axes:
            if ax.get_ylabel():
                ax.set_ylabel(ax.get_ylabel(), fontproperties=FP_REGULAR)
            for label in (ax.get_xticklabels() + ax.get_yticklabels()):
                label.set_fontproperties(FP_REGULAR)

        # 指标子图图例置于左侧
        for panel, _sk in indicator_panels:
            ind_ax = axes[panel * 2]
            if ind_ax.get_legend() is not None:
                ind_ax.legend(loc='upper left', fontsize=8, framealpha=0.7, prop=FP_REGULAR)

        # 权益曲线图例
        if has_equity:
            eq_ax = axes[1]
            if eq_ax.get_legend() is not None:
                eq_ax.legend(loc='upper left', fontsize=8, framealpha=0.7,
                             prop=FP_REGULAR)

        # X轴：自适应月度刻度（YY-MM，自动间隔避免重叠）
        bottom_ax = axes[-2]
        ticks, labels = _adaptive_month_ticks(df.index, fig_width_in=16, fontsize=10)
        if ticks:
            bottom_ax.set_xticks(ticks)
            bottom_ax.set_xticklabels(labels, fontsize=8,
                                      fontproperties=FP_REGULAR)

        fig.tight_layout(rect=[0, 0.03, 1, 1])
        fig.savefig(save_path, dpi=150, bbox_inches='tight', facecolor=COLOR_BG)
        plt.close(fig)

        return save_path

    @_synchronized_plot
    def plot_indicators_dashboard(self, df, title='技术指标仪表盘', save_path=None):
        """
        综合指标仪表盘（多子图：MA+布林带、MACD、RSI、KDJ、成交量）

        Parameters
        ----------
        df : pd.DataFrame
            包含 OHLCV 及各项技术指标数据的 DataFrame
        title : str, 图表标题
        save_path : str, 保存路径

        Returns
        -------
        str : 保存的文件路径
        """
        if save_path is None:
            save_path = self._get_save_path('indicators_dashboard.png')

        # 确保索引为DatetimeIndex
        if not isinstance(df.index, pd.DatetimeIndex):
            if 'date' in df.columns:
                df = df.set_index('date')
            df.index = pd.to_datetime(df.index)
        df = df.sort_index()

        # 创建5个子图
        fig, axes = plt.subplots(5, 1, figsize=(16, 14), sharex=True,
                                  gridspec_kw={'height_ratios': [2.5, 1.5, 1.5, 1.5, 1.5]})
        fig.patch.set_facecolor(COLOR_BG)

        ax1, ax2, ax3, ax4, ax5 = axes

        # ============================================================
        # 子图1: 价格 + MA + 布林带
        # ============================================================
        ax1.plot(df.index, df['close'], color=COLOR_BLUE, linewidth=1.2, label='收盘价', alpha=0.9)

        # 移动平均线
        ma_colors = {5: COLOR_ORANGE, 10: COLOR_TEAL, 20: COLOR_PURPLE, 60: COLOR_GOLD}
        for ma_period, ma_color in ma_colors.items():
            ma_col = f'MA{ma_period}'
            if ma_col in df.columns:
                ax1.plot(df.index, df[ma_col], color=ma_color, linewidth=0.8, alpha=0.8, label=f'MA{ma_period}')

        # 布林带
        if 'BB_Upper' in df.columns and 'BB_Lower' in df.columns:
            ax1.fill_between(df.index, df['BB_Lower'], df['BB_Upper'],
                             color=COLOR_GRAY, alpha=0.15, label='布林带')
            ax1.plot(df.index, df['BB_Upper'], color=COLOR_GRAY, linewidth=0.6, alpha=0.5)
            ax1.plot(df.index, df['BB_Lower'], color=COLOR_GRAY, linewidth=0.6, alpha=0.5)
        if 'BB_Middle' in df.columns:
            ax1.plot(df.index, df['BB_Middle'], color=COLOR_GRAY, linewidth=0.8, alpha=0.6, linestyle='--')

        ax1.set_title(" ", fontsize=14, fontproperties=FP_BOLD, color=COLOR_DARK)
        ax1.set_ylabel('价格', fontsize=10, fontproperties=FP_REGULAR, color=COLOR_DARK)
        ax1.legend(loc='upper left', prop=FP_REGULAR, fontsize=8, ncol=3, framealpha=0.9, edgecolor='#ddd')
        ax1.grid(True, alpha=0.3, linestyle=':')
        ax1.set_facecolor(COLOR_BG)

        # ============================================================
        # 子图2: MACD
        # ============================================================
        if 'MACD' in df.columns and 'MACD_Signal' in df.columns and 'MACD_Hist' in df.columns:
            ax2.plot(df.index, df['MACD'], color=COLOR_BLUE, linewidth=1, label='MACD')
            ax2.plot(df.index, df['MACD_Signal'], color=COLOR_ORANGE, linewidth=1, label='Signal')
            # 正负柱分别着色
            for i in range(len(df)):
                val = df['MACD_Hist'].iloc[i]
                if pd.notna(val):
                    color = COLOR_UP if val >= 0 else COLOR_DOWN
                    ax2.bar(df.index[i], val, color=color, width=0.8, alpha=0.7)
            ax2.axhline(y=0, color=COLOR_DARK, linewidth=0.5, linestyle='-')
        ax2.set_ylabel('MACD', fontsize=10, fontproperties=FP_REGULAR, color=COLOR_DARK)
        ax2.legend(loc='upper left', prop=FP_REGULAR, fontsize=8, framealpha=0.9, edgecolor='#ddd')
        ax2.grid(True, alpha=0.3, linestyle=':')
        ax2.set_facecolor(COLOR_BG)

        # ============================================================
        # 子图3: RSI
        # ============================================================
        if 'RSI' in df.columns:
            ax3.plot(df.index, df['RSI'], color=COLOR_PURPLE, linewidth=1.2, label='RSI')
            ax3.axhline(y=70, color=COLOR_UP, linewidth=0.8, linestyle='--', alpha=0.6)
            ax3.axhline(y=30, color=COLOR_DOWN, linewidth=0.8, linestyle='--', alpha=0.6)
            ax3.axhline(y=50, color=COLOR_GRAY, linewidth=0.5, linestyle=':', alpha=0.4)
            ax3.fill_between(df.index, 30, 70, color=COLOR_GRAY, alpha=0.05)
            ax3.set_ylim(0, 100)
        ax3.set_ylabel('RSI', fontsize=10, fontproperties=FP_REGULAR, color=COLOR_DARK)
        ax3.legend(loc='upper left', prop=FP_REGULAR, fontsize=8, framealpha=0.9, edgecolor='#ddd')
        ax3.grid(True, alpha=0.3, linestyle=':')
        ax3.set_facecolor(COLOR_BG)

        # ============================================================
        # 子图4: KDJ
        # ============================================================
        if 'K' in df.columns and 'D' in df.columns and 'J' in df.columns:
            ax4.plot(df.index, df['K'], color=COLOR_BLUE, linewidth=1, label='K')
            ax4.plot(df.index, df['D'], color=COLOR_ORANGE, linewidth=1, label='D')
            ax4.plot(df.index, df['J'], color=COLOR_PURPLE, linewidth=0.8, alpha=0.7, label='J')
            ax4.axhline(y=80, color=COLOR_UP, linewidth=0.8, linestyle='--', alpha=0.6)
            ax4.axhline(y=20, color=COLOR_DOWN, linewidth=0.8, linestyle='--', alpha=0.6)
            ax4.set_ylim(0, 100)
        ax4.set_ylabel('KDJ', fontsize=10, fontproperties=FP_REGULAR, color=COLOR_DARK)
        ax4.legend(loc='upper left', prop=FP_REGULAR, fontsize=8, framealpha=0.9, edgecolor='#ddd')
        ax4.grid(True, alpha=0.3, linestyle=':')
        ax4.set_facecolor(COLOR_BG)

        # ============================================================
        # 子图5: 成交量
        # ============================================================
        if 'Volume' in df.columns:
            # 根据涨跌着色
            for i in range(len(df)):
                if i > 0:
                    color = COLOR_UP if df['close'].iloc[i] >= df['close'].iloc[i-1] else COLOR_DOWN
                else:
                    color = COLOR_UP if df['close'].iloc[i] >= df['open'].iloc[i] else COLOR_DOWN
                ax5.bar(df.index[i], df['volume'].iloc[i], color=color, width=0.8, alpha=0.7)

            # 成交量均线
            if 'Volume_MA' in df.columns:
                ax5.plot(df.index, df['Volume_MA'], color=COLOR_ORANGE, linewidth=1, label='量均线', alpha=0.8)
            elif 'Volume_MA5' in df.columns:
                ax5.plot(df.index, df['Volume_MA5'], color=COLOR_ORANGE, linewidth=1, label='量均线', alpha=0.8)

        ax5.set_ylabel('成交量', fontsize=10, fontproperties=FP_REGULAR, color=COLOR_DARK)
        ax5.set_xlabel('日期', fontsize=10, fontproperties=FP_REGULAR, color=COLOR_DARK)
        ax5.legend(loc='upper left', prop=FP_REGULAR, fontsize=8, framealpha=0.9, edgecolor='#ddd')
        ax5.grid(True, alpha=0.3, linestyle=':')
        ax5.set_facecolor(COLOR_BG)

        fig.tight_layout()

        # 手动添加全局标题，y越小，标题越靠下，离K线越近，y取值范围 0~1：1=最顶部，0=最底部
        fig.suptitle(title, y=1, fontsize=16)
    
        fig.savefig(save_path, dpi=150, bbox_inches='tight', facecolor=COLOR_BG)
        plt.close(fig)

        return save_path

    @_synchronized_plot
    def plot_all_indicators(self, df, title='全部因子子图K线', save_path=None):
        """
        绘制包含所有因子曲线子图的K线图（相关因子合并到同一子图）

        子图布局（相关因子曲线合并）：
            panel 0 主图(K线)：MA5/10/20/30/60/120 + BOLL上中下轨 + VWAP
            panel 1 成交量：Volume + VOL_MA5
            EMA 子图：EMA10/12/26/30
            MACD 子图：DIF/DEA/MACD柱
            RSI 子图：RSI14（含 30/70 参考线）
            KDJ 子图：K/D/J
            DMI 子图：ADX/+DI/-DI
            摆动子图：CCI + WR
            波动子图：ATR14 + HV20
            OBV 子图
            ADL 子图
            动量子图：MOM60

        Parameters
        ----------
        df : pd.DataFrame : 含 OHLCV 及全部指标列（add_all_indicators 输出）
        title : str : 图表标题
        save_path : str : 保存路径

        Returns
        -------
        str : 保存的 PNG 文件路径
        """
        if save_path is None:
            save_path = self._get_save_path('all_indicators.png')

        df = df.copy()
        if not isinstance(df.index, pd.DatetimeIndex):
            df.index = pd.to_datetime(df.index)
        df = df.sort_index()

        rename_map = {}
        ohlc_map = {'open': 'Open', 'high': 'High', 'low': 'Low', 'close': 'Close', 'volume': 'Volume'}
        for old_col, new_col in ohlc_map.items():
            if old_col in df.columns and new_col not in df.columns:
                rename_map[old_col] = new_col
        if rename_map:
            df = df.rename(columns=rename_map)

        def _has(*cols):
            return all(c in df.columns and df[c].notna().any() for c in cols)

        def _get(*cols):
            return [c for c in cols if c in df.columns]

        add_plots = []
        panel_ratios = [3.2, 1.0]  # K线 + 成交量

        def _new_panel(ylabel):
            panel_ratios.append(1.0)
            return len(panel_ratios) - 1, ylabel

        def _line(col, panel, color, ylabel=None, width=1.1, style='-', alpha=1.0):
            if col in df.columns:
                kw = dict(panel=panel, color=color, width=width, secondary_y=False, alpha=alpha)
                if style != '-':
                    kw['linestyle'] = style
                if ylabel is not None:
                    kw['ylabel'] = ylabel
                add_plots.append(mpf.make_addplot(df[col], **kw))

        # ---- panel 0 主图：K线 + 均线 + 布林带 + VWAP ----
        ma_colors = {5: '#f39c12', 10: '#3498db', 20: '#e67e22',
                     30: '#9b59b6', 60: '#c0392b', 120: '#7f8c8d'}
        for p, color in ma_colors.items():
            _line(f'MA{p}', 0, color, width=1.0)
        if _has('BOLL_UPPER', 'BOLL_MIDDLE', 'BOLL_LOWER'):
            _line('BOLL_UPPER', 0, COLOR_UP, width=0.9, style='--', alpha=0.7)
            _line('BOLL_MIDDLE', 0, '#34495e', width=0.9)
            _line('BOLL_LOWER', 0, '#2ecc71', width=0.9, style='--', alpha=0.7)
        _line('VWAP', 0, '#16a085', width=1.1, style='-.', alpha=0.8)

        # ---- panel 1 成交量 + VOL_MA5 ----
        _line('VOL_MA5', 1, '#f39c12', width=1.0)

        # ---- EMA 子图 ----
        if _has('EMA10', 'EMA12', 'EMA26', 'EMA30') or _has('EMA10', 'EMA30'):
            p, yl = _new_panel('EMA')
            for col, color in (('EMA10', '#3498db'), ('EMA12', '#e74c3c'),
                               ('EMA26', '#f39c12'), ('EMA30', '#9b59b6')):
                _line(col, p, color, ylabel=yl)

        # ---- MACD 子图 ----
        if _has('MACD_DIF', 'MACD_DEA'):
            p, yl = _new_panel('MACD')
            _line('MACD_DIF', p, '#3498db', ylabel=yl)
            _line('MACD_DEA', p, '#e67e22')
            if 'MACD_BAR' in df.columns:
                bar_colors = [COLOR_UP if v >= 0 else '#2ecc71' for v in df['MACD_BAR']]
                add_plots.append(mpf.make_addplot(df['MACD_BAR'], type='bar', panel=p,
                                                  color=bar_colors, width=0.6, secondary_y=False))

        # ---- RSI 子图 ----
        if _has('RSI14'):
            p, yl = _new_panel('RSI')
            _line('RSI14', p, '#8e44ad', ylabel=yl)
            for ref, c in ((70, '#95a5a6'), (30, '#95a5a6')):
                add_plots.append(mpf.make_addplot(pd.Series(ref, index=df.index), panel=p,
                                                  color=c, width=0.7, linestyle='--', secondary_y=False))

        # ---- KDJ 子图（K/D/J）----
        if _has('KDJ_K', 'KDJ_D', 'KDJ_J'):
            p, yl = _new_panel('KDJ')
            for col, color in (('KDJ_K', '#3498db'), ('KDJ_D', '#e67e22'), ('KDJ_J', '#e74c3c')):
                _line(col, p, color, ylabel=yl)
            for ref, c in ((80, '#95a5a6'), (20, '#95a5a6')):
                add_plots.append(mpf.make_addplot(pd.Series(ref, index=df.index), panel=p,
                                                  color=c, width=0.7, linestyle='--', secondary_y=False))

        # ---- DMI 子图（ADX/+DI/-DI）----
        if _has('ADX14', 'PLUS_DI', 'MINUS_DI'):
            p, yl = _new_panel('DMI')
            for col, color in (('ADX14', '#34495e'), ('PLUS_DI', '#27ae60'), ('MINUS_DI', '#c0392b')):
                _line(col, p, color, ylabel=yl)

        # ---- 摆动子图（CCI + WR）----
        if _has('CCI20') or _has('WR14'):
            p, yl = _new_panel('CCI/WR')
            _line('CCI20', p, '#2980b9', ylabel=yl)
            _line('WR14', p, '#d35400')
            for ref, c in ((100, '#95a5a6'), (-100, '#95a5a6'), (0, '#95a5a6')):
                add_plots.append(mpf.make_addplot(pd.Series(ref, index=df.index), panel=p,
                                                  color=c, width=0.6, linestyle=':', secondary_y=False))

        # ---- 波动子图（ATR + HV）----
        if _has('ATR14') or _has('HV20'):
            p, yl = _new_panel('ATR/HV')
            _line('ATR14', p, '#16a085', ylabel=yl)
            _line('HV20', p, '#8e44ad')

        # ---- OBV 子图 ----
        if _has('OBV'):
            p, yl = _new_panel('OBV')
            _line('OBV', p, '#1abc9c', ylabel=yl)

        # ---- ADL 子图（读取市场广度累计线）----
        adl_series = self._adl_series(df)
        if adl_series is not None and adl_series.notna().any():
            p, yl = _new_panel('ADL')
            add_plots.append(mpf.make_addplot(adl_series, panel=p, color='#16a085',
                                              width=1.1, ylabel=yl, secondary_y=False))

        # ---- 动量子图（MOM60）----
        if _has('MOM60'):
            p, yl = _new_panel('MOM60')
            _line('MOM60', p, '#e67e22', ylabel=yl)

        mc = mpf.make_marketcolors(up=COLOR_UP, down='#2ecc71', edge='inherit', wick='inherit',
                                   volume={'up': COLOR_UP, 'down': '#2ecc71'}, alpha=0.9)
        s = mpf.make_mpf_style(
            marketcolors=mc, gridstyle=':', gridcolor='#e0e0e0',
            facecolor=COLOR_BG, figcolor=COLOR_BG, y_on_right=False,
            rc={'font.sans-serif': [FP_REGULAR.get_name(), 'DejaVu Sans'], 'axes.unicode_minus': False}
        )

        fig_h = 5 + 0.9 * len(panel_ratios)
        fig, axes = mpf.plot(
            df, type='candle', style=s, volume=True, addplot=add_plots,
            panel_ratios=tuple(panel_ratios), figsize=(16, fig_h),
            returnfig=True, warn_too_much_data=len(df) + 1,
            datetime_format='%y-%m', xrotation=0,
        )
        # X轴：自适应月度刻度（YY-MM，自动间隔避免重叠）
        try:
            bottom_ax = axes[-2]
            ticks, labels = _adaptive_month_ticks(df.index, fig_width_in=16, fontsize=10)
            if ticks:
                bottom_ax.set_xticks(ticks)
                bottom_ax.set_xticklabels(labels, fontsize=8,
                                          fontproperties=FP_REGULAR)
        except Exception:
            pass

        fig.suptitle(title, y=1, fontsize=16)
        fig.savefig(save_path, dpi=150, bbox_inches='tight', facecolor=COLOR_BG)
        plt.close(fig)

        return save_path

    @_synchronized_plot
    def plot_compare_strategies(self, results_dict, save_path=None):
        """
        比较多个策略的权益曲线

        Parameters
        ----------
        results_dict : dict
            策略名称到回测结果的映射，如 {'BOMA': result1, 'SAR': result2}
            每个 result 需包含 'equity_curve' 键
        save_path : str, 保存路径

        Returns
        -------
        str : 保存的文件路径
        """
        if save_path is None:
            save_path = self._get_save_path('compare_strategies.png')

        if not results_dict:
            fig, ax = plt.subplots(figsize=(16, 5.5))
            ax.text(0.5, 0.5, '无策略数据可比较', ha='center', va='center',
                    fontproperties=FP_REGULAR, fontsize=16, color=COLOR_GRAY)
            fig.savefig(save_path, dpi=150, bbox_inches='tight', facecolor=COLOR_BG)
            plt.close(fig)
            return save_path

        fig, ax = plt.subplots(figsize=(16, 5.5))
        fig.patch.set_facecolor(COLOR_BG)

        # 绘制每个策略的权益曲线
        for i, (name, result) in enumerate(results_dict.items()):
            equity = result.get('equity_curve', None)
            if equity is not None:
                color = STRATEGY_COLORS[i % len(STRATEGY_COLORS)]
                if isinstance(equity, pd.Series):
                    ax.plot(equity.index, equity.values, color=color, linewidth=1.5, label=name, alpha=0.9)
                else:
                    ax.plot(equity, color=color, linewidth=1.5, label=name, alpha=0.9)

        ax.set_title(' ', fontsize=16, fontproperties=FP_BOLD, color=COLOR_DARK)
        ax.set_ylabel('权益', fontsize=11, fontproperties=FP_REGULAR, color=COLOR_DARK)
        ax.set_xlabel('时间', fontsize=11, fontproperties=FP_REGULAR, color=COLOR_DARK)
        ax.legend(loc='upper left', prop=FP_REGULAR, fontsize=10, framealpha=0.9, edgecolor='#ddd')
        ax.grid(True, alpha=0.3, linestyle=':')
        ax.set_facecolor(COLOR_BG)

        fig.tight_layout()

        # 手动添加全局标题，y越小，标题越靠下，离K线越近，y取值范围 0~1：1=最顶部，0=最底部
        fig.suptitle('策略权益曲线对比', y=1, fontsize=16)
    
        fig.savefig(save_path, dpi=150, bbox_inches='tight', facecolor=COLOR_BG)
        plt.close(fig)

        return save_path

    @_synchronized_plot
    def plot_risk_heatmap(self, risk_metrics, save_path=None):
        """
        风险指标热力图

        Parameters
        ----------
        risk_metrics : dict
            风险指标数据，格式如 {'策略1': {'夏普比率': 1.5, '最大回撤': -0.15, ...}, ...}
            或 {'夏普比率': 1.5, '最大回撤': -0.15, ...}（单个策略时）
        save_path : str, 保存路径

        Returns
        -------
        str : 保存的文件路径
        """
        if save_path is None:
            save_path = self._get_save_path('risk_heatmap.png')

        if not risk_metrics:
            fig, ax = plt.subplots(figsize=(10, 6))
            ax.text(0.5, 0.5, '无风险指标数据', ha='center', va='center',
                    fontproperties=FP_REGULAR, fontsize=16, color=COLOR_GRAY)
            fig.savefig(save_path, dpi=150, bbox_inches='tight', facecolor=COLOR_BG)
            plt.close(fig)
            return save_path

        # 判断是单策略还是多策略
        first_value = list(risk_metrics.values())[0]
        if isinstance(first_value, dict):
            # 多策略格式
            strategies = list(risk_metrics.keys())
            metric_names = list(first_value.keys())
            data = np.zeros((len(strategies), len(metric_names)))
            for i, strategy in enumerate(strategies):
                for j, metric in enumerate(metric_names):
                    data[i, j] = risk_metrics[strategy].get(metric, 0)
        else:
            # 单策略格式
            strategies = ['策略']
            metric_names = list(risk_metrics.keys())
            data = np.zeros((1, len(metric_names)))
            for j, metric in enumerate(metric_names):
                data[0, j] = risk_metrics.get(metric, 0)

        fig, ax = plt.subplots(figsize=(max(8, len(metric_names) * 1.5), max(4, len(strategies) * 0.8)))
        fig.patch.set_facecolor(COLOR_BG)

        # 绘制热力图
        im = ax.imshow(data, cmap='RdYlGn', aspect='auto', vmin=None, vmax=None)

        # 标注数值
        for i in range(len(strategies)):
            for j in range(len(metric_names)):
                val = data[i, j]
                text_color = 'white' if abs(val) > (np.nanmax(np.abs(data)) * 0.5) else 'black'
                ax.text(j, i, f'{val:.3f}', ha='center', va='center',
                        fontproperties=FP_REGULAR, fontsize=10,
                        color=text_color, fontweight='bold')

        # 设置轴标签
        ax.set_xticks(range(len(metric_names)))
        ax.set_xticklabels(metric_names, fontsize=10, fontproperties=FP_REGULAR, rotation=30, ha='right')
        ax.set_yticks(range(len(strategies)))
        ax.set_yticklabels(strategies, fontsize=10, fontproperties=FP_REGULAR)

        ax.set_title('风险指标热力图', fontsize=14, fontproperties=FP_BOLD, color=COLOR_DARK)

        # 添加颜色条
        cbar = fig.colorbar(im, ax=ax, shrink=0.8)
        cbar.set_label('数值', fontsize=10, fontproperties=FP_REGULAR)

        fig.tight_layout()
        fig.savefig(save_path, dpi=150, bbox_inches='tight', facecolor=COLOR_BG)
        plt.close(fig)

        return save_path

    @_synchronized_plot
    def plot_monthly_returns_heatmap(self, daily_returns, save_path=None):
        """
        月度收益热力图

        Parameters
        ----------
        daily_returns : pd.Series
            日收益率序列，索引为日期
        save_path : str, 保存路径

        Returns
        -------
        str : 保存的文件路径
        """
        if save_path is None:
            save_path = self._get_save_path('monthly_returns_heatmap.png')

        if daily_returns is None or len(daily_returns) == 0:
            fig, ax = plt.subplots(figsize=(12, 8))
            ax.text(0.5, 0.5, '无收益数据', ha='center', va='center',
                    fontproperties=FP_REGULAR, fontsize=16, color=COLOR_GRAY)
            fig.savefig(save_path, dpi=150, bbox_inches='tight', facecolor=COLOR_BG)
            plt.close(fig)
            return save_path

        # 确保索引为DatetimeIndex
        if not isinstance(daily_returns.index, pd.DatetimeIndex):
            daily_returns.index = pd.to_datetime(daily_returns.index)

        # 计算月度收益率
        monthly_returns = daily_returns.resample('ME').apply(lambda x: (1 + x).prod() - 1)

        # 构建年份-月份矩阵
        monthly_df = monthly_returns.to_frame('return')
        monthly_df['year'] = monthly_df.index.year
        monthly_df['month'] = monthly_df.index.month

        # 透视表
        pivot = monthly_df.pivot_table(values='return', index='year', columns='month', aggfunc='sum')

        # 确保所有月份列
        for m in range(1, 13):
            if m not in pivot.columns:
                pivot[m] = np.nan
        pivot = pivot[sorted(pivot.columns)]

        # 月份标签
        month_labels = ['1月', '2月', '3月', '4月', '5月', '6月',
                        '7月', '8月', '9月', '10月', '11月', '12月']

        fig, ax = plt.subplots(figsize=(14, max(4, len(pivot) * 0.6)))
        fig.patch.set_facecolor(COLOR_BG)

        # 绘制热力图
        im = ax.imshow(pivot.values * 100, cmap='RdYlGn', aspect='auto', vmin=-np.nanmax(np.abs(pivot.values * 100)),
                       vmax=np.nanmax(np.abs(pivot.values * 100)))

        # 标注数值
        for i in range(len(pivot)):
            for j in range(12):
                val = pivot.iloc[i, j]
                if not np.isnan(val):
                    text_color = 'white' if abs(val * 100) > 5 else 'black'
                    ax.text(j, i, f'{val*100:.1f}%', ha='center', va='center',
                            fontproperties=FP_REGULAR, fontsize=9,
                            color=text_color, fontweight='bold')

        ax.set_xticks(range(12))
        ax.set_xticklabels(month_labels, fontsize=10, fontproperties=FP_REGULAR)
        ax.set_yticks(range(len(pivot)))
        ax.set_yticklabels(pivot.index.astype(int), fontsize=10, fontproperties=FP_REGULAR)

        ax.set_title('月度收益率热力图', fontsize=14, fontproperties=FP_BOLD, color=COLOR_DARK)
        ax.set_xlabel('月份', fontsize=11, fontproperties=FP_REGULAR, color=COLOR_DARK)
        ax.set_ylabel('年份', fontsize=11, fontproperties=FP_REGULAR, color=COLOR_DARK)

        # 颜色条
        cbar = fig.colorbar(im, ax=ax, shrink=0.8)
        cbar.set_label('收益率 (%)', fontsize=10, fontproperties=FP_REGULAR)

        fig.tight_layout()
        fig.savefig(save_path, dpi=150, bbox_inches='tight', facecolor=COLOR_BG)
        plt.close(fig)

        return save_path