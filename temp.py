import os
from docx import Document
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.lib.pagesizes import letter

data = [
    {"question": "What is the earliest means of transport?", "answer": "The wheeled carts"},
    {"question": "Name any two animals that are used to pull wheeled carts.", "answer": "bullock and horse"},
    {"question": "What is a wagon?", "answer": "a cart with four wheels"},
    {"question": "What are pack animals?", "answer": "domestic animals that are trained to carry goods, for example- camel, horse, donkey, bullock"},
    {"question": "What is a tram?", "answer": "passenger vehicle that runs on tracks on public roads"},
    {"question": "What is a compass?", "answer": "an instrument that helps us to find directions"},
    {"question": "How does a compass help travellers?", "answer": "The compass has a needle that always points towards the North. Once the travellers know the North direction, they can easily find out the other three directions."},
    {"question": "How do sails on a ship help sailors? Write two points.", "answer": "1. The sailors can sail in the sea without getting out of sight. 2. The sailors can return to the land without having to wait for the wind."},
    {"question": "Name any two vehicles used to travel in space.", "answer": "Rocket, Space Shuttle"},
    {"question": "How does a steam engine help to move a vehicle?", "answer": "The steam engine uses the steam energy from water that is boiled by a coal fire in the engine to move a vehicle."},
    {"question": "Write any two features of air transport.", "answer": "1. It is the fastest means of transport. 2. It can reach areas that are unreachable by land and water transport."},
    {"question": "Write any two features of water transport.", "answer": "1. It is the cheapest means of transport to carry heavy and bulky goods. 2. It is the slowest means of transport."},
    {"question": "Mention any two ways in which a doctor helps us.", "answer": "1. They help us to stay healthy and prevent diseases. 2. The doctor treats illness and helps a person to get better."},
    {"question": "How does a policeman help us? Write any two points.", "answer": "1. He looks after the law and order in his area. 2. They keep us safe and protect us."},
    {"question": "How do soldiers help the people of our country? Write any two points.", "answer": "1. The soldiers protect the borders of the country. 2. The soldiers help the countrymen during natural calamities or disasters."},
    {"question": "Mention any two ways in which a farmer helps us.", "answer": "1. The farmers grow crops for the people and carry out the agricultural activities in the country. 2. They domesticate animals such as cows and goats and provide us with milk."},
    {"question": "How can we help sick people? List any two points.", "answer": "1. We can give them medicines on time. 2. We can make sure that they eat healthy food and get plenty of rest."},
    {"question": "What is Braille?", "answer": "Braille is a system of touch reading and writing the raised dots, used by the blind people."},
    {"question": "Who invented Braille?", "answer": "Louis Braille"},
    {"question": "What is signboard?", "answer": "a huge board that gives information about a place, product or event"},
    {"question": "What is sign-language?", "answer": "a way of communicating using hand movements and gestures"},
    {"question": "How can we help the differently-abled people? List any two points.", "answer": "1. We should be friendly towards them. 2. We should help them to get trained to lead a normal life."},
    {"question": "What is Dignity of Labour?", "answer": "Dignity of Labour means that every labour or worker deserves equal respect. This means that no job is more important or less important than the other."},
    {"question": "Which national leader promoted Dignity of Labour in India?", "answer": "Mahatma Gandhi"},
    {"question": "Which drink is suitable for a sick person?", "answer": "tea"},
    {"question": "Why is respecting all types of jobs important for society?", "answer": "It promotes equality and respect for all jobs in the society."},
    {"question": "Twins that look alike are known as what type of twins?", "answer": "identical"},
    {"question": "What is the reusable space vehicle that can bring astronauts safely back to Earth?", "answer": "space shuttle"},
    {"question": "When people move from one place to another, it is known as what?", "answer": "travel"},
    {"question": "What is the way in which people, animals or things are carried from one place to another?", "answer": "transport"},        
    {"question": "What were the earliest means of transport?", "answer": "wheeled carts"},
    {"question": "A cart with four wheels is known as what?", "answer": "wagon"},
    {"question": "A _________________ is one of the animals used to pull wheeled carts.", "answer": "donkey"},
    {"question": "What are pack animals?", "answer": "Packed"},
    {"question": "A _________________ is a vehicle with large compartment to carry many passengers.", "answer": "coach"},
    {"question": "A _________________ is a passenger vehicle that runs on tracks on public roads.", "answer": "tram"},
    {"question": "Name any one land transport used to carry heavy and bulky goods on the road.", "answer": "Truck/ Tractor/ Containers / Bus"},
    {"question": "Name any one animal used to travel through dense forest.", "answer": "Elephant"},
    {"question": "What animal is used to travel through the hot desert?", "answer": "Camel"},
    {"question": "What is the busiest airport in India?", "answer": "Indira Gandhi International Airport, Delhi"},
    {"question": "What are ships that carry oil called?", "answer": "Tanker ships"},
    {"question": "What is a passenger ship designed like a hotel called?", "answer": "Cruise ships"},
    {"question": "What is the place where ships load and unload passengers and goods?", "answer": "port / harbour"},
    {"question": "Identify and name the community helper shown in the picture.", "answer": "A Farmer"},
    {"question": "How does a farmer help the people of our country? Write any two points.", "answer": "1. The farmers grow crops for the people and carry out the agricultural activities in the country. 2. They domesticate animals such as cows and goats and provide us with milk."}, 
    {"question": "What is a medical room in villages where medicines are prepared and provided to the sick called?", "answer": "dispensary"},
    {"question": "What is a public healthcare centre for a group of villages in rural areas called?", "answer": "Primary Health Centre"},    
    {"question": "Who treats sick animals?", "answer": "veterinary doctors"},
    {"question": "What is a van with medical facilities in which doctors go to treat patients called?", "answer": "mobile dispensary"},      
    {"question": "In case someone steals our money, whom should we contact?", "answer": "policeman"},
    {"question": "What is a process of immunization to protect someone from a particular disease by building his/her immunity called?", "answer": "Vaccination"},
    {"question": "Why do the old people need help and care?", "answer": "They become ill and weak with age."},
    {"question": "Braille has raised dots which helps whom to read?", "answer": "blind"},
    {"question": "Who invented Braille?", "answer": "Louis Braille"},
    {"question": "What is a huge board on the road that gives information about a place, product or event called?", "answer": "Signboard"},  
    {"question": "What is a way of communicating using hand movements and gestures called?", "answer": "Sign language"}
]

# Define the PDF file name
pdf_filename = "formatted_qa.pdf"

# Create a list to hold the report elements
story = []

# Get standard paragraph styles
styles = getSampleStyleSheet()
normal_style = styles['Normal']

# Create a custom style for the questions (e.g., bold)
bold_style = styles['Normal']
bold_style.fontName = 'Helvetica-Bold'

# Loop through each item in the JSON data and format the text
for item in data:
    # Add the "question" text with a bold style
    question_text = f"<b>Question:</b> {item['question']}"
    story.append(Paragraph(question_text, bold_style))

    # Add the "answer" text
    answer_text = f"<b>Answer:</b> {item['answer']}"
    story.append(Paragraph(answer_text, normal_style))

    # Add a space between each question-answer pair
    story.append(Spacer(1, 0.2 * inch))

# Create the PDF document
doc = SimpleDocTemplate(pdf_filename, pagesize=letter)

# Build the PDF with the created story
doc.build(story)

print(f"PDF created successfully at: {pdf_filename}")