import os

class Config:
    SECRET_KEY = os.environ.get('SECRET_KEY') or 'your-secret-key-change-in-production'
    
    # Database configuration
    DB_HOST = os.environ.get('DB_HOST', 'localhost')
    DB_PORT = os.environ.get('DB_PORT', '5432')
    DB_NAME = os.environ.get('DB_NAME', 'attendance_system') 
    DB_USER = os.environ.get('DB_USER', 'postgres')
    DB_PASSWORD = os.environ.get('DB_PASSWORD', 'your-db-password') #CHANGE
    
    # Email configuration
    SMTP_SERVER = os.environ.get('SMTP_SERVER', 'smtp.gmail.com')
    SMTP_PORT = os.environ.get('SMTP_PORT', '587')
    EMAIL_ADDRESS = os.environ.get('EMAIL_ADDRESS', 'EMAIL_ADDRESS') #CHANGE
    EMAIL_PASSWORD = os.environ.get('EMAIL_PASSWORD', 'APP_PASSWORD') #CHANGE
    
    # Digital signature for immutability
    DIGITAL_SIGNATURE_SECRET = os.environ.get('DIGITAL_SIGNATURE_SECRET') or 'your-digital-signature-secret-key-change-in-production'
