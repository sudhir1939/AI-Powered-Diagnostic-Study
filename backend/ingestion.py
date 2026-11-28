import fitz  # PyMuPDF


def extract_chunks_with_metadata(file_path: str, filename: str, doc_type: str) -> list[dict]:
    chunks = []
    if filename.lower().endswith(".pdf"):
        doc = fitz.open(file_path)
        pages = [(i + 1, doc[i].get_text("text").strip()) for i in range(len(doc))]
    else:
        with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
            pages = [(1, f.read().strip())]

    for page_num, text in pages:
        if not text:
            continue
        step = 500
        for i in range(0, len(text), step):
            chunk_text = text[i : i + 650].strip()
            if len(chunk_text) < 20:
                continue
            chunks.append({
                "text": chunk_text,
                "metadata": {
                    "filename": filename,
                    "doc_type": doc_type,
                    "page": page_num,
                },
            })
    return chunks
