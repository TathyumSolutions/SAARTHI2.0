# Saarthi Roadmap

Planned capabilities that are not yet part of the product. Each entry says what the feature is, why it matters, and its expected scope.

## 1. Follow-up queries

**What:** Let users ask follow-up questions that build on the previous answer in the same chat, e.g. "Show me last quarter's disbursements" → "Now split that by branch" → "Only the ones above ₹50 lakh".

**Why:** Today every question has to be self-contained, so users restate filters, time ranges and entities each time. Conversational refinement is how business users naturally explore data.

**Scope:**
- Keep a per-session conversation context: prior questions, the SQL/plan generated, the resolved entities, filters and time range.
- Rewrite each follow-up into a standalone question (or extend the previous query plan) before it reaches the SQL / document-retrieval pipeline.
- Resolve references such as "that", "those customers" and "same period last year".
- Show the interpreted standalone question to the user so they can see and correct how the follow-up was understood.
- Offer suggested follow-up questions under each answer.
- Allow users to clear the context or start a new thread.
- Apply the existing guardrails and role-based data access to the rewritten question, not only the raw follow-up text.

## 2. Speech-to-text (STT) — voice queries

**What:** Let users ask questions by voice from the chat screen, in addition to typing.

**Why:** Field and floor users (branch staff, plant supervisors) often can't type easily. Voice input also lowers the barrier for leadership users on mobile.

**Scope:**
- Microphone button in the chat input that records and transcribes speech into the query box. The user can review and edit the text before sending.
- Reuse the existing OpenAI transcription integration used for audio/video file ingestion (`app/services/ingestion/openai_media.py`, model `gpt-4o-transcribe`).
- Support Indian English and Hindi, including mixed Hindi-English (Hinglish) speech; evaluate other regional languages later.
- Domain vocabulary hints, such as product names, branch names, plant/line names and lending terms, to improve transcription accuracy.
- Record transcription calls in the LLM Calls log like every other model call.

## 3. Text-to-speech (TTS) — spoken answers

**What:** Read answers aloud on request.

**Why:** Completes the hands-free experience with STT and helps users on mobile or on the shop floor.

**Scope:**
- "Listen" button on each answer, plus an optional auto-read setting for voice-initiated questions.
- Speak a concise spoken summary rather than reading out tables or charts verbatim; keep the full answer visible on screen.
- Hindi and English voices, matching the language the question was asked in.
- Playback controls: play/pause, stop and speed.
- Record TTS calls in the LLM Calls log so they are covered by usage tracking and pricing.
