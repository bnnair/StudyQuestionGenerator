from utils import get_logger, ConfigManager, progressive_json_repair
from typing import List
import os
from langchain_community.document_loaders import PyPDFLoader
from services.llm_manager import AIAdapter
import pymupdf
import json
from datetime import datetime
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.lib.pagesizes import letter



logger = get_logger(__name__)   


def initialize_llm_adapter() -> AIAdapter:
    """Initialize LLM adapter"""
    try:
        logger.info("Initializing LLM adapter")
        MODEL_TYPE = "deepseek"  # Options: 'openai', 'deepseek', 'perplexity','huggingface'
        # Call the LLM to enhance the resume
        config = ConfigManager.update_config()
        logger.debug(f"config : {config}")
        aiadapter = AIAdapter(config, MODEL_TYPE)
        logger.debug(f"adapter : {aiadapter}")
        return aiadapter
        
    except Exception as e:
        logger.error("Failed to initialize LLM adapter", exception=e)
        raise

def _get_files(doc_path: str) -> List[str]:
    try:
        """Get list of document files in the specified directory."""
        logger.info(f"Getting document files from {doc_path}")
        p= os.path.basename(doc_path)
        logger.info(f"p : {p}")
        files = [os.path.join(doc_path, file) for file in os.listdir(doc_path) if file.endswith(('.pdf', '.docx', '.doc'))]
        logger.info(f"Found {len(files)} document files")
        return files
    except Exception as e:
        logger.error(f"Failed to get document files from {doc_path}", exception=e)
        raise   
    

# Load PDF document
def load_pdf(pdf_path):
    try:
        logger.info(f"Loading PDF document from {pdf_path}")
        loader = PyPDFLoader(pdf_path)
        documents = loader.load()
        logger.info(f"Loaded {len(documents)} pages from the PDF document")
        return documents
    except Exception as e:
        logger.error(f"Failed to load PDF document from {pdf_path}", exception=e)
        raise
    
def save_qa_to_pdfs(qa_data, questions_file="questions.pdf", qa_file="questions_answers.pdf"):
    """
    Save Q&A data to two separate PDF files.
    
    Args:
        qa_data: A list of dictionaries with 'question' and 'answer' keys.
        questions_file: Output filename for questions only.
        qa_file: Output filename for questions with answers.
    """
    # Create a PDF for Questions only
    questions_doc = []
    # Create a PDF for Questions & Answers
    qa_doc = []
    
    questions_answers = progressive_json_repair(qa_data)

    # Get standard paragraph styles
    styles = getSampleStyleSheet()
    normal_style = styles['Normal']

    # Create a custom style for the questions (e.g., bold)
    bold_style = styles['Normal']
    bold_style.fontName = 'Helvetica-Bold'
    
    # Loop through each item in the JSON data and format the text
    for item in questions_answers:
        # Add the "question" text with a bold style
        question_text = f"<b>Question:</b> {item['question']}"
        questions_doc.append(Paragraph(question_text, bold_style))
        qa_doc.append(Paragraph(question_text, bold_style))

        # Add the "answer" text
        answer_text = f"<b>Answer:</b> {item['answer']}"
        qa_doc.append(Paragraph(answer_text, normal_style))

        # Add a space between each question-answer pair
        qa_doc.append(Spacer(1, 0.2 * inch))
        questions_doc.append(Spacer(1, 0.1 * inch))

    # Create the PDF document
    ques_doc_pdf = SimpleDocTemplate(questions_file, pagesize=letter)
    qa_doc_pdf = SimpleDocTemplate(qa_file, pagesize=letter)

    # Build the PDF with the created story
    ques_doc_pdf.build(questions_doc)
    qa_doc_pdf.build(qa_doc)
    
    
    print(f"Questions saved to: {questions_file}")
    print(f"Questions with answers saved to: {qa_file}")
    print(f"Total questions processed: {len(qa_data)}")
    
    
def main():
    logger.info("Starting Question Generator")
    try:
        # files = _get_files("D:/WisdomWorldSchool/Aardra/Std-3/Mid year Assessment/Maths")
        files = _get_files("D:/WisdomWorldSchool/Aardra/Std-3/Mid year Assessment/SocialStudies")
        logger.info(f"Files found: {files}") 
        context_str = []
        for file in files:
            if file.endswith('.pdf'):
                document = load_pdf(file)
                logger.info(f"Loaded {len(document)} documents from {file}")
                context_str.append(document[0].page_content)
            else:
                logger.warning(f"Unsupported file format for file: {file}")
       
        logger.info(f"Total documents loaded: {len(context_str)}")
        logger.info(f"Document content: {context_str}")  # Log first 500 characters of the combined documents
        
        llm_Adaptor = initialize_llm_adapter()
        content = "You are an academic teacher. Provide questions and answers based only on the given context."
        prompt = f""" Generate 50 practice questions along with answers based on the 
            following context string :{context_str}\n. 
            Format the output as list of question and answer pairs in JSON format as shown below:
            [
                {{"question": "Question 1", "answer": "Answer 1"}},
                {{"question": "Question 2", "answer": "Answer 2"}},
                ...
            ]
            Ensure the questions are clear and concise. No extra texts other than the json itself.
            No extra ticks or "```json" before or after the json.
            """
        
        response = llm_Adaptor.invoke(prompt, content, temp=0.1)
        logger.info(f"Generated Questions: {response}")
        
        save_qa_to_pdfs(response)
        
    except Exception as e:
        logger.error("An error occurred in the main function", exception=e)
        raise
    
    
    
    
    
if __name__ == "__main__":
    main()