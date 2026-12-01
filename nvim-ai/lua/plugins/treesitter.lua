-- treesitter: C/C++ 高亮;解析器本地编译/下载,不需要 compile_commands.json
return {
  {
    "nvim-treesitter/nvim-treesitter",
    opts = {
      -- 编辑时和 == 都使用 Vim 的文件类型缩进。
      indent = { enable = false },
      ensure_installed = {
        "c", "cpp", "lua", "vim", "vimdoc", "bash", "make", "json", "yaml",
      },
    },
  },
}
