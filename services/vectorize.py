import os
os.environ['HF_HUB_DISABLE_SYMLINKS_WARNING'] = '1'

from docx import Document
from langchain_community.document_loaders import PyPDFLoader
from langchain.text_splitter import RecursiveCharacterTextSplitter

from .vectorstore import FAISSVectorStore
from .embedmodel import EmbedModel
from utils import get_logger

logger = get_logger(__name__)

class ExtractAndVectorize:
    def __init__(self):
        self.save_path = os.path.join(os.path.dirname(__file__), "../database/vectorFaiss_db")
        self.embed_model = EmbedModel()
        self.embeddings = self.embed_model.get_embedding()
        self.vector_store = None  # Initialize vector_store attribute
        logger.info("ExtractAndVectorize initialized with embedding model")
    
    # Load PDF document
    def load_pdf(self, pdf_path):
        logger.info(f"Loading PDF document from {pdf_path}")
        loader = PyPDFLoader(pdf_path)
        documents = loader.load()
        logger.info(f"Loaded {len(documents)} pages from the PDF document")
        return documents

    # def extract_text_from_docx(self, docx_path):

    #     """Extracts text from a Word document, including tables."""
    #     doc = Document(docx_path)
    #     full_text = []
        
    #     # Extract from regular paragraphs
    #     for paragraph in doc.paragraphs:
    #         if paragraph.text.strip():  # Only add non-empty paragraphs
    #             full_text.append(paragraph.text)
        
    #     # Extract from tables
    #     for table in doc.tables:
    #         for row in table.rows:
    #             for cell in row.cells:
    #                 # Extract text from each cell's paragraphs
    #                 for paragraph in cell.paragraphs:
    #                     if paragraph.text.strip():
    #                         full_text.append(paragraph.text)
        
    #     return '\n'.join(full_text)


    # Split text into chunks
    def split_pdf_documents(self, documents):
        logger.info("Splitting documents into chunks")
        text_splitter = RecursiveCharacterTextSplitter(
            chunk_size=1000,
            chunk_overlap=200,
            length_function=len
        )
        chunks = text_splitter.split_documents(documents)
        logger.info(f"Created {len(chunks)} text chunks")   
        return chunks


    # Create embeddings and vector store
    def _create_vector_store(self, chunks):
        # #check to see if the chunks are Document objects        
        # for i, chunk in enumerate(chunks):
        #     if not hasattr(chunk, 'page_content'):
        #         print(f"Element at index {i} is not a Document: {type(chunk)} -> {chunk}")
        
        logger.info("Creating vector store from chunks")
        self.vector_store = FAISSVectorStore()
        vector_store = self.vector_store.create_vector_store(chunks)
        logger.info("Vector store created successfully")
        return vector_store

    # Main function
    def vectorize_document(self, files):
        logger.info("Starting document vectorization process")
        all_chunks = []
        for file in files:
            # Process a PDF file
            pdf_text = self.load_pdf(file)
            pdf_chunks = self.split_pdf_documents(pdf_text)
            all_chunks.extend(pdf_chunks)

        logger.info(f"Total chunks from all documents: {len(all_chunks)}")
        # Create vector store
        vector_store = self._create_vector_store(all_chunks)
        logger.info("Document vectorization process completed")
       
        return vector_store
