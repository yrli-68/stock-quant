[33mcommit 0d938a394df4f53168519b8d51952ab486a88bb7[m[33m ([m[1;36mHEAD[m[33m -> [m[1;32mmain[m[33m)[m
Author: yrli-68 <yrli@smit.com.cn>
Date:   Thu Dec 3 15:55:49 2026 +0800

    V4.0 优化BOLL和MACD1买入信号，停止TREND信号，收益率大幅提升

[33mcommit 999a8ff876073336585717f3b16e2e49e5cc45ea[m[33m ([m[1;31morigin/main[m[33m, [m[1;31morigin/HEAD[m[33m)[m
Author: yrli-68 <yrli@smit.com.cn>
Date:   Fri Nov 27 19:19:12 2026 +0800

    v3.4.0, 实现 BOMA 的“大盘趋势 + 个股趋势”覆盖规则

[33mcommit 02724ce57635cbf3662d303124a15c1cb662d8c6[m
Author: yrli-68 <yrli@smit.com.cn>
Date:   Mon Nov 23 16:21:57 2026 +0800

    v3.2.0- 增加--limit选项
    - 优化boma策略处理，优化输出信息，增加sfilter命令

[33mcommit 417838ea5cd00213fd25a28b96a8511efee39cbc[m
Author: yrli-68 <yrli@smit.com.cn>
Date:   Sun Nov 8 23:48:33 2026 +0800

    - 增加大盘趋势分析，根据大盘趋势进行买卖过滤。
    - 增加--onestock模式下的权益曲线图输出。

[33mcommit 9cc53c17ade8c771dfdb5854bf27fa9c50d7384a[m
Author: yrli-68 <yrli@smit.com.cn>
Date:   Fri Nov 6 16:38:27 2026 +0800

    v2.2.0: 增加score打分功能

[33mcommit 6dd17c805b8803e7eb99ab4598bc57293e98dc71[m
Author: yrli-68 <yrli@smit.com.cn>
Date:   Wed Nov 4 16:47:41 2026 +0800

    v2.1.0补充文件

[33mcommit fb76e2e13e433ef6808781f9fc3331170096a69b[m
Author: yrli-68 <yrli@smit.com.cn>
Date:   Wed Nov 4 16:46:40 2026 +0800

    v2.1.0版本

[33mcommit 6fe643f63ac45b5e148726367b0027f1a4d02f7d[m
Author: yrli-68 <yrli@smit.com.cn>
Date:   Wed Oct 28 17:34:18 2026 +0800

    - 恢复使用数据库，默认先访问数据库，数据缺失再从网络获取，速度提升。
    - 对数据表的内容错误进行修正，完善数据表结构。
    - 增加数据库触发器，自动生成market_breadth数据（宽基指标）。
    - 优化命令选项默认值。

[33mcommit c8fb7b34b86bf4b2c67fbb30e8272e2bfd9919f2[m
Author: yrli-68 <yrli@smit.com.cn>
Date:   Mon Oct 26 14:31:48 2026 +0800

    增加daemon.py守护程序，每天14：30和14：50进行一次分析

[33mcommit 266b093da32d5a569b979900c1a9af6defd84a55[m
Author: yrli-68 <yrli@smit.com.cn>
Date:   Thu Oct 22 15:23:01 2026 +0800

    [ver1.1.1] 1. 增加版本管理；2. 修正年化收益率计算bug；3. 增加 --onestock [N]选项功能

[33mcommit 86cc767330d558580cae8b8637854e30af4b6137[m
Author: yrli-68 <yrli@smit.com.cn>
Date:   Wed Oct 21 16:10:45 2026 +0800

    增加信号条件开关，增加collect命令选项，优化代码

[33mcommit d4edfddff563c35cc378050431e4f2b1b258f207[m
Author: yrli-68 <yrli@smit.com.cn>
Date:   Thu Oct 15 15:25:21 2026 +0800

    补充checkin文件

[33mcommit bd041f775452749da5d3a6e5c8ec1b6736ed33be[m
Author: yrli-68 <yrli@smit.com.cn>
Date:   Thu Oct 15 15:22:34 2026 +0800

    增加ma系列策略，改进backtest功能，优化报告输出

[33mcommit 0060723ffdb292862657b6b3a713ca517c33291a[m
Author: yrli-68 <yrli@smit.com.cn>
Date:   Mon Aug 31 11:06:25 2026 +0800

    增加钉钉消息，增加持有策略对比，增加预热期处理

[33mcommit e407d267f5b9e06ed2c23e44e574c9d481bb6861[m
Author: yrli-68 <yrli@smit.com.cn>
Date:   Wed Aug 26 15:39:57 2026 +0800

    增加综合策略，将质量价值策略曲线归一化处理

[33mcommit 7de8c249820e41ed19ec8873517b2d2621f90950[m
Author: yrli-68 <yrli@smit.com.cn>
Date:   Wed Aug 26 11:06:58 2026 +0800

    增加弱买/弱卖信号，在-g1中实现

[33mcommit 3b70649343fb72e45fed9f1c103078459cf38f29[m
Author: yrli-68 <yrli@smit.com.cn>
Date:   Tue Aug 25 23:11:54 2026 +0800

    增加ema-cross策略，增加-g1选项并优化相关策略信号条件，移除enhance-macd和composite策略

[33mcommit 23d7739e2e8b93907e0cfbfea1a41d2489e8cf2e[m
Author: yrli-68 <yrli@smit.com.cn>
Date:   Sun Aug 23 17:05:25 2026 +0800

    增加第二天买卖点信号预测功能，--forecast激活该功能

[33mcommit 0091ad90591848caf57c5660d7aad9289da022e5[m
Author: yrli-68 <yrli@smit.com.cn>
Date:   Sun Aug 23 00:43:19 2026 +0800

    增加KDJ策略，修复当日实时行情数据加入K线bug，优化scan命令

[33mcommit f9a0530d8c83dbd5031f869c6aba70499c78184e[m
Author: yrli-68 <yrli@smit.com.cn>
Date:   Tue Aug 18 10:03:03 2026 +0800

    优化各个策略，增加增强RSI，增加选项-f

[33mcommit 3bfee745136269d3b532389bbba95ca313d611e4[m
Author: yrli-68 <yrli@smit.com.cn>
Date:   Sat Aug 15 15:41:01 2026 +0800

    增加-db 数据库使用选项；增加-m 买卖行为选项，支持从多股选择最佳策略；输出报告优化，

[33mcommit 7e1e96a349b3966055c17b44f317767aa694c180[m
Author: yrli-68 <yrli@smit.com.cn>
Date:   Fri Aug 14 15:29:22 2026 +0800

    增加Enhance-MACD策略，修正boll图显示问题

[33mcommit f7334aaaf07f579c7c150e781958ff019ded9347[m
Author: yrli-68 <yrli@smit.com.cn>
Date:   Thu Aug 13 22:32:12 2026 +0800

    增加选项 -t：多进程处理

[33mcommit e2023270030f948a1cd5020665593c6d8a2c4f98[m
Author: yrli-68 <yrli@smit.com.cn>
Date:   Thu Aug 13 15:04:29 2026 +0800

    调整综合策略权重，增加-h热点股票选项，完善数据库缓存信息，优化输出报告，取消质量价值融合策略的报告输出和排名

[33mcommit 326c13f0382d0f70461406ff19c69a9d75daa7a7[m
Author: yrli-68 <yrli@smit.com.cn>
Date:   Wed Aug 12 23:27:04 2026 +0800

    输出报告增加策略排名，取消-gr选项，数据库数据不全从网络补齐

[33mcommit 614bbe46a20ca994fe9928ed3691f455e6de24cc[m
Author: yrli-68 <yrli@smit.com.cn>
Date:   Wed Aug 12 15:33:09 2026 +0800

    增加布林带子图显示，优化图表显示，修正复权因子计算方法，增加MySQL缓存，调整输出文件名规则

[33mcommit befa9fafe361c66b642864fbc5036b2fad157117[m
Author: yrli-68 <yrli@smit.com.cn>
Date:   Tue Aug 11 17:23:59 2026 +0800

    优化输出报告，-g 支持多个策略

[33mcommit 819b1506cc1b616299862751edbd1f2e58dc7fa8[m
Author: yrli-68 <yrli@smit.com.cn>
Date:   Mon Aug 10 16:05:49 2026 +0800

    增加 -gr选项，生成策略排名报告

[33mcommit 930e83f64b61177764ba6e18ed04b67844005244[m
Author: yrli-68 <yrli@smit.com.cn>
Date:   Mon Aug 10 10:52:49 2026 +0800

    增加质量策略，增加-sf参数，增加最新价格

[33mcommit a7fb56ef1907da96631574674af758ec83a57e8c[m
Author: yrli-68 <yrli@smit.com.cn>
Date:   Mon Aug 10 06:35:24 2026 +0800

    增加价值策略

[33mcommit d62a47177b4a1ce3a8ae845b1319e94189610aee[m
Author: yrli-68 <yrli@smit.com.cn>
Date:   Sun Aug 9 23:22:42 2026 +0800

    增加2个辅助文档“

[33mcommit 160c008947027c6633480508413af53069fe1c83[m
Author: yrli-68 <yrli@smit.com.cn>
Date:   Sun Aug 9 23:12:49 2026 +0800

    优化代码，ETF独立买卖评价体系

[33mcommit 469b498bfd587cfb5dcf1c3c8f27b213f4c0bcf6[m
Author: yrli-68 <yrli@smit.com.cn>
Date:   Sun Aug 9 12:44:13 2026 +0800

    合并远程更新，解决冲突

[33mcommit 6b588f9d73d6018d92e4f5211782d27d16041d67[m[33m ([m[1;31morigin/master[m[33m)[m
Author: yrli-68 <yrli-68@users.noreply.github.com>
Date:   Sun Aug 9 03:13:16 2026 +0000

    增加复权除权处理

[33mcommit 79551f283653386dad5b9b2490a8adf719c56623[m
Author: yrli-68 <yrli-68@users.noreply.github.com>
Date:   Sat Aug 8 02:37:27 2026 +0000

    股票量化分析软件 v1.0
    
    核心模块:
    - core/: 数据获取、技术指标、回测引擎、风险分析、策略基类
    - strategies/: 均线交叉、MACD、RSI、布林带、动量分层、波动率择时、涨跌比确认、综合策略
    - visualization/: 图表生成
    - main.py: CLI入口
    
    功能:
    - 支持7种策略的量化分析
    - 批量股票扫描与推荐
    - HTML报告生成
    - 指数策略专属优化
