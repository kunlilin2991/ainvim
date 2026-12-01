-- autocmds.lua —— 少量必要的行为固定
local grp = vim.api.nvim_create_augroup("Aivim", { clear = true })

-- 首次新建文件时，Lazy 的加载事件可能使内置检测跳过当前缓冲区。
vim.api.nvim_create_autocmd("BufNewFile", {
  group = grp,
  callback = function(ev)
    if vim.bo[ev.buf].filetype ~= "" then
      return
    end
    local ft, on_detect = vim.filetype.match({ buf = ev.buf })
    if ft then
      if on_detect then
        on_detect(ev.buf)
      end
      vim.bo[ev.buf].filetype = ft
    end
  end,
  desc = "为首次新建的文件加载对应的缩进规则",
})

-- Vim 的缩进脚本用语法组识别多行字符串、注释和 Shell here-doc。
local function restore_indent_syntax(buf)
  if not vim.api.nvim_buf_is_loaded(buf) or not vim.b[buf].ts_highlight then
    return
  end
  local options = vim.bo[buf]
  if options.indentexpr ~= "" and options.syntax == "" then
    options.syntax = options.filetype
  end
end

vim.api.nvim_create_autocmd({ "BufWinEnter", "FileType" }, {
  group = grp,
  callback = function(ev)
    if ev.event == "FileType" then
      -- 同一事件中 Tree-sitter 启动高亮时会清空 syntax。
      vim.schedule(function() restore_indent_syntax(ev.buf) end)
    else
      restore_indent_syntax(ev.buf)
    end
  end,
  desc = "加载文件类型缩进所需的 Vim 语法组",
})

-- quickfix 窗口里按 q 直接关闭(等价 :cclose)
vim.api.nvim_create_autocmd("FileType", {
  group = grp,
  pattern = "qf",
  callback = function(ev)
    vim.keymap.set("n", "q", "<cmd>cclose<cr>", {
      buffer = ev.buf,
      silent = true,
      desc = "关闭 quickfix 窗口",
    })
  end,
  desc = "quickfix: q 关闭窗口",
})


-- 剪贴板: SSH 环境下确保 clipboard 选项生效(可能被插件覆盖)
vim.api.nvim_create_autocmd("VimEnter", {
  group = grp,
  callback = function()
    if vim.env.SSH_TTY or vim.env.SSH_CONNECTION then
      if type(vim.g.clipboard) == "table" then
        vim.opt.clipboard = "unnamedplus"
      end
    end
  end,
  desc = "ssh: 启用 unnamedplus(OSC52)",
})

-- 注册 gtags 索引模块的 autocmd/命令(打开新工作区自动检测/后台建库)
pcall(require, "aivim.index")
