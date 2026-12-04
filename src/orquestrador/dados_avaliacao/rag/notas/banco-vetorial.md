# Banco vetorial

Os vetores ficam em uma extensão do Postgres, na mesma instância dos metadados. Isso evita manter mais um serviço.

A reindexação completa roda de madrugada, uma vez por semana. Documentos novos entram no índice em até cinco minutos.

Acima de dez milhões de trechos o plano é migrar para um serviço dedicado de busca por similaridade.
