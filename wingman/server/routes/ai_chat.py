from fastapi import APIRouter
from pydantic import BaseModel
from typing import List, Dict, Optional, Any
from server.ai.gemini_client import ai_assistant
from server.db.database import db

router = APIRouter(prefix="/api/ai", tags=["ai"])

class PromptsRequest(BaseModel):
    theory_prompt: Optional[str] = None
    coding_prompt: Optional[str] = None
    theory: Optional[str] = None
    coding: Optional[str] = None
    coding_sections: Optional[Any] = None

    def get_theory(self) -> str:
        return self.theory_prompt if self.theory_prompt is not None else (self.theory or "")

    def get_coding(self) -> str:
        return self.coding_prompt if self.coding_prompt is not None else (self.coding or "")

    def get_coding_sections_str(self) -> Optional[str]:
        if self.coding_sections is None:
            return None
        if isinstance(self.coding_sections, str):
            return self.coding_sections
        import json
        return json.dumps(self.coding_sections)

class QuickAnswerRequest(BaseModel):
    question: str
    context: Optional[str] = ""
    history: Optional[List[Dict[str, Any]]] = None

class SolveCodingRequest(BaseModel):
    problem: str
    language: Optional[str] = "python"
    context: Optional[str] = ""
    sections: Optional[Dict[str, bool]] = None
    history: Optional[List[Dict[str, Any]]] = None

class ExplainCodeRequest(BaseModel):
    code: str
    question: Optional[str] = ""

class ChatMessage(BaseModel):
    role: str
    content: str

class ChatRequest(BaseModel):
    messages: List[ChatMessage]
    context: Optional[str] = ""

class AnalyzeScreenRequest(BaseModel):
    image_base64: str
    mode: Optional[str] = "coding"
    language: Optional[str] = "python"
    context: Optional[str] = ""
    sections: Optional[Dict[str, bool]] = None

@router.get("/status")
def get_ai_status():
    return {
        "configured": ai_assistant.is_configured(),
        "model": ai_assistant.config.ai.model,
    }

@router.get("/prompts")
def get_prompts():
    return db.get_system_prompts()

@router.post("/prompts")
def update_prompts(req: PromptsRequest):
    theory = req.get_theory()
    coding = req.get_coding()
    sections = req.get_coding_sections_str()
    db.save_system_prompts(theory, coding, sections)
    ai_assistant.update_system_prompts(theory, coding, sections)
    return {"status": "ok", "prompts": db.get_system_prompts()}

@router.post("/quick-answer")
async def quick_answer_endpoint(req: QuickAnswerRequest):
    result = await ai_assistant.quick_answer(req.question, req.context or "", req.history)
    if isinstance(result, dict):
        return result
    return {
        "answer": str(result),
        "short_answer": str(result),
        "detailed_explanation": "",
        "follow_ups": [],
    }

@router.post("/solve-coding")
async def solve_coding_endpoint(req: SolveCodingRequest):
    result = await ai_assistant.solve_coding(
        req.problem,
        req.language or "python",
        req.context or "",
        req.sections,
        req.history
    )
    return result

@router.post("/explain-code")
async def explain_code_endpoint(req: ExplainCodeRequest):
    explanation = await ai_assistant.explain_code(req.code, req.question or "")
    return {"explanation": explanation}

@router.post("/chat")
async def chat_endpoint(req: ChatRequest):
    msgs = [{"role": m.role, "content": m.content} for m in req.messages]
    reply = await ai_assistant.chat_copilot(msgs, req.context or "")
    return {"reply": reply}

@router.post("/analyze-screen")
async def analyze_screen_endpoint(req: AnalyzeScreenRequest):
    return await ai_assistant.analyze_screen(
        image_base64=req.image_base64,
        mode=req.mode or "coding",
        language=req.language or "python",
        context=req.context or "",
        sections=req.sections,
    )
