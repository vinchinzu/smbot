/* Generic in-process libretro + libsnes host shim for retro_harness.
 *
 * Loads any standard *_libretro.{so,dylib} core OR legacy libsnes v1.3 core
 * (e.g. patched bsnes v085 used by lsnes) via dlopen(..., RTLD_LOCAL),
 * handles all callbacks in C (zero per-frame Python callback overhead),
 * exposes live WRAM/SRAM pointers, fixed-size save/restore, optional RGB888
 * video + stereo s16le audio capture, fast rollout primitives matching
 * retro_harness.fastcore, and optional super_metroid_editor (SMEDIT) CPU debug
 * symbols when exported by the core.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define LH_API __attribute__((visibility("default")))

/* ---- Minimal libretro ABI definitions (libretro v1) ---- */
#define RETRO_MEMORY_SAVE_RAM   0
#define RETRO_MEMORY_RTC        1
#define RETRO_MEMORY_SYSTEM_RAM 2
#define RETRO_MEMORY_VIDEO_RAM  3

#define RETRO_DEVICE_NONE   0
#define RETRO_DEVICE_JOYPAD 1

#define RETRO_PIXEL_FORMAT_0RGB1555 0
#define RETRO_PIXEL_FORMAT_XRGB8888 1
#define RETRO_PIXEL_FORMAT_RGB565   2

#define RETRO_ENVIRONMENT_EXPERIMENTAL                     0x10000
#define RETRO_ENVIRONMENT_SET_ROTATION                     1
#define RETRO_ENVIRONMENT_GET_OVERSCAN                     2
#define RETRO_ENVIRONMENT_GET_CAN_DUPE                     3
#define RETRO_ENVIRONMENT_SET_MESSAGE                      6
#define RETRO_ENVIRONMENT_SET_PERFORMANCE_LEVEL            8
#define RETRO_ENVIRONMENT_GET_SYSTEM_DIRECTORY             9
#define RETRO_ENVIRONMENT_SET_PIXEL_FORMAT                 10
#define RETRO_ENVIRONMENT_SET_INPUT_DESCRIPTORS            11
#define RETRO_ENVIRONMENT_SET_KEYBOARD_CALLBACK            12
#define RETRO_ENVIRONMENT_SET_DISK_CONTROL_INTERFACE       13
#define RETRO_ENVIRONMENT_SET_HW_RENDER                    14
#define RETRO_ENVIRONMENT_GET_VARIABLE                     15
#define RETRO_ENVIRONMENT_SET_VARIABLES                    16
#define RETRO_ENVIRONMENT_GET_VARIABLE_UPDATE              17
#define RETRO_ENVIRONMENT_SET_SUPPORT_NO_GAME              18
#define RETRO_ENVIRONMENT_GET_LIBRETRO_PATH                19
#define RETRO_ENVIRONMENT_SET_AUDIO_CALLBACK               22
#define RETRO_ENVIRONMENT_SET_FRAME_TIME_CALLBACK          21
#define RETRO_ENVIRONMENT_GET_RUMBLE_INTERFACE             23
#define RETRO_ENVIRONMENT_GET_INPUT_DEVICE_CAPABILITIES    24
#define RETRO_ENVIRONMENT_GET_LOG_INTERFACE                27
#define RETRO_ENVIRONMENT_GET_PERF_INTERFACE               28
#define RETRO_ENVIRONMENT_GET_CORE_ASSETS_DIRECTORY        30
#define RETRO_ENVIRONMENT_GET_SAVE_DIRECTORY               31
#define RETRO_ENVIRONMENT_SET_SYSTEM_AV_INFO               32
#define RETRO_ENVIRONMENT_SET_PROC_ADDRESS_CALLBACK        33
#define RETRO_ENVIRONMENT_SET_SUBSYSTEM_INFO               34
#define RETRO_ENVIRONMENT_SET_CONTROLLER_INFO              35
#define RETRO_ENVIRONMENT_SET_MEMORY_MAPS                  (36 | RETRO_ENVIRONMENT_EXPERIMENTAL)
#define RETRO_ENVIRONMENT_SET_GEOMETRY                     37
#define RETRO_ENVIRONMENT_GET_USERNAME                     38
#define RETRO_ENVIRONMENT_GET_LANGUAGE                     39
#define RETRO_ENVIRONMENT_SET_SUPPORT_ACHIEVEMENTS         (42 | RETRO_ENVIRONMENT_EXPERIMENTAL)
#define RETRO_ENVIRONMENT_SET_SERIALIZATION_QUIRKS         44
#define RETRO_ENVIRONMENT_GET_AUDIO_VIDEO_ENABLE           (47 | RETRO_ENVIRONMENT_EXPERIMENTAL)
#define RETRO_ENVIRONMENT_GET_INPUT_BITMASKS               (51 | RETRO_ENVIRONMENT_EXPERIMENTAL)
#define RETRO_ENVIRONMENT_GET_CORE_OPTIONS_VERSION         52
#define RETRO_ENVIRONMENT_SET_CORE_OPTIONS                 53
#define RETRO_ENVIRONMENT_SET_CORE_OPTIONS_INTL            54
#define RETRO_ENVIRONMENT_SET_CORE_OPTIONS_DISPLAY         55
#define RETRO_ENVIRONMENT_GET_MESSAGE_INTERFACE_VERSION    59
#define RETRO_ENVIRONMENT_SET_CONTENT_INFO_OVERRIDE        65
#define RETRO_ENVIRONMENT_GET_GAME_INFO_EXT                66
#define RETRO_ENVIRONMENT_SET_CORE_OPTIONS_V2              67
#define RETRO_ENVIRONMENT_SET_CORE_OPTIONS_V2_INTL         68
#define RETRO_ENVIRONMENT_SET_CORE_OPTIONS_UPDATE_DISPLAY_CALLBACK 69
#define RETRO_ENVIRONMENT_SET_VARIABLE                     70

#define RETRO_DEVICE_ID_JOYPAD_MASK 256

struct retro_game_info {
    const char *path;
    const void *data;
    size_t size;
    const char *meta;
};

struct retro_system_info {
    const char *library_name;
    const char *library_version;
    const char *valid_extensions;
    bool need_fullpath;
    bool block_extract;
};

struct retro_game_geometry {
    unsigned base_width;
    unsigned base_height;
    unsigned max_width;
    unsigned max_height;
    float aspect_ratio;
};

struct retro_system_timing {
    double fps;
    double sample_rate;
};

struct retro_system_av_info {
    struct retro_game_geometry geometry;
    struct retro_system_timing timing;
};

struct retro_variable {
    const char *key;
    const char *value;
};

struct retro_memory_descriptor {
    uint64_t flags;
    void *ptr;
    size_t offset;
    size_t start;
    size_t select;
    size_t disconnect;
    size_t len;
    const char *addrspace;
};

struct retro_memory_map {
    const struct retro_memory_descriptor *descriptors;
    unsigned num_descriptors;
};

struct retro_log_callback {
    void (*log)(int level, const char *fmt, ...);
};

/* ---- Optional SMEDIT CPU debug ABI (super_metroid_editor) ---- */
struct smedit_debug_cpu_state {
    uint32_t struct_size;
    uint32_t pc;
    uint16_t a;
    uint16_t x;
    uint16_t y;
    uint16_t d;
    uint16_t s;
    uint16_t p;
    uint8_t db;
    uint8_t pb;
    uint8_t memory_width;
    uint8_t index_width;
    uint8_t emulation;
    uint8_t waiting_for_interrupt;
    uint8_t halted;
    uint8_t reserved;
    int32_t cycles;
    int32_t v_counter;
    uint32_t core_frame;
    uint64_t instructions;
};

typedef bool (*retro_environment_t)(unsigned cmd, void *data);
typedef void (*retro_video_refresh_t)(const void *data, unsigned width, unsigned height, size_t pitch);
typedef void (*retro_audio_sample_t)(int16_t left, int16_t right);
typedef size_t (*retro_audio_sample_batch_t)(const int16_t *data, size_t frames);
typedef void (*retro_input_poll_t)(void);
typedef int16_t (*retro_input_state_t)(unsigned port, unsigned device, unsigned index, unsigned id);

/* ---- Minimal libsnes v1.3 ABI definitions (bsnes v085 / lsnes) ---- */
#define SNES_DEVICE_JOYPAD        1
#define SNES_MEMORY_CARTRIDGE_RAM 0
#define SNES_MEMORY_WRAM          100

typedef void (*snes_video_refresh_t)(const uint16_t *data, unsigned width, unsigned height);
typedef void (*snes_audio_sample_t)(uint16_t left, uint16_t right);
typedef void (*snes_input_poll_t)(void);
typedef int16_t (*snes_input_state_t)(bool port, unsigned device, unsigned index, unsigned id);

/* Layout of SNES::Configuration in patched bsnes v085 (symbol _ZN4SNES6configE).
 * Mutated only after validating the four frequency/init sentinel fields. */
struct bsnes_v085_config {
    uint32_t controller_port1;
    uint32_t controller_port2;
    uint32_t expansion_port;
    uint32_t region;
    uint8_t  random;
    uint8_t  mouse_speed_fix;
    uint8_t  _pad0[2];
    uint32_t cpu_version;
    uint32_t cpu_ntsc_freq;
    uint32_t cpu_pal_freq;
    uint32_t cpu_wram_init;
    uint8_t  cpu_alt_poll;
    uint8_t  _pad1[3];
    uint32_t smp_ntsc_freq;
    uint32_t smp_pal_freq;
};

/* ---- Host singleton state (one active core per process) ---- */
#define LH_MAX_OPTIONS 128

struct lh_option {
    char *key;
    char *val;
};

static struct {
    void *dl;
    bool loaded;
    bool initialized;
    bool is_libsnes;

    /* libretro v1 symbols */
    void (*retro_init)(void);
    void (*retro_deinit)(void);
    unsigned (*retro_api_version)(void);
    void (*retro_get_system_info)(struct retro_system_info *);
    void (*retro_get_system_av_info)(struct retro_system_av_info *);
    void (*retro_set_environment)(retro_environment_t);
    void (*retro_set_video_refresh)(retro_video_refresh_t);
    void (*retro_set_audio_sample)(retro_audio_sample_t);
    void (*retro_set_audio_sample_batch)(retro_audio_sample_batch_t);
    void (*retro_set_input_poll)(retro_input_poll_t);
    void (*retro_set_input_state)(retro_input_state_t);
    void (*retro_set_controller_port_device)(unsigned, unsigned);
    void (*retro_reset)(void);
    void (*retro_run)(void);
    size_t (*retro_serialize_size)(void);
    bool (*retro_serialize)(void *, size_t);
    bool (*retro_unserialize)(const void *, size_t);
    bool (*retro_load_game)(const struct retro_game_info *);
    void (*retro_unload_game)(void);
    void *(*retro_get_memory_data)(unsigned);
    size_t (*retro_get_memory_size)(unsigned);

    /* libsnes v1.3 symbols (bsnes v085) */
    const char *(*snes_library_id)(void);
    unsigned (*snes_library_revision_major)(void);
    unsigned (*snes_library_revision_minor)(void);
    void (*snes_set_video_refresh)(snes_video_refresh_t);
    void (*snes_set_audio_sample)(snes_audio_sample_t);
    void (*snes_set_input_poll)(snes_input_poll_t);
    void (*snes_set_input_state)(snes_input_state_t);
    void (*snes_set_controller_port_device)(bool, unsigned);
    void (*snes_init)(void);
    void (*snes_term)(void);
    void (*snes_power)(void);
    void (*snes_reset)(void);
    void (*snes_run)(void);
    unsigned (*snes_serialize_size)(void);
    bool (*snes_serialize)(uint8_t *, unsigned);
    bool (*snes_unserialize)(const uint8_t *, unsigned);
    bool (*snes_load_cartridge_normal)(const char *, const uint8_t *, unsigned);
    void (*snes_unload_cartridge)(void);
    bool (*snes_get_region)(void);
    uint8_t *(*snes_get_memory_data)(unsigned);
    unsigned (*snes_get_memory_size)(unsigned);
    char libsnes_ver_buf[64];

    /* Optional SMEDIT debug symbols */
    int (*smedit_debug_api_version)(void);
    int (*smedit_debug_get_cpu_state)(struct smedit_debug_cpu_state *);
    int (*smedit_debug_step_instruction)(void);
    int (*smedit_debug_read_bus)(uint32_t address, void *data, int size);
    int smedit_api_ver;

    /* Configuration */
    struct lh_option options[LH_MAX_OPTIONS];
    int num_options;
    char sys_dir[1024];
    char save_dir[1024];
    char core_path[1024];

    /* Runtime I/O */
    uint16_t buttons[4];
    int capture_video;
    int capture_audio;
    unsigned pixel_format;

    uint8_t *rgb_buf;
    size_t rgb_cap;
    unsigned video_w;
    unsigned video_h;

    int16_t *audio_buf;
    size_t audio_cap_frames;
    size_t audio_frames;

    struct retro_system_info sys_info;
    struct retro_system_av_info av_info;

    /* Memory map fallback pointers */
    uint8_t *map_wram;
    size_t map_wram_size;
    uint8_t *map_sram;
    size_t map_sram_size;

    char last_error[512];
} G;

static void lh_set_error(const char *msg) {
    if (!msg) msg = "unknown error";
    snprintf(G.last_error, sizeof(G.last_error), "%s", msg);
}

static void lh_log_noop(int level, const char *fmt, ...) {
    (void)level;
    (void)fmt;
}

static const char *lh_find_option(const char *key) {
    if (!key) return NULL;
    for (int i = 0; i < G.num_options; i++) {
        if (strcmp(G.options[i].key, key) == 0) {
            return G.options[i].val;
        }
    }
    return NULL;
}

static void lh_capture_memory_maps(const struct retro_memory_map *mmap) {
    if (!mmap || !mmap->descriptors) return;
    for (unsigned i = 0; i < mmap->num_descriptors; i++) {
        const struct retro_memory_descriptor *d = &mmap->descriptors[i];
        if (!d->ptr || d->len == 0) continue;
        uint8_t *base = (uint8_t *)d->ptr + d->offset;
        if (d->start == 0x7E0000 && d->len >= 0x20000) {
            G.map_wram = base;
            G.map_wram_size = d->len;
        } else if (d->start == 0x700000 && d->len >= 0x800 && !G.map_sram) {
            G.map_sram = base;
            G.map_sram_size = d->len;
        }
    }
}

static bool cb_environment(unsigned cmd, void *data) {
    switch (cmd) {
        case RETRO_ENVIRONMENT_SET_PIXEL_FORMAT:
            if (data) {
                G.pixel_format = *(const unsigned *)data;
                return true;
            }
            return false;
        case RETRO_ENVIRONMENT_GET_SYSTEM_DIRECTORY:
            if (data) *(const char **)data = G.sys_dir[0] ? G.sys_dir : ".";
            return true;
        case RETRO_ENVIRONMENT_GET_SAVE_DIRECTORY:
            if (data) *(const char **)data = G.save_dir[0] ? G.save_dir : ".";
            return true;
        case RETRO_ENVIRONMENT_GET_CORE_ASSETS_DIRECTORY:
            if (data) *(const char **)data = G.sys_dir[0] ? G.sys_dir : ".";
            return true;
        case RETRO_ENVIRONMENT_GET_LIBRETRO_PATH:
            if (data) *(const char **)data = G.core_path;
            return true;
        case RETRO_ENVIRONMENT_GET_CAN_DUPE:
            if (data) *(bool *)data = true;
            return true;
        case RETRO_ENVIRONMENT_GET_OVERSCAN:
            if (data) *(bool *)data = false;
            return true;
        case RETRO_ENVIRONMENT_GET_VARIABLE: {
            if (!data) return false;
            struct retro_variable *var = (struct retro_variable *)data;
            const char *val = lh_find_option(var->key);
            if (val) {
                var->value = val;
                return true;
            }
            var->value = NULL;
            return false;
        }
        case RETRO_ENVIRONMENT_GET_VARIABLE_UPDATE:
            if (data) *(bool *)data = false;
            return true;
        case RETRO_ENVIRONMENT_GET_CORE_OPTIONS_VERSION:
            if (data) *(unsigned *)data = 0;
            return true;
        case RETRO_ENVIRONMENT_GET_MESSAGE_INTERFACE_VERSION:
            if (data) *(unsigned *)data = 0;
            return true;
        case RETRO_ENVIRONMENT_GET_INPUT_BITMASKS:
            return true;
        case RETRO_ENVIRONMENT_GET_INPUT_DEVICE_CAPABILITIES:
            if (data) *(uint64_t *)data = (1ULL << RETRO_DEVICE_JOYPAD);
            return true;
        case RETRO_ENVIRONMENT_GET_AUDIO_VIDEO_ENABLE:
            if (data) {
                int mask = 0;
                if (G.capture_video) mask |= 1;
                if (G.capture_audio) mask |= 2;
                *(int *)data = mask;
            }
            return true;
        case RETRO_ENVIRONMENT_GET_LOG_INTERFACE:
            if (data) ((struct retro_log_callback *)data)->log = lh_log_noop;
            return true;
        case RETRO_ENVIRONMENT_SET_MEMORY_MAPS:
            if (data) lh_capture_memory_maps((const struct retro_memory_map *)data);
            return true;
        case RETRO_ENVIRONMENT_SET_SYSTEM_AV_INFO:
            if (data) G.av_info = *(const struct retro_system_av_info *)data;
            return true;
        case RETRO_ENVIRONMENT_SET_GEOMETRY:
            if (data) G.av_info.geometry = *(const struct retro_game_geometry *)data;
            return true;
        case RETRO_ENVIRONMENT_SET_ROTATION:
        case RETRO_ENVIRONMENT_SET_MESSAGE:
        case RETRO_ENVIRONMENT_SET_PERFORMANCE_LEVEL:
        case RETRO_ENVIRONMENT_SET_INPUT_DESCRIPTORS:
        case RETRO_ENVIRONMENT_SET_VARIABLES:
        case RETRO_ENVIRONMENT_SET_SUPPORT_NO_GAME:
        case RETRO_ENVIRONMENT_SET_CONTROLLER_INFO:
        case RETRO_ENVIRONMENT_SET_SUBSYSTEM_INFO:
        case RETRO_ENVIRONMENT_SET_SUPPORT_ACHIEVEMENTS:
        case RETRO_ENVIRONMENT_SET_SERIALIZATION_QUIRKS:
        case RETRO_ENVIRONMENT_SET_CORE_OPTIONS:
        case RETRO_ENVIRONMENT_SET_CORE_OPTIONS_INTL:
        case RETRO_ENVIRONMENT_SET_CORE_OPTIONS_DISPLAY:
        case RETRO_ENVIRONMENT_SET_CONTENT_INFO_OVERRIDE:
        case RETRO_ENVIRONMENT_SET_CORE_OPTIONS_V2:
        case RETRO_ENVIRONMENT_SET_CORE_OPTIONS_V2_INTL:
        case RETRO_ENVIRONMENT_SET_CORE_OPTIONS_UPDATE_DISPLAY_CALLBACK:
            return true;
        default:
            return false;
    }
}

static void cb_video_refresh(const void *data, unsigned width, unsigned height, size_t pitch) {
    if (!G.capture_video || !data || width == 0 || height == 0) return;
    size_t needed = (size_t)width * (size_t)height * 3;
    if (needed > G.rgb_cap) {
        uint8_t *next = (uint8_t *)realloc(G.rgb_buf, needed);
        if (!next) return;
        G.rgb_buf = next;
        G.rgb_cap = needed;
    }
    G.video_w = width;
    G.video_h = height;

    const uint8_t *src_bytes = (const uint8_t *)data;
    uint8_t *dst = G.rgb_buf;
    if (G.pixel_format == RETRO_PIXEL_FORMAT_XRGB8888) {
        for (unsigned y = 0; y < height; y++) {
            const uint32_t *row = (const uint32_t *)(src_bytes + (size_t)y * pitch);
            for (unsigned x = 0; x < width; x++) {
                uint32_t p = row[x];
                *dst++ = (uint8_t)((p >> 16) & 0xFF);
                *dst++ = (uint8_t)((p >> 8) & 0xFF);
                *dst++ = (uint8_t)(p & 0xFF);
            }
        }
    } else if (G.pixel_format == RETRO_PIXEL_FORMAT_RGB565) {
        for (unsigned y = 0; y < height; y++) {
            const uint16_t *row = (const uint16_t *)(src_bytes + (size_t)y * pitch);
            for (unsigned x = 0; x < width; x++) {
                uint16_t p = row[x];
                uint8_t r = (uint8_t)((p >> 11) & 0x1F);
                uint8_t g = (uint8_t)((p >> 5) & 0x3F);
                uint8_t b = (uint8_t)(p & 0x1F);
                *dst++ = (uint8_t)((r << 3) | (r >> 2));
                *dst++ = (uint8_t)((g << 2) | (g >> 4));
                *dst++ = (uint8_t)((b << 3) | (b >> 2));
            }
        }
    } else {
        /* 0RGB1555 */
        for (unsigned y = 0; y < height; y++) {
            const uint16_t *row = (const uint16_t *)(src_bytes + (size_t)y * pitch);
            for (unsigned x = 0; x < width; x++) {
                uint16_t p = row[x];
                uint8_t r = (uint8_t)((p >> 10) & 0x1F);
                uint8_t g = (uint8_t)((p >> 5) & 0x1F);
                uint8_t b = (uint8_t)(p & 0x1F);
                *dst++ = (uint8_t)((r << 3) | (r >> 2));
                *dst++ = (uint8_t)((g << 3) | (g >> 2));
                *dst++ = (uint8_t)((b << 3) | (b >> 2));
            }
        }
    }
}

static void lh_ensure_audio(size_t extra_frames) {
    size_t needed = G.audio_frames + extra_frames;
    if (needed <= G.audio_cap_frames) return;
    size_t cap = G.audio_cap_frames ? G.audio_cap_frames * 2 : 4096;
    while (cap < needed) cap *= 2;
    int16_t *next = (int16_t *)realloc(G.audio_buf, cap * 2 * sizeof(int16_t));
    if (!next) return;
    G.audio_buf = next;
    G.audio_cap_frames = cap;
}

static void cb_audio_sample(int16_t left, int16_t right) {
    if (!G.capture_audio) return;
    lh_ensure_audio(1);
    if (G.audio_frames < G.audio_cap_frames) {
        G.audio_buf[G.audio_frames * 2] = left;
        G.audio_buf[G.audio_frames * 2 + 1] = right;
        G.audio_frames++;
    }
}

static size_t cb_audio_sample_batch(const int16_t *data, size_t frames) {
    if (!G.capture_audio || !data || frames == 0) return frames;
    lh_ensure_audio(frames);
    if (G.audio_frames + frames <= G.audio_cap_frames) {
        memcpy(G.audio_buf + G.audio_frames * 2, data, frames * 2 * sizeof(int16_t));
        G.audio_frames += frames;
    }
    return frames;
}

static void cb_input_poll(void) {}

static int16_t cb_input_state(unsigned port, unsigned device, unsigned index, unsigned id) {
    (void)index;
    if (port >= 4) return 0;
    if ((device & 0xFF) != RETRO_DEVICE_JOYPAD) return 0;
    if (id == RETRO_DEVICE_ID_JOYPAD_MASK) return (int16_t)G.buttons[port];
    return id < 16 ? (int16_t)((G.buttons[port] >> id) & 1) : 0;
}

/* libsnes v1.3 callbacks forwarding into the shared host buffers */
static void cb_snes_video_refresh(const uint16_t *data, unsigned width, unsigned height) {
    if (!G.capture_video || !data || width == 0 || height == 0) return;
    /* libsnes buffer stride is 1024 uint16_t (non-interlaced) or 512 uint16_t (interlaced). */
    size_t pitch = (height > 239) ? (512 * sizeof(uint16_t)) : (1024 * sizeof(uint16_t));
    G.pixel_format = RETRO_PIXEL_FORMAT_0RGB1555;
    cb_video_refresh(data, width, height, pitch);
}

static void cb_snes_audio_sample(uint16_t left, uint16_t right) {
    cb_audio_sample((int16_t)left, (int16_t)right);
}

static int16_t cb_snes_input_state(bool port, unsigned device, unsigned index, unsigned id) {
    return cb_input_state(port ? 1U : 0U, device, index, id);
}

/* Direct SNES::Interface C++ vtable shim for lsnes-patched bsnes v085 libsnes.so
 * (lsnes patch 0001 leaves SNES::interface == NULL for the frontend to bind). */
static void cb_bsnes_iface_video_refresh(
    void *self, const uint32_t *data, bool hires, bool interlace, bool overscan
) {
    (void)self;
    if (!G.capture_video || !data) return;
    unsigned width = hires ? 512U : 256U;
    unsigned height = overscan ? 239U : 224U;
    unsigned pitch = 1024U >> (interlace ? 1U : 0U);
    if (interlace) height <<= 1;
    data += 9U * 1024U; /* skip front porch, matching libsnes.cpp */

    size_t needed = (size_t)width * (size_t)height * 3;
    if (needed > G.rgb_cap) {
        uint8_t *next = (uint8_t *)realloc(G.rgb_buf, needed);
        if (!next) return;
        G.rgb_buf = next;
        G.rgb_cap = needed;
    }
    G.video_w = width;
    G.video_h = height;

    uint8_t *dst = G.rgb_buf;
    for (unsigned y = 0; y < height; y++) {
        const uint32_t *sp = data + (size_t)y * (size_t)pitch;
        for (unsigned x = 0; x < width; x++) {
            uint32_t p = sp[x];
            /* SNES native PPU word: {llll bbbbb ggggg rrrrr} */
            unsigned l = (p >> 15) & 0x0FU;
            unsigned b5 = ((p >> 10) & 0x1FU) * l;
            unsigned g5 = ((p >> 5) & 0x1FU) * l;
            unsigned r5 = (p & 0x1FU) * l;
            unsigned ar = (r5 + 7U) / 15U;
            unsigned ag = (g5 + 7U) / 15U;
            unsigned ab = (b5 + 7U) / 15U;
            *dst++ = (uint8_t)((ar << 3) | (ar >> 2));
            *dst++ = (uint8_t)((ag << 3) | (ag >> 2));
            *dst++ = (uint8_t)((ab << 3) | (ab >> 2));
        }
    }
}

static void cb_bsnes_iface_audio_sample(void *self, int16_t left, int16_t right) {
    (void)self;
    cb_audio_sample(left, right);
}

static int16_t cb_bsnes_iface_input_poll(
    void *self, bool port, unsigned device, unsigned index, unsigned id
) {
    (void)self;
    return cb_input_state(port ? 1U : 0U, device, index, id);
}

static void cb_bsnes_iface_message(void *self, const void *text) {
    (void)self;
    (void)text;
}

static long cb_bsnes_iface_current_time(void *self) {
    (void)self;
    return 1000000000L; /* matches lsnes default starttime.second */
}

static long cb_bsnes_iface_random_seed(void *self) {
    (void)self;
    return 0L;
}

static void cb_bsnes_iface_notify_latched(void *self) {
    (void)self;
}

static void *G_bsnes_iface_vtable[8] = {
    (void *)cb_bsnes_iface_video_refresh,
    (void *)cb_bsnes_iface_audio_sample,
    (void *)cb_bsnes_iface_input_poll,
    NULL, /* path(): populated from _ZN9Interface4path... if present */
    (void *)cb_bsnes_iface_message,
    (void *)cb_bsnes_iface_current_time,
    (void *)cb_bsnes_iface_random_seed,
    (void *)cb_bsnes_iface_notify_latched,
};

struct bsnes_iface_obj {
    void **vptr;
};

static struct bsnes_iface_obj G_bsnes_iface = { G_bsnes_iface_vtable };

static bool lh_option_truthy(const char *key, bool fallback) {
    const char *v = lh_find_option(key);
    if (!v) return fallback;
    if (strcmp(v, "1") == 0 || strcmp(v, "true") == 0 || strcmp(v, "TRUE") == 0 ||
        strcmp(v, "on") == 0 || strcmp(v, "ON") == 0 || strcmp(v, "enabled") == 0) {
        return true;
    }
    if (strcmp(v, "0") == 0 || strcmp(v, "false") == 0 || strcmp(v, "FALSE") == 0 ||
        strcmp(v, "off") == 0 || strcmp(v, "OFF") == 0 || strcmp(v, "disabled") == 0) {
        return false;
    }
    return fallback;
}

/* ---- Public C API ---- */

LH_API void lh_clear_options(void) {
    for (int i = 0; i < G.num_options; i++) {
        free(G.options[i].key);
        free(G.options[i].val);
    }
    G.num_options = 0;
}

LH_API int lh_set_option(const char *key, const char *val) {
    if (!key || !val) return 0;
    for (int i = 0; i < G.num_options; i++) {
        if (strcmp(G.options[i].key, key) == 0) {
            free(G.options[i].val);
            G.options[i].val = strdup(val);
            return 1;
        }
    }
    if (G.num_options >= LH_MAX_OPTIONS) return 0;
    G.options[G.num_options].key = strdup(key);
    G.options[G.num_options].val = strdup(val);
    G.num_options++;
    return 1;
}

LH_API void lh_set_dirs(const char *sys_dir, const char *save_dir) {
    if (sys_dir) snprintf(G.sys_dir, sizeof(G.sys_dir), "%s", sys_dir);
    if (save_dir) snprintf(G.save_dir, sizeof(G.save_dir), "%s", save_dir);
}

LH_API void lh_close(void) {
    if (G.is_libsnes) {
        if (G.loaded && G.snes_unload_cartridge) {
            G.snes_unload_cartridge();
        }
        G.loaded = false;
        if (G.initialized && G.snes_term) {
            G.snes_term();
        }
        G.initialized = false;
    } else {
        if (G.loaded && G.retro_unload_game) {
            G.retro_unload_game();
        }
        G.loaded = false;
        if (G.initialized && G.retro_deinit) {
            G.retro_deinit();
        }
        G.initialized = false;
    }
    if (G.dl) {
        dlclose(G.dl);
        G.dl = NULL;
    }
    G.is_libsnes = false;
    free(G.rgb_buf);
    G.rgb_buf = NULL;
    G.rgb_cap = 0;
    G.video_w = 0;
    G.video_h = 0;
    free(G.audio_buf);
    G.audio_buf = NULL;
    G.audio_cap_frames = 0;
    G.audio_frames = 0;
    G.map_wram = NULL;
    G.map_wram_size = 0;
    G.map_sram = NULL;
    G.map_sram_size = 0;
    G.smedit_api_ver = 0;
    memset(G.buttons, 0, sizeof(G.buttons));
    G.retro_init = NULL;
    G.retro_deinit = NULL;
    G.retro_run = NULL;
    G.retro_unload_game = NULL;
    G.snes_init = NULL;
    G.snes_term = NULL;
    G.snes_run = NULL;
    G.snes_unload_cartridge = NULL;
}

#define LOAD_SYM(name) do { \
    *(void **)(&G.name) = dlsym(G.dl, #name); \
    if (!G.name) { \
        lh_set_error("missing symbol: " #name); \
        lh_close(); \
        return 0; \
    } \
} while (0)

static int lh_open_libsnes(const void *rom_data, size_t rom_size, int boot_idle_frames) {
    G.is_libsnes = true;
    LOAD_SYM(snes_library_id);
    LOAD_SYM(snes_library_revision_major);
    LOAD_SYM(snes_library_revision_minor);
    LOAD_SYM(snes_set_video_refresh);
    LOAD_SYM(snes_set_audio_sample);
    LOAD_SYM(snes_set_input_poll);
    LOAD_SYM(snes_set_input_state);
    LOAD_SYM(snes_set_controller_port_device);
    LOAD_SYM(snes_init);
    LOAD_SYM(snes_term);
    LOAD_SYM(snes_power);
    LOAD_SYM(snes_reset);
    LOAD_SYM(snes_run);
    LOAD_SYM(snes_serialize_size);
    LOAD_SYM(snes_serialize);
    LOAD_SYM(snes_unserialize);
    LOAD_SYM(snes_load_cartridge_normal);
    LOAD_SYM(snes_unload_cartridge);
    LOAD_SYM(snes_get_region);
    LOAD_SYM(snes_get_memory_data);
    LOAD_SYM(snes_get_memory_size);

    G.snes_set_video_refresh(cb_snes_video_refresh);
    G.snes_set_audio_sample(cb_snes_audio_sample);
    G.snes_set_input_poll(cb_input_poll);
    G.snes_set_input_state(cb_snes_input_state);

    /* Bind SNES::interface when lsnes-patched bsnes v085 leaves it NULL. */
    void **snes_iface_ptr = (void **)dlsym(G.dl, "_ZN4SNES9interfaceE");
    if (snes_iface_ptr && *snes_iface_ptr == NULL) {
        G_bsnes_iface_vtable[3] = dlsym(
            G.dl, "_ZN9Interface4pathEN4SNES9Cartridge4SlotERKN4nall6stringE"
        );
        *snes_iface_ptr = &G_bsnes_iface;
    }

    /* Match lsnes deterministic defaults on patched bsnes v085 when SNES::config is exported. */
    struct bsnes_v085_config *cfg = (struct bsnes_v085_config *)dlsym(G.dl, "_ZN4SNES6configE");
    if (cfg &&
        cfg->cpu_ntsc_freq == 21477272U &&
        cfg->cpu_pal_freq == 21281370U &&
        cfg->cpu_wram_init == 0x55U &&
        cfg->smp_ntsc_freq == 24607104U) {
        cfg->random = lh_option_truthy("bsnes_v085_random", false) ? 1 : 0;
        cfg->expansion_port = 0; /* ExpansionPortDevice::None (matches lsnes) */
        cfg->cpu_alt_poll = lh_option_truthy("bsnes_v085_alt_poll_timings", false) ? 1 : 0;
    }

    G.snes_init();
    G.initialized = true;

    if (!rom_data || rom_size == 0) {
        lh_set_error("libsnes requires ROM bytes");
        lh_close();
        return 0;
    }
    if (!G.snes_load_cartridge_normal(NULL, (const uint8_t *)rom_data, (unsigned)rom_size)) {
        lh_set_error("snes_load_cartridge_normal returned false");
        lh_close();
        return 0;
    }
    G.loaded = true;

    /* Fill cartridge SRAM with 0xFF (bsnes Cartridge::load default) for clean power-on movie sync. */
    uint8_t *sram = G.snes_get_memory_data(SNES_MEMORY_CARTRIDGE_RAM);
    unsigned sram_sz = G.snes_get_memory_size(SNES_MEMORY_CARTRIDGE_RAM);
    if (sram && sram_sz > 0) {
        memset(sram, 0xFF, sram_sz);
    }
    G.snes_set_controller_port_device(false, SNES_DEVICE_JOYPAD);
    G.snes_set_controller_port_device(true, SNES_DEVICE_JOYPAD);

    memset(&G.sys_info, 0, sizeof(G.sys_info));
    G.sys_info.library_name = G.snes_library_id();
    snprintf(
        G.libsnes_ver_buf,
        sizeof(G.libsnes_ver_buf),
        "%u.%u",
        G.snes_library_revision_major(),
        G.snes_library_revision_minor()
    );
    G.sys_info.library_version = G.libsnes_ver_buf;

    memset(&G.av_info, 0, sizeof(G.av_info));
    G.av_info.geometry.base_width = 256;
    G.av_info.geometry.base_height = 224;
    G.av_info.geometry.max_width = 512;
    G.av_info.geometry.max_height = 480;
    G.av_info.timing.fps = G.snes_get_region()
        ? (21281370.0 / 425568.0)
        : (21477272.0 / 357366.0);
    G.av_info.timing.sample_rate = 32040.5;

    memset(G.buttons, 0, sizeof(G.buttons));
    for (int i = 0; i < boot_idle_frames; i++) {
        G.audio_frames = 0;
        G.snes_run();
    }
    return 1;
}

LH_API int lh_open(
    const char *core_path,
    const char *rom_path,
    const void *rom_data,
    size_t rom_size,
    int capture_video,
    int capture_audio,
    int boot_idle_frames
) {
    lh_close();
    G.last_error[0] = '\0';
    G.capture_video = capture_video ? 1 : 0;
    G.capture_audio = capture_audio ? 1 : 0;
    G.pixel_format = RETRO_PIXEL_FORMAT_0RGB1555;
    snprintf(G.core_path, sizeof(G.core_path), "%s", core_path ? core_path : "");

    G.dl = dlopen(core_path, RTLD_LAZY | RTLD_LOCAL);
    if (!G.dl) {
        lh_set_error(dlerror());
        return 0;
    }

    if (!dlsym(G.dl, "retro_init") && dlsym(G.dl, "snes_init")) {
        return lh_open_libsnes(rom_data, rom_size, boot_idle_frames);
    }

    LOAD_SYM(retro_init);
    LOAD_SYM(retro_deinit);
    LOAD_SYM(retro_api_version);
    LOAD_SYM(retro_get_system_info);
    LOAD_SYM(retro_get_system_av_info);
    LOAD_SYM(retro_set_environment);
    LOAD_SYM(retro_set_video_refresh);
    LOAD_SYM(retro_set_audio_sample);
    LOAD_SYM(retro_set_audio_sample_batch);
    LOAD_SYM(retro_set_input_poll);
    LOAD_SYM(retro_set_input_state);
    LOAD_SYM(retro_set_controller_port_device);
    LOAD_SYM(retro_reset);
    LOAD_SYM(retro_run);
    LOAD_SYM(retro_serialize_size);
    LOAD_SYM(retro_serialize);
    LOAD_SYM(retro_unserialize);
    LOAD_SYM(retro_load_game);
    LOAD_SYM(retro_unload_game);
    LOAD_SYM(retro_get_memory_data);
    LOAD_SYM(retro_get_memory_size);

    /* Probe optional SMEDIT CPU debug API */
    *(void **)(&G.smedit_debug_api_version) = dlsym(G.dl, "smedit_debug_api_version");
    *(void **)(&G.smedit_debug_get_cpu_state) = dlsym(G.dl, "smedit_debug_get_cpu_state");
    *(void **)(&G.smedit_debug_step_instruction) = dlsym(G.dl, "smedit_debug_step_instruction");
    *(void **)(&G.smedit_debug_read_bus) = dlsym(G.dl, "smedit_debug_read_bus");
    if (G.smedit_debug_api_version) {
        G.smedit_api_ver = G.smedit_debug_api_version();
    }

    memset(&G.sys_info, 0, sizeof(G.sys_info));
    G.retro_get_system_info(&G.sys_info);

    G.retro_set_environment(cb_environment);
    G.retro_init();
    G.initialized = true;

    G.retro_set_video_refresh(cb_video_refresh);
    G.retro_set_audio_sample(cb_audio_sample);
    G.retro_set_audio_sample_batch(cb_audio_sample_batch);
    G.retro_set_input_poll(cb_input_poll);
    G.retro_set_input_state(cb_input_state);

    struct retro_game_info info;
    memset(&info, 0, sizeof(info));
    info.path = rom_path;
    if (!G.sys_info.need_fullpath && rom_data && rom_size > 0) {
        info.data = rom_data;
        info.size = rom_size;
    }

    if (!G.retro_load_game(&info)) {
        lh_set_error("retro_load_game returned false");
        lh_close();
        return 0;
    }
    G.loaded = true;

    G.retro_set_controller_port_device(0, RETRO_DEVICE_JOYPAD);
    G.retro_set_controller_port_device(1, RETRO_DEVICE_JOYPAD);

    memset(&G.av_info, 0, sizeof(G.av_info));
    G.retro_get_system_av_info(&G.av_info);

    G.retro_reset();
    memset(G.buttons, 0, sizeof(G.buttons));
    for (int i = 0; i < boot_idle_frames; i++) {
        G.audio_frames = 0;
        G.retro_run();
    }
    return 1;
}

LH_API const char *lh_last_error(void) { return G.last_error; }
LH_API const char *lh_library_name(void) { return G.sys_info.library_name ? G.sys_info.library_name : ""; }
LH_API const char *lh_library_version(void) { return G.sys_info.library_version ? G.sys_info.library_version : ""; }
LH_API double lh_fps(void) { return G.av_info.timing.fps; }
LH_API double lh_sample_rate(void) { return G.av_info.timing.sample_rate; }
LH_API unsigned lh_base_width(void) { return G.av_info.geometry.base_width; }
LH_API unsigned lh_base_height(void) { return G.av_info.geometry.base_height; }

LH_API void lh_set_capture(int video, int audio) {
    G.capture_video = video ? 1 : 0;
    G.capture_audio = audio ? 1 : 0;
}

LH_API void lh_set_buttons(unsigned port, unsigned mask) {
    if (port < 4) G.buttons[port] = (uint16_t)mask;
}

LH_API void lh_power(void) {
    if (!G.loaded) return;
    memset(G.buttons, 0, sizeof(G.buttons));
    G.audio_frames = 0;
    if (G.is_libsnes) {
        if (G.snes_get_memory_data && G.snes_get_memory_size) {
            uint8_t *sram = G.snes_get_memory_data(SNES_MEMORY_CARTRIDGE_RAM);
            unsigned sram_sz = G.snes_get_memory_size(SNES_MEMORY_CARTRIDGE_RAM);
            if (sram && sram_sz > 0) memset(sram, 0xFF, sram_sz);
        }
        if (G.snes_power) G.snes_power();
    } else if (G.retro_reset) {
        G.retro_reset();
    }
}

LH_API void lh_reset(void) {
    if (!G.loaded) return;
    memset(G.buttons, 0, sizeof(G.buttons));
    G.audio_frames = 0;
    if (G.is_libsnes) {
        if (G.snes_reset) G.snes_reset();
    } else if (G.retro_reset) {
        G.retro_reset();
    }
}

static inline void lh_run_frame(void) {
    G.audio_frames = 0;
    if (G.is_libsnes) {
        G.snes_run();
    } else {
        G.retro_run();
    }
}

LH_API void lh_step(void) {
    lh_run_frame();
}

LH_API void lh_step_mask(uint16_t mask) {
    G.buttons[0] = mask;
    lh_run_frame();
}

LH_API uint8_t *lh_wram(void) {
    if (G.is_libsnes) {
        return G.snes_get_memory_data ? G.snes_get_memory_data(SNES_MEMORY_WRAM) : NULL;
    }
    void *p = G.retro_get_memory_data ? G.retro_get_memory_data(RETRO_MEMORY_SYSTEM_RAM) : NULL;
    if (p) return (uint8_t *)p;
    return G.map_wram;
}

LH_API size_t lh_wram_size(void) {
    if (G.is_libsnes) {
        return G.snes_get_memory_size ? (size_t)G.snes_get_memory_size(SNES_MEMORY_WRAM) : 0;
    }
    size_t sz = G.retro_get_memory_size ? G.retro_get_memory_size(RETRO_MEMORY_SYSTEM_RAM) : 0;
    if (sz > 0) return sz;
    return G.map_wram_size;
}

LH_API uint8_t *lh_sram(void) {
    if (G.is_libsnes) {
        return G.snes_get_memory_data ? G.snes_get_memory_data(SNES_MEMORY_CARTRIDGE_RAM) : NULL;
    }
    void *p = G.retro_get_memory_data ? G.retro_get_memory_data(RETRO_MEMORY_SAVE_RAM) : NULL;
    if (p) return (uint8_t *)p;
    return G.map_sram;
}

LH_API size_t lh_sram_size(void) {
    if (G.is_libsnes) {
        return G.snes_get_memory_size ? (size_t)G.snes_get_memory_size(SNES_MEMORY_CARTRIDGE_RAM) : 0;
    }
    size_t sz = G.retro_get_memory_size ? G.retro_get_memory_size(RETRO_MEMORY_SAVE_RAM) : 0;
    if (sz > 0) return sz;
    return G.map_sram_size;
}

LH_API void lh_step_read_u16(uint16_t mask, const uint32_t *addrs, int n_addrs, uint16_t *out) {
    G.buttons[0] = mask;
    lh_run_frame();
    const uint8_t *ram = lh_wram();
    if (!ram) return;
    for (int i = 0; i < n_addrs; i++) {
        uint32_t a = addrs[i];
        out[i] = (uint16_t)ram[a] | ((uint16_t)ram[a + 1] << 8);
    }
}

LH_API size_t lh_state_size(void) {
    if (!G.loaded) return 0;
    if (G.is_libsnes) {
        return G.snes_serialize_size ? (size_t)G.snes_serialize_size() : 0;
    }
    return G.retro_serialize_size ? G.retro_serialize_size() : 0;
}

LH_API int lh_save(void *out, size_t size) {
    if (!G.loaded) return 0;
    if (G.is_libsnes) {
        return (G.snes_serialize && G.snes_serialize((uint8_t *)out, (unsigned)size)) ? 1 : 0;
    }
    if (!G.retro_serialize) return 0;
    return G.retro_serialize(out, size) ? 1 : 0;
}

LH_API int lh_restore(const void *data, size_t size) {
    if (!G.loaded) return 0;
    if (G.is_libsnes) {
        return (G.snes_unserialize && G.snes_unserialize((const uint8_t *)data, (unsigned)size)) ? 1 : 0;
    }
    if (!G.retro_unserialize) return 0;
    return G.retro_unserialize(data, size) ? 1 : 0;
}

LH_API int lh_rollout_u16(
    const void *state, size_t state_size,
    const uint16_t *masks, int cycle_len, int frames,
    const uint32_t *addrs, int n_addrs, uint16_t *out
) {
    if (state && !lh_restore(state, state_size)) return 0;
    const uint8_t *ram = lh_wram();
    if (!ram) return 0;
    for (int f = 0; f < frames; f++) {
        G.buttons[0] = masks[f % cycle_len];
        lh_run_frame();
        uint16_t *row = out + (size_t)f * (size_t)n_addrs;
        for (int i = 0; i < n_addrs; i++) {
            uint32_t a = addrs[i];
            row[i] = (uint16_t)ram[a] | ((uint16_t)ram[a + 1] << 8);
        }
    }
    return 1;
}

LH_API const uint8_t *lh_rgb_ptr(void) { return G.rgb_buf; }
LH_API unsigned lh_rgb_width(void) { return G.video_w; }
LH_API unsigned lh_rgb_height(void) { return G.video_h; }
LH_API const int16_t *lh_audio_ptr(void) { return G.audio_buf; }
LH_API size_t lh_audio_frames(void) { return G.audio_frames; }

/* ---- Optional SMEDIT CPU debug wrappers ---- */
LH_API int lh_smedit_debug_version(void) { return G.smedit_api_ver; }

LH_API int lh_smedit_get_cpu_state(struct smedit_debug_cpu_state *out) {
    if (!G.smedit_debug_get_cpu_state || !out) return 0;
    out->struct_size = (uint32_t)sizeof(*out);
    return G.smedit_debug_get_cpu_state(out);
}

LH_API int lh_smedit_step_instruction(void) {
    if (!G.smedit_debug_step_instruction) return -1;
    return G.smedit_debug_step_instruction();
}

LH_API int lh_smedit_read_bus(uint32_t address, void *data, int size) {
    if (!G.smedit_debug_read_bus) return 0;
    return G.smedit_debug_read_bus(address, data, size);
}
