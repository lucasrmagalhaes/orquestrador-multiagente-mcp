# Gestão de segredos

Chaves de API ficam no cofre da nuvem e chegam ao serviço como variável de ambiente no momento da implantação.

Nenhuma credencial entra no repositório. Um verificador automático barra o commit quando encontra um padrão de chave.

As chaves são trocadas a cada noventa dias, ou na hora se houver suspeita de vazamento.
