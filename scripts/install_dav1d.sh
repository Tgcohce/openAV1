#!/bin/bash
# scripts/install_dav1d.sh — Install dav1d AV1 decoder for verification testing
#
# dav1d is the production AV1 decoder used by Firefox, VLC, mpv, and others.
# It was written from scratch by VideoLAN — completely independent from ffmpeg.
#
# Usage:
#   bash scripts/install_dav1d.sh
#
set -e

echo "=== Installing dav1d AV1 decoder ==="

# Try apt first (fastest)
if command -v dav1d &>/dev/null; then
    echo "dav1d already installed: $(dav1d --version 2>&1 | head -1)"
    exit 0
fi

if sudo apt-get install -y dav1d 2>/dev/null; then
    if command -v dav1d &>/dev/null; then
        echo "Installed dav1d from apt: $(dav1d --version 2>&1 | head -1)"
        exit 0
    fi
fi

echo "apt package not available, building from source..."

# Install build dependencies
sudo apt-get update -qq
sudo apt-get install -y -qq meson ninja-build nasm git

# Clone and build
TMPDIR=$(mktemp -d)
cd "$TMPDIR"
git clone --depth 1 https://code.videolan.org/videolan/dav1d.git
cd dav1d
mkdir build && cd build
meson setup ..
ninja
sudo ninja install
sudo ldconfig

# Cleanup
rm -rf "$TMPDIR"

echo ""
if command -v dav1d &>/dev/null; then
    echo "dav1d installed successfully: $(dav1d --version 2>&1 | head -1)"
else
    echo "WARNING: dav1d binary not found in PATH after install"
    echo "Try: export PATH=/usr/local/bin:\$PATH"
fi
