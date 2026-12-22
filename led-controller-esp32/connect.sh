#!/usr/bin/env bash
set -euo pipefail

usage() {
    cat <<'EOF'
Usage:
  connect.sh --device-json FILE --certificate FILE --private-key FILE
             [--root-ca FILE] [--project-dir DIR] [--port PORT] [--menuconfig]

Configure Wi-Fi, or build, flash, and monitor using AWS IoT credentials.
Specify device.json as produced by mqtt-broker, the client certificate,
and the private key explicitly. The ESP-IDF certificate bundle is used unless
a server root CA is specified.

Options:
  --device-json FILE     Device metadata JSON path (required)
  --project-dir DIR      ESP-IDF project directory (default: this script's directory)
  --port PORT            Serial port passed to idf.py
  --certificate FILE     Client certificate path (required)
  --private-key FILE     Private key path (required)
  --root-ca FILE         AWS IoT server CA certificate path (optional)
  --menuconfig           Open ESP-IDF menuconfig instead of building/flashing
  -h, --help             Show this help
EOF
}

fail() {
    printf 'connect.sh: %s\n' "$*" >&2
    exit 1
}

device_json=
project_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
port=
root_ca=
certificate=
private_key=
run_menuconfig=0

while (($#)); do
    case "$1" in
        --device-json)
            (($# >= 2)) || fail "--device-json requires a file"
            device_json=$2
            shift 2
            ;;
        --project-dir)
            (($# >= 2)) || fail "--project-dir requires a directory"
            project_dir=$2
            shift 2
            ;;
        --port)
            (($# >= 2)) || fail "--port requires a serial port"
            port=$2
            shift 2
            ;;
        --root-ca)
            (($# >= 2)) || fail "--root-ca requires a file"
            [[ -n "$2" ]] || fail "--root-ca requires a non-empty file path"
            root_ca=$2
            shift 2
            ;;
        --certificate)
            (($# >= 2)) || fail "--certificate requires a file"
            certificate=$2
            shift 2
            ;;
        --private-key)
            (($# >= 2)) || fail "--private-key requires a file"
            private_key=$2
            shift 2
            ;;
        --menuconfig)
            run_menuconfig=1
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            fail "unknown option: $1 (use --help for usage)"
            ;;
    esac
done

[[ -n "$device_json" ]] || fail "--device-json is required"
[[ -n "$certificate" ]] || fail "--certificate is required"
[[ -n "$private_key" ]] || fail "--private-key is required"
if ((run_menuconfig)) && [[ -n "$port" ]]; then
    fail "--port cannot be used with --menuconfig"
fi
[[ -f "$certificate" ]] || fail "certificate not found: $certificate"
[[ -f "$private_key" ]] || fail "private key not found: $private_key"
[[ -f "$device_json" ]] || fail "device metadata not found: $device_json"
device_json="$(cd -- "$(dirname -- "$device_json")" && pwd -P)/$(basename -- "$device_json")"
certificate="$(cd -- "$(dirname -- "$certificate")" && pwd -P)/$(basename -- "$certificate")"
private_key="$(cd -- "$(dirname -- "$private_key")" && pwd -P)/$(basename -- "$private_key")"
if [[ -n "$root_ca" ]]; then
    [[ -f "$root_ca" ]] || fail "root CA certificate not found: $root_ca"
    root_ca="$(cd -- "$(dirname -- "$root_ca")" && pwd -P)/$(basename -- "$root_ca")"
fi

project_dir="$(cd -- "$project_dir" 2>/dev/null && pwd -P)" ||
    fail "ESP-IDF project directory not found"
[[ -f "$project_dir/CMakeLists.txt" ]] ||
    fail "ESP-IDF project CMakeLists.txt not found in: $project_dir"
idf_export="${IDF_PATH:-/mnt/e/work/src/esp-idf}/export.sh"
if [[ -f "$idf_export" ]]; then
    # shellcheck disable=SC1090
    source "$idf_export" >/dev/null
fi
command -v idf.py >/dev/null 2>&1 ||
    fail "idf.py not found; activate ESP-IDF first (for example, source \$IDF_PATH/export.sh)"
export AWS_IOT_DEVICE_JSON_PATH="$device_json"
export AWS_IOT_CERTIFICATE_PATH="$certificate"
export AWS_IOT_PRIVATE_KEY_PATH="$private_key"
export AWS_IOT_ROOT_CA_PATH="$root_ca"

idf_args=(-C "$project_dir" -B "$project_dir/build-connect")
if ((!run_menuconfig)) && [[ -n "$port" ]]; then
    idf_args+=(-p "$port")
fi
if ((run_menuconfig)); then
    idf_args+=(reconfigure menuconfig)
else
    idf_args+=(reconfigure)
fi
if ((!run_menuconfig)); then
    idf_args+=(build flash monitor)
fi

umask 077
exec idf.py "${idf_args[@]}"
