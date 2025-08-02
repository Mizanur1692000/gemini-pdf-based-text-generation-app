from typing import List
import numpy as np

def chunk_text(text: str, max_chars: int = 1000) -> List[str]:
    """
    Splits text into chunks of roughly max_chars, trying to break at sentence boundaries.
    """
    sentences = text.replace("\n", " ").split(". ")
    chunks = []
    current = ""
    for sent in sentences:
        piece = sent.strip()
        if not piece:
            continue
        if len(current) + len(piece) + 2 <= max_chars:
            current += ("" if current == "" else ". ") + piece
        else:
            if current:
                chunks.append(current.strip() + ".")
            current = piece
    if current:
        chunks.append(current.strip() + ".")
    return chunks
