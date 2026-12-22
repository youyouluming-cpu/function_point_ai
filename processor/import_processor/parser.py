import re
from io import BytesIO
from zipfile import ZipFile

from config.settings import CHUNK_SIZE, CHUNK_OVERLAP, MAX_CHUNKS, CHAPTER_LIMIT, NUMBER_LIMIT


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


NUMBER = re.compile(r"^(第[一二三四五六七八九十百零\d]+条|[A-Za-z]+[-_.]\d+(?:\.\d+)*|\d+(?:\.\d+)+)")
TYPE = re.compile(r"(?<![A-Z])(EIF|ILF|EI|EO|EQ)(?![A-Z])")


def is_heading(line):
    title = line.lstrip("# ").strip()
    return line.startswith("#") or bool(re.match(r"第.+?[章节]", title))


def parse(ext, data):
    if CHUNK_SIZE <= 0 or not 0 <= CHUNK_OVERLAP < CHUNK_SIZE:
        raise ValueError("切片参数无效：需满足 0 <= CHUNK_OVERLAP < CHUNK_SIZE")
    step = CHUNK_SIZE - CHUNK_OVERLAP
    chunks = []
    chapter = ""
    parent = ""
    headings = {}
    for page, body in pages(ext, data):
        blocks = []
        block = None
        for line in body.splitlines():
            line = line.strip()
            if not line:
                continue
            title = line.lstrip("# ").strip()
            if is_heading(line):
                chapter = title[:CHAPTER_LIMIT]
                level = len(line) - len(line.lstrip("#"))
                headings = {depth: name for depth, name in headings.items() if depth < level}
                parent = headings.get(level - 1, "") if level >= 3 else ""
                if level:
                    headings[level] = title[:CHAPTER_LIMIT]
                block = None
                continue
            number = NUMBER.match(title)
            if number or block is None:
                # A standalone table often contains only numbers. Include its
                # parent section without diluting the title of prose chunks.
                source = chapter
                room = CHAPTER_LIMIT - len(chapter) - 3
                if parent and room > 0 and line.startswith("|"):
                    source = parent[:room] + " / " + chapter
                block = dict(source=f"{page} {source}".strip(),
                             number=number.group(1)[:NUMBER_LIMIT] if number else "", lines=[])
                blocks.append(block)
            block["lines"].append(line)
        for block in blocks:
            text = "\n".join(block["lines"])
            for start in range(0, len(text), step):
                part = text[start:start+CHUNK_SIZE]
                chunk = dict(source=block["source"], number=block["number"], text=part, kind="")
                chunk["kind"] = ",".join(dict.fromkeys(TYPE.findall(block["source"] + " " + part)))
                chunks.append(chunk)
                if len(chunks) > MAX_CHUNKS:
                    raise ValueError(f"超过 {MAX_CHUNKS} 个片段，请拆分文件")
                if start + CHUNK_SIZE >= len(text):
                    break
    if not chunks:
        raise ValueError("没有可识别的规范正文")
    return chunks
