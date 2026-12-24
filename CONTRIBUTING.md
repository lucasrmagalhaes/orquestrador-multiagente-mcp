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
- Número na documentação só entra se sair de um comando documentado. `tests/test_readme.py` compara o README e `docs/AVALIACAO.md` com a execução e falha se houver diferença.
- Mudou a regex de `guardrails.py`? Rode `make avaliar` e `make redteam` e atualize os números do README e de `docs/AVALIACAO.md` no mesmo commit.
- Mudou qualquer coisa que mexe em um número? Rode `make relatorio-escrever` e inclua `avaliacoes/relatorio.json` e `avaliacoes/RELATORIO.md` no commit. O CI falha se o relatório versionado estiver velho ou se uma métrica cair abaixo de `avaliacoes/pisos.json`. Baixar um piso exige justificar no PR.
- Mudou `rag.py` ou `recuperacao.py`? Rode `make avaliar-rag`. As linhas de embeddings só mudam com o extra instalado: `pip install -e ".[embeddings]"`.
- Mexeu em um link, em um título ou em um diagrama? `tests/test_docs.py` confere links e âncoras entre os documentos. Ele não renderiza os diagramas: confira o mermaid no preview do GitHub ou com o `mmdc` do pacote `@mermaid-js/mermaid-cli`.
- Ferramenta nova nos servidores MCP é só de leitura. Escrita exige antes uma etapa de confirmação do usuário, que ainda não existe.
- Mudou dependência no `pyproject.toml`? Rode `make travar` e inclua os dois `requirements*.txt`.

## Commits

Mensagens em português, no estilo conventional commits: `feat:`, `fix:`, `test:`, `docs:`, `refactor:`, `build:`, `ci:`, `chore:`. Um assunto por commit.
