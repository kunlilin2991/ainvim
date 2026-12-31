-- 在 test_index.py 创建的隔离工程中测试真实按键、自动命令和 GLOBAL 数据库。
assert(vim.env.AIVIM_TEST_ROOT == vim.fn.getcwd(), "Run through test_index.py in a temporary workspace")
local idx = require("aivim.index")
require("config.keymaps")
vim.o.startofline = false
local file = vim.fn.getcwd() .. "/driver code.c"
local function write(path, name)
  vim.fn.writefile({
    "static\tint /* " .. name .. "_helper */ " .. name .. "(void) { return 1; }",
    "int caller(void) {",
    "\treturn " .. name .. "();",
    "}",
  }, path)
end

local updates, searches = 0, 0
local system = vim.system
local before_complete
vim.system = function(args, opts, callback)
  if args[3] == "index" and args[4] == "update" then
    updates = updates + 1
    if before_complete then
      local edit = before_complete
      before_complete = nil
      return system(args, opts, vim.schedule_wrap(function(res)
        edit()
        callback(res)
      end))
    end
  end
  return system(args, opts, callback)
end
local grep = idx.grep_defs
idx.grep_defs = function(...)
  searches = searches + 1
  return grep(...)
end

local function expect_index(name, count)
  local before = vim.b.aivim_ws.meta.updated_at
  assert(vim.wait(8000, function()
    return updates == count and vim.b.aivim_ws.meta.updated_at ~= before
  end, 25), "unexpected number of updates: " .. updates)
  local ws = idx.workspace(0)
  local res = system({ "global", "-a", "--result=grep", "-d", name }, {
    cwd = ws.root, env = { GTAGSROOT = ws.root, GTAGSDBPATH = ws.cache }, text = true,
  }):wait()
  assert(res.code == 0 and res.stdout:find(":1:", 1, true), name .. " missing from GLOBAL")
end

local function jump(name, offset, expected_searches)
  local from = assert(vim.fn.getline(3):find(name, 1, true)) + offset
  local target = assert(vim.fn.getline(1):find(name .. "(", 1, true))
  vim.api.nvim_win_set_cursor(0, { 3, from - 1 })
  vim.api.nvim_feedkeys(vim.keycode("<C-\\>"), "mx", false)
  assert(vim.fn.line(".") == 1 and searches == expected_searches)
  assert(vim.fn.col(".") == target, ("expected column %d, got %d"):format(target, vim.fn.col(".")))
  vim.api.nvim_feedkeys(vim.keycode("<C-t>"), "mx", false)
  assert(vim.fn.line(".") == 3 and vim.fn.col(".") == from)
end

write(file, "jump_here")
vim.cmd.edit(vim.fn.fnameescape(file))
jump("jump_here", 0, 1) -- 旧库未命中，清单仅有一个文件，且同名定义所在的 ignored 目录被排除。
idx.text("jump_here")
assert(#vim.fn.getqflist() == 2)
vim.cmd.cclose()
for _ = 1, 5 do
  vim.cmd("doautocmd CursorHold")
  vim.cmd("doautocmd FocusGained")
end
expect_index("jump_here", 1)
for _, offset in ipairs({ 0, 4, #"jump_here" - 1 }) do
  jump("jump_here", offset, 1) -- 已更新，走 GLOBAL。
end

write(file, "external")
vim.cmd("doautocmd FocusGained")
-- gtags 已读完文件、Lua 尚未收到完成回调时再写一次。
before_complete = function()
  write(file, "during_update")
  vim.cmd("doautocmd CursorHold")
end
expect_index("external", 2)
expect_index("during_update", 3)

write(file, "idle_edit")
vim.cmd("doautocmd CursorHold")
expect_index("idle_edit", 4)
vim.cmd("edit!")
vim.api.nvim_buf_set_lines(0, 0, 1, false, { "int saved_here(void) { return 2; }" })
vim.cmd.write()
expect_index("saved_here", 5)

local new = vim.fn.getcwd() .. "/new file.c"
write(new, "new_file")
vim.cmd.edit(vim.fn.fnameescape(new))
jump("new_file", 2, 2)
expect_index("new_file", 6)
write(file, "switch_back")
vim.cmd("buffer #")
expect_index("switch_back", 7)
vim.cmd("doautocmd CursorHold")
vim.cmd("doautocmd FocusGained")
assert(not vim.wait(2300, function() return updates > 7 end, 50), "unchanged file re-indexed")

-- 手动重建要重新读取配置，包括影响缓存路径的 profile/arch。
local old_cache = vim.b.aivim_ws.cache
vim.fn.writefile({
  vim.json.encode({ profile = "kernel", arch = "arm64", include = { "driver code.c" } }),
}, ".aivim-index.json")
vim.cmd.IndexBuild()
assert(vim.wait(5000, function()
  local ws = vim.b.aivim_ws
  return ws.indexed and ws.cache ~= old_cache and ws.profile == "kernel" and ws.arch == "arm64"
end, 25), "configuration was not reloaded")
assert(vim.deep_equal(vim.fn.readfile(vim.b.aivim_ws.cache .. "/files.list"), { "driver code.c" }))
assert(#idx.tagfunc("switch_back") == 1)
