# Build pinned UxPlay with Portall's narrow HLS access-control patch.
# It remains a separate GPLv3 reference, not a component of Portall's MIT code.
FROM debian:trixie-slim AS build
ARG UXPLAY_COMMIT=dcbeb072d537521037d9a3f99e9ce00cf0a93b71
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    git python3 ca-certificates cmake build-essential pkg-config libssl-dev libplist-dev \
    libdbus-1-dev libx11-dev libgstreamer1.0-dev libgstreamer-plugins-base1.0-dev \
    && rm -rf /var/lib/apt/lists/*
COPY portall_hls_patch.py /tmp/portall_hls_patch.py
RUN git init /src && git -C /src remote add origin https://github.com/FDH2/UxPlay.git \
    && git -C /src fetch --depth=1 origin "$UXPLAY_COMMIT" \
    && git -C /src checkout --detach FETCH_HEAD \
    && test "$(git -C /src rev-parse HEAD)" = "$UXPLAY_COMMIT" \
    && python3 /tmp/portall_hls_patch.py /src \
    && cmake -S /src -B /build -DCMAKE_BUILD_TYPE=Release -DNO_MARCH_NATIVE=ON -DUSE_DNS_SD=OFF -DUSE_MDNS=ON \
    && cmake --build /build --parallel 2

FROM debian:trixie-slim
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    iproute2 xvfb xauth x11-utils openbox ffmpeg \
    libssl3t64 libplist-2.0-4 libdbus-1-3 libx11-6 \
    gstreamer1.0-x gstreamer1.0-pulseaudio gstreamer1.0-plugins-good \
    gstreamer1.0-plugins-bad gstreamer1.0-libav pulseaudio pulseaudio-utils \
    python3 python3-zeroconf ca-certificates glib-networking gstreamer1.0-tools && rm -rf /var/lib/apt/lists/*
COPY --from=build /build/uxplay /usr/local/bin/uxplay
RUN uxplay -v && ! ldd /usr/local/bin/uxplay | grep -E 'libdns_sd|libavahi-client'
RUN gst-inspect-1.0 playbin3 >/dev/null && gst-inspect-1.0 hlsdemux2 >/dev/null \
    && gst-inspect-1.0 souphttpsrc >/dev/null && gst-inspect-1.0 pulsesink >/dev/null
COPY reference.py /opt/reference.py
CMD ["python3","-u","/opt/reference.py"]
