-- ============================================================================
-- 行情快照与复权因子缓存
-- 目的：减少 analyze/scan/backtest 重复访问网络股票列表、名称与复权因子
-- 说明：core/db.py 的 store_* 方法也会惰性创建同名表；本迁移用于显式建表。
-- 执行：mysql -u smit -p stock_quant < data/migrations/20261206_add_instrument_cache.sql
-- ============================================================================

USE stock_quant;

CREATE TABLE IF NOT EXISTS instrument_snapshots (
    code        VARCHAR(10) NOT NULL,
    exchange    VARCHAR(8)  NOT NULL DEFAULT '',
    asset_type  ENUM('stock', 'index', 'etf', 'fund', 'bond')
                NOT NULL DEFAULT 'stock',
    name        VARCHAR(50),
    mktcap      DOUBLE COMMENT '总市值，单位万元',
    pe          DOUBLE,
    price       DOUBLE,
    source      VARCHAR(20) DEFAULT 'network',
    updated_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (code, exchange, asset_type),
    KEY idx_instrument_snapshots_updated (updated_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS adjust_factors (
    code        VARCHAR(10) NOT NULL,
    exchange    VARCHAR(8)  NOT NULL DEFAULT '',
    asset_type  ENUM('stock', 'index', 'etf', 'fund', 'bond')
                NOT NULL DEFAULT 'stock',
    adjust_type VARCHAR(10) NOT NULL DEFAULT 'qfq',
    factor_date DATE NOT NULL,
    adj_factor  DOUBLE NOT NULL,
    source      VARCHAR(20) DEFAULT 'sina',
    created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (code, exchange, asset_type, adjust_type, factor_date),
    KEY idx_adjust_factors_updated (updated_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
