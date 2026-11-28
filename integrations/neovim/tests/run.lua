-- tests/run.lua — the headless-nvim test harness (watchdog + tiny assertion kit).
--
-- Runs the 69-vector replay (vectors.lua) and the fake-transport state machine suite
-- (client_fake_test.lua) in ONE nvim instance; exits 0 green, 1 with the failing case
-- named. The pipe suite (transport_pipe_test.lua) is a SEPARATE nvim invocation run by
-- tests/run.sh (it needs a live uv loop + the Python fake peer).
--
-- Watchdog: a vim.defer_fn qa!s with exit 1 at 45 s so a wedged suite can never hang
-- the runner (Critical #8; run.sh wraps everything in `timeout` per AGENTS.md).

vim.defer_fn(function()
  io.write("WATCHDOG: suite exceeded 45s — failing\n")
  vim.api.nvim_command("1cq!")
end, 45000)

local here = debug.getinfo(1, "S").source:sub(2):match("^(.*/)") or "./"
package.path = here .. "../lua/?.lua;" .. here .. "../lua/?/init.lua;" .. package.path

local T = { pass = 0, nfail = 0, failures = {} }

local function repr(v)
  if type(v) == "string" then
    return string.format("%q", v)
  elseif type(v) == "table" then
    local parts = {}
    for k, val in pairs(v) do
      parts[#parts + 1] = tostring(k) .. "=" .. repr(val)
    end
    return "{" .. table.concat(parts, ", ") .. "}"
  end
  return tostring(v)
end

function T.fail(label, detail)
  T.nfail = T.nfail + 1
  local msg = "FAIL " .. tostring(label)
  if detail then
    msg = msg .. " — " .. detail
  end
  T.failures[#T.failures + 1] = msg
  io.write(msg .. "\n")
end

function T.ok(cond, label, detail)
  if cond then
    T.pass = T.pass + 1
  else
    T.fail(label, detail)
  end
end

function T.eq(got, want, label)
  if got == want then
    T.pass = T.pass + 1
  else
    T.fail(label, "got " .. repr(got) .. ", want " .. repr(want))
  end
end

-- unordered set comparison (the fixture's codes blocks vs the module enums)
function T.eq_set(got_list, want_list, label)
  local a, b = {}, {}
  for _, v in ipairs(got_list) do a[v] = true end
  for _, v in ipairs(want_list) do b[v] = true end
  for k, _ in pairs(a) do
    if not b[k] then
      T.fail(label, "unexpected entry " .. repr(k))
      return
    end
  end
  for k, _ in pairs(b) do
    if not a[k] then
      T.fail(label, "missing entry " .. repr(k))
      return
    end
  end
  T.pass = T.pass + 1
end

function T.deep_eq(got, want, label)
  local function eq(a, b)
    if a == b then return true end
    if type(a) ~= "table" or type(b) ~= "table" then return false end
    local na, nb = 0, 0
    for k, v in pairs(a) do
      na = na + 1
      if not eq(v, b[k]) then return false end
    end
    for _ in pairs(b) do
      nb = nb + 1
    end
    return na == nb
  end
  if eq(got, want) then
    T.pass = T.pass + 1
  else
    T.fail(label, "got " .. repr(got) .. ", want " .. repr(want))
  end
end

local vectors = dofile(here .. "vectors.lua")
local client_fake = dofile(here .. "client_fake_test.lua")

local stats = vectors.run(T)
client_fake.run(T)

if T.nfail == 0 then
  print(string.format("vectors %d/%d OK (%d pad cases skipped — S3 splice_padding)",
    stats.vector_pass, stats.applicable, stats.pad_skipped))
  print("client fake suite OK")
  print(string.format("run.lua: ALL GREEN (%d assertions)", T.pass))
  vim.api.nvim_command("qa!")
else
  io.write(string.format("run.lua: %d FAILURES, %d passed\n", T.nfail, T.pass))
  vim.api.nvim_command("1cq!")
end
