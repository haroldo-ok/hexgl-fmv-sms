/* HexGL — Sega Master System FMV port (test build: one track + player ship).
 *
 * The track is a pre-rendered, simulation-indexed video (smsvideo): the ship's
 * physics produce a play position `pos`, and the road stream is *seeked* to it —
 * hold accelerate and the road rushes past; release and it coasts to a stop.
 * The video is an OUTPUT of the sim, never a clock. The player ship is drawn as
 * pre-rendered hardware sprites over the streamed road.
 */
#include "SMSlib.h"
#include "smsvideo.h"
#include "ship_data.h"

/* ---- exposed globals (nameable from the smstest harness) ---- */
unsigned int  pos;        /* current video position (posf >> 5)         */
unsigned int  posf;       /* fractional position, 11.5 (holds 0..2047)  */
unsigned int  speed;      /* throttle / velocity, 11.5 (positions/frame) */
int           shipx;      /* ship centre, screen x                       */
unsigned char bank;       /* ship sprite frame 0..4 (hard-L .. hard-R)   */
signed char   lean;       /* steering accumulator that drives `bank`     */
unsigned char wrapped;    /* set the frame the loop wraps past the end   */

/* ---- tuning (11.5 fixed: 32 = 1.0 position/frame) ---- */
#define MAXSPD   32       /* 1.0 position / frame at full throttle       */
#define ACCEL    1
#define FRICTION 1
#define STEER    3
#define SHIPX_MIN 58
#define SHIPX_MAX 198
#define SHIP_Y    118     /* top of the ship sprite block (px)           */

static const unsigned char blank_tile[32] = {0};

static void draw_ship(void)
{
    unsigned char ty, tx;
    unsigned int base = (unsigned int)bank * SHIP_TILES_PER_FRAME;
    int x0 = shipx - (SHIP_W / 2);
    SMS_initSprites();
    for (ty = 0; ty < SHIP_TH; ty++)
        for (tx = 0; tx < SHIP_TW; tx++)
            SMS_addSprite(x0 + tx * 8, SHIP_Y + ty * 8,
                          base + ty * SHIP_TW + tx);
    SMS_finalizeSprites();
}

static void update_input(void)
{
    unsigned short keys = SMS_getKeysStatus();

    /* throttle: Button 1 (or Up) accelerates, else friction bleeds to zero */
    if (keys & (PORT_A_KEY_1 | PORT_A_KEY_UP)) {
        speed += ACCEL;
        if (speed > MAXSPD) speed = MAXSPD;
    } else {
        speed = (speed > FRICTION) ? speed - FRICTION : 0;
    }

    /* steering: move ship laterally + bank the sprite (every frame) */
    if (keys & PORT_A_KEY_LEFT) {
        shipx -= STEER;  if (lean > -6) lean--;
    } else if (keys & PORT_A_KEY_RIGHT) {
        shipx += STEER;  if (lean < 6) lean++;
    } else {
        if (lean > 0) lean--; else if (lean < 0) lean++;
    }
    if (shipx < SHIPX_MIN) shipx = SHIPX_MIN;
    if (shipx > SHIPX_MAX) shipx = SHIPX_MAX;

    if (lean <= -4)      bank = 0;
    else if (lean < 0)   bank = 1;
    else if (lean >= 4)  bank = 4;
    else if (lean > 0)   bank = 3;
    else                 bank = 2;
}

/* Advance the video position from the sim. Called only when the tile decoder is
 * idle, so a heavy position that needs two VBlanks pauses the advance for a
 * frame instead of forcing >24 tile uploads into a single VBlank. */
static void advance_video(void)
{
    posf += speed;
    wrapped = 0;
    if ((posf >> 5) >= VID_FRAMES) {
        posf -= (unsigned int)VID_FRAMES << 5;
        wrapped = 1;
    }
    pos = posf >> 5;
}

void main(void)
{
    SMS_init();
    SMS_displayOff();
    SMS_useFirstHalfTilesforSprites(1);      /* sprites index tiles 0..255   */

    smsvideo_load_palette();                 /* road BG palette              */
    SMS_loadSpritePalette(ship_palette);     /* ship sprite palette          */
    SMS_loadTiles(ship_tiles, 0, SHIP_NFRAMES * SHIP_TILES_PER_FRAME * 32);
    SMS_loadTiles(blank_tile, BLANK_TILE, 32);
    smsvideo_build_tilemap();

    pos = 0; posf = 0; speed = 0;
    shipx = 128; lean = 0; bank = 2; wrapped = 0;
    smsvideo_seek(0);                        /* first road frame, display off */

    SMS_setBackdropColor(0);
    SMS_displayOn();

    for (;;) {
        update_input();                      /* keys -> speed, steering       */
        draw_ship();                         /* build sprite list in RAM      */
        SMS_waitForVBlank();
        SMS_copySpritestoSAT();              /* push sprites first            */
        if (wrapped) {                       /* lap wrap: seek with display off */
            wrapped = 0;
            SMS_displayOff();
            smsvideo_seek(pos);
            SMS_displayOn();
        } else if (smsvideo_busy) {
            smsvideo_step();                 /* finish this position (2nd VBlank) */
        } else {
            advance_video();                 /* posf += speed -> pos          */
            if (!wrapped && pos != smsvideo_shown_pos) {
                unsigned int nxt = smsvideo_shown_pos + 1;
                if (nxt >= VID_FRAMES) nxt = 0;
                smsvideo_begin_delta(nxt);   /* up to 24 tiles now,           */
                smsvideo_step();             /* the rest next VBlank if needed */
            }
        }
    }
}

SMS_EMBED_SEGA_ROM_HEADER(9991, 0);
SMS_EMBED_SDSC_HEADER_AUTO_DATE(1, 0, "Claude", "HexGL-SMS",
                                "HexGL FMV port test: one track + ship");
