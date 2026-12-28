"""
Seeds the questions table with a starter trivia bank.
Run automatically on first launch of app.py, or manually:
    python3 seed_questions.py
"""
import sqlite3
import os

DB_PATH = os.path.join(os.path.dirname(__file__), "quizarena.db")

QUESTIONS = [
    # (category, question, a, b, c, d, correct)
    ("Geography", "Which country has the largest population in Africa?", "Egypt", "Nigeria", "Ethiopia", "South Africa", "b"),
    ("Geography", "The Nile river flows into which sea?", "Red Sea", "Black Sea", "Mediterranean Sea", "Arabian Sea", "c"),
    ("Geography", "What is the smallest country in the world?", "Monaco", "San Marino", "Vatican City", "Liechtenstein", "c"),
    ("Geography", "Which desert is the largest in the world?", "Sahara", "Gobi", "Antarctic", "Arabian", "c"),
    ("Science", "What gas do plants absorb from the atmosphere for photosynthesis?", "Oxygen", "Nitrogen", "Carbon dioxide", "Hydrogen", "c"),
    ("Science", "What is the hardest natural substance on Earth?", "Gold", "Diamond", "Quartz", "Iron", "b"),
    ("Science", "How many bones are in the adult human body?", "186", "206", "226", "246", "b"),
    ("Science", "What planet is known as the Red Planet?", "Venus", "Jupiter", "Mars", "Saturn", "c"),
    ("Technology", "Which engineer designed the Apple I computer?", "Bill Gates", "Steve Wozniak", "Elon Musk", "Jeff Bezos", "b"),
    ("Technology", "What does 'HTTP' stand for?", "Hyper Transfer Text Protocol", "HyperText Transfer Protocol", "High Text Transmission Process", "Home Tool Transfer Protocol", "b"),
    ("Technology", "Which language is primarily used for styling web pages?", "HTML", "CSS", "Python", "SQL", "b"),
    ("Technology", "What does 'SQL' stand for?", "Structured Query Language", "Simple Question Language", "Sequential Query Logic", "System Query Language", "a"),
    ("History", "In what year did World War II end?", "1943", "1945", "1947", "1950", "b"),
    ("History", "Who was the first president of the United States?", "Thomas Jefferson", "John Adams", "George Washington", "Benjamin Franklin", "c"),
    ("History", "The Great Pyramid of Giza was built for which pharaoh?", "Tutankhamun", "Khufu", "Ramesses II", "Akhenaten", "b"),
    ("History", "Which ancient civilization built Machu Picchu?", "Aztec", "Maya", "Inca", "Olmec", "c"),
    ("Sports", "How many players are on a standard soccer team on the field?", "9", "10", "11", "12", "c"),
    ("Sports", "In which sport would you perform a slam dunk?", "Volleyball", "Basketball", "Tennis", "Badminton", "b"),
    ("Sports", "How often are the Summer Olympic Games held?", "Every 2 years", "Every 3 years", "Every 4 years", "Every 5 years", "c"),
    ("Pop Culture", "Which movie features the song 'Let It Go'?", "Moana", "Frozen", "Tangled", "Encanto", "b"),
    ("Pop Culture", "Which 2009 science-fiction film takes place on Pandora?", "Avengers: Endgame", "Titanic", "Avatar", "Star Wars", "c"),
    ("General Knowledge", "What is the capital of Japan?", "Osaka", "Kyoto", "Tokyo", "Nagoya", "c"),
    ("General Knowledge", "In the seven-continent model, how many continents are there?", "5", "6", "7", "8", "c"),
    ("General Knowledge", "What is the currency of the United Kingdom?", "Euro", "Dollar", "Pound sterling", "Franc", "c"),
]


def seed(db_path=DB_PATH):
    db = sqlite3.connect(db_path)
    existing = db.execute("SELECT COUNT(*) FROM questions").fetchone()[0]
    if existing == 0:
        db.executemany(
            """INSERT INTO questions
               (category, question_text, option_a, option_b, option_c, option_d, correct_option)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            QUESTIONS,
        )
        db.commit()
        print(f"Seeded {len(QUESTIONS)} questions.")
    else:
        print(f"Questions table already has {existing} rows, skipping seed.")
    db.close()


if __name__ == "__main__":
    seed()
