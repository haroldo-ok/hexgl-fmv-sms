# HexGL-SMS — banked build: code in banks 0/1, pre-rendered road video in 2..
DEVKIT ?= $(HOME)/.devkitsms
PROG   := hexgl

CC     := sdcc
CFLAGS := -mz80 -I$(DEVKIT)/include -Igen -I. \
          --peep-file $(DEVKIT)/include/peep-rules.txt --max-allocs-per-node 20000
LDFLAGS:= -mz80 --no-std-crt0 --data-loc 0xC000
OBJS   := main.rel smsvideo.rel video_data.rel ship_data.rel

# --- video window / encoder knobs ---
VW := 256
VH := 96
VN := 1120
ENC := python3 smsvideo.py encode --frames frames.bin --w $(VW) --h $(VH) \
       --nframes $(VN) --tile-y 6 --cell-tile0 64 --blank-tile 60 --data-bank0 2 \
       --snapivl 6 --thresh 6 --maxupd 48 --palette pal.bin --out gen

all: $(PROG).sms

# 1) offline assets --------------------------------------------------------
# frames.bin / pal.bin are the REAL HexGL Cityscape footage produced by the
# capture pipeline in capture/ (headless-gl renders HexGL's own r53 track meshes
# CEL-SHADED — 2-band toon ramp + inverted-hull outlines, no textures — along the
# traced centreline; whole lap, 1120 frames -> ~2.2 MB data in a 4 MB ROM).
capture:
	cd capture && xvfb-run -a -s "-ac -screen 0 1280x1024x24 +extension GLX +render -noreset" \
	  node capture.js --frames $(VN) --span 1.0 --lookup 9 --outline 3 --bands 2 \
	  --rw 640 --rh 360 --croph 240 --outw $(VW) --outh $(VH) --out cel2o_1120.bin --preview preview_cel
	cd capture && python3 quantize_frames.py --in cel2o_1120.bin --nframes $(VN) \
	  --out ../frames.bin --pal ../pal.bin --preview preview_cel --blur 0.4
gen/ship_data.h gen/ship_data.c: tools/render_ship.py
	python3 tools/render_ship.py

# 2) encode the road video -------------------------------------------------
gen/video_data.h gen/video_data.c gen/bank_data.bin: frames.bin pal.bin smsvideo.py
	$(ENC)
.PHONY: capture
verify: frames.bin pal.bin
	python3 smsvideo.py verify --frames frames.bin --w $(VW) --h $(VH) --nframes $(VN) --out gen

# 3) compile ---------------------------------------------------------------
main.rel: main.c gen/video_data.h gen/ship_data.h
	$(CC) $(CFLAGS) -c $< -o $@
smsvideo.rel: smsvideo.c gen/video_data.h
	$(CC) $(CFLAGS) -c $< -o $@
video_data.rel: gen/video_data.c gen/video_data.h
	$(CC) $(CFLAGS) -c $< -o $@
ship_data.rel: gen/ship_data.c gen/ship_data.h
	$(CC) $(CFLAGS) -c $< -o $@

# 4) link + splice video banks + fix header --------------------------------
$(PROG).ihx: $(OBJS)
	$(CC) -o $@ $(LDFLAGS) $(DEVKIT)/lib/crt0_sms.rel $(OBJS) $(DEVKIT)/lib/SMSlib.lib

$(PROG).sms: $(PROG).ihx gen/bank_data.bin
	$(DEVKIT)/bin/ihx2sms $(PROG).ihx $(PROG)_code.sms
	python3 mkrom.py $(PROG)_code.sms gen/bank_data.bin $@

playtest: $(PROG).sms
	$(DEVKIT)/bin/smstest $(PROG).sms tests/playtest.txt

clean:
	rm -f *.rel *.ihx *.sms *.noi *.map *.lst *.sym *.lk *.asm *.rst
.PHONY: all verify playtest clean
