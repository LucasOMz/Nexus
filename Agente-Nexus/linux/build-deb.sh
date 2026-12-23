#!/bin/sh
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
python3 "$ROOT/../scripts/sync-version.py" --check
STAGE=$(mktemp -d)
trap 'rm -rf -- "$STAGE"' EXIT
mkdir -p "$STAGE/DEBIAN" "$STAGE/usr/lib/nexus-agente/nexus_agent" "$STAGE/usr/bin" \
  "$STAGE/lib/systemd/system" "$STAGE/usr/share/applications" \
  "$STAGE/usr/share/polkit-1/actions" "$STAGE/usr/share/icons/hicolor/256x256/apps" "$ROOT/dist"
cp "$ROOT"/nexus_agent/*.py "$STAGE/usr/lib/nexus-agente/nexus_agent/"
install -m 755 "$ROOT/packaging/nexus-configurar" "$STAGE/usr/lib/nexus-agente/nexus-configurar"
install -m 755 "$ROOT/packaging/nexus-agente" "$STAGE/usr/bin/nexus-agente"
cp "$ROOT/packaging/nexus-agente.service" "$STAGE/lib/systemd/system/"
cp "$ROOT/packaging/nexus-agente.desktop" "$STAGE/usr/share/applications/"
cp "$ROOT/packaging/com.nexus.agente.configure.policy" "$STAGE/usr/share/polkit-1/actions/"
cp "$ROOT/../installer/nexus-256.png" "$STAGE/usr/share/icons/hicolor/256x256/apps/nexus-agente.png"
find "$STAGE" -type d -exec chmod 755 {} +
find "$STAGE/usr/lib/nexus-agente/nexus_agent" "$STAGE/lib" "$STAGE/usr/share" -type f -exec chmod 644 {} +
for script in postinst prerm postrm; do install -m 755 "$ROOT/packaging/$script" "$STAGE/DEBIAN/$script"; done
cat > "$STAGE/DEBIAN/control" <<'CONTROL'
Package: nexus-agente
Version: 1.2.0
Section: admin
Priority: optional
Architecture: all
Maintainer: Nexus
Depends: python3 (>= 3.10), python3-cryptography, python3-gi, gir1.2-gtk-3.0, policykit-1 | polkitd, pkexec, systemd, iproute2
Description: Agente Nexus para inventario Linux
 Coleta periodica, acoes remotas controladas e interface GTK de acompanhamento.
CONTROL
dpkg-deb --root-owner-group --build "$STAGE" "$ROOT/dist/nexus-agente_1.2.0_all.deb"
