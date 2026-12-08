### This class would be responsible for creating, saving, loading, searching, and managing the vector store.
# i.e on vector database related CRUD operations. 
from typing import List
import os
os.environ['HF_HUB_DISABLE_SYMLINKS_WARNING'] = '1'
from docx import Document

from langchain_community.vectorstores import FAISS
from .embedmodel import EmbedModel
from utils import get_logger

logger = get_logger(__name__)

class FAISSVectorStore:
    def __init__(self):
        self.save_path = os.path.join(os.path.dirname(__file__), "../database/vectorFaiss_db")
        self.embed_model = EmbedModel()
        self.embeddings = self.embed_model.get_embedding()
        self.vector_store = None  # Initialize vector_store attribute

    def create_vector_store(self, documents: List):
        """Create a FAISS vector store from the given documents."""
        try:
            logger.info("Creating FAISS vector store")
            self.vector_store = FAISS.from_documents(documents=documents, embedding=self.embeddings)
            logger.info("FAISS vector store created successfully")
            self.save_vector_store()
            return self.vector_store
        except Exception as e:
            logger.error("Failed to create FAISS vector store", exception=e)
            raise
        
    def save_vector_store(self):
        """Save the FAISS vector store to the specified path."""
        try:
            if self.vector_store is None:
                raise ValueError("Vector store is not initialized. Create it before saving.")
            logger.info(f"Saving FAISS vector store to {self.save_path}")
            self.vector_store.save_local(self.save_path)
            logger.info("FAISS vector store saved successfully")
        except Exception as e:
            logger.error("Failed to save FAISS vector store", exception=e)
            raise
        
    def load_vector_store(self):
        """Load the FAISS vector store from the specified path."""
        try:
            logger.info(f"Loading FAISS vector store from {self.save_path}")
            self.vector_store = FAISS.load_local(self.save_path, self.embeddings, 
                                                 allow_dangerous_deserialization=True)
            logger.info("FAISS vector store loaded successfully")
            return self.vector_store
        except Exception as e:
            logger.error("Failed to load FAISS vector store", exception=e)
            raise