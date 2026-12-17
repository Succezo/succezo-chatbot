.PHONY: run dev test lint format docker-up
run:  ## docker compose up (backend + frontend)
	docker compose up --build
dev:  ## backend only, local
	uvicorn app.main:app --reload --port 8000
frontend:  ## streamlit only (needs backend running)
	streamlit run frontend/app.py
test:
	pytest -q
lint:
	ruff check app tests frontend scripts 2>/dev/null || true
	mypy app 2>/dev/null || true
