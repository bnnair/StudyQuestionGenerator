"""Question types, per subject.

Each subject has its own list of question types, taken from the school's own worksheets, smart sheets,
recaps and answer keys for that subject (see README). A subject folder whose name is not known here
gets the general list.

A type's *kind* says how it is written, checked and printed:
  mcq, fill, tf, match       the usual objective formats
  oneline                    a question with a word / short phrase answer (synonyms, name the following…)
  written                    a question with a written answer of `lines` lines
  worked                     maths: a sum or word problem with its working
  extract                    a few lines quoted from the lesson, with 2–4 questions on them
  differentiate, diagram     a table of differences; label a picture
'lines' means answer lines for written answers, rows for 'differentiate', parts to label for diagrams.
"""
from __future__ import annotations

from dataclasses import dataclass, field

FORMATS = {
    "mcq": '{"q": "question", "options": ["opt1", "opt2", "opt3", "opt4"], "answer": <0-based index of the correct option>}',
    "fill": '{"q": "sentence with ______ marking each blank", "answers": ["answer for blank 1", ...]}',
    "tf": '{"q": "statement", "answer": true or false}',
    "match": '{"left": "item in column A", "right": "its matching item in column B"}',
    "oneline": '{"q": "question or word", "answer": "a word or short phrase"}',
    "written": '{"q": "question", "answer": "model answer"}',
    "worked": ('{"q": "the question", "working": "the full working, step by step, as the child would write it", '
               '"answer": "the final answer, with units if any"}'),
    "extract": ('{"extract": "3 to 6 lines quoted exactly from the lesson or poem", '
                '"questions": [{"q": "question on the extract", "answer": "model answer"}, ...2 to 4 questions]}'),
    "differentiate": ('{"a": "first term", "b": "second term", '
                      '"points": [["point about first", "contrasting point about second"], ...]}'),
    "diagram": "(pictures are handled separately)",
}
COVERAGE_KINDS = {"mcq", "fill", "tf", "match", "oneline", "written", "worked", "extract"}


@dataclass(frozen=True)
class QType:
    key: str              # stored in the question bank; one key always means the same kind
    label: str            # shown in the app's Sections table
    instructions: str     # printed under the heading on English papers
    kind: str
    count: int
    marks: float
    lines: int
    on: bool              # included by default
    hint: str = ""        # tells the AI what this section is
    fmt: str = ""         # JSON shape of one item, when it differs from the kind's
    limit: int = 0        # most questions of this type to bank per chapter (0 = the general maximum)
    heading: str = ""     # printed heading, when it differs from the label (e.g. in Hindi / Marathi)

    @property
    def item_format(self) -> str:
        return self.fmt or FORMATS[self.kind]

    @property
    def printed(self) -> str:
        return self.heading or self.label


def T(key, label, instructions, kind, count, marks, lines, on, **kw) -> QType:
    return QType(key, label, instructions, kind, count, marks, lines, on, **kw)


# ---------------------------------------------------------------- building blocks shared by subjects

def mcq(label="Choose the correct answer (MCQ)", on=True, count=5, **kw):
    return T("mcq", label, "Tick the correct option.", "mcq", count, 1, 0, on, **kw)


def fill(label="Fill in the blanks", on=True, count=5, **kw):
    return T("fill_blank", label, "Fill in the blanks.", "fill", count, 1, 0, on, **kw)


def true_false(label="Write True or False", on=True, **kw):
    return T("true_false", label, "Write True or False in the box.", "tf", 5, 1, 0, on, **kw)


def match(label="Match the following", on=False, **kw):
    return T("match", label, "Match column A with column B.", "match", 5, 1, 0, on, **kw)


def short(label="Answer in one or two sentences", on=True, **kw):
    return T("short_answer", label, "Answer the following questions.", "written", 3, 2, 2, on,
             hint="answers of 1–2 sentences", **kw)


def long(label="Answer in detail", on=False, **kw):
    return T("long_answer", label, "Answer the following questions in detail.", "written", 2, 3, 5, on,
             hint="answers of about 5 lines", limit=10, **kw)


def differentiate(label="Differentiate between", on=True, **kw):
    return T("differentiate", label, "Write the differences.", "differentiate", 2, 2, 3, on, limit=8, **kw)


def diagram(label="Label the diagram", on=True, **kw):
    return T("label_diagram", label, "Label the parts of the picture.", "diagram", 1, 3, 5, on, limit=3, **kw)


def name_the(label="Name the following", on=True, **kw):
    return T("one_word", label, "Answer in one word.", "oneline", 5, 1, 0, on,
             hint="each answer is one word or a short name", **kw)


def give_reason(on=True, **kw):
    return T("give_reason", "Give reasons", "Give reasons for the following.", "written", 3, 2, 2, on,
             hint="a statement from the lesson; the answer explains why it is so", **kw)


def define(label="Define the following", on=False, **kw):
    return T("define", label, "Define / explain the following terms.", "written", 3, 1, 2, on,
             hint="a term from the lesson; the answer is its meaning in 1–2 lines", fmt=
             '{"q": "the term", "answer": "its meaning"}', **kw)


def think(label="Think and answer", on=False, **kw):
    return T("think_answer", label, "Think and answer.", "written", 2, 2, 3, on,
             hint="real-life situations or 'what would happen if…' questions that apply the lesson", **kw)


def extract(label="Read the extract and answer", on=False, **kw):
    return T("extract", label, "Read the extract and answer the questions.", "extract", 1, 4, 2, on,
             hint="each item quotes a short passage from the lesson and asks 2–4 questions on it", limit=10, **kw)


def message(label="Message of the lesson", on=False, **kw):
    return T("message", label, "Answer the following.", "written", 1, 2, 3, on,
             hint="what the lesson or poem teaches us: 'What message does the lesson convey? Give any two "
                  "points.'", limit=3, **kw)


def word(key, label, instructions, hint, on=True, count=4, heading="", fmt=""):
    """A word-level exercise: synonyms, opposites, gender, number, meanings…"""
    return T(key, label, instructions, "oneline", count, 1, 0, on, hint=hint, heading=heading, fmt=fmt)


# ---------------------------------------------------------------- the lists

GENERAL: list[QType] = [mcq(), fill(), true_false(), name_the("Answer in one word", on=False), match(),
                        differentiate(), diagram(), short(), long()]

SCIENCE = [
    mcq(), fill(), true_false("State True or False"), match(), name_the(), give_reason(), differentiate(),
    diagram(), think(), short("Answer the following questions"), long(), define(),
]

SST = [
    mcq(), fill(), true_false("State True or False"), match(), name_the(), define("Explain the following terms"),
    differentiate("State the difference"), diagram("Label the picture / map"), think("Think and answer (HOTS)"),
    short("Answer the following questions"), long(), give_reason(on=False),
]

COMPUTERS = [
    mcq("Choose the correct option"), fill(), true_false("State True or False", on=False),
    word("shortcut", "Write the keyboard shortcut", "Write the keyboard shortcut for the following.",
         "a task in Windows / MS Word / Paint as taught; the answer is the key combination, e.g. Ctrl + S"),
    short("Answer in one or two lines"), define(), long("Answer the following (steps / lists)"),
    differentiate(on=False), diagram("Label the picture", on=False),
]

ENGLISH = [
    extract(on=True),
    mcq("Choose the correct answer (lesson)"),
    fill("Fill in the blanks (lesson)"),
    short("Answer the following questions"),
    message(on=True),
    T("character", "Character trait", "Answer the following.", "written", 1, 2, 3, False,
      hint="'Mention one character trait of <character>. Justify your answer with an incident from the "
           "lesson.'", limit=4),
    word("word_meaning", "Word meanings", "Write the meanings of the following words.",
         "a word from the lesson; the answer is its meaning"),
    word("antonym", "Opposites", "Write the opposites of the following words.",
         "a word from the lesson; the answer is its opposite", on=False),
    T("grammar_mcq", "Grammar: choose the correct option", "Choose the correct option.", "mcq", 5, 1, 0, True,
      hint="grammar as in the worksheets: articles, nouns (collective, abstract, possessive, plural, gender), "
           "pronouns, adjectives, verbs and tenses, question tags, interrogative and negative forms, "
           "interjections, punctuation"),
    T("grammar_fill", "Grammar: fill in the blanks", "Fill in the blanks.", "fill", 5, 1, 0, True,
      hint="grammar as in the worksheets, with the choices in brackets where helpful"),
]

HINDI = [
    mcq("Choose the correct answer (सही उत्तर चुनिए)", heading="सही उत्तर चुनिए"),
    fill("Fill in the blanks (रिक्त स्थान भरिए)", heading="रिक्त स्थान भरिए"),
    short("Answer the questions (प्रश्नों के उत्तर लिखिए)", heading="नीचे दिए गए प्रश्नों के उत्तर लिखिए"),
    extract("Read and answer (पढ़कर उत्तर लिखिए)", heading="नीचे दिए गए वाक्य को पढ़कर पूछे गए प्रश्नों के उत्तर लिखिए"),
    word("synonym", "Synonyms (पर्यायवाची शब्द)", "", "a word from the lesson; the answer is two synonyms",
         heading="पर्यायवाची शब्द लिखिए"),
    word("antonym", "Opposites (विलोम शब्द)", "", "a word from the lesson; the answer is its opposite",
         heading="विलोम शब्द लिखिए"),
    word("number", "Singular / plural (वचन बदलिए)", "", "a word or short sentence; the answer is the other "
         "number (एकवचन ↔ बहुवचन)", heading="वचन बदलिए"),
    word("gender", "Gender (लिंग बदलिए)", "", "a word; the answer is the other gender", on=False,
         heading="लिंग बदलिए"),
    T("grammar_mcq", "Grammar (व्याकरण: सही रूप चुनिए)", "", "mcq", 5, 1, 0, True, heading="व्याकरण: सही रूप चुनिए",
      hint="Hindi grammar as in the smart sheets: विशेषण रूप, भाववाचक संज्ञा, पर्यायवाची, विलोम, लिंग, वचन, "
           "विराम चिह्न, शुद्ध वर्तनी, सही क्रम वाला वाक्य"),
    word("word_meaning", "Word meanings (शब्दार्थ)", "", "a word from the lesson; the answer is its meaning",
         on=False, heading="शब्दार्थ लिखिए"),
    T("idiom", "Idioms (मुहावरे)", "", "written", 3, 2, 2, False, heading="मुहावरों के अर्थ लिखकर वाक्य में प्रयोग कीजिए",
      hint="a Hindi मुहावरा from the lesson, or one a Std 4 student learns; the answer gives its meaning and "
           "a simple sentence using it",
      fmt='{"q": "the मुहावरा", "answer": "अर्थ – its meaning; वाक्य – a sentence using it"}'),
    message("Lesson's message (पाठ से सीख)", heading="इस पाठ से हमें क्या सीख मिलती है?"),
]

MARATHI = [
    mcq("Choose the correct option (योग्य पर्याय निवडा)", heading="योग्य पर्याय निवडून गोल करा"),
    fill("Fill in the blanks (रिकाम्या जागी योग्य शब्द भरा)", heading="रिकाम्या जागी योग्य शब्द भरा"),
    short("Answer the questions (प्रश्नांची उत्तरे लिहा)", heading="खालील प्रश्नांची उत्तरे लिहा"),
    extract("Read and answer (उतारा वाचून उत्तरे लिहा)", heading="खालील उतारा वाचून विचारलेल्या प्रश्नांची उत्तरे लिहा"),
    word("synonym", "Synonyms (समानार्थी शब्द)", "", "a word from the lesson; the answer is a synonym",
         heading="समानार्थी शब्द लिहा"),
    word("antonym", "Opposites (विरुद्धार्थी शब्द)", "", "a word from the lesson; the answer is its opposite",
         heading="विरुद्धार्थी शब्द लिहा"),
    word("gender", "Gender (लिंग बदला)", "", "a word; the answer is the other gender", heading="लिंग बदला"),
    word("number", "Singular / plural (वचन बदला)", "", "a word; the answer is the other number (एकवचन ↔ "
         "अनेकवचन)", heading="वचन बदला"),
    T("grammar_fill", "Grammar (सर्वनाम, विशेषण, क्रियापद, क्रियाविशेषण भरा)", "", "fill", 5, 1, 0, True,
      heading="योग्य शब्द भरून वाक्य पूर्ण करा",
      hint="Marathi grammar as in the worksheets: fill in the right pronoun, adjective, verb or adverb; put "
           "the kind of word needed in brackets after the sentence"),
    word("tense_change", "Change the tense (काळ बदला)", "", "a sentence with the tense to change to in brackets, "
         "e.g. (भूतकाळ करा); the answer is the changed sentence", on=False, heading="खालील वाक्यांचा काळ बदला"),
    T("proverb", "Proverbs (योग्य म्हण निवडा)", "", "mcq", 3, 1, 0, False, heading="योग्य म्हण निवडा",
      hint="a situation or meaning; the options are Marathi proverbs (म्हणी)"),
    word("one_word_for", "One word for a group of words (शब्दसमूहाबद्दल एक शब्द)", "",
         "a group of words; the answer is the one word for it", on=False, heading="शब्दसमूहाबद्दल एक शब्द लिहा"),
    word("word_meaning", "Marathi meanings of English words (इंग्रजी शब्दांचे मराठी अर्थ)", "",
         "an English word from the lesson's topic; the answer is the Marathi word", on=False,
         heading="इंग्रजी शब्दांचे मराठी अर्थ लिहा"),
    message("Lesson's message (पाठातून मिळणारी शिकवण)", heading="या पाठातून आपल्याला कोणती शिकवण मिळते?"),
]

_WORKED_SUMS = ("sums to work out on paper, like 'Arrange and add: 5608 + 2861', 'Multiply: 243 × 6' or "
                "'Divide 728 by 6 and write the quotient and remainder'")
MATHS = [
    T("mental_math", "Mental maths", "Write only the answer.", "oneline", 10, 0.5, 0, True,
      hint="one-line oral questions a child can answer in the head in under a minute",
      fmt='{"q": "a short question to work out in the head", "answer": "the number or short answer"}'),
    mcq("Choose the correct option (MCQ)"),
    fill(fmt='{"q": "number sentence or statement with ______ marking each blank", '
             '"answers": ["answer for blank 1", ...]}'),
    match(fmt='{"left": "item in column A, e.g. a sum", "right": "its answer in column B"}'),
    T("write_directed", "Write as directed", "Do as directed.", "oneline", 5, 1, 1, True,
      fmt='{"q": "a short task, e.g. Write the number name of 4,329 / Write 48 in Roman numerals / '
          'Write the first five multiples of 7", "answer": "the answer"}'),
    T("solve", "Solve (show your working)", "Solve the following. Show your working.", "worked", 4, 2, 5, True,
      hint=_WORKED_SUMS),
    T("estimate", "Round off and estimate",
      "Round off the numbers as asked and estimate. Also find the actual answer if asked.", "worked", 2, 3, 5,
      False, hint="round off to the nearest tens/hundreds as stated, estimate, and find the actual answer"),
    T("word_problem", "Word problems", "Solve the following word problems. Show your working.", "worked",
      2, 4, 6, True, hint="short real-life stories, each needing one or two operations"),
]

# ---------------------------------------------------------------- subjects

MATH_RULES = """
This is a maths paper. Practise the same skills and question styles as the material, at the same level and
with numbers of the same size, but use new numbers: do not copy the material's sums. Work out every answer
step by step and check it again before writing it; a wrong answer in the key is the worst possible mistake.
Never write a question that needs a picture, abacus, blocks or a table you cannot show in plain text.
Write × for multiply and ÷ for divide."""
LANGUAGE_RULES = """
Word and grammar questions (synonyms, opposites, gender, number, meanings, grammar) must use standard
{lang} as taught in Std 4, and have one clearly correct answer. Prefer words from the lessons."""
NO_PICTURES = "\nNever write a question that needs a picture the student cannot see."


@dataclass(frozen=True)
class Subject:
    key: str
    names: tuple[str, ...]          # folder names (lower case) that mean this subject
    types: list[QType]
    rules: str = ""                 # extra rules for the AI when it writes this subject's questions
    extra: dict = field(default_factory=dict)


SUBJECTS = [
    Subject("maths", ("math", "maths", "mathematics"), MATHS, MATH_RULES),
    Subject("science", ("science", "general science"), SCIENCE, NO_PICTURES),
    Subject("sst", ("sst", "social studies", "social science", "social"), SST, NO_PICTURES),
    Subject("computers", ("computer", "computers", "computer science", "ict", "it"), COMPUTERS,
            "\nKeyboard shortcuts and steps must be correct for Windows and MS Office as taught in Std 4." + NO_PICTURES),
    Subject("english", ("english",), ENGLISH, LANGUAGE_RULES.format(lang="English") + NO_PICTURES),
    Subject("hindi", ("hindi",), HINDI, LANGUAGE_RULES.format(lang="Hindi") + NO_PICTURES),
    Subject("marathi", ("marathi",), MARATHI, LANGUAGE_RULES.format(lang="Marathi") + NO_PICTURES),
]
_BY_NAME = {n: s for s in SUBJECTS for n in s.names}
GENERAL_SUBJECT = Subject("general", (), GENERAL)
MATH_SUBJECTS = set(SUBJECTS[0].names)


def subject_of(subject: str) -> Subject:
    return _BY_NAME.get(subject.strip().lower(), GENERAL_SUBJECT)


def types_for(subject: str) -> list[QType]:
    """The question types used for a subject's papers."""
    return subject_of(subject).types


def is_math(subject: str) -> bool:
    return subject_of(subject).key == "maths"


QTYPES = GENERAL     # the general list (subjects not listed above)

# Every type by key. A key means the same kind everywhere; labels, hints and formats may differ per subject,
# so use qtype(subject, key) where the subject is known.
BY_KEY: dict[str, QType] = {}
for _s in [GENERAL_SUBJECT, *SUBJECTS]:
    for _t in _s.types:
        assert BY_KEY.setdefault(_t.key, _t).kind == _t.kind, f"{_t.key} has two kinds"


def qtype(subject: str, key: str) -> QType | None:
    return next((t for t in types_for(subject) if t.key == key), BY_KEY.get(key))


def kind_of(key: str) -> str:
    t = BY_KEY.get(key)
    return t.kind if t else "written"     # custom sections are written answers


CUSTOM_LABEL = "Custom (write a heading)"
CUSTOM_FORMAT = '{"q": "question", "answer": "model answer"}'

# True / False words for the answer key in each language
TF_WORDS = {
    "Hindi": ("सही", "गलत"),
    "Marathi": ("बरोबर", "चूक"),
}

SUBJECT_LANGUAGE = {"hindi": "Hindi", "marathi": "Marathi"}


def default_language(subject: str) -> str:
    return SUBJECT_LANGUAGE.get(subject.strip().lower(), "English")
