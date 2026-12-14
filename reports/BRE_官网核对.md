# BRE · 官网逐字段核对报告

- 基金：帕莎（BRE）
- 数据来源：TEFAS 官方 JSON API（官网页面：https://www.tefas.gov.tr/fund-detail/BRE）
- 管理公司官网（资产配置补充）：https://www.atlasportfoy.com/fondetay/bre-birinci-gayrimenkul-yatirim-fonu
- 核对执行时间（北京时间 UTC+8）：2026-12-03 10:30:31
- 官网数据日期：2026-12-02
- 数据库最新快照数据日期：2026-12-02
- 数据库最新快照来源 / 类型：TEFAS / auto

## 1. 十项字段核对

| 字段 | 官网实际数据 | 系统数据库数据 | 是否一致 | 数据日期 |
|---|---|---|---|---|
| 最新净值 | 2.072397 TL / 每份单位净值 | 2.072397 TL / 每份单位净值 | 一致 | 2026-12-02 |
| 基金规模 | 1,549,976,776.03 TL | 1,549,976,776.03 TL | 一致 | 2026-12-02 |
| 基金份额 | 747,915,008 份（原文 747915008） | 747,915,008 份 | 一致 | 2026-12-02 |
| 投资者人数 | 66 人 | 66 人 | 一致 | 2026-12-02 |
| 日收益率 | -0.0015 % | -0.0015 % | 一致 | 2026-12-02 |
| 月收益率 | 0.2091 %（原文 0.002091） | 0.2091 % | 一致 | 2026-12-02 |
| YTD | 62.3419 %（原文 0.623419） | 62.3419 % | 一致 | 2026-12-02 |
| 近一年收益率 | 61.8322 %（原文 0.618322） | 61.8322 % | 一致 | 2026-12-02 |
| 资产配置 | 房地产投资 · Gayrimenkul Yatırımları 99.56%、定期存款（里拉） · Mevduat (TL) 0.19%、投资基金份额 · Yatırım Fonları Katılma Payları 0.25% | 房地产投资 · Gayrimenkul Yatırımları 99.56%、定期存款（里拉） · Mevduat (TL) 0.19%、投资基金份额 · Yatırım Fonları Katılma Payları 0.25% | 一致 | 2026-12-02 |

## 2. 历史单位净值核对

| 历史单位净值走势图 | 官网 | 系统数据库 |
|---|---|---|
| 数据点数量 | 252 | 252（另有 0 条不同口径记录保留供审计，不参与绘图） |
| 最早日期 | 2025-12-02 | 2025-12-02 |
| 最新日期 | 2026-12-02 | 2026-12-02 |
| 最新净值 (TL) | 2.072397 | 2.072397 |
| 官网有、数据库缺失的日期 | — | 0 个 |
| 数据库保留、官网当前未展示的更早日期 | — | 0 个（append-only 历史，不删除） |
| 异常重复记录 | — | 0 个 |
| 非正值净值 | — | 0 个 |
| 插值 / 模拟点 | 0 | 0 |
| 底层数据来源 | https://www.tefas.gov.tr/api/funds/fonFiyatBilgiGetir | nav_history.source / origin / caliber |


## 3. 逐字段溯源明细（本次实际采集）

| 字段 | 原始数据来源 | 原始数据值 | 数据日期 | 实际采集时间（北京） | 单位 | 数据口径 |
|---|---|---|---|---|---|---|
| 最新净值 | https://www.tefas.gov.tr/api/funds/fonBilgiGetir | 2.072397 | 2026-12-02 | 2026-12-03 10:30:22 | TL / 每份单位净值 | TEFAS fonBilgiGetir.sonFiyat；每份单位净值 |
| 基金规模 | https://www.tefas.gov.tr/api/funds/fonBilgiGetir | 1549976776.03 | 2026-12-02 | 2026-12-03 10:30:22 | TL | TEFAS fonBilgiGetir.portBuyukluk；基金总资产规模 |
| 基金份额 | https://www.tefas.gov.tr/api/funds/fonBilgiGetir | 747915008 | 2026-12-02 | 2026-12-03 10:30:22 | 份 | TEFAS fonBilgiGetir.payAdet；流通份额 |
| 投资者人数 | https://www.tefas.gov.tr/api/funds/fonBilgiGetir | 66 | 2026-12-02 | 2026-12-03 10:30:22 | 人 | TEFAS fonBilgiGetir.yatirimciSayi；投资者人数 |
| 日收益率 | https://www.tefas.gov.tr/api/funds/fonBilgiGetir | -0.0015 | 2026-12-02 | 2026-12-03 10:30:22 | % | TEFAS fonBilgiGetir.gunlukGetiri；日收益率（数值为百分比） |
| 月收益率 | https://www.tefas.gov.tr/api/funds/fonProfilDtyGetir | 0.002091 | 2026-12-02 | 2026-12-03 10:30:24 | % | TEFAS fonProfilDtyGetir.periyod=1；fonTurGetiri（小数）×100 转为百分比 |
| YTD | https://www.tefas.gov.tr/api/funds/fonProfilDtyGetir | 0.623419 | 2026-12-02 | 2026-12-03 10:30:27 | % | TEFAS fonProfilDtyGetir.periyod=0；fonTurGetiri（小数）×100 转为百分比 |
| 近一年收益率 | https://www.tefas.gov.tr/api/funds/fonProfilDtyGetir | 0.618322 | 2026-12-02 | 2026-12-03 10:30:29 | % | TEFAS fonProfilDtyGetir.periyod=12；fonTurGetiri（小数）×100 转为百分比 |
| 资产配置 | https://www.tefas.gov.tr/api/funds/dagilimSiraliGetirT | TEFAS 官方资产配置（fonTipi=GYF，配置日 2026-12-02）；gyy=99.56%、vmtl=0.19%、yyf=0.25% | 2026-12-02 | 2026-12-03 10:30:31 | % | TEFAS dagilimSiraliGetirT；官方资产类别占比（百分比），按官网原始类别名称展示 |
| 历史单位净值走势图 | https://www.tefas.gov.tr/api/funds/fonFiyatBilgiGetir | 252 个真实净值日 | 2026-12-02 | 2026-12-03 10:30:22 | TL / 每份单位净值 | TEFAS fonFiyatBilgiGetir；官网真实历史单位净值序列，fiyat<=0 的占位点已剔除 |

## 4. 结论

- 官网与数据库逐项核对：8/8 项数值一致或同样未披露。
- 资产配置：一致。
- 历史净值：官网 官网接口返回 252 个真实单位净值点；数据库 252 个单位净值点；缺失 0 个官网日期、重复 0 个。
- 所有系统时间为北京时间 UTC+8；数据库时间戳以 UTC ISO 存储。
