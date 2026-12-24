# Auditoria do repositório

Leitura feita em 2026-12-04, nesta ordem: README, estrutura, testes, CI, código e honestidade dos números.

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
- **Checkpoint em armazenamento externo.** Está em Limitações e em Próximos passos no README.
- **Os 13 falsos positivos e os 27 falsos negativos restantes do detector.** Não foram ajustados um a um, para não transformar o conjunto de avaliação em lista de exceções.

## Segunda rodada

Revisão do que a primeira rodada deixou, feita no mesmo dia. Os números da tabela acima são do fim da primeira rodada. Os desta seção são do fim da segunda.

### Defeitos encontrados na revisão

- **Retomar uma thread desconhecida ou já concluída** levantava `EmptyInputError` do LangGraph e saía como 500. Agora é `NadaParaRetomar` e 404.
- **O checkpoint em memória do serviço crescia sem limite**, um registro por pedido, e permitia reler a resposta de um pedido concluído com o `thread_id`. O serviço passou a apagar o checkpoint de cada pedido concluído.
- **Os servidores MCP herdavam todo o ambiente do orquestrador**, com as chaves de LLM e de tracing. Agora recebem uma lista curta de variáveis.
- **Um erro dentro de uma ferramenta no modo `processo`** derrubava o pedido. No modo `stdio` o mesmo erro já virava bloqueio. Os dois modos agora se comportam igual.
- **O índice TF-IDF era refeito a cada busca.** Agora é reaproveitado enquanto os arquivos não mudam.

### O que foi acrescentado

1. **Sessão MCP persistente por agente**, com descoberta por `list_tools`, reabertura quando o servidor cai ou o diretório de dados muda, tempo limite e encerramento na saída. Um teste de contrato confere que cada servidor anuncia exatamente a lista de leitura do seu agente. Medido com `python scripts/latencia_mcp.py`, em três execuções: primeira leitura de 820 a 909 ms, mediana das 50 seguintes entre 1,1 e 1,4 ms. Antes, toda leitura pagava o custo da primeira.
2. **Avaliação do recuperador**: 12 notas fictícias, 36 perguntas, recall@1, recall@3 e MRR@5, com o comando `orquestrador avaliar-rag`.
3. **Recuperadores `embeddings` e `hibrido`**, opcionais, com um modelo local em CPU. Resultado no topo 1: TF-IDF 18 de 36, embeddings 29 de 36, híbrido 26 de 36. O híbrido por fusão simples ficou abaixo dos embeddings e não foi ajustado. O padrão continua sendo o TF-IDF.
4. **Token opcional no serviço HTTP** (`ORQUESTRADOR_TOKEN`).
5. **Nova tentativa nas chamadas aos provedores** em 429, 5xx e falha de rede, com espera crescente.
6. **Dependabot** para pip e GitHub Actions.

### Ressalvas desta rodada

- As linhas de embeddings e do híbrido no README foram medidas em um venv separado, com fastembed 0.9.1. O CI não instala esse extra e confere só as linhas do TF-IDF. Para conferir a tabela inteira: `pip install -e ".[embeddings]"` e `ORQUESTRADOR_TESTAR_EMBEDDINGS=1 pytest tests/test_readme.py`.
- O conjunto do recuperador foi escrito por uma pessoa só, e as paráfrases evitam de propósito os termos dos documentos.
- A máquina desta rodada estava sobrecarregada por outros processos (load average acima de 100). A suíte leva de 5 a 20 segundos quando a máquina está livre e levou vários minutos nos picos. Os tempos limite dos testes de rede local foram alargados por causa disso. Em duas execuções durante um pico, um teste de integração por stdio (`test_servidor_anuncia_exatamente_a_lista_de_leitura_do_agente[notas]`) falhou. Não consegui reproduzir a falha com o teste isolado, nem em outras execuções completas, nem com carga artificial de CPU. Atribuo ao tempo de subida do processo sob disputa de disco, mas não confirmei a causa.
- Não criei o `.pre-commit-config.yaml`: a política de permissões do ambiente bloqueou a escrita desse arquivo. O `CONTRIBUTING.md` continua apontando para `make verificar`.

## Terceira rodada: documentação

Feita no mesmo dia, com foco em documentação. Os números de teste desta seção são do fim da terceira rodada: 161 testes, 97% de cobertura.

### O que estava errado ou faltando

- **O README dizia "sem retry"** na tabela de decisões, depois de a nova tentativa ter sido implementada na segunda rodada. Nenhum teste conferia essa linha.
- **A contagem de testes do README estava atrasada** (150, com 155 na suíte).
- **Os números misturavam ponto e vírgula decimal**: `90.9%` em uma frase e `51,8%` em outra. As saídas da CLI passaram a usar vírgula.
- **O README dizia "antes dos ajustes desta rodada"**, que só faz sentido para quem leu esta auditoria.
- **Não havia como ver um ataque acontecer.** A suíte imprimia uma tabela de bloqueado ou vazou. Faltava mostrar o payload, o que o modelo recebe no lugar dele e a resposta.
- **Um diagrama só**, e nenhum de sequência, de estados ou do ciclo de vida da sessão MCP.
- **As decisões tinham motivo e custo, sem as alternativas descartadas.**
- **Não havia modelo de ameaças.** As camadas de defesa estavam descritas, sem dizer contra quem.
- **Os códigos de resposta do serviço estavam em um parágrafo corrido.**

### O que foi feito

1. **Comando `ataque`** e opção `perguntar --json` na CLI, para a documentação poder mostrar saídas reais.
2. **`docs/ARQUITETURA.md`**, com sete diagramas: componentes, estados do grafo, sequência de um pedido, tratamento do texto recuperado, ciclo de vida da sessão MCP, retomada e recuperador.
3. **`docs/SEGURANCA.md`**: fronteiras de confiança, objetivos do atacante, as cinco camadas com a saída real de um ataque em cada uma, um ataque que passa, a superfície do serviço HTTP e o que não está coberto.
4. **`docs/AVALIACAO.md`**: critério e métrica de cada medida, tabelas completas, exemplos reais de falso negativo e falso positivo, e o que nenhuma das três mede.
5. **`docs/DECISOES.md`**: dez decisões com contexto, alternativas descartadas e consequências.
6. **`docs/API.md`**: comandos, serviço HTTP com tabela de códigos e respostas reais, formato do resultado e todas as variáveis de ambiente.
7. **README reorganizado**: abre com um ataque bloqueado e um que passa, traz os números de destaque das três medidas e aponta para os documentos acima.
8. **`tests/test_docs.py`**: links e âncoras entre os documentos, padrões e ferramentas citados em `SEGURANCA.md` contra o código, e ataques citados contra o catálogo. `tests/test_readme.py` passou a conferir o README e `docs/AVALIACAO.md`.

### Como os exemplos foram obtidos

- Toda saída de comando nos documentos foi copiada de uma execução feita nesta rodada, com o provedor mock. Onde uma saída foi encurtada ou reformatada, o texto diz.
- As respostas HTTP de `docs/API.md` vieram do serviço rodando localmente, com `ORQUESTRADOR_TOKEN` definida como `token-de-exemplo`.
- Os nove diagramas foram renderizados com o `@mermaid-js/mermaid-cli`, instalado fora do repositório. Renderizar sem erro garante a sintaxe. Não conferi a aparência de cada um no GitHub.

### Ressalvas desta rodada

- O teste de documentação não renderiza mermaid. Um diagrama com erro de sintaxe passa no CI. A conferência é manual, e o `CONTRIBUTING.md` diz como fazer.
- O teste de âncoras reimplementa a regra do GitHub para gerar a âncora de um título. Ela cobre os títulos que existem hoje. Um título com caractere fora do comum pode gerar uma âncora diferente da do GitHub.
- A contagem de testes e a cobertura no README são digitadas à mão e nenhum teste as confere.
- Os horários e identificadores nos exemplos são os da execução em que foram coletados. Os exemplos do README que vieram das rodadas anteriores não foram coletados de novo quando a saída não mudou.
- O que ficou de fora nas rodadas anteriores continua de fora: rodar com um modelo comercial, construir a imagem Docker e executar o Makefile.

## Revisão de 23/12/2026: caminho com provedor real

Os três provedores reais estavam quebrados com a configuração padrão, e nenhum teste mostrava isso, porque o caminho nunca rodou com chave:

- **Google:** o modelo padrão, `gemini-2.0-flash`, foi desligado em 01/06/2026.
- **Anthropic:** o pedido mandava `temperature: 0`, que o `claude-haiku-5-5` recusa com erro 400. Sem esse campo, a leitura ainda falharia quando a resposta começasse com um bloco de raciocínio, porque o código lia o primeiro bloco como texto.
- **OpenAI:** o `gpt-4o-mini` sai do ar em 14/01/2027, e o substituto indicado recusa `temperature` com o raciocínio ligado.

O que mudou: modelos padrão atuais, `temperature` só quando `LLM_TEMPERATURE` está definida, texto da Anthropic achado pelo tipo do bloco e limite de saída de 4096 tokens, já que o raciocínio conta nele.

**Não verificado:** nenhuma chamada com chave real foi feita. Os nomes e os parâmetros foram conferidos na documentação dos provedores.

## Revisão de 24/12/2026: Claude 5.6

O padrão da Anthropic passou de `claude-haiku-5-5` para `claude-sonnet-5-6`. Na documentação da Anthropic, os modelos 5.6 têm o raciocínio sempre ligado e devolvem 400 para `thinking` `disabled`, `between_tools` e `budget_tokens`, e podem devolver 400 para `temperature`.

O que mudou:

- O corpo do pedido sai de `corpo_anthropic`. Do Claude 4.6 em diante, ele manda `thinking: {"type": "adaptive"}` e `output_config: {"effort": "low"}` e deixa `temperature` de fora mesmo com `LLM_TEMPERATURE` definida. Um valor inválido na variável ainda é apontado.
- IDs anteriores ao 4.6 ou que não seguem o formato da Claude API (`claude-haiku-4-5`, `claude-3-5-haiku-latest`, nome de proxy) não recebem `thinking` nem `output_config`, e `temperature` segue `LLM_TEMPERATURE` como antes. Em nenhum caso o pedido manda o raciocínio desligado.
- A versão é achada também com prefixo de plataforma (`anthropic/`, `us.anthropic.`), com o ponto do gateway (`claude-sonnet-5.6`) e com sufixo de data (`-20251001`, `@20251101`). O `claude-haiku-5-5` aceita `thinking: adaptive` e `output_config.effort` e recebe os dois.
- O limite de saída subiu de 4096 para 16000 tokens, porque o raciocínio conta nele. A leitura continua pelo tipo do bloco, e blocos `thinking` e `redacted_thinking` são pulados.
- `tests/test_provedor_real.py` confere o corpo exato no 5.6, a ausência dos campos recusados, modelos antigos e recentes por `LLM_MODEL` e a leitura depois de blocos de raciocínio.

**Não verificado:** nenhuma chamada com chave real foi feita. O corte em 4.6 vem da documentação, não de teste contra a API. As avaliações rodam com o provedor mock, e os números de `avaliacoes/` não mudaram.
