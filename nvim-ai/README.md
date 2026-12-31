# nvim-ai

基于 LazyVim 插件框架、但**按键/缩进/行为完全独立**的 Neovim 配置，面向大型 C/C++ 代码库。

- 保留 `~/.vimrc` 的高频键位。
- GNU GLOBAL 索引：定义 / 引用 / 符号 / 文本 / callers / callees。
- `agentic.nvim` ACP 多智能体 + `aicx mcp` 代码检索工具。
- 在线优先、断网回退离线包。

## 部署

```sh
# 配置源
<repo>/nvim-ai
# 部署位置(NVIM_APPNAME=nvim-ai)
~/.config/nvim-ai
# 启动器
~/.local/bin/nvim (aivim 兼容)
```

日常用 `nvim` 启动（wrapper 设置 `NVIM_APPNAME=nvim-ai`）；旧的 `~/.config/nvim` / LazyVim 配置完全不动。

## 设计原则

- 不继承 LazyVim 的按键、缩进、插件默认行为；所有冲突项显式覆盖。
- leader `;`，localleader `\`。
- C/C++/Makefile 强制 8 宽 tab、`noexpandtab`。
- 无 LSP 诊断；高亮靠 treesitter，导航靠 GLOBAL。
- 不自动格式化。
- 顶部 bufferline 只显示“序号 + 文件名”。
- `mouse=a`，AI chat / quickfix / help 可用滚轮。
- `<C-\>` 智能定义：1 个直接跳，多个列表。

## 目录结构

```
init.lua
lua/config/{lazy,options,keymaps,autocmds}.lua
lua/aivim/{workspace,index,blink}.lua
lua/plugins/{lazyvim,colorscheme,treesitter,editor,legacy,completion,lsp,ai,bufferline}.lua
tools/aicx.py            # 索引器 + MCP server
scripts/check.lua        # 按键/选项审计
KEYMAPS.md
docs/mcp.md
```

## 索引

### 自动识别

打开文件时，索引器沿路径向上查找工程根，自动选择 profile。

- `generic-c` 用于普通 C/C++ 工程。
- `android-platform` 用于 Android 平台代码。
- `kernel` 用于独立的 Linux 内核源码树。
- `platform-kernel` 将平台的公共内核和识别到的外部内核模块放入同一份索引。

命令行的 `--profile` 和项目配置的 `profile` 只接受上面四个名称。切换 profile 会使用独立的缓存。升级后若编辑器还在使用旧名称，请重启 Neovim，并检查项目配置中的 `profile`。

首次打开已有源码文件时，Neovim 会在后台建库。完整构建先写临时目录，成功后一起替换数据库、`files.list` 和 `meta.json`。

打开或切换源码文件、终端重新获得焦点、光标停留时，Neovim 会检查当前文件的磁盘修改时间。文件比上次扫描开始时间新、清单丢失或距上次成功建库或更新超过 7 天，都会触发后台增量更新。保存文件也会触发更新。同一索引在两秒内收到的请求会合并，扫描期间的新写入会再触发一轮。

事件只检查当前文件。若外部工具修改了其他文件，可以切换过去或执行 `:IndexUpdate`。索引读取已落盘的内容，未保存的编辑不会进入索引。

### 自定义项目范围

在工程根目录创建 `.aivim-index.json`。默认的内核模块发现依据目录结构和 `Kbuild` 等标记。特殊的目录布局和排除项可以写在各工程自己的配置里。下面的例子只扫描两个源码目录。

```json
{
  "profile": "generic-c",
  "arch": "all",
  "include": ["src", "include"],
  "skip_dirs": ["archive", "fixtures"],
  "exclude": ["src/legacy/*", "*.generated.h"],
  "extensions": [".c", ".h", ".cc", ".cpp", ".hpp"]
}
```

各字段均可省略。`include` 指定文件或目录，填写后会替代默认扫描范围。`skip_dirs` 按目录名跳过整棵子树，`exclude` 用 glob 匹配相对工程根目录的文件路径。`extensions` 指定带点的文件扩展名。只想排除几个目录时，单独配置 `skip_dirs` 即可。

修改配置后执行 `:IndexBuild`。定义查找未命中时的文本兜底和普通文本搜索共用索引文件清单。旧缓存缺少清单时会尝试从 `GPATH` 读取，当前文件尚未入库时会重新应用项目的选取规则。

### 命令

```vim
:IndexBuild [path]      " 自动识别并建/重建
:IndexUpdate            " 立即增量
:IndexStatus            " 查看 root/profile/arch/文件数/库大小/时间
:IndexCancel            " 取消当前建库
:IndexClean [--all]     " 清理缓存
```

CLI：

```sh
python3 ~/.config/nvim-ai/tools/aicx.py workspace detect --json <path>
python3 ~/.config/nvim-ai/tools/aicx.py index build <path> --json
python3 ~/.config/nvim-ai/tools/aicx.py index update <path> --json
python3 ~/.config/nvim-ai/tools/aicx.py index status <path> --json
python3 ~/.config/nvim-ai/tools/aicx.py index files <path>
python3 ~/.config/nvim-ai/tools/aicx.py query refs <symbol> --path <file>
```

索引缓存：`~/.cache/nvim-ai/index`，不写源码树。保存后后台增量；新增/删除文件重建文件列表。

示例规模：大型工程 60k 文件约 50s / 1.8GB，增量约 5s；中型 30k 约 30s / 400MB。quickfix 单次最多 5000 条。

## AI 智能体

默认 provider 是 Claude Code，已安装：

- `claude-agent-acp`
- `@agentclientprotocol/codex-acp`
- 可选：`gemini`、`opencode-ai`

`agentic.nvim` 复用 CLI 已有登录/环境变量，不在配置里保存 API key。

### 终端 agent 键位（推荐）

| 键 | 作用 |
|---|---|
| `;;a` | 打开/切换 agent 终端（默认 Claude） |
| `;;s` | 发送选区或当前行（含代码，不提交） |
| `;;p` | 只发路径+行号 |
| `;;q` | 关闭 agent 终端 |

### ACP 面板键位（agentic.nvim）

| 键 | 作用 |
|---|---|
| `;;A` | 打开/关闭 Agentic 面板 |
| `;;P` | 选择 provider |
| `;;N` / `;;r` | 新会话 / 恢复会话 |
| `;;v` | 发送可视选区 |
| `;;b` / `;;g` | 当前文件 / 当前函数加入上下文 |
| `;;X` | 停止生成 |
| `;;?` | AI 键位帮助 |

面板内：`\s` 切 provider，`\m` 切 model，`\l` 会话列表，`]c`/`[c` 跳 diff。

Agent 的 cwd 使用工作区根，不是当前文件所在子目录。

## MCP（AI 读代码）

`aicx mcp` 是本地 stdio MCP server，工具：

- `workspace_info`
- `find_definition` / `find_references` / `find_symbol`
- `search_text` / `list_files`
- `read_file` / `git_diff`

注册示例：

```sh
claude mcp list
# aivim-gtags: python3 .../tools/aicx.py mcp - ✔ Connected

codex mcp list
# aivim-gtags ... enabled
```

详见 `docs/mcp.md`。

## 与 vimrc / 旧 LazyVim 的差异

| 项 | vimrc / 旧 LazyVim | nvim-ai |
|---|---|---|
| ctags 全树索引 | gutentags 每次重建，慢 | GNU GLOBAL 合并库，增量 |
| 查引用 | cscope 已移除 | `;gr` / `;gc` |
| `<C-\>` | `g<C-]>` 定义列表 | 智能：1 个直接跳，多个列表 |
| `;gs` | cscope symbol | 定义+引用合并去重 |
| `;gt` | cscope text | grep/rg |
| ALE | 全文件跑 gcc | 可配置忽略大型树，避免误报 |
| 缩进 | 视配置 | 8 宽 tab/noexpandtab（C/C++） |
| 鼠标 | 视配置 | `mouse=a`，支持滚轮 |

## 环境依赖与已处理的问题

- GNU GLOBAL 6.6.4（`gtags`/`global`）。
- Python 3.8+，`tools/aicx.py` 只用标准库。
- Node/npm 用于 ACP provider。
- tree-sitter CLI 可用；本包内提供兼容旧 glibc 的 0.22.6。
- 没有 `rg`/`fd` 时文本搜索回退 grep，文件列表回退 find。
- 旧 ctags/gtags 缓存不会被复制或删除；新缓存在 `~/.cache/nvim-ai`。

## 验收/自检

```sh
# 按键/选项审计(出现 MISSING 会返回非 0)
nvim --headless "+luafile ~/.config/nvim-ai/scripts/check.lua" +qa

# 工作区检测
python3 ~/.config/nvim-ai/tools/aicx.py workspace detect --json <path>

# agent 健康检查
nvim "+checkhealth agentic"

# MCP
claude mcp list
```

## 启动

```sh
nvim
nvim path/to/file.c
```
