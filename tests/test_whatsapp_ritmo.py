from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.utils import timezone

from academias.models import Academia
from atletas.models import Atleta, Responsavel
from financeiro.lembretes import enviar_lembretes
from financeiro.models import LembreteCobranca, Mensalidade
from integracoes.whatsapp.evolution import contexto_cobranca
from integracoes.whatsapp.ritmo import LimiteAtingido, Ritmo
from matriculas.models import Matricula
from modalidades.models import Modalidade

RITMO = dict(WHATSAPP_PAUSA_MIN=25, WHATSAPP_PAUSA_MAX=75, WHATSAPP_PAUSA_LONGA_A_CADA=10,
             WHATSAPP_PAUSA_LONGA_MIN=180, WHATSAPP_PAUSA_LONGA_MAX=420)


@override_settings(**RITMO, WHATSAPP_MAX_POR_EXECUCAO=25)
class RitmoTests(TestCase):
    def test_pausa_humana_entre_mensagens_e_teto(self):
        pausas = []
        ritmo = Ritmo(dormir=pausas.append)
        for _ in range(25):
            ritmo.antes_de_enviar()
        self.assertEqual(len(pausas), 24)  # a primeira sai na hora
        normais = [p for i, p in enumerate(pausas, start=1) if i % 10]
        longas = [p for i, p in enumerate(pausas, start=1) if not i % 10]
        self.assertTrue(all(25 <= p <= 75 for p in normais))
        self.assertTrue(all(205 <= p <= 495 for p in longas))
        self.assertGreater(len(set(pausas)), 1)  # nunca intervalo fixo
        with self.assertRaises(LimiteAtingido):
            ritmo.antes_de_enviar()


class ReguaDeCobrancaTests(TestCase):
    def setUp(self):
        academia = Academia.objects.create(nome="Keiko", cnpj="RT1")
        modalidade = Modalidade.objects.create(academia=academia, nome="Judô")
        hoje = timezone.localdate()
        for i in range(5):
            resp = Responsavel.objects.create(academia=academia, nome=f"Resp {i}", cpf=str(i), whatsapp=f"2199999000{i}")
            aluno = Atleta.objects.create(academia=academia, nome=f"Aluno {i}", responsavel_financeiro=resp)
            matricula = Matricula.objects.create(academia=academia, atleta=aluno, modalidade=modalidade,
                                                 valor_mensalidade=Decimal("130"), dia_vencimento=10,
                                                 data_inicio=date(2020, 1, 1))
            Mensalidade.objects.create(academia=academia, matricula=matricula, competencia=hoje.replace(day=1),
                                       valor=Decimal("130"), vencimento=hoje, status="pendente")

    @override_settings(**RITMO, WHATSAPP_MAX_POR_EXECUCAO=3)
    @patch("financeiro.lembretes._ja_pago", return_value=False)
    @patch("financeiro.lembretes._enviar_cobranca_whatsapp", return_value={"provider": "evolution"})
    def test_vencimento_sai_uma_a_uma_com_pausa_e_teto(self, enviar, _):
        pausas = []
        self.assertEqual(len(enviar_lembretes(ritmo=Ritmo(dormir=pausas.append))), 3)
        self.assertEqual(enviar.call_count, 3)
        self.assertEqual(len(pausas), 2)
        self.assertTrue(all(25 <= p <= 75 for p in pausas))
        # O que não coube sai na próxima execução, sem repetir quem já recebeu.
        self.assertEqual(len(enviar_lembretes(ritmo=Ritmo(dormir=pausas.append))), 2)
        self.assertEqual(LembreteCobranca.objects.filter(status=LembreteCobranca.ENVIADO).count(), 5)

    def test_texto_muda_entre_mensagens_com_o_mesmo_sentido(self):
        mensalidade = Mensalidade.objects.select_related("matricula__atleta").first()
        textos = {contexto_cobranca(mensalidade, LembreteCobranca.VENCIMENTO) for _ in range(60)}
        self.assertGreater(len(textos), 1)
        for texto in textos:
            self.assertIn("R$ 130", texto)
            self.assertIn(f"{mensalidade.vencimento:%d/%m/%Y}", texto)
            self.assertIn("Aluno", texto)
