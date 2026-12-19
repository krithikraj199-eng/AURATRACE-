"""Isolated ephemeral Anvil RPC node helper for regression tests.

Prevents any regression test from sending transactions, mining blocks,
advancing nonces, or mutating deployment snapshots on the persisted primary
127.0.0.1:8545 development node.
"""

from __future__ import annotations

import os
from pathlib import Path
import socket
import subprocess
import time

import requests
from web3 import Web3

ANVIL_EXE = Path.home() / ".foundry" / "bin" / "anvil.exe"


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def make_w3_for_rpc(rpc_url: str, *, timeout: int = 10) -> Web3:
    session = requests.Session()
    session.headers.update({"Connection": "close"})
    return Web3(Web3.HTTPProvider(rpc_url, session=session, request_kwargs={"timeout": timeout}))


class EphemeralAnvilNode:
    """Ephemeral in-memory Foundry Anvil RPC node on a free localhost port (zero --state persistence)."""

    def __init__(self, *, chain_id: int = 31337) -> None:
        if not ANVIL_EXE.is_file():
            raise RuntimeError(f"Foundry anvil.exe not found at {ANVIL_EXE}.")
        self.chain_id = chain_id
        self.port = _pick_free_port()
        self.rpc_url = f"http://127.0.0.1:{self.port}"
        self._proc: subprocess.Popen | None = None
        self.w3: Web3 | None = None

    def start(self) -> "EphemeralAnvilNode":
        cmd = [
            str(ANVIL_EXE),
            "--host",
            "127.0.0.1",
            "--port",
            str(self.port),
            "--chain-id",
            str(self.chain_id),
            "--silent",
        ]
        creationflags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
        self._proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creationflags,
        )
        deadline = time.time() + 15.0
        while time.time() < deadline:
            try:
                w3 = make_w3_for_rpc(self.rpc_url)
                if w3.is_connected() and int(w3.eth.chain_id) == self.chain_id:
                    self.w3 = w3
                    return self
            except Exception:
                pass
            if self._proc.poll() is not None:
                raise RuntimeError(f"Ephemeral Anvil on port {self.port} exited prematurely ({self._proc.returncode}).")
            time.sleep(0.2)
        self.stop()
        raise RuntimeError(f"Ephemeral Anvil failed to start on {self.rpc_url}.")

    def stop(self) -> None:
        if self._proc is None:
            return
        try:
            if self._proc.poll() is None:
                self._proc.terminate()
                try:
                    self._proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self._proc.kill()
                    self._proc.wait(timeout=5)
        finally:
            self._proc = None
