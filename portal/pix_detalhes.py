"""Dados do quadro "Detalhes da cobrança" nas telas do Pix (painel da
academia e portal da família). Só usa o que já está gravado; nunca expõe
CPF, telefone ou e-mail do aluno/responsável (a página pode ser compartilhada)."""
from datetime import timedelta
from decimal import Decimal

from academias.models import TabelaMensalidade
from financeiro.models import ContaRecebimento, Mensalidade


def _beneficio(mensalidade):
    if mensalidade.tipo != Mensalidade.MENSALIDADE:
        return ''
    aluno = mensalidade.matricula.atleta
    if not aluno.beneficio_valido(mensalidade.competencia):
        return ''
    if aluno.bolsa_percentual:
        return f'Bolsa de {Decimal(aluno.bolsa_percentual).normalize():f}%'
    if aluno.desconto_irmaos:
        tabela = TabelaMensalidade.objects.filter(
            academia_id=mensalidade.academia_id, ano__lte=mensalidade.competencia.year,
        ).order_by('-ano').first()
        if tabela and tabela.desconto_irmaos_percentual:
            return f'Desconto de irmãos de {tabela.desconto_irmaos_percentual.normalize():f}% (pagamento em dia)'
    return ''


def contexto_detalhes(mensalidade, cobranca=None):
    matricula = mensalidade.matricula
    aluno = matricula.atleta
    responsavel = aluno.responsavel_financeiro
    muda = mensalidade.valor_apos_vencimento is not None and mensalidade.valor_apos_vencimento != mensalidade.valor
    return {
        'academia': mensalidade.academia,
        'aluno_nome': aluno.nome,
        'responsavel_nome': responsavel.nome if responsavel and responsavel.nome != aluno.nome else '',
        'competencia': mensalidade.competencia if mensalidade.tipo == Mensalidade.MENSALIDADE else None,
        'turma': matricula.turma or matricula.modalidade,
        'polo': matricula.unidade.nome if matricula.unidade else '',
        'apos_vencimento': mensalidade.valor_apos_vencimento if muda else None,
        'apos_vencimento_desde': mensalidade.vencimento + timedelta(days=1),
        'beneficio': _beneficio(mensalidade),
        # O nome no app do banco só é o da academia quando o Pix cai na conta dela.
        'recebedor_no_banco': bool(cobranca) and cobranca.modelo_recebimento == ContaRecebimento.CONTA_PROPRIA,
    }
