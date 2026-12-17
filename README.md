# Succezo RAG Chatbot

**A local-first chatbot for querying your own knowledge sources.**

[Visit Succezo](https://succezo.com/) · [Architecture](ARCHITECTURE.md) · [Project documentation](docs/)

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-API-009688?logo=fastapi&logoColor=white)
![Streamlit](https://img.shields.io/badge/Streamlit-UI-FF4B4B?logo=streamlit&logoColor=white)

## Overview

The application pairs a FastAPI backend with a Streamlit interface for document ingestion and retrieval-grounded chat. It supports local model configuration and can start in extractive mode without a model.

- Knowledge ingestion and retrieval
- Chat interface and API
- Configurable local inference and embeddings
- Optional container deployment

## Quick start

Create a Python 3.11 or later virtual environment and activate it using your shell.

~~~bash
python -m venv .venv
python -m pip install -e ".[dev]"
cp .env.example .env
python run.py --no-browser
~~~

The backend defaults to `http://localhost:8000` and the UI to `http://localhost:8501`. Use `python run.py --backend-only` for the API alone. Install `.[full]` for local model and embedding extras.

## Development

~~~bash
python -m pytest -q
ruff check app tests frontend scripts
~~~

For containers, see [docker-compose.yml](docker-compose.yml).

## Security

Set a strong `API_KEY` before sharing the service. Keep the Streamlit interface behind authentication and TLS for network deployments. Model files and local data belong outside Git.

## License

No license file is included. Contact the project owner for reuse terms.
