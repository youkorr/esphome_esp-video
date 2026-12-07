FROM debian:trixie-slim
# UxPlay is an independent Debian executable (GPL-3.0-or-later), not linked
# into Portall. This image is for local interoperability testing only.
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    uxplay avahi-daemon avahi-utils dbus iproute2 xvfb xauth x11-utils openbox ffmpeg \
    gstreamer1.0-x gstreamer1.0-pulseaudio gstreamer1.0-plugins-good \
    gstreamer1.0-plugins-bad gstreamer1.0-libav pulseaudio pulseaudio-utils \
    python3 python3-zeroconf ca-certificates && rm -rf /var/lib/apt/lists/*
COPY reference.py /opt/reference.py
CMD ["python3","-u","/opt/reference.py"]
