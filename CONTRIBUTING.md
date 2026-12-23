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
- Os testes rodam sem chave. Os do classificador real usam o modelo de embeddings e são pulados se ele não puder ser baixado. Para o caminho com provedor real, use o provedor falso de `tests/test_provedor_real.py`.
- Número na documentação só entra se sair de um comando documentado. `tests/test_readme.py` compara o README e `docs/AVALIACAO.md` com a execução e falha se houver diferença.
- Os 106 textos de `detector.jsonl` estão congelados. Não treine nem escolha limiar com eles. Mudou o treino ou a validação? Rode `make treinar`, que registra os experimentos, e `tests/test_vazamento.py`.
- Mudou o detector? Rode `make avaliar` e `make redteam` e atualize os números do README e de `docs/AVALIACAO.md` no mesmo commit.
- Mudou `rag.py` ou `recuperacao.py`? Rode `make avaliar-rag`. As linhas de embeddings são conferidas à mão, com `ORQUESTRADOR_TESTAR_EMBEDDINGS=1`.
- Mexeu em um link, em um título ou em um diagrama? `tests/test_docs.py` confere links e âncoras entre os documentos. Ele não renderiza os diagramas: confira o mermaid no preview do GitHub ou com o `mmdc` do pacote `@mermaid-js/mermaid-cli`.
- Ferramenta nova nos servidores MCP é só de leitura. Escrita exige antes uma etapa de confirmação do usuário, que ainda não existe.
- Mudou dependência no `pyproject.toml`? Rode `make travar` e inclua os dois `requirements*.txt`.

## Commits

Mensagens em português, no estilo conventional commits: `feat:`, `fix:`, `test:`, `docs:`, `refactor:`, `build:`, `ci:`, `chore:`. Um assunto por commit.
