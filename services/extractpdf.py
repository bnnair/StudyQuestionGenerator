import pdfplumber
from docx import Document
from pathlib import Path
import chromadb
from openai import OpenAI
from langchain.text_splitter import RecursiveCharacterTextSplitter
import os
from utils import get_logger
from services.llm_manager import AIAdapter
from utils import ConfigManager

logger = get_logger(__name__)
# --- Step 1: Initialize Clients ---
# Initialize OpenAI client for embeddings (Replace with your Perplexity API details if they provide an OpenAI-compatible endpoint)
# client = OpenAI(api_key="YOUR_OPENAI_API_KEY")  # Or your Perplexity API key

parent_dir = Path(__file__).resolve().parent.parent
logger.info(f"parent_dir : {parent_dir}")

class ExtractAndVectorize:
    def __init__(self): 
        # Initialize ChromaDB client, persisting data to a directory
        self.chroma_client = chromadb.PersistentClient(path=os.path.join(parent_dir , "database/vector_db"))
        self.collection = self.chroma_client.get_or_create_collection(name="document_embeddings")
        self.embed_model = self._initialize_embed_model()


    def _initialize_embed_model(self) -> AIAdapter:
        """Initialize LLM embed_model"""
        try:
            logger.info("Initializing LLM embed_model")
            
            MODEL_TYPE = "openai"  # Options: 'openai', 'deepseek', 'perplexity','huggingface'
            # Call the LLM to enhance the resume
            config = ConfigManager.update_config()
            logger.debug(f"config : {config}")
            embed_model = AIAdapter(config, MODEL_TYPE)
            logger.debug(f"embed_model : {embed_model}")
            
            return embed_model
            
        except Exception as e:
            logger.error("Failed to initialize LLM adapter", exception=e)
            raise


    # --- Step 2: Text Extraction Functions ---
    def extract_text_from_pdf(self,pdf_path):
        """Extracts text from a PDF file using pdfplumber."""
        full_text = ""
        with pdfplumber.open(pdf_path) as pdf:
            for page in pdf.pages:
                page_text = page.extract_text()
                if page_text:
                    full_text += page_text + "\n"
        return full_text

    def extract_text_from_docx(self,docx_path):
        """Extracts text from a Word document."""
        doc = Document(docx_path)
        full_text = []
        for paragraph in doc.paragraphs:
            full_text.append(paragraph.text)
        return '\n'.join(full_text)

    def vectorize_document(self, files):
        
        # --- Step 3: Process and Chunk Text ---
        # Initialize the text splitter
        text_splitter = RecursiveCharacterTextSplitter(
            chunk_size=1000,   # Number of characters per chunk
            chunk_overlap=200,  # Overlap between chunks to preserve context
            length_function=len
        )
        # List to hold all text chunks and their metadata
        documents = []
        metadatas = []
        ids = []
        all_chunks = []
        for file in files:
            if os.path.isfile(file) and file.endswith(('.pdf')):
                # Process a PDF file
                pdf_text = self.extract_text_from_pdf(file)
                pdf_chunks = text_splitter.split_text(pdf_text)
                all_chunks.extend(pdf_chunks)
            elif os.path.isfile(file) and file.endswith(('.docx', '.doc')):
                # Process a DOCX file
                docx_text = self.extract_text_from_docx(file)
                docx_chunks = text_splitter.split_text(docx_text)
                all_chunks.extend(docx_chunks)

        
        # # Combine all chunks
        # all_chunks = pdf_chunks + docx_chunks
        # --- Step 4: Generate Embeddings and Store in DB ---
        
        for idx, chunk in enumerate(all_chunks):
            # Generate an embedding for each text chunk
            response = self.embed_model.do_embedding(
                text=chunk, # A standard OpenAI embedding model
            )
            embedding = response.data[0].embedding
            
            # Add the chunk, embedding, and metadata to the collection
            self.collection.add(
                embeddings=[embedding],
                documents=[chunk],
                metadatas=[{"source": f"doc_{idx}"}],  # You can add more metadata here
                ids=[f"id_{idx}"]
            )

print("Documents successfully embedded and stored in the vector database.")