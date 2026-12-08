# Portall

Renders Home Assistant dashboards onto ESPHome `portall` panels over the
network, and replays the panels' touches back into them. It exists so the
panels do not depend on a desktop being switched on: this runs on the machine
that is already on all the time.

One instance serves as many panels as you list. Each gets its own browser, its
own process and its own prefix in the log, and is restarted on its own if it
fails.

## What has to be true first

The panel needs `port:` and `touchscreen_id:` in its `portall:` block, and
you need a **long-lived access token** from the bottom of your Home Assistant
profile page.

Run the calibration once per panel, from anywhere, before setting this up --
it prints the `touch_rotate` and mirror values to use, and no two panels agree:

    python ha_send.py --calibrate --host 192.168.1.11 --port 5000 --width 1024 --height 600 --rotate 180

One line, and a real address rather than a placeholder: PowerShell does not
take a backslash as a continuation, and a chevron pasted as it stands is an
error somebody has to work out for themselves.

## Moving from 2.x: Home Assistant is a link now

**Read this before updating to 3.0.0.** Two settings left the top of the
options page, and an update that finds them missing shows a panel a login
screen rather than a dashboard.

`token` and `url` were at the top, above a list of links -- which is what
somebody testing this said made no sense, and they were right. A token belongs
to an **address**, the list already has one per link, and Home Assistant is
just the first link. So that is where both live now:

```yaml
links:
  - name: Home Assistant
    url: http://homeassistant:8123/lovelace/0
    icon: home-assistant
    token: eyJhbGciOi...          # the long-lived token goes HERE
  - name: Jellyfin
    url: http://192.168.1.20:8096
    icon: jellyfin
panels:
  - name: salon
    host: 192.168.1.11
    url: launcher                 # each panel says what it shows
    ...
```

Three steps, and the second is the one that is easy to miss:

1. **Copy your token out of the old `token:` field before you update**, or out
   of the Supervisor's YAML view. It is not shown anywhere else.
2. Put it on the **Home Assistant link**, with that dashboard's address as the
   link's `url:`.
3. Give **every panel a `url:` of its own** -- `launcher` for the page of
   links, or the address of whatever that panel shows. It used to be
   inheritable from the top; there is nothing at the top to inherit any more.

What you get for it: the token is written into the storage of **that address
and nowhere else**, so a panel can carry the house's dashboard alongside
YouTube, Jellyfin and anything else without any of them ever seeing it. A
panel with `home_assistant: false` is given none of the links' tokens at all.

The log says `Every panel needs a host and a url of its own` and names them if
step 3 was missed.

## Moving from 3.x: the form is grouped now

Thirty settings sat at the root of this form, nineteen of them describing the
launcher's appearance, and `panels:` -- the one thing that has to be filled in
-- was the last of them. They are behind five headings now: **panels**,
**links**, **launcher**, **defaults** and **debug**. Nothing was removed and
nothing changed its meaning; every setting is where it always was, under the
heading it belongs to.

**Your configuration does not carry across by itself, and no code inside the
add-on could make it.** The Supervisor drops a key the schema no longer knows
*before* `run.py` ever sees it, which is the same wall 3.0.0 hit. So:

1. In the add-on's options, open the three-dot menu and choose **Edit in
   YAML**. Copy everything.
2. Run it through the converter, which is in this repository:
   `python3 tools/convert4.py < old.yaml > new.yaml`. It also names the two
   settings that are gone rather than dropping them in silence.
3. Paste the result back into Edit in YAML and save.

If you would rather not run anything, paste the old block wherever you got
this add-on from and ask -- the conversion is mechanical.

**What is gone:** `home_corner` and `home_hold`. They existed to make a
three-second hold in a small corner reachable, and the defaults -- 14% of each
axis, one second -- are simply right. (`home_taps` came and went after them,
for the reason under the corner below.)

## Moving from the old add-on

This used to be called **ESP32-P4 Panel**, with the slug `usb_display_panel` --
a name inherited from Espressif's `usb_display`, which stopped describing
anything the day the picture started arriving over Wi-Fi. It is **Portall** now,
and the slug moved with it.

Home Assistant identifies an add-on by its slug, so the Supervisor sees a new
add-on rather than an update. Nothing migrates by itself, and this is the whole
of what to do:

1. Open the old add-on, **Configuration**, and the three-dot menu > **Edit in
   YAML**. Select all of it and copy.
2. Install **Portall** from the same repository, open its Configuration, switch
   the same way to YAML, and paste. Nothing in the options changed, so it goes
   in as it came out.
3. Start Portall and watch its log: `Ready ...s after starting` and
   `Connected to <your panel>` mean it is serving.
4. Stop and uninstall the old add-on. Not before -- two senders pointed at the
   same panel fight over it.

Two things do not come across, and neither is recoverable by copying:

- **The browser profiles.** They live in the old add-on's own `/data`, so
  anything signed into from a panel -- Jellyfin, YouTube, a router page -- has
  to be signed into once more. The house's Home Assistant token is in the
  options and comes across with them.
- **Nothing else.** The panels' firmware is untouched; the ESPHome component
  has been called `portall` for a while and does not change here. You do not
  need to reflash anything.

## As a Home Assistant add-on

Settings -> Add-ons -> Add-on store -> the three dots -> Repositories, and add:

    https://github.com/youkorr/esphome_esp-video

Then install **ESP32-P4 Panel**, fill in the panels in its Configuration tab
and start it. It will start with Home Assistant from then on.

The add-on is downloaded ready-built -- about 650 MB the first time (790 MB
on a Raspberry Pi or another arm64 box), about 1.7 GB on the disk once
unpacked -- so give it a few minutes.

## With Docker

    mkdir -p config && cp panels.example.json config/panels.json
    $EDITOR config/panels.json
    docker compose up -d

## With systemd

See the header of `esp32p4-panel.service` for the six commands.

## Options

The form has six headings, numbered in the order it shows them:
**1 Common settings** (`defaults:`), what every screen shares;
**2 My screens** (`panels:`), one entry per screen; **3 Shared links**
(`links:`); **4 Look of the page of links** (`launcher:`); **5 A screen's own
page of links** (`launchers:`); and **6 Diagnostics** (`debug:`). Common
settings come first because they apply to the screens listed under them. A
screen's own settings sit under `panels:`, with the three calibration values
together under `touch:` and the rare exceptions under `advanced:`. The tables
below name each setting; the heading it lives under is in the example beside
it.


**`port`, `fps`, `quality`, `max_rate`, `keyboard`, `keep_profile` and
`locale` are set once, under `defaults:` (Common settings), for every screen.**
They used to be offered again under each screen's `advanced:`, with the same
names, which read as the same setting asked twice. It was an exception for
that one screen; it is gone since 4.42.0, and a value a screen still carries
there is dropped with a warning in the Supervisor's log. `fps`, `quality` and
`max_rate` remain settable per **link**, which is where a film and a
dashboard really differ.

**Home Assistant's address and token are not up there.** They are a link, with
the token on the link -- see *Moving from 2.x* above. A token belongs to an
address, and writing it into the storage of only that address is what lets one
panel carry the dashboard alongside every other site it visits.

The token is what gets a browser with no keyboard past Home Assistant's login
screen, and it is still needed even here, where this runs beside Home
Assistant. An add-on is given a SUPERVISOR_TOKEN, but that authenticates to the
Supervisor rather than to Home Assistant as a user: it cannot log a browser in.
Only a long-lived access token can.

**A panel does not have to show Home Assistant.** Nothing else in this is
particular to it: point a panel's `url` at any page -- a train board, a weather
site, a photo frame, something you built -- leave its `token` empty, and the
page is rendered, cut into rectangles and sent exactly the same way, with
touches replayed into it. Leaving the token out is how you ask for that: with
one, the sender writes it into the page's storage and waits for a Home
Assistant dashboard to appear; without one it does neither.

| Option | What it is |
|---|---|
| `name` | What this panel is called in the log |
| `enabled` | **Off: the add-on leaves this screen alone** -- no sender, no search for it on the network -- while keeping its settings and its browser profile. For a screen being reflashed, repaired or unplugged. Empty means on. A screen saved before this switch existed has it written in, switched on, by the add-on at its next start, so it shows in the form |
| `host`, `port` | The panel's address, and its `port:` |
| `url` | The page to render. A Home Assistant dashboard, or any other site. From inside an add-on a Home Assistant address is `http://homeassistant:8123/...` -- see below |
| `token` | An **override**, for the rare panel that opens a *different* Home Assistant from the rest of the house, or that shows a dashboard directly rather than reaching one through a link. Leave it empty otherwise: the Home Assistant link carries the token every panel uses, because a token belongs to an address and a link is the only thing here that names one. The launcher's weather needs neither |
| `width`, `height` | Must match the component's |
| `rotate` | Turns the picture, for a panel not mounted upright |
| `touch_rotate`, `touch_mirror_x`, `touch_mirror_y` | From `--calibrate` |
| `fps` | Upper bound on how often a change is acted on. 25 by default; the one setting that decides whether video looks like video. See below |
| `quality` | JPEG quality, 1..95. A still screen is sent once more at this quality in full colour, whatever happened while it moved -- see *A sharp picture once the screen is still* |
| `max_rate` | The most a panel is sent a second, in KiB. 4500 by default; a busy video scene is sent a little softer to stay under it. `0` turns it off. See below |
| `keyboard` | The on-screen keyboard's layout, or `off`. See below |
| `blank_after` | Seconds dark before a sleeping panel's page is let go of, 300 by default. **Per panel only** -- it is not the same thing as the timer that turns your backlight off, see below |
| `keep_profile` | Keep the browser signed in between restarts. See below |
| `import_profile` | A browser profile signed in by hand elsewhere, to start this panel from. **Per panel only** -- it does not belong to a house. See below |
| `user_agent` | What the browser says it is. Empty is right for nearly everything -- it is here for YouTube's television interface. **Per panel or per link only**, because a panel told to say it is a television says it to Home Assistant too. See below |
| `locale` | The language pages are asked for -- `fr-FR`, `de-DE`, `en-GB`. Not cosmetic: without it the browser sends no `Accept-Language` at all and every site serves its own default |
| `homekit` | Put each panel in the iPhone's own Control Centre remote -- the widget built for an Apple TV. Off by default; pair it once from the Home app. See *The remote in the iPhone's Control Centre* |
| `stats` | Print what is being sent every five seconds. **Off**, and worth leaving off -- see the note under the table |
| `show_touches` | Print every contact, where it lands on the page, and what the corner gesture makes of it. Noisy -- for diagnosing a panel that does not react as expected |
| `show_media` | While a video plays, print its playhead and how many seconds are buffered ahead of it. Off by default -- turn it on to diagnose a video that stops |

**On `stats`, and on clearing the log.** Reported from a panel as not being
able to erase the add-on's log -- and the useful half of that is what was
filling it. `stats` shipped **on**, under a comment in the configuration that
said the debug switches were all off, and it prints one line every five
seconds per panel: **17 280 lines a day** for one panel and twice that for
two. Every line worth reading sits somewhere in that.

It is off from 4.13.0. **An existing install keeps what it has**, because the
Supervisor writes these defaults only when an add-on is first installed and a
stored value is yours from then on -- so turn it off yourself if you have been
running it.

> **`debug:` here is NOT ESPHome's `debug:` component, and the two are one
> word apart.** This setting lives in **Settings > Add-ons > Portall >
> Configuration**, in the add-on's own options, and nowhere else. Putting it
> in a panel's ESPHome YAML gets exactly this, because ESPHome has a component
> of the same name that takes `id` and `update_interval` and nothing else:
>
> ```
> debug: [source /config/esphome/ha-esp32p4.yaml:48]
>   [stats] is an invalid option for [debug]. Please check the indentation.
> ```
>
> Reported from a real build. Nothing about a panel's firmware knows what
> `stats` is: it is the SENDER that prints that line, and the sender runs
> here, in the add-on.

Home Assistant itself offers no way to clear an add-on's log: the Supervisor
owns that buffer, an add-on only writes to its own output, and there is no
button and no setting for it here or anywhere else. Restarting the add-on
starts a new container but does not erase what came before. So the only real
lever is how much goes in, which is what the paragraph above is about.

That is the whole form, on purpose. `ha_send.py` has a dozen more settings --
`capture_quality`, `urgent_fps`, `urgent_window`, `browser`, `browser_arg`,
`render_width`/`render_height`, `rect_cost`, `freeze_animations` -- and every
one of them has a default that is right for a panel. A form nobody can read is
a form where the setting that matters gets missed, so they are not offered
here. Run `ha_send.py --help` to see them. They cannot be added through the
Configuration page's YAML view either: Home Assistant removes any option the
add-on does not declare, with a warning in its own log, before the add-on ever
sees it.

## A panel as a launcher, and the way back

The add-on builds the home page itself, from a list you fill in. Put `launcher`
in a panel's `url:` and it starts there:

```yaml
launcher:
  layout: classic             # classic (existing page), or dashboard
  theme: dark                 # dark or light
  columns: 0                  # 0 lets the panel decide
  align: left                 # left, center, right
  tiles: cards                # cards, or buttons (icon on top, name below)
  focus_color: theme          # the frame around the link a remote is on
  tile_background: solid      # solid, or transparent: the icon and the name only
  tile_size: medium           # medium, small or tiny
  tile_text_color: theme      # the colour of the links' names
  avatar: false               # a small robot face in the corner, moved with a finger
  avatar_voice: ""            # the voice assistant it follows; empty: the only one
  voice_links: false          # "ouvre Jellyfin" to the voice assistant opens it
  clock:
    show: true                # the time and the date above the links
    size: medium              # small, medium, large, huge
    color: theme              # a palette name, or theme for the theme's colour
  date:
    size: medium              # the same four
    color: theme              # the same palette names
  weather:
    show: true                # show the configured weather on the home page
    entity: weather.forecast_home   # empty for none
    size: medium
    color: theme              # the temperature's colour, the same palette names
  background:
    source: http://homeassistant:8123/local/wall.jpg
    clear: false              # true uses the theme background instead
    motion: false             # let a GIF or an MP4 actually move
    blur: md                  # off, sm, md, xl
    dim: 40                   # 0..100
  slideshow:
    enabled: false
    seconds: 30
    fade: 1
    rescan: 60
links:
  - name: Home Assistant
    url: http://homeassistant:8123/lovelace/0
    icon: home-assistant
    group: Maison
    description: Salon, lumieres, volets
    token: eyJhbGciOi...          # the dashboard's long-lived token
  - name: Jellyfin
    url: ""
    icon: jellyfin
    group: Media
    description: Films et series
    quality: 40                 # a film needs far fewer bytes than text
panels:
  - name: salon
    host: ""
    url: launcher
    width: 800
    height: 1280
```

**Try the Cinema dashboard.** On a landscape panel, `layout: dashboard`
puts Portall, the clock and date, the assistant robot and the weather in a
left column (about 26% of the width), with the apps in the remaining space.
Nine links form a three-by-three grid, with each icon above its name. The
Settings button is at the bottom left, under the weather. It opens the
**Appearance of the page of links** editor. Its six sections cover the layout,
theme and columns; tile styles, sizes and colours; clock and date; weather
visibility and style; robot visibility; and the background source, movement,
blur and dimming. Every choice is drawn inside the page, so a touch sent from
the panel can reach it. Native browser dropdowns could open in 4.52.0 but
could not be selected through the touch stream.

**Apply** saves the changed appearance values and reloads the home page. In
the Home Assistant add-on, it also saves them in the add-on's configuration;
refresh its Configuration page to see the updated values. If saving fails,
the editor reports the error and keeps your draft. **Cancel** keeps the previous
values. **Reset** restores the shared page's appearance to Portall's defaults;
on a screen's own page, it removes that screen's visual overrides so the page
inherits the current shared appearance. Links and service settings are kept.
The editor also stays available in the classic layout. Local videos are
streamed rather than read into memory in full.

The voice assistant, weather entity, morning automation and screen-saver
activation are still configured in the add-on. A launcher shared by several
panels shares its saved appearance; use a panel's own `launchers:` entry for
independent appearance choices. Changes made in Home Assistant's Configuration
page take effect after restarting the add-on. A configured wallpaper and one
chosen on the screen now use the same setting, so an old download cannot mask
a later configuration change.

For installations upgraded from 4.52.5 or earlier, old local appearance files
and wallpaper selections are kept. In the add-on they no longer override its
configuration automatically. If previous choices exist, **Import previous
settings** in the editor lets you explicitly copy them into the configuration
of that shared page or screen. Docker/systemd installations without Supervisor
keep using their local preference files; their Reset returns to their supplied
configuration and removes a wallpaper selected in Files.

In Configuration, under **4 · Look of the page of links**, choose the values
below and restart the add-on. `tiles: cards` or `tiles: buttons` makes no
difference in this layout: the dashboard uses its own tile shape. A light
theme is also available by choosing `theme: light`.

```yaml
launcher:
  layout: dashboard
  theme: dark
  columns: 3
  tile_size: medium
  tile_text_color: theme
  tile_background: solid
  avatar: true
  tiles: cards
  clock:
    show: true
    size: medium
    color: theme
  date:
    size: medium
    color: theme
  background:
    source: ""
```

These settings also work in a screen's own `launchers:` entry under
**5 · A screen's own page of links**. Existing configurations keep
`layout: classic` by default. To return to the existing presentation, set
`layout: classic` and restart. Your links stay configured.

**Two shapes of link in the classic layout, `tiles:`.** `cards` (the default) are wide cards with
the icon beside the name and the description underneath. `buttons` are
smaller buttons, laid out like a panel built with LVGL: the icon on top, the
name underneath, a light gradient, and a press that pushes the button down.
A button is always the same size (about 150x100 on a 1024x600 screen) and
does not show the description; `columns:` says how many sit on a row
without stretching them. Each panel's own launcher can choose its own.

**The link a remote or a gamepad is on, `focus_color:`.** A frame is drawn
around the chosen link, in the theme's own colour by default. On a light
theme or a pale wallpaper that colour barely stands out, so pick one that
does from the same list as the clock's colour -- `black` or `yellow` for
example. Each panel's own launcher can choose its own.

**Links over a wallpaper: `tile_background:`, `tile_size:` and
`tile_text_color:`.** With a picture behind the links, the links can let it
show:

- `tile_background: transparent` draws only the icon, in its own colours,
  and the name -- no ground, no frame, no shadow. The name gets a soft
  shadow so it still reads over a pale sky. A press and the frame of a
  remote still show.
- `tile_size: small` draws the links at 80 %, `tiny` at 65 %: the button,
  its icon and its name shrink together, and a finger still lands on the
  link it is on.
- `tile_text_color:` colours the names, from the same list as the clock's
  colour. On a pale wallpaper `black` reads better than the theme's white.

Each panel's own launcher can choose its own.

**A face on the launcher, `avatar:`.** A little robot the size of a button,
in the bottom right corner: a dark head that is all screen, headphones on,
and two big glowing blue eyes that change shape with what it feels, in the
manner of the EMO desk robot. Put a finger on it and slide to move it
anywhere on the screen; it stays where it is left, across restarts, and each
panel's own launcher keeps its own spot. It blinks and glances now and then,
and is otherwise still, so a launcher nobody touches costs a few small
pictures of its eyes rather than a stream.

Its expressions, and what sets each one off:

| it looks | when |
|---|---|
| eyes like two arcs, a wink, or hearts for eyes (at random) | you tap it |
| `> <`, laughing | three taps in a row |
| cross, with red eyes | five taps in a row |
| spirals for eyes, dizzy | you drag it fast |
| big round eyes, surprised | you start moving it |
| its headphones light up | the voice assistant is listening |
| looks up, with little dots | the voice assistant is thinking |
| a small mouth that opens and closes | the voice assistant is answering |
| one eye narrowed, suspicious | the voice assistant listened and heard nothing it could use |
| heavy eyes and a drop of sweat | it is 25 °C or more and clear |
| pale eyes and a snowflake | it is 5 °C or less |
| a small cloud | it rains |
| half-shut eyes, with z's | from 22 h to 7 h |
| the eye on that side grows | it looks to one side |

Every expression lasts two or three seconds and then goes back to what it
was. The mouth that moves while the voice assistant answers is the one
animation that runs by itself, and only for as long as the answer.

**It lives with the house.** Nothing to set for any of this:

- **It looks at what you do**: at the tile a remote or a gamepad has just
  chosen, and towards where a finger lands. When it looks to one side the
  eye on that side grows and the other shrinks, as a head turning would.
- **It says hello when the screen comes back on**: a smile and a word in a
  little bubble, "Bonjour" or "Bonsoir" on a panel set to French
  (`locale: fr-FR`), "Hello" otherwise. The add-on learns the screen went
  dark from the panel's YAML: `- portall.sleep:` where the backlight goes
  off, and `- portall.wake:` where it comes back on (a touch, a presence
  sensor), as `yaml/guition-voice-bluetooth.yaml` does. No id is needed.
- **It feels the weather** of the launcher's own weather entity, as the
  table above says. No weather entity, no weather on its face.
- **At night, from 22 h to 7 h, it dozes**, eyes half shut, with a few z's.
  A tap still makes it smile, and the voice assistant still wakes it.
- **It opens the link you ask for.** Said to the voice assistant while the
  launcher is showing ("ouvre Jellyfin", see `voice_links:`), the face looks
  at the tile, the tile goes down, and the link opens, just as it does under
  a finger. Asked for while another page is open, the link opens straight
  away, as before.

**It follows the voice assistant, `avatar_voice:`.** When somebody says the
wake word, the face opens its eyes wide while it listens, looks up while Home
Assistant thinks, and smiles while the answer is spoken, then goes back to
rest. Waves beside it say it is listening and a bubble that it is thinking;
the robot says both with its antenna instead, blue for listening, amber for
thinking and green while it answers. A tap in the middle smiles for a moment and returns to whatever the
voice assistant is doing.

Nothing is set on the panel for this. A panel with ESPHome's
`voice_assistant:` appears in Home Assistant as an **assist_satellite**
entity, and that entity's four states -- idle, listening, processing,
responding -- are what the face follows. They are Home Assistant's own and do
not change from one ESPHome release to the next, where the firmware's own
settings do. The add-on reads them with the credential the Supervisor gives
it, the way it reads the weather; the page never talks to Home Assistant.

- **Empty** (the default) follows the only voice assistant Home Assistant
  has. With several, the log names them all and the face follows none.
- **An entity**, `assist_satellite.guition_assist_satellite` say, follows that
  one. Put it on each panel's own launcher when each panel has its own.
- **`off`** follows none.

A panel that has no voice assistant yet: the repository carries two Guition
10" configurations with the wake word "Okay Nabu" on the panel, the voice
assistant and portall, both validated with `esphome config` on ESPHome
2026.8.2 and on the development version, neither yet run on a board. Pick
the one that matches where the panel's sound goes:

- **`yaml/guition-voice-bluetooth.yaml`** -- the sound goes to a Bluetooth
  speaker through a USB dongle. The answer is spoken there too. Nothing plays
  on the panel's own loudspeaker, which is what leaves the microphone free.
- **`yaml/guition-voice.yaml`** -- the sound comes out of the panel's own
  loudspeaker. On these boards the microphone and that loudspeaker share
  their clock pins, and ESPHome cannot run one I2S bus both ways at once, so
  this file uses two buses and runs the panel's sound at 16 kHz. Read its
  first paragraph before copying its audio into another board's file.

**Open a link by voice, `voice_links:`.** Turn it on and say *"ouvre
Jellyfin"*, *"lance YouTube"*, *"mets Orange TV"* -- or *"open Jellyfin"* --
to the panel's voice assistant, and that panel opens the link.
*"Retour à l'accueil"* (or *"go home"*) brings it back to its own page. The
voice assistant answers *"J'ouvre Jellyfin"*.

For this the add-on writes **one automation** into Home Assistant, named
*Portall : ouvrir un lien à la voix*, and keeps it in step with your links:
add or rename a link and it is rewritten at the next start. Turn the option
off and it is removed. Edits made to it by hand are replaced, so change the
links rather than the automation. It needs nothing else: no sentence to
paste, no configuration file.

- **The link is opened on the panel that heard it.** With one panel there is
  nothing to set. With several, each panel's launcher (under `launchers:`)
  says which voice assistant is its own in `avatar_voice:`, and that is how
  the add-on knows which screen to use.
- **A panel's own links come first**, so two panels can each have their own
  "Jellyfin". A link only the house has is still opened.
- **Say the link's name as it is written -- or give it other words.** The
  voice assistant writes down what it hears, and an English name in a French
  sentence often comes out wrong: *"Jellyfin"* becomes *"gelée fine"*. Look at
  the line `Speech recognised as: "..."` in the panel's log, and put what it
  wrote in the link's **`voice:`**, separated by commas:

  ```yaml
  links:
    - name: Jellyfin
      url: http://192.168.1.2:8096/
      voice: gelée fine, jelly fin
  ```

  The wake word written in front (*"Ok Nabu, ouvre..."*) and words like *"la
  page"*, *"l'appli"* or *"s'il te plaît"* are already taken care of. A word
  that is already another link's name is left out, and the log says so. A
  name made only of an emoji is named by its first `voice:` word, or left out
  if it has none.
- **The automation names your links exactly**, rather than taking any word
  after "ouvre". That is deliberate: Home Assistant asks an automation's
  sentences before its own commands, so a catch-all "ouvre ..." would take
  "ouvre le volet du salon" away from your covers. Only your links' names are
  taken.

The same automation fires an event, `portall_open`, and anything can fire it:
an automation or a script -- and so a dashboard button that runs the script --
can open a link with this step:

```yaml
- event: portall_open
  event_data:
    link: Jellyfin      # a link's name, or home
    panel: salon        # which screen; needed only with several
```

**Dictate into the page, with the same option.** With `voice_links:` on, say
*"écris recette de crêpes"* (or *"tape ..."*, *"type ..."*) and the words are
typed into the field the screen is waiting in -- a search box, a login, a
message. Say *"cherche Les Simpson"* (or *"recherche ..."*, *"search
for ..."*) and the search field is filled, what it held is replaced, and the
search is sent. The voice assistant answers *"J'écris"* or *"Je cherche"*.

- **The field the screen is on**, in a frame too (a Home Assistant add-on's
  page is one). With nothing selected, *"cherche"* finds the page's own
  search field by itself.
- **Nothing to type into** -- a photograph, a video: nothing is typed, and the
  add-on's log says so. Tap the field first, then say it again.
- **The words never go into the add-on's log**, only how many characters
  were typed: somebody may dictate a password.
- **Only sentences that begin with those words**, which no Home Assistant
  command does, so nothing is taken from your own commands. An automation
  of your own whose sentence names its words exactly still wins.

The same event types from anywhere: `link: type` (or `search`) and `text:`.

```yaml
- event: portall_open
  event_data:
    link: search
    text: les simpson
    panel: salon
```

**Send the page to your telephone, with the same option.** Say *"envoie ça
sur mon téléphone"* (or *"partage la page sur mon portable"*, *"send this to
my phone"*) and the page the screen shows arrives on your telephone as a
notification of Home Assistant's app; touch it and the page opens there. The
voice assistant answers *"Je l'envoie sur ton téléphone"*.

- **Which telephone**: the one named in *1 · Common settings > Telephone*
  (`phone:`) -- `notify.mobile_app_<your phone>`, several separated by commas.
  Left empty, every telephone that has Home Assistant's app gets it, and the
  log names them so you can pick one.
- **A page of Home Assistant** is sent as its path, which the app opens
  inside itself, at home or away. Any other page opens in the telephone's
  browser.
- **The launcher, the Files page and the bookmarks** belong to the screen and
  cannot be opened anywhere else: nothing is sent, and the log says so.
- **The page's address never goes into the add-on's log**, only the site's
  name: an address can carry anything.

The same from anywhere, a dashboard button say, with `link: send` -- and
`phone:` to send to one telephone in particular:

```yaml
- event: portall_open
  event_data:
    link: send
    panel: salon
    phone: notify.mobile_app_iphone_de_lea
```

### Each panel its own launcher

In the settings form this is section **🧩 4**, under the name the form shows in
your language; the key in **Edit in YAML** is `launchers:`. The form's six
sections, in order: 🖥️ 1 screens (`panels`), 🔗 2 shared links (`links`),
🎨 3 look of the page of links (`launcher`), 🧩 4 a screen's own page of links
(`launchers`), ⚙️ 5 common settings (`defaults`), 🐞 6 diagnostics (`debug`).

`links:` and `launcher:` at the top are the **house's** launcher, shown on
every panel that has nothing of its own. To give a panel a launcher of its own
-- its own links, its own number across, its own clock, background and
everything else, independent of every other panel -- add an entry for it under
`launchers:`, named by the panel's `name:`:

```yaml
panels:
  - name: salon
    url: launcher
    width: 800
    height: 1280
    ...
  - name: cuisine
    url: launcher
    width: 1024
    height: 600
    ...
launchers:
  - panel: salon
    columns: 4
    links:
      - name: Jellyfin
        url: http://192.168.1.2:8096/web/#/home
        icon: jellyfin
        quality: 40
      - name: YouTube
        url: https://www.youtube.com/tv
        icon: youtube
  - panel: cuisine
    columns: 3
    theme: light
    clock_size: medium
    background: http://192.168.1.3:8080/cuisine.jpg
    links:
      - name: Home Assistant
        url: http://homeassistant:8123/lovelace/2
        icon: home-assistant
      - name: Reolink
        url: https://192.168.1.22/
        icon: reolink
```

An entry's links take the same settings as the house's -- `icon`, `group`,
`description`, `quality`, `fps`, `max_rate`, `user_agent`, `token` -- and apply to that
panel only. Everything else in an entry is optional; left out, it is the house
launcher's:

| in an entry | the house's setting it replaces |
|---|---|
| `theme`, `columns`, `align`, `tiles`, `focus_color`, `tile_background`, `tile_size`, `tile_text_color`, `avatar`, `avatar_voice` | `launcher: theme`, `columns`, `align`, `tiles`, `focus_color`, `tile_background`, `tile_size`, `tile_text_color`, `avatar`, `avatar_voice` |
| `clock`, `clock_size`, `clock_color` | `launcher: clock: show`, `size`, `color` |
| `date_size`, `date_color` | `launcher: date: size`, `color` |
| `weather`, `weather_visible`, `weather_size`, `weather_color` | `launcher: weather: entity`, `show`, `size`, `color` |
| `background`, `background_clear`, `background_motion`, `background_blur`, `background_dim` | `launcher: background: source`, `clear`, `motion`, `blur`, `dim` |
| `slideshow`, `slideshow_urls`, `slideshow_seconds`, `slideshow_fade`, `slideshow_rescan` | `launcher: slideshow: enabled`, `urls`, `seconds`, `fade`, `rescan` |
| `slideshow_after`, `slideshow_clock`, `slideshow_date`, `slideshow_weather`, `slideshow_avatar` | `launcher: slideshow: after`, `clock`, `date`, `weather`, `avatar` |

They are written flat rather than in groups because a group inside a list
entry is compulsory in Home Assistant's add-on options: every entry would have
to spell out every group.

**Tokens are the one thing shared.** A panel with its own launcher is also
given the house's link tokens, after its own: a token is a key to an address,
not a look, and a Home Assistant tile without one asks to log in. So the Home
Assistant token only needs to be written once, on the house's link.

Each panel's launcher is served on its own, so nothing on one reaches the
other. At startup the log says which launcher each panel is on:

    [salon] launcher: its own, 2 link(s)
    [bureau] launcher: the house's, 8 link(s). To give this panel its own ...

An entry whose `panel:` names no panel is said in the log, with the panels
there are.

**The number across belongs to the screen.** Four across suits a 1280x800 and
does not suit a 1024x600: measured in the add-on's own browser, the tiles are
220 px wide there and the names break **inside** words -- "Jellyfi n", "YouTu
be", "Proxm ox". At three across they are 298 px and no word breaks. `0` lets
the panel decide, which gives three across at 1280x800 and two at 1024x600.

### Coming back

A panel has no Back button, no address bar and no keyboard, and a site playing
full screen swallows whatever the page is given. So the way home is decided in
the sender, before the page sees anything: **hold the top-left corner**, or
**swipe sideways out of it**. A faint mark is drawn there when a page arrives
and fills while a finger is held, so the gesture can be found by somebody who
was never told about it.

**Or swipe in from an edge**, if a screen prefers it. The simplest place to
choose is on the screen itself: **Réglages** on the page of links, section
**Navigation**, *Revenir à l'accueil*. It takes effect at once, without a
restart, and it is saved in that screen's *Advanced* as **`home_gesture`**, so
the add-on's form shows the same choice:

| `home_gesture` | the way home |
|---|---|
| `corner` (or empty) | the top-left corner, as above |
| `bottom_edge` | a swipe up from the bottom edge -- the gesture a tablet already taught everybody, and the one a hand finds without looking |
| `left_edge` | a swipe right from the left edge |
| `right_edge` | a swipe left from the right edge, the way a telephone goes back |
| `top_edge` | a swipe down from the top edge; inside a link it starts on the bar, without pressing its buttons |
| `both` | the corner or the right edge |

With any edge, the corner is an ordinary part of the page, which suits a site
with its own button there. The swipe starts within that edge's last 6% (77 px
of a 1280-wide side) and has to go a tenth of that side towards the middle,
more straight than not. A tap there and a drag along the edge are still the
page's, so a scrollbar on that side keeps working. A short bar is drawn
against the edge when a page arrives, and it brightens as the finger moves.

From the bottom, a swipe up that starts on the on-screen keyboard still goes
home, and the key it started on is not typed. On a page that scrolls, a drag
up that starts in the bottom band is the way home rather than a scroll, as on
a tablet: start a scroll a little higher. The log says `Home: back to ... --
swiped in from the edge`.

**Inside a link there is also a bar** across the top of the screen, which
works like a browser's: **←** back a page, **⟳** reload, **⌂** the link's own
first page (for a Google link, `https://www.google.com`), and beside them the
address of the site. It stays inside the link: **←** stops on the link's first
page and **⌂** never goes to the launcher -- the corner does that, and so
does **holding ←** for a moment, since that is where the corner is.

**★ opens your bookmarks**: the ones Chrome keeps in this screen's profile,
grouped by folder the way Chrome shows them. They are there once Chrome itself
has been signed into your Google account with sync on in this screen's
profile. Tap one to open
it -- signed in, as if its address had been typed -- and **←** brings you back
to the list. The add-on's log says at each start how many it found
(`Bookmarks: N in this screen's profile`); none means Chrome has not brought
them into this screen's profile.

It has a strip of its own, the way a browser's toolbar does: the site is shown
below it, never under it, so a search box at the top of a page is always the
search box and never a button of the bar. It is never shown on the screen's
own page, nor on Home Assistant -- opened from a tile or not, it has its own
arrows and keeps the whole screen. A press
on it is decided by the add-on and never reaches the site, so it works on a
page that swallows everything else.

### A video takes the whole screen

When a video plays inside a link -- Jellyfin, Netflix, Orange TV, YouTube --
the bar goes away after **three seconds** and the video has the whole screen.
A player inside a page, like YouTube's ordinary site, is put in full screen
with the site's own controls and subtitles. **Pause the video and the bar
comes back** a second later; play it again and it goes again.

What counts is a video **playing with its sound on** and taking at least a
fifth of the screen, so a muted preview or a camera tile on a page never hides
anything. While a finger has just touched the screen the bar stays, so it does
not vanish on its way to a button. The corner still goes home whatever plays.
If the site's own button leaves full screen, the bar comes back and stays
until that video stops. A new page always arrives with its bar.

**A link used for browsing keeps its bar**: turn on **`keep_bar`** on that
link -- Google, a search page -- and every page opened from it keeps **←**,
**⟳** and **⌂** even while a video plays, because what is wanted there is the
way back to the results.

The change is a **crossfade**: for a third of a second the screen blends from
the page into the full-screen video, rather than cutting from one to the
other. It costs what a third of a second of video costs, and with `stats` on
the line counts those pictures as `faded`. Coming back to the bar is not
faded.

The add-on's log says each time what it did: `Video: playing, so the bar
stands aside`, `Video: full screen on ...`, `Video: the bar is back (the video
stopped)`, or `Video: <address> keeps its bar (keep_bar)`.

### Scrolling like a tablet: `glide`

A finger dragged on the panel scrolls the page, and by default the page stops
the moment the finger lifts. Turn on **`glide`** in a panel's *Advanced* and a
page **flicked** with a finger carries on after the lift and slows down, as on
a telephone or a tablet. A finger laid on a gliding page stops it -- and that
touch clicks nothing, so you can stop a list without opening what was passing
under your finger. A finger that stops moving before it lifts does not glide.
A tap is a tap either way.

It is an option on trial. While the page glides, every picture is a whole
screen, so how smooth it looks depends on the screen's Wi-Fi, as any scroll
does.

### A press you can see, as on Android

On Portall's own pages -- the page of links, its **Réglages**, the **Files**
page and the bookmarks -- a button shows a press the moment a finger lands on
it: a circle that grows from under the finger inside the button, stays while
the finger is down and fades when it lifts, as on an Android telephone. A
drag that starts on a button takes it away and presses nothing.

It is there on every screen whose home is the page of links, with nothing to
set. Sites keep their own pressed look -- Home Assistant has its own ripple --
so nothing is drawn over theirs.

Before this, a press could not show while the finger was down: the panel only
tells the page about a finger once it has lifted, because until then nobody
knows whether it is a tap or a scroll. The circle is drawn from what the
add-on already knows the moment the finger lands.

### Downloads

What a page downloads is kept, one folder per screen, and the bar says so --
the add-on fetches the file itself, with the page's cookies, rather than
letting the browser download it --
*Téléchargement de …*, then *… enregistré*. They are used on the screen
itself, from the Files page below. The files are kept in the add-on's own
storage and are left out of its backups. (Until 4.39.0 they were listed on the
add-on's web page too; that page is about accounts now.)

### Tiles that switch a light, run a scene or show a temperature

Put a Home Assistant **entity** where a link's address goes, and its tile acts
instead of opening a page:

```yaml
links:
  - name: Salon
    url: light.salon
  - name: Volet
    url: cover.volet_salon
  - name: Cinéma
    url: scene.cinema
  - name: Température
    url: sensor.salon_temperature
```

The entity's name is the one shown in Home Assistant under Settings > Devices
& services > Entities. A touch, or OK on a remote:

| the address starts with | a touch | the tile shows |
|---|---|---|
| `light.` | switches it on or off | on in colour, off greyed, and the brightness |
| `switch.` `fan.` `input_boolean.` `automation.` | switches it | on or off |
| `cover.` | opens or closes it | open, closed, or how far open |
| `scene.` `script.` | runs it | « Lancé » for a moment |
| `button.` `input_button.` | presses it | « Lancé » for a moment |
| `sensor.` | nothing | its value and unit, for example 21,5 °C |
| `binary_sensor.` | nothing | open or closed, detected or clear, by its kind |
| `climate.` | nothing | the temperature in the room |
| `person.` `device_tracker.` | nothing | at home or away |
| `lock.` `alarm_control_panel.` | **nothing, on purpose** | locked, unlocked, the alarm's state |

**A lock and an alarm are only ever shown.** A touch on a screen in the
hallway, or a child's hand, must not open the front door. A valve is shown and
never switched for the same kind of reason.

The tile is drawn like the others, in the launcher's own look, and takes its
icon from what it controls when the link names none (a bulb for a light, a
plug for a switch, a window for a cover). The words follow the screen's
`locale:`.

**It costs nothing while nothing changes.** The add-on follows these
entities in Home Assistant itself and the page is told only when one moves, so
a light switched from the wall changes one tile on the screen and nothing
else. The page never holds a token: a touch asks the add-on, which calls Home
Assistant with its own credential.

Such a tile has no « ouvre … » sentence in the voice links: Home Assistant
already understands « allume le salon » for a light, and a sentence of this
add-on would take it away.

If a tile says **Introuvable**, Home Assistant has no entity by that name; the
add-on's log names it once. **Indisponible** is Home Assistant's own word for a
device it cannot reach. **Échec** after a touch means Home Assistant refused
the call; the log says what it answered.

### The Files page, on the screen itself

Give a launcher a link whose url is the word `files`:

```yaml
links:
  - name: Fichiers
    url: files
    icon: dossier
```

`icon: dossier` (or `fichiers`, `folder`, `files`) draws a blue folder in a
rounded square, the way an app looks on a telephone; `internet`, `web`,
`navigateur` and `browser` draw a compass on green and blue, for a link to a
web browser or a search page.

Its tile opens a page listing every screen's downloads, newest first. Touch
one and it opens on the screen: a picture is shown, a film or a song plays, a
PDF is shown in the browser's own viewer, a text file is shown as text.
Anything else says it cannot be opened on the screen.

A picture or a film has **Mettre en fond d'écran**: it becomes the launcher's
wallpaper at once, with no restart, and stays it across restarts. A film
chosen this way plays -- which costs a whole panel of picture for every frame
it moves, see the wallpaper section. In the Home Assistant add-on, this choice
updates the page's background source in the add-on configuration too.
**Retirer ce fond d'écran** selects the theme background. In standalone
Docker/systemd installations, removing a selected download restores the
background supplied in the configuration instead.
**Supprimer** asks for a second touch, then deletes the file.

The browser the add-on downloads plays WebM, MP3, Opus, Ogg, WAV and FLAC, and
not H.264 or AAC -- most `.mp4` films. On a box where the add-on runs Google
Chrome those play too; the sender's `Browser: decodes H.264` line at startup
says which.

"Ouvre Fichiers" works by voice like any other link.

Two settings, on the panel:

```yaml
panels:
  - name: salon
```

**There were briefly two quick taps as a third way, and they are gone.**
Counting taps costs the corner: the first of two cannot be acted on until the
window for the second has passed, so a tap there was either 450 ms late or
never delivered. That is fine on a dashboard and wrong on a page with its own
control in that corner, and no setting makes it not so -- the delay is what the
gesture is. Two ways home, both of which leave the corner alone.

The startup line says where the corner is and what it passes through:

```
Home: corner 14% (179x112 of the page), hold 0.6s, a tap under 0.35s reaches the page, settle 150ms
```

The corner is 14% of each axis -- on a 1280x800 page, 179x112 -- and the mark
drawn on screen is the same rectangle the sender tests, so what is pressed and
what is seen cannot drift apart.

**A quick tap in that corner reaches the page**, at the default, with no
delay at all -- so whatever a page puts there stays usable.

**A press LONGER than 350 ms does not**, and that half is deliberate. It was
somebody attempting the hold and letting go early, and delivering it is what
used to open Home Assistant's sidebar -- the corner covers that button, so
every failed attempt pressed it and repainted the screen. The mark lights up
instead, to say the gesture is there.

So the corner is an ordinary part of the page for a quick tap and a dead zone
for a slow one. A drag out of it scrolls normally, and the sideways swipe is
unaffected.

**How long coming home actually takes.** The hold is only part of it. A panel
that starts on the launcher used to pay a further **three seconds** on every
trip home: that wait exists because Home Assistant paints in stages -- shell,
then cards, then their data -- and the first picture is the one every later
difference is measured against. A page of links has no such staging, and since
3.3.0 the add-on says so outright. And since 3.3.1 measured what that wait is
actually for -- `first picture 0.0s after the page opened`, so the picture was
ready the moment the wait ended -- the launcher's own settle is **150 ms**
(300 until 4.31.3).

Coming home is therefore the hold -- **0.6 s** since 4.31.4, a full second
before -- plus about a fifth of a second. The sideways swipe out of the corner
needs no hold at all, so it is the quickest way home. The log says so in
three pieces, so a slow return can be blamed on the right one:

```
Home: corner 14% (179x112 of the page), hold 0.6s, a tap under 0.35s reaches the page, settle 150ms
Home: back to http://127.0.0.1:8099/ -- held 0.6s, opened in 0.2s
Home: first picture 0.0s after the page opened
```

### A Bluetooth remote, and what it does inside a link

A panel can drive a USB Bluetooth dongle, and a remote or a keyboard paired to
it reaches whatever page the panel is showing. That is the board's half, and
it is one line in the panel's own ESPHome YAML:

```yaml
portall_bt:
  id: dongle
  host_stack: bluedroid
  hid: true        # a Bluetooth keyboard or remote
  audio: true      # an AVRCP remote, e.g. the buttons on a car kit or headset
  keys: true       # send what it presses to the page
```

`keys: true` finds the panel's own `portall:` block by itself -- there is only
one per board -- so nothing has to be named. The board sends the key up the
same socket the touches use, and the add-on replays it into the browser.

**What each button does:**

| on the remote | in the page |
|---|---|
| arrows | ArrowUp / ArrowDown / ArrowLeft / ArrowRight |
| OK / Enter | Enter |
| Back / Exit | Escape -- back *within* the page |
| **Menu** | **leaves the link and goes back to your launcher** |
| page up / page down | PageUp / PageDown |
| **play, pause, stop** | **pauses or plays whatever is playing on the page** |
| **next, previous** | the site's own next and previous -- or ten seconds forward and back |
| volume | nothing here -- it is the speaker's own |

Menu is the one worth knowing about: before it existed, once a link was open
the only way back was the corner gesture on the glass, which is no use to
somebody sitting down with a remote in their hand. It is the same destination
the corner reaches -- the panel's own `url:`.

**Play and pause work from every remote there is**: a car's steering wheel and
a headset's button (AVRCP), a television remote's or a keyboard's media keys
and a Shield (HID), the iPhone's Control Centre remote, and `remote: true`'s
play button in Home Assistant. The add-on asks the page's **own player**
first -- the same way a laptop's media keys reach YouTube, Spotify's web player
or Jellyfin -- so "next" on a page with a playlist is that page's next item.
Where a page has no player of its own, it pauses the video or the sound itself,
and "next" becomes ten seconds forward. The log says which it did:

```
Media: play/pause -> pause, through the site's own player
```

An automation can do it too, with `portall.key: pause` (or `play`,
`play_pause`, `stop`, `next_track`, `previous_track`) in the panel's YAML --
the film stops when the doorbell rings.

**A key wakes a dark panel and presses nothing**, exactly like the tap that
wakes it: the screen lights up and the page is left alone. And for a remote to
keep the screen on while you use it, give the panel's `portall:` block the same
lines its touch screen has in `on_touch:`:

```yaml
portall:
  # ...
  on_key:
    - light.turn_on: backlight
    - script.execute: screen_timeout
```

**A Bluetooth keyboard sends everything**, not only those: letters, Tab,
Backspace and the rest go straight into whatever the page has focused, which
is what a sign-in form wants.

**A gamepad works too, and its d-pad is the arrows.** Pair it the same way,
with `hid: true`:

| on the controller | in the page |
|---|---|
| d-pad | the four arrows |
| A | Enter |
| B | Escape |
| Back | Escape |
| Home | leaves the link, back to the panel's own `url:` |
| play / pause, next, previous | the video on the page -- see above |
| everything else | nothing yet -- see below |

**Nothing in that table is a guess about your controller.** Every HID device
carries a *report descriptor* saying which bits of which report mean what, the
panel reads it when the controller connects, and the mapping is applied to
what the device says about itself. An earlier version instead carried byte
offsets measured off one NVIDIA Shield, and on a real panel it put `up` under
every direction while X and Y did nothing at all -- which is what a fixed
table does the moment it meets a controller it was not written against.

The line to look for at boot says whether yours was read:

```
input device 0955:7214 described itself: 96 bytes, 23 fields
```

A diagonal on the d-pad deliberately moves nothing: a grid of tiles has no
diagonal, and a cleaner press is the answer.

**The other buttons name themselves in the log, once each**, because what X or
Start should mean in a page is not something this can know:

```
gamepad: button 4 is pressed and has no meaning in a page
```

Send that line saying which button it was and it can be given one.

### A telephone is a remote too, and it needs no Bluetooth at all

`remote: true` on the panel's own `portall:` block puts eight buttons in Home
Assistant -- up, down, left, right, OK, back, home and play pause:

```yaml
portall:
  id: panel
  # ...
  remote: true
```

They appear on the panel's device page beside its other entities, so the Home
Assistant app on any telephone drives the page the panel is showing, and a
dashboard card can lay them out as a cross. They press through exactly what a
paired remote presses through -- a HID usage on the same socket -- so the two
cannot disagree about what `up` means.

**Why this is worth having beside a Bluetooth remote rather than instead of
one.** Two devices people already own cannot be paired to a panel at all:

- **an iPhone cannot be a Bluetooth HID device.** A panel is a HID *host*; a
  telephone is on the other side of that, whatever the dongle.
- **a recent Xbox controller speaks BLE.** Microsoft's firmware v3 and v4 use
  Bluetooth Classic and pair here; v5 and later moved to Bluetooth Low
  Energy, which this component does not host -- so such a controller answers
  no scan and reads, from the panel, exactly like one that is switched off.

A button in Home Assistant needs neither. It also needs no line of sight and
no batteries, which is most of what a remote is for.

**And the iPhone's own remote widget drives it too** -- the one in Control
Centre, built for an Apple TV. That is `homekit: true` in this add-on's
options rather than anything on the board; see **The remote in the iPhone's
Control Centre** below.

What it is NOT is an Apple TV. The widget lists Apple TVs, which speak Apple's
own Companion Link, *and* HomeKit accessories of the Television kind, which
speak an open protocol. This add-on is the second, and never pretends to be
the first.

**Home and Back are not gamepad buttons**, and it is worth knowing why. On a
Shield, Home, Back, Search, Play/Pause and the volume keys are HID *consumer*
keys (Linux's own `hid-nvidia-shield.c` maps Home as usage `0x223`), so they
arrive on a separate report entirely and never touch the button bits. The
descriptor names them, so Home and Back work without anything further -- but a
controller that sends its media keys some other way will show up as a report
shape instead:

```
a report this cannot read: 3 bytes, id 0x08, starting 08 23 02
```

One line per report shape, so a report that only appears when you press one
button still gets named. `show_reports: true` prints the descriptor and every
report that changes, which is what to turn on if a button does nothing.

### The remote in the iPhone's Control Centre

Turn on **`homekit`** in this add-on's options, under *Defaults*. Each panel
then appears as a television in the Home app, and in the remote widget of the
iPhone's Control Centre -- the one built for an Apple TV -- beside whatever
else is listed there.

```
Defaults
  homekit: true
```

Restart the add-on and read its log. Each panel prints a line and a QR code:

```
[salon] HomeKit remote "salon" is waiting to be paired on port 21180 --
        open the Home app on the iPhone, Add Accessory, More options, and
        enter 856-43-076
```

Point the iPhone's camera at the QR code in the log, or type the eight digits
in the Home app. That is the whole of it. **Unpairing** is removing the
accessory in the Home app, exactly like any other.

What the widget's buttons do:

| button | what the panel does |
|---|---|
| the pad, and its swipes | up, down, left, right between the launcher's tiles |
| the centre of the pad | Enter -- opens the tile |
| **Retour / Back** | **back to this panel's own page, the launcher** |
| ⓘ | Escape -- back *within* the page, where a page listens for it |
| play/pause, next, previous | the browser's own media keys |
| the iPhone's volume buttons | the page's sound on this panel, up or down |
| mute | silences the page's sound; unmute returns to the same level |

The volume here is the **page's** sound, in ten steps, and the add-on keeps
it, so a panel does not come back at full volume when its sender restarts.
It sits in front of the panel's own volume slider in Home Assistant, which
is unchanged: the two multiply. An accessory paired before 4.19.4 announces
the new speaker on its own; if the volume still does nothing, remove it from
the Home app and pair it again once.

The pairing code is kept, so it is the same one after a restart. Each panel
gets a code of its own, on a port of its own, starting at 21180.

**Nothing is paired to the panel and no Bluetooth is involved.** The press
arrives here, where the page is rendered, and goes straight into the browser
-- which is also why it works on a panel whose board has no dongle at all.

Two things to know:

- **This add-on now runs on the house's own network** (`host_network`). A
  HomeKit accessory is found over mDNS, which does not cross from the
  Supervisor's private network to the LAN, and the iPhone has to reach the
  accessory's port directly. It is why Home Assistant's own HomeKit works the
  same way. The launcher still binds to `127.0.0.1` only and is reachable
  from nowhere else; the one consequence is that **port 8099 must be free**
  on the Home Assistant machine.
- **It is not the same as the eight buttons** above. Those are entities in
  Home Assistant, so they work from any telephone, a dashboard card, an
  automation or a voice command. This is the iPhone's own remote, with a pad
  under the thumb and no app to open. Turn on either, or both.

If a panel shows no such line, the log says which of the two it is: a build
without HAP-python in it, or a port that would not open. Neither stops the
panels rendering.

#### And whether the arrows do anything depends on the page

This is the part to read before deciding a remote is broken. A browser does
**not** move focus between links with the arrow keys on its own -- only Tab
does -- so this add-on turns spatial navigation on in the browser it launches,
and a site that drives itself with a remote keeps doing so. What each one does
still differs:

| | arrows | what it needs |
|---|---|---|
| **the launcher** | yes, moves between tiles | nothing -- built in |
| **YouTube `/tv`** | yes | the television user agent on that link, as below |
| **Jellyfin** | yes, **only once its layout is TV** -- confirmed on a panel | Settings > Display > Layout: **TV**, set once from the panel itself |
| **Home Assistant** | **Tab** moves between cards, Enter opens | nothing to set |
| **anything else** | yes -- the browser moves the focus | nothing to set |

**That last row used to read "arrows scroll the page", and a panel is what
changed it.** Driving a gamepad, YouTube was fine and Netflix, Orange TV and
Jellyfin were not -- *"il ya juste parfois le button up et down qui fonctionne
mais difficillement"*. That is not the remote, the dongle or the panel: a
browser does not move focus with the arrows, so on a site with no spatial
navigation of its own they fell through to the browser's default, which is to
SCROLL. Up and down had somewhere to go and left and right had nothing, which
is the report exactly.

The sender now launches the browser with spatial navigation on, so the arrows
move the focus on those sites too. Two things are worth knowing about it:

- **That cost three presses a row until 4.16.0, and it was reported.** The
  browser's own spatial navigation scrolls a row into view before it will
  focus it, so a row fully off the screen costs two presses of scrolling and
  moves on the third -- *"il faut s'y reprendre plusieurs fois pour monter,
  descendre"*, against a YouTube that moves its own focus and never shows it.
  Measured on a grid of links: **3 presses a row, and 1 sideways** where
  nothing has to scroll.

  The sender carries its own fallback now and it is **one press a row**, with
  the chosen tile scrolled into view. Nothing to set.
- **A page that handles its own arrows still wins.** It is a fallback, not an
  override -- measured against a page whose handler deliberately moves the
  opposite way, and the page won. So the launcher, YouTube's television
  interface and Jellyfin in TV layout behave exactly as they did.

Jellyfin keeps its own row because its TV layout is still the better setting:
the browser's fallback moves focus, and Jellyfin's own navigation also gives
Back its meaning and lays the pages out for a remote in the first place.

**Not verified against those sites themselves** -- there is no route to
Netflix, Orange TV or a Jellyfin server from where this was written. What is
measured is the mechanism, on the browser the add-on ships, against a page
built to the shape of one: `tools/checkspatnav.py`.

**Do not give the Jellyfin link a television user agent to get its TV
layout.** Jellyfin does switch to it for any user agent containing "tv" --
but a Samsung one also makes it believe the browser plays HEVC, Dolby AC-3
and E-AC-3, which Chrome does not, and it would send files that cannot be
played. The layout setting does the same thing without that.

**Netflix has no television interface on the web** -- the one on televisions
is an app, not a page -- so there the arrows only ever get this add-on's
fallback. **The log says what became of them, once per site:**

| line | what it means |
|---|---|
| `Arrows on www.netflix.com: the arrow fallback moves the focus (first to ...)` | it works |
| `... the page moves the focus itself (it took the key)` | the site navigates by itself; the fallback leaves it alone |
| `... the page stopped the key before the arrow fallback saw it` | the site throws the arrows away before anything else can use them |
| `... nothing to move to: right from ...; 4 element(s) here can only be focused by the page itself` | the site's tiles are not reachable from outside it |
| `... the page moved the focus to ... right after the arrow fallback did, so the fallback stands aside` | the site fights the fallback; it stops until the page reloads |

That line is what to send when a site's arrows do nothing.

Netflix's menu stays fixed across the top while the rows scroll under it.
The fallback keeps the selection among the rows, brings each one into view
below the menu rather than behind it, and reaches the menu only once there
is no row left above -- and then shows the page from the top.

**If nothing happens at all, the log now says which of the three it is** --
`keys:` not set, a report shape this cannot read (with its bytes), or a
button that crossed and the page ignored. Before, all three were the same
silence.

The Jellyfin row is its own source rather than a guess:
`src/scripts/keyboardNavigation.js` drops every navigation key unless
`layoutManager.tv` is set, and the same file makes Escape mean Back only
there. Set the layout once, per user, in Jellyfin itself.

Home Assistant's frontend has no arrow-key navigation of its own, so a remote
there is Tab, Enter and the Menu button -- which is enough to reach a card and
press it, and not enough to drive a dashboard comfortably. A finger is still
the better answer on that one.

**`quality` on a link is the cheapest saving here.** A film wants far fewer
bytes than a dashboard and does not show the difference, so it is said on the
link rather than on the panel: the panel does not know what it is showing, and
the link does. It applies while that page is open and the panel's own quality
comes back everywhere else. Measured end to end -- the same moving page, opened
from the same launcher, read off the socket by a fake panel:

| | per picture | on the wire |
|---|---|---|
| the panel's quality, 80 | 53.9 KiB | 971 KiB/s |
| the link says `quality: 40` | **34.2 KiB** | **616 KiB/s** |

It matches on the start of the address, because a site is not one address:
YouTube walks from its search page to `/watch?v=...` without becoming a
different place. Leave it out and nothing changes.

**`max_rate` is what keeps a video steady on a panel whose Wi-Fi is an
ESP32-C6.** A fixed quality makes the amount sent follow the scene: a calm
shot is light, water, leaves or a crowd are heavy. Measured on a panel
watching YouTube at 30 pictures a second, up to about 2.7 MB/s the picture was
perfect, and past 2.9 the C6 dropped data and froze for a third of a second at
a time. Espressif's own figure for that link is about 30 Mbit/s.

That was esp-hosted 2.x, which threw packets away when it fell behind. The
3.x that ESPHome 2026.12 builds with waits instead, and portall tunes the
C6's Wi-Fi buffers itself since 4.58.0, so the default is 4500 since 4.59.1:
at 3000 a busy video or a moving wallpaper was sent soft enough to show
blocks. A panel built with an older ESPHome may still freeze above about
3000; that is the number to go back to.

So the add-on holds what it sends under `max_rate` (KiB a second, 4500 by
default; 3000 if a video still freezes for a moment): a heavy scene goes out a little softer, and the quality climbs back
to yours as soon as the scene gets simpler. The number of pictures a second
does not change. A dashboard never comes near the limit, so it is never
touched. With `stats` on, every line says the quality the pictures went out
at: the link's own (`quality 90`) when the limit was not needed, lower
(`quality 38-50`) when it was working. Before 4.68.0 the field only appeared in
the second case, so a link like Jellyfin that never needed it showed none.

The quality does not go below 25. A scene still too heavy at 25 does not go
over the limit either: the next picture waits the few milliseconds the link
needs, so that scene loses a few pictures a second for as long as it lasts
and the rest of the video keeps its full rate. `stats` then ends in
`12 held` -- the number of pictures that waited. So keep `fps: 30` on a video
link: lowering it would cost every scene what only the heaviest ones need.

Set it lower on a link if a video still stutters, higher if a panel has a
faster link, or `0` to turn it off.

### A camera when somebody is at the door

When a sensor in Home Assistant says somebody is there -- a camera's person
detection, a doorbell's visitor -- the screens you choose show that camera
live, over whatever they were showing: the launcher, a dashboard, a film, the
screen saver. After its time, or at a touch, each goes back to exactly where
it was. The touch that closes it presses nothing.

```yaml
alerts:
  - sensor: binary_sensor.porch_person
    camera: camera.porch
    seconds: 30            # 30 when left out, 5 to 300
    panels: salon, cuisine # left out: every screen
  - sensor: binary_sensor.doorbell_visitor
    camera: camera.doorbell
    wake: true             # light a dark screen for it
```

- **The sensor** is any Home Assistant entity. A `binary_sensor` sets the alert
  off when it turns on. An `event` entity -- the way many doorbells report a
  press now -- sets it off with each new event. Its name is under Settings >
  Devices & services > Entities.
- **The camera** is the `camera.` entity Home Assistant shows for it.
- **Not again for two minutes.** Somebody standing on the porch keeps a person
  sensor going on and off, and every screen jumping back to the camera each
  time would stop being an alert. The log says when one was not shown for
  that reason.
- **A key, a remote or a voice request closes it too.** A request still does
  what it asked.
- **The page's sound is cut while the camera shows.** A film or a song under
  it is not paused: it goes on playing in silence and is heard again the
  moment the camera goes, at the volume it had -- or at the one an iPhone set
  meanwhile. An announcement Home Assistant plays on the screen's own speaker
  (a chime for the doorbell, say) is not the page's sound and is not cut.

**How smooth the picture is depends on the camera, and it is not a video.**
The screen shows Home Assistant's own live stream of the camera, the one its
dashboard falls back to. A camera that only gives still pictures -- a Reolink,
for one -- is shown as Home Assistant makes that stream, **at most two
pictures a second** (read in Home Assistant's camera code). A camera with a
real MJPEG stream gives that stream.

**A dark screen.** An alert that arrives while a screen is dark waits: if the
screen lights up while it still stands, it is shown then. With `wake: true` the
add-on lights it, by turning on the screen's light in Home Assistant -- found
the way the launcher's Wi-Fi icon finds the screen, by its address -- and, if
nobody touched it by the end, turns it off again. A screen somebody touched is
left alone: its own timeout puts it in the dark. A screen that was already lit
stays lit. This needs the screen's YAML to say `portall.wake` and
`portall.sleep` when its light goes on and off, which the examples do -- these
two lines under the backlight's `light:` entry:

```yaml
    on_turn_on:
      - portall.wake:
    on_turn_off:
      - portall.sleep:
```

Without those two lines a screen that is lit from Home Assistant never tells
the add-on it is awake, and the alert waiting for it is never shown.

**What it needs.** The Home Assistant link with its token (*3 · Shared
links*): the screen's browser reads the camera at that link's address. The
camera itself is read with the short-lived access token Home Assistant gives
every camera for its own pictures, never with yours, and that token is
written in no log.

The log says what each alert will do at the start (`Alerts:
binary_sensor.porch_person shows camera.porch for 30s on every screen`), and
each time one fires (`[salon] alert: binary_sensor.porch_person -- showing
camera.porch for 30s`). A screen whose light cannot be found -- a device with
several lights and none called backlight, screen or display -- is named
once.

Not tried against a real camera or a real doorbell: it is measured against a
stand-in Home Assistant serving an MJPEG stream the way Home Assistant does,
with the real browser and a fake screen.

### Notifications on the screens

Any automation can put a few words on the screens for a few seconds, over
whatever they show -- the launcher, a dashboard, a film (which goes on, sound
and all), the screen saver, a camera alert:

```yaml
- event: portall_notify
  event_data:
    title: "🧺 Lessive"
    message: Le lave-linge a terminé
    seconds: 10          # 10 when left out, 3 to 120
    panel: salon, cuisine  # left out: every screen
```

- **An emoji at the start** of the title or the message is drawn as the
  notification's icon, in colour.
- **Up to three at once**, the newest on top. A fourth pushes out the oldest.
- **A touch on one closes it** and presses nothing underneath; a touch
  anywhere else works as usual.
- **A dark screen** keeps it until it lights up again, for ten minutes at
  most, and its time starts then.
- **Its words never go into the add-on's log**, only how long it was shown
  and on which screens.

Nothing to turn on: every screen listens. It is drawn by the add-on onto the
picture the screen receives, never put into the page, so no site can hide it.

Not tried on a real screen: measured against a fake screen that rebuilds what
it is sent, with the real browser -- shown 53 ms after the event on a page
that was not changing at all.

### Good morning

*4 · Look of the page of links > Good morning* (`morning:`, and `morning:` on
a screen's own entry under *5*): the first time a screen lights up between
5 h and 12 h, its voice assistant says the day's weather and what is on the
calendar, and the screen shows the same as a notification:

> *"Bonjour ! Aujourd'hui, ensoleillé, de 12 à 21 degrés. À l'agenda :
> Anniversaire de Léa ; à 10 h 30, Dentiste."*

- **Once a day per screen**, and only when it WAKES -- after being dark -- so
  a screen somebody is already using is never interrupted. It needs the
  screen's YAML to say `portall.sleep` and `portall.wake` when its light goes
  off and on, as the examples do (see *A dark screen* under the camera
  alerts).
- **The clock is Home Assistant's**, so the morning is your house's morning.
- **The weather** is the page of links' weather entity: today's forecast, or
  the temperature now when the weather service gives no forecast.
- **The calendars** are those you name (`calendar.famille`, several separated
  by commas), or every calendar Home Assistant has when left empty.
- **The voice** is the voice assistant the screen's avatar follows
  (*Avatar's voice assistant*), or Home Assistant's only one. It has to be
  able to make announcements, which an ESPHome voice assistant with a media
  player can. Without one the greeting is only shown, and the log says why.
- **The language** follows the screen's (*Language of the pages*): French for
  `fr-FR`, English otherwise.

Not tried against a real Home Assistant: measured against a stand-in that
answers its weather service, its calendars and its announcements the way Home
Assistant's own code does (read in its source, 2026.2).

### The server paints only the pictures the screen will take

**The browser on the server painted up to three pictures for each one a
screen could receive**, and threw the others away. It keeps three pictures on
the way and the add-on gave it room for all three every time it asked. Since
4.49 it is asked for one picture at a time whenever nobody is touching the
screen -- a video, an animation, a slideshow -- and for all three again the
moment somebody touches it or a page is arriving, so nothing waits. Measured
against a screen taking 800 KiB/s: 22.7 pictures made a second for 10.1 sent
before, 10.2 for 10.1 after, and the server's processor at 178% of a core
instead of 202%. What the screen shows is the same: the same gaps between
pictures, and pictures no older.

**And a page's last change can no longer get lost.** The browser does not
remember a change it skipped while its three pictures were on the way; on a
page that then stopped moving, the screen kept the picture before it. With
`sharp` off and 10 pictures a second, that was 3 runs in 6 of a page ending
on a mid-animation picture. Now, when a picture asked for does not come, the
page is fetched as it stands a quarter of a second later. With `stats` on, a
line ends in `1 caught up` when that happened.

**And the picture can no longer freeze behind a playing video (4.69.1).** It
could stop changing while the video and its sound went on, until the add-on
was restarted; a touch brought it back for two seconds only. When the browser's
capture is stopped and started again -- the screen waking up, the bar
appearing or going -- Chrome sometimes hands the new capture one picture too
many, and the add-on took that as the browser's limit for good. The limit is
now learnt again at every start, and if the browser sends nothing for a second
while pictures are waiting, one is given back anyway. With `stats` on, a line
ends in `1 unstuck` when that happened.

### A sharp picture once the screen is still

**Icons, text and photographs were softer than the screen can show, and
`quality: 95` did not fix it, because quality was not the cause.** Every
picture was compressed twice -- once by the browser that draws the page, once
by the add-on -- and both halve the resolution of the COLOUR (the brightness
keeps its own). The browser does that whatever its quality, even at 100, and
coloured text and the edges of an icon are exactly what colour at half
resolution smears. And during motion `max_rate` lowers the quality; the last
picture of a fade or of a page that just opened kept that lower quality for
as long as nothing moved.

So **half a second after the last change, the screen is sent the page once
more, captured without loss and in full colour, at your `quality`**. Motion is
exactly as before -- speed is what matters while things move -- and a still
screen gets one sharp picture, then nothing at all, as before. Measured on
coloured text and an icon over blue: 29.9 dB before, 37.9 after -- the closer
to the page, the higher.

What it costs: only the part of the screen that changed since the last sharp
picture is sent again -- a button, a clock, a card, not the whole screen --
and it waits until nobody has touched the screen or pressed the remote for 1.5
seconds, so a press never lands while it is being taken. The server spends 50
to 100 ms taking the picture. With `stats` on, a line ends in `2 sharp` -- the
number sent.

Until 4.46.1 it was the WHOLE screen after every pause, 160 to 290 KiB each
time, and with the dither of 4.46 it held the add-on for up to a quarter of a
second: on a screen being used, that was felt as everything slowing down.
Measured on a page tapped every one to three seconds: 135 to 167 KiB/s on the
link and a loop held up to 277 ms before, 10 to 17 KiB/s and 50 ms now.

**The screen's `max_frame_bytes` must hold it.** The board drops any picture
over it; this one is kept under 290000 bytes, and every example screen here
uses 300000 or 400000. A screen left at the 131072 of a bare `portall:` gets
the picture lighter and says so in the log once -- raise `max_frame_bytes` in
its YAML. If a screen ever stops showing the sharp picture (it is JPEG in full
colour, which the ESP32-P4's decoder accepts but which has not been seen on
every panel -- it has been seen on a Guition 800x1280), turn **`sharp`** off
in that screen's *Advanced*.

**To see for yourself whether a screen draws full colour**, `tools/test444.py`
in this repository sends a test card to it in turn as 4:2:0, under a grey
band, and 4:4:4, under a green band. A screen that refuses full colour never
shows the green band, and its own log says `JPEG decode failed`. Switch the
screen off in the add-on first (only one sender reaches a screen at a time),
then from any computer with Python:

    pip install pillow
    python test444.py --host 192.168.1.11 --width 800 --height 1280

with the `width` and `height` of the `portall:` block in that screen's YAML.
The thin red and yellow lines are what to look at: grey-ish in 4:2:0, their own
colour in 4:4:4.

A screen whose width is not a multiple of 16 -- a Waveshare 7B drawn portrait,
600 wide -- gets the sharp picture with the colour halved: its decoder lays a
full-colour picture out 8 pixels off per row there.

### Lighter pictures: compression tables made for each one

Every JPEG carries the tables it was compressed with. Most encoders use the
standard ones, written for no picture in particular; Portall computes a pair
for each picture instead, so the same picture weighs less -- the screen shows
exactly the same pixels. Measured: 8 to 11% lighter on a video frame at
quality 25-30, 12 to 15% on a whole dashboard, 19 to 42% on a small change.
The ESP32-P4's decoder reads the tables out of each picture either way
(Espressif's driver builds its decoding tables from them), so the screen's
YAML has nothing to change.

Where `max_rate` holds a video back, the room it saves goes into the quality:
on a video-like page held to 1500 KiB/s, quality 28 became 34 at the same 30
pictures a second; at 2400 KiB/s, 62 became 63. Where nothing holds it back,
the link simply carries less.

What it costs is about two milliseconds of the add-on's computer per whole
picture. That only shows when the machine is already at its limit: there, 60
pictures a second asked for gave 34.9 a second before and 33.5 after. If
`stats` shows fewer pictures a second than before, or a screen stops showing
anything, turn **`jpeg_optimize`** off in that screen's *Advanced*. The log
then says `JPEG: standard Huffman tables`.

**Lines across the buttons and the wallpaper: 16 or 24 bits.** A screen whose
display is drawn in 16 bits (`pixel_mode: 16`, the default) has 32 levels of
red and blue, so a dark gradient -- a button's shading, a dimmed and blurred
wallpaper -- shows as horizontal bands. That is the screen, not the picture
sent to it, and no `quality` changes it. Two answers:

- **24 bits, which removes them.** In the screen's own YAML, on its display:

      display:
        - platform: mipi_dsi
          ...
          pixel_mode: 24
          color_depth: 24

  and flash it. Portall reads the display's `color_depth` and draws in 16
  million colours; nothing to set on `portall:` or in the add-on. It costs
  about half as much memory again for the pictures (some 2 MiB more at
  800x1280) and is refused with `canvas:`. The log line `Colour: 24 bits` at
  boot says it took; the add-on's log says `Panel: draws in 24 bits`.
- **16 bits, which hides them.** The add-on dithers the sharp picture -- a
  fine pattern the eye averages back into the gradient -- on any screen that
  has not said it draws in 24 bits. Measured on a page of buttons over a dark
  gradient: the bands' ripple went from 1.7 to 0.5. It only survives the JPEG
  at a `quality` of 90 or more, so below that nothing is dithered, and it
  makes the sharp picture heavier (about 270 KiB for a launcher with a
  wallpaper, against 160). The log says it once: `this panel draws in 16
  bits, so the finished picture is dithered`.

`icon` takes a **name from the list below, in French or in English** --
`cuisine` or `kitchen`, `serrure` or `lock`, `reglages` or `settings` -- or
anything you type yourself: an emoji, a letter, two letters. The
names are only a convenience, so an emoji pasted straight in works exactly as
it did before the list existed (on Windows, **Win + .** opens the emoji
picker). A whole word is accepted too and is set smaller so it stays inside its
square.

**The services you are most likely to link to have their own logo** --
`home-assistant`, `jellyfin`, `plex`, `youtube`, `stremio`, `proxmox`, `unraid`,
`truenas`, `docker`, `portainer`, `grafana`, `nextcloud` and forty more. They
are drawn from the add-on itself as inline shapes, in the brand's own colour,
and never fetched: Homepage pulls those from an icon repository, and a panel is
the one screen where nobody can find out why a picture did not load. A logo whose
colour would not stand out against the tile it sits on is drawn in the theme's
ink instead -- GitHub is nearly black and Sonos is black outright, so on a dark
card they would be a hole. The test is the **contrast** against that tile, at
WCAG's 3:1 for a non-text graphic, and not how bright the colour is on its own:
the two part company exactly at YouTube, whose pure red is vivid on a dark card
and is not bright.

Prime Video is the exception on that list: it is not in the collection these
come from, so `prime-video` gives a television.

**Two brands are carried as pictures instead**, from Home Assistant's own
`home-assistant/brands` repository -- which keeps a square icon for every
integration it supports. They are not recoloured against the theme, because
they are already in the brand's real colours, which is the whole point:

- **`reolink`**, because simple-icons has no Reolink at all -- nor Hikvision,
  Dahua or Tapo, checked against all 3460 marks it carries.
- **`immich`**, because its real mark is **five colours** and a simple-icons
  tracing can only be one. That single blue measured 2.46:1 against a dark
  card, failed the contrast rule and was drawn in the ink -- reported from a
  panel as white instead of coloured. Carrying the real one fixes both halves
  at once.

Both are carried here rather than fetched, like everything else on this page.
If a logo you use comes out in the flat theme colour and its real one is not
flat, say so: anything Home Assistant has an integration for can have the
same treatment, and it is one line per brand.

The other camera makers have no mark in either collection, so `hikvision`,
`dahua`, `tapo`, `annke`, `amcrest` and `foscam` give 📹. Ask if you want one
of them drawn properly -- if Home Assistant has an integration for it, it has
an icon.

Nothing is downloaded for any of this. Every icon is a character the browser
already has, and each one was checked against U+FFFF in the browser this add-on
ships -- a glyph the font cannot draw measures exactly as wide as one that has
no drawing at all, and none of these do.

Accents do not matter: `téléchargement` is the same name as `telechargement`,
and `caméra` as `camera`.

<!-- generated: python3 tools/iconlist.py -->

| icône | les noms qui y mènent | icône | les noms qui y mènent |
|---|---|---|---|
| 🏠 | `maison` `home` `house` | 💾 | `nas` `synology` `disque` `sauvegarde` `backup` `storage` `disk` |
| 🛋 | `salon` `canape` `living-room` `sofa` `lounge` | 📡 | `routeur` `antenne` `router` `antenna` `satellite` |
| 🍳 | `cuisine` `kitchen` `cooking` | 🌐 | `reseau` `internet` `network` `web` `site` |
| 🛏 | `chambre` `lit` `bedroom` `bed` | 📶 | `wifi` `signal` `reseau-sans-fil` |
| 🛁 | `salle-de-bain` `bathroom` `bath` | 🔐 | `vpn` `tunnel` `wireguard` `tailscale` `secure` |
| 🚿 | `douche` `arrosage` `shower` `watering` | 🧱 | `pare-feu` `firewall` `mur` `wall` `opnsense` `pfsense` |
| 🚽 | `toilettes` `toilet` `wc` | ⌨️ | `terminal` `ssh` `shell` `clavier` `keyboard` `invite` |
| 🖥 | `bureau` `ordinateur-fixe` `desk` `office` `proxmox` | 💻 | `code` `ordinateur` `computer` `laptop` `editeur` `editor` `vscode` |
| 🚗 | `garage` `voiture` `car` `garage` | 🔀 | `git` `synchronisation` `sync` `flux` |
| 🌳 | `jardin` `garden` `tree` `exterieur` `outside` | 🐙 | `github` `depot` `repository` |
| 🪴 | `plante` `terrasse` `plant` `patio` `balcony` | 🗃 | `base-de-donnees` `database` `sql` `archives` |
| 🍷 | `cave` `wine` `cellar` | ☁️ | `nuage-fichiers` `nextcloud` `owncloud` `cloud` `drive` |
| 📦 | `grenier` `colis` `attic` `parcel` `package` `delivery` | ⬇️ | `telechargement` `torrent` `download` `downloads` |
| 🚪 | `porte` `entree` `door` `entrance` `hall` | 📁 | `dossier` `dossiers` `fichiers` `fichier` `folder` `folders` `files` `file` `explorateur` `explorer` |
| 🪟 | `fenetre` `window` `volet` `shutter` `blind` | 📈 | `grafana` `supervision` `uptime` `monitoring` `graph` `metrics` `courbes` |
| 🪜 | `escalier` `stairs` `ladder` `etage` `floor` | 📨 | `mqtt` `message-broker` `courrier-entrant` |
| 🛤 | `couloir` `corridor` `hallway` `route` | 🐝 | `zigbee` `ruche` `z2m` `hive` |
| 🏢 | `immeuble` `building` `appartement` `apartment` | 📟 | `esphome` `appareils` `devices` `esp` |
| 💡 | `lumiere` `ampoule` `light` `bulb` `lamp` `lighting` | 📄 | `paperless` `document` `documents` `papier` `paper` `scan` |
| 🪔 | `lampe` `lampadaire` `desk-lamp` | 🗝 | `vaultwarden` `bitwarden` `mots-de-passe` `passwords` `vault` |
| 🔌 | `prise` `plug` `socket` `outlet` | 🖨 | `imprimante` `printer` `impression` `printing` |
| ⚡️ | `energie` `electricite` `power` `electricity` `energy` | 📇 | `scanner` `numerisation` `contacts` |
| 🔋 | `batterie` `battery` | 📱 | `tablette` `telephone-mobile` `phone` `mobile` `tablet` |
| ☀️ | `soleil` `solaire` `sun` `solar` `sunny` | 📞 | `telephone` `landline` `call` |
| 📊 | `compteur` `statistiques` `meter` `statistics` `stats` `chart` | 📅 | `agenda` `calendrier` `calendar` `schedule` `dates` |
| 💨 | `vent` `eolienne` `wind` `air` | 🕑 | `horloge` `heure` `clock` `time` |
| 🔥 | `chauffage` `feu` `heating` `fire` `heat` `flame` | ⏱️ | `minuteur` `chronometre` `timer` `stopwatch` |
| 🌡 | `temperature` `radiateur` `thermostat` `thermometer` | 🛒 | `courses` `caddie` `shopping` `groceries` `cart` |
| ❄️ | `climatisation` `neige` `cold` `snow` `air-conditioning` `freezer` | 📋 | `liste` `listes` `list` `notes` `checklist` |
| 🌬 | `ventilateur` `fan` `breeze` | ✅️ | `taches` `todo` `tasks` `done` |
| 💧 | `humidite` `eau` `humidity` `water` `moisture` | 🗑 | `poubelle` `dechets` `bin` `trash` `waste` `rubbish` |
| ⛅️ | `meteo` `weather` `forecast` | 🧺 | `lessive` `linge` `laundry` `washing` |
| 🌧 | `pluie` `rain` | 🧹 | `aspirateur` `menage` `vacuum` `cleaning` `broom` |
| ☁️ | `nuage` `cloud` | 🤖 | `robot` `aspirateur-robot` `bot` `automation` |
| 🚨 | `alarme` `fumee` `alarm` `siren` `smoke` `emergency` | 🚲 | `velo` `bike` `bicycle` `cycling` |
| 🔒 | `serrure` `verrou` `lock` `locked` `security` | 🚆 | `train` `rail` `metro` |
| 🔑 | `cle` `key` `keys` | ✈️ | `avion` `plane` `flight` `airport` `vol` |
| 📷 | `camera` `photo` `picture` | 🚌 | `bus` `autobus` `transport` |
| 📹 | `camescope` `frigate` `cctv` `video-camera` `videosurveillance` `hikvision` `dahua` `tapo` `annke` `amcrest` `foscam` | ✉️ | `courrier` `mail` `email` `lettre` `inbox` |
| 🔔 | `sonnette` `notification` `doorbell` `bell` `alert` | 💬 | `message` `messages` `chat` `discussion` |
| 🚶 | `mouvement` `presence` `motion` `presence-detection` | 💶 | `argent` `depenses` `money` `budget` `expenses` `cash` |
| 🧯 | `gaz` `extincteur` `gas` `extinguisher` | 🏦 | `banque` `bank` `comptes` `accounts` |
| 👁 | `surveillance` `oeil` `eye` | ⚕️ | `sante` `health` `medical` `medecin` `doctor` |
| 🛡 | `bouclier` `adguard` `pihole` `shield` `protection` `filtrage` | 🏃 | `sport` `fitness` `course` `running` `exercise` |
| 🎬 | `jellyfin` `plex` `kodi` `film` `cinema` `movies` `movie` `media` | 🐕 | `chien` `dog` `animaux` `pets` |
| ▶️ | `youtube` `video` `lecture` `play` `watch` | 🐈 | `chat-animal` `cat` `chaton` `kitten` |
| 🎥 | `netflix` `streaming` `projector` | 🏊 | `piscine` `pool` `swimming` `spa` |
| 📺 | `television` `tv` `televiseur` `screen` `prime-video` `primevideo` `prime` `disneyplus` `disney` `canalplus` `molotov` | 🍖 | `barbecue` `viande` `bbq` `grill` `meat` |
| 🎵 | `musique` `spotify` `music` `song` `audio` | 🔧 | `outils` `bricolage` `tools` `maintenance` `repair` |
| 📻 | `radio` `tuner` | ⚙️ | `reglages` `parametres` `settings` `configuration` `setup` |
| 🎙 | `podcast` `micro-studio` `recording` | ☕️ | `cafe` `coffee` `machine-a-cafe` `kettle` |
| 🖼 | `photos` `immich` `gallery` `pictures` `album` | 🍽 | `repas` `cuisine-table` `meal` `dinner` `restaurant` |
| 📖 | `livre` `book` `reading` `library` `calibre` | 🧸 | `enfants` `jouets` `kids` `children` `toys` |
| 🎮 | `jeu` `jeux` `game` `games` `gaming` `console` | 🎓 | `ecole` `school` `study` `college` |
| 🎧 | `casque` `headphones` | 💼 | `travail` `bureau-pro` `work` `job` `briefcase` |
| 🔊 | `haut-parleur` `enceinte` `speaker` `volume` `sound` | 🌴 | `vacances` `holiday` `vacation` `beach` `plage` |
| 🎤 | `micro` `microphone` `assistant` `voice` | ⭐️ | `etoile` `favori` `star` `favourite` `favorite` `bookmark` |
| 🐳 | `docker` `portainer` `container` `containers` `whale` | ❤️ | `coeur` `heart` `favoris` `loved` |
| 🖧 | `serveur` `server` `cluster` `machines` `noeuds` `nodes` | ℹ️ | `info` `information` `aide` `help` `about` |

543 names onto 117 icons.

### Les logos de services

| service | les noms qui y mènent | service | les noms qui y mènent |
|---|---|---|---|
| adguard | `adguard` `adguardhome` | orange | `orange` `orange-tv` `orangetv` `livebox` |
| audiobookshelf | `audiobookshelf` `abs` | paperlessngx | `paperless` `paperlessngx` `paperless-ngx` |
| bitwarden | `bitwarden` | pfsense | `pfsense` |
| brave | `brave` `brave-search` `bravesearch` | philipshue | `hue` `philipshue` `philips-hue` |
| calibreweb | `calibre` `calibreweb` `calibre-web` | pihole | `pihole` `pi-hole` |
| docker | `docker` | plex | `plex` |
| duplicati | `duplicati` | portainer | `portainer` |
| eclipsemosquitto | `mosquitto` `broker` | proxmox | `proxmox` `pve` |
| emby | `emby` | qbittorrent | `qbittorrent` `qbit` |
| esphome | `esphome` | radarr | `radarr` |
| frigate | `frigate` | raspberrypi | `raspberrypi` `raspberry-pi` `pi` |
| gitea | `gitea` `forgejo` | reolink | `reolink` |
| github | `github` | sonarr | `sonarr` |
| google | `google` `google-search` `googlesearch` | sonos | `sonos` |
| grafana | `grafana` | spotify | `spotify` |
| homeassistant | `home-assistant` `homeassistant` `hass` `ha` `lovelace` | synology | `synology` `dsm` |
| homebridge | `homebridge` | tailscale | `tailscale` |
| immich | `immich` | transmission | `transmission` |
| influxdb | `influxdb` `influx` | truenas | `truenas` `freenas` |
| jellyfin | `jellyfin` | twitch | `twitch` |
| mqtt | `mqtt` | ubiquiti | `ubiquiti` `unifi` |
| netflix | `netflix` | unraid | `unraid` |
| nextcloud | `nextcloud` | uptimekuma | `uptimekuma` `uptime-kuma` `kuma` |
| nodered | `nodered` `node-red` | vaultwarden | `vaultwarden` |
| openmediavault | `openmediavault` `omv` | wireguard | `wireguard` |
| openwrt | `openwrt` | youtube | `youtube` `yt` |
| opnsense | `opnsense` | zigbee2mqtt | `zigbee2mqtt` `z2m` |

52 drawn as shapes and 2 carried as a picture, all of them from the add-on itself and never fetched.

### The screen's Wi-Fi and Bluetooth

A screen on the launcher shows its own Wi-Fi and Bluetooth, small, at the
**top right**, the way a telephone's status bar does: the Wi-Fi while the screen is
on the network, the Bluetooth while something is connected to it -- a
speaker, a controller. **Nothing to set**: the add-on finds the screen's
ESPHome device in Home Assistant by the screen's address (its `host`), and
reads that device's entities every ten seconds.

The Wi-Fi has bars when the screen's YAML has a `wifi_signal` sensor, and is
drawn full otherwise. The Bluetooth follows the `portall_bt` text sensors --
*"… connected"*. The startup log says which device was found:
`[salon] Wi-Fi and Bluetooth icons: from the ESPHome device "HA-GUIT-10-P4"`.

If Home Assistant reaches the screen by another address than the one given
here (a name rather than an IP, say), the log says no device has that
address. Then name the device, under the screen's own **advanced** (the form
does not show an empty one: use **⋮ → Edit in YAML**):

```yaml
panels:
  - name: salon
    advanced:
      esphome_device: ha-guit-10-p4   # esphome: name: in its YAML
```

### The clock, the date and the weather

Above the links, as on Homepage:

```yaml
launcher:
  clock:
    show: true
  weather:
    entity: weather.forecast_home
```

The date sits **under** the time and carries the year.

**They follow the panel's `locale`.** The browser formats them, so `fr-FR`
gives `19:00` and `mercredi 2 septembre 2026`, `de-DE` gives `Mittwoch, 2.
September 2026`, and this add-on needs to know no language at all.

**No seconds, on purpose.** A digit that changes every second is a rectangle
sent to the panel every second for as long as it is awake -- the same reason
nothing on this page animates. On the minute it is one small rectangle a
minute, and a sleeping panel sends nothing whatever.

The weather is read **by the add-on** and served to the page from `127.0.0.1`.
The page never reaches Home Assistant -- putting a credential into the storage
of every site a panel visits is a leak this project has already had to close
once. It is refreshed every ten minutes; if it cannot be read, the launcher
simply shows no weather and says so once in the log.

**It needs no token and no address from you.** The Supervisor gives every
add-on a credential of its own and proxies `/core/api/...` to Home Assistant
with it, which is what `homeassistant_api: true` in this add-on's `config.yaml`
asks for. So an entity name is the whole setting.

Before 4.1.0 this read through the house's long-lived token, and that made it
depend on *where* you had put one: the token moved onto the links in 3.0.0, so
filling in a panel's `token:` instead -- the nearer of the two fields, and not
a mistake -- left the weather with no address to read from and a log line
naming the wrong half. Nothing to fill in is the fix.

**A panel in portrait is fine, and it was measured rather than assumed.** The
page is fluid: the tiles reflow, the bar wraps, and the weather stays at the
right-hand edge. With six links in three groups and the bar in place, tiles are
350x166 at 800x1280, 566x118 at 1280x800 and 454x107 at 1024x600, with nothing
running off the side at any of them -- the same figures as before the date
moved under the clock.

### The wallpaper, and the digital photograph frame

`launcher.background.source` takes any of four things:

| | |
|---|---|
| nothing | the plain colour |
| an address | the panel fetches it itself. Home Assistant serves `/config/www` at `/local`, so `http://homeassistant:8123/local/wall.jpg` is the easy one |
| a file | under `/config`, `/share` or `/media`, served by the add-on |
| **a folder** | under the same three -- a digital photograph frame |

Use `launcher.background.clear: true` to select the theme background even if
slideshow pictures are configured. A screen's own page uses the flat
`background_clear: true` field to hide an inherited wallpaper. Leaving that
field out preserves inheritance; an empty `background` alone retains its
existing inheritance behavior. Selecting a source in Settings sets `clear`
back to false, while clearing the source there sets it to true. Zero dimming
and `motion: false` are saved as explicit values.

In the Home Assistant add-on, a source selected in Settings is the home
page's wallpaper: `clear: false` records that explicit choice. Separately
configured slideshow URLs remain available to the screen saver. Existing
configurations without `clear` keep their original slideshow priority,
including pictures changing behind the links with `slideshow.after: 0`.
On a screen's own page, explicit `background_clear: false` also cancels an
inherited clear choice. URLs may include query parameters; they are preserved
when the page loads the wallpaper.

A folder shows its first picture. Turn `launcher.slideshow.enabled` on and it
becomes a **screen saver**, the way a PC's lock screen or a tablet's photo
frame works:

- after `after` minutes without a touch, the pictures come up **full screen,
  with no links**, over whatever the screen is showing -- the page of links,
  Home Assistant, a site;
- the time, the date, the weather and the avatar are shown over them, each
  one only if you leave it on;
- **a touch takes the screen back to exactly where it was**, and that touch
  presses nothing;
- it does not come up while something is playing with its sound on (a film,
  music); a muted camera tile does not count;
- **when the screen goes dark** (`portall.sleep`, which the example YAMLs call
  when the backlight turns off) **the slideshow stops altogether**; touching
  the screen wakes it on the normal page, not on the screen saver.

```yaml
launcher:
  background:
    source: /media/photos                   # the folder
  slideshow:
    enabled: true
    seconds: 30                             # how long each picture is shown
    fade: 1                                 # how long one fades into the next
    rescan: 60                              # minutes between re-reading it
    after: 2                                # minutes without a touch
    clock: true
    date: true
    weather: true
    avatar: true
```

**Where each one goes, how big and what colour** is yours to choose, beside
those four switches:

| setting | what it takes | default |
|---|---|---|
| `clock_position`, `date_position`, `weather_position`, `avatar_position` | `top_left`, `top`, `top_right`, `left`, `center`, `right`, `bottom_left`, `bottom`, `bottom_right` | time and date `top_left`, weather `top_right`, avatar `bottom_right` |
| `clock_size`, `date_size`, `weather_size`, `avatar_size` | `small`, `medium`, `large`, `huge` -- the page of links' own sizes | `medium` |
| `clock_color`, `date_color`, `weather_color` | the same colours as the page of links (`white`, `amber`, `sky`…; `theme` follows the theme) | `white` |
| `shade` | `none`, `light`, `strong`: a veil only under the corners something sits in | `light` |

Two given the same place stack in the order time, date, weather, avatar. The
weather's colour is the temperature's; the sky is an emoji and keeps its own.
On a screen's own launcher (`launchers:`) the same settings are flat:
`slideshow_clock_position`, `slideshow_avatar_size`, `slideshow_shade` and so
on.

**Make the screen's own backlight timeout longer than `after`**, in its ESPHome
YAML, or it goes dark before the pictures are ever seen. `after: 0` keeps the
old behaviour instead: the pictures change behind the links, with no screen
saver. With a screen saver, the page of links keeps its own wallpaper
(`background`); the pictures of the slideshow are shown only by the screen
saver. With no wallpaper of its own it shows the first picture, still.

The screen saver is the panel's launcher's: it is offered to panels whose
`url` is `launcher`, and a panel with its own entry under `launchers:` has
its own (`slideshow_after`, `slideshow_clock` and so on there).

`launcher.slideshow.rescan` is what makes a photograph dropped into the folder
appear without restarting the add-on. Only pictures are used -- `.jpg`,
`.jpeg`, `.png`, `.webp`, `.gif`, `.avif`, `.bmp` -- so a stray text file in
the folder is ignored rather than drawn as a broken square.

#### Uploading the photographs

There is nothing to install for this: **Home Assistant's own Media panel
uploads them.** Media > My media > **Upload**, choose the files, and they land
in `/media`, which this add-on already reads. Point `launcher.background.source` at
that folder and they are the frame's pictures. Drop more in later and
`launcher.slideshow.rescan` picks them up on its own.

#### Photographs that are already on a server

A NAS, an Immich, anything serving a folder over HTTP -- give the addresses
instead of a folder:

```yaml
launcher:
  slideshow:
    urls:
      - http://192.168.1.3:8080/eTBckVxL/1326045.jpeg
      - http://192.168.1.3:8080/eTBckVxL/1326046.jpeg
    launcher:
  slideshow:
    enabled: true
```

The panel's own browser fetches them, exactly as it fetches any wallpaper
given by address, so whatever serves them has to be reachable from the machine
running this. Given both a folder and a list, the **list wins** -- a folder is
what was there before, and the field just filled in is the one that was meant.
There is no rescan for a list: it is what the form says it is.

**What it costs, because this is the one feature here that is never free.**
A panel sends only what changed, so a still page sends nothing at all. A
picture that changes is a **whole panel** on the wire: about 130 KiB at
800x1280 and quality 80. So

- `launcher.slideshow.fade: 0` is a hard cut and costs **one** whole panel;
- a **1 second** fade costs about `fps` of them -- twenty-five at the default;
- a **2 second** fade costs about fifty, which is six megabytes a picture.

`launcher.slideshow.seconds` is what averages that down. Thirty seconds with a
one-second fade is roughly 110 KiB/s; the same fade every five seconds is six
times that. If a panel starts stuttering while the pictures change, the fade
is the setting to lower, not the delay.

### A GIF or a video as the wallpaper

`launcher.background.motion` decides whether it is allowed to move, and it is
**off** by default. Off, an MP4 shows its first frame and a GIF is frozen on
its own first frame -- the picture is there, and it costs the panel nothing.

On, a video wallpaper is the panel's **entire bandwidth for as long as it is
awake**: every frame is a whole panel, for ever, behind whatever else is on
the screen. It works, it was measured working, and it is not something to
leave on by accident. That is why it is a switch of its own rather than
something a `.mp4` in the field turns on by itself.

**A video wallpaper has to be a WebM, not an ordinary .mp4** -- on the browser
this add-on downloads. H.264 is patented and that build does not carry it:
measured on the shipped Chromium, `canPlayType` for `avc1.42E01E` answers
nothing at all, while VP9, VP8 and AV1 all answer *probably*. From the panel
that is a wallpaper that simply never appears, so the log now says so in one
line when it happens.

Two ways out, and the first is the easy one:

- **convert it once**: `ffmpeg -i film.mp4 -c:v libvpx-vp9 -crf 34 -b:v 0 -an
  film.webm` -- and `-an` because a wallpaper has no business making noise;
- or **install a Chromium packaged by your distribution** on the machine
  running this. Those carry the proprietary codecs, and the sender prefers a
  system browser over its own. Its startup line says which way it went:
  `Browser: decodes H.264 yes` or `no`.

Both work whether the file is under `/config`, `/share` or `/media` or given
by address. One detail that had to be built rather than assumed: a **GIF at an
address** cannot be frozen where it lies, because holding it on one frame
means reading its pixels back out of a canvas and a browser refuses that for a
picture fetched from anywhere else. The add-on copies that one file here once,
so it can. The log says when it does, and says so once if it could not -- in
which case the GIF simply keeps moving. A video needs none of this: pausing
one asks the browser for nothing.

The slideshow list is pictures. A `.mp4` in `launcher.slideshow.urls` is not
loaded -- put it in `launcher.background.source` on its own.

### Changing how it looks

Each part of the bar has its own setting, and every one of them is a list you
pick from:

```yaml
launcher:
  align: center                # left, center, right
  clock:
    size: huge                 # small, medium, large, huge
    color: sky                 # a palette name, or theme
  date:
    size: large                # the same four
    color: slate               # the same palette names
  weather:
    size: small                # the same four
    color: amber               # the temperature, the same palette names
```

This is Homepage's shape rather than its words: a fixed list for each thing
and no stylesheet field anywhere. The sizes are named rather than given in
pixels because *large* is a decision and *72px* is an experiment, and each is
still a range, so it adapts between a 1024x600 panel and a 800x1280 one.
Measured at 1280x800, the clock goes **40px** at `small`, 68 at `medium`, 96 at
`large` and **130px** at `huge`; the date and the weather have the same four.

The colours are Tailwind's palette names -- slate, gray, zinc, neutral, stone,
red, amber, yellow, lime, green, emerald, teal, cyan, sky, blue, indigo,
violet, purple, fuchsia, pink, rose -- plus **white** and **black**, which are
not palettes and are what somebody actually wants over a photograph.
**`theme`** is the default and means what it says: the text colour of
whichever theme is on.

The date sits **under** the time, which is what a clock looks like everywhere
else, and it carries the year.

The weather's colour is the **temperature's**. The sky beside it is an emoji,
which the browser draws in its own colours whatever you ask for, so only the
number takes the colour.

## The keyboard

A panel has no keys, so a page whose point is to type -- the dashboard's
search, Assist, the search box of an ordinary site -- would otherwise be a dead
end. Whenever a text field takes focus the browser draws a keyboard across the
bottom of the page when a field is touched, and it goes away again when
nothing is waiting for text.

As on a telephone, it comes up for a field you touched, or that a touch led
to -- a search that opens in a dialog, an editor that loads -- and not for one
a page focuses by itself when it opens: touch that field and it comes up.

A contact that lands on it is never replayed as a click: it is turned into a
keystroke and the page is told nothing about it, which is how the field being
typed into keeps its focus. That holds through a Home Assistant card's shadow
roots, through a native modal dialog, through the iframe every ingress add-on
is shown in -- File editor, Terminal, anything with a web interface -- and into
a `contenteditable` editor. All four are tested.

It covers the bottom of the screen while it is up, and it does not move out of
the way of a field underneath it. On a page that is one large editor, put the
cursor in the top half.

Set `keyboard` to `azerty` or `qwerty` for the layout the letters are in, or to
`off` to leave it out.

The keys are the ones a search needs: digits, letters, Shift for one capital,
the erase key `⌫` at the right of the fourth row, Enter, a space bar, and Hide
to put the keyboard away without losing what you were typing. `?123` at the bottom left swaps
the letters for a layer of symbols -- everything a password is likely to want,
and back with `ABC`. There is no forward delete: a touch keyboard is not a desk
one, and every key added beyond what is actually needed is another key to have
to find.

The log names the browser at startup — `Browser: Chromium 141.0.7390.37` — and
warns if it is older than 114, which is where the API that puts the keyboard
above Home Assistant's own dialogs arrived. An add-on update refetches the
browser, so an old one there means the image was built long ago and rebuilt
from cache.

## Video, and why it is the worst thing to ask of this

Measured on the Chromium Playwright downloads, 141.0.7390.37: **no H.264, no
AAC, no HLS**, and `navigator.requestMediaKeySystemAccess` does not even exist,
so no DRM of any kind. VP9, VP8, AV1, Opus and Vorbis are all there. A dashboard
never notices any of that. A video site does: its player chooses its formats by
asking the browser what it can decode, and a stream it cannot decode ends as
"un probleme est survenu" a few seconds in.

So the image now carries a second browser -- Google Chrome where there is a
build for the architecture, the distribution's Chromium otherwise, both of which
have the codecs -- and `browser: auto`, the default, prefers it. If neither
could be installed, or the one that was will not start, the sender falls back to
Playwright's own and says so. Nothing about a dashboard changes either way.

The log settles which happened, at every start:

```
Browser: running /usr/bin/google-chrome-stable
Browser: decodes H.264 yes, AAC yes, VP9 yes, AV1 yes, Opus yes; DRM yes
```

and when a video stops anyway, the reason the browser gave for it:

```
Media: format not supported: DEMUXER_ERROR_NO_SUPPORTED_STREAMS
```

That line is worth quoting in a bug report -- it separates a codec the browser
lacks from a stream that went away from a site refusing to serve.

`browser: off` keeps Playwright's own whatever is installed, and a full path
names one exactly.

### Chrome stays up to date

Google publishes a new Chrome about once a week, security fixes mostly. Every
Portall release now carries the Chrome Google is serving the day it is built,
and **a check runs every day**: when Google has released a new one, a small
version of Portall (4.56.1, say) is published with only that change, and Home
Assistant offers it like any other update. Turn on **automatic updates** on the
add-on's page in Home Assistant and it is installed without asking.

Such an update downloads Chrome and the few small layers after it, about
450 MB on an amd64 machine, not the whole add-on. On a Raspberry Pi, which has
no Google Chrome, the distribution's Chromium is refreshed by the same update.
The log's `Browser: running ...` line says which version a screen started.

The same update also brings **Debian's security fixes** for the rest of the
image (PulseAudio, the sign-in page's packages, the libraries the browser
loads), so they no longer stay at the day the image was first built.

**The other parts are pinned and checked every week.** Playwright (which
drives the browser), HAP-python (the iPhone remote), Pillow, numpy and
CherryUSB (the Bluetooth dongle) are not updated on their own, because a new
version can change something a screen relies on and has to be tested first.
Every Monday a check opens an issue in the repository when one of them has a
newer version, and closes it once Portall has caught up.

**The Wi-Fi chip's own firmware is not part of the add-on.** On an ESP32-P4
panel the Wi-Fi is an ESP32-C6, and flashing the P4 never updates it: it
keeps whatever the board maker installed. ESPHome can offer it in Home
Assistant like any other update. Add this to the panel's YAML:

```yaml
http_request:

update:
  - platform: esp32_hosted
    name: "ESP32-C6 Firmware"
    type: http
    source: https://esphome.github.io/esp-hosted-firmware/manifest/esp32c6.json
    update_interval: 6h
```

The panel's device page then shows **ESP32-C6 Firmware** with the installed
and the latest version, and nothing is installed until you press **Install**.
ESPHome only offers a C6 version no newer than the P4's own esp-hosted, so the
two always fit together. Leave the panel powered while it installs.

### When a page half-works: read the `Network:` lines

A page that loads but misbehaves -- YouTube saying "le contenu n'est pas
disponible" while Jellyfin and most other sites are fine -- is a page whose
requests are not all getting through. The browser knows exactly which ones and
exactly why; from the panel all the causes look identical. So the sender prints
them, one line per host and reason, and nothing at all when a page gets
everything it asks for:

```
Network: pub.example.com -- net::ERR_NAME_NOT_RESOLVED
Network: cdn.example.com -- net::ERR_CONNECTION_REFUSED
```

What the reason tells you:

| reason | what it means |
|---|---|
| `ERR_NAME_NOT_RESOLVED` | the name did not resolve -- DNS filtering somewhere between this machine and the internet, whether or not you installed it |
| `ERR_CONNECTION_REFUSED` / `ERR_CONNECTION_TIMED_OUT` | the name resolved but nothing answered -- a firewall, or the host really is down |
| `ERR_BLOCKED_BY_CLIENT` | the browser itself refused it |
| nothing at all | the page got everything, and the fault is elsewhere -- check the `Media:` line and the codec table above |

`ERR_ABORTED` is deliberately not reported: a video player aborts requests
constantly, switching quality and closing streams it no longer needs, and those
are not failures.

**`ERR_NAME_NOT_RESOLVED` is the one to look for, and it is this machine's
DNS rather than the site.** An add-on resolves through Home Assistant's own DNS
container, not through your router, so that is where to fix it: **Settings >
System > Network > DNS servers**. Set an upstream you trust -- `1.1.1.1` or
`8.8.8.8` -- and restart the add-on.

It is worth knowing what that failure looks like from a panel, because it looks
like nothing at all. A video whose next segment cannot be fetched does not
error: it plays out what it already has, runs its buffer down to zero and
stops. The log says both halves:

```
Network: rr1---sn-t0a7sn7d.googlevideo.com -- net::ERR_NAME_NOT_RESOLVED
Media: pause: <movie_player> t=20.0 ready=4 net=2 paused ... buffered=0.0s
```

Read `buffered` before anything else: `0.0s` means the player had nothing left
and stopped because of it, while a pause with ten or twenty seconds still in
hand was somebody -- or the site -- pausing it on purpose. And read the name in
angle brackets: a YouTube search page runs a hover preview beside the real
player and pauses it constantly, so `<inline-preview-player>` lines are noise
and `<movie_player>` lines are not.

**On YouTube, one more thing after the DNS is right: let the advertisement
play.** Pressing Skip and having the video stop a few seconds later is YouTube
checking that its ads were shown, not a fault in the panel -- letting the ad run
to the end plays the video normally. Nothing here can or should change that.

`googlevideo.com` is where YouTube's video bytes come from, and those hostnames
are generated per playback -- which is why changing video sometimes gets one
that resolves and playback works for a while. A dashboard never notices any of
this, because it talks to one name and resolves it once.

### `fps` is what decides whether a video looks like a video

A touch lifts the frame limit to thirty for two seconds, which is what makes a
dashboard feel quick. It is beside the point for anything you *watch*: nobody
touches the panel while a film plays, so that window closes and the picture
falls back to whatever `fps` says. Measured on a page moving continuously with
no finger on it:

| `fps` | pictures a second | gap between them |
|---|---|---|
| 10 | 9.5 | 105 ms |
| 20 | 17.8 | 55 ms |
| 25 (the default) | ~22 | ~45 ms |
| 30 | 25.3 | 38 ms |

A still dashboard costs nothing whatever this is set to -- what does not change
is not sent -- so raising it only costs anything where something moves, which
is exactly where the smoothness is wanted. Lower it for a panel that only ever
shows a dashboard, or for a machine with other work to do.

### Keeping moving windows small

From 4.51.2, independent moving regions are merged down the screen even when
other regions sit between them in the update list. Previously, two moving
columns became dozens of strips, whose fixed decode cost made the sender
redraw the whole panel. On an 800x1280 test, those two columns now send two
rectangles covering 262144 pixels instead of the panel's 1024000 pixels.

Before falling back to a whole-screen redraw, the sender also considers one
rectangle enclosing the changes. A fragmented video window can therefore
remain a window. Already-cheap sparse updates stay sparse, and the picture
sent when a page becomes still uses the same selection.

With two local video windows in Chrome at 800x1280, the real sender requested
about 624000 pixels per picture instead of 1024000, around 39% less decoding
and copying area. This measures work sent to the panel, not a frame-rate
measurement on physical hardware. A full-screen JPEG also avoids a redundant
copy before encoding, without changing its bytes.

These changes keep the configured resolution, quality and frame limit.
The source remains a separate limit: a 25-frame/s film provides 25 different
pictures a second. Raising `fps` cannot create pictures between those frames.
A 50-frame/s source can benefit from a link's `fps: 50` when the browser,
network and panel can keep up; use the `Media:` and `pictures/s` lines to
check the actual rate. Enable `stats` and `show_media` in Diagnostics first;
both are off by default.

### What video actually costs, and why 25 Mbit/s is not enough

Even with every codec, video is what this pipeline is worst at, and the reason
is worth stating plainly: **every picture sent is an independent JPEG of the
whole panel.** There is no coding between one picture and the next. A real
video codec sends the *difference* from the previous frame with motion
compensation, which is why a 1080p stream fits in 5 Mbit/s. Whole JPEGs cost
five to ten times that for the same picture.

So the board's radio is not the problem. Measured on a photographic
full-screen picture -- detail everywhere, as a film has:

| drawn at | quality | per picture | at 24 pictures/s | at 15 pictures/s |
|---|---|---|---|---|
| 800x1280 | 80 | 254 KiB | **47.7 Mbit/s** | 29.8 Mbit/s |
| 800x1280 | 60 | 171 KiB | 32.0 Mbit/s | 20.0 Mbit/s |
| 800x1280 | 45 | 142 KiB | 26.6 Mbit/s | 16.6 Mbit/s |
| 640x1024 | 60 | 110 KiB | 20.6 Mbit/s | 12.9 Mbit/s |
| 640x1024 | 45 | 92 KiB | 17.1 Mbit/s | 10.7 Mbit/s |
| 400x640 | 60 | 43 KiB | **8.1 Mbit/s** | 5.1 Mbit/s |

What the radio does is a separate question, and it has been measured: a board
serving its camera sustained **25 932 kb/s to VLC, 3549 frames, 0 lost and 0
corrupted** -- 130 KiB pictures at 25 a second. So the link carries the fourth
and fifth rows comfortably and the third at a squeeze. Nothing here caps it:
the sender writes as fast as the socket will take, and the one place it used to
bound the kernel's send buffer has been removed.

A dashboard never runs into any of this, because only the part that changed is
sent and most of a dashboard does not change.

**If a panel does need less, `render_width` / `render_height` is the lever.**
The page is drawn smaller and the board's accelerator scales it up -- silicon
that is otherwise idle -- and it is the only setting that cuts the cost of a
picture several-fold rather than by a quarter. It is **off by default and meant
to stay off**: the panel's own resolution is the point. Both numbers go on the
panel here *and* under `portall:` on the board, and they have to match, keep
the panel's shape, and divide it into whole pixels -- for an 800x1280 panel,
`400x640` and `640x1024` both do.

The setting that costs nothing to try first is `quality`. Going from 80 to 60 is
a third off the bytes at the same resolution and the same frame rate.

**And the picture arrives without its sound**, which needs saying carefully
because the panel is not short of audio hardware. A board like the Guition has
an ES8311 codec on I2S, an ESPHome `speaker:`, a mixer, a resampler, a
microphone and a `media_player:` entity -- Home Assistant can already play
anything it likes on it. The `portall` component can also take audio in
over USB, as a standard sound card, into that same speaker.

*(Being written: sound for the page. The board half is in -- a new message type
on the same socket, 48 kHz 16-bit mono into the panel's own speaker -- and
`tools/playsound.py` sends it a test tone so you can hear that half work today.
What is missing is the capture on the server, which needs a virtual sound
device beside the browser.)*

What carries no audio **yet** is this link. The udisp protocol is rectangles one
way and touches the other; there is no audio type in the wire format and no
mention of audio anywhere in the network code. So a video rendered by the
add-on plays its sound on the Home Assistant server, where nobody is listening,
and the panel shows a silent picture. Sound over this path would need a new
message type, a capture on the sender side that Chromium does not offer
directly, and lip sync across Wi-Fi on top of a JPEG video path. It is a real
feature, not a setting.

## Staying signed in

Set `keep_profile` and the browser keeps its profile between restarts, one
directory per panel under the add-on's own storage. Without it every restart is
a first visit: a site signed into is signed out again, and a consent banner
comes back. With it, sign in once using the on-screen keyboard and it stays
signed in.

One directory per panel is not a choice: Chromium locks a profile, and a second
browser pointed at the same one refuses to start.

**Sites that sign you in "for this session" stay signed in too** (since
4.29.2). Some sites -- Unraid is one -- keep the login in a cookie with no
expiry date, which a browser throws away when it closes, and the panel's
browser is restarted at every update of the add-on and every restart of Home
Assistant. It now carries on its last session the way a desktop Chrome set to
"continue where you left off" does, so that cookie survives. You will have to
sign in to such a site once more after updating; after that it stays.

**And a tile no longer loses a site's login on the way in** (since 4.29.3).
Unraid's login cookie is also *SameSite=Strict*: a browser sends it only
when you arrive from Unraid itself or type the address, never when you
follow a link from another site -- and the launcher is another site. So
pressing the Unraid tile showed the login page every time, even with the
cookie there. The add-on now opens a tile's address itself, the way a typed
address is opened, and the login goes with it.

What still cannot survive a restart is a site that keeps its login only for
the lifetime of the tab (`sessionStorage`), or one whose server forgets the
session -- Unraid's own server forgets every login when *it* reboots.

### How much room the add-on takes

A minute after it starts, and once a day after that, the add-on measures
itself and writes it in its log, with the biggest folders under each line:

```
Disk: this add-on takes 2.10 GB on the server -- 1.74 GB for the add-on itself, 360 MB for its data
  Google Chrome: 458 MB
  Python and its libraries: 311 MB
  the rest of the system: 971 MB
      /usr/lib/x86_64-linux-gnu: 410 MB
      /usr/share/fonts: 120 MB
  data, browser profile of salon: 330 MB
      Default/Service Worker/CacheStorage: 160 MB
      Default/Cache: 140 MB
  data, downloads of salon: 27 MB
```

(the numbers above are an example.) The add-on itself is what was
installed: it changes only with an update. Its data is what grows: each
screen's browser profile (bounded, see below) and what was downloaded from
it, which the Files page can delete. Home Assistant's own folders -- config,
share, media -- are not counted.

### How much memory the screens take

Ten minutes after it starts, and every hour after that, the add-on writes
what the machine and its browsers hold in memory:

```
Memory: the machine has 2.56 GB available of 8.19 GB, 512 MB in swap; the host kept 3% of its CPU in the last 1 h 0 min
  this add-on: 1.50 GB, of which 400 MB is file cache Linux takes back when it needs to
  salon's browser: 870 MB in 26 processes, running for 2 d 4 h; +154 MB in the last 1 h 0 min, +310 MB since 21/11 10:42
```

(the numbers above are an example.) It is there for one question: when the
screens start to stutter after days and a restart of Home Assistant's
machine cures it, what grew? Look at the lines just before the stutter:

- **A browser that keeps growing**, hour after hour, is the add-on: restart
  the add-on alone and say so.
- **"available" falling and "in swap" rising** while the browsers stay
  still is the machine running short -- Home Assistant or another add-on, or
  a VM given too little memory.
- **"the host kept" above a few percent** is the computer under Home
  Assistant's VM giving its CPU to something else -- on Unraid, another VM or
  Docker container on the same cores.

When the machine falls under a tenth of its memory, the add-on says so at
once, with the same lines, and says again when it has room.

**Leftovers of versions built on the server.** Up to 4.46, the add-on was
built on your Home Assistant server at each update, and Docker kept every
previous build's pieces in its build cache: 12 GB on one server. Since 4.47
it is downloaded ready-built and leaves nothing behind, but what earlier
versions left is still there. To see it and clear it you need a terminal
that has Docker -- the *Advanced SSH & Web Terminal* add-on with protection
mode off:

```
docker system df
docker builder prune -f
```

The first shows the line *Build Cache*; the second removes only that cache,
not your add-ons and not their data.

**One browser on an amd64 machine.** Where Google Chrome installs, which is
every amd64 Home Assistant, Playwright's own Chromium (about 410 MB) is not
installed any more: Chrome is the one that runs. On a Raspberry Pi or any
arm64 box, where Google publishes no Chrome, Playwright's Chromium is
installed as before.

### What a profile costs, and what is done about it

A profile is a browser's whole home -- what it is signed into, and the cache it
fills by itself. The add-on says how big each one is at startup, so the
question never needs a shell inside the container:

```
the browser profile of "salon" is 142 MB
```

Two things keep that figure from running away, and both arrived in 4.11.0
after an add-on was reported at **2.1 GB**:

- **A panel you remove takes its profile with it.** The panels in your
  configuration keep theirs; anything else under the add-on's profile folder
  is removed at startup, and the log says what went. A panel **renamed** counts
  as removed -- its new name is a new profile, so it starts signed out. Nothing
  at all is swept when no panels are configured.
- **The browser's cache is capped at 150 MB per panel.** Left alone Chromium
  sizes its cache from the free space it can see, which here is the whole disk
  Home Assistant is on, and a panel that has been up for months uses it. The
  cap applies as soon as the add-on restarts; nothing has to be deleted by
  hand.

Neither touches what you are signed into. If you want a panel's profile gone
deliberately, take the panel out of the list, start the add-on, and put it
back.

### YouTube: television mode, and the phone as its remote

Use `/tv` with a television user agent for the TV interface and phone pairing.
The qualities YouTube offers also depend on the video and browser environment;
this configuration alone does not guarantee 1080p.

```yaml
links:
  - name: YouTube
    url: https://www.youtube.com/tv
    icon: youtube
    user_agent: >-
      Mozilla/5.0 (SMART-TV; LINUX; Tizen 9.0) AppleWebKit/537.36
      (KHTML, like Gecko) 120.0.6099.5/9.0 TV Safari/537.36
    quality: 20
    fps: 15
```

Three things are doing the work, and all three are needed.

**1. `/tv` with a television user agent.** `youtube.com/tv` is a junction, not
a page: a television is served the television interface, and everything else
is redirected to the ordinary site. The user agent goes on the **link**, never
on the panel -- a panel-wide one would tell Home Assistant and your launcher
they are talking to a television too.

Everything that page asks for says it is the television, not only its first
request, and it sends none of the Chrome details a television would not send.
If YouTube still gives you the ordinary site, the add-on's log says so in a
line starting `Agent:` -- *"answered ... with a redirect to"* or *"went to ...
after it arrived"* -- with the address it was sent to. That line is what to
send if you report it.

**2. Sign in with a code, from your phone.** The television interface never
asks for a password: it shows a code, and you enter it at `youtube.com/pair`.
Nothing is typed on the panel and no keyboard is needed. With `keep_profile`
on, which is the default, this is done once.

Google refuses to sign a browser in when it can tell it is being driven -- you
will see *"This browser or app may not be secure"* if you try the ordinary
sign-in form. That is their policy, it is not a fault here, and the code is
how you go around it rather than through it.

**3. Your phone is the remote.** The television interface is built for a
remote control, which a panel does not have -- and the answer is not to build
one. Once the panel is paired, the YouTube app on your phone lists it as a
device: browse there, where you are already signed in and where your
subscriptions are, and send the video to the panel.

So the panel is the screen and the phone is everything else. To leave YouTube
entirely, hold the top-left corner for a second, or swipe sideways out of it.

**Or pair a real remote**, which is the other answer and needs no phone at
all: with `hid: true` and `keys: true` on the board, a Bluetooth remote's
arrows, OK and Back drive the television interface directly, and its Menu
button brings the panel back to your launcher. See *A Bluetooth remote, and
what it does inside a link* above.

#### YouTube TV at 50 pictures a second and more

Nothing to set since 4.68.0. Two things that were settings are now always on:

- **YouTube TV is drawn at 1920x1080 or more** and reduced to the screen. It
  was the `youtube_tv_hd` setting (4.52.2). Measured on a panel with the same
  60 fps video: 52 new pictures a second on the screen with it, 30 without,
  because YouTube gives a 1280x800 player a 30 fps version. Every other page
  keeps the screen's own size.
- **On YouTube TV's watch page with a link at `fps: 50` or more, the browser
  paints the next picture while the add-on is still sending the last one**,
  and the add-on looks for pictures twice as often. It was the
  `video_fast_capture` setting (4.66.0). The log says
  `Capture: film pace, two frames ahead, for ...` when a video starts and
  `Capture: ordinary pace` when it stops.

If either line is still in a screen's Advanced settings, the Supervisor warns
about it once and ignores it; remove it when convenient.

The cost is on the server: a larger page to draw for every picture of a
YouTube TV video. With Diagnostics `show_media` on, `decoded=1920x1080` and a
`frames` count climbing by 120 every two seconds mean a 1080p video at 60
pictures a second.

The larger layout also checks the extended format questions TV players ask
(`width`, `height`, `framerate` and related parameters): Chromium normally
ignores these, so it can accept impossible values in capability tests. The
check rejects those under a 1080p profile and leaves the codec and container
decision to Chromium. It does not change EME or `MediaCapabilities`. With
`show_media` on, `Media: TV capabilities:` confirms it is installed.

#### Why `fps: 15`, and why quality alone did not fix it

Quality was lowered from 40 to 20 on a panel and the video still stuttered.
That is not a failure -- it is the measurement that says where the limit is.
The stats line during a cast:

```
18.4 pictures/s, 22.2 made/s, 18.4 rectangles/s, 92 whole, 918.6 KiB/s,
panel wait 42%, 20 skipped, worst gap 898 ms, worst turn 23 ms, loop 94.3 Hz
```

Read it against the same panel browsing the television interface a few minutes
earlier: **1429 KiB/s at `panel wait 1%`, `0 skipped`**. So it now saturates
carrying **fewer** bytes -- 919 against 1429 -- while waiting forty times as
much. Bytes are not what runs out.

What changed is `92 whole` for 92 pictures: on full motion **every** picture is
a whole panel, and a whole panel is a fixed cost the board pays each time --
one decode of the entire screen and one write of the entire screen -- whatever
the JPEG weighs. So the thing to lower is the **number** of them.

`worst turn 23 ms` and `loop 94.3 Hz` in the same line say the machine running
the add-on is not the problem, and 20 skipped in five seconds is the stutter
itself: the browser makes 22 a second, the panel takes 18, and four are thrown
away unevenly -- which is where `worst gap 898 ms` comes from. **A steady 15
looks far better than an erratic 18.**

So put a frame limit on the link:

```yaml
    fps: 15
```

It applies to that page only, so the dashboard keeps the panel's own rate. A
link that asks to be slower means it, so a touch does not lift it past its
limit either -- otherwise the stutter would come straight back for two seconds
every time somebody brushed the glass.

Try 15, then 12 if it still breaks up. If `skipped` reaches 0 and `panel wait`
falls, the limit is right.

**The sound does not slow down with it.** It is captured from the browser's
own output at 48 kHz and is not tied to the picture rate at all, so a link
limited to 15 pictures a second plays at full quality -- and gets there more
easily, because the pictures no longer being sent were being thrown away in
any case.

What is **not** done is lip sync. Nothing timestamps either stream, so the
sound tends to arrive slightly ahead of the picture it belongs to -- by roughly
what the picture path costs, which is around a tenth of a second. It has not
been measured on a panel. What a lower `fps` does help is the *variation*: an
898 ms gap between pictures is far more visible against steady sound than a
constant small offset is.

#### Stereo

The page's sound is **mono** unless a panel asks otherwise: one channel, 96
KiB/s. Turning on **`stereo`** in that panel's *Advanced* sends both
channels, at 192 KiB/s -- small beside the 1.5 to 2 MB/s a playing video's
pictures cost.

Two things have to be true for it to be heard as stereo, and both are on the
board:

1. **The board is built from this release or later.** An older `portall`
   reads the stereo as mono and plays it at half speed. Flash the panel first,
   then turn the option on.
2. **The speaker at the end of the chain has two channels.** On a Bluetooth
   speaker that is one line, and the resampler and the mixer above it take
   their channel count from it:

   ```yaml
   speaker:
     - platform: portall_bt
       id: bt_speaker
       portall_bt_id: dongle
       num_channels: 2
   ```

   With `num_channels: 2` and the option off, nothing changes: the mixer puts
   the same mono sound on both sides.

The board follows whatever arrives -- the sound says in its own header how
many channels it carries -- so there is no setting to keep in step on the
panel. Switching the option drops a few milliseconds of sound once, while the
speaker is told the new shape. `channel: stereo` on an I2S speaker is a
different thing: it governs that speaker only.

#### The page's sound at the panel's own rate, `sample_rate:`

A browser plays at 48 kHz. A panel whose sound goes through a **mixer** --
which is every panel that also speaks Home Assistant's announcements -- runs
that mixer at one rate, and a Bluetooth speaker needs **44100**. The page's
sound then had to be converted on the panel by a `resampler`, and a wake word
listening beside it could starve it: `Dropped a block: the speaker is not
draining`, the sound breaking up whenever the wake word was on.

`sample_rate:` in the panel's YAML moves that work to the Home Assistant
machine, where it costs nothing. The panel asks the add-on for its rate when
the add-on connects, and the add-on captures the page at it:

```yaml
portall:
  # ...
  usb: false
  speaker_id: portall_mixing_input   # the mixer input itself, no resampler
  sample_rate: 44100                 # the mixer's rate
```

- **16000, 32000, 44100 or 48000**, and 48000 by default, so a panel that
  does not set it is exactly what it was.
- **It needs `usb: false`.** The USB sound card the panel offers a computer
  runs at 48000 into the same speaker, so the two could not agree.
- **Update the add-on first, then flash.** An add-on older than 4.28.0 does
  not know the question and goes on sending 48000; the panel does not play
  that, rather than feed its mixer a rate it refuses, and its log says why
  after two seconds.
- `yaml/guition-voice-bluetooth.yaml` and `yaml/tab5-portall-bluetooth.yaml`
  are wired this way.

If you would rather keep the resampler, `buffer_duration: 500ms` on it gives
it room to ride out a busy moment; that works too, and needs no update.

#### Why `quality: 20`

Start there and raise it if you want to. Full motion is the one thing this
pipeline finds expensive: every picture is a **whole panel** rather than a few
rectangles, so at 800x1280 a picture costs roughly 70-100 KiB at quality 40 --
which at 25 a second asks for 1.8-2.5 MB/s from a radio measured at 25 Mbit/s.
That is the ceiling, and it is what a stuttering cast is running into.

Quality is the free lever, and video hides compression far better than a
dashboard does: a dashboard at 20 looks poor, a film at 20 usually does not.
The board is not the limit -- Espressif's figure for the P4's JPEG decoder is
1080p at 30 frames a second, far above anything sent here.

If it still stutters, turn `stats` on and look at one line during a cast:

| what the line says | what to do |
|---|---|
| `skipped` above 0, `panel wait` high | too many whole panels a second. Lower the link's `fps` |
| `made/s` well under `fps`, `worst turn` high | the machine running this add-on |
| neither, but `dropped=` climbing under `show_media` | the browser itself |

**Silence is not sent.** A page that is not playing anything produces digital
silence, and sending it would cost **93.8 KiB/s** for ever -- 48 kHz of 16-bit
mono -- at a panel showing a still page. So a block that is exactly zero is
dropped, and `sound` disappears from the line rather than reading 50/s over a
page that is silent. Exactly zero rather than a threshold: a quiet passage one
sample away from silence still goes out.

**And the sound.** The line ends with `sound N/s` whenever there is any. The
capture runs at 48 kHz whatever `fps` is set to, in blocks of 20 ms, so **50 a
second is all of it arriving**. Fewer means the browser produced less -- a
quiet passage, or a page that is not playing. `lost` means the link was too
busy to take it and half a second of it went, which is what audio breaking up
sounds like.

Lowering the link's `fps` helps the sound rather than hurting it: the pictures
it stops sending are pictures the panel was throwing away anyway, and the room
they free is room the sound was competing for.

#### What does not work, and why

Written down so it is not tried again.

| | |
|---|---|
| the ordinary site | **not signed in.** The pairing authenticates the television app, not the browser's Google session -- so the ordinary site stays anonymous, gets advertisements, and the player is torn down a few seconds after one is skipped. Measured on a panel with both tiles open at once |
| a phone or tablet user agent | same problem: it is still the ordinary site underneath |
| a **Chromecast** string (`CrKey/...`) | makes YouTube treat the panel as a cast *receiver* -- the idle "ready to cast" screen, with no interface to sign into |
| the ordinary sign-in form | refused by Google, see above |

### Netflix, Prime Video, Disney+ and anything with DRM

These need **Widevine**, and most of the browsers this can run do not have it.
The log says so on the first secure page a panel opens:

```
Browser: no Widevine DRM, so Netflix, Prime Video, Disney+ and anything else
that requires it will not play.
```

Google Chrome carries Widevine. The Chromium Playwright downloads does not --
measured, it answers `NotSupportedError` for `com.widevine.alpha` -- and a
distribution's Chromium usually does not either. The add-on installs Chrome
where Google publishes a build for the machine, which is amd64 only: on a
Raspberry Pi or any other arm64 box it falls back to the distribution's
Chromium and there is no Widevine to be had. The `Browser: running ...` line
at startup says which one you got.

**Signing in works.** Google's reCAPTCHA does not block a panel -- confirmed
on Spotify, whose sign-in carries it.

**Leave `user_agent` alone and it stays that way.** A site then gets the
honest browser, which is the strongest client a panel can present, and a
fabricated string invents contradictions because everything else in the stack
stays Chrome -- a panel claiming to be an Android app while being Chrome on
x86_64 at a desktop size, sending no `Sec-CH-UA` at all, describes nothing
that exists. Set `user_agent:` on a link only where a site serves a
*different interface* to a different device, which is what the television
mode below is for.

Widevine is required for playback, and the log line above says whether the
browser has it.

**Sound continues, but the picture only moves when touched:** update the
add-on to 4.51.1 or newer. A capture acknowledgement could overcount frames
and stop asking the browser for pictures. The reported Orange TV log showed
video decoding at 50 frames/s with no drops, sound at 50 blocks/s, but
`0.0 made/s`, `0.0 pictures/s` and `panel wait 0%`. That locates the stall
before the panel's network link. This fix is in the add-on, so it does not
require a firmware flash.

**And on a box where Chrome installed, it plays -- reported from a panel:**
*"Netflix fonctionne correctement car il fonctionne sur chrome ... et Widevine
bien present"*. That is the amd64 case working end to end, which is most Home
Assistant machines, and it is worth saying plainly because an earlier version
of this section led with the Raspberry Pi and read as though Netflix were out
of reach generally. It is not. Read the `Browser: running ...` line: if it
names `google-chrome`, you have Widevine.

Two things remain true and neither is a reason not to try it. A browser gets
Widevine **L3**, which Netflix limits to standard definition; and full motion
at a panel's own resolution is the expensive case measured under **YouTube**
above, so `quality:` on that link is the setting worth having. Jellyfin needs
none of this at all, which still makes it the cheaper answer where you have
the choice -- not the only one.

Signing in is a separate question from playing, and worth separating when
something else fails: an ordinary site's sign-in form is plain and the
on-screen keyboard types into it, so a panel can usually reach an account even
where it will never play a stream.

### Jellyfin, and anything with a code

Jellyfin needs nothing from this add-on at all. Its **Quick Connect** is on its
own sign-in page: the panel shows a code, you type that code into Jellyfin on
your server to authorise it, and the panel is signed in. No password is typed
on the panel and no keyboard is needed. Turn Quick Connect on in the Jellyfin
dashboard and it appears on the login page.

That is the shape that works for a screen across a room, and it is worth
preferring wherever a service offers it -- Plex, Emby and YouTube all have
their own version of the same idea.

### Signing in from a telephone: Google, or any site that refuses the panel

Google refuses to sign in the panel's browser ("Ce navigateur ou cette
application ne sont peut-être pas sécurisés"), because it can tell that
browser is being driven, and it always is: that is how the picture is taken
out of it. Using Chrome rather than Chromium does not change that. What Google
checks is the **signing in**; afterwards the session is a cookie, and the
panel's browser uses it like any other.

So since 4.33.0 the add-on opens a **real, undriven Chrome** on the panel's
own profile, and shows it to you:

1. In Home Assistant, open the add-on and press **Open web UI** -- from the
   Home Assistant app on your telephone too. (Show in sidebar puts it in the
   menu as **Portall**.)
2. Each screen says whether it is **signed into Google**. A screen that is
   offers **Se déconnecter de Google** (tap twice) and opens nothing; one that
   is not offers **Se connecter à Google**. That screen's picture stops while
   you sign in.
3. A Chrome appears **at your telephone's own size**, on
   `accounts.google.com`, so its text reads like any page on the telephone
   with no zooming. Pinching to zoom is fine: the zoom stays on the
   telephone and is cleared before the screen starts again. Sign in with the telephone's keyboard: in the noVNC menu
   on the left, the ⌨ button brings it up. Above the picture, **←** goes back
   a page, **⟳** reloads it, **⌂** returns to the page it opened on, and the
   **address field** opens any other site (`192.168.1.3:8096` for a Jellyfin
   on the house's network works as typed).

   **When Google asks you to confirm on your telephone** (tap a number in
   the Google app, or type a code it gives you), go to the Google app and
   do it. The sign-in waits for you: when you come back to Home Assistant
   and open the Portall page again, Chrome is still there, on the same
   page, and a code can be typed into it. Come back within 3 minutes, and
   20 minutes in all.
4. Press **Terminé** (Done). Chrome closes, and the screen comes back already
   signed in.

**Se connecter à un autre site…** opens the same Chrome on an empty page, for
a site other than Google (Netflix, Jellyfin...): type its address in the
field.

**Se déconnecter de Google** stops the screen for a moment, removes Google's
and YouTube's cookies from its profile -- the other sites' sign-ins are kept
-- and starts it again.

While a screen is being signed in its picture stays still: that is normal, the
screen's own browser is stopped so this one can use its profile. If you forget
Done, it ends by itself 3 minutes after nobody has the page open any more
(the tab closed, or Home Assistant's app put away), after 20 minutes in all,
or when you close the Chrome window -- and the screen starts again.

Nothing drives that Chrome: no debugging port, no automation flag, and the
page sees `navigator.webdriver` as false. It needs `keep_profile` on (the
default) -- a screen without a profile has nowhere to keep a sign-in, and the
page says so.

**Measured** here end to end, against a local site: the panel's own browser
stopped and its profile freed, the plain Chrome drawn on a telephone-sized
page through noVNC, text typed on the telephone arriving in a field, and after
Done the panel's own browser presenting the cookie the plain one was given.
**Not tested against Google itself**: there is no route to Google from where
this was written, and Google may tie a session to a machine more tightly than
a plain cookie. The first try on your panel says.

### Signing in somewhere else, and handing the session over

**Signing in from a telephone, above, does the same without copying
anything, and the television interface is the other easy route.** This one
works and is kept for anybody who wants it, but it is three steps with an
obscure flag in the middle.

It comes from an observation worth repeating: **on a Raspberry Pi with
Chromium you can sign in perfectly well.** That is true, and it says exactly
where the difference is. It is not the browser -- it is the same Chromium. It
is that a person is driving it, with no automation attached.

What Google checks is the **signing in**. After that the session is a cookie
like any other, and a cookie written by an ordinary browser works here:
measured, a cookie written by a plain chromium process with no automation of
any kind attached is sent by the automated browser opening the same profile.

So sign in on the Pi, and give the panel what it left behind.

**1. On any machine with a Chromium somebody clicks on** -- a Pi, a laptop, a
desktop -- start it on a folder of its own:

```
chromium --user-data-dir=$HOME/portall-profile --password-store=basic
```

`--password-store=basic` is not optional and it is the step this fails on
without. Chromium encrypts its cookies with a key from the desktop's keyring
when there is one, and that key stays on that machine -- the folder would copy
across and decrypt to nothing. This flag makes it use the fallback key
instead, which is what a container without a keyring uses too.

Sign into YouTube in that window, normally. Then close it.

**2. Copy the folder to Home Assistant**, somewhere the add-on can read --
`/share/portall/salon` is the obvious place. Samba or the File editor add-on
will do it.

**3. Point the panel at it:**

```yaml
panels:
  - name: salon
    host: 192.168.1.50
    import_profile: /share/portall/salon
```

The folder is **copied** into the panel's own profile, once, and only while
that profile is still empty -- so a panel that has since signed into something
else never loses it. `keep_profile` has to be on, which it is by default.
The log says `[salon] started its browser profile from ...` when it happens.

It can be shared rather than per-panel if one sign-in is meant to serve the
house: each panel still gets its own copy, and they go their own way
afterwards.

**Measured end to end** -- a plain browser signs in, the add-on copies the
folder, the automated browser opens it and the server sees the session --
against a local server, because there is no route to Google from where this
was written. What is not tested is Google's own session in particular: it may
tie a session more tightly to a machine than a plain cookie is.

## What a sleeping panel costs

Stopping the picture does not stop the page. A panel that has gone dark stops
being sent anything, but the dashboard it stopped showing goes on painting and
running its timers -- measured with the screencast stopped, 59.8 animation
frames a second and 20 timer callbacks a second, for a screen nobody can see.
Neither throttling the renderer nor declaring the page frozen changes that;
only navigating away does.

So after `blank_after` seconds dark -- 300 by default -- the page is parked on
a blank one. Measured on a container over ten seconds of sleep: 1.1 seconds of
CPU with the page still running against 0.15 with it parked.

It is loaded again when the panel wakes, which takes about three seconds. That
is three seconds showing the dashboard as it was rather than a black screen --
the board still holds the last picture it was sent. The delay is what keeps a
short sleep instant: a panel woken inside it never gave its page up.

**This is not the timer that turns your screen off, and it is not a substitute
for one.** The backlight and the panel's own sleep are the board's business,
in its ESPHome YAML -- `portall.sleep` is what tells the sender to stop
rendering. `blank_after` is what happens on the SERVER a while after that: the
browser lets the page go so a machine that is on anyway stops spending a
second of CPU every ten on a screen nobody is looking at. Because a household
setting a timer in its YAML has no reason to think about that, it is no longer
offered at the top of the options -- it keeps its 300 seconds, and a panel that
wants another number, or `0` to leave the page running, sets it in its own
entry.

## What it costs

A dashboard at rest sends nothing at all: the browser only produces a frame
when the page changes, and only the rectangles that differ are sent. A clock
ticking once a second is about 1.5 KiB/s. A camera card is a different matter
entirely -- that is video, and it costs what video costs.

## The address to give it

From inside an add-on, use the name Home Assistant answers to on the add-on
network, as the Home Assistant **link's** address:

    links:
      - name: Home Assistant
        url: http://homeassistant:8123/lovelace/0
        token: eyJhbGciOi...

Not a remote-access address. Tailscale's `*.ts.net`, Nabu Casa's
`*.ui.nabu.casa` and dynamic DNS names exist to reach the house from outside;
they resolve on the network they belong to, and a container sitting beside
Home Assistant is not on it -- the browser reports ERR_NAME_NOT_RESOLVED. It
does not need to be, either: Home Assistant is on the same machine.

Outside an add-on, any address that resolves where the sender runs will do:
the machine's hostname, or Home Assistant's IP and port.




### Firmware: ESPHome 2026.11 display API and optional direct buffers

Portall in `main` now selects the block display API appropriate to the ESPHome version. On ESPHome 2026.11 and later, the old ColorOrder overload can draw into a software buffer without refreshing a display configured with `update_interval: never`. Rebuild the panel firmware; updating only the add-on cannot fix this.

`panel_buffers: true` is optional, requires the synchronized three-buffer MIPI DSI driver, native RGB565 dimensions divisible by 16 and exclusive full-screen rendering. See the Panel Buffers documentation in the source repository. The ordinary copy path remains the default. The independent `audio_port` option remains available for either path.


## Experimental per-panel kiosk mode

Use an explicit Home Assistant dashboard URL (not `launcher`), and a dedicated
non-administrator HA account with its own long-lived token in the panel's
`advanced.token`. Do not reuse the household's administrator token.

```yaml
panels:
  - name: wall
    host: 192.168.1.50
    url: http://homeassistant:8123/dashboard-wall/0
    width: 800
    height: 1280
    rotate: "0"
    touch:
      rotate: "0"
    advanced:
      kiosk_mode: true
      kiosk_pin: "593184" # example only; choose your own
      token: "YOUR_DEDICATED_NON_ADMIN_TOKEN"
```

This locks navigation to the chosen dashboard root (including its views),
hides HA navigation chrome in that browser, blocks other document navigation
and suppresses Portall's navigation bar, remote navigation and resume while
locked. A fresh browser context avoids reusing the old signed-in profile.
Hold the upper-left corner for five seconds to enter the PIN. A successful
PIN temporarily restores the interface of the **same** account for five
minutes, or until the screen sleeps, disconnects, or the gesture is used again. Blank PIN
means no local unlock; disable kiosk in the add-on configuration to exit.
No HACS add-on is required. Other HA sessions are unchanged.

This is a UI/navigation guard, **not a security boundary or entity permission
system**. HA dashboard cards, custom JavaScript and HA API permissions still
follow the account's rights. Do not rely on it for untrusted users or for
protecting privileged tokens. External iframe cards, authentication redirects,
other dashboards, local sign-in and camera overlays may not work in kiosk.
The first experimental version must be tested with real HA frontend versions
and custom cards. Kiosk is off by default.


## Experimental local network test

This test measures the path from the add-on to the actual ESP32-P4 and back, not the browser's internet speed. On a Wi-Fi Guition it includes C6/SDIO. Stop video and audio before comparing builds; the display stream stays connected. The reported latency is TCP request RTT, not ICMP ping. It does not measure JPEG decoding or display FPS.

Use the experimental branch `experimental-portall-speedtest` for Portall and add `portall_speedtest` to the same ESPHome external component list (`components: [portall, portall_bt, portall_speedtest]`). Generate a separate random key with `openssl rand -hex 32`, store it as `portall_speedtest_key` in ESPHome secrets, and add:

```yaml
portall_speedtest:
  port: 5201
  key: !secret portall_speedtest_key
```

Set the same key and port in the add-on's selected panel under Advanced (`speedtest_key`, `speedtest_port`). In launcher Settings, choose Network test and tap the panel name. The configured panel host is used automatically. No arbitrary addresses are accepted from the page. No test runs automatically. Use only on a trusted LAN, never port-forward the TCP service; the key authenticates the test but is not encrypted on the wire. Remove the ESPHome component to close the listener. Keep the existing C6 firmware. Results are experimental; compare under the same application load and SDK settings.


### Portall Diagnostics

Open the add-on Web UI and choose Portall Diagnostics for read-only sender statistics; set `debug.stats: true` for five-second samples. History is kept in RAM for the last 120 samples per screen, clears on sender restart, and unknown/stale data is explicitly marked.

### Retired layouts (4.72.0)

Classic, Dashboard and Prism are the supported layouts. Aurora and Nexus are removed; existing settings using either are mapped to Prism on startup, preserving other options. The Supervisor schema temporarily accepts the retired values to allow upgrades with old YAML. They are no longer in the on-screen appearance menu. Nexus's quick-control panel is removed; configured entity tiles and the network-test link remain available, as does Portall Diagnostics. Existing user files and saved Prism compositions are not deleted.

### Prism Studio (experimental)

Set `launcher.layout: prism` (or choose Prism in Appearance). Open **Studio** on Prism to choose a palette (Auto, Midnight, Dusk, Daylight), select a card, exchange its position with another card, move it earlier or later, choose one of four sizes and give it an individual palette color. Save keeps the composition in the add-on data directory beside the launcher's appearance file; Cancel discards preview changes. Reset restores the default order, sizes and colors; save to keep the reset. A shared launcher shares a composition; use `launchers:` for independent screen compositions. Grid positions are ordered and responsive, not absolute pixels; narrow screens reflow. The original assistant is included only when enabled. Other layouts, voice links, existing entity actions, wallpapers and the network-test settings link are retained. The editor uses tap targets instead of native drag-and-drop, because physical Portall senders may replay drags as wheel events. No new Home Assistant permissions or ESPHome firmware changes.


#### Prism Crystal

In Prism **Studio → Crystal**, choose Obsidian (smoked), Opal (light frosted), Spectrum (iridescent) or Amber (warm). Save retains the finish along with the tile layout. The existing wallpaper remains visible through the surfaces. With no wallpaper, Crystal uses a static layered ambient gradient. The floating rail opens home, applications, the original assistant (when enabled), Studio and settings; on narrower/portrait screens it becomes a bottom dock. Midnight, Dusk and Daylight retain their original presentation. Crystal approximates optical glass with static CSS gradients, rim masks and bounded backdrop blur; it does not simulate physical refraction. No extra permanent animation or new Home Assistant permissions.

Prism 4.71.2 separates Home, Applications and Assistant. Since 4.72.1, Home starts empty: no app, entity or assistant is pinned automatically. Existing saved favorites are preserved. Studio's **Empty home** removes all favorites without altering other appearance choices; save to keep it. A configured Home Assistant link is accessible directly from the navigation rail, even when Home is empty. The assistant retains its own navigation item when enabled. In Studio select any tile and toggle **On home** to add/remove it from Home; **Border** toggles its frame. Save retains these choices. Applications shows all configured links and entity controls, and Assistant shows the original companion when enabled. The clock, date and weather always float without an enclosing card; their existing visibility, size and color options remain in Settings. Move the Prism assistant by arranging its card in Studio, rather than dragging the face out of its glass surface. Old compositions are migrated automatically.

The `stremio` icon is the official full-color SVG from [Stremio's brand repository](https://github.com/Stremio/stremio-brand/blob/master/logos/SVG/stremio-logo-icon-only-fullcolor.svg), embedded locally like other carried logos. Use `icon: stremio` in a link.

Since 4.72.3, Prism's Studio and Settings buttons live only in its navigation rail/dock; there are no duplicate buttons in the header or content. Classic and Dashboard keep their existing settings button.

Since 4.72.5, all Prism views omit decorative page headings, subtitles and empty-page text. Navigation labels, app names, assistant status and functional Studio controls remain. The dedicated Assistant view is a dark holographic scene with the original animated avatar, static sphere and projection ring. Its halo follows the existing voice state. It temporarily hides the normal clock/header and wallpaper; returning to Home restores them. It does not change the assistant's saved favorite tile or affect other layouts.

#### Voice-triggered Assistant (4.72.6)

When the Prism launcher is visible and the avatar follows a configured voice satellite, a voice session automatically opens the holographic Assistant. It stays there through listening, processing and responding, and returns to Home 1.2 seconds after idle. A new request cancels the pending return. Manually opening Assistant keeps it open; manual navigation overrides automatic navigation. Studio and an open appearance dialog are never interrupted. Voice commands opening a configured application still work normally. This feature does not overlay external web/media pages or the screensaver. No new YAML or firmware settings are required.

#### Prism Security and floating assistant (4.72.7)

Prism uses the original floating assistant again. Drag it to a preferred spot; its position survives reloads. The assistant follows voice states in place. The former holographic Assistant view and its automatic navigation are removed. Studio keeps app favorites and drops the obsolete assistant tile.

Add a top-level camera list in the add-on configuration (not ESPHome):

```yaml
security_cameras:
  - entity: camera.porch_fluide
    name: Porche
  - entity: camera.garden
    name: Jardin
```

Only list cameras you own and want visible. The Security shortcut appears in Prism only when a valid camera is configured. Select one feed at a time to limit decoding/network load. The stream is requested through Home Assistant's existing camera proxy (MJPEG or camera-provided stills); it stops when leaving Security. The add-on keeps the HA credentials server-side. The camera must already work in Home Assistant. The list is shared across Prism launchers, and defaults to empty. No firmware changes.

Since 4.72.8, the Security page uses the Home Assistant link's origin for direct MJPEG, obtaining the camera-specific access token through the server-side REST API. If MJPEG fails, a low-rate preview uses camera snapshots through the authenticated API. The add-on log reports `Security: camera.example: direct MJPEG connected`, `snapshot preview connected (1 image/s)` or the sanitized error reason. No camera access token or HA bearer is sent to the browser. The camera list syntax is unchanged.


### Voice assistant on Portall Home (4.72.13)

Enable the launcher avatar and set `avatar_voice` to the corresponding Home Assistant `assist_satellite.*` entity. At the start of a voice conversation, Portall opens its real Home with the original movable avatar. If Home is already open, the avatar is reused without a reload. No assistant overlay, additional scene or separate capture is created. Applications are left through the normal Home navigation; ongoing web media may stop. The screen saver closes, and its optional decorative avatar does not follow voice states. Portall stays on Home when the conversation ends. Manual interaction, explicit voice navigation and doorbell alerts retain priority.

For one panel or a dedicated launcher this is automatic when the avatar follows a satellite. For several panels sharing a launcher, set `advanced.assistant_home: true` on exactly the panel corresponding to its `avatar_voice`, or configure individual launchers. Set `assistant_home: false` to opt out of automatic Home navigation. The old `assistant_overlay` option has been removed. Keep the existing ESPHome physical wake and audio settings; the add-on does not control physical wake-up by itself. Kiosk mode is unchanged.



## Portall Display (secondary screen)

Open the add-on Configuration. The standalone **Secondary display** section
is directly after My screens. It is disabled by default, and startup
migration materializes missing fields in existing saved options without
changing other settings. No manually entered receiver token is required.

```yaml
secondary_display:
  enabled: true
  panel: salon
  name: Portall
  portall_display: true
  display_fps: 15
  display_width: 1280
  display_quality: 65
```

Select one enabled screen by its name in My screens. It must open the ordinary
Portall home (url: launcher); a direct URL or kiosk is not a Portall app menu.
If the home is shared, Portall automatically isolates the selected screen at
runtime while retaining its links and initially copying the saved appearance.
No separate launcher entry or duplicated links is needed. The isolated
Prism composition and avatar position are independent thereafter, while
shared settings remain in the shared configuration. Restart Portall.
In Prism, add the tile from Applications to Home if desired. Classic and
Dashboard show it as a link.
The display name appears on the connection page.

The add-on log prints the local ingestion URL and the path of a private
receiver key file inside the container (mode 0600, directory mode 0700).
A trusted test producer running in the same container can read the key and
POST a JPEG with Content-Type image/jpeg and Authorization Bearer followed by
that key. The key is generated automatically for each process, never written
to Supervisor options or shown in the HTML or logs, and must not be shared
with untrusted processes. The previous manual token is discarded on upgrade.
Only the latest frame is retained and expires after two seconds; the maximum
frame size is 2 MiB and 1920x1080 pixels, including portrait equivalents.
The JPEG bridge itself adds no LAN listener.

### Portall Display (Windows client)

Enable `portall_display` and restart the add-on. Open Secondary display
on the selected ESP32-P4. Download the matching graphical Windows installer
from the Portall Virtual Display GitHub Actions workflow:
https://github.com/youkorr/esphome_esp-video/actions/workflows/portall-virtual-display.yml

The current TEST-SIGNED build is for a dedicated test PC/VM only, not a
Microsoft-certified public release. See `windows/PortallVirtualDisplay/README.md`.
Do not bypass Windows security protections.

Open Portall Display, enter the add-on IP and connect. Approve Windows'
authorization request for the virtual monitor helper. On first connection,
compare the six digits on the PC and ESP32-P4, confirm only if they match,
then tap Allow on the panel. Never approve an unsolicited request.
A persistent certificate pin and credential are protected with Windows DPAPI.
The server retains one paired PC per panel. The client reports JPEG FPS and
bandwidth. TCP 7251 is bound to the private IPv4 interface used for the panel;
do not expose it to the Internet.

The Windows 11 x64 client creates a separate IddCx virtual monitor, supports
automatic native resolution and can minimize to the notification area.
The PD04 client pauses video while the secondary-display page is closed.
Native Miracast/Win+K, AirPlay, audio and touch forwarding are not implemented.
No ESP32 firmware changes are needed.

The obsolete Windows discovery-only test was removed in 4.72.23. Saved
options are migrated without changing the selected panel or video settings.
No MS-MICE announcement or TCP 7250 listener is started by the add-on.

### Native resolution for Portall Display (4.72.21)

Update both the add-on and Windows client for automatic native resolution in
extended mode. The server sends the selected panel's configured width and
height, swapped for 90/270 degree rotation, over authenticated TLS (PD03).
The client tests the requested Windows mode and applies it only to PTL0001;
if not supported it keeps the existing resolution and aspect ratio. The
secondary display occupies the whole panel without the browser navigation
strip. Tap the image to temporarily reveal Home. PD02 clients still work.

### Automatic standby (4.72.22)

With the matching Windows client, leaving or hiding the secondary-display
page stops JPEG capture and transport, while retaining the authenticated TLS
control link and independent Windows monitor. Page-close notification and a
two-second viewer lease prevent indefinite streaming when the page is absent.
Returning to the tile resumes streaming without a new pairing or UAC prompt.
The Windows client can minimize into the notification area; use its icon to
restore or disconnect. Disconnect removes the virtual monitor as before.
Older PD02/PD03 clients do not implement automatic standby.

### Portall Audio transport test (4.72.24)

Enable `display_audio: true` in `secondary_display` and restart the add-on.
Use the matching Windows GUI, connect and open Secondary display, then click
Tester le son. A quiet two-second tone is sent over TLS TCP 7252 using the
existing pairing, only while the selected display is active. The add-on plays
into the selected panel's existing PulseAudio sink, not the host's default
sink. The normal Portall PCM sender and ESPHome speaker/router handle output.
No firmware modification or new manual token. Do not expose TCP 7252 to the
Internet. The test stops on standby/disconnect; speaker/Bluetooth selection
stays with ESPHome. 
### Windows application audio (4.72.25-beta.1 experimental)

Enable the same audio option and install the matching Windows client. On Windows 11 or build 20348 and later, open the secondary display, select **Son d’une application**, then choose the application. The list starts with the programs Windows says have a sound open, the ones playing now first and the first of those already selected (**Joue du son**, then **Son ouvert**); every other program with a window follows. Choose from the top of the list: the process that plays is often not the one with the window. Wallpaper Engine, for example, plays from `wallpaper64` while its window belongs to `wallpaperui`, and a browser plays from an audio service process. Portall captures the selected process and its children. The application keeps its existing Windows audio output. Audio uses its own TLS connection and the panel’s existing speaker or Bluetooth route. Select **Arreter le son** to stop sharing. Standby and disconnect also stop sharing. Select the application again after resuming. A program that has not opened its sound yet is not in the top part: start it playing, then open the list again.

### The PC page is gone (4.72.25-beta.3)

The **Mon PC** tile of 4.72.25-beta.2 is removed. What the PC plays, its volumes and its load are now **Portall Widgets**, in the Windows client: press **Widgets**, lay the widgets out on the PC, and the board is shown on the Portall screen.

### The panel's touch on Portall Widgets (4.72.25-beta.4)

Touch the secondary display and **Accueil** appears at the top, as before, with **Bureau** beside it: the plain Windows desktop, to put your work windows and web pages on it. On the desktop the same button reads **Widgets** and brings the widgets back. Both go away after four seconds. (4.72.25-beta.5, PD06.)

With the matching Windows client, the screen's touch drives the widgets the way an Android home screen does: a tap presses the button under it, a drag that starts on a slider moves it, and a sideways swipe turns the page. On the first page a swipe to the right shows the Windows desktop; a swipe to the left there brings the widgets back. The screen's own way home (`home_gesture`, the corner by default) still leads back to the launcher. The touches travel on the picture's own TLS connection (PD05); an older Windows client keeps working without them, and a tap then shows **Accueil** as before. The desktop takes no touch: nothing moves the PC's own mouse.

The widget editor can also take a page's background from what was downloaded on the screens (the Files tile): the paired PC asks the add-on for them on TCP **7253**, with the same certificate and saved key as the picture, and only pictures the Files tile lists are given. Do not expose 7253 to the Internet.

For a dedicated Windows output, the optional Portall Audio kernel driver must first be signed for the target Windows installation and staged by an administrator. The CI artifact `PortallAudio-x64-FOR-SIGNING` contains the driver package for submission, separately from the display installer. The development installer alone supports application capture. With a trusted PortallAudio.inf staged, choose **Sortie Portall Audio**, approve device creation, and assign the application to Portall Audio in the Windows volume mixer. Closing sharing removes the software audio device. The client captures only the marked Portall render endpoint.

To adjust lip sync for the internal speaker or Bluetooth, set **Decalage A/V (ms)** before connecting. A positive value delays audio in 20 ms blocks, a negative value delays video, and zero streams both immediately. Use a clip with a visible clap to calibrate the actual panel and speaker. The client clears buffered video on standby.


### Secondary display low-latency test (4.72.25-beta.6)

Update both add-on and PortallSetup from the experimental branch. Existing settings remain unchanged. Set secondary_display.display_fps to 30 for a baseline, then 40 and 60, keep width/quality constant. Start with A/V offset 0; disable/re-enable the GUI Pipeline video checkbox (reconnect after each change) to compare. For each FPS setting test the same moving video for 60 seconds with audio off and on; collect Windows FPS/JPEG/capture/encode/send/ACK/age/stale lines, add-on RX timing and ESP32 Portall FPS/audio statistics. A Windows ACK is server acceptance, not displayed FPS. Never infer glass-to-glass latency from frame period alone. Do not change firmware or audio routing. The old client is limited to 30 by negotiation. DXGI and direct JPEG transport are future experiments.


### PD08 bounded asynchronous transport (4.72.25-beta.7)

Use the matching Windows installer. With the same video, width, JPEG quality and target FPS, test ACK asynchrone (PD08) enabled and disabled (PD07), reconnecting between runs. Keep A/V offset at zero. Capture occurs only when one of the two in-flight credits is available, so no queue of unsent JPEGs builds up. Collect both Windows PD08 logs and add-on RX/panel/audio logs over the same interval. Negative A/V offset uses PD07 to preserve the intentional video delay. Do not equate ACK RTT with physical display latency.


### PD09 low-latency transport (4.72.25-beta.8)

With video disconnected, use Debit PC -> HA after pairing. The fixed 8 MiB TLS upload measures the same TCP port as video but does not publish images. Then reconnect with PD09 selected, window 2, TCP 256 KiB, adaptive JPEG off and A/V offset zero. Compare with PD08 by unchecking Dernier JPEG, and optionally try window 3 or 4 and 64/512 KiB socket buffers one variable at a time. Larger windows can increase latency. Replaced frames are intentional unsent-frame drops; compare ACK FPS with add-on and panel FPS. Enable adaptive JPEG only after the fixed-quality baseline. Existing audio and panel firmware are unchanged.


### Independent cursor (4.72.25-beta.9)

Install matching add-on and Windows client. Keep Dernier JPEG and ACK asynchrone enabled, window 2, TCP 256 KiB, A/V offset zero. Check Curseur independant (PD10); the client logs PC10 and cursor updates/s. The additional authenticated TLS listener uses TCP 7254 on the same LAN address as the video receiver. No manual Internet exposure is required. If unavailable, the client retains the baked cursor. Uncheck and reconnect to compare PD09 with the same video and audio. The overlay is composed in Chromium, not yet directly in the ESP32-P4 framebuffer; 120 Hz is the coordinate sampling target, not a physical display refresh claim. Custom cursor artwork and raw TCP benchmarking are not part of this release.


### Windows GPU capture preview (4.72.25-beta.10)

Use the new signed setup on Windows 11 x64. With ACK asynchrone and Dernier JPEG enabled (PD09/PD10), choose Capture: Auto (GPU / GDI), CPU (GDI), or GPU (WGC / D3D11). Auto and GPU use the same hardware D3D11 implementation and fall back to GDI on failure; CPU is the reference. The log identifies the actual adapter and any fallback. No NVIDIA/AMD/Intel-specific runtime is required. In a multi-GPU system Windows chooses the D3D11 adapter; an explicit adapter picker is not implemented. Windows capture indicators remain enabled. Capture stops in standby; a stationary GPU image is refreshed every 500 ms. Compare with identical video, width, quality, window and audio; use moving content when measuring capture FPS. GPU-to-CPU readback and CPU JPEG remain, so network throughput is not expected to rise automatically. No firmware or protocol change. CUDA/nvJPEG and NVENC are not included.

### Connexions depuis l'écran (branche AirPlay expérimentale)

Dans **Réglages → Connexions**, l'interrupteur **Écran secondaire** agit
immédiatement sur le récepteur déjà configuré pour cet écran. Il masque
l'application, ferme la session d'affichage, met le client Windows en attente
et empêche les nouvelles images et commandes de réactiver l'affichage.
Le port d'écoute authentifié reste ouvert; la configuration principale de
l'add-on reste nécessaire pour affecter le récepteur au bon écran. Le choix
est conservé indépendamment du thème, sans redémarrage. AirPlay possède sa
propre ligne, indisponible jusqu'à l'intégration du récepteur authentifié.
Cette branche ne publie pas d'image d'add-on et ne modifie pas main.

### AirPlay Lab — historical beta.19 (superseded by native candidate below)

The optional diagnostic receiver is not yet a screen mirroring receiver.
Configure only `airplay_lab.enabled: true`, the target panel name and the
Bonjour name. Leave the old bind and peer overrides empty or omit them.
Portall selects the actual local IPv4 interface by the route to that panel
and restricts diagnostic connections to its actual private IPv4 subnet.
It never binds every interface or authorizes a device by IP alone.
Restart the add-on, then on that screen open Réglages / Settings →
Connexions / Connections and enable AirPlay. Manual overrides remain
optional for advanced diagnostics. If the panel is on another routed subnet
or the interface cannot be selected unambiguously, activation fails closed
and reports the reason in the add-on journal.
There is no AirPlay application tile. A valid HAP lab Pair Setup request automatically displays a local PIN dialog while the launcher is visible; successful enrollment, timeout or cancellation dismisses it. This is not yet a native iOS pairing flow. Enable only on a
trusted LAN; no port forwarding. TCP 7260 and Bonjour discovery are used only
while enabled; the switch always starts off after restart. The receiver advertises
zero playback features; iOS may omit it from Screen Mirroring. Turning OFF closes the TCP listener immediately; Bonjour withdrawal finishes independently. If it is still stopping, retry activation after the journal reports discovery disabled. Test discovery
and log method names only, never share pairing codes or identity files.

The local eight-digit HAP test code expires in 120 seconds. It is not a validated
native AirPlay PIN. There is no live Apple video/audio transport yet.

## Native AirPlay integration candidate (beta.20)

Existing `airplay_lab: {enabled: true, panel: salon, name: Portall}` provisions the native experimental receiver. Remove old optional bind/peer overrides. Enable AirPlay in Settings > Connections; the receiver starts OFF after restart. UxPlay 1.74 runs as an independent GPLv3 process; its corresponding source and build Dockerfile are in `/usr/share/doc/uxplay/`. Only a private LAN whose multicast route matches the selected panel is accepted. UxPlay may listen on wildcard addresses; use on a trusted LAN only, never expose ports to the Internet or untrusted networks. The native PIN and video are served on local loopback only. The sender opens the viewer automatically on PIN/active session and returns to the preceding URL on session end unless the operator navigates away. This does not guarantee restoration of transient web-app state. Audio uses the selected panel's existing PulseAudio sink, requiring its audio sender to be enabled. The native iPhone connection, audio/video and navigation require real device testing; CI does not establish iOS compatibility. No protected-media support is claimed.

Beta.21 fixes the panel-qualified launcher URL and the native PIN display. When the iPhone asks for an AirPlay password, enter the four digits shown on the selected panel (including leading zeros). The receiver generates the code; no fixed password is configured. The code is consumed from private process output and never forwarded to the add-on journal.

Beta.22 also displays the native PIN directly in the local dashboard/saver if the automatic viewer navigation does not occur. The initial RTSP connection may close before the user enters the PIN; pending codes now survive that transition. The add-on journal reports `Native AirPlay: pairing request received` and `Native AirPlay: pairing code ready for local display` without logging the code. These are useful diagnostics when testing from a physical iPhone.

Beta.23 limits FFmpeg capture threads and allows two retries of capture-only failure while the native receiver remains running. Other child exits stop the receiver safely and identify the failed component and exit status. Only allowlisted diagnostic categories are logged; raw PINs, client IDs and keys are never forwarded. If a hardware failure persists, capture the lines beginning `Native AirPlay:` from activation through the failure. The CI also tests embedded mode using the actual published add-on image with a shared PulseAudio sink.

Beta.24 makes the AirPlay dashboard control reflect the actual worker and Bonjour registration: Démarrage, Prêt, Connecté, Arrêt, Erreur, Désactivé. The native switch updates without reloading the dashboard and refreshes the state every second. The add-on journal confirms ON/OFF requests. The Prêt state is based on the receiver registration event, not an external iPhone connection test.

Beta.25 uses UxPlay `-d 1` (suppress packet-data debugging) and logs only fixed request stages, without client identifiers or PINs. A physical-device UxPlay SIGSEGV is still under investigation; the last protocol stage will be reported on a crash. CI now exercises the native pre-PIN GET/info exchanges and longer process survival, not a complete iPhone pairing.

Beta.26 switches from legacy Apple-style PIN pairing (`-pin`) to UxPlay's documented random-password mode (`-pw` with no argument), to avoid the NULL-password/negative-length mismatch in the 1.74 SETUP handler. The receiver generates a four-digit password for each new connection; the dashboard shows it automatically. HTTP Digest MD5 is not equivalent to modern cryptographic pairing and is suitable only on a trusted LAN. No permanent password, manual IP or disabling authentication is introduced. CI tests the actual SETUP challenge and authorization, including wrong and correct codes; media negotiation on a physical iPhone remains to be validated.

Beta.27 keeps the authenticated session visible during media negotiation and can render mirrored JPEG frames directly on the selected dashboard if sender navigation is missed. Audio-only sessions are explicitly identified. For a first physical video test use iPhone Control Center > Screen Mirroring (not the app's AirPlay icon). Direct YouTube video uses a separate HLS protocol in UxPlay and is not enabled yet; the existing random-password authentication is unchanged. The local capture-ready message indicates a JPEG from Xvfb, not proof of decoded iPhone video.

Beta.28 enables experimental YouTube HLS via UxPlay playbin3; Portall does not extract a public YouTube watch link or launch its separate YouTube page. The HLS player uses the selected panel's PulseAudio sink and existing fullscreen frame relay. HTTP control is PIN gated; an authenticated live mirror from the same peer may hand off to HLS, with subsequent requests limited to peer/session ID (30 min idle). Internal playlists are loopback-only. A new session may require a new PIN; iOS HTTP-Digest behavior and direct video playback remain to be tested. Only use on a trusted LAN: Digest MD5 and peer handoff are not modern Apple cryptographic authentication, and authenticated playlist content is trusted. The separate GPL UxPlay binary is built with a narrow source patch and corresponding modified source is shipped in the add-on.

Beta.29 supplies an explicit LANGUAGE preference for minimal containers and a native fallback to English if no system language can be determined. This addresses the suspected HLS startup assertion from beta.28; physical playback still needs testing.


Beta.30 adds an explicit experimental YouTube TV transfer button to the native HLS viewer when the selected launcher's links contain exactly one HTTPS YouTube TV root (`https://www.youtube.com/tv`, no added configuration). When the authenticated YouTube /play plist supplies an explicit 11-character videoId/videoID, the worker retains the candidate only for the next HLS start, for at most 20 seconds. This is experimental: iPhone may never send these fields. No signed URL, UUID, or other identifier is guessed. When a candidate is absent, ordinary HLS remains the default; the button can instead open the configured TV app for YouTube's standard TV-code pairing. The transfer requires a second press to confirm, stops AirPlay and waits for shutdown before the sender opens the existing TV profile. Enable AirPlay again in Receiver settings afterwards. The video ID is not included in the worker's journal or exposed in launcher state; ordinary browser navigation logs may contain the public deeplink. PIN, access-control and fallback playback paths are unchanged. Physical playback and the exact iOS metadata still need validation.


Beta.31 automatically attempts the YouTube TV handoff once per native viewer document, only for active authenticated HLS with an explicit validated video ID, a ready frame, a unique configured HTTPS TV link and the existing Portall sender navigation binding. The destination uses the experimental `#/watch?v=VIDEO_ID` TV route and the configured URL prefix. HLS stays active when the metadata is absent; the existing manual confirmed opening of the TV app remains available. A failed transfer request is not repeatedly retried by the viewer. Successful handoff stops the AirPlay receiver and disconnects the iPhone before opening the TV app; subsequent playback is independent of AirPlay and the receiver must be re-enabled manually. Actual iPhone video ID delivery, YouTube TV route support, playback and position continuity remain unverified; if the TV page rejects playback after handoff, the native HLS session cannot be restored automatically.


### CarPlay interface laboratory (experimental branch only)

```yaml
carplay:
  enabled: true
  panel: salon
  name: Portall CarPlay
```

Disabled by default. Provisioning adds CarPlay to Applications of the selected launcher only; Prism can place it on Home. Settings > Receivers controls the experimental UI until restart (provisioned UI is on at startup). The page is explicit that wireless iPhone connection and Apple authentication are not implemented. No pairing, radio activity, simulated connected state, or actual CarPlay video is offered by the add-on. The independent simulator remains in experiments/carplay. No iPad CarPlay support is claimed.


CarPlay.2 adds a read-only prerequisite report on the CarPlay page, with visible Wi-Fi PHYs, Bluetooth controllers, AP capability from iw, system D-Bus socket visibility, and apparent read/write access to I²C device nodes. These observations are from the add-on environment and are not proof of actual controller access or MFi support. No pairing or access point is started, no I²C bus is scanned, and no new container privileges are requested. For the native path see https://developer.apple.com/videos/play/wwdc2017/717/ and https://github.com/f-io/LIVI ; an appropriate Apple authentication provider remains necessary. The receiver is still not implemented.

Beta.34 separates server diagnostics from the selected ESPHome panel. To report USB HCI transport state, build the matching experimental firmware and add this optional entry under the existing `text_sensor:` list:

```yaml
  - platform: portall_bt
    portall_bt_id: dongle
    controller:
      name: "Portall Bluetooth HCI"
      entity_category: diagnostic
      update_interval: 5s
```

The add-on uses the existing Home Assistant ESPHome integration to match the selected panel; no additional token, IP, radio operation or new container permission is required. `ready` is only an observation of the existing USB/Bluedroid transport, not proof of iAP2, Wi-Fi AP compatibility or Apple authentication. Without the sensor or a verified device association, the page reports missing or unknown telemetry.

#### Beta.36: iAP2 transport experiment

See [the explicit Bluetooth test](https://github.com/youkorr/esphome_esp-video/blob/experimental-portall-carplay/experiments/carplay/IAP2-PROBE.md). This is not a CarPlay receiver. Existing AirPlay, speaker and HID options are unchanged; no automatic pairing, radio inquiry or Wi-Fi reconfiguration is added. Only enable the optional component on a test panel and start a probe against your own phone. A successful six-byte detection response does not authenticate or establish CarPlay.

#### Beta.37: incoming discovery test

With the optional `portall_carplay` component, call `id(carplay_lab).discover()` from a template button. A 60-second Bluetooth discovery window is requested after the two experimental SDP services register. No phone address is required. This is not a complete CarPlay receiver; see the lab documentation on GitHub. Use only in a trusted local environment, because the existing Bluetooth stack uses Just Works pairing. If cleanup is blocked, restart the panel.
