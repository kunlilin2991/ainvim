-- 编辑增强:大纲/任务/括号配色/缩进线/文件树
return {
  -- 大纲(vimrc: tagbar F9 / ;tb);用 treesitter,不依赖 ctags
  {
    "stevearc/aerial.nvim",
    cmd = { "AerialToggle", "AerialOpen" },
    dependencies = { "nvim-treesitter/nvim-treesitter" },
    opts = {
      backends = { "treesitter", "markdown", "man" },
      layout = { width = 48, default_direction = "right" },
      attach_mode = "global",
      show_guides = true,
    },
  },

  -- TODO/FIXME/HACK 列表(vimrc: TaskList ;td)
  {
    "folke/todo-comments.nvim",
    cmd = { "TodoTrouble", "TodoQuickFix", "TodoLocList" },
    opts = {
      keywords = {
        MODIFY = { icon = " ", color = "hint" },
      },
    },
  },

  -- 括号配色(vimrc: rainbow)
  { "HiPhish/rainbow-delimiters.nvim", event = "BufReadPost" },

  -- 缩进线(vimrc: indentLine, F8 切换)
  {
    "Yggdroot/indentLine",
    lazy = false,
    init = function()
      vim.g.indentLine_char_list = { "|", "¦", "┆", "┊" }
      vim.g.indentLine_concealcursor = "inc"
      vim.g.indentLine_conceallevel = 1
      vim.g.vim_json_conceal = 0
    end,
    config = function()
      -- nvim-treesitter 的 json 查询会 conceal 双引号,indentLine 又把 conceallevel 设为 1,
      -- 引号就消失了;JSON 窗口强制 conceallevel=0(代价:JSON 里没有缩进指示线)。
      -- indentLine 的 BufWinEnter 可能排在我们后面,所以推迟一拍再设置。
      vim.api.nvim_create_autocmd("BufWinEnter", {
        callback = function(ev)
          local ft = vim.bo[ev.buf].filetype
          if ft ~= "json" and ft ~= "jsonc" then
            return
          end
          local win = vim.api.nvim_get_current_win()
          vim.schedule(function()
            if vim.api.nvim_win_is_valid(win) then
              vim.api.nvim_set_option_value("conceallevel", 0, { win = win })
            end
          end)
        end,
      })
    end,
  },

  -- 文件树(vimrc: NERDTree, ;n 切换)
  {
    "nvim-neo-tree/neo-tree.nvim",
    branch = "v3.x",
    dependencies = {
      "nvim-lua/plenary.nvim",
      "MunifTanjim/nui.nvim",
      "nvim-tree/nvim-web-devicons",
    },
    cmd = { "Neotree" },
    opts = {
      filesystem = { follow_current_file = { enabled = true } },
    },
  },
}
