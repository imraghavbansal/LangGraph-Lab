from typing import Annotated
from typing_extensions import TypedDict
from pathlib import Path

from dotenv import load_dotenv

from langchain_core.messages import (
    BaseMessage,
    HumanMessage,
    SystemMessage
)

from langchain_core.tools import tool

from langchain_ollama import ChatOllama, OllamaEmbeddings

from langchain_chroma import Chroma

from langchain_core.documents import Document

from langchain_text_splitters import RecursiveCharacterTextSplitter

from langgraph.graph import StateGraph, END
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode

from pypdf import PdfReader


# ==========================================
# 1. ENVIRONMENT AND CONFIGURATION
# ==========================================

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent

PDF_PATH = BASE_DIR / "Michael-Burry-Case-Studies.pdf"

CHROMA_DIR = BASE_DIR / "chroma_db"

COLLECTION_NAME = "michael_burry_cases"


# ==========================================
# 2. INITIALIZE MODELS
# ==========================================

llm = ChatOllama(
    model="qwen2.5:1.5b",
    temperature=0
)

embeddings = OllamaEmbeddings(
    model="nomic-embed-text"
)


# ==========================================
# 3. LOAD PDF DOCUMENT
# ==========================================

if not PDF_PATH.exists():
    raise FileNotFoundError(
        f"PDF not found at: {PDF_PATH}"
    )

reader = PdfReader(str(PDF_PATH))

pages = []

for page_num, page in enumerate(reader.pages):

    text = page.extract_text() or ""

    if text.strip():

        pages.append(
            Document(
                page_content=text,
                metadata={
                    "source": PDF_PATH.name,
                    "page": page_num + 1
                }
            )
        )

if not pages:
    raise ValueError(
        "No readable text found in the PDF."
    )

print(f"PDF loaded successfully: {len(pages)} pages")


# ==========================================
# 4. SPLIT DOCUMENT INTO CHUNKS
# ==========================================

text_splitter = RecursiveCharacterTextSplitter(
    chunk_size=1000,
    chunk_overlap=200
)

pages_split = text_splitter.split_documents(pages)

print(f"Created {len(pages_split)} document chunks")


# ==========================================
# 5. CREATE / LOAD CHROMADB
# ==========================================

CHROMA_DIR.mkdir(parents=True, exist_ok=True)

vectorstore = Chroma(
    collection_name=COLLECTION_NAME,
    embedding_function=embeddings,
    persist_directory=str(CHROMA_DIR)
)

# Avoid inserting duplicate documents every time
# the Python script is executed.

if vectorstore._collection.count() == 0:

    vectorstore.add_documents(pages_split)

    print("Created ChromaDB vector store!")

else:

    print(
        f"Existing ChromaDB loaded: "
        f"{vectorstore._collection.count()} chunks"
    )


# ==========================================
# 6. CREATE RETRIEVER
# ==========================================

retriever = vectorstore.as_retriever(
    search_type="similarity",
    search_kwargs={"k": 5}
)


# ==========================================
# 7. CREATE RETRIEVER TOOL
# ==========================================

@tool
def retriever_tool(query: str) -> str:
    """
    Search the Michael Burry case study PDF
    and retrieve relevant information.

    Use this tool whenever the user asks a
    question about the PDF.
    """

    docs = retriever.invoke(query)

    if not docs:

        return "No relevant information found in the PDF."

    results = []

    for i, doc in enumerate(docs):

        page = doc.metadata.get("page", "Unknown")

        source = doc.metadata.get("source", "Unknown")

        results.append(
            f"""
            Document {i + 1}
            Source: {source}
            Page: {page}

            Content:
            {doc.page_content}
            """
        )

    return "\n\n".join(results)


tools = [retriever_tool]

tools_dict = {
    tool.name: tool for tool in tools
}


# ==========================================
# 8. BIND TOOLS TO THE LLM
# ==========================================

llm_with_tools = llm.bind_tools(tools)


# ==========================================
# 9. DEFINE AGENT STATE
# ==========================================

class AgentState(TypedDict):

    messages: Annotated[
        list[BaseMessage],
        add_messages
    ]


# ==========================================
# 10. SYSTEM PROMPT
# ==========================================

system_prompt = """
You are an intelligent AI research assistant.

You answer questions about Michael Burry's
2000/2001 case studies using the PDF document
available in your knowledge base.

RULES:

1. Use the retriever tool to search the PDF
   whenever the user asks about its contents.

2. Never invent facts, figures or events.

3. Base your answers on the retrieved context.

4. Include specific page citations in your answers
   using the format [Page X].

5. If the document does not contain sufficient
   information, explicitly say so.

6. Provide clear, structured and informative answers.

7. You may call the retriever multiple times if
   additional context is required.
"""


# ==========================================
# 11. LLM NODE
# ==========================================

def call_llm(state: AgentState) -> AgentState:

    messages = [
        SystemMessage(content=system_prompt)
    ] + state["messages"]

    response = llm_with_tools.invoke(messages)

    return {
        "messages": [response]
    }


# ==========================================
# 12. DECISION NODE
# ==========================================

def should_continue(state: AgentState):

    last_message = state["messages"][-1]

    if last_message.tool_calls:

        return "tools"

    return END


# ==========================================
# 13. BUILD LANGGRAPH
# ==========================================

graph = StateGraph(AgentState)

graph.add_node("llm", call_llm)

graph.add_node(
    "tools",
    ToolNode(tools)
)

graph.set_entry_point("llm")

graph.add_conditional_edges(
    "llm",
    should_continue
)

graph.add_edge("tools", "llm")

rag_agent = graph.compile()


# ==========================================
# 14. RUN THE AGENT
# ==========================================

def running_agent():

    print("\n========== RAG AGENT ==========")

    print("Ask questions about Michael Burry's case studies.")

    print("Type 'exit' or 'quit' to stop.")

    while True:

        user_input = input(
            "\nWhat is your question: "
        ).strip()

        if user_input.lower() in ["exit", "quit"]:

            print("\nShutting down RAG Agent...")

            break

        if not user_input:

            continue

        try:

            result = rag_agent.invoke(
                {
                    "messages": [
                        HumanMessage(content=user_input)
                    ]
                },
                config={
                    "recursion_limit": 10
                }
            )

            print("\n========== ANSWER ==========\n")

            print(
                result["messages"][-1].content
            )

            print("\n============================")

        except Exception as e:

            print(f"\nAgent Error: {e}")

            print(
                "\nCheck whether Ollama is running "
                "and both models are installed."
            )


if __name__ == "__main__":

    running_agent()
