# Versionamento de prompts

Os prompts ficam em arquivos no repositório, com revisão por pull request como qualquer código.

Cada alteração de prompt roda a suíte de regressão com cinquenta casos antes de ir para produção.

O identificador da versão do prompt vai junto no rastro de cada pedido, para comparar resultados entre versões.
