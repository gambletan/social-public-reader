# Social Public Reader

免登录读公开帖的 AI agent 技能：小红书 / B站 / YouTube / X / 抖音（官方分享页）/ 微信公众号能读，TikTok / Reddit 只靠搜索摘要，微信朋友圈 / 视频号不行。

- 不登录、不复用 Cookie、不用 API Key、不付费、不绕风控；抖音不去水印、不铸 ttwid、不伪造签名
- 纯 Python 标准库脚本，零安装：`python3 bin/read_public.py "<url>"`
- 技能说明见 [SKILL.md](SKILL.md)，平台能力均经实测（2026-12-30，抖音/微信 2026-12-31 补测）

思路借鉴 Agent-Reach（MIT）；代码自写，不含其登录 machinery。

MIT License，所有人免费可用。
