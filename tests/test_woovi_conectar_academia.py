"""Conexão da conta Woovi própria com AppID criado no painel (sem Partner API)."""
import json
from io import StringIO
from unittest.mock import Mock, patch

from django.core.management import call_command
from django.test import TestCase, override_settings

from financeiro.models import ContaRecebimento, EventoWebhook
from integracoes.woovi.client import Cobranca
from integracoes.woovi.contas import preparar_conta
from integracoes.woovi.credenciais import referencia_academia
from integracoes.woovi.services import garantir_cobranca_pix
from portal.models import AcessoAcademia
from tests.test_woovi_assinatura import assinar, gerar_chave
from tests.test_woovi_webhook import pago
from tests.woovi_base import CenarioWoovi

PRIVADA, PEM = gerar_chave()
SEGREDO = "appid-academia-teste-nao-imprimir"
URL = "https://judokeikofukuda.com.br/webhooks/woovi/"


def http(dados):
    return Mock(status_code=200, json=Mock(return_value=dados))


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class ConectarContaAcademiaTests(CenarioWoovi, TestCase):
    def setUp(self):
        self.criar_cenario()
        self.legada = self.conta
        override = override_settings(**{referencia_academia(self.academia.pk): SEGREDO})
        override.enable()
        self.addCleanup(override.disable)
        # Estado de produção: cadastro KYC duplicado e incompleto, conta em erro.
        self.propria = preparar_conta(self.academia)
        ContaRecebimento.objects.filter(pk=self.propria.pk).update(
            status=ContaRecebimento.ERRO, onboarding_status="PENDING",
            onboarding_url="https://app.woovi.com/kyc/duplicado",
        )
        self.webhooks = []

    def api(self, metodo, url, **kw):
        self.assertEqual(kw["headers"]["Authorization"], SEGREDO)
        self.assertNotIn("account-register", url)
        if url.endswith("/api/v1/webhook") and metodo == "GET":
            return http({"webhooks": list(self.webhooks)})
        if url.endswith("/api/v1/webhook") and metodo == "POST":
            hook = {**kw["json"]["webhook"], "id": "wh1"}
            self.webhooks.append(hook)
            return http({"webhook": hook})
        raise AssertionError(f"chamada inesperada {metodo} {url}")

    def rodar(self, *extra):
        saida = StringIO()
        call_command("conectar_conta_woovi_academia", "--academia", str(self.academia.pk),
                     "--conta-woovi", "11114991", *extra, stdout=saida)
        self.assertNotIn(SEGREDO, saida.getvalue())
        return saida.getvalue()

    @patch("integracoes.woovi.client.requests.request")
    def test_simulacao_nao_grava_nem_cria_webhook(self, request):
        request.side_effect = self.api
        saida = self.rodar()
        self.assertIn("Nada foi gravado", saida)
        self.assertEqual([c.args[0] for c in request.call_args_list], ["GET"])
        self.propria.refresh_from_db()
        self.assertEqual(self.propria.status, ContaRecebimento.ERRO)
        self.assertTrue(ContaRecebimento.objects.get(pk=self.legada.pk).ativa)

    @patch("integracoes.woovi.client.requests.request")
    def test_aplicar_conecta_cria_webhook_uma_vez_e_cobranca_usa_appid_da_academia(self, request):
        request.side_effect = self.api
        self.rodar("--aplicar")
        self.rodar("--aplicar")  # idempotente: não duplica o webhook
        posts = [c for c in request.call_args_list if c.args[0] == "POST"]
        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0].kwargs["json"]["webhook"]["url"], URL)
        self.assertEqual(posts[0].kwargs["json"]["webhook"]["event"], "OPENPIX:CHARGE_COMPLETED")
        self.propria.refresh_from_db()
        self.assertEqual((self.propria.status, self.propria.ativa, self.propria.provider_account_id),
                         (ContaRecebimento.CONECTADA, True, "11114991"))
        self.assertFalse(ContaRecebimento.objects.get(pk=self.legada.pk).ativa)

        def cobranca(metodo, url, **kw):
            self.assertEqual(kw["headers"]["Authorization"], SEGREDO)
            return http({"charge": {**kw["json"], "status": "ACTIVE", "brCode": "PIX",
                                    "paymentLinkUrl": "https://woovi.com/pay/x", "transactionID": "tx"}})
        request.side_effect = cobranca
        charge = garantir_cobranca_pix(self.mensalidade)
        self.assertEqual(charge.conta_recebimento_id, self.propria.pk)

    @patch("integracoes.woovi.assinatura._chaves", return_value=[PEM])
    @patch("integracoes.woovi.views.WooviClient")
    def test_webhook_generico_baixa_cobranca_da_conta_nova(self, origem, chaves):
        ContaRecebimento.objects.filter(pk=self.legada.pk).update(ativa=False)
        ContaRecebimento.objects.filter(pk=self.propria.pk).update(status=ContaRecebimento.CONECTADA, ativa=True)
        charge = self.cobranca(conta=ContaRecebimento.objects.get(pk=self.propria.pk), correlation_id="mensalidade-nova")
        corpo = json.dumps(pago(charge.correlation_id)).encode()
        origem.return_value.obter_cobranca.return_value = Cobranca(
            charge.correlation_id, "COMPLETED", 12000, "", "", None, "tx1", None, 85)
        resp = self.client.post("/webhooks/woovi/", data=corpo, content_type="application/json",
                                HTTP_X_WEBHOOK_SIGNATURE=assinar(PRIVADA, corpo))
        self.assertEqual(resp.status_code, 200)
        charge.refresh_from_db()
        self.assertEqual(charge.status, "paga")
        self.assertEqual(origem.call_args.kwargs["conta"].pk, self.propria.pk)
        self.assertEqual(EventoWebhook.objects.count(), 1)

    @patch("integracoes.woovi.client.requests.request")
    def test_tela_mostra_conectada_e_nao_erro(self, request):
        request.side_effect = self.api
        self.rodar("--aplicar")
        AcessoAcademia.objects.create(usuario=self.usuario, academia=self.academia, administrador=True)
        self.client.force_login(self.usuario)
        resposta = self.client.get("/configuracoes/recebimento/")
        self.assertContains(resposta, "<strong>Situação:</strong> Conectada", html=False)
        self.assertNotContains(resposta, "<strong>Situação:</strong> Erro", html=False)
        self.assertNotContains(resposta, "Atualizar situação</button>")
