from datetime import date, datetime
import os
import sys
from zoneinfo import ZoneInfo
from supabase import create_client

RAIZ_PROJETO = os.path.dirname(os.path.abspath(__file__))
if RAIZ_PROJETO not in sys.path:
    sys.path.insert(0, RAIZ_PROJETO)

from modules.alertas_sst import (
    coletar_pendencias_mes_sst,
    enviar_email_smtp,
    montar_email_alertas_sst,
    obter_aviso_do_dia,
    _registrar_log_sst,
)

TZ_BR = ZoneInfo("America/Sao_Paulo")


def _hoje_br() -> date:
    try:
        return datetime.now(TZ_BR).date()
    except Exception:
        return datetime.now().date()


def _ja_enviou_no_ciclo(supabase, chave_ciclo: str) -> bool:
    try:
        res = (
            supabase.table("logs_envios_sst")
            .select("id, status")
            .eq("chave_ciclo", chave_ciclo)
            .eq("status", "Sucesso")
            .limit(1)
            .execute()
        )
        return bool(res.data)
    except Exception:
        return False


def executar_cron_sst() -> None:
    url = (os.environ.get("SUPABASE_URL") or "").strip()
    key = (os.environ.get("SUPABASE_KEY") or "").strip()

    if not url or not key:
        print("Erro: SUPABASE_URL e SUPABASE_KEY devem estar configuradas nas variáveis de ambiente.")
        return

    supabase = create_client(url, key)
    hoje = _hoje_br()

    codigo_aviso, rotulo_aviso, data_efetiva = obter_aviso_do_dia(hoje)
    if not codigo_aviso or not rotulo_aviso or not data_efetiva:
        print(f"[{hoje}] Hoje não é dia de disparo programado (1º ou 15º dia útil efetivo).")
        return

    sufixo_ciclo = "1U" if codigo_aviso == "1_DIA_UTIL" else "15U"
    chave_ciclo = f"{hoje.strftime('%Y-%m')}-{sufixo_ciclo}"

    if _ja_enviou_no_ciclo(supabase, chave_ciclo):
        print(f"[{hoje}] Trava anti-duplicidade: aviso '{chave_ciclo}' já enviado com sucesso.")
        return

    try:
        res_cfg = supabase.table("config_email_sst").select("*").eq("id", 1).limit(1).execute()
        if not res_cfg.data:
            print("Configuração 'config_email_sst' (id=1) não encontrada.")
            return
        cfg = res_cfg.data[0]
    except Exception as e:
        print(f"Erro ao buscar 'config_email_sst': {e}")
        return

    if cfg.get("ativo") is False:
        print("Alertas automáticos SST desativados em 'config_email_sst'.")
        return

    provedor = cfg.get("provedor") or "Outlook / Office365"
    remetente = (cfg.get("email_remetente") or "").strip()
    senha = cfg.get("senha_remetente") or ""
    destinos = (cfg.get("emails_destino") or "").strip()

    if not remetente or not senha or not destinos:
        print("Credenciais ou destinos de e-mail incompletos em 'config_email_sst'.")
        return

    pendencias = coletar_pendencias_mes_sst(supabase, hoje.year, hoje.month)
    if not pendencias:
        print(f"[{hoje}] Nenhuma pendência ou vencimento no mês {hoje.strftime('%m/%Y')} para alertar.")
        return

    assunto, corpo = montar_email_alertas_sst(rotulo_aviso, data_efetiva, pendencias)
    ok, info = enviar_email_smtp(provedor, remetente, senha, destinos, assunto, corpo)

    status_log = "Sucesso" if ok else "Erro"
    _registrar_log_sst(
        supabase=supabase,
        tipo_aviso=rotulo_aviso,
        destinatario=destinos,
        assunto=assunto,
        status=status_log,
        detalhes=info,
        mensagem_enviada=corpo,
        chave_ciclo=chave_ciclo,
    )
    print(f"[{hoje}] {rotulo_aviso} ({chave_ciclo}) -> {status_log}: {info}")


if __name__ == "__main__":
    executar_cron_sst()
