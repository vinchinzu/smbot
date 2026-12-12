-- One request at a time, between emulated frames. stdout is reserved for lsnes.
local requests = assert(io.open(os.getenv("RETRO_SM_LSNES_REQUESTS"), "rb"))
local replies = assert(io.open(os.getenv("RETRO_SM_LSNES_REPLIES"), "wb"))
local wram = memory2.WRAM
local buttons = {"B", "Y", "select", "start", "up", "down", "left", "right", "A", "X", "L", "R"}
local pad = {}
local pending = nil
local location = "frame"
local load_on_input = false

local function reply(kind, data)
  assert(replies:write(kind, tostring(#data), "\n", data))
  assert(replies:flush())
end

local function read_wram(offset, size)
  local bytes = {}
  for addr = offset, offset + size - 1, 1024 do
    local values = wram:readregion(addr, math.min(1024, offset + size - addr))
    bytes[#bytes + 1] = string.char(unpack(values))
  end
  return table.concat(bytes)
end

local function load_checkpoint(preserve_movie)
  exec(preserve_movie and "load-preserve checkpoint.lsmv" or "load-state checkpoint.lsmv")
end

local function commands()
  while true do
    local line = requests:read("*l")
    if not line or line == "quit" then
      exec("quit-emulator")
      return
    end
    local cmd, arg = line:match("^(%S+)%s*(.*)$")
    if cmd == "step" then
      local mask = tonumber(arg)
      for i, name in ipairs(buttons) do
        pad[name] = math.floor(mask / 2^(i - 1)) % 2 == 1
      end
      if location == "saved" then
        -- Saving pre-latches the next pad before the file is written.
        -- Loading the same boundary makes lsnes poll the new pad.
        load_checkpoint(movie.readonly())
      end
      return
    elseif cmd == "read" then
      local offset, size = arg:match("^(%d+) (%d+)$")
      reply("+", read_wram(tonumber(offset), tonumber(size)))
    elseif cmd == "digest" then
      reply("+", memory.hash_state())
    elseif cmd == "save" then
      if movie.currentframe() == 0 then
        reply("-", "advance at least one frame before saving an lsnes checkpoint")
      elseif location ~= "frame" then
        reply("+", "") -- the current boundary is already in checkpoint.lsmv
      else
        pending = "save"
        exec("save-state checkpoint.lsmv")
        return
      end
    elseif cmd == "load" then
      pending = "load"
      if location == "loaded" then
        -- lsnes ignores load commands from its own on_post_load callback.
        load_on_input = true
      else
        load_checkpoint(false)
      end
      return
    else
      reply("-", "unknown bridge command " .. tostring(cmd))
    end
  end
end

function on_input()
  if load_on_input then
    load_on_input = false
    load_checkpoint(false)
  end
  if not movie.readonly() then
    input.joyset(1, pad)
  end
end

function on_frame_emulated()
  if pending then return end
  location = "frame"
  reply("+", read_wram(0, 0x2000))
  commands()
end

local function finish_pending(kind, where, message)
  pending = nil
  location = where
  reply(kind, message or "")
  commands()
end

function on_post_save()
  if pending == "save" then
    finish_pending("+", "saved")
  end
end

function on_post_load()
  if pending == "load" then
    finish_pending("+", "loaded")
  end
end

function on_err_save()
  finish_pending("-", "frame", "lsnes could not save the checkpoint")
end

function on_err_load()
  finish_pending("-", "frame", "lsnes could not restore the checkpoint")
end

settings.set("savecompression", "0")
exec("enable-sound off")
exec("set-speed turbo")
exec("clear-pause-on-end")
exec("unpause-emulator")
-- Startup arguments load ROM/movie before the Lua file on the native build.
reply("+", movie.readonly() and "playback" or "recording")
commands()
