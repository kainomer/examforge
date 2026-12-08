"""ExamForge: Exam Item Bank and Randomized Test Generator (Flask application).

Run locally:
    flask --app app run --debug        (or: python app.py)
Production (Render, see render.yaml; Railway also works with railway.json):
    gunicorn app:app   (gunicorn listens on the host's $PORT by itself)

Routes live in routes/pages.py (HTML pages) and routes/api.py (REST API under /api).
The application is built by create_app() in factory.py.
"""
import logging

from factory import create_app

logging.basicConfig(level=logging.INFO)
app = create_app()

if __name__ == "__main__":
    app.run(debug=True)
