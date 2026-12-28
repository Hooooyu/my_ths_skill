# ths-fuyao v0.0.4

同花顺金融数据综合 Skill：官方开放 API + 扶摇增强接口，内置集合竞价分析、早盘/午后关键节点点评、午盘/尾盘收盘点评、每 5 分钟盘中简报。

## 首次使用

```bash
python scripts/market_presets.py setup --api-key <同花顺 API Key>
python scripts/market_presets.py status
```

API Key 保存在 `~/.ths-fuyao/config.json`（或使用环境变量 `THS_API_KEY`），不会写入本仓库。

## 预设功能

```bash
python scripts/market_presets.py auction
python scripts/market_presets.py run-slot --json
python scripts/market_presets.py market --kind key
python scripts/market_presets.py monitor --loop
python scripts/market_presets.py schedule
```

- 关键节点 b：09:45、10:00、10:30、11:00、11:30、13:15、13:30、14:00、14:30、15:00
- 5 分钟简报 c：09:30–11:30、13:00–15:00 每 5 分钟；与 b 重合时只发 b

## 数据查询

```bash
python scripts/ths_fuyao.py --compact search 主力资金
python scripts/ths_fuyao.py --compact table --ids wc_e18a57bee52135c5bc93ec777fee6940,wc_8278f1fc4a56377fbaebcd672ae017f2 --codes 600519,000001
python scripts/ths_fuyao.py --compact wencai "筹码低位密集" --num 20
python scripts/ths_fuyao.py --compact events 688815
```

## 目录

```text
SKILL.md                  技能完整说明与调用规范
scripts/market_presets.py API Key 配置 + 预设点评/简报
scripts/ths_fuyao.py      扶摇增强数据查询
references/               接口索引与字段清单
```

详细说明见 [SKILL.md](SKILL.md)。
