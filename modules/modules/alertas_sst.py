from datetime import date, datetime, timedelta
import calendar
import re
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from zoneinfo import ZoneInfo
import pandas as pd
import streamlit as st

from database import get_supabase
from ui_components import render_cabecalho_modulo

URL_APP_SST = "https://gestor-saude-e-seguranca-do-trabalho.streamlit.app/"
TZ_BR = ZoneInfo("America/Sao_Paulo")


def _agora_br() -> datetime:
    try:
        return datetime.now(TZ_BR)
    except Exception:
        return datetime.now()


def _hoje_br() -> date:
    return _agora_br().date()


def obter_feriados_brasil(ano: int) -> set[date]:
    return {
        date(ano, 1, 1),    # Confraternização Universal
        date(ano, 4, 21),   # Tiradentes
        date(ano, 5, 1),    # Dia do Trabalho
        date(ano, 9, 7),    # Independência do Brasil
        date(ano, 10, 12),  # Nossa Senhora Aparecida
        date(ano, 11, 2),   # Finados
        date(ano, 11, 15),  # Proclamação da República
        date(ano, 11, 20),  # Dia da Consciência Negra
        date(ano, 12, 9),   # Feriado local/estadual configurado (09/12)
        date(ano, 12, 25),  # Natal
    }


def eh_dia_util(dt: date) -> bool:
    if dt.weekday() >= 5:
        return False
    if dt in obter_feriados_brasil(dt.year):
        return False
    return True


def proximo_dia_util(dt: date) -> date:
    atual = dt
    while not eh_dia_util(atual):
        atual += timedelta(days=1)
    return atual


def enesimo_dia_util_do_mes(ano: int, mes: int, enesimo: int) -> date:
    """Retorna o N-ésimo dia útil do mês (ex.: 1º ou 15º). Se o mês tiver menos dias úteis, retorna o último dia útil."""
    ultimo_dia = calendar.monthrange(ano, mes)[1]
    contador = 0
    ultimo_util = date(ano, mes, ultimo_dia)
    for dia in range(1, ultimo_dia + 1):
        d = date(ano, mes, dia)
        if eh_dia_util(d):
            contador += 1
            ultimo_util = d
            if contador == enesimo:
                return d
    return ultimo_util


def obter_aviso_do_dia(hoje: date) -> tuple[str | None, str | None, date | None]:
    """
    Retorna (codigo_aviso, rotulo_aviso, data_disparo_efetivo) se `hoje` for o dia
    efetivo de disparo do 1º ou 15º dia útil do mês (considerando avanço em fds/feriados).
    """
    data_1o_util = proximo_dia_util(enesimo_dia_util_do_mes(hoje.year, hoje.month, 1))
    data_15o_util = proximo_dia_util(enesimo_dia_util_do_mes(hoje.year, hoje.month, 15))

    if hoje == data_1o_util:
        return "1_DIA_UTIL", "1º Dia Útil do Mês", data_1o_util
    if hoje == data_15o_util:
        return "15_DIA_UTIL", "15º Dia Útil do Mês", data_15o_util
    return None, None, None


def _parse_data(valor) -> date | None:
    if not valor:
        return None
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    txt = str(valor).strip()[:10]
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(txt, fmt).date()
        except ValueError:
            continue
    return None


def _normalizar(valor) -> str:
    return " ".join(str(valor or "").strip().lower().split())


def _extrair_lista_refs(valor) -> list[str]:
    if not valor:
        return []
    if isinstance(valor, list):
        out = []
        for item in valor:
            if isinstance(item, dict):
                ref = str(
                    item.get("id")
                    or item.get("epi_id")
                    or item.get("uniforme_id")
                    or item.get("exame_id")
                    or item.get("treinamento_id")
                    or item.get("nome")
                    or ""
                ).strip()
                if ref:
                    out.append(ref)
            else:
                s = str(item or "").strip()
                if s:
                    out.append(s)
        return out
    if isinstance(valor, dict):
        return [str(k).strip() for k in valor.keys() if str(k).strip()]
    return [p.strip() for p in str(valor).split(",") if p.strip()]


def _classificar_categoria_epi(epi_dict: dict) -> str:
    for chave in (
        "modelo_recibo",
        "tipo_aplicacao",
        "classificacao_epi",
        "aplicacao_finalidade",
        "finalidade",
        "aplicacao",
        "modelo_epi",
    ):
        norm = _normalizar(epi_dict.get(chave) or "")
        if norm in ("camara_fria", "camara fria", "câmara fria") or norm.startswith(("camara fria", "câmara fria")):
            return "Câmara Fria"
    return "EPIs"


def _vence_ou_pendente_no_mes(dt_venc: date | None, ano_ref: int, mes_ref: int) -> bool:
    """Considera itens sem vencimento (pendentes), já vencidos ou com vencimento dentro do mês de referência."""
    if dt_venc is None:
        return True
    fim_mes = date(ano_ref, mes_ref, calendar.monthrange(ano_ref, mes_ref)[1])
    return dt_venc <= fim_mes


def coletar_pendencias_mes_sst(supabase, ano_ref: int, mes_ref: int) -> dict[str, list[str]]:
    """
    Retorna um dicionário {nome_colaborador: [categorias_ordenadas]} com os colaboradores
    que possuem itens pendentes, vencidos ou com vencimento até o fim do mês de referência.
    Categorias possíveis: 'EPIs', 'Câmara Fria', 'Uniforme', 'Exame', 'Treinamento'.
    """
    def _safe_select(tabela: str) -> list[dict]:
        try:
            res = supabase.table(tabela).select("*").execute()
            return res.data or []
        except Exception:
            return []

    colaboradores = _safe_select("colaboradores")
    funcoes = _safe_select("funcoes")
    cargos = _safe_select("cargos")
    requisitos = _safe_select("funcao_requisitos")
    epis = _safe_select("epis")
    uniformes = _safe_select("uniformes")
    trocas = _safe_select("historico_trocas_epi")
    tipos_exames = _safe_select("tipos_exames")
    exames_colab = _safe_select("exames_colaborador")
    treinamentos = _safe_select("treinamentos")

    mapa_epis = {str(e.get("id") or "").strip(): e for e in epis if e.get("id") is not None}
    mapa_uniformes = {str(u.get("id") or "").strip(): u for u in uniformes if u.get("id") is not None}
    mapa_tipos_ex = {str(x.get("id") or "").strip(): x for x in tipos_exames if x.get("id") is not None}

    origens_cargo = list(funcoes) + list(cargos)
    mapa_req_por_funcao: dict[str, dict] = {}
    mapa_req_por_nome: dict[str, dict] = {}
    for r in requisitos:
        fid = str(r.get("funcao_id") or r.get("cargo_id") or "").strip()
        if fid:
            mapa_req_por_funcao[fid] = r
        for campo in ("funcao", "funcao_nome", "nome_funcao", "cargo", "nome_cargo", "nome"):
            fn = _normalizar(r.get(campo))
            if fn:
                mapa_req_por_nome[fn] = r

    ordem_categorias = ["EPIs", "Câmara Fria", "Uniforme", "Exame", "Treinamento"]
    pendencias_por_colab: dict[str, set[str]] = {}

    def _add_cat(nome_c: str, categoria: str) -> None:
        pendencias_por_colab.setdefault(nome_c, set()).add(categoria)

    for colab in colaboradores:
        status_c = _normalizar(colab.get("status") or "ativo")
        if status_c in ("inativo", "demitido", "desligado", "afastado"):
            continue

        cid = str(colab.get("id") or "").strip()
        if not cid:
            continue
        nome_c = str(colab.get("nome_completo") or colab.get("nome") or "COLABORADOR").strip().upper()

        fid = str(colab.get("funcao_id") or colab.get("cargo_id") or "").strip()
        nome_func = _normalizar(
            colab.get("funcao") or colab.get("funcao_nome") or colab.get("cargo") or colab.get("cargo_nome") or ""
        )
        if not nome_func and fid:
            for f in origens_cargo:
                if str(f.get("id") or "").strip() == fid:
                    nome_func = _normalizar(
                        f.get("nome") or f.get("nome_funcao") or f.get("nome_cargo") or f.get("funcao") or f.get("cargo") or ""
                    )
                    break

        req = mapa_req_por_funcao.get(fid) or mapa_req_por_nome.get(nome_func) or {}

        trocas_c = [t for t in trocas if str(t.get("colaborador_id") or "").strip() == cid]
        exames_c = [ex for ex in exames_colab if str(ex.get("colaborador_id") or "").strip() == cid]
        treins_c = [tr for tr in treinamentos if str(tr.get("colaborador_id") or "").strip() == cid]

        # 1. EPIs e Câmara Fria exigidos na função
        for eid in _extrair_lista_refs(req.get("epi_ids")):
            ep_obj = mapa_epis.get(eid, {})
            cat_epi = _classificar_categoria_epi(ep_obj)
            dur = 180
            for c_dur in ("durabilidade_dias", "durabilidade", "validade_dias"):
                if ep_obj.get(c_dur) is not None and str(ep_obj.get(c_dur)).strip() != "":
                    try:
                        dur = max(1, int(float(ep_obj.get(c_dur))))
                        break
                    except Exception:
                        pass

            trocas_item = [
                t for t in trocas_c
                if str(t.get("epi_id") or "").strip() == eid and not str(t.get("uniforme_id") or "").strip()
            ]
            if not trocas_item:
                _add_cat(nome_c, cat_epi)
            else:
                trocas_item.sort(
                    key=lambda x: _parse_data(x.get("data_entrega") or x.get("data_troca") or x.get("created_at")) or date.min,
                    reverse=True,
                )
                dt_ent = _parse_data(trocas_item[0].get("data_entrega") or trocas_item[0].get("data_troca") or trocas_item[0].get("created_at"))
                dt_venc = (dt_ent + timedelta(days=dur)) if dt_ent else _parse_data(trocas_item[0].get("data_vencimento"))
                if _vence_ou_pendente_no_mes(dt_venc, ano_ref, mes_ref):
                    _add_cat(nome_c, cat_epi)

        # 2. Uniformes exigidos na função
        for uid in _extrair_lista_refs(req.get("uniforme_ids")):
            u_obj = mapa_uniformes.get(uid, {})
            dur_u = 180
            for c_dur in ("durabilidade_dias", "durabilidade", "validade_dias"):
                if u_obj.get(c_dur) is not None and str(u_obj.get(c_dur)).strip() != "":
                    try:
                        dur_u = max(1, int(float(u_obj.get(c_dur))))
                        break
                    except Exception:
                        pass

            trocas_u = [t for t in trocas_c if str(t.get("uniforme_id") or "").strip() == uid]
            if not trocas_u:
                _add_cat(nome_c, "Uniforme")
            else:
                trocas_u.sort(
                    key=lambda x: _parse_data(x.get("data_entrega") or x.get("data_troca") or x.get("created_at")) or date.min,
                    reverse=True,
                )
                dt_ent_u = _parse_data(trocas_u[0].get("data_entrega") or trocas_u[0].get("data_troca") or trocas_u[0].get("created_at"))
                dt_venc_u = (dt_ent_u + timedelta(days=dur_u)) if dt_ent_u else _parse_data(trocas_u[0].get("data_vencimento"))
                if _vence_ou_pendente_no_mes(dt_venc_u, ano_ref, mes_ref):
                    _add_cat(nome_c, "Uniforme")

        # 3. Exames exigidos na função
        for ex_ref in _extrair_lista_refs(req.get("exame_ids")):
            tx_info = mapa_tipos_ex.get(ex_ref, {})
            nome_tx_alvo = _normalizar(tx_info.get("nome_exame") or tx_info.get("nome") or ex_ref)
            correspondentes = [
                ex for ex in exames_c
                if str(ex.get("tipo_exame_id") or ex.get("exame_id") or "").strip() == ex_ref
                or (
                    nome_tx_alvo
                    and _normalizar(
                        {**mapa_tipos_ex.get(str(ex.get("tipo_exame_id") or "").strip(), {}), **ex}.get("nome_exame")
                        or {**mapa_tipos_ex.get(str(ex.get("tipo_exame_id") or "").strip(), {}), **ex}.get("nome")
                        or ""
                    )
                    == nome_tx_alvo
                )
            ]
            if not correspondentes:
                _add_cat(nome_c, "Exame")
            else:
                correspondentes.sort(
                    key=lambda x: _parse_data(x.get("data_vencimento") or x.get("proximo_vencimento") or x.get("validade")) or date.min,
                    reverse=True,
                )
                dt_venc_ex = _parse_data(
                    correspondentes[0].get("data_vencimento")
                    or correspondentes[0].get("proximo_vencimento")
                    or correspondentes[0].get("validade")
                )
                if _vence_ou_pendente_no_mes(dt_venc_ex, ano_ref, mes_ref):
                    _add_cat(nome_c, "Exame")

        # 4. Treinamentos exigidos na função ou vinculados ao colaborador
        refs_tr = set(_extrair_lista_refs(req.get("treinamento_ids")))
        for tr_f in treinamentos:
            if str(tr_f.get("colaborador_id") or "").strip():
                continue
            tr_fid = str(tr_f.get("funcao_id") or tr_f.get("cargo_id") or "").strip()
            tr_fnome = _normalizar(tr_f.get("funcao") or tr_f.get("cargo") or tr_f.get("nome_funcao") or "")
            if (fid and tr_fid == fid) or (nome_func and tr_fnome == nome_func):
                if tr_f.get("id"):
                    refs_tr.add(str(tr_f.get("id")).strip())

        for tr_ref in refs_tr:
            corresp_tr = [
                tr for tr in treins_c
                if str(tr.get("id") or "").strip() == tr_ref
                or _normalizar(tr.get("nome_treinamento") or tr.get("nome") or tr.get("titulo"))
                == _normalizar(tr_ref)
            ]
            if not corresp_tr:
                _add_cat(nome_c, "Treinamento")
            else:
                corresp_tr.sort(
                    key=lambda x: _parse_data(x.get("data_vencimento") or x.get("validade")) or date.min,
                    reverse=True,
                )
                dt_venc_tr = _parse_data(corresp_tr[0].get("data_vencimento") or corresp_tr[0].get("validade"))
                if _vence_ou_pendente_no_mes(dt_venc_tr, ano_ref, mes_ref):
                    _add_cat(nome_c, "Treinamento")

        # Também verifica lançamentos diretos de exames/treinamentos do colaborador com vencimento no mês
        for ex in exames_c:
            dt_v = _parse_data(ex.get("data_vencimento") or ex.get("proximo_vencimento") or ex.get("validade"))
            if _vence_ou_pendente_no_mes(dt_v, ano_ref, mes_ref):
                _add_cat(nome_c, "Exame")

        for tr in treins_c:
            dt_v = _parse_data(tr.get("data_vencimento") or tr.get("validade"))
            if dt_v is not None and _vence_ou_pendente_no_mes(dt_v, ano_ref, mes_ref):
                _add_cat(nome_c, "Treinamento")

    resultado_ordenado: dict[str, list[str]] = {}
    for colab_nome in sorted(pendencias_por_colab.keys()):
        cats_set = pendencias_por_colab[colab_nome]
        cats_ord = [c for c in ordem_categorias if c in cats_set]
        if cats_ord:
            resultado_ordenado[colab_nome] = cats_ord

    return resultado_ordenado


def montar_email_alertas_sst(
    rotulo_aviso: str,
    data_ref: date,
    pendencias_por_colab: dict[str, list[str]],
) -> tuple[str, str]:
    mes_ano = data_ref.strftime("%m/%Y")
    assunto = f"[GESTOR SST] Alerta de Pendências / Vencimentos ({rotulo_aviso}) - {mes_ano}"

    linhas = [
        "Prezada equipe,",
        "",
        f"Este é o aviso automático referente ao {rotulo_aviso} ({data_ref.strftime('%d/%m/%Y')}).",
        f"Constam pendência(s) ou itens com vencimento dentro do mês de referência ({mes_ano}) para os seguintes colaboradores:",
        "",
    ]

    if pendencias_por_colab:
        for colab_nome, categorias in pendencias_por_colab.items():
            cats_fmt = ", ".join(categorias)
            linhas.append(f"- {colab_nome}: {cats_fmt}")
    else:
        linhas.append("- Nenhuma pendência ou vencimento identificado para o mês de referência.")

    linhas.extend([
        "",
        "Acesse o sistema para consultar os detalhes e registrar as ações:",
        URL_APP_SST,
        "",
        "Atenciosamente,",
        "Gestor SST — Globex Multimodal",
    ])

    return assunto, "\n".join(linhas)


def enviar_email_smtp(
    provedor: str,
    remetente: str,
    senha: str,
    destinos_str: str,
    assunto: str,
    corpo: str,
) -> tuple[bool, str]:
    prov_norm = _normalizar(provedor)
    if "gmail" in prov_norm:
        smtp_server, port = "smtp.gmail.com", 587
    else:
        smtp_server, port = "smtp.office365.com", 587

    destinos = [d.strip() for d in re.split(r"[;,]", str(destinos_str or "")) if d.strip()]
    if not remetente or not senha:
        return False, "E-mail remetente ou senha não configurados."
    if not destinos:
        return False, "Nenhum e-mail de destino informado."

    corpo_smtp = str(corpo).replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\r\n")

    try:
        server = smtplib.SMTP(smtp_server, port, timeout=15)
        server.starttls()
        server.login(remetente.strip(), senha)

        sucessos = 0
        erros = []
        for dest in destinos:
            try:
                msg = MIMEMultipart()
                msg["From"] = remetente.strip()
                msg["To"] = dest
                msg["Subject"] = assunto
                msg.attach(MIMEText(corpo_smtp, "plain", "utf-8"))
                server.sendmail(remetente.strip(), dest, msg.as_string())
                sucessos += 1
            except Exception as ex:
                erros.append(f"{dest}: {ex}")

        server.quit()
        if sucessos > 0:
            msg_ok = f"Enviado com sucesso para {sucessos} destinatário(s)"
            if erros:
                msg_ok += f" (falhas: {'; '.join(erros)})"
            return True, msg_ok
        return False, "; ".join(erros) or "Falha no envio."
    except Exception as e:
        return False, str(e)


def _extrair_coluna_pgrst204(msg: str) -> str | None:
    match = re.search(r"Could not find the '([^']+)' column", msg)
    if match:
        return match.group(1).strip()
    return None


def _upsert_config_email_sst(supabase, payload: dict) -> None:
    dados = dict(payload)
    for _ in range(15):
        try:
            supabase.table("config_email_sst").upsert(dados, on_conflict="id").execute()
            return
        except Exception as e:
            col = _extrair_coluna_pgrst204(str(e))
            if col and col in dados and col != "id":
                dados.pop(col)
                continue
            raise
    supabase.table("config_email_sst").upsert(dados, on_conflict="id").execute()


def _registrar_log_sst(
    supabase,
    tipo_aviso: str,
    destinatario: str,
    assunto: str,
    status: str,
    detalhes: str,
    mensagem_enviada: str,
    chave_ciclo: str | None = None,
) -> None:
    payload = {
        "tipo_aviso": tipo_aviso,
        "chave_ciclo": chave_ciclo,
        "destinatario": destinatario,
        "assunto": assunto,
        "status": status,
        "detalhes": detalhes,
        "mensagem_enviada": mensagem_enviada,
        "data_envio": _agora_br().isoformat(),
    }
    dados = dict(payload)
    for _ in range(15):
        try:
            supabase.table("logs_envios_sst").insert(dados).execute()
            return
        except Exception as e:
            col = _extrair_coluna_pgrst204(str(e))
            if col and col in dados:
                dados.pop(col)
                continue
            return


def _buscar_config_email_sst(supabase) -> dict:
    try:
        res = supabase.table("config_email_sst").select("*").eq("id", 1).limit(1).execute()
        if res.data:
            return res.data[0]
    except Exception:
        pass
    return {
        "id": 1,
        "provedor": "Outlook / Office365",
        "email_remetente": "",
        "senha_remetente": "",
        "emails_destino": "",
        "ativo": True,
    }


def render_gerenciador_emails() -> None:
    render_cabecalho_modulo(
        "✉️ Gerenciador de E-mails",
        "Configure Outlook / Office365 ou Gmail para os alertas automáticos do 1º e 15º dia útil do mês.",
    )

    try:
        supabase = get_supabase()
    except Exception as e:
        st.error(f"Erro ao conectar com o Supabase: {e}")
        return

    cfg = _buscar_config_email_sst(supabase)
    opcoes_prov = ["Outlook / Office365", "Gmail"]
    prov_atual = cfg.get("provedor") or "Outlook / Office365"
    idx_prov = 1 if "gmail" in _normalizar(prov_atual) else 0

    with st.form("form_config_email_sst"):
        provedor = st.selectbox("Provedor SMTP", options=opcoes_prov, index=idx_prov)
        remetente = st.text_input(
            "E-mail Remetente",
            value=str(cfg.get("email_remetente") or ""),
            placeholder="ex: sst.alertas@globexmultimodal.com.br ou seuemail@gmail.com",
        )
        senha = st.text_input(
            "Senha / Senha de App do Remetente",
            value=str(cfg.get("senha_remetente") or ""),
            type="password",
        )
        destinos = st.text_area(
            "E-mails de Destino (Notificações Operacionais)",
            value=str(cfg.get("emails_destino") or ""),
            placeholder="nome1@empresa.com; nome2@empresa.com",
            height=90,
        )
        ativo = st.checkbox("Alertas automáticos ativos (02:00 AM - 1º e 15º dia útil)", value=bool(cfg.get("ativo", True)))
        st.caption("Separe múltiplos destinatários por vírgula ( , ) ou ponto e vírgula ( ; ).")

        col_s, col_t = st.columns([2, 2])
        salvar_btn = col_s.form_submit_button("💾 Salvar Configurações de E-mail", type="primary", use_container_width=True)
        teste_btn = col_t.form_submit_button("📤 Enviar E-mail de Teste Agora", use_container_width=True)

    if salvar_btn:
        try:
            _upsert_config_email_sst(
                supabase,
                {
                    "id": 1,
                    "provedor": provedor,
                    "email_remetente": remetente.strip(),
                    "senha_remetente": senha,
                    "emails_destino": destinos.strip(),
                    "ativo": bool(ativo),
                    "updated_at": _agora_br().isoformat(),
                },
            )
            st.success("Configurações de e-mail salvas com sucesso!")
            st.rerun()
        except Exception as e:
            st.error(f"Erro ao salvar configurações: {e}")

    if teste_btn:
        hoje = _hoje_br()
        pendencias = coletar_pendencias_mes_sst(supabase, hoje.year, hoje.month)
        assunto_t, corpo_t = montar_email_alertas_sst("Teste Manual", hoje, pendencias)
        ok, info = enviar_email_smtp(provedor, remetente, senha, destinos, assunto_t, corpo_t)
        status_log = "Sucesso" if ok else "Erro"
        _registrar_log_sst(
            supabase,
            tipo_aviso="Teste Manual",
            destinatario=destinos.strip() or "—",
            assunto=assunto_t,
            status=status_log,
            detalhes=info,
            mensagem_enviada=corpo_t,
        )
        if ok:
            st.success(f"E-mail de teste enviado! ({info})")
        else:
            st.error(f"Falha no envio do e-mail de teste: {info}")

    hoje = _hoje_br()
    data_1u = proximo_dia_util(enesimo_dia_util_do_mes(hoje.year, hoje.month, 1))
    data_15u = proximo_dia_util(enesimo_dia_util_do_mes(hoje.year, hoje.month, 15))
    st.info(
        f"Calendário do mês ({hoje.strftime('%m/%Y')}): "
        f"**1º aviso** no 1º dia útil efetivo (**{data_1u.strftime('%d/%m/%Y')}**) e "
        f"**2º aviso** no 15º dia útil efetivo (**{data_15u.strftime('%d/%m/%Y')}**), "
        f"com disparo às **02:00 AM**."
    )


def render_gerenciador_logs() -> None:
    render_cabecalho_modulo(
        "📜 Gerenciador de Logs",
        "Acompanhe o histórico de disparos automáticos e manuais de alertas SST.",
    )

    _, col_att = st.columns([5, 1])
    with col_att:
        if st.button("🔄 Atualizar Logs", key="btn_att_logs_sst", use_container_width=True):
            st.rerun()

    try:
        supabase = get_supabase()
        res = (
            supabase.table("logs_envios_sst")
            .select("*")
            .order("data_envio", desc=True)
            .limit(200)
            .execute()
        )
        logs = res.data or []
    except Exception as e:
        st.error(f"Erro ao carregar logs em 'logs_envios_sst': {e}")
        return

    if not logs:
        st.info("Nenhum log registrado até o momento.")
        return

    df_logs = pd.DataFrame(logs)
    cols_preferenciais = [
        "data_envio",
        "tipo_aviso",
        "chave_ciclo",
        "destinatario",
        "assunto",
        "status",
        "detalhes",
        "mensagem_enviada",
    ]
    cols_exibir = [c for c in cols_preferenciais if c in df_logs.columns]
    if not cols_exibir:
        cols_exibir = list(df_logs.columns)

    st.dataframe(df_logs[cols_exibir], use_container_width=True, hide_index=True)
