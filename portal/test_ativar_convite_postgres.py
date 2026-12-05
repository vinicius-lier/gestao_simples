"""O erro de produção só aparece no PostgreSQL: FOR UPDATE não pode ser
aplicado ao lado nulo de um LEFT JOIN (select_related de FK nullable)."""
from decimal import Decimal
from unittest import skipUnless

from django.db import connection
from django.test import TransactionTestCase
from django.utils import timezone

from academias.models import Academia
from atletas.models import Atleta
from matriculas.models import Matricula
from modalidades.models import Modalidade, Turma
from portal.models import ConviteMatricula
from portal.services_matricula import ativar_convite


@skipUnless(connection.vendor == 'postgresql', 'reproduz um erro específico do PostgreSQL')
class AtivarConvitePostgresTests(TransactionTestCase):
    def test_ativar_matricula_com_convite(self):
        academia = Academia.objects.create(nome='Keiko', cnpj='K1')
        modalidade = Modalidade.objects.create(academia=academia, nome='Judô')
        turma = Turma.objects.create(academia=academia, modalidade=modalidade, nome='Kids',
                                     valor_mensalidade=Decimal('150.00'), dia_vencimento=10)
        aluno = Atleta.objects.create(academia=academia, nome='Ana')
        matricula = Matricula.objects.create(academia=academia, atleta=aluno, modalidade=modalidade, turma=turma,
                                             valor_mensalidade=Decimal('150.00'), dia_vencimento=10, ativo=False,
                                             data_inicio=timezone.localdate())
        convite = ConviteMatricula.gerar(academia=academia, modalidade=modalidade, turma=turma)
        ConviteMatricula.objects.filter(pk=convite.pk).update(
            status=ConviteMatricula.PREENCHIDO, matricula=matricula, atleta=aluno)

        ativar_convite(convite)

        convite.refresh_from_db()
        matricula.refresh_from_db()
        self.assertEqual(convite.status, ConviteMatricula.ATIVADO)
        self.assertTrue(matricula.ativo)
