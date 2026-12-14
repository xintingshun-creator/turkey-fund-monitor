# RAA · 官网逐字段核对报告

- 基金：Rota RAA（RAA）
- 数据来源：TEFAS 官方 JSON API（官网页面：https://www.tefas.gov.tr/fund-detail/RAA）
- 管理公司官网（资产配置补充）：https://www.rotaportfoy.com.tr/en/fund-world/real-estate-investment-funds/raa/
- 核对执行时间（北京时间 UTC+8）：2026-12-03 10:29:38
- 官网数据日期：2026-12-02
- 数据库最新快照数据日期：2026-12-02
- 数据库最新快照来源 / 类型：TEFAS / auto

## 1. 十项字段核对

| 字段 | 官网实际数据 | 系统数据库数据 | 是否一致 | 数据日期 |
|---|---|---|---|---|
| 最新净值 | 36.730905 TL / 每份单位净值 | 36.730905 TL / 每份单位净值 | 一致 | 2026-12-02 |
| 基金规模 | 1,222,075,100.79 TL | 1,222,075,100.79 TL | 一致 | 2026-12-02 |
| 基金份额 | 33,271,032 份（原文 33271032） | 33,271,032 份 | 一致 | 2026-12-02 |
| 投资者人数 | 63 人 | 63 人 | 一致 | 2026-12-02 |
| 日收益率 | 0.0492 % | 0.0492 % | 一致 | 2026-12-02 |
| 月收益率 | 1.4782 %（原文 0.014782） | 1.4782 % | 一致 | 2026-12-02 |
| YTD | 24.5579 %（原文 0.245579） | 24.5579 % | 一致 | 2026-12-02 |
| 近一年收益率 | 27.9885 %（原文 0.279885） | 27.9885 % | 一致 | 2026-12-02 |
| 资产配置 | 房地产投资 · Gayrimenkul Yatırımları 38.98%、私营部门租赁凭证 · Özel Sektör Kira Sertifikaları 43.7%、投资基金份额 · Yatırım Fonları Katılma Payları 17.32% | 房地产投资 · Gayrimenkul Yatırımları 38.98%、私营部门租赁凭证 · Özel Sektör Kira Sertifikaları 43.7%、投资基金份额 · Yatırım Fonları Katılma Payları 17.32% | 一致 | 2026-12-02 |

## 2. 历史单位净值核对

| 历史单位净值走势图 | 官网 | 系统数据库 |
|---|---|---|
| 数据点数量 | 252 | 252（另有 0 条不同口径记录保留供审计，不参与绘图） |
| 最早日期 | 2025-12-02 | 2025-12-02 |
| 最新日期 | 2026-12-02 | 2026-12-02 |
| 最新净值 (TL) | 36.730905 | 36.730905 |
| 官网有、数据库缺失的日期 | — | 0 个 |
| 数据库保留、官网当前未展示的更早日期 | — | 0 个（append-only 历史，不删除） |
| 异常重复记录 | — | 0 个 |
| 非正值净值 | — | 0 个 |
| 插值 / 模拟点 | 0 | 0 |
| 底层数据来源 | https://www.tefas.gov.tr/api/funds/fonFiyatBilgiGetir | nav_history.source / origin / caliber |


## 3. 逐字段溯源明细（本次实际采集）

| 字段 | 原始数据来源 | 原始数据值 | 数据日期 | 实际采集时间（北京） | 单位 | 数据口径 |
|---|---|---|---|---|---|---|
| 最新净值 | https://www.tefas.gov.tr/api/funds/fonBilgiGetir | 36.730905 | 2026-12-02 | 2026-12-03 10:29:29 | TL / 每份单位净值 | TEFAS fonBilgiGetir.sonFiyat；每份单位净值 |
| 基金规模 | https://www.tefas.gov.tr/api/funds/fonBilgiGetir | 1222075100.79 | 2026-12-02 | 2026-12-03 10:29:29 | TL | TEFAS fonBilgiGetir.portBuyukluk；基金总资产规模 |
| 基金份额 | https://www.tefas.gov.tr/api/funds/fonBilgiGetir | 33271032 | 2026-12-02 | 2026-12-03 10:29:29 | 份 | TEFAS fonBilgiGetir.payAdet；流通份额 |
| 投资者人数 | https://www.tefas.gov.tr/api/funds/fonBilgiGetir | 63 | 2026-12-02 | 2026-12-03 10:29:29 | 人 | TEFAS fonBilgiGetir.yatirimciSayi；投资者人数 |
| 日收益率 | https://www.tefas.gov.tr/api/funds/fonBilgiGetir | 0.0492 | 2026-12-02 | 2026-12-03 10:29:29 | % | TEFAS fonBilgiGetir.gunlukGetiri；日收益率（数值为百分比） |
| 月收益率 | https://www.tefas.gov.tr/api/funds/fonProfilDtyGetir | 0.014782 | 2026-12-02 | 2026-12-03 10:29:31 | % | TEFAS fonProfilDtyGetir.periyod=1；fonTurGetiri（小数）×100 转为百分比 |
| YTD | https://www.tefas.gov.tr/api/funds/fonProfilDtyGetir | 0.245579 | 2026-12-02 | 2026-12-03 10:29:33 | % | TEFAS fonProfilDtyGetir.periyod=0；fonTurGetiri（小数）×100 转为百分比 |
| 近一年收益率 | https://www.tefas.gov.tr/api/funds/fonProfilDtyGetir | 0.279885 | 2026-12-02 | 2026-12-03 10:29:36 | % | TEFAS fonProfilDtyGetir.periyod=12；fonTurGetiri（小数）×100 转为百分比 |
| 资产配置 | https://www.tefas.gov.tr/api/funds/dagilimSiraliGetirT | TEFAS 官方资产配置（fonTipi=GYF，配置日 2026-12-02）；gyy=38.98%、osks=43.7%、yyf=17.32% | 2026-12-02 | 2026-12-03 10:29:38 | % | TEFAS dagilimSiraliGetirT；官方资产类别占比（百分比），按官网原始类别名称展示 |
| 历史单位净值走势图 | https://www.tefas.gov.tr/api/funds/fonFiyatBilgiGetir | 252 个真实净值日 | 2026-12-02 | 2026-12-03 10:29:29 | TL / 每份单位净值 | TEFAS fonFiyatBilgiGetir；官网真实历史单位净值序列，fiyat<=0 的占位点已剔除 |

## 4. 结论

- 官网与数据库逐项核对：8/8 项数值一致或同样未披露。
- 资产配置：一致。
- 历史净值：官网 官网接口返回 252 个真实单位净值点；数据库 252 个单位净值点；缺失 0 个官网日期、重复 0 个。
- 所有系统时间为北京时间 UTC+8；数据库时间戳以 UTC ISO 存储。
