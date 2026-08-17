/* smsvideo — runtime player. See smsvideo.h. */
#include "SMSlib.h"
#include "smsvideo.h"

unsigned int smsvideo_shown_pos = 0xffff;

/* Deltas are small; stage one in RAM so the decode loop pages the frame bank
 * in once, then only switches banks when a tile's own bank changes (roughly
 * once per delta instead of twice per tile). */
static unsigned char dbuf[VID_MAXDELTA + 4];

void smsvideo_load_palette(void)
{
    SMS_loadBGPalette(bg_palette);
}

void smsvideo_build_tilemap(void)
{
    unsigned char x, y;
    unsigned int tile = CELL_TILE0;
    for (y = 0; y < 24; y++) {
        SMS_setNextTileatXY(0, y);
        if (y >= WIN_TILE_Y && y < WIN_TILE_Y + VID_TH) {
            for (x = 0; x < 32; x++) {
                if (x >= WIN_TILE_X && x < WIN_TILE_X + VID_TW)
                    SMS_setTile(tile++);       /* road cell: private slot */
                else
                    SMS_setTile(BLANK_TILE);
            }
        } else {
            for (x = 0; x < 32; x++) SMS_setTile(BLANK_TILE);
        }
    }
}

void smsvideo_apply_delta(unsigned int pos)
{
    const unsigned char *p;
    unsigned int cell = 0;
    unsigned char cur_bank = 0xff;
    unsigned char n;
    unsigned int i, len;

    SMS_mapROMBank(frame_bank[pos]);
    {   /* copy the delta out of the paged window before we touch other banks */
        const unsigned char *src = (const unsigned char *)frame_ofs[pos];
        len = (unsigned int)(frame_ofs[pos + 1] - frame_ofs[pos]);
        if (pos + 1 >= VID_FRAMES || frame_bank[pos + 1] != frame_bank[pos] ||
            len > sizeof dbuf)
            len = sizeof dbuf;
        for (i = 0; i < len; i++) dbuf[i] = src[i];
    }
    p = dbuf;
    for (;;) {
        unsigned char skip = *p++;
        unsigned char count = *p++;
        if (skip == 255 && count == 0) { cell += 254; continue; }
        if (skip == 0 && count == 0) break;
        cell += skip;
        for (n = count; n; n--) {
            unsigned int tid = (unsigned int)p[0] | ((unsigned int)p[1] << 8);
            unsigned char tbank = (unsigned char)(DATA_BANK0 + (tid >> 9));
            p += 2;
            if (tbank != cur_bank) { cur_bank = tbank; SMS_mapROMBank(tbank); }
            SMS_loadTiles((const unsigned char *)(0x8000 + ((tid & 511) << 5)),
                          CELL_TILE0 + cell, 32);
            cell++;
        }
    }
    smsvideo_shown_pos = pos;
}

/* Full repaint of a snapshot position — writes every cell, far more than a
 * VBlank allows, so the display must be OFF. */
void smsvideo_apply_snapshot(unsigned int snap)
{
    unsigned char bank = snap_bank[snap];
    unsigned int off = snap_ofs[snap];
    unsigned int cell;
    for (cell = 0; cell < VID_CELLS; cell++) {
        unsigned int tid;
        unsigned char tbank;
        const unsigned char *p;
        SMS_mapROMBank(bank);
        p = (const unsigned char *)off;
        tid = (unsigned int)p[cell * 2] | ((unsigned int)p[cell * 2 + 1] << 8);
        tbank = (unsigned char)(DATA_BANK0 + (tid >> 9));
        SMS_mapROMBank(tbank);
        SMS_loadTiles((const unsigned char *)(0x8000 + ((tid & 511) << 5)),
                      CELL_TILE0 + cell, 32);
    }
}

/* ---- chunked forward play: apply a position's delta across >=1 VBlanks ----
 * A position may carry up to ~48 tile updates (encoder maxupd). Uploading all
 * of them in one VBlank would overrun it and tear on real hardware, so we cap
 * each VBlank at STEP_TILES and finish heavy positions on the next VBlank. The
 * decode state is resumable between calls. */
#define STEP_TILES 24

unsigned char smsvideo_busy = 0;      /* 1 while a delta is mid-apply */
static const unsigned char *d_ptr;
static unsigned int  d_cell;
static unsigned char d_run;           /* tiles left in the current RLE run */
static unsigned int  d_pos;

void smsvideo_begin_delta(unsigned int pos)
{
    const unsigned char *src;
    unsigned int i, len;
    SMS_mapROMBank(frame_bank[pos]);
    src = (const unsigned char *)frame_ofs[pos];
    len = (unsigned int)(frame_ofs[pos + 1] - frame_ofs[pos]);
    if (pos + 1 >= VID_FRAMES || frame_bank[pos + 1] != frame_bank[pos] ||
        len > sizeof dbuf)
        len = sizeof dbuf;
    for (i = 0; i < len; i++) dbuf[i] = src[i];   /* stage in RAM */
    d_ptr = dbuf; d_cell = 0; d_run = 0; d_pos = pos;
    smsvideo_busy = 1;
}

/* Apply up to STEP_TILES tile-loads of the in-progress delta. Returns 1 when the
 * delta is fully applied (smsvideo_busy cleared, shown_pos advanced). */
unsigned char smsvideo_step(void)
{
    unsigned char budget = STEP_TILES;
    unsigned char cur_bank = 0xff;        /* other code may have paged slot 2 */
    while (budget) {
        if (d_run == 0) {
            unsigned char skip = *d_ptr++;
            unsigned char count = *d_ptr++;
            if (skip == 255 && count == 0) { d_cell += 254; continue; }
            if (skip == 0 && count == 0) {
                smsvideo_busy = 0; smsvideo_shown_pos = d_pos; return 1;
            }
            d_cell += skip; d_run = count;
        }
        {
            unsigned int tid = (unsigned int)d_ptr[0] | ((unsigned int)d_ptr[1] << 8);
            unsigned char tbank = (unsigned char)(DATA_BANK0 + (tid >> 9));
            d_ptr += 2;
            if (tbank != cur_bank) { cur_bank = tbank; SMS_mapROMBank(tbank); }
            SMS_loadTiles((const unsigned char *)(0x8000 + ((tid & 511) << 5)),
                          CELL_TILE0 + d_cell, 32);
            d_cell++; d_run--; budget--;
        }
    }
    return 0;                              /* budget spent; resume next VBlank */
}

void smsvideo_seek(unsigned int pos)
{
    unsigned int snap = pos / SNAPIVL;
    unsigned int p = snap * SNAPIVL;
    smsvideo_apply_snapshot(snap);
    while (p < pos) smsvideo_apply_delta(++p);
    smsvideo_shown_pos = pos;
    smsvideo_busy = 0;                     /* seek fully repainted; nothing pending */
}
