"""Conecta a conta Woovi própria de uma academia com um AppID criado no
painel da Woovi (sem a Partner API) e registra o webhook de cobrança paga.

O AppID fica só na variável de ambiente WOOVI_ACADEMIA_<id>_APP_ID; o
comando nunca o imprime. Sem --aplicar, apenas mostra o que mudaria
(inclusive os webhooks já existentes na conta da academia). Idempotente.
"""
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from academias.models import Academia
from financeiro.models import ContaRecebimento
from integracoes.woovi.client import WooviClient
from integracoes.woovi.contas import preparar_conta
from integracoes.woovi.credenciais import da_conta, fingerprint
from integracoes.woovi.exceptions import WooviError

URL_WEBHOOK = "https://judokeikofukuda.com.br/webhooks/woovi/"
EVENTO = "OPENPIX:CHARGE_COMPLETED"


class Command(BaseCommand):
    help = __doc__

    def add_arguments(self, parser):
        parser.add_argument("--academia", type=int, required=True, help="ID da academia no sistema.")
        parser.add_argument("--conta-woovi", required=True, help="Número da conta da academia na Woovi.")
        parser.add_argument("--url-webhook", default=URL_WEBHOOK)
        parser.add_argument("--aplicar", action="store_true", help="Grava as mudanças e cria o webhook.")

    def handle(self, *args, academia, conta_woovi, url_webhook, aplicar, **options):
        try:
            academia = Academia.objects.get(pk=academia)
        except Academia.DoesNotExist:
            raise CommandError("Academia não encontrada.")
        if not url_webhook.startswith("https://"):
            raise CommandError("A URL do webhook precisa ser HTTPS.")
        conta = ContaRecebimento.objects.filter(
            academia=academia, modelo_recebimento=ContaRecebimento.CONTA_PROPRIA,
        ).first()
        if conta is None and aplicar:
            conta = preparar_conta(academia)
        if conta is None:
            self.stdout.write("Conta própria: ainda não existe (será criada com --aplicar).")
            return
        if conta.credencial_cifrada:
            raise CommandError("Esta conta já tem credencial gravada pela Partner API; não sobrescrevo.")

        try:
            digest = fingerprint(da_conta(conta))  # valida a variável; não imprime nada
        except WooviError as erro:
            raise CommandError(f"Credencial da academia: {erro}") from None
        if ContaRecebimento.objects.filter(credencial_fingerprint=digest).exclude(pk=conta.pk).exists():
            raise CommandError("Esta credencial já está vinculada a outra conta.")

        client = WooviClient(conta=conta)
        try:
            existentes = client.listar_webhooks(url_webhook)
        except WooviError as erro:
            raise CommandError(f"Não foi possível listar os webhooks da academia: {erro}") from None
        iguais = [h for h in existentes if isinstance(h, dict) and h.get("url") == url_webhook
                  and h.get("event") == EVENTO and h.get("isActive") is True]

        ativas = list(ContaRecebimento.objects.filter(academia=academia, ativa=True).exclude(pk=conta.pk))
        self.stdout.write(f"Academia: {academia.pk} - {academia}")
        self.stdout.write(f"Conta própria {conta.pk}: status {conta.status} -> {ContaRecebimento.CONECTADA}, "
                          f"ativa {conta.ativa} -> True, conta Woovi '{conta.provider_account_id}' -> '{conta_woovi}'")
        self.stdout.write(f"Credencial: {conta.credencial_ref} (configurada)")
        self.stdout.write(f"Webhooks com esta URL na conta da academia: {len(existentes)}; "
                          f"ativo para {EVENTO}: {'sim' if iguais else 'não (será criado)'}")
        for outra in ativas:
            self.stdout.write(f"Deixa de ser destino de NOVAS cobranças: conta {outra.pk} ({outra}). "
                              "Cobranças antigas continuam na origem.")
        if not aplicar:
            self.stdout.write("Nada foi gravado. Rode de novo com --aplicar para conectar.")
            return

        try:
            client.configurar_webhook(url_webhook, f"keiko-academia-{academia.pk}-conta-{conta.pk}")
        except WooviError as erro:
            raise CommandError(f"Webhook não criado: {erro}") from None
        agora = timezone.now()
        with transaction.atomic():
            travada = ContaRecebimento.objects.select_for_update().get(pk=conta.pk)
            ContaRecebimento.objects.filter(academia=academia, ativa=True).exclude(pk=conta.pk).update(
                ativa=False, desativada_em=agora,
            )
            travada.provider_account_id = conta_woovi
            travada.credencial_fingerprint = digest
            travada.status = ContaRecebimento.CONECTADA
            travada.ativa = True
            travada.conectada_em = travada.conectada_em or agora
            travada.webhook_configurado_em = travada.webhook_configurado_em or agora
            travada.taxa_ciente_em = travada.taxa_ciente_em or agora
            travada.save()
        self.stdout.write(self.style.SUCCESS("Conta conectada. Novas cobranças usam a conta Woovi da academia."))
