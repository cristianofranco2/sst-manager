from datetime import date, datetime
import re
import pandas as pd
import streamlit as st

from database import get_supabase
from ui_components import render_cabecalho_modulo

CHAVE_MSG_TREINAMENTO = "msg_feedback_treinamento"


@st.cache_data(ttl=15, show_spinner=False)
def _buscar_tabela(nome_tabela: str) -> list[dict]:
    supabase = get_supabase()
    try:
        res = supabase.table(nome_tabela).select("*").execute()
        return res.data or []
    except Exception:
        return []


def _limpar_cache_treinamentos() -> None:
    st.cache_data.clear()


def _para_maiusculo(valor):
    if isinstance(valor, str):
        return valor.strip().upper()
    if isinstance(valor, list):
        return [_para_maiusculo(item) for item in valor]
    if isinstance(valor, dict):
        return {k: _para_maiusculo(v) for k, v in valor.items()}
    return valor


def _parse_data(valor) -> date | None:
    if not valor:
        return None
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    texto = str(valor).strip()[:10]
    if not texto:
        return None
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(texto, fmt).date()
        except ValueError:
            continue
    return None


def _formatar_data_br(valor) -> str:
    dt = _parse_data(valor)
    return dt.strftime("%d/%m/%Y") if dt else "—"


def _somar_meses(data_base: date, meses: int) -> date:
    meses = max(1, int(meses))
    ano = data_base.year + (data_base.month - 1 + meses) // 12
    mes = (data_base.month - 1 + meses) % 12 + 1
    ultimos_dias = [
        31,
        29 if (ano % 4 == 0 and (ano % 100 != 0 or ano % 400 == 0)) else 28,
        31, 30, 31, 30, 31, 31, 30, 31, 30, 31,
    ]
    dia = min(data_base.day, ultimos_dias[mes - 1])
    return date(ano, mes, dia)


def _extrair_coluna_pgrst204(msg: str) -> str | None:
    match = re.search(r"Could not find the '([^']+)' column", msg)
    if match:
        return match.group(1).strip()
    match_alt = re.search(r"column ['\"]([^'\"]+)['\"]", msg)
    if match_alt:
        return match_alt.group(1).strip()
    return None


def _inserir_com_fallback(supabase, tabela: str, payload: dict, protegidas: set[str]):
    dados = _para_maiusculo(dict(payload))
    for _ in range(30):
        try:
            return supabase.table(tabela).insert(dados).execute()
        except Exception as e:
            msg = str(e)
            col_invalida = _extrair_coluna_pgrst204(msg)
            if col_invalida and col_invalida in dados and col_invalida not in protegidas:
                dados.pop(col_invalida)
                continue
            raise
    return supabase.table(tabela).insert(dados).execute()


def _atualizar_com_fallback(supabase, tabela: str, registro_id, payload: dict, protegidas: set[str]):
    dados = _para_maiusculo(dict(payload))
    for _ in range(30):
        try:
            res = supabase.table(tabela).update(dados).eq("id", registro_id).execute()
            if getattr(res, "data", None) is not None and len(res.data) == 0:
                raise RuntimeError(f"Nenhuma linha alterada em '{tabela}' (verifique ID ou políticas RLS).")
            return res
        except Exception as e:
            msg = str(e)
            col_invalida = _extrair_coluna_pgrst204(msg)
            if col_invalida and col_invalida in dados and col_invalida not in protegidas:
                dados.pop(col_invalida)
                continue
            raise
    return supabase.table(tabela).update(dados).eq("id", registro_id).execute()


def _obter_nome_treinamento(reg: dict) -> str:
    for campo in ("nome_treinamento", "tipo_treinamento", "titulo", "nome", "curso", "descricao"):
        val = str(reg.get(campo) or "").strip().upper()
        if val:
            return val
    return "—"


def _obter_capacitacao(reg: dict) -> str:
    for campo in ("capacitacao", "tipo_capacitacao"):
        val = str(reg.get(campo) or "").strip().upper()
        if val:
            return val
    return "—"


def _exibir_mensagem_pendente() -> None:
    msg_info = st.session_state.pop(CHAVE_MSG_TREINAMENTO, None)
    if not msg_info:
        return
    tipo = msg_info.get("tipo", "success")
    texto = msg_info.get("texto", "")
    if not texto:
        return
    if tipo == "warning":
        st.warning(texto)
    elif tipo == "error":
        st.error(texto)
    else:
        st.success(texto)


def render_treinamentos(*args, **kwargs) -> None:
    render_cabecalho_modulo("🎓 Cadastro de Treinamentos")
    _exibir_mensagem_pendente()

    try:
        supabase = get_supabase()
    except Exception as e:
        st.error(f"Erro ao conectar com o Supabase: {e}")
        return

    tab1, tab2, tab3 = st.tabs([
        "Treinamentos Cadastrados",
        "+ Cadastrar Novo Treinamento",
        "✏️ Editar / Excluir Treinamento",
    ])

    treinamentos = _buscar_tabela("treinamentos")
    opcoes_modalidade = ["PRESENCIAL", "EAD / ONLINE", "HÍBRIDO"]

    with tab1:
        col_t, col_b = st.columns([4, 1])
        with col_t:
            st.subheader("Treinamentos Cadastrados")
        with col_b:
            if st.button("🔄 Atualizar", key="btn_atualizar_treinamentos", use_container_width=True):
                _limpar_cache_treinamentos()
                st.rerun()

        if treinamentos:
            linhas = []
            for tr in treinamentos:
                modalidade_val = str(tr.get("modalidade") or "—").strip().upper() or "—"
                capacitacao_val = _obter_capacitacao(tr)
                carga_raw = tr.get("carga_horaria")
                carga_val = str(carga_raw).strip().upper() if carga_raw not in (None, "") else "—"
                validade_raw = tr.get("validade_meses") if tr.get("validade_meses") is not None else tr.get("periodicidade_meses")
                validade_val = int(float(validade_raw)) if validade_raw not in (None, "") else "—"
                venc_val = _formatar_data_br(tr.get("data_vencimento") or tr.get("validade"))
                status_val = str(tr.get("status") or "ATIVO").strip().upper() or "ATIVO"

                linhas.append({
                    "Treinamento": _obter_nome_treinamento(tr),
                    "Modalidade": modalidade_val,
                    "Capacitação": capacitacao_val,
                    "Carga Horária (h)": carga_val,
                    "Validade (meses)": validade_val,
                    "Vencimento": venc_val,
                    "Status": status_val,
                })
            st.dataframe(pd.DataFrame(linhas), use_container_width=True, hide_index=True)
        else:
            st.info("Nenhum treinamento cadastrado.")

    with tab2:
        st.subheader("Novo Treinamento")
        with st.form("form_novo_treinamento", clear_on_submit=True):
            c1, c2, c3 = st.columns(3)
            with c1:
                nome_treinamento = st.text_input(
                    "Nome / Tipo do Treinamento *",
                    placeholder="EX: NR-11 OPERAÇÃO DE EMPILHADEIRA",
                )
            with c2:
                modalidade = st.selectbox(
                    "Modalidade",
                    options=opcoes_modalidade,
                    index=0,
                )
            with c3:
                validade_meses = st.number_input(
                    "Validade Padrão (meses)",
                    min_value=1,
                    value=12,
                    step=1,
                )

            c4, c5, c6 = st.columns(3)
            with c4:
                tipo_capacitacao = st.text_input(
                    "Tipo de Capacitação",
                    placeholder="EX: FORMAÇÃO / RECICLAGEM",
                )
            with c5:
                carga_horaria = st.number_input(
                    "Carga Horária (horas)",
                    min_value=1,
                    value=8,
                    step=1,
                )
            with c6:
                status_trein = st.selectbox(
                    "Status",
                    options=["ATIVO", "INATIVO"],
                    index=0,
                )

            if st.form_submit_button("💾 Salvar Treinamento"):
                nome_limpo = str(nome_treinamento or "").strip().upper()
                cap_limpa = str(tipo_capacitacao or "").strip().upper()
                mod_limpa = str(modalidade or "PRESENCIAL").strip().upper()
                st_limpo = str(status_trein or "ATIVO").strip().upper()
                meses_int = int(validade_meses)
                horas_int = int(carga_horaria)

                if not nome_limpo:
                    st.warning("Preencha o campo obrigatório: Nome / Tipo do Treinamento.")
                else:
                    try:
                        venc_previsto = _somar_meses(date.today(), meses_int)
                        payload_trein = {
                            "tipo_treinamento": nome_limpo,
                            "nome_treinamento": nome_limpo,
                            "titulo": nome_limpo,
                            "nome": nome_limpo,
                            "modalidade": mod_limpa,
                            "capacitacao": cap_limpa,
                            "tipo_capacitacao": cap_limpa,
                            "carga_horaria": horas_int,
                            "validade_meses": meses_int,
                            "periodicidade_meses": meses_int,
                            "data_vencimento": str(venc_previsto),
                            "validade": str(venc_previsto),
                            "status": st_limpo,
                        }
                        _inserir_com_fallback(
                            supabase,
                            "treinamentos",
                            payload_trein,
                            protegidas={"tipo_treinamento"},
                        )

                        st.session_state[CHAVE_MSG_TREINAMENTO] = {
                            "tipo": "success",
                            "texto": f"Treinamento '{nome_limpo}' salvo com sucesso em MAIÚSCULO!",
                        }
                        _limpar_cache_treinamentos()
                        st.rerun()
                    except Exception as err:
                        st.error(f"Erro ao salvar treinamento: {err}")

    with tab3:
        st.subheader("Editar ou Excluir Treinamento")
        if not treinamentos:
            st.info("Nenhum treinamento cadastrado para editar ou excluir.")
        else:
            mapa_trein = {}
            opcoes_ids = []
            for tr in treinamentos:
                tid_raw = tr.get("id")
                if tid_raw is None:
                    continue
                chave_t = str(tid_raw)
                mapa_trein[chave_t] = tr
                opcoes_ids.append(chave_t)

            def _fmt_trein(chave: str) -> str:
                obj = mapa_trein.get(chave, {})
                nome_t = _obter_nome_treinamento(obj)
                mod_t = str(obj.get("modalidade") or "").strip().upper()
                val_raw = obj.get("validade_meses") if obj.get("validade_meses") is not None else obj.get("periodicidade_meses")
                val_txt = f"{int(float(val_raw))}M" if val_raw not in (None, "") else ""
                det = " • ".join([p for p in (mod_t, val_txt) if p and p != "—"])
                return f"{nome_t} ({det})" if det else nome_t

            trein_sel_chave = st.selectbox(
                "Selecione o Treinamento",
                options=opcoes_ids,
                format_func=_fmt_trein,
                key="select_treinamento_editar_excluir",
            )
            trein_atual = mapa_trein.get(trein_sel_chave, {})

            mod_ini = str(trein_atual.get("modalidade") or "PRESENCIAL").strip().upper()
            idx_mod = opcoes_modalidade.index(mod_ini) if mod_ini in opcoes_modalidade else 0

            val_raw_ini = (
                trein_atual.get("validade_meses")
                if trein_atual.get("validade_meses") is not None
                else trein_atual.get("periodicidade_meses")
            )
            try:
                val_ini = max(1, int(float(val_raw_ini))) if val_raw_ini not in (None, "") else 12
            except Exception:
                val_ini = 12

            carga_raw_ini = trein_atual.get("carga_horaria")
            try:
                carga_ini = max(1, int(float(carga_raw_ini))) if carga_raw_ini not in (None, "") else 8
            except Exception:
                carga_ini = 8

            st_ini = str(trein_atual.get("status") or "ATIVO").strip().upper()
            idx_st = ["ATIVO", "INATIVO"].index(st_ini) if st_ini in ("ATIVO", "INATIVO") else 0

            with st.form(f"form_editar_treinamento_{trein_sel_chave}"):
                c1, c2, c3 = st.columns(3)
                with c1:
                    ed_nome = st.text_input(
                        "Nome / Tipo do Treinamento *",
                        value=_obter_nome_treinamento(trein_atual),
                        key=f"ed_trein_nome_{trein_sel_chave}",
                    )
                with c2:
                    ed_mod = st.selectbox(
                        "Modalidade",
                        options=opcoes_modalidade,
                        index=idx_mod,
                        key=f"ed_trein_mod_{trein_sel_chave}",
                    )
                with c3:
                    ed_val = st.number_input(
                        "Validade Padrão (meses)",
                        min_value=1,
                        value=val_ini,
                        step=1,
                        key=f"ed_trein_val_{trein_sel_chave}",
                    )

                c4, c5, c6 = st.columns(3)
                with c4:
                    ed_cap = st.text_input(
                        "Tipo de Capacitação",
                        value=_obter_capacitacao(trein_atual) if _obter_capacitacao(trein_atual) != "—" else "",
                        key=f"ed_trein_cap_{trein_sel_chave}",
                    )
                with c5:
                    ed_carga = st.number_input(
                        "Carga Horária (horas)",
                        min_value=1,
                        value=carga_ini,
                        step=1,
                        key=f"ed_trein_carga_{trein_sel_chave}",
                    )
                with c6:
                    ed_st = st.selectbox(
                        "Status",
                        options=["ATIVO", "INATIVO"],
                        index=idx_st,
                        key=f"ed_trein_st_{trein_sel_chave}",
                    )

                col_sal, col_exc = st.columns(2)
                salvar_ed = col_sal.form_submit_button("💾 Salvar Alterações", type="primary", use_container_width=True)
                excluir_ed = col_exc.form_submit_button("🗑️ Excluir Treinamento", use_container_width=True)

            if salvar_ed:
                nome_l = str(ed_nome or "").strip().upper()
                if not nome_l:
                    st.warning("Preencha o campo obrigatório: Nome / Tipo do Treinamento.")
                else:
                    try:
                        meses_int = int(ed_val)
                        horas_int = int(ed_carga)
                        cap_l = str(ed_cap or "").strip().upper()
                        mod_l = str(ed_mod or "PRESENCIAL").strip().upper()
                        st_l = str(ed_st or "ATIVO").strip().upper()
                        venc_previsto = _somar_meses(date.today(), meses_int)

                        payload_upd = {
                            "tipo_treinamento": nome_l,
                            "nome_treinamento": nome_l,
                            "titulo": nome_l,
                            "nome": nome_l,
                            "modalidade": mod_l,
                            "capacitacao": cap_l,
                            "tipo_capacitacao": cap_l,
                            "carga_horaria": horas_int,
                            "validade_meses": meses_int,
                            "periodicidade_meses": meses_int,
                            "data_vencimento": str(venc_previsto),
                            "validade": str(venc_previsto),
                            "status": st_l,
                        }
                        _atualizar_com_fallback(
                            supabase,
                            "treinamentos",
                            trein_atual.get("id"),
                            payload_upd,
                            protegidas={"tipo_treinamento"},
                        )
                        st.session_state[CHAVE_MSG_TREINAMENTO] = {
                            "tipo": "success",
                            "texto": f"Treinamento '{nome_l}' atualizado com sucesso!",
                        }
                        _limpar_cache_treinamentos()
                        st.rerun()
                    except Exception as err:
                        st.error(f"Erro ao atualizar treinamento: {err}")

            if excluir_ed:
                try:
                    res_del = supabase.table("treinamentos").delete().eq("id", trein_atual.get("id")).execute()
                    if getattr(res_del, "data", None) is not None and len(res_del.data) == 0:
                        raise RuntimeError("Nenhum registro excluído em 'treinamentos' (verifique políticas RLS).")
                    st.session_state[CHAVE_MSG_TREINAMENTO] = {
                        "tipo": "success",
                        "texto": "Treinamento excluído com sucesso!",
                    }
                    _limpar_cache_treinamentos()
                    st.rerun()
                except Exception as err:
                    st.error(f"Erro ao excluir treinamento: {err}")


render_treinamentos = render_treinamentos
