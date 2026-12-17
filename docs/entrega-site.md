# Entrega do front institucional

- URL: https://judokeikofukuda.com.br/
- Ambiente: produção existente no Coolify, aplicação `srkpjrtlwgxhnvpik6kfwcdt`, branch `main` do repositório `vinicius-lier/gestao_simples`.
- Referência aprovada: proposta privada no Sites de 10/12/2026, com horários recolhidos.
- Arquivos: `portal/templates/portal/publica.html` e `portal/static/portal/landing/`.
- Conteúdo e dados: template Django preserva textos, equipe, fotos publicadas, turmas e seleção de unidades. O painel e os formulários mantêm seus destinos reais.
- Manutenção: editar conteúdo cadastrado pelo sistema; estilo e movimento nos arquivos CSS/JS desta pasta. Fontes locais incluem suas licenças.
- Operação e manutenção: responsável pelo sistema e acesso proprietário existente ao Coolify.
- Recuperação: reverter o commit desta entrega, sem reverter a correção de agendamento de recadastramento (`b4bc31b`). O commit é identificado no histórico pela mensagem `feat: publicar landing aprovada com horarios discretos`.
- Validação: testes existentes da página pública, isolamento de unidades e crédito do rodapé; sintaxe JavaScript e preservação do texto. Nenhum formulário com envio real de WhatsApp será submetido durante a conferência.
