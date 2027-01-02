from app.services.model_routing_runtime import ollama_post, saved_credentials
import os
import nltk
import ssl
import time
import re
from app.services.ingestion import IngestionError, load_file
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_huggingface import HuggingFaceEmbeddings
from langchain_qdrant import QdrantVectorStore
from qdrant_client import QdrantClient
#from langchain_ollama import ChatOllama
from langchain_openai import ChatOpenAI
from langchain_core.messages import HumanMessage, SystemMessage
from app.services.llm_providers import resolve_ollama_endpoint
from dotenv import load_dotenv
import requests 
import json
from .rag_config import load_rag_config
from .llm_call_logger import tracked_invoke, record_ollama_call
from .ollama_fallback import run_with_fallback
from app.services.openai_models import (
    is_openai_configured, is_openai_model_name, openai_chat_model, openai_mini_model, openai_model,
)
#from .databridge_services import run_data_bridge_agent
try:
    from .databridge_services.langgraph_agent import run_data_bridge_agent
except Exception as e:
    run_data_bridge_agent = None
    print(f"⚠️ Optional databridge import failed: {e}")
from app.services.stream_manager import stream_manager
from app.services.user_messages import contact_admin_message

load_dotenv()


def _ollama_model_name(model_name: str):
    value = str(model_name or "")
    if value.startswith("ollama://"):
        return value.replace("ollama://", "", 1)
    try:
        from app.services.model_registry_service import MODELS_REGISTRY
        if MODELS_REGISTRY.get(value, {}).get("type") == "open_source":
            return value
    except Exception:
        pass
    return None


def _resolve_runtime_overrides(model_name: str, custom_key: str):
    key, base_url = saved_credentials(model_name)
    return custom_key or key, base_url

class LLMService:
    """Service for LLM provider interactions and RAG pipeline"""
    
    def __init__(self):
        self.rag_config = load_rag_config()

        # Initialize NLTK
        try:
            _create_unverified_https_context = ssl._create_unverified_context
        except AttributeError:
            pass
        else:
            ssl._create_default_https_context = _create_unverified_https_context

        # Initialize NLTK - only download the tokenizer data when it isn't
        # already present (baked into the image / persisted in the nltk_data
        # volume), so app startup doesn't hit the network every time.
        try:
            for resource in ('tokenizers/punkt', 'tokenizers/punkt_tab'):
                try:
                    nltk.data.find(resource)
                except LookupError:
                    nltk.download(resource.split('/')[-1])
        except Exception as e:
            print(f"NLTK Download Warning: {e}")
        # --- FIX ENDS HERE ---
    
        
        # Initialize Embeddings Model
        self.embeddings_model = HuggingFaceEmbeddings(
            model_name=self.rag_config["embedding"]["model"]
        )

        # Permanent Docker Config
        self.qdrant_url = self.rag_config["vector_store"]["url"]
        self.collection_name = self.rag_config["vector_store"]["collection_name"]

        self.openai_key = os.getenv("OPENAI_API_KEY")
        # ChatOpenAI refuses to even construct without a key, which stopped
        # the whole app from starting when only local (Ollama) models or
        # per-model keys are used. A placeholder lets it start; these
        # clients still fail with a clear 401 if called without a real key.
        _openai_key_or_placeholder = self.openai_key or "not-configured"

        # Clients for the GPT models set in .env; empty when none is set, so
        # the app still starts for users who only run other providers.
        self.models = {}
        if is_openai_configured():
            self.models = {
                name: openai_chat_model(
                    name,
                    temperature=self.rag_config["generation"]["temperature"],
                    api_key=_openai_key_or_placeholder,
                )
                for name in (openai_mini_model(), openai_model())
            }

        # Permanent Docker Config for Ollama (Direct API)
        self.ollama_config = {
            "type": "ollama",
            "url": "http://ollama:11434/api/generate",
            "model": "phi3:mini",
            "max_tokens": self.rag_config["generation"]["max_tokens"],
            "temperature": self.rag_config["generation"]["temperature"],
            "timeout": self.rag_config["generation"]["timeout_seconds"],
            "num_ctx": self.rag_config["generation"]["ollama_context_window"]
        }

    #     BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    #     schema_path = os.path.join(BASE_DIR, 'databridge_services', 'sap_schema_with_sap_comments.json')
        
    #     try:
    #         with open(schema_path, 'r') as f:
    #             self.schema_data = json.load(f)
            
    #         # Pre-compile human-readable string version for LLM context fallback
    #         tables_dict = self.schema_data.get("tables", self.schema_data)
            
    #         schema_lines = []
    #         for table_name, table_info in tables_dict.items():
    #             cols_dict = table_info.get("columns", {})
    #             cols_list = list(cols_dict.keys())
    #             schema_lines.append(f"Table '{table_name}': columns = {', '.join(cols_list)}")
            
    #         self.schema_str = "\n".join(schema_lines)
    #         print("✅ Schema loaded successfully into LLMService memory")
    #     except Exception as e:
    #         print(f"⚠️ Schema loading failed: {e}")
    #         self.schema_data = {}
    #         self.schema_str = "No schema available"


    #     # ============================================
    #     # PREBUILD LOOKUP KEYWORDS FOR FAST HEURISTICS
    #     # ============================================
    #     self.schema_keywords = self.build_schema_keywords()
    #     print(f"✅ Loaded {len(self.schema_keywords)} quick-lookup schema tokens")

    #     self.sql_patterns = {
    #         "list", "show", "count", "total", "find", "fetch", 
    #         "display", "records", "entries", "all", "how many", 
    #         "top", "highest", "lowest", "average", "sum"
    #     }

    # # --- Fast Lookup Helper Methods ---
    
    # def build_schema_keywords(self):
    #     keywords = set()
    #     # Safe handling for the "tables" wrapper key in your schema JSON layout
    #     tables_dict = self.schema_data.get("tables", self.schema_data)
        
    #     for table_name, table_info in tables_dict.items():
    #         keywords.add(str(table_name).lower())
            
    #         # Extract nested keys from inside the columns dictionary block
    #         cols_dict = table_info.get("columns", {})
    #         if isinstance(cols_dict, dict):
    #             for col_name in cols_dict.keys():
    #                 keywords.add(str(col_name).lower())
    #                 # Split column names containing underscores to capture separate words
    #                 if "_" in col_name:
    #                     keywords.update(col_name.lower().split("_"))
                        
    #     keywords = {kw.strip() for kw in keywords if len(kw.strip()) > 1}
    #     return keywords

    

    # def fast_sql_check(self, user_query):
    #     clean_query = re.sub(r'[^\w\s]', ' ', user_query.lower())
    #     query_words = set(clean_query.split())
    #     matched_keywords = query_words.intersection(self.schema_keywords)
    #     return list(matched_keywords)

    # def has_sql_intent(self, user_query):
    #     query_lower = user_query.lower()
    #     return any(pattern in query_lower for pattern in self.sql_patterns)   

    # --- Placeholder Functions (Kept exactly as requested) ---
    def generate_sql(self, natural_language_query, database_schema):
        pass
    
    def chat_completion(self, messages, model_config):
        pass
    
    def generate_insights(self, data, context):
        pass
    
    def validate_sql(self, sql_query, database_schema):
        pass

    def _table_to_markdown(self, rows):
        """Turns a list-of-rows table into a clean markdown table string."""
        if not rows:
            return ""
        header = rows[0]
        lines = ["| " + " | ".join(str(c or "") for c in header) + " |"]
        lines.append("|" + "|".join(["---"] * len(header)) + "|")
        for row in rows[1:]:
            lines.append("| " + " | ".join(str(c or "") for c in row) + " |")
        return "\n".join(lines)

    def _extract_pdf_tables(self, file_path, document_code):
        import pdfplumber
        from langchain_core.documents import Document
        import uuid

        table_cfg = self.rag_config["chunking"]["table"]
        chunks = []
        try:
            with pdfplumber.open(file_path) as pdf:
                for page_num, page in enumerate(pdf.pages):
                    for table_index, table in enumerate(page.extract_tables()):
                        if not table or len(table) < 2:
                            continue
                        table_id = f"{document_code}_table_p{page_num}_{table_index}_{uuid.uuid4().hex[:6]}"
                        header, body_rows = table[0], table[1:]
                        if len(body_rows) <= table_cfg["keep_whole_if_under_rows"]:
                            chunks.append(Document(
                                page_content=self._table_to_markdown(table),
                                metadata={"document_code": document_code, "table_id": table_id,
                                          "source": "pdf_table", "chunk_type": "table", "page": page_num}
                            ))
                        else:
                            group_size = table_cfg["keep_whole_if_under_rows"]
                            for i in range(0, len(body_rows), group_size):
                                group = body_rows[i:i + group_size]
                                piece_rows = ([header] + group) if table_cfg["repeat_headers_on_split"] else group
                                chunks.append(Document(
                                    page_content=self._table_to_markdown(piece_rows),
                                    metadata={"document_code": document_code, "table_id": table_id,
                                              "source": "pdf_table", "chunk_type": "table", "page": page_num}
                                ))
        except Exception as e:
            print(f"⚠️ [RAG] Could not extract PDF tables from {file_path}: {e}")
        return chunks

    def _extract_docx_tables(self, file_path, document_code):
        from docx import Document as DocxDocument
        from langchain_core.documents import Document
        import uuid

        table_cfg = self.rag_config["chunking"]["table"]
        chunks = []
        try:
            doc = DocxDocument(file_path)
            for table_index, table in enumerate(doc.tables):
                rows = [[cell.text for cell in row.cells] for row in table.rows]
                if len(rows) < 2:
                    continue
                table_id = f"{document_code}_table_{table_index}_{uuid.uuid4().hex[:6]}"
                header, body_rows = rows[0], rows[1:]
                if len(body_rows) <= table_cfg["keep_whole_if_under_rows"]:
                    chunks.append(Document(
                        page_content=self._table_to_markdown(rows),
                        metadata={"document_code": document_code, "table_id": table_id, "source": "docx_table", "chunk_type": "table"}
                    ))
                else:
                    group_size = table_cfg["keep_whole_if_under_rows"]
                    for i in range(0, len(body_rows), group_size):
                        group = body_rows[i:i + group_size]
                        piece_rows = ([header] + group) if table_cfg["repeat_headers_on_split"] else group
                        chunks.append(Document(
                            page_content=self._table_to_markdown(piece_rows),
                            metadata={"document_code": document_code, "table_id": table_id, "source": "docx_table", "chunk_type": "table"}
                        ))
        except Exception as e:
            print(f"⚠️ [RAG] Could not extract DOCX tables from {file_path}: {e}")
        return chunks

    def _extract_docx_images(self, file_path, document_code):
        from docx import Document as DocxDocument
        from langchain_core.documents import Document
        import base64
        import uuid

        image_cfg = self.rag_config["ingestion"]["images"]
        chunks = []
        try:
            doc = DocxDocument(file_path)
            image_parts = getattr(getattr(doc, "part", None), "package", None)
            image_parts = getattr(image_parts, "image_parts", []) or []

            for img_index, image_part in enumerate(image_parts):
                image_bytes = getattr(image_part, "blob", None)
                if not image_bytes:
                    continue

                if len(image_bytes) < image_cfg["min_image_size_bytes"]:
                    continue

                content_type = (getattr(image_part, "content_type", "image/png") or "image/png").lower()
                image_ext = content_type.split("/")[-1] if "/" in content_type else "png"
                if not image_ext:
                    image_ext = "png"

                b64_image = base64.b64encode(image_bytes).decode("utf-8")
                caption = self._caption_image(b64_image, image_ext)
                if caption:
                    image_id = f"{document_code}_image_{img_index}_{uuid.uuid4().hex[:6]}"
                    chunks.append(Document(
                        page_content=caption,
                        metadata={
                            "document_code": document_code,
                            "image_id": image_id,
                            "source": "docx_image",
                            "chunk_type": "image"
                        }
                    ))
        except Exception as e:
            print(f"⚠️ [RAG] Could not extract DOCX images from {file_path}: {e}")
            return []

        return chunks

    def _extract_pdf_images(self, file_path, document_code):
        import fitz
        import base64
        from langchain_core.documents import Document
        import uuid

        image_cfg = self.rag_config["ingestion"]["images"]
        chunks = []
        try:
            pdf_doc = fitz.open(file_path)
            for page_num in range(len(pdf_doc)):
                page = pdf_doc[page_num]
                for img_index, img in enumerate(page.get_images(full=True)):
                    xref = img[0]
                    base_image = pdf_doc.extract_image(xref)
                    image_bytes = base_image["image"]
                    if len(image_bytes) < image_cfg["min_image_size_bytes"]:
                        continue
                    b64_image = base64.b64encode(image_bytes).decode("utf-8")
                    caption = self._caption_image(b64_image, base_image["ext"])
                    if caption:
                        image_id = f"{document_code}_image_p{page_num}_{img_index}_{uuid.uuid4().hex[:6]}"
                        chunks.append(Document(
                            page_content=caption,
                            metadata={"document_code": document_code, "image_id": image_id,
                                      "source": "pdf_image", "chunk_type": "image", "page": page_num}
                        ))
            pdf_doc.close()
        except Exception as e:
            print(f"⚠️ [RAG] Could not extract PDF images from {file_path}: {e}")
        return chunks

    def _caption_image(self, b64_image, image_ext):
        try:
            vision_model = openai_mini_model()
            vision_llm = openai_chat_model(vision_model, temperature=self.rag_config["generation"]["temperature"], api_key=os.getenv("OPENAI_API_KEY"))
            message = HumanMessage(content=[
                {"type": "text", "text": "Describe this image in 2-3 sentences, focusing on any data, numbers, chart values, or important details a business user would need to know."},
                {"type": "image_url", "image_url": {"url": f"data:image/{image_ext};base64,{b64_image}"}}
            ])
            response = tracked_invoke(vision_llm, [message], purpose="rag.image_caption", model_name=vision_model, provider="openai")
            return response.content.strip()
        except Exception as e:
            print(f"⚠️ [RAG] Could not caption image: {e}")
            return None

    def _generate_hyde_document(self, query):
        """Writes a short hypothetical answer to search with, instead of the raw question."""
        try:
            hyde_model = self.rag_config["retrieval"]["hyde"].get("model") or openai_mini_model()
            hyde_llm = openai_chat_model(hyde_model, temperature=0.3, api_key=os.getenv("OPENAI_API_KEY"))
            prompt = (
                "Write a short, plausible-sounding paragraph that could be the answer to "
                "this question. It does not need to be factually correct - it only needs "
                "to read like a real document that would contain the answer. Do not "
                "include any disclaimers, just write the paragraph.\n\n"
                f"Question: {query}"
            )
            response = tracked_invoke(
                hyde_llm, [HumanMessage(content=prompt)],
                purpose="rag.hyde", model_name=hyde_model, provider="openai",
            )
            return response.content.strip()
        except Exception as e:
            print(f"⚠️ [RAG] HyDE generation failed, using raw query instead: {e}")
            return query

    def _generate_query_variations(self, query):
        """Asks the LLM to reword the question a few different ways, for multi-query retrieval."""
        mq_cfg = self.rag_config["retrieval"]["multi_query"]
        try:
            mq_model = mq_cfg.get("model") or openai_mini_model()
            mq_llm = openai_chat_model(mq_model, temperature=0.5, api_key=os.getenv("OPENAI_API_KEY"))
            prompt = (
                f"Reword this question {mq_cfg['num_variations']} different ways, keeping "
                "the same meaning. Return only the numbered list, nothing else.\n\n"
                f"Question: {query}"
            )
            response = tracked_invoke(
                mq_llm, [HumanMessage(content=prompt)],
                purpose="rag.multi_query", model_name=mq_model, provider="openai",
            )
            lines = [l.strip() for l in response.content.strip().split("\n") if l.strip()]
            cleaned = []
            for line in lines:
                line = re.sub(r'^[\d\.\)\-\s]+', '', line).strip()
                if line:
                    cleaned.append(line)
            return cleaned[:mq_cfg["num_variations"]]
        except Exception as e:
            print(f"⚠️ [RAG] Multi-query generation failed, using original query only: {e}")
            return []

    def _merge_and_dedupe_docs(self, doc_lists):
        """Combines results from multiple searches, dropping exact duplicate chunk content."""
        seen = set()
        merged = []
        for docs in doc_lists:
            for doc in docs:
                key = doc.page_content.strip()
                if key not in seen:
                    seen.add(key)
                    merged.append(doc)
        return merged

    # --- Core Processing Logic ---

    def process_to_embeddings(self, file_path, document_code=None, extra_metadata=None):
        """
        Loads document, creates chunks, generates embeddings, and stores in Qdrant.

        extra_metadata: added to every chunk's metadata alongside
        document_code - e.g. {"scope": "session_local", "chat_session_id":
        ...} for a file attached in a chat (see
        app/services/session_resource_service.py). Retrieval itself is
        still scoped by document_code (see answer_from_docs); these just
        keep each chunk self-describing.
        """
        if not os.path.exists(file_path):
            return {"error": f"File not found at {file_path}"}

        ext = os.path.splitext(file_path)[-1].lower()
        
        try:
            # 1. Load the file as text, with the loader for its file family
            # (documents, images, audio, video, email) - see app/services/ingestion.
            documents = load_file(file_path, self.rag_config)

            # Content-aware summary of what this document actually covers -
            # shown as its MetaMind summary in the Knowledge Base Details
            # popup, so a user (or the AI router) can tell what's inside
            # without opening it. Generated once here, from the full loaded
            # text, rather than on every router config regen (see
            # automated_metamind.py's introspect_qdrant, which only counts
            # chunks - it has no access to their text and regenerates too
            # often to re-summarize on every run).
            content_summary = self._summarize_document_topics(documents)

            # Extract tables and images separately, gated by rag_config.yaml so this
            # is a no-op until those settings are turned on.
            # NOTE: the normal text loader above will still also pull table content
            # as garbled plain text - some duplication is expected, not a bug.
            table_chunks = []
            if self.rag_config["chunking"]["table"]["enabled"]:
                if ext == ".pdf":
                    table_chunks = self._extract_pdf_tables(file_path, document_code)
                elif ext in [".docx", ".doc"]:
                    table_chunks = self._extract_docx_tables(file_path, document_code)

            image_chunks = []
            images_cfg = self.rag_config["ingestion"]["images"]
            if ext == ".pdf" and images_cfg.get("extract_from_pdf"):
                image_chunks = self._extract_pdf_images(file_path, document_code)
            elif ext in [".docx", ".doc"] and images_cfg.get("extract_from_docx"):
                if ext == ".doc":
                    print("⚠️ [RAG] Image extraction not supported for legacy .doc format, only .docx")
                else:
                    image_chunks = self._extract_docx_images(file_path, document_code)

            # 2. Chunking
            text_splitter = RecursiveCharacterTextSplitter(
                chunk_size=self.rag_config["chunking"]["chunk_size"],
                chunk_overlap=self.rag_config["chunking"]["chunk_overlap"]
            )
            chunks = text_splitter.split_documents(documents)

            # Add metadata to identify chunks by document code
            for chunk in chunks:
                chunk.metadata["document_code"] = document_code
                chunk.metadata.setdefault("chunk_type", "text")

            chunks.extend(table_chunks)
            chunks.extend(image_chunks)

            for chunk in chunks:
                chunk.metadata.update(extra_metadata or {})

            # 3. Store in Qdrant Vector Database
            # Processing a document again replaces its pieces: the old ones
            # go first, so search never returns the same text twice. Done
            # only now, after the file was read, so a failed re-read keeps
            # the pieces that were there.
            if document_code:
                try:
                    self.delete_document_vectors(document_code)
                except Exception as e:  # e.g. the collection does not exist yet
                    print(f"⚠️ [RAG] Could not clear old pieces of {document_code}: {e}")
            # This handles both embedding and storage in one go
            QdrantVectorStore.from_documents(
                documents=chunks,
                embedding=self.embeddings_model,
                url=self.qdrant_url,
                collection_name=self.collection_name,
                force_recreate=False
            )
            
            # Return the exact success message for your frontend
            return {
                "status": "success",
                "message": "Embeddings are stored in vector database successfully",
                "chunk_count": len(chunks),
                "content_summary": content_summary,
            }

        except IngestionError as e:
            return {"error": str(e)}
        except Exception as e:
            return {"error": f"Processing failed: {str(e)}"}

    def delete_document_vectors(self, document_code):
        """Remove every chunk tagged with this document_code from Qdrant -
        the single source of truth for purging a file's embeddings, so any
        code path that deletes a FileResource can call this instead of
        re-implementing the filter."""
        from qdrant_client.http import models as qmodels

        client = QdrantClient(url=self.qdrant_url)
        client.delete(
            collection_name=self.collection_name,
            points_selector=qmodels.FilterSelector(
                filter=qmodels.Filter(
                    must=[
                        qmodels.FieldCondition(
                            key="metadata.document_code",
                            match=qmodels.MatchValue(value=document_code),
                        )
                    ]
                )
            ),
        )

    def _summarize_document_topics(self, documents):
        """
        Short, plain-language summary of what a document actually covers -
        key topics/sections, not just its filename or file type. Returns
        None (rather than raising) on empty content or an LLM failure, so a
        summary hiccup never blocks the embeddings pipeline it's riding
        alongside.
        """
        combined_text = "\n\n".join(d.page_content for d in documents if d.page_content).strip()
        if not combined_text:
            return None
        try:
            summary_model = openai_mini_model()
            llm = openai_chat_model(summary_model, temperature=0.2, api_key=os.getenv("OPENAI_API_KEY"))
            response = tracked_invoke(
                llm,
                [
                    SystemMessage(content="You write short, plain-language summaries of business documents for a knowledge base index."),
                    HumanMessage(content=(
                        "Summarize what this document covers in 2-4 sentences, focused on the key "
                        "topics, sections, or subject matter someone would search for. Skip generic "
                        "filler like \"This document discusses\" - just the substance.\n\n"
                        f"Document content:\n{combined_text[:8000]}"
                    )),
                ],
                purpose="rag.document_summary", model_name=summary_model, provider="openai",
            )
            return (response.content or "").strip() or None
        except Exception as e:
            print(f"⚠️ [RAG] Could not generate content summary: {e}")
            return None

    
    # def perform_intent_analysis(self, user_query, model_name, custom_key):
    #     """Helper to handle Step 2 intent analysis dynamically."""
    #     analysis_prompt = f"Describe the analysis of this query in one short sentence: '{user_query}'. Output only the sentence."
        
    #     try:
    #         # Check if it's one of your pre-configured GPT models
    #         if model_name in self.models:
    #             messages = [HumanMessage(content=analysis_prompt)]
    #             return self.models[model_name].invoke(messages).content.strip()
            
    #         # Logic for other providers (Claude, Gemini, etc.) would go here...
    #         # ... (same logic as the snippet I provided earlier)
            
    #     except Exception:
    #         return "Analyzing natural language inquiry for document matching modules."
        
    # def perform_intent_analysis(self, user_query, model_name, custom_key):
    #     """Helper to handle Step 2 intent analysis dynamically."""
    #     analysis_prompt = f"Describe the analysis of this query in one short sentence: '{user_query}'. Output only the sentence."
    #     messages = [HumanMessage(content=analysis_prompt)]
        
    #     try:
    #         # 1. Check if the model_name is one of your pre-configured GPT models
    #         if model_name in self.models:
    #             # If a custom_key is provided, we override the default key for this specific call
    #             if custom_key:
    #                 # Temporary instance with the custom key
    #                 temp_llm = ChatOpenAI(model=model_name, temperature=0, openai_api_key=custom_key)
    #                 return temp_llm.invoke(messages).content.strip()
                
    #             # Otherwise, use the pre-initialized model
    #             return self.models[model_name].invoke(messages).content.strip()
            
    #         # 2. If it's not a pre-configured model, it returns the default
    #         return "Analyzing natural language inquiry for document matching modules."
            
    #     except Exception as e:
    #         print(f"Analysis Error: {e}")
    #         return "Analyzing natural language inquiry for document matching modules."    

    def answer_from_docs(self, user_query, model_name,session_id=1,custom_key='',system_instructions='',user_id=None,feedback_context='',hint_document_codes=None,chat_session_id=None):
        """
        Retrieves relevant chunks from Qdrant and updates the live steps
        using the new structured event payload layout. Retrieval is scoped
        to documents visible to user_id (their own uploads plus anything
        granted via Resource Mapping) so one user's answers never surface
        content from a document another user never shared with them.

        hint_document_codes: document_code(s) the router already identified
        from the FILES metadata (router_service.py's search_documents tool
        call) as relevant to this question. Narrows retrieval to just those
        documents when the hint is non-empty AND every hinted code is
        actually visible to this user - the visibility check runs first and
        is never widened by the hint, so a wrong or stale hint can only
        narrow retrieval, never leak a document this user can't see.
        """
        rag_chain_of_thought = []
        session_id = str(session_id)

        qdrant_filter = None
        if user_id is not None:
            from app.services.automated_metamind import visible_document_codes
            doc_codes = visible_document_codes(user_id, chat_session_id)
            if not doc_codes:
                stream_manager.push_step(session_id, "DONE", is_sql=False)
                return {
                    "answer": contact_admin_message("your uploaded files"),
                    "error": True,
                    "sql": None,
                    "table": [],
                    "chart": {},
                    "rag_chain_of_thought": rag_chain_of_thought
                }
            if hint_document_codes:
                hinted_and_visible = [c for c in hint_document_codes if c in doc_codes]
                if hinted_and_visible:
                    doc_codes = hinted_and_visible
            from qdrant_client.http import models as qmodels
            qdrant_filter = qmodels.Filter(
                must=[
                    qmodels.FieldCondition(
                        key="metadata.document_code",
                        match=qmodels.MatchAny(any=doc_codes),
                    )
                ]
            )
        
        # ========================================================
       
        # HELPER FUNCTION TO STREAM DICTIONARY OBJECTS TO THE NEW UI
        # ========================================================
        def push_rag_event(event_type, title, description):
            payload = {
                "event": event_type,
                "title": title,
                "description": description,
                "is_sql": False
            }

            if event_type == "start":
                rag_chain_of_thought.append(f"{title} - {description}")
            
            # Pushes the required map data structure down to StepStreamManager
            stream_manager.push_step(session_id, payload, is_sql=False)
            time.sleep(0.3) # Give frontend rendering engine time to execute animations
        
        # ========================================================

        try:
            # ========================================================
            # STEP 1: INQUIRY RECEIVED
            # ========================================================
            push_rag_event("start", "Your Question", f"\"{user_query}\"")
            push_rag_event("complete", "Your Question", f"\"{user_query}\"")
           
            # Old implementation: stream_manager.push_step(session_id, "Step 1: Document Query Parsing...", False)
            push_rag_event("start", "Understanding What You Need", "Reviewing your question to identify the right information to look up.")
            # --- CODE CHANGE END ---
            
            client = QdrantClient(url=self.qdrant_url)
            vector_store = QdrantVectorStore(
                client=client,
                collection_name=self.collection_name,
                embedding=self.embeddings_model
            )
            
            # --- CODE CHANGE START ---
            push_rag_event("complete", "Understanding What You Need", "I understood your request and prepared the search.")
            # --- CODE CHANGE END ---

            # ========================================================
            # STEP 2: INTENT ANALYSIS
            # ========================================================

            # push_rag_event("start", "Context Intent Analysis", "Analyzing...")
            # analysis_text = self.perform_intent_analysis(user_query, model_name, custom_key)
            # push_rag_event("complete", "Context Intent Analysis", analysis_text)
            # --- CODE CHANGE START ---
            # ========================================================
            # STEP 2: INTENT ANALYSIS
            # ========================================================
            push_rag_event("start", "Matching the Right Data Source", "Deciding which of your uploaded documents are most relevant.")
            
            analysis_prompt = f"Describe the analysis of this query in one short sentence: '{user_query}'. Output only the sentence."
            
            try:
                # 1. CLOUD OPENAI INSTANCES FROM THE DICTIONARY
                if model_name in self.models:
                    messages = [HumanMessage(content=analysis_prompt)]
                    ai_response = tracked_invoke(
                        self.models[model_name], messages,
                        purpose="rag.intent_analysis", model_name=model_name, provider="openai",
                        user_id=user_id, session_id=session_id,
                    )
                    analysis_text = ai_response.content.strip()

                # 2. DYNAMIC CUSTOM API ROUTING (Claude, Gemini, DeepSeek, etc.)
                elif str(model_name).startswith("api://"):
                    actual_model = model_name.replace("api://", "").lower()
                    messages = [HumanMessage(content=analysis_prompt)]
                    runtime_key, runtime_base_url = _resolve_runtime_overrides(model_name, custom_key)
                    
                    if runtime_base_url:
                        dynamic_llm = ChatOpenAI(
                            model=actual_model,
                            temperature=self.rag_config["generation"]["temperature"],
                            openai_api_key=runtime_key if runtime_key else os.getenv("OPENAI_API_KEY", "placeholder-key"),
                            openai_api_base=runtime_base_url,
                        )
                    elif "claude" in actual_model:
                        from langchain_anthropic import ChatAnthropic
                        dynamic_llm = ChatAnthropic(
                            model=actual_model,
                            temperature=self.rag_config["generation"]["temperature"],
                            anthropic_api_key=runtime_key if runtime_key else os.getenv("ANTHROPIC_API_KEY")
                        )
                    elif "gemini" in actual_model:
                        from langchain_google_genai import ChatGoogleGenerativeAI
                        dynamic_llm = ChatGoogleGenerativeAI(
                            model=actual_model,
                            temperature=self.rag_config["generation"]["temperature"],
                            google_api_key=runtime_key if runtime_key else os.getenv("GOOGLE_API_KEY")
                        )
                    elif "deepseek" in actual_model:
                        dynamic_llm = ChatOpenAI(
                            model=actual_model,
                            temperature=self.rag_config["generation"]["temperature"],
                            openai_api_key=runtime_key if runtime_key else os.getenv("DEEPSEEK_API_KEY"),
                            openai_api_base="https://api.deepseek.com/v1"
                        )
                    else:  # Custom GPT models
                        dynamic_llm = openai_chat_model(
                            actual_model,
                            temperature=self.rag_config["generation"]["temperature"],
                            api_key=runtime_key if runtime_key else self.openai_key
                        )
                    
                    ai_response = tracked_invoke(
                        dynamic_llm, messages, purpose="rag.intent_analysis", model_name=actual_model,
                        user_id=user_id, session_id=session_id,
                    )
                    analysis_text = ai_response.content.strip()

                # 3. DYNAMIC OLLAMA ROUTING
                elif _ollama_model_name(model_name) or model_name == "llama3":
                    actual_model = _ollama_model_name(model_name) or "llama3"
                    _, runtime_base_url = _resolve_runtime_overrides(model_name, custom_key)
                    # Prompt payload below - normalise a stored /api/chat URL.
                    ollama_url = (
                        resolve_ollama_endpoint(runtime_base_url, "generate")
                        if runtime_base_url else self.ollama_config["url"]
                    )
                    cot_payload = {
                        "model": actual_model,
                        "prompt": analysis_prompt,
                        "stream": False,
                        "options": {"temperature": self.ollama_config["temperature"]}
                    }
                    def _call_ollama() -> str:
                        _t0 = time.monotonic()
                        cot_res = ollama_post(ollama_url, json=cot_payload, timeout=60,
                                              purpose="rag.intent_analysis", user_id=user_id)
                        cot_res.raise_for_status()
                        record_ollama_call(
                            purpose="rag.intent_analysis", model_name=actual_model, prompt_text=analysis_prompt,
                            response_json=cot_res.json(), duration_ms=int((time.monotonic() - _t0) * 1000),
                            user_id=user_id, session_id=session_id,
                        )
                        return cot_res.json().get("response", "").strip()

                    analysis_text = run_with_fallback(_call_ollama, analysis_prompt, purpose="rag.analysis",
                                                      local_model=actual_model)
                
                else:
                    analysis_text = "Analyzing natural language inquiry for document matching modules."

            except Exception as e:
                print(f"⚠️ Step 2 Dynamic Analysis Fallback Trace: {e}")
                analysis_text = "Analyzing natural language inquiry for document matching modules."
            
            push_rag_event("complete", "Matching the Right Data Source", analysis_text)

            #################################################
            # push_rag_event("start", "Context Intent Analysis", "Querying local LLM instance for contextual definition profiles...")
            # # --- CODE CHANGE END ---
            # try:
            #      cot_payload = {
            #         "model": self.ollama_config["model"],
            #         "prompt": f"Describe the analysis of this query in one short sentence: '{user_query}'. Output only the sentence.",
            #         "stream": False,
            #          "options": {"temperature": self.ollama_config["temperature"]}
            #     }
            #      cot_res = requests.post(self.ollama_config["url"], json=cot_payload, timeout=300)
            #      analysis_text = cot_res.json().get("response", "Analyzing document index for relevant parameters.").strip()
            # except Exception:
            #      analysis_text = "Analyzing natural language inquiry for document matching modules."
            
            # # # --- CODE CHANGE START ---
            # push_rag_event("complete", "Context Intent Analysis", analysis_text)
            # # --- CODE CHANGE END ---

            # ========================================================
            # STEP 3: KNOWLEDGE BASE RETRIEVAL
            # ========================================================
            # --- CODE CHANGE START ---
            push_rag_event("start", "Finding Relevant Documents", "Searching your documents for the most useful sections.")
            # --- CODE CHANGE END ---
            
            retrieval_cfg = self.rag_config["retrieval"]
            search_queries = [user_query]

            if retrieval_cfg["multi_query"]["enabled"]:
                search_queries.extend(self._generate_query_variations(user_query))

            if retrieval_cfg["hyde"]["enabled"]:
                search_queries = [self._generate_hyde_document(q) for q in search_queries]

            if len(search_queries) > 1:
                doc_lists = [vector_store.similarity_search(q, k=retrieval_cfg["top_k"], filter=qdrant_filter) for q in search_queries]
                docs = self._merge_and_dedupe_docs(doc_lists)
            else:
                docs = vector_store.similarity_search(search_queries[0], k=retrieval_cfg["top_k"], filter=qdrant_filter)
            context_text = "\n\n".join([doc.page_content for doc in docs])
            
            retrieval_msg = f"Found {len(docs)} relevant sections in your documents."
            
            # --- CODE CHANGE START ---
            push_rag_event("complete", "Finding Relevant Documents", retrieval_msg)
            # --- CODE CHANGE END ---

            if not context_text:
                stream_manager.push_step(session_id, "DONE", is_sql=False)
                return {
                    "answer": contact_admin_message("your uploaded files"),
                    "error": True,
                    "sql": None,
                    "table": [],
                    "chart": {},
                    "rag_chain_of_thought": rag_chain_of_thought
                }

            # ========================================================
            # STEP 4: RESPONSE SYNTHESIS
            # ========================================================
            # --- CODE CHANGE START ---
            push_rag_event("start", "Preparing Your Answer", f"Drafting your answer using {model_name} and the selected document sections.")
            # --- CODE CHANGE END ---

            system_prompt = (
                "You are Saarthi AI, acting as a data analyst. Answer the user's "
                "question using ONLY the following context. If the answer is not "
                "in the context, politely say you don't know based on the "
                "documents.\n\n"
                "Report the answer the way an analyst would: lead with the direct "
                "answer in a few sentences, specific and to the point, no filler. "
                "Don't front-load every supporting detail from the context - if "
                "there's more worth surfacing, end with a short offer such as "
                "'Want more detail on this?' instead of including it all.\n\n"
                f"CONTEXT:\n{context_text}"
            )
            if system_instructions.strip():
                system_prompt += f"\n\n[CRITICAL PERSONA AND CUSTOM FORMATTING RULES]:\n{system_instructions}"
            if feedback_context:
                print(f"🧠 [FEEDBACK-DEBUG] [FILES] Using feedback context:\n{feedback_context}")
                system_prompt += (
                    f"\n\n{feedback_context}\n\n"
                    "That is feedback on how PAST similar questions were answered, not part of "
                    "this question. It can be about anything - missed context, wrong section "
                    "cited, wrong tone, too much/too little detail. If any of it is still "
                    "relevant here, apply it; ignore whatever doesn't apply to this question."
                )

            if _ollama_model_name(model_name) or model_name == "llama3":
                actual_model = _ollama_model_name(model_name) or "llama3"
                print(f"🦙 Routing payload to local Ollama [{actual_model}] container layer...")
                ollama_prompt = f"{system_prompt}\n\nUSER QUESTION:\n{user_query}"
                
                def _call_ollama() -> str:
                    _t0 = time.monotonic()
                    response = ollama_post(
                        self.ollama_config["url"], purpose="rag.answer", user_id=user_id,
                        json={
                            "model": actual_model,
                            "prompt": ollama_prompt,
                            "stream": False,
                            "keep_alive": "30m",
                            "options": {
                                "temperature": self.ollama_config["temperature"],
                                "num_ctx": self.ollama_config["num_ctx"],
                                "num_thread": 4
                            }
                        },
                        timeout=self.ollama_config["timeout"]
                    )
                    response.raise_for_status()
                    response_json = response.json()
                    final_answer = response_json.get("response", "").strip()
                    record_ollama_call(
                        purpose="rag.answer", model_name=actual_model,
                        prompt_text=ollama_prompt, response_json=response_json,
                        duration_ms=int((time.monotonic() - _t0) * 1000),
                        user_id=user_id, session_id=session_id,
                    )
                    return final_answer

                final_answer = run_with_fallback(_call_ollama, ollama_prompt, purpose="rag.answer",
                                            local_model=actual_model)

            elif is_openai_model_name(model_name):
                print(f"🤖 Routing payload to OpenAI model: {model_name}")
                messages = [
                    SystemMessage(content=system_prompt),
                    HumanMessage(content=user_query)
                ]
                openai_client = self.models.get(model_name) or openai_chat_model(
                    model_name,
                    temperature=self.rag_config["generation"]["temperature"],
                    api_key=self.openai_key,
                )
                ai_response = tracked_invoke(
                    openai_client, messages,
                    purpose="rag.answer", model_name=model_name, provider="openai",
                    user_id=user_id, session_id=session_id,
                )
                final_answer = ai_response.content

            elif str(model_name).startswith("api://"):
                actual_model = model_name.replace("api://", "").lower()
                runtime_key, runtime_base_url = _resolve_runtime_overrides(model_name, custom_key)
                print(f"🌐 Dynamic RAG Routing payload to Custom Cloud API model: {actual_model}")
                
                messages = [
                    SystemMessage(content=system_prompt),
                    HumanMessage(content=user_query)
                ]

                # 1. ANTHROPIC CLAUDE MODELS
                if runtime_base_url:
                    dynamic_llm = ChatOpenAI(
                        model=actual_model,
                        temperature=self.rag_config["generation"]["temperature"],
                        openai_api_key=runtime_key if runtime_key else os.getenv("OPENAI_API_KEY", "placeholder-key"),
                        openai_api_base=runtime_base_url,
                    )
                    ai_response = tracked_invoke(
                        dynamic_llm, messages, purpose="rag.answer", model_name=actual_model,
                        user_id=user_id, session_id=session_id,
                    )
                    final_answer = ai_response.content

                elif "claude" in actual_model:
                    from langchain_anthropic import ChatAnthropic
                    dynamic_llm = ChatAnthropic(
                        model=actual_model,
                        temperature=self.rag_config["generation"]["temperature"],
                        anthropic_api_key=runtime_key if runtime_key else os.getenv("ANTHROPIC_API_KEY")
                    )
                    ai_response = tracked_invoke(
                        dynamic_llm, messages, purpose="rag.answer", model_name=actual_model,
                        user_id=user_id, session_id=session_id,
                    )
                    final_answer = ai_response.content

                # 2. GOOGLE GEMINI MODELS
                elif "gemini" in actual_model:
                    from langchain_google_genai import ChatGoogleGenerativeAI
                    dynamic_llm = ChatGoogleGenerativeAI(
                        model=actual_model,
                        temperature=self.rag_config["generation"]["temperature"],
                        google_api_key=runtime_key if runtime_key else os.getenv("GOOGLE_API_KEY")
                    )
                    ai_response = tracked_invoke(
                        dynamic_llm, messages, purpose="rag.answer", model_name=actual_model,
                        user_id=user_id, session_id=session_id,
                    )
                    final_answer = ai_response.content

                # 3. DEEPSEEK MODELS
                elif "deepseek" in actual_model:
                    dynamic_llm = ChatOpenAI(
                        model=actual_model,
                        temperature=self.rag_config["generation"]["temperature"],
                        openai_api_key=runtime_key if runtime_key else os.getenv("DEEPSEEK_API_KEY"),
                        openai_api_base="https://api.deepseek.com/v1"
                    )
                    ai_response = tracked_invoke(
                        dynamic_llm, messages, purpose="rag.answer", model_name=actual_model,
                        user_id=user_id, session_id=session_id,
                    )
                    final_answer = ai_response.content

                # 4. EXPLICIT CUSTOM OPENAI MODELS
                elif "gpt" in actual_model or "openai" in actual_model:
                    dynamic_llm = openai_chat_model(
                        actual_model,
                        temperature=self.rag_config["generation"]["temperature"],
                        api_key=runtime_key if runtime_key else self.openai_key
                    )
                    ai_response = tracked_invoke(
                        dynamic_llm, messages, purpose="rag.answer", model_name=actual_model,
                        user_id=user_id, session_id=session_id,
                    )
                    final_answer = ai_response.content
                else:
                    raise ValueError(
                        f"Custom cloud provider mapping failed: Identifier '{actual_model}' "
                        f"does not match any recognized provider keyword (claude, gemini, deepseek, gpt)."
                    )

            elif _ollama_model_name(model_name):
                actual_model = _ollama_model_name(model_name)
                _, runtime_base_url = _resolve_runtime_overrides(model_name, custom_key)
                ollama_url = (
                    resolve_ollama_endpoint(runtime_base_url, "generate")
                    if runtime_base_url else self.ollama_config["url"]
                )
                print(f"📦 Dynamic RAG Routing payload to Custom Local Ollama model: {actual_model}")
                ollama_prompt = f"{system_prompt}\n\nUSER QUESTION:\n{user_query}"
                
                def _call_ollama() -> str:
                    _t0 = time.monotonic()
                    response = ollama_post(
                        ollama_url, purpose="rag.answer", user_id=user_id,
                        json={
                            "model": actual_model,  # Directly maps raw string to local runtime container target
                            "prompt": ollama_prompt,
                            "stream": False,
                            "keep_alive": "30m",
                            "options": {
                                "temperature": self.ollama_config["temperature"],
                                "num_ctx": self.ollama_config["num_ctx"],
                                "num_thread": 4
                            }
                        },
                        timeout=self.ollama_config["timeout"]
                    )
                    response.raise_for_status()
                    response_json = response.json()
                    final_answer = response_json.get("response", "").strip()
                    record_ollama_call(
                        purpose="rag.answer", model_name=actual_model,
                        prompt_text=ollama_prompt, response_json=response_json,
                        duration_ms=int((time.monotonic() - _t0) * 1000),
                        user_id=user_id, session_id=session_id,
                    )
                    return final_answer

                final_answer = run_with_fallback(_call_ollama, ollama_prompt, purpose="rag.answer",
                                            local_model=actual_model)


            else:
                raise ValueError(f"Requested model '{model_name}' has no active route handler configuration.")
            # --- CODE CHANGE START ---
            push_rag_event("complete", "Preparing Your Answer", f"Answer generated successfully through {model_name}.")
            # --- CODE CHANGE END ---

            # Final execution loop boundary closeout
            stream_manager.push_step(session_id, "DONE", is_sql=False)

            document_codes = sorted({
                d.metadata.get("document_code") for d in docs if d.metadata.get("document_code")
            })

            return {
                "answer": final_answer,
                "sql": None,
                "table": [],
                "chart": {},
                "rag_chain_of_thought": rag_chain_of_thought,
                "document_codes": document_codes,
                # Retrieved passages the answer was written from - used by
                # the guardrails' fact checks (guardrails/output_guard.py).
                "context_chunks": [d.page_content for d in docs if getattr(d, "page_content", None)],
            }

        except Exception as e:
            print(f"Retrieval Error Trace: {str(e)}")
            stream_manager.push_step(session_id, "DONE", is_sql=False)
            return {
                "answer": contact_admin_message("your uploaded files"),
                "error": True,
                "sql": None,
                "table": [],
                "chart": {},
                "rag_chain_of_thought": rag_chain_of_thought
            } 

_shared_llm_service = LLMService()

def answer_from_docs(user_query, model_name, session_id=1, custom_key='', system_instructions='', user_id=None, feedback_context='', hint_document_codes=None, chat_session_id=None):
    """
    Top-level module function mapping so your orchestrator router can import
    it cleanly without needing class-level structural instantiation overhead.
    """
    return _shared_llm_service.answer_from_docs(
        user_query=user_query,
        model_name=model_name,
        session_id=session_id,
        custom_key=custom_key,
        system_instructions=system_instructions,
        user_id=user_id,
        feedback_context=feedback_context,
        hint_document_codes=hint_document_codes,
        chat_session_id=chat_session_id,
    )


def process_to_embeddings(file_path, document_code=None, extra_metadata=None):
    """Module-level wrapper over the shared LLMService - see
    LLMService.process_to_embeddings."""
    return _shared_llm_service.process_to_embeddings(file_path, document_code=document_code, extra_metadata=extra_metadata)


def delete_document_vectors(document_code):
    """Module-level wrapper so route code can purge a file's Qdrant chunks
    without instantiating its own LLMService (which eagerly loads the
    embeddings model)."""
    return _shared_llm_service.delete_document_vectors(document_code)


#     def get_smart_response(self, user_query,model_name, session_id=1,custom_key=''):
#         """
#         Layered high-speed query execution routing pipeline.
#         Uses phi3:mini directly to categorize user query path intent.
#         """
#         try:
#             print("\n" + "=" * 60)
#             print(f"🧠 SMART ROUTER PROCESSING QUERY: {user_query}")

#             # ----------------------------------------------------
#             # LAYER 1: FAST HEURISTIC PATTERN PASS
#             # ----------------------------------------------------
#             matched_keywords = self.fast_sql_check(user_query)
#             sql_intent = self.has_sql_intent(user_query)

#             lower_query = user_query.lower().strip()
            
#             # 1. Broad conversational/informational phrase triggers
#             rag_phrases = ["what is", "what does", "tell me about", "explain", "meaning of", "who is", "how do i", "where can i"]
            
#             # 2. Key operational indicators that clearly target structured computational data
#             sql_indicators = ["total", "how many", "count", "sum", "average", "avg", "list", "top", "maximum", "max", "highest", "lowest"]
            
#             has_rag_phrase = any(phrase in lower_query for phrase in rag_phrases)
#             has_sql_indicator = any(indicator in lower_query for indicator in sql_indicators)
            
#             # If a query matches a conversational pattern but contains NO data computation keywords 
#             # and triggers no specific database table keywords, intercept it immediately as a RAG document request.
#             if has_rag_phrase and not has_sql_indicator:
#             #if has_rag_phrase and not (matched_keywords or has_sql_indicator):
#                 print("📄 [INTELLIGENT RAG GUARD] -> Pure descriptive intent detected. Routing directly to RAG.")
#                 rag_res = self.answer_from_docs(user_query, model_name=model_name,session_id=session_id,custom_key=custom_key)
#                 steps_list = rag_res.get("rag_chain_of_thought", [])
#                 return {
#                     "answer": rag_res.get("answer"),
#                     "sql": None,
#                     "table": [],
#                     "chart": {},
#                     "steps": steps_list
#                 }

#             # ----------------------------------------------------
#             # LAYER 2: FAST HEURISTIC PATTERN PASS FOR PURE SQL
#             # ----------------------------------------------------
#             if matched_keywords and sql_intent:
#                 print("🚀 [FAST PATH TRIGGERED] -> Confirmed structured operational query. Routing straight to SQL.")
#                 full_result = run_data_bridge_agent(user_query, session_id=session_id,model_name=model_name,custom_key=custom_key)
#                 return full_result["chat_ui"]



#             router_prompt = f"""
# You are an intelligent query router for an enterprise AI system.

# DATABASE SCHEMA:
# {self.schema_str}

# USER QUERY:
# "{user_query}"

# YOUR JOB:
# Decide if this query should be answered from:
# 1. SQL - database tables shown above
# 2. RAG - uploaded documents/PDFs/text files

# RULES:
# - If the query is asking for data that EXISTS as a column in the schema above, choose SQL.
# - If the query is asking for information NOT found in the schema (explanations, descriptions, policies, document content,summaries), choose RAG.
# - If the same word (like "company") exists both in schema AND could be in documents, look at the INTENT:
#   * "List all companies" → SQL (wants rows/records)
#   * "What does the company do?" → RAG (wants description)
#   * "How many companies?" → SQL (wants count)
#   * "Tell me about the company" → RAG (wants explanation)

# Respond with ONLY: SQL or RAG.
# """

#             response = requests.post(
#                 self.ollama_config["url"],
#                 json={
#                     "model": self.ollama_config["model"],  # ⚡ Explicitly runs phi3:mini
#                     "prompt": router_prompt,
#                     "stream": False,
#                     "keep_alive": "30m",
#                     "options": {
#                         "temperature": 0.0,
#                         "num_ctx": 8192,
#                         "num_predict": 3,
#                         "num_thread": 4
#                     }
#                 },
#                 timeout=60
#             )
#             response.raise_for_status()
#             res_text = response.json().get("response", "").strip().upper()
#             print(f"🧠 Router LLM Decision: {res_text}")

#             # ----------------------------------------------------
#             # LAYER 3: PATH SPECIFIC EXECUTION ASSIGNMENT
#             # ----------------------------------------------------
#             if "SQL" in res_text:
#                 print("📊 ROUTING DIRECTION -> DATA BRIDGE LANGRAPH NETWORK")

#                 import time
#                 time.sleep(0.2)
#                 stream_manager.push_step(
#                     session_id, 
#                     "Router Analysis - Fast Path Heuristic Triggered: Bypassing router LLM.", 
#                     is_sql=True)
#                 full_result = run_data_bridge_agent(user_query, session_id=session_id,model_name=model_name)
#                 stream_manager.push_step(session_id, "DONE", is_sql=True)

#                 if isinstance(full_result.get("chat_ui"), dict) and "Error at error_diagnosis" in full_result["chat_ui"].get("answer", ""):
#                     full_result["chat_ui"]["answer"] = (
#                         "I encountered an issue while generating the database query. Please check if the requested column or table exists in your schema."
#                     )

#                 return full_result["chat_ui"]
#             else:
#                 print("📄 ROUTING DIRECTION -> UNSTRUCTURED KNOWLEDGE DATABASE RAG")
#                 #return self.answer_from_docs(user_query, session_id=session_id)
#                 rag_res = self.answer_from_docs(user_query,model_name=model_name,session_id=session_id,custom_key=custom_key)
#                 steps_list = rag_res.get("rag_chain_of_thought", [])
#                 #for step in steps_list:
#                 #    stream_manager.push_step(session_id, step, is_sql=False)

#                 return {
#                     "answer": rag_res.get("answer"),
#                     "sql": None,
#                     "table": [],
#                     "chart": {},
#                     "steps": steps_list  # Maps rag_chain_of_thought to steps
#                 }
#         except requests.exceptions.Timeout:
#             print("⏰ Router processing limit reached -> Fallback to RAG")
#             rag_res = self.answer_from_docs(user_query, model_name=model_name,session_id=session_id,custom_key=custom_key)
#             steps_list = rag_res.get("rag_chain_of_thought", [])
            
#             for step in steps_list:
#                 stream_manager.push_step(session_id, step, is_sql=False)
#             stream_manager.push_step(session_id, "DONE", is_sql=False)    
#             return {
#                 "answer": rag_res.get("answer"),
#                 "sql": None,
#                 "table": [],
#                 "chart": {},
#                 "steps": steps_list
#             }
        
#         except Exception as e:
#             import traceback
#             print("\n❌ [CRITICAL SQL PIPELINE FAILURE] The database agent crashed!")
#             traceback.print_exc()
#             stream_manager.push_step(
#                 session_id, 
#                 "❌ Pipeline Execution Failure detected in Router Layer.", 
#                 is_sql=True
#             )
#             stream_manager.push_step(
#                 session_id, 
#                 f"⚠️ Diagnosed Error: {str(e)}", 
#                 is_sql=True
#             )
#             stream_manager.push_step(session_id, "DONE", is_sql=True)
            
#             return {
#                 "answer": f"SQL Execution Error: {str(e)}",
#                 "sql": None,
#                 "table": [],
#                 "chart": {},
#                 "steps": [f"Pipeline failed at router layer: {str(e)}"]
#             }

        
                  