"""内贸订单 — 参考图存储（私有目录 + 鉴权访问，模式照 app/training/file_service.py）

存储根：Settings.DOMESTIC_STORAGE_ROOT。存库一律相对路径；
读图走鉴权端点返回 FileResponse，不挂静态目录。
只收图片：明细的图文四区就是给车间看参考图的，别的类型没有意义。
"""

from dataclasses import dataclass
import hashlib
from io import BytesIO
from pathlib import Path
import uuid

from fastapi import HTTPException
from fastapi.responses import FileResponse
from PIL import Image

from app.core.config import get_settings
from app.core.storage import files as cloud_files
from app.core.storage.cos import ObjectMissing

# 后缀 → (大小上限 MB, 允许的 MIME)
UPLOAD_LIMITS: dict[str, tuple[int, set[str]]] = {
    ".jpg": (20, {"image/jpeg"}),
    ".jpeg": (20, {"image/jpeg"}),
    ".png": (20, {"image/png"}),
    ".webp": (20, {"image/webp"}),
}

# 充值凭证（银行流水/转账截图）：图片之外放行 PDF 流水单
VOUCHER_LIMITS: dict[str, tuple[int, set[str]]] = {
    **UPLOAD_LIMITS,
    ".pdf": (20, {"application/pdf"}),
}
_ADJUSTMENT_VOUCHER_DIRECTORY = "adjustment-vouchers"
_ADJUSTMENT_IMAGE_TYPES = {"JPEG": (".jpg", "image/jpeg"), "PNG": (".png", "image/png"), "WEBP": (".webp", "image/webp")}
_ADJUSTMENT_MIME_BY_SUFFIX = {extension: next(iter(types)) for extension, (_, types) in UPLOAD_LIMITS.items()}
ADJUSTMENT_VOUCHER_MAX_BYTES = 20 * 1024 * 1024


class FileValidationError(ValueError):
    pass


def storage_root() -> Path:
    return Path(get_settings().DOMESTIC_STORAGE_ROOT)


def _validate(filename: str, mime_type: str, file_size: int,
              limits: dict[str, tuple[int, set[str]]], kind: str) -> str:
    ext = Path(filename or "").suffix.lower()
    if ext not in limits:
        raise FileValidationError(f"只支持{kind}:{' '.join(sorted(limits))}")
    max_mb, mimes = limits[ext]
    if file_size > max_mb * 1024 * 1024:
        raise FileValidationError(f"文件不能超过 {max_mb}MB")
    if mimes and mime_type and mime_type not in mimes:
        raise FileValidationError(f"文件内容类型 {mime_type} 与后缀 {ext} 不匹配")
    return ext


def validate_upload(filename: str, mime_type: str, file_size: int) -> str:
    return _validate(filename, mime_type, file_size, UPLOAD_LIMITS, "图片")


def validate_voucher_upload(filename: str, mime_type: str, file_size: int) -> str:
    return _validate(filename, mime_type, file_size, VOUCHER_LIMITS, "图片或 PDF")


def store_bytes(original_filename: str, content: bytes, *, directory: str = "", content_type: str | None = None) -> str:
    """落盘，uuid 命名 + 前两位散列子目录，返回相对路径。"""
    ext = Path(original_filename or "").suffix.lower()
    name = f"{uuid.uuid4().hex}{ext}"
    rel = Path(directory) / name[:2] / name
    metadata = {"content_type": content_type} if content_type else {}
    if cloud_files.put_bytes('domestic', rel.as_posix(), content, **metadata):
        return rel.as_posix()
    abs_path = storage_root() / rel
    abs_path.parent.mkdir(parents=True, exist_ok=True)
    abs_path.write_bytes(content)
    return rel.as_posix()


def resolve_path(rel_path: str, *, adjustment_voucher: bool = False) -> Path:
    """相对路径 → 绝对路径，挡住 ../ 穿越。

    用 is_relative_to 而非字符串前缀比较（与 training/aftersales 同一写法）：
    前缀比较放得过同级同前缀目录，如 ../domestic-backup/x 也 startswith 得上。
    """
    root = storage_root().resolve()
    target = (root / (rel_path or "")).resolve()
    if not target.is_relative_to(root):
        raise FileValidationError("非法的图片路径")
    if target.is_relative_to(root / _ADJUSTMENT_VOUCHER_DIRECTORY) != adjustment_voucher:
        raise FileValidationError("非法的图片路径")
    return cloud_files.read_path('domestic', rel_path, root)


@dataclass(frozen=True)
class AdjustmentVoucher:
    extension: str
    content_type: str
    sha256: str


def prepare_adjustment_voucher(content: bytes) -> AdjustmentVoucher:
    if not content:
        raise FileValidationError("凭证图片不能为空")
    if len(content) > ADJUSTMENT_VOUCHER_MAX_BYTES:
        raise FileValidationError("凭证图片不能超过 20MB")
    try:
        with Image.open(BytesIO(content)) as image:
            image_format = image.format
            if image_format not in _ADJUSTMENT_IMAGE_TYPES or image.width * image.height > 40_000_000:
                raise FileValidationError("仅支持 JPG、PNG、WebP 图片，且不能超过 4000 万像素")
            image.verify()
        with Image.open(BytesIO(content)) as image:
            image.load()
    except FileValidationError:
        raise
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as exc:
        raise FileValidationError("凭证图片损坏或格式不支持") from exc
    extension, content_type = _ADJUSTMENT_IMAGE_TYPES[image_format]
    return AdjustmentVoucher(extension, content_type, hashlib.sha256(content).hexdigest())


def store_adjustment_voucher(voucher: AdjustmentVoucher, content: bytes) -> str:
    return store_bytes(f"image{voucher.extension}", content, directory=_ADJUSTMENT_VOUCHER_DIRECTORY,
                       content_type=voucher.content_type)


def delete_adjustment_voucher(path: str) -> None:
    cloud_files.delete("domestic", path, storage_root())


def adjustment_voucher_response(vouchers: list[dict[str, str]] | None, index: int) -> FileResponse:
    if not vouchers or not 0 <= index < len(vouchers):
        raise HTTPException(404, "凭证图片不存在")
    voucher = vouchers[index]
    try:
        path = resolve_path(voucher["path"], adjustment_voucher=True)
    except (ObjectMissing, FileValidationError) as exc:
        raise HTTPException(404, "凭证图片不存在") from exc
    if not path.is_file():
        raise HTTPException(404, "凭证图片不存在")
    media_type = voucher.get("content_type") or _ADJUSTMENT_MIME_BY_SUFFIX.get(path.suffix.lower())
    if not media_type:
        raise HTTPException(404, "凭证图片不存在")
    return FileResponse(path, media_type=media_type,
                        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})
