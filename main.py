import os
import uuid
from pathlib import Path
from dotenv import load_dotenv

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect, File, UploadFile, Form
from fastapi.responses import HTMLResponse, FileResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import pandas as pd
import numpy as np
import faiss

# LangChain / Gemini imports
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_core.runnables.history import RunnableWithMessageHistory
from langchain_community.chat_message_histories import ChatMessageHistory

# Fallback embedding model
from sentence_transformers import SentenceTransformer

# PDF + RAG utilities
from pdf_processor import extract_text_from_pdf, save_extracted_text_to_csv
from rag_utils import chunk_text

# Load environment variables
load_dotenv()

# --- App setup ---
app = FastAPI()
app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")

# Gemini API key
gemini_api_key = os.getenv("GOOGLE_API_KEY")
if not gemini_api_key:
    print("Error: GOOGLE_API_KEY not set in .env")
    exit()

# LLM setup
llm = ChatGoogleGenerativeAI(
    model="gemini-2.5-pro",
    google_api_key=gemini_api_key,
    temperature=0.7,
)

prompt = ChatPromptTemplate.from_messages([
    ("system", "You are a friendly and helpful AI assistant. You answer questions concisely and informatively."),
    MessagesPlaceholder(variable_name="history"),
    ("human", "{input}")
])

# Session history store
store: dict[str, ChatMessageHistory] = {}

def get_session_history(session_id: str) -> ChatMessageHistory:
    if session_id not in store:
        store[session_id] = ChatMessageHistory()
    return store[session_id]

chain = prompt | llm
conversation_with_history = RunnableWithMessageHistory(
    chain,
    get_session_history=get_session_history,
    input_messages_key="input",
    history_messages_key="history"
)

# Workspace for uploads
WORKDIR = Path("uploaded_pdfs")
WORKDIR.mkdir(exist_ok=True)

# In-memory RAG store: doc_id -> { index, metadatas }
RAG_STORE: dict[str, dict] = {}

# Local embedding model (fallback)
_sentence_model = SentenceTransformer("all-MiniLM-L6-v2")  # small & fast

def embed_texts_local(texts: list[str]) -> np.ndarray:
    embs = _sentence_model.encode(texts, convert_to_numpy=True, normalize_embeddings=True)
    return embs.astype("float32")  # FAISS expects float32

def build_rag_index_from_csv(csv_path: str, doc_id: str):
    df = pd.read_csv(csv_path)
    entries = []
    for _, row in df.iterrows():
        page = row.get("page", "")
        page_text = row.get("text", "")
        chunks = chunk_text(page_text, max_chars=1000)
        for i, chunk in enumerate(chunks):
            entries.append({
                "source": f"page_{page}_chunk_{i}",
                "text": chunk
            })

    if not entries:
        return

    texts = [e["text"] for e in entries]
    vectors = embed_texts_local(texts)  # normalized embeddings
    dim = vectors.shape[1]
    index = faiss.IndexFlatIP(dim)  # inner product on normalized vectors ~ cosine similarity
    index.add(vectors)

    RAG_STORE[doc_id] = {
        "index": index,
        "metadatas": entries
    }

def retrieve_context(doc_id: str, query: str, top_k: int = 4) -> str:
    stored = RAG_STORE.get(doc_id)
    if not stored:
        return ""

    q_vec = embed_texts_local([query])  # shape (1, dim)
    index = stored["index"]
    D, I = index.search(q_vec, top_k)
    pieces = []
    for idx in I[0]:
        if idx < len(stored["metadatas"]):
            meta = stored["metadatas"][idx]
            pieces.append(f"{meta['source']}:\n{meta['text']}")
    return "\n\n".join(pieces)

# --- Routes ---

@app.get("/", response_class=HTMLResponse)
async def homepage(request: Request):
    return templates.TemplateResponse("index.html", {"request": request})

@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket, session_id: str = "default_session"):
    await websocket.accept()
    try:
        while True:
            data = await websocket.receive_text()
            response = conversation_with_history.invoke(
                {"input": data},
                config={"configurable": {"session_id": session_id}}
            )
            await websocket.send_text(response.content)
    except WebSocketDisconnect:
        pass
    except Exception as e:
        await websocket.send_text(f"Error: {e}")

@app.post("/upload-pdf")
async def upload_pdf(file: UploadFile = File(...), use_ocr: bool = Form(False)):
    if not file.filename.lower().endswith(".pdf"):
        return JSONResponse({"error": "Only PDF allowed."}, status_code=400)

    doc_id = str(uuid.uuid4())[:8]
    pdf_path = WORKDIR / f"{doc_id}_{file.filename}"
    with open(pdf_path, "wb") as f:
        f.write(await file.read())

    extracted = extract_text_from_pdf(str(pdf_path), ocr_fallback=use_ocr)
    csv_path = WORKDIR / f"{doc_id}_{Path(file.filename).stem}.csv"
    save_extracted_text_to_csv(extracted, str(csv_path))

    # Build RAG index
    build_rag_index_from_csv(str(csv_path), doc_id)

    return {
        "csv_filename": csv_path.name,
        "download_endpoint": f"/download-csv/{csv_path.name}",
        "doc_id": doc_id
    }

@app.get("/download-csv/{filename}")
async def download_csv(filename: str):
    path = WORKDIR / filename
    if not path.exists():
        return JSONResponse({"error": "Not found."}, status_code=404)
    return FileResponse(str(path), filename=filename, media_type="text/csv")

class QARequest(BaseModel):
    doc_id: str
    question: str

@app.post("/query-pdf")
async def query_pdf(req: QARequest, session_id: str = "default_session"):
    context = retrieve_context(req.doc_id, req.question, top_k=4)
    if not context:
        return {"answer": "No context found for that document. Ensure it was uploaded and indexed."}

    augmented_input = (
        "Use only the following context from the uploaded PDF to answer the question.\n\n"
        f"{context}\n\n"
        f"Question: {req.question}\n"
        "Answer concisely. If the answer is not contained in the context, say you don't have enough information."
    )

    try:
        response = conversation_with_history.invoke(
            {"input": augmented_input},
            config={"configurable": {"session_id": session_id}}
        )
        return {"answer": response.content}
    except Exception as e:
        return {"error": str(e)}
