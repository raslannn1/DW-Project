"""Extract the official course spec text from Data_Wrangling_Projects.pdf for review."""
from pypdf import PdfReader

r = PdfReader("Data_Wrangling_Projects.pdf")
for i, page in enumerate(r.pages, 1):
    print(f"\n===== PAGE {i} =====")
    print(page.extract_text())
