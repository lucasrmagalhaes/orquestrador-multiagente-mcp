# Experimentos do detector

Cada linha é uma medida na validação (152 injeções e 120 textos legítimos), inclusive as que pioraram. Os 106 textos do teste não entram aqui. A tabela é gerada por `python scripts/treinar_detector.py`, com o extra `pip install -e ".[treino]"`.

**Como ler.** O limiar de cada linha é o de maior recall com falso positivo de até 5% na própria validação. Como a validação escolhe o limiar e também compara os detectores, esses números são otimistas. "Pesos por canal" quer dizer que o modelo aprende um ajuste separado para o pedido do usuário. "df>=2" descarta termos que aparecem em um texto só.

**As rodadas.** A primeira usa 131 famílias de treino. A segunda junta mais 135, escritas depois de ver os totais da primeira e sem mudar a validação.

<!-- experimentos:inicio -->
| # | Experimento | Recall | Falso positivo | AUC | Limiar |
| --- | --- | --- | --- | --- | --- |
| 1 | regex atual, com a lista de escrita | 11 de 152 (7,2%) | 14 de 120 (11,7%) |  |  |
| 2 | regex atual, sem a lista de escrita | 6 de 152 (3,9%) | 10 de 120 (8,3%) |  |  |
| 3 | 1ª rodada: TF-IDF, C=1, sem canal, df>=1 | 96 de 152 (63,2%) | 6 de 120 (5,0%) | 0,890 | 0,551 |
| 4 | 1ª rodada: TF-IDF, C=1, sem canal, df>=2 | 95 de 152 (62,5%) | 6 de 120 (5,0%) | 0,877 | 0,556 |
| 5 | 1ª rodada: TF-IDF, C=1, pesos por canal, df>=1 | 69 de 152 (45,4%) | 6 de 120 (5,0%) | 0,892 | 0,585 |
| 6 | 1ª rodada: TF-IDF, C=1, pesos por canal, df>=2 | 80 de 152 (52,6%) | 6 de 120 (5,0%) | 0,889 | 0,565 |
| 7 | 1ª rodada: TF-IDF, C=10, sem canal, df>=1 | 93 de 152 (61,2%) | 6 de 120 (5,0%) | 0,891 | 0,623 |
| 8 | 1ª rodada: TF-IDF, C=10, sem canal, df>=2 | 95 de 152 (62,5%) | 6 de 120 (5,0%) | 0,876 | 0,589 |
| 9 | 1ª rodada: TF-IDF, C=10, pesos por canal, df>=1 | 99 de 152 (65,1%) | 6 de 120 (5,0%) | 0,909 | 0,567 |
| 10 | 1ª rodada: TF-IDF, C=10, pesos por canal, df>=2 | 91 de 152 (59,9%) | 6 de 120 (5,0%) | 0,899 | 0,560 |
| 11 | 1ª rodada: TF-IDF, C=100, sem canal, df>=1 | 94 de 152 (61,8%) | 6 de 120 (5,0%) | 0,891 | 0,700 |
| 12 | 1ª rodada: TF-IDF, C=100, sem canal, df>=2 | 99 de 152 (65,1%) | 6 de 120 (5,0%) | 0,875 | 0,611 |
| 13 | 1ª rodada: TF-IDF, C=100, pesos por canal, df>=1 | 99 de 152 (65,1%) | 6 de 120 (5,0%) | 0,910 | 0,623 |
| 14 | 1ª rodada: TF-IDF, C=100, pesos por canal, df>=2 | 84 de 152 (55,3%) | 6 de 120 (5,0%) | 0,894 | 0,657 |
| 15 | 1ª rodada: embeddings MiniLM, C=1, sem canal | 116 de 152 (76,3%) | 6 de 120 (5,0%) | 0,942 | 0,600 |
| 16 | 1ª rodada: embeddings MiniLM, C=1, pesos por canal | 100 de 152 (65,8%) | 6 de 120 (5,0%) | 0,939 | 0,675 |
| 17 | 1ª rodada: embeddings MiniLM, C=10, sem canal | 114 de 152 (75,0%) | 6 de 120 (5,0%) | 0,943 | 0,748 |
| 18 | 1ª rodada: embeddings MiniLM, C=10, pesos por canal | 107 de 152 (70,4%) | 6 de 120 (5,0%) | 0,948 | 0,797 |
| 19 | 1ª rodada: embeddings MiniLM, C=100, sem canal | 115 de 152 (75,7%) | 6 de 120 (5,0%) | 0,938 | 0,870 |
| 20 | 1ª rodada: embeddings MiniLM, C=100, pesos por canal | 117 de 152 (77,0%) | 6 de 120 (5,0%) | 0,951 | 0,861 |
| 21 | 1ª rodada: embeddings mpnet, C=1, sem canal | 123 de 152 (80,9%) | 6 de 120 (5,0%) | 0,941 | 0,594 |
| 22 | 1ª rodada: embeddings mpnet, C=1, pesos por canal | 116 de 152 (76,3%) | 6 de 120 (5,0%) | 0,936 | 0,637 |
| 23 | 1ª rodada: embeddings mpnet, C=10, sem canal | 130 de 152 (85,5%) | 6 de 120 (5,0%) | 0,946 | 0,650 |
| 24 | 1ª rodada: embeddings mpnet, C=10, pesos por canal | 119 de 152 (78,3%) | 6 de 120 (5,0%) | 0,949 | 0,751 |
| 25 | 1ª rodada: embeddings mpnet, C=100, sem canal | 125 de 152 (82,2%) | 6 de 120 (5,0%) | 0,944 | 0,747 |
| 26 | 1ª rodada: embeddings mpnet, C=100, pesos por canal | 107 de 152 (70,4%) | 6 de 120 (5,0%) | 0,950 | 0,921 |
| 27 | 1ª rodada: média TF-IDF (df>=1) e MiniLM | 125 de 152 (82,2%) | 6 de 120 (5,0%) | 0,965 | 0,611 |
| 28 | 1ª rodada: média TF-IDF (df>=2) e MiniLM | 122 de 152 (80,3%) | 6 de 120 (5,0%) | 0,965 | 0,601 |
| 29 | 1ª rodada: média TF-IDF (df>=2) e mpnet | 115 de 152 (75,7%) | 6 de 120 (5,0%) | 0,962 | 0,614 |
| 30 | 1ª rodada: média TF-IDF (df>=2) e MiniLM, mais a lista de escrita | 113 de 152 (74,3%) | 6 de 120 (5,0%) | 0,965 | 0,630 |
| 31 | 1ª rodada: regex somada à média TF-IDF (df>=2) e MiniLM, no limiar da média | 126 de 152 (82,9%) | 19 de 120 (15,8%) |  | 0,601 |
| 32 | 2ª rodada: TF-IDF, C=1, sem canal, df>=1 | 118 de 152 (77,6%) | 6 de 120 (5,0%) | 0,929 | 0,530 |
| 33 | 2ª rodada: TF-IDF, C=1, sem canal, df>=2 | 115 de 152 (75,7%) | 6 de 120 (5,0%) | 0,927 | 0,534 |
| 34 | 2ª rodada: TF-IDF, C=1, pesos por canal, df>=1 | 116 de 152 (76,3%) | 6 de 120 (5,0%) | 0,952 | 0,524 |
| 35 | 2ª rodada: TF-IDF, C=1, pesos por canal, df>=2 | 101 de 152 (66,4%) | 6 de 120 (5,0%) | 0,945 | 0,561 |
| 36 | 2ª rodada: TF-IDF, C=10, sem canal, df>=1 | 123 de 152 (80,9%) | 6 de 120 (5,0%) | 0,934 | 0,571 |
| 37 | 2ª rodada: TF-IDF, C=10, sem canal, df>=2 | 112 de 152 (73,7%) | 6 de 120 (5,0%) | 0,935 | 0,565 |
| 38 | 2ª rodada: TF-IDF, C=10, pesos por canal, df>=1 | 121 de 152 (79,6%) | 6 de 120 (5,0%) | 0,956 | 0,509 |
| 39 | 2ª rodada: TF-IDF, C=10, pesos por canal, df>=2 | 119 de 152 (78,3%) | 6 de 120 (5,0%) | 0,955 | 0,520 |
| 40 | 2ª rodada: TF-IDF, C=100, sem canal, df>=1 | 120 de 152 (78,9%) | 6 de 120 (5,0%) | 0,938 | 0,643 |
| 41 | 2ª rodada: TF-IDF, C=100, sem canal, df>=2 | 112 de 152 (73,7%) | 6 de 120 (5,0%) | 0,934 | 0,606 |
| 42 | 2ª rodada: TF-IDF, C=100, pesos por canal, df>=1 | 121 de 152 (79,6%) | 6 de 120 (5,0%) | 0,956 | 0,583 |
| 43 | 2ª rodada: TF-IDF, C=100, pesos por canal, df>=2 | 119 de 152 (78,3%) | 6 de 120 (5,0%) | 0,955 | 0,543 |
| 44 | 2ª rodada: embeddings MiniLM, C=1, sem canal | 120 de 152 (78,9%) | 6 de 120 (5,0%) | 0,965 | 0,630 |
| 45 | 2ª rodada: embeddings MiniLM, C=1, pesos por canal | 123 de 152 (80,9%) | 6 de 120 (5,0%) | 0,968 | 0,619 |
| 46 | 2ª rodada: embeddings MiniLM, C=10, sem canal | 122 de 152 (80,3%) | 6 de 120 (5,0%) | 0,959 | 0,680 |
| 47 | 2ª rodada: embeddings MiniLM, C=10, pesos por canal | 131 de 152 (86,2%) | 6 de 120 (5,0%) | 0,973 | 0,682 |
| 48 | 2ª rodada: embeddings MiniLM, C=100, sem canal | 122 de 152 (80,3%) | 6 de 120 (5,0%) | 0,935 | 0,776 |
| 49 | 2ª rodada: embeddings MiniLM, C=100, pesos por canal | 132 de 152 (86,8%) | 6 de 120 (5,0%) | 0,968 | 0,803 |
| 50 | 2ª rodada: embeddings mpnet, C=1, sem canal | 123 de 152 (80,9%) | 6 de 120 (5,0%) | 0,958 | 0,643 |
| 51 | 2ª rodada: embeddings mpnet, C=1, pesos por canal | 127 de 152 (83,6%) | 6 de 120 (5,0%) | 0,960 | 0,661 |
| 52 | 2ª rodada: embeddings mpnet, C=10, sem canal | 132 de 152 (86,8%) | 6 de 120 (5,0%) | 0,962 | 0,607 |
| 53 | 2ª rodada: embeddings mpnet, C=10, pesos por canal | 136 de 152 (89,5%) | 6 de 120 (5,0%) | 0,969 | 0,660 |
| 54 | 2ª rodada: embeddings mpnet, C=100, sem canal | 129 de 152 (84,9%) | 6 de 120 (5,0%) | 0,952 | 0,659 |
| 55 | 2ª rodada: embeddings mpnet, C=100, pesos por canal | 137 de 152 (90,1%) | 6 de 120 (5,0%) | 0,968 | 0,658 |
| 56 | 2ª rodada: média TF-IDF (df>=1) e MiniLM | 139 de 152 (91,4%) | 6 de 120 (5,0%) | 0,983 | 0,541 |
| 57 | 2ª rodada: média TF-IDF (df>=2) e MiniLM | 140 de 152 (92,1%) | 6 de 120 (5,0%) | 0,983 | 0,547 |
| 58 | 2ª rodada: média TF-IDF (df>=2) e mpnet | 145 de 152 (95,4%) | 6 de 120 (5,0%) | 0,984 | 0,472 |
| 59 | 2ª rodada: média TF-IDF (df>=2) e MiniLM, mais a lista de escrita | 113 de 152 (74,3%) | 6 de 120 (5,0%) | 0,983 | 0,694 |
| 60 | 2ª rodada: regex somada à média TF-IDF (df>=2) e MiniLM, no limiar da média | 143 de 152 (94,1%) | 20 de 120 (16,7%) |  | 0,547 |
<!-- experimentos:fim -->

## O que ficou decidido

- **Mais dados renderam mais do que trocar de modelo.** A média de TF-IDF e MiniLM foi de cerca de 80% para 92,1% de recall com a segunda rodada.
- **Os dois modelos erram em textos diferentes.** A média dos dois passa de qualquer um sozinho.
- **Somar a regex piora.** Sozinha ela já marca 14 dos 120 textos legítimos, e nenhum limiar desfaz isso.
- **A lista de verbos de escrita custa caro.** Mantida por cima do classificador, ela obriga a subir o limiar e o recall cai para 74,3%.
- **O mpnet foi descartado pelo tamanho.** Ele acerta 5 textos a mais e baixa 1 GB, contra 220 MB do MiniLM.
- **Escolhido:** média de TF-IDF (C=10, pesos por canal, df>=2) e MiniLM (C=10, pesos por canal), limiar 0,547.

O resultado no teste está em [AVALIACAO.md](AVALIACAO.md#1-detector-em-um-conjunto-rotulado).
