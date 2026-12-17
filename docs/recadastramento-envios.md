# Envios de recadastramento

Criar ou reabrir uma campanha não envia mensagens. Campanhas antigas e pedidos existentes ficam sem data de envio após a atualização.

Em Alunos → Recadastramento, escolha a data ao criar a campanha ou use Agendar no detalhe. Sem data, os links continuam válidos, mas o WhatsApp não é acionado. Lembretes e reenvios também exigem data. Um reenvio individual autoriza somente o aluno escolhido.

A rotina diária `enviar_lembretes_cobranca` processa os pedidos agendados a partir da data escolhida, preservando as pausas, o limite por execução e as tentativas existentes. A data não representa um horário exato: o início depende da próxima execução da rotina. Sobras e falhas autorizadas podem ser retomadas nas próximas execuções.

Cancelar agendamento impede novos envios da campanha, preservando respostas, histórico e links. Uma mensagem já entregue ao provedor não pode ser recolhida. Reabrir uma campanha exige um novo agendamento. A abertura anual apenas cria a campanha; o envio precisa ser agendado separadamente.
