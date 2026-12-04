# Como contribuir

## Ambiente

Python 3.11 ou 3.12.

```bash
make instalar        # cria .venv e instala as versões travadas
make verificar       # lint, formato, tipos e testes com cobertura
```

Sem `make`, os comandos equivalentes estão no `Makefile` e no `.github/workflows/ci.yml`.

## Regras

- Nada de chave, `.env` ou dado real no repositório. Os dados de `src/orquestrador/dados_exemplo/` são fictícios e devem continuar assim.
- Os testes rodam sem rede e sem chave. Para o caminho com provedor real, use o provedor falso de `tests/test_provedor_real.py`.
- Número no README só entra se sair de um comando documentado. `tests/test_readme.py` compara o README com a execução e falha se houver diferença.
- Mudou a regex de `guardrails.py`? Rode `make avaliar` e `make redteam` e atualize os números do README no mesmo commit.
- Mudou `rag.py` ou `recuperacao.py`? Rode `make avaliar-rag`. As linhas de embeddings do README só mudam com o extra instalado: `pip install -e ".[embeddings]"`.
- Ferramenta nova nos servidores MCP é só de leitura. Escrita exige antes uma etapa de confirmação do usuário, que ainda não existe.
- Mudou dependência no `pyproject.toml`? Rode `make travar` e inclua os dois `requirements*.txt`.

## Commits

Mensagens em português, no estilo conventional commits: `feat:`, `fix:`, `test:`, `docs:`, `refactor:`, `build:`, `ci:`, `chore:`. Um assunto por commit.
