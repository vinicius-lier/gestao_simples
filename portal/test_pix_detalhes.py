from datetime import date, datetime, timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from academias.models import Academia, Unidade
from atletas.models import Atleta, Responsavel
from financeiro.models import CobrancaPix, ContaRecebimento, Mensalidade
from matriculas.models import Matricula
from modalidades.models import Modalidade
from portal.models import AcessoAcademia

CPF, WHATS, EMAIL = "12345678909", "21999998888", "familia@exemplo.com"


class DetalhesDaCobrancaTests(TestCase):
    def setUp(self):
        self.a = Academia.objects.create(nome="Keiko Fukuda Ltda", nome_fantasia="Escola de Judô Keiko Fukuda",
                                         cnpj="24.302.993/0001-14", telefone="(21) 98888-7777")
        resp = Responsavel.objects.create(academia=self.a, nome="Maria Souza", cpf=CPF, whatsapp=WHATS, email=EMAIL)
        aluno = Atleta.objects.create(academia=self.a, nome="Ana Souza", responsavel_financeiro=resp)
        matricula = Matricula.objects.create(
            academia=self.a, atleta=aluno, modalidade=Modalidade.objects.create(academia=self.a, nome="Judô"),
            unidade=Unidade.objects.create(academia=self.a, nome="Polo Centro"),
            valor_mensalidade=Decimal("130.00"), dia_vencimento=15, data_inicio=date(2026, 1, 1),
        )
        self.m = Mensalidade.objects.create(
            academia=self.a, matricula=matricula, competencia=date(2999, 3, 1), valor=Decimal("130.00"),
            valor_apos_vencimento=Decimal("150.00"), vencimento=date(2999, 3, 15), status="pendente",
        )
        conta = ContaRecebimento.objects.create(
            academia=self.a, tipo_chave=ContaRecebimento.EMAIL, pix_key="escola@exemplo.com",
            modelo_recebimento=ContaRecebimento.CONTA_PROPRIA, status=ContaRecebimento.CONECTADA,
        )
        self.pix = CobrancaPix.objects.create(
            mensalidade=self.m, conta_recebimento=conta, correlation_id="mensalidade-x", valor=Decimal("130.00"),
            br_code="00020126copia-e-cola", expira_em=timezone.now() + timedelta(days=3),
        )
        self.resp = resp
        usuario = get_user_model().objects.create_user("gestor", password="x")
        AcessoAcademia.objects.create(usuario=usuario, academia=self.a)
        self.client.force_login(usuario)
        self.url = f"/financeiro/cobrancas/{self.m.pk}/pix/qrcode/"

    def assert_sem_dados_pessoais(self, resposta):
        for dado in (CPF, WHATS, EMAIL):
            self.assertNotContains(resposta, dado)

    def test_pendente_mostra_qr_e_detalhes(self):
        r = self.client.get(self.url)
        for texto in ("Detalhes da cobrança", "Escola de Judô Keiko Fukuda", "24.302.993/0001-14",
                      "É esse nome que aparece no seu app do banco", "Ana Souza", "Maria Souza",
                      "Mensalidade 03/2999", "Polo Centro", "130,00", "15/03/2999", "Pendente",
                      "Validade do Pix", "Como pagar", "A confirmação aparece aqui sozinha",
                      "(21) 98888-7777", "00020126copia-e-cola", "pix-copia", f"/financeiro/cobrancas/{self.m.pk}/pix/status/"):
            self.assertContains(r, texto)
        self.assertContains(r, "pix-layout")
        self.assert_sem_dados_pessoais(r)

    def test_valor_apos_vencimento_com_data(self):
        self.assertContains(self.client.get(self.url), "150,00 a partir de 16/03/2999")

    def test_paga_troca_qr_por_aviso_e_mantem_detalhes(self):
        pago = timezone.make_aware(datetime(2999, 3, 10, 14, 30))
        Mensalidade.objects.filter(pk=self.m.pk).update(status="paga", pago_em=pago)
        r = self.client.get(self.url)
        self.assertContains(r, "Pago em 10/03/2999 às 14:30")
        self.assertContains(r, "Detalhes da cobrança")
        self.assertNotContains(r, "pix-copia")
        self.assertNotContains(r, "Como pagar")
        self.assertNotContains(r, "Gere um novo")

    def test_status_da_cobranca(self):
        url = f"/financeiro/cobrancas/{self.m.pk}/pix/status/"
        self.assertEqual(self.client.get(url).json()["paga"], False)
        Mensalidade.objects.filter(pk=self.m.pk).update(status="paga")
        self.assertEqual(self.client.get(url).json()["paga"], True)

    @patch("portal.views_responsavel.logger")
    def test_portal_da_familia_mostra_detalhes(self, _):
        self.client.logout()
        sessao = self.client.session
        sessao["responsavel_id"] = self.resp.pk
        sessao.save()
        with patch("integracoes.woovi.services.garantir_cobranca_pix", return_value=self.pix):
            r = self.client.get(f"/responsavel/mensalidade/{self.m.pk}/pagar/")
        for texto in ("Detalhes da cobrança", "Escola de Judô Keiko Fukuda", "Como pagar", "a partir de 16/03/2999",
                      f"/responsavel/mensalidade/{self.m.pk}/pagar/status/"):
            self.assertContains(r, texto)
        self.assert_sem_dados_pessoais(r)
        Mensalidade.objects.filter(pk=self.m.pk).update(status="paga")
        self.assertTrue(self.client.get(f"/responsavel/mensalidade/{self.m.pk}/pagar/status/").json()["paga"])
