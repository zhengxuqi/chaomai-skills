# 超迈 Skills

## 拼多多售后分析

在支持 Skill 的本机 Codex 里发送下面这条指令。

```text
请使用 $skill-installer 从 https://github.com/zhengxuqi/chaomai-skills/tree/v1.0.0/pdd-after-sales-analysis 下载并安装拼多多售后分析 Skill，已有版本请先保留。
```

安装后新开一个对话。默认 HTML 报告需要 Python 3.10 或更高版本。完整操作步骤见 [SKILL.md](pdd-after-sales-analysis/SKILL.md)。

### 绑定个人权限

1. 登录超迈 BI 的个人 MCP 连接页，在第 2 步核对授权的接口和店铺。
2. 生成个人令牌，按第 3 步的说明在本机打开配置工具。
3. 点击「复制连接码」，只在 Windows 本机终端的隐藏输入提示处粘贴。不要将连接码或令牌发给 AI 或其他人。

安装不授予数据访问权限。没有授权时请联系 BI 管理员。报告仅供授权人员在本机使用。

### 示例提问

> 帮我分析指定店铺近 30 天的两款拼多多商品。按产品问题和售后进展汇总，生成可离线查看的 HTML 对比报告，标明需要优先核实的反馈和数据缺口。

提问时请补充店铺全名和商品 ID。
