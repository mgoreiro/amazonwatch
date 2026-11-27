#!/usr/bin/env python3
"""Construye amazonwatch_<versión>_all.deb sin necesitar dpkg (funciona en macOS/Linux).

Uso: python3 packaging/build_deb.py [dist/]
"""
import gzip
import hashlib
import io
import re
import sys
import tarfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEB = ROOT / "packaging" / "debian"
VERSION = re.search(r'"(.+?)"', (ROOT / "amazonwatch" / "__init__.py").read_text()).group(1)
NOW = int(time.time())

# (ruta en el paquete, origen, modo)
FILES = [(f"usr/lib/amazonwatch/amazonwatch/{p.name}", p, 0o644)
         for p in sorted((ROOT / "amazonwatch").glob("*.py"))]
FILES += [
    ("usr/lib/amazonwatch/requirements.txt", ROOT / "requirements.txt", 0o644),
    ("etc/amazonwatch/amazonwatch.env", DEB / "amazonwatch.env", 0o640),
    ("lib/systemd/system/amazonwatch.service", DEB / "amazonwatch.service", 0o644),
    ("usr/share/doc/amazonwatch/README.md", ROOT / "README.md", 0o644),
    ("usr/share/doc/amazonwatch/copyright", DEB / "copyright", 0o644),
]

CONTROL = f"""Package: amazonwatch
Version: {VERSION}
Section: utils
Priority: optional
Architecture: all
Depends: python3 (>= 3.9), python3-venv, ca-certificates
Installed-Size: {{size}}
Homepage: https://github.com/mgoreiro/amazonwatch
Maintainer: Miguel <mgoreiro@gmail.com>
Description: Bot de Telegram que vigila precios de Amazon
 Recibe enlaces de Amazon por Telegram, guarda la evolución del precio en
 SQLite y avisa de los cambios. Instala sus dependencias de Python en un
 entorno virtual propio durante la instalación (requiere red).
"""


def add(tar, name, data=b"", mode=0o644, isdir=False):
    ti = tarfile.TarInfo("./" + name)
    ti.mtime, ti.uid, ti.gid, ti.uname, ti.gname = NOW, 0, 0, "root", "root"
    if isdir:
        ti.type, ti.mode = tarfile.DIRTYPE, 0o755
        tar.addfile(ti)
    else:
        ti.size, ti.mode = len(data), mode
        tar.addfile(ti, io.BytesIO(data))


def make_tar(entries):
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", mtime=NOW) as gz:
        with tarfile.open(fileobj=gz, mode="w", format=tarfile.GNU_FORMAT) as tar:
            entries(tar)
    return buf.getvalue()


def data_entries(tar):
    dirs = set()
    for dest, _, _ in FILES:
        parts = dest.split("/")[:-1]
        for i in range(1, len(parts) + 1):
            dirs.add("/".join(parts[:i]))
    for d in sorted(dirs):
        add(tar, d, isdir=True)
    for dest, src, mode in FILES:
        add(tar, dest, src.read_bytes(), mode)


def ar_member(name, data):
    hdr = f"{name:<16}{NOW:<12}{0:<6}{0:<6}{'100644':<8}{len(data):<10}`\n".encode()
    return hdr + data + (b"\n" if len(data) % 2 else b"")


def main():
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "dist"
    out.mkdir(parents=True, exist_ok=True)
    size = sum(src.stat().st_size for _, src, _ in FILES) // 1024 + 1
    md5s = "".join(f"{hashlib.md5(src.read_bytes()).hexdigest()}  {d}\n" for d, src, _ in FILES)

    def control_entries(tar):
        add(tar, "", isdir=True)
        add(tar, "control", CONTROL.format(size=size).encode())
        add(tar, "md5sums", md5s.encode())
        add(tar, "conffiles", b"/etc/amazonwatch/amazonwatch.env\n")
        for s in ("postinst", "prerm", "postrm"):
            add(tar, s, (DEB / s).read_bytes(), 0o755)

    deb = out / f"amazonwatch_{VERSION}_all.deb"
    deb.write_bytes(
        b"!<arch>\n"
        + ar_member("debian-binary", b"2.0\n")
        + ar_member("control.tar.gz", make_tar(control_entries))
        + ar_member("data.tar.gz", make_tar(data_entries))
    )
    print(deb)


main()
