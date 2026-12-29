FROM debian:trixie-slim
ARG PBS_TAG PY_VERSION PBS_WIN_SHA PYSIDE
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
  ca-certificates curl python3 python3-pip nsis gcc-mingw-w64-x86-64-win32 binutils-mingw-w64-x86-64 librsvg2-bin wine wine64 xvfb xauth && rm -rf /var/lib/apt/lists/*
RUN mkdir /opt/stage && cd /opt/stage && curl -fsSL -o /tmp/py.tgz "https://github.com/astral-sh/python-build-standalone/releases/download/${PBS_TAG}/cpython-${PY_VERSION}%2B${PBS_TAG}-x86_64-pc-windows-msvc-install_only_stripped.tar.gz" \
  && echo "${PBS_WIN_SHA}  /tmp/py.tgz" | sha256sum -c && tar xzf /tmp/py.tgz && rm /tmp/py.tgz
RUN pip install --no-cache-dir --no-compile --target /opt/stage/python/Lib/site-packages --platform win_amd64 --python-version 3.13 --only-binary=:all: PySide6-Essentials==${PYSIDE} PySide6-Addons==${PYSIDE}
COPY trim.py /opt/
RUN python3 /opt/trim.py /opt/stage/python/Lib/site-packages windows
