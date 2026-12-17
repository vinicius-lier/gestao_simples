"""Webhook do Ciclo: recebe as faturas da assinatura do sistema (criada,
enviada, paga, cancelada) e grava/atualiza a ``FaturaAssinatura`` pelo id
da fatura no Ciclo (idempotente).

Assinatura: ``X-Ciclo-Signature: sha256=<hex>`` = HMAC-SHA256 com
``CICLO_KEIKO_WEBHOOK_SECRET`` sobre ``"<X-Ciclo-Timestamp>." + corpo``."""
import base64
import binascii
import hashlib
import hmac
import json
import logging
import time
from datetime import date
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db import IntegrityError, transaction
from django.http import HttpResponse, JsonResponse
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from academias.models import Academia
from assinaturas.models import Assinatura, FaturaAssinatura

logger = logging.getLogger(__name__)

TOLERANCIA_SEGUNDOS = 300
COMPROVANTE_MAXIMO = 2 * 1024 * 1024
_PNG = b"\x89PNG\r\n\x1a\n"
STATUS = {
    "PENDING": FaturaAssinatura.PENDENTE,
    "OVERDUE": FaturaAssinatura.ATRASADA,
    "PAID": FaturaAssinatura.PAGA,
    "CANCELLED": FaturaAssinatura.CANCELADA,
}


def assinatura_valida(corpo, timestamp, assinatura, segredo, agora=None):
    if not (segredo and timestamp and assinatura):
        return False
    try:
        if abs((agora or time.time()) - int(timestamp)) > TOLERANCIA_SEGUNDOS:
            return False
    except ValueError:
        return False
    esperado = hmac.new(segredo.encode(), timestamp.encode() + b"." + corpo, hashlib.sha256).hexdigest()
    return hmac.compare_digest(f"sha256={esperado}", assinatura)


def _dados(payload):
    competencia = payload.get("competencia") or ""
    competencia = parse_date(competencia if len(competencia) > 7 else f"{competencia}-01")
    vencimento = parse_date(payload.get("vencimento") or "")
    pago_em = payload.get("pago_em")
    pago_em = parse_datetime(pago_em) if pago_em else None
    if pago_em and timezone.is_naive(pago_em):
        pago_em = timezone.make_aware(pago_em)
    status = STATUS.get(payload.get("status"))
    ciclo_id = str(payload.get("id") or "").strip()
    link = payload.get("link_pagamento") or ""
    if not (ciclo_id and competencia and vencimento and status):
        raise ValueError("payload incompleto")
    if link and not link.startswith("https://"):
        link = ""
    dados = {
        "ciclo_id": ciclo_id[:64],
        "competencia": date(competencia.year, competencia.month, 1),
        "vencimento": vencimento,
        "valor": Decimal(str(payload["valor"])),
        "status": status,
        "pago_em": pago_em if status == FaturaAssinatura.PAGA else None,
        "link_pagamento": link[:500],
        "br_code": payload.get("pix_copia_e_cola") or "",
    }
    comprovante = _comprovante(payload.get("comprovante_png"))
    if comprovante:  # aviso sem comprovante não apaga o que já veio
        dados["comprovante"] = comprovante
    return dados


def _comprovante(conteudo):
    """PNG em base64; qualquer outra coisa é ignorada."""
    if not conteudo or not isinstance(conteudo, str):
        return None
    try:
        imagem = base64.b64decode(conteudo, validate=True)
    except (binascii.Error, ValueError):
        return None
    return imagem if imagem.startswith(_PNG) and len(imagem) <= COMPROVANTE_MAXIMO else None


def _assinatura(dados):
    academia = Academia.objects.filter(pk=settings.CICLO_ACADEMIA_ID or None).first()
    if academia is None:
        return None
    assinatura, _ = Assinatura.objects.get_or_create(academia=academia, defaults={
        "gateway": Assinatura.CICLO, "valor_mensal": dados["valor"],
        "dia_vencimento": min(dados["vencimento"].day, 28), "inicio": dados["competencia"],
    })
    return assinatura if assinatura.gateway == Assinatura.CICLO else None


@csrf_exempt
@require_POST
def webhook(request):
    if not assinatura_valida(request.body, request.headers.get("X-Ciclo-Timestamp", ""),
                             request.headers.get("X-Ciclo-Signature", ""), settings.CICLO_KEIKO_WEBHOOK_SECRET):
        logger.warning("Webhook do Ciclo recusado: assinatura inválida.")
        return HttpResponse(status=401)
    try:
        dados = _dados(json.loads(request.body))
    except (ValueError, KeyError, TypeError, InvalidOperation):
        return HttpResponse(status=400)

    try:
        with transaction.atomic():
            assinatura = _assinatura(dados)
            if assinatura is None:
                logger.error("Webhook do Ciclo: CICLO_ACADEMIA_ID ausente ou assinatura da academia não é do Ciclo.")
                return HttpResponse(status=409)
            fatura = FaturaAssinatura.objects.select_for_update().filter(ciclo_id=dados["ciclo_id"]).first()
            if fatura is None:
                fatura = FaturaAssinatura(assinatura=assinatura, tipo=FaturaAssinatura.MENSALIDADE, credencial_ref="")
            elif fatura.status == FaturaAssinatura.PAGA and dados["status"] != FaturaAssinatura.PAGA:
                return JsonResponse({"ok": True, "ignorado": "fatura já paga"})
            if dados["status"] == FaturaAssinatura.PAGA and not dados["pago_em"]:
                dados["pago_em"] = fatura.pago_em or timezone.now()
            for campo, valor in dados.items():
                setattr(fatura, campo, valor)
            fatura.save()
    except IntegrityError:
        logger.error("Webhook do Ciclo: já existe outra fatura da competência %s.", dados["competencia"])
        return HttpResponse(status=409)
    return JsonResponse({"ok": True, "fatura": fatura.pk})
