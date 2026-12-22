"""Opt-in handoff to a local Strata --vram-elastic server.

Set VOICE_TYPING_STRATA to the server's local IPv4:port in the daemon unit.
Only a free-memory target crosses the wire. Strata serializes resizes between
requests; null restores its startup reserve, not a hard-coded cache size.
"""
from __future__ import annotations

import errno
import http.client
import ipaddress
import json
import logging
import os
import threading
import time
from multiprocessing.connection import wait
from multiprocessing.process import BaseProcess

logger = logging.getLogger(__name__)
# A rapid re-arm must not race the previous child's late cache restoration.
_slot = threading.Lock()


def _resize(host: str, port: int, mib: int | None) -> bool:
    """Apply the target and report whether the expert cache is below capacity."""
    # Bind to the destination itself: even a LAN-facing Strata must be on this
    # machine. No DNS, redirects, environment proxies or model API credentials.
    conn = http.client.HTTPConnection(
        host, port, timeout=5.0 if mib is not None else 1.5, source_address=(host, 0)
    )
    try:
        conn.request("POST", "/v1/vram", json.dumps({"reserve_mib": mib}),
                     {"Content-Type": "application/json"})
        response = conn.getresponse()
        if response.status != 200:
            raise RuntimeError(f"Strata VRAM resize returned HTTP {response.status}")
        result = json.loads(response.read(8192))
        if not isinstance(result, dict) or result.get("status") not in ("ok", "not loaded"):
            raise RuntimeError("unexpected Strata VRAM response")
        slots, full = result.get("expert_slots"), result.get("expert_slots_full")
        free = result.get("vram_free_mib")
        logger.info(
            "Strata VRAM %s: %s MiB free, %s/%s expert slots",
            "reset" if mib is None else "requested", free, slots, full,
        )
        # Strata frees a target only down to its expert-cache floor, so it can hand back LESS
        # than was asked (2026-12-21: 1536 requested, 1209 reported). Say so; the load proceeds.
        if mib is not None and isinstance(free, int) and free < mib:
            logger.warning(
                "Strata VRAM shortfall: requested %d MiB free, Strata reports %d MiB", mib, free
            )
        return isinstance(slots, int) and isinstance(full, int) and slots < full
    finally:
        conn.close()


def _restore(host: str, port: int) -> None:
    try:
        # The process sentinel may fire just before the driver finishes freeing
        # CUDA allocations. Strata can then acknowledge a reset without growing.
        if _resize(host, port, None):
            time.sleep(0.4)
            if _resize(host, port, None):
                logger.warning("Strata expert cache still below capacity after reset")
    except Exception as exc:
        logger.warning("Strata VRAM restore not confirmed: %s", exc)
    finally:
        _slot.release()


def _on_exit(proc: BaseProcess, host: str, port: int) -> None:
    # Don't compete with stop() for join()/waitpid(). The sentinel also fires
    # on failed initialization, a segfault or SIGKILL, unlike a child finally.
    try:
        wait([proc.sentinel])
    finally:
        _restore(host, port)


def start_recorder(proc: BaseProcess, address: str) -> threading.Thread | None:
    """Borrow VRAM before CUDA initializes. A stopped Strata needs no handoff."""
    ip, _, port_text = address.rpartition(":")
    host, port = str(ipaddress.IPv4Address(ip)), int(port_text)
    mib = int(os.environ.get("VOICE_TYPING_STRATA_RESERVE_MIB", "1536"))
    if not 0 < port <= 65535 or mib <= 0:
        raise ValueError("invalid Strata port or VRAM reserve")
    if not _slot.acquire(timeout=2.0):
        raise RuntimeError("previous recorder still holds Strata VRAM")
    try:
        _resize(host, port, mib)
    except Exception as exc:
        if isinstance(exc, OSError) and exc.errno in (errno.ECONNREFUSED, errno.EADDRNOTAVAIL):
            _slot.release()
            logger.info("Local Strata offline; loading normally")
            proc.start()
            return None
        # A timed-out resize can still be queued behind an active generation.
        _restore(host, port)
        raise
    try:
        proc.start()
        watcher = threading.Thread(target=_on_exit, args=(proc, host, port),
                                   name="vt-strata-restore", daemon=True)
        watcher.start()
        return watcher
    except Exception:
        _restore(host, port)
        raise
