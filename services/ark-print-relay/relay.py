"""Relay one Ark assistant PDF queue to an independent print center."""
import argparse
import base64
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import ssl
import sys
import tempfile
import time
from urllib.parse import urlsplit


class Problem(Exception):
    """Only messages explicitly safe to display to the operator."""


class ApiError(Problem):
    def __init__(self, action, status):
        self.status = status
        super().__init__(f"{action} 返回 HTTP {status}，请检查地址、密钥及任务状态。")


def origin_url(value):
    parsed = urlsplit(value)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.path not in ("", "/")
            or parsed.query or parsed.fragment or parsed.username is not None
            or parsed.port == 0 or not re.fullmatch(r"https://[a-zA-Z0-9.-]+(:[0-9]+)?/?", value)):
        raise Problem("请配置独立的 HTTPS 站点根地址，不带账号、路径和参数。")
    return "https://" + parsed.hostname + (f":{parsed.port}" if parsed.port not in (443, None) else "")


class Endpoint:
    def __init__(self, origin, key, ca=None):
        self.origin = origin_url(origin)
        self.key = key
        if ca is None:
            self.context = ssl.create_default_context()
        else:
            # Trust the private test CA on this connection only (PEM or binary DER).
            self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            data = ca.read_bytes()
            self.context.load_verify_locations(cadata=data.decode("ascii") if b"-----BEGIN" in data else data)

    def verify_station(self):
        # No credentials until the TLS-verified server identifies itself as the warehouse test station.
        url = urlsplit(self.origin)
        conn = http.client.HTTPSConnection(url.hostname, url.port, timeout=8, context=self.context)
        try:
            conn.request("GET", "/test-health")
            with conn.getresponse() as response:
                info = json.loads(response.read(4096)) if response.status == 200 else None
            if not isinstance(info, dict) or info.get("environment") != "warehouse-test":
                raise Problem("未识别到仓库测试站，已停止连接。")
        except (OSError, http.client.HTTPException, ValueError, RecursionError):
            raise Problem("无法确认仓库测试站，请检查地址和测试证书。") from None
        finally:
            conn.close()

    def post(self, action, payload):
        url = urlsplit(self.origin)
        conn = http.client.HTTPSConnection(url.hostname, url.port, timeout=12, context=self.context)
        limit = 13 * 1024 * 1024 if action == "claim" else 65536
        try:
            conn.request("POST", "/api/print-assistant/" + action,
                         json.dumps(payload, separators=(",", ":")).encode(),
                         {"Authorization": "Bearer " + self.key, "Content-Type": "application/json"})
            with conn.getresponse() as response:
                # HTTPSConnection does not follow redirects. Never consume an error body.
                if response.status != 200:
                    raise ApiError(action, response.status)
                raw = response.read(limit + 1)
                if len(raw) > limit:
                    raise Problem(f"{action} 响应过大，请核对服务版本和文件大小。")
                reply = json.loads(raw)
                if not isinstance(reply, dict) or reply.get("code") != 200 or not isinstance(reply.get("data"), dict):
                    raise Problem(f"{action} 响应格式不匹配。")
                return reply["data"]
        except (OSError, http.client.HTTPException, ValueError, RecursionError):
            raise Problem(f"{action} 未收到有效响应，请检查网络、证书和服务版本。") from None
        finally:
            conn.close()


def fingerprint(*parts):
    return hashlib.sha256(json.dumps(parts, separators=(",", ":")).encode()).hexdigest()[:32]


def valid_id(value):
    return type(value) is int and 0 < value < 2**63


def save_state(path, record):
    # The directory belongs to one Mac user and the file contains a live receipt.
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as output:
        temp = Path(output.name)
        try:
            json.dump(record, output)
            output.flush()
            os.fsync(output.fileno())
        except BaseException:
            output.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        os.replace(temp, path)
        if os.name == "posix":
            directory = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
    finally:
        temp.unlink(missing_ok=True)


def pdf_digest(value):
    if not isinstance(value, str):
        return None
    try:
        raw = base64.b64decode(value, validate=True)
    except ValueError:
        return None
    if raw.startswith(b"%PDF-") and len(raw) <= 8 * 1024 * 1024:
        return hashlib.sha256(raw).hexdigest()
    return None


class Relay:
    def __init__(self, source, target, state_path, source_instance, source_channel, target_channel):
        if source.origin == target.origin:
            raise Problem("源站和打印中心不能相同。")
        for code in (source_channel, target_channel):
            if not re.fullmatch("[A-Z][A-Z0-9_-]{0,7}", code) or code in ("SERVER", "DHL", "FEDEX"):
                raise Problem("请使用独立的自定义测试渠道。")
        if not re.fullmatch("[a-zA-Z0-9_-]{1,64}", source_instance):
            raise Problem("请指定固定的源站实例名。")
        self.source, self.target, self.path = source, target, Path(state_path)
        self.instance, self.channel = source_instance, target_channel
        self.binding = fingerprint(source_instance, source.origin, source_channel, target.origin, target_channel)
        self.device = dict(role=source_channel, device_id=self.binding, device_name="Mac Ark Relay",
                           printer="Ark Center " + target_channel, paused=False, error="", version="1.0.0")
        self.next_beat = 0

    def preflight(self):
        self.source.verify_station()
        rows = self.source.post("channels", {}).get("channels")
        if (not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict)
                or rows[0].get("code") != self.device["role"] or rows[0].get("builtin") is not False):
            raise Problem("源站密钥未绑定到指定的单个测试渠道，请检查 channels 响应。")
        status = self.target.post("source", {})
        if status.get("channel") != self.channel:
            raise Problem("提交密钥对应的打印中心渠道不符。")
        if rows[0].get("paused") is not False:
            raise Problem("源站渠道暂停或未返回暂停状态。")
        if status.get("paused") is not False or status.get("ready") is not True:
            raise Problem("打印中心渠道暂停或打印机未就绪，暂不领取。")

    def tick(self):
        if self.path.exists():
            record = json.loads(self.path.read_text(encoding="utf-8"))
            if record["binding"] != self.binding:
                raise Problem("有未处理的回执，请恢复原来的站点和渠道配置。")
            if record.get("review"):
                raise Problem(f"任务 #{record['id']} 需人工核对。{record['review']}")
            if "sent" in record:
                return self.finish(record)
            try:
                result = self.target.post("result", {"reference": record["reference"], "sha256": record["sha256"]})
                return self.observe(record, result)
            except Problem as exc:
                if "sent" in record:
                    raise
                if isinstance(exc, ApiError) and exc.status == 409:
                    return self.decide(record, False, "打印中心编号与文件不一致，请核对源站实例和任务。", review=True)
                if 0 <= time.time() - record["started"] < 570:
                    raise
                return self.unconfirmed(record)

        self.preflight()
        if time.monotonic() >= self.next_beat:
            self.source.post("heartbeat", self.device)
            self.next_beat = time.monotonic() + 20
        started, clock = time.time(), time.monotonic()
        try:
            response = self.source.post("claim", self.device)
        except Problem:
            reason = "源站领取结果未知，请核实源站记录，未转发。"
            save_state(self.path, dict(binding=self.binding, id=0, review=reason))
            raise Problem(reason) from None
        if "job" not in response:
            reason = "源站未提供标准 job 字段，请检查 PDF 领取协议。"
            save_state(self.path, dict(binding=self.binding, id=0, review=reason))
            raise Problem(reason)
        job = response["job"]
        if job is None:
            return "idle"
        if (not isinstance(job, dict) or not valid_id(job.get("id")) or
                not isinstance(job.get("receipt"), str) or not re.fullmatch("[0-9a-f]{64}", job["receipt"])):
            save_state(self.path, dict(binding=self.binding, id=0, review="源站任务编号或回执无效，未转发。"))
            raise Problem("源站任务编号或回执无效，停止领取并保留现场。")
        ref = fingerprint(self.instance, self.device["role"], job["id"])
        record = dict(binding=self.binding, id=job["id"], receipt=job["receipt"], reference=ref, started=started)
        record["sha256"] = pdf_digest(job.get("pdf"))
        if not record["sha256"]:
            return self.decide(record, False, "源站缺少有效 PDF 或超过 8 MiB，未转发。", review=True)
        # After this commit, even a crash just before submit may only lead to result queries.
        save_state(self.path, record)
        if not (0 <= time.monotonic() - clock < 30 and 0 <= time.time() - started < 30):
            return self.decide(record, False, "源站领取耗时过长，未转发。", review=True)
        try:
            result = self.target.post("submit", {"reference": ref, "pdf": job["pdf"]})
        except ApiError as exc:
            if exc.status not in (400, 401, 403, 404, 405, 409, 413, 415, 422, 429):
                raise
            # A 409 may refer to an older, different PDF. Its result cannot confirm this claim.
            return self.decide(record, False, f"打印中心拒收（HTTP {exc.status}），请核对编号、配置和文件。", review=True)
        return self.observe(record, result)

    def observe(self, record, result):
        status, center_id = result.get("status"), result.get("id")
        if (not valid_id(center_id) or center_id != record.get("center_id", center_id)
                or result.get("reference") != record["reference"] or result.get("channel") != self.channel
                or status not in ("pending", "printing", "sent", "failed", "cancelled")):
            raise Problem("中心回执不匹配，保留源站回执，仅查询原任务。")
        if "center_id" not in record:
            record["center_id"] = center_id
            save_state(self.path, record)
        if status in ("pending", "printing"):
            if not 0 <= time.time() - record["started"] < 570:
                return self.unconfirmed(record)
            return status
        return self.decide(record, status == "sent", {
            "sent": "", "failed": "打印中心报告失败，请先核对出纸情况。", "cancelled": "打印中心任务已取消。",
        }[status])

    def unconfirmed(self, record):
        return self.decide(record, False, "中心结果未确认，请核实实际出纸情况。", review=True)

    def decide(self, record, sent, message, review=False):
        record.update(sent=sent, message=message, hold=review)
        save_state(self.path, record)
        return self.finish(record)

    def finish(self, record):
        self.source.verify_station()
        try:
            self.source.post("finish", dict(self.device, id=record["id"], receipt=record["receipt"],
                                            sent=record["sent"], message=record["message"]))
        except ApiError as exc:
            if exc.status != 409:
                raise
            record["review"] = "源站回执冲突或已过期，请核对两端记录和实际出纸。"
            save_state(self.path, record)
            raise Problem(record["review"]) from None
        if record["hold"]:
            record["review"] = record["message"]
            save_state(self.path, record)
            raise Problem(record["review"])
        # Keep the two task identifiers together, without saving the original PDF or receipt.
        audit = dict(instance=self.instance, source_channel=self.device["role"], source_id=record["id"],
                     channel=self.channel, center_id=record["center_id"], reference=record["reference"],
                     sent=record["sent"])
        with (self.path.parent / "history.jsonl").open("a", encoding="utf-8") as history:
            history.write(json.dumps(audit) + "\n")
            history.flush()
            os.fsync(history.fileno())
        self.path.unlink()
        return "sent" if record["sent"] else "failed"


def private_file(path):
    info = path.stat()
    if os.name == "posix" and (info.st_uid != os.getuid() or info.st_mode & 0o077):
        raise Problem("配置目录、配置和密钥必须归当前用户独占，请核对权限。")
    return path


def configure(path):
    directory = private_file(path.parent)
    cfg = json.loads(private_file(path).read_text(encoding="utf-8"))
    keys = [private_file(directory / cfg[field]).read_text(encoding="utf-8-sig").strip()
            for field in ("source_key_file", "target_key_file")]
    if (not re.fullmatch("[!-~]{32,256}", keys[0]) or keys[0].startswith("src_") or
            not re.fullmatch("src_[0-9a-f]{64}", keys[1])):
        raise Problem("请分别提供源站渠道密钥和打印中心提交密钥，不能共用。")
    source = Endpoint(cfg["source_origin"], keys[0], directory / cfg["source_ca_file"])
    target = Endpoint(cfg.get("target_origin", "https://lan.leshine.cloud"), keys[1])
    return Relay(source, target, directory / "pending.json", cfg["source_instance"],
                 cfg["source_channel"], cfg["target_channel"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("check", "run"))
    parser.add_argument("--config", type=Path, default=Path.home() / ".ark-print-relay" / "config.json")
    args = parser.parse_args()
    try:
        relay = configure(args.config.resolve())
        if args.mode == "check":
            relay.preflight()
            print(f"只读检查通过，源站 {relay.device['role']}，打印中心 {relay.channel} 已就绪。")
            if relay.path.exists():
                raise Problem("仍有本地待处理记录，运行时将优先恢复。")
            return 0
        import fcntl  # macOS process lock, released automatically even after a crash
        with (relay.path.parent / "relay.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise Problem("该配置目录已有转发进程。") from None
            while True:
                try:
                    state = relay.tick()
                    if state in ("sent", "failed"):
                        print("源站回执已确认，" + ("中心已发送。" if state == "sent" else "中心失败或取消。"), flush=True)
                    time.sleep(4)
                except Problem as exc:
                    print(str(exc), file=sys.stderr, flush=True)
                    if relay.path.exists() and json.loads(relay.path.read_text(encoding="utf-8")).get("review"):
                        return 1
                    time.sleep(10)
    except KeyboardInterrupt:
        return 0
    except Problem as exc:
        print(str(exc), file=sys.stderr)
    except Exception as exc:
        print(f"请检查本地配置、文件和运行环境（{type(exc).__name__}）。", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
