FROM python:3.11-slim
RUN apt-get update && apt-get install -y --no-install-recommends xvfb xauth xdotool python3-tk fonts-dejavu-core && rm -rf /var/lib/apt/lists/*
RUN python -m pip install --no-cache-dir mss==10.1.0 pillow pyautogui
ENV HOME=/tmp PYTHONDONTWRITEBYTECODE=1
USER 65534:65534
WORKDIR /tmp
# Avoid xvfb-run's signal handshake hanging under --cap-drop ALL.
ENV DISPLAY=:99
ENTRYPOINT ["sh","-ec","touch /tmp/.Xauthority; Xvfb :99 -screen 0 1024x768x24 -nolisten tcp & exec timeout 60 sh -ec 'until xdotool getdisplaygeometry >/dev/null 2>&1; do sleep 0.1; done; exec python -u /suite/desktop_guest.py'"]

