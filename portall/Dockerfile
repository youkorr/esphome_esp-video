# The sender needs a browser, and a browser that renders a modern dashboard is
# not small. Playwright's own installer is what pulls the shared libraries
# Chromium needs on Debian; doing it by hand is how you find out about the one
# you missed six months later.
# Separate upstream executable, kept under its own GPLv3 license.
FROM python:3.12-slim AS airplay-build
ARG UXPLAY_COMMIT=dcbeb072d537521037d9a3f99e9ce00cf0a93b71
ARG BRANCH=main
ADD https://raw.githubusercontent.com/youkorr/esphome_esp-video/${BRANCH}/experiments/airplay/native_reference/portall_hls_patch.py /tmp/portall_hls_patch.py
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    git ca-certificates cmake build-essential pkg-config libssl-dev libplist-dev \
    libdbus-1-dev libx11-dev libgstreamer1.0-dev libgstreamer-plugins-base1.0-dev \
    && rm -rf /var/lib/apt/lists/*
RUN git init /src && git -C /src remote add origin https://github.com/FDH2/UxPlay.git \
    && git -C /src fetch --depth=1 origin "$UXPLAY_COMMIT" \
    && git -C /src checkout --detach FETCH_HEAD \
    && test "$(git -C /src rev-parse HEAD)" = "$UXPLAY_COMMIT" \
    && python /tmp/portall_hls_patch.py /src \
    && cmake -S /src -B /build -DCMAKE_BUILD_TYPE=Release -DNO_MARCH_NATIVE=ON -DUSE_DNS_SD=OFF -DUSE_MDNS=ON \
    && cmake --build /build --parallel 2 \
    && tar --exclude=.git -czf /uxplay-source.tar.gz -C /src .

FROM python:3.12-slim

WORKDIR /app

# Everything heavy comes first, and is keyed on a PINNED Playwright.
#
# Docker reuses a layer when its command string has not changed, and an add-on
# update is a rebuild on the household's own box. With the version line first,
# as it used to be, every update threw all of this away and fetched it again:
# Playwright's Chromium, its system libraries, Chrome or the distribution's
# Chromium, PulseAudio -- several hundred megabytes and minutes of unpacking on
# a Raspberry Pi, for an update that had changed a few lines of Python.
#
# It was put first for a real reason: with an unpinned `pip install playwright`
# the command never changed, so a box that had built the image once kept the
# Chromium it happened to download that day for ever, and the on-screen
# keyboard needs Chromium 114. The pin answers that instead. Playwright ships
# ONE Chromium per release, so the version below IS the browser version: move
# it and every layer from here down is fetched fresh, leave it and an update
# reuses them. The second browser below rides on the same key, since a layer
# is only reused when every layer above it was. present_browser() still prints
# the Chromium version at startup and warns below 114.
#
# 1.65.2 is the version every check in tools/ ran against (4.57.0, with Pillow
# 13.0.0 and numpy 2.5.5, pinned beside it for the same reason). HAP-python is
# pinned to 5.2.0, which hardened pairing -- TLV checks, a rate limit on failed
# proofs, size caps -- and this server listens on the household's network.
#
# A pin is a promise somebody keeps. Until 4.57.0 nobody did: Playwright sat at
# 1.62.0 while two security releases of its own Node.js went by, and Pillow and
# numpy were whatever the cache held since the first build here. The weekly
# job .github/workflows/portall-deps.yml now opens an issue when a pin falls
# behind, and installs nothing: these need the checks run before they move.

# HAP-python is what Home Assistant's own HomeKit bridge is built on, so
# the accessory this serves is the same library talking to the same iPhone.
# The [QRCode] extra is not decoration: it prints a scannable code into the
# add-on's log, which turns pairing into pointing a camera at the screen
# instead of typing eight digits found in a wall of text.
#
# Allowed to fail, like the second browser below: a panel that shows a
# dashboard is worth more than one that can be driven from a telephone, and
# run.py steps over a missing homekit module and says so.
RUN pip install --no-cache-dir "HAP-python[QRCode]==5.2.0" ; true

# --no-shell, and it is worth 323 MB of image.
#
# "playwright install chromium" fetches TWO browsers: the full Chromium (597 MB
# measured) and the headless shell (323 MB), and the shell is what a plain
# headless launch() picks by default. The sender no longer wants it: it reaches
# for playwright.chromium.executable_path, which names the FULL build, because
# the shell is a cut-down one and looks like it to any site -- no
# window.chrome, no plugins, its PDF viewer off and its notification permission
# already denied, all of which matter to anybody signing in from a panel.
#
# So the shell was a fallback below a fallback: a system browser is preferred
# above both, and the full Chromium above the shell. Dropping it costs nothing
# that is reachable and takes a third of a gigabyte off an image that often
# lands on a Raspberry Pi's SD card.
#
# Written to degrade rather than fail: an older Playwright that has never heard
# of --no-shell installs both, exactly as before.
#
# Playwright's own browser and its libraries come next; Google Chrome comes
# last of the heavy layers, keyed on its own version: see why there.
RUN pip install --no-cache-dir playwright==1.65.2 pillow==13.0.0 numpy==2.5.5 zeroconf==0.148.0 \
    && rm -rf /root/.cache/pip

# Playwright's own Chromium, only where Google Chrome is not here to run.
#
# Measured by the add-on itself on an amd64 box (4.37.3's "Disk:" lines):
# Google Chrome 458 MB and Playwright's Chromium 413 MB, side by side. Where
# Chrome installs -- every amd64 Home Assistant -- the sender prefers it and
# Playwright's build was a spare nobody started, so it is not installed there.
# Where Chrome cannot be had (arm64: Google publishes no build) it is
# installed exactly as before, as the one browser the build guarantees.
#
# Where Google publishes a Chrome is the architecture's fact (amd64); whether
# a browser really runs is asked of the binary (--version) by the safety net
# after Chrome, not of the package manager's opinion, the rule this project
# keeps relearning: ask the world, not the step.
#
# Its system dependencies are installed either way (install-deps), because
# they are more than Chromium's own libraries: Playwright's list carries the
# fonts the launcher's icons are drawn with, the colour emoji among them, and
# Chrome's own package does not pull those in.
#
# Split in two since 4.56.0, so a new Chrome does not drag either half along.
# The libraries and fonts, and Playwright's Chromium where Google publishes no
# Chrome (arm64), come BEFORE Chrome and are keyed on the Playwright pin; the
# safety net AFTER Chrome installs Playwright's build only when neither browser
# above would start, which on every image built so far is nothing at all.
#
# libatomic1 first, since 4.57.0: the Node.js that Playwright 1.65 bundles as
# its driver links libatomic.so.1, which python:3.12-slim does not carry, so
# `playwright` itself would not start -- not here, and not in the sender at
# run time. Found by the first image build with the new pin; a machine with a
# compiler installed has the library and never shows it.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libatomic1 \
    && playwright install-deps chromium \
    && (if [ "$(dpkg --print-architecture)" != "amd64" ]; then \
         echo "no Google Chrome for $(dpkg --print-architecture); Playwright's own Chromium" \
         && (playwright install chromium --no-shell \
             || playwright install chromium); \
     fi) \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/* /root/.cache/pip

# A sound card that goes nowhere, so the browser has somewhere to play.
#
# Chromium's debugging protocol does not offer audio, so the only way to hear
# what a page is playing is to give the browser an output and read it back. A
# PulseAudio null sink is that output: no hardware, no permissions, and it
# works for any page. Without this the panel shows a video and stays silent.
#
# Not allowed to fail the build either -- a panel that shows a dashboard is
# worth more than one that has sound, and the sender says plainly when there
# is no PulseAudio to capture through.
RUN (apt-get update \
     && apt-get install -y --no-install-recommends pulseaudio pulseaudio-utils \
     || echo "no PulseAudio here; panels will be silent") \
    ; apt-get clean \
    ; rm -rf /var/lib/apt/lists/* \
    ; true

# A screen the telephone can see, for signing a panel in (signin.py).
#
# Google refuses to sign in a browser that is being driven, and a panel's
# browser always is. So a PLAIN browser is opened on the panel's profile, on a
# virtual screen (Xvfb), shared by x11vnc and shown in the add-on's own page
# by noVNC through websockify; xdotool is what quits it the way a person does,
# which is what writes its cookies out. Allowed to fail like everything above:
# without these the sign-in page says what is missing and the panels do not
# notice.
RUN (apt-get update \
     && apt-get install -y --no-install-recommends xvfb x11vnc novnc \
        websockify xdotool \
     || echo "no virtual screen here; signing in from a telephone is off") \
    ; apt-get clean \
    ; rm -rf /var/lib/apt/lists/* \
    ; true

# A second browser, for one reason: the Chromium Playwright downloads is built
# without the proprietary codecs. Measured on 141.0.7390.37 -- H.264 no, AAC
# no, HLS no, and requestMediaKeySystemAccess does not even exist, so no DRM of
# any kind. A dashboard never notices. YouTube does: its player chooses its
# formats by asking the browser what it can decode, and one it cannot decode
# ends as "un probleme est survenu" a few seconds in.
#
# Chrome carries the codecs and Widevine both, but Google publishes no arm64
# Linux build, so a Home Assistant box on a Pi falls to the distribution's
# Chromium -- which Debian builds with ffmpeg_branding=Chrome and which does
# have them. The sender prefers whichever of these is installed and says in its
# log which one it started and what it can decode.
#
# Nothing here is allowed to fail the build. A panel that shows a dashboard is
# worth more than a panel that plays video, so if neither browser can be had,
# the image is still the working image it was before -- the sender falls back
# to Playwright's own, exactly as it did.
#
# LAST of the heavy layers, and keyed on Google's own version number. Chrome is
# the one part of this image that goes stale on its own: Google ships a new
# stable about once a week, security fixes mostly, and with a cached layer the
# image went on carrying 157.0.8103.50 for every release from 4.51.1 to 4.55.0
# while Google moved to 158. The workflow that publishes the image asks
# Google which version is current and passes it as CHROME_STABLE: a new
# number rebuilds this layer and the small ones after it, and nothing above --
# so an update for Chrome downloads Chrome, not PulseAudio and the fonts again.
# On a Raspberry Pi the same rebuild refreshes the distribution's Chromium.
#
# And Debian's own security fixes ride on the same rebuild. Every apt layer
# above is cached like the browser was, so PulseAudio, the sign-in packages and
# the libraries Chrome loads froze at the day they were built; an upgrade here,
# about weekly with Chrome, writes only the packages that changed.
ARG CHROME_STABLE=unknown
RUN echo "Chrome stable when built: ${CHROME_STABLE}" \
    && (playwright install --with-deps chrome \
     || (apt-get update \
         && apt-get install -y --no-install-recommends chromium) \
     || echo "no codec-capable browser here; Playwright's own will be used") \
    ; (apt-get update \
       && DEBIAN_FRONTEND=noninteractive apt-get -y \
          -o Dpkg::Options::=--force-confold upgrade \
       || echo "Debian's updates could not be fetched; the image keeps what it has") \
    ; apt-get clean \
    ; rm -rf /var/lib/apt/lists/* /root/.cache/pip \
    ; true

# The safety net: a browser that starts, whatever happened above.
RUN (if /opt/google/chrome/chrome --version >/dev/null 2>&1 \
        || ls /root/.cache/ms-playwright/chromium-*/chrome-linux*/chrome \
           >/dev/null 2>&1; then \
         echo "a browser is here"; \
     else \
         playwright install chromium --no-shell \
         || playwright install chromium; \
     fi) \
    ; rm -rf /root/.cache/pip \
    ; true

# Bump this with the version in config.yaml. It sits AFTER the browsers and
# BEFORE the senders: an update refetches the two senders below and copies the
# add-on's own files, and reuses everything above -- see the note on the pin.
# UxPlay is a separate executable. Include corresponding upstream source
# and build instructions (this Dockerfile) with the binary image.
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    iproute2 iw xvfb xauth x11-utils openbox ffmpeg \
    libssl3t64 libplist-2.0-4 libdbus-1-3 libx11-6 \
    gstreamer1.0-x gstreamer1.0-pulseaudio gstreamer1.0-plugins-good \
    gstreamer1.0-plugins-bad gstreamer1.0-libav glib-networking gstreamer1.0-tools \
    && rm -rf /var/lib/apt/lists/*
COPY --from=airplay-build /build/uxplay /usr/local/bin/uxplay
COPY --from=airplay-build /uxplay-source.tar.gz /usr/share/doc/uxplay/source.tar.gz
COPY --from=airplay-build /tmp/portall_hls_patch.py /usr/share/doc/uxplay/portall_hls_patch.py
COPY Dockerfile /usr/share/doc/uxplay/portall-build.Dockerfile
RUN uxplay -v && ! ldd /usr/local/bin/uxplay | grep -E 'libdns_sd|libavahi-client'
RUN gst-inspect-1.0 playbin3 >/dev/null && gst-inspect-1.0 hlsdemux2 >/dev/null \
    && gst-inspect-1.0 souphttpsrc >/dev/null && gst-inspect-1.0 pulsesink >/dev/null
ARG BUNDLE=4.72.25-beta.32-carplay.2
RUN echo "${BUNDLE}" > /app/BUNDLE

# Fetched rather than copied: the add-on builds with its own folder as the
# context and cannot reach the components directory beside it. The workflow
# that publishes the image passes the commit it builds as BRANCH, so the
# senders are the ones that go with this config.yaml; main is only the default
# for somebody building by hand.
ARG BRANCH=main
ARG RAW=https://raw.githubusercontent.com/youkorr/esphome_esp-video/${BRANCH}/components/portall

ADD ${RAW}/udisp_send.py /app/udisp_send.py
ADD ${RAW}/ha_send.py /app/ha_send.py
# Both of these, and it is worth saying why the second is easy to forget: it
# was. launcher.py was added beside run.py, imported at the top of it, and
# never copied -- so the image built, started, and died on
# "ModuleNotFoundError: No module named 'launcher'" before a single panel was
# served. Anything run.py imports has to be listed here.
COPY run.py /app/run.py
COPY kiosk.py /app/kiosk.py
COPY launcher.py /app/launcher.py
COPY secondary_display.py /app/secondary_display.py
COPY receiver_settings.py /app/receiver_settings.py
COPY carplay_probe.py /app/carplay_probe.py
COPY airplay_lab/ /app/airplay_lab/
COPY native_airplay.py /app/native_airplay.py
ADD https://raw.githubusercontent.com/youkorr/esphome_esp-video/${BRANCH}/experiments/airplay/native_reference/reference.py /app/native_airplay_worker.py
COPY windows_discovery.py /app/windows_discovery.py
COPY portall_display.py /app/portall_display.py
COPY portall_audio.py /app/portall_audio.py
COPY portall_files.py /app/portall_files.py
COPY prism_ui.py /app/prism_ui.py
COPY diagnostics.py /app/diagnostics.py
COPY speedtest.py /app/speedtest.py
COPY appearance.py /app/appearance.py
COPY appearance_store.py /app/appearance_store.py
COPY appearance_ui.py /app/appearance_ui.py
COPY logos.py /app/logos.py
COPY files.py /app/files.py
COPY entities.py /app/entities.py
# The image has to be told about every file, which is not the same as the
# repository having one -- launcher.py was written, imported and tested
# and the add-on died on ModuleNotFoundError before serving a panel.
COPY homekit.py /app/homekit.py
COPY voice.py /app/voice.py
COPY voicelinks.py /app/voicelinks.py
COPY alerts.py /app/alerts.py
COPY notices.py /app/notices.py
COPY morning.py /app/morning.py
COPY signin.py /app/signin.py

WORKDIR /app
# Unbuffered, or the add-on log stays empty until something goes wrong.
CMD ["python", "-u", "run.py"]
