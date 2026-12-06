.setcpu "65C02"
.include "veranda.inc"
.include "macros.inc"
.include "vera.inc"
VEX_SCREEN_W = 256
VEX_SCREEN_H = 200
.include "ottervex.inc"

.import _vr_pic_on, _vr_pic_off, _vr_pic_back
.import __BSS_RUN__, __BSS_SIZE__
.export Start, Frame, Render, RenderDone, Clock, Key, Quit
.export ball_x, ball_y, moving_left, bounce_phase, phase_hi, paused, rendered
.export ClearStart, ClearDone, TransformStart, VerticesReady, FaceStart, FaceDone
.export sprite_buffer

SPRITE_IMAGE0 = $17400
SPRITE_IMAGE1 = $17C00
SPRITE_ATTR = $1FC08
SPRITE_SIZE = 64
DISPLAY_W = 320
DISPLAY_H = 240
BALL_RADIUS = 28
LEFT_WALL = BALL_RADIUS
RIGHT_WALL = DISPLAY_W - 1 - BALL_RADIUS
FLOOR_Y = DISPLAY_H - 1 - BALL_RADIUS - 32
PEAK_Y = 47
HORIZONTAL_SPEED = $0140
BOUNCE_PERIOD = 114
.include "geometry.inc"
SHADOW_IMAGE = $18400
SHADOW_ATTR = $1FC10
SHADOW_PALETTE = $1FA42
SHADOW_COLOR = $000
SHADOW_RADIUS = BALL_RADIUS
SHADOW_DX = 6
SHADOW_DY = -4
SHADOW_LIMIT = 4*SHADOW_RADIUS*SHADOW_RADIUS + 1

.segment "BSS"
phase_lo:       .res 2
phase_hi:       .res 2
spin_lo:        .res 2
spin_hi:        .res 2
ball_x:         .res 2
ball_y:         .res 1
moving_left:    .res 1
bounce_phase:   .res 1
ball_x_frac:    .res 1
sprite_buffer:  .res 1
sprite_x:       .res 2
sprite_y:       .res 2
clock:         .res 1
last_clock:    .res 1
elapsed:       .res 1
paused:        .res 1
menu_hidden:   .res 1
rendered:      .res 2
row:           .res 1
shadow_y:      .res 1
shadow_sum:    .res 1
shadow_left:   .res 1
faces_left:    .res 1
face_size:     .res 1

.segment "CODE"
Start:
        LoadW r0, __BSS_SIZE__
        LoadW r1, __BSS_RUN__
        jsr ClearRam
        LoadW r0, $57
        LoadW r1, $A9
        jsr ClearRam
        ; Only the sprite target is used; move the FX scratch out of the tiles.
        stz vex_scratch_addr
        lda #$F0
        sta vex_scratch_addr+1
        lda #1
        sta vex_scratch_addr+2
        php
        sei
        jsr vex_check_vram
        bcc :+
        jsr FxOff
        plp
        jmp Failed
:       jsr FxOff
        plp
        jsr _vr_pic_on
        jsr Palette
        jsr Background
        jsr init_shadow
        jsr ResetMotion
        LoadW appMain, Frame
        LoadW keyVector, Key
        LoadW intTopVector, Clock
        LoadW r0, Menu
        lda #0
        jsr DoMenu
        jsr Render
        LoadW r0, Running
        jsr LogText
        rts

Clock:
        inc clock
        rts

Frame:
        jsr _vr_pic_back
        cmp #0
        beq :+
        jsr Palette
:       lda menuNumber
        beq MenuClosed
        lda #1
        sta menu_hidden
        jsr HideSprites
        lda clock
        sta last_clock
        rts
MenuClosed:
        lda menu_hidden
        beq :+
        stz menu_hidden
        jsr Render
:       lda clock
        tax
        sec
        sbc last_clock
        stx last_clock
        sta elapsed
        beq Done
        lda paused
        bne Done
Advance:
        jsr advance_motion
        ldx #1
:       clc
        lda phase_lo,x
        adc spin_lo,x
        sta phase_lo,x
        lda phase_hi,x
        adc spin_hi,x
        sta phase_hi,x
        dex
        bpl :-
        dec elapsed
        bne Advance
        jsr Render
Done:   rts

Render:
        ; Each completed FX operation ends before IRQs can use the cache.
        php
        sei
ClearStart:
        ldx sprite_buffer
        stz vex_spr_addr
        lda image_mid,x
        sta vex_spr_addr+1
        lda #1
        sta vex_spr_addr+2
        lda #SPRITE_SIZE
        sta vex_spr_size
        jsr vex_target_sprite
        bcs RenderFailed
        jsr vex_clear_target
        jsr FxOff
ClearDone:
        plp
        php
        sei
TransformStart:
        jsr transform_sphere
        jsr FxOff
VerticesReady:
        plp
        jsr draw_faces
        php
        sei
        jsr show_sprite
        jsr FxOff
        inc rendered
        bne RenderDone
        inc rendered+1
RenderDone:
        plp
        rts
RenderFailed:
        jsr FxOff
        plp
Failed:
        LoadW r0, Failure
        jsr LogText
        jmp Panic

DrawHalfInterruptible:
        lda vex_istrip_n
        sta faces_left
NextFace:
        php
        sei
FaceStart:
        lda #1
        sta vex_istrip_n
        lda vex_istrip_sizes
        sta a0L
        lda vex_istrip_sizes+1
        sta a0H
        lda (a0)
        sta face_size
        jsr vex_draw_strips_indexed
        jsr FxOff
FaceDone:
        plp
        clc
        lda vex_istrip_index
        adc face_size
        sta vex_istrip_index
        bcc :+
        inc vex_istrip_index+1
:       inc vex_istrip_sizes
        bne :+
        inc vex_istrip_sizes+1
:       inc vex_istrip_colors
        bne :+
        inc vex_istrip_colors+1
:       dec faces_left
        bne NextFace
        rts

HideSprites:
        lda #1
        sta r3L
        jsr DisablSprite
        lda #2
        sta r3L
        jmp DisablSprite

FxOff:
        lda #DCSEL2
        sta VERA_CTRL
        stz FX_CTRL
        stz FX_MULT
        stz VERA_CTRL
        rts

Palette:
        php
        sei
        jsr FxOff
        LoadB VERA_ADDR_L, $40
        LoadB VERA_ADDR_M, $FA
        LoadB VERA_ADDR_H, $11
        ldx #0
:       lda Colors,x
        sta VERA_DATA0
        inx
        cpx #32
        bne :-
        plp
        rts

Background:
        php
        sei
        jsr FxOff
        LoadW a0, scene_tiles
        LoadW a1, scene_tiles_end-scene_tiles
        LoadB VERA_ADDR_L, $00
        LoadB VERA_ADDR_M, $32
        LoadB VERA_ADDR_H, $11
TileByte:
        lda (a0)
        sta VERA_DATA0
        inc a0L
        bne :+
        inc a0H
:       lda a1L
        bne :+
        dec a1H
:       dec a1L
        lda a1L
        ora a1H
        bne TileByte
        LoadW a0, scene_map
        stz row
MapRow:
        stz VERA_ADDR_L
        lda row
        clc
        adc #$AC
        sta VERA_ADDR_M
        lda #$11
        sta VERA_ADDR_H
        ldy #0
:       lda (a0),y
        sta VERA_DATA0
        iny
        cpy #80
        bne :-
        clc
        lda a0L
        adc #80
        sta a0L
        bcc :+
        inc a0H
:       inc row
        lda row
        cmp #30
        bne MapRow
        plp
        rts

ResetMotion:
        ldx #1
:       stz phase_lo,x
        lda initial_phase,x
        sta phase_hi,x
        lda rate_lo,x
        sta spin_lo,x
        lda rate_hi,x
        sta spin_hi,x
        dex
        bpl :-
        lda #DISPLAY_W/2
        sta ball_x
        stz ball_x+1
        stz ball_x_frac
        stz moving_left
        lda #BOUNCE_PERIOD/2
        sta bounce_phase
        tax
        lda bounce_y,x
        sta ball_y
        lda clock
        sta last_clock
        rts

Key:
        lda keyData
        cmp #' '
        beq Toggle
        cmp #'r'
        beq Reset
        cmp #'R'
        beq Reset
        cmp #'q'
        beq Quit
        cmp #'Q'
        beq Quit
        cmp #KEY_ESC
        beq Quit
        rts
Toggle:
        jsr GotoFirstMenu
        lda paused
        eor #1
        sta paused
        beq :+
        LoadW r0, Paused
        jmp LogText
:       LoadW r0, Resumed
        jmp LogText
Reset:
        jsr GotoFirstMenu
        jsr ResetMotion
        jsr Render
        LoadW r0, Restarted
        jmp LogText
Quit:
        stz appMain
        stz appMain+1
        stz intTopVector
        stz intTopVector+1
        jsr HideSprites
        jsr _vr_pic_off
        LoadW r0, Exiting
        jsr LogText
        jmp EnterDeskTop

.include "sphere.inc"

.segment "RODATA"
.include "scene.inc"
Colors:
        .word $0000,$0000,$0000,$0000,$0000,$0000,$0000,$0000
        .word $0000,$0F33,$0000,$0000,$0000,$0FFF,$0CCC,$0B1A
Menu:
        .byte 0,14
        .word 0,48
        .byte HORIZONTAL | UN_CONSTRAINED | 1
        .word TBoing
        .byte SUB_MENU
        .word Actions
Actions:
        .byte 14,56
        .word 0,120
        .byte VERTICAL | 3
        .word TPause
        .byte MENU_ACTION
        .word Toggle
        .word TReset
        .byte MENU_ACTION
        .word Reset
        .word TQuit
        .byte MENU_ACTION
        .word Quit
TBoing:    .asciiz "boing"
TPause:    .asciiz "pause / resume"
TReset:    .asciiz "reset"
TQuit:     .asciiz "quit"
Running:   .asciiz "BOING RUNNING"
Paused:    .asciiz "BOING PAUSED"
Resumed:   .asciiz "BOING RESUMED"
Restarted: .asciiz "BOING RESET"
Exiting:   .asciiz "BOING EXIT"
Failure:   .asciiz "BOING ERROR: invalid sprite VRAM target"
