# ainvim

AI 时代的 Neovim 配置 + 一键安装器，面向大型 C/C++ 代码库（普通工程、平台代码、内核/驱动类代码）。

本文件是给 Claude Code / 其他 agent 的项目上下文：改配置前先读这里和 `docs/decisions.md`。

## 仓库布局

| 路径 | 内容 |
|---|---|
| `nvim-ai/` | **唯一的 Neovim 配置源码**（init.lua、lua/、after/、indent/、tools/、docs/） |
| `install.sh` | 一键安装（在线优先，可离线 bundle） |
| `bin/` | `aivim` / `nvim` 启动器 wrapper（设置 `NVIM_APPNAME=nvim-ai`） |
| `scripts/` | 安装校验、离线打包、GitHub 推送/SSH 代理 |
| `tmux/` | tmux 滚轮透传示例 |
| `vendor/` | 离线依赖（不入库） |

## 唯一事实源（硬性约定）

- 本仓 `~/ainvim` 就是唯一仓库：远端 `github.com/kunlilin2991/ainvim.git`，分支 `main`。
- **不要**再修改 `~/configurations` 或 `~/configurations/nvim-ai`；它们已弃用，只作为历史存档。
- 本机部署软链：`~/.config/nvim-ai` 和 `~/.config/nvim` → `~/ainvim/nvim-ai`。
- 所有配置改动直接改 `nvim-ai/`，提交并推送到 `main`。
- 推送：`cd ~/ainvim && sh scripts/push-github.sh`。直连 GitHub SSH 被网络阻断时，脚本会在存在 `https_proxy` 时通过 `scripts/ssh-proxy.py` 的 CONNECT 隧道推送。
- 提交信息末尾加：
  `AI-assisted: Claude Code`
  `Co-Authored-By: Claude Code <noreply@anthropic.com>`

## AI / agent 约定

- leader `;`，localleader `\`；AI 相关前缀是 `;;`（双 leader）。
- 终端 agent（推荐，默认 claude）：
  - `;;a` 打开/切换 agent 终端
  - `;;s` 把选区/当前行（含代码）打进终端，不提交
  - `;;p` 只发路径+行号
  - `;;q` 关闭
- ACP 面板（agentic.nvim）：`;;A` 开关、`;;P` provider、`;;N` 新会话、`;;r` 恢复、`;;v` 发选区、`;;b` 加文件、`;;g` 加函数、`;;X` 停止、`;;?` 帮助。
- 终端输入模式退出到 Normal：`<C-\><C-n>`。**Esc 不要用于退出**，它发给 claude 用于取消当前工作。
- agent 终端宽度 = `columns / 3`（竖屏也不超 1/3）。
- claude 在 nvim 里用 classic 渲染启动：默认命令是
  `CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN=1 CLAUDE_CODE_DISABLE_MOUSE=1 claude`。
  原因见 `docs/decisions.md`（alternate screen 会丢 scrollback、鼠标接管会让滚轮失效）。
- `;;s` 从 Visual 触发时会先退出 Visual 再聚焦终端，否则终端 buffer 停在 Visual 模式无法输入。
- 覆盖 agent 命令：环境变量 `AIVIM_AGENT_CMD`（覆盖后上述 claude 专用 env 不再注入）。

## 索引 / MCP

- `nvim-ai/tools/aicx.py`（Python 3.8 标准库）按目录识别 `platform-kernel` / `kernel` / `android-platform` / `generic-c`，用 GNU GLOBAL 建合并索引，缓存 `~/.cache/nvim-ai/index`，不写源码树。
- `aicx mcp` 暴露 gtags/rg 只读工具，注册名 `aivim-gtags`（`~/.claude.json`、`~/.codex/config.toml`）。
- 新增工作区先跑 `aicx workspace detect`；必要时用 `.aivim-index.json` 覆盖。

## 安装 / 部署

- 新机器：`cd ~/ainvim && ./install.sh`；离线：`./install.sh --offline-bundle PATH`。
- `install.sh` 会把 `nvim-ai/` `cp -a` 到 `~/.config/nvim-ai`。本机为了实时编辑用的是软链，**在这台机器重跑 install.sh 会把软链替换成副本**，之后改副本不会进仓。

## 验证

```sh
# 配置/键位审计
NVIM_APPNAME=nvim-ai nvim --headless "+luafile ~/ainvim/nvim-ai/scripts/check.lua" +qa

# 启动自检
NVIM_APPNAME=nvim-ai nvim --headless -c 'lua print(vim.fn.stdpath("config"))' +qa

# 索引状态
# :IndexStatus
```

配置版本：`nvim-ai/lua/aivim/index.lua` 里的 `VERSION`；发布元数据见 `MANIFEST.txt` / `SHA256SUMS`。
