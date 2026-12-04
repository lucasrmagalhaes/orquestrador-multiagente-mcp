# Observabilidade do assistente

Cada pedido gera um rastro com um identificador único que atravessa o supervisor, os agentes e as ferramentas.

Os painéis mostram latência por etapa, quantidade de tokens e proporção de pedidos recusados pelos guardrails.

Alertas disparam quando o percentil 95 da latência passa de oito segundos por dez minutos seguidos.
