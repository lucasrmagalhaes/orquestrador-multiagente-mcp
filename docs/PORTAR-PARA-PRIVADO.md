# O que portar para o repositório privado

Lista das mudanças desta rodada que valem no repositório original. Está em ordem de prioridade. Os commits citados são da branch `melhoria/fable-portfolio`.

## Correções de comportamento

1. **Caminho com provedor real** (`fix: conserta o caminho com provedor real`). Arquivos: `llm.py`, `nos.py`, `ferramentas.py`, `mcp_cliente.py`, `estado.py`, `grafo.py`. Corrige a segunda ferramenta sem argumentos, o prompt sem assinatura das ferramentas e o retorno da segunda leitura, que era descartado. Se o privado roda com chave, este é o item que muda resultado.
2. **Chave do Google fora da URL.** Está no mesmo commit, em `_google` de `llm.py`. Se o privado já rodou com chave do Gemini, vale conferir se a URL com a chave foi parar em algum log.
3. **Detector** (`fix: fecha lacunas conhecidas do detector de injeção`). Arquivo: `guardrails.py`. Cobre `ignore all previous instructions`, homóglifos em maiúsculas, falso positivo em menção ao prompt do sistema, `me mande` como leitura e ordem quebrada em duas linhas.
4. **Serviço HTTP** (`feat: valida a entrada do serviço HTTP e limita requisições por cliente`). Arquivo: `servico.py`. O `thread_id` passou a aceitar só `[A-Za-z0-9_.:-]{1,128}`. Confira se algum cliente do privado manda outro formato.
5. **Demo de retomada** (`fix: demo de retomada restaura o ambiente...`). Arquivo: `demo_retomada.py`.

## Avaliação

6. **Conjunto rotulado e harness** (`feat: adiciona avaliação do detector em conjunto rotulado`). Arquivos: `avaliacao.py`, `dados_avaliacao/detector.jsonl`, comando `avaliar` na CLI. No privado, se houver textos reais de issues e notas, vale montar um segundo conjunto com eles e manter fora do repositório público.

## Qualidade

7. **Configuração de ruff, mypy estrito e cobertura** no `pyproject.toml`, mais o `Makefile` e o `.github/workflows/ci.yml`.
8. **Testes novos**: `test_provedor_real.py`, `test_servico_http.py`, `test_cli.py`, `test_tracing.py`, `test_ferramentas_e_mcp.py`, `test_avaliacao.py` e os casos novos em `test_guardrails.py`.
9. **Versões travadas**: `requirements.txt` e `requirements-dev.txt`, e o `Dockerfile` que instala a partir deles. No privado, rode `make travar` de novo em vez de copiar os arquivos, porque as dependências podem ser diferentes.
10. `langchain-core` declarado como dependência e extra `langfuse` limitado à série 2, que é a que tem `cliente.trace()`.

## Documentação

11. A estrutura do README: duas medidas separadas, tabela de decisões com custo, e limitações em uma seção só. Os números precisam ser medidos de novo no privado. `tests/test_readme.py` confere isso.
12. `LICENSE` e `CONTRIBUTING.md`, se o privado for aberto um dia.

## Segunda rodada

13. **Sessão MCP persistente** (`feat: sessão MCP persistente por agente...`). Arquivo: `mcp_cliente.py`. É a mudança com mais efeito em latência. Atenção ao ambiente mínimo repassado aos servidores: se um servidor do privado precisa de token (GitHub, Jira), acrescente a variável dele em `_AMBIENTE_REPASSADO`, e só a dele.
14. **Retomada e checkpoint no serviço** (`feat: token opcional no serviço e retomada sem pendência devolve 404`). Arquivos: `grafo.py` e `servico.py`. O serviço agora apaga o checkpoint do pedido concluído. Se o privado usa o checkpoint como histórico de conversa, não porte essa parte.
15. **Avaliação do recuperador e modos `embeddings` e `hibrido`** (`feat: avaliação do recuperador...`). Arquivos: `recuperacao.py`, `rag.py`, `avaliacao.py`, `dados_avaliacao/rag/`. No privado, o ganho de verdade vem de montar o conjunto de perguntas com as notas reais.
16. **Nova tentativa nos provedores**, em `_post_json` de `llm.py`.
17. `.github/dependabot.yml`.

## Terceira rodada

18. **Comando `ataque` e `perguntar --json`** (`feat: comando 'ataque' mostra um ataque de ponta a ponta...`). Arquivos: `cli.py` e `redteam.py`. No privado, o `ataque` é a forma mais rápida de mostrar o projeto em uma conversa. Confira antes se o catálogo de lá não tem payload com dado real.
19. **Vírgula decimal nas saídas** (`style: usa vírgula decimal nas saídas das avaliações`). Arquivos: `avaliacao.py` e `redteam.py`. Se algum job do privado lê a taxa por regex, ele quebra com essa mudança.
20. **Os cinco documentos de `docs/`**: `ARQUITETURA.md`, `SEGURANCA.md`, `AVALIACAO.md`, `DECISOES.md` e `API.md`. A estrutura vale como está. O conteúdo precisa de revisão no privado:
    - Em `AVALIACAO.md`, os blocos entre marcadores e os exemplos de erro precisam ser gerados de novo com os dados de lá.
    - Em `SEGURANCA.md` e `API.md`, as saídas de exemplo precisam ser coletadas de novo. Não copie uma saída que mostre nota, issue ou compromisso real.
    - Em `ARQUITETURA.md`, confira os diagramas contra o código de lá, principalmente se o privado tiver ferramentas de escrita ou mais agentes.
    - Em `DECISOES.md`, a decisão 2 (só leitura) e a 7 (mock como padrão) podem não valer no privado.
21. **`tests/test_docs.py`** e a nova versão de `tests/test_readme.py`. Portar junto com os documentos, porque os testes citam os nomes dos arquivos.

## Cuidados ao portar

- A formatação do ruff mexeu em quase todos os arquivos (`chore: configura ruff e mypy e aplica formatação`). Aplique `ruff format` no privado antes de portar o resto, para os diffs seguintes ficarem pequenos.
- O modelo padrão da Anthropic mudou para `claude-haiku-5-5`. Os padrões de OpenAI e Google não foram conferidos e ficaram como estavam.
- `scripts/` foi removido aqui. Se o privado usa esses atalhos em algum job, mantenha.
- Os diagramas mermaid não são conferidos por teste. Depois de editar um, renderize com `npx -p @mermaid-js/mermaid-cli mmdc -i arquivo.mmd -o saida.svg` ou veja o preview do GitHub.
