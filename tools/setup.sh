#!/bin/sh
# Gets uv, and Blood when asked, for the release workflow. Each download has a fixed version and is
# checked against a digest in this file before anything in it runs.
#
#     sh tools/setup.sh FOLDER [blood]
set -eu

folder=$1
mkdir -p "$folder"
case "$(uname -s) $(uname -m)" in
  "Linux x86_64")
    uv="x86_64-unknown-linux-gnu.tar.gz aab924fd522efd06f1c5f3b93a243864fc453132c94b2dc49f1371b528a4b967"
    blood="linux-x86_64.tar.gz 634709a5df3dcea0b6922ad6d48c426cfe92987f1457c4a13e678ab4915cf1ab" ;;
  "Linux aarch64")
    uv="aarch64-unknown-linux-gnu.tar.gz 4d4fa08d95b06642e5800df6a22bd71455f23f988269e18da2847971d8c0bf31"
    blood="linux-arm64.tar.gz db755c912a1de54152ba1cb7bebcc0cf7266356416df4f29e650df3bae96a387" ;;
  "Darwin arm64")
    uv="aarch64-apple-darwin.tar.gz ed336d0ba49db8ef89b2b41fffa372ce63bd032f22a56f001c265891aec32829"
    blood="macos-arm64.tar.gz 302e8fa1c7cdf15822870f8c4577eb7fd1f4796f06beedba6f545f2ac55007ed" ;;
  "Darwin x86_64")
    uv="x86_64-apple-darwin.tar.gz 77f5ca26c0de20e992a3677a174fe1121ee25c36f9b1434a863f75bf077a05eb"
    blood="" ;;
  MINGW*\ x86_64 | MSYS*\ x86_64)
    uv="x86_64-pc-windows-msvc.zip acfde570451cfdb8689fa159a138ee805ba4e241c466432750302c86254b0984"
    blood="windows-x86_64.zip cd2afe5aeeb4a63d72cf7800b27bb349a99b069ddbae7592852778dbf9fddbec" ;;
  *) echo "setup.sh: nothing for this system" >&2; exit 1 ;;
esac

# macOS has shasum, Git for Windows has sha256sum, and Linux has both.
if command -v sha256sum > /dev/null; then check="sha256sum -c -"; else check="shasum -a 256 -c -"; fi

# get URL DIGEST puts a file into the folder, or stops.
get() {
  curl -fsSL --retry 3 --proto '=https' -o "$folder/${1##*/}" "$1"
  echo "$2  $folder/${1##*/}" | $check > /dev/null || { echo "setup.sh: $1 is not what was expected" >&2; exit 1; }
}

file="uv-${uv% *}"
get "https://github.com/astral-sh/uv/releases/download/0.11.32/$file" "${uv#* }"
case "$file" in
  *.zip) unzip -q -o "$folder/$file" -d "$folder" ;;
  *) tar -xzf "$folder/$file" -C "$folder" --strip-components 1 ;;
esac
"$folder/uv" --version

[ "${2:-}" = blood ] || exit 0
[ -n "$blood" ] || { echo "setup.sh: Blood does not run on this system" >&2; exit 1; }
file="blood-0.0.30-${blood% *}"
source=https://raw.githubusercontent.com/anomalyco/blood/v0.0.30/tools/install
get "https://github.com/anomalyco/blood/releases/download/v0.0.30/$file" "${blood#* }"
echo "${blood#* }  $file" > "$folder/SHA256SUMS.txt"
case "$file" in
  *.zip)
    get "$source/install.ps1" 65312de2da87419dd4a60c38e50d41441c3e292e21a97235ced05e5b0eee9c50
    here=$(cygpath -m "$(cd "$folder" && pwd)")
    pwsh -NoProfile -File "$here/install.ps1" -ArchivePath "$here/$file" -ChecksumsPath "$here/SHA256SUMS.txt" \
      -InstallRoot "$here/blood" -NoPathUpdate ;;
  *)
    get "$source/install.sh" aa370ee4ec5204e7c76273840e27af55ca55a72f8171f29de323aae0ad6a2a6e
    sh "$folder/install.sh" --version 0.0.30 --archive "$folder/$file" --checksums "$folder/SHA256SUMS.txt" --root "$folder/blood" ;;
esac
"$folder/blood/bin/blood" --version
