# Copyright (c) 2026, Sean McAvoy
# GNU General Public License v3.0+ (see https://www.gnu.org/licenses/gpl-3.0.txt)
# SPDX-License-Identifier: GPL-3.0-or-later

"""Fake daemons for the unit tests: real HTTP servers on unix sockets that answer as MicroCloud, MicroCeph and MicroOVN 2026-11 do.

Each error text and each odd answer here was seen on a live MicroCloud; docs/design/facts.md has the list.
"""

from __future__ import annotations

import base64
import http.server
import json
import os
import shutil
import socketserver
import tempfile
import threading
import typing as t


class FakeError(Exception):
    """An error answer of a daemon. The live daemons send some errors with the HTTP status 200."""

    def __init__(self, code: int, text: str, http_status: int | None = None) -> None:
        super().__init__(text)
        self.code = code
        self.text = text
        self.http_status = http_status or code


class _Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True
    daemon: FakeDaemon


class _Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: t.Any) -> None:  # pylint: disable=redefined-builtin
        pass

    def address_string(self) -> str:
        return "unix"

    def _serve(self) -> None:
        daemon = self.server.daemon  # type: ignore[attr-defined]
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        body = json.loads(raw) if raw else None
        path, _sep, query = self.path.partition("?")
        daemon.requests.append((self.command, self.path, body))
        status = 200
        if daemon.raw_answer is not None:
            data = daemon.raw_answer
            status = daemon.raw_status
        else:
            try:
                metadata = daemon.route(self.command, path, query, body)
                answer = {"type": "sync", "status": "Success", "status_code": 200, "error_code": 0, "error": "", "metadata": metadata}
            except FakeError as exc:
                status = exc.http_status
                answer = {"type": "error", "status": "", "status_code": 0, "error_code": exc.code, "error": exc.text, "metadata": None}
            data = json.dumps(answer).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_PUT = do_POST = do_DELETE = _serve


def member(name: str, number: int, port: int, status: str = "ONLINE") -> dict[str, t.Any]:
    certificate = "-----BEGIN CERTIFICATE-----\nMIIB\n"
    return {"name": name, "address": f"10.0.0.{10 + number}:{port}", "role": "voter", "status": status, "certificate": certificate, "extensions": []}


class FakeDaemon:
    """The part that all three daemons share: /core/1.0 and /core/1.0/cluster."""

    port = 0
    version = "1.0"

    def __init__(self) -> None:
        # A unix socket path has at most 107 characters, so do not use the long tmp_path of pytest.
        self.dir = tempfile.mkdtemp(prefix="fm")
        self.socket = os.path.join(self.dir, "control.socket")
        self.name = "m1"
        self.ready = True
        self.members = [member(f"m{number}", number, self.port) for number in (1, 2, 3)]
        self.requests: list[tuple[str, str, t.Any]] = []
        self.errors: dict[tuple[str, str], FakeError] = {}
        self.raw_answer: bytes | None = None
        self.raw_status = 200
        self._server = _Server(self.socket, _Handler)
        self._server.daemon = self
        self._thread = threading.Thread(target=self._server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join()
        shutil.rmtree(self.dir, ignore_errors=True)

    def is_ready(self) -> bool:
        return self.ready

    def writes(self) -> list[tuple[str, str, t.Any]]:
        """Return the requests that were not a GET."""
        return [request for request in self.requests if request[0] != "GET"]

    def route(self, method: str, path: str, query: str, body: t.Any) -> t.Any:
        if (method, path) in self.errors:
            raise self.errors[(method, path)]
        if (method, path) == ("GET", "/core/1.0"):
            return {"name": self.name, "address": f"10.0.0.11:{self.port}", "version": self.version, "ready": self.is_ready(), "extensions": []}
        if not self.is_ready():
            raise FakeError(503, "Database is not yet initialized")
        if (method, path) == ("GET", "/core/1.0/cluster"):
            return self.cluster()
        return self.handle(method, path, query, body)

    def cluster(self) -> list[dict[str, t.Any]]:
        return self.members

    def handle(self, method: str, path: str, query: str, body: t.Any) -> t.Any:
        raise FakeError(404, "Not Found")


class FakeMicroCloud(FakeDaemon):
    port = 9443
    version = "3.4.1"

    def __init__(self) -> None:
        super().__init__()
        # The fake microcloud command makes this file when a preseed worked. With ready_flag set, the host is a member only then.
        self.ready_flag: str | None = None
        # The hosts that become members when the fake microcloud command makes the file join_flag.
        self.join_flag: str | None = None
        self.joiners: list[str] = []

    def is_ready(self) -> bool:
        return os.path.exists(self.ready_flag) if self.ready_flag else self.ready

    def cluster(self) -> list[dict[str, t.Any]]:
        if self.join_flag and os.path.exists(self.join_flag):
            return self.members + [member(name, 4 + number, self.port) for number, name in enumerate(self.joiners)]
        return self.members

    def status(self) -> list[dict[str, t.Any]]:
        clusters = {
            "LXD": [dict(item, address=item["address"].replace("9443", "8443")) for item in self.members],
            "MicroCeph": [dict(item, address=item["address"].replace("9443", "7443")) for item in self.members],
            "MicroOVN": [dict(item, address=item["address"].replace("9443", "6443")) for item in self.members],
            "MicroCloud": self.members,
        }
        return [
            {
                "name": item["name"],
                "address": item["address"].split(":")[0],
                "clusters": clusters,
                "osds": [{"osd": number, "path": "/dev/sdb", "location": item["name"]}],
                "ceph_services": [{"service": service, "location": item["name"]} for service in ("mon", "mgr", "mds")],
                "ovn_services": [{"service": service, "location": item["name"]} for service in ("switch", "chassis", "central")],
            }
            for number, item in enumerate(reversed(self.members), 1)
        ]

    def handle(self, method: str, path: str, query: str, body: t.Any) -> t.Any:
        if (method, path) == ("GET", "/1.0/status"):
            return self.status()
        return super().handle(method, path, query, body)


class FakeMicroCeph(FakeDaemon):
    port = 7443
    version = "ceph-version: 20.2.1-0ubuntu1; microceph-git: 2ff1e996db"

    def __init__(self) -> None:
        super().__init__()
        # Every member has a disk with the same stable path, as the VMs of the test bed do.
        self.devices = os.path.join(self.dir, "dev")
        os.makedirs(os.path.join(self.devices, "by-id"))
        self.ceph_path = self.add_device("sdb", "scsi-ceph")
        self.disks = [{"osd": number, "path": self.ceph_path, "location": f"m{number}"} for number in (1, 2, 3)]
        self.services = [{"service": name, "location": f"m{number}", "group_id": "", "info": ""} for number in (1, 2, 3) for name in ("mds", "mgr", "mon")]
        self.pools = [
            {"pool": ".mgr", "pool_id": 1, "size": 3, "min_size": 2, "crush_rule": "microceph_auto_host"},
            {"pool": "lxd_remote", "pool_id": 2, "size": 3, "min_size": 2, "crush_rule": "microceph_auto_host"},
        ]
        self.configs = [{"key": "cluster_network", "value": "10.0.0.11/24", "wait": False}, {"key": "public_network", "value": "10.0.0.11/24", "wait": False}]
        self.resources: list[dict[str, t.Any]] = [
            {
                "id": "sda",
                "device_id": "scsi-root",
                "device_path": "pci-0000:02:00.0-scsi-0:0:0:1",
                "size": 12 << 30,
                "model": "QEMU HARDDISK",
                "type": "scsi",
                "mounted": True,
                "read_only": False,
                "partitions": [{"id": "sda1", "mounted": True}],
            },
            {
                "id": "sdb",
                "device_id": "scsi-ceph",
                "device_path": "pci-0000:02:00.0-scsi-0:0:1:1",
                "size": 8 << 30,
                "model": "QEMU HARDDISK",
                "type": "scsi",
                "mounted": False,
                "read_only": False,
                "partitions": [],
            },
        ]
        self.conf = os.path.join(self.dir, "radosgw.conf")
        # The TCP ports of the host: the ones where the fake RGW listens, and the ones that other programs have.
        self.rgw_listening: set[int] = set()
        self.other_listeners: set[int] = set()
        # False: an RGW that MicroCeph enables does not listen, as the live RGW did with a port that sshd had.
        self.rgw_listens = True
        self.stuck_osds: set[int] = set()
        self.used_before: set[str] = set()

    def add_device(self, kernel_name: str, device_id: str) -> str:
        """Make a disk of this host: a file and its stable link. Return the stable path."""
        target = os.path.join(self.devices, kernel_name)
        with open(target, "w", encoding="utf-8"):
            pass
        link = os.path.join(self.devices, "by-id", device_id)
        os.symlink(target, link)
        return link

    def add_spare(self) -> tuple[str, str]:
        """Give this host a free disk. Return its kernel path and its stable path."""
        stable = self.add_device("sdc", "scsi-extra")
        self.resources.append(
            {
                "id": "sdc",
                "device_id": "scsi-extra",
                "device_path": "pci-0000:02:00.0-scsi-0:0:2:1",
                "size": 4 << 30,
                "model": "QEMU HARDDISK",
                "type": "scsi",
                "mounted": False,
                "read_only": False,
                "partitions": [],
            }
        )
        return os.path.join(self.devices, "sdc"), stable

    def quorum_status(self, down: tuple[str, ...] = ()) -> str:
        """Return the answer of "ceph quorum_status" for the mons of the service list. The mons in down do not run."""
        mons = sorted(item["location"] for item in self.services if item["service"] == "mon")
        monmap = {"mons": [{"rank": rank, "name": name} for rank, name in enumerate(mons)]}
        return json.dumps({"quorum_names": [name for name in mons if name not in down], "monmap": monmap})

    def local(self, service: str) -> bool:
        return any(item["service"] == service and item["location"] == self.name for item in self.services)

    def _add_disk(self, path: str, wipe: bool) -> dict[str, str]:
        real = os.path.realpath(path)
        stable = [os.path.join(self.devices, "by-id", link) for link in sorted(os.listdir(os.path.join(self.devices, "by-id")))]
        stable = [link for link in stable if os.path.realpath(link) == real]
        if not os.path.exists(path) or not stable:
            return {"path": path, "report": "Failure", "error": f"failed to set stable disk path: invalid disk path: {path}"}
        if any(disk["path"] == stable[0] and disk["location"] == self.name for disk in self.disks):
            return {"path": path, "report": "Failure", "error": 'failed to record disk: This "disks" entry already exists'}
        if stable[0] in self.used_before and not wipe:
            return {"path": path, "report": "Failure", "error": f"data device {stable[0]} is not pristine (contains data) - use --wipe to override"}
        self.disks.append({"osd": max(disk["osd"] for disk in self.disks) + 1, "path": stable[0], "location": self.name})
        return {"path": path, "report": "Success", "error": ""}

    def _enable(self, body: t.Any) -> None:
        if body is None:
            raise FakeError(500, "EOF")
        service = body.get("name") or ""
        if service not in ("mon", "mgr", "mds", "rgw"):
            raise FakeError(500, f"{service} enablement is not supported")
        if not body.get("bool"):
            # MicroCeph 20.2.1: without the wait flag the daemon answers success at once, the work fails in the background, and nothing changes.
            return
        if self.local(service):
            raise FakeError(500, f"host failed hospitality check for {service} enablement: {service} service already active on host", http_status=200)
        if service == "rgw":
            options = json.loads(body["payload"])
            words = [f"port={options['Port']}"] if options.get("Port") else []
            wanted = {options["Port"]} | ({options["SSLPort"]} if options.get("SSLCertificate") else set())
            # MicroCeph 20.2.1 answers success also when RGW cannot bind a port.
            self.rgw_listening = wanted if self.rgw_listens and not wanted & self.other_listeners else set()
            if options.get("SSLCertificate"):
                with open(os.path.join(self.dir, "server.crt"), "wb") as handle:
                    handle.write(base64.b64decode(options["SSLCertificate"]))
                words += [f"ssl_port={options['SSLPort']}", f"ssl_certificate={self.dir}/server.crt", f"ssl_private_key={self.dir}/server.key"]
            with open(self.conf, "w", encoding="utf-8") as handle:
                handle.write("# Generated by MicroCeph, DO NOT EDIT.\n[global]\nmon host = 10.0.0.11\n\n[client.radosgw.gateway]\nrgw init timeout = 1200\n")
                handle.write(f"rgw frontends = beast {' '.join(words)}\n")
        self.services.append({"service": service, "location": self.name, "group_id": "", "info": ""})

    def _disable(self, service: str) -> None:
        if not self.local(service):
            raise FakeError(404, f'failed to remove service from db "{service}": Service not found')
        self.services = [item for item in self.services if not (item["service"] == service and item["location"] == self.name)]
        if service == "rgw":
            os.unlink(self.conf)
            self.rgw_listening = set()

    def _remove_disk(self, number: str, body: t.Any) -> None:
        if body is None:
            raise FakeError(400, "EOF")
        # The daemon takes the OSD from the URL, not from the body.
        osd = int(number)
        if not any(disk["osd"] == osd for disk in self.disks):
            raise FakeError(404, f"osd.{osd} not found")
        # MicroCeph 20.2.1, seen on a live bed: the question for the downgrade comes first and bypass_safety does not answer it.
        hosts_left = {disk["location"] for disk in self.disks if disk["osd"] != osd}
        if len(hosts_left) < 3 <= len({disk["location"] for disk in self.disks}) and not body.get("confirm_downgrade"):
            flag = "Please confirm by setting the '--confirm-failure-domain-downgrade' flag to true."
            level = "removing osd.{0} would require a downgrade of the automatic crush rule from 'host' to 'osd' level."
            raise FakeError(400, f"{level.format(osd)} Likely this will result in additional data movement. {flag}")
        if len(self.disks) <= 3 and not body.get("bypass_safety"):
            raise FakeError(400, f"cannot remove osd.{osd} we need at least 3 OSDs, have {len(self.disks)}")
        if osd in self.stuck_osds and not body.get("bypass_safety"):
            # The text of a removal that the live daemon gave up.
            command = f"ceph osd purge osd.{osd} --yes-i-really-mean-it"
            raise FakeError(500, f"failed to purge osd.{osd}: Failed to run: {command}: exit status 16 (Error EBUSY: osd.{osd} is not `down`.)")
        self.used_before |= {disk["path"] for disk in self.disks if disk["osd"] == osd}
        self.disks = [disk for disk in self.disks if disk["osd"] != osd]

    def handle(self, method: str, path: str, query: str, body: t.Any) -> t.Any:
        if method == "GET":
            if path == "/1.0/disks":
                return self.disks
            if path == "/1.0/services":
                return self.services
            if path == "/1.0/pools":
                return self.pools
            if path == "/1.0/resources":
                return {"disks": self.resources, "total": len(self.resources)}
            if path == "/1.0/configs":
                if body is None:
                    raise FakeError(500, "EOF")
                return self.configs
        elif (method, path) == ("POST", "/1.0/disks"):
            paths = body.get("path") or []
            reports = [self._add_disk(item, bool(body.get("wipe"))) for item in ([paths] if isinstance(paths, str) else paths)]
            return {"validation_error": "", "report": reports or None}
        elif method == "DELETE" and path.startswith("/1.0/disks/"):
            return self._remove_disk(path.rsplit("/", 1)[1], body)
        elif method == "PUT" and path.startswith("/1.0/services/"):
            return self._enable(body)
        elif method == "DELETE" and path.startswith("/1.0/services/"):
            return self._disable(path.rsplit("/", 1)[1])
        return super().handle(method, path, query, body)


class FakeMicroOVN(FakeDaemon):
    port = 6443
    version = "26.03.0"

    def __init__(self) -> None:
        super().__init__()
        self.services = [{"service": service, "location": f"m{number}"} for number in (1, 3, 2) for service in ("central", "chassis", "switch")]

    def handle(self, method: str, path: str, query: str, body: t.Any) -> t.Any:
        if (method, path) == ("GET", "/1.0/services"):
            return self.services
        return super().handle(method, path, query, body)
