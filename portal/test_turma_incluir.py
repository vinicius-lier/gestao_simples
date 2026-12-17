from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from academias.models import Academia, Unidade
from atletas.models import Atleta, Responsavel
from financeiro.models import Mensalidade
from matriculas.models import Matricula
from modalidades.models import Modalidade, Turma
from portal import services_turma
from portal.models import AcessoAcademia


class IncluirAlunosNaTurma(TestCase):
    def setUp(self):
        User = get_user_model()
        self.a = Academia.objects.create(nome='A', cnpj='A')
        self.b = Academia.objects.create(nome='B', cnpj='B')
        self.admin = User.objects.create_user('dona', password='x')
        self.acesso = AcessoAcademia.objects.create(usuario=self.admin, academia=self.a, administrador=True)
        self.matriz = Unidade.objects.create(academia=self.a, nome='Matriz')
        self.polo = Unidade.objects.create(academia=self.a, nome='Polo 2')
        self.judo = Modalidade.objects.create(academia=self.a, nome='Judô')
        self.jiu = Modalidade.objects.create(academia=self.a, nome='Jiu-jitsu')
        self.turma = Turma.objects.create(
            academia=self.a, modalidade=self.judo, unidade=self.polo, nome='Infantil',
            valor_mensalidade=Decimal('150.00'), valor_apos_vencimento=Decimal('170.00'),
            taxa_matricula=Decimal('80.00'), dia_vencimento=10,
        )
        self.outra = Turma.objects.create(
            academia=self.a, modalidade=self.judo, unidade=self.matriz, nome='Adulto',
            valor_mensalidade=Decimal('200.00'), dia_vencimento=5,
        )
        self.client.force_login(self.admin)

    def aluno(self, nome, academia=None, **kw):
        academia = academia or self.a
        resp = Responsavel.objects.create(academia=academia, nome=f'Resp {nome}', whatsapp='21999990000')
        return Atleta.objects.create(academia=academia, nome=nome, status=kw.pop('status', 'ativo'),
                                     responsavel_financeiro=resp, **kw)

    def matricula(self, aluno, turma=None, modalidade=None, **kw):
        base = dict(
            academia=self.a, atleta=aluno, modalidade=modalidade or self.judo, turma=turma,
            unidade=turma.unidade if turma else None, valor_mensalidade=Decimal('120.00'),
            dia_vencimento=15, data_inicio=timezone.localdate(), ativo=True,
        )
        base.update(kw)
        return Matricula.objects.create(**base)

    def url(self, turma=None):
        return f'/turmas/{(turma or self.turma).pk}/alunos/'

    # ------------------------------------------------------------- tela
    def test_tela_mostra_a_situacao_de_cada_aluno(self):
        sem_turma = self.aluno('Ana Sem Turma')
        self.matricula(sem_turma)
        outra = self.aluno('Bruno Outra Turma')
        self.matricula(outra, turma=self.outra)
        self.aluno('Carla Nova')
        na_turma = self.aluno('Davi Na Turma')
        self.matricula(na_turma, turma=self.turma)
        self.aluno('Inativo', status='inativo')
        self.aluno('De Outra Academia', academia=self.b)

        resp = self.client.get(self.url())
        self.assertEqual(resp.status_code, 200)
        codigos = {s.aluno.nome: s.codigo for s in resp.context['situacoes']}
        self.assertEqual(codigos, {
            'Ana Sem Turma': services_turma.SEM_TURMA,
            'Bruno Outra Turma': services_turma.OUTRA_TURMA,
            'Carla Nova': services_turma.NOVA,
            'Davi Na Turma': services_turma.NA_TURMA,
        })
        self.assertContains(resp, 'Está em Adulto')
        self.assertContains(resp, f'name="acao_{outra.pk}"')
        self.assertContains(resp, 'Fica nas duas')
        self.assertContains(resp, 'Incluir alunos selecionados')

    def test_escolher_a_turma(self):
        resp = self.client.get('/turmas/incluir-alunos/')
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Escolha a turma')
        self.assertContains(resp, 'Infantil')
        self.assertRedirects(self.client.get(f'/turmas/incluir-alunos/?turma={self.turma.pk}'), self.url(),
                             fetch_redirect_response=False)
        alheia = Turma.objects.create(academia=self.b, modalidade=Modalidade.objects.create(academia=self.b, nome='X'), nome='T')
        self.assertEqual(self.client.get(f'/turmas/incluir-alunos/?turma={alheia.pk}').status_code, 200)
        self.assertContains(self.client.get('/turmas/'), '/turmas/incluir-alunos/')

    def test_detalhe_da_turma_tem_o_botao(self):
        resp = self.client.get(f'/turmas/{self.turma.pk}/')
        self.assertContains(resp, self.url())

    def test_so_administrador_e_so_da_propria_academia(self):
        alheia = Turma.objects.create(academia=self.b, modalidade=Modalidade.objects.create(academia=self.b, nome='X'), nome='T')
        self.assertEqual(self.client.get(self.url(alheia)).status_code, 404)
        self.acesso.administrador = False
        self.acesso.save()
        self.assertEqual(self.client.get(self.url()).status_code, 403)
        self.assertEqual(self.client.post(self.url(), {'alunos': []}).status_code, 403)
        self.assertNotContains(self.client.get(f'/turmas/{self.turma.pk}/'), self.url())

    # ------------------------------------------------------------ inclusão
    def test_quem_tem_matricula_so_muda_de_turma(self):
        sem_turma = self.aluno('Ana')
        m1 = self.matricula(sem_turma)
        outra = self.aluno('Bruno')
        m2 = self.matricula(outra, turma=self.outra)
        Mensalidade.objects.all().delete()

        resp = self.client.post(self.url(), {'alunos': [sem_turma.pk, outra.pk], f'acao_{outra.pk}': 'troca'})
        self.assertRedirects(resp, f'/turmas/{self.turma.pk}/', fetch_redirect_response=False)
        for m in (m1, m2):
            m.refresh_from_db()
            self.assertEqual(m.turma, self.turma)
            self.assertEqual(m.unidade, self.polo)
            self.assertEqual(m.valor_mensalidade, Decimal('120.00'))  # valor e vencimento não mudam
            self.assertEqual(m.dia_vencimento, 15)
        self.assertEqual(Matricula.objects.count(), 2)
        self.assertFalse(Mensalidade.objects.exists())

    def test_quem_nao_tem_matricula_ganha_uma_nova_sem_taxa(self):
        carla = self.aluno('Carla')
        self.matricula(carla, modalidade=self.jiu)  # outra modalidade não conta

        self.client.post(self.url(), {'alunos': [carla.pk]})
        nova = Matricula.objects.get(atleta=carla, modalidade=self.judo)
        self.assertTrue(nova.ativo)
        self.assertEqual(nova.turma, self.turma)
        self.assertEqual(nova.unidade, self.polo)
        self.assertEqual(nova.valor_mensalidade, Decimal('150.00'))
        self.assertEqual(nova.valor_apos_vencimento, Decimal('170.00'))
        self.assertEqual(nova.dia_vencimento, 10)
        self.assertIsNotNone(nova.primeiro_vencimento)
        self.assertGreaterEqual(nova.primeiro_vencimento, timezone.localdate())
        self.assertEqual(nova.mensalidades.filter(tipo=Mensalidade.MENSALIDADE).count(), 1)
        self.assertFalse(nova.mensalidades.filter(tipo=Mensalidade.TAXA_MATRICULA).exists())

    def test_taxa_e_primeiro_vencimento_escolhidos(self):
        carla = self.aluno('Carla')
        venc = timezone.localdate() + timedelta(days=40)
        self.client.post(self.url(), {'alunos': [carla.pk], 'cobrar_taxa': 'on', 'primeiro_vencimento': venc.isoformat()})
        nova = Matricula.objects.get(atleta=carla)
        self.assertEqual(nova.primeiro_vencimento, venc)
        taxa = nova.mensalidades.get(tipo=Mensalidade.TAXA_MATRICULA)
        self.assertEqual(taxa.valor, Decimal('80.00'))

    def test_primeiro_vencimento_no_passado_e_recusado(self):
        carla = self.aluno('Carla')
        ontem = timezone.localdate() - timedelta(days=1)
        resp = self.client.post(self.url(), {'alunos': [carla.pk], 'primeiro_vencimento': ontem.isoformat()})
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'não pode ser anterior a hoje')
        self.assertFalse(Matricula.objects.exists())

    def test_nao_seleciona_quem_ja_esta_aguardando_ou_de_fora(self):
        na_turma = self.aluno('Davi')
        self.matricula(na_turma, turma=self.turma)
        aguardando = self.aluno('Eva')
        self.matricula(aguardando, turma=self.outra, ativo=False)
        de_fora = self.aluno('Fora', academia=self.b)
        for aluno in (na_turma, aguardando, de_fora):
            resp = self.client.post(self.url(), {'alunos': [aluno.pk]})
            self.assertEqual(resp.status_code, 200)
            self.assertTrue(resp.context['form'].errors)
        self.assertEqual(Matricula.objects.count(), 2)

    def test_turma_sem_valor_so_aceita_quem_ja_tem_matricula(self):
        self.turma.valor_mensalidade = None
        self.turma.save()
        carla = self.aluno('Carla')
        ana = self.aluno('Ana')
        m = self.matricula(ana)
        situacoes = {s.aluno.pk: s.codigo for s in services_turma.situacoes(self.turma)}
        self.assertEqual(situacoes[carla.pk], services_turma.SEM_VALOR)
        self.client.post(self.url(), {'alunos': [ana.pk]})
        m.refresh_from_db()
        self.assertEqual(m.turma, self.turma)

    def test_turma_inativa_nao_recebe_alunos(self):
        self.turma.ativo = False
        self.turma.save()
        carla = self.aluno('Carla')
        resp = self.client.post(self.url(), {'alunos': [carla.pk]})
        self.assertContains(resp, 'Esta turma está inativa')
        self.assertFalse(Matricula.objects.exists())

    def test_incluir_duas_vezes_nao_duplica(self):
        carla = self.aluno('Carla')
        services_turma.incluir_alunos(self.turma, [carla])
        resultado = services_turma.incluir_alunos(self.turma, [carla])
        self.assertEqual(resultado.total, 0)
        self.assertEqual(resultado.ignorados, [carla])
        self.assertEqual(Matricula.objects.filter(atleta=carla).count(), 1)

    def test_quem_esta_em_outra_turma_precisa_responder(self):
        bruno = self.aluno('Bruno')
        m = self.matricula(bruno, turma=self.outra)
        resp = self.client.post(self.url(), {'alunos': [bruno.pk]})
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Diga se fica nas duas turmas ou se troca de turma: Bruno.')
        m.refresh_from_db()
        self.assertEqual(m.turma, self.outra)
        self.assertEqual(Matricula.objects.count(), 1)

    def test_fica_nas_duas_sem_cobranca_extra(self):
        bruno = self.aluno('Bruno')
        antiga = self.matricula(bruno, turma=self.outra)
        self.client.post(self.url(), {'alunos': [bruno.pk], f'acao_{bruno.pk}': 'duas'})
        antiga.refresh_from_db()
        self.assertEqual(antiga.turma, self.outra)  # continua na turma de antes
        segunda = Matricula.objects.get(atleta=bruno, turma=self.turma)
        self.assertTrue(segunda.ativo)
        self.assertEqual(segunda.valor_mensalidade, 0)
        self.assertEqual(segunda.dia_vencimento, 15)  # mesmo dia da matrícula que já tinha
        self.assertFalse(segunda.mensalidades.filter(status='pendente').exists())
        self.assertFalse(segunda.mensalidades.filter(tipo=Mensalidade.TAXA_MATRICULA).exists())

    def test_fica_nas_duas_cobrando_as_duas(self):
        bruno = self.aluno('Bruno')
        self.matricula(bruno, turma=self.outra)
        self.client.post(self.url(), {
            'alunos': [bruno.pk], f'acao_{bruno.pk}': 'duas', f'cobrar_{bruno.pk}': 'on', 'cobrar_taxa': 'on',
        })
        segunda = Matricula.objects.get(atleta=bruno, turma=self.turma)
        self.assertEqual(segunda.valor_mensalidade, Decimal('150.00'))
        self.assertEqual(segunda.valor_apos_vencimento, Decimal('170.00'))
        mensalidade = segunda.mensalidades.get(tipo=Mensalidade.MENSALIDADE)
        self.assertEqual(mensalidade.status, 'pendente')
        self.assertEqual(mensalidade.valor, Decimal('150.00'))
        # A taxa é só para matrícula nova: quem já é aluno não paga.
        self.assertFalse(segunda.mensalidades.filter(tipo=Mensalidade.TAXA_MATRICULA).exists())
        self.assertEqual(Matricula.objects.filter(atleta=bruno, ativo=True).count(), 2)
