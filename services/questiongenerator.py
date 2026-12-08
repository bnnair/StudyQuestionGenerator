from utils import get_logger
from services.vectorize import ExtractAndVectorize


logger = get_logger(__name__)   


class QuestionGenerator:
    def __init__(self):
        ### initialize vector store
        loadpdf = ExtractAndVectorize()
        self.documents = loadpdf.load_pdf()
        logger.info("QuestionGenerator initialized and documents loaded")
        logger.info(f"Number of documents loaded: {len(self.documents)}")
        logger.info(f"document content: {self.documents}")  # Log first 500 characters of the first document

    
    def generate_practice_questions(self, num_questions=5):
        """Generate practice questions from the documents"""


