# ths-fuyao v0.0.7

同花顺金融数据综合 Skill：官方开放 API + 扶摇增强接口，内置集合竞价分析、关键节点点评、每 10 分钟盘中简报，以及大盘主力资金流、个股资金去向 Top、市场广度（同花顺全A涨跌家数）。

## 首次使用（API Key 不明文存储）

密钥不写入任何文件。二选一：

1. Muse Secure Vault 安全连接（connector `custom.ths-fuyao`），脚本经 surrogate 注入， 不接触明文；
2. 由密钥管理工具注入环境变量 `THS_API_KEY`（不要写进仓库、脚本或 shell 历史）。

```bash
python scripts/market_presets.py setup    # 只校验，不保存
python scripts/market_presets.py status
```

旧版 `setup --api-key <明文>` 与 `~/.ths-fuyao/config.json` 明文落盘已停用；`--api-key` 参数传入值会被忽略。

## 预设功能

```bash
python scripts/market_presets.py auction
python scripts/market_presets.py run-slot --json
python scripts/market_presets.py market --kind key
python scripts/market_presets.py monitor --loop
python scripts/market_presets.py schedule
```

- 关键节点 b：09:45、10:00、10:30、11:00、11:30、13:15、13:30、14:00、14:30、15:00
- 10 分钟简报 c：09:30–11:30、13:00–15:00 每 10 分钟；与 b 重合时只发 b

## 大盘简报组件

```bash
python scripts/market_flow.py --compact      # 大盘指数主力资金流向/特大单净额
python scripts/flow_top.py --compact --size 5  # 个股主力净流入/净流出 Top 5
python scripts/market_breadth.py --compact   # 市场广度：全A涨跌家数 + >5%/<-5%
```

## 数据查询

```bash
python scripts/ths_fuyao.py --compact search 主力资金
python scripts/ths_fuyao.py --compact table --ids wc_e18a57bee52135c5bc93ec777fee6940,wc_8278f1fc4a56377fbaebcd672ae017f2 --codes 600519,000001
python scripts/ths_fuyao.py --compact wencai "筹码低位密集" --num 20
python scripts/ths_fuyao.py --compact events 688815
```

## Cookie 登录（可选，仅 specific / interval 需要）

```bash
python scripts/ths_login.py           # 打开浏览器登录同花顺，自动保存 ~/.ths-fuyao/cookie.txt
. "$HOME/.ths-fuyao/env.ps1"          # PowerShell 加载 THS_COOKIE_FILE
```

- 也支持 `python scripts/ths_fuyao.py cookie-from-session --userid ... --sessionid ... --expires ... --save ...`，或手动复制 Cookie。
- 其它数据查询与预设点评不依赖 Cookie；API Key 依然按“不明文存储”方式注入。
- `ths_login.py` 依赖 Playwright；Cookie 属于敏感凭据，不要提交到仓库。

## 目录

```text
SKILL.md                  技能完整说明与调用规范
scripts/market_presets.py API Key 校验（不明文存储）+ 预设点评/简报 + 官方 REST
scripts/ths_fuyao.py      扶摇增强数据查询
scripts/market_flow.py    大盘主力资金流
scripts/flow_top.py       个股资金去向 Top N
scripts/market_breadth.py 市场广度
scripts/ths_login.py      浏览器登录获取 Cookie（可选）
references/               接口索引与字段清单
```

详细说明见 [SKILL.md](SKILL.md)。
