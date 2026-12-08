import ast
import base64
import io
import json
import re
import tokenize
from typing import List, Dict, Any, Optional
from google import genai
from google.genai import types
from server.config import load_config
from server.db.database import db


_SALUTATION_RE = re.compile(
    r"^(?:hi|hello|hey|sure|of course|definitely|certainly|absolutely|great question|good question)[,!.\s:-]+",
    re.IGNORECASE,
)


def _clean_spoken_salutation(text: str) -> str:
    cleaned = text.strip()
    for _ in range(2):
        next_cleaned = _SALUTATION_RE.sub("", cleaned).strip()
        if next_cleaned == cleaned:
            break
        cleaned = next_cleaned
    if cleaned and cleaned[0].islower():
        cleaned = cleaned[0].upper() + cleaned[1:]
    return cleaned


def _strip_c_style_comments(code: str) -> str:
    out: List[str] = []
    i = 0
    n = len(code)
    in_single = False
    in_double = False
    in_backtick = False

    while i < n:
        ch = code[i]
        nxt = code[i + 1] if i + 1 < n else ""

        if in_single:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(nxt)
                i += 2
                continue
            if ch == "'":
                in_single = False
            i += 1
            continue

        if in_double:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(nxt)
                i += 2
                continue
            if ch == '"':
                in_double = False
            i += 1
            continue

        if in_backtick:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(nxt)
                i += 2
                continue
            if ch == "`":
                in_backtick = False
            i += 1
            continue

        if ch == "/" and nxt == "/":
            i += 2
            while i < n and code[i] != "\n":
                i += 1
            continue

        if ch == "/" and nxt == "*":
            i += 2
            while i + 1 < n and not (code[i] == "*" and code[i + 1] == "/"):
                i += 1
            i += 2
            continue

        if ch == "'":
            in_single = True
        elif ch == '"':
            in_double = True
        elif ch == "`":
            in_backtick = True

        out.append(ch)
        i += 1

    lines = [line.rstrip() for line in "".join(out).splitlines()]
    return _collapse_blank_lines(lines)


def _strip_python_comments_and_docstrings(code: str) -> str:
    lines = code.splitlines()
    docstring_lines = set()
    try:
        tree = ast.parse(code)
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                if node.body:
                    first = node.body[0]
                    if (
                        isinstance(first, ast.Expr)
                        and isinstance(first.value, ast.Constant)
                        and isinstance(first.value.value, str)
                        and first.end_lineno is not None
                    ):
                        for ln in range(first.lineno, first.end_lineno + 1):
                            docstring_lines.add(ln)
    except SyntaxError:
        pass

    if docstring_lines:
        lines = [line for idx, line in enumerate(lines, start=1) if idx not in docstring_lines]
        code_no_docs = "\n".join(lines)
    else:
        code_no_docs = code

    try:
        stripped_lines = code_no_docs.splitlines()
        tokens = list(tokenize.generate_tokens(io.StringIO(code_no_docs).readline))
        # Remove comments from right to left on each line so column offsets stay valid
        comments_by_line: Dict[int, List[tuple]] = {}
        for tok in tokens:
            if tok.type == tokenize.COMMENT:
                ln = tok.start[0]
                comments_by_line.setdefault(ln, []).append((tok.start[1], tok.end[1]))
        for ln, spans in comments_by_line.items():
            if 1 <= ln <= len(stripped_lines):
                line = stripped_lines[ln - 1]
                for start_col, _ in sorted(spans, reverse=True):
                    line = line[:start_col].rstrip()
                stripped_lines[ln - 1] = line
        return _collapse_blank_lines([l.rstrip() for l in stripped_lines])
    except tokenize.TokenError:
        cleaned = []
        for line in code_no_docs.splitlines():
            if line.lstrip().startswith("#"):
                continue
            cleaned.append(line.rstrip())
        return _collapse_blank_lines(cleaned)


def _collapse_blank_lines(lines: List[str]) -> str:
    result: List[str] = []
    prev_blank = False
    for line in lines:
        is_blank = (line.strip() == "")
        if is_blank and prev_blank:
            continue
        result.append(line)
        prev_blank = is_blank
    return "\n".join(result).strip()


def strip_comments_and_docstrings(code: str, language: str = "python") -> str:
    """Removes comments and docstrings from generated interview code while preserving string literals."""
    if not code or not code.strip():
        return ""
    lang = (language or "").strip().lower()
    if lang in ("python", "py"):
        return _strip_python_comments_and_docstrings(code)
    return _strip_c_style_comments(code)


def _normalize_follow_ups(raw: Any, defaults: List[Dict[str, str]]) -> List[Dict[str, str]]:
    if not isinstance(raw, list):
        return defaults
    cleaned: List[Dict[str, str]] = []
    for item in raw:
        if isinstance(item, dict):
            label = str(item.get("label", "")).strip()
            prompt = str(item.get("prompt", "")).strip()
            if label and prompt:
                cleaned.append({"label": label[:36], "prompt": prompt})
    return cleaned[:5] if cleaned else defaults


class GeminiAssistant:
    def __init__(self):
        self.config = load_config()
        self.api_key = self.config.api_keys.gemini.strip()
        self.client: Optional[genai.Client] = None
        self.theory_prompt: str = ""
        self.coding_prompt: str = ""
        self._init_prompts()
        self._init_client()

    def _init_prompts(self):
        prompts = db.get_system_prompts()
        self.theory_prompt = prompts.get(
            "theory",
            "You are an experienced Indian software engineer helping a candidate in a live technical interview.",
        )
        self.coding_prompt = prompts.get(
            "coding",
            "You are an experienced Indian software engineer helping a candidate in a live coding interview.",
        )
        self.coding_sections: Optional[str] = prompts.get("coding_sections")

    def update_system_prompts(self, theory: str, coding: str, coding_sections: Optional[str] = None):
        if theory:
            self.theory_prompt = theory.strip()
        if coding:
            self.coding_prompt = coding.strip()
        if coding_sections:
            self.coding_sections = coding_sections.strip()

    def _init_client(self):
        if self.api_key and not self.api_key.startswith("YOUR_"):
            try:
                self.client = genai.Client(api_key=self.api_key)
                print(f"[Gemini] Client initialized with model: {self.config.ai.model}")
            except Exception as e:
                print(f"[Gemini] Warning initializing client: {e}")
                self.client = None
        else:
            self.client = None

    def is_configured(self) -> bool:
        return self.client is not None

    async def quick_answer(
        self,
        question: str,
        context: str = "",
        history: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Generates a natural Indian-English short spoken response plus detailed explanation with simple example."""
        default_follow_ups = [
            {"label": "Trade-offs", "prompt": "What are the main trade-offs or downsides of this approach?"},
            {"label": "Scale Edge Case", "prompt": "How does this behave under high traffic or edge cases?"},
            {"label": "Real Prod Case", "prompt": "Where have you seen this used in a real backend system?"},
        ]

        if not self.client:
            msg = "Google Gemini API key is not configured in config.yaml. Please add your Gemini API key."
            return {
                "answer": msg,
                "short_answer": msg,
                "detailed_explanation": "Once the API key is set in wingman/config.yaml, each theory question will return a crisp spoken answer along with a deeper explanation and simple example.",
                "follow_ups": default_follow_ups,
            }

        current_prompts = db.get_system_prompts()
        active_theory_prompt = self.theory_prompt or current_prompts.get("theory", "")

        history_text = ""
        if history:
            history_lines = []
            for turn in history[-8:]:
                role = "Candidate" if turn.get("role") in ["user", "candidate"] else "Co-Pilot"
                content = str(turn.get("content", "")).strip()
                if content:
                    history_lines.append(f"{role}: {content}")
            if history_lines:
                history_text = "\n".join(history_lines)

        prompt = f"""
You are helping an Indian software engineer answer a technical or behavioral interview question live.
{"Previous Theory conversation:\n" + history_text + "\n---" if history_text else ""}
Recent interview audio context: {context if context else "None"}
Question: "{question}"

Return STRICT JSON with this exact shape:
{{
  "short_answer": "2 to 4 crisp sentences the candidate can speak right away. Sound like a confident, natural Indian software engineer speaking in everyday English (e.g., natural flow like 'Basically what happens is...', 'So in production we use...'). NO salutations (never say Hi, Hello, Sure, Great question). NO bullet points.",
  "detailed_explanation": "A clear deeper explanation (4-7 sentences) with ONE very simple, relatable example (real-world or small concrete numbers/scenario) in the same natural Indian English spoken tone. NO salutations.",
  "follow_ups": [
    {{"label": "Short 2-4 word chip", "prompt": "Specific follow-up question related to this topic"}},
    {{"label": "Short 2-4 word chip", "prompt": "Second specific follow-up question"}},
    {{"label": "Short 2-4 word chip", "prompt": "Third specific follow-up question"}}
  ]
}}
"""
        try:
            response = self.client.models.generate_content(
                model=self.config.ai.model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=active_theory_prompt or self.config.ai.system_prompt,
                    response_mime_type="application/json",
                    temperature=self.config.ai.temperature,
                    max_output_tokens=self.config.ai.max_tokens,
                ),
            )
            raw_text = response.text.strip()
            parsed = json.loads(raw_text)
            short_ans = _clean_spoken_salutation(str(parsed.get("short_answer", "")).strip())
            detailed = _clean_spoken_salutation(str(parsed.get("detailed_explanation", "")).strip())
            if not short_ans:
                short_ans = raw_text
            follow_ups = _normalize_follow_ups(parsed.get("follow_ups"), default_follow_ups)
            return {
                "answer": short_ans,
                "short_answer": short_ans,
                "detailed_explanation": detailed,
                "follow_ups": follow_ups,
            }
        except json.JSONDecodeError:
            raw_text = _clean_spoken_salutation(response.text.strip()) if "response" in locals() and getattr(response, "text", None) else ""
            return {
                "answer": raw_text or "Could not parse response.",
                "short_answer": raw_text or "Could not parse response.",
                "detailed_explanation": "",
                "follow_ups": default_follow_ups,
            }
        except Exception as e:
            print(f"[Gemini Error] quick_answer failed: {e}")
            err_msg = f"Error contacting AI: {e}"
            return {
                "answer": err_msg,
                "short_answer": err_msg,
                "detailed_explanation": "",
                "follow_ups": default_follow_ups,
            }

    async def solve_coding(
        self,
        problem: str,
        language: str = "python",
        context: str = "",
        sections: Optional[Dict[str, bool]] = None,
        history: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Generates human-like clean code (zero comments/docstrings), concise numbered sections, and code-specific follow-up chips."""
        default_follow_ups = [
            {"label": "Alternative Way", "prompt": "Write the code using a different algorithm or data structure."},
            {"label": "Optimize Space", "prompt": "Can we reduce the extra space used in this exact code?"},
            {"label": "Edge Cases", "prompt": "What edge cases could break this exact code and how does it handle them?"},
            {"label": "Dry Run Trace", "prompt": "Dry run this exact code step-by-step on a small tricky input."},
        ]

        if not self.client:
            return {
                "approach": "1. Read the input size and check empty edge cases.\n2. Track seen values in a hash map while scanning once.\n3. Return the stored indices or result.",
                "complexity_points": "1. Time Complexity: O(n) because we scan the array in one pass.\n2. Space Complexity: O(n) to store visited elements in the map.",
                "time_complexity": "O(n)",
                "space_complexity": "O(n)",
                "code": "def solve(nums, target):\n    seen = {}\n    for i, x in enumerate(nums):\n        need = target - x\n        if need in seen:\n            return [seen[need], i]\n        seen[x] = i\n    return []",
                "explanation": "1. So first, we can keep a map called seen to track numbers we already visited.\n2. As we loop through each element, we calculate what value we still need.\n3. If that value is already in the map, we directly return both indices.\n4. Otherwise we store the current number and move ahead.",
                "follow_ups": default_follow_ups,
            }

        current_prompts = db.get_system_prompts()
        active_coding_prompt = self.coding_prompt or current_prompts.get("coding", "")

        effective_sections = {"approach": True, "code": True, "complexity": True, "script": True}
        if sections:
            effective_sections.update(sections)
        elif current_prompts.get("coding_sections"):
            raw_sec = current_prompts["coding_sections"]
            if isinstance(raw_sec, dict):
                effective_sections.update(raw_sec)
            elif isinstance(raw_sec, str):
                try:
                    db_sec = json.loads(raw_sec)
                    if isinstance(db_sec, dict):
                        effective_sections.update(db_sec)
                except Exception:
                    pass

        if sections is None or sections.get("code") is not False:
            effective_sections["code"] = True

        history_text = ""
        if history:
            history_lines = []
            for turn in history[-8:]:
                role = "User" if turn.get("role") in ["user", "candidate"] else "Assistant"
                content = str(turn.get("content", "")).strip()
                code_ctx = turn.get("code_context", "")
                if content:
                    history_lines.append(f"{role}: {content}")
                    if code_ctx:
                        history_lines.append(f"  [Prior Code]:\n{code_ctx}")
            if history_lines:
                history_text = "\n".join(history_lines)

        follow_up_guidance = ""
        if history_text:
            follow_up_guidance = f"""
---
CODING MEMORY (Previous coding problems & generated code):
{history_text}
---
FOLLOW-UP RULES:
- If the user asks for an alternative approach or space optimization, inspect the prior code above and write a genuinely different optimal algorithm.
- If the user asks a conceptual/dry-run/edge-case question about the existing code (and did NOT ask for modified code), you may provide a crisp numbered answer in "followup_answer" and leave "code" empty (or include updated code only if code changes are needed).
"""

        json_fields = []
        if effective_sections.get("code", True):
            json_fields.append(
                '"code": "Optimal clean code with ZERO comments and ZERO docstrings. Use natural human variable names like res, seen, left, right, curr, cnt, mp, ans, i, j (not verbose AI names like result_dictionary or current_element_index)."'
            )
        if effective_sections.get("approach", True):
            json_fields.append(
                '"approach": "3 to 6 short sequential numbered points (1., 2., 3., ...), concise and ready to speak aloud."'
            )
        if effective_sections.get("complexity", True):
            json_fields.append('"time_complexity": "Tight Big-O time e.g. O(n)"')
            json_fields.append('"space_complexity": "Tight Big-O space e.g. O(1)"')
            json_fields.append(
                '"complexity_points": "2 to 4 short numbered points (1., 2., ...) explaining time and space complexity briefly."'
            )
        if effective_sections.get("script", True):
            json_fields.append(
                '"explanation": "3 to 6 sequential numbered points (1., 2., 3., ...) written like a real Indian software engineer talking naturally in an interview while coding. Conversational and simple, strictly NO salutations (never say Hi, Hello, Sure, Great question)."'
            )
        json_fields.append(
            '"followup_answer": "Empty string when generating fresh code, or 2-5 concise numbered points if answering a pure question about prior code."'
        )
        json_fields.append(
            '"follow_ups": [{"label": "Short 2-4 word label", "prompt": "Interviewer follow-up question specifically about a variable, data structure, loop, or edge case in THIS generated code"}] (provide 4-5 items)'
        )

        json_schema_str = "{\n  " + ",\n  ".join(json_fields) + "\n}"

        prompt = f"""
Solve this coding interview query in {language}:
Query / Follow-up: {problem}
Recent Interview Speech Feed: {context if context else "None"}
{follow_up_guidance}

STRICT CODE RULES:
1. ZERO COMMENTS: Never write #, //, /* */, or Python docstrings (triple quotes) anywhere in the code.
2. HUMAN VARIABLE NAMES: Write code the way a sharp human engineer writes on CoderPad/LeetCode — short, natural variable names (e.g., res, ans, mp, seen, left, right, curr, prev, cnt, n, i, j, st, q). Never write robotic textbook names.
3. APPROACH & INTUITION: 3 to 6 short numbered points (1., 2., 3., ...), speak-ready.
4. TIME COMPLEXITY: 2 to 4 short numbered points (1., 2., ...) covering time & space.
5. VERBAL TALKING SCRIPT (explanation): Numbered points (1., 2., 3., ...), very natural Indian English developer speech, zero salutations.
6. QUICK FOLLOW-UPS (follow_ups): Generate 4-5 short-labeled follow-up chips specifically tailored to the exact code you wrote (for example, why a certain map/pointer/loop was used, handling duplicates/empty input, or changing constraints).

Return STRICT JSON matching this structure:
{json_schema_str}
"""
        try:
            response = self.client.models.generate_content(
                model=self.config.ai.fallback_model or self.config.ai.model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=active_coding_prompt or "You are an experienced Indian software engineer assisting in a live coding interview.",
                    response_mime_type="application/json",
                    temperature=0.2,
                ),
            )
            parsed = json.loads(response.text.strip())
            if "code" in parsed and parsed["code"]:
                parsed["code"] = strip_comments_and_docstrings(str(parsed["code"]), language)
            if "explanation" in parsed and parsed["explanation"]:
                parsed["explanation"] = _clean_spoken_salutation(str(parsed["explanation"]))
            if "followup_answer" in parsed and parsed["followup_answer"]:
                parsed["followup_answer"] = _clean_spoken_salutation(str(parsed["followup_answer"]))
            parsed["follow_ups"] = _normalize_follow_ups(parsed.get("follow_ups"), default_follow_ups)
            return parsed
        except Exception as e:
            print(f"[Gemini Error] solve_coding failed: {e}")
            return {
                "approach": f"1. Error generating solution: {e}\n2. Check backend configuration.",
                "complexity_points": "1. Time Complexity: Unknown\n2. Space Complexity: Unknown",
                "time_complexity": "Unknown",
                "space_complexity": "Unknown",
                "code": "",
                "explanation": "1. An error occurred while generating the response.",
                "follow_ups": default_follow_ups,
            }

    async def explain_code(self, code: str, question: str = "") -> str:
        """Explains existing code so candidate can explain 'Why did you do it this way?'."""
        if not self.client:
            return "Please configure your Gemini API key in config.yaml to get code explanations."

        prompt = f"""
The candidate is being asked to explain their code logic in an interview.
Code:
```
{code}
```
Question / Focus: {question if question else "Explain the core logic and justify why this data structure / approach was chosen."}

Provide a crisp explanation script in natural Indian English (numbered points, zero salutations) that the candidate can speak aloud.
"""
        try:
            response = self.client.models.generate_content(
                model=self.config.ai.model,
                contents=prompt,
                config=types.GenerateContentConfig(temperature=0.3),
            )
            return _clean_spoken_salutation(response.text.strip())
        except Exception as e:
            return f"Error: {e}"

    async def generate_executive_report(self, prompt: str) -> str:
        """Generates a comprehensive, structured bar-raiser evaluation for post-session analytics."""
        if not self.client:
            return "Note: Google Gemini API key is not configured in config.yaml. Please set your GEMINI_API_KEY."

        try:
            response = self.client.models.generate_content(
                model=self.config.ai.fallback_model or self.config.ai.model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction="You are an elite Staff-level Bar Raiser and Principal Technical Hiring Manager. Produce high-impact, actionable, structured interview assessments.",
                    temperature=0.3,
                    max_output_tokens=3000,
                ),
            )
            return response.text.strip()
        except Exception as e:
            print(f"[Gemini Error] generate_executive_report failed: {e}")
            return f"Summary generation error: {e}"

    async def chat_copilot(self, messages: List[Dict[str, str]], context: str = "") -> str:
        """Interactive helper chat for Wingman with strict multiturn role alternation."""
        if not self.client:
            return "Gemini API key is not configured in config.yaml. Please set your GEMINI_API_KEY."

        merged_turns: List[Dict[str, str]] = []
        for m in messages:
            content = m.get("content", "").strip()
            if not content:
                continue
            role = "user" if m.get("role") == "user" else "model"
            if merged_turns and merged_turns[-1]["role"] == role:
                merged_turns[-1]["content"] += f"\n\n{content}"
            else:
                merged_turns.append({"role": role, "content": content})

        if not merged_turns:
            return "No messages provided."

        formatted_contents = [
            types.Content(
                role=turn["role"],
                parts=[types.Part.from_text(text=turn["content"])],
            )
            for turn in merged_turns
        ]

        try:
            system_instruction = f"""
You are CRACKER Co-Pilot, assisting a remote helper (Wingman) who is helping a candidate in a technical interview.
Recent interview context: {context if context else 'None'}
Give concise, sharp, high-yield technical guidance, code snippets, and interview advice.
"""
            response = self.client.models.generate_content(
                model=self.config.ai.model,
                contents=formatted_contents,
                config=types.GenerateContentConfig(
                    system_instruction=system_instruction,
                    temperature=0.5,
                ),
            )
            return response.text.strip()
        except Exception as e:
            return f"AI Error: {e}"

    async def analyze_screen(
        self,
        image_base64: str,
        mode: str = "coding",
        language: str = "python",
        context: str = "",
        sections: Optional[Dict[str, bool]] = None,
    ) -> Dict[str, Any]:
        """Multimodal Snap-to-AI: reads a screenshot of the Runner's screen and solves coding/theory questions."""
        default_coding_followups = [
            {"label": "Edge Cases", "prompt": "What edge cases could break this solution?"},
            {"label": "Optimize Space", "prompt": "Can we reduce extra space in this solution?"},
            {"label": "Dry Run Trace", "prompt": "Dry run this code on the example shown in the problem."},
        ]
        default_theory_followups = [
            {"label": "Trade-offs", "prompt": "What are the main trade-offs here?"},
            {"label": "Scale Bottleneck", "prompt": "Where are the bottlenecks at scale?"},
        ]

        raw_b64 = (image_base64 or "").strip()
        mime_type = "image/jpeg"
        if raw_b64.startswith("data:"):
            header, _, b64_part = raw_b64.partition(",")
            if "image/png" in header:
                mime_type = "image/png"
            elif "image/webp" in header:
                mime_type = "image/webp"
            raw_b64 = b64_part

        try:
            img_bytes = base64.b64decode(raw_b64)
        except Exception:
            img_bytes = b""

        if not img_bytes:
            return {"error": "Invalid screenshot image data", "answer": "Invalid screenshot image data."}

        if not self.client:
            if mode == "coding":
                return {
                    "detected_question": "Captured coding problem (configure Gemini API key in wingman/config.yaml)",
                    "approach": "1. Configure your Gemini API key to solve snapped screenshots automatically.",
                    "complexity_points": "1. Time Complexity: O(n)\n2. Space Complexity: O(1)",
                    "time_complexity": "O(n)",
                    "space_complexity": "O(1)",
                    "code": "def solve(nums):\n    return nums",
                    "explanation": "1. Add your Gemini API key in wingman/config.yaml to enable live Snap-to-AI vision.",
                    "follow_ups": default_coding_followups,
                }
            return {
                "answer": "Configure your Gemini API key in wingman/config.yaml to enable Snap-to-AI vision.",
                "short_answer": "Configure your Gemini API key in wingman/config.yaml to enable Snap-to-AI vision.",
                "detailed_explanation": "",
                "follow_ups": default_theory_followups,
            }

        current_prompts = db.get_system_prompts()
        image_part = types.Part.from_bytes(data=img_bytes, mime_type=mime_type)

        if mode == "coding":
            active_prompt = self.coding_prompt or current_prompts.get("coding", "")
            prompt = f"""
Inspect the attached screenshot from a live technical coding interview and solve the problem shown in {language}.
Recent interview speech context: {context if context else "None"}

STRICT RULES:
1. Extract the exact problem statement / function signature / constraints visible on screen.
2. ZERO COMMENTS and ZERO DOCSTRINGS in the code. Use natural human variable names (res, seen, left, right, curr, cnt, mp, ans, i, j).
3. Match the exact function/class signature if shown in the editor on screen.
4. Return STRICT JSON:
{{
  "detected_question": "Short 1-line summary of the coding problem visible on screen",
  "code": "Optimal clean code in {language} with zero comments/docstrings",
  "approach": "3 to 6 short numbered points (1., 2., 3., ...)",
  "time_complexity": "Tight Big-O time",
  "space_complexity": "Tight Big-O space",
  "complexity_points": "2 to 4 short numbered points explaining time and space complexity",
  "explanation": "3 to 6 numbered spoken points in natural Indian English, zero salutations",
  "follow_ups": [{{"label": "2-4 words", "prompt": "Specific follow-up about this code"}}]
}}
"""
            try:
                response = self.client.models.generate_content(
                    model=self.config.ai.fallback_model or self.config.ai.model,
                    contents=[image_part, prompt],
                    config=types.GenerateContentConfig(
                        system_instruction=active_prompt or "You are an experienced Indian software engineer assisting in a live coding interview.",
                        response_mime_type="application/json",
                        temperature=0.2,
                    ),
                )
                parsed = json.loads(response.text.strip())
                if parsed.get("code"):
                    parsed["code"] = strip_comments_and_docstrings(str(parsed["code"]), language)
                if parsed.get("explanation"):
                    parsed["explanation"] = _clean_spoken_salutation(str(parsed["explanation"]))
                parsed["follow_ups"] = _normalize_follow_ups(parsed.get("follow_ups"), default_coding_followups)
                return parsed
            except Exception as e:
                print(f"[Gemini Error] analyze_screen (coding) failed: {e}")
                return {
                    "detected_question": "Screenshot analysis failed",
                    "approach": f"1. Error analyzing screenshot: {e}",
                    "code": "",
                    "explanation": "1. Could not analyze screenshot right now.",
                    "follow_ups": default_coding_followups,
                }
        else:
            active_prompt = self.theory_prompt or current_prompts.get("theory", "")
            prompt = f"""
Inspect the attached screenshot from a live technical interview (system design diagram, architecture slide, code review, or theory question) and answer what is being asked.
Recent interview speech context: {context if context else "None"}

Return STRICT JSON:
{{
  "short_answer": "2 to 4 crisp spoken sentences in natural Indian English with zero salutations.",
  "detailed_explanation": "4 to 7 sentences explaining clearly with one simple example, zero salutations.",
  "follow_ups": [{{"label": "2-4 words", "prompt": "Specific follow-up question"}}]
}}
"""
            try:
                response = self.client.models.generate_content(
                    model=self.config.ai.model,
                    contents=[image_part, prompt],
                    config=types.GenerateContentConfig(
                        system_instruction=active_prompt or self.config.ai.system_prompt,
                        response_mime_type="application/json",
                        temperature=self.config.ai.temperature,
                    ),
                )
                parsed = json.loads(response.text.strip())
                short_ans = _clean_spoken_salutation(str(parsed.get("short_answer", "")).strip())
                detailed = _clean_spoken_salutation(str(parsed.get("detailed_explanation", "")).strip())
                return {
                    "answer": short_ans,
                    "short_answer": short_ans,
                    "detailed_explanation": detailed,
                    "follow_ups": _normalize_follow_ups(parsed.get("follow_ups"), default_theory_followups),
                }
            except Exception as e:
                print(f"[Gemini Error] analyze_screen (qa) failed: {e}")
                return {
                    "answer": f"Error analyzing screenshot: {e}",
                    "short_answer": f"Error analyzing screenshot: {e}",
                    "detailed_explanation": "",
                    "follow_ups": default_theory_followups,
                }


ai_assistant = GeminiAssistant()
