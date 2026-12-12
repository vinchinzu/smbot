// In-process driver for search workers, compiled into the snes9x libretro core.
//
// stable-retro's Emulator answers the libretro environment, copies every video
// frame and buffers audio. A rollout worker only reads RAM, so this shim answers
// the environment the same way (so the core configures itself identically),
// skips drawing, and takes buttons from a plain mask. Emulation code is untouched:
// skipping the draw leaves CPU, APU and RAM bit-identical (the only state byte that
// differs is PPU.RecomputeClipWindows, a renderer cache flag).
#include <cstdarg>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstring>

#include "libretro.h"
#include "../snes9x.h"
#include "../memmap.h"
#include "../ppu.h"
#include "../dma.h"
#include "../controls.h"
#include "../apu/apu.h"
#include "../cpuexec.h"

#define FS_API extern "C" __attribute__((visibility("default")))

static uint16_t fs_buttons[2];
static const char *fs_sysdir = ".";
extern "C" {
int fs_render = 1;
int fs_smp_idle_skip = 1;
int fs_skip_dsp = 0;
uint64_t fs_smp_skipped = 0;
uint64_t fs_dsp_reads = 0;
}

static void fs_log(enum retro_log_level, const char *, ...) {}

// Mirrors stable-retro's Emulator::cbEnvironment for every command it answers.
static bool fs_environment(unsigned cmd, void *data)
{
   switch (cmd)
   {
      case RETRO_ENVIRONMENT_SET_PIXEL_FORMAT:
         return true;
      case RETRO_ENVIRONMENT_GET_VARIABLE:
         return false;
      case RETRO_ENVIRONMENT_GET_SYSTEM_DIRECTORY:
         *static_cast<const char **>(data) = fs_sysdir;
         return true;
      case RETRO_ENVIRONMENT_GET_CAN_DUPE:
         *static_cast<bool *>(data) = true;
         return true;
      case RETRO_ENVIRONMENT_SET_MEMORY_MAPS:
      case RETRO_ENVIRONMENT_SET_ROTATION:
      case RETRO_ENVIRONMENT_SET_SERIALIZATION_QUIRKS:
         return true;
      case RETRO_ENVIRONMENT_GET_LOG_INTERFACE:
         static_cast<retro_log_callback *>(data)->log = fs_log;
         return true;
      default:
         return false;
   }
}

static void fs_video(const void *, unsigned, unsigned, size_t) {}
static void fs_audio(int16_t, int16_t) {}
static size_t fs_audio_batch(const int16_t *, size_t frames) { return frames; }
static void fs_poll(void) {}

static int16_t fs_input(unsigned port, unsigned, unsigned, unsigned id)
{
   return port < 2 && id < 16 ? (fs_buttons[port] >> id) & 1 : 0;
}

// Load the ROM the way stable-retro's make + reset do: load_game, reset, one idle frame.
FS_API int fs_open(const void *rom, size_t size, const char *path)
{
   retro_set_environment(fs_environment);
   retro_set_video_refresh(fs_video);
   retro_set_audio_sample(fs_audio);
   retro_set_audio_sample_batch(fs_audio_batch);
   retro_set_input_poll(fs_poll);
   retro_set_input_state(fs_input);
   retro_init();
   retro_game_info info = {path, rom, size, nullptr};
   if (!retro_load_game(&info))
      return 0;
   retro_reset();
   fs_buttons[0] = fs_buttons[1] = 0;
   retro_run();
   return 1;
}

FS_API void fs_set_render(int on)
{
   int v = on ? 1 : 0;
   if (v && !fs_render)
   {
      memset(IPPU.TileCached[TILE_2BIT], 0, MAX_2BIT_TILES);
      memset(IPPU.TileCached[TILE_4BIT], 0, MAX_4BIT_TILES);
      memset(IPPU.TileCached[TILE_8BIT], 0, MAX_8BIT_TILES);
      memset(IPPU.TileCached[TILE_2BIT_EVEN], 0, MAX_2BIT_TILES);
      memset(IPPU.TileCached[TILE_2BIT_ODD], 0, MAX_2BIT_TILES);
      memset(IPPU.TileCached[TILE_4BIT_EVEN], 0, MAX_4BIT_TILES);
      memset(IPPU.TileCached[TILE_4BIT_ODD], 0, MAX_4BIT_TILES);
      S9xFixColourBrightness();
   }
   fs_render = v;
}
FS_API void fs_set_smp_idle_skip(int on) { fs_smp_idle_skip = on ? 1 : 0; }
FS_API void fs_set_skip_dsp(int on) { fs_skip_dsp = on ? 1 : 0; }
FS_API uint64_t fs_smp_idle_skipped(void) { return fs_smp_skipped; }
FS_API uint64_t fs_dsp_read_count(void) { return fs_dsp_reads; }
FS_API void fs_set_buttons(unsigned port, unsigned mask) { if (port < 2) fs_buttons[port] = (uint16_t)mask; }

FS_API void fs_step(void)
{
   if (!fs_render)
      IPPU.RenderThisFrame = FALSE;
   retro_run();
}

FS_API void fs_step_mask(uint16_t mask)
{
   fs_buttons[0] = mask;
   fs_step();
}

FS_API void fs_step_read_u16(uint16_t mask, const uint32_t *addrs, int n_addrs, uint16_t *out)
{
   fs_buttons[0] = mask;
   fs_step();
   const uint8_t *ram = Memory.RAM;
   for (int i = 0; i < n_addrs; i++)
   {
      uint32_t a = addrs[i];
      out[i] = (uint16_t)ram[a] | ((uint16_t)ram[a + 1] << 8);
   }
}

// One frame per mask: rows of ``frames`` button masks for port 0.
FS_API void fs_run(const uint16_t *masks, int frames)
{
   for (int i = 0; i < frames; i++)
   {
      fs_buttons[0] = masks[i];
      fs_step();
   }
}

// ---------------------------------------------------------------- idle loop
// A game that waits for its NMI spins on ``LDA abs; BNE -5`` over a WRAM flag
// that only the interrupt handler clears (Super Metroid: $80:8343, about half of
// all instructions). Between two scanline events nothing can change that flag,
// raise an interrupt or start a DMA, so every pass costs the same cycles and
// leaves the same registers, flags and open bus. When the CPU comes around the
// loop (two instructions since the last arrival, so no interrupt ran), the shim
// adds as many whole passes to the cycle counters as end before the next event
// or H-IRQ position, and the core runs on from there. The pass length is
// measured from a clean pass (no event inside) for the same memory speeds and
// M flag. The result is bit-identical; ``verify`` checks it every frame.
uint32 fs_idle_pc = 0xffffffff; // patched cpuexec.cpp compares PBPC with this
uint32 fs_ops;                  // instructions executed (patched cpuexec.cpp)
static uint32 fs_last_ops, fs_pass_key;
static int32 fs_last_cycles = -1, fs_last_v, fs_pass, fs_gap;
static int fs_pass_seen;
static uint8 fs_last_event;
static uint64_t fs_skipped;

static bool fs_wram_operand(void)
{
   const uint8 *op = CPU.PCBase + Registers.PCw;
   if (op[0] != 0xAD || op[3] != 0xD0 || op[4] != 0xFB) // LDA abs; BNE -5
      return false;
   uint16 address = op[1] | op[2] << 8;
   uint8 bank = Registers.DB;
   return bank == 0x7E || bank == 0x7F || ((bank & 0x7F) < 0x40 && address < 0x2000);
}

void fs_idle_arrive(void)
{
   int32 now = CPU.Cycles;
   bool looped = fs_last_cycles >= 0 && fs_ops - fs_last_ops == 2;
   uint32 key = (uint32)CPU.MemSpeed | (uint32)CPU.FastROMSpeed << 8 | (uint32)Registers.DB << 16
      | (uint32)(Registers.PL & 0x30) << 24;
   if (looped && CPU.V_Counter == fs_last_v && CPU.WhichEvent == fs_last_event && now > fs_last_cycles)
   {
      // A clean pass: no event inside it.
      int32 pass = now - fs_last_cycles, gap = now - CPU.PrevCycles;
      if (key == fs_pass_key && pass == fs_pass && gap == fs_gap)
         fs_pass_seen++;
      else
      {
         fs_pass_key = key;
         fs_pass = pass;
         fs_gap = gap;
         fs_pass_seen = 1;
      }
   }
   fs_last_cycles = now;
   fs_last_ops = fs_ops;
   fs_last_v = CPU.V_Counter;
   fs_last_event = CPU.WhichEvent;
   if (!looped || key != fs_pass_key || fs_pass_seen < 2 || !CPU.PCBase || CPU.NMILine || CPU.IRQLine
       || CPU.IRQTransition || CPU.IRQExternal || CPU.InDMAorHDMA || CPU.WaitingForInterrupt || Settings.SA1)
      return;
   // Every skipped access must see the IRQ input as the last one did.
   bool irq = !PPU.HTimerEnabled && PPU.VTimerEnabled && CPU.V_Counter == PPU.VTimerPosition;
   if (CPU.IRQLastState != irq || !fs_wram_operand())
      return;
   int32 limit = CPU.NextEvent;
   if (PPU.HTimerEnabled && PPU.HTimerPosition > now && PPU.HTimerPosition < limit)
      limit = PPU.HTimerPosition;
   int32 passes = (limit - 1 - now) / fs_pass;
   if (passes <= 0)
      return;
   CPU.Cycles += passes * fs_pass;
   CPU.PrevCycles = CPU.Cycles - fs_gap;
   fs_last_cycles = CPU.Cycles;
   fs_skipped += passes;
}

// ``pc`` = bank << 16 | address of the ``LDA`` (0 turns the skip off).
FS_API void fs_set_idle_loop(uint32_t pc)
{
   fs_idle_pc = pc ? pc : 0xffffffff;
   fs_last_cycles = -1;
}

FS_API uint64_t fs_idle_skipped(void) { return fs_skipped; }

static constexpr uint64_t FS_RAW_MAGIC = 0x3130574152534621ULL; // "!FSRAW01"

struct FsRawHeader
{
   uint64_t magic;
   uint32_t flags;
   uint32_t sram_size;
   SCPUState cpu;
   SRegisters regs;
   SPPU ppu;
   SDMA dma[8];
   STimings timings;
   SControlSnapshot ctl;
   uint8 open_bus;
   uint16 vram_read_buf;
   bool8 interlace;
   bool8 interlace_obj;
   bool8 pseudo_hires;
   int32 max_brightness;
   uint32 icpu_frame;
   uint8 do_interlace;
   uint8 interlace_frame;
};

static inline bool fs_can_use_raw(void)
{
   return !Settings.SuperFX && !Settings.SA1 && !Settings.DSP && !Settings.C4
      && !Settings.SETA && !Settings.OBC1 && !Settings.SPC7110 && !Settings.SRTC
      && !Settings.BS && !Settings.MSU1 && !Settings.SDD1;
}

static inline uint32_t fs_actual_sram_size(void)
{
   uint32_t sz = Memory.SRAMSize ? (1u << (Memory.SRAMSize + 3)) * 128u : 0u;
   return sz > 0x20000u ? 0x20000u : sz;
}

FS_API size_t fs_fast_state_size(void)
{
   if (!fs_can_use_raw())
      return retro_serialize_size();
   return sizeof(FsRawHeader) + 0x20000u + 0x10000u + 0x8000u + S9xAPUFastStateSize() + fs_actual_sram_size();
}

FS_API int fs_save_fast(void *out, size_t size)
{
   if (!fs_can_use_raw())
      return retro_serialize(out, size);
   size_t need = fs_fast_state_size();
   if (size < need)
      return 0;
   S9xPackStatus();
   uint8_t *p = static_cast<uint8_t *>(out);
   FsRawHeader *h = reinterpret_cast<FsRawHeader *>(p);
   h->magic = FS_RAW_MAGIC;
   h->flags = fs_skip_dsp ? 0u : 1u;
   h->sram_size = fs_actual_sram_size();
   h->cpu = CPU;
   h->regs = Registers;
   h->ppu = PPU;
   memcpy(h->dma, DMA, sizeof(h->dma));
   h->timings = Timings;
   S9xControlPreSaveState(&h->ctl);
   h->open_bus = OpenBus;
   h->vram_read_buf = IPPU.VRAMReadBuffer;
   h->interlace = IPPU.Interlace;
   h->interlace_obj = IPPU.InterlaceOBJ;
   h->pseudo_hires = IPPU.PseudoHires;
   h->max_brightness = IPPU.MaxBrightness;
   h->icpu_frame = ICPU.Frame;
   h->do_interlace = GFX.DoInterlace;
   h->interlace_frame = GFX.InterlaceFrame;
   p += sizeof(FsRawHeader);
   memcpy(p, Memory.RAM, 0x20000u); p += 0x20000u;
   memcpy(p, Memory.VRAM, 0x10000u); p += 0x10000u;
   memcpy(p, Memory.FillRAM, 0x8000u); p += 0x8000u;
   S9xAPUFastSave(p, fs_skip_dsp); p += S9xAPUFastStateSize();
   if (h->sram_size)
      memcpy(p, Memory.SRAM, h->sram_size);
   return 1;
}

static int fs_restore_raw(const void *data, size_t size)
{
   size_t need = fs_fast_state_size();
   if (size < need)
      return 0;
   const uint8_t *p = static_cast<const uint8_t *>(data);
   const FsRawHeader *h = reinterpret_cast<const FsRawHeader *>(p);
   if (h->sram_size != fs_actual_sram_size())
      return 0;
   uint32 old_flags = CPU.Flags;
   CPU = h->cpu;
   CPU.Flags |= old_flags & (DEBUG_MODE_FLAG | TRACE_FLAG | SINGLE_STEP_FLAG | FRAME_ADVANCE_FLAG);
   Registers = h->regs;
   PPU = h->ppu;
   memcpy(DMA, h->dma, sizeof(h->dma));
   Timings = h->timings;
   OpenBus = h->open_bus;
   IPPU.VRAMReadBuffer = h->vram_read_buf;
   IPPU.Interlace = h->interlace;
   IPPU.InterlaceOBJ = h->interlace_obj;
   IPPU.PseudoHires = h->pseudo_hires;
   IPPU.MaxBrightness = h->max_brightness;
   ICPU.Frame = h->icpu_frame;
   GFX.DoInterlace = h->do_interlace;
   GFX.InterlaceFrame = h->interlace_frame;
   p += sizeof(FsRawHeader);
   memcpy(Memory.RAM, p, 0x20000u); p += 0x20000u;
   memcpy(Memory.VRAM, p, 0x10000u); p += 0x10000u;
   memcpy(Memory.FillRAM, p, 0x8000u); p += 0x8000u;
   S9xAPUFastLoad(p, fs_skip_dsp); p += S9xAPUFastStateSize();
   if (h->sram_size)
      memcpy(Memory.SRAM, p, h->sram_size);

   ICPU.ShiftedPB = Registers.PB << 16;
   ICPU.ShiftedDB = Registers.DB << 16;
   S9xSetPCBase(Registers.PBPC);
   S9xUnpackStatus();
   S9xFixCycles();
   S9xControlPostLoadState(const_cast<SControlSnapshot *>(&h->ctl));
   if (fs_render)
   {
      memset(IPPU.TileCached[TILE_2BIT], 0, MAX_2BIT_TILES);
      memset(IPPU.TileCached[TILE_4BIT], 0, MAX_4BIT_TILES);
      memset(IPPU.TileCached[TILE_8BIT], 0, MAX_8BIT_TILES);
      memset(IPPU.TileCached[TILE_2BIT_EVEN], 0, MAX_2BIT_TILES);
      memset(IPPU.TileCached[TILE_2BIT_ODD], 0, MAX_2BIT_TILES);
      memset(IPPU.TileCached[TILE_4BIT_EVEN], 0, MAX_4BIT_TILES);
      memset(IPPU.TileCached[TILE_4BIT_ODD], 0, MAX_4BIT_TILES);
      S9xFixColourBrightness();
   }
   IPPU.ColorsChanged = TRUE;
   IPPU.OBJChanged = TRUE;
   IPPU.RenderThisFrame = TRUE;
   fs_last_cycles = -1;
   return 1;
}

FS_API size_t fs_state_size(void) { return retro_serialize_size(); }
FS_API int fs_save(void *out, size_t size) { return retro_serialize(out, size); }
FS_API int fs_restore(const void *data, size_t size)
{
   fs_last_cycles = -1; // a restored frame has no pass history: measure two fresh passes
   if (size >= sizeof(uint64_t))
   {
      uint64_t magic;
      memcpy(&magic, data, sizeof(magic));
      if (magic == FS_RAW_MAGIC)
         return fs_restore_raw(data, size);
   }
   return retro_unserialize(data, size);
}

// Restore from ``state`` and step ``frames`` using cycling ``masks[0..cycle_len-1]``,
// recording ``n_addrs`` WRAM u16 words after every frame into ``out`` (row-major).
FS_API int fs_rollout_u16(
   const void *state, size_t state_size,
   const uint16_t *masks, int cycle_len, int frames,
   const uint32_t *addrs, int n_addrs, uint16_t *out)
{
   if (state && !fs_restore(state, state_size))
      return 0;
   const uint8_t *ram = Memory.RAM;
   for (int f = 0; f < frames; f++)
   {
      fs_buttons[0] = masks[f % cycle_len];
      fs_step();
      uint16_t *row = out + (size_t)f * (size_t)n_addrs;
      for (int i = 0; i < n_addrs; i++)
      {
         uint32_t a = addrs[i];
         row[i] = (uint16_t)ram[a] | ((uint16_t)ram[a + 1] << 8);
      }
   }
   return 1;
}
FS_API uint8_t *fs_wram(void) { return Memory.RAM; }
FS_API uint8_t *fs_sram(void) { return Memory.SRAM; }
