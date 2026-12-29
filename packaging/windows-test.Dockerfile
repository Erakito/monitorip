FROM monitorip-windows
RUN dpkg --add-architecture i386 && apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends wine32:i386 imagemagick fonts-dejavu-core && rm -rf /var/lib/apt/lists/*
