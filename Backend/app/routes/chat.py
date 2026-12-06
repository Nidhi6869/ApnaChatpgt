from fastapi import APIRouter, HTTPException, Depends, UploadFile, File
from sqlalchemy.orm import Session
from datetime import datetime

from app.schemas.chat import ChatRequest
from app.services.openai_service import process_message, transcribe_audio

from app.models.thread import Thread
from app.models.message import Message
from app.db.session import get_db

from app.core.security import get_current_user
from app.models.user import User

from fastapi.responses import StreamingResponse
from app.db.session import SessionLocal
from app.services.openai_service import process_message, transcribe_audio, stream_message

router = APIRouter()


# ---------------- GET THREADS ----------------
@router.get("/thread")
def get_threads(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    threads = (
        db.query(Thread)
        .filter(Thread.user_id == user.id)
        .order_by(Thread.updated_at.desc())
        .all()
    )

    return [
        {
            "thread_id": t.thread_id,
            "title": t.title,
            "updated_at": t.updated_at
        }
        for t in threads
    ]


# ---------------- GET MESSAGES ----------------
@router.get("/thread/{thread_id}")
def get_thread(thread_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    thread = (
        db.query(Thread)
        .filter(Thread.thread_id == thread_id, Thread.user_id == user.id)
        .first()
    )

    if not thread:
        raise HTTPException(status_code=404, detail="Thread not found")

    return thread.messages


# ---------------- DELETE THREAD ----------------
@router.delete("/thread/{thread_id}")
def delete_thread(thread_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    thread = (
        db.query(Thread)
        .filter(Thread.thread_id == thread_id, Thread.user_id == user.id)
        .first()
    )

    if not thread:
        raise HTTPException(status_code=404, detail="Thread not found")

    db.delete(thread)
    db.commit()

    return {"success": True}


# ---------------- CHAT ----------------
@router.post("/chat")
def chat(req: ChatRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):

    if not req.message or not req.message.strip():
        raise HTTPException(status_code=400, detail="Message cannot be empty")

    # GET / CREATE THREAD
    thread = db.query(Thread).filter(Thread.thread_id == req.threadId).first()

    # Thread kisi aur user ka hai to access mat do
    if thread and thread.user_id != user.id:
        raise HTTPException(status_code=404, detail="Thread not found")

    if not thread:
        thread = Thread(
            thread_id=req.threadId,
            user_id=user.id,
            title=req.message[:50]
        )
        db.add(thread)
        db.commit()
        db.refresh(thread)

    # SAVE USER MESSAGE
    user_msg = Message(
        role="user",
        content=req.message,
        thread_id=thread.id
    )
    db.add(user_msg)

    # FETCH HISTORY (naya message abhi flush nahi hua, isliye alag se append)
    messages = db.query(Message).filter(Message.thread_id == thread.id).all()

    chat_history = [
        {"role": msg.role, "content": msg.content}
        for msg in messages
    ]

    chat_history.append({"role": "user", "content": req.message})

    # AI RESPONSE
    reply = process_message(req.message, chat_history)

    # SAVE AI MESSAGE
    assistant_msg = Message(
        role="assistant",
        content=reply,
        thread_id=thread.id
    )
    db.add(assistant_msg)

    thread.updated_at = datetime.utcnow()

    db.commit()

    return {"reply": reply}


# ---------------- VOICE ----------------
@router.post("/voice")
def voice_chat(file: UploadFile = File(...), user: User = Depends(get_current_user)):

    text = transcribe_audio(file)
    reply = process_message(text)

    return {
        "transcription": text,
        "reply": reply
    }


# --------------streaming------------
@router.post("/chat/stream")
def chat_stream(req: ChatRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):

    if not req.message or not req.message.strip():
        raise HTTPException(status_code=400, detail="Message cannot be empty")

    # Thread dhundo ya banao (sirf is user ka)
    thread = db.query(Thread).filter(Thread.thread_id == req.threadId).first()

    if thread and thread.user_id != user.id:
        raise HTTPException(status_code=404, detail="Thread not found")

    if not thread:
        thread = Thread(thread_id=req.threadId, user_id=user.id, title=req.message[:50])
        db.add(thread)
        db.commit()
        db.refresh(thread)

    # History (aakhri 30 messages)
    recent = (
        db.query(Message)
        .filter(Message.thread_id == thread.id)
        .order_by(Message.id.desc())
        .limit(30)
        .all()
    )
    chat_history = [{"role": m.role, "content": m.content} for m in reversed(recent)]
    chat_history.insert(0, {"role": "system", "content": "You are ApnaGPT, a helpful assistant."})
    chat_history.append({"role": "user", "content": req.message})

    thread_pk = thread.id      # plain number, session band hone par bhi kaam karega
    user_text = req.message

    def event_stream():
        parts = []
        try:
            for token in stream_message(chat_history):
                parts.append(token)
                yield token
        except Exception as e:
            print("Stream Error:", e)
            yield "\n\n[[ERROR]]"
            return                      # error par kuch DB mein save nahi hoga

        reply = "".join(parts)
        if not reply.strip():
            return

        # Naya session: request wala db yahan tak band ho chuka ho sakta hai
        save_db = SessionLocal()
        try:
            save_db.add(Message(role="user", content=user_text, thread_id=thread_pk))
            save_db.add(Message(role="assistant", content=reply, thread_id=thread_pk))
            t = save_db.get(Thread, thread_pk)
            t.updated_at = datetime.utcnow()
            save_db.commit()
        finally:
            save_db.close()

    return StreamingResponse(
        event_stream(),
        media_type="text/plain",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )