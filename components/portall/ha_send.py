#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2024-2026 youkorr
# Part of Portall: https://github.com/youkorr/esphome_esp-video
"""Put a web page on an ESPHome portall panel, over Wi-Fi.

The panel is not running a browser. A machine that is on anyway -- the Home
Assistant server itself, or anything beside it -- renders the page in a browser
with no window, and sends the picture to the panel. Touches come back over the
same socket and are replayed into that browser, so the panel behaves like the
screen of the machine doing the rendering.

A Home Assistant dashboard is what this was written for and what --token is
for: a browser with no keyboard cannot get past a login screen, so the token is
written into storage the way the frontend writes it after one. Nothing else
about this is particular to Home Assistant. Leave --token out and any page at
all is rendered, diffed and sent by the same code.

    ./ha_send.py --calibrate --host "ip esp32P4" --width 1024 --height 600
    ./ha_send.py --host "ip esp32P4"--width 1024 --height 600 \
        --url http://homeassistant.local:8123/lovelace/0 --token <long-lived> \
        --touch-rotate 0
    ./ha_send.py --host "ip esp32P4"--width 1024 --height 600 \
        --url https://example.com/ --touch-rotate 0

Calibrate first, once per board. There is no way to know from here which way a
panel reports its contacts: it depends on how the touch controller is wired and
on the transform: the touch screen was configured with, and no two boards
agree -- a GT911 on one mirrors both axes, the same part on another swaps them,
a GSL3680 on a third mirrors one. ESPHome hands a listener that board's own
display coordinates, which is what LVGL wants and is not necessarily the
orientation the picture is being shown in. So --calibrate draws three targets,
asks for a tap on each, and prints the options that make the two agree. It needs
no browser and no token, so it is the first thing to run on a new panel.

What makes this affordable is that it does not send the picture. It sends the
part of the picture that changed. A dashboard at rest is a clock moving once a
minute against a background that never moves at all: a few kilobytes a second,
where mirroring a desktop costs upwards of a megabyte a second. That is the
difference between a panel on a battery and a panel on a cable.

The board has always been able to draw a rectangle rather than a screen -- the
protocol header carries x, y, width and height, and Espressif's own Windows
driver uses it that way. Every rectangle of one picture is sent with the same
frame identifier so the board admits or drops them together, and never shows
half an update.

Requirements:

    pip install playwright pillow numpy
    playwright install chromium

The token is a long-lived access token from your Home Assistant profile page,
at the bottom under "Long-lived access tokens". It is written into the
browser's local storage the way the frontend writes it after a login, which is
what lets a browser with no keyboard get past the login screen.
"""

import argparse
import base64
import collections
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request

# udisp_send.py is next to this file and owns the wire format. Importing it
# rather than restating the header keeps one definition of the protocol.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from udisp_send import (  # noqa: E402
    AUDIO_BITS,
    AUDIO_CHANNELS,
    AUDIO_RATE,
    build_audio_header,
    build_header,
    build_heartbeat,
    build_relay_input,
    connect_tcp,
    try_connect_audio,
)

# The panel is divided into tiles and each is compared with the last picture.
# Small tiles find changes precisely and cost many rectangles; large ones cost
# few rectangles and send unchanged pixels along with the changed ones. 64 is a
# compromise that keeps a clock's worth of change down to one or two tiles.
TILE = 64
# What one rectangle costs the board on top of its pixels, as a fraction of a
# whole-panel decode. Measured: the panel decodes in 8.5 ms and each rectangle
# adds roughly 1.5 ms of fixed work on top of its share of that.
#
# It is the count that decides whether to give up and send the panel, not the
# area. Twenty scattered rectangles covering 45% cost the board 34 ms against
# 8.5 for the panel, so the panel wins; one rectangle covering 64% -- which is
# what two camera cards look like once the tiles between them join up -- costs
# 233 KiB against 272 for the panel and decodes in 6.9 ms against 8.5, so it
# wins on both counts. Judging by area alone got that case exactly backwards
# and sent a whole panel, every frame, to update two thirds of it.
# The two measurements it is made of, kept apart so it can be worked out for
# a panel rather than assumed. A rectangle adds a fixed 1.5 ms on the board --
# its header, its own JPEG tables, one more DMA transfer set up -- and a
# whole-panel decode took 8.5 ms on the 1024x600 it was measured on, which is
# 0.6144 megapixels.
RECT_FIXED_MS = 1.5
PANEL_DECODE_MS_PER_MPX = 8.5 / 0.6144


def rect_cost_fraction(width, height):
    """What one rectangle costs, as a fraction of redrawing the whole panel.

    This has to be computed and cannot be a constant, because it is a ratio and
    only the numerator is fixed: a whole-panel decode grows with the pixels. At
    1024x600 it comes to 0.176, which is the 0.18 that was measured there and
    hard-coded, so nothing changes on that panel. At 800x1280 -- two thirds
    again as many pixels -- it comes to 0.106.

    Leaving 0.18 on a larger panel is not a small error. The rule gives up on
    rectangles when coverage + fraction x count exceeds one, so at 0.18 six
    rectangles alone exceed it: the whole panel goes out however little of it
    changed. Measured on an 800x1280 dashboard with a camera on it, 17 pictures
    out of 18 in a five second window were whole panels of 132 KiB. At 0.106
    the same rule holds out to nine rectangles and weighs the area again.
    """
    return RECT_FIXED_MS / (PANEL_DECODE_MS_PER_MPX * width * height / 1e6)
# What a rectangle costs Workspace's relay against a whole panel. Its
# receiver takes ONE packet per turn of its loop and then reads the touch,
# draws and sleeps (relay.c: "Draw/input gets a turn before another
# picture"), so every piece has a fixed cost on top of its area. Measured on
# a Waveshare 7B: about 30 rectangles a second at most (~33 ms each) and a
# whole 1024x600 panel in about half a second -- a ratio of about 0.07.
# 0.01 was tried first and sent an animation as a swarm of small pieces.
RELAY_RECT_COST = 0.07
# No rectangle narrower or shorter than this.
#
# The P4's JPEG decoder is a DMA engine working in 16x16 units, and a sliver
# stalls it: a 32x128 strip comes back as ESP_ERR_TIMEOUT rather than as
# pixels. Slivers are not rare -- they are the panel's own edge, wherever its
# size is not a multiple of the tile: 800 is twelve tiles of 64 and a
# remainder of 32, so the rightmost column of every picture was one. Nothing
# was ever drawn there, which is why the edge went stale and stayed stale.
#
# Growing such a rectangle backwards costs a few pixels sent twice and fixes
# it outright.
MIN_RECT =  64
# However little changes, redraw everything this often. A dropped rectangle --
# the board was busy, the socket hiccuped -- would otherwise stay wrong on the
# panel forever, because nothing would ever mark that area as changed again.
FULL_REDRAW_SECONDS = 30.0

# Huffman tables made for each picture instead of the standard ones.
#
# The P4's JPEG decoder builds its decoding tables from the DHT segment of
# every picture it is given (jpeg_hal_create_minicode_tbl in ESP-IDF, read in
# 6.1.1): the standard tables go through that same path, so a picture whose
# tables were computed for it decodes the same way. What they save, measured
# through Pillow on pictures shaped like what a panel is sent, 4:2:0:
#
#   a video at quality 25-30, 1280x800      8-11% smaller   +1-4 ms to encode
#   a dashboard, whole, quality 80-90       12-15% smaller  +2 ms
#   dashboard rectangles 64x64 to 256x256   42% to 19% smaller
#
# The small rectangles gain the most because the standard tables alone are
# 420 bytes of every one. Under max_rate the bytes saved come back as quality
# or as pictures that are no longer held. --no-jpeg-optimize turns it off.
OPTIMIZE_JPEG = True

# The finishing picture: once the page has shown nothing new for this long,
# it is captured again WITHOUT loss and the whole panel is sent once more in
# full colour at the panel's own quality. See refine_picture() in main().
#
# Reported as icons and photographs that are not sharp, with quality already
# at 95 -- because quality was never what blurred them. Every picture went
# through two JPEGs, and both halve the COLOUR's resolution (4:2:0):
# Chromium's screencast does, whatever its quality -- measured on the shipped
# build, quality 90 and 100 alike come out with the luma sampled 2x2 -- and so
# did Pillow's encode here, by default. Coloured text and the edges of an
# icon are exactly what colour at half resolution smears. Measured on white,
# red and yellow text over blue at 800 px: 23.0 dB as it was, 29.3 with full
# colour at both ends.
#
# And the byte rate lowers the quality during motion (RateControl), so the
# last picture of a fade or of a page opening after a touch stayed at that
# lowered quality for as long as nothing moved -- simulated with the shipped
# RateControl: 77 after a slideshow fade at 25/s, 58 after a page change in
# the 45/s window a touch opens. Motion keeps all of that, because speed is
# what matters while things move; a still screen gets one finished picture.
REFINE_AFTER_S = 0.5
# And this long after the last touch, key or remote press. Capturing a still
# picture holds the loop for the time the browser takes to hand it over -- 50
# to 110 ms measured -- and a press landing in it waits that long. Somebody
# moving through tiles with a remote presses about once a second, which kept
# landing in the half-second pause; a hand still for longer than this is not
# about to press.
REFINE_AFTER_INPUT_S = 1.5
# The lowest quality at which a dither still survives the JPEG. Measured on a
# launcher page of buttons over a blurred wallpaper, through the encode, a
# decode and the board's RGB565: the bands' ripple went from 1.7-2.1 levels
# to 0.6-0.8 at 95 in full colour (0.5 is what a 24-bit panel shows), and at
# 90 the buttons kept most of that and the wallpaper about a third. With the
# colour halved, or below 90, the JPEG smooths the dither away and it is only
# bytes.
DITHER_MIN_QUALITY = 90


_DITHER_GRIDS = {}


def dither_565(picture):
    """The picture with an ordered dither of one RGB565 step added.

    A 16-bit panel keeps 32 levels of red and blue and 64 of green, so a
    gradient spanning a dozen levels -- a button's shading, a dimmed and
    blurred photograph -- is drawn as a few flat bands with a step at each
    edge. A 4x4 Bayer pattern of one step's amplitude (8 for red and blue, 4
    for green) makes the panel's rounding fall on either side of each edge in
    a fine pattern the eye averages back into the gradient. Laid on the
    panel's own pixels, after the strip and the turn, so its grid is the
    glass's.

    In whole numbers, with the pattern made once per size: in floating point
    it cost 55 ms a picture at 800x1280, in the loop, after every pause --
    part of what made 4.46 feel slower.
    """
    import numpy as np  # noqa: PLC0415 -- imported where used, like the rest
    from PIL import Image  # noqa: PLC0415

    width, height = picture.size
    grid = _DITHER_GRIDS.get((width, height))
    if grid is None:
        # (n + 0.5) / 16 - 0.5 of a step, rounded to the nearest: exactly
        # what the floating-point version added, -4..+4 for red and blue and
        # -2..+1 for green.
        bayer = np.array([[0, 8, 2, 10], [12, 4, 14, 6],
                          [3, 11, 1, 9], [15, 7, 13, 5]], dtype=np.int16)
        tiled = np.tile(bayer, (height // 4 + 1, width // 4 + 1))[:height, :width]
        grid = np.empty((height, width, 3), dtype=np.int16)
        grid[..., 0] = grid[..., 2] = (2 * tiled - 13) // 4
        grid[..., 1] = (2 * tiled - 11) // 8
        _DITHER_GRIDS.clear()
        _DITHER_GRIDS[(width, height)] = grid
    pixels = np.asarray(picture, dtype=np.uint8).astype(np.int16)
    pixels += grid
    np.clip(pixels, 0, 255, out=pixels)
    return Image.fromarray(pixels.astype(np.uint8))
# How long to let the browser run between looks. Short, because this is
# what bounds how stale a change can be before it is even noticed; not
# zero, because each look is a round trip into the browser.
# Pages of the add-on's own launcher that fill the screen and carry their own
# way about (the PC desktop): no bar above them.
LAUNCHER_FULL_PAGES = ("/secondary-display", "/airplay-native")

PUMP_MS = 8
VIDEO_PUMP_MS = 4
# The beat while a new page is on its way -- see the loop. Only from a
# navigation to the first picture of it.
NEW_PAGE_PUMP_MS = 1
# How long a picture asked for may go unanswered, after the browser stopped
# capturing because every frame it may hold was out, before the page is
# fetched as it now stands -- see Screencast.request.
# Above the time a frame takes to arrive (13 to 40 ms measured), and short,
# because until then the panel may be showing a moment the page has left.
MISSED_CHANGE_S = 0.25
# How long the screencast may send nothing while every frame it holds is kept
# before one is given back anyway -- see Screencast.request. A still page
# sends nothing too, and giving it a frame back costs nothing, so this is a
# safety net: a picture that stops can stop for this long and no longer.
SCREENCAST_STALL_S = 1.0
# How long coming home to the launcher may wait for its wallpaper to be on
# screen before its pictures go out anyway (see WallReady). The panel keeps
# showing the page it is leaving meanwhile, which is the honest picture.
WALL_WAIT_S = 1.0
# How often to say "still here" when there is nothing to send. A sender that
# only transmits what changed is silent while nothing changes, and silence is
# indistinguishable from having died; the board's patience has to be longer
# than this, and is.
HEARTBEAT_S = 3.0
# Whether a frame that follows an input skips the rate limit.
#
# The limit exists to stop a busy page spending the whole link on frames
# nobody asked for. A frame that follows a press is the opposite: somebody
# just did something and is waiting to see it happen, and holding it back for
# the rest of the interval is the difference between a panel that feels
# connected to your finger and one that does not. Self-limiting, because it
# only fires as often as there is input.
URGENT_AFTER_INPUT = True
# How long the frame limit is lifted for after a press, and how far.
#
# One free frame is enough to watch a button go down. It is not enough for what
# a press usually starts. Changing dashboard repaints the whole page over about
# a second, and at four frames a second that arrives as four pictures, which
# looks like a slideshow -- reported from a real panel as "it drags between the
# dashboards", and the frame limit was the cause. The limit exists to stop a
# page that never settles spending the link on frames nobody asked for, and for
# a second after a press exactly the opposite is true.
#
# A window that raises the rate rather than one that removes the limit -- but
# not for the reason it first seemed. The link has room: the board's radio was
# measured above 25 Mbit/s serving a camera, and the inbound side, which is the
# one that matters here, is bounded by the 28800-byte receive window over the
# round trip, so 23 Mbit/s at a 10 ms RTT and more on a quiet network. A
# transition peaked at 6.2.
#
# What actually binds during a transition is this machine. Nearly every picture
# then is a whole panel, and decoding, diffing and re-encoding one at 800x1280
# takes around 40 ms: the loop falls from 62 Hz to 43 and the sender tops out
# near seven pictures a second whatever it is allowed. Fifteen therefore does
# not bind there at all. What it stops is the other case -- a small cheap
# change being sent sixty times a second because a finger touched the panel.
# Defaults, overridable: a panel reported that a standing 10 was slow against
# 30 even with the window, and it was right -- fifteen for one second is less
# than the machine can do and less than the thing being watched needs. A
# transition, a scroll settling, a card opening: all of them run longer than a
# second, and the sender was measured serving 21 pictures a second on that
# panel. So the window now goes to what the browser and the machine will give,
# for as long as the movement lasts, and the standing limit is left free to be
# low -- which is the whole point of having two numbers instead of one.
URGENT_WINDOW_S = 2.0
# 45 rather than 30, and the reason is the pacing fix beside it. While the
# limit restarted from whichever turn noticed a picture, 30 delivered about 24
# and a higher number would have bought little. Keeping to the schedule made 30
# mean 30, and a swipe was then reported as still short of fluid by about a
# quarter -- which is what the limit itself was holding back. Measured against
# a panel that never makes the sender wait, on a page scrolling a whole panel
# every frame: 30.0 pictures a second at 30, 36-39 at 45 and 35-38 at 60, so
# above 45 it is the browser and this machine that decide and a higher number
# buys nothing. Against a panel draining 1500 KiB/s, 30 and 45 are the same
# within noise, because there the link decides. It only applies for the two
# seconds after a contact, and a link with its own fps: still caps it.
URGENT_FPS = 45.0
# How the browser is started.
#
# The defaults are written for a browser somebody is looking at, and this one
# is not: nothing is ever in the foreground, no window is ever focused, and a
# page can sit for hours with no input. Chromium reads that as a tab nobody
# wants and starts economising -- throttling timers, suspending media, pausing
# a video that has been playing to no one. On a dashboard with two camera cards
# that shows up as one camera live and the other stopped, coming back only when
# something makes the browser pay attention to it again.
BROWSER_ARGS = [
    "--hide-scrollbars",
    "--disable-gpu",
    # A video nobody clicked on is still a video that should play here.
    "--autoplay-policy=no-user-gesture-required",
    # No --mute-audio here, and that is deliberate. It was added once on the
    # argument that the panel has no sound -- which is not true of the panel,
    # only of this link: the board has an ES8311 on I2S, an ESPHome speaker and
    # a media_player entity, and takes audio in over USB. What has no audio is
    # the udisp protocol, which is rectangles and touches. Even granting the
    # narrower claim, it was the wrong thing to do unasked. A
    # site may treat a muted player differently from an audible one, and
    # muting is exactly the kind of change that turns "it does not work" into
    # a variable nobody remembers introducing. If it is ever wanted it belongs
    # behind an option, not in the defaults.
    # Do not stop a stream because the page it is on is not in front.
    "--disable-background-media-suspend",
    "--disable-backgrounding-occluded-windows",
    "--disable-renderer-backgrounding",
    "--disable-background-timer-throttling",
    # How much of a profile the browser may spend on cache, in bytes.
    #
    # Chromium sizes its own disk cache from the free space it can see, and
    # inside a Home Assistant add-on that is the whole host disk -- so a panel
    # is handed an allowance of several hundred megabytes and, over months,
    # uses it. Reported from a real add-on: /data at 2.1 GB, of which the one
    # panel still configured held 1.2 GB, a single cache entry of 76 MB in it.
    #
    # The number is NOT free to choose, because the same switch governs the
    # COMPILED CODE cache as well, and a share of it too small for a script
    # turns that cache off for it rather than trimming it. Measured on a site
    # built to fill both, three loads each, 900 KB scripts:
    #
    #   --disk-cache-size   HTTP cache   compiled code
    #   (none)                 48.9 MB       31.5 MB      <- the fixture's own
    #   200 MB                 48.9          31.5            ceiling, not the
    #   100 MB                 48.9          31.5            browser's
    #   60 MB                  48.9          31.5
    #   40 MB                  36.0           4.4
    #   30 MB                  27.0           0.0         <- the directory is
    #   20 MB                  18.9           0.0            there and empty
    #
    # So the HTTP cache lands near 90% of the number. What decides the number
    # is the other column, and the add-on above is what it has to be measured
    # against: four of its Code Cache entries were 13.4 MB each, which is Home
    # Assistant's own bundle compiled -- the one page a panel shows all day.
    # Scripts of 0.5, 2, 6 and 13 MB, three loads each, and what was kept:
    #
    #   no cap     15.5 MB, 5.1 MB, 1.3 MB
    #   150 MB     15.5 MB, 5.1 MB, 1.3 MB   <- the same, to the byte
    #   60 MB              5.1 MB, 1.3 MB    <- the frontend refused
    #
    # 150 therefore costs the code cache nothing at all, and holds a panel to
    # an eighth of what one was measured at. 60 -- which is the number a
    # reading of the first table alone would reach for, since the code cache
    # was still full there -- would have turned the cache off for exactly the
    # page this is for. The first fixture's scripts were too small to see it.
    "--disk-cache-size=157286400",
    # Keep a SESSION cookie -- one with no expiry date -- across a restart.
    #
    # Reported from a panel: Unraid and Reolink asked for the password again
    # although "stay signed in" was ticked. Measured on this browser with a
    # kept profile, signed in and then restarted:
    #
    #                            session cookie   expiring   localStorage
    #   as it was                     lost          kept         kept
    #   with this flag                kept          kept         kept
    #
    # Unraid's login IS a session cookie: PHP's session_start() with the
    # default lifetime of 0. A desktop Chrome keeps one only when it is set to
    # continue where it left off, which is what this says. And the browser is
    # restarted far more often than it looks: every add-on update, every Home
    # Assistant restart, every sender that crashed and came back.
    #
    # It brings the last session's tabs back too, which here is harmful --
    # forget_tabs() removes them before each start, and that is what makes
    # this flag safe to have on.
    "--restore-last-session",
    # ONE --disable-features, deliberately: everything Chromium is to be told
    # not to do has to be in a single flag, because a second one is at best
    # redundant and at worst replaces the first. Whether a repeat merges was
    # NOT established here -- two attempts to measure it picked features that
    # turned out not to be gated by the switch at all -- and putting them
    # together means the answer is not needed.
    #
    # CalculateNativeWinOcclusion: there is no window manager here to ask, and
    # the answer it guesses is "covered", which costs the page its updates.
    #
    # The rest are Chrome's own machine-learning accessories, which download a
    # model and keep it in the profile: 46 MB of optimization_guide_model_
    # store in EVERY profile of the add-on above, for a browser whose entire
    # job is to paint a dashboard. NOT VERIFIED that this stops the download
    # -- there is no route to Google's services from where this was written,
    # so what is checked is only that the browser starts and paints the same
    # picture with the flag as without it. The next look at a profile settles
    # the rest, and the sender says how big one is at startup so that look
    # costs nothing.
    "--disable-features=CalculateNativeWinOcclusion,OptimizationHints,"
    "OptimizationGuideModelDownloading,OptimizationTargetPrediction,"
    "TextSafetyClassifier,SegmentationPlatform",
    # Arrow keys move the FOCUS on a page that does not move it itself.
    #
    # A browser does not navigate between links with the arrows -- only Tab
    # does -- so a remote or a gamepad's d-pad only works on a site that
    # implements spatial navigation for itself. YouTube's television
    # interface does, Jellyfin does once its layout is TV, and the launcher
    # here does. Everything else gets the browser's default, which is to
    # SCROLL. Reported from a panel driving a gamepad: YouTube fine, and on
    # Netflix, Orange TV and Jellyfin "il ya juste parfois le button up et
    # down qui fonctionne mais difficillement" -- which is that scroll exactly,
    # since up and down have somewhere to go and left and right have nothing.
    #
    # Measured on this build against a grid of links with no key handler of
    # its own, which is the shape of those sites:
    #
    #                                  focus moved   what the arrows did
    #   as it was                         0 of 4     up/down scrolled the page
    #   --enable-spatial-navigation       3 of 4     moved between tiles
    #
    # The fourth is not a failure: a neighbour that is OFF SCREEN is scrolled
    # into view by the first press and taken by the second, and the same press
    # with that neighbour visible moves on the first. Enter still activates
    # what is focused.
    #
    # It is safe to have on everywhere because it is a FALLBACK rather than an
    # override, which is the one thing that had to be checked before adding it:
    # against a page whose own handler calls preventDefault() and deliberately
    # moves the opposite way, the PAGE won with the flag exactly as without it.
    # So the launcher, YouTube /tv and Jellyfin in TV layout are untouched, and
    # only the pages that do nothing today gain anything.
    "--enable-spatial-navigation",
]
# The way back to the page the panel was pointed at.
#
# A panel used as a launcher -- a Homepage, a Dashy, a Home Assistant view full
# of links -- can go anywhere, and then it is stuck: there is no keyboard, no
# address bar and no Back button, and a video playing full screen swallows
# everything the page is given. So the way home cannot come from the page.
#
# It comes from here instead, the same way the on-screen keyboard does: a
# contact inside the corner below is tested by arithmetic in the sender, and if
# it is held long enough the page is never told it happened. Nothing a site
# does can disable it, because no site is asked.
#
# A corner rather than an edge swipe, because a swipe in from the side is how
# plenty of pages scroll sideways. Held rather than tapped, because a corner
# gets brushed by accident and a whole second of stillness does not. Short of
# that second the tap is delivered normally, so the corner stays usable.
HOME_CORNER_FRACTION = 0.14
# 0.6 s since 4.31.4, asked for by a household that found coming home slow:
# the hold was a full second of the whole trip. It stays above HOME_TAP_MAX_S
# with room to spare, so a quick tap still reaches the page and a press
# between the two still reaches nothing.
HOME_HOLD_S = 0.6
# A press in the corner longer than this was not a tap: it was somebody
# attempting the HOLD and letting go early, and that press must never reach the
# page -- the corner covers Home Assistant's sidebar button, so every failed
# attempt used to open it and repaint the screen at 410 KiB/s.
#
# Anything shorter IS a tap, and it goes to the page. That half matters because
# a page may have its own control under that corner: Jellyfin's player puts its
# Back arrow exactly there, and a panel watching a film could not leave it.
# This one figure is the whole of the distinction.
HOME_TAP_MAX_S = 0.35
# Or swipe sideways from that same corner, which is the gesture somebody
# actually suggested after living with the hold -- and it is the better one to
# find by accident, because a finger that lands and drags is what a person does
# to a screen they are unsure of, while holding perfectly still for a second is
# something you have to be told to do.
#
# Sideways rather than any direction, because the page under the corner scrolls
# vertically and a swipe down from the top is how you scroll it. A tenth of the
# page's width is far enough that nothing brushes it and short enough to be one
# comfortable movement of a thumb: 128 px on a 1280-wide page, 102 on a 1024.
HOME_SWIPE_FRACTION = 0.10
# And it has to be more sideways than not, or a diagonal scroll that began in
# the corner would take the panel home.
HOME_SWIPE_STRAIGHTNESS = 1.5

# Which way home a panel offers: the corner above, a swipe in from the right
# edge, or both. Asked for as a choice once the corner had been lived with --
# "soit le toucher du haut, soit un slide de droite" -- because the corner
# sits over a page's own top-left button (Home Assistant's menu, Jellyfin's
# Back) and a swipe in from the side is how a telephone goes back.
#
# The edge is a band this share of the page's width, at least 32 px: 77 px on
# a 1280-wide page, 48 on an 800. A swipe that lands in it and goes LEFT by
# HOME_SWIPE_FRACTION of the width, more sideways than not, goes home; its
# scroll is held back until it is decided, exactly as the corner's is. A tap
# there is an ordinary tap, and a drag that goes up or down is an ordinary
# scroll: a page's own scrollbar sits in that band.
HOME_EDGE_FRACTION = 0.06
# Any of the four edges since 4.58.0, asked for as "il manquerait left_edge et
# haut et bas". Each is a swipe from that edge towards the middle of the glass,
# measured along the side it starts from: a tenth of the width for the left
# and right edges, a tenth of the height for the top and the bottom, and the
# band is HOME_EDGE_FRACTION of that same side.
#
# The bottom is the gesture a tablet already taught everybody (Android, iPad:
# swipe up from the bottom edge), and the one a hand finds without looking.
# The top runs through the bar's strip inside a link, and the bottom through
# the on-screen keyboard when it is up: a contact landing on either is still
# a button or a key, and becomes the way home only once it has travelled a
# swipe's length towards the middle -- sliding off a button already abandons
# it, so nothing is pressed on the way.
#
# "both" is the corner and the right edge, kept as it was: a stored value that
# is no longer a member of the add-on's list() stops the add-on.
HOME_GESTURES = ("corner", "left_edge", "right_edge", "top_edge",
                 "bottom_edge", "both")
HOME_EDGES = ("left", "right", "top", "bottom")
# Which way a swipe from each edge has to go, said in the log.
HOME_TOWARD = {"left": "right", "right": "left", "top": "down",
               "bottom": "up"}


def gesture_parts(gesture):
    """(corner offered, edge or None) for a HOME_GESTURES value.

    Anything else is the corner, which is what every panel had before there
    was a choice.
    """
    gesture = str(gesture or "").strip().lower()
    if gesture == "both":
        return True, "right"
    if gesture.endswith("_edge") and gesture[:-5] in HOME_EDGES:
        return False, gesture[:-5]
    return True, None
# The least time between two scroll injections.
#
# Every input dispatch costs a display frame. Measured on the shipped browser,
# and it is not the page and not the screencast: page.mouse.wheel takes 16.6 ms
# a call, a raw CDP Input.dispatchMouseEvent takes 16.2, and a plain mouse.move
# on about:blank takes 16.7. Chromium acknowledges input on its next frame and
# a synchronous client waits for it.
#
# So the number of calls a second is the whole budget. A finger reports fifty
# times a second, and one wheel each took 830 ms of every 1000: the loop went
# from 110 Hz at rest to 10 Hz while a finger moved, which is a panel reading
# touches ten times a second and painting no faster. Deltas are summed instead
# and sent as one, which scrolls exactly as far -- measured, 200 px either way
# -- for one call instead of fifty.
#
# 30 ms rather than every turn, because Chromium coalesces input per frame
# anyway and nothing above the picture rate is visible.
WHEEL_MIN_INTERVAL_S = 0.030
# --glide: a page flicked with a finger carries on after the lift and slows
# down, as on a telephone or a tablet. The browser can do this itself when it
# is sent touches instead of a wheel, and it was measured first: in the
# shipped Chromium, the same flick sent the same way glided only six times in
# eight, the rest stopping dead -- with or without the add-on around it. A
# glide that comes one flick in four is worse than none, so the sender does
# it, with the wheel it already scrolls by.
#
# GLIDE_TAU_S is how long the speed takes to fall to a third: the glide
# covers speed x tau in all, about what Chromium's own covered (300 px of
# flick, 545 px more). Under GLIDE_MIN_SPEED the finger was dragging, not
# flicking, and nothing glides; GLIDE_MAX_SPEED stops a flick read across a
# late batch of reports sending the page a whole document away.
GLIDE_TAU_S = 0.30
GLIDE_MIN_SPEED = 250.0
GLIDE_MAX_SPEED = 6000.0
# How far back the finger's speed is measured at the lift, and how long a
# finger must have been still before its lift counts as resting. The board
# sends nothing for a finger that is not moving, so a rest is a gap; the
# loop reads reports a turn at a time, and a turn while a page scrolls takes
# up to about 100 ms, so anything shorter than this is the loop, not a rest.
GLIDE_WINDOW_S = 0.08
LIFT_STILL_S = 0.12
# How far a finger has to travel before the gesture is scrolling rather than
# a tap. Small enough that a deliberate drag is recognised at once, large
# enough that the wobble of a fingertip on a press is not.
DRAG_THRESHOLD = 12
# How long a tap holds the button down before it is let go.
#
# A finger's press is held back until it lifts, so that a gesture that
# travelled can become a wheel instead of a click -- and then mousedown and
# mouseup went out together. `:active` is tied to the button really being
# down, so on this path it lasted about as long as one task, and no page
# anywhere could show a pressed state.
#
# Measured through a screencast, pressing a plain button that styles nothing
# but :active, counting the frames that contain the press:
#
#   down and up together   0 of 1 frames
#   held 16 ms             1 of 2
#   held 48, 64, 96, 150   1 of 2
#
# and, in the same run, a button that animates its own feedback the way Home
# Assistant's Material ripple does: 15 of 25 frames EITHER WAY, because an
# animation runs on after the button is up. That is the whole of why a panel
# felt responsive on Home Assistant and dead on Jellyfin and Netflix, which
# style :active and nothing else.
#
# 80 ms rather than the 16 that is technically enough: the sender throws away
# the frame in hand after a press and asks for a fresh one, and that frame is
# painted and encoded 20-40 ms later, so the button has to still be down when
# it is. It is also what a real finger does -- a tap is 80-150 ms.
#
# What it costs is that the click fires on mouseup, so the page acts 80 ms
# later. That is the right trade and not merely an acceptable one: the panel
# now shows the button going down at the moment it used to show nothing at
# all, and what makes an interface feel quick is the first acknowledgement
# rather than the completion. --press-hold 0 restores the old behaviour.
PRESS_HOLD_S = 0.080
# How long to wait for a page to say it has loaded before showing it anyway.
# Nothing is given up by the wait ending: the browser goes on loading and the
# screencast shows whatever paints. It is only the difference between a first
# picture of a finished page and a first picture of one still arriving.
LOAD_TIMEOUT_S = 30
# How long to wait between looks while the panel is dark. Long enough that the
# loop stops costing anything, short enough that it is lost in the hundred
# milliseconds the browser takes to repaint after the tap that woke it.
SLEEP_PUMP_MS = 100

# How often --show-media samples a playing video. Two seconds: a player that is
# fetching ahead visibly gains a second of buffer between two lines, and a
# minute of video is thirty lines rather than a screenful.
MEDIA_SAMPLE_MS = 2000


# Where a browser with the proprietary codecs is usually found.
#
# The Chromium that Playwright downloads is built without them. Measured on the
# one this ships with, 141.0.7390.37: H.264 no, AAC no, HLS no, and
# navigator.requestMediaKeySystemAccess does not even exist, so there is no DRM
# of any kind. VP9, VP8, AV1, Opus and Vorbis are all there.
#
# For a dashboard none of that matters. For YouTube it decides whether a video
# plays at all: the player picks its formats by asking isTypeSupported, and a
# stream it cannot decode ends as "un probleme est survenu" a few seconds in --
# which is exactly how it was reported. A Chromium packaged by a distribution
# is built with ffmpeg_branding=Chrome and does have them, so preferring one
# when it is installed costs nothing and fixes the whole class.
#
# Order matters: a real Chrome first, because it also carries Widevine.
SYSTEM_BROWSERS = (
    "/usr/bin/google-chrome-stable",
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
    "/snap/bin/chromium",
)
# The popover API is what puts the on-screen keyboard in the top layer, above
# Home Assistant's own modal dialogs. It arrived in Chromium 114.
POPOVER_SINCE = 114


# Reported from the page whenever a <video> or an <audio> gives up.
#
# Without this the only thing anybody can say is "the video stops", and every
# cause looks the same from the panel. The element's own error carries
# Chromium's internal reason -- DEMUXER_ERROR_NO_SUPPORTED_STREAMS for a format
# it cannot decode, PIPELINE_ERROR_DECODE for one it started and could not
# finish, a network reason for a stream that went away -- so one line of log
# separates a codec problem from a link problem from a site refusing to serve.
#
# The listener sits on the window in the capture phase: an error on a media
# element does not bubble, but the capture path still runs through the window,
# so nothing has to be swept for or watched as the page builds itself. It
# writes nothing into the page, so no Trusted Types policy can refuse it.
MEDIA_INIT_TEMPLATE = """
(() => {
  const CODES = {1: 'aborted', 2: 'network', 3: 'decode',
                 4: 'format not supported'};
  // A timeline, not just the errors, because the thing being chased does not
  // error at all: a video plays for a few seconds and simply stops, and from
  // the sender all that is visible is a page that has gone still. Which event
  // fired, and what the element looked like when it did, is the difference
  // between "the site paused it", "it ran out of data" and "the tab went
  // invisible" -- three different faults that look identical from outside.
  //
  // Capped, because a playing video fires these often and a log nobody can
  // read is no better than no log. Rate-limited too, so a stall that repeats
  // does not fill the cap in one second.
  const LIMIT = 40;
  let said = 0;
  let last = 0;
  const say = (what) => {
    const now = Date.now();
    if (said >= LIMIT || now - last < 400) return;
    last = now;
    said += 1;
    try { window.__udispMediaError(what); } catch (e) { /* never cost the page */ }
    if (said === LIMIT) {
      try { window.__udispMediaError('(further media events not listed)'); }
      catch (e) { /* nothing to do */ }
    }
  };
  // Errors outside that rate limit, each said once per player and reason.
  // Sharing it hid them: a new source is announced by 'emptied' and a source
  // the browser cannot open fails within the same 400 ms, so the one line
  // that names the cause was the one dropped -- measured, nothing at all
  // reported for a file that could not be opened.
  const errorsSaid = new Set();
  const sayError = (what, key) => {
    if (errorsSaid.has(key) || errorsSaid.size >= 20) return;
    errorsSaid.add(key);
    try { window.__udispMediaError(what); } catch (e) { /* never cost the page */ }
  };
  const who = (el) => {
    // Which player this is. A YouTube search page runs a hover preview
    // alongside the real one and pauses it constantly, so a timeline that
    // does not say which element it is describing is unreadable.
    let node = el;
    for (let i = 0; node && i < 6; i++) {
      if (node.id) return node.id;
      node = node.parentElement;
    }
    return el.tagName.toLowerCase();
  };
  const state = (el) => {
    const bits = [
      '<' + who(el) + '>',
      't=' + (el.currentTime || 0).toFixed(1),
      'ready=' + el.readyState,
      'net=' + el.networkState,
      el.paused ? 'paused' : 'playing',
      'page=' + document.visibilityState,
      document.hasFocus() ? 'focused' : 'unfocused',
    ];
    if (el.buffered && el.buffered.length) {
      bits.push('buffered=' +
        (el.buffered.end(el.buffered.length - 1) - (el.currentTime || 0)).toFixed(1) + 's');
    }
    return bits.join(' ');
  };
  const WATCH = ['pause', 'playing', 'waiting', 'stalled', 'ended',
                 'emptied', 'suspend', 'abort'];
  for (const kind of WATCH) {
    window.addEventListener(kind, (ev) => {
      try {
        const el = ev.target;
        if (!el || (el.tagName !== 'VIDEO' && el.tagName !== 'AUDIO')) return;
        say(kind + ': ' + state(el));
      } catch (e) { /* never cost the page anything */ }
    }, true);
  }
  window.addEventListener('error', (ev) => {
    try {
      const el = ev.target;
      if (!el || (el.tagName !== 'VIDEO' && el.tagName !== 'AUDIO')) return;
      const err = el.error;
      if (!err) return;
      // A page stopping its own player by emptying its source (src = '')
      // raises code 4 with this message -- measured -- and it is not a
      // failure of anything. Printed as "format not supported" it sent a
      // reader looking for a codec, nine lines at a time on Google News.
      if (/Empty src attribute/.test(err.message || '')) return;
      let what = CODES[err.code] || ('code ' + err.code);
      if (err.message) what += ': ' + err.message;
      sayError('error ' + what + ' -- ' + state(el), what + '|' + who(el));
    } catch (e) { /* never cost the page anything */ }
  }, true);

  // Everything above fires when something goes WRONG, which cannot answer a
  // question about a video that is going right. "The player never fetches
  // ahead" is exactly that shape of claim: it is about the seconds before the
  // stall, when no event fires at all, so the log is silent precisely where
  // the evidence would be. This prints the playhead and how much is buffered
  // in front of it at a steady beat, so the two can be watched moving -- or
  // not moving, which is the claim.
  //
  // Its own budget rather than the one above: a stall that repeats must not
  // spend the timeline's cap, and a timeline must not spend the errors'.
  const SAMPLE_MS = __SAMPLE_MS__;
  const SAMPLE_LIMIT = 240;
  let sampled = 0;
  if (SAMPLE_MS > 0) {
    setInterval(() => {
      try {
        if (sampled >= SAMPLE_LIMIT) return;
        for (const el of document.querySelectorAll('video, audio')) {
          // Only what is actually running. A page carries players it is not
          // using -- YouTube's hover preview is one -- and a paused element
          // has nothing to say about fetching ahead.
          if (el.paused || el.ended || !el.duration) continue;
          let line = 'playing: ' + state(el);
          if (el.tagName === 'VIDEO') {
            line += ' decoded=' + el.videoWidth + 'x' + el.videoHeight;
          }
          // Frames the compositor threw away. "Perte de trame" has two quite
          // different causes and this separates them: dropped here is the
          // BROWSER failing to keep up, and nothing the panel or the link
          // could be blamed for.
          try {
            if (el.getVideoPlaybackQuality) {
              const q = el.getVideoPlaybackQuality();
              line += ' frames=' + q.totalVideoFrames +
                      ' dropped=' + q.droppedVideoFrames;
            }
          } catch (e) { /* not a video, or not implemented */ }
          sampled += 1;
          try { window.__udispMediaError(line); } catch (e) { /* never cost the page */ }
          if (sampled >= SAMPLE_LIMIT) {
            try { window.__udispMediaError('(timeline ends here)'); }
            catch (e) { /* nothing to do */ }
            return;
          }
        }
      } catch (e) { /* never cost the page anything */ }
    }, SAMPLE_MS);
  }
})();
"""


def media_init_js(sample_ms):
    """The media timeline, with its periodic sampler on or off.

    A number rather than a boolean because the beat is the whole design of it:
    fast enough to see a buffer fill, slow enough that a log stays readable.
    """
    return MEDIA_INIT_TEMPLATE.replace("__SAMPLE_MS__", str(int(sample_ms)))

# What the browser can actually decode. The player of any video site asks these
# same questions before it chooses a format, so this is the list that decides
# whether a video can play -- not the user agent, and not the version.
MEDIA_PROBE_JS = """() => {
  const ask = (t) => {
    try {
      return !!(window.MediaSource && MediaSource.isTypeSupported
                && MediaSource.isTypeSupported(t));
    } catch (e) { return false; }
  };
  return {
    h264: ask('video/mp4; codecs="avc1.42E01E"'),
    aac: ask('audio/mp4; codecs="mp4a.40.2"'),
    vp9: ask('video/webm; codecs="vp9"'),
    av1: ask('video/mp4; codecs="av01.0.05M.08"'),
    opus: ask('audio/webm; codecs="opus"'),
    eme: !!navigator.requestMediaKeySystemAccess,
  };
}"""


def forget_tabs(profile):
    """Throw away the tabs the last run left, and nothing else of it.

    --restore-last-session (see BROWSER_ARGS) is what keeps a session cookie
    -- Unraid's login -- across a restart, and it cannot be had without its
    other half: the last session's TABS come back as well. Here those are
    pages nobody can see. A restored YouTube goes on playing into the panel's
    sound, a restored dashboard costs a renderer for ever, and the sender
    takes the FIRST tab as its own -- which, measured, is sometimes a pop-up a
    site once opened rather than the tab the panel was showing. Three restarts
    with the flag alone opened three tabs; with this, one.

    The cookies are not in these files, so this costs the login nothing.
    What it does cost is sessionStorage, which belongs to a tab and was lost
    on every restart before this anyway.
    """
    default = os.path.join(profile, "Default")
    # Chromium since about 100 keeps them in a folder; older ones beside it.
    shutil.rmtree(os.path.join(default, "Sessions"), ignore_errors=True)
    for name in ("Current Session", "Current Tabs",
                 "Last Session", "Last Tabs"):
        try:
            os.remove(os.path.join(default, name))
        except OSError:
            pass


def forget_zoom(profile):
    """Throw away the page zoom a person set on a site, so it is laid out at
    the panel's own size.

    Chrome keeps a zoom per host in the profile's Preferences, and the plain
    Chrome on the add-on's sign-in page shares this profile. noVNC turns a
    two-finger pinch on the telephone into Ctrl + wheel (core/rfb.js), which
    is Chrome's page zoom -- so pinching there to read the page saved, say,
    75% for google.com, and the panel then drew google.com at 75%: measured,
    innerWidth 1706 for a 1280 viewport and devicePixelRatio 0.75. Worse,
    every tap went to the wrong place, because the sender maps the panel to
    the page at 1:1 -- a finger at 640,365 clicked what was drawn at 480,274.
    Reported as the link "ne fonctionne plus et plus petite".

    Nothing on a panel can set a zoom (there is no Ctrl and no wheel to hold
    it with), so none is worth keeping. Done before the browser starts,
    because Chrome rewrites the file while it runs.
    """
    path = os.path.join(profile, "Default", "Preferences")
    try:
        with open(path, encoding="utf-8") as handle:
            prefs = json.load(handle)
    except (OSError, ValueError):
        return
    partition = prefs.get("partition")
    if not isinstance(partition, dict):
        return
    gone = [key for key in ("per_host_zoom_levels", "default_zoom_level")
            if partition.pop(key, None) is not None]
    if not gone:
        return
    try:
        with open(path + ".tmp", "w", encoding="utf-8") as handle:
            json.dump(prefs, handle, separators=(",", ":"))
        os.replace(path + ".tmp", path)
    except OSError as err:
        print(f"Browser: could not clear the zoom a site was given ({err})")
        return
    print("Browser: cleared the page zoom a site had been given, so it is "
          "drawn at the screen's own size")


def launch_agent(path):
    """The user agent a non-headless copy of this browser sends, or None.

    Given to the browser at LAUNCH (--user-agent), because the override set
    through a page's CDP session stops at that page. Measured on the shipped
    Chromium with a page on 127.0.0.1 framing one on 127.0.0.2 -- a different
    site, so its own process, which is what YouTube's player inside Google
    Photos is:

                                   page            cross-site frame / worker
      request header              Chrome/141      Chrome/141 / HeadlessChrome
      navigator.userAgent         Chrome/141      HeadlessChrome/141
      userAgentData.brands        3, Google's     2, the browser's own

    So inside that frame the browser contradicted itself: the request said
    Chrome, the frame's own script said HeadlessChrome, and the brands
    differed from the page's. With the switch every frame and every worker
    says the same thing, and the brands are the browser's own, which carry no
    headless brand on the full build (measured: Chromium, Not?A_Brand).

    Built from the version alone, in the reduced form every Chrome on Linux
    sends whatever the processor: the platform token is fixed at
    "X11; Linux x86_64" and only the major version is real. None when the
    binary will not say its version -- the page-level override then applies
    as before.
    """
    if not path:
        return None
    try:
        out = subprocess.run([path, "--version"], capture_output=True,
                             text=True, timeout=15).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    found = re.search(r"\b(\d+)\.\d+\.\d+\.\d+\b", out or "")
    if not found:
        return None
    return ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like "
            f"Gecko) Chrome/{found.group(1)}.0.0.0 Safari/537.36")


def _launch(playwright, executable, profile, view, browser_args,
            ignore=(), env=None, locale=None, touch=False, agent=None,
             kiosk=False):
    """Start the browser, and fall back to Playwright's own if it will not.

    Preferring a system browser is only safe if being wrong about it costs
    nothing. A path can exist and still not run -- a snap wrapper with no
    snapd behind it, a package half-installed, a binary for another
    architecture -- and the panel should not go dark over a browser that was
    only ever a preference.

    `agent`, a dict, asks for launch_agent() of whichever browser does start,
    worked out per browser because a fallback can be another version; the
    one used is left in agent["used"].
    """
    def start(path):
        args = browser_args
        if agent is not None:
            agent["used"] = launch_agent(
                path or getattr(playwright.chromium, "executable_path", None))
            if agent["used"]:
                args = list(browser_args) + [f"--user-agent={agent['used']}"]
        if profile:
            os.makedirs(profile, exist_ok=True)
            return playwright.chromium.launch_persistent_context(
                profile, args=args, viewport=view,
                device_scale_factor=1, executable_path=path,
                ignore_default_args=list(ignore), env=env, locale=locale,
                has_touch=touch,
                # Refused, and fetched by Downloads instead: see why there.
                accept_downloads=False,
                service_workers="block" if kiosk else "allow",
            )
        return playwright.chromium.launch(
            args=args, executable_path=path,
            ignore_default_args=list(ignore), env=env,
        ).new_context(viewport=view, device_scale_factor=1, locale=locale,
                      has_touch=touch, accept_downloads=False,
                       service_workers="block" if kiosk else "allow")

    # A panel's only input is a finger, and the browser was telling every site
    # it had no touchscreen at all -- navigator.maxTouchPoints 0, measured. On
    # an ordinary desktop page that changes nothing, but it is a flat
    # contradiction on a page given a tablet or phone user agent, which is the
    # same fault as a user agent whose client hints disagree with it: two
    # statements about one device that cannot both be true.
    #
    # Safe for the way contacts are replayed, which was the thing to check
    # before offering it: measured with has_touch on, a press still fires
    # pointerdown, mousedown, mouseup and click in that order, and
    # mouse.wheel still scrolls the same 200 pixels. Pointer events are the
    # modern unified path and fire either way; a page listening ONLY for
    # touchstart would not be reached, and none has been seen doing that.
    #
    # Off with --no-touch, where the claim would be untrue.
    def playwrights_own():
        """Playwright's own browser -- the FULL Chromium, not the shell.

        launch() with no path picks the headless SHELL, which is a cut-down
        build and looks like one. Measured against the full Chromium that the
        same install already carries, same disguise applied, on a page served
        over 127.0.0.1:

                                 shell        full Chromium
          window.chrome          undefined    object
          chrome.loadTimes       no           yes
          navigator.plugins      0            5
          pdfViewerEnabled       false        true
          Notification.permission  denied     default

        Every one of those is something a real Chrome has and a site can ask
        for in a line, and the shell is wrong on all five. It matters for
        anybody trying to SIGN IN from a panel -- which is what an account,
        and therefore a subscription, needs -- and that is the one thing a
        cut-down browser is most likely to be refused for.

        It costs about a tenth more processor for the same work and nothing at
        all in frame rate: measured on a page painting continuously through a
        screencast, 59.6 frames a second against 59.1, 8.0s of CPU against
        8.8s over the same twelve seconds.

        executable_path names the full one; launch() without it does not use
        it. Wrapped at every step, because this is a preference and a panel
        must never go dark over one.
        """
        try:
            full = playwright.chromium.executable_path
        except Exception:  # noqa: BLE001 - older Playwright, or no registry
            full = None
        if full and os.path.exists(full):
            try:
                return start(full)
            except Exception as err:  # noqa: BLE001 - fall back and say so
                why = " ".join(str(err).split())[:160]
                print(f"Browser: the full Chromium would not start ({why}), "
                      f"trying the headless shell")
        try:
            return start(None)
        except Exception as err:  # noqa: BLE001 - this one really is the end
            # The add-on's image installs the full Chromium with --no-shell, so
            # there is usually nothing here to fall back TO. Say which browsers
            # were looked for rather than letting a bare "Executable doesn't
            # exist" reach a log somebody has to guess from.
            why = " ".join(str(err).split())[:200]
            print(f"Browser: no browser would start. Looked for a system one, "
                  f"then Playwright's Chromium at {full or 'an unknown path'}, "
                  f"then its headless shell. Last error: {why}")
            raise

    if executable is None:
        return playwrights_own()
    try:
        return start(executable)
    except Exception as err:  # noqa: BLE001 - anything at all means fall back
        # Collapsed, because Playwright's own message runs to several lines
        # and a log that wraps is a log nobody reads.
        why = " ".join(str(err).split())[:160]
        print(f"Browser: {executable} would not start ({why}), "
              f"using Playwright's own")
        return playwrights_own()


def watch_failed_requests(context, limit=12):
    """Say which requests the page could not make, and why, once per cause.

    Built because a panel showing YouTube's "le contenu n'est pas disponible"
    was diagnosed twice from guesswork and twice wrongly. A page that half
    works is a page where some requests fail, and the browser knows exactly
    which and exactly why -- a name that did not resolve is a filtered DNS, a
    connection refused is something in the way, a blocked-by-client is the
    browser itself. From the panel all three look identical.

    Grouped by host and reason and printed once each, capped, because a page
    that is failing is usually failing hundreds of times a second and a log
    nobody can read is no better than no log.
    """
    seen = set()
    explained = []

    def note(request):
        try:
            from urllib.parse import urlsplit

            host = urlsplit(request.url).hostname or "?"
            failure = request.failure or "?"
            # Not a failure. A media player aborts range requests constantly
            # -- switching quality, seeking, closing a stream it no longer
            # needs -- and reporting those sent a real diagnosis chasing
            # googlevideo.com when nothing there had gone wrong at all.
            if "ERR_ABORTED" in failure:
                return
            key = (host, failure)
            if key in seen or len(seen) >= limit:
                return
            seen.add(key)
            if len(seen) == limit:
                print("Network: (further failures not listed)")
            print(f"Network: {host} -- {failure}")
            # Said once. A name that does not resolve can be this machine's
            # resolver -- on a Home Assistant box the Supervisor's own DNS
            # container rather than the router -- and that is the failure
            # that looks least like itself from the panel: a video whose next
            # segment cannot be fetched does not error, it simply runs its
            # buffer down to nothing and stops (googlevideo.com, once). But a
            # news site's advert names fail the same way when the advert's
            # address is gone, so the line no longer says it is always the
            # DNS -- it said so over sync.outbrainimg.com on Google News.
            if "ERR_NAME_NOT_RESOLVED" in failure and not explained:
                explained.append(True)
                print(
                    "Network: a name that does not resolve is either an "
                    "address the site no longer uses -- often an advert's "
                    "-- or this machine's DNS. Only if a page or a video "
                    "stops at the same moment: Home Assistant's Settings > "
                    "System > Network > DNS servers."
                )
        except Exception:  # noqa: BLE001 - a diagnostic must never cost a page
            pass

    context.on("requestfailed", note)


def pick_browser(wanted):
    """Settle which browser executable to run, and say why.

    "auto" prefers a browser installed on the machine over the one Playwright
    downloaded, for one reason only: the downloaded one has no proprietary
    codecs. Everything else about it is fine, and if there is no system browser
    the downloaded one is what runs, exactly as before.
    """
    if wanted in ("", "off", "none"):
        return None
    if wanted != "auto":
        if not os.path.exists(wanted):
            print(f"Browser: {wanted} is not there, using Playwright's own")
            return None
        return wanted
    for path in SYSTEM_BROWSERS:
        if os.path.exists(path):
            return path
    return None


WIDEVINE_PROBE_JS = """async () => {
  if (!window.isSecureContext) return null;
  if (!navigator.requestMediaKeySystemAccess) return 'no';
  try {
    await navigator.requestMediaKeySystemAccess('com.widevine.alpha', [{
      initDataTypes: ['cenc'],
      videoCapabilities: [{contentType: 'video/mp4; codecs="avc1.42E01E"'}],
    }]);
    return 'yes';
  } catch (e) { return 'no'; }
}"""


def report_drm(page):
    """Say once whether this browser can play a site that requires Widevine.

    Asked on the page rather than at startup, because the question cannot be
    answered anywhere else: the API exists only in a secure context, and the
    page is `about:blank` when the browser is first looked at -- measured, the
    API is absent there and present on http://127.0.0.1.

    And asked for `com.widevine.alpha` specifically rather than for the API,
    because the two are different questions: the shipped Chromium HAS the API
    in a secure context and answers NotSupportedError for Widevine. Netflix,
    Prime Video and Disney+ need the second answer, not the first.

    Nothing is printed on an insecure page -- a dashboard served over plain
    http cannot be asked at all, and a "no" from there would be a lie.
    """
    if getattr(report_drm, "said", False):
        return
    try:
        answer = page.evaluate(WIDEVINE_PROBE_JS)
    except Exception:  # noqa: BLE001 - a diagnostic must never cost the picture
        return
    if answer is None:
        return
    report_drm.said = True
    # The brands a page reads, said once from the first secure page because
    # that is the only place they exist. With the user agent given at launch
    # (launch_agent) no override sets them: they are the browser's own, and
    # whether Google Chrome running headless names itself in them was not
    # measured -- Playwright's Chromium does not. This line settles it.
    try:
        brands = page.evaluate(
            "navigator.userAgentData ? navigator.userAgentData.brands"
            ".map(b => b.brand).join(', ') : ''")
    except Exception:  # noqa: BLE001 - a diagnostic must never cost the picture
        brands = ""
    if brands:
        print(f"Browser: pages read its brands as {brands}"
              + (" -- that names it headless" if "Headless" in brands
                 else ""))
    if answer == "yes":
        print("Browser: Widevine DRM is available")
    else:
        print(
            "Browser: no Widevine DRM, so Netflix, Prime Video, Disney+ and "
            "anything else that requires it will not play. Google Chrome "
            "carries it; the Chromium Playwright downloads does not, and a "
            "distribution's Chromium usually does not either. The line above "
            "says which browser is running."
        )


def report_media(page):
    """Print what this browser can decode, and warn when a video site will fail.

    Printed always rather than on demand, because the failure it predicts is
    silent from here and unmistakable from the panel: the video starts, runs
    for a few seconds and stops with a message from the site rather than from
    the browser. Nothing in the sender's log said why until this line existed.
    """
    try:
        can = page.evaluate(MEDIA_PROBE_JS)
    except Exception as err:  # noqa: BLE001 - never fail to start over this
        print(f"Browser: could not be asked what it decodes ({err})")
        return
    yes = lambda k: "yes" if can.get(k) else "no"  # noqa: E731
    # No DRM field here any more, and it is worth saying why it went.
    #
    # It used to print `DRM yes/no` from whether
    # navigator.requestMediaKeySystemAccess exists, and that was wrong twice
    # over. Measured on the shipped build: on about:blank -- which is the page
    # this runs on -- the API does not exist AT ALL, so the line said `DRM no`
    # for every browser whatever it carried. And in a secure context, where it
    # does exist, its existence still says nothing about Widevine: asked for
    # com.widevine.alpha the same browser answers NotSupportedError.
    #
    # A field that is always no, and whose yes would not mean what a reader
    # takes it to mean, is worse than no field. What replaces it is asked on
    # the real page, once, and only where the answer can be true -- see
    # report_drm().
    print(
        f"Browser: decodes H.264 {yes('h264')}, AAC {yes('aac')}, "
        f"VP9 {yes('vp9')}, AV1 {yes('av1')}, Opus {yes('opus')}"
    )
    if not can.get("h264") or not can.get("aac"):
        print(
            "Warning: this browser has no H.264 and no AAC, so a video site "
            "that offers no other format will start a video and then stop it "
            "-- YouTube says 'un probleme est survenu'. Install a Chromium "
            "packaged by your distribution and the sender will prefer it, or "
            "point --browser at one."
        )


# What a headless build calls itself in the client hints, and what a real
# Chrome calls itself instead. Only the brand name differs: the versions, the
# platform and everything else stay the browser's own.
HEADLESS_BRAND = "HeadlessChrome"
CHROME_BRAND = "Google Chrome"

_AGENT_DATA_JS = """async () => {
  const d = navigator.userAgentData;
  if (!d) return null;
  const hi = await d.getHighEntropyValues([
    'architecture', 'bitness', 'fullVersionList', 'model',
    'platformVersion', 'uaFullVersion', 'wow64',
  ]);
  return {
    brands: d.brands, mobile: d.mobile, platform: d.platform,
    architecture: hi.architecture || '', bitness: hi.bitness || '',
    fullVersionList: hi.fullVersionList || [], model: hi.model || '',
    platformVersion: hi.platformVersion || '',
    uaFullVersion: hi.uaFullVersion || '', wow64: !!hi.wow64,
  };
}"""


def _agent_metadata(page, version, agent=None):
    """The client hints to send beside the user agent, with no headless brand.

    Read from the page when that is possible and synthesised when it is not,
    which is the usual case here: `navigator.userAgentData` only exists in a
    secure context, and the page is still `about:blank` when the disguise is
    put on. Measured -- it comes back None on `about:blank` and on a data:
    URL, and works on http://127.0.0.1.

    Synthesising is safe because the list is not a secret. A real Chrome sends
    three brands: Chromium, Google Chrome, and one deliberately meaningless
    entry that exists to stop servers matching on the list exactly. Only the
    versions have to be right, and those come from the browser itself.
    """
    try:
        data = page.evaluate(_AGENT_DATA_JS)
    except Exception:  # noqa: BLE001 - a disguise must never fail a start
        data = None

    def rename(brands):
        return [
            {"brand": CHROME_BRAND if b["brand"] == HEADLESS_BRAND else b["brand"],
             "version": b["version"]}
            for b in brands or []
        ]

    # A user agent given by hand is a DIFFERENT browser being claimed, so the
    # browser's own answer is the wrong one to send beside it. This is what a
    # panel asking for YouTube's television interface runs into: the string
    # says Chrome 85 on an armv7l box and, left alone, the hints beside it
    # would say Chromium 141 -- two headers about one browser that disagree,
    # which is the same class of fault as sending no hints at all.
    if agent is not None:
        data = None

    if data and data.get("brands"):
        return {
            "brands": rename(data.get("brands")),
            "fullVersionList": rename(data.get("fullVersionList")),
            "fullVersion": data.get("uaFullVersion", ""),
            "platform": data.get("platform", ""),
            "platformVersion": data.get("platformVersion", ""),
            "architecture": data.get("architecture", ""),
            "model": data.get("model", ""),
            "mobile": bool(data.get("mobile")),
            "bitness": data.get("bitness", ""),
            "wow64": bool(data.get("wow64")),
        }

    # Everything below describes whatever is being CLAIMED, which is the given
    # string when there is one and the browser's own otherwise.
    claimed = agent if agent is not None else version.get("userAgent", "")
    if agent is not None:
        match = re.search(r"Chrome/(\d[\d.]*)", claimed)
        if match is None:
            # Not a Chromium being claimed at all -- a smart television, say.
            # Such a browser sends no Sec-CH-UA, and the hints vanishing is
            # then the honest answer rather than the contradiction it would be
            # for a claimed Chrome.
            print("Browser: the user agent given is not a Chrome, so no "
                  "client hints are sent with it")
            return None
        full = match.group(1)
    else:
        try:
            full = version.get("product", "").split("/", 1)[1]
        except IndexError:
            return None
    agent = claimed
    major = full.split(".")[0]
    # The platform has to agree with the user agent string, or the two
    # contradict each other and we are back where we started.
    os_name = "Linux"
    for token, name in (("Windows", "Windows"), ("Mac OS X", "macOS"),
                        ("CrOS", "Chrome OS"), ("Android", "Android")):
        if token in agent:
            os_name = name
            break
    # Chrome on Linux reports the kernel version here, and an empty one is
    # itself a small oddity in a set of headers whose whole point is to look
    # ordinary. Only claimed where it is known to be what Chrome would say.
    try:
        os_version = os.uname().release if os_name == "Linux" else ""
    except Exception:  # noqa: BLE001 - not worth failing a start over
        os_version = ""
    return {
        "brands": [
            {"brand": "Chromium", "version": major},
            {"brand": CHROME_BRAND, "version": major},
            {"brand": "Not?A_Brand", "version": "24"},
        ],
        "fullVersionList": [
            {"brand": "Chromium", "version": full},
            {"brand": CHROME_BRAND, "version": full},
            {"brand": "Not?A_Brand", "version": "24.0.0.0"},
        ],
        "fullVersion": full,
        "platform": os_name,
        "platformVersion": os_version,
        "architecture": "x86" if "x86_64" in agent or "Win64" in agent else "",
        "model": "",
        "mobile": "Android" in agent,
        "bitness": "64" if "x86_64" in agent or "Win64" in agent else "",
        "wow64": False,
    }


def _alert_body(text):
    """An alert line's JSON, checked: {url, name, seconds}, or None."""
    try:
        body = json.loads(text)
        url = str(body["url"])
        seconds = int(body.get("seconds", 30))
    except (ValueError, TypeError, KeyError, AttributeError):
        return None
    if not url.startswith(("http://", "https://")):
        return None
    name = " ".join(str(body.get("name") or "").split())[:80] or "Camera"
    return {"url": url, "name": name,
            "seconds": max(5, min(300, seconds))}


def _notice_body(text):
    """A notice line's JSON, checked: {title, message, seconds}, or None.

    Words are made one line each and held to a length a screen can show: a
    notification is a glance, and the text comes from an automation somebody
    wrote, so it is taken as it is and nothing in it is trusted to be short.
    """
    try:
        body = json.loads(text)
        seconds = float(body.get("seconds") or NOTICE_SECONDS)
    except (ValueError, TypeError, AttributeError):
        return None
    if not isinstance(body, dict):
        return None
    title = " ".join(str(body.get("title") or "").split())[:80]
    message = " ".join(str(body.get("message") or "").split())[:300]
    if not title and not message:
        return None
    return {"title": title, "message": message,
            "seconds": max(NOTICE_MIN_S, min(NOTICE_MAX_S, seconds))}


def _is_gain(text):
    try:
        value = float(text)
    except ValueError:
        return False
    return 0.0 <= value <= 1.0


class Control:
    """Keys handed to this sender on stdin by whatever started it.

    The board's own return channel carries a remote or a gamepad paired to the
    PANEL. This is the same keys arriving from the other side: something
    running beside this process, which is the add-on's HomeKit accessory, so a
    telephone's own television remote drives the page with nothing paired to
    the board at all and no Bluetooth anywhere in the path.

    It yields exactly the pairs `parse_messages` yields -- ("key", name) and
    ("home", True) -- so the loop keeps ONE place that acts on a key. Two
    places would drift the moment either gained a behaviour, which is the
    hand-copied pair this project keeps paying for.

    A thread, because reading stdin blocks and this loop must never: a control
    channel that stopped the picture would be the accessory costing the very
    thing it is an accessory to.

    The queue drops the OLDEST, like the board's touch queue and for the same
    reason: a button pressed ten seconds ago is not what somebody is waiting
    to see happen.
    """

    def __init__(self, stream=None):
        self._queue = collections.deque(maxlen=64)
        self._stream = sys.stdin if stream is None else stream
        self._thread = threading.Thread(target=self._read, daemon=True)
        self._thread.start()

    def _read(self):
        try:
            for line in self._stream:
                word, _, rest = line.strip().partition(" ")
                if word == "key" and rest:
                    self._queue.append(("key", rest))
                elif word == "home":
                    self._queue.append(("home", True))
                elif word == "open" and rest:
                    # A link to open, asked for by voice. The add-on sends
                    # only addresses from the configured links.
                    self._queue.append(("open", rest))
                elif word == "media" and rest in MEDIA_WORDS:
                    # A transport button -- the iPhone's television remote's
                    # play/pause through the add-on's HomeKit accessory.
                    self._queue.append(("media", rest))
                elif word in ("type", "search") and rest:
                    # What somebody said, to be typed into the page: the
                    # add-on's voice links, "écris ..." and "cherche ...".
                    self._queue.append((word, rest))
                elif word == "alert":
                    # A camera to show (see Alert). Never printed whole: its
                    # address carries the camera's access token.
                    body = _alert_body(rest)
                    if body is None:
                        print("Control: an alert that is not one -- ignored")
                    else:
                        self._queue.append(("alert", body))
                elif word == "notify":
                    # A notification from Home Assistant, shown over the
                    # page (see Toasts). Its words are never printed: an
                    # automation may put anything in them.
                    body = _notice_body(rest)
                    if body is None:
                        print("Control: a notification with nothing to say "
                              "-- ignored")
                    else:
                        self._queue.append(("notify", body))
                elif word == "share" and not rest:
                    # The page this screen shows, for the add-on to send to a
                    # telephone: "envoie ça sur mon téléphone".
                    self._queue.append(("share", True))
                elif word == "volume" and _is_gain(rest):
                    # A telephone's volume button, turned into a gain by the
                    # add-on, which keeps the level across restarts of this
                    # process. Only this channel carries it: the board has a
                    # volume of its own, in its own YAML.
                    self._queue.append(("volume", float(rest)))
                elif word == "gesture" and rest in HOME_GESTURES:
                    # The way home, chosen in the launcher's Reglages while
                    # this panel runs.
                    self._queue.append(("gesture", rest))
                elif word:
                    # Never silently. A control line nobody acts on is the
                    # exact silence this project keeps having to break, and
                    # the line is short enough to print whole.
                    print(f"Control: {line.strip()!r} is not a line this "
                          f"sender knows")
        except (OSError, ValueError):
            # The far end closed, or the stream went away with the process
            # that owned it. Nothing to do and nothing to say: the picture is
            # not this channel's business.
            pass

    def drain(self):
        """Everything said since the last call. Never blocks."""
        out = []
        while self._queue:
            out.append(self._queue.popleft())
        return out


# The override present_browser set on the panel's page, if it set one: what
# route_agents puts back when the panel leaves a page that asked for another
# user agent. Empty when the browser says what it is by itself, and then an
# empty user agent is what clears an override.
PRESENTED = {}

# Called with an address just before the panel's page is sent there, by
# go_to; set by route_agents when some link asked for a user agent.
BEFORE_GOING = [None]


def present_browser(session, page, keyboard_wanted, wanted_agent,
                    launched_as=None):
    """Name the browser, warn if it is too old, and settle what it says it is.

    Both answers come out of one Browser.getVersion, and it is asked through a
    page's session rather than through the browser object, because a profile
    kept on disk is launched as a context and has no browser object to ask.

    A stale Chromium is invisible from everywhere else: pages render, touches
    land, nothing errors. The only symptom is a keyboard drawn underneath the
    dashboard rather than above it, which looks exactly like one that is not
    drawn at all -- the keys still work, because the hit test is arithmetic in
    here and never asks the page what is on top.

    And a headless one announces itself, in the user agent and in
    navigator.webdriver alike. Plenty of sites read those and serve something
    else: a cut-down page, an interstitial, or a refusal. YouTube says
    "navigateur non compatible", and there is then no search box on the page at
    all -- which from a panel looks exactly like a keyboard that will not come
    up, and was reported as one. The replacement is built from the browser's
    own string, so the platform token stays right wherever this runs.

    `launched_as` is the agent the browser was started with (launch_agent);
    when the browser reports exactly that, it is already said everywhere and
    nothing is overridden here.

    Returns the user agent that was set, or None if it was left alone.
    """
    try:
        version = session.send("Browser.getVersion")
    except Exception as err:  # noqa: BLE001 - not worth failing to start over
        print(f"Browser: could not be asked what it is ({err})")
        return None
    print(f"Browser: {version.get('product', 'unknown')}")
    try:
        major = int(version["product"].split("/")[1].split(".")[0])
    except (KeyError, ValueError, IndexError):
        major = None
    if keyboard_wanted and major is not None and major < POPOVER_SINCE:
        print(
            f"Warning: Chromium {major} is older than {POPOVER_SINCE}, where "
            f"the popover API arrived, so the keyboard will be drawn in the "
            f"page rather than above it and Home Assistant's own dialogs will "
            f"cover it. Rebuild the add-on to get a current browser."
        )
    if wanted_agent == "off":
        return None
    agent = wanted_agent
    if not agent:
        real = version.get("userAgent", "")
        if launched_as and real == launched_as:
            print(f"Browser: saying it is {real}, in every frame")
            return real
        if "Headless" not in real:
            return None
        agent = real.replace("HeadlessChrome/", "Chrome/").replace("Headless", "")
    # The user agent string is only half of what a browser says about itself,
    # and changing it alone makes matters worse rather than better.
    #
    # Measured on the shipped build. Left alone, every request carries
    # `sec-ch-ua: "HeadlessChrome";v="141", ...` and navigator.userAgentData
    # says the same -- so cleaning the string fools nobody who reads the
    # headers, which Google does. And overriding the string WITHOUT metadata
    # does something worse: the client hints vanish altogether. brands comes
    # back as [], and the request carries no sec-ch-ua at all. A browser
    # claiming to be Chrome while sending no Sec-CH-UA is a contradiction no
    # real Chrome produces, and a far louder automation signal than the honest
    # answer it replaced.
    #
    # So the metadata goes with it, built from the browser's own values with
    # the one brand that gives it away renamed -- which is exactly what a real
    # Chrome advertises.
    metadata = _agent_metadata(page, version,
                               agent if wanted_agent else None)
    params = {"userAgent": agent}
    if metadata:
        params["userAgentMetadata"] = metadata
    try:
        session.send("Emulation.setUserAgentOverride", params)
    except Exception as err:  # noqa: BLE001 - the honest one still works
        print(f"Browser: would not be disguised ({err})")
        return None
    # What a page that asked for another agent goes back to (route_agents).
    PRESENTED.clear()
    PRESENTED.update(params)
    brands = ", ".join(b["brand"] for b in (metadata or {}).get("brands", []))
    print(f"Browser: saying it is {agent}")
    print("Browser: and its brands are " + (brands or "not set, which is a tell"))
    return agent


# What asked for the way back, in words, so one line says which of the four it
# was instead of leaving a reader to work it out from what is missing.
HOW = {
    "swipe": "swiped, ",
    "edge swipe": "swiped in from the edge, ",
    "board": "asked by the board, ",
}


def stamp():
    """HH:MM:SS.mmm from ONE reading of the clock.

    Two readings disagree at a second boundary, and a log read for tenths is
    exactly where that shows: a real one carried 19:27:30.9 followed by
    19:27:30.0 for a later line.
    """
    now = time.time()
    return time.strftime("%H:%M:%S", time.localtime(now)) + f".{int(now % 1 * 1000):03d}"


def origin_of(url):
    """Scheme and host, which is what a browser scopes storage to."""
    from urllib.parse import urlsplit

    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


def install_carplay(context, links, ha_origins):
    """Offer the pairing UI only at configured links on this panel's own HA.

    The page uses the frontend's existing session. No token, new service
    endpoint or arbitrary JavaScript from a link is passed to the page.
    """
    allowed = []
    for link in links:
        try:
            url = urllib.parse.urlsplit(link)
            if (url.scheme in ("http", "https") and url.hostname
                    and url.username is None and origin_of(link) in ha_origins
                    and re.fullmatch(r"portall-carplay:[a-z0-9_]{1,80}", url.fragment)):
                allowed.append(link)
        except ValueError:
            continue
    if not allowed:
        if links:
            print("CarPlay: use the same origin as a Home Assistant link with a token.")
        return
    here = os.path.dirname(os.path.abspath(__file__))
    script = os.path.join(here, "carplay.js")
    if not os.path.isfile(script):  # Running the sender from the source tree.
        script = os.path.join(here, "..", "..", "portall", "carplay.js")
    try:
        with open(script, encoding="utf-8") as src:
            code = src.read()
    except OSError:
        print("CarPlay: missing pairing page, keeping the normal dashboard.")
        return
    context.add_init_script("(() => { const links = " + json.dumps(allowed)
                            + ";\n" + code + "\n})();")


def install_tokens(context, pairs):
    """One token per Home Assistant, each guarded by its own origin.

    A house has one dashboard and a panel usually shows it, which is why this
    took a single token for so long. What broke that is the launcher: the
    token belongs to the Home Assistant LINK rather than to the panel, so a
    panel can carry the house's dashboard alongside pages that must never see
    it. One origin is written at most once -- the panel's own token first, so
    a panel that overrides the house keeps its own.
    """
    done = set()
    for url, token in pairs:
        origin = origin_of(url)
        if not origin or origin in done or not token:
            continue
        done.add(origin)
        install_token(context, url, token)
    return sorted(done)


def install_token(context, url, token):
    """Write the token where the frontend expects to find it after a login.

    Home Assistant's frontend keeps its session in local storage under
    hassTokens. A long-lived token cannot be refreshed, so the expiry is set far
    enough out that it is never reached; the frontend checks it before deciding
    to refresh.
    """
    origin = origin_of(url)
    tokens = {
        "access_token": token,
        "token_type": "Bearer",
        "expires_in": 315360000,
        "hassUrl": origin,
        "clientId": None,
        "expires": int(time.time() * 1000) + 315360000000,
        "refresh_token": "",
    }
    # Only on Home Assistant's own origin, and this is not tidiness.
    #
    # An init script runs on every document the context ever loads, and
    # `localStorage` belongs to whichever origin that document is on. A panel
    # that only ever showed one dashboard never noticed; a panel used as a
    # launcher visits YouTube, Jellyfin and whatever else is on the page, and
    # the house's long-lived token was being written into the storage of every
    # one of them, where any script on the page can read it.
    #
    # The same guard is what fixes the login screen. The record carries the
    # address it belongs to, and the frontend ignores one whose `hassUrl` is
    # not its own -- so a token installed for the launcher's origin left Home
    # Assistant asking to log in, with the record sitting right there in its
    # storage naming somewhere else. Measured against a real Home Assistant:
    # the dashboard renders when the origins agree and does not when they do
    # not.
    context.add_init_script(
        f"if (window.location.origin === {json.dumps(origin)}) "
        f"window.localStorage.setItem('hassTokens', "
        f"{json.dumps(json.dumps(tokens))});"
    )


def open_page(page, args):
    """Navigate to the page and wait for it to be worth photographing.

    Called again every time the page has been parked while the panel slept, so
    the waits belong here rather than inline: a dashboard that came back
    without them would be photographed as an empty shell and that empty shell
    would become the picture every later difference is measured against.
    """
    from playwright.sync_api import TimeoutError as PageTimeout

    # Not networkidle: the frontend holds a websocket open for as long as it
    # runs, and waiting for the network to go quiet would wait forever.
    try:
        page.goto(args.url, wait_until="domcontentloaded", timeout=LOAD_TIMEOUT_S * 1000)
    except PageTimeout:
        # A page that is slow is not a page that is broken, and refusing to
        # show it is the worse of the two failures. This took the whole sender
        # down on a panel pointed at youtube.com: the navigation had committed
        # and the site simply had not finished, so every sixty-one seconds the
        # add-on threw its browser away and started again, for ever, and the
        # panel never showed anything at all. The browser is still loading it;
        # the screencast shows whatever paints, the way it does for every other
        # change on the page.
        print(
            f"Warning: {args.url} had not finished loading after "
            f"{LOAD_TIMEOUT_S}s -- showing it as it comes"
        )
    except Exception as err:  # noqa: BLE001 - the caller decides what to do
        # This one really did fail: a name that does not resolve, a refused
        # connection, a scheme nothing will serve. Say what is likely and let
        # the caller try again rather than ending.
        explain_unreachable(args.url, err)
        return False
    # Asked once and remembered. A panel used as a launcher is pointed at a
    # page of links and still wants the token, so that a Home Assistant tile
    # opens logged in -- and on that page the element never appears. Waiting
    # thirty seconds for it is bearable once at startup and is not bearable
    # every time the corner brings the panel home: the loop is blocked
    # throughout, so the panel simply stops for half a minute.
    # A token pointed somewhere else is a panel saying outright that this page
    # is not that dashboard -- it starts on a launcher, and the token is for
    # the tile. There is nothing here to wait thirty seconds for.
    # A panel started on the launcher is told so outright, because nothing
    # else here can work it out. The test below needs a token to compare
    # addresses with, and a launcher panel usually has none -- the tokens live
    # on the links now -- so is_home_assistant stays UNKNOWN, and unknown takes
    # the three-second settle written for Home Assistant's staged paint. On a
    # page of links that is three seconds of a stopped panel, paid again every
    # time the corner brings it home.
    if getattr(args, "not_home_assistant", False):
        open_page.is_home_assistant = False
        open_page.is_launcher = True
    elsewhere = bool(args.token_url) and origin_of(args.token_url) != origin_of(args.url)
    if elsewhere:
        # Known, not merely unasked: this page is not that dashboard. It also
        # buys the shorter settle below -- Home Assistant paints in stages and
        # is worth three seconds, a page of links is not, and the panel is
        # dark for every one of them.
        open_page.is_home_assistant = False
    if args.token and not elsewhere and open_page.is_home_assistant is not False:
        try:
            page.wait_for_selector("home-assistant", timeout=30000)
            open_page.is_home_assistant = True
        except Exception:  # noqa: BLE001 - a page without it is still worth sending
            open_page.is_home_assistant = False
            print("Warning: this does not look like a Home Assistant page, "
                  "so it will not be waited for again")
    # Home Assistant paints in stages -- shell, then cards, then their data --
    # and the first picture is the one full redraw everything else is a
    # difference from, so it is worth letting settle. A page that is not Home
    # Assistant has no such staging, and three seconds of a blocked loop is
    # three seconds of a panel that has stopped.
    page.wait_for_timeout(settle_ms())
    # Where it actually ENDED UP, when that is not where it was sent. A site
    # may decide the browser is not the sort it serves that address to and
    # redirect: youtube.com/tv does exactly that unless the browser says it is
    # a television, and the panel then shows the ordinary site with a notice
    # on it. From the log that was indistinguishable from the address being
    # wrong, because nothing ever said which page arrived.
    #
    # Only when it differs, so an ordinary panel gains no line, and compared
    # with the trailing slash a browser adds by itself discounted.
    # Once, on the first page that can answer it. A panel that never opens a
    # secure page never gains the line, which is right: it would be a guess.
    report_drm(page)
    try:
        landed = page.url
    except Exception:  # noqa: BLE001 - never worth failing a start over
        landed = ""
    if landed and landed.rstrip("/") != args.url.rstrip("/"):
        print(f"Arrived at {landed} (asked for {args.url})")
    return True


def greet_avatar(page):
    """The launcher's face says hello to whoever just woke the panel.

    Asked when the board says the screen is back on. True if a face answered;
    any other page has none, and a page that refuses costs the greeting and
    never the picture.
    """
    try:
        return bool(page.evaluate(
            "() => !!(window.portallAvatar && window.portallAvatar.greet"
            " && window.portallAvatar.greet())"))
    except Exception:  # noqa: BLE001 - an accessory must never cost the picture
        return False


def _same_page(a, b):
    """Two addresses for one page: a fragment and a trailing slash aside."""
    return ((a or "").split("#")[0].rstrip("/")
            == (b or "").split("#")[0].rstrip("/"))


def link_history(session, home, left=()):
    """Where the page stands in its own history, against the panel's home.

    Returns (entries, current, start). `start` is the index of the first page
    after the LAST visit to the panel's own page -- the page a link opened,
    whichever way it was opened (a tile, a voice, an ordinary link) -- or None
    when the panel's own page is not behind it at all. Read from the browser's
    history rather than remembered here, because a link can be followed in
    ways this program is never told about.

    `left` are the ids of history entries a link was opened FROM when that
    was not the panel's own page -- a voice asking for another link while one
    is showing -- since nothing in the history marks those: the entry after
    one of them starts a link exactly as the entry after home does. The id of
    the page being left, read before the navigation, rather than the new
    one's after it: at commit the history may not have moved on yet, and
    marking the entry it still points at marks the wrong link.
    """
    history = session.send("Page.getNavigationHistory")
    entries = history.get("entries") or []
    current = min(history.get("currentIndex", len(entries) - 1),
                  len(entries) - 1)
    for index in range(current - 1, -1, -1):
        if entries[index].get("id") in left \
                or _same_page(entries[index].get("url"), home):
            return entries, current, index + 1
    return entries, current, None


def go_to(page, url):
    """Navigate the panel's page to an address, as a typed address would.

    The half of open_link that does not involve the face, and the whole of
    what a tile tapped on the launcher now does: page.goto is a navigation
    the browser treats like the address bar, so a site's SameSite=Strict
    login cookie goes with it -- where a link followed from the launcher, a
    different site, leaves it behind (see FOLLOW_JS in the add-on's
    launcher.py, and the measurement there).
    """
    from playwright.sync_api import TimeoutError as PageTimeout

    # Before the request exists, so even its first one says what the link
    # asked for -- see route_agents.
    if BEFORE_GOING[0] is not None:
        BEFORE_GOING[0](url)

    # "commit", not "domcontentloaded": return as soon as the site has
    # answered and its page has started. The loop is blocked while goto
    # waits, so every picture of the page loading waited too -- a site whose
    # script takes 1.5 s to arrive left the launcher frozen on the panel for
    # the whole 1.5 s and then showed the page at once, which reads as the
    # add-on hanging. Measured by tools/checklinkspeed.py: the page's first
    # paint reaches the panel after 40-60 ms instead of never, and the whole
    # page as early as before. Chromium keeps the old picture until the new
    # page can paint, so a slow stylesheet shows no white screen either way.
    try:
        page.goto(url, wait_until="commit",
                  timeout=LOAD_TIMEOUT_S * 1000)
    except PageTimeout:
        print(f"Warning: {url} had not finished loading after "
              f"{LOAD_TIMEOUT_S}s -- showing it as it comes")
    except Exception as err:  # noqa: BLE001 - the page stays where it was
        explain_unreachable(url, err)
        return False
    return True


class Follow:
    """Tiles tapped on the launcher, waiting for the loop to open them.

    The page calls `__udispFollow(address)`; this only queues it, because it
    runs inside Playwright's own dispatch and navigating from here would ask
    the browser to do something while it is in the middle of answering. Only
    the panel's HOME origin is listened to: a binding on the context is in
    every page the panel ever shows, and letting any site ask for a navigation
    the browser treats as typed would hand it the very Strict cookies that
    setting exists to withhold from it.
    """

    def __init__(self, home):
        self._origin = _origin_of(home)
        # The bookmarks page's own origin (see Bookmarks), set once it runs.
        # Its taps are told apart: a bookmark opened from it is a step inside
        # the link, so the bar's back returns to the list.
        self.bookmarks = None
        self._queue = collections.deque(maxlen=4)

    def __call__(self, source, url):
        frame = source.get("frame") if isinstance(source, dict) else None
        if frame is None or frame.parent_frame is not None:
            return
        origin = _origin_of(frame.url)
        if origin == self._origin:
            kind = "follow"
        elif self.bookmarks is not None and origin == self.bookmarks:
            kind = "bookmark"
        else:
            return
        if isinstance(url, str) and re.match(r"https?://", url):
            self._queue.append((kind, url))

    def drain(self):
        taken = list(self._queue)
        self._queue.clear()
        return taken


class WallReady:
    """The launcher saying its wallpaper is on screen.

    Coming home to the launcher is a new document, and a page paints as soon
    as it can: from a link on another site its first picture beat the decode
    of a large wallpaper, so the panel showed the launcher on its plain
    ground and then the wallpaper a picture later -- filmed on a Waveshare
    7B, and 5 returns in 6 in tools/checkhomewall.py. The page calls
    `__udispWallReady(wall)` once the picture is decoded and drawn
    (launcher.WALL_READY_JS), and the loop holds that page's pictures until
    then. Only the top frame of the panel's home origin is listened to.

    `has_wall` is what the launcher said the last time it was shown, so one
    with no wallpaper is never waited for; None until it has said anything.
    """

    def __init__(self, home):
        self._origin = _origin_of(home)
        self.has_wall = None
        self.said = False

    def __call__(self, source, wall=None):
        frame = source.get("frame") if isinstance(source, dict) else None
        if frame is None or frame.parent_frame is not None:
            return
        if _origin_of(frame.url) != self._origin:
            return
        self.has_wall = bool(wall)
        self.said = True

    def arm(self):
        """A launcher is about to load: what it says next is about it."""
        self.said = False


# What counts as something being watched or listened to: a media element
# playing with its sound on, in a frame of the page. A camera tile on a
# dashboard plays muted -- a browser only lets a page start a video by itself
# when it is -- so it does not keep the screen saver away; a film does.
PLAYING_JS = """() => [...document.querySelectorAll('video, audio')].some(
  m => !m.paused && !m.ended && m.readyState > 2 && !m.muted && m.volume > 0)"""


# The bar steps aside while a video plays, the way a television's does.
#
# Asked for as: when a video starts on Jellyfin, Netflix, Orange TV or YouTube,
# the panel goes full screen after a few seconds, without the bar -- except on
# a link used for browsing, such as Google, which keeps it. A link says so with
# `keep_bar: true` (--page-keep-bar), matched on the address the LINK opened
# rather than on the page now showing, because browsing from Google goes
# everywhere and the bar must follow it.
#
# What counts as watching is PLAYING_JS's rule with a size on it: a video
# playing with its sound on, at least IMMERSIVE_BIG of the screen. YouTube's
# hover previews and a dashboard's camera tile play muted, so they never hide
# the bar. A touch in the last IMMERSIVE_AFTER_S keeps it too, so it does not
# vanish under a finger on its way to it.
#
# Most players these sites show already fill their page -- Jellyfin's, the
# television interfaces -- and then hiding the bar is all there is to do. A
# player inside a page, like YouTube's ordinary site, is put in full screen
# through the page's own Fullscreen API, on the outermost element that is the
# same box as the video, so the site's controls and subtitles come with it.
# Measured on the shipped Chromium: the request is honoured asked through the
# protocol as a user gesture, the player then covers the whole page, and its
# overlays are still drawn. A key does NOT leave it -- Escape from the sender
# is not the browser's own -- so the way out is the video stopping: a pause, an
# end, a new page. If the page leaves full screen by itself (the site's own
# button), that is respected until the video stops.
IMMERSIVE_AFTER_S = 3.0
IMMERSIVE_LOOK_S = 0.5
IMMERSIVE_LEAVE_S = 1.0
IMMERSIVE_BIG = 0.2
IMMERSIVE_FILLS = 0.85
# How soon after the bar goes the player is looked at again, to be put in full
# screen. The page is laid out without the bar by then -- a resize is laid out
# by the next script that asks -- and waiting a whole IMMERSIVE_LOOK_S made the
# change two jumps half a second apart instead of one.
IMMERSIVE_SETTLE_S = 0.1

# The change into a full-screen video is a crossfade, not a cut.
#
# Asked for once the bar stepping aside worked: the change was abrupt -- the
# bar gone and the page laid out again in one picture, then the player blown
# up to the whole screen in the next. For FADE_S each picture sent is a blend
# of what the panel was showing and what the page shows now, whole, the share
# of the new one growing with time; the end is the page itself, whole, so the
# diff starts again from a picture the panel really has. Every fade starts
# from what is ON THE GLASS: when the player goes full screen while the first
# fade is still running, the next one starts from the blend the panel shows,
# so nothing jumps at all. About eight pictures at 25 a second -- whole ones,
# so it costs what a third of a second of video costs. --fade 0 cuts.
FADE_S = 0.33

# The largest share of this frame's viewport that a video playing with its
# sound on covers, or -1 when none plays.
BIG_VIDEO_JS = """() => {
  let best = -1;
  for (const v of document.querySelectorAll('video')) {
    if (v.paused || v.ended || v.readyState < 3 || v.muted || v.volume === 0)
      continue;
    const r = v.getBoundingClientRect();
    const w = Math.max(0, Math.min(r.right, innerWidth) - Math.max(r.left, 0));
    const h = Math.max(0, Math.min(r.bottom, innerHeight) - Math.max(r.top, 0));
    best = Math.max(best, (w * h) / Math.max(1, innerWidth * innerHeight));
  }
  return [best, !!document.fullscreenElement];
}"""

# Full screen for the player of the largest video playing with its sound on:
# the outermost ancestor that is still the video's own box, so the site's
# overlays come too. Run as a user gesture through the protocol.
FULLSCREEN_JS = """(() => {
  let best = null, area = 0;
  for (const v of document.querySelectorAll('video')) {
    if (v.paused || v.ended || v.readyState < 3 || v.muted || v.volume === 0)
      continue;
    const r = v.getBoundingClientRect();
    if (r.width * r.height > area) { area = r.width * r.height; best = v; }
  }
  if (!best) return Promise.resolve('no video');
  const r = best.getBoundingClientRect();
  let el = best;
  for (let p = best.parentElement; p && p !== document.body
       && p !== document.documentElement; p = p.parentElement) {
    const q = p.getBoundingClientRect();
    if (Math.abs(q.left - r.left) > 8 || Math.abs(q.top - r.top) > 8
        || Math.abs(q.width - r.width) > 16 || Math.abs(q.height - r.height) > 16)
      break;
    el = p;
  }
  const name = el.tagName.toLowerCase() + (el.id ? '#' + el.id : '');
  return el.requestFullscreen().then(() => 'ok ' + name,
                                      e => 'refused ' + name + ': ' + e.message);
})()"""


def keeps_bar(url, page_keep_bar):
    """Whether a link asked to keep its bar over a video (keep_bar: true)."""
    return any((url or "").startswith(prefix) for prefix in page_keep_bar)


class Immersive:
    """Whether the bar stands aside for a video, and the player's full screen.

    The loop asks `tick()` every turn with whether the bar would be shown at
    all; the answer is in `active`, and the loop shows the bar only while that
    is False. Looking costs one evaluate per frame, so it happens every
    IMMERSIVE_LOOK_S rather than every turn.
    """

    def __init__(self, page_keep_bar, verbose=True):
        self.keep_bar = list(page_keep_bar)
        self.verbose = verbose
        self.active = False
        self._since = None        # first look that saw a big video playing
        self._quiet_since = None  # first look that saw none, while active
        self._look_at = 0.0
        self._touch_at = -1e9
        self._ours = False        # this program put a player in full screen
        self._declined = False    # the page left full screen by itself
        self._watched = None      # the page whose new documents are heard
        self._arrived = False     # a new document since the last tick
        self._session = None
        self._kept_for = None     # a link start found to keep its bar
        # Counts the changes the panel would see as a jump: the bar going, and
        # the player put in full screen. The loop crossfades each (FADE_S).
        self.moves = 0

    def touched(self, now):
        self._touch_at = now

    def _on_arrival(self, _page):
        self._arrived = True

    def _say(self, text):
        if self.verbose:
            print(f"Video: {text}", flush=True)

    def _look(self, page):
        """(largest share of the screen a playing video covers, its frame is
        the main one, the main frame is in full screen)."""
        best, main_best, full = -1.0, -1.0, False
        try:
            view = page.viewport_size or {}
        except Exception:  # noqa: BLE001
            view = {}
        top = max(1, view.get("width", 1) * view.get("height", 1))
        for frame in page.frames:
            try:
                share, frame_full = frame.evaluate(BIG_VIDEO_JS)
            except Exception:  # noqa: BLE001 - a frame that went away
                continue
            if frame is page.main_frame:
                full = bool(frame_full)
                main_best = share
            elif share > 0:
                # A share of the frame's own viewport, scaled by the frame's
                # share of the page.
                try:
                    box = frame.frame_element().bounding_box() or {}
                    share *= min(1.0, box.get("width", 0)
                                 * box.get("height", 0) / top)
                except Exception:  # noqa: BLE001
                    continue
            best = max(best, share)
        return best, main_best >= best and main_best > 0, full

    def _leave(self, page, why):
        if self._ours:
            try:
                page.evaluate("() => document.fullscreenElement"
                              " && document.exitFullscreen()")
            except Exception:  # noqa: BLE001 - mid-navigation
                pass
        self._ours = False
        if self.active:
            self._say(f"the bar is back ({why})")
        self.active = False
        self._quiet_since = None

    def tick(self, page, now, eligible, link_start):
        """`eligible`: the bar would be shown. `link_start()`: the address the
        link opened, asked only when it is about to matter."""
        if self._watched is not page:
            # A new DOCUMENT, not a new address: a site that moves to the next
            # video with history.pushState keeps its player, and its full
            # screen, across the change. Only a flag in the handler, which
            # runs inside Playwright's dispatch.
            self._watched = page
            page.on("domcontentloaded", self._on_arrival)
        if self._arrived:
            # What this program put in full screen went with the old
            # document, and the new page is shown with its bar until its own
            # video has played for a while -- not hidden at once because the
            # last page's was.
            self._arrived = False
            self._declined = False
            self._since = None
            if self.active:
                self._leave(page, "a new page")
            self._ours = False
        url = page.url
        if not eligible:
            if self.active:
                self._leave(page, "not a link's page")
            self._since = None
            return
        if now - self._look_at < IMMERSIVE_LOOK_S:
            return
        self._look_at = now
        share, in_main, full = self._look(page)
        playing = share >= IMMERSIVE_BIG
        if self._ours and not full:
            # The site's own button, or the page itself: it decides now.
            self._ours = False
            self._declined = True
            self._leave(page, "the page left full screen")
        if not playing:
            self._since = None
            self._declined = False
            if self.active:
                if self._quiet_since is None:
                    self._quiet_since = now
                elif now - self._quiet_since >= IMMERSIVE_LEAVE_S:
                    self._leave(page, "the video stopped")
            return
        self._quiet_since = None
        if self._since is None:
            self._since = now
        if not self.active:
            if (self._declined or now - self._since < IMMERSIVE_AFTER_S
                    or now - self._touch_at < IMMERSIVE_AFTER_S):
                return
            start = link_start() or url
            if keeps_bar(start, self.keep_bar):
                if self._kept_for != start:
                    self._kept_for = start
                    self._say(f"{start} keeps its bar (keep_bar)")
                return
            self.active = True
            self.moves += 1
            self._say("playing, so the bar stands aside")
            # The page is laid out again without the bar before anything is
            # put in full screen; the next look, soon, decides that.
            self._look_at = now - IMMERSIVE_LOOK_S + IMMERSIVE_SETTLE_S
            return
        if (share < IMMERSIVE_FILLS and in_main and not full
                and not self._ours and not self._declined):
            try:
                if self._session is None:
                    self._session = page.context.new_cdp_session(page)
                answer = self._session.send("Runtime.evaluate", {
                    "expression": FULLSCREEN_JS, "awaitPromise": True,
                    "returnByValue": True, "userGesture": True})
                said = (answer.get("result") or {}).get("value") or ""
            except Exception as err:  # noqa: BLE001 - an accessory
                said = f"refused: {err}"
                self._session = None
            if str(said).startswith("ok"):
                self._ours = True
                self.moves += 1
                self._say(f"full screen on {said[3:]}")
            else:
                # Not asked again for this page: a refusal does not change.
                self._declined = True
                self._say(f"no full screen ({said})")


# The transport buttons, for whatever plays on the page: a car's steering
# wheel, a headset, a remote's media row, a Shield, the iPhone's television
# remote, or `portall.key: pause` from an automation.
#
# THE SITE'S OWN PLAYER FIRST. A page that plays media tells the browser what
# it does for play, pause and next track through the Media Session API
# (navigator.mediaSession.setActionHandler) -- that is how a laptop's media
# keys reach YouTube, Spotify's web player or Jellyfin. A driven browser has no
# such keys, so this records the handlers a page registers, in every frame,
# and calls them: "next" on a page with a playlist is that page's next item,
# not a guess. Only where a page registered nothing does it touch the
# <video>/<audio> element itself -- pause what plays, resume the one furthest
# in -- and "next" with no list to move along is ten seconds forward.
#
# Installed before the page's own scripts, which is what an init script is for:
# a handler registered before the wrapper existed could not be seen.
MEDIA_CONTROL_JS = r"""
(() => {
  if (window.__portallMedia) return;
  const handlers = Object.create(null);
  try {
    const proto = window.MediaSession && window.MediaSession.prototype;
    const original = proto && proto.setActionHandler;
    if (original) {
      proto.setActionHandler = function (action, handler) {
        try {
          if (typeof handler === 'function') handlers[action] = handler;
          else delete handlers[action];
        } catch (e) {}
        return original.apply(this, arguments);
      };
    }
  } catch (e) {}
  const media = () => {
    const found = [];
    const walk = (root) => {
      for (const m of root.querySelectorAll('video, audio')) found.push(m);
      for (const el of root.querySelectorAll('*'))
        if (el.shadowRoot) walk(el.shadowRoot);
    };
    try { walk(document); } catch (e) {}
    return found;
  };
  const playing = (m) => !m.paused && !m.ended;
  const resumable = (m) => m.paused && !m.ended && (m.currentTime > 0 || m.readyState > 0);
  const STEP = { nexttrack: 10, seekforward: 10, previoustrack: -10, seekbackward: -10 };
  window.__portallMedia = {
    state() {
      const all = media();
      return { playing: all.filter(playing).length, paused: all.filter(resumable).length,
               handlers: Object.keys(handlers) };
    },
    act(action) {
      const all = media();
      const on = all.filter(playing);
      const handler = handlers[action];
      if (handler) {
        try { handler({ action: action, seekOffset: 10 }); return 'site'; } catch (e) {}
      }
      if (action === 'pause' || action === 'stop') {
        for (const m of on) m.pause();
        return on.length ? 'element' : '';
      }
      if (action === 'play') {
        const choice = all.filter(resumable).sort((a, b) => b.currentTime - a.currentTime)[0];
        if (!choice) return '';
        const started = choice.play();
        if (started && started.catch) started.catch(() => {});
        return 'element';
      }
      if (STEP[action] !== undefined && on.length) {
        for (const m of on) {
          const end = isFinite(m.duration) ? m.duration : Infinity;
          m.currentTime = Math.max(0, Math.min(end, m.currentTime + STEP[action]));
        }
        return 'seek';
      }
      return '';
    },
  };
})();
"""

MEDIA_WORDS = {
    "playpause": "play/pause", "play": "play", "pause": "pause", "stop": "stop",
    "nexttrack": "next", "previoustrack": "previous",
    "seekforward": "fast forward", "seekbackward": "rewind",
}


def act_on_media(page, action):
    """Do a transport button's action to the page, and say how it was done.

    Every frame is asked what plays in it first, because the player is very
    often in an iframe -- a video embedded in a dashboard, a site's own player
    frame -- and the top document has nothing to pause. Play/pause decides
    which it is from ALL the frames together: anything playing anywhere means
    pause. Returns the line for the log.
    """
    looks = []
    for frame in page.frames:
        try:
            state = frame.evaluate(
                "() => window.__portallMedia ? window.__portallMedia.state() : null")
        except Exception:  # noqa: BLE001 - a frame going away is not news
            state = None
        if state:
            looks.append((frame, state))
    asked = action
    if action == "playpause":
        action = "pause" if any(state["playing"] for _, state in looks) else "play"
    if action in ("pause", "stop"):
        targets = [frame for frame, state in looks if state["playing"]]
    elif action == "play":
        ranked = sorted(
            looks,
            key=lambda fs: (fs[1]["paused"] > 0 and "play" in fs[1]["handlers"],
                            fs[1]["paused"] > 0, "play" in fs[1]["handlers"]),
            reverse=True)
        targets = [frame for frame, state in ranked[:1]
                   if state["paused"] or "play" in state["handlers"]]
    else:
        targets = ([frame for frame, state in looks if action in state["handlers"]][:1]
                   or [frame for frame, state in looks if state["playing"]])
    hows = set()
    for frame in targets:
        try:
            how = frame.evaluate("(a) => window.__portallMedia.act(a)", action)
        except Exception:  # noqa: BLE001 - a frame going away is not news
            how = ""
        if how:
            hows.add(how)
    word = MEDIA_WORDS.get(action, action)
    head = (f"Media: {MEDIA_WORDS['playpause']} -> {word}" if asked == "playpause"
            else f"Media: {word}")
    if "site" in hows:
        return f"{head}, through the site's own player"
    if "element" in hows:
        return f"{head}, on the page's video or audio"
    if "seek" in hows:
        sign = "forward" if action in ("nexttrack", "seekforward") else "back"
        return f"{head} -- no list to move along here, so ten seconds {sign}"
    if action in ("pause", "stop"):
        return f"{head} -- nothing is playing on this page"
    return f"{head} -- nothing on this page can do that"


class AssistantWatch:
    """Follow the launcher's existing Voice follower without blocking capture."""

    ACTIVE = ("surprised", "thinking", "happy")

    def __init__(self, base):
        self.url = base.rstrip("/") + "/assistant-state"
        self.mood = "neutral"
        threading.Thread(target=self._run, daemon=True,
                         name="assistant-state").start()

    def _run(self):
        version = -1
        while True:
            began = time.monotonic()
            try:
                # The local endpoint holds the request for at most 20s.
                with urllib.request.urlopen(f"{self.url}?v={version}",
                                            timeout=25) as response:
                    state = json.loads(response.read(4096))
                mood = state.get("mood")
                self.mood = (mood if state.get("enabled") and mood in self.ACTIVE
                             else "neutral")
                next_version = int(state["v"])
                if (not state.get("enabled") or
                        (next_version == version and time.monotonic() - began < .25)):
                    time.sleep(2)  # disabled or no follower; never busy-loop
                version = next_version
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                self.mood = "neutral"
                version = -1
                time.sleep(2)


def native_airplay_base(value):
    """Allow the configured loopback launcher, including its panel query."""
    try:
        local=urllib.parse.urlsplit(value)
        if (local.scheme=="http" and local.hostname=="127.0.0.1"
                and local.username is None and local.password is None
                and local.port is not None and not local.fragment
                and local.path in ("","/")):
            return f"http://127.0.0.1:{local.port}"
    except (ValueError,TypeError):
        pass
    return None


class NativeAirplayWatch:
    """Poll only the selected local launcher's state, never the sender's LAN."""
    def __init__(self,base):
        self.url=base.rstrip("/")+"/airplay-native"
        self.pending=False
        threading.Thread(target=self._run,daemon=True,name="native-airplay").start()

    def _run(self):
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        last=0.0
        while True:
            try:
                with opener.open(self.url+"/state",timeout=1) as response:
                    state=json.loads(response.read(4096))
                now=time.monotonic()
                if not state.get("enabled"):
                    last=0.0
                elif state.get("pin") or state.get("session") or state.get("active"):
                    last=now
                # Preserve the viewer between PIN confirmation and media setup.
                pending=last>0 and now-last<3.0
                if pending and not self.pending:
                    print("Native AirPlay: local viewer requested",flush=True)
                self.pending=pending
            except (OSError,ValueError,TypeError,AttributeError):
                self.pending=last>0 and time.monotonic()-last<3.0
            time.sleep(.35)


class NativeAirplaySession:
    """Open once per session, restore only if the operator stayed in it."""
    def __init__(self):
        self.previous=None
        self.handled=False

    def request(self,pending,here,viewer,allowed=True,manual=False):
        if not pending:
            if not allowed and not manual and here==viewer:
                return None
            previous,self.previous=self.previous,None
            self.handled=False
            return previous if allowed and not manual and here==viewer else None
        if manual:
            if self.handled:
                self.previous=None
            return None
        if self.handled or not allowed:
            return None
        self.handled=True
        if here==viewer:
            return None
        self.previous=here
        return viewer


class AssistantSession:
    """Request the real home once per Assist conversation, never an overlay."""

    def __init__(self):
        self.handled = False

    def request_home(self, mood, allowed=True, manual=False):
        if mood not in AssistantWatch.ACTIVE:
            self.handled = False
            return False
        if manual:
            self.handled = True
        if self.handled or not allowed:
            return False
        self.handled = True
        return True


def select_assistant_home(page, home):
    """Reuse an already open launcher; select its actual Prism Home view.

    Return False if the caller needs to perform normal home navigation.
    Never inject scripts into another origin or replace the existing avatar.
    """
    if not _same_page(page.url, home):
        return False
    try:
        page.evaluate("""() => {
            const button = document.querySelector('[data-crystal-nav="home"]');
            if (button && !button.disabled &&
                    button.getAttribute('aria-current') !== 'page') button.click();
        }""")
    except Exception:  # noqa: BLE001 - ordinary home navigation is the fallback
        return False
    return True


class Saver:
    """The screen saver: the launcher's pictures, full screen, with no links.

    Asked for as the slideshow working "comme un ecran de veille ... sans les
    link", and shaped after what a PC and a tablet do: after a while without
    a touch it comes up over WHATEVER is showing -- a dashboard, a site, the
    launcher -- and a touch takes the screen back to exactly where it was,
    that touch pressing nothing. When the screen goes dark the saver is
    stopped altogether, so nothing keeps changing for a screen nobody sees.

    It is a page of its own in the same browser, not a navigation of the
    panel's page: a navigation would lose what that page was showing, and a
    second page keeps it, scrolled where it was, signed in, untouched. Its own
    Screencast takes the first one's place while it shows. Measured on the
    shipped Chromium: two pages in one context both stay visible and both
    paint, so either can be put on the panel at once.

    Created before NewWindows listens for pages, or it would take this one
    for a site's new tab and close it.
    """

    # How long a start that was refused -- something playing -- waits
    # before it is asked again.
    RETRY_S = 20.0
    # Sound heard this recently counts as something playing.
    SOUND_S = 30.0

    def __init__(self, context, url, after, width, height, quality):
        self.url = url
        self.after = after
        self.page = context.new_page()
        self._size = (width, height, quality)
        self.cast = None
        self.on = False
        self._retry_at = 0.0

    def due(self, now, idle_since):
        return (not self.on and now - idle_since >= self.after
                and now >= self._retry_at)

    def busy(self, page, now, heard_at):
        """Whether something is being watched or listened to on the page."""
        if heard_at and now - heard_at < self.SOUND_S:
            return True
        for frame in page.frames:
            try:
                if frame.evaluate(PLAYING_JS):
                    return True
            except Exception:  # noqa: BLE001 - a frame that went away
                continue
        return False

    def refuse(self, now):
        if not self._retry_at:
            # Once: a film keeps it away for as long as it plays.
            print("Screen saver: not now, something is playing")
        self._retry_at = now + self.RETRY_S

    def show(self):
        """Bring the saver up. Returns its Screencast, or None."""
        try:
            self.page.goto(self.url, wait_until="commit",
                           timeout=LOAD_TIMEOUT_S * 1000)
        except Exception as err:  # noqa: BLE001 - the screen stays as it is
            print(f"Screen saver: {self.url} would not open ({err})")
            self._retry_at = time.monotonic() + self.RETRY_S
            return None
        if self.cast is None:
            self.cast = Screencast(self.page, *self._size)
        else:
            self.cast.resume()
        self.on = True
        print("Screen saver: on")
        return self.cast

    def hide(self, why):
        """Take it down and let its page go, so nothing keeps changing."""
        if not self.on:
            return
        self.on = False
        if self.cast is not None:
            self.cast.pause()
        try:
            self.page.goto("about:blank", wait_until="commit")
        except Exception:  # noqa: BLE001 - nothing to stop any more
            pass
        print(f"Screen saver: off ({why})")


# A line that starts with this is for the add-on that runs this sender and
# for nobody else: run.py hands it to whatever is watching and does not print
# it. It is how a page's address goes to the add-on without going into a log
# that is read in Home Assistant and pasted into forums. The same character is
# run.py's ADDON_ONLY; tools/checknotices.py holds the two to each other.
ADDON_ONLY = "\x1e"
# The page this screen shows, as JSON {url, title}, asked for by "share".
SHARE_LINE = ADDON_ONLY + "share "

# A notification's time on the screen when it does not say, and its bounds.
NOTICE_SECONDS = 10.0
NOTICE_MIN_S = 3.0
NOTICE_MAX_S = 120.0
# How long one that arrives while the screen is dark waits for it to light.
# Past that it is old news: "the washing is done" from two hours ago is not
# what somebody wants to read first thing in the morning.
NOTICE_WAIT_S = 600.0
# How many are shown at once, newest at the top. A fourth pushes out the
# oldest rather than being lost itself.
NOTICE_MOST = 3

# Fonts a notification is written in, in order: whichever this machine has.
# Pillow's own default font draws no accent at all -- measured, "é" and "ç"
# come out as the box a font draws for a character it lacks -- and these
# notifications are mostly French. The add-on's image carries Liberation and
# DejaVu, through the fonts Playwright installs for its browser.
NOTICE_FONTS = (
    ("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
     "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"),
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
     "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    ("/usr/share/fonts/truetype/freefont/FreeSans.ttf",
     "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf"),
    ("/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
     "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf"),
)
NOTICE_EMOJI_FONT = "/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf"


def _emoji_lead(text):
    """(the emoji a text starts with, the rest of it). An icon, if any.

    "🧺 Lessive terminée" is how a Home Assistant user writes a notification,
    and the emoji is the icon they meant. It is drawn as one, in colour, and
    the words are written beside it.
    """
    end = 0
    for i, ch in enumerate(text):
        code = ord(ch)
        if (code >= 0x1F000 or 0x2190 <= code <= 0x21FF
                or 0x2300 <= code <= 0x23FF or 0x2600 <= code <= 0x27BF
                or 0x2B00 <= code <= 0x2BFF or code in (0x200D, 0xFE0F, 0x20E3)
                or (end and 0xE0020 <= code <= 0xE007F)):
            end = i + 1
            continue
        break
    return text[:end].strip(), text[end:].strip()


class Toasts:
    """Notifications from Home Assistant, written over the screen's picture.

    "Le lave-linge a terminé", "La porte du garage est ouverte": a few words
    at the top of whatever the screen shows, for a few seconds, without
    leaving the page -- a film goes on, sound and all. Fired from any
    automation with the event portall_notify; the add-on hands them here.

    Drawn by this sender ONTO THE PICTURE, the way the bar's strip is, and
    never put into the page: so they show over any site, a Trusted Types one
    included, over the screen saver and over a camera alert, and no page can
    hide or move them. A change of what is shown -- one arriving, one going --
    makes the picture again from the page's last one, so a still page shows
    its notification at once rather than at its next paint.

    A tap ON one closes it and goes no further, all of it until the finger
    lifts: the page underneath is hidden there, and pressing what nobody can
    see is the fault the keyboard and the camera alert were built to avoid.

    A dark screen shows nothing, so a notification that arrives then waits for
    it to light, up to NOTICE_WAIT_S, and its time starts when it is seen.
    """

    def __init__(self, width, height):
        self.width = width
        self.height = height
        self.items = []
        self.rects = []
        self._next = 1
        self._fonts = {}
        self._said = set()
        self._missing = {}
        size = min(width, height)
        self.size = int(max(14, min(30, round(size * 0.034))))

    # -- what is shown -------------------------------------------------------

    def add(self, body, now):
        item = dict(body)
        item["id"] = self._next
        item["arrived"] = now
        item["until"] = None
        icon, title = _emoji_lead(item["title"])
        if not icon:
            icon, message = _emoji_lead(item["message"])
            if icon:
                item["message"] = message
        else:
            item["title"] = title
        item["icon"] = icon
        self._next += 1
        self.items.insert(0, item)
        if len(self.items) > NOTICE_MOST:
            self.items.pop()
            print("Notice: a fourth at once -- the oldest made room for it")
        return item["id"]

    def tick(self, now, awake):
        """Start what can now be seen; take away what has had its time."""
        kept = []
        for item in self.items:
            if item["until"] is None:
                if awake:
                    item["until"] = now + item["seconds"]
                    print(f"Notice: on the screen for "
                          f"{item['seconds']:.0f}s", flush=True)
                elif now - item["arrived"] > NOTICE_WAIT_S:
                    print("Notice: dropped, the screen stayed dark for "
                          f"{NOTICE_WAIT_S / 60:.0f} minutes", flush=True)
                    continue
                elif item["id"] not in self._said:
                    self._said.add(item["id"])
                    print("Notice: the screen is dark; shown when it lights "
                          "up", flush=True)
            elif now >= item["until"]:
                continue
            kept.append(item)
        self.items = kept

    def look(self):
        """What is on the screen now: a change of it is a picture to send."""
        return tuple(item["id"] for item in self.items
                     if item["until"] is not None)

    def dismiss_at(self, x, y):
        """Close the notification under a point of the screen. True if one."""
        for x0, y0, x1, y1, ident in self.rects:
            if x0 <= x < x1 and y0 <= y < y1:
                self.items = [i for i in self.items if i["id"] != ident]
                self.rects = [r for r in self.rects if r[4] != ident]
                print("Notice: closed from the screen", flush=True)
                return True
        return False

    # -- drawing -------------------------------------------------------------

    def font(self, size, bold=False):
        key = (size, bold)
        if key not in self._fonts:
            from PIL import ImageFont
            found = None
            for regular, heavy in NOTICE_FONTS:
                try:
                    found = ImageFont.truetype(heavy if bold else regular,
                                               size)
                    break
                except OSError:
                    continue
            if found is None:
                if "font" not in self._said:
                    self._said.add("font")
                    print("Notice: no font with accents on this machine "
                          "(looked for Liberation, DejaVu, FreeSans, Noto) -- "
                          "written in Pillow's own, which has none")
                found = ImageFont.load_default(size=size)
            self._fonts[key] = found
        return self._fonts[key]

    def _drawable(self, font, text):
        """The text without what this font would draw as an empty box."""
        from PIL import Image, ImageDraw
        missing = self._missing.setdefault(id(font), {})
        side = int(getattr(font, "size", 20)) * 2

        def ink(ch):
            canvas = Image.new("L", (side, side))
            ImageDraw.Draw(canvas).text((0, 0), ch, font=font, fill=255)
            return canvas.tobytes()
        if "box" not in missing:
            # U+FFFF is no character at all, so what it draws is the box.
            missing["box"] = ink("\uffff")
        out = []
        for ch in text:
            if ch not in missing:
                missing[ch] = ch.isspace() or ink(ch) != missing["box"]
            if missing[ch]:
                out.append(ch)
        return " ".join("".join(out).split())

    def _icon(self, text, side):
        """The emoji as a colour picture `side` square, or None."""
        key = ("icon", text, side)
        if key in self._fonts:
            return self._fonts[key]
        picture = None
        try:
            from PIL import Image, ImageDraw, ImageFont
            face = ImageFont.truetype(NOTICE_EMOJI_FONT, 109)
            canvas = Image.new("RGBA", (160 * max(1, len(text)), 160),
                               (0, 0, 0, 0))
            ImageDraw.Draw(canvas).text((0, 0), text, font=face,
                                        embedded_color=True)
            box = canvas.getbbox()
            if box:
                picture = canvas.crop(box)
                scale = side / max(picture.size)
                picture = picture.resize(
                    (max(1, round(picture.width * scale)),
                     max(1, round(picture.height * scale))), Image.LANCZOS)
        except Exception:  # noqa: BLE001 - an icon is a nicety
            picture = None
        self._fonts[key] = picture
        return picture

    def _wrap(self, font, text, room, most):
        """Up to `most` lines of `text` no wider than `room`."""
        lines, line = [], ""
        for word in text.split():
            trial = f"{line} {word}".strip()
            if font.getlength(trial) <= room:
                line = trial
                continue
            if line:
                lines.append(line)
            line = word
            while font.getlength(line) > room and len(line) > 1:
                cut = len(line) - 1
                while cut > 1 and font.getlength(line[:cut]) > room:
                    cut -= 1
                lines.append(line[:cut])
                line = line[cut:]
        if line:
            lines.append(line)
        if len(lines) > most:
            lines = lines[:most]
            last = lines[-1]
            while last and font.getlength(last + "\u2026") > room:
                last = last[:-1]
            lines[-1] = last.rstrip() + "\u2026"
        return lines

    def draw(self, picture, top):
        """Write what is shown onto `picture`, below `top`. Returns it."""
        from PIL import ImageDraw
        self.rects = []
        shown = [item for item in self.items if item["until"] is not None]
        if not shown:
            return picture
        fs = self.size
        title_font = self.font(round(fs * 1.08), bold=True)
        text_font = self.font(fs)
        margin = round(fs * 0.6)
        pad = round(fs * 0.7)
        gap = round(fs * 0.5)
        width = int(min(self.width - 2 * margin, fs * 26))
        x0 = (self.width - width) // 2
        y = top + margin
        draw = ImageDraw.Draw(picture)
        for item in shown:
            icon = self._icon(item["icon"], round(fs * 2.0)) \
                if item["icon"] else None
            left = x0 + pad + round(fs * 0.5)
            if icon is not None:
                text_x = left + icon.width + gap
            else:
                text_x = left
            room = x0 + width - pad - text_x
            title = self._drawable(title_font, item["title"])
            message = self._drawable(text_font, item["message"])
            title_lines = self._wrap(title_font, title, room, 1) if title else []
            lines = self._wrap(text_font, message, room,
                               3 if title_lines else 4) if message else []
            title_h = round(fs * 1.08 * 1.25)
            line_h = round(fs * 1.3)
            body = len(title_lines) * title_h + len(lines) * line_h
            if title_lines and lines:
                body += round(fs * 0.2)
            height = max(body, icon.height if icon is not None else 0) \
                + 2 * pad
            if y + height > self.height:
                break
            box = (x0, y, x0 + width, y + height)
            draw.rounded_rectangle(box, radius=round(fs * 0.6),
                                   fill=(30, 34, 44),
                                   outline=(70, 78, 96),
                                   width=max(1, fs // 14))
            bar_x = x0 + round(fs * 0.45)
            draw.rounded_rectangle(
                (bar_x, y + pad, bar_x + max(3, fs // 6), y + height - pad),
                radius=max(1, fs // 10), fill=(86, 156, 255))
            if icon is not None:
                picture.paste(icon, (left, y + (height - icon.height) // 2),
                              icon)
            ty = y + pad + (max(0, (icon.height if icon is not None else 0)
                                - body) // 2)
            for line in title_lines:
                draw.text((text_x, ty), line, font=title_font,
                          fill=(244, 246, 250))
                ty += title_h
            if title_lines and lines:
                ty += round(fs * 0.2)
            for line in lines:
                draw.text((text_x, ty), line, font=text_font,
                          fill=(200, 206, 218))
                ty += line_h
            self.rects.append((box[0], box[1], box[2], box[3], item["id"]))
            y += height + gap
        return picture


def page_to_share(page):
    """The page this screen shows, as {url, title}, or (None, why not).

    Only an address a telephone can open: the launcher, the Files page and the
    bookmarks are this add-on's own, on 127.0.0.1, and mean nothing anywhere
    else.
    """
    from urllib.parse import urlsplit
    url = str(page.url or "")
    split = urlsplit(url)
    if split.scheme not in ("http", "https") or not split.netloc:
        return None, "it shows no web page"
    if (split.hostname or "") in ("127.0.0.1", "localhost", "::1"):
        return None, "it shows its own page of links, which only it can open"
    try:
        title = page.title()
    except Exception:  # noqa: BLE001 - the address is what matters
        title = ""
    return {"url": url, "title": " ".join(str(title or "").split())[:120]}, None


# What this sender says when an alert ends, at the start of the line. The
# add-on reads them (portall/alerts.py holds the same words, and
# tools/checkalerts.py holds the two to each other): a screen the add-on lit
# for an alert goes dark again when the alert ran its time out with nobody
# touching it, and is left alone when somebody closed it from the screen.
ALERT_UNTOUCHED = "Alert: over, nobody touched the screen"
ALERT_TOUCHED = "Alert: closed from the screen"

# The page an alert shows: the camera as large as the screen allows, its name
# and the time it started along the top, and how to go back along the bottom.
# Nothing moves on it but the camera itself -- every change is a rectangle on
# the wire -- and its words follow the page's language, as the greeting does.
ALERT_PAGE = r"""<!doctype html><html><head><meta charset="utf-8"><style>
html,body{margin:0;height:100%;background:#07090c;overflow:hidden;
 font-family:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;color:#f4f6f8}
#cam{position:absolute;inset:0;width:100%;height:100%;object-fit:contain}
#top{position:absolute;left:0;right:0;top:0;display:flex;align-items:center;
 gap:2.4vmin;padding:2.6vmin 3.4vmin 7vmin;
 background:linear-gradient(#000c,#0000)}
#dot{width:2.6vmin;height:2.6vmin;border-radius:50%;background:#e5484d;
 box-shadow:0 0 0 .7vmin #e5484d44;flex:none}
#name{font-size:5.4vmin;font-weight:700;letter-spacing:.02em;
 white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
#when{margin-left:auto;font-size:4.2vmin;font-variant-numeric:tabular-nums;
 opacity:.85}
#back{position:absolute;left:0;right:0;bottom:0;text-align:center;
 padding:7vmin 3vmin 2.6vmin;font-size:3.2vmin;opacity:.8;
 background:linear-gradient(#0000,#000a)}
#gone{position:absolute;inset:0;display:none;align-items:center;
 justify-content:center;font-size:4.6vmin;opacity:.7}
</style></head><body><img id="cam" alt=""><div id="top"><div id="dot"></div>
<div id="name"></div><div id="when"></div></div><div id="gone"></div>
<div id="back"></div><script>
window.showAlert = (a) => {
  const fr = (navigator.language || "").toLowerCase().startsWith("fr");
  const cam = document.getElementById("cam");
  const gone = document.getElementById("gone");
  document.getElementById("name").textContent = a.name;
  // A browser can report a language no formatter accepts -- the container's
  // own en-US@posix, when nothing set one -- and the time is not worth an
  // alert that throws before its camera is shown.
  let when = "";
  try {
    when = new Date().toLocaleTimeString(navigator.language || undefined,
                                         {hour: "2-digit", minute: "2-digit"});
  } catch (e) {
    when = new Date().toTimeString().slice(0, 5);
  }
  document.getElementById("when").textContent = when;
  document.getElementById("back").textContent = fr
    ? "Touchez l'écran pour revenir" : "Touch the screen to go back";
  gone.textContent = fr ? "Caméra indisponible" : "Camera unavailable";
  // The same camera again keeps its stream: only the token in the query
  // differs, and a stream already open outlives the token it began with.
  const path = u => String(u || "").split("?")[0];
  const failed = gone.style.display === "flex";
  if (failed || path(cam.getAttribute("src")) !== path(a.url)) {
    gone.style.display = "none";
    cam.style.visibility = "visible";
    cam.onerror = () => { cam.style.visibility = "hidden";
                          gone.style.display = "flex"; };
    cam.src = a.url;
  }
};
</script></body></html>"""


class Alert:
    """A camera shown full screen when somebody is at the door.

    Asked for by a household with a camera on the porch, for others with a
    doorbell that has one: the add-on follows a sensor in Home Assistant and,
    when it fires, hands this sender the camera's live address. The camera
    comes up over whatever the screen shows -- the launcher, a dashboard, a
    film, the screen saver -- and after its time, or at a touch, the screen
    goes back to exactly that. The touch that closes it presses nothing.

    The Saver's pattern exactly: a page of its own in the same browser and a
    Screencast of its own, so what was showing is never navigated away from.
    Created before NewWindows listens, for the same reason.

    The page is served from 127.0.0.1, by a small server of its own, and not
    written into about:blank. Measured on the shipped Chromium: about:blank
    is not a secure context, and such a page may not load anything from a
    more private address than its own ("the request client is not a secure
    context and the resource is in more-private address space"). With the
    camera on a loopback address the second alert showed no camera; on a LAN
    address, which is where a household's Home Assistant is, the first did
    not either. 127.0.0.1 is the most private address there is and a secure
    context, which is how the launcher on it shows wallpapers from a LAN
    server.

    A dark screen shows nothing, so an alert arriving then WAITS: if the
    screen lights up while it still stands -- the add-on lights it when the
    alert asks for that, or somebody does -- it is shown then, for what is
    left of its time. When it runs out with nobody having touched the
    screen this says ALERT_UNTOUCHED, and a screen the add-on lit for it goes
    back in the dark. Whether it was dark is the add-on's to know, not this
    sender's: it is the add-on that found the light off and turned it on,
    and the board's "awake" can reach this sender before the alert does.
    """

    def __init__(self, context, width, height, quality):
        self.page = context.new_page()
        self.address = self._serve()
        self._size = (width, height, quality)
        self.cast = None
        self.on = False
        self.until = 0.0
        # An alert that came while the screen was dark: (body, until).
        self.waiting = None

    @staticmethod
    def _serve():
        import http.server
        page = ALERT_PAGE.encode("utf-8")

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(page)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(page)

        try:
            server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        except OSError as err:
            print(f"Alert: no page for a camera ({err})")
            return None
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True,
                         name="alert-page").start()
        return f"http://127.0.0.1:{server.server_address[1]}/"

    def arrive(self, body, now, awake):
        """An alert from the add-on. Its Screencast when it is to be put on
        the panel now; None when it is not (dark, or already showing)."""
        until = now + body["seconds"]
        if not awake:
            self.waiting = (body, until)
            print(f"Alert: {body['name']} -- the screen is dark; shown if it "
                  f"lights up within {body['seconds']}s")
            return None
        return self._show(body, until)

    def woke(self, now):
        """The screen lit up: the alert waiting for that, if one still stands."""
        waiting, self.waiting = self.waiting, None
        if waiting is None:
            return None
        body, until = waiting
        if now >= until:
            print(f"Alert: {body['name']} -- not shown, the screen stayed dark")
            return None
        return self._show(body, until)

    def _show(self, body, until):
        if self.address is None:
            return None
        try:
            if not self.on:
                self.page.goto(self.address, wait_until="load",
                               timeout=LOAD_TIMEOUT_S * 1000)
            self.page.evaluate("(a) => window.showAlert(a)",
                               {"url": body["url"], "name": body["name"]})
        except Exception as err:  # noqa: BLE001 - the screen stays as it is
            print(f"Alert: {body['name']} could not be shown ({err})")
            return None
        if self.on:
            self.until = max(self.until, until)
            print(f"Alert: {body['name']} again -- kept on the screen")
            return None
        if self.cast is None:
            self.cast = Screencast(self.page, *self._size)
        else:
            self.cast.resume()
        self.on = True
        self.until = until
        # Never the address: it carries the camera's access token.
        print(f"Alert: {body['name']} on the screen for "
              f"{max(0, round(until - time.monotonic()))}s")
        return self.cast

    def due(self, now):
        """Whether the alert on screen has run its time out."""
        return self.on and now >= self.until

    def hide(self, line):
        """Take it down, say why, and close the camera's stream."""
        if not self.on:
            return
        self.on = False
        if self.cast is not None:
            self.cast.pause()
        try:
            # The camera's stream ends with its page: Home Assistant stops
            # asking the camera for pictures nobody is shown.
            self.page.goto("about:blank", wait_until="commit")
        except Exception:  # noqa: BLE001 - nothing to stop any more
            pass
        print(line)


class NewWindows:
    """A page a site opens in a new window, brought into the panel's own.

    Reported from Google News: the article list showed, a tap on an article
    focused its link (the keyboard's line said `focus is A`) and nothing else
    happened. Its links open in a new tab, and a panel shows one page -- the
    tab opened behind it, loaded, and was never seen. The same for every
    `target="_blank"` link and every `window.open()`.

    So the new window's address is taken and opened in the panel's page, as
    the bar's star opens a bookmark: a step inside the link, so the bar's
    back returns to the page the window was opened from. The window itself
    is closed. A page that relied on talking to its opener afterwards (a
    sign-in pop-up handing a token back) loses that -- it was invisible
    before, so nothing that worked is given up.

    Taken once the window has a document of its own: Playwright hands a
    window over after its first navigation, and one opened blank and sent
    somewhere afterwards is caught on framenavigated. A download opened in a
    new window never gets a document -- it stays about:blank -- so it is not
    opened a second time in the panel's page; Downloads stays attached to the
    window for it, and a window with nothing in it after WAIT_S is closed.

    Like Follow, this only queues: it runs in Playwright's own dispatch.
    """

    WAIT_S = 10.0

    def __init__(self, panel_page):
        self.panel = panel_page
        self._waiting = []  # [page, opened at, committed address or None]

    def __call__(self, page):
        if page is self.panel:
            return
        entry = [page, time.monotonic(), None]
        self._waiting.append(entry)
        # Playwright hands a window over once it has navigated to its first
        # address, so for a link that is usually already its url; one that
        # starts blank and is sent somewhere afterwards is caught below.
        try:
            if re.match(r"https?://", page.url or ""):
                entry[2] = page.url
        except Exception:  # noqa: BLE001
            pass

        def committed(frame):
            try:
                url = frame.url
                if frame is page.main_frame and entry[2] is None \
                        and re.match(r"https?://", url or ""):
                    entry[2] = url
            except Exception:  # noqa: BLE001 - the window is going anyway
                pass
        try:
            page.on("framenavigated", committed)
        except Exception:  # noqa: BLE001
            pass

    def drain(self):
        taken = []
        now = time.monotonic()
        for entry in list(self._waiting):
            page, since, url = entry
            try:
                closed = page.is_closed()
            except Exception:  # noqa: BLE001
                closed = True
            if url is None and not closed and now - since < self.WAIT_S:
                continue
            self._waiting.remove(entry)
            if url is not None:
                taken.append(("window", url))
            elif not closed:
                print("New window: nothing opened in it after "
                      f"{self.WAIT_S:.0f}s -- closed")
            if not closed:
                try:
                    page.close()
                except Exception:  # noqa: BLE001
                    pass
        return taken


def read_bookmarks(profile):
    """The Chrome bookmarks kept in a profile, as [(folder path, [(name, url)])].

    Chrome keeps them in `Default/Bookmarks` -- and, for an account signed in
    without full sync, in `Default/AccountBookmarks` beside it -- as JSON:
    `roots` holds the bookmarks bar, "other" and the mobile ones, each a tree
    of `{"type": "folder", "children": [...]}` and `{"type": "url", "name",
    "url"}`. Read on every request, because the sign-in page's Chrome writes
    the file and the panel's browser may too. Both files are read and an
    address already listed is not listed twice. A folder becomes a section
    titled with its path; one with nothing openable in it is left out.

    The second value counts what cannot be opened on a panel (javascript:,
    chrome: and the like), so the page can say so rather than hiding them.
    """
    # Keyed by folder path, so a folder found in both files is one section.
    merged, seen, skipped = {}, set(), 0
    if not profile:
        return [], skipped
    roots_order = ("bookmark_bar", "other", "synced")
    for name in ("Bookmarks", "AccountBookmarks"):
        try:
            with open(os.path.join(profile, "Default", name),
                      encoding="utf-8") as handle:
                roots = json.load(handle).get("roots") or {}
        except (OSError, ValueError, AttributeError):
            continue
        if not isinstance(roots, dict):
            continue

        def walk(node, path):
            # A folder's own bookmarks first, then its subfolders', the
            # order Chrome's own bookmark manager shows them in.
            nonlocal skipped
            here, folders = [], []
            for child in node.get("children") or []:
                if not isinstance(child, dict):
                    continue
                if child.get("type") == "folder":
                    folders.append(child)
                elif child.get("type") == "url":
                    url = str(child.get("url") or "")
                    if not re.match(r"https?://", url):
                        skipped += 1
                    elif url not in seen:
                        seen.add(url)
                        here.append((str(child.get("name") or url), url))
            if here:
                merged.setdefault(tuple(path), []).extend(here)
            for folder in folders:
                walk(folder, path + [str(folder.get("name") or "")])

        for key in roots_order:
            root = roots.get(key)
            if isinstance(root, dict):
                walk(root, [key])
    return [(list(path), items) for path, items in merged.items()], skipped


class Bookmarks:
    """The profile's Chrome bookmarks, as a page the panel can open.

    A panel's browser has no toolbar, so the bookmarks somebody keeps in
    Chrome -- brought into the panel's profile when Chrome itself was signed
    into their account on the add-on's sign-in page -- had nowhere to be
    seen. Reported as "il manque mes favoris dans le navigateur web". The bar
    above a link carries a star; pressing it opens this page.

    Served from a small server of its own on 127.0.0.1, one per sender, NOT
    by routing a made-up address through Playwright: any route switches off
    the browser's HTTP cache for every page it shows (Playwright's own
    documentation says so), which would cost every site the panel opens.
    127.0.0.1 is a secure context, so the page is like any other. A bookmark
    is opened through `__udispFollow`, which this origin is allowed to call
    (see Follow), so a site's Strict login cookie goes with it -- the
    launcher's rule -- and the bar's back button returns here.
    """

    def __init__(self, profile, french):
        self.profile = profile
        self.french = french
        self.url = None
        self.origin = None

    def start(self):
        import http.server
        owner = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                body = owner.page().encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

        try:
            server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        except OSError as err:
            print(f"Bookmarks: no page for them ({err})")
            return False
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True,
                         name="bookmarks").start()
        self.origin = f"http://127.0.0.1:{server.server_address[1]}"
        self.url = self.origin + "/"
        return True

    def count(self):
        sections, _ = read_bookmarks(self.profile)
        return sum(len(items) for _, items in sections)

    TITLES = {
        "bookmark_bar": ("Barre de favoris", "Bookmarks bar"),
        "other": ("Autres favoris", "Other bookmarks"),
        "synced": ("Favoris sur mobile", "Mobile bookmarks"),
    }

    def page(self):
        import html as html_module
        esc = html_module.escape
        fr = self.french
        sections, skipped = read_bookmarks(self.profile)
        parts = []
        for path, items in sections:
            root = self.TITLES.get(path[0], (path[0], path[0]))[0 if fr else 1]
            title = " › ".join([root] + [p for p in path[1:] if p])
            tiles = []
            for name, url in items:
                host = urllib.parse.urlsplit(url).hostname or ""
                host = host[4:] if host.startswith("www.") else host
                letter = (name.strip() or host or "?")[0].upper()
                hue = sum(host.encode()) * 47 % 360
                tiles.append(
                    f'<a class="bm" href="{esc(url, quote=True)}">'
                    f'<span class="dot" style="--h:{hue}">{esc(letter)}</span>'
                    f'<span class="txt"><span class="nm">{esc(name)}</span>'
                    f'<span class="hs">{esc(host)}</span></span></a>')
            parts.append(f'<h2>{esc(title)}</h2><div class="grid">'
                         + "".join(tiles) + "</div>")
        if not self.profile:
            empty = ("Cet écran ne garde pas de profil (keep_profile), donc "
                     "pas de favoris." if fr else
                     "This screen keeps no profile (keep_profile), so it "
                     "has no bookmarks.")
            parts.append(f'<p class="empty">{esc(empty)}</p>')
        elif not sections:
            empty = ("Aucun favori dans le profil de cet écran. Ce sont ceux "
                     "de Chrome : ils arrivent quand Chrome est connecté à "
                     "votre compte Google avec la synchronisation."
                     if fr else
                     "No bookmarks in this screen's profile. They are "
                     "Chrome's own: they arrive when Chrome is signed into "
                     "your Google account with sync on.")
            parts.append(f'<p class="empty">{esc(empty)}</p>')
        if skipped:
            note = (f"{skipped} favori(s) ne s'ouvrent pas sur l'écran "
                    "(javascript:, chrome:...)." if fr else
                    f"{skipped} bookmark(s) cannot open on the screen "
                    "(javascript:, chrome:...).")
            parts.append(f'<p class="note">{esc(note)}</p>')
        heading = "Favoris" if fr else "Bookmarks"
        return BOOKMARKS_PAGE % {"lang": "fr" if fr else "en",
                                 "title": heading, "body": "".join(parts)}


# A bookmark is handed to the sender on POINTERDOWN, like a launcher tile
# (see FOLLOW_JS in launcher.py): the sender replays a tap only once the finger
# has lifted without dragging, so a pointerdown is already a decided tap, and
# the click after it is swallowed. A remote's OK is a click with no
# pointerdown and is handed over there. With no sender it is a plain link.
BOOKMARKS_PAGE = """<!doctype html>
<html lang="%(lang)s"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>%(title)s</title>
<style>
:root { color-scheme: dark; }
body { margin: 0; background: #12161e; color: #e8ebf1;
  font: clamp(15px, calc(1.6vmin + 9px), 21px)/1.35 system-ui, sans-serif;
  padding: 2.5vmin 3vmin 4vmin; }
h1 { font-size: 1.5em; margin: 0 0 .4em; font-weight: 650; }
h2 { font-size: .8em; text-transform: uppercase; letter-spacing: .08em;
  color: #98a2b3; margin: 1.4em 0 .6em; font-weight: 600; }
.grid { display: grid; gap: 10px;
  grid-template-columns: repeat(auto-fill, minmax(min(100%%, 15em), 1fr)); }
a.bm { display: flex; align-items: center; gap: .75em; min-height: 3.4em;
  padding: .55em .8em; border-radius: 14px; background: #1d232e;
  border: 1px solid #2b3240; color: inherit; text-decoration: none; }
a.bm:focus { outline: 3px solid #7aa7ff; outline-offset: 2px; }
a.bm.press { background: #2d3646; transform: scale(.97); }
.dot { flex: none; width: 2.1em; height: 2.1em; border-radius: 50%%;
  display: grid; place-items: center; font-weight: 700;
  background: hsl(var(--h) 55%% 42%%); color: #fff; }
.txt { display: flex; flex-direction: column; min-width: 0; }
.nm { overflow: hidden; display: -webkit-box; -webkit-line-clamp: 2;
  -webkit-box-orient: vertical; overflow-wrap: anywhere; }
.hs { font-size: .78em; color: #98a2b3; white-space: nowrap;
  overflow: hidden; text-overflow: ellipsis; }
.empty, .note { color: #b6bfcc; max-width: 40em; }
.note { font-size: .85em; margin-top: 1.5em; }
</style></head><body>
<h1>%(title)s</h1>
%(body)s
<script>
(function () {
  var handed = 0;
  function bmOf(e) {
    var a = e.target.closest && e.target.closest('a.bm');
    return a && /^https?:/.test(a.href) ? a : null;
  }
  document.addEventListener('pointerdown', function (e) {
    var a = bmOf(e);
    if (!a || e.button !== 0) return;
    a.classList.add('press');
    setTimeout(function () { a.classList.remove('press'); }, 200);
    if (!window.__udispFollow) return;
    handed = Date.now();
    window.__udispFollow(a.href);
  });
  document.addEventListener('click', function (e) {
    var a = bmOf(e);
    if (!a || !window.__udispFollow) return;
    e.preventDefault();
    if (Date.now() - handed < 1000) return;
    window.__udispFollow(a.href);
  });
})();
</script></body></html>
"""


class Downloads:
    """What a page downloads, kept where the household can reach it.

    Left alone, Playwright puts a download in a temporary folder deleted when
    the browser closes, and a panel shows nothing at all: reported as the
    download "qui ne fonctionne pas". Here every file a page downloads is
    kept in this panel's own folder -- the add-on hands every panel one, and
    lists them on its own page in Home Assistant and on the panel's Files
    page -- and the panel says so in the bar's strip.

    THE BROWSER IS NOT ALLOWED TO DOWNLOAD ANYTHING ITSELF (accept_downloads
    is off), and this fetches the file instead. Google Chrome, which a Home
    Assistant box on amd64 runs, closed the page the moment a download began
    -- "Download.save_as: Target page, context or browser has been closed",
    then the loop's next call to the page, then the sender exited and the
    panel was back on its launcher with nothing kept. Measured on Chromium,
    which does not do it, and read off a panel's log, which did: a wallpaper
    from 4kwallpapers.com. With downloads refused the event still arrives,
    carrying the address and the file's name, and the browser's own download
    code -- the part that closed the page -- never runs.

    An address is fetched with the context's own cookies, the page's user
    agent and the page as referrer, so a site that only serves a signed-in
    or a same-site visitor serves this too -- and streamed to disk in a
    thread, so a film is never held in memory and the picture never waits.
    A blob: or data: address belongs to the page that made it, so that page
    reads it out itself. Written under a .part name and renamed once whole,
    so nothing reads half of a file.
    """

    BLOB_LIMIT = 256 * 1024 * 1024

    def __init__(self, folder, context=None):
        self.folder = folder
        self.context = context
        self._news = collections.deque(maxlen=8)

    def attach(self, page):
        try:
            page.on("download", self._on_download)
        except Exception:  # noqa: BLE001 - an accessory, never the picture
            pass

    @staticmethod
    def _safe(name):
        name = os.path.basename(str(name or "").replace("\\", "/")).strip()
        name = re.sub(r'[\x00-\x1f<>:"|?*]', "_", name).lstrip(".")
        return name[:120] or "download"

    def _free(self, name):
        stem, dot, ext = name.rpartition(".")
        if not dot:
            stem, ext = name, ""
        candidate, n = name, 1
        while os.path.exists(os.path.join(self.folder, candidate)) \
                or os.path.exists(os.path.join(self.folder,
                                               candidate + ".part")):
            n += 1
            candidate = f"{stem} ({n}){'.' + ext if ext else ''}"
        return candidate

    def _on_download(self, download):
        try:
            name = self._safe(download.suggested_filename)
            url = download.url
        except Exception:  # noqa: BLE001
            name, url = "download", ""
        if not self.folder:
            print(f"Download: {name} -- not kept, since no --downloads folder "
                  "was given")
            self._news.append(("lost", name))
            return
        try:
            os.makedirs(self.folder, exist_ok=True)
            name = self._free(name)
            final = os.path.join(self.folder, name)
            part = final + ".part"
            open(part, "wb").close()  # holds the name while it arrives
        except OSError as err:
            print(f"Download: {name} could not be kept ({err})")
            self._news.append(("failed", name))
            return
        print(f"Download: {name} from {url[:80]} ...")
        self._news.append(("start", name))
        source = None
        try:
            source = download.page
        except Exception:  # noqa: BLE001
            pass
        if url.startswith(("http://", "https://")):
            # The cookies, the user agent and the referrer are asked of the
            # browser here, in Playwright's own handler; the bytes are fetched
            # in a thread, which asks Playwright nothing.
            headers = {}
            try:
                cookies = self.context.cookies([url]) if self.context else []
                if cookies:
                    headers["Cookie"] = "; ".join(
                        f"{c['name']}={c['value']}" for c in cookies)
            except Exception:  # noqa: BLE001 - without them, then
                pass
            try:
                if source is not None and not source.is_closed():
                    headers["User-Agent"] = source.evaluate(
                        "navigator.userAgent")
                    if source.url.startswith(("http://", "https://")):
                        headers["Referer"] = source.url
            except Exception:  # noqa: BLE001
                pass
            threading.Thread(target=self._fetch, name="download",
                             args=(url, headers, part, final, name),
                             daemon=True).start()
            return
        try:
            blob = self._read_in_page(source, url)
            with open(part, "wb") as out:
                out.write(blob)
        except Exception as err:  # noqa: BLE001 - one file, never the panel
            self._failed(name, part, err)
            return
        self._done(name, part, final)

    def _read_in_page(self, source, url):
        """A blob: or data: address, read by the page that made it."""
        if url.startswith("data:"):
            head, _, body = url.partition(",")
            if head.endswith(";base64"):
                return base64.b64decode(body)
            return urllib.parse.unquote_to_bytes(body)
        if source is None or source.is_closed():
            raise RuntimeError("the page that made it has gone")
        encoded = source.evaluate("""async ([u, limit]) => {
          const b = new Uint8Array(await (await fetch(u)).arrayBuffer());
          if (b.length > limit) throw new Error('larger than ' + limit);
          let s = '';
          for (let i = 0; i < b.length; i += 32768)
            s += String.fromCharCode.apply(null, b.subarray(i, i + 32768));
          return btoa(s);
        }""", [url, self.BLOB_LIMIT])
        return base64.b64decode(encoded)

    def _fetch(self, url, headers, part, final, name):
        import urllib.request
        try:
            request = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(request, timeout=60) as answer, \
                    open(part, "wb") as out:
                shutil.copyfileobj(answer, out, 1 << 16)
        except Exception as err:  # noqa: BLE001 - one file, never the panel
            self._failed(name, part, err)
            return
        self._done(name, part, final)

    def _failed(self, name, part, err):
        print(f"Download: {name} did not finish ({err})")
        self._news.append(("failed", name))
        try:
            os.remove(part)
        except OSError:
            pass

    def _done(self, name, part, final):
        try:
            os.replace(part, final)
            size = os.path.getsize(final)
        except OSError as err:
            self._failed(name, part, err)
            return
        print(f"Download: {name} kept, {size / 1024:.0f} KiB, in "
              f"{self.folder}")
        self._news.append(("done", name))

    def take(self):
        """What happened since the loop last asked: (what, file name)."""
        news = list(self._news)
        self._news.clear()
        return news


class Resume:
    """Where the panel was, so a run that ends unasked can go back there.

    A file holding the address of the page shown -- written when it changes,
    removed on the panel's own page and when the sender is stopped on
    purpose -- read once at the start of the next run and used only if it is
    fresh: a run that ended long ago was stopped, not lost.
    """

    FRESH_S = 180.0

    def __init__(self, path, home):
        self.path = path
        self.home = home
        self._said = None

    def take(self):
        """(address, seconds ago) of a fresh page to go back to, or None."""
        if not self.path:
            return None
        try:
            with open(self.path, encoding="utf-8") as handle:
                url = handle.read().strip()
            age = time.time() - os.path.getmtime(self.path)
        except OSError:
            return None
        self.forget()
        if age > self.FRESH_S or not url.startswith(("http://", "https://")) \
                or _same_page(url, self.home):
            return None
        return url, age

    def note(self, url):
        """The page shown now; written only when it changes."""
        if not self.path or url == self._said:
            return
        self._said = url
        if not url.startswith(("http://", "https://")) \
                or _same_page(url, self.home):
            self.forget()
            return
        try:
            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
            with open(self.path, "w", encoding="utf-8") as handle:
                handle.write(url)
        except OSError:
            pass

    def forget(self):
        try:
            os.remove(self.path)
        except (OSError, TypeError):
            pass


def _origin_of(url):
    match = re.match(r"(https?://[^/?#]+)", url or "")
    return match.group(1).lower() if match else None


def open_link(page, url):
    """Open one of the launcher's links, the way a tap on its tile would.

    Asked by voice through the add-on ("ouvre Jellyfin"), which only ever
    hands over the address of a link somebody configured -- never a word it
    heard -- so this is a tile being pressed from across the room. Nothing
    of open_page's waiting applies: the token and the user agent for a link
    are the browser context's and follow any navigation, and the settle
    written for Home Assistant's first picture is not worth a stopped panel
    here. A page that is slow is still shown as it comes.
    """
    # On a launcher with a face, the face opens it: it looks at the tile, the
    # tile goes down, and the page follows the link itself -- the path a
    # finger on that tile already takes. False (no face, no such tile, or not
    # the launcher at all) and it is opened here as it always was.
    try:
        if page.evaluate(
                "u => !!(window.portallAvatar && window.portallAvatar.open"
                " && window.portallAvatar.open(u))", url):
            return True
    except Exception:  # noqa: BLE001 - the ordinary way is still there
        pass
    return go_to(page, url)


# None until the first page has been looked at: unknown, not "no".
open_page.is_home_assistant = None
# Told, rather than worked out: only the add-on sets this, and only for a panel
# it has pointed at its own launcher.
open_page.is_launcher = False


def settle_ms():
    """How long to let a page settle before the first picture is taken.

    Three answers, because there are three kinds of page and they are not
    close to each other.

    Home Assistant paints in stages -- shell, then cards, then their data --
    and the first picture is the one full redraw every later difference is
    measured from, so it is worth three seconds.

    An ordinary site has no such staging and gets 800 ms.

    The add-on's own launcher gets less again, and this is the one of the
    three that is measured rather than argued: it is served from localhost by
    the very process that is waiting for it, and a panel coming home reported
    `first picture 0.0s after the page opened` -- the picture was ready the
    moment the wait ended. What is left is a margin for its own layout, not an
    allowance for a page that might still be arriving. It costs at worst one
    extra picture: the page after a gesture is a full redraw anyway, and
    anything that paints after it is a difference like any other. It was
    300 ms and is 150, asked for by a household that found coming home slow.
    """
    if open_page.is_home_assistant is not False:
        return 3000
    return 150 if open_page.is_launcher else 800


def explain_unreachable(url, error):
    """Say something useful about a page that would not open.

    Playwright's own message names the failure and not the cause, and the
    likeliest cause here is a name that means something where the address was
    written and nothing where the browser is running. A remote-access name --
    Tailscale, Nabu Casa, a dynamic DNS host -- resolves on the network it
    belongs to; a container beside Home Assistant is not on it and does not
    need to be, because Home Assistant is right there.
    """
    from urllib.parse import urlsplit

    text = str(error)
    host = urlsplit(url).hostname or url
    if "ERR_NAME_NOT_RESOLVED" in text:
        print(f"\n{host} does not resolve from where this is running.")
        if os.path.exists("/data/options.json"):
            print(
                "This is running as a Home Assistant add-on, on the same "
                "machine as Home Assistant, so it should ask for it directly:\n"
                "    url: http://homeassistant:8123/lovelace/0\n"
                "That name exists inside every add-on. A remote-access address "
                "-- Tailscale, Nabu Casa, dynamic DNS -- is for reaching the "
                "house from outside and does not resolve in here."
            )
        else:
            print(
                "Use an address that resolves on this machine: the local "
                "hostname, or Home Assistant's IP and port."
            )
    elif "ERR_CONNECTION_REFUSED" in text:
        print(f"\nNothing is listening at {host}. Check the port.")
    elif "ERR_CERT" in text or "SSL" in text:
        print(
            f"\nThe certificate for {host} was refused. Inside the house, "
            "http:// and the plain port avoids the question entirely."
        )
    else:
        return
    print()


def changed_rectangles(previous, current, tile=TILE):
    """Where the two pictures differ, as few rectangles as reasonable.

    Tiles that differ are found first, then merged along each row, and rows that
    ended up with the same run merged down the columns -- a card that grew, a
    dialog that opened. One rectangle costs a header, a JPEG's own tables and a
    decode on the board, so a handful of large ones beats a crowd of small ones
    even when they carry a few unchanged pixels along.

    Returns (x, y, w, h) tuples in pixels.
    """
    import numpy as np

    height, width = current.shape[:2]
    tiles_x = (width + tile - 1) // tile
    tiles_y = (height + tile - 1) // tile

    # One pass over the whole picture rather than a comparison per tile: the
    # difference is a single vectorised operation, and the per-tile question is
    # then just whether its block of the answer holds anything.
    #
    # The colour axis is deliberately left alone. Reducing it away first --
    # np.any(..., axis=-1) -- reads every byte again along the one axis that is
    # not contiguous, and costs fifteen times what the comparison itself does:
    # 9.3 ms against 0.6 ms for a 1024x600 frame. Asking a three-dimensional
    # slice whether it holds anything answers the same question for nothing.
    differing = previous != current
    mask = np.zeros((tiles_y, tiles_x), dtype=bool)
    for ty in range(tiles_y):
        row = differing[ty * tile:min(ty * tile + tile, height)]
        for tx in range(tiles_x):
            mask[ty, tx] = bool(row[:, tx * tile:min(tx * tile + tile, width)].any())
    return tile_rectangles(mask, width, height, tile)


def drop_until_release(reports):
    """Drop a touch's reports up to and including its release.

    Returns (what is left, whether the touch is still going on). What is left
    belongs to the touches after it.
    """
    for i, contacts in enumerate(reports):
        if not contacts:
            return reports[i + 1:], False
    return [], True


def tile_rectangles(mask, width, height, tile=TILE):
    """The rectangles covering the tiles marked in `mask`, merged the way
    changed_rectangles() merges them. Its second half, so the finished
    picture (refine_picture) can cover exactly the tiles sent soft since the
    last one, with the same shapes the board already takes."""
    tiles_y, tiles_x = mask.shape
    rectangles = []
    for ty in range(tiles_y):
        top = ty * tile
        bottom = min(top + tile, height)
        run_start = None
        for tx in range(tiles_x):
            left = tx * tile
            differs = bool(mask[ty, tx])
            if differs and run_start is None:
                run_start = left
            elif not differs and run_start is not None:
                rectangles.append((run_start, top, left - run_start, bottom - top))
                run_start = None
        if run_start is not None:
            rectangles.append((run_start, top, width - run_start, bottom - top))

    # Stack touching rows with the same horizontal span. Several independent
    # regions can move at once: the matching span need not be the last one
    # appended (two columns used to become dozens of small strips).
    merged = []
    last_span = {}
    for x, y, w, h in rectangles:
        index = last_span.get((x, w))
        if index is not None:
            mx, my, mw, mh = merged[index]
            if my + mh == y:
                merged[index] = (mx, my, mw, mh + h)
                continue
        last_span[(x, w)] = len(merged)
        merged.append((x, y, w, h))

    # Widen anything the decoder would choke on, backwards so it stays inside
    # the panel. A panel smaller than the minimum keeps whatever it has.
    grown = []
    for x, y, w, h in merged:
        if w < MIN_RECT and width >= MIN_RECT:
            x, w = min(x, width - MIN_RECT), MIN_RECT
        if h < MIN_RECT and height >= MIN_RECT:
            y, h = min(y, height - MIN_RECT), MIN_RECT
        grown.append((x, y, w, h))
    return grown


def choose_rectangles(rectangles, width, height, rect_cost):
    """Keep cheap pieces; before falling back to a full panel, try their box.

    Fragmented changes within one video or dialog can cost many decodes but
    still occupy a small part of the screen. One enclosing rectangle saves
    that setup cost without decoding all the unchanged pixels outside it.
    Already-cheap sparse updates stay sparse, keeping sharp areas untouched.
    """
    if not rectangles:
        return rectangles
    panel = width * height
    covered = sum(w * h for _, _, w, h in rectangles)
    if covered / panel + rect_cost * len(rectangles) <= 1.0:
        return rectangles
    left = min(x for x, _, _, _ in rectangles)
    top = min(y for _, y, _, _ in rectangles)
    right = max(x + w for x, _, w, _ in rectangles)
    bottom = max(y + h for _, y, _, h in rectangles)
    w, h = right - left, bottom - top
    if w * h / panel + rect_cost < 1.0:
        return [(left, top, w, h)]
    return [(0, 0, width, height)]


def is_youtube_tv(url):
    """Only the TV application, including its hash-based watch addresses."""
    try:
        parsed = urllib.parse.urlsplit(url)
        return (parsed.scheme in ("http", "https")
                and parsed.hostname in ("youtube.com", "www.youtube.com")
                and (parsed.path == "/tv" or parsed.path.startswith("/tv/")))
    except ValueError:
        return False


def video_fast_profile(url, interval, *, awake, main, overlay, waiting):
    """Whether this turn captures as a film: YouTube TV's watch page, at a
    frame limit of 50 or more, on the page itself.

    Then the loop pumps every VIDEO_PUMP_MS instead of PUMP_MS, and the
    screencast is let two frames ahead instead of one, so the browser paints
    the next picture while this one is being diffed and encoded. Measured on a
    page that never settles, at 1280x800 and --fps 60 against a panel that
    takes everything: one frame ahead held the browser to 30 a second whatever
    the pump; two ahead with the faster pump gave 44-48 made and 37-43 sent.
    It was opt-in (--video-fast-capture) until 4.68.0.

    Narrow on purpose: an animation or a background video on a launcher is
    not a film, and a link capped below 50 does not need it. No visual
    change."""
    if not (awake and main and not overlay and not waiting
            and 0 < interval <= 1 / 50 and is_youtube_tv(url)):
        return False
    try:
        route = urllib.parse.urlsplit(url).fragment.split("?", 1)[0]
        return route == "/watch" or route == "watch"
    except ValueError:
        return False


TV_MEDIA_INIT_TEMPLATE = r"""
(() => {
  const inTV = () => {
    try {
      return window === window.top && /^https?:$/.test(location.protocol)
        && ['youtube.com', 'www.youtube.com'].includes(location.hostname)
        && (location.pathname === '/tv' || location.pathname.startsWith('/tv/'));
    } catch (_) { return false; }
  };
  if (!inTV() || !window.MediaSource) return false;
  const source = window.MediaSource;
  const original = source.isTypeSupported;
  if (typeof original !== 'function') return false;
  if (original.__portallTVMime) return true;
  let notes = 8;
  const note = message => {
    if (!__DIAGNOSTICS__ || notes <= 0) return;
    notes--;
    try {
      const task = window.__udispMediaError('TV capabilities: ' + message);
      if (task && task.catch) task.catch(() => {});
    } catch (_) {}
  };
  // Split MIME parameters without splitting quoted values at a semicolon.
  const fieldsOf = text => {
    const fields = [];
    let start = 0, quoted = false, escaped = false;
    for (let i = 0; i < text.length; i++) {
      const ch = text[i];
      if (escaped) { escaped = false; continue; }
      if (quoted && ch === '\\') { escaped = true; continue; }
      if (ch === '"') quoted = !quoted;
      if (ch === ';' && !quoted) { fields.push(text.slice(start, i)); start = i + 1; }
    }
    if (quoted || escaped) return null;
    fields.push(text.slice(start));
    return fields;
  };
  const numeric = (value, maximum, integral = false, minimum = 0) => {
    if (!value || !/^[+]?\d*\.?\d+(?:e[+-]?\d+)?$/i.test(value)) return null;
    const n = Number(value);
    return Number.isFinite(n) && n >= minimum && n <= maximum
      && (!integral || Number.isInteger(n)) ? n : null;
  };
  function isTypeSupported(type) {
    if (!inTV() || typeof type !== 'string')
      return Reflect.apply(original, this, arguments);
    const fields = fieldsOf(type);
    if (!fields || !/^(?:audio|video)\//i.test(fields[0].trim()))
      return Reflect.apply(original, this, arguments);
    const video = /^video\//i.test(fields[0].trim());
    const kept = [fields[0]];
    const dimensions = {};
    let extended = false;
    for (const field of fields.slice(1)) {
      const equal = field.indexOf('=');
      if (equal < 0) { kept.push(field); continue; }
      const key = field.slice(0, equal).trim().toLowerCase();
      let value = field.slice(equal + 1).trim();
      if (value.startsWith('"') && value.endsWith('"'))
        value = value.slice(1, -1).replace(/\\(.)/g, '$1');
      let valid = null;
      if (video && (key === 'width' || key === 'height')) {
        const n = numeric(value, 1920, true);
        valid = n !== null;
        dimensions[key] = n;
      } else if (video && key === 'framerate') {
        // This is a query sanity limit (including 2x 60fps), not a claim
        // that decoding is hardware accelerated or smooth at that rate.
        valid = numeric(value, 120) !== null;
      } else if (key === 'bitrate') {
        valid = numeric(value, 200000000, true) !== null;
      } else if (!video && key === 'channels') {
        valid = numeric(value, 8, true, 1) !== null;
      } else if (video && key === 'eotf') {
        valid = value === '' || value === 'bt709'
          || (['smpte2084', 'arib-std-b67'].includes(value)
          && window.matchMedia('(dynamic-range: high)').matches);
      } else if (video && key === 'decode-to-texture') {
        valid = value === 'true' || value === 'false';
      } else if (video && key === 'cryptoblockformat') {
        valid = value === '' || (fields[0].trim().toLowerCase() === 'video/webm'
          && value === 'subsample');
      }
      if (valid === null) { kept.push(field); continue; }
      extended = true;
      if (!valid) {
        note('rejected ' + key + '=' + value.slice(0, 24));
        return false;
      }
    }
    if (dimensions.width && dimensions.height
        && dimensions.width * dimensions.height > 1920 * 1080) {
      note('rejected dimensions above the 1080p profile');
      return false;
    }
    if (!extended) return Reflect.apply(original, this, arguments);
    // Chromium still decides codec/container support. Never modify EME or
    // MediaCapabilities, or claim hardware decoding on behalf of the host.
    return Reflect.apply(original, this, [kept.join(';')]);
  }
  try {
    Object.defineProperty(isTypeSupported, '__portallTVMime', {value: true});
    const descriptor = Object.getOwnPropertyDescriptor(source, 'isTypeSupported');
    Object.defineProperty(source, 'isTypeSupported', {...descriptor, value: isTypeSupported});
  } catch (_) { note('adapter unavailable'); return false; }
  note('extended MIME adapter installed (1080p profile)');
  return true;
})();
"""


def youtube_tv_media_init_js(show_diagnostics=False):
    """TV-specific MIME checks; actual decoded size remains a separate fact."""
    return TV_MEDIA_INIT_TEMPLATE.replace(
        "__DIAGNOSTICS__", "true" if show_diagnostics else "false")


class YouTubeTVView:
    """An opt-in HD browser layout, with the panel's capture/input space kept.

    This uses real browser metrics, not replacements for videoWidth or DOM
    geometry. It does not assert that YouTube will offer a particular format.
    The screencast reduces the larger layout before it leaves the browser.
    """

    def __init__(self, page, width, height, media_diagnostics=False):
        self.page = page
        self._session = page.context.new_cdp_session(page)
        self.native_width, self.native_height = width, height
        self.width, self.height = width, height
        self.x = self.y = 1.0
        self.generation = 0
        self._applied = None
        self._applying = False
        self._disabled = False
        self._media_script = youtube_tv_media_init_js(media_diagnostics)
        self._media_url = None
        self._media_warned = False
        page.on("framenavigated", self._arrived)

    def _arrived(self, frame):
        if frame == self.page.main_frame:
            self.reconcile()

    def set_view(self, width, height):
        self.native_width, self.native_height = width, height
        self.reconcile()

    def reconcile(self, url=None):
        if self._applying:
            return
        active = (not self._disabled
                  and is_youtube_tv(self.page.url if url is None else url))
        if url is None and active and self._media_url != self.page.url:
            try:
                self.page.evaluate(self._media_script)
                self._media_url = self.page.url
            except Exception as err:  # noqa: BLE001 - keep native codec queries
                if not self._media_warned:
                    self._media_warned = True
                    print(f"YouTube TV: MIME adapter unavailable ({err})")
        factor = (max(1.0, 1920 / self.native_width,
                      1080 / self.native_height) if active else 1.0)
        width = round(self.native_width * factor)
        height = round(self.native_height * factor)
        # An unusual aspect ratio must not create an unbounded browser surface.
        if max(width, height) > 8192:
            active, width, height = (False, self.native_width,
                                     self.native_height)
        wanted = (active, width, height, self.native_width, self.native_height)
        if wanted == self._applied:
            return
        self._applying = True
        try:
            try:
                if self._disabled:
                    self.page.set_viewport_size({"width": width,
                                                 "height": height})
                else:
                    self._session.send("Emulation.setDeviceMetricsOverride", {
                        "width": width, "height": height,
                        "screenWidth": width, "screenHeight": height,
                        "deviceScaleFactor": 1, "mobile": False,
                    })
            except Exception as err:  # noqa: BLE001 - an optional trial
                self._disabled = True
                self.page.set_viewport_size({"width": self.native_width,
                                             "height": self.native_height})
                active, width, height = (False, self.native_width,
                                         self.native_height)
                wanted = (active, width, height, self.native_width,
                          self.native_height)
                print(f"YouTube TV: HD trial unavailable ({err}); "
                      "native layout restored", flush=True)
            self.width, self.height = width, height
            self.x = width / self.native_width
            self.y = height / self.native_height
            self._applied = wanted
            self.generation += 1
            print(f"YouTube TV: {'HD trial' if active else 'native layout'} "
                  f"{width}x{height}; page pictures stay "
                  f"{self.native_width}x{self.native_height}", flush=True)
        finally:
            self._applying = False

    def point(self, x, y):
        return x * self.x, y * self.y


class TouchMap:
    """Where a contact on the panel is on the page.

    There is no single answer, because the coordinates a board reports depend on
    how its touch controller is wired and on the transform: it was configured
    with -- and every panel differs. A GT911 on one board reports with both axes
    mirrored, the same part on another reports with the axes swapped, a GSL3680
    on a third mirrors only one. ESPHome hands each of them to a listener in
    that board's own display coordinates, which is what LVGL wants and is not
    necessarily the orientation the picture is being shown in.

    So rather than assume, this holds the whole family of possibilities -- four
    turns, each with or without a mirror -- and calibrate() picks the one that
    matches by asking for a few taps. Eight candidates covers every way a panel
    can be mounted and every transform: that can be written for it.
    """

    def __init__(self, page_w, page_h, panel_w, panel_h, rotate, mirror_x, mirror_y):
        self.page_w = page_w
        self.page_h = page_h
        self.panel_w = panel_w
        self.panel_h = panel_h
        self.rotate = rotate
        self.mirror_x = mirror_x
        self.mirror_y = mirror_y

    def to_page(self, px, py):
        # Normalised first, scaled back at the end. A board can report its
        # contacts on a range that is not the panel's -- the Tab5 does, because
        # its touch screen is told to swap the axes while the coordinates are
        # still scaled to a portrait display -- and a mapping that only turns
        # and mirrors cannot express that. Working in fractions of the panel
        # makes the ranges somebody else's problem, and is exactly the identity
        # when the two agree, which is every panel where they do.
        u = px / max(1, self.panel_w - 1)
        v = py / max(1, self.panel_h - 1)
        if self.mirror_x:
            u = 1.0 - u
        if self.mirror_y:
            v = 1.0 - v
        if self.rotate == 90:
            u, v = v, 1.0 - u
        elif self.rotate == 180:
            u, v = 1.0 - u, 1.0 - v
        elif self.rotate == 270:
            u, v = 1.0 - v, u
        x = int(round(u * (self.page_w - 1)))
        y = int(round(v * (self.page_h - 1)))
        # Clamp rather than skip: a contact on the very last column is a real
        # press, and the browser refuses a point outside the viewport.
        return max(0, min(self.page_w - 1, x)), max(0, min(self.page_h - 1, y))

    def options(self):
        """The command line that reproduces this, for pasting into a service."""
        parts = [f"--touch-rotate {self.rotate}"]
        if self.mirror_x:
            parts.append("--touch-mirror-x")
        if self.mirror_y:
            parts.append("--touch-mirror-y")
        return " ".join(parts)

    @staticmethod
    def candidates(page_w, page_h, panel_w, panel_h):
        """Every way this panel's coordinates could relate to the page's.

        Eight: four turns, each with or without a mirror. Mirroring both axes
        is the same map as turning half way round, so mirror_y is left out of
        the search -- it stays accepted on the command line, because a mapping
        already written down should keep working.

        The shapes are not used to narrow this down. They used to be, on the
        reasoning that a quarter turn swaps the axes and so only turns of a
        matching shape are possible -- true of the picture, and not true of the
        coordinates a board reports, which can be on ranges of their own.
        """
        for rotate in (0, 90, 180, 270):
            for mirror_x in (False, True):
                yield TouchMap(
                    page_w, page_h, panel_w, panel_h, rotate, mirror_x, False
                )


def quality_for(url, page_quality, default):
    """The quality this address asks for, or the default.

    Matched on a prefix rather than exactly, because a site is not one address:
    YouTube walks from /results to /watch?v=... without ever being a different
    place, and a dashboard has a path per view. First match wins, so the list
    is read in the order somebody wrote it.
    """
    for prefix, quality in page_quality:
        if url.startswith(prefix):
            return quality
    return default


class RateControl:
    """Hold what a panel is sent under a byte rate by lowering the quality.

    A fixed quality makes the RATE follow the scene: at 50 an 800x1280 whole
    panel weighs 80 KiB on a plain shot and past 100 on water, leaves or a
    crowd. Measured on a panel watching YouTube at 30 pictures a second, up to
    2.7 MB/s it was perfect -- 0% panel wait, worst gap 42-47 ms -- and past
    about 2.9 the ESP32-C6's SDIO link started throwing whole reads away
    (H_SDIO_DRV "task still writing Rx data to queue") and every window had
    340-400 ms holes in it. Espressif's own figure for that link is 30 Mbit/s
    of TCP, and full motion at that size sits right on it.

    So the busy scenes are sent a little softer, and only they are: each
    picture is weighed against the rate times the time it covers, a heavy one
    takes the next picture's quality down in proportion to how far over it
    was, and a light one lets it climb back a step at a time towards what the
    page asked for. Coming down fast and going up slowly is deliberate: over
    the limit costs a hole a third of a second long, under it costs a little
    sharpness nobody sees in motion.

    The time a picture covers is bounded both ways: never less than the frame
    interval, so a burst is not judged against a sliver, and never more than
    MAX_SPAN_S, so the first picture after a still page -- a whole panel after
    a long gap -- is not waved through as though it had seconds to spread
    over. A still dashboard never comes near the rate at all.

    And the quality has a floor, so on its own this is not a ceiling. On a
    panel at quality 70, 30 pictures a second and 2400 KiB/s, most windows
    held at 2170-2415 -- and the two whose scenes weighed about 95 KiB even at
    quality 25 went out at 2759 and 2854, with 223 and 270 ms holes: the
    budget at 30 a second is 80 KiB a picture, and with the quality at its
    floor there was nothing left to give. So there is a second lever, used
    only once the first has run out in practice: a byte budget that refills
    at the rate, which each picture spends and which a picture has to wait
    for when it is in debt (allows()). The wait is the size of the overshoot
    -- 15 KiB over at 2400 KiB/s is 6 ms -- so a scene that is too heavy
    loses a few pictures a second rather than the link losing a third of one.
    """

    MIN_QUALITY = 25
    MAX_SPAN_S = 0.25
    # How much the budget may save up while a page sends less than the rate:
    # enough for a whole panel after a still page to go out at once, not so
    # much that a busy scene starting after a quiet one bursts far past the
    # rate before the budget is spent.
    BURST_S = 0.15
    # Room under the rate before the quality climbs again, so a scene that
    # sits right at the limit does not bounce a step up and down every frame.
    CLIMB_BELOW = 0.8

    def __init__(self, rate_kib):
        self.rate = max(0.0, float(rate_kib or 0)) * 1024.0
        self.current = None
        # The lowest and highest quality actually used since last asked, for
        # --stats: the one thing that shows this at work.
        self.low = self.high = None
        # The byte budget: what may be sent now, as of `credit_at`. Starts
        # full, so the first picture on a page is never held.
        self.credit = self.rate * self.BURST_S
        self.credit_at = None
        # Whether the picture now waiting has been held by the budget, and
        # how many were since last asked (for --stats).
        self.waiting = False
        self.held = 0

    def quality(self, wanted):
        """The quality to encode the next picture at."""
        if self.rate <= 0:
            used = wanted
        else:
            if self.current is None or self.current > wanted:
                self.current = wanted
            used = self.current
        self.low = used if self.low is None else min(self.low, used)
        self.high = used if self.high is None else max(self.high, used)
        return used

    def _credit(self, now):
        if self.credit_at is None:
            return self.credit
        return min(self.credit + (now - self.credit_at) * self.rate,
                   self.rate * self.BURST_S)

    def allows(self, now):
        """Whether the budget lets a picture go out now.

        Asked only once the frame limit would already release one, so what it
        holds is a picture that was otherwise ready.
        """
        if self.rate <= 0 or self._credit(now) >= 0:
            return True
        if not self.waiting:
            self.waiting = True
            self.held += 1
        return False

    def note(self, size, span, interval, wanted, now=None):
        """Weigh a picture of `size` bytes that went out `span` s after the last."""
        if self.rate <= 0 or self.current is None:
            return
        if now is not None:
            self.credit = self._credit(now) - size
            self.credit_at = now
        # A picture the budget held went out late BECAUSE it was heavy, so
        # its lateness must not count in its favour: judged against the time
        # it really covered it would read as exactly at the rate, and the
        # quality would sit where it is while the frame rate paid for it. The
        # quality is the first lever and the wait only the second.
        if self.waiting:
            span = interval
            self.waiting = False
        span = min(max(span, interval), self.MAX_SPAN_S)
        ratio = size / (self.rate * span)
        if ratio > 1.0:
            step = max(1, min(15, round((ratio - 1.0) * 25)))
            self.current = max(self.MIN_QUALITY, self.current - step)
        elif ratio < self.CLIMB_BELOW and self.current < wanted:
            self.current += 1

    def spend(self, size, now):
        """Count a picture against the budget without judging the quality by it.

        The finishing picture of a still screen: it is meant to be heavy, and
        it must not teach the next motion to start lower.
        """
        if self.rate <= 0:
            return
        self.credit = self._credit(now) - size
        self.credit_at = now

    def settle(self):
        """Forget the quality motion pushed down to; the next scene is new."""
        self.current = None

    def take_range(self):
        """The quality range used since the last call, or None if unchanged."""
        low, high = self.low, self.high
        self.low = self.high = None
        return low, high

    def take_held(self):
        """Pictures the budget made wait since the last call."""
        held, self.held = self.held, 0
        return held


def rate_for(url, page_rate):
    """The byte rate this address asks for in KiB/s, or None for the panel's.

    Prefix-matched and first-match-wins, like the quality and the frame limit.
    """
    for prefix, rate in page_rate:
        if url.startswith(prefix):
            return rate
    return None


def fps_for(url, page_fps):
    """The frame limit this address asks for, or None for the panel's own.

    Prefix-matched and first-match-wins, like the quality and the user agent.
    This one exists because the limit that matters for video is not the number
    of BYTES but the number of whole panels a second the board has to draw --
    which is what a measurement on a cast video said, at 918 KiB/s and 42%
    waiting where the same panel had carried 1429 KiB/s at 1%.
    """
    for prefix, fps in page_fps:
        if url.startswith(prefix):
            return fps
    return None


# A page that asked for a user agent and left it this soon after arriving is
# printed: an interface that refused the agent sends it away in seconds, and
# somebody choosing to leave one takes longer.
AGENT_LEFT_S = 15.0


def agent_for(url, page_agent):
    """The user agent this address asks for, or None to leave it alone.

    Prefix-matched and first-match-wins, exactly like quality_for -- the same
    reason applies: a site is not one address.
    """
    for prefix, agent in page_agent:
        if url.startswith(prefix):
            return agent
    return None


def is_chrome_agent(agent):
    """True when a user agent string claims a Chrome, which sends client hints.

    A smart television's browser -- Tizen, webOS -- is an old Chromium that
    sends no Sec-CH-UA at all, and its string carries no "Chrome/" token.
    """
    return "Chrome/" in (agent or "")


def route_agents(page, page_agent, session=None, own=None):
    """Make every request of a page that asked for a user agent carry it.

    It has to happen at the request rather than afterwards, because the
    request is where it is decided. youtube.com/tv is not a page, it is a
    junction: a television is served the television interface, everybody else
    is redirected to the ordinary site -- so by the time the sender could see
    the address and change anything, the answer has already been given and the
    address is somewhere else entirely.

    EVERY request, not only the page's own. The first version matched the
    request's address alone, so the television interface's document went out
    as a television and every call it made afterwards -- its scripts, its API,
    the pairing a cast goes through -- went out as a desktop Chrome on Linux:
    one page saying two things about what it runs on. A navigation is matched
    by where it is going; anything else by the document that asked for it.

    And no client hints beside a string that is not a Chrome. A television's
    browser sends none, and the Chrome brands this browser adds on its own
    contradict the string they travel with. A route cannot take them off --
    measured, a request continued without Sec-CH-UA still carries it, because
    the browser adds it afterwards -- but the page's own override can: one
    set with no metadata sends no hints at all (measured, on the document and
    on what it fetches), and an empty one gives the browser its own back. So
    `session`, the panel's page's CDP session, is told the television's string
    before go_to sends the page there, while a navigation to such a page is
    being asked for, and when one arrives; and given back what present_browser
    set (PRESENTED) when the page goes anywhere else. The page's own scripts
    are told the same by the init script beside this (userAgentData).

    NEVER from inside the route handler: an override sent while the browser
    holds a request there hangs that navigation for good -- measured, a page
    that moved itself off the television page never arrived. So it is sent
    from go_to, before the request exists, and from the page's arrival; and a
    navigation away that the page starts by itself, which neither sees in
    time, has its document asked for as `own` (the browser's own string) by
    the route instead.

    One route for everything: once a page has any route, Playwright intercepts
    every request it makes and asks the matchers on this side anyway, so
    matching inside the handler costs nothing a prefix matcher did not.

    And it says when the site would not have it: a navigation redirected away
    from an address that asked for an agent, or a page that left one within
    AGENT_LEFT_S of arriving, is printed with where it went -- from the panel,
    an interface refused and an interface never asked for look the same.
    """
    state = {"at": None, "since": 0.0, "said": set(), "worn": None}

    def wear(url):
        """The page's override for what `url` asked for, if not already."""
        agent = agent_for(url, page_agent)
        want = agent if agent and not is_chrome_agent(agent) else None
        if session is None or want == state["worn"]:
            return
        try:
            session.send("Emulation.setUserAgentOverride",
                         {"userAgent": want} if want
                         else (dict(PRESENTED) or {"userAgent": ""}))
            state["worn"] = want
        except Exception as err:  # noqa: BLE001 - the route still says it
            say_once(("wear", want), f"Agent: could not be set on the page "
                     f"({err}); its requests are still told by the route")

    def say_once(key, line):
        if key not in state["said"] and len(state["said"]) < 16:
            state["said"].add(key)
            print(line)

    def agent_of(request):
        found = agent_for(request.url, page_agent)
        if found is not None or request.is_navigation_request():
            return found
        try:
            return agent_for(request.frame.url, page_agent)
        except Exception:  # noqa: BLE001 - a service worker has no frame
            return None

    # A CLOSURE taking ONE parameter, which is not a style choice. Playwright
    # reads the handler's arity: a two-parameter one is called as (route,
    # request), so `def handler(route, agent=agent)` once had its agent
    # replaced by a Request object -- continue_() was handed something that
    # will not serialise, the route was never released, and the page never
    # loaded at all. Caught by running it; it fails silently in every other way.
    def handler(route):
        request = route.request
        try:
            agent = agent_of(request)
            if agent is None and state["worn"] and own \
                    and request.is_navigation_request():
                agent = own
        except Exception:  # noqa: BLE001 - never cost the page a request
            agent = None
        try:
            if agent is None:
                route.fallback()
                return
            route.continue_(headers={**request.headers,
                                     "user-agent": agent})
        except Exception:  # noqa: BLE001 - never cost the page a request
            try:
                route.continue_()
            except Exception:  # noqa: BLE001 - already gone
                pass

    def arrived(frame):
        try:
            if frame != page.main_frame:
                return
            url = frame.url
        except Exception:  # noqa: BLE001 - a closing page
            return
        # A page given back from the back/forward cache asks for nothing, so
        # this is the only place its agent can be settled.
        wear(url)
        if agent_for(url, page_agent) is not None:
            if state["at"] is None:
                state["since"] = time.monotonic()
            state["at"] = url
            return
        if state["at"] is not None:
            stayed = time.monotonic() - state["since"]
            if stayed < AGENT_LEFT_S:
                say_once(("left", state["at"].split("#")[0],
                          url.split("#")[0]),
                         f"Agent: {state['at'][:64]} went to {url[:64]} "
                         f"{stayed:.1f}s after it arrived")
        state["at"] = None

    # A redirect is followed by the browser without coming back through the
    # route, so it is noticed as a request instead.
    def redirected(request):
        try:
            origin = request.redirected_from
            if origin is None or not request.is_navigation_request():
                return
            asked = agent_for(origin.url, page_agent)
            if asked and agent_for(request.url, page_agent) is None:
                say_once(("redirect", origin.url),
                         f"Agent: {origin.url[:64]} answered as "
                         f"{asked[:40]}... with a redirect to "
                         f"{request.url[:64]} -- the site did not take the "
                         f"panel for what that agent says")
        except Exception:  # noqa: BLE001 - a diagnostic, never the page's cost
            pass

    page.route(lambda url: True, handler)
    page.on("framenavigated", arrived)
    page.on("request", redirected)
    BEFORE_GOING[0] = wear


def send_picture(endpoint, image, frame_id, transpose, panel_w, panel_h, quality):
    """One whole-panel picture, turned the way the frames are."""
    if transpose is not None:
        image = image.transpose(transpose)
    if image.size != (panel_w, panel_h):
        image = image.resize((panel_w, panel_h))
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=quality, optimize=OPTIMIZE_JPEG)
    payload = buffer.getvalue()
    endpoint.write(build_header(panel_w, panel_h, len(payload), frame_id) + payload)


def _target_picture(page_w, page_h, tx, ty, step, total):
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (page_w, page_h), (16, 16, 20))
    draw = ImageDraw.Draw(image)
    radius = max(12, min(page_w, page_h) // 16)
    for r, colour in ((radius, (240, 240, 240)), (radius // 2, (220, 60, 60))):
        draw.ellipse((tx - r, ty - r, tx + r, ty + r), outline=colour, width=4)
    draw.line((tx - radius * 2, ty, tx + radius * 2, ty), fill=(240, 240, 240))
    draw.line((tx, ty - radius * 2, tx, ty + radius * 2), fill=(240, 240, 240))
    draw.text(
        (page_w // 2 - 90, page_h - 40),
        f"Touch the circle  ({step} of {total})",
        fill=(200, 200, 200),
    )
    return image


def calibrate(endpoint, page_w, page_h, panel_w, panel_h, transpose, quality):
    """Ask for a few taps and work out which way the contacts come in.

    Three targets, deliberately off-centre and not in a line: a point in the
    middle is fixed by half the candidates at once, and three points that are
    collinear cannot separate a mirror from a turn. Each target is drawn by this
    script and sent as a whole picture, so calibration works before the browser
    is involved at all.
    """
    samples = []
    frame_id = 0
    targets = [(0.25, 0.22), (0.78, 0.30), (0.30, 0.80)]
    for step, (fx, fy) in enumerate(targets, start=1):
        tx, ty = int(fx * page_w), int(fy * page_h)

        # Drain before the target is shown, never after. Anything already in
        # flight belongs to the previous target or to a finger that had not
        # lifted; anything that arrives once the circle is up is the answer, and
        # throwing that away would leave this waiting for a tap that was made.
        deadline = time.monotonic() + 0.6
        while time.monotonic() < deadline:
            endpoint.read_touches()
            time.sleep(0.05)

        send_picture(
            endpoint,
            _target_picture(page_w, page_h, tx, ty, step, len(targets)),
            frame_id,
            transpose,
            panel_w,
            panel_h,
            quality,
        )
        frame_id = (frame_id + 1) & 0x3FF

        print(f"  target {step} of {len(targets)}: touch the circle on the panel")
        contact = None
        while contact is None:
            for contacts in endpoint.read_touches():
                if contacts:
                    contact = contacts[0]
                    break
            time.sleep(0.02)
        _, px, py = contact
        print(f"    got {px},{py}")
        samples.append(((tx, ty), (px, py)))

        # Wait for the finger to leave, so the next target does not read it.
        lifted = False
        while not lifted:
            for contacts in endpoint.read_touches():
                if not contacts:
                    lifted = True
            time.sleep(0.02)

    scored = []
    for candidate in TouchMap.candidates(page_w, page_h, panel_w, panel_h):
        error = 0
        for (tx, ty), (px, py) in samples:
            x, y = candidate.to_page(px, py)
            error += abs(x - tx) + abs(y - ty)
        scored.append((error / len(samples), candidate))
    scored.sort(key=lambda pair: pair[0])

    best_error, best = scored[0]
    runner_up = scored[1][0] if len(scored) > 1 else float("inf")
    print(f"\nBest match: {best.options()}  (average miss {best_error:.0f} px)")
    if best_error > min(page_w, page_h) * 0.15:
        print(
            "That is a long way off. Check --width and --height match the "
            "component, and that the taps landed on the circles."
        )
    elif runner_up - best_error < best_error:
        print(
            "The next candidate is nearly as good, so this is a guess. Run the "
            "calibration again, taking care to hit the middle of each circle."
        )
    print("Add those options to the command line to keep this.\n")
    return best


def scale_pcm(block, gain):
    """16-bit little-endian samples multiplied by `gain`, 0 to 1.

    Only ever turned DOWN, so nothing can clip and no clamp is needed. The
    last odd byte, which a whole block never has, is passed through rather
    than read as half a sample.
    """
    import numpy as np  # noqa: PLC0415 -- imported where used, like the rest

    whole = len(block) - len(block) % 2
    samples = np.frombuffer(block[:whole], dtype="<i2").astype(np.float32)
    scaled = np.round(samples * gain).astype("<i2").tobytes()
    return scaled + block[whole:]


class PageAudio:
    """The sound of the page, taken from a sink nothing is listening to.

    Chromium's debugging protocol does not offer audio, so there is no way to
    ask the browser for it. What there is: give the browser a sound card that
    goes nowhere -- a PulseAudio null sink -- and read its monitor. That works
    for any page, needs no extension, and needs no real sound device, which a
    container does not have.

    One sink per panel, named after it, so two panels do not hear each other.

    **Playwright mutes the browser and does not say so.** Measured on the
    shipped build: every launch carries `--mute-audio`, the sink-input appears
    on PulseAudio unmuted and at full volume, and every sample in it is zero.
    A page whose own AnalyserNode reads 0.21 RMS delivers silence to the sink.
    So the capture is worthless without `ignore_default_args=["--mute-audio"]`,
    and that is the whole difference between this working and not: with it,
    peak 9834 of 32767 for a gain of 0.3, and a Goertzel over one second puts
    every bit of the energy at 440 Hz and none at 220, 660, 880 or 1000.
    """

    # 20 ms a block: small enough that the panel's speaker never runs dry
    # waiting for the next one, large enough that the sixteen-byte header is a
    # rounding error rather than a third of what goes out.
    BLOCK_MS = 20

    def __init__(self, name, channels=AUDIO_CHANNELS, rate=AUDIO_RATE):
        self.channels = channels
        self.sink = "portall_" + "".join(
            c if c.isalnum() else "_" for c in name
        )[:32]
        self.rate = rate
        self.block = self._block_bytes(rate)
        self._module = None
        self._parec = None
        self._blocks = collections.deque(maxlen=25)  # half a second, no more
        self._thread = None
        self.dropped = 0
        self.captured = 0
        # Blocks that were nothing but silence and were not sent.
        self.silent = 0
        # What the page's sound is multiplied by before it leaves: 1.0 is the
        # page as it plays, 0.0 is muted. Set from a telephone's volume
        # buttons through the add-on's HomeKit remote.
        self.gain = 1.0
        # True while a camera alert is on the screen: the page's video goes
        # on playing underneath, in silence, and its sound comes back with
        # the page. Kept apart from the gain so a volume set meanwhile is
        # neither lost nor undone.
        self.hushed = False
        # Blocks of real sound held back for that, so the screen saver still
        # knows the page is playing something.
        self.held = 0

    def start(self):
        """True if there is sound to be had; False, with a reason, if not."""
        try:
            out = subprocess.run(
                ["pactl", "load-module", "module-null-sink",
                 f"sink_name={self.sink}",
                 f"sink_properties=device.description={self.sink}"],
                capture_output=True, text=True, timeout=10,
            )
        except (OSError, subprocess.SubprocessError) as err:
            print(f"Audio: no PulseAudio here ({err}), the panel stays silent")
            return False
        if out.returncode != 0:
            print(f"Audio: could not make a sink ({out.stderr.strip()}), "
                  f"the panel stays silent")
            return False
        self._module = out.stdout.strip()
        if not self._spawn():
            self.close()
            return False
        return True

    def _block_bytes(self, rate):
        return rate * self.BLOCK_MS // 1000 * (AUDIO_BITS // 8) * self.channels

    def _spawn(self):
        """parec on the sink's monitor, at the rate in hand."""
        try:
            self._parec = subprocess.Popen(
                ["parec", f"--device={self.sink}.monitor", "--format=s16le",
                 f"--rate={self.rate}", f"--channels={self.channels}",
                 f"--latency-msec={self.BLOCK_MS}"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            )
        except OSError as err:
            print(f"Audio: parec would not run ({err}), the panel stays silent")
            self._parec = None
            return False
        self._thread = threading.Thread(
            target=self._read, args=(self._parec.stdout, self.rate),
            name="page-audio", daemon=True)
        self._thread.start()
        print(f"Audio: capturing the page through {self.sink} at "
              f"{self.rate} Hz, {AUDIO_BITS} bit, "
              f"{'stereo' if self.channels > 1 else 'mono'}")
        return True

    def set_rate(self, rate):
        """Capture at another rate from now on, because the panel asked.

        The panel's speaker feeds a mixer that runs at one rate, and sound at
        any other has to be converted somewhere. Here it is PulseAudio's job
        and costs a server nothing; on the panel it was a resampler task that
        a wake word listening beside it starved into dropped blocks.

        True if anything changed. What the old capture still holds is thrown
        away rather than sent under the new rate's name.
        """
        if rate == self.rate or rate <= 0:
            return False
        old = self._parec
        self.rate = rate
        self.block = self._block_bytes(rate)
        self._parec = None
        if old is not None:
            old.terminate()
        self._blocks.clear()
        if self._module is not None:
            self._spawn()
        return True

    def _read(self, stream, rate):
        while True:
            chunk = stream.read(self._block_bytes(rate))
            if not chunk:
                return
            if rate != self.rate:
                # The last reads of a capture already replaced. Its samples
                # are at a rate nobody will be told about any more.
                return
            # Bounded on purpose. Sound that could not be sent is sound whose
            # moment has passed: a panel that is behind wants the newest
            # samples, not a backlog to catch up through.
            if len(self._blocks) == self._blocks.maxlen:
                self.dropped += 1
            self._blocks.append(chunk)
            self.captured += len(chunk)

    def take(self, limit=8):
        """Whatever has arrived since the last look, oldest first."""
        out = []
        while self._blocks and len(out) < limit:
            block = self._blocks.popleft()
            # Digital silence is not worth a byte on the wire, and it is a lot
            # of them: 48 kHz of 16-bit mono is 93.8 KiB/s, sent for ever at a
            # panel showing a page that is not playing anything. Found in a
            # user's log the day after the counter that shows it was added --
            # `0.0 pictures/s, 0.0 KiB/s ... sound 50/s` on a still page --
            # and it contradicts the one property this project advertises
            # loudest, that an idle panel costs nothing.
            #
            # Exactly zero rather than a threshold: a null sink with nothing
            # playing gives exact zeros, and anything quieter than exact is
            # somebody's quiet passage. The speaker simply receives nothing,
            # which is what silence is.
            if not block.strip(b"\x00"):
                self.silent += 1
                continue
            if self.hushed:
                self.held += 1
                continue
            if self.gain <= 0.0:
                # Muted. Counted as silence and not sent, the same as a page
                # playing nothing -- so a muted panel costs the network
                # nothing, and a Bluetooth speaker behind it suspends its
                # stream on its own ten-second clock.
                self.silent += 1
                continue
            if self.gain < 1.0:
                block = scale_pcm(block, self.gain)
            out.append(block)
        return out

    def close(self):
        if self._parec is not None:
            self._parec.terminate()
            self._parec = None
        if self._module is not None:
            subprocess.run(["pactl", "unload-module", self._module],
                           capture_output=True, timeout=10, check=False)
            self._module = None


class PanelWriter:
    """Keeps the socket's blocking write off the loop.

    ``sendall`` returns when bytes have been accepted by the local socket,
    not when the board has received or displayed them. In the old synchronous
    loop a blocked write also stopped the browser and input processing. That is harmless while the
    link keeps up and it is the whole of the stutter when it does not. A radio
    that goes away for a couple of hundred milliseconds leaves whatever was in
    flight to drain afterwards, and at video rates that is hundreds of
    kilobytes -- so the loop stops for as long as the drain takes, which is
    what "it freezes and then carries on" looks like from the panel. Measured
    on a real one: a quarter of a five-second window spent inside this call,
    and whole windows at 99%.

    Writing from a thread turns a stall into the right kind of loss. The loop
    never waits; a link that cannot keep up costs *pictures*, and a picture is
    exactly the thing that is safe to lose, because the one after it replaces
    it entirely.

    One picture is held and no more, and it is all-or-nothing. A rectangle is
    never resent, so half a picture would leave that part of the panel wrong
    until the thirty-second redraw -- the same reason the board's own rate
    limit decides per picture and not per rectangle.
    """

    # What the sound blocks carry. Set to the capture's own count once both
    # exist, so the header can never disagree with the samples behind it --
    # and the rate likewise, the moment the capture switches.
    audio_channels = AUDIO_CHANNELS
    audio_rate = AUDIO_RATE

    def __init__(self, endpoint, audio_endpoint=None):
        self._endpoint = endpoint
        self._audio_writer = PanelWriter(audio_endpoint) if audio_endpoint is not None else None
        self._wake = threading.Condition()
        # The one picture in hand, as a list of ready-made byte strings. It is
        # cleared only once the last of them has gone out, so a loop asking
        # whether it may hand over another is really asking whether the panel
        # has caught up.
        self._slot = None
        # Sound waits in its own queue and goes out BETWEEN the rectangles of
        # a picture, not behind them. A whole panel is a quarter of a megabyte
        # and takes a tenth of a second to write on a busy link; audio queued
        # behind that arrives in gaps, and a gap is a click. Interleaving costs
        # nothing -- they are two types on one wire and the board reads
        # whichever turns up.
        # Half a second and no more. Sound that could not be sent is sound
        # whose moment has passed: a panel that is behind wants the newest
        # samples, not a backlog to catch up through. A full deque drops its
        # OLDEST on append, which is the right end to lose.
        self._audio = collections.deque(maxlen=25)
        # Counted, because a stats line that says nothing about the sound
        # leaves "the audio breaks up" with no number to look at -- and the
        # answer is one of two quite different things: blocks never captured,
        # or blocks captured and dropped here because the link was busy.
        self._audio_sent = 0
        self._audio_dropped = 0
        self._error = None
        self._stop = False
        # Still worth counting even though the loop no longer pays it: it is
        # the measure of whether the panel is the limit.
        self.blocked = 0.0
        # When the last picture offered finished going down the socket.
        # offer() returns at once -- a thread does the writing -- so
        # 'sent' and 'written' are different moments, and only the second
        # one is when the panel could possibly have it.
        self.wrote_at = None
        # When the write in progress began, or None between writes. Without
        # this the whole of a long write is credited to the window in which it
        # FINISHES: a panel that took twenty-seven seconds to accept a picture
        # printed "panel wait 538%" in one five-second window and nothing in
        # the four before it, which is a percentage of time that cannot exist
        # and a diagnosis nobody could trust. Reported from a panel, on
        # YouTube, where the stalls are longest.
        self._writing_since = None
        # Per-window local socket and audio timing, separate from the legacy
        # "panel wait" counter (which measures time spent writing a picture).
        self._write_started = None
        self._write_bytes = 0
        self._write_max = 0.0
        self._audio_age_max = 0.0
        self._audio_gap_max = 0.0
        self._audio_depth_max = 0
        self._last_audio_written = None
        self._thread = threading.Thread(
            target=self._run, name="panel-writer", daemon=True
        )
        self._thread.start()

    def _run(self):
        while True:
            with self._wake:
                while self._slot is None and not self._audio and not self._stop:
                    self._wake.wait()
                if self._stop:
                    return
                blobs = self._slot
            if blobs is None:
                # Woken by sound alone, between pictures.
                try:
                    self._drain_audio()
                except OSError as err:  # noqa: PERF203
                    with self._wake:
                        self._error = err
                        self._wake.notify_all()
                    return
                continue
            with self._wake:
                self._writing_since = time.monotonic()
            try:
                for blob in blobs:
                    self._drain_audio()
                    self._write_blob(blob)
                self._drain_audio()
            except OSError as err:  # noqa: PERF203
                # Handed to the loop, which owns reconnecting.
                with self._wake:
                    self._error = err
                    self._slot = None
                    self._wake.notify_all()
                return
            with self._wake:
                if self._writing_since is not None:
                    self.blocked += time.monotonic() - self._writing_since
                    self._writing_since = None
                self._slot = None
                self.wrote_at = time.monotonic()
                self._wake.notify_all()

    def _write_blob(self, blob):
        started = time.monotonic()
        with self._wake:
            self._write_started = started
        try:
            self._endpoint.write(blob)
        except OSError:
            with self._wake:
                self._write_started = None
            raise
        with self._wake:
            self._write_started = None
            self._write_bytes += len(blob)
            self._write_max = max(self._write_max, time.monotonic() - started)

    def _drain_audio(self):
        """Everything waiting, written now. Called from the writer thread."""
        while True:
            with self._wake:
                if not self._audio or self._stop:
                    return
                queued_at, block = self._audio.popleft()
                self._audio_age_max = max(self._audio_age_max,
                                          time.monotonic() - queued_at)
            self._write_blob(block)
            now = time.monotonic()
            with self._wake:
                self._audio_sent += 1
                if self._last_audio_written is not None:
                    self._audio_gap_max = max(
                        self._audio_gap_max, now - self._last_audio_written)
                self._last_audio_written = now

    def take_network_stats(self, elapsed):
        """Socket acceptance and queue timings; not end-to-end playback."""
        with self._wake:
            now = time.monotonic()
            active = (now - self._write_started
                      if self._write_started is not None else 0.0)
            longest = max(self._write_max, active)
            written = self._write_bytes
            age = self._audio_age_max
            gap = self._audio_gap_max
            depth = max(self._audio_depth_max, len(self._audio))
            if self._audio:
                age = max(age, now - self._audio[0][0])
            self._write_bytes = 0
            self._write_max = self._audio_age_max = self._audio_gap_max = 0.0
            self._audio_depth_max = len(self._audio)
        line = (f"socket {written / max(elapsed, 0.001) / 1024:.1f} KiB/s, "
                f"write max {longest * 1000:.0f} ms, "
                f"audio queue {depth}/25, audio age {age * 1000:.0f} ms, "
                f"audio gap {gap * 1000:.0f} ms")
        diagnostics = getattr(self._endpoint, "tcp_diagnostics", None)
        if diagnostics is not None:
            snapshot = diagnostics()
            if snapshot:
                line += ", " + snapshot
        if self._audio_writer is not None:
            line = "video " + line + ", split audio: " + self._audio_writer.take_network_stats(elapsed)
        return line

    def take_audio(self):
        """Blocks written and blocks lost since this was last asked."""
        if self._audio_writer is not None:
            return self._audio_writer.take_audio()
        with self._wake:
            sent, dropped = self._audio_sent, self._audio_dropped
            self._audio_sent = self._audio_dropped = 0
        return sent, dropped

    def offer_audio(self, block):
        """Hand over one block of sound. Never blocks, never waits its turn."""
        if self._audio_writer is not None:
            self._audio_writer.audio_channels = self.audio_channels
            self._audio_writer.audio_rate = self.audio_rate
            return self._audio_writer.offer_audio(block)
        with self._wake:
            if self._error is not None:
                raise self._error
            if len(self._audio) == self._audio.maxlen:
                # append on a full deque discards the oldest silently, which is
                # the behaviour wanted and the reason it has to be counted here
                # rather than noticed later.
                self._audio_dropped += 1
            # The header is made HERE, when the block is handed over, so a
            # block keeps the rate it was captured at even if the capture
            # switches while it waits.
            self._audio.append(
                (time.monotonic(),
                 build_audio_header(len(block), self.audio_channels,
                                    self.audio_rate,
                                    getattr(self, "audio_explicit", False))
                 + block))
            self._audio_depth_max = max(self._audio_depth_max, len(self._audio))
            self._wake.notify()

    def ready(self):
        """Whether the last picture is out and another may be handed over."""
        if self._audio_writer is not None:
            self._audio_writer.ready()  # propagate a broken audio socket to reconnect both
        with self._wake:
            if self._error is not None:
                raise self._error
            return self._slot is None

    def offer(self, blobs):
        """Hand over a whole picture. Only call this after ``ready()``."""
        with self._wake:
            self.wrote_at = None
            if self._error is not None:
                raise self._error
            self._slot = blobs
            self._wake.notify()

    def take_blocked(self):
        """Seconds spent writing since the last time this was asked.

        Including the write still going on, which is the half that was missing:
        a write is credited as it accrues rather than when it ends, so a stall
        longer than a window is spread across the windows it actually spans
        instead of arriving all at once as a percentage above a hundred.
        """
        with self._wake:
            spent, self.blocked = self.blocked, 0.0
            if self._writing_since is not None:
                now = time.monotonic()
                spent += now - self._writing_since
                # The rest of this write belongs to the next window.
                self._writing_since = now
        return spent

    def close(self):
        with self._wake:
            self._stop = True
            self._wake.notify_all()
        # Never wait on a write that may itself be stuck: the socket is about
        # to be closed under it, and the thread is a daemon.
        self._thread.join(timeout=0.5)
        if self._audio_writer is not None:
            self._audio_writer.close()
            self._audio_writer._endpoint.close()
            self._audio_writer._thread.join(timeout=0.5)


class Screencast:
    """Frames pushed by the browser, rather than pulled out of it.

    Page.captureScreenshot forces a full paint, a compose and an encode every
    time it is called, whether or not anything moved -- and on a live dashboard
    it is slow enough to fall behind and eventually fail outright with "Unable to
    capture screenshot". Chromium's screencast is the other way round: it hands
    over a frame when the page actually changes and stays silent when it does
    not, which is exactly the question this sender is asking.

    Frames must be acknowledged or the stream stops after a handful. The
    acknowledgement is deliberately not sent from the event handler -- that runs
    inside Playwright's own dispatch -- but from the loop, right after pumping.
    """

    def __init__(self, page, width, height, quality, space=None):
        self._session = page.context.new_cdp_session(page)
        self._space = space
        self._width = width
        self._height = height
        self._quality = quality
        self._latest = None
        self._unacked = []
        # How many pictures the browser has actually made. The count that
        # matters is this one against the count sent: the gap between them is
        # work paid for and thrown away, and it is invisible from every other
        # number this prints.
        self.produced = 0
        # How long the browser takes to hand a picture over after being let
        # go, as a running average. The acknowledgement has to be sent that
        # long before a picture is wanted, not an instant before, or every one
        # of them arrives a whole interval late -- see request().
        self.lead = 0.030
        self._asked_at = None
        # How many frames the browser sends before it waits to be told they
        # arrived, learnt by watching rather than assumed -- see request().
        # Measured on Playwright's Chromium: three.
        self._in_flight_seen = 1
        # The screencast session the frames now belong to. Every start makes a
        # new one, and an acknowledgement carrying an older one frees nothing
        # (measured), so frames of an old session are not acknowledged.
        self._sid = None
        # Whether the browser may have skipped a change since the last frame
        # that reached here -- see request().
        self._full = False
        self._acked_while_full = False
        # Pages fetched as they stood because the screencast may have skipped
        # their last change, for --stats -- see request().
        self.recaptured = 0
        # When a frame last came, or a slot was last given back after a
        # stall; when that give-back happened, until a frame shows whether
        # it was a stall; and how many were, for --stats -- see request().
        self._quiet_since = None
        self._unstick_at = None
        self.unstuck = 0
        self._said_unstuck = False
        # Whether this browser refuses a start on a running screencast, which
        # is only learnt by asking -- see restart().
        self._stop_first = False
        self._session.on("Page.screencastFrame", self._on_frame)
        self._running = True
        self._start()

    def _start(self):
        # JPEG, and this is where most of the server's CPU went before.
        #
        # PNG was chosen on the belief that a JPEG would make every tile differ
        # from the last by a pixel or two of ringing, so nothing would ever look
        # unchanged. That is not what happens. JPEG is a block transform: an 8x8
        # block whose pixels went in identical comes out identical, because the
        # coefficients are the same numbers. Ringing is deterministic, not
        # noise. Measured on a dashboard-shaped 1024x600 picture with one clock
        # digit changed, at every quality from 60 to 95 and with and without
        # chroma subsampling: exactly the one tile holding the digit differed,
        # never another. Subsampling widens the unit to a 16x16 MCU, and the
        # tile is a multiple of 16, so the spread stays inside the tile that
        # already changed.
        #
        # What PNG did cost was real. Decoding it here is the half that was
        # measured in this process: 7.2 ms a frame against 2.2 for JPEG, plus
        # 1.8 more because a PNG arrives needing a convert() that a JPEG does
        # not. The browser's own encode is the larger half and is inferred
        # rather than measured -- the same 1024x600 picture costs libpng 22.5 ms
        # and libjpeg 1.6 through Pillow, and Chromium uses those same two
        # libraries on the same pixels. Call the whole of it twenty-odd
        # milliseconds of a core per frame, spent on a distinction the panel
        # cannot show.
        options = {
            "maxWidth": self._width,
            "maxHeight": self._height,
            "everyNthFrame": 1,
        }
        if self._quality:
            options["format"] = "jpeg"
            options["quality"] = self._quality
        else:
            options["format"] = "png"
        self._session.send("Page.startScreencast", options)

    def _on_frame(self, params):
        if self._asked_at is not None:
            # Smoothed, because one frame's paint says little: a page settles,
            # a card grows, the machine gets busy. Weighted towards the recent
            # so it follows the page it is actually on.
            self.lead = 0.7 * self.lead + 0.3 * (time.monotonic() - self._asked_at)
            self._asked_at = None
        self.produced += 1
        now = time.monotonic()
        self._quiet_since = now
        if self._unstick_at is not None:
            if now - self._unstick_at < MISSED_CHANGE_S:
                # A frame came at once for the slot given back, so the browser
                # had a picture and was waiting for that slot.
                self.unstuck += 1
                if not self._said_unstuck:
                    self._said_unstuck = True
                    print("Capture: the browser had stopped sending pictures "
                          "while the page changed; a frame was given back "
                          "and they flow again", flush=True)
            self._unstick_at = None
        sid = params["sessionId"]
        if self._sid is None or sid > self._sid:
            self._sid = sid
            self._unacked.clear()
            # The window is learnt again for every session, never carried
            # over. Chrome tags a frame with the session current when its
            # ENCODE finishes, not when it was counted (ScreencastFrameEncoded
            # reads session_id_), so a frame being encoded across a stop and
            # a start arrives as the new session's, and acknowledging it frees
            # a slot that session never took: its window is one larger.
            # Measured on Chrome 153, frames flowing, stop then start: 10 of
            # 80 new sessions sent 4 frames before their first ack. Learnt as
            # the largest ever, that one-off was kept for good, and the next
            # session -- whose window is the real three -- had all three of
            # its frames held: three pictures after a wake or a restart, then
            # none, the video playing on with its sound, until a touch freed
            # them for two seconds or the add-on was restarted.
            self._in_flight_seen = 1
            self._full = self._acked_while_full = False
        if sid != self._sid:
            # Sent before the screencast was started again: a picture worth
            # having, and a slot nothing can give back.
            return
        self._latest = base64.b64decode(params["data"])
        if self._acked_while_full:
            # Captured after a slot was given back, so it shows the page as it
            # stands, after anything the browser skipped while it was full.
            self._full = self._acked_while_full = False
        self._unacked.append(sid)
        held = len(self._unacked)
        self._in_flight_seen = max(self._in_flight_seen, held)
        if held >= 2 and held >= self._in_flight_seen:
            self._full = True

    def _forget_flight(self):
        # A new screencast starts with every slot free.
        self._unacked.clear()
        self._asked_at = None
        self._full = self._acked_while_full = False
        self._quiet_since = self._unstick_at = None

    def take_recaptured(self):
        """Pages fetched by request() since this was last asked."""
        count, self.recaptured = self.recaptured, 0
        return count

    def take_unstuck(self):
        """Stalls the safety net in request() ended since this was asked."""
        count, self.unstuck = self.unstuck, 0
        return count

    def take(self):
        """The newest frame since the last call, or None if nothing moved."""
        frame, self._latest = self._latest, None
        return frame

    def request(self, discard=False, eager=False, slots=1):
        """Let the browser produce another frame.

        The acknowledgement is not a formality: it is the flow control. Chromium
        keeps about three frames in flight and then waits to be told they
        arrived, so acknowledging on every turn of the loop -- a hundred and
        twenty times a second -- asks it to paint and encode at its own full
        rate, and the frame limit then throws the surplus away once it has
        already been paid for. Measured on an animated page at 800x1280: 59.8
        frames a second produced when acknowledging freely, 28.5 when
        acknowledging at ten a second and 12.0 at four. The pictures that stop
        being made are exactly the ones that were being discarded.

        discard drops whatever is already in hand along with the
        acknowledgement. That is for the moment a press has just been replayed:
        a frame waiting at that instant was painted before the finger landed
        and shows nothing of it, so letting it through would spend the free
        pass on the wrong picture -- the mistake that once made a press feel
        205 ms slow instead of 105. Nothing is lost by dropping it, because a
        picture that is not sent does not advance what the next difference is
        measured against.
        """
        if discard:
            self._latest = None
            eager = True
        now = time.monotonic()
        # ONE frame per ask, while nobody is waiting. The browser holds three frames in flight and
        # waits for acknowledgements before capturing more, so giving every
        # slot back at once let it paint and encode three pictures for each
        # one this loop could send: measured against a panel taking 800 KiB/s,
        # 28.5 made a second for 10.2 sent, and 51 for 28 against one that
        # takes everything. All but one slot stay taken, so the next swap is
        # captured and the ones after it are not.
        #
        # EAGER gives every slot back, as before, and the loop asks for it
        # while somebody is waiting: a touch, its window, a page arriving.
        # After a tap the browser often sends one more picture of the page
        # being left before the first of the new one, and with a single slot
        # that cost a round trip: measured on a launcher tile, the new page's
        # first picture 93 to 102 ms after the lift against 74 to 92. Video,
        # an animation, a slideshow -- what runs while nobody touches -- is
        # where the pictures were being thrown away, and it keeps one slot.
        #
        # The browser does not remember a swap it skipped while full: a change
        # made then, on a page that stops changing afterwards, never arrives at
        # all -- measured, and true of the old way too, which left a panel at
        # --fps 10 on a mid-animation picture in three runs of six. So a frame
        # asked for while the browser was full and not come after
        # MISSED_CHANGE_S means the page stopped there, and the page is
        # fetched as it stands, at the screencast's own quality so it is
        # compared like with like. Once per pause, and only after motion that
        # filled every slot. Not by starting the screencast again, which
        # usually hands over a picture and did not in one run of twenty.
        if (self._full and self._asked_at is not None
                and now - self._asked_at > MISSED_CHANGE_S):
            self.recaptured += 1
            self._full = self._acked_while_full = False
            self._asked_at = None
            still = self.screenshot(self._quality)
            if still is not None:
                self._latest = still
            return
        # Video may release two existing slots, never more than observed.
        keep = 0 if eager else max(0, self._in_flight_seen - slots)
        give = len(self._unacked) - keep
        if self._quiet_since is None:
            self._quiet_since = now
        stalled = False
        if give <= 0:
            # The safety net. Every frame the browser may hold kept here and
            # nothing coming is what a still page looks like -- and also what
            # a window learnt too large looks like, the browser waiting for a
            # slot that is never given back. So after SCREENCAST_STALL_S one
            # is given back whatever the reason, and the window taken to be
            # one smaller: a still page loses nothing by it, a stuck one gets
            # its pictures back, and the next motion learns the window again.
            # Not timed as an ask (lead): it is no picture anybody waited for.
            if (not self._unacked or not self._running
                    or now - self._quiet_since < SCREENCAST_STALL_S):
                return
            self._in_flight_seen = max(1, self._in_flight_seen - 1)
            self._quiet_since = self._unstick_at = now
            give = 1
            stalled = True
        if self._asked_at is None and not stalled:
            self._asked_at = now
        if self._full:
            self._acked_while_full = True
        # send() pumps Playwright's events while waiting for the CDP reply.
        # A replacement frame can arrive there, after the browser accepted
        # this ACK but before send() returned. Retire the acknowledged frames
        # FIRST, or _on_frame counts old + replacement, learns a window of
        # four for a browser that only holds three, and keeps all three slots
        # forever. A touch frees them briefly; sound and decoding never stop.
        acknowledged = self._unacked[:give]
        del self._unacked[:give]
        for session_id in acknowledged:
            try:
                self._session.send(
                    "Page.screencastFrameAck", {"sessionId": session_id}
                )
            except Exception:  # noqa: BLE001 - a closed page is handled by the caller
                pass

    def restart(self):
        """Ask for a picture of the page as it is now, whatever it is doing.

        A screencast hands over a frame when the page changes, and a page that
        has just been navigated to and then stands still changes exactly once.
        Measured: two frames in the two seconds after arriving at a still page,
        **none** in the two seconds after that, and one more every time the
        screencast is restarted.

        So at a navigation the frame in hand is not something that can be
        thrown away and asked for again -- it is the only picture that page is
        ever going to send. The corner gesture did exactly that: it navigated
        home and then discarded, the way it does after a press, and the panel
        went on showing the dashboard it had left for ever. Reported as Home
        Assistant freezing and not coming back.
        """
        if not self._running:
            return
        self._latest = None
        self._forget_flight()
        # Started again WITHOUT being stopped first where the browser allows
        # it: a start on a running screencast resets its frames in flight and
        # hands over the page as it is, which is all this is for, and the stop
        # is a round trip of its own. Playwright's Chromium allows it. Google
        # Chrome does NOT -- "Screencast is already active" -- and 4.31.3
        # shipped on the strength of the first alone, so every panel on
        # Chrome crashed the moment it came home. So: try it, and on the
        # refusal stop first, then and every time after.
        if not self._stop_first:
            try:
                self._start()
                return
            except Exception as err:  # noqa: BLE001 - decided just below
                if "already active" not in str(err):
                    raise
                self._stop_first = True
        try:
            self._session.send("Page.stopScreencast")
        except Exception:  # noqa: BLE001 - a closed page needs no stopping
            pass
        self._start()

    def freeze_animations(self):
        """Hold every animation on the page still.

        A dashboard with a pulsing icon or a spinner never stops changing, so
        the screencast never goes quiet and the whole pipeline runs for a
        picture nobody is watching. Measured on an animated page: 55.8 frames a
        second, against 0.2 once frozen.

        This goes through the protocol's animation domain rather than through
        CSS, because CSS cannot reach it. Home Assistant builds its cards from
        custom elements, and a rule added to the document does not cross into a
        shadow root -- measured: 60.2 frames a second with the stylesheet in
        place, which is to say no effect whatever. prefers-reduced-motion is no
        better, being only a request the page is free to ignore. The animation
        domain acts on the engine that drives them and does not care where the
        keyframes were declared.

        What it does not reach is anything that is not an animation. A card
        that draws itself on a canvas from requestAnimationFrame, a camera
        tile, a video: none of them go through that engine and none of them
        stop. Measured on one page carrying all three kinds at once -- a
        keyframe animation in a shadow root, a canvas loop and a setInterval
        rewriting text -- 57.3 frames a second before and 59.2 after, because
        the canvas alone is enough to keep the page moving. Each on its own,
        frozen: 0.2 for the animation, 59.7 for the canvas, unchanged for the
        interval. This is worth trying and worth measuring, not worth
        assuming.
        """
        self._session.send("Animation.enable")
        self._session.send("Animation.setPlaybackRate", {"playbackRate": 0})

    def pause(self):
        """Stop the browser producing frames at all."""
        if not self._running:
            return
        self._running = False
        self._latest = None
        self._forget_flight()
        try:
            self._session.send("Page.stopScreencast")
        except Exception:  # noqa: BLE001 - a closed page needs no stopping
            pass

    def resume(self):
        if self._running:
            return
        self._running = True
        self._start()

    def stop(self):
        self.pause()

    def fetch_now(self):
        """The page as it stands becomes the next frame taken.

        For a moment the loop knows the page has just changed but cannot be
        sure a frame showing it has arrived or will: a frame that came before
        is already in hand and stale, and a still page will not paint again.
        At the screencast's own quality, so it is compared like with like.
        """
        still = self.screenshot(self._quality)
        if still is not None:
            self._latest = still

    def screenshot(self, quality=0):
        """The page as it stands, without loss, or None.

        A PNG asked for once, when the page has stopped changing -- not the
        per-frame capture this class exists to avoid, which fell over under
        load. optimizeForSpeed is a newer field; a browser that refuses it is
        asked again without. With a quality, a JPEG at it instead -- the
        screencast's own format, for a change the screencast missed.
        """
        shape = ({"format": "jpeg", "quality": quality} if quality
                 else {"format": "png"})
        if self._space is not None and self._space.x != 1:
            try:
                layout = self._session.send("Page.getLayoutMetrics")
                viewport = layout.get("cssVisualViewport",
                                      layout.get("visualViewport", {}))
            except Exception:  # noqa: BLE001 - keep the moving pictures
                return None
            shape["clip"] = {"x": viewport.get("pageX", 0),
                             "y": viewport.get("pageY", 0),
                             "width": self._space.width,
                             "height": self._space.height,
                             "scale": 1 / self._space.x}
            shape["captureBeyondViewport"] = False
        for options in (dict(shape, optimizeForSpeed=True), shape):
            try:
                got = self._session.send("Page.captureScreenshot", options)
                return base64.b64decode(got["data"])
            except Exception:  # noqa: BLE001 - asked again, then given up
                continue
        return None



# The on-screen keyboard.
#
# A panel has no keys, so a page whose point is to type -- the dashboard's
# search, Assist, the search box of an ordinary web site -- is a dead end. The
# keyboard has to be drawn by the browser, because the panel shows nothing else,
# and it has to put characters into a field that may live several shadow roots
# deep inside a Home Assistant card.
#
# Four earlier attempts failed, and every one of them failed the same way: the
# keyboard was built as something the page could interact with, so it fought the
# page for focus, and the last attempt moved it into a native modal <dialog>,
# which makes everything outside it inert and broke the only two cases that
# existed.
#
# So this one is not something the page can interact with at all. The overlay is
# inert decoration: pointer-events: none, no focus, no listeners, no handlers.
# It cannot take focus away from the field because nothing ever reaches it. What
# reaches it is the sender: a contact that lands inside the keyboard's rectangle
# is never replayed as a click, it is turned into a keystroke and delivered with
# the protocol's own input domain, which puts text into whatever has focus
# without needing to find the element first. The whole shadow-root problem
# simply does not arise.
#
# The overlay goes in the top layer through the popover API rather than on a
# large z-index, because Home Assistant opens its dialogs as native modals and
# the top layer paints above every z-index there is. A manual popover is in that
# same layer without making anything inert -- which is exactly the distinction
# the fourth attempt got wrong.

# The layouts. Each row is a list of (label, width in key units, what it does);
# a row is laid out across the full width whatever its units add up to, so rows
# need not agree on a total.
_SHIFT, _BACK, _ENTER, _SPACE, _HIDE = "shift", "back", "enter", "space", "hide"
_LAYER = "layer"


def _letters(text):
    return [(c, 1.0, "char") for c in text]


KEYBOARD_LAYOUTS = {
    "qwerty": [
        _letters("1234567890"),
        _letters("qwertyuiop"),
        _letters("asdfghjkl"),
        # The erase key carries the glyph rather than a word, because a word
        # has to be in some language and this one was reported as missing
        # outright: "tu as oublie une touche celle de supprimer je le trouve
        # pas". It was there, labelled Back. The symbol needs no translating
        # and no reading.
        [("Shift", 1.5, _SHIFT)] + _letters("zxcvbnm") + [("\u232b", 1.5, _BACK)],
        [("?123", 1.5, _LAYER), ("Hide", 1.5, _HIDE)] + _letters("@-_")
        + [("", 4.0, _SPACE)] + _letters(".") + [("Enter", 2.0, _ENTER)],
    ],
    "azerty": [
        _letters("1234567890"),
        _letters("azertyuiop"),
        _letters("qsdfghjklm"),
        [("Shift", 1.5, _SHIFT)] + _letters("wxcvbn'-") + [("\u232b", 1.5, _BACK)],
        # The at sign is on the bottom row here, where qwerty carries it in
        # the same place. It was missing, and a keyboard you cannot type an
        # address into is a keyboard you cannot sign in with -- which is the
        # whole point of keeping a profile.
        [("?123", 1.5, _LAYER), ("Hide", 1.5, _HIDE)] + _letters("@éèàç")
        + [("", 3.5, _SPACE)] + _letters(".") + [("Enter", 2.0, _ENTER)],
    ],
    # The same five rows, so the band a contact is tested against never moves,
    # and every character a password is likely to want. Asked for by somebody
    # trying to sign into a Jellyfin server from a panel, which is the first
    # time anything here needed more than a search box does. The layers key
    # sits where a phone puts it, bottom left.
    "symbols": [
        _letters("1234567890"),
        _letters("!\"#$%&'()*"),
        _letters("+-=/:;,.?@"),
        [("ABC", 1.5, _LAYER)] + _letters("_[]{}<>\\")
        + [("\u232b", 1.5, _BACK)],
        [("Hide", 1.5, _HIDE)] + _letters("~|`^")
        + [("", 4.0, _SPACE)] + [("Enter", 2.0, _ENTER)],
    ],
}

# The overlay is a fixed share of the page's height whatever the panel is, so a
# key is about the same fraction of a finger everywhere: five rows at 7.5% each.
# Below this a key on a 1024x600 panel stops being reliably hittable.
KEY_MIN_H = 40
KEY_H_FRACTION = 0.075
# Drawn between the keys, not taken out of them: the seam is still hittable.
GAP = 3
# How long focus has to have been gone before the keys are taken down. Long
# enough to ride out a re-render that blurs a field for a frame, short enough
# that putting the keyboard away still feels immediate.
BLUR_GRACE_S = 0.4
# How long after a tap on the page a field taking focus still counts as the
# tap's doing. A telephone brings its keyboard up for a field somebody touched
# or that a touch led to -- a dialog animating in, an editor loading -- and not
# for one a page focused by itself on arrival. Without this the keys came up
# on pages nobody had touched: "parfois il s'affiche quand je suis sur une
# autre page web".
FOCUS_AFTER_TAP_S = 3.0

# Installed on the context rather than the page, so it survives every
# navigation -- including the one that parks the page on about:blank while the
# panel sleeps, and the one that brings it back.
# How long the corner shows itself for after a page arrives. The gesture is
# invisible otherwise: it was asked for, so the person who asked knows it, and
# nobody else in the house ever would. Long enough to be noticed while somebody
# is walking up to the panel, short enough not to become furniture.
# Five seconds was furniture: reported with a photograph of it still sitting
# over a page's heading, "il faut qu'elle s'efface rapidement". A second and a
# half is a glance -- and the corner is held, not tapped, so finding it was
# never the mark's job alone.
HOME_HINT_SECONDS = 1.5

# One arrow, one move -- on the pages that move nothing by themselves.
#
# WHY THIS EXISTS, and it is a measurement rather than a preference. A panel
# reported that up, down, left and right inside a link need several presses
# each, "compared to YouTube which is very fluid". Measured on the shipped
# browser against a media-site grid -- rows of links, no key handler of its
# own, taller than the panel:
#
#                                          presses per row
#   --enable-spatial-navigation alone            3
#   this script                                  1
#
# and sideways, where nothing has to scroll, both cost one. So the fault is
# not the gamepad, the board or the link: Chromium's own spatial navigation
# SCROLLS a row into view before it will take it, and a row that is fully
# off screen costs two presses of scrolling before the third moves anything.
# YouTube's television interface never shows it because `ytlr` moves its own
# focus and never falls through to the browser at all.
#
# The dangerous half is not the moving, it is the standing down. A page that
# navigates for itself must keep every arrow, so there are two gates and they
# answer different failures:
#
#   * `defaultPrevented` -- a page that handles an arrow nearly always
#     swallows it, because otherwise the browser scrolls underneath its own
#     navigation and the page jumps. That is not a guess: it is exactly the
#     fault this project shipped in its OWN launcher and had reported back as
#     "up cree des probleme".
#   * and for a page that moves focus WITHOUT swallowing, the focus is looked
#     at again on the next turn: if it went somewhere neither we nor the
#     browser put it, this script stands down for the life of the document.
#     That costs one press, once, and never a second.
#
# Everything else is the launcher's own rule, which is already proved in a
# browser: straight ahead beats near-and-sideways (`along + across * 3`), and
# the first arrow on a page with nothing focused chooses an end rather than
# moving. Shadow roots are walked, because a Home Assistant dashboard is
# nothing but shadow roots. A text field keeps its arrows -- those belong to
# the caret -- and where there is nothing in that direction nothing is
# swallowed, so the browser is still free to scroll the page.
SPATNAV_JS = r"""
(() => {
  if (window.__udispNav) return;
  window.__udispNav = true;
  const WAYS = {ArrowUp: [0, -1], ArrowDown: [0, 1],
                ArrowLeft: [-1, 0], ArrowRight: [1, 0]};
  const PICKABLE = 'a[href],button,input,select,textarea,[tabindex],' +
                   '[contenteditable="true"],[role="button"],[role="link"],' +
                   '[role="menuitem"],[role="option"],[role="tab"]';
  const TYPING = {INPUT: 1, TEXTAREA: 1, SELECT: 1};
  let standDown = false, mine = null;
  // Keys that got through to the listener below, and where the focus was when
  // each one set out. Per key rather than "the last one", because a remote
  // repeats: two presses in one turn would otherwise make the first look
  // stopped.
  const reached = new WeakSet(), setOut = new WeakMap();

  // What happened to an arrow, told to the sender, which says it once per
  // site and kind -- see NavNotes. From the glass, "the page moves the focus
  // itself", "the page never let the key through", "nothing to go to" and
  // "this script stood aside" are one and the same: an arrow that does
  // nothing. Never allowed to cost the key: a page that refuses the call
  // costs the line.
  function note(kind, detail) {
    try {
      if (window.__udispNavNote)
        window.__udispNavNote(kind, location.host, detail).catch(() => {});
    } catch (err) { /* the line, never the key */ }
  }
  function who(el) {
    if (!el || el === document.body) return 'nothing';
    let s = el.tagName.toLowerCase();
    if (el.id) s += '#' + el.id;
    else if (typeof el.className === 'string' && el.className.trim())
      s += '.' + el.className.trim().split(/\s+/)[0];
    const label = (el.getAttribute('aria-label') || el.textContent || '')
      .trim().replace(/\s+/g, ' ').slice(0, 40);
    return label ? s + ' "' + label + '"' : s;
  }
  // Focusable only by the page's own script: tabindex -1, which is what a
  // "roving tabindex" row looks like -- one member reachable, the rest moved
  // to by the page's own arrow handler. Counted only when nothing was found.
  function pageOnly() {
    let n = 0;
    try {
      for (const el of document.querySelectorAll(PICKABLE))
        if (el.tabIndex < 0 && el.getBoundingClientRect().width >= 4) n++;
    } catch (err) { /* a count, never a failure */ }
    return n;
  }

  function deepActive() {
    let e = document.activeElement;
    while (e && e.shadowRoot && e.shadowRoot.activeElement)
      e = e.shadowRoot.activeElement;
    return e;
  }
  function gather(root, out) {
    let all;
    try { all = root.querySelectorAll(PICKABLE); } catch (err) { return out; }
    for (const el of all) {
      if (el.disabled || el.getAttribute('aria-hidden') === 'true') continue;
      if (el.tabIndex < 0) continue;
      const r = el.getBoundingClientRect();
      if (r.width < 4 || r.height < 4) continue;
      out.push([el, r]);
    }
    for (const el of root.querySelectorAll('*'))
      if (el.shadowRoot) gather(el.shadowRoot, out);
    return out;
  }
  // The fixed or sticky element an element rides with -- a site's header,
  // a player's control bar -- or null for the page that scrolls. Asked
  // through shadow roots, since that is where a card lives on a dashboard.
  // Remembered for one press: a style lookup per ancestor per candidate is
  // the cost this has to keep small.
  function layerOf(el, seen) {
    if (seen.has(el)) return seen.get(el);
    const walked = [];
    let e = el, found = null;
    while (e && e.nodeType === 1) {
      if (seen.has(e)) { found = seen.get(e); break; }
      walked.push(e);
      const pos = getComputedStyle(e).position;
      if (pos === 'fixed' || pos === 'sticky') { found = e; break; }
      e = e.parentElement ||
          (e.getRootNode && e.getRootNode().host) || null;
    }
    for (const w of walked) seen.set(w, found);
    return found;
  }
  function onScreen(q) {
    return q.bottom > 0 && q.right > 0 &&
           q.top < innerHeight && q.left < innerWidth;
  }
  function pick(from, way) {
    const [dx, dy] = WAYS[way];
    const all = gather(document, []);
    if (!all.length) return null;
    if (!from) {
      const shown = all.filter(([el, q]) => onScreen(q));
      const pool = shown.length ? shown : all;
      pool.sort((a, b) => (a[1].top - b[1].top) || (a[1].left - b[1].left));
      return (dx > 0 || dy > 0) ? pool[0][0] : pool[pool.length - 1][0];
    }
    const r = from.getBoundingClientRect();
    const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
    // A fixed header and the page scrolling under it are two planes, and
    // measuring across them is what sent the focus back and forth on
    // Netflix: from the header, the row scrolled away above the screen is
    // "up"; from that row, once scrolled back under the header, the header
    // is "up" again -- one row per two presses, forever, with the focus
    // hidden behind the header on every other one. So the focus stays on
    // its own plane while that plane has anything in that direction, and
    // leaves a fixed one only for what is on screen and wholly past it.
    const seen = new Map();
    const home = layerOf(from, seen);
    const edge = home ? home.getBoundingClientRect() : null;
    let best = null, score = Infinity, other = null, otherScore = Infinity;
    for (const [el, q] of all) {
      if (el === from) continue;
      const qx = q.left + q.width / 2, qy = q.top + q.height / 2;
      const along = (qx - cx) * dx + (qy - cy) * dy;
      if (along <= 1) continue;
      const across = Math.abs((qx - cx) * dy) + Math.abs((qy - cy) * dx);
      const s = along + across * 3;
      if (layerOf(el, seen) === home) {
        if (s < score) { score = s; best = el; }
        continue;
      }
      if (edge) {
        if (!onScreen(q)) continue;
        const past = dy > 0 ? q.top >= edge.bottom - 1
                   : dy < 0 ? q.bottom <= edge.top + 1
                   : dx > 0 ? q.left >= edge.right - 1
                   : q.right <= edge.left + 1;
        if (!past) continue;
      }
      if (s < otherScore) { otherScore = s; other = el; }
    }
    return best || other;
  }
  // How much of the top and the bottom of the screen a fixed bar covers, so
  // a row brought into view is brought into view BELOW the header rather
  // than behind it. Only bars: something spanning most of the width and
  // under a third of the height, stuck to that edge. Found by asking what
  // is at a few points along each edge rather than by sweeping the page,
  // which on a page of ten thousand elements cost seven milliseconds a
  // press -- half of what a whole press cost before.
  function covered(seen) {
    let top = 0, bottom = 0;
    const bars = new Set();
    for (const y of [0, innerHeight - 1])
      for (const x of [innerWidth * 0.1, innerWidth * 0.5, innerWidth * 0.9])
        for (const el of document.elementsFromPoint(x, y)) {
          const bar = layerOf(el, seen);
          if (bar) bars.add(bar);
        }
    for (const el of bars) {
      const b = el.getBoundingClientRect();
      if (b.width < innerWidth / 2 || b.height >= innerHeight / 3 ||
          b.height < 4) continue;
      if (b.top <= 1 && b.bottom > top) top = b.bottom;
      if (b.bottom >= innerHeight - 1 && innerHeight - b.top > bottom)
        bottom = innerHeight - b.top;
    }
    return [top, bottom];
  }
  function reveal(el, way) {
    const seen = new Map();
    const bar = layerOf(el, seen);
    if (bar) {
      // Reaching a header from below means nothing on the page above was
      // left to take, so show the page's top -- or every further press is
      // the browser's own forty pixels of scrolling, which on Netflix was
      // most of seventy presses to get back to the top.
      const b = bar.getBoundingClientRect();
      if (way === 'ArrowUp' && b.top <= 1) window.scrollTo(0, 0);
      return;
    }
    let top = 0, bottom = 0;
    try { [top, bottom] = covered(seen); } catch (err) { /* plain reveal */ }
    const was = [el.style.scrollMarginTop, el.style.scrollMarginBottom];
    el.style.scrollMarginTop = top + 'px';
    el.style.scrollMarginBottom = bottom + 'px';
    try { el.scrollIntoView({block: 'nearest', inline: 'nearest'}); }
    catch (err) { el.scrollIntoView(false); }
    el.style.scrollMarginTop = was[0];
    el.style.scrollMarginBottom = was[1];
  }
  // First of everything, in the capture phase, only to learn whether the key
  // ever reaches the listener below. A page that stops it on the way down
  // leaves no other trace.
  window.addEventListener('keydown', (e) => {
    if (!(e.key in WAYS)) return;
    setOut.set(e, deepActive());
    setTimeout(() => {
      if (!reached.has(e))
        note('stopped', who(deepActive()));
    }, 0);
  }, true);
  window.addEventListener('keydown', (e) => {
    if (!(e.key in WAYS)) return;
    reached.add(e);
    if (e.defaultPrevented) { note('handled', who(deepActive())); return; }
    if (standDown) return;
    if (e.altKey || e.ctrlKey || e.metaKey) return;
    const was = deepActive();
    // The page already moved the focus for THIS key, on the way down, without
    // swallowing it. Moving again from where it put it would be two moves
    // for one press -- a row skipped on every arrow -- so the page's move is
    // the move.
    if (setOut.has(e) && setOut.get(e) !== was) {
      note('handled', who(was));
      return;
    }
    if (was && (TYPING[was.tagName] || was.isContentEditable)) return;
    const next = pick(was && was !== document.body ? was : null, e.key);
    if (next) {
      next.focus({preventScroll: true});
      reveal(next, e.key);
      mine = next;
      e.preventDefault();
      note('moved', who(next));
    } else {
      const hidden = pageOnly();
      note('none', e.key.slice(5).toLowerCase() + ' from ' + who(was) +
           (hidden ? '; ' + hidden + ' element(s) here can only be focused ' +
                     'by the page itself (tabindex -1)' : ''));
    }
    // Asked afterwards rather than decided here: a page may move the focus
    // without saying so, and one turn of the event loop is what it takes to
    // find out. Whatever it did wins, and this stands aside for good.
    setTimeout(() => {
      const now = deepActive();
      if (now !== was && now !== mine && now !== null) {
        standDown = true;
        note('stood', who(now) + ' (this script had chosen ' + who(mine) + ')');
      }
    }, 0);
  }, false);
})();
"""

class NavNotes:
    """Say, once per site and kind, what became of an arrow key.

    WHY THIS EXISTS. Arrows worked on YouTube's television interface and on
    Jellyfin in its TV layout, and did nothing on Netflix -- and from the
    glass every cause of that is the same arrow doing nothing. The page may
    move the focus itself, stop the key before SPATNAV_JS sees it, offer
    nothing in that direction, or move the focus after this script did and
    so make it stand aside. Each needs a different fix, and none of them can
    be reached from here, so the page has to say which it is.

    Once per (site, kind), because a key held on a remote repeats and a page
    that swallows one arrow swallows all of them; and capped, because a log
    is for reading.
    """

    MAX = 40
    WORDS = {
        "handled": "the page moves the focus itself (it took the key); "
                   "focus is on {}",
        "stopped": "the page stopped the key before the arrow fallback saw "
                   "it; focus is on {}",
        "moved": "the arrow fallback moves the focus (first to {})",
        "none": "nothing to move to: {}",
        "stood": "the page moved the focus to {} right after the arrow "
                 "fallback did, so the fallback stands aside on this page "
                 "until it reloads",
    }

    def __init__(self):
        self.seen = set()

    def __call__(self, kind, host, detail):
        key = (host, kind)
        if key in self.seen or len(self.seen) >= self.MAX:
            return
        self.seen.add(key)
        words = self.WORDS.get(kind, kind + ": {}")
        print(f"Arrows on {host or 'this page'}: "
              f"{words.format(str(detail)[:160])}", flush=True)


# Android's press: a circle that grows from the finger inside the button it
# landed on, shown the moment the finger lands and faded when it lifts.
#
# WHY THIS EXISTS. Reported as "toutes les touches de portall ... il ne
# dispose pas d'effet, est-ce normal". It was, for a reason that is the
# sender's: a finger is replayed into the page only once it has LIFTED,
# because until then nobody knows whether it is a tap or a scroll -- so the
# page is told nothing while the finger is down, which is exactly when a
# telephone shows the press. And a tile's link then opens at once. The
# sender does know, from the first report, so it tells Portall's own pages
# where the finger landed (__portallTouch.down) and they draw the ripple;
# a drag cancels it, a lift lets it finish and fade.
#
# Only on Portall's own pages -- the launcher with its Reglages, the Files
# page, the bookmarks (--press-ripple, which the add-on gives a panel whose
# home is its launcher). A site has its own pressed look and Home Assistant
# its own ripple; drawing a second one over theirs would be the
# unasked-for change this project keeps paying for. Decoration in the
# keyboard's sense: pointer-events none, no listener, nothing focused, and a
# page that refuses it costs the ripple and never the tap.
TOUCH_FX_JS = r"""
(() => {
  const OWN = __OWN__;
  if (!OWN.includes(location.origin) || window.__portallTouch) return;
  const PICK = 'a[href], button, [role="button"], [role="tab"], ' +
    '[role="option"], [role="switch"], [role="spinbutton"], ' +
    '[role="menuitem"], summary, label, .tile';
  let dressed = false;
  let live = null;
  function dress() {
    if (dressed) return;
    dressed = true;
    const css = `
      .__portall_rip { position: absolute; inset: 0; overflow: hidden;
        border-radius: inherit; pointer-events: none; z-index: 2147483000;
        margin: 0; padding: 0; border: 0; }
      .__portall_rip > i { position: absolute; display: block;
        border-radius: 50%; background: currentColor; opacity: .24;
        transform: scale(0); pointer-events: none;
        transition: transform 280ms cubic-bezier(.2,0,0,1),
                    opacity 200ms linear; }
      .__portall_rip > i.on { transform: scale(1); }
      .__portall_rip > i.off { opacity: 0; }
      @media (prefers-reduced-motion: reduce) {
        .__portall_rip > i { transition: opacity 120ms linear; } }`;
    try {
      const sheet = new CSSStyleSheet();
      sheet.replaceSync(css);
      document.adoptedStyleSheets = [...document.adoptedStyleSheets, sheet];
    } catch (err) {
      const style = document.createElement('style');
      style.textContent = css;
      document.documentElement.appendChild(style);
    }
  }
  function target(x, y) {
    let e = document.elementFromPoint(x, y);
    while (e && e.shadowRoot) {
      const inner = e.shadowRoot.elementFromPoint(x, y);
      if (!inner || inner === e) break;
      e = inner;
    }
    return e && e.closest ? e.closest(PICK) : null;
  }
  function end(now) {
    const r = live;
    live = null;
    if (!r) return;
    // Android lets the circle finish growing before it fades.
    const wait = now ? 0 : Math.max(0, 220 - (performance.now() - r.at));
    setTimeout(() => {
      r.dot.classList.add('off');
      setTimeout(() => {
        r.box.remove();
        if (r.restore !== null) r.el.style.position = r.restore;
      }, 230);
    }, wait);
  }
  window.__portallTouch = {
    down(x, y) {
      end(true);
      const el = target(x, y);
      if (!el) return false;
      dress();
      const rect = el.getBoundingClientRect();
      const radius = Math.hypot(Math.max(x - rect.left, rect.right - x),
                                Math.max(y - rect.top, rect.bottom - y));
      const box = document.createElement('span');
      box.className = '__portall_rip';
      const dot = document.createElement('i');
      dot.style.width = dot.style.height = (radius * 2) + 'px';
      dot.style.left = (x - rect.left - radius) + 'px';
      dot.style.top = (y - rect.top - radius) + 'px';
      // The circle is placed inside the button; a button that is not
      // positioned is made so for as long as the circle is there.
      let restore = null;
      if (getComputedStyle(el).position === 'static') {
        restore = el.style.position;
        el.style.position = 'relative';
      }
      box.appendChild(dot);
      el.appendChild(box);
      dot.getBoundingClientRect();
      dot.classList.add('on');
      live = {el, box, dot, restore, at: performance.now()};
      return true;
    },
    up() { end(false); },
    cancel() { end(true); },
  };
  // A tap that opens a link: the page is leaving, so the circle goes at once
  // rather than fading -- every frame it would paint is one the new page's
  // first picture would wait behind.
  function leave() {
    const r = live;
    live = null;
    if (r) { r.box.remove(); if (r.restore !== null) r.el.style.position = r.restore; }
    document.querySelectorAll('.__portall_rip').forEach(e => e.remove());
  }
  addEventListener('beforeunload', leave, true);
  addEventListener('pagehide', leave, true);
})();
"""


def touch_fx_js(origins):
    """TOUCH_FX_JS for these origins, which are Portall's own pages."""
    return TOUCH_FX_JS.replace("__OWN__", json.dumps(sorted(origins)))


HOME_HINT_JS = r"""
(() => {
  const ID = '__portall_home';
  // The same rules as the keyboard, for the same reasons, and this is the one
  // place they are worth restating: the mark is decoration and nothing else.
  // pointer-events: none, no listeners, no focus. A contact in the corner is
  // decided by arithmetic in the sender before the page is told anything, so
  // the mark must never be in a position to take a tap that was meant for what
  // is underneath it -- which on Home Assistant is the menu button.
  window.__portallHome = {
    dress(css) {
      // Through the CSSOM, because a page's style-src can forbid a <style>
      // element and cannot forbid this.
      try {
        if (!this.sheet) {
          this.sheet = new CSSStyleSheet();
          document.adoptedStyleSheets = [...document.adoptedStyleSheets, this.sheet];
        }
        this.sheet.replaceSync(css);
        return;
      } catch (err) { /* the element below */ }
      let s = document.getElementById(ID + '_css');
      if (!s) {
        s = document.createElement('style');
        s.id = ID + '_css';
        document.documentElement.appendChild(s);
      }
      s.textContent = css;
    },
    // Two marks, the corner's and the right edge's; the stylesheet hides the
    // one a panel does not use.
    show(css, fraction, edge) {
      this.dress(css);
      let layered = true;
      for (const [id, fill] of [[ID, fraction], [ID + '_edge', edge]]) {
        let d = document.getElementById(id);
        if (!d) {
          d = document.createElement('div');
          d.id = id;
          d.setAttribute('popover', 'manual');
          document.documentElement.appendChild(d);
        }
        d.style.removeProperty('display');
        // The fill is a variable rather than a class, so the sender owns the
        // number and the page only draws it.
        d.style.setProperty('--fill', String(fill));
        try {
          // Re-entered on every change: the top layer stacks in entry order,
          // so a dialog opened after this one would otherwise paint over it.
          if (d.matches(':popover-open')) d.hidePopover();
          d.showPopover();
        } catch (err) { layered = false; /* the z-index below, then */ }
      }
      return layered;
    },
    hide() {
      for (const id of [ID, ID + '_edge']) {
        const d = document.getElementById(id);
        if (d) {
          try { if (d.matches(':popover-open')) d.hidePopover(); } catch (err) {}
          d.style.setProperty('display', 'none');
        }
      }
    },
  };
})();
"""


class HomeHint:
    """The mark in the corner that says the way home is there.

    It draws exactly the rectangle the sender tests, from the same fraction, so
    what somebody presses and what they see cannot drift apart -- the rule the
    keyboard's geometry already lives under.

    Three states and no animation: shown faintly when a page arrives, filling
    while a finger is held in the corner, gone otherwise. No animation because
    a corner that pulses is a corner that repaints, and a repaint is a
    rectangle on the wire for as long as the panel is awake.
    """

    def __init__(self, page, page_w, page_h, fraction=HOME_CORNER_FRACTION,
                 space=None, gesture="corner"):
        self._page = page
        self._space = space
        # Which marks: the corner's, an edge's, or both (HOME_GESTURES).
        self._at = None
        self.set_gesture(gesture)
        self._scale_at = ((space.x, space.y) if space is not None else (1, 1))
        # The same fraction the sender tests, handed in rather than read from
        # the constant: a panel may ask for a larger corner, and the mark and
        # the hit test must move together or the mark becomes a promise the
        # gesture does not keep.
        self._w = max(1.0, page_w * fraction)
        self._h = max(1.0, page_h * fraction)
        # What the page was last told, so a hold costs ten round trips rather
        # than one per turn of the loop (set above, before set_gesture).
        self.broken = False
        self._warned = False
        # Set by the page itself each time a new document arrives in it, so
        # the mark is shown on every page somebody lands on and not only on
        # the first one. It was shown at start and on coming home and nowhere
        # else -- so inside a link, which is the one place the way out is
        # needed, it had faded on the launcher five seconds after boot and
        # never came back. Reported as the white corner being "invisible
        # until a reboot". DOMContentLoaded rather than every navigation: a
        # new DOCUMENT is what has no mark drawn, while a dashboard changing
        # view inside one page keeps it and should not flash it again.
        self._arrived = False
        try:
            page.on("domcontentloaded", self._on_arrival)
        except Exception:  # noqa: BLE001 - an accessory, never the picture
            pass

    def _on_arrival(self, _page=None):
        self._arrived = True

    def set_gesture(self, gesture):
        """Draw the marks for this way home from now on."""
        self._corner, self._side = gesture_parts(gesture)
        self._at = None

    def take_arrival(self):
        """Whether a new document arrived since last asked; forgets it if so."""
        if not self._arrived:
            return False
        self._arrived = False
        self.forget()
        return True

    def _css(self):
        # The wedge is anchored in the corner and drawn no larger than the
        # rectangle that is actually tested, so it is never a promise the
        # gesture does not keep.
        size = round(min(self._w, self._h))
        sx = self._space.x if self._space is not None else 1
        sy = self._space.y if self._space is not None else 1
        # The edge's pill lies along its edge, half way: an upright one on the
        # left or the right, a flat one at the top or the bottom -- where the
        # bottom one is the bar a tablet shows for the same swipe.
        side = self._side
        if side in ("left", "right"):
            pill = (f"top: 50%; {side}: {3 * sx:.1f}px; "
                    f"transform: translateY(-50%); width: {6 * sx:.1f}px; "
                    f"height: 18vh; border-radius: {3 * sx:.1f}px;")
        else:
            pill = (f"left: 50%; {side or 'bottom'}: {3 * sy:.1f}px; "
                    f"transform: translateX(-50%); width: 18vw; "
                    f"height: {6 * sy:.1f}px; border-radius: {3 * sy:.1f}px;")
        width = size * (self._space.x if self._space is not None else 1)
        height = size * (self._space.y if self._space is not None else 1)
        return f"""
        #__portall_home {{
          position: fixed; top: 0; left: 0; margin: 0; padding: 0; border: 0;
          width: {width:.1f}px; height: {height:.1f}px;
          pointer-events: none;
          background: transparent;
          overflow: visible; z-index: 2147483646;
          border-bottom-right-radius: 100%;
          /* Two layers: the quarter that fills as the finger is held, over a
             faint quarter that says where to press. Both are conic gradients
             from the corner itself, so the fill sweeps round the way a
             progress ring does. */
          /* From .25turn, which is three o'clock. A conic gradient centred on
             the top-left corner only has one visible quadrant -- the one
             between three o'clock and six -- and starting the sweep anywhere
             else puts the whole of it off the screen. The first version
             started at .5turn and drew a mark that existed, was open, was 84
             pixels square and painted absolutely nothing. */
          background-image:
            conic-gradient(from .25turn at 0 0,
              rgba(255,255,255,.85) 0turn,
              rgba(255,255,255,.85) calc(var(--fill, 0) * .25turn),
              transparent calc(var(--fill, 0) * .25turn)),
            conic-gradient(from .25turn at 0 0,
              rgba(255,255,255,.16) 0turn,
              rgba(255,255,255,.16) .25turn,
              transparent .25turn);
          /* Against a white page as well as a dark one. */
          filter: drop-shadow(0 0 2px rgba(0,0,0,.55));
        }}
        #__portall_home::backdrop {{ background: transparent; }}
        {"" if self._corner else "#__portall_home { display: none !important; }"}
        /* The edge's: a short pill against the edge, half way along it,
           brightening as a finger swipes in from it. `inset` before the
           sides, because a popover's own sheet sets all four to 0 and a
           left of 0 beside a right would win. */
        #__portall_home_edge {{
          position: fixed; inset: auto; {pill}
          margin: 0; padding: 0; border: 0;
          pointer-events: none; overflow: visible; z-index: 2147483646;
          background: rgba(255,255,255,calc(.30 + var(--fill, 0) * .55));
          filter: drop-shadow(0 0 2px rgba(0,0,0,.55));
          {"" if side else "display: none !important;"}
        }}
        #__portall_home_edge::backdrop {{ background: transparent; }}
        """

    def set(self, fraction, edge=0.0):
        """Draw the corner filled this far, or take it away with None; `edge`
        is how far a swipe in from the right edge has got."""
        if self.broken:
            return
        # Rounded, because the eye cannot see a fiftieth of a quarter circle
        # and every change is a round trip into the browser and a rectangle on
        # the wire.
        step = (None if fraction is None else
                (round(min(1.0, max(0.0, fraction)), 1),
                 round(min(1.0, max(0.0, edge or 0.0)), 1)))
        scale = ((self._space.x, self._space.y)
                 if self._space is not None else (1, 1))
        if step == self._at and scale == self._scale_at:
            return
        self._at = step
        self._scale_at = scale
        try:
            if step is None:
                self._page.evaluate("window.__portallHome.hide()")
                return
            layered = self._page.evaluate(
                "a => window.__portallHome.show(a[0], a[1], a[2])",
                [self._css(), step[0], step[1]]
            )
        except Exception as err:  # noqa: BLE001 - an accessory, never the picture
            # The same rule the keyboard lives under, learnt the same expensive
            # way: a page that will not have an overlay drawn must cost the
            # overlay and nothing else.
            self.broken = True
            print(f"Home: this page will not have the corner mark drawn "
                  f"({err}). The gesture still works.")
            return
        if not layered and not self._warned:
            self._warned = True
            print("Home: the corner mark is drawn in the page rather than in "
                  "the top layer, so a modal dialog can cover it. The gesture "
                  "is unaffected.")

    def forget(self):
        """After a navigation there is a new document and nothing is drawn."""
        self._at = None


# The buttons of the bar, in the order drawn. The star opens the profile's
# Chrome bookmarks (see Bookmarks).
NAV_BUTTONS = ("back", "reload", "home", "bookmarks")

# Back, reload and home on the glass, for the pages a link opens.
#
# WHY THIS EXISTS. A panel has no browser bar. Asked three times, the last
# with a Google link on screen: in a browser there is a way back, a reload
# and a home, and on the panel there was none -- only the corner gesture,
# which nobody finds without being told and which only ever goes home.
#
# It is a STRIP of its own, the way a browser's toolbar is, not something
# drawn over the page. 4.34 drew it over the top of the page for a few
# seconds after each page and each touch, and that is exactly where a search
# box is: a tap on Google's field pressed Reload instead, so the keyboard
# never came up -- reported as the keyboard and the bar "ont du mal a
# cohabiter", and reproduced by tools/checkkeyboard.py. Inside a link the
# browser's viewport is made shorter by the strip's height and the sender
# draws the strip itself above the page's picture, so the two never overlap
# and nothing about the bar is in the page at all: no script, no element, no
# stylesheet for a site to refuse. A contact in the strip is decided by
# arithmetic here and the page is never told.


class NavBar:
    """Back, reload and home, in a strip of their own above a link's page.

    The sender owns the geometry: the same numbers place each button and
    decide which one a contact hit, so what is drawn and what is pressed
    cannot drift -- the keyboard's rule. Buttons are hit whole, the strip's
    full height, so a finger on a seam still presses something.
    """

    def __init__(self, page_w, page_h):
        self.width = page_w
        # A browser's toolbar is about 7% of a telephone's height; this is
        # in the same place, with a floor a finger can hit.
        self.height = int(round(max(40.0, min(60.0, 0.08 * min(page_w,
                                                                page_h)))))
        side = self.height
        self.buttons = []
        for i, name in enumerate(NAV_BUTTONS):
            self.buttons.append({"name": name, "x": i * side * 1.25,
                                 "y": 0, "w": side * 1.25, "h": side})
        # Shown or not: the loop decides, and the viewport follows.
        self.shown = False
        self.lit = None
        self.host = ""
        # A few words shown in place of the address for a while -- a file
        # that is downloading, or has been kept.
        self.message = ""
        self.message_until = 0.0
        self._drawn = None
        self._image = None
        try:
            from PIL import ImageFont
            self._font = ImageFont.load_default(size=int(side * 0.38))
        except Exception:  # noqa: BLE001 - the address is a nicety
            self._font = None

    def hit(self, x, y):
        """The button under a point of the strip, or None."""
        if not self.shown or y >= self.height:
            return None
        for button in self.buttons:
            if button["x"] <= x < button["x"] + button["w"]:
                return button["name"]
        return None

    def press(self, name):
        """Draw one button as held down, or none."""
        self.lit = name

    def say(self, text, seconds):
        """Show a few words in place of the address for a while."""
        self.message = text
        self.message_until = time.monotonic() + seconds

    def look(self):
        """What the strip shows: a change of it is a picture to send."""
        if self.message and time.monotonic() < self.message_until:
            return (self.lit, self.message, True)
        return (self.lit, self.host, False)

    def picture(self):
        """The strip, as a picture the width of the page."""
        if self._drawn == self.look() and self._image is not None:
            return self._image
        from PIL import Image, ImageDraw
        side = self.height
        image = Image.new("RGB", (self.width, side), (24, 27, 34))
        draw = ImageDraw.Draw(image)
        ink = (236, 238, 242)
        for button in self.buttons:
            cx = button["x"] + button["w"] / 2.0
            cy = side / 2.0
            r = side * 0.36
            lit = button["name"] == self.lit
            draw.ellipse((cx - r, cy - r, cx + r, cy + r),
                         fill=(150, 156, 168) if lit else (44, 48, 58))
            colour = (20, 22, 28) if lit else ink
            # Drawn as shapes rather than as characters, so they look the
            # same whatever fonts the machine running this has.
            s = side * 0.17
            w = max(2, int(round(side * 0.07)))
            if button["name"] == "back":
                draw.line((cx - s, cy, cx + s, cy), fill=colour, width=w)
                draw.line((cx - s, cy, cx - s * 0.2, cy - s * 0.8),
                          fill=colour, width=w)
                draw.line((cx - s, cy, cx - s * 0.2, cy + s * 0.8),
                          fill=colour, width=w)
            elif button["name"] == "reload":
                draw.arc((cx - s, cy - s, cx + s, cy + s), 40, 330,
                         fill=colour, width=w)
                tip = (cx + s * 0.77, cy - s * 0.64)
                draw.polygon((tip, (tip[0] - s * 0.55, tip[1] - s * 0.15),
                              (tip[0] + s * 0.05, tip[1] + s * 0.55)),
                             fill=colour)
            elif button["name"] == "bookmarks":
                import math
                points = []
                for k in range(10):
                    radius = s * (1.15 if k % 2 == 0 else 0.48)
                    angle = math.pi * (k / 5.0 - 0.5)
                    points.append((cx + radius * math.cos(angle),
                                   cy + s * 0.08 + radius * math.sin(angle)))
                draw.polygon(points, fill=colour)
            else:
                draw.polygon(((cx, cy - s * 1.05), (cx - s * 1.05, cy),
                              (cx + s * 1.05, cy)), fill=colour)
                draw.rectangle((cx - s * 0.7, cy, cx + s * 0.7, cy + s),
                               fill=colour)
        _, text, said = self.look()
        if self._font is not None and text:
            left = self.buttons[-1]["x"] + self.buttons[-1]["w"] + side * 0.3
            room = self.width - left - side * 0.3
            try:
                while text and self._font.getlength(text) > room:
                    text = text[:-2] + "\u2026"
                draw.text((left, side / 2.0), text,
                          fill=(236, 238, 242) if said else (170, 176, 188),
                          font=self._font, anchor="lm")
            except Exception:  # noqa: BLE001 - the address is a nicety
                pass
        self._drawn, self._image = self.look(), image
        return image


# Whether an element takes text: an input that is not a button, a textarea,
# something contenteditable, or -- for a field this cannot see into, behind a
# closed shadow root -- a host that says it is a text box or has one in it.
# ONE definition, spliced into both the keyboard's script and dictation's.
TYPABLE_JS = r"""function (a) {
  if (!a) return false;
  const tag = a.tagName;
  if (a.isContentEditable || tag === 'TEXTAREA') return true;
  if (tag === 'INPUT') {
    const type = (a.getAttribute('type') || 'text').toLowerCase();
    return ['button', 'checkbox', 'radio', 'submit', 'reset', 'range',
            'color', 'file', 'image', 'hidden'].indexOf(type) === -1;
  }
  const role = (a.getAttribute('role') || '').toLowerCase();
  if (['textbox', 'searchbox', 'combobox'].indexOf(role) !== -1) return true;
  if (tag.indexOf('-') !== -1) {
    const inner = 'input:not([type=button]):not([type=checkbox]),'
                + 'textarea,[contenteditable=""],[contenteditable=true]';
    return !!(a.querySelector && a.querySelector(inner))
        || !!(a.shadowRoot && a.shadowRoot.querySelector(inner));
  }
  return false;
}"""

KEYBOARD_INIT_JS = r"""
(() => {
  const ID = '__udisp_kb';
  function box() {
    let d = document.getElementById(ID);
    if (!d) {
      d = document.createElement('div');
      d.id = ID;
      // Manual, so nothing the page does dismisses it and nothing outside it
      // becomes inert. This is the whole reason it is a popover and not a div
      // on a large z-index: Home Assistant's dialogs are native modals, and
      // the top layer paints above any z-index whatever.
      d.setAttribute('popover', 'manual');
      document.documentElement.appendChild(d);
    }
    return d;
  }
  // Focus was only ever looked at after a tap, on the reasoning that a tap is
  // the only thing that can move it. True, but not the whole story: what a tap
  // starts can finish much later -- a dialog that animates in, an editor that
  // takes focus once its document has loaded -- and a look taken 450 ms after
  // the finger lifted misses all of it. So the page says so instead. The
  // binding is installed on the context, which means it exists in every frame,
  // including the iframe a Home Assistant ingress add-on lives in.
  const tell = () => {
    if (window.__udispFocusChanged) {
      try { window.__udispFocusChanged(); } catch (err) { /* not installed */ }
    }
  };
  addEventListener('focusin', tell, true);
  // focusout runs before the new focus lands, so ask again once it has.
  addEventListener('focusout', () => setTimeout(tell, 0), true);

  window.__udispKb = {
    // The stylesheet goes in through the CSSOM rather than as a <style>
    // element, because a page's style-src can forbid the element and cannot
    // forbid this. Falls back to the element where constructable sheets are
    // not available.
    dress(css) {
      try {
        if (!this.sheet) {
          this.sheet = new CSSStyleSheet();
          document.adoptedStyleSheets = [...document.adoptedStyleSheets, this.sheet];
        }
        this.sheet.replaceSync(css);
        return;
      } catch (err) { /* the element below */ }
      let s = document.getElementById(ID + '_css');
      if (!s) {
        s = document.createElement('style');
        s.id = ID + '_css';
        document.documentElement.appendChild(s);
      }
      s.textContent = css;
    },
    show(css, keys) {
      const d = box();
      this.dress(css);
      // Built out of the DOM, never out of an HTML string. YouTube -- and
      // Google, and GitHub, and a good many others -- require Trusted Types,
      // and there `d.innerHTML = ...` throws outright: it took the whole
      // sender down every thirteen seconds, restarting for ever. Nothing
      // below can be refused by any policy.
      d.replaceChildren();
      for (const k of keys) {
        const e = document.createElement('div');
        e.className = 'k' + (k.w ? ' f' : '') + (k.s ? ' s' : '');
        e.setAttribute('data-i', k.i);
        e.style.cssText = k.s;
        e.textContent = k.t;
        d.appendChild(e);
      }
      // Whatever hide() left behind. It sets display:none INLINE, and an
      // inline style beats any selector in the sheet -- so failing to clear
      // it here was a keyboard that could never be seen again for the rest of
      // the page's life, however many times it was asked to show. Reported
      // from a panel as having to restart the add-on, which is the only thing
      // that ever gave it a new document.
      d.style.removeProperty('display');
      let layered = false;
      try {
        // Shown again even when it is already showing, because the top layer
        // stacks in the order things entered it: a dialog opened after the
        // keyboard would otherwise paint over the keys and its backdrop would
        // grey them. Leaving and re-entering puts it back on top. It costs
        // nothing visible -- both happen in one task, so no frame is painted
        // in between.
        if (d.matches(':popover-open')) d.hidePopover();
        d.showPopover();
        layered = true;
      } catch (err) {
        // The popover was refused this once. The attribute stays: refusing it
        // once is no reason never to try again, and taking it away was how a
        // single failure turned into a keyboard that could never reach the top
        // layer for the rest of the page's life. The style rule below carries
        // both a display and the largest z-index there is, so what is left is
        // an ordinary fixed element above everything except the top layer --
        // wrong only against a modal dialog, instead of invisible against the
        // whole of Home Assistant.
      }
      // And the one thing a z-index still cannot beat is a modal dialog's
      // backdrop, which is in the top layer with the dialog. Measured on a
      // dialog dimming at 60%: the keys came through at 40% of their colour,
      // which on a dark dashboard is indistinguishable from not being drawn
      // at all. So in this mode the page loses its dim behind a dialog while
      // the keyboard is up, which is a great deal better than losing the
      // keyboard. Only in this mode: one that reached the top layer is above
      // the backdrop already, and the page keeps its dim.
      document.documentElement.classList.toggle('__udisp_kb_flat', !layered);
      return layered;
    },
    hide() {
      const d = document.getElementById(ID);
      if (!d) return;
      try {
        if (d.matches(':popover-open')) d.hidePopover();
      } catch (err) { /* falls through to the style below */ }
      d.style.display = 'none';
      d.replaceChildren();
    },
    highlight(index) {
      const d = document.getElementById(ID);
      if (!d) return;
      for (const k of d.querySelectorAll('.on')) k.classList.remove('on');
      if (index >= 0) {
        const k = d.querySelector('[data-i="' + index + '"]');
        if (k) k.classList.add('on');
      }
    },
    probe() {
      const d = document.getElementById(ID);
      if (!d) return {missing: true};
      const r = d.getBoundingClientRect();
      const s = getComputedStyle(d);
      let open = null;
      try { open = d.matches(':popover-open'); } catch (err) { open = 'unsupported'; }
      return {
        open: open,
        rect: [Math.round(r.x), Math.round(r.y),
               Math.round(r.width), Math.round(r.height)],
        display: s.display, visibility: s.visibility, opacity: s.opacity,
        z: s.zIndex, parent: d.parentElement ? d.parentElement.tagName : null,
        dialogs: document.querySelectorAll('dialog[open]').length,
        view: [innerWidth, innerHeight],
      };
    },
    // What has focus, and the road taken to it. The road is the useful half
    // when the answer is no: "nothing is waiting for text" says nothing about
    // why, and the only way to find out what a panel actually tapped is to be
    // told what it landed on. Measured on a real dashboard's search field, the
    // road is seven elements long and every step of it is a shadow root:
    // HOME-ASSISTANT > HOME-ASSISTANT-MAIN > HA-CONFIG-ENTITIES >
    // HASS-TABS-SUBPAGE-DATA-TABLE > SEARCH-INPUT > HA-TEXTFIELD > INPUT.
    focus() {
      const road = [];
      let a = document.activeElement;
      while (a) {
        road.push(a.tagName + (a.id ? '#' + a.id : ''));
        if (a.shadowRoot) {
          if (a.shadowRoot.activeElement) { a = a.shadowRoot.activeElement; continue; }
          break;
        }
        // A custom element with nothing visible inside it may be holding a
        // closed shadow root. Say so rather than reporting a bare tag name.
        if (a.tagName.indexOf('-') !== -1) road.push('(shadow root ferme?)');
        break;
      }
      const yes = (__TYPABLE__)(a);
      return {yes: yes, road: road.join(' > ') || '(rien)'};
    },
    typable() {
      return window.__udispKb.focus().yes;
    },
  };
})();
""".replace("__TYPABLE__", TYPABLE_JS)


# Dictation: what somebody said to the voice assistant, typed into the page.
#
# A panel has no keyboard to hand, and the on-screen one is slow for anything
# longer than a word. "Écris recette de crêpes" or "cherche Les Simpson" goes
# through Home Assistant's own speech-to-text and arrives here as text; it is
# typed into whatever is waiting for text, in whichever frame holds it. With
# nothing focused, the page's own search field is found and used, which is
# what "cherche" on a page nobody has touched yet means. Evaluated in each
# frame with want=false to ask only whether that frame holds a field, and in
# the top frame with want=true to look for one.
DICTATE_JS = r"""
(want) => {
  const typable = (__TYPABLE__);
  let a = document.activeElement;
  while (a && a.shadowRoot && a.shadowRoot.activeElement)
    a = a.shadowRoot.activeElement;
  if (typable(a)) return 'focused';
  if (!want) return '';
  const SEARCH = 'input[type=search],[role=searchbox],input[name=q],'
    + 'input[name=search],input[name=search_query],input[aria-label*=earch i],'
    + 'input[placeholder*=earch i],input[placeholder*=echerch i]';
  const found = [];
  (function walk(root) {
    root.querySelectorAll(SEARCH).forEach((e) => found.push(e));
    root.querySelectorAll('*').forEach((e) => { if (e.shadowRoot) walk(e.shadowRoot); });
  })(document);
  for (const e of found) {
    const r = e.getBoundingClientRect();
    if (r.width > 0 && r.height > 0 && typable(e)) {
      e.focus();
      return e.getAttribute('aria-label') || e.getAttribute('placeholder')
        || e.getAttribute('name') || e.tagName.toLowerCase();
    }
  }
  return '';
}
""".replace("__TYPABLE__", TYPABLE_JS)


def dictate(page, text, submit):
    """Type what was said into the field waiting for it; a line for the log.

    `submit` is a search: what the field held is replaced and Enter follows.
    The words themselves are never printed -- somebody may dictate a password
    -- only how many characters went in and where.
    """
    where = None
    for frame in page.frames:
        try:
            if frame.evaluate(DICTATE_JS, False) == "focused":
                where = "the field that has focus"
                break
        except Exception:  # noqa: BLE001 - a frame going away is no field
            continue
    if where is None:
        try:
            found = page.main_frame.evaluate(DICTATE_JS, True)
        except Exception:  # noqa: BLE001 - nor is a page that refuses
            found = ""
        if not found:
            return ("Voice: nothing on this page is waiting for text -- tap "
                    "the field first, then say it again")
        where = f"the page's search field ({found[:40]})"
    keyboard = _Safe(page.keyboard)
    if submit:
        keyboard.press("Control+A")
    keyboard.type(text)
    if submit:
        keyboard.press("Enter")
    return (f"Voice: {'searched for' if submit else 'typed'} {len(text)} "
            f"character(s) in {where}")


class _Safe:
    """Swallows what a keystroke may throw.

    A page that closes, navigates or refuses mid-press must cost that
    keystroke and not the panel's picture.
    """

    def __init__(self, wrapped):
        self._wrapped = wrapped

    def __getattr__(self, name):
        method = getattr(self._wrapped, name)

        def call(*args, **kwargs):
            try:
                return method(*args, **kwargs)
            except Exception as err:  # noqa: BLE001 - one lost keystroke
                print(f"Keyboard: the page would not take that key ({err})")

        return call


class Keyboard:
    """Draws the keys, and turns a contact inside them into a keystroke.

    The geometry is computed here and the same numbers are used twice: once to
    position each key absolutely in the overlay, and once to decide which key a
    contact landed on. There is no second source of truth to drift from the
    first, which is what makes hit testing arithmetic rather than a round trip
    to the page.
    """

    def __init__(self, page, page_w, page_h, layout, space=None):
        self._space = space
        self._page = page
        self._letters = KEYBOARD_LAYOUTS[layout]
        self._symbols = False
        self._shift = False
        self._pending = []
        # Said once per page, the first time the keyboard goes up.
        self._reported = False
        self._warned = False
        # When focus was first seen to have left, plus what the last look
        # found and how many have been taken, so the log traces focus moving
        # instead of repeating itself.
        self._blur_at = None
        self._roads = set()
        self._looks = 0
        self._said = 0
        # Hide was pressed while the field kept its focus, so the keys are to
        # stay down until they are asked for again.
        self.dismissed = False
        # When the page was last tapped, and whether a new document arrived
        # since the loop last looked: a page that navigates by itself takes
        # the keys with it, and nothing else would tell this so.
        self._tapped_at = None
        self._arrived = False
        self._unasked = False
        if page is not None:
            try:
                page.on("domcontentloaded", self._on_arrival)
            except Exception:  # noqa: BLE001 - an accessory, never the picture
                pass
        # Set when a page refuses to have it drawn at all. Cleared by the next
        # page, since the refusal belongs to the document and not to the panel.
        self.broken = False
        self.visible = False
        self._key_h = max(KEY_MIN_H, round(page_h * KEY_H_FRACTION))
        # Both layers are five rows, deliberately: the band a contact is
        # tested against must not move when the layer does, or a finger on its
        # way to a key would land on the page instead.
        self.height = self._key_h * len(self._letters)
        self.top = page_h - self.height
        self.width = page_w
        self._lay()

    def set_view(self, page_h):
        """The page is now this tall -- the bar's strip took the rest."""
        self.top = page_h - self.height
        self._lay()

    def _lay(self):
        """Position every key of the layer now showing."""
        rows = KEYBOARD_LAYOUTS["symbols"] if self._symbols else self._letters
        self.keys = []
        for row, entries in enumerate(rows):
            units = sum(u for _, u, _ in entries) or 1.0
            x = 0.0
            for label, u, action in entries:
                w = self.width * u / units
                self.keys.append({
                    "i": len(self.keys),
                    "x": x,
                    "y": self.top + row * self._key_h,
                    "w": w,
                    "h": self._key_h,
                    "label": label,
                    "action": action,
                })
                x += w

    def contains(self, x, y):
        return self.visible and y >= self.top

    def hit(self, x, y):
        for key in self.keys:
            if (key["x"] <= x < key["x"] + key["w"]
                    and key["y"] <= y < key["y"] + key["h"]):
                return key
        return None

    def _label(self, key):
        if key["action"] != "char":
            return key["label"]
        return key["label"].upper() if self._shift else key["label"]

    def _render(self):
        """The stylesheet, and one entry per key -- not markup.

        Nothing here is an HTML string any more. A page may forbid building
        elements out of one: YouTube requires Trusted Types, and the assignment
        threw "This document requires \'TrustedHTML\' assignment", which took
        the whole sender down with it rather than merely losing the keyboard.
        Handing over the pieces and letting the page put nodes together with
        the DOM cannot be refused by any policy, and the escaping goes away
        with it.
        """
        font = max(14, int(self.keys[0]["h"] * 0.42))
        css = (
            "#__udisp_kb{position:fixed;left:0;right:0;bottom:0;top:auto;"
            "margin:0;padding:0;border:0;width:100%;max-width:100%;"
            f"height:{self.height}px;max-height:none;overflow:visible;"
            "background:#15161a;color:#f2f2f5;display:block;"
            # Only reached when the popover was refused -- the top layer is
            # above every z-index and does not need one. Without it that
            # fallback is a fixed element at z-index auto, which Home
            # Assistant's own shell paints straight over: invisible, while the
            # keys go on working, because the hit test is arithmetic here and
            # never asks the page what is on top.
            "z-index:2147483647;"
            # Nothing here is ever the target of anything: the sender takes the
            # contact before the page sees it. This is what keeps the field's
            # focus, and it is the difference between this attempt and the
            # four before it.
            "pointer-events:none;"
            "font-family:system-ui,-apple-system,'Segoe UI',Roboto,sans-serif;"
            "-webkit-font-smoothing:antialiased;}"
            "#__udisp_kb::backdrop{background:transparent;}"
            "html.__udisp_kb_flat dialog::backdrop"
            "{background:transparent !important;}"
            "#__udisp_kb .k{position:absolute;box-sizing:border-box;"
            "border:1px solid #33353f;border-radius:8px;background:#2a2c34;"
            f"font-size:{font}px;line-height:1;display:flex;"
            "align-items:center;justify-content:center;overflow:hidden;}"
            # Everything that is not a letter, so the two kinds of key are
            # told apart at a glance.
            "#__udisp_kb .f{background:#1e2027;color:#b9bcc6;}"
            # A word does not fit a key at the size a letter wants; a single
            # symbol does, and wants it -- an erase key shrunk to the size of
            # the word Shift is one nobody finds.
            f"#__udisp_kb .s{{font-size:{max(11, int(font * 0.6))}px;}}"
            "#__udisp_kb .on{background:#3d7de0;color:#fff;}"
        )
        keys = []
        for key in self.keys:
            # Drawn inset, hit whole. The gap between keys belongs to the key
            # it is drawn out of, so a finger landing on a seam still presses
            # something rather than nothing.
            label = self._label(key)
            keys.append({
                "i": key["i"],
                "w": key["action"] != "char",
                "s": len(label) > 1,
                "t": label,
                "s": (f'left:{key["x"] + GAP:.1f}px;'
                      f'top:{key["y"] - self.top + GAP:.1f}px;'
                      f'width:{key["w"] - 2 * GAP:.1f}px;'
                      f'height:{key["h"] - 2 * GAP}px'),
            })
        if self._space is not None:
            # Hit testing stays in panel pixels. Scale only the decoration
            # in the larger browser layout, anchored to the same lower edge.
            css += (f"#__udisp_kb{{right:auto;width:{self.width}px;"
                    f"max-width:none;transform:scale({self._space.x},"
                    f"{self._space.y});transform-origin:left bottom;}}")
        return css, keys

    def _show(self):
        css, keys = self._render()
        try:
            layered = self._page.evaluate(
                "a => window.__udispKb.show(a[0], a[1])", [css, keys]
            )
        except Exception as err:  # noqa: BLE001 - never worth the whole sender
            # The keyboard is an accessory. A page that will not let it be
            # drawn must cost the keyboard and nothing else -- YouTube's
            # Trusted Types policy took the entire sender down every thirteen
            # seconds, restarting for ever, over an overlay nobody could have
            # missed being absent.
            self.broken = True
            print(f"Keyboard: this page will not have it drawn ({err}). "
                  f"Carrying on without it.")
            return
        self.visible = True
        if not layered and not self._warned:
            self._warned = True
            print(
                "Warning: this browser refused the popover API, so the "
                "keyboard is drawn in the page rather than in the top layer. "
                "It works, but a native modal dialog can paint over it. "
                "Rebuilding the add-on without a cached image gets a newer "
                "Chromium and this goes away."
            )
        if not self._reported:
            self._reported = True
            self._describe()

    def _describe(self):
        """Say once what the overlay actually became.

        A keyboard painted underneath the page looks exactly like one that was
        never drawn: the keys still work either way, because the hit test is
        arithmetic in here and never asks the page what is on top of what. The
        only way to tell the two apart from a log is to ask the page.
        """
        try:
            s = self._page.evaluate("window.__udispKb.probe()")
        except Exception as err:  # noqa: BLE001 - the answer is the diagnosis
            print(f"Keyboard: the page would not answer ({err})")
            return
        if not s or s.get("missing"):
            print("Keyboard: the overlay is not in the page at all")
            return
        x, y, w, h = s["rect"]
        print(
            f"Keyboard: {w}x{h} at {x},{y} in a {s['view'][0]}x{s['view'][1]} "
            f"page, top layer {s['open']}, display {s['display']}, "
            f"visibility {s['visibility']}, opacity {s['opacity']}, "
            f"z-index {s['z']}, under <{s['parent']}>, "
            f"{s['dialogs']} modal dialog(s) open"
        )

    def hide(self):
        self._blur_at = None
        if not self.visible:
            return
        self.visible = False
        self._shift = False
        try:
            self._page.evaluate("window.__udispKb.hide()")
        except Exception:  # noqa: BLE001 - a page mid-navigation needs no hiding
            pass

    def note_tap(self, x, y):
        """A tap that went to the page rather than to a key.

        Above the keys it undoes a dismissal, so touching a field again is how
        the keyboard comes back. Inside the band it does not: a keyboard put
        away to reach what was underneath must not spring up the moment that
        thing is touched.
        """
        self._tapped_at = time.monotonic()
        if self.dismissed and y < self.top:
            self.dismissed = False

    def _on_arrival(self, _page=None):
        self._arrived = True

    def forget(self):
        """The page has changed under the keys: take them away.

        Not only the bookkeeping. A page that moved WITHIN itself -- the bar's
        back over history.pushState, which is how most sites move -- keeps
        its document and the keys drawn on it, and once this had forgotten
        them nothing ever took them down: a dead keyboard over a page with
        nothing to type into. So the page is told too; on a new document
        there is nothing to take down and it costs one round trip.
        """
        try:
            self._page.evaluate(
                "() => window.__udispKb && window.__udispKb.hide()")
        except Exception:  # noqa: BLE001 - a page mid-navigation needs none
            pass
        self._tapped_at = None
        self._unasked = False
        self.visible = False
        self.dismissed = False
        self.broken = False
        self._shift = False
        self._pending = []
        self._reported = False
        self._blur_at = None
        self._roads = set()

    def request_sync(self, when):
        """Look at what has focus, now or shortly.

        Focus only ever changes here because a finger touched something, so
        there is no need to watch for it: one look after each tap is enough and
        costs one round trip. Shortly, as well as now, because Home Assistant
        opens its search in a dialog that animates in and focuses its field
        when it lands -- a look taken the instant the tap was replayed sees the
        dialog that is not there yet.
        """
        self._pending.append(time.monotonic() + when)

    def tick(self, now):
        if self._arrived:
            # A new document, which the loop did not ask for: a search that
            # loads its results, a redirect. The keys went with the old one,
            # and believing them still up ate every tap along the bottom of
            # the screen as a keystroke -- a keyboard nobody could see.
            self._arrived = False
            self.forget()
            self.request_sync(0.5)
        if not self._pending or now < min(self._pending):
            return
        self._pending = [t for t in self._pending if t > now]
        self.sync()

    def sync(self):
        """Is anything, anywhere in the page, waiting for text?

        Every frame is asked, not only the top one. A Home Assistant add-on
        reached through ingress -- File editor, Terminal, anything with a web
        interface -- is shown inside an iframe, and from the document that
        holds it `document.activeElement` is the <iframe> element itself, not
        the field inside. Asking only the top frame therefore says "nothing is
        waiting for text" for the whole class of pages where the keyboard is
        most obviously needed. The top frame is asked first because it is the
        usual answer, and the rest only if it says no.
        """
        if self.broken:
            return
        answer = None
        for frame in self._page.frames:
            try:
                said = frame.evaluate(
                    "window.__udispKb ? window.__udispKb.focus() : null"
                )
            except Exception:  # noqa: BLE001 - a frame mid-navigation, or gone
                continue
            # The top frame's answer is the one worth explaining when nothing
            # is waiting for text, so keep the first and stop at the first yes.
            answer = answer or said
            if said and said.get("yes"):
                answer = said
                break
        wanted = bool(answer and answer.get("yes"))
        if wanted and self.dismissed:
            # Asked to go away while this same field still holds focus. A tap
            # anywhere above the keys undoes it -- see note_tap.
            return
        if wanted and not self.visible and (
                self._tapped_at is None
                or time.monotonic() - self._tapped_at > FOCUS_AFTER_TAP_S):
            # A field that took focus by itself. Tapping it is how the keys
            # come up, as on a telephone.
            if not self._unasked:
                self._unasked = True
                print("Keyboard: a field took focus by itself -- the keys "
                      "come up when it is tapped")
            return
        if wanted:
            self._blur_at = None
            # Drawn again even when it is already up. A dialog that opened
            # since the last look entered the top layer after the keyboard did
            # and is painting over it; re-entering puts the keys back on top.
            # The pixels do not change when nothing else did, so the tile diff
            # finds nothing and none of this reaches the panel.
            self._show()
        elif self.visible:
            # A blur that lasts an instant is not somebody putting the keyboard
            # away. Home Assistant's tables and dialogs re-render, and a field
            # can lose focus for a frame while they do; taking the keys down
            # and putting them back is a whole panel of change each way, and
            # from the other side of the glass it reads as a keyboard that
            # will not stay. So the answer has to hold before it is acted on.
            now = time.monotonic()
            if self._blur_at is None:
                self._blur_at = now
                self.request_sync(BLUR_GRACE_S)
            elif now - self._blur_at >= BLUR_GRACE_S * 0.9:
                self._blur_at = None
                self.dismissed = False
                self.hide()
        else:
            self.dismissed = False
            self._explain(answer)

    def _explain(self, answer):
        """Say why the keyboard did not come up, once per distinct reason.

        Every report of it "not appearing" has so far cost a round trip to
        find out what was tapped, because a keyboard that never appears and a
        page with nothing to type into produce exactly the same silence. This
        prints the road to whatever has focus instead. Deduplicated and
        capped, because it would otherwise say the same thing on every tap on
        the background.
        """
        if answer is None or self._said >= 40:
            return
        road = answer.get("road") or "(rien)"
        self._looks += 1
        # Each road the first time it is seen, so the log traces focus
        # reaching something new; and one in fifteen regardless, so a road
        # that never changes while somebody is tapping still proves the looks
        # are happening at all. Remembered as a SET rather than the last one:
        # a remote walking a page moves the focus on every press, and on
        # Netflix it went A, BUTTON, A, BUTTON -- a line per press that spent
        # the whole cap of forty in one held arrow, leaving nothing for the
        # field somebody tapped afterwards.
        if road in self._roads and self._looks % 15:
            return
        self._roads.add(road)
        self._said += 1
        print(f"Keyboard: nothing here takes text (look {self._looks}); "
              f"focus is {road}")

    def highlight(self, key):
        try:
            self._page.evaluate(
                "i => window.__udispKb.highlight(i)", -1 if key is None else key["i"]
            )
        except Exception:  # noqa: BLE001 - only the shading is lost
            pass

    def commit(self, key):
        """Deliver the key. True if what has focus may have changed."""
        self.highlight(None)
        action = key["action"]
        if action == _HIDE:
            # The field keeps its focus, which is the point -- putting the keys
            # away is not giving up on what was being typed. But that means the
            # next look finds something typable and would put them straight
            # back, so the dismissal has to be remembered. Reported from a
            # panel as the keys still swallowing the bottom of the screen after
            # Hide, which is exactly what that re-showing was: nothing drawn,
            # and every tap down there eaten.
            self.dismissed = True
            self.hide()
            return False
        if action == _LAYER:
            self._symbols = not self._symbols
            self._shift = False
            self._lay()
            self._show()
            return False
        if action == _SHIFT:
            self._shift = not self._shift
            self._show()
            return False
        keyboard = _Safe(self._page.keyboard)
        if action == _BACK:
            keyboard.press("Backspace")
        elif action == _ENTER:
            # A search that submits usually closes what it was typed into.
            keyboard.press("Enter")
            return True
        elif action == _SPACE:
            keyboard.type(" ")
        else:
            keyboard.type(self._label(key))
            if self._shift:
                # One capital, the way a phone does it.
                self._shift = False
                self._show()
        return False


class Injector:
    """Replays the panel's contacts into the browser.

    One pointer, because a dashboard is a list of things to press and the second
    finger has nothing to do.

    A contact that lands on the on-screen keyboard never becomes a click. It is
    read as a keystroke and the page is told nothing about it, so whatever was
    being typed into keeps its focus.

    A finger does two things a mouse does not do with one button: it taps, and
    it drags to scroll. Which one it was is only known once it has moved, so the
    press is held back until the finger lifts. A gesture that stayed put becomes
    a click; one that travelled becomes scrolling, by the distance it
    travelled -- drag the content down and the page goes up, the way it does on
    anything with a touch screen. Sending the press immediately instead would
    turn every scroll into a click on whatever was under the finger when it
    landed.
    """

    def __init__(self, page, touch_map, keyboard=None, page_w=0, page_h=0,
                 corner=HOME_CORNER_FRACTION, hold=HOME_HOLD_S,
                 press_hold=PRESS_HOLD_S, bar=None, glide=False, space=None,
                 gesture="corner"):
        self._page = page
        self._space = space
        # Which way home this panel offers (HOME_GESTURES): see set_gesture.
        self._page_w, self._page_h = page_w, page_h
        self._from_edge = False
        self._bar_from = (0.0, 0.0)
        # --glide (see GLIDE_TAU_S). Where the finger was seen while it
        # dragged, as (when read, x, y); the glide's speed in page pixels a
        # second, already in the direction the page goes; and the part of a
        # pixel not yet sent.
        self.glide = glide
        self._trail = collections.deque(maxlen=32)
        self._speed = None
        self._glide_at = 0.0
        self._glide_left = [0.0, 0.0]
        # A finger that landed on a gliding page stopped it, as on a
        # telephone, and is not a tap on whatever was passing under it.
        self._caught = False
        # Portall's own pages, which draw Android's press where the finger
        # lands (TOUCH_FX_JS); empty, nothing is asked of any page.
        self.ripple_origins = set()
        self._rippling = False
        # The back/reload/home bar, when one is drawn. A contact on it is a
        # button and never reaches the page, exactly like the keyboard.
        self._bar = bar
        # The strip's height while one is drawn above the page, else 0.
        self._strip = 0
        self._on_bar = False
        self._bar_key = None
        # Set when a bar button was released on: "back", "reload" or "home",
        # for the loop to collect with take_nav(). The bar's home is the
        # LINK's first page, as a browser's home button is its start page --
        # not the panel's own page, which the corner already goes to.
        self._nav = None
        self._corner = (page_w * corner, page_h * corner)
        # How long a finger must stay in the corner. A panel mounted where it
        # gets brushed wants longer; one somebody has been told about wants
        # shorter, and a second is a long time to stand still in front of a
        # screen that is doing nothing visible yet.
        self._hold = max(0.05, hold)
        self._map = touch_map
        self._keyboard = keyboard
        # Where the finger landed, and where it was last seen. None between
        # gestures.
        self._start = None
        self._last = None
        self._scrolling = False
        # Whether a finger landed during the last handle(). The loop throws
        # away everything painted before a press, and that is right for a press
        # and ruinous for a drag: a finger moving at fifty reports a second
        # would invalidate every frame the browser paints, so none would ever
        # be sent and the page would appear to jump rather than follow.
        self.began = False
        # Scroll waiting to go out, and when one last did.
        self._wheel = [0, 0]
        self._wheel_at = 0.0
        # A gesture that started in the corner: when it landed, whether it
        # began there at all, whether a sideways swipe out of it has fired, and
        # whether it has already been spent on going home.
        self._corner_at = None
        self._from_corner = False
        self._home = False
        self._went_home = False
        # A press landed in the corner, was too short to go home, and was
        # therefore swallowed. The loop reads it to show the mark again.
        self.missed_home = False
        # Taps in the corner: how many are being asked for, how many have been
        # counted so far, and when the last one lifted. These live OUTSIDE the
        # per-gesture state that _reset() clears, because counting taps is
        # precisely a thing that spans several gestures.
        # How the way home was asked for, so the log can say which of the three
        # it was rather than leaving it to be guessed.
        self._home_by = None
        self.fired_by = None
        # How long the gesture that just fired actually took, measured rather
        # than assumed: "it takes longer than I set" has three possible causes
        # and only the clock can say which. None for a swipe, which has no
        # hold to time.
        self.held_for = None
        # How far sideways out of the corner counts as asking to go home.
        self._swipe = max(40.0, page_w * HOME_SWIPE_FRACTION)
        self.set_gesture(gesture)
        # --show-touches. Off, this costs nothing at all; on, it is the only
        # thing that can answer "why did that tap open the wrong link".
        self.verbose = False
        # The gesture began on the keyboard, and which key it is still on.
        self._on_keyboard = False
        self._key = None
        # When the finger landed, so a tap can be told from an abandoned hold.
        self._down_at = 0.0
        # A tap whose button is still down, and when it is due to be let go.
        # None when nothing is held. See PRESS_HOLD_S.
        self.press_hold = max(0.0, press_hold)
        self._release_at = None

    def handle(self, reports):
        """Replay the contacts. True if any of them reached the page."""
        # Whatever is still held goes now, whether or not its time is up: the
        # finger has moved on, and a second press dispatched on top of a button
        # that was never released is a down-down the page cannot make sense of.
        self.release_press()
        clicked = False
        self.began = False
        # Every report, in order. Collapsing a run of them down to its last
        # position would be cheaper but wrong: the first position of a run is
        # where the finger landed and the rest is how far it travelled, and a
        # gesture is exactly the difference between the two. Nothing is spent on
        # this -- the browser is only called when the finger lands, moves or
        # lifts, and the board already stops repeating a finger that is holding
        # still.
        for contacts in reports:
            point = None if not contacts else contacts[0][1:]
            if point is None:
                clicked = self._finish() or clicked
                continue
            x, y = self._map.to_page(*point)
            # Above the page, inside a link, is the bar's strip, and the page
            # itself starts below it: everything after this line is in the
            # page's own coordinates, so the keyboard and the corner need not
            # know the strip exists.
            bar_y = y
            y = max(0.0, y - self._strip)
            if self._went_home:
                # The gesture already did its one job. Nothing else it does
                # reaches the page.
                self._last = (x, y)
                continue
            if self._start is None and self._strip and bar_y < self._strip:
                # The bar's, not the page's -- the pointer is not even moved.
                self._on_bar = True
                self._bar_key = self._bar.hit(x, bar_y)
                self._bar.press(self._bar_key)
                self._start = self._last = (x, y)
                self._down_at = time.monotonic()
                self._scrolling = False
                # The very top-left of the glass is where somebody holds to
                # go home, and inside a link that is now the back button. So
                # held there long enough it still goes home -- a quick press
                # is back, a long one is the launcher, and a habit learnt on
                # the launcher keeps working on every page.
                self._corner_at = (self._down_at
                                   if self._use_corner and x <= self._corner[0]
                                   else None)
                self._from_corner = False
                # The strip IS the top edge, whatever the band says.
                self._from_edge = self._edge == "top"
                self._bar_from = (x, bar_y)
                self._went_home = False
                continue
            if self._start is None:
                if self._keyboard is not None and self._keyboard.contains(x, y):
                    # Not the page's. The pointer is not even moved there, so
                    # nothing about this contact is visible to the page and the
                    # field being typed into keeps its focus.
                    self._on_keyboard = True
                    self._key = self._keyboard.hit(x, y)
                    self._keyboard.highlight(self._key)
                else:
                    if self._keyboard is not None:
                        self._keyboard.note_tap(x, y)
                    # The finger has just landed. Put the pointer there so a
                    # scroll goes to whatever is under it -- a dashboard has
                    # panes that scroll on their own -- but do not press yet.
                    self._page.mouse.move(*self._page_point(x, y))
                    self._pointer = self._page_point(x, y)
                    self._ripple("down", *self._pointer)
                if self.verbose:
                    print(f"[{stamp()}] contact at "
                          f"({point[0]:.0f},{point[1]:.0f}) on the panel -> "
                          f"({x:.0f},{y:.0f}) on the page", flush=True)
                self._start = self._last = (x, y)
                self._down_at = time.monotonic()
                self._scrolling = False
                self.began = True
                self._caught = self._stop_glide()
                self._trail.clear()
                self._trail.append((self._down_at, x, y))
                # Two questions, and they need two pieces of state. The hold
                # asks whether the finger is STILL in the corner, so its clock
                # is cleared the moment it leaves. The swipe asks where the
                # finger CAME FROM, and a swipe leaves the corner immediately
                # by definition -- so it cannot be asked of the same flag.
                in_corner = (self._use_corner and x <= self._corner[0]
                             and y <= self._corner[1])
                self._corner_at = self._down_at if in_corner else None
                self._from_corner = in_corner
                self._from_edge = not in_corner and self._in_edge(x, bar_y)
                self._went_home = False
                if self.verbose:
                    print(f"[{stamp()}] corner: landed at "
                          f"({x:.0f},{y:.0f}), "
                          + (f"inside {self._corner[0]:.0f}x{self._corner[1]:.0f} "
                             f"-- holding for {self._hold:g}s"
                             if in_corner else
                             f"in the {self._edge} edge "
                             f"-- a swipe {HOME_TOWARD[self._edge]} goes home"
                             if self._from_edge else
                             f"outside {self._corner[0]:.0f}x{self._corner[1]:.0f} "
                             f"-- not a hold"), flush=True)
                continue
            if self._on_bar:
                # Down from the top edge, through the strip: home, and the
                # button it landed on is let go without being pressed.
                if self._from_edge and not self._went_home:
                    verdict = self._edge_decide(x - self._bar_from[0],
                                                bar_y - self._bar_from[1])
                    if verdict:
                        self._bar_key = None
                        self._bar.press(None)
                        self._fire_home("edge swipe", x, y)
                        continue
                    if verdict is False:
                        self._from_edge = False
                # Sliding off a button abandons it, as on the keyboard.
                if self._bar_key is not None and \
                        self._bar.hit(x, bar_y) != self._bar_key:
                    self._bar_key = None
                    self._bar.press(None)
                self._last = (x, y)
                continue
            if self._on_keyboard:
                # Up from the bottom edge, across the keys: home, and the key
                # it landed on is not typed.
                if self._from_edge and not self._went_home:
                    verdict = self._edge_decide(x - self._start[0],
                                                y - self._start[1])
                    if verdict:
                        self._key = None
                        self._keyboard.highlight(None)
                        self._fire_home("edge swipe", x, y)
                        continue
                    if verdict is False:
                        self._from_edge = False
                # Sliding off a key abandons it, the way it does on a phone.
                if self._key is not None and self._keyboard.hit(x, y) is not self._key:
                    self._key = None
                    self._keyboard.highlight(None)
                self._last = (x, y)
                continue
            # Sideways out of the corner, or left from the right edge: home,
            # and the page is told nothing about any of it.
            if self._from_edge and not self._went_home:
                verdict = self._edge_decide(x - self._start[0],
                                            y - self._start[1])
                if verdict:
                    self._fire_home("edge swipe", x, y)
                    continue
                if verdict is False:
                    self._from_edge = False
            if self._from_corner and not self._went_home:
                dx, dy = x - self._start[0], y - self._start[1]
                if abs(dx) >= self._swipe:
                    # Decided once, at the moment the finger has gone far
                    # enough sideways, and never revisited. Asking again on
                    # every later report let a long diagonal become a swipe
                    # after the fact: a drag across the whole screen runs out
                    # of screen vertically first, so its sideways travel goes
                    # on growing while its downward travel cannot, and half a
                    # screen later it satisfies a test it failed at the start.
                    if abs(dx) > abs(dy) * HOME_SWIPE_STRAIGHTNESS:
                        self._fire_home("swipe", x, y)
                        continue
                    self._from_corner = False
            # A hold is cancelled by leaving the corner, not by wandering
            # inside it. A finger resting on glass is never perfectly still --
            # measured against the panel's own geometry, eight page pixels of
            # wander, which is five of panel at 1.6x, was enough to lose the
            # gesture when any DRAG_THRESHOLD of movement cancelled it. What
            # somebody means by holding the corner is that the finger is in the
            # corner, so that is what is asked.
            if self._corner_at is not None and not (
                x <= self._corner[0] and y <= self._corner[1]
            ):
                if self.verbose:
                    print(f"[{stamp()}] corner: left at "
                          f"({x:.0f},{y:.0f}) after "
                          f"{time.monotonic() - self._corner_at:.2f}s of "
                          f"{self._hold:g}s -- the hold is lost and does not "
                          f"restart until the finger lifts", flush=True)
                self._corner_at = None
            if not self._scrolling and (
                abs(x - self._start[0]) + abs(y - self._start[1]) >= DRAG_THRESHOLD
            ):
                self._scrolling = True
                # A drag is not a press: the circle goes, as on a telephone.
                self._ripple("cancel")
            if self._scrolling:
                # Negated: dragging the content downwards means going up the
                # page, which is a negative wheel. Gathered rather than sent --
                # see WHEEL_MIN_INTERVAL_S for what one call costs.
                self._wheel[0] += self._last[0] - x
                self._wheel[1] += self._last[1] - y
                if (x, y) != self._last:
                    self._trail.append((time.monotonic(), x, y))
            self._last = (x, y)
        # A gesture that began in the corner and is still going sideways has
        # not been decided yet, so its scroll is held rather than sent: a swipe
        # that ends up going home must not have scrolled the page it was
        # leaving on the way out. The moment it is clearly a vertical drag it
        # is an ordinary scroll again and everything gathered goes out at once,
        # so nothing is lost either way.
        if not ((self._from_corner or self._from_edge)
                and not self._went_home and self._undecided()):
            self._flush_wheel()
        return clicked

    @property
    def on_bar(self):
        """A finger is on the back/reload/home bar right now."""
        return self._on_bar

    def set_gesture(self, gesture):
        """Which way home: one of HOME_GESTURES. May change while it runs.

        The band and the swipe's length are measured along the side the
        swipe starts from, so a swipe up from the bottom of a portrait panel
        is a tenth of its height and not of its width. A gesture already in
        progress keeps the rules it began under.
        """
        self.gesture = gesture if gesture in HOME_GESTURES else "corner"
        self._use_corner, self._edge = gesture_parts(self.gesture)
        size = (self._page_h if self._edge in ("top", "bottom")
                else self._page_w)
        self._edge_band = max(32.0, size * HOME_EDGE_FRACTION)
        self._edge_swipe = max(40.0, size * HOME_SWIPE_FRACTION)

    def describe(self):
        """The way home this panel offers, for the log."""
        ways = []
        if self._edge is not None:
            ways.append(f"a swipe {HOME_TOWARD[self._edge]} from the "
                        f"{self._edge} edge (a band of "
                        f"{self._edge_band:.0f} px, {self._edge_swipe:.0f} px "
                        f"of travel)")
        if self._use_corner:
            ways.append(f"the corner, {self._corner[0]:.0f}x"
                        f"{self._corner[1]:.0f} of the page, held "
                        f"{self._hold:g}s -- a tap under "
                        f"{HOME_TAP_MAX_S:g}s reaches the page")
        return "Home: " + ", or ".join(ways)

    def _in_edge(self, x, y):
        """Whether (x, y) is in this panel's edge band. y is on the GLASS,
        the bar's strip included, so the top and the bottom are the screen's
        own and not the page's."""
        if self._edge == "left":
            return x <= self._edge_band
        if self._edge == "right":
            return x >= self._page_w - self._edge_band
        if self._edge == "top":
            return y <= self._edge_band
        if self._edge == "bottom":
            return y >= self._page_h - self._edge_band
        return False

    def _edge_motion(self, dx, dy):
        """(towards the middle, across) for a movement from this edge."""
        if self._edge == "left":
            return dx, dy
        if self._edge == "right":
            return -dx, dy
        if self._edge == "top":
            return dy, dx
        return -dy, dx

    def _edge_decide(self, dx, dy):
        """True: a swipe home. False: never will be. None: not yet.

        Decided once, the moment the finger has gone a swipe's length, for
        the reason the corner's swipe is: asked again later, a long diagonal
        becomes a swipe after the fact.
        """
        along, across = self._edge_motion(dx, dy)
        if abs(along) < self._edge_swipe:
            return None
        return along > 0 and abs(along) > abs(across) * HOME_SWIPE_STRAIGHTNESS

    def _ripple(self, what, x=0.0, y=0.0):
        """Tell one of Portall's own pages about the finger: "down" where it
        landed, "up" when it lifted from a press, "cancel" when it was not
        one. Never on a site, and never at the cost of the touch."""
        if what == "down":
            self._rippling = False
            if not self.ripple_origins:
                return
            try:
                if origin_of(self._page.url) not in self.ripple_origins:
                    return
            except Exception:  # noqa: BLE001 - a game, a closed page
                return
        elif not self._rippling:
            return
        try:
            done = self._page.evaluate(
                "a => !!(window.__portallTouch && "
                "window.__portallTouch[a[0]](a[1], a[2]))", [what, x, y])
        except Exception:  # noqa: BLE001 - decoration, never the picture
            done = False
        self._rippling = what == "down" and bool(done)

    def _fire_home(self, how, x, y):
        self._ripple("cancel")
        self._home = True
        self._home_by = how
        self._went_home = True
        self._scrolling = False
        self._wheel = [0, 0]
        self._last = (x, y)

    def set_strip(self, height):
        """The bar's strip is now this tall above the page (0: none)."""
        self._strip = height if self._bar is not None else 0

    def take_nav(self):
        """"back", "reload" or "home" once, when a bar button was let go on."""
        nav, self._nav = self._nav, None
        return nav

    def corner_progress(self, now):
        """How far a hold in the corner has got, 0..1, or None if none is.

        The same clock the gesture itself is decided by, so what the mark
        draws and what the sender is about to do cannot disagree.
        """
        if self._corner_at is None or self._went_home:
            return None
        return min(1.0, (now - self._corner_at) / self._hold)

    def edge_progress(self):
        """How far a swipe in from the edge has got, 0..1, else 0."""
        if (not self._from_edge or self._went_home or self._start is None
                or self._last is None):
            return 0.0
        along, _ = self._edge_motion(self._last[0] - self._start[0],
                                     self._last[1] - self._start[1])
        return min(1.0, max(0.0, along / self._edge_swipe))

    def tick(self, now):
        """True once, when the corner has been asked to take the panel home.

        Also lets go of a tap whose hold is up. It belongs here rather than in
        handle() for the same reason the corner's hold does: the board drops a
        report identical to the one before it, so a finger that has already
        lifted produces nothing further to hang this on.

        Two ways ask for it. A swipe sideways out of the corner is decided in
        handle(), where the movement is, and left here to be collected: one
        place for the loop to look means the loop cannot learn about one and
        miss the other.

        The other is the hold, and it has to be asked from the loop rather than
        driven by the contacts, because a finger holding perfectly still
        reports nothing at all -- the board drops an event identical to the one
        before it, which is what stops a resting finger from saying the same
        thing fifty times a second.
        """
        self.release_press(now)
        self._glide_step(now)
        if self._home:
            self._home = False
            self.held_for = None
            self.fired_by = self._home_by or "swipe"
            self._home_by = None
            return True
        if self._corner_at is None or self._went_home:
            return False
        if now - self._corner_at >= self._hold:
            self.held_for = now - self._corner_at
            self.fired_by = "hold"
            if self.verbose:
                print(f"[{stamp()}] corner: hold complete "
                      f"after {self.held_for:.2f}s -- going home. Keeping the "
                      f"finger down past this point changes nothing",
                      flush=True)
        if now - self._corner_at < self._hold:
            return False
        # Spent. The finger is still down and will go on reporting; every one
        # of those reports is now ignored, and the lift at the end is not a
        # tap. Clearing _start instead would have the next report look like a
        # fresh landing, and the lift after it would click the corner of a page
        # that had only just been loaded -- which is what the first version did.
        self._went_home = True
        self._scrolling = False
        self._wheel = [0, 0]
        return True

    def _flick_speed(self):
        """How fast the finger was going when it lifted, in page px a second.

        None for a finger that had stopped. Measured from where it was
        GLIDE_WINDOW_S before its last movement to where it last was -- or
        from the furthest back the trail goes, when the reports came in one
        batch -- and only when that last movement was read just before the
        lift.
        """
        if not self.glide or len(self._trail) < 2:
            return None
        when, x, y = self._trail[-1]
        if time.monotonic() - when > LIFT_STILL_S:
            return None
        before = self._trail[0]
        for sample in reversed(self._trail):
            if when - sample[0] >= GLIDE_WINDOW_S:
                before = sample
                break
        span = when - before[0]
        if span < 0.01:
            return None
        vx, vy = (before[1] - x) / span, (before[2] - y) / span
        speed = math.hypot(vx, vy)
        if speed < GLIDE_MIN_SPEED:
            return None
        if speed > GLIDE_MAX_SPEED:
            vx, vy = vx * GLIDE_MAX_SPEED / speed, vy * GLIDE_MAX_SPEED / speed
        return [vx, vy]

    def _stop_glide(self):
        """Stop a glide. True when there was one to stop."""
        gliding = self._speed is not None
        self._speed = None
        self._glide_left = [0.0, 0.0]
        return gliding

    def _glide_step(self, now):
        """Carry a glide on by however long has passed since the last step.

        The speed falls as exp(-t/tau), so the distance over a step is the
        integral of it rather than speed x step: a loop that turns slowly
        while the page scrolls glides exactly as far as a fast one. Sent as a
        wheel, at most every WHEEL_MIN_INTERVAL_S like a drag.
        """
        if self._speed is None:
            return
        dt = now - self._glide_at
        if dt < WHEEL_MIN_INTERVAL_S:
            return
        self._glide_at = now
        keep = math.exp(-dt / GLIDE_TAU_S)
        for i in (0, 1):
            self._glide_left[i] += self._speed[i] * GLIDE_TAU_S * (1 - keep)
            self._speed[i] *= keep
        dx, dy = int(self._glide_left[0]), int(self._glide_left[1])
        self._glide_left[0] -= dx
        self._glide_left[1] -= dy
        if math.hypot(*self._speed) < GLIDE_MIN_SPEED / 5:
            self._stop_glide()
        if dx or dy:
            try:
                self._page.mouse.wheel(*self._page_point(dx, dy))
            except Exception:  # noqa: BLE001 - a page going away
                self._stop_glide()

    def _flush_wheel(self, force=False):
        """Send what has gathered, if it is time or the gesture has ended."""
        if not self._wheel[0] and not self._wheel[1]:
            return
        now = time.monotonic()
        if not force and now - self._wheel_at < WHEEL_MIN_INTERVAL_S:
            return
        self._wheel_at = now
        dx, dy = self._wheel
        self._wheel = [0, 0]
        self._page.mouse.wheel(*self._page_point(dx, dy))

    def _page_point(self, x, y):
        return self._space.point(x, y) if self._space is not None else (x, y)

    def _press(self, x, y):
        """Put the button down. tick() is what lets it go again."""
        # Not moved again when the finger lifted where it landed, which is
        # what a still finger does: the pointer was put there when it landed,
        # and every dispatch waits for the browser's next frame (16 ms,
        # measured) -- time a tapped link's page is waiting behind.
        point = self._page_point(x, y)
        if getattr(self, "_pointer", None) != point:
            self._page.mouse.move(*point)
            self._pointer = point
        self._page.mouse.down()
        if not self.press_hold:
            # Asked for the old behaviour: both halves in one go, and nothing
            # left for tick() to find.
            self._page.mouse.up()
            return
        self._release_at = time.monotonic() + self.press_hold

    @property
    def pressing(self):
        """A replayed tap is down and waiting for tick() to let it go."""
        return self._release_at is not None

    def release_press(self, now=None):
        """Let go of a held tap. With no time given, let go whatever the clock.

        True when something was actually released, so a caller can tell a tap
        that completed from a turn with nothing to do.
        """
        if self._release_at is None:
            return False
        if now is not None and now < self._release_at:
            return False
        self._release_at = None
        try:
            self._page.mouse.up()
        except Exception:  # noqa: BLE001 - a page mid-navigation, or gone
            # A press that cannot be released is not worth the picture: the
            # page is being replaced, which is usually what the press asked
            # for.
            return False
        return True

    def _finish(self):
        """The finger left. A gesture that never travelled was a tap.

        True when the page was clicked, which is the sender's cue to look at
        what has focus now.
        """
        clicked = False
        # Whatever is left of the scroll goes now: the finger has gone and
        # there will be no later turn to carry it.
        self._flush_wheel(force=True)
        if self._scrolling and not self._went_home and not self._on_bar \
                and not self._on_keyboard:
            speed = self._flick_speed()
            if speed is not None:
                self._speed = speed
                self._glide_at = time.monotonic()
                if self.verbose:
                    print(f"[{stamp()}] glide: "
                          f"{math.hypot(*speed):.0f} px/s", flush=True)
        if self._on_bar:
            if self._bar_key is not None and not self._went_home:
                self._nav = self._bar_key
            self._bar.press(None)
        elif self._on_keyboard:
            if self._key is not None:
                # Enter usually closes what was being typed into, so the key
                # says whether focus is worth looking at again.
                clicked = self._keyboard.commit(self._key)
            else:
                self._keyboard.highlight(None)
        elif self._start is not None and not self._scrolling \
                and not self._went_home and self._caught:
            # The finger stopped a glide; that was all it was for.
            if self.verbose:
                print(f"[{stamp()}] glide: stopped by a finger, which "
                      "clicks nothing", flush=True)
        elif self._start is not None and not self._scrolling and not self._went_home:
            # A gesture that began in the corner never reaches the page, even
            # when it was too short to go home. Measured on a panel: a 0.13s
            # attempt was delivered as an ordinary press and landed on Home
            # Assistant's sidebar button, which opened and repainted the whole
            # screen -- 410 KiB/s in the window after it. The corner covers
            # that button, so EVERY failed attempt pressed something.
            #
            # Asked here rather than around the whole branch on purpose: only
            # a press that would otherwise have been a tap is swallowed. A
            # drag out of the corner is a scroll and is none of this.
            if self._from_corner:
                # How long the press lasted is the whole of the distinction,
                # and both halves of it were paid for.
                #
                # A press LONGER than the tap length was somebody attempting
                # the hold and letting go early, and it must not reach the
                # page: measured on a panel, a failed attempt was delivered as
                # an ordinary press, landed on Home Assistant's sidebar button
                # and repainted the whole screen at 410 KiB/s. The corner
                # covers that button, so every miss pressed something.
                #
                # A SHORT one is a tap and goes straight through, because a
                # page may have its own control under that corner: Jellyfin's
                # player puts its Back arrow exactly there, and a panel
                # watching a film could not leave it.
                held = time.monotonic() - self._down_at
                if held > HOME_TAP_MAX_S:
                    # The mark comes back, because a press that does nothing
                    # and says nothing is what makes somebody try again -- and
                    # trying again is what the seconds were being spent on.
                    self.missed_home = True
                    if self.verbose:
                        print(f"[{stamp()}] corner: held {held:.2f}s of "
                              f"{self._hold:g}s -- too long to be a tap, so it "
                              f"reaches nothing. Showing the mark",
                              flush=True)
                else:
                    if self.verbose:
                        print(f"[{stamp()}] corner: a {held:.2f}s tap -- "
                              f"straight to the page", flush=True)
                        self._say_target(*self._last)
                    self._press(*self._last)
                    clicked = True
            else:
                if self.verbose:
                    self._say_target(*self._last)
                self._press(*self._last)
                clicked = True
        # The circle a landing started finishes and fades -- told after the
        # press, so a tapped link starts opening a round trip sooner; the
        # page drops the circle at once when it leaves (TOUCH_FX_JS).
        self._ripple("up")
        self._reset()
        return clicked

    def _say_target(self, x, y):
        """Name what the page has at the point about to be clicked.

        The coordinates alone say a tap landed somewhere; they cannot say it
        landed on the wrong thing, and "the fifth tile opens the second one" is
        a question about the page, not about arithmetic. So the page is asked
        -- once, only under --show-touches, and never allowed to cost the
        picture if it refuses.
        """
        try:
            what = self._page.evaluate(
                """p => {
                    const e = document.elementFromPoint(p[0], p[1]);
                    if (!e) return "nothing";
                    const link = e.closest ? e.closest("a") : null;
                    const target = link || e;
                    const text = (target.textContent || "").trim().slice(0, 40);
                    return target.tagName.toLowerCase()
                        + (target.href ? " -> " + target.href : "")
                        + (text ? "  [" + text + "]" : "");
                }""",
                list(self._page_point(x, y)),
            )
        except Exception as err:  # noqa: BLE001 - a diagnostic, never the picture
            what = f"the page would not say ({err})"
        print(f"[{time.strftime('%H:%M:%S')}] tap at ({x:.0f},{y:.0f}) on "
              f"{what}", flush=True)

    def release(self):
        # A lost connection is not a tap: drop the gesture rather than clicking
        # wherever the finger happened to be. A corner tap still waiting on its
        # window goes with it, for the same reason.
        if self._on_keyboard and self._keyboard is not None:
            self._keyboard.highlight(None)
        if self._on_bar and self._bar is not None:
            self._bar.press(None)
        # And no glide carries on into whatever comes next.
        self._stop_glide()
        self._reset()

    def _undecided(self):
        """A swipe out of the corner that could still turn out to be one.

        Bounded on both sides, and the far side is the half that was missing:
        once the finger has gone further sideways than the threshold without
        having fired, it is not a swipe home and never will be, so it is a
        scroll and must be let through. Without that, a drag out of the corner
        that was merely too diagonal to count held its scroll for ever and the
        page never moved at all.
        """
        if self._start is None or self._last is None:
            return False
        dx, dy = self._last[0] - self._start[0], self._last[1] - self._start[1]
        if self._from_edge:
            along, across = self._edge_motion(dx, dy)
            return abs(along) < self._edge_swipe and abs(along) >= abs(across)
        return abs(dx) < self._swipe and abs(dx) >= abs(dy)

    def _reset(self):
        self._wheel = [0, 0]
        self._caught = False
        if self.verbose and self._corner_at is not None and not self._went_home:
            print(f"[{stamp()}] corner: the finger lifted "
                  f"after {time.monotonic() - self._corner_at:.2f}s of "
                  f"{self._hold:g}s -- the hold is abandoned", flush=True)
        self._corner_at = None
        self._from_corner = False
        self._from_edge = False
        self._went_home = False
        self._start = self._last = None
        self._scrolling = False
        self._on_keyboard = False
        self._key = None
        self._on_bar = False
        self._bar_key = None


def main():
    parser = argparse.ArgumentParser(
        description="Render a Home Assistant dashboard onto a portall panel"
    )
    parser.add_argument(
        "--host", required=True, help="the panel's address (its port: option)"
    )
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument(
        "--relay-input",
        action="store_true",
        help="the panel is the P4 Launcher's Workspace app on its SVP Relay "
        "screen: ask it, at every connection, to send its touches back",
    )
    parser.add_argument("--audio-port", type=int, default=0,
                        help="experimental separate TCP PCM port; 0 keeps shared TCP")
    parser.add_argument(
        "--url", help="the dashboard to render. Not needed with --calibrate"
    )
    parser.add_argument(
        "--token",
        default=os.environ.get("HA_TOKEN"),
        help="a Home Assistant long-lived access token, or $HA_TOKEN. Only "
        "Home Assistant needs one: leave it out and any other page is "
        "rendered and sent the same way, with nothing written into its "
        "storage and no dashboard waited for",
    )
    parser.add_argument("--width", type=int, default=1024)
    parser.add_argument("--height", type=int, default=600)
    parser.add_argument(
        "--render-width",
        type=int,
        help="draw at this width instead of the panel's, and let the board's "
        "pixel-processing accelerator scale it up. Every pixel is paid for "
        "four times here -- painted, encoded, compared with the last one, "
        "encoded again -- and on the board the scaling is free, being a DMA "
        "engine that is otherwise idle. Must match the component's "
        "render_width, which refuses a size that would not land on whole "
        "panel pixels",
    )
    parser.add_argument(
        "--render-height",
        type=int,
        help="the other half of --render-width. Give both or neither",
    )
    parser.add_argument(
        "--rotate",
        type=int,
        choices=(0, 90, 180, 270),
        default=0,
        help="turn the picture clockwise before sending, for a panel that is "
        "not mounted the right way up. Touches are turned back the other way, "
        "so the two stay in agreement. Leave at 0 if the component's rotation: "
        "option is already doing this",
    )
    parser.add_argument(
        "--home-corner",
        type=int,
        default=int(round(HOME_CORNER_FRACTION * 100)),
        help="how big the top-left corner that brings the panel home is, as a "
        "percentage of each axis. The mark drawn there follows it, so what is "
        "pressed and what is seen cannot drift apart",
    )
    parser.add_argument(
        "--no-nav-bar",
        action="store_true",
        help="do not draw the back / reload / home bar above a page a link "
        "opened. It takes a strip of its own at the top, the way a browser's "
        "toolbar does, and is never shown on the panel's own page",
    )
    parser.add_argument(
        "--resume",
        metavar="FILE",
        help="remember the page shown in this file, and go back to it when "
        "the sender starts again within three minutes of stopping unasked "
        "(the add-on gives every panel one)",
    )
    parser.add_argument(
        "--downloads",
        metavar="DIR",
        help="keep what a page downloads in this folder (the add-on gives "
        "every panel one and lists them on its own page). Without it a "
        "download is said in the log and not kept",
    )
    parser.add_argument(
        "--home-gesture",
        choices=HOME_GESTURES,
        default="corner",
        help="the way home: holding (or swiping sideways out of) the top-left "
        "corner; a swipe in from the left, right, top or bottom edge towards "
        "the middle (left_edge ... bottom_edge); or both, the corner and the "
        "right edge. A panel whose page has its own button in the corner may "
        "want an edge; the bottom is a tablet's own",
    )
    parser.add_argument(
        "--press-ripple",
        action="store_true",
        help="draw Android's press -- a circle growing from the finger -- on "
        "the buttons of this panel's own pages: its home page, the Files "
        "page and the bookmarks. The add-on gives it to a panel whose home "
        "is its launcher; a site keeps its own look",
    )
    parser.add_argument(
        "--home-hold",
        type=float,
        default=HOME_HOLD_S,
        help="how long a finger must be held in that corner, in seconds. "
        "Short of it the tap is delivered to the page as usual, so the corner "
        "stays usable. The sideways swipe out of the corner is unaffected",
    )
    parser.add_argument(
        "--press-hold",
        type=float,
        default=PRESS_HOLD_S * 1000.0,
        help="how long a tap holds the button down, in milliseconds. The "
        "panel sees the page at a frame rate, so a press that goes down and "
        "up in the same instant is one no frame can contain and no site's "
        ":active can show. 0 restores that",
    )
    parser.add_argument(
        "--not-home-assistant",
        action="store_true",
        help="this page is a page of links rather than a dashboard, so do not "
        "wait for it to paint in stages. Set by the add-on for a panel that "
        "starts on the launcher; there is nothing to gain by passing it to a "
        "panel showing Home Assistant",
    )
    parser.add_argument(
        "--calibrate",
        action="store_true",
        help="find out which way this panel reports its contacts, by drawing "
        "three targets and asking for a tap on each. Prints the options to add. "
        "No browser and no token needed -- run it once per board",
    )
    parser.add_argument(
        "--touch-rotate",
        type=int,
        choices=(0, 90, 180, 270),
        help="how far to turn the contacts back, when that is not --rotate. "
        "Every panel reports differently -- it depends on how the controller is "
        "wired and on the transform: it was given -- so take this from "
        "--calibrate rather than guessing",
    )
    parser.add_argument(
        "--touch-mirror-x",
        action="store_true",
        help="the panel reports x the other way round. From --calibrate",
    )
    parser.add_argument(
        "--touch-mirror-y",
        action="store_true",
        help="the panel reports y the other way round. From --calibrate",
    )
    parser.add_argument(
        "--fps",
        type=float,
        default=10.0,
        help="upper bound on how often a change is acted on. The browser only "
        "hands over a frame when the page moves, so a still dashboard costs "
        "nothing whatever this is set to",
    )
    parser.add_argument("--quality", type=int, default=80, help="JPEG quality, 1..95")
    parser.add_argument(
        "--capture-quality",
        type=int,
        default=90,
        help="quality of the picture the browser hands over, 1..100, or 0 for "
        "lossless PNG. This is not --quality: that one is what the panel "
        "receives, and this one is what it is made from, so keeping it above "
        "--quality leaves the second encode something to work with. PNG is "
        "the honest answer and costs the server about eight times as much "
        "CPU. Whatever this says, Chromium's JPEG halves the colour's "
        "resolution; the finished picture sent once the page is still (see "
        "--no-refine) is what puts it back",
    )
    parser.add_argument(
        "--no-token",
        action="store_true",
        help="ignore any token, $HA_TOKEN included, and render the page as an "
        "ordinary web page. Only Home Assistant needs one; this is how to say "
        "a page is not Home Assistant when the environment disagrees",
    )
    parser.add_argument(
        "--page-quality",
        action="append",
        default=[],
        metavar="PREFIX=QUALITY",
        help="a JPEG quality to use while a particular page is open, as an "
        "address prefix and a number: --page-quality "
        "https://www.youtube.com=40. Repeatable, first match wins, and "
        "anything not matched uses --quality. A film wants far fewer bytes "
        "than a dashboard and does not show the difference; this is how to "
        "say so per destination rather than per panel",
    )
    parser.add_argument(
        "--carplay-link", action="append", default=[], metavar="URL",
        help="exact HA launcher URL with #portall-carplay:device for the "
        "Guition Bluetooth pairing test (repeatable)",
    )
    parser.add_argument(
        "--page-token",
        action="append",
        default=[],
        metavar="URL=TOKEN",
        help="a Home Assistant long-lived token and the address it belongs "
        "to, for a dashboard this panel reaches through a link rather than "
        "showing itself: --page-token http://homeassistant:8123=eyJ... . "
        "Repeatable, one per Home Assistant. A token belongs to an ORIGIN, "
        "which is why it is given with one: the frontend ignores a record "
        "whose address is not its own, and every other site a panel visits "
        "must never be given the token at all",
    )
    parser.add_argument(
        "--token-url",
        default=None,
        help="the Home Assistant the token belongs to, when it is not the page "
        "being opened. A panel started on a launcher opens a page of links, "
        "and the token is for the dashboard behind one of them: without this "
        "it would be installed for the launcher's address, and Home Assistant "
        "would ask to log in. Defaults to --url",
    )
    parser.add_argument(
        "--urgent-fps",
        type=float,
        default=URGENT_FPS,
        help="the limit that applies for a moment after a contact, instead of "
        "--fps. This is what lets --fps be low: at rest a dashboard costs what "
        "it costs, and the moment somebody touches it the brake comes off. "
        "Raise it if a low --fps still feels slow under the finger; it cannot "
        "make the sender go faster than the machine it runs on",
    )
    parser.add_argument(
        "--urgent-window",
        type=float,
        default=URGENT_WINDOW_S,
        help="how many seconds a contact keeps --urgent-fps in force. A "
        "dashboard transition repaints for about a second and a scroll settles "
        "over longer; each new contact starts the count again",
    )
    parser.add_argument(
        "--rect-cost",
        type=float,
        help="what one rectangle costs the board, as a fraction of redrawing "
        "the whole panel. Worked out from the panel's size when not given -- "
        "0.18 at 1024x600, 0.11 at 800x1280 -- because it is a ratio to a "
        "whole-panel decode and that grows with the pixels. Raise it to prefer "
        "whole panels, lower it to prefer rectangles",
    )
    parser.add_argument(
        "--freeze-animations",
        action="store_true",
        help="hold the page's animations still. A pulsing icon or a spinner "
        "keeps the whole pipeline running for a picture nobody is watching. "
        "Only animations: a camera, a video and a card that draws itself on a "
        "canvas do not go through the animation engine and do not stop -- one "
        "of those on the page is enough for this to change nothing at all. "
        "Try it with --stats and keep it only if the idle rate drops",
    )
    parser.add_argument(
        "--browser",
        default="auto",
        metavar="PATH",
        help="which browser to run. 'auto', the default, prefers one installed "
        "on this machine over the one Playwright downloaded, and falls back to "
        "Playwright's if there is none or if it will not start. The downloaded "
        "one is built without the proprietary codecs -- no H.264, no AAC, no "
        "DRM at all -- so a video site that offers nothing else starts a video "
        "and then stops it, which is what YouTube's 'un probleme est survenu' "
        "is. A Chromium packaged by a distribution has them. Give a path to "
        "name one exactly, or 'off' to keep Playwright's whatever is installed",
    )
    parser.add_argument(
        "--saver",
        metavar="URL",
        help="a screen saver page (the launcher's /saver): shown full screen "
        "over whatever is open after --saver-after seconds without a touch, "
        "taken down by the next touch, which presses nothing, and stopped "
        "when the panel goes dark",
    )
    parser.add_argument(
        "--saver-after",
        type=float,
        default=0.0,
        metavar="SECONDS",
        help="seconds without a touch before --saver comes up (0: never)",
    )
    parser.add_argument(
        "--assistant-home", "--assistant",
        dest="assistant",
        metavar="LOCAL_LAUNCHER_URL",
        help="open the actual launcher home at the start of Assist",
    )
    parser.add_argument("--native-airplay-home",metavar="LOCAL_LAUNCHER_URL",
                        help="follow the selected native AirPlay receiver")
    parser.add_argument(
        "--alerts",
        action="store_true",
        help="keep a page ready for a camera the add-on asks to show when "
        "somebody is at the door (an `alert` line on the control channel): "
        "full screen over whatever is open, until its time is up or a touch, "
        "which presses nothing",
    )
    parser.add_argument(
        "--glide",
        action="store_true",
        help="a page flicked with a finger carries on after the finger lifts "
        "and slows down, as on a telephone or a tablet; a finger that lands "
        "on it stops it",
    )
    parser.add_argument(
        "--no-jpeg-optimize",
        action="store_true",
        help="send JPEGs with the standard Huffman tables instead of tables made "
        "for each picture. The made ones are 8-15%% smaller on a whole picture "
        "and up to 40%% on a small rectangle, and the P4's decoder reads them "
        "from each picture; this is the way back if a board refuses them",
    )
    parser.add_argument(
        "--no-refine",
        action="store_true",
        help="do not send the finished picture: by default, once the page has "
        "shown nothing new for half a second, it is captured again without "
        "loss and sent once more, whole and in full colour, so icons, text "
        "and photographs are sharp on a still screen",
    )
    parser.add_argument(
        "--fade",
        type=float,
        default=FADE_S,
        help="how many seconds the change into a full-screen video takes: the "
        "panel is sent whole pictures blending what it showed into the "
        "video. 0 cuts straight to it",
    )
    parser.add_argument(
        "--no-dither",
        action="store_true",
        help="do not dither the finished picture for a panel drawing in 16 "
        "bits. By default it is, to hide the bands a 16-bit panel draws in a "
        "dark gradient; a panel whose display has color_depth: 24 says so "
        "and is never dithered",
    )
    parser.add_argument(
        "--refine-bytes",
        type=int,
        default=290000,
        help="the most the finished picture may weigh. The board drops any "
        "picture over its own max_frame_bytes, so this has to stay under it; "
        "every example panel here uses 300000 or more. A picture that will "
        "not fit is sent at a lower quality, then with the colour halved, and "
        "not at all if it still does not fit",
    )
    parser.add_argument(
        "--stereo",
        action="store_true",
        help="send the page's sound in stereo rather than mono: twice the "
        "bytes, 192 KiB/s instead of 96. The board needs portall built from "
        "this release or later -- an older one plays it at half speed -- and "
        "to be heard as stereo the speaker behind it has to have two channels",
    )
    parser.add_argument(
        "--audio",
        default="auto",
        choices=["auto", "off"],
        help="send the page's sound to the panel's speaker, so a video played "
        "in the browser is heard where it is watched. 'auto' does it whenever "
        "PulseAudio is there to capture through, and says why when it is not. "
        "Home Assistant's own audio does not come this way and is unaffected: "
        "the board has a media_player of its own",
    )
    parser.add_argument(
        "--browser-arg",
        action="append",
        default=[],
        metavar="FLAG",
        help="an extra command-line flag for the browser, repeatable. The "
        "escape hatch for anything this does not have a setting of its own. "
        "Note that --host-resolver-rules=MAP is NOT a way to choose a DNS "
        "server: it sends a hostname to a given machine, and MAP * sends "
        "every hostname there, dashboard included",
    )
    parser.add_argument(
        "--profile",
        default="",
        metavar="DIR",
        help="keep the browser's profile in this directory, so a site signed "
        "into stays signed in and a banner dismissed stays dismissed. One "
        "directory per panel: Chromium locks a profile and a second browser "
        "pointed at the same one will not start. Empty throws the profile "
        "away on exit, which is what it did before",
    )
    parser.add_argument(
        "--user-agent",
        default="",
        metavar="STRING",
        help="what the browser says it is. Empty, the default, takes its own "
        "and drops the word Headless from it, because a page that is told it "
        "is talking to an automated browser may refuse to serve its real "
        "self -- YouTube says so outright. 'off' leaves it untouched; "
        "anything else is used verbatim",
    )
    parser.add_argument(
        "--keyboard",
        choices=("off", "qwerty", "azerty"),
        default="qwerty",
        help="draw an on-screen keyboard whenever a text field takes focus, so "
        "a search box is not a dead end on a panel with no keys. It appears "
        "only while something is waiting for text and takes no room otherwise",
    )
    parser.add_argument(
        "--blank-after",
        type=float,
        default=300.0,
        metavar="SECONDS",
        help="after this long with the panel asleep, park the page on a blank "
        "one. Stopping the picture does not stop the page -- it goes on "
        "painting and running its timers for a screen nobody can see -- and "
        "only navigating away does. The page is loaded again when the panel "
        "wakes, so the delay is what keeps a short sleep instant. 0 leaves it "
        "running",
    )
    parser.add_argument(
        "--no-touch", action="store_true", help="do not replay the panel's contacts"
    )
    parser.add_argument(
        "--control",
        action="store_true",
        help="read keys from stdin, one per line: \"key ArrowUp\" or "
        "\"home\". This is how the add-on hands over a press from a "
        "telephone's own television remote, which reaches this sender rather "
        "than the board and so needs nothing paired to the panel",
    )
    parser.add_argument(
        "--show-touches",
        action="store_true",
        help="print every contact: where it landed on the panel, where that is "
        "on the page, and what the page has at that point. This is what "
        "answers a tap that opens the wrong thing",
    )
    parser.add_argument(
        "--stats", action="store_true", help="print what is being sent every 5 seconds"
    )
    parser.add_argument(
        "--page-fps",
        action="append",
        default=[],
        metavar="PREFIX=FPS",
        help="the frame limit for one address only. Repeatable, first match "
        "wins. Video is where this matters: full motion makes every picture a "
        "whole panel, and what the board is paying for then is the NUMBER of "
        "whole panels a second, not their size -- so lowering the quality does "
        "not help and lowering this does. A link that asks to be slower means "
        "it, so a touch does not lift it past its own limit either",
    )
    parser.add_argument(
        "--max-rate",
        type=float,
        default=0.0,
        metavar="KIB",
        help="the most a panel is sent a second, in KiB. A busy scene is sent "
        "at a lower quality to stay under it, and the quality climbs back when "
        "the scene gets simpler. 0, the default here, turns it off. Meant for "
        "the ESP32-C6's SDIO link, which throws reads away and stalls for a "
        "third of a second each time full motion goes past about 2.8 MB/s",
    )
    parser.add_argument(
        "--page-rate",
        action="append",
        default=[],
        metavar="PREFIX=KIB",
        help="--max-rate for one address only. Repeatable, first match wins, "
        "0 turns it off for that address",
    )
    parser.add_argument(
        "--page-keep-bar",
        action="append",
        default=[],
        metavar="PREFIX",
        help="a link that keeps its bar while a video plays, matched on the "
        "start of the address the link opened. Without it the bar stands aside "
        "after a few seconds of a video playing with its sound on, and a player "
        "inside a page is put in full screen. For a link used for browsing, "
        "such as a search engine. Repeatable; http keeps it everywhere",
    )
    parser.add_argument(
        "--page-agent",
        action="append",
        default=[],
        metavar="PREFIX=STRING",
        help="what the browser says it is, for one address only. Repeatable, "
        "first match wins, matched on the start of the address. This is what "
        "YouTube's television interface needs -- the interface a panel can be "
        "signed into with a code typed on a phone -- without a panel claiming "
        "to be a television to Home Assistant as well",
    )
    parser.add_argument(
        "--locale",
        default="en-US",
        help="the language the pages are asked for, as a BCP 47 tag -- fr-FR, "
        "de-DE, en-GB. Left to itself the browser sends NO Accept-Language "
        "header at all and reports a language tag no real browser produces, so "
        "every site serves whatever its default is. Measured on the shipped "
        "build: nothing sent, and navigator.languages reading en-US@posix",
    )
    parser.add_argument(
        "--show-media",
        action="store_true",
        help="print a video's playhead and how much it has buffered ahead of "
        "it, every two seconds while it plays. The ordinary media lines only "
        "appear when something goes wrong, which cannot show whether a player "
        "was fetching ahead in the seconds BEFORE it stalled -- and that is "
        "the question every 'the video stops' report comes down to",
    )
    parser.add_argument(
        "--show-changes",
        action="store_true",
        help="with --stats, also name the busiest parts of the screen. Use it "
        "to find the card that never stops redrawing",
    )
    parser.add_argument("--kiosk-mode", action="store_true",
                        help="restrict this panel to its configured HA dashboard")
    args = parser.parse_args()
    if args.relay_input:
        # Workspace (the P4 Launcher's app) decodes every JPEG in software
        # with TJpgDec, so its cost is the area decoded and nothing else:
        # about half a second for a whole 1024x600 panel, against a few
        # milliseconds on the P4's own decoder. So no finished picture (a
        # second whole panel after every change), no dither (bigger JPEGs
        # for a screen it does not help much) and rectangles rather than
        # whole panels unless there are many of them (RELAY_RECT_COST).
        args.no_refine = True
        args.no_dither = True
        if args.rect_cost is None:
            args.rect_cost = RELAY_RECT_COST
        print("Workspace relay: rectangles rather than whole panels, "
              "no finished picture, no dither -- it decodes in software",
              flush=True)
    global OPTIMIZE_JPEG
    OPTIMIZE_JPEG = not args.no_jpeg_optimize
    if not OPTIMIZE_JPEG:
        print("JPEG: standard Huffman tables (--no-jpeg-optimize)", flush=True)
    kiosk = None
    if args.kiosk_mode:
        from kiosk import Kiosk
        if not (args.token or "").strip() or args.no_token or args.not_home_assistant:
            parser.error("Kiosk requires a dedicated non-admin HA token for this panel")
        try:
            kiosk = Kiosk(args.url or "", os.environ.pop("PORTALL_KIOSK_PIN", ""))
        except ValueError as err:
            parser.error(str(err))
        args.profile = args.resume = args.saver = args.downloads = None
        args.page_token = []
        args.token_url = None
        args.alerts = False
        args.no_nav_bar = True
        args.home_gesture = "corner"
        args.home_hold = 5.0
        args.home_corner = 8

    # Chromium rejects the whole startScreencast call for a quality outside
    # this, and the failure surfaces as a page that simply never sends a frame.
    if not 0 <= args.capture_quality <= 100:
        parser.error("--capture-quality must be between 0 and 100")

    if not args.calibrate:
        if not args.url:
            parser.error("--url is required")
        # Checked here rather than left to the browser, which reports a
        # malformed address as a bare navigation failure with the reason
        # buried in a stack trace. The common way to get one is copying a
        # documented line whole -- label included -- into a field that wanted
        # only the value.
        if not args.url.startswith(("http://", "https://")):
            parser.error(
                f"--url must begin with http:// or https://, and this one is "
                f"{args.url!r}. If it starts with something like 'url: ', that "
                f"is the name of the setting and not part of the address: the "
                f"value alone is what goes in."
            )
        if args.no_token:
            args.token = None
        # A token is only what gets past Home Assistant's login screen, and
        # nothing else needs one. Any other page -- a train board, a photo
        # frame, a weather site, something somebody built -- is rendered,
        # diffed and sent by exactly the same code, so leaving --token out is
        # how you ask for one of those. It is not a mistake to refuse.
        #
        # A token of the wrong shape is worth refusing here rather than in the
        # browser. Home Assistant answers a bad one by redirecting to its login
        # page, and all this sender can see of that is a page that is not a
        # dashboard -- so it says to check --url, the scheme and the port, and
        # sends you looking in the one place the fault is not.
        #
        # Two things about the shape are certain and cost nothing to check. It
        # is a JWT, so it has three parts separated by dots. It is signed with
        # HS256, whose signature is 32 bytes, which is 43 base64url characters
        # and never any other number. The way it gets broken is being copied
        # out of the dialog by hand and pasted into a console, which truncates
        # it -- silently, and by a different amount each time.
        # A pasted token picks up spaces and newlines, and one made entirely
        # of them is not a token at all: it is a field somebody meant to leave
        # empty. An add-on's form has no empty state, so that is exactly how a
        # blank arrives -- and refusing it outright is the worst of the three
        # possible answers, because the sender then exits before it opens a
        # browser and the supervisor restarts it for ever. The panel shows
        # nothing, and the log blames a token nobody typed. Treat it as absent
        # and say so: the page is rendered, and a page that turns out to need
        # a login says so on its own screen.
        if args.token is not None and not args.token.strip():
            print(
                "The token is blank, so it is being ignored. A panel showing "
                "Home Assistant needs a real long-lived token; a panel showing "
                "anything else needs none at all.",
                flush=True,
            )
            args.token = None
        if args.token:
            args.token = args.token.strip()
            parts = args.token.split(".")
            if len(parts) != 3:
                parser.error(
                    f"the token is not a JWT: it has {len(parts)} "
                    f"dot-separated parts and a Home Assistant token has "
                    f"three. Copy it again."
                )
            if len(parts[2]) != 43:
                parser.error(
                    f"the token's signature is {len(parts[2])} characters and "
                    f"every Home Assistant token's is 43, so this one was cut "
                    f"or joined while being copied. Consoles do that to a long "
                    f"paste. Copy it in Home Assistant with the dialog's copy "
                    f"button and take it from the clipboard without retyping "
                    f"it: in PowerShell, "
                    f"$env:HA_TOKEN = (Get-Clipboard -Raw).Trim()"
                )

        # A token reached through a link, one per Home Assistant. Split on the
        # FIRST "=" only: a JWT is base64url and carries none, but an address
        # can, and a query string with one in it would otherwise take the
        # token's first character with it.
        pairs = []
        for entry in args.page_token:
            address, sep, token = str(entry).partition("=")
            address, token = address.strip(), token.strip()
            # Never the entry itself in any of these lines. The right-hand
            # side is a long-lived token, and a token in a log is a token
            # leaked: the add-on log is readable from the Home Assistant
            # interface and is the first thing anybody pastes into a forum.
            if not sep or not address or not token:
                # Never fatal either. A token that cannot be read costs one
                # dashboard its login; refusing to start costs the panel every
                # page it has, and the supervisor then restarts it for ever.
                print("Ignoring a --page-token that does not read "
                      "ADDRESS=TOKEN.", flush=True)
                continue
            parts = token.split(".")
            if len(parts) != 3 or len(parts[2]) != 43:
                print(f"Ignoring the token for {address}: a Home Assistant "
                      f"token is three dot-separated parts with a 43-character "
                      f"signature, and this is "
                      f"{len(parts)} part(s) with {len(parts[-1])}. It was cut "
                      f"or joined while being copied.", flush=True)
                continue
            pairs.append((address, token))
        # --no-token means this panel is not showing Home Assistant at all,
        # and that has to reach the links as well -- they are the house's, and
        # a panel opted out of the dashboard should carry none of them.
        args.page_token = [] if args.no_token else pairs

    try:
        from PIL import Image
    except ImportError as err:
        raise SystemExit(f"{err}. Install it: pip install pillow") from err

    # The browser renders at the panel's shape. A quarter turn means the page is
    # taller than it is wide, and the panel is the other way round.
    # What is drawn and sent, which is the panel's size unless the board has
    # been told the host will draw smaller. --width and --height stay the
    # panel's throughout, because that is what a contact is reported in.
    # Zero is how a form with no empty state says "not set", so it means the
    # same as leaving them out.
    if args.render_width == 0:
        args.render_width = None
    if args.render_height == 0:
        args.render_height = None
    if (args.render_width is None) != (args.render_height is None):
        parser.error("--render-width and --render-height go together")
    send_w = args.render_width if args.render_width is not None else args.width
    send_h = args.render_height if args.render_height is not None else args.height
    if send_w > args.width or send_h > args.height:
        parser.error(
            f"--render-width/--render-height {send_w}x{send_h} is larger than "
            f"the panel's {args.width}x{args.height}; the board scales up, not down"
        )

    page_w, page_h = send_w, send_h
    if args.rotate in (90, 270):
        page_w, page_h = send_h, send_w

    transposes = getattr(Image, "Transpose", Image)
    transpose = {
        0: None,
        90: transposes.ROTATE_270,
        180: transposes.ROTATE_180,
        270: transposes.ROTATE_90,
    }[args.rotate]

    # Calibration draws its own targets, so it needs neither a browser nor a
    # token -- which is what makes it the first thing to run on a new board.
    if args.calibrate:
        endpoint = connect_tcp(args.host, args.port)
        try:
            calibrate(
                endpoint, page_w, page_h, send_w, send_h, transpose,
                args.quality,
            )
        finally:
            endpoint.close()
        return

    try:
        import numpy as np
        from playwright.sync_api import sync_playwright
    except ImportError as err:
        raise SystemExit(
            f"{err}. Install the dependencies:\n"
            "    pip install playwright pillow numpy\n"
            "    playwright install chromium"
        ) from err

    # Which page wants which quality. Parsed once here so a typo is a refusal
    # at startup rather than a panel that quietly never changes quality.
    page_quality = []
    for pair in args.page_quality:
        prefix, _, value = pair.partition("=")
        if not prefix or not value.strip().isdigit():
            parser.error(
                f"--page-quality wants an address and a number joined by =, "
                f"like https://www.youtube.com=40, and this one is {pair!r}"
            )
        quality = int(value)
        if not 1 <= quality <= 95:
            parser.error(f"--page-quality {prefix}: {quality} is not between 1 and 95")
        page_quality.append((prefix, quality))

    # And which page wants to be told it is something else. Same shape, same
    # first-match-wins rule, and the one that made it necessary is YouTube:
    # its television interface is what a panel can sign into with a code
    # typed on a phone, and a panel is not a television everywhere else.
    page_fps = []
    for pair in args.page_fps:
        prefix, _, value = pair.partition("=")
        try:
            fps = float(value)
        except ValueError:
            fps = -1.0
        if not prefix or fps <= 0:
            parser.error(
                f"--page-fps wants an address and a number of pictures a "
                f"second joined by =, like https://www.youtube.com=15, and "
                f"this one is {pair!r}"
            )
        page_fps.append((prefix, fps))

    page_rate = []
    for pair in args.page_rate:
        prefix, _, value = pair.partition("=")
        try:
            kib = float(value)
        except ValueError:
            kib = -1.0
        if not prefix or kib < 0:
            parser.error(
                f"--page-rate wants an address and a number of KiB a second "
                f"joined by =, like https://www.youtube.com=2400, and this one "
                f"is {pair!r}"
            )
        page_rate.append((prefix, kib))
    if args.max_rate < 0:
        parser.error("--max-rate cannot be negative")

    page_agent = []
    for pair in args.page_agent:
        prefix, sep, value = pair.partition("=")
        if not prefix or not sep or not value.strip():
            parser.error(
                f"--page-agent wants an address and a user agent joined by =, "
                f"and this one is {pair!r}"
            )
        page_agent.append((prefix, value.strip()))

    interval = 1.0 / args.fps if args.fps > 0 else 0.0
    rect_cost = (
        # From the PANEL, not from what is drawn. The rule protects the board,
        # and the board's cost for a whole picture barely shrinks when the host
        # draws smaller: the decode does, but the accelerator's pass and the
        # write to the display are still panel-sized. Judging by the render
        # size makes the fraction larger, saturates it sooner, and sends whole
        # pictures more often -- measured on one page, 49.9 KiB/s that way
        # against 34.5 this way, which is the opposite of the point.
        rect_cost_fraction(args.width, args.height)
        if args.rect_cost is None
        else args.rect_cost
    )
    # A press lifts the limit to this for a moment, so that what the press
    # started -- most often a whole new dashboard -- does not arrive as a
    # slideshow. Never slower than the standing limit.
    urgent_interval = min(interval, 1.0 / args.urgent_fps) if args.urgent_fps > 0 else 0.0
    if args.stats:
        print(
            f"One rectangle costs {rect_cost:.3f} of a whole panel at "
            f"{send_w}x{send_h}, so anything from "
            f"{int(1.0 / rect_cost) + 1} of them is sent whole"
        )

    # What the panel is waiting through before it shows anything. Every part
    # of this has been slow at some point -- a browser fetching a fresh
    # profile, a page that would not load, and a thirty-second wait for a
    # dashboard element on a page that never had one -- and from the panel all
    # three look identical: a black screen for a while. So it is timed and
    # said out loud, once, at the moment it ends.
    started = time.monotonic()
    with sync_playwright() as playwright:
        view = {"width": page_w, "height": page_h}
        # Settled once, before anything is launched, so both paths below agree
        # and the log says which browser is about to run.
        # Before the browser, because the browser has to be pointed at the
        # sink and a sink that does not exist yet cannot be.
        audio = None
        if args.audio != "off":
            candidate = PageAudio(args.host, 2 if args.stereo else 1)
            if candidate.start():
                audio = candidate

        # Whatever the caller added, after the defaults, so it can override
        # one of them if it means to.
        browser_args = BROWSER_ARGS + list(args.browser_arg)
        if args.browser_arg:
            print("Browser: also " + " ".join(args.browser_arg))
        executable = pick_browser(args.browser)
        if executable:
            print(f"Browser: running {executable}")
        # Playwright puts --mute-audio on every launch and says nothing about
        # it. With it there the capture below reads nothing but zeroes, however
        # loudly the page is playing -- measured, 0.21 RMS inside the page and
        # silence at the sink. Dropped only when the sound is wanted, so a
        # panel with --audio off keeps the quieter browser.
        launch_env = None
        ignore = []
        if audio is not None:
            ignore = ["--mute-audio"]
            launch_env = dict(os.environ, PULSE_SINK=audio.sink)
        # The cleaned user agent goes in at launch, so frames and workers say
        # it too (launch_agent). Not when one was given or "off" was asked:
        # those keep the page-level override, exactly as before.
        launch_as = None if args.user_agent else {}
        if args.profile:
            # A profile on disk, so that what somebody signs into stays signed
            # in. Cookies, local storage and the rest live here instead of in a
            # directory the browser throws away when it exits -- which is why
            # a panel showing YouTube met the consent banner again on every
            # restart, and why signing into anything at all was pointless.
            #
            # One directory per panel, and not negotiable: Chromium locks a
            # profile, and a second browser pointed at the same one refuses to
            # start.
            print(f"Browser: keeping its profile in {args.profile}")
            forget_tabs(args.profile)
            forget_zoom(args.profile)
            context = _launch(
                playwright, executable, args.profile, view, browser_args,
                ignore, launch_env, args.locale, not args.no_touch, launch_as,
                kiosk=kiosk is not None,
            )
        else:
            context = _launch(playwright, executable, None, view, browser_args,
                              ignore, launch_env, args.locale,
                              not args.no_touch, launch_as, kiosk=kiosk is not None)
        if kiosk is not None:
            kiosk.install(context)
        launched = launch_as or {}
        # Installed on the context so it is in every frame of every page,
        # including the ones a site makes for itself and the one that comes
        # back after the page is parked. It is the line that names why a video
        # stopped, which nothing in the log did before.
        context.expose_function(
            "__udispMediaError", lambda what: print(f"Media: {what}")
        )
        context.add_init_script(media_init_js(
            MEDIA_SAMPLE_MS if args.show_media else 0))
        # On the context, so it survives every navigation the panel makes --
        # including the one the corner itself performs.
        context.add_init_script(HOME_HINT_JS)
        # One arrow, one move, on a page that navigates nothing by itself --
        # and a line saying what became of the arrows on each site.
        context.expose_function("__udispNavNote", NavNotes())
        # A tile on the launcher is opened here rather than by the page, so a
        # site's Strict login goes with it. See Follow.
        follow = Follow(args.url)
        context.expose_binding("__udispFollow", follow)
        wall_ready = WallReady(args.url)
        context.expose_binding("__udispWallReady", wall_ready)
        # The bar's star: the profile's Chrome bookmarks, on a page of their
        # own. Counted now so the log says whether there are any to show.
        shelf = Bookmarks(args.profile,
                          (args.locale or "").lower().startswith("fr"))
        if kiosk is None and shelf.start():
            follow.bookmarks = shelf.origin
            try:
                found = shelf.count()
            except Exception:  # noqa: BLE001 - a diagnostic only
                found = 0
            print(f"Bookmarks: {found} in this screen's profile"
                  if args.profile else
                  "Bookmarks: none, this screen keeps no profile")
        # Android's press on Portall's own pages, and on nothing else.
        ripple_origins = set()
        if args.press_ripple:
            ripple_origins = {origin_of(args.url)} | (
                {shelf.origin} if shelf.origin else set())
            context.add_init_script(touch_fx_js(ripple_origins))
        context.add_init_script(SPATNAV_JS)
        # Play, pause and next for whatever plays, from every remote there is.
        context.add_init_script(MEDIA_CONTROL_JS)
        # YouTube TV's format checks, for the larger layout below. The script
        # does nothing on any other page.
        context.add_init_script(youtube_tv_media_init_js(args.show_media))
        # Which requests the page could not make. Silent on a page that works.
        watch_failed_requests(context)
        # The panel's own token first, so a panel that sets one keeps it over
        # the house's for the same dashboard.
        pairs = []
        if args.token:
            pairs.append((args.token_url or args.url, args.token))
        pairs += args.page_token
        # Where Home Assistant is: an address a token belongs to. Its own
        # frontend has its own arrows and needs the whole screen, so the
        # bar's strip is never put above it.
        ha_origins = {origin_of(address) for address, _ in pairs}
        if getattr(args, "not_home_assistant", False):
            # A launcher panel's own token, given no address of its own,
            # names the launcher -- which is not a Home Assistant, and whose
            # Files page wants its bar.
            ha_origins.discard(origin_of(args.url))
        if args.carplay_link and kiosk is None and not args.no_token:
            install_carplay(context, args.carplay_link, ha_origins)
        if ha_origins:
            # Said once, so a bar seen above Home Assistant can be told apart
            # from an add-on that simply has not been updated yet.
            print("Bar: never shown on " + ", ".join(sorted(ha_origins))
                  + " (Home Assistant: its link has a token)")
        if pairs:
            done = install_tokens(context, pairs)
            if len(done) > 1:
                print(f"Tokens installed for {', '.join(done)}")
        # Filled in once the keyboard exists, which is after the page. The
        # binding has to be installed before the page is created so that every
        # frame has it, including ones the page makes later.
        keyboard_holder = {}
        if args.keyboard != "off":
            # On the context, so it survives every navigation the sender makes
            # -- parking the page while the panel sleeps, and bringing it back.
            context.add_init_script(KEYBOARD_INIT_JS)
            # Called from the page whenever focus moves, in whatever frame.
            # It only notes that a look is due: this runs inside Playwright's
            # own dispatch, and calling back into the page from here would be
            # asking it a question while it is in the middle of answering one.
            context.expose_function(
                "__udispFocusChanged",
                lambda: (
                    keyboard_holder["kb"].request_sync(0.0)
                    if "kb" in keyboard_holder
                    else None
                ),
            )
        # A persistent context opens a page itself; a fresh browser does not.
        page = context.pages[0] if context.pages else context.new_page()
        if kiosk is not None:
            kiosk.page = page
        # Every page, the panel's and any a link opens in a new window --
        # a download link often does.
        downloads = Downloads(args.downloads, context)
        downloads.attach(page)
        context.on("page", downloads.attach)
        # Registered after the panel's own page exists, so only the windows a
        # site opens arrive here.
        # Before NewWindows listens, which would take it for a site's tab.
        saver = (Saver(context, args.saver, args.saver_after, page_w, page_h,
                       args.capture_quality)
                 if args.saver and args.saver_after > 0 else None)
        if saver is not None:
            print(f"Screen saver: {args.saver} after "
                  f"{args.saver_after:g}s without a touch")
        # Before NewWindows too, for the same reason.
        alert = (Alert(context, page_w, page_h, args.capture_quality)
                 if args.alerts else None)

        # Only the loopback launcher can request voice-driven home navigation.
        # No second assistant page, capture or compositing layer.
        assistant = None
        assistant_session = AssistantSession()
        if args.assistant and kiosk is None:
            local = urllib.parse.urlsplit(args.assistant)
            if (local.scheme == "http" and local.hostname == "127.0.0.1"
                    and local.username is None and not local.query and
                    not local.fragment and local.path in ("", "/")):
                assistant = AssistantWatch(args.assistant)

        native_airplay=None
        native_airplay_session=NativeAirplaySession()
        if args.native_airplay_home and kiosk is None:
            base=native_airplay_base(args.native_airplay_home)
            if base:
                native_airplay=NativeAirplayWatch(base)
                print("Native AirPlay: watching selected launcher",flush=True)

        def overlaid():
            """Whether a temporary page is being captured instead of the main page."""
            return ((saver is not None and saver.on)
                    or (alert is not None and alert.on))
        windows = NewWindows(page)
        context.on("page", windows)
        # One session for both: an override belongs to the session that set
        # it, so route_agents puts back what present_browser set through it.
        agent_session = context.new_cdp_session(page)
        # YouTube TV drawn at 1920x1080 or more and reduced to the panel.
        # Always, since 4.68.0, where it was the youtube_tv_hd switch: on a
        # panel, the same 60 fps video showed 52 new pictures a second with it
        # and 30 without -- YouTube serves a 1280x800 player a 30 fps format.
        # Every other page keeps the panel's own layout.
        tv_view = YouTubeTVView(page, page_w, page_h,
                                media_diagnostics=args.show_media)
        user_agent = present_browser(
            agent_session, page, args.keyboard != "off",
            args.user_agent, launched.get("used"),
        )
        # Before any navigation: the very first request for an address is the
        # one that decides what is served for it.
        if page_agent:
            route_agents(page, page_agent, agent_session,
                         user_agent or launched.get("used"))
            # The header settles what the SERVER does; this settles what the
            # page's own scripts read. Done as an init script rather than by
            # setting the override when the address is noticed, because by
            # then the page is already running -- and because there is then no
            # race between the loop seeing the address and the page asking.
            context.add_init_script(
                "(() => { const rules = " + json.dumps(page_agent) + ";"
                " const here = location.href;"
                " for (const r of rules) { if (here.startsWith(r[0])) {"
                "   Object.defineProperty(navigator, 'userAgent',"
                "     {get: () => r[1], configurable: true});"
                # A television's browser has no userAgentData either: the
                # brands this one would answer with are a desktop Chrome's.
                "   if (!/Chrome\\//.test(r[1]))"
                "     Object.defineProperty(navigator, 'userAgentData',"
                "       {get: () => undefined, configurable: true});"
                "   break; } } })();"
            )
            for prefix, agent in page_agent:
                print(f"Agent: {prefix[:48]} is told {agent[:48]}...")
        if tv_view is not None:
            before_agent = BEFORE_GOING[0]

            def prepare_tv_view(url):
                if before_agent is not None:
                    before_agent(url)
                tv_view.reconcile(url)

            BEFORE_GOING[0] = prepare_tv_view
        report_media(page)
        if user_agent is not None:
            # The other half of the same tell. A page that reads one usually
            # reads the other.
            context.add_init_script(
                "Object.defineProperty(navigator, 'webdriver', "
                "{get: () => undefined});"
            )
        browser_ready = time.monotonic() - started
        print(
            f"Opening {args.url} at {page_w}x{page_h}"
            + ("" if args.token else " (no token, so this is not treated as "
                                     "Home Assistant)")
        )
        # A page that will not open is a reason to wait, not a reason to end.
        # Ending means the add-on throws the browser away and starts the whole
        # thing again, which fixes nothing a retry would not and costs the
        # panel everything it was showing. After a few tries the loop starts
        # anyway: the browser's own error page is at least a picture, and a
        # sleep and a wake will navigate again.
        # Three tries and no more. Retrying at all is for the add-on starting
        # with the house, before the network is up; past that the page is not
        # coming, and every extra wait here is a panel that has not even been
        # connected to yet, because that happens below.
        for attempt in range(3):
            if open_page(page, args):
                break
            wait = min(5 * 2 ** attempt, 20)
            print(f"Trying {args.url} again in {wait}s")
            page.wait_for_timeout(wait * 1000)
        else:
            print(
                f"Warning: {args.url} would not open. Carrying on, so the "
                f"panel shows what the browser has and a wake tries again."
            )
        if kiosk is not None and not kiosk.allowed(page.url):
            raise RuntimeError("Kiosk dashboard could not be opened; check URL and dedicated token")
        print(f"Ready {time.monotonic() - started:.1f}s after starting "
              f"({browser_ready:.1f}s of it the browser)")
        # Back to the page the panel was on, when the last run ended a moment
        # ago without being asked to: the browser stopped under it. Coming
        # back to the launcher instead was reported as the panel "qui revient
        # sur le launcher" -- from a site that had nothing wrong with it.
        # Through the panel's own page first, so its history is the one a
        # tile would have made and the bar's back and home stay in the link.
        resumed = Resume(args.resume, args.url)
        back_to = resumed.take()
        if back_to:
            print(f"Resume: the last run stopped {back_to[1]:.0f}s ago on "
                  f"{back_to[0][:80]} -- going back there")
            go_to(page, back_to[0])
        if "/auth/authorize" in page.url:
            print(
                "Warning: Home Assistant is asking to log in, so the token was "
                "not accepted. Check --url points at the same address the token "
                "was created on, scheme and port included."
                if args.token
                else "Warning: this page went to a Home Assistant login screen. "
                "It needs a token: pass --token, or set HA_TOKEN."
            )

        touch_map = TouchMap(
            page_w,
            page_h,
            args.width,
            args.height,
            args.rotate if args.touch_rotate is None else args.touch_rotate,
            args.touch_mirror_x,
            args.touch_mirror_y,
        )
        keyboard = (
            None
            if args.keyboard == "off" or args.no_touch
            else Keyboard(page, page_w, page_h, args.keyboard, space=tv_view)
        )
        if keyboard is not None:
            keyboard_holder["kb"] = keyboard
            # A page can arrive with a field already focused.
            keyboard.request_sync(0.5)
        corner_fraction = min(0.40, max(0.02, args.home_corner / 100.0))
        # Back, reload and home on the glass, inside a link. See NavBar.
        bar = (None if args.no_touch or args.no_nav_bar
               else NavBar(page_w, page_h))
        # The page's last picture and what the strip looked like on it, so a
        # button going down can be shown without waiting for the page.
        last_shot = None
        composed_look = None
        # Notifications from Home Assistant, drawn over the picture, and what
        # was drawn on the last one made (see Toasts).
        toasts = Toasts(page_w, page_h)
        composed_toast = ()

        def set_strip(want, restart=True):
            """Give the bar its strip above the page, or take it away.

            Before a navigation the loop knows is coming when it can, so the
            new page is laid out at its size once rather than twice: done
            after, it cost the first picture of a link about 25 ms.
            """
            nonlocal previous, pending, image, last_shot, composed_look
            if bar is None or want == bar.shown:
                return
            bar.shown = want
            strip = bar.height if want else 0
            try:
                if tv_view is not None:
                    tv_view.set_view(page_w, page_h - strip)
                else:
                    page.set_viewport_size({"width": page_w,
                                            "height": page_h - strip})
            except Exception as err:  # noqa: BLE001
                print(f"Bar: the page could not be made room for ({err})")
            if injector is not None:
                injector.set_strip(strip)
            if keyboard is not None:
                keyboard.set_view(page_h - strip)
                if tv_view is not None and keyboard.visible:
                    keyboard._show()
            # A page of another height: nothing of the last picture is worth
            # diffing against or showing.
            previous = pending = image = None
            last_shot = composed_look = None
            if restart:
                capture.restart()
        def compose(picture):
            """The panel's picture from one of the page's: the strip, the turn.

            One place for it, because the screencast's frames and the finished
            picture must come out laid the same way, or the finished one would
            land a strip's height off.
            """
            nonlocal composed_look, composed_toast
            # A JPEG frame already arrives as RGB, and convert() to the mode
            # a picture is already in still copies the whole of it -- 1.8 ms
            # a frame for nothing.
            if picture.mode != "RGB":
                picture = picture.convert("RGB")
            top = 0
            if (bar is not None and bar.shown
                    and not overlaid()):
                # The page is the strip's height shorter than the panel, and
                # the strip goes above it.
                body = (page_w, page_h - bar.height)
                if picture.size != body:
                    picture = picture.resize(body, Image.BILINEAR)
                whole = Image.new("RGB", (page_w, page_h))
                whole.paste(bar.picture(), (0, 0))
                whole.paste(picture, (0, bar.height))
                picture = whole
                composed_look = bar.look()
                top = bar.height
            composed_toast = toasts.look()
            if composed_toast:
                # Below the strip, so its buttons stay where a hand expects
                # them; on a copy, because the picture handed in may be one
                # this loop keeps.
                if top == 0:
                    picture = picture.copy()
                picture = toasts.draw(picture, top)
            if transpose is not None:
                picture = picture.transpose(transpose)
            if picture.size != (send_w, send_h):
                picture = picture.resize((send_w, send_h), Image.BILINEAR)
            return picture

        refine_said = set()
        # The colour depth the panel draws in: 16 until the board says 24
        # ('C' on the return channel), because every panel before it could
        # say anything was 16.
        panel_depth = 16

        def refine_picture(quality, soft):
            """The finished picture: (rectangles, picture) or None.

            Captured without loss and encoded in full colour (4:4:4) at the
            panel's own quality -- not the one motion pushed down to -- but
            only where the panel was sent something soft since the last one,
            `soft` being that mask of tiles. Everything else on the glass is
            already sharp, and resending it cost a whole panel after every
            pause: 160 to 290 KiB on the link, a whole decode on the board, and
            a loop held for up to 277 ms -- the slowdown reported after 4.46.
            A picture over --refine-bytes would be dropped by the board, so it
            is tried lower, then with the colour halved, and left out if it
            still does not fit. Each refusal is said once.

            The rectangles are (x, y, w, h, payload); the picture is the whole
            of what the panel now shows, kept for a panel that needs it all
            again.
            """
            rectangles = tile_rectangles(soft, send_w, send_h)
            if not rectangles:
                return None
            rectangles = choose_rectangles(rectangles, send_w, send_h, rect_cost)
            data = capture.screenshot()
            if data is None:
                if "shot" not in refine_said:
                    refine_said.add("shot")
                    print("Sharp: the browser would not hand over a still "
                          "picture, so the panel keeps the moving ones",
                          flush=True)
                return None
            try:
                picture = compose(Image.open(io.BytesIO(data)))
            except Exception as err:  # noqa: BLE001 - an accessory
                print(f"Sharp: the still picture could not be read ({err})",
                      flush=True)
                return None
            # Full colour only on a width the board can lay out: its decoder
            # rounds a 4:4:4 picture's rows up to 8 pixels and a 4:2:0 one's
            # to 16 (ESP-IDF's jpeg_parse_marker.c, mcux = hi * 8), and the
            # board steps through the decoded rows 16 at a time whatever was
            # sent. A rectangle whose width is not a multiple of 16 -- the
            # panel's own edge on a Waveshare 7B drawn portrait, 600 wide --
            # would land 8 pixels off per row, so it keeps the colour halved.
            # The capture is still lossless and at the panel's own quality,
            # which is most of the gain.
            if any(w % 16 for _, _, w, _ in rectangles) \
                    and "width" not in refine_said:
                refine_said.add("width")
                print(f"Sharp: {send_w} pixels wide is not a multiple of 16, "
                      f"so the finished picture keeps the colour halved at "
                      f"that edge; the panel lays out a full-colour one 8 "
                      f"pixels off per row there", flush=True)
            full = any(w % 16 == 0 for _, _, w, _ in rectangles)

            def encode(source, q, halve):
                out, total = [], 0
                for x, y, w, h in rectangles:
                    buffer = io.BytesIO()
                    source.crop((x, y, x + w, y + h)).save(
                        buffer, format="JPEG", quality=max(1, min(95, q)),
                        subsampling=2 if halve or w % 16 else 0,
                        optimize=OPTIMIZE_JPEG)
                    payload = buffer.getvalue()
                    out.append((x, y, w, h, payload))
                    total += len(payload)
                return out, total

            # A panel drawing in 16 bits shows a dark gradient -- a button, a
            # blurred wallpaper -- as bands, one per step of its 32 levels of
            # red and blue. A dither hides them, and it only survives the JPEG
            # at a high quality in full colour, so it is tried first and only
            # there; past that, the plain ladder.
            if (full and panel_depth == 16 and not args.no_dither
                    and quality >= DITHER_MIN_QUALITY):
                dithered = dither_565(picture)
                for q in sorted({quality, DITHER_MIN_QUALITY}, reverse=True):
                    out, total = encode(dithered, q, False)
                    if total <= args.refine_bytes:
                        if "dither" not in refine_said:
                            refine_said.add("dither")
                            print("Sharp: this panel draws in 16 bits, so the "
                                  "finished picture is dithered to hide the "
                                  "bands in its gradients; color_depth: 24 "
                                  "on the board's display removes them "
                                  "altogether", flush=True)
                        return out, dithered
                if "undithered" not in refine_said:
                    refine_said.add("undithered")
                    print(f"Sharp: dithered, the finished picture weighs more "
                          f"than --refine-bytes ({args.refine_bytes}), so it "
                          f"goes without; raise max_frame_bytes on the board "
                          f"and this with it", flush=True)
            tries = ((quality, False), (quality - 10, False),
                     (quality - 20, False), (quality, True))
            if not full:
                tries = ((quality, True), (quality - 10, True),
                         (quality - 20, True))
            for q, halve in tries:
                out, total = encode(picture, q, halve)
                if total <= args.refine_bytes:
                    if (q, halve) != tries[0] and "fit" not in refine_said:
                        refine_said.add("fit")
                        print(f"Sharp: the finished picture weighs more than "
                              f"--refine-bytes ({args.refine_bytes}) at "
                              f"quality {quality}"
                              + (" in full colour" if not tries[0][1] else "")
                              + f", so it goes at {q}"
                              + ("" if halve == tries[0][1] else
                                 " with the colour halved"),
                              flush=True)
                    return out, picture
            if "big" not in refine_said:
                refine_said.add("big")
                print(f"Sharp: even halved, the finished picture is over "
                      f"--refine-bytes ({args.refine_bytes}); raise "
                      f"max_frame_bytes on the board and this with it",
                      flush=True)
            return None

        # Asked for the page's history the first time the bar is pressed.
        nav_session = None
        # History entries a link was opened from, when that was another link.
        links_left = set()

        def link_start():
            """The address the link now showing opened, or None.

            The first web page after the panel's own one, on a launcher or a
            dashboard alike -- unlike the bar's home, which on a dashboard is
            the dashboard -- since what is asked is which link this is.
            """
            nonlocal nav_session
            try:
                if nav_session is None:
                    nav_session = page.context.new_cdp_session(page)
                entries, current, start = link_history(
                    nav_session, args.url, links_left)
            except Exception:  # noqa: BLE001 - mid-navigation
                return None
            for entry in entries[start or 0:current + 1]:
                if (entry.get("url") or "").startswith(("http:", "https:")):
                    return entry["url"]
            return None

        # The bar stands aside while a video plays. See Immersive.
        immersive = (None if bar is None
                     else Immersive(args.page_keep_bar))
        # Addresses whose page was looked at and found not to be Home
        # Assistant, so they are not asked again.
        not_ha_origins = set()
        injector = (
            None if args.no_touch
            else Injector(page, touch_map, keyboard, page_w, page_h,
                          corner_fraction, args.home_hold,
                          max(0.0, args.press_hold) / 1000.0, bar,
                          glide=args.glide, space=tv_view,
                          gesture=args.home_gesture)
        )
        if injector is not None:
            injector.verbose = args.show_touches
            injector.ripple_origins = ripple_origins
        # Shown when a page arrives and while a finger is held there, so the
        # gesture is discoverable by somebody who was never told about it. It
        # cannot be a button: a panel has no Back button and a site playing
        # full screen swallows whatever the page is given, which is why the
        # gesture is decided in the sender. So the mark is decoration over the
        # place the sender is already testing.
        # What is being encoded at right now, and the address it belongs to.
        # Both only move when --page-quality is in use.
        send_quality = args.quality
        quality_url = None
        # The byte rate, and what it is at on this page. See RateControl.
        rate = RateControl(args.max_rate)
        if args.max_rate > 0:
            print(f"Rate: at most {args.max_rate:g} KiB/s, the quality coming "
                  f"down from {args.quality} on scenes that would pass it",
                  flush=True)
        # The panel's own limits, to return to when a page asks for nothing.
        base_interval, base_urgent = interval, urgent_interval
        hint = (None if args.no_touch or kiosk is not None
                else HomeHint(page, page_w, page_h, corner_fraction,
                              space=tv_view, gesture=args.home_gesture))
        if injector is not None:
            print(f"{injector.describe()}, settle {settle_ms()}ms")
        hint_until = time.monotonic() + HOME_HINT_SECONDS
        # Set when the corner has just brought the panel home, cleared by the
        # first picture that goes out afterwards.
        home_pending = None
        # Set when the launcher has just been asked for, until its wallpaper is
        # on screen or WALL_WAIT_S has gone (see WallReady).
        wall_wait = None
        # Whatever started this sender can press a key too. Only when asked
        # for: without the option stdin is left exactly as it was, so a hand
        # run in a terminal is untouched.
        control = Control() if args.control else None
        # Set when that picture has been handed to the writer, cleared when the
        # writer says it has gone. Everything up to here is this machine; past
        # here is the wire and the board.
        home_written = None
        # The gesture's own pieces, kept so the end can report ONE figure: the
        # time from the finger landing to the picture leaving for the panel.
        # That is the number somebody with a stopwatch is measuring, and until
        # now the log only ever offered its parts separately.
        home_held = None
        home_at = None
        # Set when the board asks for the way back itself rather than a finger
        # asking for it on the glass.
        asked_home = False
        # A link to open, asked for by voice through the add-on.
        asked_open = None
        # Whether asked_open came from a tile tapped on the launcher rather
        # than from a voice: a tap opens it straight away (go_to), a voice
        # goes through the face first (open_link).
        tapped = False
        # A tap on the bookmarks page rather than on the launcher (see Follow).
        from_shelf = False
        capture = Screencast(page, page_w, page_h, args.capture_quality,
                             space=tv_view)
        # Whether the last turn captured as a film (video_fast_profile), so
        # the log says when that starts and stops rather than leaving it to
        # be guessed from the loop rate.
        film = False
        tv_generation = tv_view.generation if tv_view is not None else 0
        # The panel's page's own screencast. `capture` is the saver's while
        # the screen saver shows, and this is what it goes back to.
        main_capture = capture
        # When the page last made a sound, which keeps the saver away.
        heard_at = 0.0
        if args.freeze_animations:
            capture.freeze_animations()
        frame_id = 0
        # The newest rendering, kept across connections: a panel that comes back
        # needs a whole picture, and the browser will not send another frame
        # until something on the page moves.
        image = None
        current = None
        # The finished picture: which state of the panel it finishes, and its
        # bytes, so a whole panel owed again -- the thirty-second redraw, a
        # reconnection -- goes out sharp rather than as the soft frame. The
        # state is a count of pictures that actually CHANGED something, not
        # the frame object: a browser hands over an identical frame now and
        # then (a capture can cause one), and counting those would finish the
        # same still screen again every half second.
        changes = 0
        refined_for = None
        # The whole of what the panel shows once finished, and its JPEG, made
        # only when a panel needs everything again (a reconnection, the
        # thirty-second redraw) with nothing new to show.
        refined_image = None
        refined_payload = None
        # The tiles sent soft since the last finished picture: only those are
        # sent again sharp. Everything else on the glass already is.
        soft = None
        # The last touch, key or request, whatever the screen saver does.
        last_input = 0.0
        # When something last changed on the panel, which is what "still"
        # is measured from.
        last_change = 0.0
        # How often each tile has been in a rectangle, for --show-changes.
        heat = np.zeros(
            ((send_h + TILE - 1) // TILE, (send_w + TILE - 1) // TILE),
            dtype=np.int32,
        )

        # One pass per connection: losing the panel waits for it to come back
        # rather than ending, so this can be left running as a service.
        while True:
            endpoint = connect_tcp(args.host, args.port)
            if args.relay_input:
                # Before the writer exists, so it is the first thing on the
                # wire; Workspace sends no touch until it has it.
                endpoint.write(build_relay_input())
                print("Asked the Workspace relay to send its touches")
            audio_endpoint = (try_connect_audio(args.host, args.audio_port)
                              if audio is not None and 0 < args.audio_port <= 65535
                              and args.audio_port != args.port else None)
            writer = PanelWriter(endpoint, audio_endpoint)
            writer.audio_explicit = args.relay_input
            if audio is not None:
                writer.audio_channels = audio.channels
                writer.audio_rate = audio.rate
            previous = None
            last_full = 0.0
            rectangles_sent = 0
            bytes_sent = 0
            blocked = 0.0
            # A stutter is a tail, and an average over five seconds hides a
            # tail completely: a panel that freezes for half a second every
            # three still reports a healthy mean. These two are what a stutter
            # actually looks like -- the longest a picture went unsent, and
            # the longest a single turn of the loop took, which localises it.
            worst_gap = 0.0
            worst_turn = 0.0
            turn_at = time.monotonic()
            pictures = 0
            # Pictures thrown away because the last one had not finished
            # going out. This is the loop declining to queue behind a panel
            # that is behind, and it is the intended behaviour rather than a
            # fault -- but a large number means the link, not the sender, is
            # what sets the frame rate.
            skipped = 0
            loops = 0
            pending = None
            fulls = 0
            sharpened = 0
            # The crossfade into a full-screen video (FADE_S): what the panel
            # showed when it began, the last blend it was sent, when the
            # first blend went (None until a picture of the new page is in
            # hand), the Immersive moves already answered, and a count.
            fade_from = fade_last = fade_start = None
            fade_moves = 0
            faded = 0
            last_send = 0.0
            last_sent = time.monotonic()
            # Assumed awake until the panel says otherwise; it announces its
            # state as soon as a sender connects, so this is only the first
            # instant.
            awake = True
            # The last touch, key or request, which the screen saver counts
            # from; and whether the rest of the touch that took it down is
            # still to be dropped.
            idle_since = time.monotonic()
            swallow_touch = False
            # Whether a finger was on the glass at the end of the last turn,
            # so a report can be told to be a landing (see Toasts).
            finger_down = False
            # When it went dark, and whether the page has been let go of.
            asleep_since = 0.0
            parked = False
            # Until when a press has the frame limit raised for it. Everything
            # painted before the press is dropped when it lands, so there is no
            # question of the window covering a picture that predates it.
            urgent_until = 0.0
            stats_at = time.monotonic()
            try:
                while True:
                    # Pump the browser's events -- this is the only place the
                    # screencast frames arrive -- on a short beat, not on the
                    # frame interval. Waiting a whole interval before looking
                    # means a change that landed a millisecond after the last
                    # look sits untouched for the rest of it, which is most of
                    # what "the animation is sluggish" is made of. The interval
                    # still caps how often anything is sent, below.
                    # A dark panel needs none of that beat. Nothing is
                    # being sent to it, and the only thing worth hearing is
                    # the byte that says it woke up -- which is read once a
                    # turn whatever the turn costs. The beat itself is not
                    # free: every one of them is a round trip through the
                    # browser's protocol, and at eight milliseconds that is a
                    # hundred and twenty-five a second for nothing.
                    #
                    # Faster while a new page is on its way and nothing of it
                    # has been sent. A frame that arrives during the wait is
                    # only looked at when the wait ends, so the eight
                    # milliseconds were most of what stood between a tapped
                    # link's first paint and the panel. It lasts from the
                    # navigation to the first picture of it, a few tens of
                    # milliseconds, so it costs nothing worth counting.
                    # And while a tap is held down: a launcher tile hands its
                    # address over on pointerdown, and that call is only
                    # heard at the end of a wait.
                    hurry = home_pending is not None or (
                        injector is not None and injector.pressing)
                    fast_video = video_fast_profile(
                        page.url, interval,
                        awake=awake, main=capture is main_capture,
                        overlay=overlaid(), waiting=wall_wait is not None)
                    if fast_video != film:
                        film = fast_video
                        print("Capture: film pace, two frames ahead, for "
                              f"{page.url[:70]}" if film else
                              "Capture: ordinary pace", flush=True)
                    page.wait_for_timeout(
                        (NEW_PAGE_PUMP_MS if hurry else
                         VIDEO_PUMP_MS if fast_video else PUMP_MS)
                        if awake else SLEEP_PUMP_MS)
                    started = time.monotonic()
                    if tv_view is not None:
                        tv_view.reconcile()
                        if tv_generation != tv_view.generation:
                            tv_generation = tv_view.generation
                            main_capture.restart()
                            if not overlaid():
                                previous = pending = image = None
                                last_shot = composed_look = None
                                refined_image = refined_payload = None
                                refined_for = None
                            if hint is not None:
                                hint.forget()
                    if awake:
                        worst_turn = max(worst_turn, started - turn_at)
                    turn_at = started

                    # Stopping the picture does not stop the page. Measured
                    # with the screencast stopped and the panel dark: 59.8
                    # animation frames a second and 20 timer callbacks a
                    # second, still being painted and run for a screen nobody
                    # can see. Neither of the obvious levers touches it --
                    # 58.5 with the renderer throttled twentyfold, 59.8 with
                    # the page declared frozen through the lifecycle API --
                    # and navigating away is the only thing that does: 0.0 and
                    # 0.0. So a panel that has been dark for a while gives its
                    # page up altogether, and the server stops paying for it.
                    #
                    # The delay is the whole design. A panel woken inside it
                    # comes back instantly because nothing was given up; only
                    # one left dark long enough that nobody is about to look
                    # at it pays the reload. And what it pays is not a black
                    # screen: the board still holds the last picture it was
                    # sent, so the wait shows a stale dashboard rather than
                    # nothing.
                    if (args.blank_after and not awake and not parked
                            and started - asleep_since >= args.blank_after):
                        print("Panel asleep, letting the page go")
                        if keyboard is not None:
                            keyboard.forget()
                        try:
                            page.goto("about:blank", wait_until="domcontentloaded")
                            parked = True
                        except Exception as err:  # noqa: BLE001
                            # Try again after another delay rather than on
                            # every turn of the loop.
                            print(f"Could not park the page ({err})")
                            asleep_since = started

                    # Asked before the frame is taken, because it gates
                    # both what is decoded and what is sent -- and because it
                    # raises whatever the writer thread hit, so a lost socket
                    # still reaches the reconnect below.
                    # Sound first, and every turn: it goes into its own queue
                    # and out between rectangles, so it never waits behind a
                    # picture. A panel that is asleep is sent none of it.
                    if audio is not None:
                        # A camera alert cuts the page's sound for as long as
                        # it shows -- asked for as the simplest of the three
                        # ways to treat a film playing underneath. Read off
                        # the alert every turn rather than set where it opens
                        # and closes, because it closes in four places and
                        # one forgotten would leave the page silent for good.
                        hush = alert is not None and alert.on
                        if hush != audio.hushed:
                            audio.hushed = hush
                            print("Alert: the page's sound is cut while it "
                                  "shows" if hush else
                                  "Alert: the page's sound is back")
                    if audio is not None and awake:
                        held = audio.held
                        for block in audio.take():
                            writer.offer_audio(block)
                            heard_at = started
                        if audio.held != held:
                            # Still playing, only not heard: the screen saver
                            # must not come up over it once the alert is gone.
                            heard_at = started

                    # Coming home to the launcher: its pictures wait for its
                    # wallpaper (WallReady). Then the page as it stands is
                    # fetched, since the frame in hand may still be the one
                    # painted before the picture, and the page will not paint
                    # again once it has it.
                    if wall_wait is not None and (
                            wall_ready.said or started >= wall_wait):
                        if wall_ready.said and wall_ready.has_wall:
                            fetch = getattr(capture, "fetch_now", None)
                            if fetch is not None:
                                fetch()
                        elif not wall_ready.said:
                            print(f"Home: the wallpaper was not on screen "
                                  f"after {WALL_WAIT_S:g}s, showing the "
                                  f"launcher anyway", flush=True)
                        wall_wait = None
                    if kiosk is not None:
                        kiosk.tick(awake)
                        if (kiosk.reload_required or
                                (not parked and not kiosk.allowed(page.url))):
                            kiosk.reload_required = False
                            if not open_page(page, args) or not kiosk.allowed(page.url):
                                raise RuntimeError("Kiosk could not restore dashboard")
                            parked = False
                            previous = pending = image = None
                            last_shot = composed_look = None
                            refined_image = refined_payload = refined_for = None
                            if keyboard is not None:
                                keyboard.forget()
                            if injector is not None:
                                injector.release()
                            capture.restart()
                            continue
                    free = writer.ready()
                    frame = capture.take()
                    if frame is not None:
                        # A finished picture thrown away because the panel had
                        # not finished taking the one before it. This is the
                        # link setting the frame rate, and it is the intended
                        # behaviour -- the loop declines to queue rather than
                        # stopping to wait -- but it is the number that says so.
                        if pending is not None and not free:
                            skipped += 1
                        pending = frame
                    # Inside the window that a press opens, the faster limit.
                    # Nothing needs to be said about which frame the press
                    # belongs to any more: the press threw away everything that
                    # had been painted before it, so every frame that arrives
                    # from here is one that answers it.
                    # What THIS page asks for. One lookup per turn, and only
                    # when somebody configured any: page.url is local to
                    # Playwright rather than a round trip, but a comparison
                    # nobody needs is still a comparison.
                    if page_quality or page_fps or page_rate:
                        here = page.url
                        if here != quality_url:
                            quality_url = here
                            if page_quality:
                                wanted = quality_for(here, page_quality,
                                                     args.quality)
                                if wanted != send_quality:
                                    send_quality = wanted
                                    print(f"Quality: {send_quality} for "
                                          f"{here[:70]}", flush=True)
                            if page_rate:
                                kib = rate_for(here, page_rate)
                                kib = args.max_rate if kib is None else kib
                                if kib * 1024.0 != rate.rate:
                                    rate = RateControl(kib)
                                    print(f"Rate: {kib:g} KiB/s for "
                                          f"{here[:70]}" if kib > 0 else
                                          f"Rate: no limit for {here[:70]}",
                                          flush=True)
                            if page_fps:
                                want = fps_for(here, page_fps)
                                if want is None:
                                    interval, urgent_interval = (base_interval,
                                                                 base_urgent)
                                else:
                                    # A link that asks to be slower means it,
                                    # so the window a press opens does not lift
                                    # it past its own limit -- which on a video
                                    # would put the stutter straight back.
                                    interval = urgent_interval = 1.0 / want
                                    print(f"Frames: {want:g}/s for {here[:70]}",
                                          flush=True)
                    limit = urgent_interval if started < urgent_until else interval
                    # Hold the newest frame back until the send rate allows it.
                    # Nothing is lost by waiting: take() only ever returns the
                    # latest, so a frame held here is replaced rather than
                    # queued.
                    shot = None
                    # The byte budget last, so it is asked only about a
                    # picture that would otherwise go -- see RateControl.
                    if (pending is not None and free and wall_wait is None
                            and started - last_send >= limit
                            and rate.allows(started)):
                        shot, pending = pending, None
                        # Keep to the SCHEDULE, not to the turn that happened
                        # to notice the picture. The loop looks every fifteen
                        # milliseconds or so, so restarting the interval from
                        # `started` rounded every one of them up to the next
                        # turn: 33 ms became about 42, and --fps 30 delivered
                        # 23.6 pictures a second to a panel that never once
                        # made it wait. Measured against the same page and a
                        # fake panel that takes everything: 23.6 -> 29.4 at
                        # --fps 30, 13.9 -> 15.0 at --fps 15, worst gap no
                        # longer. A turn late by more than a whole interval --
                        # a page that stood still, a panel that was busy --
                        # starts a fresh schedule, or the time it missed would
                        # come back as a burst.
                        last_send = (last_send + limit
                                     if started - last_send < 2 * limit
                                     else started)
                    toasts.tick(started, awake)
                    if shot is not None:
                        last_shot = shot
                    elif (bar is not None and bar.shown and free
                            and not overlaid()
                            and last_shot is not None
                            and bar.look() != composed_look):
                        # A button went down or came up, or the address
                        # changed, and the page painted nothing new: the
                        # strip is ours, so the picture is made again from
                        # the page's last one rather than waited for.
                        shot = last_shot
                    elif (free and awake and last_shot is not None
                            and toasts.look() != composed_toast):
                        # A notification came or went, and the page painted
                        # nothing new: the same, for the same reason.
                        shot = last_shot

                    # Ask for another picture only once there is somewhere to
                    # put it. Holding the acknowledgement back is what stops
                    # the browser painting frames this loop would only throw
                    # away -- see Screencast.request.
                    #
                    # How early matters, and one pump was far too early to be
                    # early enough. A paint and an encode take twenty to forty
                    # milliseconds and the pump is eight, so the picture landed
                    # after the deadline it was meant for and went out on the
                    # next one: measured on a page that never settles, 20.9
                    # pictures a second reaching the panel at --fps 30 against
                    # 26.3 from the sender that acknowledged freely. That is
                    # the whole of "the old one was smoother on video". Asking
                    # a measured paint-time ahead instead keeps one picture in
                    # flight and no more.
                    # With a margin over the average, because being late by a
                    # little costs a whole interval and being early costs
                    # nothing but a picture waiting a few milliseconds in hand.
                    lead = min(max(capture.lead * 1.5, PUMP_MS / 1000.0), limit)
                    if pending is None and started - last_send >= limit - lead:
                        # Re-evaluate after navigation / overlay reconciliation.
                        fast_video = video_fast_profile(
                            page.url, interval,
                            awake=awake, main=capture is main_capture,
                            overlay=overlaid(), waiting=wall_wait is not None)
                        capture.request(eager=hurry or started < urgent_until,
                                        slots=2 if fast_video else 1)

                    if shot is not None:
                        image = compose(Image.open(io.BytesIO(shot)))
                        current = np.asarray(image)

                    stale = started - last_full >= FULL_REDRAW_SECONDS
                    # Nothing to send until the browser has produced something.
                    # After that, a new frame is a reason to send, and so is a
                    # panel that has just reconnected and knows nothing. A
                    # sleeping one is never a reason: only the heartbeat below
                    # goes out, which is enough to hold the connection open.
                    want_send = awake and image is not None and (
                        shot is not None or previous is None or stale
                    )
                    # Nothing is queued behind a panel that is behind. Skipping
                    # here rather than after the encode also saves the encode,
                    # and leaving `previous` alone means the next picture is
                    # diffed against the last one actually SENT -- so a skipped
                    # frame costs nothing but itself.
                    if want_send and not free:
                        want_send = False
                    if fade_from is not None and (
                            not awake or overlaid() or immersive is None
                            or not immersive.active
                            or (image is not None
                                and image.size != fade_from.size)):
                        # The video left, the screen went dark, something
                        # covered it: the fade has nothing left to join.
                        fade_from = fade_last = fade_start = None
                    if fade_from is not None:
                        # The crossfade into a full-screen video (FADE_S).
                        # Nothing else goes out while it runs: every picture
                        # is a whole blend, at the frame limit, even when the
                        # page paints nothing new.
                        want_send = False
                        # Spaced by what was SENT, not by the schedule a frame
                        # is released on: a blend needs no new frame, and the
                        # two clocks together put pairs 10 ms apart.
                        if (image is not None and free
                                and started - last_sent >= limit
                                and rate.allows(started)):
                            if fade_start is None:
                                # The first blend one interval in, so it is
                                # not a picture of what is already there.
                                fade_start = started - limit
                            share = (started - fade_start) / args.fade
                            if share >= 1.0:
                                # The end: the page itself, whole, by the
                                # ordinary path, and diffed from from there.
                                fade_from = fade_last = fade_start = None
                                previous = None
                                want_send = True
                            else:
                                blended = Image.blend(fade_from, image, share)
                                buffer = io.BytesIO()
                                blended.save(buffer, format="JPEG",
                                             quality=rate.quality(send_quality),
                                             optimize=OPTIMIZE_JPEG)
                                payload = buffer.getvalue()
                                writer.offer([build_header(send_w, send_h,
                                                           len(payload),
                                                           frame_id)
                                              + payload])
                                rate.note(len(payload), started - last_sent,
                                          limit, send_quality, now=started)
                                frame_id = (frame_id + 1) & 0x3FF
                                bytes_sent += len(payload)
                                rectangles_sent += 1
                                fulls += 1
                                faded += 1
                                if pictures:
                                    worst_gap = max(worst_gap,
                                                    started - last_sent)
                                pictures += 1
                                # A picture the panel has that the finished
                                # one before the video never matches again.
                                changes += 1
                                last_change = last_full = last_sent = started
                                fade_last = blended
                    if (want_send and shot is None
                            and refined_image is not None
                            and refined_for == changes):
                        if refined_payload is None:
                            buffer = io.BytesIO()
                            refined_image.save(
                                buffer, format="JPEG",
                                quality=max(1, min(95, send_quality)),
                                subsampling=0 if send_w % 16 == 0 else 2,
                                optimize=OPTIMIZE_JPEG)
                            refined_payload = buffer.getvalue()
                        if len(refined_payload) > args.refine_bytes:
                            # Finished in pieces, it may not fit whole: the
                            # board would drop it. The soft picture goes, and
                            # is finished again in pieces.
                            refined_image = refined_payload = None
                    if (want_send and shot is None
                            and refined_image is not None
                            and refined_for == changes):
                        # A whole panel owed and nothing new to show: the
                        # finished picture again, not the soft frame it
                        # replaced -- or every thirty-second redraw would
                        # blur a still screen and sharpen it half a second
                        # later.
                        writer.offer([build_header(send_w, send_h,
                                                   len(refined_payload),
                                                   frame_id)
                                      + refined_payload])
                        bytes_sent += len(refined_payload)
                        rectangles_sent += 1
                        frame_id = (frame_id + 1) & 0x3FF
                        previous = current
                        last_full = last_sent = started
                        want_send = False
                    if want_send:
                        # Everything, when there is nothing to compare against
                        # yet, and once in a while regardless: a rectangle lost
                        # to a busy board or a hiccuping socket would otherwise
                        # stay wrong forever, because nothing would ever mark
                        # that area as changed again.
                        if previous is None or stale:
                            rectangles = [(0, 0, send_w, send_h)]
                            last_full = started
                            fulls += 1
                        else:
                            rectangles = changed_rectangles(previous, current)
                            # Redraw everything only when doing so is actually
                            # cheaper than the pieces or their enclosing box.
                            rectangles = choose_rectangles(rectangles, send_w, send_h, rect_cost)
                            if rectangles == [(0, 0, send_w, send_h)]:
                                last_full = started
                                fulls += 1

                        blobs = []
                        picture_quality = rate.quality(send_quality)
                        picture_bytes = 0
                        for x, y, w, h in rectangles:
                            buffer = io.BytesIO()
                            part = (image if (x, y, w, h) == (0, 0, send_w, send_h)
                                    else image.crop((x, y, x + w, y + h)))
                            part.save(
                                buffer, format="JPEG", quality=picture_quality,
                                optimize=OPTIMIZE_JPEG,
                            )
                            payload = buffer.getvalue()
                            blobs.append(
                                build_header(w, h, len(payload), frame_id, x, y)
                                + payload
                            )
                            rectangles_sent += 1
                            bytes_sent += len(payload)
                            picture_bytes += len(payload)
                        rate.note(picture_bytes, started - last_sent, limit,
                                  send_quality, now=started)
                        # The whole picture in one handover, so the writer
                        # cannot be interrupted halfway through it.
                        writer.offer(blobs)

                        if args.show_changes:
                            for x, y, w, h in rectangles:
                                heat[y // TILE : (y + h) // TILE,
                                     x // TILE : (x + w) // TILE] += 1

                        if home_pending is not None:
                            print(f"Home: first picture of the new page "
                                  f"{time.monotonic() - home_pending:.1f}s "
                                  f"after it opened")
                            home_written = home_pending
                            home_pending = None
                        if rectangles:
                            if soft is None:
                                soft = np.zeros(((send_h + TILE - 1) // TILE,
                                                 (send_w + TILE - 1) // TILE),
                                                dtype=bool)
                            for x, y, w, h in rectangles:
                                soft[y // TILE:(y + h + TILE - 1) // TILE,
                                     x // TILE:(x + w + TILE - 1) // TILE] = True
                            if pictures:
                                worst_gap = max(worst_gap, started - last_sent)
                            previous = current
                            last_change = started
                            changes += 1
                            pictures += 1
                            # One identifier per picture, so the board's rate
                            # limit decides about the picture and not about each
                            # of its rectangles.
                            frame_id = (frame_id + 1) & 0x3FF
                        last_sent = started
                    elif (not args.no_refine and awake and free
                            and image is not None and previous is not None
                            and pending is None and refined_for != changes
                            and soft is not None and soft.any()
                            and started - last_change >= REFINE_AFTER_S
                            and started - last_input >= REFINE_AFTER_INPUT_S
                            and not (injector is not None
                                     and injector.pressing)
                            and rate.allows(started)):
                        # Still for half a second, and no hand on the panel
                        # for longer: the finished picture, where the panel
                        # was sent something soft. Asked once per picture
                        # whatever comes of it, so a browser that refuses is
                        # not asked on every turn.
                        refined_for = changes
                        finished = refine_picture(send_quality, soft)
                        if finished is not None:
                            pieces, refined_image = finished
                            refined_payload = None
                            blobs = []
                            weight = 0
                            for x, y, w, h, payload in pieces:
                                blobs.append(build_header(w, h, len(payload),
                                                          frame_id, x, y)
                                             + payload)
                                weight += len(payload)
                                rectangles_sent += 1
                            writer.offer(blobs)
                            frame_id = (frame_id + 1) & 0x3FF
                            bytes_sent += weight
                            sharpened += 1
                            rate.spend(weight, started)
                            soft[:] = False
                            # The next scene starts at the panel's quality
                            # rather than where the last motion left it.
                            rate.settle()
                            last_sent = started
                            if pieces[0][2:4] == (send_w, send_h):
                                last_full = started
                    elif started - last_sent >= HEARTBEAT_S and free:
                        writer.offer([build_heartbeat(args.relay_input)])
                        last_sent = started

                    reports = []
                    keys = []
                    media = []
                    typed = []
                    arrived = []
                    # The panel's own return channel and the control
                    # channel are read into one list, so a key means the same
                    # thing whichever side it arrived from.
                    said = endpoint.read_messages()
                    if control is not None:
                        said = said + control.drain()
                    said = said + follow.drain() + windows.drain()
                    for kind, body in said:
                        if kiosk is not None and kiosk.locked:
                            if kind in ("open", "follow", "bookmark", "window", "share",
                                        "gesture", "alert", "type", "search"):
                                continue
                            if kind == "key" and body not in (
                                    "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight",
                                    "Enter", "Escape", "Tab", "Space"):
                                continue
                        if kind == "touch":
                            reports.append(body)
                            continue
                        if kind == "key":
                            # A remote or a gamepad paired to the board, come
                            # back up the same socket the touches use. The
                            # board sent a HID usage; the name arrives already
                            # resolved, because only this end knows what a
                            # browser calls a key.
                            keys.append(body)
                            continue
                        if kind == "media":
                            # A transport button: play, pause, next. Not a
                            # key -- see MEDIA_CONTROL_JS.
                            media.append(body)
                            continue
                        if kind in ("type", "search"):
                            # Words said to the voice assistant -- see
                            # dictate().
                            typed.append((kind, body))
                            continue
                        if kind == "alert":
                            # A camera, because somebody is at the door.
                            arrived.append(body)
                            continue
                        if kind == "notify":
                            toasts.add(body, started)
                            continue
                        if kind == "share":
                            shared, why = page_to_share(page)
                            if shared is None:
                                print(f"Share: nothing to send -- {why}",
                                      flush=True)
                            else:
                                # The address goes to the add-on only: see
                                # ADDON_ONLY.
                                print(SHARE_LINE + json.dumps(shared),
                                      flush=True)
                                print(f"Share: the page went to the add-on "
                                      f"({len(shared['url'])} characters)",
                                      flush=True)
                            continue
                        if kind == "gesture":
                            # Chosen in the launcher's Reglages: from the
                            # next touch on. Nothing restarts.
                            if injector is not None and \
                                    injector.gesture != body:
                                injector.set_gesture(body)
                                print(injector.describe(), flush=True)
                            if hint is not None:
                                hint.set_gesture(body)
                                hint_until = (time.monotonic()
                                              + HOME_HINT_SECONDS)
                            continue
                        if kind == "volume":
                            # The add-on's HomeKit remote: a telephone's
                            # volume buttons, as a gain on the page's sound.
                            if audio is not None:
                                if audio.gain != body:
                                    print(f"Audio: volume {round(body * 100)}%"
                                          if body > 0 else "Audio: muted")
                                audio.gain = body
                            continue
                        if kind == "depth":
                            # The board's colour depth, sent the moment it
                            # accepts this connection: whether a finished
                            # picture is worth dithering.
                            if body != panel_depth:
                                print(f"Panel: draws in {body} bits")
                            panel_depth = body
                            continue
                        if kind == "rate":
                            # The board asking for the page's sound at the
                            # rate of the mixer behind its speaker. Sent the
                            # moment it accepts this connection, so it lands
                            # before more than a block or two has gone out.
                            if audio is not None and audio.set_rate(body):
                                writer.audio_rate = audio.rate
                            continue
                        if kind == "home":
                            # portall.home on the board. Until now the way back
                            # could only ever be a finger, because only the
                            # sender knew the gesture; this lets a button, an
                            # automation, a presence sensor or a voice command
                            # ask for it, none of which has to aim at a corner
                            # or hold still.
                            asked_home = True
                            continue
                        if kind == "open":
                            asked_open = body
                            continue
                        if kind == "follow":
                            asked_open = body
                            tapped = True
                            continue
                        if kind == "bookmark":
                            asked_open = body
                            tapped = True
                            from_shelf = True
                            continue
                        if kind == "window":
                            # A link the site opened in a new window: a step
                            # inside the link, like a bookmark (see
                            # NewWindows).
                            print(f"New window: {body[:100]} -- shown here")
                            asked_open = body
                            tapped = True
                            from_shelf = True
                            continue
                        # The panel went dark or came back. Rendering for a
                        # screen nobody can see costs the server, the network
                        # and the board alike, so stop at the source: the
                        # browser is told to stop producing frames at all.
                        if body != awake:
                            awake = body
                            print("Panel " + ("awake" if awake else "asleep"))
                            if awake:
                                if parked:
                                    print("Loading the page again")
                                    parked = False
                                    wall_ready.arm()
                                    if not open_page(page, args):
                                        print("Warning: it would not open; "
                                              "the next wake will try again")
                                    elif open_page.is_launcher and \
                                            wall_ready.has_wall is not False:
                                        # The launcher loaded again, so the
                                        # same wait as coming home to it.
                                        wall_wait = (time.monotonic()
                                                     + WALL_WAIT_S)
                                    if keyboard is not None:
                                        keyboard.forget()
                                        keyboard.request_sync(0.5)
                                    if args.freeze_animations:
                                        # The animation domain was told about
                                        # a document that no longer exists.
                                        capture.freeze_animations()
                                capture.resume()
                                # It has been showing nothing; whatever it had
                                # is no longer what should be there -- and must
                                # not be sent either, or the panel wakes on the
                                # page it had before it slept and changes to
                                # the real one a moment later.
                                previous = None
                                pending = None
                                image = None
                                if injector is not None:
                                    injector.release()
                                idle_since = started
                                greet_avatar(page)
                                # An alert that came while it was dark, if
                                # it still stands: this is what it waited for.
                                shown = (alert.woke(started)
                                         if alert is not None else None)
                                if shown is not None:
                                    capture.pause()
                                    capture = shown
                            else:
                                asleep_since = started
                                if saver is not None and saver.on:
                                    # Dark is dark: nothing goes on changing
                                    # for a screen nobody can see.
                                    saver.hide("the screen went dark")
                                    capture = main_capture
                                if alert is not None and alert.on:
                                    alert.hide("Alert: the screen went dark")
                                    capture = main_capture
                                capture.pause()
                    # Where each finger landed, before anything is taken out:
                    # a tap on a notification is decided at its landing.
                    down_before = finger_down
                    if reports:
                        finger_down = bool(reports[-1])
                    if swallow_touch and reports:
                        # The rest of a gesture already given to something --
                        # a notification closed, the screen saver or a camera
                        # taken down -- is nobody else's, and is not input
                        # either: its release must not close what is showing
                        # now.
                        reports, swallow_touch = drop_until_release(reports)
                        # Whatever is left begins after the finger lifted.
                        down_before = False
                    # A notification closed by a finger still on the glass:
                    # the rest of that touch is dropped from the next turn
                    # on, after anything this turn has handed over.
                    closing = False
                    if reports and toasts.look():
                        kept, closing, down = [], False, down_before
                        for contacts in reports:
                            landing = bool(contacts) and not down
                            down = bool(contacts)
                            if closing:
                                if not contacts:
                                    closing = False
                                continue
                            if landing and toasts.dismiss_at(
                                    *touch_map.to_page(*contacts[0][1:])):
                                closing = True
                                continue
                            kept.append(contacts)
                        reports = kept
                    if (reports or keys or media or typed or asked_home
                            or asked_open is not None):
                        last_input = started
                    if reports and immersive is not None:
                        immersive.touched(started)
                    asked_any = bool(reports or keys or media or typed
                                     or asked_home or asked_open is not None)
                    if alert is not None and alert.on and asked_any:
                        # Closed from the screen, back to exactly what was
                        # showing, the touch that did it pressing nothing --
                        # the screen saver's rule. A request still does what
                        # it asked.
                        alert.hide(ALERT_TOUCHED + (
                            " (a touch)" if reports else
                            " (a key)" if keys else " (a request)"))
                        capture = main_capture
                        capture.resume()
                        previous = pending = image = None
                        last_shot = composed_look = None
                        swallow_touch = bool(reports)
                        keys = []
                    if saver is not None:
                        if saver.on and asked_any:
                            # Back to exactly what was showing. The touch
                            # that did it presses nothing, all of it until
                            # the finger lifts, as on a telephone's lock
                            # screen; a key that did it goes nowhere either.
                            # A request -- a voice, the remote's home --
                            # still does what it asked.
                            saver.hide("touched")
                            capture = main_capture
                            # Its first frame is the page as it is now.
                            capture.resume()
                            previous = pending = image = None
                            last_shot = composed_look = None
                            swallow_touch = bool(reports)
                            keys = []
                        if asked_any:
                            idle_since = started
                    if swallow_touch:
                        reports, swallow_touch = drop_until_release(reports)
                    swallow_touch = swallow_touch or closing
                    if args.show_touches and reports:
                        # With the time on them, because "the panel reacts
                        # slowly" has two very different causes and this tells
                        # them apart: a stamp that appears the moment the finger
                        # lands means the board and the network are fine and the
                        # wait is the page reacting, and one that appears late
                        # means the report itself was late.
                        marked = stamp()
                        for contacts in reports:
                            if contacts:
                                joined = ", ".join(
                                    f"#{i} at {x},{y}" for i, x, y in contacts
                                )
                                print(f"[{marked}] touch {joined}")
                            else:
                                print(f"[{marked}] touch released")
                    if injector is not None and reports:
                        clicked_page = injector.handle(reports)
                        if injector.missed_home:
                            # Somebody reached for the corner and let go too
                            # soon. Showing the mark again is the only answer
                            # that teaches the gesture rather than leaving a
                            # press that did nothing and said nothing.
                            injector.missed_home = False
                            hint_until = time.monotonic() + HOME_HINT_SECONDS
                        if clicked_page and keyboard is not None:
                            # Focus only ever moves because something was
                            # tapped, so this is the only moment it is worth
                            # asking about -- and twice, because Home
                            # Assistant opens its search in a dialog that
                            # animates in before focusing its field.
                            keyboard.request_sync(injector.press_hold)
                            keyboard.request_sync(0.45)
                        if URGENT_AFTER_INPUT:
                            urgent_until = time.monotonic() + args.urgent_window
                            # Nothing painted before the finger LANDED shows
                            # anything of it, in hand or still in the browser,
                            # so both are thrown away -- but only then.
                            #
                            # Doing it on every report is what made a swipe
                            # erratic. A finger moving reports fifty times a
                            # second; each report threw away the frame in hand
                            # and asked the browser to start again, so almost
                            # nothing painted during a drag ever survived long
                            # enough to be sent. Measured on a scrolling page
                            # with --urgent-fps 30: 8.3 rectangles a second
                            # while the finger moved, a median gap of 77 ms and
                            # a worst of 429 -- half a second of the page not
                            # moving while the finger did. A frame painted
                            # twenty milliseconds ago is a perfectly good
                            # picture of a scroll in progress.
                            if injector is None or injector.began:
                                pending = None
                                capture.request(discard=True)

                    if keys:
                        for name in keys:
                            # Always said out loud, and it costs nothing: a
                            # person presses a button a few times a minute
                            # where a finger reports fifty times a second. A
                            # button that did nothing and said nothing is the
                            # exact silence this project keeps having to
                            # break, and one line settles whether the press
                            # crossed the link or the page ignored it.
                            print(f"Key: {name}")
                            try:
                                page.keyboard.press(name)
                            except Exception as problem:  # noqa: BLE001
                                # An accessory must never cost the picture.
                                print(f"Key: {name} would not go in ({problem})")
                        if URGENT_AFTER_INPUT:
                            # A key is an input exactly as a contact is, and
                            # what a button STARTS is where the frame limit
                            # hurts most: a tile opening, a row of the
                            # television interface sliding. Same window.
                            #
                            # The frame in hand is NOT thrown away, and that is
                            # the difference from a landing finger. A press
                            # discards what predates it because none of it
                            # shows the press; a key changes nothing on screen
                            # by itself, so the picture in hand is still the
                            # newest true one, and asking the browser to start
                            # again would only cost an interval.
                            urgent_until = time.monotonic() + args.urgent_window

                    if typed:
                        # A request rather than a key, like media below: it
                        # still does what it asked when it was what took the
                        # screen saver away.
                        for kind, text in typed:
                            try:
                                print(dictate(page, text, kind == "search"))
                            except Exception as problem:  # noqa: BLE001
                                # An accessory must never cost the picture.
                                print(f"Voice: the words did not go in "
                                      f"({problem})")
                        if URGENT_AFTER_INPUT:
                            urgent_until = time.monotonic() + args.urgent_window

                    if media:
                        # A request rather than a key: like the remote's home,
                        # it still does what it asked when it was the press
                        # that took the screen saver away -- play on a paused
                        # film is a request to watch it.
                        for action in media:
                            try:
                                print(act_on_media(page, action))
                            except Exception as problem:  # noqa: BLE001
                                # An accessory must never cost the picture.
                                print(f"Media: {action} did not go in ({problem})")
                        if URGENT_AFTER_INPUT:
                            urgent_until = time.monotonic() + args.urgent_window

                    # A camera, because somebody is at the door: over whatever
                    # shows, the screen saver included.
                    for body in arrived:
                        if alert is None:
                            print("Alert: this sender was started without "
                                  "--alerts -- not shown")
                            break
                        if awake and saver is not None and saver.on:
                            saver.hide("an alert")
                            capture = main_capture
                        shown = alert.arrive(body, started, awake)
                        if shown is not None:
                            capture.pause()
                            capture = shown
                            previous = pending = image = None
                            last_shot = composed_look = None
                            if injector is not None:
                                injector.release()
                    if alert is not None and alert.due(started):
                        alert.hide(ALERT_UNTOUCHED)
                        capture = main_capture
                        capture.resume()
                        previous = pending = image = None
                        last_shot = composed_look = None

                    if native_airplay is not None:
                        # Keep explicit gestures/voice and alerts higher priority.
                        destination=native_airplay_session.request(
                            native_airplay.pending,page.url,native_airplay.url,
                            allowed=awake and not (alert is not None and alert.on),
                            manual=bool(asked_home or asked_open is not None))
                        if destination:
                            if saver is not None and saver.on:
                                saver.hide("AirPlay")
                                capture=main_capture
                                capture.resume()
                                previous=pending=image=None
                                last_shot=composed_look=None
                                if injector is not None:
                                    injector.release()
                            print("Native AirPlay: "+("opening local viewer" if destination==native_airplay.url else "restoring previous page"),flush=True)
                            asked_open=destination
                        if native_airplay.pending:
                            idle_since=started

                    # Assist uses the existing home, including its original
                    # animated avatar. A new session leaves an application
                    # or saver through ordinary navigation, once only. Stay
                    # home afterwards; manual and explicit voice commands win.
                    if assistant is not None and not (native_airplay is not None and native_airplay.pending):
                        mood = assistant.mood
                        if assistant_session.request_home(
                                mood, allowed=awake and not (alert is not None and alert.on),
                                manual=asked_any):
                            if saver is not None and saver.on:
                                saver.hide("voice assistant")
                                capture = main_capture
                                capture.resume()
                                previous = pending = image = None
                                last_shot = composed_look = None
                                refined_image = refined_payload = refined_for = None
                                if injector is not None:
                                    injector.release()
                            idle_since = started
                            if not select_assistant_home(page, args.url):
                                asked_home = True
                        if mood in AssistantWatch.ACTIVE:
                            idle_since = started

                    # The screen saver, after a while with nothing touched --
                    # unless something is being watched or listened to,
                    # which a PC's screen saver waits for as well.
                    if (saver is not None and awake and not overlaid()
                            and saver.due(started, idle_since)):
                        if saver.busy(page, started, heard_at):
                            saver.refuse(started)
                        else:
                            shown = saver.show()
                            if shown is not None:
                                capture.pause()
                                capture = shown
                                previous = pending = image = None
                                if injector is not None:
                                    injector.release()

                    loops += 1
                    now = time.monotonic()
                    if home_written is not None and writer.wrote_at is not None:
                        # One figure, because one figure is what a stopwatch
                        # gives. Everything in it happened on this machine; if
                        # the glass takes longer than this, the difference is
                        # the board and nothing here can shorten it.
                        rest = writer.wrote_at - home_at
                        total = (home_held or 0.0) + rest
                        # "from the finger landing" is only true when a
                        # finger was involved. portall.home has no gesture in
                        # front of it at all, which is the whole point of it,
                        # so the sentence has to say what it is measuring.
                        if home_held is not None:
                            print(f"Home: {total:.1f}s from the finger landing "
                                  f"to the picture leaving for the panel "
                                  f"(hold {home_held:.1f}s as asked, then "
                                  f"{rest:.1f}s)")
                        else:
                            print(f"Home: {rest:.1f}s from the request to the "
                                  f"picture leaving for the panel")
                        home_written = None
                    # A finger held in the corner asks to go back to the page
                    # this panel was pointed at -- its launcher, whatever that
                    # is. Nothing else can offer that: there is no Back button
                    # on a panel, and a site playing full screen would swallow
                    # one anyway.
                    # The mark, from the same clock the gesture uses: filling
                    # while a finger is held there, faint for a few seconds
                    # after a page arrives, and gone the rest of the time. Only
                    # while the panel is awake -- a dark screen is shown
                    # nothing at all.
                    if hint is not None and hint.take_arrival():
                        hint_until = time.monotonic() + HOME_HINT_SECONDS
                    if hint is not None and awake:
                        held = (None if injector is None
                                else injector.corner_progress(now))
                        edge = (0.0 if injector is None
                                else injector.edge_progress())
                        if held is not None or edge > 0:
                            hint.set(held or 0.0, edge)
                        elif now < hint_until:
                            hint.set(0.0)
                        else:
                            hint.set(None)
                    # The bar's strip: above every page a link opened, the
                    # way a browser's toolbar is, and never on the panel's own
                    # page -- which has the launcher, and nothing to go back
                    # to -- nor on a Home Assistant dashboard, which has its
                    # own. Shown, the page is made shorter by its height, so
                    # the two never overlap.
                    if not parked:
                        # The bookmarks page is on a port picked at each
                        # start, so after a crash its address leads nowhere:
                        # it is not a place worth coming back to.
                        if shelf.origin is None or \
                                origin_of(page.url) != shelf.origin:
                            if native_airplay is None or page.url!=native_airplay.url:
                                resumed.note(page.url)
                    if bar is not None:
                        french = (args.locale or "").lower().startswith("fr")
                        for what, name in downloads.take():
                            words = {
                                "start": ("Téléchargement de {}…",
                                          "Downloading {}…"),
                                "done": ("{} enregistré : page Portall dans "
                                         "Home Assistant",
                                         "{} kept: the Portall page in "
                                         "Home Assistant"),
                                "failed": ("Échec du téléchargement de {}",
                                           "Download failed: {}"),
                                "lost": ("{} non conservé", "{} not kept"),
                            }[what][0 if french else 1]
                            bar.say(words.format(name),
                                    600.0 if what == "start" else 6.0)
                        here = page.url
                        want = (not parked
                                and open_page.is_home_assistant is not True
                                and here.startswith(("http:", "https:"))
                                and not _same_page(here, args.url)
                                and not (origin_of(here) == origin_of(args.url)
                                         and urllib.parse.urlsplit(here).hostname == "127.0.0.1"
                                         and urllib.parse.urlsplit(here).path in LAUNCHER_FULL_PAGES)
                                and origin_of(here) not in ha_origins)
                        if want and origin_of(here) not in not_ha_origins:
                            # A Home Assistant this panel has no token for --
                            # signed in some other way -- is known by its
                            # page instead, once per address: asked only
                            # while unknown, and "not it" remembered only
                            # once the page has finished arriving.
                            # The answer counts only if it came from THIS
                            # page: just after a navigation commits, a look
                            # can still land in the page being left -- the
                            # launcher, complete and with no such element --
                            # and that would mark Home Assistant "not it"
                            # for good.
                            try:
                                seen = page.evaluate(
                                    "() => [!!document.querySelector("
                                    "'home-assistant'), document.readyState,"
                                    " location.href]")
                            except Exception:  # noqa: BLE001 - mid-navigation
                                seen = [False, "loading", ""]
                            ours = origin_of(seen[2]) == origin_of(here)
                            if seen[0] and ours:
                                ha_origins.add(origin_of(here))
                                print(f"Bar: {origin_of(here)} is a Home "
                                      f"Assistant, so no bar above it")
                                want = False
                            elif seen[1] == "complete" and ours:
                                not_ha_origins.add(origin_of(here))
                        if immersive is not None:
                            immersive.tick(page, now, want, link_start)
                            if immersive.moves != fade_moves:
                                fade_moves = immersive.moves
                                if args.fade > 0 and immersive.active:
                                    # From what is on the glass, taken before
                                    # set_strip throws the last picture away.
                                    if fade_from is not None:
                                        if fade_last is not None:
                                            fade_from = fade_last
                                    elif previous is not None:
                                        fade_from = Image.fromarray(previous)
                                    fade_last = fade_start = None
                            want = want and not immersive.active
                        set_strip(want)
                        if want:
                            bar.host = urllib.parse.urlsplit(here).hostname \
                                or ""
                            if shelf.origin is not None and \
                                    origin_of(here) == shelf.origin:
                                bar.host = ("Favoris" if shelf.french
                                            else "Bookmarks")
                    # tick() first and always, so a swipe already decided in
                    # handle() is collected rather than left to fire on a later
                    # turn behind the board's own request.
                    gestured = injector is not None and injector.tick(now)
                    nav = injector.take_nav() if injector is not None else None
                    if kiosk is not None and gestured:
                        # Corner swipes are a shortcut in ordinary mode, but
                        # unlocking/relocking needs an actual five-second hold.
                        if injector.fired_by == 'hold' and injector.held_for >= 5.0:
                            kiosk.gesture()
                        gestured = False
                        asked_home = False
                        asked_open = None
                        pending = None
                        capture.request(discard=True)
                    if kiosk is not None and asked_open and not kiosk.allowed(asked_open):
                        asked_open = None
                    if nav is not None and not (gestured or asked_home):
                        # Back, reload and home, from the bar. At commit like
                        # a link, for the same reason: the loop is blocked
                        # while it waits, and the panel would show nothing of
                        # the page coming in.
                        nav_at = time.monotonic()
                        moved = False
                        try:
                            if nav_session is None:
                                nav_session = page.context.new_cdp_session(page)
                            entries, current, start = link_history(
                                nav_session, args.url, links_left)
                            # The first page of what was opened from the
                            # panel's own page. On a launcher that is the
                            # LINK, and the bar stays inside it: neither its
                            # back nor its home ever lands on the launcher,
                            # which is the corner's job. A panel showing a
                            # dashboard has no links to stay inside, so there
                            # the panel's own page is the start, as before.
                            if not open_page.is_launcher:
                                start = 0
                            first = 0 if start is None else start
                            if nav == "bookmarks":
                                if shelf.url is None:
                                    print("Bar: no bookmarks page to open")
                                else:
                                    # A step inside the link, like a page
                                    # of it: back returns from it.
                                    moved = go_to(page, shelf.url)
                            elif nav == "reload":
                                page.reload(wait_until="commit",
                                            timeout=LOAD_TIMEOUT_S * 1000)
                                moved = True
                            elif nav == "back":
                                if current <= first:
                                    print("Bar: back -- already on the first "
                                          "page of this link, staying")
                                else:
                                    # None is not "nothing behind": Playwright
                                    # also answers None for a page that went
                                    # back within itself (history.pushState),
                                    # which is how most sites move today.
                                    page.go_back(wait_until="commit",
                                                 timeout=LOAD_TIMEOUT_S * 1000)
                                    moved = True
                            elif first < len(entries) and first != current:
                                # Loaded afresh from its address, as a
                                # browser's home button does, rather than
                                # walked back to through the history.
                                moved = go_to(page, entries[first]["url"])
                            else:
                                print("Bar: home -- already on the first page "
                                      "of this link, loading it again")
                                page.reload(wait_until="commit",
                                            timeout=LOAD_TIMEOUT_S * 1000)
                                moved = True
                        except Exception as err:  # noqa: BLE001
                            print(f"Bar: {nav} did not finish ({err})")
                        if moved:
                            print(f"Bar: {nav} -> {page.url} in "
                                  f"{time.monotonic() - nav_at:.1f}s")
                            home_pending = time.monotonic()
                            urgent_until = home_pending + args.urgent_window
                            if keyboard is not None:
                                keyboard.forget()
                                keyboard.request_sync(0.5)
                            if hint is not None:
                                hint.forget()
                                hint_until = time.monotonic() + HOME_HINT_SECONDS
                            if args.freeze_animations:
                                capture.freeze_animations()
                            previous = None
                            pending = None
                            image = None
                            # A page given back from the back/forward cache,
                            # or one that moved within itself, has been
                            # painted already and may not paint again on its
                            # own, so the picture is asked for rather than
                            # waited for -- the corner's rule.
                            capture.restart()
                    if gestured or asked_home or asked_open:
                        # Timed in three pieces, because "coming home is slow"
                        # has three separate causes and they need separate
                        # answers: the hold is the gesture, the open is the
                        # navigation plus the settle written for a page that
                        # paints in stages, and the wait for a picture is the
                        # panel. A single total tells you none of them.
                        home_held = injector.held_for if gestured else None
                        # A gesture or a request for home wins over a link
                        # asked for in the same turn: home is the way out.
                        link = (asked_open if not (gestured or asked_home)
                                else None)
                        asked_home = False
                        asked_open = None
                        was_tapped, tapped = tapped, False
                        shelf_tap, from_shelf = from_shelf, False
                        home_at = time.monotonic()
                        if link is not None:
                            # Asked for from inside another link, the panel's
                            # own page is not just behind the new one, so the
                            # bar is told where it starts -- or its back and
                            # home would walk into the last link.
                            if bar is not None and not shelf_tap and \
                                    not _same_page(page.url, args.url):
                                try:
                                    if nav_session is None:
                                        nav_session = \
                                            page.context.new_cdp_session(page)
                                    history = nav_session.send(
                                        "Page.getNavigationHistory")
                                    links_left.add(history["entries"][
                                        history["currentIndex"]]["id"])
                                except Exception:  # noqa: BLE001
                                    pass
                            # A link opened from the launcher: the strip goes
                            # up first, so the page is laid out once.
                            if was_tapped and open_page.is_home_assistant \
                                    is not True \
                                    and origin_of(link) not in ha_origins \
                                    and not (origin_of(link) == origin_of(args.url)
                                             and urllib.parse.urlsplit(link).hostname == "127.0.0.1"
                                             and urllib.parse.urlsplit(link).path in LAUNCHER_FULL_PAGES):
                                set_strip(True, restart=False)
                            done = (go_to(page, link) if was_tapped
                                    else open_link(page, link))
                            if not done:
                                print(f"Warning: {link} would not open")
                            opened = time.monotonic()
                            home_pending = opened
                            print(f"{'Tile' if was_tapped else 'Voice'}: "
                                  f"opened {link} in "
                                  f"{opened - home_at:.1f}s")
                            # Like a press: a new page is on its way, so
                            # the higher frame limit is worth having for it.
                            urgent_until = opened + args.urgent_window
                        elif open_page.is_launcher:
                            # The add-on's own launcher: a page of links on
                            # this machine, with no Home Assistant staging to
                            # wait for. Opened like a link -- at commit, no
                            # settle -- so its first paint reaches the panel
                            # as it happens instead of after 150 ms of a
                            # blocked loop, and so the screencast is not
                            # restarted (see below).
                            set_strip(False, restart=False)
                            wall_ready.arm()
                            if not go_to(page, args.url):
                                print("Warning: home would not open")
                            elif wall_ready.has_wall is not False:
                                wall_wait = time.monotonic() + WALL_WAIT_S
                        else:
                            if not open_page(page, args):
                                print("Warning: home would not open")
                            opened = time.monotonic()
                            home_pending = opened
                            print(
                                f"Home: back to {args.url} -- "
                                + (f"held {home_held:.1f}s, "
                                   if home_held is not None
                                   else HOW.get(injector.fired_by if gestured
                                                else "board", "asked, "))
                                + f"opened in {opened - home_at:.1f}s"
                            )
                        if keyboard is not None:
                            keyboard.forget()
                            keyboard.request_sync(0.5)
                        if hint is not None:
                            # A new document, so nothing is drawn on it yet --
                            # and the page somebody has just come home to is
                            # exactly where the mark is worth showing again.
                            hint.forget()
                            hint_until = time.monotonic() + HOME_HINT_SECONDS
                        if args.freeze_animations:
                            capture.freeze_animations()
                        # A different page entirely; nothing of the old one is
                        # worth diffing against -- nor worth SENDING, which is
                        # the part that was missing. previous=None makes the
                        # next turn want to send whether or not a new frame has
                        # arrived, and `image` still holds the page just left,
                        # so the first thing the panel received after coming
                        # home was a full redraw of the page it was leaving.
                        # The one it asked for came later, behind it.
                        previous = None
                        pending = None
                        image = None
                        # Not request(discard=True): see Screencast.restart.
                        # The page has just changed under us and a still page
                        # will not paint again, so the picture has to be asked
                        # for rather than waited for.
                        #
                        # Except after a LINK, which go_to leaves at commit:
                        # nothing of the new page has been painted yet, so
                        # its first paint is still to come and will arrive on
                        # its own. Restarting there cost a round trip of
                        # ~10 ms while the navigation was under way, and
                        # handed over the OLD page as its first frame (the
                        # browser keeps it on screen until the new one can
                        # paint), which then used the frame limit's slot and
                        # held the real first picture back another ~20 ms.
                        # What is in hand predates the commit and is the old
                        # page, so it is dropped rather than sent.
                        if link is not None or open_page.is_launcher:
                            capture.request(discard=True)
                        else:
                            capture.restart()
                    if keyboard is not None:
                        keyboard.tick(now)
                    if args.stats and now - stats_at >= 5.0:
                        elapsed = now - stats_at
                        blocked += writer.take_blocked()
                        line = (
                            f"{pictures / elapsed:.1f} pictures/s, "
                            # What the browser made, against what was worth
                            # sending. Every frame counted here was painted and
                            # encoded whether or not it was used, so a number
                            # far above the one before it is the cost of
                            # pictures nobody will ever see.
                            f"{capture.produced / elapsed:.1f} made/s, "
                            f"{rectangles_sent / elapsed:.1f} rectangles/s, "
                            # How many of those pictures gave up on rectangles
                            # and sent the whole panel. A dashboard costing
                            # hundreds of kilobytes a second is usually doing
                            # this, and the rectangle count alone does not say
                            # so -- a whole panel is one rectangle, and so is a
                            # card that grew.
                            f"{fulls} whole, "
                            f"{bytes_sent / elapsed / 1024:.1f} KiB/s, "
                            # What share of the wall clock went into a write
                            # that the panel would not accept yet.
                            # What share of the wall clock the writer
                            # thread spent inside a write the panel would not
                            # take yet. The loop no longer waits with it, so
                            # this can sit near 100% without a stutter -- but
                            # then `skipped` is what the link is costing.
                            # Bounded, because a number that cannot be true is
                            # worse than no number: it makes the reader doubt
                            # the whole line. If this ever hits 100 exactly,
                            # the writer never stopped writing in the window.
                            f"panel wait {min(blocked / elapsed, 1.0) * 100:.0f}%, "
                            # Pictures dropped rather than queued behind a
                            # panel that had not finished taking the last one.
                            f"{skipped} skipped, "
                            # The tail, which the averages above cannot show.
                            f"worst gap {worst_gap * 1000:.0f} ms, "
                            f"worst turn {worst_turn * 1000:.0f} ms, "
                            # How often touches are looked at. Anything much
                            # below --fps means the loop is the bottleneck, and
                            # a press waits that long before it is even read.
                            f"loop {loops / elapsed:.1f} Hz"
                        )
                        # The sound, and only when there is any. It answers the
                        # one question the picture numbers cannot: the capture
                        # runs at 48 kHz whatever --fps is, so 50 blocks a
                        # second is the whole of it arriving. Fewer means the
                        # browser produced less; `lost` means the link was too
                        # busy to take it and the oldest half-second went.
                        low, high = rate.take_range()
                        if low is not None:
                            # The qualities used, whenever a picture went out.
                            # It used to appear only when max_rate lowered it,
                            # so a link sent at its own quality all along --
                            # Jellyfin, reported -- read as a field the log had
                            # forgotten. A number under the link's quality is
                            # max_rate at work.
                            line += (f", quality {low}" if low == high
                                     else f", quality {low}-{high}")
                        held = rate.take_held()
                        if held:
                            # Pictures that waited for the byte budget: the
                            # quality was at its floor and still too heavy.
                            line += f", {held} held"
                        if sharpened:
                            # Finished pictures sent once the page was still.
                            line += f", {sharpened} sharp"
                            sharpened = 0
                        if faded:
                            # Blends sent while a video took the screen.
                            line += f", {faded} faded"
                            faded = 0
                        caught = main_capture.take_recaptured() + (
                            capture.take_recaptured()
                            if capture is not main_capture else 0)
                        if caught:
                            # A page's last change the browser skipped while
                            # every frame it may hold was out, fetched instead.
                            line += f", {caught} caught up"
                        stuck = main_capture.take_unstuck() + (
                            capture.take_unstuck()
                            if capture is not main_capture else 0)
                        if stuck:
                            # Pictures that had stopped while the page moved,
                            # started again by Screencast.request's safety net.
                            line += f", {stuck} unstuck"
                        sound, lost = writer.take_audio()
                        if sound or lost:
                            line += (f", sound {sound / elapsed:.0f}/s"
                                     + (f", {lost} lost" if lost else ""))
                        print(line + ", " + writer.take_network_stats(elapsed))
                        if args.show_changes and heat.any():
                            # Where the traffic is coming from. A dashboard that
                            # costs hundreds of kilobytes a second has something
                            # on it that never stops moving -- a graph, a camera
                            # tile, a spinner -- and the only way to find it is
                            # to be told which part of the screen it is on.
                            order = np.argsort(heat, axis=None)[::-1][:5]
                            spots = []
                            for flat in order:
                                ty, tx = divmod(int(flat), heat.shape[1])
                                if heat[ty, tx] == 0:
                                    break
                                spots.append(
                                    f"{tx * TILE},{ty * TILE} x{int(heat[ty, tx])}"
                                )
                            print("  busiest areas: " + "; ".join(spots))
                            heat[:] = 0
                        rectangles_sent = bytes_sent = pictures = loops = 0
                        skipped = 0
                        blocked = worst_gap = worst_turn = 0.0
                        capture.produced = fulls = 0
                        stats_at = now
            except OSError as err:
                print(f"Lost the panel ({err}), waiting for it to come back")
                if kiosk is not None:
                    kiosk.lock()
                if injector is not None:
                    injector.release()
            finally:
                writer.close()
                endpoint.close()


def _forget_resume():
    for i, word in enumerate(sys.argv):
        if word == "--resume" and i + 1 < len(sys.argv):
            Resume(sys.argv[i + 1], None).forget()


def _stopped_on_purpose(number, _frame):
    """A stop asked for is not a crash: the next run starts at home.

    Then dies of the signal exactly as it always did -- the default action,
    re-raised -- so nothing about how the add-on stops a panel changes.
    """
    import signal
    _forget_resume()
    signal.signal(number, signal.SIG_DFL)
    os.kill(os.getpid(), number)


if __name__ == "__main__":
    import signal
    signal.signal(signal.SIGTERM, _stopped_on_purpose)
    try:
        main()
    except KeyboardInterrupt:
        _forget_resume()
