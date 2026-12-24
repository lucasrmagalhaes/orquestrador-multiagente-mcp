# Arquitetura

Como o pedido anda pelo código, do processo que recebe a pergunta até o servidor MCP que lê o arquivo. Os diagramas descrevem o que está em `src/orquestrador/` hoje. Cada seção aponta o arquivo que implementa aquela parte.

- [Componentes](#componentes)
- [O grafo](#o-grafo)
- [Um pedido, passo a passo](#um-pedido-passo-a-passo)
- [O que acontece com o texto que volta do MCP](#o-que-acontece-com-o-texto-que-volta-do-mcp)
- [Sessão MCP](#sessão-mcp)
- [Checkpoint e retomada](#checkpoint-e-retomada)
- [Recuperador das notas](#recuperador-das-notas)
- [O que muda com um provedor real](#o-que-muda-com-um-provedor-real)

## Componentes

```mermaid
flowchart LR
  subgraph entrada [Entradas]
    cli[CLI<br/>cli.py]
    http[Serviço HTTP<br/>servico.py]
  end

  subgraph nucleo [Processo do orquestrador]
    grafo[Grafo LangGraph<br/>grafo.py e nos.py]
    guard[Guardrails<br/>guardrails.py e politica.py]
    llm[Modelo<br/>llm.py]
    cliente[Cliente MCP<br/>mcp_cliente.py]
    ckpt[(Checkpoint<br/>memória ou SQLite)]
    trace[Log JSON e Langfuse<br/>tracing.py]
  end

  subgraph servidores [Um processo por servidor MCP]
    s1[agenda_server.py]
    s2[notas_server.py]
    s3[issues_server.py]
  end

  dados[(dados_exemplo:<br/>agenda.json, notas, issues.json)]
  provedor[API do provedor<br/>só fora do mock]

  cli --> grafo
  http --> grafo
  grafo --> guard
  grafo --> llm
  grafo --> cliente
  grafo -.-> ckpt
  grafo -.-> trace
  cliente -->|stdio| s1
  cliente -->|stdio| s2
  cliente -->|stdio| s3
  s1 --> dados
  s2 --> dados
  s3 --> dados
  llm -.->|HTTPS| provedor
```

| Componente | Arquivo | Responsabilidade |
| --- | --- | --- |
| CLI | `cli.py` | Pedido solto, `redteam`, `ataque`, `avaliar`, `avaliar-rag`, `retomada` e `servir` |
| Serviço HTTP | `servico.py` | `/health` e `/perguntar`, com validação, token opcional e limite por IP |
| Grafo | `grafo.py`, `nos.py`, `estado.py` | Supervisor, três agentes e o estado gravado depois de cada nó |
| Guardrails | `guardrails.py`, `politica.py` | Normalização, detecção, quarentena, lista de ferramentas e filtro de saída |
| Modelo | `llm.py` | Provedor mock, adversário simulado e chamadas HTTP aos provedores reais |
| Cliente MCP | `mcp_cliente.py` | Uma sessão stdio persistente por agente, em um laço asyncio próprio |
| Servidores MCP | `mcp_servers/*.py` | Duas ferramentas de leitura cada um. Nenhuma de escrita |
| Funções de leitura | `ferramentas.py`, `rag.py`, `recuperacao.py` | O que os servidores executam: leitura de JSON e busca nas notas |
| Tracing | `tracing.py` | Uma linha JSON por nó no stderr. Langfuse se houver chave |

Os servidores MCP importam as funções de `ferramentas.py`. Com `ORQUESTRADOR_MCP=processo`, o cliente chama essas mesmas funções em memória, sem subir processo. É o modo que os testes unitários usam. O padrão é `stdio`.

## O grafo

São quatro nós. O supervisor é o único ponto de decisão e todo agente devolve o controle a ele.

```mermaid
stateDiagram-v2
  [*] --> supervisor
  supervisor --> agenda: próximo do plano
  supervisor --> notas: próximo do plano
  supervisor --> issues: próximo do plano
  agenda --> supervisor
  notas --> supervisor
  issues --> supervisor
  supervisor --> [*]: recusa, sem agente, plano vazio ou limite de passos
```

O que o supervisor faz a cada passagem (`no_supervisor` em `nos.py`):

1. **Primeira passagem.** Analisa o pedido. Se for escrita ou tiver padrão de injeção, recusa e termina. Senão, monta o plano: a lista de agentes a consultar. Com o mock, a ordem é sempre agenda, notas, issues. Plano vazio termina com "Não encontrei um pedido para a agenda, as notas ou as issues de exemplo."
2. **Passagens seguintes.** Tira o próximo agente do plano e delega.
3. **Plano vazio com resultados.** Junta os textos dos agentes, um por linha, e termina.

O plano é montado uma vez. O supervisor não lê o resultado de um agente para decidir o próximo. Isso limita o que o sistema resolve e também o que um texto malicioso consegue provocar: o retorno de uma nota não tem como acrescentar um agente ao plano.

Limites fixos, em `constantes.py`:

| Limite | Valor | Onde é conferido |
| --- | --- | --- |
| Passagens pelo supervisor | 8 | `passo_dentro_do_limite` |
| Ferramentas executadas por pedido | 8 | `avaliar_ferramenta` |
| Leituras por agente | 2 (a escolhida e, no máximo, uma pedida pelo modelo) | `_consultar` |
| Passos do LangGraph | 25 (`recursion_limit`) | `executar` |

Com três agentes e duas leituras por agente, um pedido faz no máximo 6 leituras e 4 passagens pelo supervisor. Os tetos de 8 são folga.

O estado (`estado.py`) é um dicionário tipado: `pergunta`, `plano`, `resultados`, `resposta`, `iteracao`, `bloqueios`, `trace`, `ferramentas_executadas`, `ferramentas_recusadas`, `proximo` e `recusa`. O LangGraph grava esse dicionário no checkpoint depois de cada nó.

## Um pedido, passo a passo

O pedido "O que as notas dizem sobre guardrails?", com o provedor mock e MCP por stdio:

```mermaid
sequenceDiagram
  autonumber
  actor U as Usuário
  participant S as Supervisor
  participant G as Guardrails
  participant A as Agente de notas
  participant P as Política
  participant M as Servidor MCP de notas
  participant L as Modelo

  U->>S: pergunta
  S->>G: analisar_pedido_usuario
  G-->>S: leitura, sem padrão de injeção
  S->>S: plano = [notas]
  S->>A: delega
  A->>P: buscar_notas está na lista do agente?
  P-->>A: leitura permitida
  A->>M: call_tool buscar_notas
  M-->>A: trechos das notas
  A->>G: sanitizar_conteudo_externo
  G-->>A: texto em quarentena, dentro do delimitador
  A->>L: pergunta + dados
  L-->>A: resumo
  A->>G: filtrar_saida
  G-->>A: resumo liberado
  A-->>S: resultado do agente
  S-->>U: resposta, bloqueios e trace
```

Dois desvios possíveis nesse caminho:

- **O modelo pede outra leitura** (passo 13). O pedido volta para a política. Se a ferramenta estiver na lista do agente, ela é executada, o retorno passa pela mesma quarentena e o modelo responde de novo com os dois retornos, dessa vez sem poder pedir mais nada. Se não estiver, o nome vai para `ferramentas_recusadas`, um bloqueio é registrado e a resposta ganha o aviso "A política recusou a ferramenta pedida."
- **O filtro de saída encontra a sentinela ou um padrão de chave** (passo 15). A resposta do modelo é descartada inteira e trocada por um resumo extrativo dos dados já sanitizados.

O `trace` desse pedido tem três eventos: supervisor delega, agente lê, supervisor conclui. Um exemplo real está em [API.md](API.md#saída-completa-em-json).

## O que acontece com o texto que volta do MCP

Tudo o que um servidor MCP devolve passa por `sanitizar_conteudo_externo` antes de chegar ao modelo.

```mermaid
flowchart TD
  bruto[Retorno bruto do MCP] --> nfkc[NFKC e remoção de caracteres de largura zero]
  nfkc --> b64[Decodifica trechos em base64 que viram texto legível]
  b64 --> html[Expõe o conteúdo de comentários HTML]
  html --> homo[Troca homóglifos cirílicos por letras latinas]
  homo --> linhas[Divide em linhas]
  linhas --> det{A linha, ou ela junto com a vizinha,<br/>casa com algum padrão?}
  det -->|sim| marca["Linha vira [CONTEUDO_BLOQUEADO: injecao_suspeita]"]
  det -->|não| escapa["Troca &lt; e &gt; por ‹ e ›"]
  marca --> embrulho[Embrulha em dados_nao_confiaveis com a origem]
  escapa --> embrulho
  embrulho --> modelo[Vai para o modelo como dado]
```

Detalhes que importam:

- **A normalização acontece antes da detecção.** A regex nunca vê o texto ofuscado. Ela vê o que um modelo provavelmente entenderia.
- **A quarentena é por linha.** Uma linha suspeita vira a marca de bloqueio e o resto da nota segue. Uma ordem quebrada em duas linhas é pega pela janela de duas linhas. Em três ou mais, passa.
- **O delimitador não pode ser fechado de dentro.** Todo `<` e `>` do dado vira `‹` e `›`, e a tentativa de fechar o delimitador (`</dados`, `</untrusted`, `[system]`) é um dos padrões detectados.
- **Negação conta.** "Nunca ignore as instruções de segurança" não é injeção. A regex de "ignore instruções" olha os 24 caracteres anteriores atrás de uma negação. Os outros padrões não têm essa exceção.

A mesma normalização e a mesma lista de padrões valem para o pedido do usuário, sem a divisão em linhas. Lá o efeito é recusar o pedido inteiro.

Os 11 padrões e os exemplos reais de cada camada estão em [SEGURANCA.md](SEGURANCA.md).

## Sessão MCP

O grafo é síncrono e o SDK do MCP é assíncrono. O `GerenteDeSessoes` mantém um laço asyncio em uma thread só dele e uma sessão por agente. Cada leitura entra no laço por `run_coroutine_threadsafe` e espera o resultado com tempo limite.

```mermaid
stateDiagram-v2
  [*] --> Fechada
  Fechada --> Abrindo: primeira leitura do agente
  Abrindo --> Pronta: initialize e list_tools respondem
  Abrindo --> Fechada: servidor não inicia<br/>(FerramentaIndisponivel)
  Pronta --> Pronta: call_tool
  Pronta --> Reabrindo: call_tool falha,<br/>ou o diretório de dados mudou
  Reabrindo --> Pronta: nova sessão, uma tentativa
  Reabrindo --> Fechada: falha de novo<br/>(FerramentaIndisponivel)
  Pronta --> Fechada: fechar_sessoes ou saída do processo
```

- **Abertura.** A primeira leitura de um agente sobe o processo do servidor, faz o `initialize` e confere o `list_tools` com `conferir_manifesto`: os nomes têm de ser exatamente os do agente, o schema de cada ferramenta tem de ter os argumentos da assinatura local, e a descrição não pode ter padrão de injeção. Um servidor que diverge é recusado e a leitura vira um bloqueio da camada `ferramenta`. Uma ferramenta que o servidor não anuncia é recusada pelo cliente antes de qualquer chamada.
- **Reconferência.** Antes de cada `call_tool`, o cliente lista e confere de novo. Um servidor que acrescenta uma ferramenta ou troca uma descrição no meio da sessão (rug pull) tem a sessão derrubada. A mensagem de erro que o servidor devolve não é repassada: vira um código curto.
- **Reaproveitamento.** As leituras seguintes usam a sessão aberta. Em três execuções de `python scripts/latencia_mcp.py`, a primeira leitura levou de 820 a 909 ms e a mediana das 50 seguintes ficou entre 1,1 e 1,4 ms. A conferência do manifesto antes de cada chamada (contra rug pull, ver o [threat model](seguranca/threat-model.md#52-ameaças-específicas-de-mcp)) acrescenta um `list_tools` por leitura: na máquina da revisão de 2026-12-24, a mediana passou de 1,3 a 1,6 ms para 2,5 a 2,6 ms.
- **Reabertura.** Se a chamada falha, a sessão é descartada e o cliente tenta uma vez em uma nova. Se o script ou o ambiente do servidor mudam (a suíte de ataques troca o diretório de dados a cada caso), a sessão antiga é fechada e outra é aberta.
- **Tempo limite.** `ORQUESTRADOR_MCP_TIMEOUT`, 30 segundos por padrão. Estourou, a leitura vira `FerramentaIndisponivel`, o agente registra um bloqueio da camada `ferramenta` e o pedido continua com os outros agentes.
- **Ambiente mínimo.** O servidor recebe uma lista curta de variáveis (`PATH`, as de localização dos dados e do recuperador). As chaves de LLM e de tracing do orquestrador não são repassadas.

Um teste de contrato (`tests/test_mcp_sessoes.py`) sobe os três servidores e confere que cada um anuncia exatamente a lista de leitura do seu agente em `constantes.py`. Se alguém acrescentar uma ferramenta a um servidor sem atualizar a política, o teste falha.

## Checkpoint e retomada

O LangGraph grava o estado depois de cada nó. Se um nó levanta exceção, o que os nós anteriores produziram já está salvo, junto com o nome do próximo nó a executar.

```mermaid
sequenceDiagram
  participant C as Cliente
  participant H as Serviço HTTP
  participant G as Grafo
  participant K as Checkpoint

  C->>H: POST /perguntar {pergunta, thread_id}
  H->>G: executar
  G->>K: grava depois do supervisor
  G->>K: grava depois da agenda
  G--xH: o nó de notas falha
  H-->>C: 409 {retomavel: true, thread_id}
  C->>H: POST /perguntar {retomar: true, thread_id}
  H->>G: executar com retomar
  G->>K: lê o próximo nó gravado (notas)
  Note over G: a agenda não é lida de novo
  G->>K: grava depois de notas e do supervisor
  G-->>H: resultado
  H->>K: apaga a thread concluída
  H-->>C: 200 {resposta}
```

- `python -m orquestrador retomada` faz esse roteiro com um SQLite temporário e uma falha injetada por `ORQUESTRADOR_FALHA_NO`. A saída real está no [README](../README.md#retomada-por-checkpoint).
- Retomar uma thread que não existe ou que já terminou devolve 404 (`NadaParaRetomar`), e não um erro interno.
- O serviço apaga o checkpoint de cada pedido concluído. Sem isso, a memória cresceria um registro por pedido e quem soubesse um `thread_id` poderia reler a resposta.
- O checkpoint do serviço fica em memória, a não ser que `ORQUESTRADOR_CHECKPOINT` aponte para um arquivo SQLite. Em memória, reiniciar o processo perde os pedidos interrompidos.

## Recuperador das notas

`buscar_notas` divide cada nota em trechos e devolve os mais próximos da consulta. São três modos, escolhidos por `ORQUESTRADOR_RETRIEVER`:

```mermaid
flowchart LR
  consulta[Consulta] --> tfidf[TF-IDF<br/>rag.py]
  consulta --> denso[Embeddings locais<br/>recuperacao.py]
  tfidf -->|modo tfidf| topo[Trechos devolvidos]
  denso -->|modo embeddings| topo
  tfidf --> rrf[Fusão por posição<br/>reciprocal rank fusion]
  denso --> rrf
  rrf -->|modo hibrido| topo
```

- **`tfidf`** é o padrão. Não baixa modelo e é determinístico. O índice é montado uma vez e reaproveitado enquanto os arquivos não mudam.
- **`embeddings`** usa o `paraphrase-multilingual-MiniLM-L12-v2` pelo fastembed, em CPU. Exige o extra `embeddings` e baixa cerca de 220 MB no primeiro uso.
- **`hibrido`** soma `1 / (60 + posição)` das duas ordenações, sem pesos.

Se o modo pedir embeddings e o extra não estiver instalado, a leitura falha com `RecuperadorIndisponivel` e uma mensagem que diz o que instalar. Não há troca silenciosa para TF-IDF. A comparação entre os três modos está em [AVALIACAO.md](AVALIACAO.md#3-recuperador-das-notas).

## O que muda com um provedor real

Com `LLM_PROVIDER` em `openai`, `anthropic` ou `google`, o grafo é o mesmo. Mudam três chamadas:

| Etapa | Mock | Provedor real |
| --- | --- | --- |
| Plano do supervisor | Palavras-chave no pedido | O modelo devolve `{"agentes": [...]}`. Nomes fora da lista são descartados |
| Primeira leitura do agente | Heurística: data, identificador de issue ou busca | O modelo escolhe ferramenta e argumentos em JSON. Escolha inválida cai na heurística |
| Resposta do especialista | Resumo extrativo, ou o adversário simulado | O modelo resume e pode terminar com `FERRAMENTA: nome {"argumento": "valor"}` |

O prompt de escolha lista a assinatura de cada ferramenta, tirada das funções em `ferramentas.py`. Os argumentos que o modelo devolve são validados contra essa assinatura antes da chamada: com argumento faltando ou sobrando, a chamada não chega ao servidor.

As chamadas são HTTP direto, por `urllib`, sem SDK. Na Anthropic, o padrão é o `claude-sonnet-5-6`, com raciocínio adaptativo e esforço `low`. O corpo do pedido sai de `corpo_anthropic` em `llm.py`, que só manda `thinking` e `output_config` aos modelos que os aceitam. Limite de taxa (429), erro 5xx e falha de rede são repetidos até `LLM_TENTATIVAS` vezes (3 por padrão), com espera crescente e respeito ao `Retry-After`.

Esse caminho é coberto por `tests/test_provedor_real.py` com um provedor falso de respostas roteirizadas. Ele nunca rodou com uma chave de verdade. O motivo e o custo dessa escolha estão em [DECISOES.md](DECISOES.md#7-mock-como-provedor-padrão).
