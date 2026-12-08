from typing import List
import os
from utils import get_logger
from services.vectorize import ExtractAndVectorize
from services.vectorstore import FAISSVectorStore

logger = get_logger(__name__)   



class DocumentLoader:
    def __init__(self):
        ### initialize vector store
        self.vectordb = FAISSVectorStore()
        
        # Setting the directory of the document files.
        self.doc_path = "D:/WisdomWorldSchool/Aardra/Std-3/Mid year Assessment/Maths"
        logger.info(f"doc_path : {self.doc_path}")


    def _get_files(self, doc_path: str) -> List[str]:
        """Get list of document files in the specified directory."""
        logger.info(f"Getting document files from {doc_path}")
        p= os.path.basename(doc_path)
        logger.info(f"p : {p}")
        files = [os.path.join(doc_path, file) for file in os.listdir(doc_path) if file.endswith(('.pdf', '.docx', '.doc'))]
        logger.info(f"Found {len(files)} document files")
        return files
    
    def vectorizeDocuments(self):
        logger.info("Vectorizing documents")
        extractor = ExtractAndVectorize()
        files = self._get_files(self.doc_path)
        vector_store=extractor.vectorize_document(files)

        logger.info("Document vectorization completed")
        return vector_store
        

    
