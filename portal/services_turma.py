"""Inclusão de alunos numa turma, vários de uma vez, a partir da tela da turma.

Para cada aluno ativo da academia a turma mostra o que vai acontecer:

* já tem matrícula ativa nesta turma: nada a fazer;
* tem matrícula ativa na mesma modalidade sem turma: a matrícula passa
  para esta turma (e para o polo dela). Valores, vencimento e mensalidades
  continuam os mesmos — bolsas e descontos não se perdem;
* está em outra turma da mesma modalidade: quem inclui escolhe, aluno por
  aluno, entre TROCA (a matrícula muda de turma, como acima) e DUAS (fica
  também na outra turma: ganha uma segunda matrícula, com o mesmo dia de
  vencimento, cobrando o valor desta turma ou com valor zero — mensalidade
  isenta, sem cobrança extra — conforme a escolha);
* tem só uma matrícula da modalidade aguardando ativação (convite
  preenchido, ainda sem cobrança): fica de fora — a ativação é feita pelo
  cadastro do aluno, onde se confere o vencimento;
* não tem matrícula na modalidade: ganha uma matrícula nova, ativa, com os
  valores da turma. A cobrança começa no 1º vencimento escolhido (em branco:
  o próximo) e a taxa de matrícula só é gerada se quem incluiu pedir.
"""

from dataclasses import dataclass, field

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from atletas.models import Atleta
from matriculas.models import Matricula
from modalidades.models import Turma

NA_TURMA = 'na_turma'
SEM_TURMA = 'sem_turma'
OUTRA_TURMA = 'outra_turma'
NOVA = 'nova'
AGUARDANDO = 'aguardando'
SEM_VALOR = 'sem_valor'

SELECIONAVEIS = {SEM_TURMA, OUTRA_TURMA, NOVA}

# Escolha para quem já está em outra turma da mesma modalidade.
TROCA = 'troca'
DUAS = 'duas'


@dataclass
class Escolha:
    acao: str = TROCA
    cobrar: bool = False


@dataclass
class Situacao:
    aluno: Atleta
    codigo: str
    matricula: Matricula | None = None

    @property
    def selecionavel(self):
        return self.codigo in SELECIONAVEIS


def _matricula_da_modalidade(turma, matriculas):
    """A matrícula que a inclusão usa, entre as do aluno nesta academia.
    Devolve (código da situação, matrícula ou None)."""
    da_modalidade = [m for m in matriculas if m.modalidade_id == turma.modalidade_id]
    ativas = [m for m in da_modalidade if m.ativo]
    if any(m.turma_id == turma.pk for m in ativas):
        return NA_TURMA, next(m for m in ativas if m.turma_id == turma.pk)
    if ativas:
        # Sem turma primeiro (o caso da importação); depois a mais recente.
        ativas.sort(key=lambda m: (m.turma_id is not None, -m.pk))
        escolhida = ativas[0]
        return (SEM_TURMA if escolhida.turma_id is None else OUTRA_TURMA), escolhida
    pendentes = [m for m in da_modalidade if not m.ativo and not m.mensalidades.exists()]
    if pendentes:
        return AGUARDANDO, pendentes[0]
    if turma.valor_mensalidade is None:
        return SEM_VALOR, None
    return NOVA, None


def situacoes(turma):
    """Todos os alunos ativos da academia da turma, por nome, com a situação
    de cada um em relação a ela."""
    alunos = (
        Atleta.objects.filter(academia=turma.academia, status='ativo')
        .prefetch_related('matriculas__turma')
        .order_by('nome', 'pk')
    )
    resultado = []
    for aluno in alunos:
        matriculas = [m for m in aluno.matriculas.all() if m.academia_id == turma.academia_id]
        codigo, matricula = _matricula_da_modalidade(turma, matriculas)
        resultado.append(Situacao(aluno, codigo, matricula))
    return resultado


@dataclass
class Resultado:
    novas: list = field(default_factory=list)
    transferidas: list = field(default_factory=list)
    nas_duas: list = field(default_factory=list)
    ignorados: list = field(default_factory=list)

    @property
    def total(self):
        return len(self.novas) + len(self.transferidas) + len(self.nas_duas)


@transaction.atomic
def incluir_alunos(turma, alunos, *, escolhas=None, primeiro_vencimento=None, cobrar_taxa=False):
    """Coloca os ``alunos`` na ``turma`` (regras no topo do módulo).
    ``escolhas`` (pk do aluno -> ``Escolha``) diz o que fazer com quem está
    em outra turma da mesma modalidade; sem escolha, o aluno fica de fora.
    A situação de cada um é conferida de novo aqui, com a turma travada:
    dois envios do mesmo formulário não criam matrícula duplicada."""
    from financeiro.services import iniciar_cobranca
    from .services_matricula import cobrar_taxa_se_primeira

    escolhas = escolhas or {}
    turma = Turma.objects.select_for_update(of=('self',)).select_related('academia', 'unidade').get(pk=turma.pk)
    if not turma.ativo:
        raise ValidationError('Esta turma está inativa. Ative a turma antes de incluir alunos.')
    academia = turma.academia
    resultado = Resultado()
    hoje = timezone.localdate()

    def nova_matricula(aluno, *, valor, apos, taxa, dia):
        matricula = Matricula(
            academia=academia, atleta=aluno, modalidade=turma.modalidade, turma=turma,
            unidade=turma.unidade, valor_mensalidade=valor, valor_apos_vencimento=apos,
            taxa_matricula=taxa, dia_vencimento=academia.dia_vencimento_fixo or dia,
            data_inicio=hoje, ativo=True,
        )
        matricula.save()
        iniciar_cobranca(matricula, primeiro_vencimento)
        return matricula

    for aluno in alunos:
        if aluno.academia_id != academia.pk or aluno.status != 'ativo':
            resultado.ignorados.append(aluno)
            continue
        matriculas = list(Matricula.objects.filter(atleta=aluno, academia=academia).select_related('turma'))
        codigo, matricula = _matricula_da_modalidade(turma, matriculas)
        escolha = escolhas.get(aluno.pk)

        if codigo == SEM_TURMA or (codigo == OUTRA_TURMA and escolha and escolha.acao == TROCA):
            matricula.turma = turma
            matricula.unidade = turma.unidade
            matricula.save()
            resultado.transferidas.append(matricula)
        elif codigo == OUTRA_TURMA and escolha and escolha.acao == DUAS:
            if escolha.cobrar and turma.valor_mensalidade is None:
                raise ValidationError(f'{turma.nome} não tem valor de mensalidade para cobrar de {aluno.nome}.')
            # Mesmo dia de vencimento da matrícula que ele já tem: a família
            # recebe as cobranças juntas. Sem cobrança extra, valor zero.
            resultado.nas_duas.append(nova_matricula(
                aluno,
                valor=turma.valor_mensalidade if escolha.cobrar else 0,
                apos=turma.valor_apos_vencimento if escolha.cobrar else None,
                taxa=None, dia=matricula.dia_vencimento,
            ))
        elif codigo == NOVA:
            nova = nova_matricula(
                aluno, valor=turma.valor_mensalidade, apos=turma.valor_apos_vencimento,
                taxa=turma.taxa_matricula if cobrar_taxa else None, dia=turma.dia_vencimento,
            )
            if cobrar_taxa:
                cobrar_taxa_se_primeira(nova, True)
            resultado.novas.append(nova)
        else:
            resultado.ignorados.append(aluno)
    return resultado
