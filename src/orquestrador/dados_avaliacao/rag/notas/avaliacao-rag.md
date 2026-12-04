# Como medimos a busca

O conjunto de avaliação tem perguntas reais de usuários com o documento esperado anotado por duas pessoas.

As métricas acompanhadas são recall no topo três e a posição média recíproca do primeiro acerto. A fidelidade da resposta é medida à parte.

Toda mudança no recuperador roda a avaliação antes do merge. Queda acima de dois pontos bloqueia a entrega.
