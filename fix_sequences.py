import psycopg2
from config import Config

def fix_sequences():
    """Fix PostgreSQL sequences after manual ID insertion"""
    conn = psycopg2.connect(Config.DATABASE_URL)
    cur = conn.cursor()
    
    # Fix students table sequence
    cur.execute("SELECT MAX(id) FROM students")
    max_id = cur.fetchone()[0] or 0
    
    cur.execute(f"SELECT setval('students_id_seq', {max_id})")
    
    print(f"Fixed students sequence to {max_id}")
    
    conn.commit()
    cur.close()
    conn.close()

if __name__ == '__main__':
    fix_sequences()