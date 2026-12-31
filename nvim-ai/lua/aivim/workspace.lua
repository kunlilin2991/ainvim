-- 工作区检测:调用 tools/aicx.py,结果按目录缓存。
-- 不在 Lua 里硬编码任何项目路径。
local M = {}

local config_dir = vim.fn.stdpath("config")
local script = config_dir .. "/tools/aicx.py"
local python = vim.fn.exepath("python3")
if python == "" then
  python = "python3"
end

local cache = {}

local function dir_of(path)
  local p = vim.fn.fnamemodify(path or "", ":p")
  if p == "" then
    return nil
  end
  if vim.fn.isdirectory(p) == 0 then
    p = vim.fn.fnamemodify(p, ":h")
  end
  return p
end

function M.script()
  return script
end

function M.python()
  return python
end

function M.invalidate()
  cache = {}
end

-- 同一个索引可被不同目录的 buffer 引用。更新后直接复用索引器返回的状态。
function M.updated(info)
  for dir, ws in pairs(cache) do
    if ws.cache == info.cache then
      cache[dir] = info
    end
  end
end

---@param path string|nil
---@param profile string|nil
---@param arch string|nil
---@return table|nil
function M.detect(path, profile, arch)
  if not path or path == "" then
    path = vim.api.nvim_buf_get_name(0)
  end
  local dir = dir_of(path)
  if not dir then
    return nil
  end
  local auto = not profile and not arch
  if auto and cache[dir] then
    return cache[dir]
  end
  local args = { python, script, "workspace", "detect", "--json", dir }
  if profile then
    vim.list_extend(args, { "--profile", profile })
  end
  if arch then
    vim.list_extend(args, { "--arch", arch })
  end
  local res = vim.system(args, { text = true }):wait()
  if res.code ~= 0 or not res.stdout or res.stdout == "" then
    return nil
  end
  local ok, info = pcall(vim.json.decode, res.stdout)
  if not ok or type(info) ~= "table" or not info.root then
    return nil
  end
  if auto then
    cache[dir] = info
  end
  return info
end

return M
