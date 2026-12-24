.PHONY: ajuda instalar lint formatar tipos testes verificar redteam avaliar avaliar-rag avaliar-tarefas relatorio relatorio-escrever demo demo-local latencia servir travar limpar

PYTHON ?= python3
VENV ?= .venv
BIN := $(VENV)/bin

ajuda:
	@echo "make instalar   cria o venv e instala as versões travadas"
	@echo "make verificar  lint, formato, tipos e testes com cobertura (o mesmo que o CI)"
	@echo "make redteam    roda a suíte de injeção no fluxo inteiro"
	@echo "make avaliar    mede o detector no conjunto rotulado"
	@echo "make avaliar-rag  mede o recuperador (recall@k e MRR)"
	@echo "make avaliar-tarefas  roda 37 pedidos de ponta a ponta"
	@echo "make relatorio  confere pisos e o relatório versionado em avaliacoes/ (o mesmo que o CI)"
	@echo "make relatorio-escrever  regenera avaliacoes/relatorio.json e RELATORIO.md"
	@echo "make demo       sobe o docker compose em modo mock e roda o smoke test"
	@echo "make demo-local a mesma demo sem Docker, com o Python do venv"
	@echo "make latencia   mede a leitura por MCP stdio"
	@echo "make servir     sobe o serviço HTTP na porta 8080"
	@echo "make travar     regenera requirements*.txt com uv"

$(BIN)/python:
	$(PYTHON) -m venv $(VENV)

instalar: $(BIN)/python
	$(BIN)/pip install -r requirements-dev.txt
	$(BIN)/pip install --no-deps -e .

lint:
	$(BIN)/ruff check .
	$(BIN)/ruff format --check .

formatar:
	$(BIN)/ruff check --fix .
	$(BIN)/ruff format .

tipos:
	$(BIN)/mypy

testes:
	$(BIN)/pytest -q --cov

verificar: lint tipos testes

redteam:
	LLM_PROVIDER=mock ORQUESTRADOR_MCP=processo $(BIN)/python -m orquestrador redteam

avaliar:
	$(BIN)/python -m orquestrador avaliar

avaliar-rag:
	$(BIN)/python -m orquestrador avaliar-rag

avaliar-tarefas:
	LLM_PROVIDER=mock $(BIN)/python -m orquestrador avaliar-tarefas

relatorio:
	LLM_PROVIDER=mock ORQUESTRADOR_MCP=processo $(BIN)/python -m orquestrador relatorio

relatorio-escrever:
	LLM_PROVIDER=mock ORQUESTRADOR_MCP=processo $(BIN)/python -m orquestrador relatorio --escrever

demo:
	./scripts/demo.sh

demo-local:
	DEMO_MODO=local PYTHON=$(BIN)/python ./scripts/demo.sh

latencia:
	$(BIN)/python scripts/latencia_mcp.py

servir:
	LLM_PROVIDER=mock $(BIN)/python -m orquestrador servir

travar:
	uv pip compile pyproject.toml --universal --python-version 3.11 --no-header -o requirements.txt
	uv pip compile pyproject.toml --extra dev --universal --python-version 3.11 --no-header -o requirements-dev.txt

limpar:
	rm -rf .pytest_cache .mypy_cache .ruff_cache .coverage htmlcov build dist src/*.egg-info
