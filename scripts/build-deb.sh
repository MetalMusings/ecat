#!/bin/bash
#
# Build linuxcnc-ecat_*.deb: the ecat HAL component and EtherCAT Setup
# (the ecatsetup command), for IgH's kernel master and the userspace master
# (linuxcnc-ethercat-uspace): ecat.so loads ecat_kernel.so or ecat_uspace.so.
#
# Usage: scripts/build-deb.sh [-w] [-o <dir>]
#
#   -o  directory for the .deb. Default: the current directory.
#   -w  build the working tree, with uncommitted changes, to try them out;
#       the version gets "~dirty" after the date, so that such a build sorts
#       before a real one from the same day and is replaced by it.
#
# Otherwise the committed state of this repository is built, from a fresh
# clone, so uncommitted changes are not packaged. The package is built for the Debian
# release and LinuxCNC that this machine has: for LinuxCNC 2.10 (a run-in-place
# build's environment read, or its package) or 2.9 (linuxcnc-uspace-dev 2.9.x,
# in a shell without a run-in-place environment). A 2.9
# package's version has "+lcnc2.9" before the Debian release.
#
# Build dependencies: build-essential git dpkg-dev libyaml-dev libmodbus-dev (C tests)
#   LinuxCNC 2.10 or 2.9 (linuxcnc-uspace-dev, or a 2.10 run-in-place build: source
#   its scripts/rip-environment first; halcompile must be on the PATH), and
#   both masters' headers: linuxcnc-ethercat-uspace 1.11 or newer (in
#   /opt/linuxcnc-ethercat-uspace/include) and IgH's libethercat-dev 1.7 or
#   newer (ecrt.h in /usr/include, or IGH_INCLUDE); the package has both parts.

set -euo pipefail

PKG=linuxcnc-ecat
BASE_VERSION=1.0
MASTER=/opt/linuxcnc-ethercat-uspace
MASTER_PKG=linuxcnc-ethercat-uspace
MASTER_MIN=1.11
# The oldest 2.9 a 2.9 package asks for (the user's decision, 2026-11-17:
# Debian 13's own package; the HAL API is the same in the whole series).
LINUXCNC29_MIN=2.9.4
OUTDIR=$PWD
WORKTREE=

while getopts "o:wh" opt; do
    case $opt in
        o) OUTDIR=$(realpath "$OPTARG") ;;
        w) WORKTREE=~dirty ;;
        *) sed -n '2,/^$/s/^# \{0,1\}//p' "$0"; exit 1 ;;
    esac
done

if [ ! -f "$MASTER/include/ecrt.h" ]; then
    echo "$MASTER/include/ecrt.h is missing: install $MASTER_PKG $MASTER_MIN or newer." >&2
    exit 1
fi

# The LinuxCNC this builds against: a run-in-place tree's VERSION, else the
# installed development package's version.
if [ -n "${EMC2_HOME:-}" ] && [ -f "$EMC2_HOME/VERSION" ]; then
    LINUXCNC_VERSION=$(cat "$EMC2_HOME/VERSION")
else
    LINUXCNC_VERSION=$(dpkg-query -W -f='${Version}' linuxcnc-uspace-dev 2>/dev/null | sed 's/^[0-9]*://')
fi
case "$LINUXCNC_VERSION" in
    2.9.*) SERIES=2.9 ;;
    2.1[0-9]*|2.[2-9][0-9]*) SERIES=2.10 ;;
    *) echo "LinuxCNC's version is unknown (\"$LINUXCNC_VERSION\"): install linuxcnc-uspace-dev," \
            "or read a run-in-place tree's scripts/rip-environment" >&2; exit 1 ;;
esac
echo "LinuxCNC $LINUXCNC_VERSION ($SERIES): $(command -v halcompile || echo 'no halcompile on the PATH')"

SRC=$(git -C "$(dirname "$0")" rev-parse --show-toplevel)
WORK=$(mktemp -d -t $PKG.XXXXXX)
trap 'rm -rf "$WORK"' EXIT
ROOT=$WORK/pkg
PY=$ROOT/usr/lib/python3/dist-packages
DOC=$ROOT/usr/share/doc/$PKG

step() { echo; echo "=== $*"; }

step "Source"
if [ -n "$WORKTREE" ]; then
    mkdir "$WORK/ecat"
    (cd "$SRC" && git ls-files -co --exclude-standard -z | tar -c --null -T - -f -) \
        | tar -x -C "$WORK/ecat"
    REV=$(git -C "$SRC" rev-parse --short=8 HEAD)
else
    if [ -n "$(git -C "$SRC" status --porcelain --untracked-files=no)" ]; then
        echo "Note: $SRC has uncommitted changes; they are not packaged."
    fi
    git clone -q "$SRC" "$WORK/ecat"
    git -C "$WORK/ecat" checkout -q "$(git -C "$SRC" rev-parse HEAD)"
    REV=$(git -C "$WORK/ecat" rev-parse --short=8 HEAD)
fi
echo "ecat $REV"

step "Tests"
# the summary only, unless a test fails: then each failure in full
(cd "$WORK/ecat" && ECAT_MASTER=uspace python3 -m unittest discover -s tests -q) >"$WORK/tests.log" 2>&1 || {
    grep -A40 -E '^(ERROR|FAIL):' "$WORK/tests.log" | head -200; tail -3 "$WORK/tests.log"; exit 1; }
tail -3 "$WORK/tests.log"
make -s -C "$WORK/ecat/component" USPACE_ETHERCAT=$MASTER check 2>&1 | grep -v -e '^Compiling' -e '^Linking' -e 'warning:' -e 'varning:'

step "Component"
# the loader ecat.so and a part for each master (component/ecat_variant.h): IgH's
# kernel master's headers (libethercat-dev, 1.7 or newer) are needed too
make -s -C "$WORK/ecat/component" USPACE_ETHERCAT=$MASTER \
    >"$WORK/component.log" 2>&1 || { tail -30 "$WORK/component.log"; exit 1; }
for part in ecat_uspace.so ecat_kernel.so; do
    [ -f "$WORK/ecat/component/$part" ] || {
        echo "$part was not built: the package needs both masters' headers (linuxcnc-ethercat-uspace, libethercat-dev)" >&2; exit 1; }
done
# IgH 1.7 is the oldest kernel master ecat runs on (the loader refuses an older one): its
# library's symbol versions (LIBETHERCAT_1.5.2 ... _1.7) are all the kernel part may need,
# also when it is built against newer headers
newer=$(nm -D --undefined-only "$WORK/ecat/component/ecat_kernel.so" | sed -n 's/.*@LIBETHERCAT_//p' | sort -u \
    | grep -v -x -e '1\.5\.[0-9]*' -e '1\.[67]' -e '1\.[67]\.[0-9]*' || true)
[ -z "$newer" ] || { echo "ecat_kernel.so needs IgH $newer, newer than 1.7" >&2; exit 1; }

step "Package tree"
install -d "$ROOT/usr/lib/linuxcnc/modules" "$ROOT/usr/bin" "$PY/ecatsetup" "$DOC" "$ROOT/DEBIAN"
MODULES="ecat.so ecat_uspace.so ecat_kernel.so ecat_rtprobe.so"
for m in $MODULES; do
    install -m 644 "$WORK/ecat/component/$m" "$ROOT/usr/lib/linuxcnc/modules/"
    strip --strip-unneeded "$ROOT/usr/lib/linuxcnc/modules/$m"
done
install -m 644 "$WORK/ecat"/ecatsetup/*.py "$PY/ecatsetup/"
# the package belongs to the installed LinuxCNC: EtherCAT Setup then leaves a
# run-in-place tree named in its settings (linuxcnc:) alone (lcnc_env.tree)
printf '"""Written by build-deb.sh: this EtherCAT Setup is the package'"'"'s."""\nSERIES = "%s"\n' "$SERIES" \
    >"$PY/ecatsetup/packaged.py"
# every data folder (devices, explain, lang, lcec, measured, pdoreq, rtrules, ...): each
# one with YAML files, so that a new one is not left out (lang was, in 0.35's debs)
for dir in "$WORK/ecat"/ecatsetup/*/; do
    d=$(basename "$dir")
    ls "$dir"*.yaml >/dev/null 2>&1 || continue
    install -d "$PY/ecatsetup/$d"
    install -m 644 "$dir"*.yaml "$PY/ecatsetup/$d/"
done
cat >"$ROOT/usr/bin/ecatsetup" <<'EOF'
#!/usr/bin/python3
"""EtherCAT Setup: see /usr/share/doc/linuxcnc-ecat/README.md."""
import sys

from ecatsetup.__main__ import main

sys.exit(main())
EOF
chmod 755 "$ROOT/usr/bin/ecatsetup"
install -m 755 "$WORK/ecat/scripts/ecat-take-down" "$ROOT/usr/bin/"

install -m 644 "$WORK/ecat/README.md" "$DOC/"
# the documents among the program's own files, for the window's Help tab (Debian may
# leave /usr/share/doc out of a minimal install); the doc folder points to them
install -d "$PY/ecatsetup/docs/images"
install -m 644 "$WORK/ecat"/docs/*.md "$PY/ecatsetup/docs/"
install -m 644 "$WORK/ecat"/docs/images/*.png "$PY/ecatsetup/docs/images/"
ln -s /usr/lib/python3/dist-packages/ecatsetup/docs "$DOC/docs"
install -m 644 "$WORK/ecat/LICENSE" "$DOC/copyright"
echo "ecat: $(git -C "$SRC" rev-parse HEAD)$WORKTREE" >"$DOC/VERSION"

step "Control file"
. /etc/os-release
ARCH=$(dpkg --print-architecture)
# The date is UTC, as on the CI machines, so that a local build late in the
# evening does not get a later date than a release built at the same time.
SERIES_MARK=
[ "$SERIES" = 2.9 ] && SERIES_MARK=+lcnc2.9
VERSION=$BASE_VERSION+git$(date -u +%Y%m%d)$WORKTREE.$REV$SERIES_MARK~$ID$VERSION_ID
MAINTAINER="$(git -C "$SRC" log -1 --format='%an <%ae>')"

# Library dependencies of the modules, without the masters' libethercat.so.2
# and .so.1: no master is required (the user, 2026-12-25); the part for the
# master that is installed loads.
mkdir -p "$WORK/shlibs/debian"
printf 'Source: %s\n\nPackage: %s\nArchitecture: any\n' $PKG $PKG >"$WORK/shlibs/debian/control"
SHLIBS=$(cd "$WORK/shlibs" && dpkg-shlibdeps -O --ignore-missing-info \
    -l"$MASTER/lib" -l/usr/lib $(for m in $MODULES; do echo "$ROOT/usr/lib/linuxcnc/modules/$m"; done) 2>/dev/null \
    | sed -n 's/^shlibs:Depends=//p')
# The master's library comes from its package, not from a shlibs file.
SHLIBS=$(echo "$SHLIBS" | sed -E 's/(^|, )[^,]*ethercat[^,]*//g; s/^, //')
# ecat.so is built for one series' HAL API: whatever dpkg-shlibdeps found for
# linuxcnc-uspace (it may be an older package installed beside a run-in-place
# build) is replaced by this.
SHLIBS=$(echo "$SHLIBS" | sed -E 's/(^|, )linuxcnc-uspace [^,]*//g; s/^, //')
if [ "$SERIES" = 2.9 ]; then
    LINUXCNC_DEP="linuxcnc-uspace (>= 1:$LINUXCNC29_MIN), linuxcnc-uspace (<< 1:2.10~)"
else
    # 2.10.0~pre2 marks 2.10's HAL API change (64-bit pins): a 2.10.0~pre1
    # package has the old API, and ecat.so does not load in it
    LINUXCNC_DEP="linuxcnc-uspace (>= 1:2.10.0~pre2)"
fi
SHLIBS="$LINUXCNC_DEP${SHLIBS:+, $SHLIBS}"

cat >"$ROOT/DEBIAN/control" <<EOF
Package: $PKG
Version: $VERSION
Architecture: $ARCH
Maintainer: $MAINTAINER
Depends: $SHLIBS, python3, python3-yaml
Recommends: python3-pyqt5, stress-ng, ethtool, $MASTER_PKG (>= $MASTER_MIN) | libethercat (>= 1.7)
Section: misc
Priority: optional
Homepage: https://github.com/MetalMusings/ecat
Description: EtherCAT for LinuxCNC $SERIES configured without XML, experimental
 The ecat HAL component, which runs the userspace IgH EtherCAT master
 ($MASTER_PKG) or IgH's kernel master (1.7 or newer) in LinuxCNC and is
 configured from the INI file, and EtherCAT Setup
 (ecatsetup), which proposes, checks, updates and diagnoses that file from
 the slaves on the bus. See /usr/share/doc/$PKG/README.md.
EOF

step "Package"
mkdir -p "$OUTDIR"
DEB=$OUTDIR/${PKG}_${VERSION}_$ARCH.deb
dpkg-deb --root-owner-group -Zxz --build "$ROOT" "$DEB" >/dev/null
dpkg-deb --info "$DEB" | sed -n '/Package:/,$p'
echo
echo "Built $DEB"
