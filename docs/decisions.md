# 决策记录

记录 ainvim 的关键决策、根因和验证方式，供后续 agent/人快速接手。

## 2026-12-04 仓库合并：ainvim 成为唯一事实源

**背景**：磁盘上同时存在三份配置来源：

- `~/configurations/nvim-ai`：本机实际在用的配置，但它是独立 `git init` 的仓（根目录布局、分支 `master`），origin 也指向 ainvim，历史与远端 `main` 无共同祖先，直接 push 只会产生结构冲突的分支。
- `~/tmp/ainvim`：`ainvim.git` 的 clone，分支 `main`；仓库本身是“配置 + 一键安装器”（配置在 `nvim-ai/` 子目录）。
- `~/configurations`：另一个仓（bashrc/tmux/旧版 nvim 配置），`.gitignore` 里忽略了 `nvim-ai/`。

**决策**：完全以远端 ainvim 为准，保留其发布结构（`install.sh` + `nvim-ai/` 子目录），本机在用配置同步进 `nvim-ai/`；`~/configurations*` 不再承载 nvim 配置。

**动作**：

- fetch 远端到 `368e07c`，比对后实际只缺 `nvim-ai/lua/aivim/agent_term.lua` 的修复；README/options 以远端为准（更新且与安装器一致）。
- 提交 `af88034`（agent 终端三项修复）。
- 本机软链改为 `~/.config/nvim-ai`、`~/.config/nvim` → `~/ainvim/nvim-ai`。
- 之后把 checkout 从 `~/tmp/ainvim` 迁到 `~/ainvim`，文档路径同步更新（`c7fc065`）。

## 2026-12-04 agent 终端宽度：最多 1/3

**问题**：竖屏下 agent 右侧窗口过宽。原逻辑 `max(60, columns * 0.42)` 在列数少时仍强制 60 列。

**决策**：宽度改为 `math.max(1, math.floor(vim.o.columns / 3))`；`opts.width` 显式传入时仍优先。水平分割高度（`lines * 0.4`）未改。

## 2026-12-04 claude 在 nvim 中无法滚动历史

**现象**：鼠标点回 agent 窗口后滚轮无效，`j` 也翻不到历史。

**根因**（对 claude 2.1.335 抓 pty 字节验证）：

- claude 主界面会进入 alternate screen（`\e[?1049h`），内容由 TUI 自己维护；nvim 终端在 alt screen 下不产生 scrollback（实测 buffer 只有当前一屏，`line("$")==39`），所以没有历史可滚。
- 同时开启鼠标上报（`?1000h/?1002h/?1003h/?1006h`），nvim 把滚轮转发给 claude，而该 TUI 不处理 → 完全无反应。

**决策**：在 agent 终端里启动 claude 时注入

```sh
CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN=1 CLAUDE_CODE_DISABLE_MOUSE=1
```

强制 classic 内联渲染并让鼠标回到 nvim。

**验证**：

- 同一 pty 抓包：加 env 后不再出现 `?1049h` / `?1000h`。
- 用持续重绘（模拟 TUI 状态栏）的 mock agent 在真实配置中测试：`;;a` 打开 → 点回代码 → 点回终端 → 滚轮 up，topline 正常上翻，重绘不会把视图拉回底部。
- 注意：claude 启动自动更新若改变行为，需重新抓包确认。

## 2026-12-04 `;;s` 从 Visual 发送后无法输入

**现象**：visual 选几行按 `;;s`，焦点跳到 agent 终端，但打字无效。

**根因**：映射在 Visual 模式触发；Lua 回调切窗口后 nvim 的全局 `State` 仍是 Visual，`startinsert` 被忽略。终端 buffer 处于 `V` 模式，按键被当成 visual 命令（实测 agent 收不到任何字节，光标乱跳）。

**决策**：在 `agent_term.M.send_text()` 里、切换到终端窗口之前，若 `mode()` 为 `v/V/\22` 则 `normal! <Esc>` 退出 Visual。文本在 `compose()` 阶段已按选区生成，先退出不影响发送内容。

**验证**（pty + mock agent）：修复前 `mode(1)=="V"`、输入丢失；修复后 `mode(1)=="t"`，粘贴内容和后续键入均到达 agent。

## 推送方式

- GitHub 直连 SSH（22/443）在此网络被阻断；HTTPS 可达但无凭据。
- 统一用 `scripts/push-github.sh`：先试直连 SSH，失败且存在 `https_proxy`/`HTTPS_PROXY` 时，用 `scripts/ssh-proxy.py` 通过代理 CONNECT 隧道推送。
- 分支固定 `main`。

## 终端输入模式

- 退出输入（Terminal-Job → Terminal-Normal）：`<C-\><C-n>`。
- Esc 保留给 agent（claude 用于取消当前工作），不要映射为退出。
- 关闭终端：`;;q` 或终端内 `<C-q>`。
