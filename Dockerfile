FROM python:3.12-slim

WORKDIR /filo
COPY requirements.txt .
# The OCR library brings the screen version of OpenCV, which needs parts a server does not have.
# The last line fetches the OCR models now, not at the first scanned page.
RUN pip install --no-cache-dir -r requirements.txt \
    && pip uninstall -y opencv-python \
    && pip install --no-cache-dir opencv-python-headless \
    && python -c "from rapidocr import RapidOCR; RapidOCR()"

COPY app app
COPY static static

# The app does not need administrator rights.
RUN useradd --create-home filo && mkdir data && chown filo data
USER filo

EXPOSE 8000
CMD ["uvicorn", "app.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
