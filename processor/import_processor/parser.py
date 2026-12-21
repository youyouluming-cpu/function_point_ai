import re
from io import BytesIO
from zipfile import ZipFile


def pages(ext, data):
    if ext == ".docx":
        from docx import Document
        from docx.table import Table
        with ZipFile(BytesIO(data)) as archive:
            if sum(f.file_size for f in archive.infolist()) > 40 * 1024**2:
                raise ValueError("Word 解压后超过 40 MB")
        lines = []
        for block in Document(BytesIO(data)).iter_inner_content():
            if isinstance(block, Table):
                lines.extend(" | ".join(c.text for c in row.cells) for row in block.rows)
            else:
                heading = block.style and block.style.name.startswith("Heading")
                lines.append(("# " if heading else "") + block.text)
        yield "正文", "\n".join(lines)
    elif ext == ".pdf":
        from pypdf import PdfReader
        for i, page in enumerate(PdfReader(BytesIO(data)).pages, 1):
            body = page.extract_text()
            if not body.strip() and page.images:
                raise ValueError(f"第 {i} 页无文字层，请先做 OCR")
            yield f"第 {i} 页", body
    else:
        yield "正文", data.decode("utf-8-sig")


NUMBER = re.compile(r"^(第[一二三四五六七八九十百零\d]+条|[A-Za-z]+[-_.]?\d+(?:\.\d+)*|\d+(?:\.\d+)*)")
TYPE = re.compile(r"(?<![A-Z])(EIF|ILF|EI|EO|EQ)(?![A-Z])")


def parse(ext, data):
    chunks = []
    chapter = ""
    for page, body in pages(ext, data):
        current = None
        for line in body.splitlines():
            line = line.strip()
            if not line:
                continue
            title = line.lstrip("# ").strip()
            number = NUMBER.match(title)
            if line.startswith("#") or re.match(r"第.+?[章节]", title):
                chapter = title[:300]
                current = None
                if not number:
                    continue
            if number:
                current = None
            for pos in range(0, len(line), 600):
                part = line[pos:pos+600]
                if current is None or len(current["text"]) + len(part) >= 600:
                    current = dict(source=f"{page} {chapter}".strip(), number=number[0][:60] if number else "",
                                   text="", kind="")
                    chunks.append(current)
                current["text"] = (current["text"] + "\n" + part).strip()
                current["kind"] = ",".join(dict.fromkeys(TYPE.findall(chapter + " " + current["text"])))
                if len(chunks) > 2000:
                    raise ValueError("超过 2000 个片段，请拆分文件")
    if not chunks:
        raise ValueError("没有可识别的规范正文")
    return chunks
