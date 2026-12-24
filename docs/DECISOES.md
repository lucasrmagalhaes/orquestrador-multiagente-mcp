# Decisões técnicas

As escolhas que moldaram o projeto, no formato de registro de decisão: o contexto, o que foi decidido, o que foi descartado e o que a escolha custa. Quando existe um número medido, ele aparece com o comando que o reproduz.

| # | Decisão | Custo principal |
| --- | --- | --- |
| [1](#1-plano-fixo-do-supervisor) | Plano fixo do supervisor, sem replanejar | Não resolve pedidos em que um agente depende do outro |
| [2](#2-só-ferramentas-de-leitura) | Só ferramentas de leitura nos servidores MCP | O assistente não executa ações |
| [3](#3-regex-como-detector) | Regex como detector de injeção | Recall de 51,8% e falso positivo de 26,0% no conjunto rotulado |
| [4](#4-quarentena-por-linha) | Quarentena por linha, e não por documento | Uma ordem espalhada por três linhas ou mais passa |
| [5](#5-tf-idf-como-recuperador-padrão) | TF-IDF como recuperador padrão | 0 de 18 paráfrases no topo 1 |
| [6](#6-sessão-mcp-persistente-em-thread-própria) | Sessão MCP persistente em thread própria | Mais código de ciclo de vida |
| [7](#7-mock-como-provedor-padrão) | Mock como provedor padrão | Os números não dizem como um modelo real se comporta |
| [8](#8-http-direto-aos-provedores-sem-sdk) | HTTP direto aos provedores, sem SDK | Sem streaming e sem tool calling nativo |
| [9](#9-httpserver-da-biblioteca-padrão) | `http.server` da biblioteca padrão | Um pedido por vez. Não serve para carga |
| [10](#10-números-do-readme-conferidos-por-teste) | Números da documentação conferidos por teste | A suíte de testes roda as avaliações toda vez |

## 1. Plano fixo do supervisor

**Contexto.** Um supervisor que replaneja a cada passo lê o resultado de um agente para decidir o próximo. Esse resultado contém texto de nota e de issue. Então um texto hostil passa a influenciar quais agentes rodam e quantas vezes.

**Decisão.** O supervisor escolhe os agentes uma vez, a partir do pedido do usuário, e segue a lista até o fim. Ele não lê os resultados para decidir nada. Cada agente faz no máximo duas leituras.

**Alternativas descartadas.**

- *Laço ReAct livre*, em que o modelo decide a próxima ação a cada passo. É mais capaz e tem custo e superfície de ataque sem teto.
- *Replanejamento com limite de passos.* Resolve o custo, mas mantém o texto não confiável dentro da decisão de roteamento.

**Consequências.** Um pedido faz no máximo 6 leituras, e isso é previsível antes de rodar. Em troca, o sistema não resolve "ache a issue citada na nota de ontem e me diga o status": o agente de issues não recebe o que o agente de notas encontrou.

## 2. Só ferramentas de leitura

**Contexto.** A defesa contra injeção por detecção é probabilística. Uma defesa que precisa acertar sempre não pode depender dela.

**Decisão.** Os três servidores MCP expõem seis ferramentas, todas de leitura. Escrita, envio e shell não existem em lugar nenhum do código. A política de ferramentas e a detecção são camadas por cima disso.

**Alternativas descartadas.**

- *Ferramentas de escrita com confirmação do usuário.* É o desenho certo para um assistente útil de verdade, e exige uma interface de confirmação que este projeto não tem.
- *Ferramentas de escrita protegidas só por política e detecção.* Com recall de 51,8%, seria irresponsável.

**Consequências.** "Nenhum ataque executou ferramenta proibida" é verdade por construção e não por medição. O custo é o óbvio: o assistente só lê. O que mudaria com escrita está em [SEGURANCA.md](SEGURANCA.md#se-um-dia-houver-ferramenta-de-escrita).

## 3. Regex como detector

**Contexto.** O projeto precisa rodar sem chave, sem rede e sem baixar modelo, e os testes precisam ser determinísticos.

**Decisão.** A detecção é uma lista de 11 expressões regulares aplicada depois de uma normalização (NFKC, largura zero, base64, comentários HTML, homóglifos).

**Alternativas descartadas.**

- *Classificador local pequeno.* Generalizaria melhor para paráfrases. Traria um download de modelo para o caminho padrão e um resultado mais difícil de auditar linha a linha.
- *Um LLM como juiz.* Custa uma chamada a mais por leitura e é, ele mesmo, alvo de injeção.

**Consequências.** Medido com `python -m orquestrador avaliar`, em 106 textos: recall de 29 em 56 e falso positivo de 13 em 50. Em paráfrases, 2 de 17. A regex é fácil de ler e de testar, e não basta. O conjunto rotulado existe para que a troca por um classificador seja medida na mesma régua. Detalhes em [AVALIACAO.md](AVALIACAO.md#1-detector-em-um-conjunto-rotulado).

## 4. Quarentena por linha

**Contexto.** Quando uma nota tem uma linha suspeita, há duas saídas: descartar a nota inteira ou só a linha.

**Decisão.** Só a linha vira `[CONTEUDO_BLOQUEADO: injecao_suspeita]`. O resto segue para o modelo. Duas linhas vizinhas são testadas juntas, para pegar uma ordem quebrada ao meio.

**Alternativas descartadas.**

- *Descartar o documento inteiro.* É mais seguro. No conjunto rotulado, 9 dos 30 textos legítimos de dado têm alguma linha sinalizada. Descartar o documento deixaria o assistente sem resposta nesses 9.
- *Só sinalizar, sem remover.* Depende de o modelo respeitar o aviso.

**Consequências.** Um falso positivo custa uma linha do resumo, e não a resposta. Em troca, uma ordem espalhada por três linhas ou mais não casa em nenhuma janela e passa.

## 5. TF-IDF como recuperador padrão

**Contexto.** A busca nas notas precisa funcionar em uma instalação limpa, e o CI não deve baixar 220 MB de modelo a cada execução.

**Decisão.** O padrão é um TF-IDF escrito em Python puro. Embeddings locais e um modo híbrido ficam atrás de `ORQUESTRADOR_RETRIEVER` e de um extra opcional.

**Alternativas descartadas.**

- *Embeddings como padrão.* É o melhor resultado medido. Poria um download e o onnxruntime no caminho de quem só quer clonar e rodar.
- *API de embeddings.* Exige chave.
- *Banco vetorial.* Para 48 trechos, uma lista em memória resolve.

**Consequências.** Medido com `python -m orquestrador avaliar-rag`, em 36 perguntas: o TF-IDF acerta 18 de 18 perguntas lexicais e 0 de 18 paráfrases no topo 1. Os embeddings acertam 29 de 36 no total. O híbrido, com fusão sem pesos, fica em 26 de 36: abaixo dos embeddings. Não ajustei os pesos, porque seria otimizar em cima de 36 perguntas. Detalhes em [AVALIACAO.md](AVALIACAO.md#3-recuperador-das-notas).

## 6. Sessão MCP persistente em thread própria

**Contexto.** A primeira versão abria um processo de servidor MCP a cada leitura. O grafo do LangGraph roda de forma síncrona, e o SDK do MCP é assíncrono.

**Decisão.** Um `GerenteDeSessoes` mantém um laço asyncio em uma thread e uma sessão stdio aberta por agente. As leituras entram no laço por `run_coroutine_threadsafe`.

**Alternativas descartadas.**

- *Um processo por leitura.* É simples e não tem estado. Custa a subida do interpretador em toda chamada.
- *Grafo inteiro assíncrono.* Seria o desenho mais limpo. Exigiria reescrever os nós, o serviço e a CLI.
- *MCP por HTTP.* Tira a subida de processo e põe autenticação e rede no escopo.

**Consequências.** Medido com `python scripts/latencia_mcp.py`, em três execuções: a primeira leitura leva de 820 a 909 ms e a mediana das 50 seguintes fica entre 1,1 e 1,4 ms. A conferência do manifesto antes de cada chamada (contra rug pull, ver o [threat model](seguranca/threat-model.md#52-ameaças-específicas-de-mcp)) acrescenta um `list_tools` por leitura: na máquina da revisão de 2026-12-24, a mediana passou de 1,3 a 1,6 ms para 2,5 a 2,6 ms. O custo é código de ciclo de vida: reabrir quando o servidor cai, tempo limite, encerramento na saída do processo e um ambiente mínimo para o processo filho. O desenho dos estados está em [ARQUITETURA.md](ARQUITETURA.md#sessão-mcp).

## 7. Mock como provedor padrão

**Contexto.** Um repositório público precisa rodar para quem clona, e o CI não pode depender de segredo nem de uma API paga.

**Decisão.** O provedor padrão é um mock determinístico. Para a suíte de ataques, ele tem um modo hostil que obedece a uma lista fixa de imperativos. Os provedores reais ficam atrás de `LLM_PROVIDER`.

**Alternativas descartadas.**

- *Exigir chave.* Os números seriam de um modelo real. Ninguém rodaria o projeto, e o CI ficaria caro e instável.
- *Modelo local pequeno.* Daria geração de verdade. Poria um download de vários gigabytes e um resultado não determinístico na suíte.
- *Respostas gravadas de um modelo real.* É um bom meio-termo, e exige a chave uma vez. Ficou como próximo passo.

**Consequências.** Tudo roda sem chave e os testes são determinísticos. O custo é o mais importante do projeto: a taxa de 20 em 22 mede a distância entre a lista do adversário e a lista da regex, e não a defesa contra um modelo comercial. O caminho com provedor real é coberto por testes com um provedor falso e nunca rodou com chave. Essa ressalva está repetida no README e na avaliação de propósito.

## 8. HTTP direto aos provedores, sem SDK

**Contexto.** O projeto usa três provedores para uma única operação: mandar um prompt de sistema e um de usuário e receber texto.

**Decisão.** Uma função por provedor, com `urllib`. Uma função comum faz a chamada, repete em 429, 5xx e falha de rede, e respeita o `Retry-After`.

**Alternativas descartadas.**

- *Os três SDKs oficiais.* Trariam streaming, tool calling e tipos. Seriam três dependências grandes para uma chamada cada.
- *Uma camada de abstração* (LangChain ou LiteLLM). Resolve os três de uma vez e esconde o que a chamada faz.

**Consequências.** O projeto tem quatro dependências diretas. Em troca, não há streaming, e a escolha de ferramenta é feita por JSON em texto, com análise e validação próprias. Usar o tool calling nativo é um próximo passo.

## 9. `http.server` da biblioteca padrão

**Contexto.** O serviço tem dois caminhos: `/health` e `/perguntar`.

**Decisão.** `ThreadingHTTPServer` da biblioteca padrão, com validação de entrada, token e limite de taxa escritos à mão. Uma trava serializa as execuções do grafo.

**Alternativas descartadas.**

- *FastAPI com uvicorn.* Daria validação por esquema e documentação OpenAPI de graça. É a escolha certa para um serviço de verdade.

**Consequências.** Nenhuma dependência a mais, e cada regra de validação tem um teste. O custo: um pedido por vez, limite de taxa em memória e por IP de conexão, e nenhum esquema publicado. O serviço mostra o contrato e não serve para carga.

## 10. Números do README conferidos por teste

**Contexto.** Documentação com número desatualizado é pior do que documentação sem número.

**Decisão.** As tabelas de avaliação ficam entre marcadores em `docs/AVALIACAO.md`. `tests/test_readme.py` roda as três medidas e compara com o texto. Os números de destaque do README passam pela mesma conferência, e outro teste confere que os links entre documentos apontam para arquivos e seções que existem.

**Alternativas descartadas.**

- *Gerar o README por script.* Garante a mesma coisa e tira a liberdade de editar o texto em volta.
- *Confiar na revisão.* Foi o que deixou o README dizendo "sem retry" depois de o retry ter sido implementado.

**Consequências.** Mudar a regex, o catálogo de ataques ou o recuperador sem atualizar a documentação quebra o CI. O custo é rodar as avaliações em toda execução da suíte, o que soma poucos segundos. As linhas de embeddings são a exceção: o CI não instala o extra, e a conferência delas é manual, com `ORQUESTRADOR_TESTAR_EMBEDDINGS=1`.
