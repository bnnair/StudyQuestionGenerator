from langchain_huggingface.embeddings import HuggingFaceEmbeddings
from utils import get_logger

logger = get_logger(__name__)   

class EmbedModel:
    def __init__(self):
        self.model_name = "sentence-transformers/all-MiniLM-L6-v2"
        logger.info(f"EmbedModel initialized with model: {self.model_name}")
        
    
    def get_embedding(self) -> HuggingFaceEmbeddings:
        """Generate embeddings for the given text using HuggingFaceEmbeddings."""
        try:
            logger.info("Generating embeddings")
            embeddings = HuggingFaceEmbeddings(model_name=self.model_name)
            return embeddings
        except Exception as e:
            logger.error("Failed to generate embeddings", exception=e)
            raise
