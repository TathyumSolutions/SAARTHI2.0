import os
import time
import requests
from datetime import datetime
from langchain_core.messages import SystemMessage, HumanMessage

# Import the exact stream manager your architecture uses
from app.services.stream_manager import stream_manager
from app.services.llm_call_logger import tracked_invoke, record_ollama_call
from app.services.model_routing_runtime import ollama_post
from app.services.ollama_fallback import run_with_fallback
from app.services.openai_models import is_openai_model_name, openai_chat_model
from app.services.user_messages import contact_admin_message

def answer_general_knowledge(
    user_query: str,
    model_name: str,
    custom_key: str,
    system_instructions: str,
    master_steps: list,
    session_id: str = "1",
    feedback_context: str = "",
) -> dict:
    """
    Standalone track runner that queries the LLM's world knowledge base.
    Pushes normal, accurate step states to stream_manager without RAG/Vector terminology.
    """
    print("🌐 Executing Standalone Track: GENERAL")
    session_id = str(session_id)

    # ===================================================================
    # HELPER FUNCTION FOR REAL-TIME STREAMING
    # ===================================================================
    def push_general_event(event_type, title, description):
        payload = {
            "event": event_type,
            "title": title,
            "description": description,
            "is_sql": False
        }
        if event_type == "start":
            master_steps.append(f"{title} - {description}")

        # Broadcast event to your UI layer via the stream manager
        stream_manager.push_step(session_id, payload, is_sql=False)
        time.sleep(0.3)  # Give frontend rendering engine time to execute animations

    # ===================================================================
    # STEP 1: REQUEST INITIALIZATION
    # ===================================================================
    push_general_event("start", "Your Question", f"\"{user_query}\"")
    push_general_event("complete", "Your Question", f"\"{user_query}\"")

    # ===================================================================
    # STEP 2: CLOCK & CONTEXT INJECTION
    # ===================================================================
    push_general_event("start", "Checking What I Already Know", "Checking what I already know to answer your question accurately.")

    # Fetch live system time dynamically right when the function is called
    live_now = datetime.now()
    current_date_context = (
        f"Today's Date: {live_now.strftime('%A, %B %d, %Y')}\n"
        f"Current Time: {live_now.strftime('%I:%M %p')}\n"
        f"Current Month: {live_now.strftime('%B')}\n"
        f"Current Year: {live_now.strftime('%Y')}"
    )

    # Compile full core system behavior instructions
    system_content = (
        "You are Saarthi AI, acting as a data analyst for this enterprise. "
        "Answer the user's question accurately using your general world knowledge.\n\n"
        f"REAL-TIME SYSTEM CLOCK CONTEXT:\n{current_date_context}\n\n"
        "Use this clock context to accurately answer any questions about today, the date, time, year, or month. "
        "Lead with the direct answer in a few sentences - concise, factual, to the point, no filler. "
        "If there's more depth worth surfacing that you're leaving out for brevity, end with a short "
        "offer such as 'Want more detail on this?' instead of including it all up front."
    )
    if system_instructions and system_instructions.strip():
        system_content += f"\n\n[CRITICAL PERSONA AND CUSTOM FORMATTING RULES]:\n{system_instructions}"
    if feedback_context:
        print(f"🧠 [FEEDBACK-DEBUG] [GENERAL] Using feedback context:\n{feedback_context}")
        system_content += (
            f"\n\n{feedback_context}\n\n"
            "That is feedback on how PAST similar questions were answered, not part of this "
            "question. It can be about anything - wrong facts, too much/too little detail, "
            "wrong tone, a wrong assumption, missing a caveat. If any of it is still relevant "
            "here, apply it to how you answer; ignore whatever doesn't apply to this question."
        )

    push_general_event("complete", "Checking What I Already Know", "I matched your question with the most relevant knowledge.")

    # ===================================================================
    # STEP 3: MODEL RESPONSE GENERATION
    # ===================================================================
    push_general_event("start", "Preparing Your Answer", f"Generating your answer with {model_name}.")
    final_answer = ""
    had_error = False

    try:
        # 1. Cloud Pre-configured Models
        if is_openai_model_name(model_name):
            openai_api_key = custom_key if custom_key else os.getenv("OPENAI_API_KEY")
            llm = openai_chat_model(model_name, temperature=0.3, api_key=openai_api_key)
            response = tracked_invoke(
                llm,
                [SystemMessage(content=system_content), HumanMessage(content=user_query)],
                purpose="general.answer", model_name=model_name, provider="openai",
                session_id=session_id,
            )
            final_answer = response.content

        # 2. Dynamic Custom Cloud API Providers
        elif str(model_name).startswith("api://"):
            actual_model = model_name.replace("api://", "").lower()
            messages = [SystemMessage(content=system_content), HumanMessage(content=user_query)]

            from app.services.llm_providers import resolve_dynamic_llm
            dynamic_llm = resolve_dynamic_llm(
                actual_model,
                custom_key,
                temperature=0.3,
                openai_fallback_key=os.getenv("OPENAI_API_KEY"),
                strict=True,
            )
            final_answer = tracked_invoke(
                dynamic_llm, messages,
                purpose="general.answer", model_name=actual_model,
                session_id=session_id,
            ).content

        # 3. Dynamic Local Ollama Runtime Containers
        elif str(model_name).startswith("ollama://") or model_name == "llama3":
            actual_model = model_name.replace("ollama://", "") if str(model_name).startswith("ollama://") else "llama3"
            ollama_prompt = f"{system_content}\n\nUSER QUESTION:\n{user_query}"

            def _call_ollama() -> str:
                _t0 = time.monotonic()
                response = ollama_post(
                    purpose="general.answer", url="http://ollama:11434/api/generate",
                    json={
                        "model": actual_model,
                        "prompt": ollama_prompt,
                        "stream": False,
                        "keep_alive": "30m",
                        "options": {
                            "temperature": 0.3,
                            "num_ctx": 8192,
                            "num_thread": 4
                        }
                    },
                    timeout=300
                )
                response.raise_for_status()
                response_json = response.json()
                final_answer = response_json.get("response", "").strip()
                record_ollama_call(
                    purpose="general.answer", model_name=actual_model,
                    prompt_text=ollama_prompt, response_json=response_json,
                    duration_ms=int((time.monotonic() - _t0) * 1000),
                    session_id=session_id,
                )
                return final_answer

            final_answer = run_with_fallback(_call_ollama, [SystemMessage(content=system_content), HumanMessage(content=user_query)], purpose="general.answer",
                                        local_model=actual_model, temperature=0.3)

        else:
            raise ValueError(f"Requested model target configuration error: '{model_name}'")

        push_general_event("complete", "Preparing Your Answer", f"Answer generated successfully through {model_name}.")

    except Exception as e:
        print(f"⚠️ General Service Track Exception: {e}")
        push_general_event("complete", "Preparing Your Answer", "The selected model could not be used with its current configuration.")
        had_error = True

    if not final_answer:
        had_error = True
        final_answer = contact_admin_message()

    # Close out execution lifecycle loop
    stream_manager.push_step(session_id, "DONE", is_sql=False)

    return {
        "answer": final_answer,
        "sql": None,
        "table": [],
        "chart": {},
        "insights": [],
        "error": had_error,
        "steps": master_steps,
        "chain_of_thought": master_steps
    }