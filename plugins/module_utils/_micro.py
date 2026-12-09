# Copyright (c) 2026, Sean McAvoy
# GNU General Public License v3.0+ (see https://www.gnu.org/licenses/gpl-3.0.txt)
# SPDX-License-Identifier: GPL-3.0-or-later

"""A small JSON client for the control socket of MicroCloud, MicroCeph and MicroOVN. Private to the collection."""

from __future__ import annotations

import http.client
import json
import os
import socket
import typing as t

SOCKETS = {
    "microcloud": "/var/snap/microcloud/common/state/control.socket",
    "microceph": "/var/snap/microceph/common/state/control.socket",
    "microovn": "/var/snap/microovn/common/state/control.socket",
}


class MicroError(Exception):
    """An error answer of a daemon, or a socket that does not answer."""

    def __init__(self, message: str, code: int = 0) -> None:
        super().__init__(message)
        self.code = code


class _UnixConnection(http.client.HTTPConnection):
    def __init__(self, path: str, timeout: float) -> None:
        super().__init__("localhost", timeout=timeout)
        self._path = path

    def connect(self) -> None:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(self.timeout)
        sock.connect(self._path)
        self.sock = sock


class MicroClient:
    """Talk to one daemon over its control socket."""

    def __init__(self, service: str, socket_path: str | None = None, timeout: float = 60) -> None:
        if service not in SOCKETS:
            raise MicroError(f"unknown service {service!r}")
        self.service = service
        self.path = socket_path or SOCKETS[service]
        self.timeout = timeout

    def installed(self) -> bool:
        """Return whether the socket of the daemon exists."""
        return os.path.exists(self.path)

    def request(self, method: str, path: str, body: t.Any = None, timeout: float | None = None) -> t.Any:
        """Send one request and return the metadata of the answer. The client never sends a request twice."""
        if not self.installed():
            raise MicroError(f"{self.service} has no control socket at {self.path}. Is the snap installed?", 0)
        conn = _UnixConnection(self.path, timeout or self.timeout)
        try:
            data = None if body is None else json.dumps(body).encode()
            headers = {"Content-Type": "application/json"} if data is not None else {}
            conn.request(method, path, body=data, headers=headers)
            response = conn.getresponse()
            status = response.status
            raw = response.read()
        except (OSError, http.client.HTTPException) as exc:
            raise MicroError(f"{self.service} does not answer on {self.path}: {method} {path}: {exc or type(exc).__name__}", 0) from exc
        finally:
            conn.close()
        # An HTTP status of 400 or more is an error, also when the body is empty or has no error text.
        failed = status >= 400
        try:
            answer = json.loads(raw or b"{}")
        except ValueError as exc:
            if failed:
                raise MicroError(f"{self.service}: {method} {path}: HTTP status {status}, and the answer is not JSON", status) from exc
            raise MicroError(f"{self.service} sent an answer that is not JSON for {method} {path}") from exc
        if not isinstance(answer, dict):
            if failed:
                raise MicroError(f"{self.service}: {method} {path}: HTTP status {status}, and the answer is not a JSON object", status)
            raise MicroError(f"{self.service} sent an answer that is not a JSON object for {method} {path}")
        # A daemon can send an error with the HTTP status 200, so an error in the body counts with each status.
        if answer.get("type") == "error" or answer.get("error_code"):
            raise MicroError(f"{self.service}: {method} {path}: {answer.get('error')}", int(answer.get("error_code") or (status if failed else 0)))
        if failed:
            raise MicroError(f"{self.service}: {method} {path}: HTTP status {status}, and the answer has no error text", status)
        return answer.get("metadata")

    def get(self, path: str, body: t.Any = None) -> t.Any:
        return self.request("GET", path, body)

    def put(self, path: str, body: t.Any = None, timeout: float | None = None) -> t.Any:
        return self.request("PUT", path, body, timeout)

    def post(self, path: str, body: t.Any = None, timeout: float | None = None) -> t.Any:
        return self.request("POST", path, body, timeout)

    def delete(self, path: str, body: t.Any = None, timeout: float | None = None) -> t.Any:
        return self.request("DELETE", path, body, timeout)

    def core(self) -> dict[str, t.Any]:
        """Return the name, the version and the ready flag of the daemon."""
        return self.get("/core/1.0") or {}

    def initialized(self) -> bool:
        """Return whether this host is in a cluster of the daemon."""
        return bool(self.core().get("ready"))

    def members(self) -> list[dict[str, t.Any]]:
        """Return the cluster members of the daemon, without their certificates."""
        return [strip_member(item) for item in self.get("/core/1.0/cluster") or []]


def strip_member(member: dict[str, t.Any]) -> dict[str, t.Any]:
    """Keep the fields of a cluster member that a task can use."""
    return {key: member.get(key) for key in ("name", "address", "role", "status")}


def read_state(client: MicroClient) -> dict[str, t.Any]:
    """Return the first values of every module result: installed, initialized, and the name and version when the daemon answers."""
    state: dict[str, t.Any] = {"installed": client.installed(), "initialized": False}
    if state["installed"]:
        core = client.core()
        state.update(name=core.get("name"), version=core.get("version"), initialized=bool(core.get("ready")))
    return state
