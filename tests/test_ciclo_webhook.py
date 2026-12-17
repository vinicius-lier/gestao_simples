import hashlib
import hmac
import json
import time

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from academias.models import Academia
from assinaturas.models import Assinatura, FaturaAssinatura
from portal.models import AcessoAcademia

SEGREDO = "segredo-de-teste"
URL = "/integracoes/ciclo/webhook/"
PNG = b"\x89PNG\r\n\x1a\n" + b"conteudo-da-imagem"


def fatura(**extra):
    dados = {"id": "123", "competencia": "2026-01", "valor": "150.00", "vencimento": "2026-01-10",
             "status": "PENDING", "pago_em": None, "link_pagamento": "https://ciclo.ia.br/pagar/123",
             "pix_copia_e_cola": "00020101pix"}
    dados.update(extra)
    return dados


class WebhookCicloTests(TestCase):
    def setUp(self):
        self.academia = Academia.objects.create(nome="Keiko", cnpj="24302993000114")
        self.override = override_settings(CICLO_KEIKO_WEBHOOK_SECRET=SEGREDO, CICLO_ACADEMIA_ID=str(self.academia.pk))
        self.override.enable()
        self.addCleanup(self.override.disable)

    def enviar(self, dados, segredo=SEGREDO, timestamp=None):
        corpo = json.dumps(dados).encode()
        ts = str(timestamp or int(time.time()))
        assinatura = "sha256=" + hmac.new(segredo.encode(), ts.encode() + b"." + corpo, hashlib.sha256).hexdigest()
        return self.client.post(URL, corpo, content_type="application/json",
                                HTTP_X_CICLO_TIMESTAMP=ts, HTTP_X_CICLO_SIGNATURE=assinatura)

    def test_assinatura_valida_cria_fatura(self):
        self.assertEqual(self.enviar(fatura()).status_code, 200)
        f = FaturaAssinatura.objects.get()
        self.assertEqual((f.ciclo_id, f.status, str(f.valor)), ("123", FaturaAssinatura.PENDENTE, "150.00"))
        self.assertEqual(f.assinatura.gateway, Assinatura.CICLO)
        self.assertEqual(f.link_pagamento, "https://ciclo.ia.br/pagar/123")

    def test_assinatura_invalida_ou_antiga_e_recusada(self):
        self.assertEqual(self.enviar(fatura(), segredo="outro").status_code, 401)
        self.assertEqual(self.enviar(fatura(), timestamp=int(time.time()) - 3600).status_code, 401)
        self.assertEqual(self.client.post(URL, b"{}", content_type="application/json").status_code, 401)
        self.assertFalse(FaturaAssinatura.objects.exists())

    def test_idempotente_pelo_id_do_ciclo(self):
        self.enviar(fatura())
        self.enviar(fatura())
        self.enviar(fatura(status="PAID", pago_em="2026-01-09T10:00:00-03:00"))
        f = FaturaAssinatura.objects.get()
        self.assertEqual(f.status, FaturaAssinatura.PAGA)
        self.assertIsNotNone(f.pago_em)
        self.enviar(fatura(status="PENDING"))  # aviso atrasado não desfaz o pagamento
        self.assertEqual(FaturaAssinatura.objects.get().status, FaturaAssinatura.PAGA)

    def test_tela_mostra_paga_e_em_aberto(self):
        self.enviar(fatura(status="PAID", pago_em="2026-01-09T10:00:00-03:00"))
        self.enviar(fatura(id="124", competencia="2026-02", vencimento="2099-02-10",
                           link_pagamento="https://ciclo.ia.br/pagar/124"))
        dona = get_user_model().objects.create_user("dona", password="x")
        AcessoAcademia.objects.create(usuario=dona, academia=self.academia, administrador=True)
        self.client.force_login(dona)
        resposta = self.client.get("/configuracoes/assinatura/")
        self.assertContains(resposta, "Pago em 09/01/2026")
        self.assertContains(resposta, "Mensalidade 02/2026")
        self.assertContains(resposta, 'href="https://ciclo.ia.br/pagar/124"')
        self.assertContains(resposta, "10/02/2099")
        self.assertContains(resposta, "00020101pix")


    def test_comprovante_e_guardado_e_baixado_pela_tela(self):
        import base64
        self.enviar(fatura(status="PAID", pago_em="2026-11-09T10:00:00-03:00",
                           comprovante_png=base64.b64encode(PNG).decode()))
        self.enviar(fatura(status="PAID", pago_em="2026-11-09T10:00:00-03:00"))  # aviso sem imagem não apaga
        f = FaturaAssinatura.objects.get()
        self.assertEqual(bytes(f.comprovante), PNG)
        dona = get_user_model().objects.create_user("dona", password="x")
        AcessoAcademia.objects.create(usuario=dona, academia=self.academia, administrador=True)
        self.client.force_login(dona)
        url = f"/configuracoes/assinatura/faturas/{f.pk}/comprovante/"
        self.assertContains(self.client.get("/configuracoes/assinatura/"), url)
        resposta = self.client.get(url)
        self.assertEqual((resposta["Content-Type"], resposta.content), ("image/png", PNG))
        self.assertIn("attachment", resposta["Content-Disposition"])

    def test_aviso_com_o_maior_comprovante_do_ciclo_cabe_no_limite_do_django(self):
        import base64
        imagem = PNG + b"x" * (1536 * 1024 - len(PNG))  # teto do lado do Ciclo
        resposta = self.enviar(fatura(status="PAID", pago_em="2026-11-09T10:00:00-03:00",
                                      comprovante_png=base64.b64encode(imagem).decode()))
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(len(bytes(FaturaAssinatura.objects.get().comprovante)), len(imagem))

    def test_conteudo_que_nao_e_png_e_ignorado(self):
        import base64
        self.enviar(fatura(status="PAID", comprovante_png=base64.b64encode(b"<html>").decode()))
        self.assertIsNone(FaturaAssinatura.objects.get().comprovante)


class LimitesDoComprovanteTests(TestCase):
    """O comprovante só é aceito se for PNG pelo conteúdo e tiver até 2 MB."""

    def test_aceita_png_ate_2_mb_e_recusa_acima(self):
        import base64
        from integracoes.ciclo.views import COMPROVANTE_MAXIMO, _comprovante
        no_limite = PNG + b"x" * (COMPROVANTE_MAXIMO - len(PNG))
        self.assertEqual(_comprovante(base64.b64encode(no_limite).decode()), no_limite)
        self.assertIsNone(_comprovante(base64.b64encode(no_limite + b"x").decode()))

    def test_so_png_pelo_conteudo(self):
        import base64
        from integracoes.ciclo.views import _comprovante
        for conteudo in (b"\xff\xd8\xff\xe0JFIF", b"GIF89a", b"%PDF-1.4", b"<svg></svg>", b"PNG sem assinatura"):
            self.assertIsNone(_comprovante(base64.b64encode(conteudo).decode()))
        self.assertIsNone(_comprovante("isto não é base64!"))
        self.assertIsNone(_comprovante({"png": "x"}))
