"""Minimal MySQL wire peer for real PyMySQL blocking-I/O tests, not a SQL DB."""
import socket
import struct
from threading import Event, Thread

from pymysql.constants import CLIENT, FIELD_TYPE


def packet(payload, sequence):
    return struct.pack('<I', len(payload))[:3] + bytes([sequence]) + payload


def encoded(value):
    value = str(value).encode()
    assert len(value) < 251
    return bytes([len(value)]) + value


class MySQLPeer:
    def __init__(self, stage):
        self.stage = stage
        self.entered, self.stop = Event(), Event()
        self.faulted = False
        self.connections, self.commands, self.errors = [], [], []
        self.workers = []
        self.listener = socket.socket()
        self.listener.bind(('127.0.0.1', 0))
        self.address = self.listener.getsockname()
        self.listener.listen()
        self.listener.settimeout(0.1)
        self.thread = Thread(target=self._accept, daemon=True)

    def __enter__(self):
        if hasattr(socket, '_receipt_test_endpoints'):
            socket._receipt_test_endpoints.add(self.address)
        self.thread.start()
        return self

    def __exit__(self, *args):
        self.stop.set()
        self.thread.join(3)
        self.listener.close()
        for worker in self.workers:
            worker.join(3)
            assert not worker.is_alive()
        if hasattr(socket, '_receipt_test_endpoints'):
            socket._receipt_test_endpoints.discard(self.address)
        assert not self.errors, self.errors

    def _accept(self):
        while not self.stop.is_set():
            try:
                conn, _ = self.listener.accept()
            except socket.timeout:
                continue
            identity = len(self.connections) + 1
            self.connections.append(identity)
            worker = Thread(target=self._serve, args=(conn, identity), daemon=True)
            self.workers.append(worker)
            worker.start()

    def _stall(self, stage):
        if self.stage != stage or self.faulted:
            return False
        self.faulted = True
        self.entered.set()
        # Never release a stuck client operation: its own socket must time out.
        self.stop.wait(8)
        return True

    @staticmethod
    def _read(conn, size):
        data = b''
        while len(data) < size:
            part = conn.recv(size - len(data))
            if not part:
                raise EOFError
            data += part
        return data

    def _receive(self, conn):
        header = self._read(conn, 4)
        return self._read(conn, int.from_bytes(header[:3], 'little'))

    def _result(self, conn, value, partial=False):
        field = b''.join(encoded(x) for x in ['def', '', '', '', 'value', ''])
        field += b'\x0c' + struct.pack('<HIBHB', 33, 200, FIELD_TYPE.VAR_STRING, 0, 0) + b'\x00\x00'
        eof = b'\xfe\x00\x00\x02\x00'
        conn.sendall(packet(b'\x01', 1) + packet(field, 2) + packet(eof, 3))
        if partial:
            conn.sendall(struct.pack('<I', 100)[:3] + b'\x04\x05')
            self._stall('row')
            return
        conn.sendall(packet(encoded(value), 4) + packet(eof, 5))

    def _serve(self, conn, identity):
        try:
            with conn:
                conn.settimeout(3)
                if self._stall('handshake'):
                    return
                caps = (CLIENT.PROTOCOL_41 | CLIENT.SECURE_CONNECTION | CLIENT.PLUGIN_AUTH
                        | CLIENT.TRANSACTIONS | CLIENT.CONNECT_WITH_DB)
                handshake = (b'\x0a8.0.36-synthetic\x00' + struct.pack('<I', identity)
                             + b'12345678\x00' + struct.pack('<H', caps & 65535)
                             + b'\x21\x02\x00' + struct.pack('<H', caps >> 16)
                             + b'\x15' + b'\x00' * 10 + b'abcdefghijkl\x00mysql_native_password\x00')
                conn.sendall(packet(handshake, 0))
                self._receive(conn)
                ok = b'\x00\x00\x00\x02\x00\x00\x00'
                conn.sendall(packet(ok, 2))
                armed = False
                while not self.stop.is_set():
                    command = self._receive(conn)
                    if command[0] == 1:
                        return
                    assert command[0] == 3
                    sql = command[1:].decode()
                    self.commands.append((identity, sql[:200]))
                    upper = sql.upper()
                    if 'RECEIPT-PROBE' in upper:
                        armed = True
                        self._result(conn, '1', self.stage == 'row' and not self.faulted)
                        if self.stage == 'row' and self.faulted and self.stop.is_set():
                            return
                        if self._stall('write'):
                            return
                    elif armed and upper == 'COMMIT' and self._stall('commit'):
                        return
                    elif armed and upper == 'ROLLBACK' and self._stall('rollback'):
                        return
                    elif upper.startswith('SELECT'):
                        value = ('8.0.36' if 'VERSION()' in upper else
                                 'isolated' if 'DATABASE()' in upper else
                                 'REPEATABLE-READ' if 'ISOLATION' in upper else
                                 '' if 'SQL_MODE' in upper else '0')
                        self._result(conn, value)
                    else:
                        conn.sendall(packet(ok, 1))
        except (EOFError, ConnectionError, OSError):
            # Expected when PyMySQL force-closes a timed-out socket.
            pass
        except Exception as exc:
            self.errors.append(repr(exc))
