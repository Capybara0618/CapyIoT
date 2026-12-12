"""Short isolated MQTTS replay with independent authenticated IPC sessions (Python 3.11+).

Input is a JSON array of {deviceId, sessionId, sessionToken}. No credentials are
written to results. MQTT PUBACK is only a broker receipt. Correlate each eventId
with device_event, DeviceObservationAccepted and fault-observation-v1 separately.
"""
import argparse
import asyncio
import json
import re
import ssl
import struct
import time
import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path


def timestamp(at=None):
    return (at or datetime.now(UTC)).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def field(value):
    raw = value.encode()
    return struct.pack("!H", len(raw)) + raw


def packet(header, payload):
    result = bytearray([header])
    n = len(payload)
    while True:
        n, byte = divmod(n, 128)
        result.append(byte | (128 if n else 0))
        if not n:
            return result + payload


class Publisher:
    """One clean MQTT 3.1.1 session. Only one QoS1 PUBLISH is outstanding per device."""

    def __init__(self, identity):
        self.identity = identity
        self.writer = None
        self.packet_id = 0

    async def connect(self, config, context):
        device = self.identity["deviceId"]
        async with asyncio.timeout(config.timeout):
            self.reader, self.writer = await asyncio.open_connection(
                config.host, config.port, ssl=context, server_hostname=config.server_name or config.host
            )
            # Username, password and clean session. No subscriptions or wills.
            body = (field("MQTT") + b"\x04\xc2\x00\x00" + field(device)
                    + field(device) + field(self.identity["sessionToken"]))
            self.writer.write(packet(0x10, body))
            await self.writer.drain()
            response = await self.reader.readexactly(4)
            if response != b"\x20\x02\x00\x00":
                raise ConnectionRefusedError("MQTT CONNACK rejected")

    async def publish(self, frame, result, timeout):
        topic = f"capyiot/v1/devices/{frame['deviceId']}/sessions/{frame['sessionId']}/events"
        self.packet_id = self.packet_id % 65535 + 1
        identifier = struct.pack("!H", self.packet_id)
        body = field(topic) + identifier + json.dumps(frame, separators=(",", ":")).encode()
        wire = packet(0x32, body)
        async with asyncio.timeout(timeout):
            result["sentAt"] = timestamp()
            self.writer.write(wire)
            await self.writer.drain()
            if await self.reader.readexactly(4) != b"\x40\x02" + identifier:
                raise ConnectionError("Unexpected MQTT acknowledgment")
            result["ackedAt"] = timestamp()
            result["status"] = "ACKED"

    async def close(self):
        writer, self.writer = self.writer, None
        if writer:
            try:
                writer.write(b"\xe0\x00")
                await writer.drain()
            except (OSError, RuntimeError):
                pass
            finally:
                writer.close()
            try:
                await asyncio.wait_for(writer.wait_closed(), 2)
            except (OSError, TimeoutError):
                pass


def selected(index, every):
    return bool(every and index % every == 0)


def frames(config, identity, index, wave):
    lost = wave == 2 and selected(index, config.failure_every)
    device, session = identity["deviceId"], identity["sessionId"]
    seq = config.sequence_base + wave
    base = f"{config.run}:{device}:{session}:{seq}"
    payload = {"resourceType": "DEVICE", "resourceKey": "device"}
    if "collectorId" in identity:
        payload.update(collectorId=identity["collectorId"], serialNumber=identity["serialNumber"],
                       deviceAccess="AVAILABLE", streamStatus="UNAVAILABLE" if lost else "AVAILABLE")
        event, stream = "CAMERA_REPORT", "COLLECTION/DEVICE/device"
    else:
        payload.update(observationType="VIDEO_SIGNAL", quality="GOOD", value="LOST" if lost else "PRESENT")
        event, stream = "STATUS_OBSERVATION", "STATUS/DEVICE/device/VIDEO_SIGNAL"
    now = datetime.now(UTC)
    frame = dict(eventId=str(uuid.uuid5(uuid.NAMESPACE_OID, base)), schemaVersion=1, deviceId=device,
                 sessionId=session, sequence=seq, occurredAt=timestamp(now), eventType=event,
                 streamKey=stream, payload=payload)
    yield "normal", "APPLIED", frame
    if wave == config.rounds:
        if selected(index, config.duplicate_every):
            yield "duplicate", "DUPLICATE", frame
        if selected(index, config.stale_every):
            yield "stale", "IGNORED_STALE", dict(
                frame, sequence=seq-1, occurredAt=timestamp(now - timedelta(seconds=1)),
                eventId=str(uuid.uuid5(uuid.NAMESPACE_OID, base + ":late"))
            )


def offset(config, index, wave):
    width = config.devices if config.burst else config.burst_size
    group = (index - 1) // width
    groups = (config.devices + width - 1) // width
    return config.interval * ((wave - 1) + group / groups)


async def replay(config, identities, output):
    context = ssl.create_default_context(cafile=str(config.ca))
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    opening = asyncio.Semaphore(config.connect_workers)
    clients = [Publisher(identity) for identity in identities]
    totals = Counter()

    async def connect(client):
        try:
            async with opening:
                await client.connect(config, context)
            return None
        except (OSError, TimeoutError, EOFError) as exc:
            await client.close()
            return type(exc).__name__

    async def device(index, client, error, start, wall):
        try:
            for wave in range(1, config.rounds + 1):
                delay = offset(config, index, wave)
                reconnect = wave == 2 and selected(index, config.reconnect_every)
                await asyncio.sleep(max(0, start + delay - time.monotonic()))
                if reconnect and not error:
                    await client.close()
                    error = await connect(client)
                for kind, expected, frame in frames(config, client.identity, index, wave):
                    payload = frame["payload"]
                    result = {k: v for k, v in frame.items() if k not in ("payload", "schemaVersion")}
                    result.update(run=config.run, kind=kind, expected=expected, round=wave,
                                  value=payload.get("value", payload.get("streamStatus")),
                                  reconnect=reconnect, plannedAt=timestamp(wall + timedelta(seconds=delay)),
                                  sentAt=None, ackedAt=None, status="FAILED", error=error)
                    if not error:
                        try:
                            await client.publish(frame, result, config.timeout)
                        except (OSError, TimeoutError, EOFError) as exc:
                            error = type(exc).__name__
                            result["error"] = error
                    output.write(json.dumps(result, separators=(",", ":")) + "\n")
                    totals[result["status"]] += 1
        finally:
            await client.close()

    # Fixed schedule starts after the initial TLS/CONNECT barrier. Never drop a failed device
    # from the denominator. Preserve both unsent and timed-out sends for the downstream check.
    failures = await asyncio.gather(*(connect(c) for c in clients))
    print(json.dumps({"connected": failures.count(None), "devices": len(clients)}), flush=True)
    start = time.monotonic() + 0.5
    wall = datetime.now(UTC) + timedelta(seconds=0.5)
    await asyncio.gather(*(device(i, client, error, start, wall)
                           for i, (client, error) in enumerate(zip(clients, failures), 1)))
    return totals


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("sessions", "ca", "output"):
        cli.add_argument("--" + name, type=Path, required=True)
    cli.add_argument("--host", default="emqx")
    cli.add_argument("--server-name", help="TLS certificate name when dialing a mapped port")
    cli.add_argument("--port", type=int, default=8883)
    cli.add_argument("--run", required=True)
    cli.add_argument("--devices", type=int, required=True)
    cli.add_argument("--rounds", type=int, default=2)
    cli.add_argument("--interval", type=float, default=10)
    cli.add_argument("--timeout", type=float, default=15)
    cli.add_argument("--connect-workers", type=int, default=32)
    cli.add_argument("--sequence-base", type=int, default=0)
    cli.add_argument("--burst", action="store_true")
    cli.add_argument("--burst-size", type=int, default=1)
    for kind in ("duplicate", "stale", "reconnect", "failure"):
        cli.add_argument("--" + kind + "-every", type=int, default=0)
    cfg = cli.parse_args()
    if not (1 <= cfg.devices <= 1000 and 1 <= cfg.rounds <= 60 and 0 < cfg.interval <= 60
            and 1 <= cfg.connect_workers <= 128 and 0 < cfg.timeout <= 60 and cfg.burst_size >= 1
            and 0 <= cfg.sequence_base <= 9007199254740991 - cfg.rounds):
        cli.error("Use a bounded device count, interval, rounds, sequence, timeout and parallelism")
    if min(cfg.duplicate_every, cfg.stale_every, cfg.reconnect_every, cfg.failure_every) < 0:
        cli.error("Selection intervals must be nonnegative")
    if (cfg.stale_every or cfg.reconnect_every or cfg.failure_every) and cfg.rounds < 2:
        cli.error("Use at least two rounds for stale, reconnect or failure scenarios")
    raw = json.loads(cfg.sessions.read_text(encoding="utf-8-sig"))
    if not isinstance(raw, list) or len(raw) < cfg.devices:
        cli.error("Insufficient IPC sessions")
    identities = raw[:cfg.devices]
    for item in identities:
        if (not isinstance(item, dict)
                or any(not isinstance(item.get(k), str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", item[k])
                       for k in ("deviceId", "sessionId"))
                or not isinstance(item.get("sessionToken"), str)
                or not 1 <= len(item["sessionToken"].encode()) <= 65535
                or ("collectorId" in item) != ("serialNumber" in item)):
            cli.error("Invalid session entry")
    if len({item["deviceId"] for item in identities}) != cfg.devices:
        cli.error("Each logical device needs a distinct client ID")
    cfg.output.parent.mkdir(parents=True, exist_ok=True)
    with cfg.output.open("x", encoding="utf-8", buffering=1) as output:
        totals = asyncio.run(replay(cfg, identities, output))
    print(json.dumps(totals))
    return 1 if totals["FAILED"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
