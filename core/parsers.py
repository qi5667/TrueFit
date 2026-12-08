import io
import zipfile
from lxml import etree
from PIL import Image

W_NS = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'


def extract_docx_text(file_bytes: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(file_bytes)) as z:
        xml_bytes = z.read('word/document.xml')
    root = etree.fromstring(xml_bytes)
    lines = []
    body = root.find(f'{{{W_NS}}}body')
    if body is None:
        return ''
    for el in body:
        tag = el.tag.split('}')[-1]
        if tag == 'p':
            txt = ''.join(t.text for t in el.iter(f'{{{W_NS}}}t') if t.text).strip()
            if txt:
                lines.append(txt)
        elif tag == 'tbl':
            for row in el.findall(f'.//{{{W_NS}}}tr'):
                cells = []
                for tc in row.findall(f'{{{W_NS}}}tc'):
                    ct = ''.join(t.text for t in tc.iter(f'{{{W_NS}}}t') if t.text).strip()
                    if ct:
                        cells.append(ct)
                if cells:
                    lines.append(' | '.join(cells))
    return '\n'.join(lines)


def extract_pdf_text(file_bytes: bytes) -> str:
    try:
        from pypdf import PdfReader
    except ImportError as e:
        raise RuntimeError('当前环境缺少 pypdf，请运行 pip install pypdf，或上传 .docx / 粘贴简历文本') from e
    reader = PdfReader(io.BytesIO(file_bytes))
    pages = []
    for p in reader.pages:
        t = (p.extract_text() or '').strip()
        if t:
            pages.append(t)
    return '\n'.join(pages)


def extract_resume_file(filename: str, file_bytes: bytes) -> str:
    lower = (filename or '').lower()
    if lower.endswith('.docx'):
        return extract_docx_text(file_bytes)
    if lower.endswith('.pdf'):
        return extract_pdf_text(file_bytes)
    if lower.endswith(('.txt', '.md')):
        for enc in ('utf-8', 'gb18030', 'utf-16'):
            try:
                return file_bytes.decode(enc)
            except Exception:
                continue
        return file_bytes.decode('utf-8', errors='ignore')
    raise ValueError('暂仅支持 .docx、.pdf、.txt、.md 格式的简历文件')


def normalize_image_for_vlm(file_bytes: bytes, max_side: int = 1600):
    img = Image.open(io.BytesIO(file_bytes))
    if img.mode not in ('RGB', 'L'):
        img = img.convert('RGB')
    w, h = img.size
    if max(w, h) > max_side:
        scale = max_side / float(max(w, h))
        img = img.resize((int(w * scale), int(h * scale)), Image.LANCZOS)
    out = io.BytesIO()
    img.save(out, format='JPEG', quality=88)
    return out.getvalue(), 'image/jpeg'
