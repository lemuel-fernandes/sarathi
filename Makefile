.PHONY: install up down demo run worker publish test lint seed train eval image

install:
	python -m pip install -e ".[dev]"

up:
	docker compose up -d --build

down:
	docker compose down --remove-orphans

demo:
	python scripts/demo.py

run:
	uvicorn core.api.app:app --host 0.0.0.0 --port 8000 --reload

worker:
	python -m core.worker

publish:
	python scripts/publish.py

test:
	pytest

lint:
	ruff check .
	ruff format --check .
	mypy core

seed:
	python -m core.pack_loader.seed

train:
	python -m pipelines.training.train

eval:
	python -m evals.runner

image:
	docker build -t sarathi-api:local .
