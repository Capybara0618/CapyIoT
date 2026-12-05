"""Prepare private, memory-only HLS relay configuration from a collector configuration.

Never starts services, changes the camera or prints passwords/RTSP URLs.
"""

import argparse
import ipaddress
import json
import re
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]


def configuration(cameras):
    paths = {}
    for camera in cameras:
        device_id = camera["deviceId"]
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", device_id) or device_id in paths:
            raise ValueError("Invalid or duplicate device ID")
        host = ipaddress.IPv4Address(camera["host"])
        allowed = any(host in ipaddress.ip_network(net) for net in
                      ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8"))
        if not allowed or not 1 <= camera["rtspPort"] <= 65535:
            raise ValueError("Private camera endpoint required")
        if not re.fullmatch(r"/Streaming/Channels/[1-9][0-9]{0,5}", camera["rtspPath"]):
            raise ValueError("Invalid RTSP channel")
        password_file = Path(camera["passwordFile"])
        if not password_file.is_absolute() or password_file.stat().st_size > 4096:
            raise ValueError("Invalid password file")
        password = password_file.read_text(encoding="utf-8").rstrip()
        user = camera["username"]
        if not password or not user or any(ord(c) < 32 or ord(c) == 127 for c in password + user):
            raise ValueError("Invalid camera credentials")
        paths[device_id] = {
            "source": f"rtsp://{quote(user, safe='')}:{quote(password, safe='')}@{host}:{camera['rtspPort']}{camera['rtspPath']}",
            "rtspTransport": "tcp", "sourceOnDemand": True,
            "sourceOnDemandStartTimeout": "10s", "sourceOnDemandCloseAfter": "5s",
            "record": False, "maxReaders": 4,
        }
    if not 1 <= len(paths) <= 4:
        raise ValueError("Configure one to four physical cameras")
    return {
        "logLevel": "error", "logDestinations": ["stdout"], "dumpPackets": False,
        "api": False, "metrics": False, "pprof": False, "playback": False,
        "rtsp": False, "rtmp": False, "webrtc": False, "srt": False, "moq": False,
        "hls": True, "hlsAddress": ":8888", "hlsAlwaysRemux": False,
        "hlsVariant": "mpegts", "hlsSegmentCount": 3, "hlsSegmentDuration": "1s",
        "hlsSegmentMaxSize": "8M", "hlsDirectory": "", "hlsMuxerCloseAfter": "5s",
        "hlsAllowOrigins": [],
        "authInternalUsers": [{"user": "any", "permissions": [{"action": "read"}]}],
        "pathDefaults": {"record": False, "alwaysAvailable": False}, "paths": paths,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--native-windows", action="store_true",
                        help="Use a host loopback relay when Docker cannot reach a directly wired camera")
    args = parser.parse_args()
    destination = args.output.resolve()
    if not destination.is_relative_to(ROOT / "var"):
        raise ValueError("Media credentials must remain under ignored var/")
    config = configuration(json.loads(args.config.read_text(encoding="utf-8"))["cameras"])
    if args.native_windows:
        config["hlsAddress"] = "127.0.0.1:18888"
    destination.mkdir(parents=True, exist_ok=True, mode=0o700)
    media = destination / "mediamtx.json"
    media.write_text(json.dumps(config, indent=2), encoding="utf-8")
    media.chmod(0o600)
    (destination / "preview.env").write_text(
        "CAMERA_PREVIEW_DEVICE_IDS=" + ",".join(config["paths"])
        + "\nCAMERA_MEDIA_CONFIG=" + media.as_posix()
        + ("\nCAMERA_MEDIA_HOST=host.docker.internal:18888" if args.native_windows else "")
        + "\n", encoding="utf-8")
    print("Private preview configuration prepared; recording and disk segment storage disabled.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, KeyError, TypeError):
        raise SystemExit("Preview configuration stopped; check local camera fields and credential files.") from None
