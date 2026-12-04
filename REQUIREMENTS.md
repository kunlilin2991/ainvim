# ainvim 需求与设计

## 1. 目标

一套 AI 时代的 Neovim 配置与安装器，面向 **C/C++ 代码库**：

- 保留 `~/.vimrc` 的高频按键习惯。
- 快速跳定义、查引用、查符号/文本/调用者，不依赖 LSP/CMake/`compile_commands.json`。
- 调用多种 AI agent（Claude Code、Codex、Gemini、OpenCode 等），并让 agent 通过 MCP 读取代码。
- 全新机器一条命令安装；联网优先，断网回退仓库内离线包。

## 2. 适用代码库

任意 C/C++ 工程都可使用。内置工作区自动识别与 profile 机制，大型平台代码、内核/驱动类代码只是支持的场景之一，不是本工具的硬约束。

- 自动识别工程根与类型；不依赖固定路径。
- 项目级 `.aivim-index.json` 可覆盖 `profile`、`arch`、`include`、`exclude`、`extensions`。
- 一个工作区一个合并索引，缓存放在 `~/.cache/nvim-ai/index`，不写源码树。

## 3. 按键（必须保留）

- 行内：`le` 行尾、`lb` 行首。
- 保存/退出：`;w`、`;wq`、`;W`（sudo）、`;Q`（`:bd`）。
- 缓冲区：`;1`…`;12`、`[b`、`]b`、`;Q`。
- 窗口：`wn`、`;wl`、`;wr`、`;wj`、`;wk`。
- 搜索：`;/`、`;.`、`;m`。
- easymotion：`;;w` 向前/下词首、`;;W` 向后/上词首；`;;f` 向前/下字符、`;;F` 向后/上字符。
- 文件/结构：`;n`、`;f`、`;a`、`F9`/`;tb`、`;td`。
- 注释：`;cc`、`;cu`、`;cn`、`;cA`；可视 `<Enter>` 对齐。
- 编辑：`;sp`、`F8`、`;bm`、`<C-k>`/`<C-j>`。
- 语义：
  - `<C-]>` 直接跳定义。
  - `<C-\>` 智能版：1 个定义直接跳，多个列表选择。
  - `<C-t>` 弹栈；`<C-o>`/`<C-i>` jumplist。
  - `;gg` 定义、`;gr` 引用、`;gs` 定义+引用、`;gt` 文本、`;ge` egrep、`;gf` 文件、`;gi` include、`;gc` callers、`;gd` callees、`;ga` 赋值、`;gz` extra、`;gh` 关闭 quickfix。
- quickfix 窗口内 `q` 关闭窗口。

## 4. 索引

- 引擎：GNU GLOBAL（`gtags`/`global`），不依赖 LSP/CMake/编译数据库。
- 每个工作区一个合并库；自动识别根，缓存 `~/.cache/nvim-ai/index/<key>`。
- 首次后台建库；保存后增量；新增/删除重建文件列表。
- 建库期间 `<C-]>`/`<C-\>` 用 grep 顶层定义兜底，完成后走 GLOBAL。
- 命令：`:IndexBuild`、`:IndexUpdate`、`:IndexStatus`、`:IndexCancel`、`:IndexClean`。
- quickfix 单次最多 5000 条，超出标记 `[truncated 5000]`。

## 5. AI / MCP

- `agentic.nvim` + ACP：Claude Code、Codex、Gemini、OpenCode 等；复用 CLI 登录/API key。
- 前缀 `;;`：
  - 终端 agent：`;;a` 打开/切换、`;;s` 发送选区/当前行（含代码，不提交）、`;;p` 只发路径+行号、`;;q` 关闭
  - ACP 面板：`;;A` 开关、`;;P` 选择 provider、`;;N`/`;;r` 新会话/恢复、`;;v`/`;;b`/`;;g` 发选区/加文件/加函数、`;;X` 停止、`;;?` 帮助
- `aicx mcp` 提供只读工具：`workspace_info`、`find_definition`、`find_references`、`find_symbol`、`search_text`、`list_files`、`read_file`、`git_diff`。
- 可注册到任意 MCP 客户端；仓库示例为 Claude Code / Codex。

## 6. 安装

- 一键脚本：`install.sh`。
- **在线优先**：安装系统基础工具、Neovim、GNU GLOBAL、Node、LazyVim/插件、AI CLI/ACP、tree-sitter、MCP、tmux。
- **离线兜底**：仓库不提交大文件；离线时通过 `--offline-bundle` 使用单独下载/生成的离线包（内含 Neovim、Node、GNU GLOBAL、LazyVim+插件、tree-sitter+解析器）。
- 离线限制：
  - 系统基础工具（Python/git/tar/gzip/curl/gcc/make/xz）需预装；
  - Claude Code / Codex / ACP adapters 不在离线包内，脚本会说明；
  - 旧 glibc 上官方 Neovim 二进制不兼容且无法编译时，脚本会明确提示。

## 7. 非目标

- 不针对特定项目/厂商/架构做硬编码约束；相关支持只是可选 profile。
- 不引入 LSP 诊断；高亮靠 treesitter，导航靠 GLOBAL。
- 不自动格式化代码。
- 不替换旧的 `~/.config/nvim`。

## 8. 验收

- `scripts/check.lua`：按键/选项审计 `missing=0`。
- `:IndexStatus`：workspace/profile/arch/indexed/files/size 正确。
- 在样本 C/C++ 工程上验证定义/引用查询。
- `;;s` 发送选区/当前行及代码，`;;p` 只发路径+行号。
- MCP 客户端能看到 `aivim-gtags` 工具。
- 鼠标滚轮在 Agentic Chat / quickfix / help 窗口可用。
