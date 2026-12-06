SDK ?= ../veranda/build/sdk
OTTERVEX ?= OtterVex
PYTHON ?= python3
OUT := build
APP := $(OUT)/boing.cvt
LIB := $(OUT)/ottervex.lib
MODULES := core vertex stripdata math target clear buffer line plot clip clip_edge triangle tri_clip triangle_wire strip strip_wire strip3d project near mesh transform shape video sine rows
OBJECTS := $(addprefix $(OUT)/lib/,$(addsuffix .o,$(MODULES)))
TABLE_DIR := $(OUT)/ottervex-tables
TABLES := $(addprefix $(TABLE_DIR)/,tables_const.inc tab_mul.inc tab_sine.inc tab_sin16.inc tab_proj.inc tab_line.inc tab_rows.inc tab_trecip.inc)
INCLUDES := $(wildcard $(OTTERVEX)/lib/src/*.inc) $(wildcard $(OTTERVEX)/lib/inc/*.inc)
MCP_PYTHON ?= $(abspath ../veranda-mcp/.venv/bin/python)

all: $(APP)

$(TABLES) &: $(OTTERVEX)/lib/src/gen_tables.py
	mkdir -p $(TABLE_DIR)
	$(PYTHON) -I -B $< $(TABLE_DIR)/tables_const.inc

$(OUT)/sphere.inc $(OUT)/geometry.inc $(OUT)/scene.inc $(OUT)/icon.txt &: tools/assets.py $(OTTERVEX)/demos/asm/sphere.s
	mkdir -p $(OUT)
	$(PYTHON) -I -B tools/assets.py "$(OTTERVEX)" $(OUT)

$(OUT)/lib/%.o: $(OTTERVEX)/lib/src/%.s $(INCLUDES) $(TABLES)
	mkdir -p $(OUT)/lib
	ca65 --cpu 65C02 -g -I $(OTTERVEX)/lib/src -I $(OTTERVEX)/lib/inc -I $(TABLE_DIR) -D SCREEN_W=256 -D SCREEN_H=200 -o $@ $<

$(LIB): $(OBJECTS)
	rm -f $@
	ar65 a $@ $(OBJECTS)

$(OUT)/main.o: main.s $(OUT)/sphere.inc $(OUT)/geometry.inc $(OUT)/scene.inc
	ca65 --cpu 65C02 -g -I $(SDK)/include -I $(OTTERVEX)/lib/inc -I $(OUT) -l $(OUT)/boing.lst -o $@ $<

$(OUT)/boing.bin: $(OUT)/main.o $(LIB) app.cfg
	ld65 -C app.cfg -m $(OUT)/boing.map -Ln $(OUT)/boing.sym -o $@ $(OUT)/main.o $(LIB) $(SDK)/lib/veranda.lib

$(APP): $(OUT)/boing.bin app.hdr $(OUT)/icon.txt
	$(PYTHON) -I -B $(SDK)/tools/vpack.py --load 0x0801 -o "$(OUT)/Veranda Boing.cvt" app.hdr $(OUT)/boing.bin
	cp "$(OUT)/Veranda Boing.cvt" "$@"

test: all
	$(MCP_PYTHON) -B tools/validate.py

gif: all
	$(MCP_PYTHON) -B tools/record.py

.PHONY: all test gif
