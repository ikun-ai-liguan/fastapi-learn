"""数据导入导出的公共工具：文件读取、CSV 模板、解析与导出。

约束：
- 允许的文件类型见 ALLOWED_IMPORT_EXT（文本类 + PDF）
- 单文件最大 MAX_IMPORT_BYTES 字节
- CSV 模板标注必填 / 选填列；解析时自动忽略表头里的中文注解
"""

from __future__ import annotations

import csv
import io
from typing import BinaryIO

# 2 MB
MAX_IMPORT_BYTES = 2 * 1024 * 1024
MAX_IMPORT_MB = MAX_IMPORT_BYTES // 1024 // 1024
# 文本类可直接解码；pdf 走 pypdf
TEXT_EXT = {".txt", ".md", ".csv", ".json"}
ALLOWED_IMPORT_EXT = TEXT_EXT | {".pdf"}
ALLOWED_IMPORT_EXT_STR = " / ".join(sorted(ALLOWED_IMPORT_EXT))

PRIORITY_ALIASES = {
    "high": "high", "normal": "normal", "low": "low",
    "高": "high", "普通": "normal", "低": "low",
    "高优先级": "high", "普通优先级": "normal", "低优先级": "low",
    "高优": "high", "低优": "low",
}
COMPLETED_TRUE = {"true", "1", "yes", "y", "是", "已完成", "完成", "done"}
COMPLETED_FALSE = {"false", "0", "no", "n", "否", "未完成", "没完成", "todo", ""}

EXPORT_COLUMNS = ["id", "title", "description", "priority", "completed", "created_at", "updated_at"]
TEMPLATE_HEADERS = [
    "title*（必填）",
    "description（选填）",
    "priority（选填 high/normal/low）",
    "completed（选填 true/false）",
]


def _ext(filename: str) -> str:
    import os
    return os.path.splitext(filename or "")[1].lower()


def _normalize_header(header: str) -> str:
    """把 'title*（必填）' / '标题' 之类归一成标准字段名；无法识别返回空串。"""
    name = (header or "").replace("\ufeff", "").strip()
    # 去掉中文 / 英文括号注解（'title*（必填）' → 'title*'）
    for sep in ("（", "("):
        idx = name.find(sep)
        if idx >= 0:
            name = name[:idx]
    # 再去掉尾部的必填星号（'title*' → 'title'）
    name = name.strip().rstrip("*").strip().lower()
    alias = {
        "title": "title", "标题": "title", "name": "title", "任务": "title", "事项": "title",
        "description": "description", "描述": "description", "备注": "description", "desc": "description",
        "priority": "priority", "优先级": "priority",
        "completed": "completed", "完成": "completed", "已完成": "completed", "状态": "completed", "done": "completed",
    }
    return alias.get(name, "")


def read_upload_text(upload: BinaryIO, filename: str) -> str:
    """读取上传文件并返回文本；类型 / 大小不合规时抛 ValueError（消息给前端展示）。"""
    ext = _ext(filename)
    if ext not in ALLOWED_IMPORT_EXT:
        raise ValueError(
            f"不支持的文件类型：{ext or '（无扩展名）'}。仅支持 {ALLOWED_IMPORT_EXT_STR}"
        )

    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = upload.read(64 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > MAX_IMPORT_BYTES:
            raise ValueError(f"文件过大，最大允许 {MAX_IMPORT_MB} MB")
        chunks.append(chunk)
    raw = b"".join(chunks)
    if not raw.strip():
        raise ValueError("文件内容为空")

    if ext == ".pdf":
        return _read_pdf_text(raw)
    return _decode_text(raw)


def _decode_text(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gbk", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _read_pdf_text(raw: bytes) -> str:
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover - 启动脚本会自动安装
        raise ValueError("解析 PDF 需要 pypdf，请先安装依赖（pip install pypdf）") from exc
    reader = PdfReader(io.BytesIO(raw))
    parts: list[str] = []
    for page in reader.pages:
        try:
            parts.append(page.extract_text() or "")
        except Exception:
            continue
    text = "\n".join(parts).strip()
    if not text:
        raise ValueError("PDF 里没有可提取的文本（可能是扫描件 / 图片）")
    return text


def template_csv() -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(TEMPLATE_HEADERS)
    writer.writerow(["买牛奶", "下班顺路买", "normal", "false"])
    writer.writerow(["明天上午交周报", "", "high", "false"])
    return buf.getvalue()


def parse_todos_csv(text: str) -> tuple[list[dict], list[dict]]:
    """解析 CSV 文本，返回 (可创建的行列表, 错误行列表)。"""
    text = (text or "").lstrip("\ufeff")
    reader = csv.reader(io.StringIO(text))
    rows = list(reader)
    # 去掉全空行
    rows = [r for r in rows if any((cell or "").replace("\ufeff", "").strip() for cell in r)]
    if not rows:
        return [], [{"row": 0, "message": "CSV 没有内容"}]

    headers = [_normalize_header(h) for h in rows[0]]
    if "title" not in headers:
        return [], [{"row": 1, "message": "缺少必填列 title（标题）"}]

    col_index = {name: i for i, name in enumerate(headers) if name}

    valid: list[dict] = []
    errors: list[dict] = []
    for row_no, row in enumerate(rows[1:], start=2):
        def cell(name: str) -> str:
            i = col_index.get(name)
            if i is None or i >= len(row):
                return ""
            return (row[i] or "").replace("\ufeff", "").strip()

        title = cell("title")[:100]
        if not title:
            errors.append({"row": row_no, "message": "title（标题）为空，已跳过"})
            continue

        priority_raw = cell("priority").lower()
        if priority_raw == "":
            priority = "normal"
        elif priority_raw in PRIORITY_ALIASES:
            priority = PRIORITY_ALIASES[priority_raw]
        else:
            errors.append({"row": row_no, "message": f"priority 取值非法：{priority_raw!r}（应为 high/normal/low）"})
            continue

        completed_raw = cell("completed").lower()
        if completed_raw in COMPLETED_TRUE:
            completed = True
        elif completed_raw in COMPLETED_FALSE:
            completed = False
        else:
            errors.append({"row": row_no, "message": f"completed 取值非法：{completed_raw!r}（应为 true/false）"})
            continue

        description = cell("description")[:2000] or None
        valid.append(
            {"title": title, "description": description, "priority": priority, "completed": completed}
        )
    return valid, errors


def todos_to_csv(todos) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(EXPORT_COLUMNS)
    for todo in todos:
        writer.writerow(
            [
                todo.id,
                todo.title,
                todo.description or "",
                todo.priority,
                "true" if todo.completed else "false",
                todo.created_at.isoformat(sep=" ") if todo.created_at else "",
                todo.updated_at.isoformat(sep=" ") if todo.updated_at else "",
            ]
        )
    return buf.getvalue()
