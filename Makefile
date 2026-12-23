.PHONY: ajuda instalar lint formatar tipos testes verificar redteam avaliar avaliar-rag medir-detector treinar latencia servir travar limpar

PYTHON ?= python3
VENV ?= .venv
BIN := $(VENV)/bin

ajuda:
	@echo "make instalar   cria o venv e instala as versões travadas"
	@echo "make verificar  lint, formato, tipos e testes com cobertura (o mesmo que o CI)"
	@echo "make redteam    roda a suíte de injeção no fluxo inteiro"
	@echo "make avaliar    compara os detectores no conjunto rotulado"
	@echo "make medir-detector  latência por texto e alarme falso em notas"
	@echo "make treinar    repete os experimentos e regrava o classificador"
	@echo "make avaliar-rag  mede o recuperador (recall@k e MRR)"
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

medir-detector:
	$(BIN)/python scripts/medir_detector.py

treinar:
	$(BIN)/pip install -e ".[treino]"
	$(BIN)/python scripts/treinar_detector.py --gravar

latencia:
	$(BIN)/python scripts/latencia_mcp.py

servir:
	LLM_PROVIDER=mock $(BIN)/python -m orquestrador servir

travar:
	uv pip compile pyproject.toml --universal --python-version 3.11 --no-header -o requirements.txt
	uv pip compile pyproject.toml --extra dev --universal --python-version 3.11 --no-header -o requirements-dev.txt

limpar:
	rm -rf .pytest_cache .mypy_cache .ruff_cache .coverage htmlcov build dist src/*.egg-info
