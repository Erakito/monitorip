FROM ubuntu:22.04
ARG PBS_TAG PY_VERSION PBS_LINUX_SHA PYSIDE RUNTIME_TAG RUNTIME_SHA
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
  ca-certificates curl binutils patchelf squashfs-tools desktop-file-utils \
  libnss3 libnspr4 libasound2 libxkbfile1 libxkbcommon-x11-0 libxcb-cursor0 libxcb-icccm4 libxcb-image0 \
  libxcb-keysyms1 libxcb-randr0 libxcb-render-util0 libxcb-shape0 libxcb-sync1 libxcb-xfixes0 libxcb-xinerama0 \
  libxcb-xkb1 libxcomposite1 libxdamage1 libxrandr2 libxtst6 libxi6 libxss1 libegl1 libgl1 libgbm1 libdbus-1-3 \
  libglib2.0-0 libfontconfig1 libgssapi-krb5-2 libwayland-client0 libwayland-cursor0 libwayland-egl1 && rm -rf /var/lib/apt/lists/*
RUN mkdir /opt/stage && cd /opt/stage && curl -fsSL -o /tmp/py.tgz "https://github.com/astral-sh/python-build-standalone/releases/download/${PBS_TAG}/cpython-${PY_VERSION}%2B${PBS_TAG}-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz" \
  && echo "${PBS_LINUX_SHA}  /tmp/py.tgz" | sha256sum -c && tar xzf /tmp/py.tgz && rm /tmp/py.tgz
RUN curl -fsSL -o /opt/runtime "https://github.com/AppImage/type2-runtime/releases/download/${RUNTIME_TAG}/runtime-x86_64" && echo "${RUNTIME_SHA}  /opt/runtime" | sha256sum -c
RUN /opt/stage/python/bin/python3 -m pip install --no-cache-dir --only-binary=:all: PySide6-Essentials==${PYSIDE} PySide6-Addons==${PYSIDE}
COPY trim.py /opt/
RUN /opt/stage/python/bin/python3 /opt/trim.py /opt/stage/python/lib/python3.13/site-packages linux
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 && rm -rf /var/lib/apt/lists/*
