#!/usr/bin/env python3
"""Stage a release only after successful signing/identity validation."""
import argparse
import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SEMVER = re.compile(r"[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}")
HEX = re.compile(r"[0-9a-f]{64}")
ANDROID = {
    26:"8.0",27:"8.1",28:"9",29:"10",30:"11",31:"12",32:"12",33:"13",
    34:"14",35:"15",36:"16",37:"17",
}


def run(*args):
    return subprocess.run(args, check=True, text=True, capture_output=True).stdout


def release(root, apk, apksigner, aapt, package, certificate):
    if not HEX.fullmatch(certificate):
        raise ValueError("Укажи доверенный SHA-256 отпечаток сертификата релизной подписи.")
    if not package or package.endswith(".demo"):
        raise ValueError("Укажи ID рабочего пакета, не демо.")
    signing = run(str(apksigner), "verify", "--print-certs", str(apk))
    signers = re.findall(r"^Signer #[0-9]+ certificate SHA-256 digest: ([0-9A-Fa-f]{64})$", signing, re.M)
    if [value.lower() for value in signers] != [certificate]:
        raise ValueError("APK подписан не тем ключом.")
    badging = run(str(aapt), "dump", "badging", str(apk))
    if re.search(r"^application-debuggable(?:\s|$)", badging, re.M):
        raise ValueError("Отладочную сборку публиковать нельзя.")
    meta = re.search(r"^package: name='([^']+)' versionCode='[0-9]+' versionName='([^']+)'", badging, re.M)
    sdk = re.search(r"^sdkVersion:'([0-9]+)'", badging, re.M)
    if not meta or meta[1] != package or not SEMVER.fullmatch(meta[2]):
        raise ValueError("ID пакета или номер версии не совпадает с форматом релиза.")
    if not sdk or int(sdk[1]) not in ANDROID:
        raise ValueError("Неизвестная минимальная версия Android.")
    version = meta[2]
    with apk.open("rb") as file:
        sha = hashlib.file_digest(file, "sha256").hexdigest()
    directory = root / "dist" / "downloads"
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / f"sovet-android-{version}.apk"
    if target.exists():
        with target.open("rb") as file:
            if hashlib.file_digest(file, "sha256").hexdigest() != sha:
                raise ValueError("Другой APK с тем же номером версии уже есть. Увеличь версию.")
    else:
        temporary = target.with_suffix(".tmp")
        shutil.copyfile(apk, temporary)
        temporary.replace(target)
    manifest = dict(channel="stable", version=version, android=ANDROID[int(sdk[1])], bytes=apk.stat().st_size, sha256=sha)
    temporary = directory.parent / "release.tmp"
    temporary.write_text(json.dumps(manifest, separators=(",", ":")) + "\n", encoding="utf-8")
    temporary.replace(directory.parent / "release.json")
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("apk", type=Path)
    parser.add_argument("--apksigner", type=Path, required=True)
    parser.add_argument("--aapt", type=Path, required=True)
    parser.add_argument("--package", required=True, help="Ожидаемый ID рабочего приложения.")
    parser.add_argument("--certificate-sha256", required=True, help="Отпечаток доверенного релизного сертификата.")
    options = parser.parse_args()
    try:
        print(release(ROOT, options.apk, options.apksigner, options.aapt, options.package,
                      options.certificate_sha256.lower().replace(":", "")))
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Релиз не подготовлен: {error}\n")


if __name__ == "__main__":
    main()
