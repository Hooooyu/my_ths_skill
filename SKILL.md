---
name: ths-fuyao
version: 0.0.7
description: 同花顺金融数据综合技能（源：github.com/Hooooyu/my_ths_skill，API Key 不明文存储）。结合官方开放 API 与扶摇增强接口，提供集合竞价分析、早盘/午后关键节点点评、午盘/尾盘收盘点评、每 10 分钟盘中简报，大盘主力资金流（market_flow）、个股资金去向 Top（flow_top）、市场广度（market_breadth，同花顺全A涨跌家数直接字段），以及主力资金、特大单、DDX/DDY、获利盘、平均成本、集中度、重要事件、负面资讯、问财自然语言选股、个股速递事件、涨停强度、连板梯队、沪深港通、交易日历等数据查询。触发词：同花顺数据、集合竞价分析、盘中简报、市场点评、主力资金、超大单、特大单、DDX、DDY、筹码分布、获利盘、平均成本、集中度、问财选股、筹码低位密集、同花顺速递、新增概念、涨停强度、连板梯队、沪深港通、ths-fuyao。
---

# 同花顺金融数据综合技能（ths-fuyao）v0.0.7

本技能只使用同花顺数据源：

- **官方开放 API**：使用同花顺 API Key（`X-api-key`），用于指数行情、涨停统计、热榜、涨停池、集合竞价等。
- **扶摇增强接口**：补充官方 API 没有直接开放的字段，如部分资金/筹码/事件字段、问财选股、速递事件、涨停强度、连板梯队、沪深港通等。

脚本：

- `scripts/market_presets.py`：预设分析功能（集合竞价、关键节点点评、10分钟简报）与官方 REST 取数（`official_get`）。
- `scripts/market_flow.py`：大盘指数主力资金流向/特大单净额（同花顺口径）。
- `scripts/flow_top.py`：全市场个股主力净流入/净流出 Top N（资金去向）。
- `scripts/market_breadth.py`：市场广度（同花顺全A涨跌家数直接字段 + >5%/<-5% 探针补齐）。
- `scripts/ths_fuyao.py`：扶摇增强数据查询、字段搜索、问财选股、速递事件、扶摇业务 GET、MCP。
- `scripts/ths_login.py`：可选；浏览器辅助登录并导出 `specific`/`interval` 所需 Cookie。

均为 Python 标准库实现，直接运行即可。

## 零、源与 API Key（不明文存储）

- **在线源（唯一上游）**：https://github.com/Hooooyu/my_ths_skill ，默认分支 `main`。更新从该仓库拉取对比，不要再用 zip 包作为源。
- **API Key 不明文存储**：脚本不把密钥写入任何文件（旧版 `~/.ths-fuyao/config.json` 明文落盘已停用并移除读取）。取密钥顺序：
  1. Muse Secure Vault（connector `custom.ths-fuyao`，经 surrogate 注入 `X-api-key`，脚本不接触明文）；
  2. 环境变量 `THS_API_KEY`（由使用者通过自己的密钥管理/安全注入方式设置，不要写进仓库、脚本或 shell 历史）。
- **禁止**向用户索要 API Key、禁止让用户在聊天里粘贴密钥、禁止 `setup --api-key <明文>`（该参数已废弃，传入值忽略且不保存）、禁止把密钥写进文件/日志。
- 校验与状态：`python scripts/market_presets.py setup`（只校验不保存）、`python scripts/market_presets.py status`（显示 `api_key_source: secure-vault|env` 与 `api_key_valid`）。

## 一、快速开始

```bash
cd <skill_dir>

# 个股：主力资金流向 + 特大单净额 + 收盘获利 + 平均成本
python scripts/ths_fuyao.py --compact table \
  --ids wc_e18a57bee52135c5bc93ec777fee6940,wc_8278f1fc4a56377fbaebcd672ae017f2,wc_ae213a38ee743df29b9f3738362dcd0f,wc_82778e6e81ca3858be6d2af4c1e5eaf3 \
  --codes 600519,000001

# 全市场排序：沪市按主力资金流向降序 Top 20
python scripts/ths_fuyao.py --compact table \
  --ids wc_e18a57bee52135c5bc93ec777fee6940,wc_4bd8928f9a313aca94d262dfb7be9b79 \
  --markets 17 --sort wc_e18a57bee52135c5bc93ec777fee6940 --size 20

# 问财自然语言选股
python scripts/ths_fuyao.py --compact wencai "筹码低位密集" --num 20

# 个股速递事件（业绩、新增概念、异动解读）
python scripts/ths_fuyao.py --compact events 688815
```

`--compact` 输出单行 JSON，放在子命令前。退出码 0 成功、1 参数/业务错误、2 HTTP 错误。

## 预设功能（market_presets.py）

以下预设均使用已配置的同花顺 API Key；官方 API 未直接提供的指标由扶摇增强接口补充。

### 1. 集合竞价分析

```bash
python scripts/market_presets.py auction
python scripts/market_presets.py auction --date 2026-12-28
```

输出：

- 指数竞价方向
- 短线风向标：数量、平均竞价涨幅、上涨占比、领涨个股与标签
- 竞价机会：机会条数、个股、异动类型、竞价涨幅、竞价金额、评级
- 风向标竞价快照：竞价价、竞价额、未匹配量、量比
- 规则化评价：偏强 / 中性分化 / 偏弱

可用 `--json` 输出结构化结果。

### 2. 关键节点点评与每 10 分钟盘中简报

```bash
# 自动判断当前时点该发什么（推荐给调度器）
python scripts/market_presets.py run-slot
python scripts/market_presets.py run-slot --at "2026-12-28 10:30" --json

# 手动立即生成
python scripts/market_presets.py market --kind key
python scripts/market_presets.py market --kind five
```

`run-slot --json` 返回字段：

- `should_send`：当前是否应发送
- `slot.type`：`key`（关键节点点评）或 `ten_min`（10分钟简报）
- `slot.label`：节点名称
- `slot.suppressed_ten_min`：`true` 表示该时点同时是 10 分钟节点，但已按规则只发关键节点点评
- `data`：本次汇总数据（指数、市场广度、涨停统计、热榜、连板高标等）
- `report`：可直接发送的 Markdown 文本

### 3. 时间表（b 与 c 的互斥规则）

| 类型 | 时间（Asia/Shanghai） | 输出 |
|---|---|---|
| 关键节点 b | 09:45 开盘后15分钟、10:00 开盘后30分钟、10:30 开盘后1小时、11:00 开盘后90分钟、11:30 午盘收盘 | 关键节点点评，不再发10分钟简报 |
| 关键节点 b | 13:15 午后开盘15分钟、13:30 午后开盘30分钟、14:00 午后开盘1小时、14:30 午后开盘90分钟、15:00 尾盘收盘 | 关键节点点评，不再发10分钟简报 |
| 10分钟节点 c | 09:30–11:30、13:00–15:00 内每10分钟（与 b 重合的时点除外） | 盘中10分钟简报 |

- 非交易日、非上述时点：`should_send=false`，不发送。
- 优先判断 b，再判断 c，保证重合时只发 b。
- 查看完整时间表：`python scripts/market_presets.py schedule`。

### 4. 调度与常驻监控

推荐由宿主调度器在每个交易日 09:30–11:30、13:00–15:00 每 10 分钟调用一次：

```bash
python scripts/market_presets.py run-slot --json
```

仅当返回的 `should_send=true` 时，把 `report` 发送给用户。

也可在本机常驻运行：

```bash
python scripts/market_presets.py monitor --once
python scripts/market_presets.py monitor --loop
```

`monitor --loop` 会自动等到下一个 10 分钟边界并输出；每次报告同时追加到 `~/.ths-fuyao/reports/YYYY-MM-DD/briefings.md`。

### 5. 关键节点点评 vs 10分钟简报的内容差异

| 项目 | 关键节点点评（b） | 10分钟简报（c） |
|---|---|---|
| 主要指数（上证/深成/创业板/科创50/沪深300/中证500/中证1000） | 有 | 有 |
| 上涨/下跌/平盘家数 | 有 | 有 |
| 涨停/跌停家数、封板率、炸板数 | 有 | 有 |
| 涨幅>5% / 跌幅>5% 家数 | 有 | 无 |
| 热榜前列 | 有 | 无 |
| 连板高标与涨停原因 | 有 | 无 |
| 市场评价 | 详细 | 简短跟踪 |

## 二、子命令一览

| 命令 | 功能 |
|---|---|
| `search <关键词>` | 搜索字段目录，返回 `data_id`、字段名、单位、时间戳 |
| `table --ids ... --codes ...` | 按 `data_id` 批量取个股数据 |
| `table --ids ... --markets 17 --sort ... --size N` | 对指定市场排序、分页选股 |
| `wencai "<自然语言>" --num N` | 问财自然语言选股 |
| `events <代码>` | 个股速递事件时间线 |
| `get <endpoint> --param k=v` | 涨停强度、连板梯队、个股亮点、交易日历、涨跌停分布、沪深港通、并购重组等 |
| `specific --ids ... --codes ...` | 横截面快照指标（需要 `THS_COOKIE`） |
| `interval --ids ... --codes ... --time-type ...` | 历史序列/分时（需要 `THS_COOKIE`） |
| `catalog` | 查看能力目录与字段索引 |
| `mcp` / `mcp-http` | 可选：以 MCP 服务方式暴露工具 |

## 三、常用命令详解

### 1. `search`：找 `data_id`

```bash
python scripts/ths_fuyao.py --compact search 主力资金
python scripts/ths_fuyao.py --compact search 获利盘
python scripts/ths_fuyao.py --compact search 负面资讯
```

### 2. `table`：dataquery 取数/排序/分页

```bash
# 个股
python scripts/ths_fuyao.py --compact table \
  --ids wc_e18a57bee52135c5bc93ec777fee6940,wc_8278f1fc4a56377fbaebcd672ae017f2,wc_0cf8f7dd11a232cdbdee053abaa4ef01,wc_9b27abb03fe732e986955c94c1e6f2c1,wc_6becc9774e3837ea9ca2c40f98bbb65d,wc_ae213a38ee743df29b9f3738362dcd0f,wc_82778e6e81ca3858be6d2af4c1e5eaf3,wc_6cb257ba83a53d66b9829d93a8bf4d06,wc_2103c90716f6332abb88f9add3f9a581,wc_bfe45be63f613ba3957fa9aa45954428 \
  --codes 600519.SH,000001.SZ

# 全市场排序
python scripts/ths_fuyao.py --compact table \
  --ids wc_e18a57bee52135c5bc93ec777fee6940,wc_4bd8928f9a313aca94d262dfb7be9b79 \
  --markets 17,33,151 --sort wc_e18a57bee52135c5bc93ec777fee6940 --size 20
```

- `--codes` 支持 `600519` / `600519.SH` / `17:600519`。
- `--markets`：`17` 沪市（含科创板 688/689）、`33` 深市、`151` 北交所、`16` 上证指数、`32` 深证指数、`48` 同花顺指数。
- `--sort <data_id>`、`--asc`、`--begin`、`--size` 可选；`total` 为命中总数，`records` 为当前页。
- `meta[]` 给出每个字段的 `status/unit/timestamp`；`status=invalid` 时值为 `null`，不要用 0 替代。

### 3. 核心 `data_id`

| 分组 | 名称 | data_id |
|---|---|---|
| 资金 | 主力资金流向 | `wc_e18a57bee52135c5bc93ec777fee6940` |
| 资金 | 主力资金流向（变体） | `wc_aa276da227203a6a8397fac42695a959` |
| 资金 | 特大单净额 | `wc_8278f1fc4a56377fbaebcd672ae017f2` |
| 资金 | 资金流向 | `wc_9595b076dbc23e7fb9fea67a5c7338ae` |
| 资金 | 资金流向（变体） | `wc_7c92f99fd28438ad823d8a3ace422cb9`、`wc_3061c3b0a7d73071b954d45455404c1f` |
| 资金 | dde大单净量 | `wc_0cf8f7dd11a232cdbdee053abaa4ef01` |
| 资金 | 大单动向(ddx值) | `wc_9b27abb03fe732e986955c94c1e6f2c1` |
| 资金 | 涨跌动因(ddy值) | `wc_6becc9774e3837ea9ca2c40f98bbb65d` |
| 资金 | 陆股通净买入额 | `wc_45800993f428386f896eadb0f07d90a4` |
| 资金 | 被动买入比 | `wc_7b8545125f59353c834a9087d6a77a10` |
| 筹码 | 收盘获利 | `wc_ae213a38ee743df29b9f3738362dcd0f` |
| 筹码 | 获利盘 | `wc_f534c07579e536c3a3e325d6f647ab26` |
| 筹码 | 平均成本 | `wc_82778e6e81ca3858be6d2af4c1e5eaf3` |
| 筹码 | 集中度90 | `wc_6cb257ba83a53d66b9829d93a8bf4d06` |
| 筹码 | 集中度70 | `wc_438c462e998a36e198323e5608812945` |
| 筹码 | 筹码锁定 | `wc_26a6c5968dad3494aa183ff21d820f3a`、`wc_8b72b5b90ecb3a939bcc82b3139e32f0` |
| 筹码 | 技术形态 | `wc_32d7d6a821883870832830e19d32edeb` |
| 事件 | 重要事件名称 | `wc_2103c90716f6332abb88f9add3f9a581` |
| 事件 | 负面资讯标题 | `wc_bfe45be63f613ba3957fa9aa45954428` |
| 事件 | 负面资讯时间 | `wc_104b018db4a9348d916c0ebc70918d13` |
| 事件 | 负面资讯风险类别 | `wc_4262dc7edc0d3b91aaaaf7e876661a67` |
| 事件 | 负面资讯来源 | `wc_1fac1b8f58f03bd885c72da789d2e003` |
| 事件 | 负面资讯重要性 | `wc_ec36e367a0f330518dd39f05a6209ac6` |
| 事件 | 负面资讯链接 | `wc_d4c24a39a0e23e50ad430293f47b086d` |
| 基金/ETF | 基金@基金份额 | `wc_45d84da5ba9032e8a36d2826543e0214` |
| 基金/ETF | 基金@基金份额变化 | `wc_a0c7cc3f64713810a038e960e4d9ad95` |
| 基金/ETF | 基金@基金份额环比增长 | `wc_49c816ec82143e60bf38210888ecb90a`、`wc_2833f966594736f2a479dc373e7bf1a0` |
| 基金/ETF | 基金@单季度申购赎回净额 | `wc_d449c86376c338ca885702225ea087dc` |
| 概念 | 所属概念 | `wc_9043fcc0557934e0ba7381290ecf85ba` |
| 概念 | 指数@同花顺概念指数 | `wc_8150eae6b7cd34a89846479c1795ef44` |
| 概念 | 概念解析 | `wc_d2a2e8bf2a2938a88864b04deeda8222` |
| 概念 | 涨停原因类别 | `wc_cf8e5c5943a63e6fb855bc939a143fbe` |

完整字段见 `references/fields_curated.csv`、`references/fields_discovered.csv`；接口说明见 `references/api_resources.json`。

### 4. `wencai`：问财自然语言选股

```bash
python scripts/ths_fuyao.py --compact wencai "筹码低位密集" --num 20
python scripts/ths_fuyao.py --compact wencai "获利盘大于90%" --num 20
python scripts/ths_fuyao.py --compact wencai "主力资金净流入大于1亿的股票" --num 20
python scripts/ths_fuyao.py --compact wencai "涨停原因类别包含AI" --num 20
```

- 返回 `records[{market,code,thscode}]` 与 `chunks_info[]`。
- `total` 只是本次返回条数，真实命中数看 `chunks_info` 括号内数字。
- 问财可能改写条件（例如“筹码双峰”被解释为“集中度90”排序），要以 `chunks_info` 为准并如实说明口径。

### 5. `events`：个股速递事件

```bash
python scripts/ths_fuyao.py --compact events 600519
python scripts/ths_fuyao.py --compact events 688815
```

返回 `events[{catename,title,content,date,stime,url}]`；可取得业绩预披露、新上市、新增概念、异动解读等。

### 6. `get`：扶摇业务 GET

```bash
python scripts/ths_fuyao.py --compact get limit_strength --param date=20261225 --param "filter=HS,GEM2STAR"
python scripts/ths_fuyao.py --compact get change_table --param strategy=connect_limit_pool --param "filter=HS,GEM2STAR" --param date=20261225 --param field=continue_num,199121 --param orderField=continue_num --param orderType=1
python scripts/ths_fuyao.py --compact get short_term_highlights --param market=17 --param code=600519 --param indexCode=600519.SH
python scripts/ths_fuyao.py --compact get single_stock_analysis --param indexCode=600519.SH --param startTime=20261225 --param endTime=20261225
python scripts/ths_fuyao.py --compact get tradedate --param start_date=20261201 --param end_date=20261231
python scripts/ths_fuyao.py --compact get uplimit_distribution --param date=20261225
python scripts/ths_fuyao.py --compact get hsgt_time_share_minute --param type=north
python scripts/ths_fuyao.py --compact get hsgt_fund_flow_history --param type=south --param page_index=1 --param page_size=5
python scripts/ths_fuyao.py --compact get f10_mergers_acquisitions --param limit=10
```

`get` endpoint：`tradedate`、`limit_strength`、`change_table`、`short_term_highlights`、`single_stock_analysis`、`uplimit_distribution`、`uplimit_query_data`、`uplimit_interval_data`、`hsgt_time_share_minute`、`hsgt_fund_flow_history`、`f10_mergers_acquisitions`。

### 7. `specific` / `interval`：需要 Cookie（可选）

#### 获取 Cookie 的方式

**方式一：浏览器自动登录脚本（推荐）**

```bash
python scripts/ths_login.py
```

- 会打开一个浏览器窗口，在同花顺登录页完成密码/短信/二维码登录；
- 检测到登录 Cookie（`sess_tk`，或 `userid + sessionid`）后自动保存到 `~/.ths-fuyao/cookie.txt`；
- 同时生成 `~/.ths-fuyao/env.ps1` 与 `env.sh`；
- 常用参数：`--timeout 300`、`--channel chrome`、`--proxy http://127.0.0.1:7897`、`--headless`（首次登录建议使用可见窗口）。
- 依赖 Playwright：`pip install playwright`（已有可忽略）。

登录成功后加载 Cookie 文件：

```powershell
# PowerShell
. "$HOME\.ths-fuyao\env.ps1"
# 或
$env:THS_COOKIE_FILE = "$HOME\.ths-fuyao\cookie.txt"
```

```bash
# bash
source ~/.ths-fuyao/env.sh
```

**方式二：已有登录会话参数时直接换 Cookie**

```bash
python scripts/ths_fuyao.py cookie-from-session --userid <UID> --sessionid <SID> --expires "2026-12-31 23:59:59" --save ~/.ths-fuyao/cookie.txt
```

**方式三：手动复制**

在本机正常浏览器登录同花顺后，从开发者工具复制 `*.10jqka.com.cn` 请求的 `Cookie` 整串，写入 `~/.ths-fuyao/cookie.txt`，再设置 `THS_COOKIE_FILE`（或 `THS_COOKIE`）。

> 如果 `ths_login.py` 提示登录页返回 `Nginx forbidden`，通常是当前网络/代理被站点拦截：可尝试 `--proxy`，或使用本机正常浏览器登录后手动复制 Cookie。Cookie 属于敏感凭据，不要提交到仓库或发到聊天里。

#### 使用 Cookie

需要环境变量 `THS_COOKIE` 或 `THS_COOKIE_FILE`（或命令加 `--cookie`）：

```bash
python scripts/ths_fuyao.py --compact specific --ids F10-ind_decription --codes 600519
python scripts/ths_fuyao.py --compact interval --ids lgt_main_money --codes 48:883957 --time-type DAY_1 --offset -60 --source-id hevo-lgt
```

没有 Cookie 时返回 HTTP 401 `cookie sess_tk missing`：如实告知，不要反复重试。其余 `table`、`wencai`、`events`、`get` 命令不需要 Cookie。

### 8. MCP 模式（可选）

- 本地 stdio：`python scripts/ths_fuyao.py mcp`
- 云端远程 MCP：`python scripts/ths_fuyao.py mcp-http --host 127.0.0.1 --port 8765 --token <TOKEN>`，再用隧道暴露 `/mcp`。

## 四、回答规范

1. 带数据时间：同花顺字段用 `meta[].timestamp`；`events` 用每条事件 `date`。
2. 金额换算为万元/亿元，保留 2 位小数；百分比保留 2 位小数。
3. `meta[].status=invalid` 时值为 `null`，不要用 0 替代或编造。
4. 问财结果引用 `chunks_info` 的真实口径；`total` 只是本次返回条数。
5. 上游报错时如实说明，不反复高频重试。
6. 预设点评与简报必须带数据时间；市场评价为规则化汇总（指数方向、涨跌家数、涨停结构、热榜/连板），不构成投资建议。

## 五、依赖与网络

- Python 3.9+，仅标准库。
- 需能访问：`fuyao.aicubes.cn`（官方开放 API，需 `X-api-key`）、`apigate.10jqka.com.cn`、`dataq.10jqka.com.cn`、`dq.10jqka.com.cn`、`eq.10jqka.com.cn`。
- API Key 不明文存储：Muse Secure Vault 或 `THS_API_KEY` 环境变量注入（见上「零、源与 API Key」）。
- `specific` / `interval` 可选配置 Cookie：运行 `python scripts/ths_login.py`（依赖 Playwright），或手动设置 `THS_COOKIE` / `THS_COOKIE_FILE`；其余功能不依赖 Cookie。
- 参考：`references/api_resources.json`、`references/fields_curated.csv`、`references/fields_discovered.csv`、`references/verified_samples.json`。

## 大盘简报组件（market_flow / flow_top / market_breadth）

- `python scripts/market_flow.py --compact`：大盘指数主力资金流向/特大单净额（同花顺口径）。沪市指数用内部代码（上证 `16:1A0001`、科创50 `16:1B0688`），深市 `32:399001`/`32:399006`；沪深300 该字段为 null。两市合计为上证+深成指近似口径。
- `python scripts/flow_top.py --compact --size 5`：全市场个股主力净流入/净流出 Top N，名称与涨跌幅走官方 REST `official_get`（名称带本地缓存 `references/name_cache.json`，不入仓库）。
- 不再使用东方财富数据（v0.0.3 起移除 ashare_official.py）。
- `python scripts/market_breadth.py --compact`：市场广度（直接接口优先）：dataquery 指数@上涨/下跌/平盘家数字段查同花顺全A指数 48:883957（1 次调用，另有指数@涨停/跌停家数）；涨幅>5%/跌幅>5% 无直接字段，用探针法按涨跌幅降序二分定位分界补齐（上次分界缓存于 references/breadth_state.json），合计约 4 次调用。`--probe` 纯探针自统计、`--full` 全量审计、`--wencai` 问财对照。涨停/跌停如需封板口径走官方 REST 涨停统计，不用全A涨停家数（口径不同）。
- 大盘简报组合示例：market_flow（主力/特大单）+ flow_top（资金去向）+ market_breadth（广度）+ 官方 REST 情绪（指数点位/成交额、涨停统计、跌停家数、热股榜）。market_presets 的关键节点 b / 10分钟 c 报告与集合竞价为另一套预设口径，按需选用。


## 简报模板（v0.0.7，10 分钟简报与关键节点共用）

每条简报按以下形态输出，一屏读完；关键节点在各行内加深（资金去向 Top 5、涨跌幅>5% 家数、热榜、连板梯队、全天路径回顾与下一交易日观察）：

```markdown
**A股 {HH:MM}–{HH:MM}（北京时间 {M月D日}）——概率：触发 {x}%、基准 {x}%、偏弱 {x}%**

- **总体评价**：{定性}。{结构强弱、资金态度、赚钱效应、最大风险与积极信号、较上一时点改善/恶化，2–3 句}
- **广度{加速/放缓/转弱}**：上涨 {n} 家、占比 {x}%，斜率约 {±n} 家/分钟
- **指数{续修复/转弱/分化}**：上证 {x}%、创业板 {x}%、中证1000 {x}%（科创50 异动时加；注明距日内高低点与风格价差）
- **封单{明显回升/收缩}**：涨停 {n}、封单 {±x}%，跌停 {n}{尾部收缩/未收缩}；非ST封板率 {x}%（封住/触及）
- **资金**：沪深主力净{流入/流出} {x} 亿、特大单净{…} {x} 亿（本时段增量）；流入增量{转强/转弱}（{板块/个股}），流出{扩张/放缓}（{板块/个股}）
- **量能**：成交 {x} 亿，约 {x} 亿/分钟，全天 pace 约 {x} 万亿（线性外推，仅供参考）

{概率变化句：哪档上调/下调多少个点，由哪个因子驱动。}
```

规则：
- 斜率/增量靠保存上一时点快照做差（广度家数、封单总额、主力/特大单累计净额、累计成交额、指数涨跌幅、涨停/跌停、概率三档）；跨午休注明较午盘，跨日重置。状态文件由调度方维护。
- 简报用 Markdown 格式照参考图版式：标题行加粗，空一行后用无序列表逐条列出（条目标签加粗），概率变化句前空一行。
- 总体评价必须覆盖：定性（强势上行/震荡修复/弱势震荡/弱势下行/分化轮动）、结构（权重 vs 题材、成长 vs 价值、大盘 vs 小盘、科创）、资金态度、赚钱效应、最大风险与积极信号各一个；禁止只复述单个指标，禁止固定套话。
- 情景概率（至收盘）：触发=上涨占比升破50%且斜率为正、主要指数翻红或接近日内高点、封单继续增长的强势延续/尾盘拉升；基准=上涨占比40%–55%、指数横盘、涨停跌停大体均衡的震荡维持；偏弱=上涨占比跌破40%或斜率转负、跌停扩张、特大单持续净流出的弱势延续。
- 概率评分：广度、指数、封单/涨停、跌停尾部、资金、量能六因子各 -2..+2 分（细则见下），总分 S 映射：触发概率 S≤0 时 1%，S=1/2/3/4/5 时 3/6/12/20/32%，S≥6 时 45%；偏弱概率 = clamp(52-6S, 10, 85)；基准 = 100-触发-偏弱（下限 5%）。概率为规则化评分映射，非统计校准概率。
  - 广度：占比 ≥55% +2，50%–55% +1，45%–50% 0，40%–45% -1，<40% -2；斜率 ≥+30 家/分钟上调 1 分，≤-30 下调 1 分（封顶/保底 ±2）。
  - 指数：多数翻红且接近日内高点 +2；多数翻红或修复中 +1；分化 0；多数翻绿 -1；普跌贴近日内低点 -2。
  - 封单/涨停：封单增 ≥10% 且涨停扩张 +2；封单增或涨停扩张 +1；持平 0；封单降或炸板增多 -1；封单降 ≥10% -2。
  - 跌停尾部：跌停 ≤10 且收缩 +2；收缩 +1；持平 0；扩张 -1；跌停 ≥ 涨停且扩张 -2。
  - 资金：主力与特大单时段增量同为净流入 +2；其一净流入 +1；背离或持平 0；其一净流出扩大 -1；同为净流出且扩大 -2。
  - 量能：放量且指数/广度同向上 +2；放量 +1；持平 0；缩量 -1；放量下跌 -2。
- 数据组合：run-slot --json（指数/成交额/涨停统计/热榜/连板）+ market_breadth（全A广度）+ market_flow（指数主力/特大单）+ flow_top（资金去向）；概念板块强弱用 scripts/concept_top.py（885/886 概念指数涨跌幅+主力流向，名称经官方搜索解析）；个股去向按概念/涨停原因聚合交叉验证。口径标注：非ST封板率、广度口径、沪深资金近似口径（上证+深成指）。

## 每日复盘与明日展望（15:00 收盘条附带）

15:00 关键节点在常规简报后追加复盘与展望，Markdown 版式同上（加粗标题、无序列表标签加粗、段落空行）。必须结合资金、板块、人气、量能数据分析，禁止只罗列指数：

```markdown
**A股每日复盘（北京时间 {M月D日}）——概率：触发 {x}%、基准 {x}%、偏弱 {x}%**

- **总体评价**：{定性与全天路径：竞价→上午→午后→尾盘，量价配合判断}
- **指数与结构**：{主要指数涨跌、风格价差（成长/权重、大盘/小盘、科创）、距日内高低点}
- **广度与情绪**：{上涨家数/占比、涨跌幅>5% 家数、涨停/跌停、非ST封板率、连板梯队与晋级率、赚钱效应}
- **资金**：{沪深主力/特大单净额与背离、净流入/流出 Top 个股、涨停股主力出货等异常}
- **强势概念板块**：{concept_top.py 概念涨幅榜 Top 与主力净流入：领涨概念及涨幅、概念上涨家数/总数、近期强势概念（如减速器）今日表现与资金进出、主线持续性判断；结合涨停原因聚合交叉验证}
- **人气**：{热榜前列及热度、人气与资金是否共振、人气集中度}
- **量能**：{全天成交额及沪深京分布、尾盘 pace 与量价配合}

**明日展望（{M月D日}）**

- **基准情景**：{震荡维持的判据：上涨占比区间、跌停收缩、特大单流向}
- **偏弱情景**：{弱势延续的判据：高标竞价、占比、跌停扩张}
- **触发情景**：{强势反包判据：占比升破50%且斜率为正、指数翻红近高点、封单增长，三者齐备}
- **观察清单**：{①竞价风向标与高标溢价 ②人气/主线股承接 ③特大单流向 ④弱势指数止跌 ⑤量能与量价方向}

（规则化评分与数据汇总，不构成投资建议）
```

## 开盘前策略（交易日 09:15，集合竞价前）

每个交易日开盘前发送一条策略，结合外围市场与昨日盘面综合研判；非交易日静默。外围数据取隔夜美股（道指/标普/纳指、费城半导体，扶摇不返回指数记录，用外部来源）、美股风向标个股（scripts/us_watch.py：英伟达/苹果/微软/特斯拉/AMD/博通/Meta/亚马逊/谷歌/美光等隔夜涨跌）、美股期货、恒生指数/恒生科技、富时中国A50期货、美元指数与人民币汇率、原油/黄金，注明数据日期与来源；取不到的项注明缺失，不编造。

```markdown
**A股开盘前策略（北京时间 {M月D日}）——概率：触发 {x}%、基准 {x}%、偏弱 {x}%**

- **外围市场**：{隔夜美股三大指数与半导体、美股风向标个股涨跌（us_watch.py）、美股期货、恒指/恒科、A50期货、美元/人民币、原油黄金，及对A股的传导判断}
- **昨日盘面**：{昨日定性、广度/情绪、资金态度、量能，承接昨日复盘结论}
- **主线与人气**：{昨日强势概念板块（concept_top.py）持续性、近期强势概念资金进出、人气股与高标的今日承接看点}
- **今日策略**：{基准/偏弱/触发三情景判据与应对：竞价看什么、开盘30分钟验证什么、风险触发条件}
- **观察清单**：{①竞价风向标 ②高标溢价 ③外围期货变化 ④量能 pace ⑤特大单方向}

（规则化评分与数据汇总，不构成投资建议）
```
