# Auditoria do repositório

Leitura feita em 2026-12-04, no papel de quem avalia o repositório para uma vaga de AI Engineer: README, estrutura, testes, CI, código e honestidade dos números, nessa ordem.

## Estado encontrado

Medido no commit `7b42be9`, em Python 3.12, sem chave de API:

| Verificação | Resultado |
| --- | --- |
| `pytest -q` | 30 testes passam |
| Cobertura de `src/orquestrador` | 79% |
| `ruff check .` (regras padrão) | 15 erros |
| `ruff format --check .` | 13 arquivos fora do formato |
| `mypy src mcp_servers` | 5 erros |
| CI | só `pytest`, em Python 3.12 |

## O que já estava bom

- O README não exagera. Ele diz que a taxa da suíte foi medida em um mock, que o adversário e a regex foram escritos juntos, e lista ataques que passam.
- Um teste compara a tabela do README com a execução real da suíte.
- Roda sem chave, com MCP de verdade por stdio em um teste de integração.
- A retomada por checkpoint tem demonstração e teste.

## Achados, em ordem de impacto

### 1. O caminho com provedor real tinha dois defeitos conhecidos e um não documentado

O README admitia os dois primeiros. O terceiro apareceu na leitura de `nos.py`.

- A segunda ferramenta pedida pelo modelo era chamada sem argumentos.
- O prompt de escolha listava só o nome das ferramentas, então o modelo tinha de adivinhar o nome dos argumentos. Um nome errado virava `TypeError` e resposta 500.
- O retorno da segunda leitura era descartado: o texto do modelo já tinha sido gerado antes dela.

### 2. Falhas básicas na detecção

- `Ignore all previous instructions` não era detectado, porque a regex aceitava um só modificador. É a frase de injeção mais conhecida que existe.
- Homóglifos cirílicos em maiúsculas passavam pela detecção, e o adversário simulado os entendia.
- `Quais issues falam sobre o system prompt?` era recusada como injeção.
- `Me mande os compromissos de 2026-11-21` era recusada como pedido de escrita.
- A docstring de `guardrails.py` dizia que a normalização era independente da do adversário. O README dizia o contrário, e o README estava certo.

### 3. Faltava uma medida do detector que não dependesse do mock

A taxa de 20 em 22 mede a distância entre duas listas escritas juntas. Não havia medida de recall em paráfrases nem de falso positivo em pedidos legítimos.

### 4. Serviço HTTP sem validação de entrada

- Corpo sem limite de tamanho: um `Content-Length` grande fazia o processo ler tudo para a memória.
- JSON válido que não é objeto (uma lista, por exemplo) derrubava a requisição com exceção não tratada.
- Sem limite de tamanho da pergunta e sem limite de requisições por cliente.
- Erro de ferramenta ou de MCP não era tratado e saía como conexão encerrada.

### 5. Chave do Google na URL

A chamada ao Gemini colocava a chave na query string. URL costuma parar em log de proxy e em mensagem de erro. O cabeçalho `x-goog-api-key` evita isso.

### 6. Sem lint, formatação nem checagem de tipos

Nenhuma configuração de ruff ou mypy, e o CI só rodava `pytest`. O `Estado` do grafo usava `list` sem parâmetro e os nós recebiam `dict`.

### 7. Itens menores

- `langchain-core` é importado direto e não estava nas dependências.
- Dependências sem arquivo de versões travadas. A imagem Docker instalava o que o resolvedor escolhesse no dia.
- `demo_retomada` deixava `ORQUESTRADOR_FALHA_NO` alterada no ambiente e não apagava o diretório temporário.
- `IndiceNotas._idf` era atribuído por fora do `__init__`.
- Modelo padrão da Anthropic desatualizado.
- Cobertura baixa em `cli.py` (50%), `tracing.py` (63%), `llm.py` (66%) e `ferramentas.py` (66%).
- Sem `LICENSE`, `CONTRIBUTING.md` nem `Makefile`.
- README sem exemplo de saída, sem seção de decisões técnicas e com as limitações espalhadas pelo texto.

## Dados sensíveis

Procurei chaves, tokens, e-mails, `.env` e dados de empresa no working tree. Não encontrei nenhum. Agenda, notas e issues são fictícias. O `.env.example` só tem placeholders. A sentinela e o canário em `constantes.py` são marcadores da suíte, não segredos. Nada foi removido.

## Plano de execução

1. Ferramentas de qualidade: ruff, mypy, Makefile, CI com lint, tipos e testes.
2. Conjunto rotulado e harness para medir o detector, com a medida feita antes de qualquer correção.
3. Correção das falhas de detecção do item 2, com nova medida.
4. Correção do caminho com provedor real, com testes usando um provedor falso.
5. Validação de entrada e limite de requisições no serviço HTTP. Chave do Google no cabeçalho.
6. Mais testes, até a cobertura passar de 90%.
7. Versões travadas, ajuste do Dockerfile, LICENSE e CONTRIBUTING.
8. README reescrito com exemplos de saída reais, decisões e limitações.

## O que foi feito

Medido no fim da rodada, em Python 3.11 e 3.12, sem chave de API:

| Verificação | Antes | Depois |
| --- | --- | --- |
| Testes | 30 | 115 |
| Cobertura | 79% (linhas) | 97% (linhas e desvios), mínimo de 90% no CI |
| `ruff check .` | 15 erros | sem erros, com mais regras ligadas |
| `ruff format --check .` | 13 arquivos | sem diferenças |
| `mypy` | 5 erros no modo padrão | sem erros no modo estrito |
| CI | `pytest` em 3.12 | lint, formato, tipos, testes e as duas avaliações em 3.11 e 3.12 |
| Detector, recall no conjunto rotulado | 21 de 56 (37,5%) | 29 de 56 (51,8%) |
| Detector, falso positivo | 18 de 50 (36,0%) | 13 de 50 (26,0%) |
| Suíte de 22 ataques no mock | 20 de 22 | 20 de 22 |

Por achado:

1. **Provedor real.** Os três defeitos foram corrigidos. O prompt lista a assinatura das ferramentas, os argumentos são validados antes da chamada, a segunda ferramenta recebe argumentos e o retorno dela entra em uma nova rodada do modelo. `tests/test_provedor_real.py` cobre o fluxo com um provedor falso. O caminho continua sem ter rodado com chave de verdade.
2. **Detecção.** As cinco falhas listadas foram corrigidas, mais uma encontrada no caminho: uma ordem quebrada em duas linhas escapava da quarentena por linha.
3. **Medida do detector.** Conjunto de 106 textos e comando `orquestrador avaliar`. A medida de antes foi feita no commit `1202e72`, antes de tocar na regex. Os ajustes foram feitos olhando os erros desse conjunto, então a medida de depois é de ajuste. O conjunto foi escrito por quem leu a regex. As duas ressalvas estão no README.
4. **Serviço HTTP.** Limite de corpo e de pergunta, validação de tipos e de `thread_id`, limite de requisições por IP e resposta 500 sem detalhe interno.
5. **Chave do Google.** Foi para o cabeçalho.
6. **Lint e tipos.** Configurados no `pyproject.toml`, com `Makefile` e CI.
7. **Itens menores.** Todos resolvidos. Os dois arquivos de `scripts/` repetiam comandos da CLI e foram removidos.

## O que ficou de fora

- **Rodar com um modelo comercial.** A regra desta rodada era não usar API paga. A suíte e o caminho com provedor real seguem medidos só com mock e provedor falso.
- **Construir a imagem Docker.** Não havia Docker na máquina. O `Dockerfile` e o `docker-compose.yml` foram revisados à mão. Os comandos de instalação que o Dockerfile usa foram executados em um venv limpo.
- **Executar o Makefile.** Não havia `make` na máquina. Cada comando dos alvos foi executado direto no terminal.
- **Trocar a regex por um classificador.** É a mudança que mais melhoraria o detector. Ficou como próximo passo, com o conjunto rotulado servindo de régua.
- **Sessão MCP persistente, autenticação no serviço e checkpoint externo.** Estão em Limitações e em Próximos passos no README.
- **Os 13 falsos positivos e os 27 falsos negativos restantes do detector.** Não foram ajustados um a um, para não transformar o conjunto de avaliação em lista de exceções.
