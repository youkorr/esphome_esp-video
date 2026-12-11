# SCARAB X-9 — v0.4
An original antigravity racer for the ESP32-P4 Launcher, by Mallow, on the SDK 0.9 E3D renderer (showcase branch: silhouette smoothing `aa = 2`). No proprietary assets: every mesh, the scenery, the music and the sound effects are made by the code.

## New in v0.4
- **Five rivals** (VEGA, ORION, NOVA, RIGEL, LYRA), each in its own livery on one of the three ships. They hold the inside of the bends, brake for what their ship cannot take, go round rocks, mines and slower ships, take pods and use what they get, and stay within reach (a little slower when far ahead, a little faster when far behind). You start last on a grid of two abreast. Your place is on the screen, an overtake is worth 50 points, ships that touch push each other apart.
- **Bonus pods** in rows of three, twice a lap, as in a karting game: TURBO, BOUCLIER (a bubble that takes one hit and some shield back), MISSILE (finds the ship ahead), MINE (dropped behind), AIMANT (hoops come to you). The further back you are, the more missiles. Use it by touching the item box under your place, or A / X / Y / L1, or X / Ctrl.
- **Modes**: COURSE (one race against the rivals), CHAMPIONNAT (the four circuits in a row, 10-8-6-4-2-1 points; best total and titles are saved), CHRONO (alone, as v0.3).
- **Light**: a glow on every lamp, pylon, hoop, pod, missile, mine and engine; pools of light on the ground under the lamps, from the tunnel's neon arches, behind every engine, and the headlights of your ship ahead of it; the scene's light rides with your ship so its shape and canopy always catch it.
- **Cheaper sky**: each sky row is kept with what it depends on and copied while that holds; rivals far away use a lighter mesh; lighter pines.

v0.3 measured on a Waveshare 7B (the game, 13 652 frames): 23-34 ms a frame (30-43 FPS), geometry 4-8 ms, raster 16-21 ms, the forest the heaviest. v0.4 draws more; its bench says how much.

## What is in it
- **Menus for a finger or a pad.** Title: PLAY, ship, circuit, laps (3 or 4), music, sounds, QUIT. Tap a row; on a setting, the left half goes back, the right half forward. Pause with the button at the top right (or START / SELECT / Esc / P): RESUME, RESTART, MUSIC, MAIN MENU, QUIT THE GAME. QUIT ends the app and returns to the Launcher, so a panel with no HOME button can always leave.
- **Saved** to `/sd/data/scarab_x9/save.txt`: the last ship, circuit, laps and sound settings, and per circuit and lap count the best time, best lap and best score.
- **Four closed circuits**, each a theme painted by the background callback and turned with the circuit's heading: CANYON (desert dusk, banded sun, mesas with spires), FORET (daylight, pine tree line, 3D pines), OCEAN (a bridge over animated water with the sun's glitter, islands, buoys), TUNNEL NEON (night city, neon grid, 3D arches). 3 or 4 laps, a countdown, lap times, a map with your position.
- **Hoops in rows** worth 100 points times the chain (up to x5) and some turbo; **boost pads**; **obstacles** that cost shield and speed. Leaving the road slows you; bends throw you outwards with the square of your speed.
- **Three ships**: SCARAB X-9 (balanced), LANCE R-3 (fast, less grip, light shield), BASTION K-7 (slower, grips, heavy shield).
- **Sound** from a synthesiser on its own thread (after Gil Tal's Space Karting synth, MIT): a turbine that follows the speed, a roar on boost, a rumble off the road, effects for hoops, pads, hits, laps, records and menus, and one tune per theme.

## Controls
- Touch: left third steers left, right third steers right, middle = turbo; pause button top right.
- Pad: D-pad or left stick steers, B / R1 / R2 turbo, START pause, A choose.
- Keyboard: arrows, Space turbo, Enter choose, Esc pause or back, P pause.

## Benchmark
SCARAB X-9 BENCH drives itself against the five rivals: 150 frames on each circuit (600 in all), two race ticks a frame, then quits by itself and writes `/sd/scarab_x9_bench.csv` (a row every 50 frames, with the circuit's name) and `/sd/scarab_x9_bench_status.txt`. Run it with Wi-Fi and Bluetooth off first. The game writes `/sd/scarab_x9.csv` when you quit it.

v0.1 measured 16.55 ms a frame on a Waveshare 7B (60 FPS, the panel's refresh). v0.3 draws far more (40-70 objects, 700-1800 triangles a frame depending on the circuit); its cost on the board is not measured yet.

## Tests
`scarab_x9_host` (ctest `scarab_x9`): every circuit with every ship finishes 3 laps on the autopilot without being destroyed and takes at least half the hoops; a rock costs shield and a hoop pays; the save survives a round trip and a bad file is refused; the synthesiser makes bounded sound; real frames of the four circuits, the title, the countdown, the pause and the results are rendered with the stride padding untouched; a tap on QUIT in the title and in the pause menu asks to leave. Give it a folder to write the frames as PPM.

Build: ESP-IDF 5.5.6, pinned Launcher in `sdk/reference/LAUNCHER_SDK_REVISION.txt`; `python games/scarab_x9/build.py --launcher /path/to/launcher`.
