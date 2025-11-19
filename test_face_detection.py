# test_face_detection.py
import cv2
import os
from insightface.app import FaceAnalysis

def test_face_detection():
    # Initialize face app
    face_app = FaceAnalysis(name='buffalo_l', providers=['CPUExecutionProvider'])
    face_app.prepare(ctx_id=0, det_size=(640, 640))  # Reduced size for faster processing
    
    dataset_path = 'dataset'
    
    for student_folder in os.listdir(dataset_path):
        student_path = os.path.join(dataset_path, student_folder)
        if os.path.isdir(student_path):
            print(f"\nTesting student: {student_folder}")
            
            for image_file in os.listdir(student_path):
                if image_file.lower().endswith(('.jpg', '.jpeg', '.png')):
                    image_path = os.path.join(student_path, image_file)
                    print(f"  Processing: {image_file}")
                    
                    img = cv2.imread(image_path)
                    if img is not None:
                        # Resize image if too large
                        height, width = img.shape[:2]
                        if height > 1000 or width > 1000:
                            scale = min(1000/height, 1000/width)
                            new_width = int(width * scale)
                            new_height = int(height * scale)
                            img = cv2.resize(img, (new_width, new_height))
                            print(f"    Resized to: {new_width}x{new_height}")
                        
                        faces = face_app.get(img)
                        print(f"    Faces detected: {len(faces)}")
                        
                        if len(faces) == 0:
                            print(f"    ⚠️ No faces detected in {image_file}")
                        else:
                            for i, face in enumerate(faces):
                                bbox = face.bbox.astype(int)
                                print(f"      Face {i+1}: bbox {bbox.tolist()}")
                    else:
                        print(f"    ❌ Failed to load image: {image_file}")

if __name__ == '__main__':
    test_face_detection()