from django.core.management.base import BaseCommand

from financeiro.lembretes import enviar_lembretes
from financeiro.models import Mensalidade
from financeiro.services import gerar_mensalidades_do_dia
from integracoes.woovi.repasses import processar_repasses


class Command(BaseCommand):
    help = (
        "Rotina diária de cobrança: gera as mensalidades do mês (e antecipa "
        "as do mês seguinte que vencem em até 7 dias), marca as vencidas e "
        "envia os lembretes pelo WhatsApp — 5 dias antes do vencimento, "
        "1 dia antes, no dia e quando a mensalidade fica atrasada. Cada "
        "estágio é enviado no máximo uma vez por mensalidade. Agende para "
        "rodar 1x por dia (systemd timer/cron/Agendador de Tarefas do Windows)."
    )

    def handle(self, *args, **options):
        geradas = gerar_mensalidades_do_dia()
        self.stdout.write(f"{geradas['criadas']} mensalidade(s) gerada(s).")
        Mensalidade.objects.marcar_vencidas()
        # Um só ritmo/teto para tudo o que sai pelo WhatsApp nesta execução
        # (cobrança primeiro, depois o recadastramento): nunca em massa.
        from integracoes.whatsapp.ritmo import Ritmo

        ritmo = Ritmo()
        enviados = enviar_lembretes(ritmo=ritmo)
        self.stdout.write(self.style.SUCCESS(f"{len(enviados)} lembrete(s) enviado(s)."))

        # Assinatura do sistema: fatura do mês (com o Pix), atraso,
        # suspensão depois da tolerância e aviso para a plataforma (Discord).
        from assinaturas.services import rotina_diaria

        self.stdout.write(f"{rotina_diaria()} fatura(s) da assinatura do sistema gerada(s).")

        # Rede de segurança dos repasses Pix (o site os processa sozinho
        # quando o Pix entra): pega algum que tenha ficado para trás.
        repasses = processar_repasses()
        if repasses["processados"] or repasses["conferidos"]:
            self.stdout.write(f"{repasses['processados']} repasse(s) Pix retomado(s).")

        # Recadastramento: abre o anual no mês escolhido pela academia e
        # retoma a fila de envio (o que falhou ou ficou para trás).
        from portal.services_recadastramento import rotina_diaria as recadastramento

        recad = recadastramento(ritmo=ritmo)
        if recad["abertas"] or recad["enviados"]:
            self.stdout.write(
                f"Recadastramento: {recad['abertas']} aberto(s), {recad['enviados']} mensagem(ns) enviada(s)."
            )
